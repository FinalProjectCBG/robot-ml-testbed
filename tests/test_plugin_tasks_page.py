"""Install and select a task by name in the private website."""
import json

from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_tasks import task


def test_admin_reviews_task_and_user_sees_its_success_rule_and_result(page, plugin_site, simulators):
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    page.get_by_text("Moderator", exact=True).wait_for()
    assert not page.get_by_label("Upload task file").is_visible()

    page.goto(plugin_site("admin"))
    definition = task(simulator="mock-sim", environments=["default"], instruction="touch the marked spot",
                      initial_conditions={"target": [1, -.5]},
                      success={"kind": "joint-goal", "goal": [1, -.5], "tolerance": .5})
    select_file(page, "Upload task file", {
        "name": "reach.json", "mimeType": "application/json", "buffer": json.dumps(definition).encode()})
    page.get_by_text("task.json", exact=True).click()
    page.get_by_text("touch the marked spot", exact=False).first.wait_for()
    page.get_by_role("button", name="Enable task").click()
    page.get_by_text("Enabled Reach the mark.", exact=True).wait_for()
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    for text in ("Reach the mark", "touch the marked spot", "0.5 rad", "target 1,-0.5"):
        review.get_by_text(text, exact=False).first.wait_for()
    page.get_by_role("button", name="Approve and run").click()
    result = page.locator("#test-results")
    result.get_by_text("touch the marked spot", exact=False).first.wait_for()
    assert result.get_by_role("cell", name="Task met", exact=True).count() == 2
    assert result.get_by_role("cell", name="pass", exact=True).count() == 2
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_model_catalog_loading_cannot_overwrite_a_task_selection(page, plugin_site, simulators):
    from test_plugin_models import visitor
    from test_plugin_tasks import publish_task

    publish_task(visitor(plugin_site("admin")), task(simulator="mock-sim", environments=["default"]))
    page.goto(plugin_site(), wait_until="networkidle")
    delayed = []
    page.route("**/api/simulators", lambda route: delayed.append(route))
    with page.expect_request("**/api/simulators"):
        select_model_file(page, POLICY)
    for name in ("Task", "Simulator", "Environment", "Attack"):
        assert page.get_by_label(name, exact=True).is_disabled()
    review = page.get_by_role("button", name="Review test")
    assert review.is_disabled()
    delayed.pop().continue_()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    with page.expect_request("**/api/simulators"):
        page.get_by_role("button", name="Refresh choices").click()
    assert review.is_disabled()
    delayed.pop().continue_()
    review.click()
    proposal = page.locator("#test-review")
    proposal.get_by_text("Reach the mark", exact=False).first.wait_for()
    proposal.get_by_text("Clean baseline + sensor-noise", exact=False).first.wait_for()
