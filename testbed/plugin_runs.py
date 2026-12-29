"""The role-based website turns selected catalog IDs into test requests on the server."""
import copy
import hashlib
import json
import secrets
import threading
import time

from .adapters import content_sha256
from .agent import ApprovalGate
from .machines import OutsideFolders
from .named_models import planner_weights, remote_identity
from . import plugin_references, plugin_reports, plugin_scenarios
from .plugin_folders import added_sha256
from .plugins import available_test_plugins
from .plugin_presets import check_options, model_mismatch, presets
from .plugin_uploads import attacks as available_attacks
from .plugin_tasks import IncompatibleTask, matching_task, one_run_task, task_request, tasks
from .plugin_ui import RequestError
from .request import simulator_launch


def policy_fields(session, model, simulator):
    registration = session.registered.get(model["id"])
    runtime = "local"
    if registration and "machine" in registration["model"]:
        runtime = {"name": "ssh", "machine": model["machine"], "poll_interval": 1}
    return {
        "model_type": model.get("model_type", "control-policy"),
        "model": registration["model"] if registration else {
            "adapter": "numpy-mlp", "source": model["name"], "sha256": model["sha256"],
            "path": str(session.root / (model["id"] + ".npz"))},
        "test_level": "simulation", "runtime": runtime, "environment": simulator,
        "limits": registration["limits"] if registration else {
            "max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }


def revisions(gate, proposal):
    catalog = available_test_plugins()
    vulnerabilities = gate.model_types[proposal.request["model_type"]].vulnerabilities
    return {entry["plugin"]: added_sha256(catalog, entry["plugin"])
            for name in proposal.picked for entry in vulnerabilities[name]["test_plugins"]}


def selected_ids(selection, key, default):
    plural = key + "s"
    if plural in selection and key in selection:
        raise RequestError(400, "Use one selection per field.")
    names = selection.get(plural, [selection.get(key, default)])
    if (not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names)
            or len(set(names)) != len(names)):
        raise RequestError(400, f"Select distinct named {plural}.")
    return names


def resolved_requests(gate, simulator, model, selection):
    """Resolve the same clean starting conditions for the picker and the proposal."""
    available = presets(gate.environments, model.get("model_type", "control-policy")).get(simulator, {})
    if available:
        missing = set(model.get("required_inputs", ())) - gate.environments[simulator]["capabilities"]
        if missing:
            raise RequestError(400, "Choose a simulator that provides " + ", ".join(sorted(missing)) + ".")
    names = selected_ids(selection, "environment", "default")
    if any(name not in available for name in names):
        raise RequestError(400, "Choose environments from this simulator.")
    chosen = [available[name] for name in names]
    definitions = {item["id"]: item for item in tasks(simulator)}
    requests, pairs = [], []
    task_ids = [] if "one_run_task" in selection and not {"task", "tasks"} & selection.keys() else selected_ids(
        selection, "task", "default")
    if any(key != "default" and key not in definitions for key in task_ids):
        raise RequestError(400, "Choose tasks from this simulator.")
    selected = [definitions.get(key) for key in task_ids]
    if "one_run_task" in selection:
        entry = gate.environments[simulator]
        custom = one_run_task(selection["one_run_task"], simulator, names, entry)
        resolved = matching_task(custom, definitions.values(), available, entry)
        if resolved not in selected:
            selected.append(resolved)
    for task in selected:
        for preset in chosen:
            pair = {"task": task, "preset": preset}
            mismatch = model_mismatch(preset, model.get("joint_count"))
            if mismatch:
                pairs.append(dict(pair, reason=mismatch))
                continue
            try:
                requests.append(task_request(gate, preset, task))
            except IncompatibleTask as exc:
                if "tasks" not in selection and "one_run_task" not in selection:  # Legacy requests must run every selected environment.
                    raise RequestError(400, str(exc)) from exc
                pair["reason"] = str(exc)
            pairs.append(pair)
    return requests, pairs, chosen


def compatible_attacks(gate, simulator, model, selection, requests, reference=None, choices=()):
    family = gate.model_types[model.get("model_type", "control-policy")]
    catalog = available_attacks(gate, simulator, family.name, reference, requests[0].get('scene'))
    attacks, excluded = catalog["available"], catalog["excluded"]
    vulnerabilities = family.vulnerabilities
    groups = selected_ids(selection, "attack_type", None) if "attack_types" in selection else []
    if groups and "attacks" not in selection and "attack" not in selection:
        names = []
    elif (isinstance(selection.get("attacks"), str) and selection["attacks"] in plugin_scenarios.SCOPES
          and "attack" not in selection and not groups):
        names = selection["attacks"]
    else:
        names = selected_ids(selection, "attack", "sensor-offset")
    if not reference:
        reason = ("Remote jobs cannot verify the reference file. Choose a verified reference on a local model."
                  if model.get("machine", "local") != "local" else
                  "No compatible verified reference is available for this model.")
        if choices:
            reason = "Choose a verified reference for this model."
        for name, vulnerability in vulnerabilities.items():
            if vulnerability.get("requires_reference"):
                if name in excluded:
                    excluded[name] = reason
    for name in attacks:
        changed = vulnerabilities[name].get("scenario", {}).get("environment_options", {})
        if not changed:
            continue
        for request in requests:
            options = request["environment_options"][simulator]
            effective = {**options, **changed}
            try:
                check_options(gate.environments[simulator], effective)
            except (ValueError, TypeError, OverflowError):
                reason = "Invalid attack settings for the selected simulator."
            else:
                # An attack cannot set a starting condition left to the simulator by the clean baseline.
                if effective == options:
                    continue
                reason = "Attack settings conflict with the selected task or environment."
            excluded[name] = reason
            break
    attacks = [name for name in attacks if name not in excluded]
    return plugin_scenarios.resolve(family, names, groups, attacks, excluded)


def attack_catalog(simulator, model, selection, references=()):
    gate = ApprovalGate(requester="plugin website")
    requests, pairs, chosen = resolved_requests(gate, simulator, model, selection)
    # With no runnable pair, show environment-level attack choices for editing only.
    settings = requests or [{"environment_options": {simulator: p["options"]}, "scene": p["id"]} for p in chosen]
    choices, reference = plugin_references.choices(references, model, selection, gate.environments[simulator]["capabilities"])
    catalog = compatible_attacks(gate, simulator, model, dict(selection, attacks="all"), settings, reference, choices)
    catalog["attack_types"] = {slug: name for item in catalog["matches"] for slug, name in item["attack_types"].items()}
    catalog["available"] = [m["name"] for m in catalog["matches"] if m["kind"] != "control"]
    catalog["references"] = choices
    if reference:
        catalog["reference"] = reference.summary
    if not requests:
        catalog["blocked"] = pairs
    return catalog


def propose(handler, session):
    session.pending = None
    selection = handler.read_json()
    identity = selection.get("model")
    simulator = selection.get("simulator", "mock-sim")
    if (set(selection) - {"model", "attack", "attacks", "attack_types", "simulator", "environment", "environments", "task", "tasks", "one_run_task", "reference"}
            or not isinstance(simulator, str)):
        return handler.error(400, "Use named selections.")
    model = session.models.get(identity) if isinstance(identity, str) else None
    if not model:
        return handler.error(404, "Select a model from this session.")
    gate = ApprovalGate(requester="plugin website")
    gate.machines = {}
    requests, pairs, chosen = resolved_requests(gate, simulator, model, selection)
    if not requests:
        if all(model_mismatch(pair["preset"], model.get("joint_count")) for pair in pairs):
            raise RequestError(400, pairs[0]["reason"])
        if "one_run_task" in selection:
            raise RequestError(400, pairs[-1]["reason"] + " Choose a compatible task.")
        raise RequestError(400, "Choose at least one compatible task and environment.")
    choices, reference = plugin_references.choices(handler.server.references, model, selection, gate.environments[simulator]["capabilities"])
    catalog = compatible_attacks(gate, simulator, model, selection, requests, reference, choices)
    attacks, excluded = catalog["available"], catalog["excluded"]
    if not attacks:
        return handler.error(400, catalog["no_match"])
    # Legacy exact-name requests require every named scenario to run.
    if excluded and not selection.get("attack_types") and not isinstance(selection.get("attacks"), str):
        return handler.error(400, " ".join(excluded.values()))
    revision = added_sha256(gate.environments, simulator)
    metadata = {"simulator_revision": revision, "scenario_selection": catalog}
    if identity in session.registered:
        spec = session.registered[identity]["model"]
        try:
            weights = None
            if "machine" in spec:
                alias = spec["machine"]
                machine = gate.machines[alias] = copy.deepcopy(handler.server.machines[alias])
                fingerprint, sha256 = remote_identity(machine, spec)
                machine.scheduler = machine.scheduler_now()
                if machine.scheduler is None:
                    raise ValueError("The scheduler could not be checked.")
                model = dict(model, fingerprint=fingerprint, scheduler=machine.scheduler)
                if machine.scheduler == "slurm":
                    model["resources"] = spec["launch_recipe"].get("resources") or {}
                metadata["registered_fingerprint"] = fingerprint
            else:
                sha256 = content_sha256(spec["path"])
                weights = planner_weights(spec)
        except OutsideFolders:
            return handler.error(409, f"Check the permitted folders for {model['name']} on {model['machine']}.")
        except (KeyError, OSError, ValueError):
            advice = "Check the connection and prepare" if "machine" in spec else "Prepare"
            return handler.error(409, f"{advice} {model['name']} on {model['machine']} and try again.")
        model = dict(model, sha256=sha256, adapter=spec.get("adapter", "model-process"))
        if weights:
            model["weights_sha256"] = metadata["weights_sha256"] = weights
        if "time_limits" in spec:
            model["time_limits"] = spec["time_limits"]
        metadata.update(registered_model=model["name"], registered_sha256=model["sha256"])
    vulnerabilities = gate.model_types[model.get("model_type", "control-policy")].vulnerabilities
    if reference and any(vulnerabilities[name].get("requires_reference") for name in attacks):
        if model["sha256"] != reference.for_sha256:
            raise RequestError(409, "The model changed. Review a fresh proposal.")
        metadata["reference"] = reference.summary
    if ("reference" not in selection and handler.server.references
            and (isinstance(selection.get("attacks"), str) or catalog["selectors"]["attack_types"] or "reference" in metadata)):
        metadata["reference_choices"] = choices
    proposals = []
    for request in requests:
        request.update(policy_fields(session, model, simulator))
        request["metadata"].update(metadata)
        if "reference" in metadata:
            request["reference"] = reference.request()
        request["scenarios"] = attacks
        request["metadata"]["reasons"] = {name: "Selected on the plugin website." for name in attacks}
        proposal = gate.propose(request)
        if list(proposal.picked) != attacks:
            return handler.error(400, "Choose compatible attacks.")
        proposals.append(proposal)
    versions = revisions(gate, proposal)
    ticket = secrets.token_hex(16)
    contents = json.dumps([[part.digest for part in proposals], versions, model, pairs], sort_keys=True)
    digest = hashlib.sha256(contents.encode()).hexdigest()
    session.pending = ticket, digest, gate, proposals, model, versions, pairs, selection
    handler.send(200, {"id": ticket, "digest": digest, "model": model, "reference": metadata.get("reference"),
                       "task": pairs[0]["task"], "pairs": pairs, "environment": simulator,
                       "preset": chosen[0], "presets": chosen,
                       "assumptions": catalog["assumptions"], "attack_types": catalog["attack_types"],
                       "selectors": catalog["selectors"], "matches": catalog["matches"], "counts": catalog["counts"],
                       "scenarios": attacks, "excluded": excluded, "plugins": versions, "simulator_revision": revision,
                       "launch": simulator_launch(proposal.request, gate.environments),
                       "limits": proposal.request["limits"], "thresholds": proposal.request["thresholds"]})


def approve(handler, session):
    approval = handler.read_json()
    if not session.pending:
        return handler.error(409, "Review the proposal first.")
    ticket, digest, gate, proposals, model, versions, pairs, selection = session.pending
    if approval != {"id": ticket, "digest": digest}:
        return handler.error(409, "The proposal has changed. Review it again.")
    session.pending = None
    first = proposals[0].request
    simulator = first["metadata"]["preset"]["simulator"]
    try:
        current = presets(gate.environments, first["model_type"])[simulator]
        current_tasks = {item["id"]: item for item in tasks(simulator)}
        def task_unchanged(task):
            if task is None:
                return True
            if task["kind"] == "one-run":
                return matching_task(task, current_tasks.values(), current, gate.environments[simulator]) == task
            return current_tasks.get(task["id"]) == task

        unchanged = (added_sha256(gate.environments, simulator) == first["metadata"]["simulator_revision"]
                     and all(current.get(pair["preset"]["id"]) == pair["preset"]
                             and task_unchanged(pair["task"])
                             for pair in pairs)
                     and revisions(gate, proposals[0]) == versions)
        if unchanged:
            fresh = ApprovalGate(requester="plugin website")
            choices, reference = plugin_references.choices(handler.server.references, model, selection,
                                                          fresh.environments[simulator]["capabilities"])
            checked = compatible_attacks(fresh, simulator, model, selection, [p.request for p in proposals],
                                         reference, choices)
            unchanged = checked == first["metadata"]["scenario_selection"]
        if unchanged and "reference_choices" in first["metadata"]:
            choices, _ = plugin_references.choices(handler.server.references, model, {},
                                                   gate.environments[simulator]["capabilities"])
            unchanged = choices == first["metadata"]["reference_choices"]
        if unchanged and "reference" in first:
            unchanged = local_model_matches(first["reference"]["model"], first["metadata"]["reference"])
        if unchanged and "fingerprint" in model:
            machine = handler.server.machines[model["machine"]]
            current_id, sha = remote_identity(machine, first["model"])
            unchanged = (current_id == model["fingerprint"] and (not model["sha256"] or sha == model["sha256"])
                         and machine.scheduler_now() == model["scheduler"])
        if unchanged and "weights_sha256" in model:
            unchanged = planner_weights(first["model"]) == model["weights_sha256"]
    except (OSError, ValueError, KeyError, RequestError):
        unchanged = False
    if not unchanged:
        return handler.error(409, "The approved selection changed. Review a fresh proposal.")
    children = []
    for proposal in proposals:
        preset = proposal.request["metadata"]["preset"]
        if gate.approve(proposal.id, proposal.digest)["sha256"] != model["sha256"]:
            return handler.error(409, "The approved selection changed. Review a fresh proposal.")
        children.append({"status": "queued", "simulator": simulator, "preset": preset,
                         "task": proposal.request["metadata"].get("task_definition"),
                         "scenarios": list(proposal.picked)})
    session.runs[ticket] = {"status": "starting", "simulator": simulator, "preset": children[0]["preset"],
                            "model": model, "task": children[0]["task"], "pairs": pairs, "results": children}
    cancel = session.cancellations[ticket] = threading.Event()
    threading.Thread(target=run, args=(session, ticket, gate, proposals, model, cancel), daemon=True).start()
    handler.send(202, {"id": ticket})


def cancel_run(handler, session, ticket):
    if ticket not in session.runs:
        return handler.error(404, "No such run in this session.")
    if ticket not in session.cancellations:
        return handler.error(409, "This run has already finished.")
    session.cancellations[ticket].set()
    session.runs[ticket]["status"] = "cancelling"
    handler.send(202, {"id": ticket})


def local_model_matches(spec, approved):
    try:
        return (content_sha256(spec["path"]) == approved["sha256"]
                and planner_weights(spec) == approved.get("weights_sha256"))
    except (OSError, KeyError, ValueError):
        return False


def run(session, ticket, gate, proposals, model, cancel):
    state = session.runs[ticket]
    root = session.root / ticket
    # Expiration must interrupt even a blocked launch when the browser has gone away.
    expiry = threading.Timer(session.expires - time.monotonic(), cancel.set)
    expiry.daemon = True
    expiry.start()
    for index, (proposal, child) in enumerate(zip(proposals, state["results"]), 1):
        with session.lock:
            if time.monotonic() >= session.expires:
                cancel.set()
            if cancel.is_set():
                child["status"] = "cancelled" if index == 1 else "skipped"
                continue
            state.update(status="starting", task=child["task"], preset=child["preset"])
            state.pop("finished", None)
            state.pop("stage", None)
            child["status"] = "starting"

        local = "fingerprint" not in model
        scenarios = iter(["baseline", *child["scenarios"]])

        def progress(kind, data):
            with session.lock:
                if cancel.is_set():
                    return
                if kind == "started" and local:
                    child["current_scenario"] = next(scenarios, None)
                elif kind == "stage" and data.get("stage") in ("uploading", "queued", "starting", "scenario", "copying back"):
                    state["stage"] = child["stage"] = data["stage"]
                    if data["stage"] == "scenario":
                        state["status"] = child["status"] = "running"
                        child["current_scenario"] = data["name"]
                    else:
                        child.pop("current_scenario", None)
                elif kind == "scenario":
                    for part in (state, child):
                        part.update(status="running", finished=data["vulnerability"])
                    if local:
                        child["current_scenario"] = next(scenarios, None)

        folder = root if len(proposals) == 1 else root / f"{index:02}"
        changed = dict(status="failed", error="The model or its weights changed or became unavailable. Review again.")
        request = proposal.request
        if local and (not local_model_matches(request["model"], model)
                      or "reference" in request and not local_model_matches(
                          request["reference"]["model"], request["metadata"]["reference"])):
            with session.lock:
                child.update(changed)
            continue
        try:
            report = gate.run(proposal.id, output_dir=folder, cancel=cancel, progress=progress)
            if local and report["model"].get("sha256") != model["sha256"]:
                result = changed
            elif not local and not report["model"].get("sha256"):
                result = dict(status="failed", error=f"Cannot verify {model['name']} on {model['machine']}. "
                              "Check the connection and model files, then review again.")
            elif failure := next((e for e in [report["baseline"], *report["scenarios"]] if e.get("startup_failed")), None):
                program = "model" if failure.get("startup_role") in ("model", "reference") else "simulator"
                result = dict(status="failed", error=f"The {program} could not start. Check its launch command and dependencies.")
            else:
                result = plugin_reports.results(report, model, proposal, f"/api/runs/{ticket}/{index}")
        except Exception:
            result = dict(status="failed", error="The approved test could not finish.")
        with session.lock:
            child.pop("current_scenario", None)
            child.update({"status": "cancelled"} if cancel.is_set() else result)
    expiry.cancel()
    with session.lock:
        session.cancellations.pop(ticket, None)
        if len(proposals) == 1:
            state.update(state["results"][0])
        elif cancel.is_set():
            state["status"] = "cancelled"
        else:
            count = sum(part["status"] == "complete" for part in state["results"])
            state["status"] = "complete" if count == len(proposals) else "partial" if count else "failed"
            if not count:
                state["error"] = "No environment could finish."


def run_status(handler, session, ticket):
    key, _, suffix = ticket.partition("/")
    run = session.runs.get(key)
    if run is None:
        return handler.error(404, "No such run in this session.")
    if key == ticket:
        return handler.send(200, run)
    for index, child in enumerate(run["results"], 1):
        if suffix.startswith(f"{index}/") and child.get("report"):
            folder = session.root / key
            if len(run["results"]) > 1:
                folder /= f"{index:02}"
            return plugin_reports.serve(handler, folder, child)
    return handler.error(404, "No such result.")
