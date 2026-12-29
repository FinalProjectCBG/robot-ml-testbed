"""One reviewed selection of named tasks and their environments on the private site."""
from test_plugin_groups import pair
from test_plugin_models import visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, finished, install, preset, simulators  # noqa: F401
from test_plugin_tasks import publish_task, task


def precise(**changes):
    return task(id="precise", label="Precise reach",
                success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .05}, **changes)


def campaign(plugin_site, **changes):
    user, selection = pair(plugin_site)
    publish_task(visitor(plugin_site("admin")), precise(**changes))
    selection["tasks"] = [selection.pop("task"), "precise"]
    return user, selection


def test_review_multiple_tasks_in_selection_order_before_one_approval(plugin_site, simulators, tmp_path):
    user, selection = campaign(plugin_site)
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    assert [(p["task"]["id"], p["preset"]["id"]) for p in proposal["pairs"]] == [
        ("reach", "west"), ("reach", "east"), ("precise", "west"), ("precise", "east")]
    assert proposal["pairs"][-1]["task"]["success"] == precise()["success"]
    assert proposal["scenarios"] == selection["attacks"]
    assert not list(tmp_path.rglob("report.json"))
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert finished(user, "/api/runs/" + run["id"])["status"] == "complete"


def test_preview_explains_skips_but_never_accepts_fabricated_or_empty_campaigns(plugin_site, simulators):
    user, selection = campaign(plugin_site, environments=["east"], initial_conditions={"target": [1, -.5]})
    for invalid in ({"tasks": []}, {"tasks": ["reach", "reach"]}, {"tasks": ["reach", "unknown"]},
                    {"tasks": ["reach", precise()]}, {"task": "precise"}, {"environments": ["default"]}):
        assert user.request("/api/propose", dict(selection, **invalid))[0] == 400
    status, proposal = user.request("/api/propose", dict(selection, attacks="all"))
    assert status == 200, proposal
    west, east, skipped, runnable = proposal["pairs"]
    assert "reason" not in west and "reason" not in east and "reason" not in runnable
    assert skipped["task"]["id"] == "precise" and skipped["preset"]["id"] == "west"
    assert "environment" in skipped["reason"].lower()
    assert runnable["task"]["initial_conditions"] == {"target": [1, -.5]}
    assert "sensor-offset" in proposal["scenarios"] and "stuck-joint" in proposal["scenarios"]


def test_approval_binds_skipped_and_runnable_tasks_and_environments(plugin_site, simulators, tmp_path):
    user, selection = campaign(plugin_site, environments=["east"])
    selection["environments"] = ["west"]
    solo = user.request("/api/propose", dict(selection, tasks=["reach"]))[1]
    review = user.request("/api/propose", selection)[1]
    assert review["digest"] != solo["digest"]
    assert user.request("/api/approve", approval(solo))[0] == 409
    assert user.request("/api/approve", dict(approval(review), tasks=["reach"]))[0] == 409
    # A removed task cannot be silently dropped, even when it only had skipped pairs.
    (tmp_path / "task_definitions" / (review["pairs"][1]["task"]["revision"] + ".json")).write_text("{}")
    assert user.request("/api/approve", approval(review))[0] == 409

    install(visitor(plugin_site("admin")), preset("north", "North target", [0, 1]))
    selection.update(tasks=["reach"], environments=["east", "north"])
    review = user.request("/api/propose", selection)[1]
    (tmp_path / "environment_presets" / (review["pairs"][1]["preset"]["revision"] + ".json")).write_text("{}")
    assert user.request("/api/approve", approval(review))[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def arm_tasks(admin):
    limited = preset("limited", "Slow acceleration", simulator="mock-sim")
    install(admin, dict(limited, options={"max_joint_acceleration": .15}))
    publish_task(admin, task(simulator="mock-sim", environments=["default", "limited"],
                             instruction="Move the arm to the green mark.", initial_conditions={"target": [1, -.5]},
                             success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}))
    publish_task(admin, task(simulator="mock-sim", id="home", label="Return home", environments=["default"],
                             instruction="Return both joints to zero.", initial_conditions={"target": [0, 0]},
                             success={"kind": "joint-goal", "goal": [0, 0], "tolerance": .1}))


def test_each_replay_uses_the_task_goal_even_when_the_environment_target_differs(plugin_site, simulators):
    from test_plugin_models import upload

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    install(admin, preset(simulator="mock-sim"))
    for name, goal in (("home", [0, 0]), ("reach", [1, -.5])):
        publish_task(admin, task(simulator="mock-sim", id=name, label=name.title(), environments=["east"],
                                 success={"kind": "joint-goal", "goal": goal, "tolerance": .1}))
    selection = {"model": upload(user)[1]["id"], "simulator": "mock-sim", "environments": ["east"],
                 "tasks": ["home", "reach"], "attacks": ["sensor-noise"]}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    home, reach = finished(user, "/api/runs/" + run["id"])["results"]
    for child, goal in [(home, [0, 0]), (reach, [1, -.5])]:
        report = child["report"]
        assert report["preset"]["options"]["target"] == [1, -.5]
        assert child["target"] == goal
        status, motion = user.request(child["replay_url"])
        assert status == 200
        for entry in [report["baseline"], *report["scenarios"]]:
            assert motion[entry["step_log"]]["target"] == goal


def test_each_task_owns_its_baseline_goal_and_session_evidence_even_after_a_skip(plugin_site, simulators, tmp_path):
    import json
    from test_plugin_models import SHA, upload

    arm_tasks(visitor(plugin_site("admin")))
    user = visitor(plugin_site())
    other = visitor(user.url)
    selection = {"model": upload(user)[1]["id"], "tasks": ["reach", "home"],
                 "environments": ["limited", "default"], "attacks": ["sensor-noise"]}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    state = finished(user, "/api/runs/" + run["id"])
    assert state["status"] == "complete" and state["pairs"] == proposal["pairs"]
    assert "reason" in state["pairs"][2]
    saved = sorted(tmp_path.rglob("report.json"))
    assert len(saved) == len(state["results"]) == 3
    paths = set()
    expected = [("reach", "limited", [1, -.5]), ("reach", "default", [1, -.5]), ("home", "default", [0, 0])]
    for child, path, (task_id, environment, goal) in zip(state["results"], saved, expected):
        report = child["report"]
        assert child["target"] == goal
        assert report["model"]["sha256"] == SHA
        assert (report["task"]["id"], report["preset"]["id"]) == (task_id, environment)
        measured = json.loads(path.read_text())
        assert measured["request"]["metadata"]["task_definition"] == report["task"]
        assert measured["request"]["environment_options"]["mock-sim"]["target"] == goal
        status, text = user.request(child["report_url"])
        assert status == 200 and report["task"]["instruction"] in text and SHA in text
        status, motion = user.request(child["replay_url"])
        assert status == 200
        paths.update([child["report_url"], child["replay_url"]])
        for entry in [report["baseline"], *report["scenarios"]]:
            paths.add(entry["log_url"])
            status, log = user.request(entry["log_url"])
            assert status == 200 and log == (path.parent / entry["step_log"]).read_text()
            first = json.loads(log.splitlines()[0])
            assert first["step"] == 0 and first["task_target"] == goal
            assert motion[entry["step_log"]]["target"] == goal
    assert len(paths) == 12
    assert all(other.request(path)[0] == 404 for path in paths)


def pause_second_task(admin, marker):
    from test_plugin_simulators import enable, grid, preview_simulator

    files = grid()
    # Each pair has two resets, first for the baseline, then for the attack.
    pause = f"""
            import time
            from pathlib import Path
            marker = Path({str(marker)!r})
            with marker.open("a") as log:
                log.write("x")
            if marker.read_text() == "xxxx":
                time.sleep(15)
    """
    files["grid_world.py"] = files["grid_world.py"].replace('elif kind == "reset":', 'elif kind == "reset":' + pause)
    enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    install(admin, preset("west", "West target", [-1, .5]))
    publish_task(admin, task(environments=["east"]))
    publish_task(admin, precise())


def test_progress_follows_current_task_and_scenario_then_keeps_completed_work_on_cancel(plugin_site, simulators, tmp_path):
    from test_plugin_groups import wait_for
    from test_plugin_models import upload

    marker = tmp_path / "resets"
    pause_second_task(visitor(plugin_site("admin")), marker)
    user = visitor(plugin_site())
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world", "tasks": ["reach", "precise"],
                 "environments": ["east", "west"], "attacks": ["sensor-noise"]}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    path = "/api/runs/" + run["id"]
    try:
        wait_for(user, path, lambda _: marker.exists() and marker.read_text() == "xxxx")
        current = user.request(path)[1]
        complete, active, queued = current["results"]
        assert complete["status"] == "complete" and queued["status"] == "queued"
        assert current["task"]["id"] == "precise" and current["preset"]["id"] == "east"
        assert active["current_scenario"] == "sensor-noise" and active["finished"] == "baseline"
        assert user.request(complete["report_url"])[0] == 200
    finally:
        user.request(path + "/cancel", {})
    final = finished(user, path)
    assert final["status"] == "cancelled" and marker.read_text() == "xxxx"
    assert [part["status"] for part in final["results"]] == ["complete", "cancelled", "skipped"]
    assert final["results"][0] == complete
    assert user.request(complete["report"]["baseline"]["log_url"])[0] == 200
    assert all("current_scenario" not in part for part in final["results"])
