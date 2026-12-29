"""Workspace test setup, approval and evidence for tasks that are never installed."""
import json

from test_plugin_models import await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, simulators  # noqa: F401


def one_run(tolerance=.5):
    return {"instruction": "touch the marked spot",
            "success": {"kind": "joint-goal", "goal": [1, -.5], "tolerance": tolerance}}


def test_one_run_task_is_measured_and_never_installed(plugin_site, simulators, tmp_path):
    user = visitor(plugin_site())
    choice = {"model": upload(user)[1]["id"], "simulator": "mock-sim",
              "environments": ["default"], "attacks": ["sensor-noise"]}
    for tolerance, met in ((.5, True), (1e-8, False)):
        task = one_run(tolerance)
        code, proposal = user.request("/api/propose", dict(choice, one_run_task=task))
        assert code == 200, proposal
        assert proposal["task"]["label"] == "One-run task"
        assert proposal["task"]["success"] == task["success"]
        assert proposal["limits"]["joint_position_range"] == [-2.6, 2.6]
        code, run = user.request("/api/approve", approval(proposal))
        assert code == 202, run
        report = await_report(user, run["id"])
        assert report["task"] == proposal["task"]
        assert report["baseline"]["task_success"] is met
        assert report["scenarios"][0]["task_success"] is met
    requests = [json.loads(path.read_text())["request"] for path in tmp_path.rglob("report.json")]
    assert len(requests) == 2
    for request in requests:
        assert request["environment_options"]["mock-sim"] == {"instruction": "touch the marked spot"}
        assert request["task"]["goal"] == [1, -.5]
    assert user.request("/api/tasks", {"simulator": "mock-sim", "environment": "default"})[1] == [
        {"id": "default", "label": "Simulator task"}]


def test_picker_checks_missing_goals_and_unsupported_instructions_before_approval(plugin_site, simulators):
    from test_plugin_tasks import prepare

    prepare(visitor(plugin_site("admin")))
    user = visitor(plugin_site())
    choice = {"model": upload(user)[1]["id"], "simulator": "mock-sim", "one_run_task": one_run()}
    code, catalog = user.request("/api/attacks", choice)
    assert code == 200 and "sensor-noise" in catalog["available"]
    for path in ("/api/propose", "/api/attacks"):
        for invalid in (None, {}, {"instruction": "turn"}, dict(one_run(), instruction=""),
                        dict(one_run(), initial_conditions={"target": [2, 0]}),
                        dict(one_run(), success={"kind": "simulator"}), one_run(0), one_run(True),
                        one_run(1e999), dict(one_run(), success=dict(one_run()["success"], goal=[0, False]))):
            assert user.request(path, dict(choice, one_run_task=invalid))[0] == 400, invalid
    unsupported = dict(choice, simulator="grid-world")
    code, catalog = user.request("/api/attacks", unsupported)
    assert code == 200
    assert "instruction" in catalog["blocked"][0]["reason"]
    code, denial = user.request("/api/propose", unsupported)
    assert code == 400 and "instruction" in denial["error"]


def test_matching_installed_task_wins_and_changes_require_fresh_review(plugin_site, simulators):
    from test_plugin_tasks import publish_task, task

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    choice = {"model": upload(user)[1]["id"], "simulator": "mock-sim", "one_run_task": one_run()}
    code, earlier = user.request("/api/propose", choice)
    assert code == 200
    known = task(simulator="mock-sim", environments=["default"], **one_run())
    published = publish_task(admin, known)
    assert user.request("/api/approve", approval(earlier))[0] == 409
    code, proposed = user.request("/api/propose", dict(choice, tasks=["reach"]))
    assert code == 200 and len(proposed["pairs"]) == 1
    code, proposed = user.request("/api/propose", choice)
    assert code == 200 and proposed["task"] == dict(known, revision=published["digest"])
    code, run = user.request("/api/approve", approval(proposed))
    assert code == 202
    assert await_report(user, run["id"])["task"] == proposed["task"]


def test_one_run_goal_is_in_the_readable_report_and_conflicting_resets_are_explained(plugin_site, simulators):
    from test_plugin_simulators import install

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    install(admin, {"kind": "environment", "id": "other", "label": "Other mark", "simulator": "mock-sim",
                    "options": {"instruction": "touch a different spot"}})
    choice = {"model": upload(user)[1]["id"], "simulator": "mock-sim", "environments": ["default", "other"],
              "one_run_task": one_run(), "attacks": ["sensor-noise"]}
    code, proposal = user.request("/api/propose", choice)
    assert code == 200 and "different instruction" in proposal["pairs"][1]["reason"]
    code, run = user.request("/api/approve", approval(proposal))
    assert code == 202
    await_report(user, run["id"])
    result = user.request("/api/runs/" + run["id"])[1]
    assert len(result["results"]) == 1
    code, report = user.request(result["report_url"])
    assert code == 200 and "touch the marked spot" in report
    assert "Joint goal 1, -0.5 rad within 0.5 rad" in report
