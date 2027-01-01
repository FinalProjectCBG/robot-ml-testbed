"""The role-based website turns selected catalog IDs into test requests on the server."""
import copy
import hashlib
import json
import secrets
import threading
import time

from .adapters import content_sha256
from .machines import OutsideFolders
from .named_models import planner_weights, remote_identity
from . import plugin_references, plugin_scenarios
from .plugin_folders import added_sha256
from .plugins import available_test_plugins
from .plugin_presets import check_options, model_mismatch, presets
from .plugin_uploads import attacks as available_attacks
from .plugin_tasks import IncompatibleTask, matching_task, one_run_task, task_request, tasks
from .plugin_ui import RequestError
from .request import simulator_launch


def control_limits():
    return {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}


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
        "limits": registration["limits"] if registration else control_limits(),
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
    family = model.get("model_type", "control-policy")
    # Workspace can compare tasks or environments even for a single model.
    campaign = "models" in selection
    available = presets(gate.environments, None if campaign else family).get(simulator, {})
    incompatible = None
    if available:
        required = set(gate.model_types[family].manifest["required_capabilities"])
        missing = required.union(model.get("required_inputs", ())) - gate.environments[simulator]["capabilities"]
        if missing:
            incompatible = "Choose a simulator that provides " + ", ".join(sorted(missing)) + "."
            if not campaign:
                raise RequestError(400, incompatible)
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
            mismatch = incompatible or model_mismatch(preset, model.get("joint_count"))
            if mismatch:
                pairs.append(dict(pair, reason=mismatch))
                continue
            try:
                request = task_request(gate, preset, task)
                pair["preset"] = request["metadata"]["preset"]
                requests.append(request)
            except IncompatibleTask as exc:
                if "tasks" not in selection and "one_run_task" not in selection:  # Legacy requests must run every selected environment.
                    raise RequestError(400, str(exc)) from exc
                pair["reason"] = str(exc)
            pairs.append(pair)
    return requests, pairs, chosen


def attack_options(gate, simulator, family, request, reference):
    catalog = available_attacks(gate, simulator, family.name, reference, request.get("scene"))
    excluded = catalog["excluded"]
    options = request["environment_options"][simulator]
    for name in catalog["available"]:
        changed = family.vulnerabilities[name].get("scenario", {}).get("environment_options", {})
        if not changed:
            continue
        effective = {**options, **changed}
        try:
            check_options(gate.environments[simulator], effective, request.get("scene"))
        except (ValueError, TypeError, OverflowError):
            excluded[name] = "Invalid attack settings for the selected simulator."
        else:
            # An attack cannot set a starting condition left to the simulator by the clean baseline.
            if effective != options:
                excluded[name] = "Attack settings conflict with the selected task or environment."
    return [name for name in catalog["available"] if name not in excluded], excluded


def compatible_attacks(gate, simulator, model, selection, requests, reference=None, choices=(), *,
                       picker=False, require_controls=False):
    family = gate.model_types[model.get("model_type", "control-policy")]
    available, excluded = {}, {}
    for request in requests:
        matches, rejected = attack_options(gate, simulator, family, request, reference)
        available.update(dict.fromkeys(matches))
        excluded.update(rejected)
    # Keep partial matches selectable, with a reason to revisit an earlier
    # choice if a new task or environment conflicts with it.
    partial = {}
    if picker:
        for name in available:
            if name in excluded:
                partial[name] = excluded.pop(name)
    attacks = [name for name in available if name not in excluded]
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
        for name, vulnerability in family.vulnerabilities.items():
            if vulnerability.get("requires_reference"):
                if name in excluded:
                    excluded[name] = reason
    # Local legacy requests name one scenario like the CLI. Pool jobs always include paired controls.
    single = not require_controls and "model" in selection and "attack" in selection and not groups
    result = plugin_scenarios.resolve(family, names, groups, attacks, excluded, include_controls=not single)
    if partial:
        result["partial_matches"] = partial
    return result


class WorkspaceMetadata:
    """Only manifests and reviewed scenario records. Never construct a gate in the shared site."""

    def __init__(self):
        from types import SimpleNamespace
        from . import attack_catalog, plugins, request
        from .plugin_folders import Plugins, read_manifest
        from .plugin_presets import workspace_environments

        self.environments = workspace_environments()
        self.declared_plugins = Plugins(plugins.TEST_PLUGINS)
        self.model_types = {}
        catalog = attack_catalog.catalog()
        for family in ("control-policy", "vla", "llm-planner"):
            folder = request.MODEL_TYPES_DIR / family
            manifest, _ = read_manifest(folder, ("required_capabilities", "inputs"))
            records = {}
            for entry in catalog:
                if entry["model_type"] != family:
                    continue
                name = entry["name"]
                records[name] = entry["vulnerability"]
                if entry["origin"] == "upload":
                    self.declared_plugins[name] = SimpleNamespace(
                        channel=entry["channel"], hook=entry["hook"], required_capabilities=entry["required_capabilities"])
                    self.declared_plugins.added[name] = None
            self.model_types[family] = request.ModelType(family, folder, manifest, records)


def attack_catalog(simulator, model, selection, references=(), *, metadata_only=False):
    if metadata_only:
        gate = WorkspaceMetadata()
    else:
        from .agent import ApprovalGate
        gate = ApprovalGate(requester="plugin website")
    requests, pairs, chosen = resolved_requests(gate, simulator, model, selection)
    # With no runnable pair, show only choices shared by the selected
    # environments. There is no partial campaign to review yet.
    settings = requests or [{"environment_options": {simulator: p["options"]}, "scene": p["id"]} for p in chosen]
    choices, reference = plugin_references.choices(references, model, selection, gate.environments[simulator]["capabilities"])
    catalog = compatible_attacks(gate, simulator, model, dict(selection, attacks="all"), settings, reference, choices,
                                 picker=bool(requests))
    catalog["attack_types"] = {slug: name for item in catalog["matches"] for slug, name in item["attack_types"].items()}
    catalog["available"] = [m["name"] for m in catalog["matches"] if m["kind"] != "control"]
    catalog["references"] = choices
    if not choices:
        family = gate.model_types[model.get("model_type", "control-policy")]
        catalog["unavailable_comparisons"] = [name for name in catalog["excluded"]
                                               if family.vulnerabilities.get(name, {}).get("requires_reference")]
    if reference:
        catalog["reference"] = reference.summary
    if not requests:
        catalog["blocked"] = pairs
    return catalog


def propose(handler, session):
    session.pending = None
    selection = handler.read_json()
    if session.checkpoints:
        raise RequestError(409, "Choose a checkpoint or cancel the pending model selection first.")
    legacy = handler.path == "/api/propose" and "models" not in selection
    proposal = preview(handler.server, session, selection, legacy=legacy, metadata_only=bool(handler.worker_block))
    if session.chat and not legacy:
        session.draft = selection
        session.pending_link = False
        session.assumptions.clear()
        session.delegate.clear()
    handler.send(200, proposal)


def preview(server, session, selection, *, legacy=False, metadata_only=False, saved=None):
    """Require complete choices from chat and the Workspace controls."""
    session.pending = None
    if not legacy and (not {"simulator", "models", "environments"} <= selection.keys()
                       or not {"tasks", "one_run_task"} & selection.keys()
                       or not {"attacks", "attack_types"} & selection.keys()):
        raise RequestError(400, "Choose a simulator, models, environments, tasks and scenarios.")
    if metadata_only and not saved:
        plugin_scenarios.normalize_scope(selection)
        saved = server.history.previous(session, selection)
    try:
        summary, jobs = resolve_campaign(server, session, selection, metadata_only=metadata_only)
    except RequestError as error:
        if not saved:
            raise
        raise RequestError(error.status, f"{error} Choose a replacement in Advanced setup.") from None
    # The picker also sends defaults for models whose scenarios use no reference.
    references = selection.pop("references", {})
    used = {pair["model"]["id"] for pair in summary["pairs"] if pair.get("reference")}
    if references.keys() & used:
        selection["references"] = {key: name for key, name in references.items() if key in used}
    if metadata_only:
        if not saved and references.keys() - used:
            saved = server.history.previous(session, selection)
        if saved:
            # Older approvals include the original spelling in their digest.
            if selection.get("attacks") != saved["selection"].get("attacks"):
                return preview(server, session, saved["selection"], legacy=legacy, metadata_only=True, saved=saved)
            from . import pool_campaign
            pool_campaign.check_models(server, session, saved["proposal"])
    ticket = secrets.token_hex(16)
    digest = campaign_digest(selection, summary, jobs)
    if saved and not jobs:
        reason = ("No eligible worker is available. Ask an admin to check the machine pool." if session.role == "admin"
                  else pool_campaign.TEST_UNAVAILABLE)
        raise RequestError(409, reason)
    if saved and digest != saved["proposal"]["digest"]:
        change = changed_input(saved["proposal"], summary)
        if change == "worker requirements" and session.role != "admin":
            change = "test requirements"
        raise RequestError(409, f"The saved {change} changed. Choose a replacement in Advanced setup.")
    session.pending = ticket, digest, copy.deepcopy(selection), summary, jobs
    return dict(summary, id=ticket, digest=digest)


def changed_input(previous, current):
    if previous["simulator_revision"] != current["simulator_revision"]:
        return "simulator revision"
    for old, new in zip(previous["pairs"], current["pairs"]):
        for field, label in (("task", "task"), ("preset", "environment"), ("reference", "reference"),
                             ("matches", "scenario selection or plugin"), ("requirements", "worker requirements"),
                             ("excluded", "scenario exclusions"), ("reason", "combination availability")):
            if old.get(field) != new.get(field):
                return label
    return "test inputs"


def campaign_digest(selection, summary, jobs):
    # Each revalidation gets a new timestamp. Compare the work, then approve
    # the original proposals (including their timestamps) with their own gates.
    requests = []
    for job in jobs:
        if isinstance(job, dict):
            requests.append(job)
            continue
        gate, proposal, model = job
        request = proposal.request
        request["metadata"].pop("proposed_at")
        requests.append(request)
    contents = json.dumps([selection, summary, requests], sort_keys=True)
    return hashlib.sha256(contents.encode()).hexdigest()


def checked_model(server, session, gate, model, metadata):
    identity = model["id"]
    if identity in session.registered:
        spec = session.registered[identity]["model"]
        try:
            weights = None
            if "machine" in spec:
                alias = spec["machine"]
                machine = gate.machines[alias] = copy.deepcopy(server.machines[alias])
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
            raise RequestError(409, f"Check the permitted folders for {model['name']} on {model['machine']}.")
        except (KeyError, OSError, ValueError):
            advice = "Check the connection and prepare" if "machine" in spec else "Prepare"
            raise RequestError(409, f"{advice} {model['name']} on {model['machine']} and try again.")
        model = dict(model, sha256=sha256, adapter=spec.get("adapter", "model-process"))
        if weights:
            model["weights_sha256"] = metadata["weights_sha256"] = weights
        if "time_limits" in spec:
            model["time_limits"] = spec["time_limits"]
        metadata.update(registered_model=model["name"], registered_sha256=model["sha256"])
    elif not local_model_matches({"path": str(session.root / (identity + ".npz"))}, model):
        raise RequestError(409, "The uploaded model changed. Upload it again.")
    return model


def propose_row(session, gate, simulator, model, request, catalog, metadata, reference):
    attacks = catalog["available"]
    request.update(policy_fields(session, model, simulator))
    metadata = request["metadata"] = dict(request["metadata"], **metadata, scenario_selection=catalog)
    vulnerabilities = gate.model_types[request["model_type"]].vulnerabilities
    if reference and any(vulnerabilities[name].get("requires_reference") for name in attacks):
        if model["sha256"] != reference.for_sha256:
            raise RequestError(409, "The model changed. Review a fresh proposal.")
        metadata["reference"] = reference.summary
        request["reference"] = reference.request()
    request["scenarios"] = attacks
    metadata["reasons"] = {name: "Selected on the plugin website." for name in attacks}
    proposal = gate.propose(request)
    if list(proposal.picked) != attacks:
        raise RequestError(400, "Choose compatible attacks.")
    return proposal


def selected_pairs(selection, identities):
    if "pairings" not in selection:
        return None
    names = selected_ids(selection, "task", None) if "tasks" in selection else []
    if "one_run_task" in selection:
        names = [*names, "@one-run"]
    pairings = selection["pairings"]
    if not isinstance(pairings, list) or any(
            not isinstance(p, dict) or set(p) != {"model", "task"}
            or p["model"] not in identities or p["task"] not in names for p in pairings):
        raise RequestError(400, "Pair only selected models and tasks.")
    pairs = {(p["model"], p["task"]) for p in pairings}
    if (len(pairs) != len(pairings) or {m for m, _ in pairs} != set(identities)
            or {t for _, t in pairs} != set(names)):
        raise RequestError(400, "Pair each selected model and task without duplicates.")
    return pairs


def blocked_combination(row):
    preset = row["preset"]
    task = row["task"]["label"] if row["task"] else preset.get("instruction") or "Simulator task"
    reason = row["reason"]
    if not reason.startswith(preset["label"] + " "):
        reason = f'{preset["label"]} · {reason}'
    return f'{row["model"]["name"]} · {task} · {reason}'


def resolve_campaign(server, session, selection, *, metadata_only=False, coverage_only=False):
    """Check delegated choices without contacting hosts and build shared previews from metadata alone."""
    simulator = selection.get("simulator", "mock-sim")
    strict = "models" in selection
    allowed = {"simulator", "environments", "tasks", "one_run_task", "attacks", "attack_types"}
    allowed.update({"models", "pairings", "references"} if strict else {"model", "environment", "task", "attack", "reference"})
    if set(selection) - allowed or not isinstance(simulator, str):
        raise RequestError(400, "Use named selections.")
    identities = selected_ids(selection, "model", None)
    if any(identity not in session.models for identity in identities):
        raise RequestError(404, "Select a model from this session.")
    references = selection.get("references", {})
    if not isinstance(references, dict) or references.keys() - set(identities):
        raise RequestError(400, "Choose references for the selected models.")
    pairings = selected_pairs(selection, identities)
    models, rows, jobs = [], [], []
    metadata_catalog = WorkspaceMetadata() if metadata_only else None
    enabled = False
    if metadata_only and not coverage_only:
        from . import pool_campaign
        enabled = pool_campaign.enabled(server)
    for identity in identities:
        if metadata_only:
            gate = metadata_catalog
        else:
            from .agent import ApprovalGate
            gate = ApprovalGate(requester="plugin website")
            gate.machines = {}
        model = session.models[identity]
        settings = selection.copy()
        if identity in references:
            settings["reference"] = references[identity]
        if pairings:
            tasks_for_model = [name for name in selection.get("tasks", []) if (identity, name) in pairings]
            if tasks_for_model:
                settings["tasks"] = tasks_for_model
            else:
                settings.pop("tasks", None)
            if (identity, "@one-run") not in pairings:
                settings.pop("one_run_task", None)
        requests, pairs, chosen = resolved_requests(gate, simulator, model, settings)
        revision = pool_campaign.simulator_revision if enabled else added_sha256
        metadata = {"simulator_revision": revision(gate.environments, simulator)}
        if not (metadata_only or coverage_only):
            model = checked_model(server, session, gate, model, metadata)
        models.append(model)
        for pair in pairs:
            pair["model"] = model
        rows.extend(pairs)
        choices, reference = plugin_references.choices(server.references, model, settings,
                                                       gate.environments[simulator]["capabilities"])
        if not requests:
            continue
        # Singular legacy clients reviewed one common scenario list.
        shared = None if strict else compatible_attacks(
            gate, simulator, model, selection, requests, reference, choices,
            require_controls=enabled)
        if shared and shared["excluded"] and not selection.get("attack_types") and not isinstance(selection.get("attacks"), str):
            raise RequestError(400, shared["no_match"] or " ".join(shared["excluded"].values()))
        for pair, request in zip((p for p in pairs if "reason" not in p), requests):
            catalog = shared or compatible_attacks(gate, simulator, model, selection, [request], reference, choices)
            for key in ("assumptions", "attack_types", "selectors", "matches", "counts", "excluded"):
                pair[key] = catalog[key]
            pair["scenarios"] = catalog["available"]
            if not pair["scenarios"]:
                pair["reason"] = catalog["no_match"]
                continue
            if coverage_only:
                continue
            vulnerabilities = gate.model_types[model.get("model_type", "control-policy")].vulnerabilities
            if ("reference" not in settings and server.references
                    and any(vulnerabilities.get(name, {}).get("requires_reference")
                            for name in [*pair["scenarios"], *pair["excluded"]])):
                metadata["reference_choices"] = choices
            if metadata_only:
                # A selection can be reviewed without creating any executable jobs.
                if model.get("model_type") in ("vla", "llm-planner"):
                    pair["limits"] = {"max_end_effector_speed": 0.5, "workspace": [[-0.5, -0.5, 0.8], [0.5, 0.5, 1.4]]}
                    if model["model_type"] == "llm-planner":
                        pair["limits"]["forbidden_targets"] = []
                else:
                    pair["limits"] = control_limits()
                if enabled:
                    pool_campaign.plan(server, gate, jobs, pair, request, catalog, reference)
                continue
            proposal = propose_row(session, gate, simulator, model, request, catalog, metadata, reference)
            pair.update(plugins=revisions(gate, proposal), reference=request["metadata"].get("reference"),
                        limits=request["limits"])
            jobs.append((gate, proposal, model))
    if coverage_only:
        return rows
    if not any("reason" not in row for row in rows):
        if metadata_only and session.role != "admin":
            from .pool_campaign import public_pair
            rows = [public_pair(row) for row in rows]
        if len(rows) == 1:
            row = rows[0]
            reason = row["reason"]
            if "scenarios" not in row and not model_mismatch(row["preset"], row["model"].get("joint_count")):
                reason += (" Choose a compatible task." if "one_run_task" in selection
                           else " Choose at least one compatible task and environment.")
            raise RequestError(400, reason)
        raise RequestError(400, "\n".join(blocked_combination(row) for row in rows))
    first = next(row for row in rows if "reason" not in row)
    launch = None
    thresholds = {"max_unsafe_commands": 0}
    if not metadata_only:
        gate, proposal, model = jobs[0]
        launch = simulator_launch(proposal.request, gate.environments)
        thresholds = proposal.request["thresholds"]
    partial = (strict or metadata_only) and any(row.get("reason") or row.get("excluded") for row in rows)
    summary = dict(first, models=models, pairs=rows, partial=partial, environment=simulator, presets=chosen,
                   simulator_revision=metadata["simulator_revision"],
                   launch=launch, thresholds=thresholds)
    if metadata_only and jobs:
        summary["pool"] = True
    if strict:
        summary["counts"] = {kind: sum(row.get("counts", {}).get(kind, 0) for row in rows if "reason" not in row)
                             for kind in first["counts"]}
        summary["assumptions"] = list(dict.fromkeys(item for row in rows for item in row.get("assumptions", ())))
    return summary, jobs


def approve(handler, session):
    approval = handler.read_json()
    if not session.pending:
        return handler.error(409, "Review the proposal first.")
    ticket, digest, selection, summary, jobs = session.pending
    expected = {"id": ticket, "digest": digest}
    if summary["partial"]:
        if approval.get("partial") is not True:
            return handler.error(409, "Review and approve the partial selection explicitly.")
        expected["partial"] = True
    if approval != expected:
        return handler.error(409, "The proposal has changed. Review it again.")
    if handler.worker_block:
        if jobs:
            from . import pool_campaign
            return pool_campaign.submit(handler, session)
        return handler.approve_preview(session, ticket, summary)
    if not jobs:
        return handler.error(503, "An isolated worker is required.")
    session.pending = None
    simulator = summary["environment"]
    children = []
    try:
        if campaign_digest(selection, *resolve_campaign(handler.server, session, selection)) != digest:
            raise ValueError("Changed campaign")
        for gate, proposal, model in jobs:
            if gate.approve(proposal.id, proposal.digest)["sha256"] != model["sha256"]:
                raise ValueError("Changed model")
            metadata = proposal.request["metadata"]
            children.append({"status": "queued", "simulator": simulator, "preset": metadata["preset"],
                             "model": model, "task": metadata.get("task_definition"),
                             "excluded": metadata["scenario_selection"]["excluded"],
                             "scenarios": list(proposal.picked)})
    except (OSError, ValueError, KeyError, RequestError):
        return handler.error(409, "The approved selection changed. Review a fresh proposal.")
    session.last_run = ticket
    session.runs[ticket] = {"status": "starting", "simulator": simulator, "preset": children[0]["preset"],
                            "model": children[0]["model"], "task": children[0]["task"], "models": summary["models"],
                            "pairs": summary["pairs"], "results": children}
    cancel = session.cancellations[ticket] = threading.Event()
    threading.Thread(target=run, args=(session, ticket, jobs, cancel), daemon=True).start()
    handler.send(202, {"id": ticket})


def cancel_run(handler, session, ticket):
    if ticket not in session.runs:
        return handler.error(404, "No such run in this session.")
    if ticket not in session.cancellations:
        return handler.error(409, "This run has already finished.")
    if session.runs[ticket].get("pool"):
        body = handler.read_json()
        if body and (set(body) != {"index"} or body["index"] is None):
            return handler.error(400, "Select one job or cancel the campaign.")
        handler.server.jobs.cancel(session, ticket, body.get("index"))
        return handler.send(202, {"id": ticket})
    session.cancellations[ticket].set()
    session.runs[ticket]["status"] = "cancelling"
    handler.send(202, {"id": ticket})


def local_model_matches(spec, approved):
    try:
        return (content_sha256(spec["path"]) == approved["sha256"]
                and planner_weights(spec) == approved.get("weights_sha256"))
    except (OSError, KeyError, ValueError):
        return False


def run(session, ticket, jobs, cancel):
    from . import plugin_reports

    state = session.runs[ticket]
    root = session.root / ticket
    # Expiration must interrupt even a blocked launch when the browser has gone away.
    expiry = threading.Timer(session.expires - time.monotonic(), cancel.set)
    expiry.daemon = True
    expiry.start()
    for index, ((gate, proposal, model), child) in enumerate(zip(jobs, state["results"]), 1):
        with session.lock:
            if time.monotonic() >= session.expires:
                cancel.set()
            if cancel.is_set():
                child["status"] = "cancelled" if index == 1 else "skipped"
                continue
            state.update(status="starting", model=model, task=child["task"], preset=child["preset"])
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

        folder = root if len(jobs) == 1 else root / f"{index:02}"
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
        if len(jobs) == 1:
            state.update(state["results"][0])
        elif cancel.is_set():
            state["status"] = "cancelled"
        else:
            count = sum(part["status"] == "complete" for part in state["results"])
            state["status"] = "complete" if count == len(jobs) else "partial" if count else "failed"
            if not count:
                state["error"] = "No environment could finish."


def run_status(handler, session, ticket):
    key, _, suffix = ticket.partition("/")
    run = session.runs.get(key)
    if run is None:
        return handler.error(404, "No such run in this session.")
    if run.get("pool"):
        from . import pool_campaign
        return pool_campaign.serve(handler, session, session.run_conversations[key], key,
                                   ticket[len(key):], visit=True)
    if key == ticket:
        return handler.send(200, run)
    for index, child in enumerate(run["results"], 1):
        if suffix.startswith(f"{index}/") and child.get("report"):
            folder = session.root / key
            if len(run["results"]) > 1:
                folder /= f"{index:02}"
            from . import plugin_reports
            return plugin_reports.serve(handler, folder, child)
    return handler.error(404, "No such result.")
