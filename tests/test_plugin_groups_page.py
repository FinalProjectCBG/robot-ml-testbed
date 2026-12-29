"""One phone-sized approval for all the selected environments and scenarios."""
import pytest

from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import enable, simulators  # noqa: F401
from test_plugin_tasks import prepare, task
from test_plugin_uploads import catalog  # noqa: F401


def test_select_two_environments_and_two_attacks_and_compare_their_reports(page, plugin_site, simulators):
    admin = visitor(plugin_site("admin"))
    prepare(admin)
    enable(admin, admin.request("/api/plugins/task", task())[1])
    page.set_default_timeout(8000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(), wait_until="networkidle")
    assert "Upload" in page.get_by_label("Model", exact=True).inner_text()
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("east")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="West target").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_label("Attack", exact=True).select_option("sensor-offset")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="sensor-noise").check()
    page.get_by_role("button", name="Review test").click()
    proposal = page.locator("#test-review")
    proposal.wait_for()
    for text in ("East target", "West target", "Reach the mark", "sensor-offset", "sensor-noise"):
        assert text in proposal.inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_role("link", name="Report").nth(1).wait_for()
    assert results.get_by_role("link", name="Step log").count() == 6
    assert results.get_by_role("cell", name="Clean baseline").count() == 2
    for label in ("East target", "West target", "Task met", "Task missed"):
        assert label in results.inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_approve_all_compatible_attacks_and_replay_the_recorded_steps(page, plugin_site):
    page.set_default_timeout(6000)
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_role("checkbox", name="All compatible attacks").check()
    page.get_by_role("button", name="Review test").click()
    proposal = page.locator("#test-review")
    proposal.wait_for()
    assert "sensor-offset" in proposal.inner_text() and "stuck-joint" in proposal.inner_text()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_role("button", name="Replay", exact=True).click()
    page.get_by_role("combobox", name="Compare scenario").select_option("stuck-joint")
    assert page.get_by_role("slider", name="Recorded step").is_visible()


def test_changing_the_selection_while_review_loads_cannot_restore_an_old_approval(page, plugin_site):
    page.set_default_timeout(6000)
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    pending = []
    page.route("**/api/propose", lambda route: pending.append(route))
    with page.expect_request("**/api/propose"):
        page.get_by_role("button", name="Review test").click()
    page.get_by_role("checkbox", name="All compatible attacks").check()
    with page.expect_response("**/api/propose"):
        pending[0].continue_()
    page.locator("#review-test:enabled").wait_for()
    assert not page.get_by_role("button", name="Approve and run").is_visible()


def test_refresh_keeps_valid_extra_choices_but_clears_foreign_environments(page, plugin_site, simulators):
    prepare(visitor(plugin_site("admin")))
    page.goto(plugin_site(), wait_until="networkidle")
    page.set_default_timeout(8000)
    select_model_file(page, POLICY)
    page.wait_for_load_state("networkidle")
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("east")
    page.get_by_text("Add environments", exact=True).click()
    west = page.get_by_role("checkbox", name="West target")
    west.check()
    page.get_by_label("Attack", exact=True).select_option("sensor-offset")
    page.get_by_text("Add attacks", exact=True).click()
    noise = page.get_by_role("checkbox", name="sensor-noise")
    noise.check()
    with page.expect_response("**/api/attacks"):
        page.get_by_role("button", name="Refresh choices").click()
    page.locator("#review-test:enabled").wait_for()
    assert west.is_checked() and noise.is_checked()
    page.get_by_label("Simulator", exact=True).select_option("mock-sim")
    assert not west.count()


@pytest.mark.parametrize("interruption", ["reload", "dropped-status"])
def test_progress_and_cancel_waiting_simulator_survive_interruption(
        page, plugin_site, simulators, tmp_path, interruption):
    import os
    import time
    from test_plugin_simulators import grid, preview_simulator

    pid = tmp_path / "waiting"
    files = grid()
    files["grid_world.py"] = f"""import os, time
with open({str(pid)!r}, "w") as f:
    f.write(str(os.getpid()))
time.sleep(15)
"""
    admin = visitor(plugin_site("admin"))
    enable(admin, preview_simulator(admin, files)[1])
    page.set_default_timeout(5000)
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_role("button", name="Review test").click()
    if interruption == "dropped-status":
        page.route("**/api/runs/*", lambda route: route.abort(), times=1)
    with page.expect_response("**/api/approve") as approval:
        page.get_by_role("button", name="Approve and run").click()
    run = approval.value.json()["id"]
    try:
        for _ in range(100):
            if pid.exists() and pid.stat().st_size:
                break
            time.sleep(.03)
        process = int(pid.read_text())
        progress = page.get_by_text("Starting · grid-world", exact=False)
        if interruption == "reload":
            progress.wait_for()
            page.reload()
        progress.wait_for()
        assert page.get_by_role("button", name="Review test").is_disabled()
        with page.expect_response("**/api/runs/" + run + "/cancel") as cancelled:
            page.get_by_role("button", name="Cancel run").click()
        assert cancelled.value.status == 202
        page.get_by_text("Run cancelled", exact=True).wait_for()
        with pytest.raises(ProcessLookupError):
            os.kill(process, 0)
        with page.expect_response("**/api/new-run") as fresh:
            page.get_by_role("button", name="New run").click()
        assert fresh.value.status == 200
    finally:
        page.get_by_role("button", name="End session").click()


def test_settings_that_require_a_joint_goal_never_offer_the_simulator_task(page, plugin_site, simulators):
    from test_plugin_simulators import install, preset
    from test_plugin_tasks import publish_task

    admin = visitor(plugin_site("admin"))
    instruction = "reach east"
    install(admin, dict(preset(simulator="mock-sim"), options={"instruction": instruction}))
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.locator("#review-test:enabled").wait_for()
    page.get_by_text("Add environments", exact=True).click()
    with page.expect_response(lambda r: r.url.endswith("/api/tasks") and r.request.post_data_json["environment"] == "east") as east:
        page.get_by_role("checkbox", name="East target").check()
    assert east.value.json() == []
    page.get_by_text("joint goal", exact=False).first.wait_for()
    tasks = page.get_by_label("Task", exact=True)
    assert tasks.locator("option").count() == 0
    assert page.get_by_role("button", name="Review test").is_disabled()
    assert "goal" in page.locator("body").inner_text().lower()

    publish_task(admin, task(simulator="mock-sim", environments=["default", "east"], instruction=instruction,
                             success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}))
    page.get_by_role("button", name="Refresh choices").click()
    page.locator("#review-test:enabled").wait_for()
    assert tasks.locator("option").all_text_contents() == ["Reach the mark"]
    page.get_by_role("button", name="Review test").click()
    page.locator("#test-review").get_by_text("Reach the mark", exact=False).first.wait_for()


def test_attack_choices_follow_tasks_and_each_selected_environment(page, plugin_site, simulators, catalog):
    from test_plugin_tasks import publish_task
    from test_plugin_uploads import archive, changed, joint_files, preview

    admin = visitor(plugin_site("admin"))
    prepare(admin)
    target = {"target": [1, -.5]}
    publish_task(admin, task(environments=["default"], initial_conditions=target))
    files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": target})
    enable(admin, preview(admin, archive(files))[1])
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.locator("#review-test:enabled").wait_for()
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.locator("#review-test:enabled").wait_for()
    attack = page.get_by_label("Attack", exact=True)
    assert "joint-drift" not in attack.locator("option").all_text_contents()
    page.get_by_text("Why some attacks are unavailable").click()
    page.get_by_text("joint-drift · Attack settings conflict", exact=False).wait_for()
    page.get_by_label("Task", exact=True).select_option("reach")
    attack.select_option("joint-drift")
    page.get_by_label("Environment", exact=True).select_option("east")
    page.locator("#review-test:enabled").wait_for()
    assert attack.input_value() == "joint-drift"
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="West target").check()
    page.locator("#review-test:enabled").wait_for()
    assert "joint-drift" not in attack.locator("option").all_text_contents()
    page.get_by_text("joint-drift · Attack settings conflict", exact=False).wait_for()
    page.get_by_role("checkbox", name="All compatible attacks").check()
    page.get_by_role("button", name="Review test").click()
    page.locator("#test-review").wait_for()
    assert "joint-drift" not in page.locator("#review-scenarios").inner_text()
    assert "sensor-offset" in page.locator("#review-scenarios").inner_text()
