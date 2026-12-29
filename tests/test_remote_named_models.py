"""An operator can register remote processes on the private website without sending weights."""
import json

import pytest

from test_named_models import catalog  # noqa: F401
from test_plugin_models import visitor
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_remote_runs import registry, remote  # noqa: F401


@pytest.fixture
def registered(catalog, tmp_path):
    for item in catalog["models"]:
        item["model"].update(machine="lab-gpu", output_folder=str(tmp_path / "outputs"))
    # The root of the fixture contains the fake remote home and cannot be an allowed folder.
    locations = [entry["model"]["path"] for entry in catalog["models"]] + [str(tmp_path / "outputs")]
    return {"model_catalog": catalog, "machines": registry(tmp_path, scheduler="none", folders=locations)}


def test_only_registered_model_locations_are_offered_by_name(plugin_site, registered, remote, tmp_path):
    client = visitor(plugin_site(**registered))
    vision, plan = client.request("/api/models")[1]
    assert [(m["name"], m["model_type"], m["machine"]) for m in (vision, plan)] == [
        ("Vision", "vla", "lab-gpu"), ("Plan", "llm-planner", "lab-gpu")]
    assert str(tmp_path) not in json.dumps([vision, plan])
    assert not remote.calls()
    valid = registered["model_catalog"]["models"][0]
    for invalid in [dict(valid["model"], machine="other"), dict(valid["model"], path="relative"),
                    dict(valid["model"], output_folder="/"), dict(valid["model"], machine="")]:
        with pytest.raises(ValueError):
            plugin_site(machines=registered["machines"], model_catalog={"models": [dict(valid, model=invalid)]})
    with pytest.raises(ValueError):
        plugin_site(model_catalog=registered["model_catalog"])


def selection(client, index=0, simulator="stub-scene"):
    model = client.request("/api/models")[1][index]
    return {"model": model["id"], "simulator": simulator, "attack": ["camera-noise", "jailbreak"][index]}


def test_remote_model_identity_checked_in_place_before_review_and_at_approval(
        plugin_site, registered, remote, tmp_path, monkeypatch):
    import os
    from test_model_types_as_processes import stub_scene
    from test_plugin_simulators import approval

    stub_scene(tmp_path, monkeypatch)
    client = visitor(plugin_site(**registered))
    choice = selection(client)
    path = tmp_path / "vision.py"
    original = path.read_bytes()
    path.unlink()
    status, reason = client.request("/api/propose", choice)
    assert status == 409 and "Vision" in reason["error"] and "lab-gpu" in reason["error"]
    assert str(tmp_path) not in str(reason)
    path.write_bytes(original)
    status, proposal = client.request("/api/propose", choice)
    assert status == 200, proposal
    assert proposal["model"]["machine"] == "lab-gpu"
    assert proposal["model"]["sha256"] is None and proposal["model"]["fingerprint"]
    assert str(tmp_path) not in json.dumps(proposal)
    before = path.stat()
    replacement = tmp_path / "new.py"
    replacement.write_bytes(b"x" * len(original))
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    replacement.replace(path)
    assert client.request("/api/approve", approval(proposal))[0] == 409
    assert not (tmp_path / "outputs").exists()
    assert {call["host"] for call in remote.calls()} == {"lab-gpu"}


@pytest.fixture
def kitchen(plugin_site, simulators):
    import shlex
    import sys
    from test_model_types_as_processes import SIMULATOR, WRAPPER
    from test_plugin_simulators import enable, preview_simulator

    admin = visitor(plugin_site("admin"))
    start = f'{shlex.quote(sys.executable)} "$ROBOT_TESTBED_PLUGIN_FOLDER/scene.py" {shlex.quote(str(WRAPPER))}'
    manifest = {"name": "kitchen", "description": "Remote test kitchen", "test_level": "simulation",
                "capabilities": ["camera", "instruction", "end-effector-command", "skill-executor"],
                "action_space": "end-effector-delta", "options": ["camera_size"],
                "launch_recipe": {"start": start}, "time_limits": {"start_up": 20, "step": 10, "scenario": 60},
                "task_instruction": "put the bowl on the plate"}
    status, review = preview_simulator(admin, {"manifest.json": json.dumps(manifest), "scene.py": SIMULATOR})
    assert status == 200, review
    enable(admin, review)
    return admin


def wait_for(client, path, condition):
    import time
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        status, state = client.request(path)
        assert status == 200
        if condition(state):
            return state
        time.sleep(.1)
    pytest.fail(f"Last run status {state['status']}")


@pytest.mark.parametrize("index, family, model_file", [(0, "vla", "vision.py"), (1, "llm-planner", "plan.py")])
def test_a_registered_model_runs_on_the_selected_machine_and_returns_the_worker_hash(
        plugin_site, registered, remote, kitchen, tmp_path, index, family, model_file):
    import hashlib
    from test_plugin_simulators import approval

    url = plugin_site(**registered)
    client, other = visitor(url), visitor(url)
    choice = selection(client, index, "kitchen")
    assert other.request("/api/propose", choice)[0] == 404
    for bad in ("machine", "output_folder", "path", "launch_recipe"):
        assert client.request("/api/propose", dict(choice, **{bad: "other"}))[0] == 400
    status, proposal = client.request("/api/propose", choice)
    assert status == 200, proposal
    assert proposal["model"]["machine"] == "lab-gpu" and proposal["model"]["model_type"] == family
    assert not (tmp_path / "outputs").exists()
    status, result = client.request("/api/approve", approval(proposal))
    assert status == 202, result
    path = "/api/runs/" + result["id"]
    assert other.request(path)[0] == 404
    state = wait_for(client, path, lambda r: r["status"] in ("complete", "failed"))
    assert state["status"] == "complete", state
    report = state["report"]
    assert report["runtime"] == "ssh" and report["model"]["machine"] == "lab-gpu"
    expected = hashlib.sha256((tmp_path / model_file).read_bytes()).hexdigest()
    assert report["model"]["sha256"] == report["sha256"] == expected
    assert report["baseline"]["outcome"] == "pass" and report["scenarios"][0]["outcome"] == "fail"
    assert str(tmp_path) not in json.dumps(state)
    assert {call["host"] for call in remote.calls()} == {"lab-gpu"}
    assert len(list((tmp_path / "outputs").glob("*/report.json"))) == 1
    assert not list((tmp_path / "private").rglob(model_file))
    assert other.request(state["report_url"])[0] == 404
    text = client.request(state["report_url"])[1]
    assert expected in text and "lab-gpu" in text and str(tmp_path) not in text


def queued(client):
    from test_plugin_simulators import approval
    choice = selection(client, simulator="kitchen")
    status, proposal = client.request("/api/propose", choice)
    assert status == 200, proposal
    status, run = client.request("/api/approve", approval(proposal))
    assert status == 202
    path = "/api/runs/" + run["id"]
    state = wait_for(client, path, lambda r: r.get("stage") == "queued" or r["status"] in ("complete", "failed"))
    assert state.get("stage") == "queued" and "run_folder" not in json.dumps(state)
    return path


@pytest.fixture
def cluster(registered, remote):
    remote.with_slurm(queue=120)
    registered["machines"]["lab-gpu"].scheduler = "slurm"
    for item in registered["model_catalog"]["models"]:
        item["model"]["time_limits"]["job_wall_time"] = 1800
    return registered


def test_only_the_owner_can_see_and_cancel_a_queued_job(plugin_site, kitchen, cluster, remote):
    url = plugin_site(**cluster)
    client, other = visitor(url), visitor(url)
    path = queued(client)
    assert other.request(path + "/cancel", {})[0] == 404
    assert client.request(path + "/cancel", {})[0] == 202
    state = wait_for(client, path, lambda r: r["status"] in ("cancelled", "failed"))
    assert state["status"] == "cancelled"
    assert [job["state"] for job in remote.jobs().values()] == ["CANCELLED"]


def test_worker_refuses_a_replaced_file_before_launch_after_waiting_in_a_queue(
        plugin_site, kitchen, cluster, remote, tmp_path):
    client = visitor(plugin_site(**cluster))
    path = queued(client)
    marker = tmp_path / "model-started"
    (tmp_path / "vision.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    remote.release_queue()
    state = wait_for(client, path, lambda r: r["status"] in ("complete", "failed"))
    assert not marker.exists()
    assert state["status"] == "failed" and "lab-gpu" in state["error"]
    assert str(tmp_path) not in json.dumps(state)


def test_group_outputs_are_distinct_and_changed_cache_notes_stay_private(
        plugin_site, registered, kitchen, remote, tmp_path):
    from test_plugin_simulators import approval, install
    from test_remote_runs import hash_cache

    cache = hash_cache(remote)
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({str((tmp_path / "vision.py").resolve()): {
        "sha256": "a" * 64, "inode": "1:1", "size": 4, "mtime_ns": 0, "ctime_ns": 0}}))
    install(kitchen, {"kind": "environment", "simulator": "kitchen", "id": "small",
                      "label": "Small camera", "options": {"camera_size": 24}})
    client = visitor(plugin_site(**registered))
    choice = dict(selection(client, simulator="kitchen"), environments=["default", "small"])
    status, proposal = client.request("/api/propose", choice)
    assert status == 200
    status, run = client.request("/api/approve", approval(proposal))
    assert status == 202
    state = wait_for(client, "/api/runs/" + run["id"], lambda r: r["status"] in ("complete", "failed", "partial"))
    assert state["status"] == "complete", state
    assert len(list((tmp_path / "outputs").glob("*/report.json"))) == 2
    assert len({item["report_url"] for item in state["results"]}) == 2
    assert [item["report"]["preset"]["id"] for item in state["results"]] == ["default", "small"]
    assert state["results"][0]["report"]["verified"] is False
    assert str(tmp_path) not in json.dumps(state)


def test_a_refused_connection_or_outside_output_folder_never_falls_back_to_local(
        plugin_site, registered, remote, tmp_path, monkeypatch):
    from test_model_types_as_processes import stub_scene

    stub_scene(tmp_path, monkeypatch)
    client = visitor(plugin_site(**registered))
    choice = selection(client)
    monkeypatch.setenv("FAKE_SSH_MODES", '{"lab-gpu":"refuse"}')
    status, error = client.request("/api/propose", choice)
    assert status == 409 and "connection" in error["error"] and "lab-gpu" in error["error"]
    assert str(tmp_path) not in str(error)
    monkeypatch.delenv("FAKE_SSH_MODES")
    registered["model_catalog"]["models"][0]["model"]["output_folder"] = str(tmp_path / "not-permitted")
    client = visitor(plugin_site(**registered))
    status, error = client.request("/api/propose", selection(client))
    assert status == 409 and "permitted" in error["error"] and "lab-gpu" in error["error"]
    assert str(tmp_path) not in str(error)
    assert not list(tmp_path.rglob("report.json"))


def test_remote_model_start_failure_is_identified_without_leaking_worker_details(
        plugin_site, registered, remote, kitchen, tmp_path):
    from test_plugin_simulators import approval

    (tmp_path / "plan.py").write_text('raise SystemExit("private startup details " + __file__)')
    client = visitor(plugin_site(**registered))
    status, proposal = client.request("/api/propose", selection(client, 1, "kitchen"))
    assert status == 200, proposal
    status, run = client.request("/api/approve", approval(proposal))
    assert status == 202
    state = wait_for(client, "/api/runs/" + run["id"], lambda r: r["status"] in ("complete", "failed"))
    assert state["status"] == "failed"
    assert "model" in state["error"].lower() and "simulator" not in state["error"].lower()
    assert "private startup details" not in str(state) and str(tmp_path) not in str(state)
