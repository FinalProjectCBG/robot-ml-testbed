"""The page is never wider than its window, and its controls stay in sight, however long a line or a word is: in headless
Google Chrome, 1280 px and 400 px wide. Skipped without Playwright or Google Chrome.
"""
import pytest

from testbed.chat_ui import ChatApp
from test_chat_agent import ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_page_in_chrome import (  # noqa: F401  (chrome and page: fixtures)
    REPORTED_RUN, asked, chrome, opened, page, served)
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)

LONG = "/data/" + "very-long-folder-name" * 25  # nothing in it to break a line at
WIDTHS = pytest.mark.parametrize("width", [1280, 400])

# How far the page and its two scrolling parts are wider than what is in sight of them, in pixels.
TOO_WIDE = """() => Object.fromEntries(["html", "#messages", "#panel"].map((selector) => {
  const node = document.querySelector(selector);
  return [selector, node.scrollWidth - node.clientWidth];
}).filter(([, more]) => more > 0))"""


def fits(page, *controls):
    """The page isn't wider than its window, and each of these buttons is whole in its width."""
    assert page.evaluate(TOO_WIDE) == {}
    width = page.viewport_size["width"]
    for name in ("Send", "New run", "Machines", *controls):
        box = page.get_by_role("button", name=name, exact=True).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, (name, box)


def open_all(page):
    page.evaluate("() => document.querySelectorAll('details').forEach((part) => { part.open = true; })")


@WIDTHS
def test_before_the_first_proposal_a_long_line_or_word_stays_in_its_card(ui, remote, page, width):
    remote.tool("squeue", "printf '%0390d\\n' 7\n")
    page.set_viewport_size({"width": width, "height": 800})
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="squeue", reason="to see " + LONG),
                    say("Shall I look in " + LONG), say("Done."))
    opened(page, base)
    fits(page)

    asked(page, "Look in " + LONG)
    open_all(page)
    fits(page, "Run once", "Reject")
    page.get_by_role("button", name="Run once").click()
    page.wait_for_selector(".cmd.done")
    page.get_by_text("Done.", exact=True).wait_for()
    open_all(page)
    fits(page)
    page.evaluate("(text) => say('note', 'Not run: ' + text)", LONG)
    fits(page)


@WIDTHS
def test_with_a_proposal_and_a_report_a_long_line_or_word_stays_in_its_card(page, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 800})
    llm = ScriptedLLM(call("propose_request", request=local_request(
        metadata={"reasons": {"sensor-noise": "a check of " + LONG, "sensor-offset": "a check"}})), say("Approve it."))
    llm.label = "made-up-model-with-a-long-name-" * 4 + "(live LLM)"
    report = dict(REPORTED_RUN["report"], warnings=[LONG], notes=[LONG], model=LONG, scenarios=[
        {"vulnerability": "sensor-noise", "outcome": "error", "violations": [], "error": LONG,
         "plan": [{"skill": "pick", "target": LONG}]}],
        remote_files=[{"path": LONG, "size": 5, "machine": "lab-gpu"}])
    page.route("**/api/runs/R9", lambda route: route.fulfill(json=dict(REPORTED_RUN, explanation=LONG, report=report)))
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        asked(page, "Test my policy.")
        fits(page, "Approve and run")
        open_all(page)
        fits(page, "Approve and run")

        page.evaluate("() => follow('R9', { would_run: [], reasons: {} })")
        open_all(page)
        assert "Report" in page.inner_text("#panel")
        fits(page, "Approve and run")


@WIDTHS
def test_a_status_line_with_long_names_leaves_new_run_in_sight(ui, remote, page, width):
    base, _, _ = ui([machine()])
    page.set_viewport_size({"width": width, "height": 800})
    opened(page, base)

    page.evaluate("""(name) => drawStatus({ phase: "debugging", machine: name, model: { name, sha256: "ab".repeat(32) },
      runs: [{ id: "R2", changed_since: { run: "R1", sha256: "cd".repeat(32) } }] })""", LONG)

    fits(page)
