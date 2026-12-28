"""Ticket 68 on the page, in headless Chrome: the proposal card of a changed model shows the old and new path and hash
in sight, and Approve stays off until the user ticks that it is a fix. Skipped without Playwright or Google Chrome.
"""
import shutil

from testbed.chat_ui import ChatApp

from test_chat_agent import ScriptedLLM, call, request, say
from test_confirm_a_fix import (NEW_HASH, OLD_HASH, RETRAINED, TESTED, model_on_lab_gpu, on_lab_gpu,
                                policy_at, proposing)
from test_page_in_chrome import STRAY, asked, chrome, opened, page, served  # noqa: F401  (two fixtures)
from test_remote_runs import private_secrets, remote  # noqa: F401  (two fixtures)

CONFIRM = "I confirm that this is a fix of the model tested in R1"


def run_the_first(page, base, timeout=60000):
    """Open the page, and approve and finish the conversation's first run there."""
    opened(page, base)
    asked(page, "Test my policy.")
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_text("Explained.", exact=True).wait_for(timeout=timeout)


def test_a_changed_models_card_shows_old_and_new_in_sight_and_approve_is_off_until_the_fix_is_confirmed(page, tmp_path):
    llm = ScriptedLLM(*proposing(policy_at(TESTED), policy_at(RETRAINED)))
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as base:
        run_the_first(page, base)
        asked(page, "I retrained it. Test it again.")
        card = page.locator("#panel .card")
        shown, approve = card.inner_text(), card.get_by_role("button", name="Approve and run")

        for part in ("A changed model", "Tested in R1", str(TESTED), OLD_HASH, "In P2", str(RETRAINED), NEW_HASH,
                     "If it is another model, start it with New run instead."):
            assert part in shown, part  # inner_text leaves out what is folded
        assert approve.is_disabled()
        box = card.get_by_label(CONFIRM)
        box.check()
        assert approve.is_enabled()
        box.uncheck()
        assert approve.is_disabled()
        box.check()
        approve.click()
        page.get_by_text("Run R2 started.").wait_for(timeout=10000)
        assert page.evaluate(STRAY, "main") == []


def test_the_card_says_when_the_changed_models_hash_is_not_known_yet(page, tmp_path, remote):
    model, machines = model_on_lab_gpu(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    llm = ScriptedLLM(*proposing(run, run))
    with served(ChatApp(llm, out_dir=tmp_path / "runs", machines=machines)) as base:
        run_the_first(page, base, timeout=120000)
        shutil.copy(RETRAINED, model)
        asked(page, "I retrained it. Test it again.")

        fix = page.locator("#panel .fix")

        assert "hash " + OLD_HASH in fix.inner_text()
        assert "hash not known yet: the run's job takes it" in fix.inner_text()
        assert page.get_by_role("button", name="Approve and run").is_disabled()


def test_a_path_on_the_card_is_drawn_as_text_and_a_model_with_no_hash_by_its_name(page, tmp_path):
    planted = tmp_path / "<img src=x> <b>a fix.npz"
    shutil.copy(RETRAINED, planted)
    llm = ScriptedLLM(*proposing(request(model="obeying-stand-in"), policy_at(planted)))
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as base:
        run_the_first(page, base)
        asked(page, "Now this one.")

        fix = page.locator("#panel .fix")

        assert str(planted) in fix.inner_text() and page.locator("#panel img").count() == 0
        assert "obeying-stand-in\nno hash" in fix.inner_text()


def test_after_a_reload_and_after_a_refusal_the_card_still_asks_for_the_confirmation(page, tmp_path):
    model = tmp_path / "policy.npz"
    shutil.copy(RETRAINED, model)
    llm = ScriptedLLM(*proposing(policy_at(TESTED), policy_at(model)))
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as base:
        run_the_first(page, base)
        asked(page, "I retrained it. Test it again.")
        opened(page, base)
        approve = page.get_by_role("button", name="Approve and run")
        assert approve.is_disabled() and not page.get_by_label(CONFIRM).is_checked()

        page.get_by_label(CONFIRM).check()
        shutil.copy(TESTED, model)  # changed again while the card waited
        approve.click()

        page.get_by_text("Not approved: This proposal is out of date").wait_for(timeout=10000)
        assert page.get_by_label(CONFIRM).is_checked() and approve.is_enabled()
        page.get_by_label(CONFIRM).uncheck()
        assert approve.is_disabled()
