"""Workspace setup and approval in a real browser on a phone-sized screen."""
from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401


def test_one_run_form_shows_measured_goal_and_invalidates_review_on_edit(page, plugin_site):
    page.set_default_timeout(3000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Use a one-run task").check()
    button = page.get_by_role("button", name="Review test")
    assert button.is_disabled()
    page.get_by_label("Robot instruction").fill("touch the marked spot")
    page.get_by_label("Joint 1 goal").fill("1")
    page.get_by_label("Joint 2 goal").fill("-0.5")
    tolerance = page.get_by_label("Tolerance")
    tolerance.fill("0.5")
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    button.click()
    review = page.locator("#test-review")
    review.get_by_text("touch the marked spot", exact=False).first.wait_for()
    assert "within 0.5 rad" in review.inner_text()
    tolerance.fill("0.00000001")
    assert not review.is_visible()
    button.click()
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_text("touch the marked spot", exact=False).first.wait_for()
    assert results.get_by_role("cell", name="Task missed").count() == 2
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
