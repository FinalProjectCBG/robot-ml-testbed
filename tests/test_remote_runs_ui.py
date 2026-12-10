"""Ticket 44 at the chat UI's HTTP API: a remote run's stages, its live view, Cancel run, its remote files
with Fetch through a command approval, and the model's fingerprint in the proposal.

The scripted LLM of the ticket 36 tests proposes the request; the fake remote machine and fake Slurm
are those of tests/test_remote_runs.py.
"""
import json
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, say  # noqa: F401
from test_chat_ui import http
from test_remote_runs import (  # noqa: F401
    BC_POLICY, Remote, model_program, private_secrets, registry, remote, remote_model, request, wrapped,
)

SLOW = """\
import time

def act(observation):
    time.sleep(0.01)
    return [0.0, 0.0]
"""


@pytest.fixture
def ui(tmp_path):
    """Start the UI with the registered machine; returns (base URL, the app)."""
    servers = []

    def start(machines, *script):
        app = ChatApp(ScriptedLLM(*script), out_dir=tmp_path / "runs", machines=machines)
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", app

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def proposed(remote_request):
    reasons = {name: "a check" for name in remote_request["scenarios"]}
    remote_request["metadata"] = {"reasons": reasons}
    return (call("propose_request", request=remote_request), say("Approve to run it on lab-gpu."), say("Explained."))


def approve(base):
    _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on my cluster model."})
    proposal = turn["proposal"]
    status, answer = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    assert status == 200, answer
    return answer["run"], proposal


def wait(base, run_id, until, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, run = http("GET", f"{base}/api/runs/{run_id}")
        if until(run):
            return run
        time.sleep(0.05)
    raise AssertionError(f"timed out; the run is {run['state']} with events {run['events']}")


def done(run):
    return run["state"] in ("done", "error")


def test_the_progress_card_hears_each_stage_and_the_live_view_follows_the_step_log_while_the_job_runs(
        ui, remote, tmp_path):
    remote.with_slurm(queue=1.5)
    program = model_program(tmp_path, SLOW)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), job_wall_time=600)
    base, app = ui(registry(tmp_path), *proposed(request(model, scenarios=["sensor-offset"])))

    run_id, _ = approve(base)
    running = wait(base, run_id, lambda run: any(e.get("stage") == "scenario" for e in run["events"]))
    stage = next(e for e in running["events"] if e.get("stage") == "scenario")
    live = wait(base, run_id, lambda run: http(
        "GET", f"{base}/api/runs/{run_id}/live?log={stage['step_log']}")[1].get("steps"))
    status, view = http("GET", f"{base}/api/runs/{run_id}/live?log={stage['step_log']}")
    finished = wait(base, run_id, done)

    assert status == 200 and view["view"] == "arm" and len(view["steps"]) > 0  # a few seconds behind the job
    stages = [e["stage"] for e in finished["events"] if e["kind"] == "stage"]
    assert stages[0] == "uploading" and "queued" in stages and "starting" in stages and stages[-1] == "copying back"
    queued = next(e for e in finished["events"] if e.get("stage") == "queued")
    assert queued["job"] == "101"
    assert finished["state"] == "done", finished["error"]
    report = finished["report"]
    assert report["runtime_details"]["scheduler"] == "slurm" and report["runtime_details"]["job"] == "101"
    assert report["remote_files"] and all({"path", "size", "machine"} <= set(f) for f in report["remote_files"])


def test_cancel_run_asks_for_confirmation_then_cancels_the_job(ui, remote, tmp_path):
    remote.with_slurm()
    # slow enough that the baseline cannot end before the cancel reaches it, however slow each short call is
    program = model_program(tmp_path, SLOW.replace("time.sleep(0.01)", "time.sleep(0.2)"))
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), job_wall_time=600)
    base, app = ui(registry(tmp_path), *proposed(request(model)))
    run_id, _ = approve(base)
    wait(base, run_id, lambda run: any(e.get("stage") == "scenario" for e in run["events"]))

    status, asked = http("POST", f"{base}/api/runs/{run_id}/cancel", {})
    assert status == 409 and "confirm" in asked["error"]
    assert not (remote.slurm / "scancel.log").exists()

    status, answer = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})
    finished = wait(base, run_id, done)

    assert status == 200 and answer["cancelling"] == run_id
    assert (remote.slurm / "scancel.log").read_text().split() == ["101"]
    outcomes = [finished["report"]["baseline"]] + finished["report"]["scenarios"]
    assert all(s["outcome"] == "error" and "cancelled by the user" in s["error"] for s in outcomes)
    status, again = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})
    assert status == 400  # it has finished: nothing left to cancel


def test_the_proposal_shows_the_models_fingerprint_until_a_job_hashed_it_then_its_hash_and_flags_a_change(
        ui, remote, tmp_path):
    import hashlib
    import os
    import shutil

    copy = tmp_path / "models" / "policy.npz"
    copy.parent.mkdir()
    shutil.copy(BC_POLICY, copy)
    remote_request = request(remote_model(tmp_path / "out", path=copy), scenarios=["sensor-offset"])
    base, app = ui(registry(tmp_path, scheduler="none", folders=[str(copy.parent)]), *proposed(dict(remote_request)),
                   *proposed(dict(remote_request)), *proposed(dict(remote_request)))

    run_id, first = approve(base)
    identity = json.loads(first["text"])["metadata"]["model_identity"]  # in the text the approval covers
    assert identity["path"] == str(copy.resolve()) and identity["size"] == copy.stat().st_size
    assert identity["modified"] and identity["sha256"] is None
    assert any("fingerprint" in warning for warning in first["warnings"])
    wait(base, run_id, done)

    run_id, second = approve(base)
    real = hashlib.sha256(copy.read_bytes()).hexdigest()
    assert json.loads(second["text"])["metadata"]["model_identity"]["sha256"] == real
    report = wait(base, run_id, done)["report"]
    assert report["sha256"] == real and report["verified"] is True

    os.utime(copy, ns=(copy.stat().st_atime_ns, copy.stat().st_mtime_ns + 10**9))
    _, turn = http("POST", base + "/api/message", {"text": "Run it again."})
    changed = json.loads(turn["proposal"]["text"])["metadata"]["model_identity"]
    assert changed["sha256"] is None and changed["changed"] is True
    assert any("not verified" in warning for warning in turn["proposal"]["warnings"])


def test_fetch_proposes_a_command_approval_and_only_running_it_once_copies_the_remote_file_here(ui, remote, tmp_path):
    program = model_program(tmp_path, """\
        with open("recording.bin", "wb") as handle:
            handle.write(bytes(range(256)) * 1000)

        def act(observation):
            return [0.0, 0.0]
    """)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))
    base, app = ui(registry(tmp_path, scheduler="none"), *proposed(request(model, scenarios=["sensor-offset"])))
    run_id, _ = approve(base)
    report = wait(base, run_id, done)["report"]
    recording = next(f for f in report["remote_files"] if f["path"].endswith("/recording.bin"))
    agent_calls = len(app.session.llm.calls)

    status, refused = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": "/etc/passwd"})
    assert status == 400 and "not a file this run left" in refused["error"]

    status, answer = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": recording["path"]})
    card = answer["command"]
    assert status == 200 and card["machine"] == "lab-gpu" and card["state"] == "waiting"
    assert recording["path"] in card["command"] and str(recording["size"]) in card["reason"]
    folder = Path(app.runs[run_id]["folder"])
    assert not (folder / "fetched").exists()  # nothing is copied until the user runs it

    status, _ = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": "0" * 64})
    assert status == 400 and not (folder / "fetched").exists()

    status, ran = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})
    assert status == 200 and ran["command"]["state"] == "ran"
    saved = ran["command"]["result"]["saved_to"]
    assert (folder / saved).read_bytes() == Path(recording["path"]).read_bytes()
    with urllib.request.urlopen(f"{base}/runs/{run_id}/{saved}", timeout=30) as served:  # binary: read as bytes
        assert served.read() == Path(recording["path"]).read_bytes()
    status, _ = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})
    assert status == 400  # one approval, one fetch
    assert len(app.session.llm.calls) == agent_calls  # the file never goes to the agent


def test_the_model_location_and_output_folder_of_an_approved_run_join_the_machines_allowed_folders(
        ui, remote, tmp_path):
    outputs = tmp_path / "out"
    model = remote_model(outputs)
    base, app = ui(registry(tmp_path, scheduler="none", folders=[str(tmp_path / "discover")]),
                   *proposed(request(model, scenarios=["sensor-offset"])),
                   call("list_remote_folder", machine="lab-gpu", path=str(outputs)), say("Listed."))
    _, panel = http("GET", base + "/api/machines")
    assert panel["machines"][0]["folders"] == [str(tmp_path / "discover")]

    run_id, _ = approve(base)
    wait(base, run_id, done)

    _, panel = http("GET", base + "/api/machines")
    assert panel["machines"][0]["folders"] == [str(tmp_path / "discover"), str(BC_POLICY), str(outputs)]
    _, turn = http("POST", base + "/api/message", {"text": "What did the run leave?"})
    [tool] = turn["tools"]
    assert not tool["is_error"], tool["result"]  # the read-only tools may now look in the output folder
