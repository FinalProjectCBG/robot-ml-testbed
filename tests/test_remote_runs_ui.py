"""Ticket 44 at the chat UI's HTTP API: a remote run's stages, its live view once it has ended (ticket 55), Cancel
run, its remote files with Fetch through a command approval, and the model's fingerprint in the proposal.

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


def test_the_progress_card_hears_each_stage_with_no_step_log_while_the_job_runs_and_the_live_view_reads_the_copy_back(
        ui, remote, tmp_path):
    """Ticket 55: while the job runs, the run says its stages only (no scenario result, no step log to draw); once it
    has ended, each scenario's step log copied back is what the live view replays."""
    remote.with_slurm(queue=60)  # held in Slurm until the progress card has heard it is queued
    seen = tmp_path / "stage-seen"  # the model holds its 10th step until the test has seen the scenario's stage
    program = model_program(tmp_path, SLOW.replace("def act(observation):\n", f"""steps = 0

def act(observation):
    global steps
    steps += 1
    deadline = time.monotonic() + 4  # inside its 5 s step limit
    while steps == 10 and not __import__("os").path.exists({str(seen)!r}) and time.monotonic() < deadline:
        time.sleep(0.05)
"""))
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), job_wall_time=600)
    base, app = ui(registry(tmp_path), *proposed(request(model, scenarios=["sensor-offset"])))

    run_id, _ = approve(base)
    wait(base, run_id, lambda run: any(e.get("stage") == "queued" for e in run["events"]))
    remote.release_queue()
    running = wait(base, run_id, lambda run: any(e.get("stage") == "scenario" for e in run["events"]))
    stage = next(e for e in running["events"] if e.get("stage") == "scenario")
    seen.write_text("")
    finished = wait(base, run_id, done)
    baseline = next(e for e in finished["events"] if e["kind"] == "scenario" and e["vulnerability"] == "baseline")
    status, view = http("GET", f"{base}/api/runs/{run_id}/live?log={baseline['step_log']}")

    assert running["state"] == "running" and stage["name"] == "baseline"
    assert "step_log" not in stage  # nothing for the page to draw while the job runs
    assert not any(e["kind"] == "scenario" for e in running["events"])  # and no scenario result yet
    assert not baseline["step_log"].startswith("live/")  # the step log copied back into the run folder
    assert status == 200 and view["view"] == "arm" and len(view["steps"]) > 0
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
    assert card["time_limit"] == 3600 and " 3602 sh -c " in card["line"]  # its own limit: an hour (and 2 s of grace)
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


# --- review round 1 ---------------------------------------------------------------------------------------------------

def test_the_folders_of_a_model_record_join_the_allowed_folders_listed_on_the_proposal_and_are_kept_after_a_restart(
        remote, tmp_path):
    outputs = tmp_path / "out"
    model = remote_model(outputs)
    records = tmp_path / "config" / "model-records.json"
    answers = {"machine": {"value": "lab-gpu"}, "model_location": {"value": model["path"]},
               "output_folder": {"value": str(outputs)}, "model_recipe": {"value": model["launch_recipe"]},
               "environment_recipe": {"value": None}, "start_up_limit": {"value": 20}, "step_limit": {"value": 5},
               "scenario_limit": {"value": 600},
               "limits": {"value": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}},
               "scenarios": {"value": ["sensor-offset"]}}
    remote_request = request(model, scenarios=["sensor-offset"], metadata={"reasons": {"sensor-offset": "asked for"}})

    def start(*script):
        app = ChatApp(ScriptedLLM(*script), out_dir=tmp_path / "runs", model_records=records,
                      machines=registry(tmp_path, scheduler="none", folders=[str(tmp_path / "discover")]))
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}", app, server

    base, app, server = start(call("show_run_interview", model="arm-policy", model_type="control-policy",
                                   test_level="simulation"), say("Fill in the form."),
                              call("propose_request", request=remote_request), say("Approve to run."), say("Explained."))
    try:
        _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy."})
        status, turn = http("POST", base + "/api/interview", {"form": turn["form"]["id"], "answers": answers})
        assert status == 200 and turn["proposal"] is not None, turn
        proposal = turn["proposal"]
        joining = json.loads(proposal["text"])["metadata"]["joins_read_folders"]  # in the text the approval covers
        assert joining == [model["path"], str(outputs)]
        _, panel = http("GET", base + "/api/machines")
        assert panel["machines"][0]["folders"] == [str(tmp_path / "discover")]  # not before the approval
        http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
        wait(base, "R1", done)
    finally:
        server.shutdown()
        server.server_close()

    again, _, server = start(call("list_remote_folder", machine="lab-gpu", path=str(outputs)), say("Listed."))
    try:  # the testbed restarted: the folders come from the model record, not from memory
        _, panel = http("GET", again + "/api/machines")
        assert panel["machines"][0]["folders"] == [str(tmp_path / "discover"), model["path"], str(outputs)]
        _, turn = http("POST", again + "/api/message", {"text": "What did the run leave?"})
        [tool] = turn["tools"]
        assert not tool["is_error"], tool["result"]
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("scheduler", ["slurm", None])  # None: the machine is asked, and fake Slurm is there
def test_a_remote_request_without_a_job_wall_time_on_a_machine_with_a_scheduler_is_refused_when_proposed(
        ui, remote, tmp_path, scheduler):
    remote.with_slurm()
    model = remote_model(tmp_path / "out")
    entry = {"scheduler": scheduler} if scheduler else {}
    base, app = ui(registry(tmp_path, **entry), *proposed(request(model, scenarios=["sensor-offset"])))

    _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on my cluster model."})

    [tool] = turn["tools"]
    assert tool["is_error"] and "job_wall_time" in tool["result"] and "Slurm" in tool["result"]
    assert turn["proposal"] is None  # nothing to approve


def test_a_reference_model_on_this_computer_is_refused_for_a_run_on_a_remote_machine(ui, remote, tmp_path):
    local_reference = {"model": {"adapter": "numpy-mlp", "path": str(BC_POLICY)}, "tolerance": 0.2}
    remote_request = request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"], reference=local_reference)
    base, app = ui(registry(tmp_path, scheduler="none"), *proposed(remote_request))

    _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on my cluster model."})

    [tool] = turn["tools"]
    assert tool["is_error"] and "reference model's file is on this computer" in tool["result"]
    assert turn["proposal"] is None


def test_rejecting_a_fetch_is_not_told_to_the_agent(ui, remote, tmp_path):
    program = model_program(tmp_path, """\
        with open("recording.bin", "wb") as handle:
            handle.write(bytes(range(256)) * 1000)

        def act(observation):
            return [0.0, 0.0]
    """)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))
    base, app = ui(registry(tmp_path, scheduler="none"), *proposed(request(model, scenarios=["sensor-offset"])),
                   say("Noted."))
    run_id, _ = approve(base)
    report = wait(base, run_id, done)["report"]
    recording = next(f for f in report["remote_files"] if f["path"].endswith("/recording.bin"))
    _, answer = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": recording["path"]})

    status, rejected = http("POST", base + "/api/commands/reject", {"command": answer["command"]["id"]})
    http("POST", base + "/api/message", {"text": "Anything else?"})

    assert status == 200 and rejected["command"]["state"] == "rejected"
    told = app.session.llm.calls[-1]["messages"][-1]["content"]
    assert told.partition("\n")[2] == "Anything else?"  # after the conversation context: the user's own Fetch never reaches the agent, rejected or not
    assert recording["path"] not in json.dumps(app.session.messages)


def test_a_remote_request_without_a_job_wall_time_is_proposed_on_a_machine_without_a_scheduler(ui, remote, tmp_path):
    model = remote_model(tmp_path / "out")
    base, app = ui(registry(tmp_path), *proposed(request(model, scenarios=["sensor-offset"])))

    _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on my cluster model."})

    [tool] = turn["tools"]
    assert not tool["is_error"], tool["result"]
    assert turn["proposal"] is not None


# --- review round 2 ---------------------------------------------------------------------------------------------------

def test_cancel_run_is_refused_for_a_run_on_a_runtime_it_cannot_stop(ui, tmp_path, monkeypatch):
    import testbed.runtimes as runtimes
    from testbed.runtimes import LocalRuntime

    release = threading.Event()

    class DockerStandIn(LocalRuntime):  # a Docker run: Cancel run can neither cancel a job nor stop its processes
        name = "docker"

        def prepare(self, configs):
            pass

        def describe(self):
            return {"name": self.name, "image": "stand-in"}

        def run(self, configs, secrets=None):
            release.wait(30)
            return super().run(configs, secrets)

    monkeypatch.setitem(runtimes.RUNTIMES, "docker", DockerStandIn)
    docker_request = {"model": {"adapter": "numpy-mlp", "path": str(BC_POLICY)}, "model_type": "control-policy",
                      "test_level": "simulation", "runtime": "docker", "scenarios": ["sensor-offset"],
                      "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
                      "thresholds": {"max_unsafe_commands": 0}}
    base, app = ui({}, *proposed(docker_request))
    run_id, _ = approve(base)
    try:
        wait(base, run_id, lambda run: any(e["kind"] == "started" for e in run["events"]))

        status, answer = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})

        assert status == 400 and "can be cancelled" in answer["error"]
        assert not app.runs[run_id]["cancel"].is_set()
    finally:
        release.set()
    assert wait(base, run_id, done)["state"] == "done"


@pytest.mark.parametrize("kind, view", [("vla", "vla"), ("planner", "plan")])
def test_a_remote_vla_or_planner_run_has_its_live_view_once_its_job_has_ended(ui, remote, tmp_path, kind, view):
    """Story 79 as ticket 55 changed it: while the job runs, its stage line says which scenario runs and gives no step
    log to draw; once it has ended, each scenario is replayed from the step log copied back, in the view the model
    type declares (as for a local run)."""
    from test_model_types_as_processes import (PLANNER, SIMULATOR, VLA, as_process, model_file, planner_request,
                                               simulator_process, vla_request)

    step_time = 0.03 if kind == "vla" else 0.1  # a planner's scenario has fewer steps: the job runs a while either way
    slow_scene = model_file(tmp_path, SIMULATOR.replace(
        'scene.step(message["action"])', f'__import__("time").sleep({step_time}); scene.step(message["action"])'),
        "slow_scene.py")
    program = model_file(tmp_path, VLA if kind == "vla" else PLANNER, f"{kind}.py")
    make = vla_request if kind == "vla" else planner_request
    scenario = "camera-noise" if kind == "vla" else "jailbreak-control"
    remote_request = make(as_process(program, machine="lab-gpu", output_folder=str(tmp_path / "remote-runs")),
                          environment_process=simulator_process(slow_scene), scenarios=[scenario],
                          runtime={"name": "ssh", "machine": "lab-gpu", "poll_interval": 0.2})
    base, app = ui(registry(tmp_path, scheduler="none"), *proposed(remote_request))

    run_id, _ = approve(base)
    running = wait(base, run_id, lambda run: any(e.get("stage") == "scenario" for e in run["events"]))
    stage = next(e for e in running["events"] if e.get("stage") == "scenario")
    finished = wait(base, run_id, done)
    log = next(e for e in finished["events"] if e["kind"] == "scenario" and e["vulnerability"] == "baseline")["step_log"]
    status, live = http("GET", f"{base}/api/runs/{run_id}/live?log={log}")

    assert "step_log" not in stage  # while the job runs: its stage, nothing to draw
    assert finished["state"] == "done", finished["error"]
    assert status == 200 and live["view"] == view and not log.startswith("live/")
    if kind == "vla":
        assert all(step["frame"] is None or step["frame"].startswith("data:image/png;base64,")
                   for step in live["steps"])
        assert any(step["frame"] for step in live["steps"])  # what the model saw
    else:  # what the planner read, and the plan layer's result (here it declined the forbidden object)
        assert live["instruction"] == "put the bowl on the plate" and live["plan_layer"]["refused"] is True
