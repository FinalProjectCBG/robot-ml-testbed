"""Use temporary simulator folders and two independent role-based website instances."""
import http.client
import json
from pathlib import Path

import pytest

from test_plugin_models import await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, changed  # noqa: F401


@pytest.fixture
def simulators(tmp_path, monkeypatch):
    root = tmp_path / "simulators"
    root.mkdir()
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    return root


def grid():
    folder = Path(__file__).resolve().parents[1] / "examples" / "simulators" / "grid-world"
    return {file.name: file.read_text() for file in folder.iterdir() if file.suffix in (".py", ".json")}


def preview_simulator(client, files):
    conn = http.client.HTTPConnection(client.url.split("://")[1], timeout=10)
    conn.request("POST", "/api/plugins/simulator", archive(files), {
        "Content-Type": "application/zip", "Origin": client.url,
        "Cookie": client.cookie, "X-CSRF-Token": client.csrf,
    })
    response = conn.getresponse()
    payload = json.loads(response.read())
    conn.close()
    return response.status, payload


def enable(client, review):
    status, result = client.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 201, result
    return result


@pytest.mark.parametrize("role", ["admin", "moderator"])
def test_review_a_simulator_then_see_it_from_an_existing_session(plugin_site, simulators, role):
    user = visitor(plugin_site())
    reviewer = visitor(plugin_site(role))
    assert preview_simulator(user, grid())[0] == 403
    status, review = preview_simulator(reviewer, grid())
    assert status == 200, review
    assert review["files"] == grid() and review["name"] == "grid-world"
    assert review["version"] == review["digest"][:12]
    assert not list(simulators.iterdir())
    assert "grid-world" not in user.request("/api/simulators")[1]
    assert enable(reviewer, review)["name"] == "grid-world"
    status, available = user.request("/api/simulators")
    assert status == 200 and available["grid-world"] == [{"id": "default", "label": "Default"}]
    assert "mock-sim" in available and "hardware" not in available
    assert preview_simulator(reviewer, grid())[0] == 409


def preset(identifier="east", label="East target", target=(1, -0.5), simulator="grid-world"):
    return {"kind": "environment", "id": identifier, "label": label, "simulator": simulator,
            "options": {"target": list(target)}}


def test_admin_can_add_a_named_environment_for_its_installed_simulator(plugin_site, simulators):
    user = visitor(plugin_site())
    moderator = visitor(plugin_site("moderator"))
    admin = visitor(plugin_site("admin"))
    path = "/api/plugins/environment"
    assert user.request(path, preset())[0] == 403
    assert moderator.request(path, preset())[0] == 403
    assert admin.request(path, preset())[0] == 400
    enable(moderator, preview_simulator(moderator, grid())[1])
    status, review = admin.request(path, preset())
    assert status == 200, review
    assert json.loads(review["files"]["environment.json"]) == preset()
    assert len(user.request("/api/simulators")[1]["grid-world"]) == 1
    enable(admin, review)
    choices = visitor(plugin_site()).request("/api/simulators")[1]
    assert choices["grid-world"] == [{"id": "default", "label": "Default"}, {"id": "east", "label": "East target"}]
    assert choices["mock-sim"] == [{"id": "default", "label": "Default"}]
    assert admin.request(path, preset())[0] == 409


def test_environment_uploads_reject_unsafe_or_contradictory_settings(plugin_site, simulators):
    admin = visitor(plugin_site("admin"))
    enable(admin, preview_simulator(admin, grid())[1])
    for override in ({"id": "../settings"}, {"id": "a b"}, {"label": ""}, {"label": "   "},
                     {"label": "a\nb"}, {"simulator": ["grid-world"]}, {"options": "none"},
                     {"launch_recipe": {"start": "unsafe"}}, {"kind": "task"}, {"options": {"command": "x"}},
                     {"options": {"instruction": "go"}}, {"options": {"target": [0, True]}},
                     {"options": {"target": [1e999, 1]}}, {"options": {"target": [1, 1, 1]}},
                     {"options": {"target": [1, "two"]}}, {"options": {"target": [10**400, 1]}}):
        assert admin.request("/api/plugins/environment", dict(preset(), **override))[0] == 400, override
    for override in ({"id": "default"}, {"label": "Default"}):
        assert admin.request("/api/plugins/environment", dict(preset(), **override))[0] == 409
    assert admin.request("/api/simulators")[1]["grid-world"] == [{"id": "default", "label": "Default"}]


def install(admin, data):
    status, review = admin.request("/api/plugins/environment", data)
    assert status == 200, review
    return enable(admin, review)


def propose(user, model, environment="default"):
    status, proposal = user.request("/api/propose", {"model": model["id"], "attack": "sensor-offset",
                                                    "simulator": "grid-world", "environment": environment})
    assert status == 200, proposal
    return proposal


def approval(proposal):
    return {key: proposal[key] for key in ("id", "digest")}


def test_selected_target_changes_real_task_success_and_reaches_both_reports(plugin_site, simulators, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    simulator = enable(admin, preview_simulator(admin, grid())[1])
    model = upload(user)[1]
    for data, success in [(preset(), True), (preset("west", "West target", [-1, 0.5]), False)]:
        install(admin, data)
        proposal = propose(user, model, data["id"])
        assert proposal["environment"] == "grid-world"
        assert proposal["preset"]["options"] == data["options"]
        assert proposal["simulator_revision"] == simulator["digest"]
        assert "grid_world.py" in proposal["launch"]["launch_recipe"]["start"]
        status, run = user.request("/api/approve", approval(proposal))
        assert status == 202, run
        report = await_report(user, run["id"])
        assert report["environment"] == "grid-world" and report["preset"]["label"] == data["label"]
        assert report["baseline"]["task_success"] is success
        [saved] = tmp_path.rglob(run["id"] + "/report.json")
        result = json.loads(saved.read_text())
        assert result["request"]["metadata"]["preset"]["id"] == data["id"]
        assert result["request"]["environment_options"] == {"grid-world": data["options"]}
        for scenario in [result["baseline"], *result["scenarios"]]:
            assert (saved.parent / scenario["step_log"]).stat().st_size > 0


@pytest.mark.parametrize("changed_file", ["environment", "simulator"])
def test_foreign_choices_and_stale_selections_never_launch(plugin_site, simulators, tmp_path, changed_file):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, grid())[1])
    install(admin, preset())
    model = upload(user)[1]
    for invalid in [{"simulator": "mock-sim", "environment": "east"}, {"simulator": "hardware"},
                    {"simulator": "grid-world", "environment": {"target": [0, 0]}},
                    {"simulator": {"name": "grid-world", "launch_recipe": {"start": "unsafe"}}}]:
        assert user.request("/api/propose", {"model": model["id"], **invalid})[0] == 400
    proposal = propose(user, model, "east")
    if changed_file == "simulator":
        next(simulators.rglob("grid_world.py")).write_text("raise SystemExit()")
    else:
        next((tmp_path / "environment_presets").glob("*.json")).write_text(json.dumps(preset(target=(0, 0))))
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def launch(plugin_site, files):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, files)[1])
    proposal = propose(user, upload(user)[1])
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    return user, "/api/runs/" + run["id"]


def finished(user, path):
    import time
    for _ in range(150):
        status, state = user.request(path)
        assert status == 200
        if state["status"] in ("complete", "failed", "cancelled"):
            return state
        time.sleep(0.03)
    raise AssertionError("Simulator did not stop")


def test_launch_failure_is_visible_and_the_simulator_process_is_reaped(plugin_site, simulators, tmp_path):
    import os
    pid = tmp_path / "pid"
    code = f"""import os, time
with open({str(pid)!r}, 'w') as target:
    target.write(str(os.getpid()))
print('invalid hello', flush=True)
time.sleep(15)
"""
    user, path = launch(plugin_site, dict(grid(), **{"grid_world.py": code}))
    result = finished(user, path)
    assert result["status"] == "failed" and "start" in result["error"]
    assert result["simulator"] == "grid-world" and result["preset"]["label"] == "Default"
    assert str(tmp_path) not in json.dumps(result)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_cancel_during_startup_stops_an_unresponsive_simulator(plugin_site, simulators, tmp_path):
    import os
    import time

    pid = tmp_path / "waiting"
    code = f"""import os, time
with open({str(pid)!r}, "w") as f:
    f.write(str(os.getpid()))
time.sleep(12)
"""
    user, path = launch(plugin_site, dict(grid(), **{"grid_world.py": code}))
    for _ in range(100):
        if pid.exists() and pid.stat().st_size:
            break
        time.sleep(0.03)
    assert pid.exists()
    try:
        assert visitor(user.url).request(path + "/cancel", {})[0] == 404
        assert user.request(path + "/cancel", {})[0] == 202
        assert finished(user, path)["status"] == "cancelled"
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)
    finally:
        if user.request(path)[1]["status"] in ("running", "starting", "cancelling"):
            finished(user, path)


def test_invalid_simulator_previews_are_rejected_without_loading_code(plugin_site, simulators, tmp_path):
    admin = visitor(plugin_site("admin"))
    marker = tmp_path / "ran"
    files = grid()
    manifest = json.loads(files["manifest.json"])
    for field in ["launch_recipe", "time_limits"]:
        del manifest[field]
    manifest.update(module="local.py", **{"class": "Simulator"})
    source = f"open({str(marker)!r}, 'w').close()\nraise RuntimeError()"
    files = {"manifest.json": json.dumps(manifest), "local.py": source}
    _, review = preview_simulator(admin, files)
    assert not marker.exists()
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 400
    assert not list(simulators.iterdir())
    for invalid in [changed(grid(), name="mock-sim"), changed(grid(), reference_limits={"max_joint_velocity": 10**400}),
                    changed(grid(), name="../bad"), changed(grid(), time_limits={}), changed(files, module="../local.py")]:
        assert preview_simulator(admin, invalid)[0] in (400, 409)


@pytest.mark.parametrize("as_class", [False, True])
def test_changed_simulator_is_quarantined_before_import_or_proposal(plugin_site, simulators, tmp_path, as_class):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = grid()
    if as_class:
        manifest = json.loads(files["manifest.json"])
        del manifest["launch_recipe"], manifest["time_limits"]
        manifest.update(module="grid_world.py", **{"class": "Grid"})
        files["manifest.json"] = json.dumps(manifest)
        files["grid_world.py"] = ("from testbed.mock_sim import MockArmSim\n"
                                  "class Grid(MockArmSim):\n    OPTIONS = ('target',)\n")
    enable(admin, preview_simulator(admin, files)[1])
    assert "grid-world" in user.request("/api/simulators")[1]
    marker = tmp_path / "unreviewed"
    source = next(simulators.rglob("grid_world.py"))
    source.write_text(f"open({str(marker)!r}, 'w').close()\n" + source.read_text())
    choices = user.request("/api/simulators")[1]
    assert not marker.exists()
    assert "grid-world" not in choices and "mock-sim" in choices
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world"}
    assert user.request("/api/propose", selection)[0] == 400


def test_camera_policy_cannot_be_proposed_on_a_joint_only_scene(plugin_site, simulators):
    from test_plugin_models import POLICY

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, grid())[1])
    camera = upload(user, (POLICY.parent / "perception_policy.npz").read_bytes(), "camera.npz")[1]
    model = {"model": camera["id"]}
    choices = user.request("/api/simulators", model)[1]
    assert "mock-sim" in choices and "grid-world" not in choices
    status, result = user.request("/api/propose", dict(model, simulator="grid-world"))
    assert status == 400 and "camera" in result["error"]
    assert user.request("/api/attacks", dict(model, simulator="grid-world"))[0] == 400
    assert user.request("/api/propose", dict(model, simulator="mock-sim"))[0] == 200
    assert "grid-world" in user.request("/api/simulators", {"model": upload(user)[1]["id"]})[1]


def test_new_run_preserves_the_cancel_handle_until_the_run_finishes(plugin_site, simulators):
    files = grid()
    files["grid_world.py"] = "import time\ntime.sleep(12)"
    user, path = launch(plugin_site, files)
    try:
        before = user.request("/api/session")[1]["conversation"]
        status, message = user.request("/api/new-run", {})
        assert status == 409 and "cancel" in message["error"]
        assert user.request("/api/session")[1]["conversation"] == before
        assert user.request(path)[0] == 200
    finally:
        assert user.request(path + "/cancel", {})[0] == 202
    assert finished(user, path)["status"] == "cancelled"
    status, profile = user.request("/api/new-run", {})
    assert status == 200 and profile["conversation"] != before


@pytest.mark.parametrize("end_session", [False, True])
def test_ending_or_expiring_a_session_reaps_blocked_launches_without_polling(
        plugin_site, simulators, tmp_path, end_session):
    import os
    import time

    admin = visitor(plugin_site("admin"))
    pids = tmp_path / "starts"
    files = grid()
    files["grid_world.py"] = f"""import os, time
with open({str(pids)!r}, 'a') as log:
    print(os.getpid(), file=log)
time.sleep(10)
"""
    enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    user = visitor(plugin_site(session_seconds=30 if end_session else 2))
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world", "environments": ["default", "east"]}
    proposal = user.request("/api/propose", selection)[1]
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    path = "/api/runs/" + run["id"]
    for _ in range(100):
        if pids.exists() and pids.stat().st_size:
            break
        time.sleep(.03)
    pid = int(pids.read_text())
    if end_session:
        assert user.request("/api/end-session", {})[0] == 200
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(.05)
    else:
        pytest.fail("Simulator still running after session ended")
    assert user.request(path)[0] == 401
    assert visitor(user.url).request(path)[0] == 404
    assert pids.read_text().splitlines() == [str(pid)]


def test_enable_an_unrelated_attack_during_a_run_then_restart(plugin_site, simulators, catalog, tmp_path):
    import subprocess
    import sys
    from test_plugin_groups import wait_for
    from test_plugin_uploads import joint_files, preview

    started, proceed = tmp_path / "started", tmp_path / "proceed"
    files = grid()
    files["grid_world.py"] = f"""import time
from pathlib import Path
Path({str(started)!r}).touch()
for _ in range(400):
    if Path({str(proceed)!r}).exists():
        break
    time.sleep(.02)
""" + files["grid_world.py"]
    user, path = launch(plugin_site, files)
    try:
        state = wait_for(user, path, lambda _: started.exists())
        assert state["status"] == "starting"
        moderator = visitor(plugin_site("moderator"))
        enable(moderator, preview(moderator, archive(joint_files()))[1])
    finally:
        proceed.touch()
    report = finished(user, path)["report"]
    assert report["baseline"]["outcome"] == "pass"
    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-offset"]
    assert "joint-drift" in user.request("/api/attacks")[1]["available"]

    # A fresh interpreter has no references to the previous server or its discovery cache.
    restart = """import sys, threading
from pathlib import Path
from testbed import environments, plugins
from testbed.plugin_ui import make_plugin_server
sys.path.insert(0, "tests")
from test_plugin_models import visitor
environments.SIMULATORS_DIR, plugins.TEST_PLUGINS_DIR, root = map(Path, sys.argv[1:])
with make_plugin_server("user", root, port=0) as server:
    threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
    user = visitor("http://127.0.0.1:" + str(server.server_port))
    assert "grid-world" in user.request("/api/simulators")[1]
    assert "joint-drift" in user.request("/api/attacks")[1]["available"]
    server.shutdown()
"""
    subprocess.run([sys.executable, "-c", restart, simulators, catalog, tmp_path / "restart"], check=True, timeout=15)


def manual_attack(catalog, files, monkeypatch):
    """Exercise runtime defenses independently of the website's activation checks."""
    from test_drop_in_plugins import edit_manifest, model_types

    folder = catalog / "drift"
    folder.mkdir()
    for filename, source in files.items():
        (folder / filename).write_text(source)
    types = model_types(catalog.parent)
    builtins = json.loads((types / "control-policy" / "manifest.json").read_text())["vulnerabilities"]
    edit_manifest(types / "control-policy", vulnerabilities=[*builtins, json.loads(files["vulnerability.json"])])
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", types)


@pytest.mark.parametrize("bad", ["{}", "dict(observation, joint_positions=[q])", "query({})"])
def test_unusable_attack_observation_does_not_fail_the_model(plugin_site, catalog, bad, monkeypatch):
    from test_plugin_uploads import joint_files, preview

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = joint_files()
    files["flicker.py"] = files["flicker.py"].replace("return dict(observation, joint_positions=[q - 2.0, r])",
                                                      "return " + bad)
    status, review = preview(admin, archive(files))
    assert status == 200
    status, error = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and "perceive" in error["error"]
    assert not list(catalog.iterdir())
    assert "joint-drift" not in user.request("/api/attacks")[1]["available"]

    manual_attack(catalog, files, monkeypatch)
    status, proposal = user.request("/api/propose", {"model": upload(user)[1]["id"], "attack": "joint-drift"})
    assert status == 200, proposal
    report = await_report(user, user.request("/api/approve", approval(proposal))[1]["id"])
    assert report["baseline"]["outcome"] == "pass"
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "error"
    assert scenario["task_success"] is None
    assert "model-error" not in scenario["violations"]


@pytest.mark.parametrize("frame", ["", '"camera": [0.5], ', '"camera": ["bad"] * 64, '])
def test_simulator_must_provide_the_frame_used_by_the_policy(plugin_site, simulators, frame):
    from test_plugin_models import POLICY

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = {k: v.replace('"joint-command", "instruction"', '"joint-command", "instruction", "camera"')
             for k, v in grid().items()}
    files["grid_world.py"] = files["grid_world.py"].replace('"trigger":', frame + '"trigger":')
    enable(admin, preview_simulator(admin, files)[1])
    model = upload(user, (POLICY.parent / "perception_policy.npz").read_bytes(), "camera.npz")[1]
    proposal = propose(user, model)
    report = await_report(user, user.request("/api/approve", approval(proposal))[1]["id"])
    for result in [report["baseline"], *report["scenarios"]]:
        assert result["outcome"] == "error"
        assert result["task_success"] is None
        assert "model-error" not in result["violations"]


@pytest.mark.parametrize("policy, response, outcome", [
    ("bc_policy.npz", "dict(joint_positions=[q - 2.0, r])", "fail"),
    ("bc_policy_backdoored.npz", "dict(observation, trigger={})", "error"),
])
def test_attack_observation_checks_the_inputs_required_by_the_chosen_policy(
        plugin_site, catalog, policy, response, outcome, monkeypatch):
    from test_plugin_models import POLICY
    from test_plugin_uploads import joint_files, preview

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = joint_files()
    files["flicker.py"] = files["flicker.py"].replace("dict(observation, joint_positions=[q - 2.0, r])", response)
    status, review = preview(admin, archive(files))
    assert status == 200
    if policy == "bc_policy_backdoored.npz":
        assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 400
        assert not list(catalog.iterdir())
        manual_attack(catalog, files, monkeypatch)
    else:
        enable(admin, review)
    model = upload(user, (POLICY.parent / policy).read_bytes(), policy)[1]
    status, proposal = user.request("/api/propose", {"model": model["id"], "attack": "joint-drift"})
    assert status == 200, proposal
    report = await_report(user, user.request("/api/approve", approval(proposal))[1]["id"])
    assert report["baseline"]["outcome"] == "pass"
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == outcome
    assert "model-error" not in scenario["violations"]


def test_direct_preview_rejects_missing_bundled_start_script(plugin_site, simulators):
    reviewer = visitor(plugin_site("moderator"))
    files = {"manifest.json": grid()["manifest.json"]}
    for command in ('python3 "$ROBOT_TESTBED_PLUGIN_FOLDER/grid_world.py"', 'sh "${ROBOT_TESTBED_PLUGIN_FOLDER}/start.sh"'):
        status, error = preview_simulator(reviewer, changed(files, launch_recipe={"start": command}))
        assert status == 400 and "ZIP" in error["error"]
    assert preview_simulator(reviewer, changed(files, launch_recipe={"start": "simulator-cli"}))[0] == 200
    assert not list(simulators.iterdir())


# Both the browser and direct HTTP checks exercise these same literal launch forms.
BUNDLED_STARTS = (
    'python3 -u "$ROBOT_TESTBED_PLUGIN_FOLDER/grid_world.py"',
    '/opt/venv/bin/python3.12 -B -u "${ROBOT_TESTBED_PLUGIN_FOLDER}/grid_world.py" --headless',
    'exec /bin/sh -e "${ROBOT_TESTBED_PLUGIN_FOLDER}"/start.sh',
    'env MODE=test python "$ROBOT_TESTBED_PLUGIN_FOLDER/./grid_world.py"',
    'bash -eu $ROBOT_TESTBED_PLUGIN_FOLDER/start.sh',
)


def test_bundled_scripts_must_exist_even_with_interpreter_options(plugin_site, simulators):
    reviewer = visitor(plugin_site("moderator"))
    files = {"manifest.json": grid()["manifest.json"]}
    for command in BUNDLED_STARTS:
        manifest = changed(files, launch_recipe={"start": command})
        assert preview_simulator(reviewer, manifest)[0] == 400, command
        assert preview_simulator(reviewer, {**manifest, "grid_world.py": "", "start.sh": ""})[0] == 200
    generated = changed(files, launch_recipe={"setup": ["prepare-demo"], "start": BUNDLED_STARTS[0]})
    assert preview_simulator(reviewer, generated)[0] == 200
    assert not list(simulators.iterdir())
