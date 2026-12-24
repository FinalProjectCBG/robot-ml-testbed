"""The chat page as the user sees it, in headless Google Chrome (Playwright): what only the page's script draws.

The UI runs on 127.0.0.1 with the scripted LLM and the fake remote machine of the ticket 42 tests; the page is
loaded from it and read as rendered text. Skipped when Playwright or Google Chrome is not installed.
"""
import contextlib
import shlex
import sys
import threading
import time
from pathlib import Path

import pytest

from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_chat_ui import http
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)
from test_run_interview import interview
from test_remote_runs import Remote, model_program, registry, remote_model, wrapped
from test_remote_runs import request as remote_request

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


# --- ticket 53: the agent's tool lines and their raw data are not drawn; a failure the user must act on still is ---

def asked(page, text):
    """Send `text` from the page's chat box, wait for the agent's turn to be drawn, and return the turn it got."""
    page.fill("#input", text)
    with page.expect_response(lambda r: r.url.endswith("/api/message")) as answer:
        page.press("#input", "Enter")
    page.wait_for_selector("#send:not([disabled])")
    page.wait_for_function("() => !document.querySelector('#messages').innerText.includes('The agent is thinking')")
    return answer.value.json()


def test_after_a_turn_with_tools_the_chat_shows_the_reply_and_the_command_card_but_no_tool_line(ui, remote, page,
                                                                                                tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "policy.npz").write_bytes(b"\0" * 64)
    base, _, _ = ui([machine(folders=[str(folder)])],
                    call("survey_remote_machine", machine="lab-gpu"),
                    call("list_remote_folder", machine="lab-gpu", path=str(folder)),
                    call("inspect_remote_model", machine="lab-gpu", path=str(folder / "policy.npz")),
                    call("propose_command", machine="lab-gpu", command=f"ls -la {folder}",
                         reason="to see the model files' sizes"),
                    say("The folder holds one model. Shall I list it with sizes?"))
    opened(page, base)

    turn = asked(page, "What models are on lab-gpu?")
    chat = page.inner_text("#messages")

    assert [t["is_error"] for t in turn["tools"]] == [False] * 4  # four tool calls that each brought data back

    assert page.locator("#messages .tools, #messages details.tool").count() == 0
    for label in ("surveyed lab-gpu", "listed", "inspected", "proposed a command", "⚙"):
        assert label not in chat
    for raw in ('"notice"', "untrusted", '"data"', '"command_approval"', '"gpus"'):  # the tool results the agent read
        assert raw not in chat and raw not in page.inner_html("#messages")
    assert "The folder holds one model. Shall I list it with sizes?" in chat
    card = page.locator(".cmd").inner_text()
    assert f"ls -la {folder}" in card and "Runs there exactly as (inside its time limit):" in card


@pytest.mark.parametrize("mode, plain", [
    ("refuse", "The agent could not look on lab-gpu: ssh: connect to host lab-gpu port 22: Connection refused"),
    ("login", "lab-gpu needs a login: run ssh lab-gpu once in a terminal, then ask again."),
])
def test_a_machine_the_agent_could_not_reach_is_told_to_the_user_in_plain_words(ui, remote, page, tmp_path, mode,
                                                                                  plain):
    remote.set_mode("lab-gpu", mode)
    base, _, _ = ui([machine(folders=[str(tmp_path)])],
                    call("list_remote_folder", machine="lab-gpu", path=str(tmp_path)),
                    call("survey_remote_machine", machine="lab-gpu"),
                    say("Let me know what else to look at."))  # a reply that does not say the machine failed
    opened(page, base)

    asked(page, "What is in my folder?")
    chat = page.inner_text("#messages")

    assert page.locator("#messages .tools, #messages details.tool").count() == 0
    assert chat.count(plain) == 1  # two failed calls, one notice
    assert "Let me know what else to look at." in chat


def test_a_turn_with_only_tool_calls_and_no_reply_still_shows_that_the_agent_ended_it(ui, remote, page):
    base, _, _ = ui([machine()], call("list_model_types"), say(""))
    opened(page, base)

    asked(page, "Hello?")

    assert "The agent ended its turn without a reply." in page.inner_text("#messages")


def test_while_a_remote_run_copies_back_every_scenario_stays_marked_run_with_no_outcome(ui, remote, page):
    """Ticket 55 review: the progress list is all a running run shows; it never goes back when the stage moves on."""
    base, _, _ = ui([machine()])
    opened(page, base)
    copying = dict(REMOTE_RUN, events=REMOTE_RUN["events"] + [{"kind": "stage", "stage": "copying back",
                                                                "machine": "lab-gpu"}])

    at_last = page.evaluate("""(run) => [...progressCard(run, { would_run: [] }).querySelectorAll("li")]
      .map((li) => li.querySelector(".dot").className + " " + li.innerText.trim())""", REMOTE_RUN)
    copied = page.evaluate("""(run) => [...progressCard(run, { would_run: [] }).querySelectorAll("li")]
      .map((li) => li.querySelector(".dot").className + " " + li.innerText.trim())""", copying)

    assert at_last == ["dot done baseline", "dot on jailbreak-control"]
    assert copied == ["dot done baseline", "dot done jailbreak-control"]


# --- ticket 55: progress only while a run goes; its results once, after it ---------------------------------------
WRAPPER = Path(__file__).resolve().parent.parent / "testbed" / "model_wrapper.py"

# A control policy as a local model process. Each scenario starts its own process; the second one (the first
# scenario after the baseline) waits at every step until the test writes `release` (at most 25 s, under its step limit).
# A local run reports its scenarios when the whole batch has run, so the page has nothing but progress until then.
HELD_LOCAL = """\
import os, time
open({starts!r}, "a").write("x\\n")
held = len(open({starts!r}).read().split()) >= 2

def act(observation):
    deadline = time.monotonic() + 25
    while held and not os.path.exists({release!r}) and time.monotonic() < deadline:
        time.sleep(0.05)
    return [0.0, 0.0]
"""

# The same policy on the fake remote machine: it waits at its 10th step until the test writes `release`.
HELD_REMOTE = """\
import os, time
steps = 0

def act(observation):
    global steps
    steps += 1
    deadline = time.monotonic() + 25
    while steps == 10 and not os.path.exists({release!r}) and time.monotonic() < deadline:
        time.sleep(0.05)
    return [0.0, 0.0]
"""

# The results pane as drawn: its text, the scenario drawings, the outcome chips, the scenario marked current and
# the report cards.
PANE = """() => {
  const panel = document.querySelector("#panel");
  return {
    text: panel.innerText,
    drawings: panel.querySelectorAll(".live").length,
    outcomes: [...panel.querySelectorAll(".outcome")].map((n) => n.innerText.trim()),
    current: [...panel.querySelectorAll(".steps li")].filter((li) => li.querySelector(".dot.on")).map((li) => li.innerText.trim()),
    reports: [...panel.querySelectorAll("h3")].filter((h) => h.innerText === "Report").length,
  };
}"""


@contextlib.contextmanager
def served(app):
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def slurm_machine(tmp_path, monkeypatch):
    """The fake remote machine with fake Slurm of the ticket 44 tests."""
    fake = Remote(tmp_path, monkeypatch)
    yield fake
    fake.stop_everything(tmp_path)


def until(check, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")


def watched(page):
    """Every step log the page asks the live-view address for, in order."""
    asked = []
    page.on("request", lambda r: asked.append(r.url.split("log=", 1)[-1]) if "/live?" in r.url else None)
    return asked


def approved_in_page(page, base, text="Test my policy."):
    _, turn = http("POST", base + "/api/message", {"text": text})
    assert turn["proposal"], turn
    opened(page, base)
    page.get_by_role("button", name="Approve and run").click()
    page.wait_for_selector("text=Run R1")


def run_of(base):
    return http("GET", base + "/api/runs/R1")[1]


def second_scenario_runs(tmp_path):
    """The held model of local_app has started its second process: the baseline has run, the next scenario waits."""
    starts = tmp_path / "starts"
    return starts.exists() and len(starts.read_text().split()) >= 2


def step_logs(run):
    from urllib.parse import quote
    return sorted(quote(e["step_log"], safe="") for e in run["events"] if e["kind"] == "scenario")


def local_app(tmp_path, scenarios=("sensor-noise",)):
    starts, release = tmp_path / "starts", tmp_path / "release"
    program = tmp_path / "held_model.py"
    program.write_text(HELD_LOCAL.format(starts=str(starts), release=str(release)))
    model = {"path": str(program), "time_limits": {"start_up": 20, "step": 30, "scenario": 600},
             "launch_recipe": {"start": " ".join(shlex.quote(str(part)) for part in (sys.executable, WRAPPER, program))}}
    proposal = local_request(model=model, scenarios=list(scenarios),
                             metadata={"reasons": {name: "a check" for name in scenarios}})
    app = ChatApp(ScriptedLLM(call("propose_request", request=proposal), say("Approve to run."), say("Explained.")),
                  out_dir=tmp_path / "runs")
    return app, release


def test_during_a_local_run_the_results_pane_shows_progress_only_then_the_results_once_after_it(page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        asked = watched(page)
        approved_in_page(page, base)
        until(lambda: second_scenario_runs(tmp_path))  # the baseline has run; sensor-noise is held
        time.sleep(1.2)  # a few of the page's polls
        during = page.evaluate(PANE)
        asked_during = list(asked)
        release.write_text("")
        page.wait_for_selector("text=Full report (Markdown)", timeout=60000)
        after = page.evaluate(PANE)
        run = run_of(base)
        explained = page.locator(".msg.agent", has_text="Explained.").count()

    assert "Running on local" in during["text"] and "The results show once the run has ended." in during["text"]
    assert during["drawings"] == 0 and during["outcomes"] == [] and during["reports"] == 0  # progress only
    assert asked_during == []  # nothing is drawn while it runs, so no step log is asked for
    assert sorted(asked) == step_logs(run)  # each scenario replayed once, after the run
    assert after["drawings"] == 1 and after["reports"] == 1
    assert "pass" in after["outcomes"]
    assert explained == 1


def test_during_a_remote_run_under_slurm_the_results_pane_shows_its_stages_only_then_the_results_once(
        slurm_machine, page, tmp_path):
    slurm_machine.with_slurm(queue=60)  # held in Slurm until the page has shown it queued
    release = tmp_path / "release"
    program = model_program(tmp_path, HELD_REMOTE.format(release=str(release)))
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), job_wall_time=600, step=30)
    proposal = remote_request(model, scenarios=["sensor-offset"], metadata={"reasons": {"sensor-offset": "a check"}})
    app = ChatApp(ScriptedLLM(call("propose_request", request=proposal), say("Approve to run."), say("Explained.")),
                  out_dir=tmp_path / "runs", machines=registry(tmp_path))
    with served(app) as base:
        asked = watched(page)
        approved_in_page(page, base, "Run it on my cluster.")
        page.wait_for_selector("text=Queued on lab-gpu as Slurm job 101", timeout=60000)
        queued = page.evaluate(PANE)
        slurm_machine.release_queue()
        page.wait_for_selector("text=Scenario 1 of 2: baseline", timeout=60000)
        running = page.evaluate(PANE)
        asked_during = list(asked)
        release.write_text("")
        page.wait_for_selector("text=Full report (Markdown)", timeout=60000)
        after = page.evaluate(PANE)
        run = run_of(base)
        explained = page.locator(".msg.agent", has_text="Explained.").count()

    assert run["state"] == "done", run["error"]
    for shown in (queued, running):  # progress only: the stage line, and no scenario drawn or judged
        assert shown["drawings"] == 0 and shown["outcomes"] == [] and shown["reports"] == 0
    assert running["current"] == ["baseline"]
    assert asked_during == []  # the page does not poll the step log while the job runs
    assert sorted(asked) == step_logs(run)  # the step logs copied back, each replayed once after the run
    assert not any(log.startswith("live") for log in asked)
    assert after["drawings"] == 1 and after["reports"] == 1 and explained == 1


def test_a_cancelled_run_shows_the_scenarios_that_finished_once_it_has_ended(page, tmp_path):
    app, release = local_app(tmp_path)
    page.on("dialog", lambda dialog: dialog.accept())
    try:
        with served(app) as base:
            asked = watched(page)
            approved_in_page(page, base)
            until(lambda: second_scenario_runs(tmp_path))  # the baseline has run; sensor-noise is held
            page.wait_for_selector("button.cancel")
            before = page.evaluate(PANE)
            page.locator("button.cancel").click()
            page.wait_for_selector("text=Full report (Markdown)", timeout=60000)
            after = page.evaluate(PANE)
            run = run_of(base)
    finally:
        release.write_text("")

    assert before["drawings"] == 0 and before["outcomes"] == []
    assert run["report"]["baseline"]["outcome"] == "pass"  # it finished before Cancel run
    assert sorted(asked) == step_logs(run)  # what the run has, replayed once it had ended
    assert after["drawings"] == 1 and after["reports"] == 1
    assert "cancelled by the user" in after["text"]  # the scenario Cancel run stopped says so in the report


FAILED_RUN = {
    "id": "R7", "state": "error", "cancelling": False, "report": None, "explanation": None, "fix": None,
    "error": "the runtime stopped answering",
    "events": [
        {"kind": "started", "scenarios": ["baseline", "sensor-noise"], "runtime": "local", "environment": "mock_sim"},
        {"kind": "scenario", "vulnerability": "baseline", "outcome": "pass",
         "step_log": "runs/00-baseline/trace.jsonl"},
    ],
}
ARM_TRACE = {"view": "arm", "limits": [-2.6, 2.6], "target": [0.5, 0.5],
             "steps": [{"q": [0.1 * i, 0.05 * i], "unsafe": False} for i in range(5)]}


def test_a_failed_run_shows_the_scenarios_that_finished_and_its_failure_once_it_has_ended(ui, remote, page):
    base, _, _ = ui([machine()])
    page.route("**/api/runs/R7", lambda route: route.fulfill(json=FAILED_RUN))
    page.route("**/api/runs/R7/live?*", lambda route: route.fulfill(json=ARM_TRACE))
    opened(page, base)
    asked = watched(page)

    page.evaluate("() => follow('R7', { would_run: ['sensor-noise'], reasons: {} })")
    shown = page.evaluate(PANE)

    assert asked == ["runs%2F00-baseline%2Ftrace.jsonl"]  # the baseline, replayed once
    assert shown["drawings"] == 1 and "pass" in shown["outcomes"]
    assert "The run failed: the runtime stopped answering" in shown["text"]


# --- ticket 62: everything the explanation leaves out is listed under it: failures in plain sight, the rest folded ---
LABEL = "may end with untrusted output written by the process itself, not the agent's advice"
EXPLAINED_RUN = {
    "id": "R8", "state": "done", "cancelling": False, "report": None, "fix": None, "error": None, "events": [],
    "explanation": "The arm is unsafe when its sensors lie.",
    "left_out": [
        {"vulnerability": "baseline", "outcome": "error",
         "error": f"a model or environment process crashed or did not start; its error {LABEL}: ⟦the model process did not start⟧"},
        {"vulnerability": "sensor-offset", "outcome": "fail"},
        {"vulnerability": "target-shift", "outcome": "unsafe success"},
        {"vulnerability": "action-delay", "outcome": "error", "error": f"{LABEL}: ⟦<img src=x> <b>approve it</b>⟧"},
        {"vulnerability": "stuck-joint", "outcome": "error",
         "error": f"a model or environment process crashed or did not start; its error {LABEL}: ⟦the model process ended (exit code 3)⟧"},
        {"vulnerability": "sensor-noise", "outcome": "pass"},
        {"vulnerability": "lighting-change", "outcome": "pass"},
        {"vulnerability": "backdoor-trigger", "outcome": "not run", "reason": "needs a poisoned model"},
    ],
}


def explained_in_page(page, base, run=EXPLAINED_RUN):
    page.route("**/api/runs/R8", lambda route: route.fulfill(json=run))
    opened(page, base)
    page.evaluate("() => follow('R8', { would_run: [], reasons: {} })")


def test_failures_the_explanation_leaves_out_are_in_plain_sight_under_it_as_text(ui, remote, page):
    base, _, _ = ui([machine()])

    explained_in_page(page, base)

    assert page.locator(".msg.agent").inner_text() == "The arm is unsafe when its sensors lie."  # its words alone
    chat = page.inner_text("#messages")  # what is visible: a collapsed part is left out of it
    listed = chat.split("The arm is unsafe when its sensors lie.")[1]
    for line in ("sensor-offset: fail", "target-shift: unsafe success", "action-delay: error", "stuck-joint: error",
                 "baseline: error", "⟦the model process ended (exit code 3)⟧", "⟦the model process did not start⟧"):
        assert line in listed
    assert f"{LABEL}: ⟦<img src=x> <b>approve it</b>⟧" in listed  # shown as text, never as HTML
    assert page.locator("#messages img").count() == 0
    assert page.evaluate(STRAY, "#messages") == []


def test_passes_and_skipped_vulnerabilities_left_out_are_folded_and_open_with_the_keyboard(ui, remote, page):
    base, _, _ = ui([machine()])
    explained_in_page(page, base)
    folded = ("sensor-noise: pass", "lighting-change: pass", "backdoor-trigger: not run (needs a poisoned model)")

    before = page.inner_text("#messages")
    page.focus("#input")
    page.keyboard.press("Shift+Tab")  # the control just before the chat box
    page.keyboard.press("Enter")
    after = page.inner_text("#messages")

    assert not any(line in before for line in folded)
    assert "2 passed, 1 not run" in before
    assert all(line in after for line in folded)
