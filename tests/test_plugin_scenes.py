"""Reviewed scene files belong to one simulator, alongside standalone reset settings."""
from test_plugin_models import visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import grid, preview_simulator, simulators  # noqa: F401
from test_plugin_uploads import changed
from test_remote_runs import remote  # noqa: F401


WEST = {"id": "west", "label": "West scene", "file": "worlds/west.txt"}
NORTH = {"id": "north", "label": "North scene", "file": "worlds/north.txt"}


def worlds(scenes):
    return changed({**grid(), "worlds/west.txt": "West", "worlds/north.txt": "North"}, scenes=scenes)


def bad_scenes():
    yield from (None, [], WEST, [True], [{}], [dict(WEST, extra=True)])
    for name in ("default", "../east", "North", "", "x" * 65, "foo\n", 2, None):
        yield [dict(WEST, id=name)]
    for label in ("deFault", "", " West", "West\ncoast", "x" * 101, "a\u200db", 2, None):
        yield [dict(WEST, label=label)]
    for path in ("/west.txt", "../west.txt", "missing", "worlds", "worlds/./west.txt",
                 "worlds//west.txt", "worlds/WEST.txt", "worlds\\west.txt", None, []):
        yield [dict(WEST, file=path)]
    for duplicate in ({"id": "west"}, {"label": "WEST scene"}, {"file": "worlds/west.txt"}):
        yield [WEST, dict(NORTH, **duplicate)]


def test_direct_review_rejects_invalid_or_ambiguous_scenes(plugin_site, simulators):
    admin = visitor(plugin_site("admin"))
    for scenes in bad_scenes():
        assert preview_simulator(admin, worlds(scenes))[0] == 400, scenes
    assert preview_simulator(admin, worlds([WEST, NORTH]))[0] == 200
    assert not list(simulators.iterdir())


def class_scene():
    import json

    files = worlds([WEST])
    manifest = json.loads(files["manifest.json"])
    del manifest["launch_recipe"], manifest["time_limits"]
    files["manifest.json"] = json.dumps(dict(manifest, module="grid_world.py", **{"class": "GridWorld"}))
    return files


def test_class_cannot_claim_scenes_it_would_silently_ignore(plugin_site, simulators):
    status, error = preview_simulator(visitor(plugin_site("admin")), class_scene())
    assert status == 400 and "launch_recipe" in error["error"]


def test_scene_names_share_one_simulator_picker_with_separate_settings(plugin_site, simulators):
    from test_plugin_simulators import enable, install, preset

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    status, review = preview_simulator(admin, worlds([WEST, NORTH]))
    assert status == 200 and review["files"]["worlds/west.txt"] == "West"
    assert "grid-world" not in user.request("/api/simulators")[1]
    enable(admin, review)
    install(admin, preset())
    choices = user.request("/api/simulators")[1]
    assert choices["grid-world"] == [
        {"id": "default", "label": "Default"}, {"id": "east", "label": "East target"},
        {"id": "north", "label": "North scene"}, {"id": "west", "label": "West scene"}]
    assert choices["mock-sim"] == [{"id": "default", "label": "Default"}]
    for conflict in (preset("west", "Another"), preset("another", "WEST Scene")):
        assert admin.request("/api/plugins/environment", conflict)[0] == 409


def test_each_approved_environment_starts_with_its_own_scene_before_hello(
        plugin_site, simulators, monkeypatch, tmp_path):
    from test_plugin_models import upload
    from test_plugin_simulators import approval, enable, finished, install, preset

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    starts = tmp_path / "starts"
    files = worlds([WEST, NORTH])
    files["grid_world.py"] = f'''import os
from pathlib import Path
scene = os.environ.get("ROBOT_TESTBED_SCENE_FILE")
if scene is not None:
    path = Path(scene)
    assert path.is_absolute() and path.parent.parent == Path(__file__).resolve().parent
with open({str(starts)!r}, "a") as log:
    print(path.read_text() if scene is not None else "Default", file=log)
''' + files["grid_world.py"]
    monkeypatch.setenv("ROBOT_TESTBED_SCENE_FILE", str(tmp_path / "unrelated"))
    installed = enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world",
                 "environments": ["north", "default", "west", "east"], "attack": "sensor-offset"}
    for invalid in ({"environments": ["worlds/west.txt"]}, {"environments": ["unknown"]},
                    {"scene_file": "/tmp/other"}, {"simulator": "mock-sim"}):
        assert user.request("/api/propose", dict(selection, **invalid))[0] == 400
    status, proposal = user.request("/api/propose", selection)
    assert status == 200 and proposal["simulator_revision"] == installed["digest"]
    assert [p["label"] for p in proposal["presets"]] == ["North scene", "Default", "West scene", "East target"]
    assert not starts.exists()
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    result = finished(user, "/api/runs/" + run["id"])
    assert result["status"] == "complete", result
    assert [part["report"]["preset"]["id"] for part in result["results"]] == selection["environments"]
    # One fresh process for the baseline and another for the attack, for every environment.
    assert starts.read_text().splitlines() == ["North", "North", "Default", "Default",
                                              "West", "West", "Default", "Default"]


def test_scene_swap_invalidates_the_whole_proposal(plugin_site, simulators, tmp_path):
    from test_plugin_models import upload
    from test_plugin_simulators import approval, enable

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, worlds([WEST, NORTH]))[1])
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world", "environments": ["west", "north"]}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200
    next(simulators.rglob("north.txt")).write_text("Replacement")
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    assert "grid-world" not in user.request("/api/simulators")[1]


def test_simulator_cannot_shadow_settings_left_by_an_earlier_install(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import enable, install, preset

    admin = visitor(plugin_site("admin"))
    enable(admin, preview_simulator(admin, grid())[1])
    install(admin, preset("west", "West target"))
    next(simulators.iterdir()).rename(tmp_path / "old-install")
    for conflict in (WEST, dict(NORTH, label="WEST target")):
        assert preview_simulator(admin, worlds([conflict]))[0] == 409


def test_report_gives_approved_label_and_declared_checksum_without_worker_paths(plugin_site, simulators):
    from test_plugin_models import upload
    from test_plugin_simulators import approval, enable, finished, propose

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = worlds([WEST])
    files["grid_world.py"] = files["grid_world.py"].replace(
        "answer = HELLO", '''answer = dict(HELLO, simulator_details={"scene": "/worker/private.xml", "scene_sha256": "a" * 64})''')
    enable(admin, preview_simulator(admin, files)[1])
    proposal = propose(user, upload(user)[1], "west")
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    state = finished(user, "/api/runs/" + run["id"])
    status, text = user.request(state["report_url"])
    assert status == 200 and "West scene" in text and "a" * 64 in text
    assert "declared by the simulator" in text and "/worker/private.xml" not in text + str(state)


def test_fake_ssh_starts_from_the_workers_verified_copy_of_the_scene(plugin_site, simulators, remote, tmp_path):
    import pytest
    from testbed import run_request
    from test_plugin_simulators import enable
    from test_remote_runs import registry, remote_model, request

    admin = visitor(plugin_site("admin"))
    files = worlds([NORTH])
    outputs = tmp_path / "jobs"
    files["grid_world.py"] = f'''import os
from pathlib import Path
scene = Path(os.environ["ROBOT_TESTBED_SCENE_FILE"])
assert scene == Path(__file__).resolve().parent / "worlds" / "north.txt"
assert Path({str(outputs)!r}).resolve() in scene.parents
assert scene.read_text() == "North"
''' + files["grid_world.py"]
    enable(admin, preview_simulator(admin, files)[1])
    test = request(remote_model(outputs), environment="grid-world", scene="north", scenarios=["sensor-offset"])
    machines = registry(tmp_path, scheduler="none")
    for invalid in ("worlds/north.txt", "west", None, ["north"]):
        with pytest.raises(ValueError, match="scene"):
            run_request(dict(test, scene=invalid), machines=machines)
    assert not remote.calls()
    report = run_request(test, machines=machines, output_dir=tmp_path / "local")
    assert report["runtime"] == "ssh"
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert report["scenarios"][0]["outcome"] == "fail"
