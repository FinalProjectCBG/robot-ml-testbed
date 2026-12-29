"""Install a ZIP in one browser role and select its scenario as a user."""
from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, joint_files  # noqa: F401


def test_review_real_source_and_select_an_enabled_attack_in_a_user_run(page, plugin_site, catalog):
    page.set_default_timeout(7000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    files = joint_files()
    files["notes.txt"] = "<button>Injected</button>"
    select_file(page, "Upload attack ZIP", {
        "name": "policy.zip", "mimeType": "application/zip", "buffer": archive(files)})
    page.get_by_text("Local joint example", exact=True).wait_for()
    page.get_by_text("notes.txt", exact=True).click()
    page.get_by_text(files["notes.txt"], exact=True).wait_for()
    assert not page.get_by_role("button", name="Injected").count()
    assert not list(catalog.iterdir())
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Enable attack").click()
    page.get_by_text("Enabled joint-drift.", exact=True).wait_for()
    trial = page.locator("#installed-use").inner_text()
    assert "Offline trial passed" in trial and "bc_policy.npz" in trial and "observation" in trial
    assert page.get_by_label("Attack", exact=True).input_value() == "joint-drift"
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Attack", exact=True).select_option("joint-drift")
    assert not page.get_by_label("Upload attack ZIP").is_visible()
    page.get_by_role("button", name="Review test").click()
    page.get_by_text("mock-sim · Clean baseline + joint-drift", exact=True).wait_for()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_role("cell", name="joint-drift", exact=True).wait_for()


def test_timeout_explains_the_failed_trial_and_allows_a_new_review(page, plugin_site, catalog):
    page.set_default_timeout(12000)
    page.goto(plugin_site("moderator"))
    files = joint_files()
    files["flicker.py"] += "\n    def perceive(self, obs, query):\n        import time\n        time.sleep(15)\n"
    select_file(page, "Upload attack ZIP", {"name": "slow.zip", "mimeType": "application/zip", "buffer": archive(files)})
    page.get_by_role("button", name="Enable attack").click()
    page.locator("#plugin-note.error").wait_for()
    note = page.locator("#plugin-note").inner_text()
    assert "5 seconds" in note and "trial" in note
    assert not page.locator("#installed").is_visible() and not list(catalog.iterdir())
    select_file(page, "Upload attack ZIP", {"name": "fixed.zip", "mimeType": "application/zip",
                                            "buffer": archive(joint_files())})
    page.get_by_role("button", name="Enable attack").click()
    page.get_by_text("Enabled joint-drift.", exact=True).wait_for()
