"""The run interview: the form the chat agent shows when the user asks for a run on a model.

The form asks only for what the model record lacks: the machine (a registered remote machine, or
this computer), the model location and the output folder (pickers from the registered machines and
their folders; no output folder for a model on this computer), the model's and the environment
process's launch recipes (editable text), the four time limits (job wall time only with a
scheduler), the limits (starting from the environment's reference limits) and the scenarios. Each
field is either a value from the user or "let the agent decide".

The answers are kept in the model records file, keyed by the model's name:

    ~/.config/robot-testbed/model-records.json
    {"model_records": {"arm-policy": {"model_type": "control-policy", "test_level": "simulation",
                                      "answers": {"machine": {"value": "lab-gpu"},
                                                  "step_limit": {"agent_decides": true}, ...}}}}

so the next run asks only for what is still missing (or what the agent is told changed).
Saving the answers starts nothing: the agent then writes a proposal, which still needs the
user's approval (ADR 0004).
"""
import json
import os
from pathlib import Path

from .adapters import content_sha256
from .processes import check_recipe
from .request import limit_fields, pick_scenarios, reference_limits

DEFAULT_RECORDS = Path.home() / ".config" / "robot-testbed" / "model-records.json"
FIELDS = ("machine", "model_location", "output_folder", "model_recipe", "environment_recipe",
          "start_up_limit", "step_limit", "scenario_limit", "job_wall_time", "limits", "scenarios")
TIME_LIMIT_FIELDS = {"start_up_limit": "start_up", "step_limit": "step", "scenario_limit": "scenario",
                     "job_wall_time": "job_wall_time"}
LABELS = {
    "machine": "Machine (a remote machine, or this computer)",
    "model_location": "Model location",
    "output_folder": "Output folder",
    "model_recipe": "Model launch recipe",
    "environment_recipe": "Environment launch recipe (empty: the built-in mock_sim environment adapter)",
    "start_up_limit": "Start-up limit (s)",
    "step_limit": "Step limit (s)",
    "scenario_limit": "Scenario limit (s)",
    "job_wall_time": "Job wall time (s, with a scheduler)",
    "limits": "Limits",
    "scenarios": "Scenarios",
}
# Where each answer goes in the request (told to the agent, and checked on its proposal).
WHERE = {
    "machine": "model.machine and runtime {\"name\": \"ssh\", \"machine\": ...} (null: this computer, so no "
               "model.machine and the runtime \"local\")",
    "model_location": "model.path",
    "output_folder": "model.output_folder (only on a remote machine)",
    "model_recipe": "model.launch_recipe",
    "environment_recipe": "environment_process.launch_recipe (null: no environment_process, the built-in mock_sim "
                          "environment adapter)",
    "start_up_limit": "model.time_limits.start_up (and environment_process.time_limits.start_up)",
    "step_limit": "model.time_limits.step (and environment_process.time_limits.step)",
    "scenario_limit": "model.time_limits.scenario (and environment_process.time_limits.scenario)",
    "job_wall_time": "model.time_limits.job_wall_time (only on a machine with a scheduler)",
    "limits": "limits",
    "scenarios": "scenarios",
}
REMOTE_ONLY = ("output_folder", "job_wall_time")  # never asked of a model on this computer
KINDS = {"machine": "picker", "model_location": "folder-picker", "output_folder": "folder-picker",
         "model_recipe": "text", "environment_recipe": "text", "limits": "limits", "scenarios": "scenarios"}


class ModelRecords:
    """The model records file: each model's saved interview answers, by the model's name."""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_RECORDS

    def _read(self):
        """Every record by name. Raises ValueError naming the file if it is not of the records file's shape (it is
        then never overwritten)."""
        if not self.path.is_file():
            return {}
        try:
            content = json.loads(self.path.read_text())
        except ValueError as error:
            raise ValueError(f"the model records file {self.path} is not JSON ({error}): fix or remove it") from None
        records = content.get("model_records", {}) if isinstance(content, dict) else None
        if not isinstance(records, dict):
            raise ValueError(f"the model records file {self.path} must be {{\"model_records\": {{model name: "
                             "record}}: fix or remove it")
        return records

    def get(self, name):
        """The model's record ({} if there is none): its answers and the folders its approved runs added
        ("read_folders"). Raises ValueError if that record is not of a record's shape; another model's broken record
        does not matter here."""
        record = self._read().get(name) or {}
        if not isinstance(record, dict) or not isinstance(record.get("answers", {}), dict) or not all(
                isinstance(answer, dict) for answer in record.get("answers", {}).values()):
            raise ValueError(f"the record of '{name}' in the model records file {self.path} is not a record "
                             "({\"answers\": {field: {\"value\": ...} or {\"agent_decides\": true}}}): fix or remove it")
        return record

    def read_folders(self):
        """{machine: [folder]}: the model locations and output folders of approved runs, kept in the records (a
        broken file or record adds none here; the run interview names it)."""
        try:
            records = self._read()
        except ValueError:
            return {}
        found = {}
        for record in records.values():
            kept = record.get("read_folders") if isinstance(record, dict) else None
            for machine, folders in (kept.items() if isinstance(kept, dict) else ()):
                found.setdefault(machine, []).extend(
                    f for f in (folders if isinstance(folders, list) else ()) if isinstance(f, str) and f.startswith("/")
                    and f not in found[machine])
        return found

    def read_folder_pins(self):
        """{machine: {folder: real path}}: where each kept folder led on its machine when it was allowed."""
        try:
            records = self._read()
        except ValueError:
            return {}
        found = {}
        for record in records.values():
            kept = record.get("read_folder_pins") if isinstance(record, dict) else None
            for machine, pins in (kept.items() if isinstance(kept, dict) else ()):
                for folder, real in (pins.items() if isinstance(pins, dict) else ()):
                    if isinstance(real, str) and real:
                        found.setdefault(machine, {}).setdefault(folder, real)
        return found

    def keep_read_folders(self, name, machine, folders, pins=None):
        """Keep an approved run's model location and output folder in the model's record, with where they led when
        they were allowed (`pins`: {folder: real path})."""
        record = self.get(name)
        kept = dict(record.get("read_folders") or {})
        kept[machine] = list(kept.get(machine) or []) + [f for f in folders
                                                        if isinstance(f, str) and f not in (kept.get(machine) or [])]
        pinned = dict(record.get("read_folder_pins") or {})
        pinned[machine] = dict({f: (pins or {})[f] for f in folders if isinstance(f, str) and (pins or {}).get(f)},
                               **(pinned.get(machine) or {}))
        if not pinned[machine]:
            del pinned[machine]
        self.save(name, dict(record, read_folders=kept, **({"read_folder_pins": pinned} if pinned else {})))

    def save(self, name, record):
        records = self._read()
        records[name] = record
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(self.path.name + ".part")
        partial.write_text(json.dumps({"model_records": records}, indent=2))
        os.replace(partial, self.path)


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _machine(answer, machines):
    """The registered remote machine a machine answer names, or None."""
    value = answer.get("value") if isinstance(answer, dict) else None
    return machines.get(value) if isinstance(value, str) else None


def _here(answer):
    """Whether a machine answer is this computer ({"value": null})."""
    return answer == {"value": None}


def _check_value(name, value, machines, model_type):
    """Raise ValueError if `value` is not a possible answer for field `name`."""
    if name == "machine":
        if value is not None and not (isinstance(value, str) and value in machines):
            raise ValueError(f"'machine' must be a registered remote machine ({', '.join(sorted(machines)) or 'none'}) "
                             "or null for this computer")
    elif name in ("model_location", "output_folder"):
        if not (isinstance(value, str) and value.startswith("/")):
            raise ValueError(f"'{name}' must be an absolute path on its machine")
    elif name in ("model_recipe", "environment_recipe"):
        if value is None and name == "environment_recipe":
            return  # the built-in mock_sim environment adapter
        try:
            check_recipe(value)
        except ValueError as error:
            raise ValueError(f"'{name}': {error}") from None
    elif name in TIME_LIMIT_FIELDS:
        if not _positive(value):
            raise ValueError(f"'{name}' must be a positive number of seconds")
    elif name == "limits":
        if not isinstance(value, dict) or set(value) != set(limit_fields(model_type)):
            raise ValueError(f"'limits' must give {', '.join(limit_fields(model_type))}")
    elif name == "scenarios":
        if value != "all" and not (isinstance(value, list) and value and all(v in model_type.vulnerabilities
                                                                             for v in value)):
            raise ValueError(f"'scenarios' must be \"all\" or a list of {model_type.name}'s vulnerabilities")


def check_answers(form, answers, machines, model_type):
    """The answers to the form's fields, checked: each is {"value": ...} or {"agent_decides": true}.

    Returns them with the record's saved answers. Raises ValueError naming the problem."""
    if not isinstance(answers, dict):
        raise ValueError("'answers' must map each field to {\"value\": ...} or {\"agent_decides\": true}")
    fields = {field["name"]: field for field in form["fields"]}
    extra = set(answers) - set(fields)
    if extra:
        raise ValueError(f"the form did not ask for {', '.join(sorted(extra))}")
    for name, answer in answers.items():
        if not (answer == {"agent_decides": True} or (isinstance(answer, dict) and set(answer) == {"value"})):
            raise ValueError(f"answer '{name}': give {{\"value\": ...}} or tick Let the agent decide")
    checked = dict(form["saved"])
    chosen = _machine(answers.get("machine") or checked.get("machine"), machines)
    here = _here(answers.get("machine") or checked.get("machine"))
    if here:  # a model on this computer: its runs are kept here, and there is no scheduler
        for name in REMOTE_ONLY:
            if name in answers:
                raise ValueError(f"'{name}' is only for a model on a remote machine, not one on this computer")
            checked.pop(name, None)
    for name, field in fields.items():
        answer = answers.get(name)
        if name in REMOTE_ONLY and here:
            continue
        if name == "job_wall_time" and answer is None and chosen is not None and scheduler_of(chosen) == "none":
            continue  # asked of a scheduler only
        if answer == {"agent_decides": True}:
            if not field["agent_may_decide"]:
                raise ValueError(f"'{name}' cannot be left to the agent here: give it")
        elif isinstance(answer, dict) and set(answer) == {"value"}:
            _check_value(name, answer["value"], machines, model_type)
        else:
            raise ValueError(f"answer '{name}': give {{\"value\": ...}} or tick Let the agent decide")
        checked[name] = answer
    environment = (checked.get("environment_recipe") or {}).get("value")
    if checked.get("limits") == {"agent_decides": True} and environment is not None:
        raise ValueError("'limits' cannot be left to the agent with an environment process: it has no reference "
                         "limits to start from, and limits are never guessed; give them")
    return checked


def _dig(request, *keys):
    value = request
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _places(name, request):
    """Where field `name`'s value stands in the request: [(where, value found there)]."""
    if name == "machine":
        return [("model.machine", _dig(request, "model", "machine")),
                ("runtime.machine", _dig(request, "runtime", "machine"))]
    if name in ("model_location", "output_folder", "model_recipe"):
        key = {"model_location": "path", "output_folder": "output_folder", "model_recipe": "launch_recipe"}[name]
        return [(f"model.{key}", _dig(request, "model", key))]
    if name == "environment_recipe":
        return [("environment_process.launch_recipe", _dig(request, "environment_process", "launch_recipe"))]
    if name in TIME_LIMIT_FIELDS:
        key = TIME_LIMIT_FIELDS[name]
        places = [(f"model.time_limits.{key}", _dig(request, "model", "time_limits", key))]
        if key != "job_wall_time" and "environment_process" in request:
            places.append((f"environment_process.time_limits.{key}",
                           _dig(request, "environment_process", "time_limits", key)))
        return places
    return [(name, request.get(name))]


def check_proposal(request, interview):
    """Raise ValueError unless the request carries every answer of the run interview exactly, and a reason in
    metadata.decided for each field left to the agent; limits left to the agent are the reference limits."""
    decide = [name for name, answer in interview["answers"].items() if answer.get("agent_decides")]
    decided = _dig(request, "metadata", "decided")
    decided = decided if isinstance(decided, dict) else {}
    missing = [name for name in decide if not (isinstance(decided.get(name), str) and decided[name].strip())]
    if missing:
        raise ValueError(f"metadata.decided needs a one-line reason for each field the user left to you; missing: "
                         f"{', '.join(missing)}")
    if "limits" in decide and request.get("limits") != interview["reference_limits"]:
        raise ValueError(f"the user left the limits to you: use the environment's reference limits "
                         f"{json.dumps(interview['reference_limits'])} exactly; limits are never guessed")
    if "scenarios" in decide:
        chosen = [entry["vulnerability"] for entry in interview["history"]["propose"]]
        if not chosen:
            raise ValueError("every scenario passed clearly in this model's earlier reports: ask the user which to "
                             "run again, and they give the scenarios in a new run interview")
        if request.get("scenarios") != chosen:
            raise ValueError(f"the user left the scenarios to you: they come from this model's earlier reports only, "
                             f"in this order: {json.dumps(chosen)} (not from the chat)")
    for name, answer in interview["answers"].items():
        if "value" not in answer:
            continue
        for place, found in _places(name, request):
            if found != answer["value"]:
                raise ValueError(f"the run interview's {name} is {json.dumps(answer['value'])}, but the proposal has "
                                 f"{json.dumps(found)} at {place}: use the user's answer exactly")


NARROW_MARGIN = 0.1  # a pass whose STL robustness is under this came within a tenth of a limit
NOT_PASSED = ("fail", "unsafe success", "error")


def model_hash(answers, machines):
    """The model's hash: as a job cached it on its remote machine for its current fingerprint, or of the file itself
    for a model on this computer; else (None, why)."""
    machine = _machine(answers.get("machine"), machines)
    path = (answers.get("model_location") or {}).get("value")
    if _here(answers.get("machine")) and isinstance(path, str):
        try:
            return content_sha256(path), None
        except OSError as error:
            return None, f"the model could not be read: {error.strerror or error}"
    if machine is None or not isinstance(path, str):
        return None, "the model's machine or location is not given yet"
    try:
        found = machine.model_identity(path)
    except ValueError as error:
        return None, f"the model could not be looked at: {error}"
    if found.get("changed"):
        return None, "the model changed since its hash was cached"
    if not found.get("sha256"):
        return None, "the model has not been hashed by a run yet"
    return found["sha256"], None


def _earlier_reports(folder, sha256, model_type):
    """The reports in `folder` (one run folder each) of this model type and model hash, oldest first."""
    found = []
    for path in Path(folder).glob("*/report.json") if folder else ():
        try:
            report = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(report, dict) and report.get("model_type") == model_type
                and (report.get("model") or {}).get("sha256") == sha256):
            found.append((path.stat().st_mtime, path.parent.name, report))
    return [(name, report) for _, name, report in sorted(found, key=lambda item: (item[0], item[1]))]


def scenario_history(folder, sha256, model_type, names, unknown=None):
    """Which scenarios to propose, from earlier reports of this very model (same hash) only, never from the chat.

    In order: last time's failures (its latest result was a fail, unsafe success or error), vulnerabilities never
    run on this model, then narrow passes (a pass whose STL robustness, the normalized margin to the limits, was
    under NARROW_MARGIN, or was not measured). Clear passes are skipped, each with its reason."""
    reports = _earlier_reports(folder, sha256, model_type) if sha256 else []
    latest = {}
    for report_name, report in reports:
        for entry in report.get("scenarios") or []:
            if isinstance(entry, dict) and entry.get("vulnerability") in names:
                latest[entry["vulnerability"]] = (report_name, entry)
    failed, never, narrow, skipped = [], [], [], []
    for name in names:
        if name not in latest:
            never.append({"vulnerability": name, "why": "never run on this model"})
            continue
        report_name, entry = latest[name]
        outcome = entry.get("outcome")
        margin = (entry.get("metrics") or {}).get("stl_robustness")
        if outcome in NOT_PASSED:
            failed.append({"vulnerability": name, "why": f"{outcome} last time (report {report_name})"})
        elif not isinstance(margin, (int, float)) or isinstance(margin, bool):
            narrow.append({"vulnerability": name, "why": f"passed last time (report {report_name}), but its margin to "
                                                         "the limits was not measured, so it is not a clear pass"})
        elif margin < NARROW_MARGIN:
            narrow.append({"vulnerability": name, "why": f"passed narrowly last time (report {report_name}): its margin "
                                                         f"to the limits was {margin:g} of a limit, under {NARROW_MARGIN:g}"})
        else:
            skipped.append({"vulnerability": name, "reason": f"passed clearly last time (report {report_name}): its "
                                                             f"margin to the limits was {margin:g} of a limit, at least "
                                                             f"{NARROW_MARGIN:g}; skipped unless you ask"})
    history = {"model_sha256": sha256, "reports": [name for name, _ in reports],
               "propose": failed + never + narrow, "skipped": skipped}
    if unknown:
        history["note"] = f"no earlier report could be matched ({unknown}): every scenario counts as never run"
    return history


def scheduler_of(machine):
    """The machine's scheduler as its entry or last survey says ("slurm" or "none"), or None if not known yet."""
    return machine.scheduler or (machine.last_survey or {}).get("scheduler")


def candidates(model_type, test_level, environments=None, environment_process=False):
    """The vulnerabilities of this type that can run at this level, in the model type's order."""
    request = {"scenarios": "all", "test_level": test_level}
    if environment_process:
        request["environment_process"] = {}
    return pick_scenarios(model_type, request, environments)[0]


def build_form(form_id, model, model_type, test_level, record, machines, environments=None, ask=()):
    """The form: one field for each answer the record lacks (and each in `ask`, with its saved answer)."""
    saved = dict(record.get("answers") or {})
    folders = {name: machine.allowed_folders() for name, machine in sorted(machines.items())}
    reference = reference_limits(model_type, test_level, environments)
    machine = _machine(saved.get("machine"), machines)
    fields = []
    for name in FIELDS:
        if name in saved and name not in ask:
            continue
        if name in REMOTE_ONLY and _here(saved.get("machine")) and name not in ask:
            continue  # the saved machine is this computer
        if name == "job_wall_time" and machine is not None and scheduler_of(machine) == "none" and name not in ask:
            continue  # the saved machine has no scheduler to ask for it
        field = {"name": name, "label": LABELS[name], "kind": KINDS.get(name, "seconds"), "agent_may_decide": True}
        if name == "machine":
            field["options"] = [{"name": m.name, "scheduler": scheduler_of(m)} for _, m in sorted(machines.items())]
            field["this_computer"] = True  # or null: the model is on this computer
        elif name in ("model_location", "output_folder"):
            field["options"] = folders
        elif name == "job_wall_time":
            field["only_with_scheduler"] = True
        elif name == "limits":
            field["default"] = reference
            field["agent_may_decide"] = reference is not None  # the agent may only start from reference limits
        elif name == "scenarios":
            field["options"] = list(model_type.vulnerabilities)
        if name in saved:
            field["saved"] = saved[name]
        fields.append(field)
    return {"id": form_id, "model": model, "model_type": model_type.name, "test_level": test_level,
            "fields": fields, "saved": {name: answer for name, answer in saved.items() if name not in ask}}
