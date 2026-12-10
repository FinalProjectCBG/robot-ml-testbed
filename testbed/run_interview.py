"""The run interview: the form the chat agent shows when the user asks for a run on a model.

The form asks only for what the model record lacks: the remote machine, the model location and
the output folder (pickers from the registered machines and their folders), the model's and the
environment process's launch recipes (editable text), the four time limits (job wall time only
with a scheduler), the limits (starting from the environment's reference limits) and the
scenarios. Each field is either a value from the user or "let the agent decide".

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

from .processes import check_recipe
from .request import limit_fields, pick_scenarios, reference_limits

DEFAULT_RECORDS = Path.home() / ".config" / "robot-testbed" / "model-records.json"
FIELDS = ("machine", "model_location", "output_folder", "model_recipe", "environment_recipe",
          "start_up_limit", "step_limit", "scenario_limit", "job_wall_time", "limits", "scenarios")
TIME_LIMIT_FIELDS = {"start_up_limit": "start_up", "step_limit": "step", "scenario_limit": "scenario",
                     "job_wall_time": "job_wall_time"}
LABELS = {
    "machine": "Remote machine",
    "model_location": "Model location",
    "output_folder": "Output folder",
    "model_recipe": "Model launch recipe",
    "environment_recipe": "Environment launch recipe (empty: the built-in simulator)",
    "start_up_limit": "Start-up limit (s)",
    "step_limit": "Step limit (s)",
    "scenario_limit": "Scenario limit (s)",
    "job_wall_time": "Job wall time (s, with a scheduler)",
    "limits": "Limits",
    "scenarios": "Scenarios",
}
# Where each answer goes in the request (told to the agent, and checked on its proposal).
WHERE = {
    "machine": "model.machine and runtime {\"name\": \"ssh\", \"machine\": ...}",
    "model_location": "model.path",
    "output_folder": "model.output_folder",
    "model_recipe": "model.launch_recipe",
    "environment_recipe": "environment_process.launch_recipe (null: no environment_process, the built-in simulator)",
    "start_up_limit": "model.time_limits.start_up (and environment_process.time_limits.start_up)",
    "step_limit": "model.time_limits.step (and environment_process.time_limits.step)",
    "scenario_limit": "model.time_limits.scenario (and environment_process.time_limits.scenario)",
    "job_wall_time": "model.time_limits.job_wall_time (only on a machine with a scheduler)",
    "limits": "limits",
    "scenarios": "scenarios",
}
KINDS = {"machine": "picker", "model_location": "folder-picker", "output_folder": "folder-picker",
         "model_recipe": "text", "environment_recipe": "text", "limits": "limits", "scenarios": "scenarios"}


class ModelRecords:
    """The model records file: each model's saved interview answers, by the model's name."""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_RECORDS

    def _read(self):
        if not self.path.is_file():
            return {}
        records = json.loads(self.path.read_text()).get("model_records", {})
        return records if isinstance(records, dict) else {}

    def get(self, name):
        return self._read().get(name) or {}

    def save(self, name, record):
        records = self._read()
        records[name] = record
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(self.path.name + ".part")
        partial.write_text(json.dumps({"model_records": records}, indent=2))
        os.replace(partial, self.path)


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _check_value(name, value, machines, model_type):
    """Raise ValueError if `value` is not a possible answer for field `name`."""
    if name == "machine":
        if value not in machines:
            raise ValueError(f"'machine' must be a registered remote machine ({', '.join(sorted(machines))})")
    elif name in ("model_location", "output_folder"):
        if not (isinstance(value, str) and value.startswith("/")):
            raise ValueError(f"'{name}' must be an absolute path on the remote machine")
    elif name in ("model_recipe", "environment_recipe"):
        if value is None and name == "environment_recipe":
            return  # the built-in simulator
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
    checked = dict(form["saved"])
    for name, field in fields.items():
        answer = answers.get(name)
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
    for name, answer in interview["answers"].items():
        if "value" not in answer:
            continue
        for place, found in _places(name, request):
            if found != answer["value"]:
                raise ValueError(f"the run interview's {name} is {json.dumps(answer['value'])}, but the proposal has "
                                 f"{json.dumps(found)} at {place}: use the user's answer exactly")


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
    fields = []
    for name in FIELDS:
        if name in saved and name not in ask:
            continue
        field = {"name": name, "label": LABELS[name], "kind": KINDS.get(name, "seconds"), "agent_may_decide": True}
        if name == "machine":
            field["options"] = [{"name": m.name, "scheduler": scheduler_of(m)} for _, m in sorted(machines.items())]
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
