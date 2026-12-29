"""Publish a simulator in admin mode, then use separate targets as a tester."""
import json

from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import grid, preset, simulators  # noqa: F401
from test_plugin_uploads import archive


def test_review_a_simulator_and_choose_its_environment_on_the_website(page, plugin_site, simulators):
    page.set_default_timeout(6000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    page.get_by_text("Moderator", exact=True).wait_for()
    assert not page.get_by_label("Upload environment file").is_visible()
    assert page.get_by_label("Upload simulator ZIP").count() == 1
    select_file(page, "Upload simulator ZIP", {
        "name": "grid.zip", "mimeType": "application/zip", "buffer": archive(grid())})
    page.get_by_text("grid_world.py", exact=True).wait_for()
    page.get_by_role("button", name="Enable simulator").click()
    page.get_by_text("Enabled grid-world.", exact=True).wait_for()
    page.goto(plugin_site("admin"))
    for data in [preset(), preset("west", "West target", [-1.0, 0.5])]:
        select_file(page, "Upload environment file", {
            "name": "target.json", "mimeType": "application/json", "buffer": json.dumps(data).encode()})
        page.get_by_role("button", name="Enable environment").click()
        page.get_by_text(f"Enabled {data['label']}.", exact=True).wait_for()
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    assert page.get_by_label("Environment", exact=True).locator("option").all_text_contents() == [
        "Default", "East target", "West target"]
    for value, name in (("east", "East target"), ("west", "West target")):
        page.get_by_label("Environment", exact=True).select_option(value)
        page.get_by_role("button", name="Review test").click()
        page.locator("#test-review").get_by_text(name, exact=True).wait_for()
        page.get_by_text("Launch settings", exact=True).click()
        page.get_by_text("grid_world.py", exact=False).filter(visible=True).first.wait_for()
        page.get_by_role("button", name="Approve and run").click()
        page.locator("#test-results").get_by_text(name, exact=True).wait_for()
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_label("Simulator", exact=True).select_option("mock-sim")
    assert page.get_by_label("Environment", exact=True).locator("option").all_text_contents() == ["Default"]
