"""The role comes from the local server and the user controls the browser session."""
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401


def test_browser_starts_the_configured_workspace_and_can_end_the_session(plugin_site, page):
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.goto(plugin_site("user")).status == 200
    page.get_by_text("User", exact=True).wait_for()
    assert not page.get_by_text("Admin", exact=True).is_visible()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    with page.expect_response("**/api/new-run") as new:
        page.get_by_role("button", name="New run").click()
    assert new.value.status == 200
    page.get_by_role("button", name="End session").click()
    page.get_by_role("button", name="Start session").wait_for()
    assert not page.get_by_text("User", exact=True).is_visible()
    assert page.request.get(page.url + "api/session").status == 401
    page.get_by_role("button", name="Start session").click()
    page.get_by_text("User", exact=True).wait_for()
    page.goto(plugin_site("admin"))
    page.get_by_text("Admin", exact=True).wait_for()
    assert not page.get_by_text("User", exact=True).is_visible()
