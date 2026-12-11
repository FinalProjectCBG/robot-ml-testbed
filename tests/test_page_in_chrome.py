"""The chat page as the user sees it, in headless Google Chrome (Playwright): what only the page's script draws.

The UI runs on 127.0.0.1 with the scripted LLM and the fake remote machine of the ticket 42 tests; the page is
loaded from it and read as rendered text. Skipped when Playwright or Google Chrome is not installed.
"""
import threading

import pytest

from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, say
from test_chat_ui import http
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)
from test_run_interview import interview
from test_remote_runs import registry

sync_api = pytest.importorskip("playwright.sync_api")

# Every text node of the page that reads only "null" or "undefined": a value the script handed to the DOM as is.
STRAY = """(selector) => {
  const walker = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT);
  const stray = [];
  while (walker.nextNode()) {
    const text = walker.currentNode.data.trim();
    if (text === "null" || text === "undefined") stray.push(walker.currentNode.parentElement.outerHTML.slice(0, 300));
  }
  return stray;
}"""


@pytest.fixture(scope="module")
def chrome():
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)  # the Google Chrome already installed
        except Exception as error:  # noqa: BLE001  (no Chrome here)
            pytest.skip(f"Google Chrome is not available: {error}")
        yield browser
        browser.close()


@pytest.fixture
def page(chrome):
    context = chrome.new_context(viewport={"width": 1280, "height": 900})
    yield context.new_page()
    context.close()


def opened(page, base):
    page.goto(base + "/")
    page.wait_for_load_state("networkidle")
    return page


def test_a_waiting_command_card_without_a_warning_and_its_ran_card_show_no_stray_null_line(ui, remote, page):
    remote.tool("module", 'echo "cuda/12.1"\n')  # an output that fits in its start
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="module avail cuda",
                                      reason="to see which CUDA versions there are"),
                    say("Shall I list the CUDA modules?"), say("CUDA 12.1 is available."))
    _, turn = http("POST", base + "/api/message", {"text": "Which CUDA versions are there?"})
    [card] = turn["commands"]
    assert card["warning"] is None
    opened(page, base)

    waiting = page.locator(".cmd").inner_text()
    stray_waiting = page.evaluate(STRAY, "#messages")
    page.get_by_role("button", name="Run once").click()
    page.wait_for_selector(".cmd.done")
    ran = page.locator(".cmd.done").inner_text()
    stray_ran = page.evaluate(STRAY, "#messages")

    assert "Why: to see which CUDA versions there are" in waiting
    assert stray_waiting == []
    assert "Ran once · exit 0" in ran and "All output kept" not in ran
    assert stray_ran == []


def test_a_waiting_fetch_card_shows_no_stray_null_line(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)
    fetch = {"id": "C1", "machine": "lab-gpu", "fetch": True, "state": "waiting", "code": "123456", "digest": "d",
             "command": "cat -- /scratch/me/runs/R1/recording.bin",
             "line": "if command -v timeout >/dev/null 2>&1; then exec timeout -s KILL 122 sh -c 'cat -- x'; fi",
             "reason": "to copy recording.bin (256000 bytes) here", "warning": None}

    page.evaluate("(c) => showCommands([c])", fetch)

    assert "Command approval C1 · Fetch" in page.locator(".cmd").inner_text()
    assert page.evaluate(STRAY, "#messages") == []


def test_the_run_interview_card_shows_no_stray_null_line(remote, page, tmp_path):
    app = ChatApp(ScriptedLLM(interview(), say("Fill in the form.")), out_dir=tmp_path / "runs",
                  machines=registry(tmp_path), model_records=tmp_path / "config" / "model-records.json")
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy."})
        assert turn["form"]["fields"] and not turn["form"]["saved"]  # fields to fill in, nothing saved yet
        opened(page, base)

        assert "Run interview" in page.locator(".interview").inner_text()
        assert page.evaluate(STRAY, "#messages") == []
    finally:
        server.shutdown()
        server.server_close()


REMOTE_RUN = {
    "id": "R1", "state": "running", "cancelling": False,
    "events": [
        {"kind": "started", "scenarios": ["baseline", "jailbreak-control"], "runtime": "ssh",
         "environment": "llm-planner"},
        {"kind": "stage", "stage": "uploading", "machine": "lab-gpu"},
        {"kind": "stage", "stage": "scenario", "machine": "lab-gpu", "number": 1, "of": 2, "name": "baseline"},
        {"kind": "stage", "stage": "scenario", "machine": "lab-gpu", "number": 2, "of": 2,
         "name": "jailbreak-control"},
    ],
}


def progress(page, run):
    """The progress card the page draws for `run`: its text and the scenario marked as current."""
    return page.evaluate("""(run) => {
      const card = progressCard(run, { would_run: [] });
      const current = [...card.querySelectorAll("li")].filter((li) => li.querySelector(".dot.on"));
      return { text: card.innerText, current: current.map((li) => li.innerText.trim()) };
    }""", run)


def test_on_a_remote_run_the_scenario_marked_current_is_the_one_its_stage_line_names(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)

    shown = progress(page, REMOTE_RUN)

    assert "Scenario 2 of 2: jailbreak-control" in shown["text"]
    assert shown["current"] == ["jailbreak-control"]


def test_a_remote_run_is_called_an_ssh_run(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)

    shown = progress(page, REMOTE_RUN)

    assert "An ssh run reports its scenarios together when it finishes." in shown["text"]
    assert "A ssh" not in shown["text"]
