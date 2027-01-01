"""Walk the shared site in Chrome with offline accounts, a scripted worker and no provider traffic."""
import pytest

from plugin_page import select_file, select_model_file
from test_account_access import account_site  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending
from test_machine_pool import ENROLL
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_examples import uploads  # noqa: F401
from test_plugin_sessions import Client
from test_workspace_references import POISONED
from worker_fixture import LINK, REVISION, ScriptedBox, fetch, metadata, worker


expect = sync_api.expect


def sign_in(page, base, name):
    page.set_default_timeout(8000)
    page.goto(base)
    expect(page.locator("header")).to_contain_text("Offline demo")
    page.locator("#sign-in").click()
    page.locator("#demo-user").select_option(name)
    page.locator("#demo-continue").click()


@pytest.fixture
def transfers():
    """File requests reaching the synthetic provider for this visit."""
    return []


@pytest.fixture
def offline_pool(account_site, tmp_path, page, transfers):
    def source(url):
        transfers.append(url)
        return fetch(url)

    base = account_site(offline_demo=True, model_metadata=metadata)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    sign_in(page, base, "alex")
    page.get_by_role("link", name="Machine pool").click()
    page.get_by_label("Machine name").fill("Scripted CPU worker")
    page.get_by_role("button", name="Issue code").click()
    # Test-only Linux protocol peer. Never pass the code to a command or log.
    code = page.get_by_label("Enrollment code").input_value()
    status, identity = Client(base).request(ENROLL, {"code": code, "platform": "linux"})
    assert status == 201
    box = ScriptedBox()
    # Keep the first wave visible and release the cancelled job separately.
    box.finish.clear()
    box.cleanup.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box, source=source):
        yield base, box


def review_without_capacity(page, path):
    page.get_by_role("button", name="Drain").click()
    expect(page.locator("#workers")).to_contain_text("draining")
    expect(page.locator("#count")).to_have_text("0 ready · 1 enrolled")
    page.get_by_role("link", name="My account").click()
    page.get_by_role("link", name="Open Workspace").click()
    page.get_by_role("link", name="Add plugin").click()
    select_file(page, "Upload attack ZIP", path)


def test_offline_pool_walkthrough(offline_pool, page, chrome, transfers, uploads):
    base, box = offline_pool
    page.get_by_role("button", name="Refresh").click()
    expect(page.locator("#count")).to_have_text("1 ready · 1 enrolled")
    expect(page.get_by_label("Enrollment code")).to_be_hidden()
    expect(page.locator("#workers")).to_contain_text("0 of 3 executors in use")

    with chrome.new_context() as visit:
        tester = visit.new_page()
        sign_in(tester, base, "maya")
        expect(tester.get_by_role("link", name="Machine pool")).to_be_hidden()
        tester.get_by_role("link", name="Open Workspace").click()
        select_model_file(tester, POISONED)
        tester.locator("#chat-input").fill(LINK)
        tester.locator("#send-chat").click()
        expect(tester.locator("#model option:checked")).to_contain_text("arm.npz")
        tester.locator("#add-models summary").click()
        tester.get_by_role("checkbox", name=POISONED.name).check()
        tester.locator("#simulator").select_option("mujoco")
        tester.locator("#add-environments summary").click()
        tester.get_by_role("checkbox", name="Long arm").check()
        tester.locator("#attack").select_option("sensor-offset")
        tester.locator("#review-test").click()
        expect(tester.locator("#model-settings")).to_contain_text("Revision " + REVISION)
        expect(tester.locator("#review-count")).to_have_text("4 ready · 0 skipped")
        expect(tester.locator("#review-pairs")).to_contain_text("Clean baseline + sensor-offset")
        assert not transfers
        with tester.expect_response("**/api/approve") as approval:
            tester.get_by_role("button", name="Approve and run", exact=True).click()
        assert approval.value.status == 202

        summary = tester.locator("#comparison-status")
        rows = tester.locator("#comparison article")
        expect(rows).to_have_count(4)
        expect(rows.filter(has_text="1 of 2")).to_have_count(3, timeout=15000)
        expect(summary).to_have_text("3 running · 1 queued")
        expect(rows.last).to_contain_text("The queue is busy")
        expect(rows.last).not_to_contain_text("capacity")
        expect(rows.filter(has_text="Fetched")).to_have_count(1)
        expect(rows.first).to_contain_text("Default")
        expect(rows.nth(1)).to_contain_text("Long arm")
        rows.first.get_by_role("button", name="Cancel job").click()
        expect(summary).to_have_text("2 running · 1 queued · 1 stopping")
        expect(rows.first).to_contain_text("Stopping")
        expect(rows.last).to_contain_text("Queued")
        box.cleanup.set()
        expect(summary).to_have_text("3 running · 1 cancelled")
        expect(rows.last).to_contain_text("Running")
        box.finish.set()
        expect(summary).to_have_text("3 complete · 1 cancelled")
        expect(rows.first.get_by_role("link", name="Report")).to_have_count(0)
        result = rows.nth(1)
        expect(result).to_contain_text("Revision " + REVISION)
        expect(result.get_by_role("link", name="Step log")).to_have_count(2)
        result.get_by_role("button", name="Replay").click()
        expect(result.locator("robot-replay")).to_be_visible()
        with visit.expect_page() as report:
            result.get_by_role("link", name="Report").click()
        expect(report.value.locator("body")).to_contain_text(REVISION)
        report.value.close()

        # Select the same public link afresh and run only the default environment.
        tester.get_by_role("button", name="New run").click()
        expect(tester.locator("#model")).to_be_disabled()
        expect(tester.get_by_label("Upload model")).to_be_visible()
        expect(tester.get_by_role("status", name="Selected models")).to_be_hidden()
        tester.locator("#chat-input").fill(LINK)
        with tester.expect_response("**/api/model-links") as linked:
            tester.locator("#send-chat").click()
        assert linked.value.status == 200
        expect(tester.get_by_role("status", name="Selected models")).to_contain_text("arm.npz")
        tester.locator("#simulator").select_option("mujoco")
        tester.locator("#attack").select_option("sensor-offset")
        tester.locator("#review-test").click()
        expect(tester.locator("#model-settings")).to_contain_text("Revision " + REVISION)
        expect(tester.locator("#review-count")).to_have_text("1 ready · 0 skipped")
        tester.get_by_role("button", name="Approve and run", exact=True).click()
        expect(summary).to_have_text("1 complete", timeout=15000)
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Revision " + REVISION)
        expect(rows).to_contain_text("Reused")
        assert transfers == [LINK + "/resolve/" + REVISION + "/arm.npz"]

    review_without_capacity(page, uploads / "angle-offset.zip")
    expect(page.locator("#plugin-title")).to_contain_text("angle-offset")
    expect(page.locator("#plugin-warning")).to_contain_text("No isolated worker is available")
    expect(page.locator("#enable-plugin")).to_be_disabled()
    expect(page.locator("#installed")).to_be_hidden()
