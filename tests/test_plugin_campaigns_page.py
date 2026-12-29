"""Select named tasks, inspect every pair and approve once on a small screen."""
import pytest

from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import install, preset, simulators  # noqa: F401
from test_plugin_tasks import publish_task, task
from test_plugin_uploads import catalog  # noqa: F401


def test_reviewer_sees_tasks_goals_starting_settings_and_skips_before_approval(page, plugin_site, simulators):
    admin = visitor(plugin_site("admin"))
    limited = preset("limited", "Limited acceleration", simulator="mock-sim")
    install(admin, dict(limited, options={"max_joint_acceleration": 2}))
    publish_task(admin, task(simulator="mock-sim", environments=["default", "limited"], instruction="Touch the mark",
                             initial_conditions={"target": [1, -.5]},
                             success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .2}))
    publish_task(admin, task(simulator="mock-sim", id="home", label="Return to home", environments=["default"],
                             instruction="Move to zero", initial_conditions={"target": [0, 0]},
                             success={"kind": "joint-goal", "goal": [0, 0], "tolerance": .05}))
    page.set_default_timeout(8000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Limited acceleration").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_text("Add tasks", exact=True).click()
    home = page.get_by_role("checkbox", name="Return to home")
    home.check()
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    review = page.get_by_role("button", name="Review test")
    review.click()
    preview = page.locator("#test-review")
    preview.wait_for()
    text = preview.inner_text()
    for expected in ("Reach the mark", "Touch the mark", "target 1,-0.5", "0.2 rad", "max joint acceleration 2",
                     "Return to home", "Move to zero", "target 0,0", "0.05 rad", "sensor-noise", "3 ready",
                     "1 skipped", "This task does not support this environment."):
        assert expected in text
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    home.uncheck()
    assert not preview.is_visible()
    home.check()
    review.click()
    with page.expect_response("**/api/approve") as approval:
        page.get_by_role("button", name="Approve and run").click()
    assert approval.value.status == 202


@pytest.mark.parametrize("primary,extra", [("reach", "Return home"), ("home", "Reach the mark"), ("home", None)])
def test_removing_an_environment_keeps_selected_tasks_visible(page, plugin_site, simulators, primary, extra):
    from test_plugin_campaigns import arm_tasks

    arm_tasks(visitor(plugin_site("admin")))
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_label("Environment", exact=True).select_option("limited")
    page.get_by_text("Add environments", exact=True).click()
    default = page.get_by_role("checkbox", name="Default")
    default.check()
    tasks = page.get_by_label("Task", exact=True)
    tasks.select_option(primary)
    if extra:
        page.get_by_text("Add tasks", exact=True).click()
        page.get_by_role("checkbox", name=extra).check()
    review = page.get_by_role("button", name="Review test")
    preview = page.locator("#test-review")
    review.click()
    preview.wait_for()
    default.uncheck()
    assert not preview.is_visible()
    review.click()
    preview.wait_for()
    assert tasks.input_value() == primary
    assert "Return home" in preview.inner_text()
    assert "Slow acceleration" in preview.inner_text()
    assert "This task does not support this environment." in preview.inner_text()
    approval = page.get_by_role("button", name="Approve and run")
    if extra:
        assert "1 ready · 1 skipped" in preview.inner_text()
        assert approval.is_visible() and approval.is_enabled()
    else:
        assert "0 ready · 1 skipped" in preview.inner_text()
        assert not approval.is_visible()
        default.check()
        review.click()
        approval.wait_for()


@pytest.mark.parametrize("primary,extra", [("default", "Reach the mark"), ("reach", "Simulator task")])
def test_adding_an_environment_keeps_an_explicit_simulator_task(page, plugin_site, simulators, primary, extra):
    admin = visitor(plugin_site("admin"))
    install(admin, dict(preset(simulator="mock-sim"), options={"instruction": "reach east"}))
    publish_task(admin, task(simulator="mock-sim", environments=["default", "east"], instruction="reach east",
                             success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}))
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    tasks = page.get_by_label("Task", exact=True)
    tasks.select_option("reach")
    if primary == "default":
        tasks.select_option("default")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name=extra).check()
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="East target").check()
    page.get_by_role("button", name="Review test").click()
    preview = page.locator("#test-review")
    preview.wait_for()
    assert tasks.input_value() == primary
    assert "3 ready · 1 skipped" in preview.inner_text()
    assert "Choose a task with a goal for East target." in preview.inner_text()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_text("3 complete · 1 skipped", exact=True).wait_for()
    cards = page.locator("#test-results").get_by_role("article").filter(has_text="Simulator task")
    assert "Default" in cards.first.inner_text()
    assert cards.first.get_by_role("link", name="Report").count() == 1
    assert "East target" in cards.nth(1).inner_text()
    assert cards.nth(1).get_by_role("link").count() == 0


@pytest.mark.parametrize("add_environment", [True, False])
def test_adding_a_task_keeps_the_initial_simulator_task_when_environments_change(
        page, plugin_site, simulators, add_environment):
    admin = visitor(plugin_site("admin"))
    install(admin, dict(preset(simulator="mock-sim"), options={"instruction": "reach east"}))
    publish_task(admin, task(simulator="mock-sim", environments=["east"], instruction="reach east",
                             success={"kind": "joint-goal", "goal": [1, 0], "tolerance": .1}))
    publish_task(admin, task(id="hold", label="Hold position", simulator="mock-sim", environments=["default"],
                             instruction="Hold still", success={"kind": "joint-goal", "goal": [0, 0], "tolerance": .1}))
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Hold position").check()
    review = page.get_by_role("button", name="Review test")
    preview = page.locator("#test-review")
    with page.expect_response("**/api/propose") as initial:
        review.click()
    preview.wait_for()
    assert initial.value.request.post_data_json["tasks"] == ["default", "hold"]
    if add_environment:
        page.get_by_text("Add environments", exact=True).click()
        page.get_by_role("checkbox", name="East target").check()
    else:
        page.get_by_label("Environment", exact=True).select_option("east")
    review.click()
    preview.wait_for()
    text = preview.inner_text()
    assert "Simulator task" in text and "Hold position" in text
    assert "Reach the mark" not in text
    assert "Choose a task with a goal for East target." in text
    assert "This task does not support this environment." in text
    assert ("2 ready · 2 skipped" if add_environment else "0 ready · 2 skipped") in text
    assert page.get_by_role("button", name="Approve and run").is_visible() == add_environment


@pytest.mark.parametrize("extra", [False, True])
def test_task_change_requires_a_new_choice_when_an_attack_is_excluded(page, plugin_site, simulators, catalog, extra):
    from test_plugin_campaigns import arm_tasks
    from test_plugin_simulators import enable
    from test_plugin_uploads import archive, changed, joint_files, preview

    admin = visitor(plugin_site("admin"))
    arm_tasks(admin)
    files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [1, -.5]}})
    enable(admin, preview(admin, archive(files))[1])
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_label("Task", exact=True).select_option("reach")
    attack = page.get_by_label("Attack", exact=True)
    if extra:
        attack.select_option("sensor-offset")
        page.get_by_text("Add attacks", exact=True).click()
        page.get_by_role("checkbox", name="joint-drift").check()
    else:
        attack.select_option("joint-drift")
    review = page.get_by_role("button", name="Review test")
    review.click()
    page.locator("#review-scenarios").get_by_text("joint-drift", exact=False).wait_for()
    page.get_by_text("Add tasks", exact=True).click()
    with page.expect_response("**/api/attacks"):
        page.get_by_role("checkbox", name="Return home").check()
    page.locator("#attack:enabled").wait_for()
    assert review.is_disabled()
    assert not page.get_by_role("button", name="Approve and run").is_visible()
    assert "joint-drift" in page.locator("body").inner_text()
    assert "conflict" in page.locator("body").inner_text().lower()
    all_attacks = page.get_by_role("checkbox", name="All compatible attacks")
    all_attacks.check()
    review.click()
    page.get_by_role("button", name="Approve and run").wait_for()
    assert "joint-drift" not in page.locator("#review-scenarios").inner_text()
    all_attacks.uncheck()
    assert review.is_disabled()
    attack.select_option("sensor-noise")
    review.click()
    page.get_by_role("button", name="Approve and run").wait_for()
    assert "Clean baseline + sensor-noise" in page.locator("#review-scenarios").inner_text()


def test_compare_baselines_outcomes_and_replay_per_task_including_skipped_pairs(page, plugin_site, simulators):
    from test_plugin_campaigns import arm_tasks
    from test_plugin_models import SHA

    arm_tasks(visitor(plugin_site("admin")))
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_label("Environment", exact=True).select_option("limited")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Default").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Return home").check()
    page.get_by_role("checkbox", name="All compatible attacks").check()
    page.get_by_role("button", name="Review test").click()
    page.get_by_role("button", name="Approve and run").click()
    view = page.locator("#test-results")
    reports = view.get_by_role("link", name="Report", exact=True)
    reports.nth(2).wait_for()
    assert "This task does not support this environment." in view.inner_text()
    assert "3 complete" in view.inner_text() and "1 skipped" in view.inner_text()
    assert SHA[:12] in view.inner_text() and "bc_policy.npz" in view.inner_text()
    cards = view.get_by_role("article")
    assert cards.count() == 4
    for index, label in enumerate(["Slow acceleration", "Default", "Slow acceleration", "Default"]):
        card = cards.nth(index)
        assert label in card.inner_text()
        assert ("Return both joints to zero." if index >= 2 else "Move the arm to the green mark.") in card.inner_text()
        if index == 2:
            assert "Skipped" in card.inner_text()
            assert card.get_by_role("link").count() == card.get_by_role("button").count() == 0
            continue
        assert card.get_by_role("cell", name="Clean baseline").count() == 1
        assert card.get_by_role("columnheader", name="Outcome", exact=True).count() == 1
        assert "sensor-offset" in card.inner_text() and "stuck-joint" in card.inner_text()
        assert card.get_by_role("link", name="Step log").count() > 2
    baseline = cards.first.get_by_role("row").filter(has_text="Clean baseline")
    assert "Task missed" in baseline.inner_text() and "pass" in baseline.inner_text()
    assert "Task met" in cards.nth(1).get_by_role("row").filter(has_text="Clean baseline").inner_text()
    evidence = page.request.get(reports.nth(2).evaluate("link => link.href"))
    assert evidence.status == 200 and "Return both joints to zero." in evidence.text()
    home = cards.nth(3)
    home.get_by_role("button", name="Replay", exact=True).click()
    home.get_by_label("Compare scenario").select_option("stuck-joint")
    assert home.get_by_role("slider", name="Recorded step").is_visible()
    assert cards.first.get_by_role("slider").count() == 0
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_progress_and_cancel_distinguish_repeated_environments_and_two_kinds_of_skip(
        page, plugin_site, simulators, tmp_path):
    from test_plugin_campaigns import pause_second_task

    pause_second_task(visitor(plugin_site("admin")), tmp_path / "resets")
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("east")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="West target").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Precise reach").check()
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    page.get_by_role("button", name="Review test").click()
    page.get_by_role("button", name="Approve and run").click()
    cards = page.locator("#test-results").get_by_role("article")
    try:
        cards.nth(2).get_by_text("Running · sensor-noise", exact=True).wait_for(timeout=4000)
        assert "Precise reach" in cards.nth(2).inner_text() and "East target" in cards.nth(2).inner_text()
        assert "Complete" in cards.first.inner_text() and "Queued" in cards.nth(3).inner_text()
        report = cards.first.get_by_role("link", name="Report")
        before = report.evaluate("link => link.href")
        with page.expect_response("**/cancel"):
            page.get_by_role("button", name="Cancel run").click()
        page.get_by_text("Run cancelled", exact=True).wait_for()
        assert report.evaluate("link => link.href") == before and page.request.get(before).status == 200
        assert "This task does not support this environment." in cards.nth(1).inner_text()
        assert "Cancelled" in cards.nth(2).inner_text()
        assert "Skipped" in cards.nth(3).inner_text() and "cancelled" in cards.nth(3).inner_text()
    finally:
        page.get_by_role("button", name="End session").click()
