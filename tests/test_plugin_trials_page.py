"""Review a shared plugin on the account website with an enrolled HTTP worker."""

from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_trials import moderator  # noqa: F401
from test_plugin_uploads import archive, catalog, joint_files  # noqa: F401
from test_pool_jobs import claim, finish, site, start  # noqa: F401


expect = sync_api.expect


def review_attack(page, site):
    page.set_default_timeout(7000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(site.base)
    page.locator("#sign-in").click()
    page.locator("#demo-user").select_option("maya")
    page.locator("#demo-continue").click()
    page.get_by_role("link", name="Open Workspace").click()
    page.get_by_role("link", name="Add plugin").click()
    select_file(page, "Upload attack ZIP", {
        "name": "policy.zip", "mimeType": "application/zip", "buffer": archive(joint_files())})
    expect(page.locator("#plugin-title")).to_contain_text("joint-drift")
    expect(page.locator("#plugin-warning")).to_contain_text("isolated check")
    expect(page.locator("#plugin-warning")).not_to_contain_text("worker")
    assert not claim(site.worker)
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Trust and enable attack").click()
    expect(page.locator("#plugin-warning")).to_contain_text("Queued")


def test_moderator_follows_isolated_trial_and_selects_the_new_attack(page, site, moderator, catalog):
    review_attack(page, site)
    job = claim(site.worker)
    start(site.worker, job)
    expect(page.locator("#plugin-warning")).to_contain_text("Running")
    expect(page.locator("#installed")).to_be_hidden()
    expect(page.locator("#enable-plugin")).to_be_disabled()
    finish(site.worker, job, passed=True)
    expect(page.locator("#installed-name")).to_have_text("Enabled joint-drift.")
    expect(page.locator("#installed-use")).to_contain_text("isolated check passed")
    page.get_by_role("link", name="Workspace", exact=True).click()
    select_model_file(page, POLICY)
    page.get_by_label("Attack", exact=True).select_option("joint-drift")
    expect(page.locator("#attack")).to_have_value("joint-drift")


def test_reopening_add_plugin_recovers_an_approved_trial_and_safe_failure(page, site, moderator, catalog):
    review_attack(page, site)
    job = claim(site.worker)
    page.reload()
    expect(page.locator("#plugin-title")).to_contain_text("joint-drift")
    expect(page.locator("#plugin-warning")).to_contain_text("Preparing")
    assert start(site.worker, job)["remaining"] == 5
    finish(site.worker, job, passed=False, detail="private machine /home/worker")
    expect(page.locator("#plugin-note.error")).to_contain_text("remains disabled")
    assert "private" not in page.locator("#manage-plugins").inner_text()
    assert "/home/worker" not in page.locator("#plugin-note").inner_text()
    expect(page.locator("#upload-attack")).to_be_enabled()
    expect(page.locator("#installed")).to_be_hidden()
    assert "joint-drift" not in site.admin.request("/api/attacks")[1]["available"]


def test_reviewer_can_cancel_even_while_a_trial_waits_for_capacity(page, site, moderator, catalog):
    from test_machine_pool import report
    site.worker.check_in(report(busy=3))
    review_attack(page, site)
    expect(page.locator("#plugin-warning")).to_contain_text("busy")
    cancel = page.get_by_role("button", name="Cancel review")
    assert cancel.is_enabled()
    cancel.click()
    expect(page.locator("#upload-attack")).to_be_enabled()
    site.worker.check_in(report())
    assert not claim(site.worker)
    expect(page.locator("#plugin-title")).to_be_hidden()
    expect(page.locator("#installed")).to_be_hidden()
