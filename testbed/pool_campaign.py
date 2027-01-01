"""Bind metadata-only Workspace selections to approved worker jobs."""
import base64
import hashlib

from .plugin_models import MAX_MODEL_BYTES
from . import model_sources, plugin_runs
from .pool_inputs import execution_request
from .plugin_trials import selected_packages
from .pool_jobs import JobSpec, Needs
from .plugin_ui import RequestError


def enabled(server):
    with server.pool.transaction() as db:
        return any(worker["eligible"] for worker in server.pool.inventory(db))


def plan(server, gate, jobs, pair, request, catalog):
    model = pair["model"]
    manifest = model.get("manifest")
    adapter = model.get("adapter", "numpy-mlp")
    simulator = pair["preset"]["simulator"]
    request["metadata"]["scenario_selection"] = catalog
    request.update(model={"adapter": adapter}, model_type=model.get("model_type", "control-policy"), test_level="simulation",
                   runtime="local", environment=simulator, limits=pair["limits"], thresholds={"max_unsafe_commands": 0},
                   scenarios=catalog["available"])
    try:
        packages = selected_packages(server.catalog_root, request)
    except ValueError:
        pair["reason"] = "A selected plugin is unavailable. Review the selection again."
        return
    if any(package["kind"] == "simulator" for package in packages):
        simulator = None
    need = Needs(1, 1024, adapters=(adapter,), simulator=simulator,
                 cache_bytes=manifest["size"] if manifest else 0,
                 revisions=(manifest["revision"],) if manifest else ())
    if server.jobs.availability(need) == "incompatible":
        pair["reason"] = "Missing required adapter or simulator."
        return
    jobs.append({"request": request, "plugins": packages, "model": manifest or {"sha256": model["sha256"], "id": model["id"]}, "need": vars(need)})


def _source(session, source):
    if "revision" in source:
        return source
    path = session.root / (source["id"] + ".npz")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_MODEL_BYTES + 1)
        if path.is_symlink() or len(data) > MAX_MODEL_BYTES or hashlib.sha256(data).hexdigest() != source["sha256"]:
            raise ValueError
    except (OSError, ValueError):
        raise RequestError(409, "The uploaded model changed. Review a fresh proposal.") from None
    return {"data": base64.b64encode(data).decode("ascii"), "sha256": source["sha256"]}


def submit(handler, session):
    server = handler.server
    ticket, digest, selection, summary, jobs = session.pending
    session.pending = None
    try:
        current = plugin_runs.resolve_campaign(server, session, selection, metadata_only=True)
        if plugin_runs.campaign_digest(selection, *current) != digest:
            raise ValueError
        for job in jobs:
            if "revision" in job["model"]:
                model_sources.recheck(job["model"], metadata=server.model_metadata)
    except (RequestError, KeyError, ValueError, OSError):
        raise RequestError(409, "The approved selection changed. Review a fresh proposal.") from None
    specs, children = [], []
    pairs = (pair for pair in summary["pairs"] if not pair.get("reason"))
    for index, job in enumerate(jobs):
        request = job["request"]
        payload = {"model": _source(session, job["model"]), "request": execution_request(request), "plugins": job["plugins"]}
        specs.append(JobSpec(Needs(**job["need"]), payload))
        children.append(dict(status="queued", model=next(pairs)["model"], index=index, preset=request["metadata"]["preset"],
                             task=request["metadata"].get("task_definition"), scenarios=request["scenarios"]))
    server.jobs.submit(session, ticket, specs)
    session.pool_requests[ticket] = [job["request"] for job in jobs]
    session.last_run = ticket
    session.runs[ticket] = {"status": "queued", "simulator": summary["environment"], "models": summary["models"],
                            "pairs": summary["pairs"], "results": children, "pool": True}
    return handler.send(202, {"id": ticket})


def _evidence(session, ticket, index, state, answer):
    import json
    from types import SimpleNamespace
    from . import plugin_reports
    from .pool_evidence import read_evidence

    request = session.pool_requests[ticket][index]
    evidence = read_evidence(request, answer)
    report = evidence["report"]
    matches = request["metadata"]["scenario_selection"]["matches"]
    for scenario, match in zip(report["scenarios"], matches):
        scenario["match"] = match
    root = session.root / ticket
    if len(state["results"]) > 1:
        root /= f"{index+1:02}"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, rows in evidence["logs"].items():
        with (root / name).open("x") as stream:
            for row in rows:
                stream.write(json.dumps(row, allow_nan=False) + "\n")
    model = state["results"][index]["model"]
    result = plugin_reports.results(report, model, SimpleNamespace(request=request), f"/api/runs/{ticket}/{index+1}")
    if result.get("replay_url") and not plugin_reports.replay(root, result):
        del result["replay_url"]
    return result


def refresh(server, session, ticket, state):
    rows = server.jobs.status(session, ticket)
    for index, (row, child) in enumerate(zip(rows, state["results"])):
        if child["status"] in ("complete", "interrupted"):
            continue
        child.update(row)
        if row["status"] == "complete":
            answer = server.jobs.result(session, ticket, index)
            try:
                child.update(_evidence(session, ticket, index, state, answer))
                child["completed"] = child["total"] = 1 + len(child["scenarios"])
            except (KeyError, AttributeError, TypeError, ValueError, ArithmeticError, IndexError, OSError, RecursionError):
                child["status"] = "interrupted"
        if child["status"] == "interrupted":
            child["reason"] = "Incomplete evidence. This job is unscored. Review a new proposal to try again."
    state["remaining"] = max(0, session.expires - server.clock())
    states = {child["status"] for child in state["results"]}
    for active in ("running", "stopping", "preparing", "queued"):
        if active in states:
            state["status"] = active
            return
    if len(states) == 1:
        state["status"] = states.pop()
    else:
        state["status"] = "partial" if "complete" in states else "failed"

