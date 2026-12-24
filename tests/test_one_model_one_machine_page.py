"""Ticket 67 on the page, in headless Chrome: what the agent shows while it explains a run reaches the user, so a recipe
that came from a run interview can be asked again and its fix proposed. Skipped without Playwright or Google Chrome.
"""
import json

from testbed.chat_ui import ChatApp
from testbed.run_interview import ModelRecords

from test_chat_agent import ScriptedLLM, call, request, say
from test_one_model_one_machine import CRASHES, answers_for
from test_page_in_chrome import asked, chrome, opened, page, served  # noqa: F401  (two fixtures)
from test_remote_runs import private_secrets, registry, remote  # noqa: F401  (two fixtures)
from test_run_interview import interview
from test_suggested_fixes import process_request, program


def test_a_form_shown_while_a_run_is_explained_reaches_the_page_and_its_answer_brings_the_fix(page, tmp_path):
    model = program(tmp_path, CRASHES, "model.py")
    first, fixed = process_request(model), process_request(model, setup=["module load cuda"])
    app = ChatApp(ScriptedLLM(
        interview(), say("Press Use these."), call("propose_request", request=first), say("Approve it to run."),
        interview(ask=["model_recipe"]), say("CUDA is not loaded. Add the setup line: module load cuda"),
        call("propose_request", request=fixed), say("Here is the fix.")),
        out_dir=tmp_path / "runs", model_records=tmp_path / "model-records.json")
    ModelRecords(tmp_path / "model-records.json").save("arm-policy", {"answers": answers_for(first)})
    with served(app) as base:
        opened(page, base)
        asked(page, "Run the testbed on arm-policy.")
        page.get_by_role("button", name="Use these").click()
        page.get_by_role("button", name="Approve and run").click()
        page.get_by_text("CUDA is not loaded. Add the setup line: module load cuda", exact=True).wait_for(timeout=60000)

        form = page.locator(".interview:not(.done)")
        form.wait_for(timeout=10000)
        assert "Run interview F2" in form.inner_text() and "Model launch recipe" in form.inner_text()
        form.locator("textarea").fill(json.dumps(fixed["model"]["launch_recipe"]))
        form.get_by_role("button", name="Use these").click()
        page.get_by_text("Here is the fix.", exact=True).wait_for(timeout=10000)

        assert "Proposed test request P2" in page.inner_text("#panel")
        assert "+ setup: module load cuda" in page.inner_text("#panel")


def test_a_command_proposed_while_a_run_is_explained_reaches_the_page_too(remote, page, tmp_path):
    app = ChatApp(ScriptedLLM(
        call("propose_request", request=request()), say("Approve it to run."),
        call("propose_command", machine="lab-gpu", command="echo hello", reason="to look"), say("Run it once?"),
        say("It said hello.")), out_dir=tmp_path / "runs", machines=registry(tmp_path))
    with served(app) as base:
        opened(page, base)
        asked(page, "Test my policy.")
        page.get_by_role("button", name="Approve and run").click()
        page.get_by_text("Run it once?", exact=True).wait_for(timeout=60000)

        page.get_by_role("button", name="Run once").click(timeout=10000)

        page.get_by_text("It said hello.", exact=True).wait_for(timeout=10000)
