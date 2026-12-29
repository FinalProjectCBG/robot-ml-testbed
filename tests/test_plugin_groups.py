"""One approval covers every selected environment on the private site."""
import json
import time

from test_plugin_models import upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, enable, finished, simulators  # noqa: F401
from test_plugin_tasks import prepare, task
from test_plugin_uploads import catalog  # noqa: F401


def pair(plugin_site):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    prepare(admin)
    enable(admin, admin.request("/api/plugins/task", task())[1])
    return user, {"model": upload(user)[1]["id"], "simulator": "grid-world", "task": "reach",
                  "environments": ["west", "east"], "attacks": ["sensor-offset", "sensor-noise"]}


def test_approve_all_selected_environments_together_and_measure_each_separately(plugin_site, simulators, tmp_path):
    user, selection = pair(plugin_site)
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    assert [p["label"] for p in proposal["presets"]] == ["West target", "East target"]
    assert proposal["task"]["label"] == "Reach the mark"
    assert set(proposal["scenarios"]) == {"sensor-noise", "sensor-offset"}
    assert not list(tmp_path.rglob("report.json"))
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    assert user.request("/api/approve", approval(proposal))[0] == 409
    result = finished(user, "/api/runs/" + run["id"])
    assert result["status"] == "complete", result
    west, east = result["results"]
    for child, name, target, success in [(west, "west", [-1, .5], False), (east, "east", [1, -.5], True)]:
        assert child["status"] == "complete"
        report = child["report"]
        assert report["preset"]["id"] == name and report["preset"]["options"]["target"] == target
        assert report["baseline"]["task_success"] is success
        assert report["task"]["id"] == "reach"
        assert [s["vulnerability"] for s in report["scenarios"]] == proposal["scenarios"]
    saved = sorted(tmp_path.rglob("report.json"))
    assert len(saved) == 2 and saved[0].parent != saved[1].parent
    for path, expected in zip(saved, ["west", "east"]):
        report = json.loads(path.read_text())
        assert report["request"]["metadata"]["preset"]["id"] == expected
        assert (path.parent / report["baseline"]["step_log"]).stat().st_size


def test_all_is_resolved_at_review_and_invalid_or_stale_pairs_never_launch(plugin_site, simulators, tmp_path):
    user, selection = pair(plugin_site)
    for invalid in ({"environments": []}, {"environments": ["east", "east"]},
                    {"environments": ["east", "default"]}, {"environments": ["east", "missing"]},
                    {"attacks": []}, {"attacks": ["sensor-offset", "sensor-offset"]},
                    {"attacks": ["sensor-offset", "missing"]}, {"attack": "sensor-offset"}):
        assert user.request("/api/propose", dict(selection, **invalid))[0] == 400
    status, proposal = user.request("/api/propose", dict(selection, attacks="all"))
    assert status == 200, proposal
    assert "sensor-offset" in proposal["scenarios"] and "stuck-joint" in proposal["scenarios"]
    assert "target-shift" not in proposal["scenarios"] and "target-shift" in proposal["excluded"]
    assert "all" not in proposal["scenarios"]
    for path in (tmp_path / "environment_presets").glob("*.json"):
        if json.loads(path.read_text())["id"] == "east":
            path.write_text("{}")
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def test_all_excludes_a_conflicting_attack_and_never_changes_a_starting_target(plugin_site, simulators, catalog):
    from test_plugin_uploads import archive, changed, joint_files, preview

    user, selection = pair(plugin_site)
    admin = visitor(plugin_site("admin"))
    conflict = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [1, -.5]}})
    enable(admin, preview(admin, archive(conflict))[1])
    status, proposal = user.request("/api/propose", dict(selection, attacks="all"))
    assert status == 200, proposal
    assert "joint-drift" not in proposal["scenarios"]
    assert "conflict" in proposal["excluded"]["joint-drift"]
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    results = finished(user, "/api/runs/" + run["id"])["results"]
    for child in results:
        assert [s["vulnerability"] for s in child["report"]["scenarios"]] == proposal["scenarios"]


def test_report_and_step_links_are_scoped_to_the_exact_child_and_session(plugin_site, simulators, tmp_path):
    user, selection = pair(plugin_site)
    stranger = visitor(user.url)
    review = user.request("/api/propose", selection)[1]
    result = user.request("/api/approve", approval(review))[1]
    children = finished(user, "/api/runs/" + result["id"])["results"]
    links = []
    for child, label in zip(children, ["West target", "East target"]):
        status, report = user.request(child["report_url"])
        assert status == 200
        assert label in report and "Reach the mark" in report and "Reach.npz" in report
        assert "sensor-offset" in report and "sensor-noise" in report
        assert str(tmp_path) not in report
        links.append(child["report_url"])
        summary = child["report"]
        for entry in [summary["baseline"], *summary["scenarios"]]:
            links.append(entry["log_url"])
            status, trace = user.request(entry["log_url"])
            assert status == 200 and "true_positions" in json.loads(trace.splitlines()[0])
    assert len(set(links)) == 8
    for link in links:
        assert stranger.request(link)[0] == 404
        assert user.request(link + "/../../report.json")[0] == 404
    first = sorted(tmp_path.rglob("runs/00-*/trace.jsonl"))[0]
    first.unlink()
    first.symlink_to(next(tmp_path.rglob("*.npz")))
    assert user.request(links[1])[0] == 404


def wait_for(user, path, expected):
    for _ in range(200):
        status, state = user.request(path)
        assert status == 200
        if expected(state):
            return state
        time.sleep(.03)
    raise AssertionError("Expected progress was not reported")


def test_failed_launch_keeps_its_sibling_results(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import grid, install, preset, preview_simulator

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    marker = tmp_path / "already-launched"
    files = grid()
    files["grid_world.py"] = f"""
from pathlib import Path
if not Path({str(marker)!r}).exists():
    Path({str(marker)!r}).touch()
    print("invalid hello", flush=True)
    raise SystemExit(1)
""" + files["grid_world.py"]
    enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world",
                 "environments": ["default", "east"], "attacks": ["sensor-offset"]}
    proposal = user.request("/api/propose", selection)[1]
    result = user.request("/api/approve", approval(proposal))[1]
    state = wait_for(user, "/api/runs/" + result["id"], lambda s: s["status"] in ("complete", "partial", "failed"))
    assert state["status"] == "partial"
    failed, measured = state["results"]
    assert failed["status"] == "failed" and "start" in failed["error"]
    assert failed["preset"]["id"] == "default" and failed["task"] is None
    assert measured["report"]["baseline"]["task_success"] is True
    assert user.request(measured["report_url"])[0] == 200


def test_cancel_during_first_launch_skips_queued_environments(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import grid, install, preset, preview_simulator

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    starts = tmp_path / "starts"
    files = grid()
    files["grid_world.py"] = f"""import time
with open({str(starts)!r}, "a") as out:
    out.write("x")
time.sleep(15)
"""
    enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world",
                 "environments": ["default", "east"], "attacks": ["sensor-offset"]}
    proposal = user.request("/api/propose", selection)[1]
    path = "/api/runs/" + user.request("/api/approve", approval(proposal))[1]["id"]
    starting = wait_for(user, path, lambda _: starts.exists())
    assert [p["status"] for p in starting["results"]] == ["starting", "queued"]
    assert user.request(path + "/cancel", {})[0] == 202
    final = finished(user, path)
    assert final["status"] == "cancelled"
    assert [part["status"] for part in final["results"]] == ["cancelled", "skipped"]
    assert starts.read_text() == "x"


def test_each_supported_scene_offers_only_its_own_recorded_replay(plugin_site, simulators):
    from test_plugin_simulators import install, preset

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    install(admin, preset(simulator="mock-sim"))
    install(admin, preset("west", "West target", [-1, .5], simulator="mock-sim"))
    selection = {"model": upload(user)[1]["id"], "simulator": "mock-sim",
                 "environments": ["west", "east"], "attacks": ["sensor-offset"]}
    proposal = user.request("/api/propose", selection)[1]
    path = "/api/runs/" + user.request("/api/approve", approval(proposal))[1]["id"]
    for part, expected in zip(finished(user, path)["results"], ([-1, .5], [1, -.5])):
        status, traces = user.request(part["replay_url"])
        assert status == 200
        assert visitor(user.url).request(part["replay_url"])[0] == 404
        for entry in [part["report"]["baseline"], *part["report"]["scenarios"]]:
            motion = traces[entry["step_log"]]
            assert motion["target"] == expected
            assert motion["steps"][0]["step"] == 0
            assert len(motion["steps"][0]["q"]) == 2


def test_group_needs_a_goal_when_any_environment_overrides_the_instruction(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import install, preset
    from test_plugin_tasks import publish_task

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    instruction = "reach east"
    install(admin, dict(preset(simulator="mock-sim"), options={"instruction": instruction}))
    selection = {"model": upload(user)[1]["id"], "environments": ["default", "east"]}
    status, result = user.request("/api/propose", selection)
    assert status == 400 and "goal" in result["error"]
    assert user.request("/api/approve", {})[0] == 409
    assert not list(tmp_path.rglob("report.json"))

    publish_task(admin, task(simulator="mock-sim", environments=selection["environments"], instruction=instruction,
                             success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}))
    status, proposal = user.request("/api/propose", dict(selection, task="reach"))
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    assert finished(user, "/api/runs/" + run["id"])["status"] == "complete"


def test_malformed_attack_reset_cannot_break_the_default_grid_world_run(plugin_site, simulators, catalog, monkeypatch):
    from test_plugin_simulators import manual_attack
    from test_plugin_uploads import archive, changed, joint_files, preview

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    prepare(admin)
    invalid = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [1]}})
    assert preview(admin, archive(invalid))[0] == 400
    assert not list(catalog.iterdir())
    manual_attack(catalog, invalid, monkeypatch)
    choices = {"model": upload(user)[1]["id"], "simulator": "grid-world"}
    status, rejection = user.request("/api/propose", dict(choices, attack="joint-drift"))
    assert status == 400 and "invalid" in rejection["error"].lower()
    status, proposal = user.request("/api/propose", dict(choices, attacks="all"))
    assert status == 200, proposal
    assert "invalid" in proposal["excluded"]["joint-drift"].lower()
    assert "sensor-offset" in proposal["scenarios"] and "joint-drift" not in proposal["scenarios"]
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    assert finished(user, "/api/runs/" + run["id"])["status"] == "complete"


def test_attack_cannot_override_an_implicit_starting_target(plugin_site, simulators, catalog):
    from test_plugin_simulators import install, preset
    from test_plugin_uploads import archive, changed, joint_files, preview

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    install(admin, preset("west", "West target", [-1, .5], simulator="mock-sim"))
    reach = task(simulator="mock-sim", environments=["default", "west"])
    enable(admin, admin.request("/api/plugins/task", reach)[1])
    files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [-1, .5]}})
    enable(admin, preview(admin, archive(files))[1])
    choices = {"model": upload(user)[1]["id"], "simulator": "mock-sim", "task": "reach"}
    status, proposal = user.request("/api/propose", dict(choices, attack="joint-drift", environment="west"))
    assert status == 200 and proposal["scenarios"] == ["joint-drift"]
    status, rejection = user.request("/api/propose", dict(choices, attack="joint-drift"))
    assert status == 400 and "conflict" in rejection["error"]
    status, proposal = user.request("/api/propose", dict(choices, environments=["west", "default"], attacks="all"))
    assert status == 200 and "conflict" in proposal["excluded"]["joint-drift"]
    assert "joint-drift" not in proposal["scenarios"] and "target-shift" in proposal["scenarios"]
