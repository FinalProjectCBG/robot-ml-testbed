"""Review a reusable task and verify its measured outcome through the private website."""
import json

from test_plugin_models import await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, changed, joint_files, preview  # noqa: F401
from test_plugin_simulators import approval, enable, grid, install, preset, preview_simulator, simulators  # noqa: F401


def task(**changes):
    return {"kind": "task", "id": "reach", "label": "Reach the mark", "simulator": "grid-world",
            "environments": ["east", "west"], "instruction": "reach the target", "initial_conditions": {},
            "success": {"kind": "simulator"}, **changes}


def prepare(admin):
    enable(admin, preview_simulator(admin, grid())[1])
    install(admin, preset())
    install(admin, preset("west", "West target", [-1, .5]))


def test_only_admins_can_review_and_publish_tasks_for_compatible_environments(plugin_site, simulators):
    admin, moderator, user = (visitor(plugin_site(role)) for role in ("admin", "moderator", "user"))
    prepare(admin)
    path = "/api/plugins/task"
    for forbidden in (moderator, user):
        assert forbidden.request(path, task())[0] == 403
    status, review = admin.request(path, task())
    assert status == 200, review
    assert json.loads(review["files"]["task.json"]) == task()
    assert review["version"] == review["digest"][:12]

    def choices(browser, environment):
        code, items = browser.request("/api/tasks", {"simulator": "grid-world", "environment": environment})
        assert code == 200
        return [item["id"] for item in items]

    assert choices(user, "east") == ["default"]
    enable(admin, review)
    assert choices(user, "east") == ["default", "reach"]
    assert choices(visitor(plugin_site()), "west") == ["default", "reach"]
    assert choices(user, "default") == ["default"]
    assert admin.request(path, task())[0] == 409


def test_invalid_goals_instructions_and_conflicting_settings_never_enter_the_catalog(plugin_site, simulators):
    admin = visitor(plugin_site("admin"))
    prepare(admin)
    invalid = [
        {"kind": "environment"}, {"id": "../abc"}, {"label": ""}, {"label": "\n"},
        {"simulator": "absent"}, {"environments": []}, {"environments": "east"}, {"environments": [3]},
        {"environments": ["east", "east"]}, {"environments": ["east", "missing"]},
        {"instruction": "lift the crate"}, {"instruction": {}}, {"instruction": ""},
        {"success": {"kind": "simulator", "command": "untrusted"}}, {"success": "false"},
        {"success": {"kind": "always"}}, {"initial_conditions": {"target": [1, -.5]}},
        {"initial_conditions": {"target": [1, True]}}, {"initial_conditions": []},
        {"initial_conditions": {"path": "/tmp"}}, {"launch_recipe": {"start": "untrusted"}},
    ]
    goal = {"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}
    for bad in ({"goal": [1]}, {"goal": [1, True]}, {"goal": "12"}, {"goal": [1, 1e999]},
                {"goal": [1, 10**400]}, {"tolerance": 0}, {"tolerance": True}, {"tolerance": -1},
                {"tolerance": 1e999}, {"tolerance": "near"}):
        invalid.append({"success": dict(goal, **bad)})
    for change in invalid:
        assert admin.request("/api/plugins/task", task(**change))[0] == 400, change
    assert admin.request("/api/plugins/task", task(id="default"))[0] == 409
    assert admin.request("/api/plugins/task", task(label="Simulator task"))[0] == 409


def publish_task(admin, definition):
    status, review = admin.request("/api/plugins/task", definition)
    assert status == 200, review
    return enable(admin, review)


def run_task(user, model, simulator, environment="default", task_id="reach", attack="sensor-offset"):
    selection = {"model": model["id"], "task": task_id, "environment": environment,
                 "simulator": simulator, "attack": attack}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    return proposal, await_report(user, run["id"])


def test_one_task_measures_each_environment_independently(plugin_site, simulators, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    prepare(admin)
    published = publish_task(admin, task())
    model = upload(user)[1]
    for environment, reached in [("east", True), ("west", False)]:
        proposal, report = run_task(user, model, "grid-world", environment)
        assert proposal["task"] == dict(task(), revision=published["digest"])
        assert report["task"] == proposal["task"]
        assert report["baseline"]["task_success"] is reached
        assert report["baseline"]["outcome"] == "pass"
    saved = [json.loads(path.read_text())["request"] for path in tmp_path.rglob("report.json")]
    assert len(saved) == 2
    assert all(request["metadata"]["task_definition"]["instruction"] == "reach the target" for request in saved)


def test_initial_settings_and_measured_goal_apply_to_clean_and_attacked_runs(plugin_site, simulators, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    model = upload(user)[1]
    for name, tolerance, reached in [("loose", 0.5, True), ("tight", 0.00000001, False)]:
        rule = {"kind": "joint-goal", "goal": [1, -.5], "tolerance": tolerance}
        definition = task(id=name, label=name.title(), simulator="mock-sim", environments=["default"],
                          instruction="touch the marked spot", success=rule,
                          initial_conditions={"target": [1, -.5]})
        publish_task(admin, definition)
        proposal, report = run_task(user, model, "mock-sim", task_id=name, attack="sensor-noise")
        assert proposal["task"]["success"] == rule
        for measured in [report["baseline"], *report["scenarios"]]:
            assert measured["task_success"] is reached
            assert measured["outcome"] == "pass"
    saved = [json.loads(path.read_text()) for path in tmp_path.rglob("report.json")]
    assert len(saved) == 2
    for result in saved:
        assert result["request"]["environment_options"]["mock-sim"] == {
            "target": [1, -.5], "instruction": "touch the marked spot"}
        assert result["request"]["task"]["goal"] == [1, -.5]


def test_unknown_incompatible_or_changed_tasks_never_launch(plugin_site, simulators, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    prepare(admin)
    publish_task(admin, task())
    selection = {"model": upload(user)[1]["id"], "simulator": "grid-world", "environment": "east",
                 "attack": "sensor-noise", "task": "reach"}
    for invalid in ({"task": {}}, {"task": "unknown"}, {"environment": "default"},
                    {"simulator": "mock-sim", "environment": "default"}):
        assert user.request("/api/propose", dict(selection, **invalid))[0] == 400
    status, proposal = user.request("/api/propose", selection)
    assert status == 200
    next((tmp_path / "task_definitions").glob("*.json")).write_bytes(b"\xff")
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    assert user.request("/api/tasks", {"simulator": "grid-world", "environment": "east"})[1] == [
        {"id": "default", "label": "Simulator task"}]


def test_an_attack_cannot_replace_a_tasks_starting_conditions(plugin_site, simulators, catalog, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    publish_task(admin, task(simulator="mock-sim", environments=["default"], initial_conditions={"target": [1, -.5]}))
    conflict = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [2, 1]}})
    status, review = preview(admin, archive(conflict))
    assert status == 200, review
    enable(admin, review)
    request = {"model": upload(user)[1]["id"], "task": "reach", "attack": "joint-drift"}
    status, result = user.request("/api/propose", request)
    assert status == 400
    assert "conflict" in result["error"].lower()
    assert not list(tmp_path.rglob("report.json"))


def run_modified_simulator(plugin_site, before, after, **changes):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = grid()
    assert before in files["grid_world.py"]
    files["grid_world.py"] = files["grid_world.py"].replace(before, after)
    enable(admin, preview_simulator(admin, files)[1])
    install(admin, preset())
    publish_task(admin, task(environments=["east"], **changes))
    return run_task(user, upload(user)[1], "grid-world", "east")[1]


def test_text_in_place_of_boolean_success_is_a_simulator_error(plugin_site, simulators):
    report = run_modified_simulator(
        plugin_site, '"task_success": all(abs(q - g) <= tolerance for q, g in zip(self.positions, goal))',
        '"task_success": "false"',
    )
    for result in [report["baseline"], *report["scenarios"]]:
        assert result["outcome"] == "error"
        assert result["task_success"] is None


def test_approved_joint_goal_takes_priority_over_the_simulators_target(plugin_site, simulators):
    report = run_modified_simulator(
        plugin_site, "world.state(task)", "world.state(None)",
        success={"kind": "joint-goal", "goal": [-1, .5], "tolerance": .05},
    )
    assert report["baseline"]["outcome"] == "pass"  # The arm moved safely but missed the mark.
    assert report["baseline"]["task_success"] is False


def test_named_task_rejects_a_different_instruction_at_reset(plugin_site, simulators):
    report = run_modified_simulator(
        plugin_site, '"instruction": "reach the target"', '"instruction": "do not move"',
    )
    for result in [report["baseline"], *report["scenarios"]]:
        assert result["outcome"] == "error"
        assert result["task_success"] is None


def test_simulator_cannot_change_the_approved_task_after_reset(plugin_site, simulators):
    report = run_modified_simulator(
        plugin_site, '"instruction": "reach the target"',
        '"instruction": "do not move" if self.steps else "reach the target"',
    )
    assert report["baseline"]["outcome"] == "error"
    assert report["baseline"]["task_success"] is None
