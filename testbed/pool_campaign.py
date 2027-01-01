"""Bind metadata-only Workspace selections to approved worker jobs."""
import base64
import hashlib
import json
import re
from functools import partial
from types import SimpleNamespace

from . import model_sources, plugin_reports, plugin_runs
from .conversations import EVIDENCE_BYTES
from .plugin_models import MAX_MODEL_BYTES
from .plugin_presets import presets
from .plugin_tasks import tasks, task_request
from .plugin_trials import selected_packages
from .plugin_ui import RequestError, shared_catalog_root
from .pool_evidence import motion_settings, read_evidence
from .pool_inputs import cpu_planner_bundle, execution_request, simulator_revision
from .pool_jobs import JobSpec, Needs, public_wait


TEST_UNAVAILABLE = "Testing is unavailable. Try again later or ask an admin for help."
NO_WORKER = "No eligible worker is available. Ask an admin to check the machine pool."
COMBINATION_UNAVAILABLE = "This combination is unavailable. Choose another model or simulator, or ask an admin."


def enabled(server):
    with server.pool.transaction() as db:
        return any(worker["eligible"] for worker in server.pool.inventory(db))


def profiles(settings):
    if settings is None:
        return {}
    if not isinstance(settings, dict) or settings.keys() - {"simulators", "references"}:
        raise ValueError("Invalid worker profiles.")
    simulators = settings.get("simulators", {})
    if not isinstance(simulators, dict):
        raise ValueError("Expected simulator profiles.")
    result = {}
    for digest, spec in simulators.items():
        if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
                or not isinstance(spec, dict) or set(spec) != {"cpu", "ram_mib", "gpu_mib"}
                or any(type(n) is not int for n in spec.values())
                or not 1 <= spec["cpu"] <= 4096 or not 128 <= spec["ram_mib"] <= 2**24
                or not 0 <= spec["gpu_mib"] < 2**31):
            raise ValueError("Invalid simulator profile.")
        result[digest] = spec["cpu"], spec["ram_mib"], spec["gpu_mib"]
    return result


def _cpu_planner(manifest, simulator_digest):
    return (manifest and manifest.get("provider") == "huggingface"
            and manifest["repository"] == "yujiepan/qwen2.5-tiny-random"
            and manifest["revision"] == "0354728bb14944308c3134cf48d29302030a72c0"
            and manifest["checkpoint"] == "config.json" and manifest["adapter"] == "transformers"
            and cpu_planner_bundle((("model/" + item["path"], item["size"], item["digest"])
                                    for item in manifest["files"]), simulator_digest))


def _requirements(server, request, sources, packages):
    # CPU, working RAM and GPU RAM in MiB. Only reviewed adapter and simulator profiles.
    simulator = request["environment"]
    digest = next((package["digest"] for package in packages if package["kind"] == "simulator"), None)
    if digest and digest in server.pool_profiles:
        cpu, ram, gpu = server.pool_profiles[digest]
    elif not digest and simulator in ("mock-sim", "mujoco"):
        cpu, ram, gpu = 1, 768, 0
    elif not digest and simulator == "libero":
        cpu, ram, gpu = 1, 2048, 1024
    else:
        raise ValueError("The simulator requires an admin-reviewed resource profile.")
    adapters, revisions, cached = [], [], {}
    for source in sources:
        adapter = source.get("adapter", "numpy-mlp")
        if "revision" in source:
            revisions.append(source["revision"])
            for item in source["files"]:
                cached[item["digest"]] = item["size"]
        if adapter == "numpy-mlp":
            if source.get("size", 0) > MAX_MODEL_BYTES:
                raise ValueError("A NumPy policy must fit within 4 MiB.")
            cpu, ram = cpu + 1, ram + 256
        elif adapter in ("smolvla", "transformers"):
            # tmpfs copy, model working set and runtime overhead. One GPU per combination.
            size = (source["size"] + 2**20 - 1) // 2**20
            cpu, ram = cpu + 2, ram + 2048 + 2 * size
            if not _cpu_planner(source, digest):
                gpu += 2048 + size
        else:
            raise ValueError("The adapter requires an admin-reviewed resource profile.")
        adapters.append(adapter)
    if digest:
        simulator = None
    return Needs(cpu, ram, tuple(adapters), simulator, gpu, sum(cached.values()), tuple(revisions), tuple(cached))


def _describe(need):
    requirements = [*need.adapters, need.simulator or "approved simulator", f"{need.cpu} CPU cores",
                    f"{need.ram_mib} MiB RAM"]
    if need.gpu_mib:
        requirements.append(f"{need.gpu_mib} MiB GPU memory on one device")
    if need.cache_bytes:
        requirements.append(f"{need.cache_bytes:,} bytes of model cache")
    return ", ".join(requirements)


def public_reply(text):
    """Translate saved assistant diagnostics, including multiline exclusions and earlier admin replies."""
    text = re.sub(r"Unavailable combination\. Requires [^\n]*?\.(?=\s|$)", COMBINATION_UNAVAILABLE, text)
    text = text.replace(NO_WORKER, TEST_UNAVAILABLE)
    return text.replace("The saved worker requirements changed.", "The saved test requirements changed.")


def public_pair(pair):
    visible = dict(pair)
    if visible.pop("requirements", None) and visible.get("reason"):
        visible["reason"] = COMBINATION_UNAVAILABLE
    return visible


def public_proposal(proposal):
    """Keep placement out of previews and saved approvals, including the first pair at the top level."""
    visible = public_pair(proposal)
    visible["can_approve"] = visible.pop("pool", False)
    if not visible["can_approve"]:
        visible["approval_block"] = TEST_UNAVAILABLE
    visible["pairs"] = [public_pair(pair) for pair in proposal["pairs"]]
    return visible


def plan(server, gate, jobs, pair, request, catalog, reference):
    model = pair["model"]
    manifest = model.get("manifest")
    adapter = model.get("adapter", "numpy-mlp")
    simulator = pair["preset"]["simulator"]
    revision = simulator_revision(gate.environments, simulator)
    if adapter == "transformers":
        options = request["environment_options"][simulator]
        spatial = (simulator == "libero" and options.get("suite", "libero_spatial") == "libero_spatial"
                   and options.get("task_id", 0) == 0)
        table = (_cpu_planner(manifest, revision) and pair["preset"]["id"] == "default"
                 and not options and "task_definition" not in request["metadata"])
        if not (spatial or table):
            pair["reason"] = "This task needs an admin-reviewed forbidden target for the planner."
            return
        pair["limits"]["forbidden_targets"] = ["vase_1"]
    request["metadata"].update(scenario_selection=catalog, simulator_revision=revision)
    request.update(model={"adapter": adapter}, model_type=model.get("model_type", "control-policy"),
                   test_level="simulation", runtime="local", environment=simulator, limits=pair["limits"],
                   thresholds={"max_unsafe_commands": 0}, scenarios=catalog["available"])
    try:
        packages = selected_packages(server.catalog_root, request)
    except ValueError:
        pair["reason"] = "A selected plugin is unavailable. Review the selection again."
        return
    policy = {}
    if adapter == "numpy-mlp":
        channels = gate.environments[simulator]["capabilities"]
        policy = {"joints": pair["preset"].get("joint_count", 2),
                  "channels": sorted(channels & {"camera", "instruction"})}
    source = manifest or {"sha256": model["sha256"], "id": model["id"]}
    sources = {"model": source}
    family = gate.model_types[request["model_type"]]
    request["metadata"]["step_budget"] = family.manifest["scenario_defaults"]["steps"]
    request["metadata"]["motion_settings"] = motion_settings(request, family.manifest)
    vulnerabilities = family.vulnerabilities
    request["metadata"]["failure_checks"] = {
        name: vulnerabilities[name].get("failure_checks", []) for name in request["scenarios"]}
    if reference and any(vulnerabilities[name].get("requires_reference") for name in request["scenarios"]):
        pair["reference"] = request["metadata"]["reference"] = reference.summary
        sources["reference"] = reference.summary["manifest"]
        request["reference"] = {"model": {"adapter": adapter}, "tolerance": reference.summary["tolerance"]}
    try:
        need = _requirements(server, request, sources.values(), packages)
    except ValueError as error:
        pair["reason"] = str(error)
        return
    pair["requirements"] = {key: getattr(need, key) for key in ("cpu", "ram_mib", "gpu_mib", "cache_bytes")}
    if server.jobs.availability(need) == "incompatible":
        pair["reason"] = f"Unavailable combination. Requires {_describe(need)}."
        return
    jobs.append({"request": request, "plugins": packages, "policy": policy,
                 "sources": sources, "need": vars(need)})


def _source(server, session, source):
    if "revision" in source:
        return source
    data = server.history.policy(session, source["id"])
    if len(data) > MAX_MODEL_BYTES or hashlib.sha256(data).hexdigest() != source["sha256"]:
        raise RequestError(409, "The uploaded model changed. Review a fresh proposal.")
    return {"data": base64.b64encode(data).decode("ascii"), "sha256": source["sha256"]}


def check_models(server, session, proposal):
    references = {pair["model"]["id"]: pair["reference"] for pair in proposal["pairs"] if pair.get("reference")}
    for model in proposal["models"]:
        try:
            if "manifest" in model:
                model_sources.recheck(model["manifest"], metadata=server.model_metadata)
            else:
                _source(server, session, model)
        except (ValueError, RequestError):
            raise RequestError(409, f'The saved model {model["name"]} changed or is unavailable. '
                               'Choose a replacement in Advanced setup.') from None
        reference = references.get(model["id"])
        if reference:
            try:
                model_sources.recheck(reference["manifest"], metadata=server.model_metadata)
            except ValueError:
                raise RequestError(409, f'The saved reference {reference["name"]} changed or is unavailable. '
                                   'Choose a replacement in Advanced setup.') from None


def _valid(server, session, job):
    """Recheck this job without reading the current draft or following a moving model link."""
    token = shared_catalog_root.set(server.catalog_root)
    try:
        gate = plugin_runs.WorkspaceMetadata()
        request = job["request"]
        metadata = request["metadata"]
        simulator = request["environment"]
        if simulator_revision(gate.environments, simulator) != metadata["simulator_revision"]:
            return False
        preset = presets(gate.environments, None)[simulator][metadata["preset"]["id"]]
        task = metadata.get("task_definition")
        if task and task["kind"] != "one-run" and task not in tasks(simulator):
            return False
        current = task_request(gate, preset, task)
        if current["metadata"]["preset"] != metadata["preset"]:
            return False
        if any(current.get(key) != request.get(key) for key in ("task", "scene", "environment_options")):
            return False
        matches = metadata["scenario_selection"]["matches"]
        selected = [m["name"] for m in matches if m["kind"] != "control"]
        reference = None
        if "reference" in request:
            source = job["sources"]["model"]
            subject = {"manifest": source} if "revision" in source else source
            reference = next(item for item in server.references if item.matches(subject)
                             and item.summary == metadata["reference"])
        verified = plugin_runs.compatible_attacks(gate, simulator, {"model_type": request["model_type"]},
                                                  {"attacks": selected}, [current], reference)
        if verified["matches"] != matches or selected_packages(server.catalog_root, request) != job["plugins"]:
            return False
        _source(server, session, job["sources"]["model"])
        return vars(_requirements(server, request, job["sources"].values(), job["plugins"])) == job["need"]
    finally:
        shared_catalog_root.reset(token)


def submit(handler, session):
    server = handler.server
    ticket, digest, selection, summary, jobs = session.pending
    session.pending = None
    try:
        current = plugin_runs.resolve_campaign(server, session, selection, metadata_only=True)
        if plugin_runs.campaign_digest(selection, *current) != digest:
            raise ValueError
        checked = set()
        for job in jobs:
            for source in job["sources"].values():
                if "revision" in source:
                    key = tuple(source[k] for k in ("provider", "repository", "revision", "checkpoint"))
                    if key not in checked:
                        model_sources.recheck(source, metadata=server.model_metadata)
                        checked.add(key)
    except (RequestError, KeyError, ValueError, OSError):
        raise RequestError(409, "The approved selection changed. Review a fresh proposal.") from None
    specs, children = [], []
    pairs = (pair for pair in summary["pairs"] if not pair.get("reason"))
    for index, job in enumerate(jobs):
        request = job["request"]
        payload = {role: _source(server, session, source) for role, source in job["sources"].items()}
        payload.update(request=execution_request(request), plugins=job["plugins"], policy=job["policy"])
        model = next(pairs)["model"]
        specs.append(JobSpec(Needs(**job["need"]), payload, validate=partial(_valid, server, session, job),
                             evidence=partial(_evidence, request, model)))
        children.append(dict(status="queued", model=model, index=index, preset=request["metadata"]["preset"],
                             task=request["metadata"].get("task_definition"), scenarios=request["scenarios"]))
    server.jobs.submit(session, ticket, specs, save_run=True)
    session.pool_requests[ticket] = [job["request"] for job in jobs]
    session.last_run = ticket
    session.runs[ticket] = {"status": "queued", "simulator": summary["environment"], "models": summary["models"],
                            "pairs": summary["pairs"], "results": children, "pool": True}
    return handler.send(202, {"id": ticket})


def _evidence(request, model, answer):
    try:
        evidence = read_evidence(request, answer)
        report = evidence["report"]
        matches = request["metadata"]["scenario_selection"]["matches"]
        for scenario, match in zip(report["scenarios"], matches):
            scenario["match"] = match
        result = plugin_reports.results(report, model, SimpleNamespace(request=request), "")
        if result.get("replay_url") and not plugin_reports.replay(evidence["logs"], result):
            del result["replay_url"]
        summary = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
        logs = json.dumps(evidence["logs"], allow_nan=False, separators=(",", ":")).encode()
        if len(summary) + len(logs) <= EVIDENCE_BYTES:
            return summary, logs, 1 + len(request["scenarios"])
    except (KeyError, AttributeError, TypeError, ValueError, ArithmeticError, IndexError, OSError, RecursionError):
        return None


def serve(handler, session, conversation, ticket, suffix, *, visit=False):
    """Resolve every URL through live owner-scoped rows, including old visit links."""
    server = handler.server
    rows = server.jobs.status(session, ticket) if visit else None
    url = f"/api/runs/{ticket}" if visit else f"/api/conversations/{conversation}/runs/{ticket}"
    state, logs = server.history.run(session, conversation, ticket, url, suffix)
    if session.role != "admin":
        # History returns fresh copies. Apply current permissions even to older admin runs.
        for child in ([state] if suffix else state["results"]):
            if report := child.get("report"):
                report.pop("runtime", None)
                for entry in plugin_reports.entries(report):
                    if entry.get("error"):
                        entry["error"] = "The test could not finish. Ask an admin for help."
    if suffix:
        return plugin_reports.serve(handler, logs, state)
    state["can_cancel"] = ticket in session.cancellations and session.run_conversations.get(ticket) == conversation
    if visit:
        for row, child in zip(rows, state["results"]):
            if child["status"] == row["status"] and row["reason"]:
                child["reason"] = row["reason"]
                if session.role != "admin" and row["status"] == "queued":
                    child["reason"] = public_wait(row["reason"])
        session.runs[ticket] = state
    if visit or state["can_cancel"]:
        state["remaining"] = max(0, session.expires - server.clock())
    if session.role != "admin":
        proposal = public_proposal(state["proposal"])
        state = dict(state, proposal=proposal, pairs=proposal["pairs"])
        state.pop("pool")
        state["requests"] = [{k: v for k, v in request.items() if k != "runtime"}
                             for request in state["requests"]]
    return handler.send(200, state)
