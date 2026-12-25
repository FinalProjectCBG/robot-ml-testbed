"""Ticket 69 on the page, in headless Chrome: a changed model that only the job found is a warning in the report card
and in the status line, both in sight without a click. Skipped without Playwright or Google Chrome.
"""
import shutil

from testbed.chat_ui import ChatApp

from test_changed_hash_warning import WARNING, replaced_after_approval, since_approval
from test_chat_agent import ScriptedLLM
from test_confirm_a_fix import (NEW_HASH, OLD_HASH, RETRAINED, TESTED, model_on_lab_gpu, forget_hashes, on_lab_gpu, policy_at,
                                proposing)
from test_confirm_a_fix_page import run_the_first
from test_page_in_chrome import (REPORTED_RUN, STRAY, asked, chrome, page, reported_in_page,  # noqa: F401  (two fixtures)
                                 served, sync_api)
from test_remote_runs import private_secrets, remote  # noqa: F401  (two fixtures)
from test_status_line import shows

STATUS = "Phase: Debugging · Machine: lab-gpu · Model: policy.npz (hash {}) · Run: {}"


def test_the_status_line_and_the_report_show_the_change_without_a_click(page, tmp_path, remote):
    model, machines = model_on_lab_gpu(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    with served(ChatApp(ScriptedLLM(*proposing(run, run)), out_dir=tmp_path / "runs", machines=machines)) as base:
        run_the_first(page, base, timeout=120000)
        shows(page, STATUS.format(OLD_HASH[:8], "R1"))  # no warning
        forget_hashes(remote)
        asked(page, "Test it again.")
        shutil.copy(RETRAINED, model)
        page.get_by_role("button", name="Approve and run").click()

        changed = STATUS.format(NEW_HASH[:8], "R2") + f" · ⚠ The model changed since R1 (hash {OLD_HASH[:8]})"
        sync_api.expect(page.locator("#status-line")).to_have_text(changed, timeout=60000)
        page.get_by_text("Explained.", exact=True).nth(1).wait_for(timeout=60000)  # the replays are over
        report = page.locator("#panel .card", has=page.get_by_role("heading", name="Report", exact=True))
        assert report.get_by_text("⚠ " + WARNING, exact=True).is_visible()
        assert page.evaluate(STRAY, "body") == []
        page.reload()
        shows(page, changed)


def test_a_change_the_warning_names_is_not_told_a_second_time_as_not_verified(page, tmp_path):
    both = dict(REPORTED_RUN, report=dict(REPORTED_RUN["report"], model_warning=WARNING))  # verified is false in it
    with served(ChatApp(ScriptedLLM(), out_dir=tmp_path / "runs")) as base:
        shown = reported_in_page(page, base, both).inner_text()

    assert "⚠ " + WARNING in shown
    assert "Not verified" not in shown


def test_a_file_replaced_after_the_approval_is_a_warning_in_the_status_line_and_the_report(page, tmp_path, monkeypatch):
    model = shutil.copy(TESTED, tmp_path / "policy.npz")
    replaced_after_approval(monkeypatch, model, RETRAINED)
    with served(ChatApp(ScriptedLLM(*proposing(policy_at(model))), out_dir=tmp_path / "runs")) as base:
        run_the_first(page, base)

        shows(page, f"Phase: Debugging · Machine: this computer · Model: policy.npz (hash {NEW_HASH[:8]}) · Run: R1 · "
                    f"⚠ The model changed after R1 was approved (hash {OLD_HASH[:8]})")
        assert page.get_by_text("⚠ " + since_approval("R1", OLD_HASH, NEW_HASH), exact=True).is_visible()
