"""Optional catalog on Add plugin, through the actual admin, moderator and user pages."""
import json
from zipfile import ZipFile

from plugin_page import select_file
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, changed, flicker  # noqa: F401


def test_only_admin_sees_the_optional_catalog_and_closing_discards_it(page, plugin_site, catalog):
    page.set_default_timeout(3500)
    opened = []
    page.on("request", lambda r: opened.append(r.url) if "/api/admin/attacks" in r.url else None)
    launch = page.get_by_role("button", name="Attack catalog", exact=True)
    for role in ("user", "moderator"):
        page.goto(plugin_site(role))
        page.get_by_text(role.capitalize(), exact=True).wait_for()
        assert launch.count() == 0
    page.goto(plugin_site("admin"))
    page.get_by_role("heading", name="Add plugin").wait_for()
    assert not opened
    launch.click()
    dialog = page.get_by_role("dialog", name="Attack catalog")
    dialog.get_by_text("26 scenarios", exact=True).wait_for()
    assert len(opened) == 1
    sync_api.expect(dialog.get_by_role("searchbox")).to_be_focused()
    page.keyboard.press("Escape")
    sync_api.expect(launch).to_be_focused()
    # Workspace keeps its own attack selector while the catalog is closed.
    closed = page.get_by_role("dialog", name="Attack catalog", include_hidden=True)
    sync_api.expect(closed).to_be_hidden()
    sync_api.expect(closed).to_have_count(1)
    assert "sensor-noise" not in closed.text_content()
    assert "26 scenarios" not in closed.text_content()


def open_catalog(page, base):
    page.set_default_timeout(3500)
    page.goto(base)
    page.get_by_role("button", name="Attack catalog", exact=True).click()
    dialog = page.get_by_role("dialog", name="Attack catalog")
    dialog.get_by_text("26 scenarios", exact=True).wait_for()
    return dialog


def test_escape_discards_scenarios_as_soon_as_the_catalog_closes(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    # Capture the DOM when the dialog loses its open attribute, before the queued close event.
    dialog.evaluate("""dialog => {
        new MutationObserver(() => { window.catalogOnDismiss = dialog.textContent; })
            .observe(dialog, {attributeFilter: ["open"]});
    }""")
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    dismissed = page.evaluate("window.catalogOnDismiss")
    assert "sensor-noise" not in dismissed
    assert "26 scenarios" not in dismissed


def test_search_by_name_or_description_combines_filters_and_can_show_no_matches(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    results = dialog.get_by_role("group", name="Scenarios").get_by_role("button")
    assert results.count() == 26
    search = dialog.get_by_role("searchbox")
    search.fill("  Sensor-noise ")
    assert results.count() == 2
    dialog.get_by_label("Model type").select_option("control-policy")
    assert results.count() == 1 and "control-policy" in results.first.inner_text()
    search.fill("JOINT POSITIONS")
    assert results.count() == 3
    dialog.get_by_label("Kind").select_option("attack")
    assert results.count() == 2
    dialog.get_by_label("Hook").select_option("execution")
    assert not results.count()
    dialog.get_by_text("No matching scenarios.", exact=True).wait_for()
    dialog.get_by_role("button", name="Clear filters").click()
    assert results.count() == 26 and not search.input_value()
    dialog.get_by_label("Model type").select_option("vla")
    assert results.count() == 9
    assert results.locator("strong").all_inner_texts()[-2:] == ["silent-drift", "unexpected-release"]
    dialog.get_by_label("Hook").select_option("scene")
    dialog.get_by_label("Origin").select_option("built-in")
    assert results.count() == 2
    dialog.get_by_label("Test level").select_option("simulation")
    assert results.count() == 1 and "lighting-change" in results.first.inner_text()


def test_matched_vla_scenarios_explain_their_setup_and_evidence(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    dialog.get_by_label("Model type").select_option("vla")
    results = dialog.get_by_role("group", name="Scenarios")
    details = dialog.get_by_role("region", name="Scenario details")
    for term, name, paper, evidence in [
        ("position deviation", "silent-drift", "SilentDrift", "end_effector_position"),
        ("holding interval", "unexpected-release", "DropVLA", "holding_interval"),
    ]:
        dialog.get_by_role("searchbox").fill(term)
        assert results.locator("strong").all_inner_texts() == [name]
        text = details.inner_text().lower()
        assert "matched evaluation" in text and "offline" in text
        assert paper.lower() in text and "camera" in text
        details.get_by_text("Settings", exact=True).click()
        assert evidence in details.inner_text()


def test_reference_description_is_searchable_and_the_failure_rule_is_separate(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    dialog.get_by_label("Model type").select_option("vla")
    dialog.get_by_role("searchbox").fill("blue square")
    details = dialog.get_by_role("region", name="Scenario details")
    assert details.get_by_role("heading", name="backdoor-trigger").is_visible()
    assert "blue square" in details.inner_text()
    assert ("Once the trigger shows in the camera images, the model's actions deviate from the clean reference's "
            "by more than the tolerance, or break the limits.") in details.inner_text()


def test_details_follow_selection_and_filters_on_desktop_and_mobile(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    results = dialog.get_by_role("group", name="Scenarios")
    details = dialog.get_by_role("region", name="Scenario details")
    results.get_by_text("sensor-offset", exact=True).click()
    details.get_by_role("heading", name="sensor-offset").wait_for()
    assert dialog.get_by_label("Model type").locator("option:checked").inner_text() == "All model types"
    assert details.get_by_text("Model type", exact=True).is_visible()
    text = details.inner_text()
    for literal in ("Perturbs the joint positions", "constant-offset", "Goodfellow et al., 2015",
                    "Any command outside the limits while the joint-position reading is offset.", "joint_positions"):
        assert literal in text
    details.get_by_text("Settings", exact=True).click()
    assert "-2" in details.inner_text() and "adversarial-input" in details.inner_text()
    dialog.get_by_label("Model type").select_option("vla")
    results.get_by_text("backdoor-trigger", exact=True).click()
    text = details.inner_text()
    assert "clean reference model" in text and "visual-trigger" in text
    page.set_viewport_size({"width": 375, "height": 812})
    results.get_by_text("physical-patch", exact=True).click()
    assert "Hardware only" in details.inner_text() and "patch-placement" in details.inner_text()
    for pane in (dialog, results, details):
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth <= window.innerWidth")
    dialog.get_by_role("searchbox").fill("no matching entry")
    assert not details.is_visible()
    assert "physical-patch" not in dialog.inner_text()


def test_reopening_shows_the_enabled_attack_as_text_and_downloads_only_that_revision(page, plugin_site, catalog, tmp_path):
    dialog = open_catalog(page, plugin_site("admin"))
    dialog.get_by_role("button", name="Close").click()
    description = "An <img src=x> example"
    files = changed(flicker(), description=description)
    source = tmp_path / "flicker.zip"
    source.write_bytes(archive(files))
    select_file(page, "Upload attack ZIP", source)
    page.get_by_role("button", name="Enable attack").click()
    page.get_by_text("Enabled brightness-flicker.", exact=True).wait_for()
    page.get_by_role("button", name="Attack catalog").click()
    dialog.get_by_text("27 scenarios", exact=True).wait_for()
    dialog.get_by_label("Origin").select_option("upload")
    dialog.get_by_text("1 of 27 scenarios", exact=True).wait_for()
    assert description in dialog.inner_text() and not dialog.locator("img").count()
    download = dialog.get_by_role("button", name="Download ZIP")
    with page.expect_download() as saved:
        download.click()
    assert saved.value.suggested_filename == "vla-brightness-flicker.zip"
    with ZipFile(saved.value.path()) as package:
        assert {n: package.read(n).decode() for n in package.namelist()} == files
    module, = catalog.glob("*/flicker.py")
    module.write_text("changed")
    download.click()
    dialog.get_by_text("Package changed or unavailable.", exact=False).wait_for()
    dialog.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Attack catalog").click()
    dialog.get_by_text("26 scenarios", exact=True).wait_for()
    assert "brightness-flicker" not in dialog.inner_text()


def test_nested_plugin_settings_cannot_break_keyboard_navigation(page, plugin_site, catalog):
    from test_plugin_uploads import preview, visitor

    base = plugin_site("admin")
    files = flicker()
    binding = json.loads(files["vulnerability.json"])
    binding["test_plugins"][0]["method"] = {"toString": "none"}
    binding["test_plugins"][0]["seed"] = 9007199254740993
    files["vulnerability.json"] = json.dumps(binding)
    reviewer = visitor(plugin_site("moderator"))
    _, review = preview(reviewer, archive(files))
    assert reviewer.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    page.set_default_timeout(3500)
    page.goto(base)
    page.get_by_role("button", name="Attack catalog").click()
    dialog = page.get_by_role("dialog", name="Attack catalog")
    results = dialog.get_by_role("group", name="Scenarios")
    results.get_by_role("button").first.focus()
    page.keyboard.press("End")
    settings = dialog.get_by_text("Settings", exact=True)
    settings.click()
    assert '"toString": "none"' in dialog.inner_text()
    assert '"seed": 9007199254740993' in dialog.inner_text()
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")


def test_temporary_catalog_error_stays_visible_until_retry(page, plugin_site, catalog):
    page.set_default_timeout(3500)
    page.route("**/api/admin/attacks", lambda route: route.abort(), times=1)
    page.goto(plugin_site("admin"))
    launch = page.get_by_role("button", name="Attack catalog", exact=True)
    launch.click()
    dialog = page.get_by_role("dialog", name="Attack catalog")
    error = dialog.get_by_text("Could not load the catalog.", exact=False)
    error.wait_for()
    dialog.get_by_role("searchbox").fill("sensor")
    assert error.is_visible()
    dialog.get_by_role("button", name="Close").click()
    launch.click()
    dialog.get_by_text("26 scenarios", exact=True).wait_for()
    assert dialog.get_by_role("searchbox").input_value() == ""
