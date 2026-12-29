"""Check browser-side package validation and optional catalog controls."""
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
        choose(page, "attack", archive(changed(angle(), "vulnerability.json", attack_type=invalid)))
        assert not sent, invalid
        assert all(s in page.locator("#feedback").inner_text()
                   for s in ("attack_type", "backdoor", "adversarial-patch"))
    choose(page, "attack", archive(changed(flicker(), "vulnerability.json", attack_type=["backdoor"])))
    assert not sent and "fault" in page.locator("#feedback").inner_text()
    admin = visitor(plugin_site("admin"))
    assert admin.request(MANAGE, {"action": "create", "id": "drift", "name": "Drift"})[0] == 200
    files = changed(angle(), "vulnerability.json", attack_type=["drift", "backdoor"])
    choose(page, "attack", archive(files))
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
    assert results.get_by_role("button").count() == 24

def test_assign_and_ungroup_this_revision(page, plugin_site, catalog):
    dialog = open_catalog(page, plugin_site("admin"))
    results = dialog.get_by_role("group", name="Scenarios")
    results.get_by_text("worst-of-k", exact=True).click()
    details = dialog.get_by_role("region", name="Scenario details")
    sensor = details.get_by_role("checkbox", name="Sensor manipulation")
    assert sensor.count() == 1 and sensor.is_checked()
    save = details.get_by_role("button", name="Save membership")
    assert save.is_disabled()
    sensor.uncheck()
    backdoor = details.get_by_role("checkbox", name="Backdoor")
    backdoor.check()
    save.click()
    dialog.get_by_text("Saved membership for worst-of-k.", exact=True).wait_for()
    assert details.get_by_role("heading", name="worst-of-k").is_visible()
    dialog.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Attack catalog").click()
    dialog.get_by_label("Attack type", exact=True).select_option(label="Backdoor")
    results.get_by_text("worst-of-k", exact=True).click()
    assert backdoor.is_checked() and not sensor.is_checked()
    page.set_viewport_size({"width": 375, "height": 812})
    for pane in (dialog, details):
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth <= window.innerWidth")
    backdoor.uncheck()
    save.click()
    dialog.get_by_text("Ungrouped worst-of-k.", exact=True).wait_for()
    assert not results.get_by_text("worst-of-k").count()
    dialog.get_by_role("button", name="Clear filters").click()
    results.get_by_text("worst-of-k", exact=True).click()
    assert not details.locator("input:checked").count()
    results.get_by_text("stuck-joint", exact=True).click()
    assert not save.count()
    results.get_by_text("jailbreak-control", exact=True).click()
    assert not save.count()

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
    details.get_by_role("checkbox", name="Patch test").check()
    details.get_by_role("button", name="Save membership").click()
    dialog.get_by_text("Saved membership for sensor-offset.", exact=True).wait_for()
    dialog.get_by_role("button", name="Delete type").click()
    dialog.get_by_text("Reassign or ungroup all members", exact=False).wait_for()
    dialog.get_by_label("New display name").fill("Updated <img>")
    dialog.get_by_role("button", name="Rename type").click()
    dialog.get_by_text("Renamed to Updated <img>.", exact=True).wait_for()
    assert not dialog.locator("img").count()
    dialog.get_by_label("Attack type", exact=True).select_option(label="Updated <img>")
    assert dialog.get_by_role("group", name="Scenarios").locator("strong").all_inner_texts() == ["sensor-offset"]
    renamed = details.get_by_role("checkbox", name="Updated <img>")
    assert renamed.is_checked()
    renamed.uncheck()
    details.get_by_role("button", name="Save membership").click()
    dialog.get_by_text("No matching scenarios.").wait_for()
    page.set_viewport_size({"width": 375, "height": 812})
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    select.select_option("patch-test")
    dialog.get_by_role("button", name="Delete type").click()
    dialog.get_by_text("Deleted Updated <img>.", exact=True).wait_for()
    assert not dialog.locator('option[value="patch-test"]').count()
    dialog.get_by_text("24 scenarios", exact=True).wait_for()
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
    guide.get_by_text("sensor-manipulation", exact=False).wait_for()
    guide.get_by_role("button", name="Close").click()
    assert admin.request(MANAGE, {"action": "create", "id": "new-technique", "name": "New technique"})[0] == 200
    launch.click()
    guide.get_by_text("new-technique", exact=False).wait_for()
    assert not page.get_by_role("button", name="Attack catalog").count()
