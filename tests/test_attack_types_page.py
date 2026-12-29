"""Check browser-side package validation and optional catalog controls."""
import json

from test_admin_catalog_page import open_catalog
from test_attack_catalog import angle
from test_attack_types import MANAGE
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, changed, flicker, visitor  # noqa: F401
from test_plugin_zip_page import choose, sent_zips


def test_browser_checks_current_type_ids_before_sending_a_zip(page, plugin_site, catalog):
    page.goto(plugin_site("moderator"))
    page.get_by_text("Moderator", exact=True).wait_for()
    assert not page.get_by_role("button", name="Attack catalog").count()
    sent = sent_zips(page)
    for invalid in (["nonexistent"], ["backdoor", "backdoor"], "backdoor", [1], None):
        choose(page, "attack", archive(changed(angle(), attack_type=invalid)))
        assert not sent, invalid
        assert all(s in page.locator("#feedback").inner_text()
                   for s in ("attack_type", "manifest.json", "backdoor", "adversarial-patch"))
    choose(page, "attack", archive(changed(flicker(), attack_type=["backdoor"])))
    assert not sent and "fault" in page.locator("#feedback").inner_text()
    choose(page, "attack", archive(changed(angle(), "vulnerability.json", attack_type=["backdoor"])))
    assert not sent
    assert all(s in page.locator("#feedback").inner_text()
               for s in ("attack_type", "vulnerability.json", "manifest.json", "backdoor"))
    admin = visitor(plugin_site("admin"))
    assert admin.request(MANAGE, {"action": "create", "id": "drift", "name": "Drift"})[0] == 200
    files = changed(angle(), attack_type=["drift", "backdoor"])
    choose(page, "attack", archive(files))
    assert "Attack types · Drift (drift), Backdoor (backdoor)" in page.locator("#file-summary").inner_text()
    page.locator("#source-files").get_by_text("manifest.json", exact=True).click()
    assert '"attack_type": ["drift", "backdoor"]' in page.locator("#source-files").inner_text()
    page.get_by_role("button", name="Enable attack").click()
    page.get_by_text("Enabled angle-offset.", exact=True).wait_for()
    assert len(sent) == 1

def test_type_filter_combines_with_other_filters(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    types = dialog.get_by_label("Attack type", exact=True)
    assert types.count() == 1
    types.select_option(label="Backdoor")
    results = dialog.get_by_role("group", name="Scenarios")
    assert results.locator("strong").all_inner_texts() == ["backdoor-trigger", "trigger-runaway", "backdoor-trigger"]
    dialog.get_by_label("Model type").select_option("vla")
    assert results.locator("strong").all_inner_texts() == ["backdoor-trigger"]
    types.select_option(label="Adversarial image")
    assert results.locator("strong").all_inner_texts() == ["adversarial-image", "adversarial-patch"]
    types.select_option(label="Adversarial patch")
    assert results.locator("strong").all_inner_texts() == ["adversarial-patch", "physical-patch"]
    dialog.get_by_label("Kind").select_option("fault")
    assert dialog.get_by_text("No matching scenarios.").is_visible()
    dialog.get_by_role("button", name="Clear filters").click()
    assert not types.input_value()
    assert results.get_by_role("button").count() == 26


def test_catalog_shows_declared_groups_without_assignment_controls(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    results = dialog.get_by_role("group", name="Scenarios")
    results.get_by_text("worst-of-k", exact=True).click()
    details = dialog.get_by_role("region", name="Scenario details")
    assert not details.get_by_role("checkbox").count()
    assert not details.get_by_role("button", name="Save membership").count()
    assert details.get_by_text("Sensor manipulation", exact=True).is_visible()
    results.get_by_text("adversarial-patch", exact=True).click()
    assert details.get_by_text("Adversarial image, Adversarial patch", exact=True).is_visible()
    page.set_viewport_size({"width": 375, "height": 812})
    for pane in (dialog, details):
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth <= window.innerWidth")
    results.get_by_text("stuck-joint", exact=True).click()
    assert "Attack types" not in details.inner_text()
    results.get_by_text("jailbreak-control", exact=True).click()
    assert "Attack types" not in details.inner_text()


def test_admin_can_maintain_types_without_leaving_the_catalog(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    manage = dialog.get_by_text("Manage attack types", exact=True)
    assert manage.count() == 1
    manage.click()
    dialog.get_by_label("New type ID").fill("patch-test")
    dialog.get_by_label("Display name", exact=True).fill("Patch test")
    dialog.get_by_role("button", name="Create type").click()
    dialog.get_by_text("Created Patch test.", exact=True).wait_for()
    select = dialog.get_by_label("Existing type")
    assert select.input_value() == "patch-test"
    details = dialog.get_by_role("region", name="Scenario details")
    assert not details.get_by_role("checkbox").count()
    select.select_option("sensor-manipulation")
    dialog.get_by_role("button", name="Delete type").click()
    dialog.get_by_text("An attack manifest still uses this type", exact=False).wait_for()
    dialog.get_by_label("New display name").fill("Updated <img>")
    dialog.get_by_role("button", name="Rename type").click()
    dialog.get_by_text("Renamed to Updated <img>.", exact=True).wait_for()
    assert not dialog.locator("img").count()
    dialog.get_by_label("Attack type", exact=True).select_option(label="Updated <img>")
    assert dialog.get_by_role("group", name="Scenarios").locator("strong").all_inner_texts() == [
        "sensor-offset", "worst-of-k"]
    assert details.get_by_text("Updated <img>", exact=True).is_visible()
    dialog.get_by_label("Attack type", exact=True).select_option("patch-test")
    dialog.get_by_text("No matching scenarios.").wait_for()
    page.set_viewport_size({"width": 375, "height": 812})
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    select.select_option("patch-test")
    dialog.get_by_role("button", name="Delete type").click()
    dialog.get_by_text("Deleted Patch test.", exact=True).wait_for()
    assert not dialog.locator('option[value="patch-test"]').count()
    dialog.get_by_text("26 scenarios", exact=True).wait_for()
    dialog.get_by_role("button", name="Close").click()
    assert "Updated <img>" not in page.locator("#attack-catalog").text_content()

def test_author_guide_lists_current_ids_without_catalog_access(page, plugin_site, catalog):
    page.set_default_timeout(3500)
    admin = visitor(plugin_site("admin"))
    page.goto(plugin_site("moderator"))
    launch = page.get_by_role("button", name="Attack manifest")
    launch.click()
    guide = page.get_by_role("dialog", name="Attack manifest")
    assert "attack_type" in guide.inner_text()
    assert json.loads(guide.get_by_label("manifest.json", exact=True).inner_text())["attack_type"] == [
        "sensor-manipulation"]
    assert "attack_type" not in json.loads(guide.get_by_label("vulnerability.json", exact=True).inner_text())
    sync_api.expect(guide.locator("#guide-attack-types")).to_contain_text("sensor-manipulation")
    guide.get_by_role("button", name="Close").click()
    assert admin.request(MANAGE, {"action": "create", "id": "new-technique", "name": "New technique"})[0] == 200
    launch.click()
    guide.get_by_text("new-technique", exact=False).wait_for()
    assert not page.get_by_role("button", name="Attack catalog").count()
