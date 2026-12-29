"""An authorized reviewer adds a plugin on a separate screen in the same private session."""
from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, joint_files  # noqa: F401


def test_plugin_screen_is_separate_from_the_test_workspace(page, plugin_site):
    page.set_default_timeout(7000)
    page.goto(plugin_site("moderator"))
    upload = page.get_by_label("Upload attack ZIP")
    testing = page.get_by_role("heading", name="Test a model")
    upload.wait_for()
    assert not testing.is_visible()
    assert not page.get_by_label("Upload model").is_visible()
    assert not page.get_by_role("button", name="New run").is_visible()
    workspace = page.get_by_role("link", name="Workspace")
    workspace.click()
    testing.wait_for()
    assert not upload.is_visible()
    select_model_file(page, POLICY)
    page.get_by_role("link", name="Add plugin").click()
    upload.wait_for()
    workspace.click()
    testing.wait_for()
    assert POLICY.name in page.get_by_label("Model", exact=True).locator("option:checked").inner_text()
    page.reload()
    testing.wait_for()
    assert not upload.is_visible()

    page.goto(plugin_site() + "#plugins")
    testing.wait_for()
    assert not upload.is_visible()
    assert not page.get_by_role("link", name="Add plugin").is_visible()


def test_zip_requirements_are_visible_before_choosing_a_file(page, plugin_site):
    page.goto(plugin_site("admin"))
    page.get_by_label("Upload attack ZIP").wait_for()
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        visible = page.locator("main").inner_text()
        for rule in ("2 MiB", "64 entries", "4 MiB", "UTF-8", "manifest.json", "vulnerability.json",
                     "Python", "launch recipe", "8 KiB"):
            assert rule in visible
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_text("Packaging details", exact=True).click()
    assert "required_capabilities" in page.locator("main").inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_review_names_the_chosen_file_and_cancel_returns_to_uploads(page, plugin_site, catalog):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    select_file(page, "Upload attack ZIP", {
        "name": "drift.zip", "mimeType": "application/zip", "buffer": archive(joint_files())})
    page.get_by_role("button", name="Enable attack").wait_for()
    text = page.locator("main").inner_text()
    assert "drift.zip" in text and "Review attack" in text
    assert "Enabled joint-drift." not in text
    assert "SHA-256" in text and "host's permissions" in text
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Cancel review").click()
    assert page.get_by_label("Upload attack ZIP").is_visible()
    assert "drift.zip" not in page.locator("main").inner_text()
    assert not list(catalog.iterdir())


def test_confirmed_install_names_the_attack_and_where_to_use_it(page, plugin_site, catalog):
    page.set_default_timeout(7000)
    page.goto(plugin_site("moderator"))
    select_file(page, "Upload attack ZIP", {
        "name": "drift.zip", "mimeType": "application/zip", "buffer": archive(joint_files())})
    page.get_by_role("button", name="Enable attack").click()
    enabled = page.get_by_text("Enabled joint-drift.", exact=True)
    enabled.wait_for()
    installed = page.get_by_role("status").filter(has_text="Enabled joint-drift.")
    assert "Attack installed" in installed.inner_text()
    assert "Workspace" in installed.inner_text()
    assert enabled.evaluate("el => el.getBoundingClientRect().bottom <= window.innerHeight")
    assert not page.get_by_role("button", name="Enable attack").is_visible()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Attack", exact=True).wait_for()
    assert page.get_by_label("Attack", exact=True).input_value() == "joint-drift"
    assert not enabled.is_visible()
    page.get_by_role("link", name="Add plugin").click()
    enabled.wait_for()
    select_file(page, "Upload attack ZIP", {
        "name": "broken.zip", "mimeType": "application/zip", "buffer": b"broken"})
    page.get_by_role("status").filter(has_text="ZIP").first.wait_for()
    assert not enabled.is_visible()


def test_a_failed_catalog_refresh_does_not_misreport_installation(page, plugin_site, catalog):
    page.set_default_timeout(7000)
    page.goto(plugin_site("moderator"), wait_until="networkidle")
    select_file(page, "Upload attack ZIP", {
        "name": "drift.zip", "mimeType": "application/zip", "buffer": archive(joint_files())})
    page.route("**/api/simulators", lambda route: route.abort(), times=1)
    with page.expect_response("**/api/plugins/enable") as result:
        page.get_by_role("button", name="Enable attack").click()
    assert result.value.status == 201
    page.get_by_text("Enabled joint-drift.", exact=True).wait_for()
    assert "Refresh choices" in page.locator("main").inner_text()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_role("button", name="Refresh choices").click()
    page.get_by_label("Attack", exact=True).select_option("joint-drift")


def test_rejected_upload_shows_reason_in_view_on_a_phone(page, plugin_site):
    page.set_default_timeout(7000)
    page.set_viewport_size({"width": 390, "height": 640})
    page.goto(plugin_site("admin"))
    page.get_by_label("Upload simulator ZIP").scroll_into_view_if_needed()
    select_file(page, "Upload simulator ZIP", {
        "name": "broken.zip", "mimeType": "application/zip", "buffer": b"broken"})
    reason = page.get_by_role("status").filter(has_text="ZIP").first
    reason.wait_for()
    assert reason.evaluate("el => el.getBoundingClientRect().top >= 0")
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Upload model").wait_for()
    assert not reason.is_visible()
