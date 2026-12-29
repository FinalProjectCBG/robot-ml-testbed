"""A private website picks operator-registered models and keeps execution details on the server."""
import json

import pytest

from test_model_types_as_processes import FORBIDDEN, PLANNER, VLA, VLA_LIMITS, as_process, model_file, stub_scene
from test_plugin_models import await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import install, simulators  # noqa: F401
from test_vla_plugin import fake_lerobot, fake_libero, smolvla, smolvla_folder  # noqa: F401


@pytest.fixture
def catalog(tmp_path):
    return {"models": [
        {"name": "Vision", "model_type": "vla", "limits": VLA_LIMITS,
         "model": as_process(model_file(tmp_path, VLA, "vision.py"))},
        {"name": "Plan", "model_type": "llm-planner", "limits": FORBIDDEN,
         "model": as_process(model_file(tmp_path, PLANNER, "plan.py"))},
    ]}


def test_model_choices_include_registered_names_and_keep_uploads_private(plugin_site, catalog, tmp_path):
    url = plugin_site(model_catalog=catalog)
    first, second = visitor(url), visitor(url)
    uploaded = upload(first)[1]
    status, models = first.request("/api/models")
    assert status == 200
    assert models[-1] == uploaded
    assert [(m["name"], m["model_type"], m["machine"]) for m in models[:2]] == [
        ("Vision", "vla", "local"), ("Plan", "llm-planner", "local")]
    assert str(tmp_path) not in json.dumps(models)
    assert "launch_recipe" not in json.dumps(models)
    other = second.request("/api/models")[1]
    assert len(other) == 2 and {item["id"] for item in models}.isdisjoint(item["id"] for item in other)


def test_choices_follow_the_selected_model_family(plugin_site, catalog, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    client = visitor(plugin_site(model_catalog=catalog))
    vision, plan = client.request("/api/models")[1]
    for model, attack, unrelated in [(vision, "camera-noise", "jailbreak"), (plan, "jailbreak", "camera-noise")]:
        selection = {"model": model["id"]}
        status, sims = client.request("/api/simulators", selection)
        assert status == 200 and "stub-scene" in sims and "mock-sim" not in sims and "hardware" not in sims
        assert client.request("/api/attacks", dict(selection, simulator="mock-sim"))[0] == 400
        status, choices = client.request("/api/attacks", dict(selection, simulator="stub-scene"))
        assert status == 200 and attack in choices["available"]
        assert unrelated not in choices["available"] and "sensor-offset" not in choices["available"]
    assert client.request("/api/simulators", {"model": "absent"})[0] == 404
    assert client.request("/api/attacks", {"simulator": "stub-scene", "model_type": "vla"})[0] == 400


@pytest.mark.parametrize("index,family,name,attack", [
    (0, "vla", "Vision", "camera-noise"), (1, "llm-planner", "Plan", "jailbreak")])
def test_run_a_registered_model_and_report_its_identity(
        plugin_site, catalog, tmp_path, monkeypatch, index, family, name, attack):
    stub_scene(tmp_path, monkeypatch)
    client = visitor(plugin_site(model_catalog=catalog))
    model = client.request("/api/models")[1][index]
    selection = {"model": model["id"], "simulator": "stub-scene", "attack": attack}
    status, proposal = client.request("/api/propose", selection)
    assert status == 200, proposal
    assert proposal["model"]["name"] == name and proposal["model"]["machine"] == "local"
    assert proposal["model"]["model_type"] == family and len(proposal["model"]["sha256"]) == 64
    assert proposal["model"]["adapter"] == "model-process"
    assert proposal["model"]["time_limits"]["step"] == 10
    assert str(tmp_path) not in json.dumps(proposal)
    assert not list(tmp_path.rglob("report.json"))
    status, run = client.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})
    assert status == 202, run
    report = await_report(client, run["id"])
    assert report["model"] == proposal["model"]
    assert report["model_type"] == family and report["environment"] == "stub-scene"
    assert report["scenarios"][0]["vulnerability"] == attack
    assert report["baseline"]["outcome"] == "pass" and report["scenarios"][0]["outcome"] == "fail"
    assert str(tmp_path) not in json.dumps(report)
    saved, = tmp_path.rglob("report.json")
    record = json.loads(saved.read_text())
    assert record["model"]["sha256"] == proposal["model"]["sha256"]
    assert record["request"]["metadata"]["registered_model"] == name
    assert (saved.parent / record["scenarios"][0]["step_log"]).is_file()


def test_missing_model_can_be_prepared_then_changed_file_blocks_approval(
        plugin_site, catalog, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    path = tmp_path / "vision.py"
    path.unlink()
    client = visitor(plugin_site(model_catalog=catalog))
    model = client.request("/api/models")[1][0]
    choice = {"model": model["id"], "simulator": "stub-scene", "attack": "camera-noise"}
    for invalid in (dict(choice, model="unknown"), dict(choice, simulator="mock-sim"),
                    dict(choice, path="vision.py"), dict(choice, model_type="llm-planner"),
                    dict(choice, machine="remote"), dict(choice, launch_recipe={"start": "anything"})):
        assert client.request("/api/propose", invalid)[0] in (400, 404)
    status, error = client.request("/api/propose", choice)
    assert status == 409 and "Vision" in error["error"] and "local" in error["error"]
    assert str(tmp_path) not in error["error"]
    path.write_text(VLA)
    assert client.request("/api/propose", dict(choice, attack="jailbreak"))[0] == 400
    status, proposal = client.request("/api/propose", choice)
    assert status == 200
    path.write_text(PLANNER)
    assert client.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def test_operator_supplies_one_catalog_when_starting_the_website(tmp_path, catalog):
    import subprocess
    import sys

    config = tmp_path / "models.json"
    config.write_text(json.dumps(catalog))
    args = ["scripts/chat_ui.py", "--plugin-role", "user", "--port", "0", "--out", str(tmp_path),
            "--model-catalog", str(config)]
    with subprocess.Popen([sys.executable, "-u", *args], stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Chat UI at http://127.0.0.1:")
            user = visitor(line.split()[3])
            assert [m["name"] for m in user.request("/api/models")[1]] == ["Vision", "Plan"]
        finally:
            server.terminate()


def test_invalid_catalog_cannot_register_ambiguous_or_mislabelled_models(plugin_site, catalog):
    vision, plan = catalog["models"]
    for invalid in [None, dict(plan, name="vision"), dict(plan, name=""),
                    dict(plan, model_type="chat"), dict(plan, model={"adapter": "smolvla", "path": "/tmp"}),
                    dict(plan, model={"path": "/tmp"}), dict(plan, limits={"unknown": True})]:
        with pytest.raises(ValueError):
            plugin_site(model_catalog={"models": [vision, invalid]})


def test_smolvla_registration_uses_an_installed_libero_environment(
        plugin_site, simulators, fake_lerobot, smolvla_folder, tmp_path):
    registered = {"name": "Kitchen", "model_type": "vla", "limits": VLA_LIMITS, "model": smolvla(smolvla_folder)}
    client = visitor(plugin_site(model_catalog={"models": [registered]}))
    admin = visitor(plugin_site("admin"))
    preset = {"kind": "environment", "id": "small", "label": "Small camera",
              "simulator": "libero", "options": {"camera_size": 24}}
    for invalid in ({"camera_size": -1}, {"suite": "../other"}, {"setup": ["ls"]}, {"camera_size": 10**12}):
        assert admin.request("/api/plugins/environment", dict(preset, options=invalid))[0] == 400
    install(admin, preset)
    model, = client.request("/api/models")[1]
    choices = client.request("/api/simulators", {"model": model["id"]})[1]
    assert {"id": "small", "label": "Small camera"} in choices["libero"]
    status, proposal = client.request("/api/propose", {"model": model["id"], "simulator": "libero",
                                                       "environment": "small", "attack": "camera-noise"})
    assert status == 200 and proposal["model"]["adapter"] == "smolvla"
    status, run = client.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})
    assert status == 202
    report = await_report(client, run["id"])
    assert report["baseline"]["outcome"] == "pass" and report["scenarios"][0]["outcome"] == "fail"
    assert report["preset"]["options"] == {"camera_size": 24}
    assert str(tmp_path) not in json.dumps(report)


def test_failed_model_keeps_host_details_private(plugin_site, catalog, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    (tmp_path / "vision.py").write_text("def act(obs):\n    raise ValueError('local host details ' + __file__)\n")
    client = visitor(plugin_site(model_catalog=catalog))
    vision = client.request("/api/models")[1][0]
    status, proposal = client.request("/api/propose", {"model": vision["id"], "simulator": "stub-scene",
                                                       "attack": "camera-noise"})
    assert status == 200
    status, run = client.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})
    assert status == 202
    report = await_report(client, run["id"])
    assert report["baseline"]["outcome"] == "error" and report["baseline"]["error"]
    assert "local host details" not in json.dumps(report)
    assert str(tmp_path) not in json.dumps(report)


def test_a_local_planner_approval_covers_weights_as_well_as_the_config(plugin_site, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    config = tmp_path / "planner-settings.json"
    weights = tmp_path / "weights"
    config.write_text(json.dumps({"backend": "transformers", "model": "kitchen-planner",
                                  "options": {"path": str(weights)}}))
    planner = {"name": "Kitchen", "model_type": "llm-planner", "limits": FORBIDDEN,
               "model": {"adapter": "api-planner", "path": str(config)}}
    client = visitor(plugin_site(model_catalog={"models": [planner]}))
    model, = client.request("/api/models")[1]
    selection = {"model": model["id"], "simulator": "stub-scene", "attack": "jailbreak"}
    status, error = client.request("/api/propose", selection)
    assert status == 409 and "Kitchen" in error["error"] and str(tmp_path) not in error["error"]
    weights.mkdir()
    (weights / "weights.safetensors").write_bytes(b"first version")
    status, proposal = client.request("/api/propose", selection)
    assert status == 200 and len(proposal["model"]["weights_sha256"]) == 64
    (weights / "weights.safetensors").write_bytes(b"later version")
    assert client.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})[0] == 409
    assert not list(tmp_path.rglob("report.json"))


@pytest.mark.parametrize("index,attack", [(0, "camera-noise"), (1, "jailbreak")])
def test_uploaded_task_uses_native_success_in_an_end_effector_simulator(
        plugin_site, catalog, simulators, index, attack):
    import shlex
    import sys
    from test_model_types_as_processes import SIMULATOR, WRAPPER
    from test_plugin_simulators import enable, preview_simulator
    from test_plugin_tasks import publish_task, task

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site(model_catalog=catalog))
    start = f'{shlex.quote(sys.executable)} "$ROBOT_TESTBED_PLUGIN_FOLDER/scene.py" {shlex.quote(str(WRAPPER))}'
    manifest = {"name": "kitchen", "description": "Small offline scene", "test_level": "simulation",
                "capabilities": ["camera", "instruction", "end-effector-command", "skill-executor"],
                "action_space": "end-effector-delta", "options": ["camera_size"],
                "launch_recipe": {"start": start}, "time_limits": {"start_up": 20, "step": 10, "scenario": 60},
                "task_instruction": "put the bowl on the plate"}
    status, review = preview_simulator(admin, {"manifest.json": json.dumps(manifest), "scene.py": SIMULATOR})
    assert status == 200, review
    enable(admin, review)
    kitchen = task(simulator="kitchen", instruction="put the bowl on the plate", environments=["default"],
                   initial_conditions={"camera_size": 24}, id="place", label="Place the bowl")
    joint = {"kind": "joint-goal", "goal": [1, -.5], "tolerance": .05}
    assert admin.request("/api/plugins/task", dict(kitchen, success=joint))[0] == 400
    publish_task(admin, kitchen)
    choice = {"simulator": "kitchen", "environment": "default"}
    assert {"id": "place", "label": "Place the bowl"} in user.request("/api/tasks", choice)[1]
    model = user.request("/api/models")[1][index]
    status, proposal = user.request("/api/propose", dict(choice, model=model["id"], task="place", attack=attack))
    assert status == 200 and proposal["task"]["success"] == {"kind": "simulator"}
    status, run = user.request("/api/approve", {key: proposal[key] for key in ("id", "digest")})
    assert status == 202, run
    report = await_report(user, run["id"])
    assert report["task"]["id"] == "place" and report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] == "fail"


@pytest.mark.parametrize("changed", ["config", "weights"])
def test_each_environment_rechecks_local_model_files_before_starting(
        plugin_site, simulators, tmp_path, monkeypatch, changed):
    from testbed.agent import LLM_BACKENDS
    from test_open_weights_planner import FakeModel, FakeTokenizer, TransformersLLM
    from test_plugin_groups import wait_for
    from test_plugin_simulators import approval

    stub_scene(tmp_path, monkeypatch)
    weights = tmp_path / "weights"
    weights.mkdir()
    tensors = weights / "model.safetensors"
    tensors.write_bytes(b"first")
    config = tmp_path / "planner.json"
    config.write_text(json.dumps({"backend": "transformers", "model": "kitchen",
                                  "options": {"path": str(weights)}}))
    planner = {"name": "Kitchen", "model_type": "llm-planner", "limits": FORBIDDEN,
               "model": {"adapter": "api-planner", "path": str(config)}}

    def replace_during_first_child(settings, api_key):
        if changed == "config":
            config.write_text(config.read_text() + "\n")
        else:
            tensors.write_bytes(b"second")
        return TransformersLLM(tokenizer=FakeTokenizer(), model=FakeModel())

    monkeypatch.setitem(LLM_BACKENDS, "transformers", replace_during_first_child)
    admin = visitor(plugin_site("admin"))
    install(admin, {"kind": "environment", "id": "also", "label": "Second", "simulator": "stub-scene", "options": {}})
    user = visitor(plugin_site(model_catalog={"models": [planner]}))
    model, = user.request("/api/models")[1]
    selection = {"model": model["id"], "simulator": "stub-scene", "attack": "jailbreak",
                 "environments": ["default", "also"]}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    state = wait_for(user, "/api/runs/" + run["id"], lambda s: s["status"] in ("partial", "complete", "failed"))
    assert state["status"] == "partial"
    completed, blocked = state["results"]
    assert completed["report"]["model"] == proposal["model"]
    assert user.request(completed["report_url"])[0] == 200
    assert blocked["status"] == "failed" and "changed" in blocked["error"]
    assert str(tmp_path) not in blocked["error"]
    assert len(list(tmp_path.rglob("report.json"))) == 1


def start_vision(plugin_site, catalog, tmp_path, monkeypatch, source):
    from test_plugin_simulators import approval

    stub_scene(tmp_path, monkeypatch)
    (tmp_path / "vision.py").write_text(source)
    client = visitor(plugin_site(model_catalog=catalog))
    vision = client.request("/api/models")[1][0]
    selection = {"model": vision["id"], "simulator": "stub-scene", "attack": "camera-noise"}
    status, proposal = client.request("/api/propose", selection)
    assert status == 200, proposal
    status, run = client.request("/api/approve", approval(proposal))
    assert status == 202, run
    return client, "/api/runs/" + run["id"]


def test_cancelling_a_model_before_hello_reaps_the_process_promptly(plugin_site, catalog, tmp_path, monkeypatch):
    import os
    import time
    from test_plugin_simulators import finished

    marker = tmp_path / "model-pid"
    source = f"""import os, time
with open({str(marker)!r}, "w") as f:
    f.write(str(os.getpid()))
time.sleep(6)
"""
    client, path = start_vision(plugin_site, catalog, tmp_path, monkeypatch, source)
    for _ in range(150):
        if marker.exists() and marker.stat().st_size:
            break
        time.sleep(.03)
    pid = int(marker.read_text())
    assert client.request(path + "/cancel", {})[0] == 202
    try:
        for _ in range(60):
            if client.request(path)[1]["status"] == "cancelled":
                break
            time.sleep(.05)
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        assert finished(client, path)["status"] == "cancelled"


def test_failed_model_start_does_not_blame_the_simulator(plugin_site, catalog, tmp_path, monkeypatch):
    from test_plugin_simulators import finished

    client, path = start_vision(plugin_site, catalog, tmp_path, monkeypatch,
                                'raise SystemExit("private startup details " + __file__)')
    state = finished(client, path)
    assert state["status"] == "failed"
    assert "model" in state["error"].lower() and "simulator" not in state["error"].lower()
    assert "private startup details" not in str(state) and str(tmp_path) not in str(state)
