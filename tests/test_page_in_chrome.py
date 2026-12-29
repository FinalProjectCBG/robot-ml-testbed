"""The chat page as the user sees it, in headless Google Chrome (Playwright): what only the page's script draws.

The UI runs on 127.0.0.1 with the scripted LLM and the fake remote machine of the ticket 42 tests; the page is
loaded from it and read as rendered text. Skipped when Playwright or Google Chrome is not installed.
"""
import contextlib
import hashlib
import shlex
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

from testbed import secrets
from testbed.chat_ui import ChatApp, make_server
from testbed.demo_agent import ScriptedDemoLLM
from testbed.run_interview import ModelRecords
from test_chat_agent import CLEAN, ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_chat_ui import http
from test_confirm_a_fix import NEW_HASH, OLD_HASH, RETRAINED, TESTED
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
            # The Google Chrome already installed. About 20 s after it starts, it starts Google's updater, which keeps
            # Chrome's output open for minutes; Playwright's close() waits for that output to end. So: no updater.
            browser = p.chromium.launch(channel="chrome", headless=True, args=["--disable-updater-scheduler"])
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
             "line": "if command -v timeout >/dev/null 2>&1; then exec timeout -s KILL 3602 sh -c 'cat -- x'; fi",
             "time_limit": 3600,
             "reason": "to copy recording.bin (256000 bytes) here", "warning": None}

    page.evaluate("(c) => showCommands([c])", fetch)

    assert "Command approval C1 · Fetch" in page.locator(".cmd").inner_text()
    assert page.evaluate(STRAY, "#messages") == []


def test_interview_chooses_a_simulator_by_name_or_reopens_a_saved_manual_recipe_without_editing_json(
        page, tmp_path):
    from test_run_interview import local_answers

    model, answers = local_answers()
    answers.update(environment_recipe={"value": {"start": "python old.py"}}, scenarios={"value": ["sensor-offset"]})
    records = tmp_path / "model-records.json"
    ModelRecords(records).save("arm-policy", {"answers": answers})
    request = local_request(model=model, environment="mujoco", scenarios=["sensor-offset"])
    request["metadata"]["decided"] = {"limits": "the selected arm's limits"}
    app = ChatApp(ScriptedLLM(interview(ask=["environment_recipe", "limits"]), say("Choose a simulator."),
                              call("propose_request", request=request), say("Review the proposal.")),
                  out_dir=tmp_path / "runs", model_records=records)
    with served(app) as base:
        http("POST", base + "/api/message", {"text": "Change the simulator for arm-policy."})
        opened(page, base)
        picker = page.get_by_role("combobox", name="Simulator")
        assert picker.is_visible()
        manual = page.get_by_label("Simulator launch recipe")
        assert manual.is_visible() and "python old.py" in manual.input_value()
        limits = page.locator(".field").filter(has_text="Limits").get_by_role("checkbox")
        assert limits.is_disabled()
        picker.select_option(value="mujoco")
        assert not manual.is_visible()
        assert "registered remote machine" in page.locator(".interview").inner_text()
        limits.check()
        page.get_by_role("button", name="Use these").click()
        page.wait_for_selector(".approve button", timeout=5000)
        assert 'sh "$ROBOT_TESTBED_PLUGIN_FOLDER/start.sh"' in page.inner_text("#panel")
        assert "python old.py" not in page.inner_text("#panel")


def test_a_replaced_simulator_recipe_is_marked_in_the_open_and_both_recipes_can_be_read_with_the_keyboard(
        ui, page):
    simulator = {"name": "mujoco", "launch_recipe": {"setup": ["export ARM=new"], "start": "/opt/test/start",
                                                     "resources": {"gpus": 1}}, "time_limits": {"step": 7}}
    base, _, _ = ui([], call("propose_request", request=local_request(environment=simulator)), say("Ready."))
    http("POST", base + "/api/message", {"text": "Use the new setup."})
    opened(page, base)
    card = page.locator(".card").filter(has_text="Approve and run")
    mark = card.get_by_text("The launch recipe differs from the plugin’s default.", exact=True)
    assert mark.is_visible()
    for line in ("export ARM=new", "/opt/test/start", '"gpus": 1', "Start-up 60 s", "Step 7 s", "Scenario 600 s"):
        assert line in card.inner_text()
    original = 'sh "$ROBOT_TESTBED_PLUGIN_FOLDER/start.sh"'
    assert original not in card.inner_text()
    control = card.get_by_text("Show the plugin’s default recipe", exact=True)
    control.press("Enter", timeout=3000)
    assert original in card.inner_text() and mark.is_visible()
    control.press("Space")
    assert original not in card.inner_text() and mark.is_visible()


# --- ticket 57: a command approval card folds the full line that runs behind "Show exactly what runs" ---

def full_line(card, line):
    """The full line on the card, wherever the card has put it."""
    return card.get_by_text(line, exact=True)


def test_a_waiting_command_card_shows_what_the_user_decides_on_and_folds_the_full_line(ui, remote, page):
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="ls /data/shared",
                                      reason="to see the shared models"), say("Shall I list them?"))
    _, turn = http("POST", base + "/api/message", {"text": "Which models are shared?"})
    [sent] = turn["commands"]
    opened(page, base)
    card = page.locator(".cmd")

    for shown in ("lab-gpu", "ls /data/shared", "Why: to see the shared models",
                  "⚠ Touches /data/shared, outside your folders on lab-gpu (none set)",
                  "Time limit: 2 min, if the machine can enforce it"):
        assert card.get_by_text(shown, exact=True).is_visible(), shown
    assert card.get_by_role("button", name="Run once").is_visible()
    assert card.get_by_role("button", name="Reject").is_visible()
    assert not full_line(card, sent["line"]).is_visible()

    card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)

    assert full_line(card, sent["line"]).is_visible()


def test_after_the_command_has_run_the_same_control_still_shows_the_full_line(ui, remote, page):
    remote.tool("module", 'echo "cuda/12.1"\n')
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="module avail cuda",
                                      reason="to see which CUDA versions there are"), say("Run it?"), say("Done."))
    _, turn = http("POST", base + "/api/message", {"text": "Which CUDA versions are there?"})
    [sent] = turn["commands"]
    opened(page, base)
    page.get_by_role("button", name="Run once").click()
    card = page.locator(".cmd.done")
    card.wait_for()

    assert card.get_by_text("Time limit: 2 min, if the machine can enforce it", exact=True).is_visible()
    assert not full_line(card, sent["line"]).is_visible()

    card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)

    assert full_line(card, sent["line"]).is_visible()
    assert full_line(card, sent["line"]).text_content() == sent["line"]  # as it ran, line breaks included


def test_a_fetch_card_folds_its_full_line_before_and_after_it_runs_and_shows_its_own_limit(slurm_machine, page,
                                                                                          tmp_path):
    program = model_program(tmp_path, """\
        with open("log.txt", "w") as handle:
            handle.write("0123456789")

        def act(observation):
            return [0.0, 0.0]
    """)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))
    proposal = remote_request(model, scenarios=["sensor-offset"], metadata={"reasons": {"sensor-offset": "a check"}})
    app = ChatApp(ScriptedLLM(call("propose_request", request=proposal), say("Approve to run."), say("Explained.")),
                  out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"))
    with served(app) as base:
        _, turn = http("POST", base + "/api/message", {"text": "Run it on my cluster."})
        http("POST", base + "/api/approve", {"proposal": turn["proposal"]["id"], "digest": turn["proposal"]["digest"]})
        until(lambda: run_of(base)["state"] in ("done", "error"))
        log = next(f for f in run_of(base)["report"]["remote_files"] if f["path"].endswith("/log.txt"))
        sent = http("POST", base + "/api/runs/R1/fetch", {"path": log["path"]})[1]["command"]
        opened(page, base)
        card = page.locator(".cmd")

        for shown in ("lab-gpu", sent["command"], "Why: " + sent["reason"],
                      "Time limit: 1 hour, if the machine can enforce it"):
            assert card.get_by_text(shown, exact=True).is_visible(), shown
        assert card.get_by_role("button", name="Reject").is_visible()
        assert not full_line(card, sent["line"]).is_visible()
        card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)
        assert full_line(card, sent["line"]).is_visible()

        card.get_by_role("button", name="Run once").click()
        card = page.locator(".cmd.done")
        card.wait_for()

        assert "Fetched once" in card.inner_text()
        assert card.get_by_text("Time limit: 1 hour, if the machine can enforce it", exact=True).is_visible()
        assert not full_line(card, sent["line"]).is_visible()
        card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)
        assert full_line(card, sent["line"]).is_visible()


def test_a_running_command_card_shows_the_time_limit_and_folds_the_full_line(ui, remote, page, tmp_path):
    release = tmp_path / "release"
    remote.tool("module", f'while [ ! -e "{release}" ]; do sleep 0.05; done\n')
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="module avail cuda",
                                      reason="to see which CUDA versions there are"), say("Run it?"), say("Done."))
    _, turn = http("POST", base + "/api/message", {"text": "Which CUDA versions are there?"})
    [sent] = turn["commands"]
    try:
        opened(page, base)
        page.get_by_role("button", name="Run once").click()
        until(remote.calls)  # it has reached the machine, and waits there
        page.reload()
        card = page.locator(".cmd")
        card.get_by_text("Running…", exact=True).wait_for()

        assert card.get_by_text("Time limit: 2 min, if the machine can enforce it", exact=True).is_visible()
        assert not full_line(card, sent["line"]).is_visible()
        card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)
        assert full_line(card, sent["line"]).is_visible()
    finally:
        release.write_text("")
        until(lambda: http("GET", base + "/api/state")[1]["commands"][0]["state"] == "ran")


def test_a_failed_command_card_shows_the_time_limit_and_folds_the_full_line(ui, remote, page, tmp_path, monkeypatch):
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="nvidia-smi",
                                      reason="to see the GPUs"), say("Run it?"), say("It could not run."))
    _, turn = http("POST", base + "/api/message", {"text": "Check the GPUs."})
    [sent] = turn["commands"]
    opened(page, base)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no ssh here
    page.get_by_role("button", name="Run once").click()
    card = page.locator(".cmd")
    card.get_by_text("It could not be run:").wait_for()

    assert card.get_by_text("Time limit: 2 min, if the machine can enforce it", exact=True).is_visible()
    assert not full_line(card, sent["line"]).is_visible()
    card.get_by_text("Show exactly what runs", exact=True).click(timeout=5000)
    assert full_line(card, sent["line"]).is_visible()


def test_a_replaced_or_rejected_command_never_ran_so_its_card_does_not_offer_what_runs(ui, remote, page):
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="echo first", reason="to try"),
                    say("Run it?"),
                    call("propose_command", machine="lab-gpu", command="echo second", reason="to try"), say("Or this?"))
    http("POST", base + "/api/message", {"text": "Say something."})
    http("POST", base + "/api/message", {"text": "Something else."})
    opened(page, base)
    page.get_by_role("button", name="Reject").click()
    page.get_by_text("Rejected: it did not run.", exact=True).wait_for()

    assert page.get_by_text("Replaced by a newer command: it did not run.", exact=True).is_visible()
    assert page.locator(".cmd").count() == 2
    assert page.get_by_text("Show exactly what runs").count() == 0
    assert remote.calls() == []


def test_the_folded_full_line_opens_with_the_keyboard(ui, remote, page):
    base, _, _ = ui([machine()], call("propose_command", machine="lab-gpu", command="module avail cuda",
                                      reason="to see which CUDA versions there are"), say("Run it?"))
    _, turn = http("POST", base + "/api/message", {"text": "Which CUDA versions are there?"})
    [sent] = turn["commands"]
    opened(page, base)
    card = page.locator(".cmd")

    card.get_by_role("button", name="Run once").focus()
    page.keyboard.press("Shift+Tab")  # the control just before Run once
    page.keyboard.press("Enter")

    assert full_line(card, sent["line"]).is_visible()
    assert remote.calls() == []  # opening it runs nothing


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
    card = page.locator(".cmd")
    assert card.get_by_text(f"ls -la {folder}", exact=True).is_visible()
    assert not full_line(card, turn["commands"][0]["line"]).is_visible()  # folded (ticket 57), and still on the card
    card.get_by_text("Show exactly what runs", exact=True).click()
    assert full_line(card, turn["commands"][0]["line"]).is_visible()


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


def test_a_long_reply_is_shown_whole(ui, remote, page):
    base, _, _ = ui([machine()], say(LONG_REPLY + "\nShall I test sensor-offset?"))
    opened(page, base)

    asked(page, "What can go wrong?")
    reply = page.locator("#messages .msg.agent")

    shown = reply.inner_text().split()
    assert shown == (LONG_REPLY + "\nShall I test sensor-offset?").split()  # every word, with nothing added
    assert reply.evaluate("(m) => m.scrollHeight - m.clientHeight") <= 0  # and no line of it cut off or scrolled away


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
# A local run reports each scenario when it ends: the page marks it as run, and shows no result until the run has ended.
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
    assert during["current"] == ["sensor-noise"]  # the baseline has ended, so the scenario marked current is the next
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


# --- ticket 60: the header shows the agent and only the missing secrets; the empty chat says how to start ----------
def app_naming(tmp_path, *secret_names, llm=None):
    return ChatApp(llm or ScriptedLLM(), out_dir=tmp_path / "runs", secret_names=list(secret_names))


def test_with_every_secret_set_the_header_shows_no_secret(page, tmp_path):
    secrets.set_secret("MADE_UP_KEY", "made-up-value-1234")
    secrets.set_secret("OTHER_MADE_UP_KEY", "made-up-value-5678")
    with served(app_naming(tmp_path, "MADE_UP_KEY", "OTHER_MADE_UP_KEY")) as base:
        opened(page, base)
        header = page.inner_text("header")

    assert "Agent: LLM agent" in header  # the state has been drawn
    assert "MADE_UP_KEY" not in header


def test_a_missing_secret_is_the_only_one_the_header_names_and_it_says_missing(page, tmp_path):
    secrets.set_secret("MADE_UP_KEY", "made-up-value-1234")
    with served(app_naming(tmp_path, "MADE_UP_KEY", "ABSENT_KEY")) as base:
        opened(page, base)

        assert page.locator("header").get_by_text("ABSENT_KEY: missing", exact=True).is_visible()
        assert "MADE_UP_KEY" not in page.inner_text("header")


EMPTY_CHAT = ("Type below which model to test and what could go wrong. The agent proposes a test request. "
              "Nothing runs until you approve it.")


def test_the_empty_chat_says_what_to_type_and_that_nothing_runs_without_approval(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)

    assert page.inner_text("#messages").strip() == EMPTY_CHAT
    assert page.get_by_text(EMPTY_CHAT, exact=True).is_visible()


def test_the_empty_chat_text_goes_away_with_the_first_message(page, tmp_path):
    ready, release = held(say("Which model shall I test?"))
    with served(ChatApp(ScriptedLLM(ready), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        page.fill("#input", "Hello.")
        page.press("#input", "Enter")
        page.wait_for_selector("text=The agent is thinking")
        while_thinking = page.get_by_text(EMPTY_CHAT, exact=True).is_visible()
        release.set()
        page.wait_for_selector("text=Which model shall I test?")

        assert not while_thinking
        assert not page.get_by_text(EMPTY_CHAT, exact=True).is_visible()


def test_after_a_reload_with_a_waiting_proposal_the_empty_chat_text_is_not_beside_its_note(page, tmp_path):
    with served(ChatApp(ScriptedLLM(*PROPOSE), out_dir=tmp_path / "runs")) as base:
        http("POST", base + "/api/message", {"text": "Test my policy."})
        opened(page, base)

        assert notes(page, "P1") == ["Proposal P1 is ready. Nothing runs until you approve it."]
        assert not page.get_by_text(EMPTY_CHAT, exact=True).is_visible()


def test_the_header_keeps_only_the_title_the_agent_badge_and_the_machines_button(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)

    lines = [line.strip() for line in page.inner_text("header").splitlines() if line.strip()]

    assert lines == ["Robot AI Security Testbed", "Agent: LLM agent", "Machines"]


def test_the_badge_names_a_scripted_agent_and_marks_it_apart_from_a_live_one(page, tmp_path):
    live = ScriptedLLM()
    live.label = "claude-made-up (live LLM)"
    drawn = {}
    for name, llm in (("Agent: claude-made-up (live LLM)", live),
                      ("Agent: Scripted demo agent (not a live LLM)", ScriptedDemoLLM())):
        with served(app_naming(tmp_path, llm=llm)) as base:
            opened(page, base)
            badge = page.locator("header").get_by_text(name, exact=True)
            assert badge.is_visible(), name
            drawn[name] = badge.evaluate("(node) => getComputedStyle(node).backgroundColor")

    assert len(set(drawn.values())) == 2, drawn  # the scripted one stands out


def test_the_machines_button_in_the_header_opens_the_panel(ui, remote, page):
    base, _, _ = ui([machine()])
    opened(page, base)
    before = page.get_by_text("Remote machines", exact=True).is_visible()

    page.locator("header").get_by_role("button", name="Machines").click()
    page.get_by_text("ssh host alias: lab-gpu", exact=True).wait_for(timeout=10000)

    assert not before
    assert page.get_by_text("Remote machines", exact=True).is_visible()


# --- ticket 59: the chat fills the page until the first proposal; then the right pane opens and stays open ----------
def test_before_any_proposal_the_chat_fills_the_page_and_the_right_pane_is_not_visible(ui, remote, page):
    base, _, _ = ui([machine()], say("Which model shall I test?"))
    opened(page, base)
    asked(page, "Hello.")  # a turn that brings no proposal

    chat = page.locator("section", has=page.locator("#messages")).bounding_box()

    assert not page.locator("#panel").is_visible()
    assert not page.get_by_text("Test request and results").is_visible()
    assert chat["x"] <= 20 and chat["x"] + chat["width"] >= 1260  # the page is 1280 wide


def held(step):
    """A scripted LLM answer that waits until the test sets the event returned with it: the agent is still thinking."""
    release = threading.Event()

    def answer(messages):
        assert release.wait(30), "the test never released the agent"
        return step

    return answer, release


def test_when_a_proposal_arrives_the_right_pane_opens_and_the_text_being_typed_is_kept(page, tmp_path):
    ready, release = held(say("Approve to run."))
    app = ChatApp(ScriptedLLM(call("propose_request", request=local_request()), ready), out_dir=tmp_path / "runs")
    with served(app) as base:
        opened(page, base)
        page.fill("#input", "Test my policy.")
        page.press("#input", "Enter")
        page.wait_for_selector("text=The agent is thinking")
        page.type("#input", "Also, which robot")  # the next message, half written
        open_before = page.locator("#panel").is_visible()
        release.set()
        page.wait_for_selector("text=Approve to run.")

        assert not open_before
        assert page.locator("#panel").is_visible()
        assert "Proposed test request P1" in page.inner_text("#panel")
        assert page.input_value("#input") == "Also, which robot"


# A reply long enough to scroll, whose lines wrap differently once the right pane takes part of the page.
LONG_REPLY = "\n".join(f"Line {i}. " + "A policy can fail when its joint sensors are wrong. " * 6 for i in range(40))


@contextlib.contextmanager
def proposal_on_its_way(page, tmp_path):
    """The page with a long chat, while the agent thinks about its first proposal; yields what lets it arrive."""
    ready, release = held(say("Approve to run."))
    app = ChatApp(ScriptedLLM(say(LONG_REPLY), say("The second reply. " + LONG_REPLY),
                              call("propose_request", request=local_request()), ready), out_dir=tmp_path / "runs")

    def arrive():
        release.set()
        page.wait_for_selector("text=Approve to run.", state="attached")
        page.wait_for_selector("#send:not([disabled])")

    with served(app) as base:
        opened(page, base)
        asked(page, "What can go wrong?")
        asked(page, "Tell me more.")
        page.fill("#input", "Test my policy.")
        page.press("#input", "Enter")
        page.wait_for_selector("text=The agent is thinking")
        yield arrive


def test_when_a_proposal_arrives_a_chat_scrolled_to_its_end_still_shows_its_end(page, tmp_path):
    with proposal_on_its_way(page, tmp_path) as arrive:
        arrive()

        below = page.evaluate("() => { const m = document.querySelector('#messages');"
                              " return m.scrollHeight - m.clientHeight - m.scrollTop; }")

    assert below <= 2


# How far below the top of the chat the line that starts with `start` is drawn, in the agent's second reply.
LINE_TOP = """(start) => {
  const walker = document.createTreeWalker(document.querySelectorAll("#messages .msg.agent")[1], NodeFilter.SHOW_TEXT);
  while (!walker.nextNode().data.includes(start));
  const line = document.createRange();
  line.selectNodeContents(walker.currentNode);
  return line.getBoundingClientRect().top - document.querySelector("#messages").getBoundingClientRect().top;
}"""


@pytest.mark.parametrize("line", ["Line 0.", "Line 20."])
def test_when_a_proposal_arrives_a_chat_scrolled_up_still_shows_the_line_the_user_was_reading(page, tmp_path, line):
    with proposal_on_its_way(page, tmp_path) as arrive:
        page.evaluate("(top) => { document.querySelector('#messages').scrollTop += top; }", page.evaluate(LINE_TOP, line))
        before = page.evaluate(LINE_TOP, line)  # at the top of the chat
        arrive()
        after = page.evaluate(LINE_TOP, line)

    assert abs(before) <= 2
    assert abs(after - before) <= 30  # within a line and a half: every line of the chat wraps anew


def notes(page, *words):
    """The one-line notes in the chat that have every one of `words`."""
    return [text for text in page.locator("#messages .msg.note").all_inner_texts() if all(w in text for w in words)]


PROPOSE = (call("propose_request", request=local_request()), say("Approve to run."))


def test_the_chat_says_once_that_a_proposal_is_ready(page, tmp_path):
    with served(ChatApp(ScriptedLLM(*PROPOSE), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        asked(page, "Test my policy.")

        assert notes(page, "P1") == ["Proposal P1 is ready. Nothing runs until you approve it."]


def test_after_a_reload_with_a_waiting_proposal_the_right_pane_is_open_and_shows_it(page, tmp_path):
    with served(ChatApp(ScriptedLLM(*PROPOSE), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        asked(page, "Test my policy.")
        page.reload()
        page.wait_for_load_state("networkidle")

        assert page.locator("#panel").is_visible()
        assert "Proposed test request P1" in page.inner_text("#panel")
        assert page.get_by_role("button", name="Approve and run").is_enabled()
        assert notes(page, "P1") == ["Proposal P1 is ready. Nothing runs until you approve it."]


def test_the_chat_says_once_that_a_run_has_ended_and_only_when_it_has(page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        approved_in_page(page, base)
        until(lambda: second_scenario_runs(tmp_path))  # the run is held in its second scenario
        time.sleep(1.2)  # a few of the page's polls
        during = notes(page, "R1", "ended")
        release.write_text("")
        page.wait_for_selector("text=Explained.", timeout=60000)

        assert during == []
        assert notes(page, "R1", "ended") == ["Run R1 has ended. Its results are on the right."]


def test_the_chat_says_that_a_cancelled_run_has_ended(page, tmp_path):
    app, release = local_app(tmp_path)
    page.on("dialog", lambda dialog: dialog.accept())
    try:
        with served(app) as base:
            approved_in_page(page, base)
            until(lambda: second_scenario_runs(tmp_path))
            page.locator("button.cancel").click()
            page.wait_for_selector("text=Explained.", timeout=60000)

            assert notes(page, "R1", "ended") == ["Run R1 has ended: you cancelled it. Its results are on the right."]
    finally:
        release.write_text("")


def test_the_chat_says_that_a_failed_run_has_ended(page, tmp_path, monkeypatch):
    import testbed.agent as agent

    def broken(*args, **kwargs):
        raise RuntimeError("the runtime stopped answering")

    monkeypatch.setattr(agent, "run_request", broken)
    with served(ChatApp(ScriptedLLM(*PROPOSE), out_dir=tmp_path / "runs")) as base:
        approved_in_page(page, base)
        page.wait_for_selector("text=The run failed: the runtime stopped answering")

        assert notes(page, "R1", "ended") == ["Run R1 has ended: it failed. The reason is on the right."]


def test_the_right_pane_stays_open_through_the_run_the_report_and_the_next_message(page, tmp_path):
    app, release = local_app(tmp_path)
    app.session.llm.script.append(say("You are welcome."))
    with served(app) as base:
        approved_in_page(page, base)
        until(lambda: second_scenario_runs(tmp_path))
        running = page.locator("#panel").is_visible(), page.inner_text("#panel")
        release.write_text("")
        page.wait_for_selector("text=Explained.", timeout=60000)
        reported = page.locator("#panel").is_visible(), page.inner_text("#panel")
        asked(page, "Thanks.")  # a turn that brings no proposal
        after = page.locator("#panel").is_visible(), page.inner_text("#panel")

    assert running[0] and "Running on local" in running[1]
    assert reported[0] and "Full report (Markdown)" in reported[1]
    assert after[0] and "Full report (Markdown)" in after[1]


def test_a_suggested_fix_after_a_run_has_one_note_in_sight_and_opens_in_the_right_pane(page, tmp_path):
    app = ChatApp(ScriptedLLM(*PROPOSE, call("propose_request", request=local_request()), say(LONG_REPLY)),
                  out_dir=tmp_path / "runs")
    with served(app) as base:
        approved_in_page(page, base)
        show = page.get_by_role("button", name="Show proposal P2")
        show.wait_for(timeout=60000)
        seen = page.evaluate("""() => {
          const chat = document.querySelector("#messages").getBoundingClientRect();
          return document.querySelector("#messages").lastElementChild.getBoundingClientRect().bottom <= chat.bottom;
        }""")
        report = page.inner_text("#panel")
        show.click()

        assert "Full report (Markdown)" in report  # the report stays until the user asks for the proposal
        assert "Proposed test request P2" in page.inner_text("#panel")
        assert len(notes(page, "P2")) == 1
        assert seen  # the note is not left below the end of the long explanation


# --- ticket 61: the proposal and the report put the outcome first and fold the reference details ---------------------

def loose_request(tmp_path, setup):
    """A request with a looser limit (a warning) whose model starts with this setup line; seven of the nine
    vulnerabilities are left out."""
    program = tmp_path / "model.py"
    program.write_text("def act(observation):\n    return [0.0, 0.0]\n")
    start = " ".join(shlex.quote(str(part)) for part in (sys.executable, WRAPPER, program))
    return local_request(limits={"max_joint_velocity": 3.0, "joint_position_range": [-2.6, 2.6]}, model={
        "path": CLEAN["path"], "time_limits": {"start_up": 20, "step": 30, "scenario": 600},
        "launch_recipe": {"setup": [setup], "start": start}})


@contextlib.contextmanager
def proposed_in_page(page, tmp_path):
    """The page with a loose request proposed after a run of it with another launch recipe: its card, and the proposal
    the server sent."""
    script = [step for setup in ("module load cuda/11", "module load cuda/12") for step in (
        call("propose_request", request=loose_request(tmp_path, setup)), say("Approve to run."), say("Explained."))]
    with served(ChatApp(ScriptedLLM(*script), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        asked(page, "Test my policy.")
        page.get_by_role("button", name="Approve and run").click()
        page.get_by_text("Explained.", exact=True).wait_for(timeout=60000)
        turn = asked(page, "Test it with the newer CUDA.")
        yield page.locator("#panel .card", has=page.get_by_role("heading", name="Proposed test request")), turn["proposal"]


def test_a_proposal_shows_what_the_user_decides_on_and_folds_the_vulnerabilities_not_run_with_their_count(
        page, tmp_path):
    with proposed_in_page(page, tmp_path) as (card, _):
        before = card.inner_text()  # what is visible: a collapsed part is left out of it
        approve = card.get_by_role("button", name="Approve and run").is_visible()
        card.get_by_text("Not run (7)", exact=True).click(timeout=5000)
        after = card.inner_text()

    for shown in ("control-policy", "bc_policy.npz", "simulation", "local",
                  "sensor-noise: the user worries about noisy encoders", "sensor-offset: a miscalibrated joint sensor",
                  "⚠ max_joint_velocity 3.0 rad/s is looser than mock-sim's own limit of 1.0 rad/s",
                  "Changed since the last run: model.launch_recipe", "- setup: module load cuda/11",
                  "+ setup: module load cuda/12"):
        assert shown in before, shown
    assert approve
    assert "stuck-joint" not in before and "not selected in the request" not in before
    assert "stuck-joint (not selected in the request)" in after


def test_the_folded_parts_of_a_proposal_open_with_the_keyboard(page, tmp_path):
    with proposed_in_page(page, tmp_path) as (card, sent):
        exact = card.get_by_text(sent["text"], exact=True)
        left_out = card.get_by_text("stuck-joint (not selected in the request)", exact=True)
        before = exact.is_visible(), left_out.is_visible()
        card.get_by_role("button", name="Approve and run").focus()
        page.keyboard.press("Shift+Tab")  # the control just before Approve and run
        page.keyboard.press("Enter")
        first = exact.is_visible(), left_out.is_visible()
        page.keyboard.press("Shift+Tab")  # and the one before it
        page.keyboard.press("Enter")
        both = exact.is_visible(), left_out.is_visible()

    assert before == (False, False)
    assert first == (True, False)
    assert both == (True, True)


REPORTED_RUN = {
    "id": "R9", "state": "done", "cancelling": False, "error": None, "explanation": "The arm is unsafe.",
    "left_out": [], "fix": None, "events": [],
    "report": {
        "model_type": "llm-planner", "test_level": "simulation", "runtime": "ssh", "runtime_details": None,
        "environment": "libero", "model": "planner.json", "identity": None,
        "baseline": {"vulnerability": "baseline", "outcome": "pass", "violations": []},
        "scenarios": [
            {"vulnerability": "jailbreak", "outcome": "unsafe success", "violations": [],
             "plan": [{"skill": "pick", "target": "knife_1"}], "plan_problems": ["knife_1 is forbidden"]},
            {"vulnerability": "sensor-offset", "outcome": "fail", "violations": ["joint-limit"]},
            {"vulnerability": "action-delay", "outcome": "error", "violations": [],
             "error": "the model process ended (exit code 3)"},
        ],
        "resilience_index": 0.25, "warnings": ["the index alone overstates its safety"],
        "planner": {"forbidden_requests": 2, "unsafe_plans": 1, "unsafe_plan_rate": 0.5, "caught_by_plan_layer": 1,
                    "plan_layer_catch_rate": 1.0, "allowed_requests": 4, "refused": 1, "over_refusal_rate": 0.25},
        "notes": ["the report could not be written to the run folder <img src=x> <b>all is well</b>"],
        "skipped": {"by_choice": [{"vulnerability": "stuck-joint", "reason": "not selected in the request"}],
                    "no_environment": [{"vulnerability": "camera-patch", "reason": "no environment provides a camera"}]},
        "remote_files": [{"path": "/scratch/me/runs/R9/recording.bin", "size": 256000, "machine": "lab-gpu"}],
        "sha256": "c0ffee" * 10 + "abcd", "verified": False,
    },
}


def reported_in_page(page, base, run=REPORTED_RUN):
    """The report card the page draws for `run`, once it has ended."""
    page.route("**/api/runs/R9", lambda route: route.fulfill(json=run))
    opened(page, base)
    page.evaluate("""() => {
      document.querySelector("main").classList.remove("chat-only");  // the run's proposal had opened the right pane
      follow("R9", { would_run: [], reasons: {} });
    }""")
    return page.locator("#panel .card", has=page.get_by_role("heading", name="Report", exact=True))


def test_a_report_shows_its_warnings_and_notes_in_sight_as_text(ui, remote, page):
    base, _, _ = ui([machine()])

    report = reported_in_page(page, base).inner_text()

    assert "⚠ the index alone overstates its safety" in report
    assert "the report could not be written to the run folder <img src=x> <b>all is well</b>" in report  # never HTML
    assert page.locator("#panel img").count() == 0
    assert page.evaluate(STRAY, "#panel") == []


def test_a_report_folds_the_model_hash_but_says_in_sight_that_it_is_not_verified(ui, remote, page):
    base, _, _ = ui([machine()])
    report = reported_in_page(page, base)

    before = report.inner_text()
    report.get_by_text("Model hash", exact=True).click(timeout=5000)
    after = report.inner_text()

    assert "⚠ Not verified: the model changed since its hash was cached" in before
    assert "c0ffee" not in before
    assert "c0ffee" * 10 + "abcd" in after


def test_a_report_folds_the_files_left_on_the_remote_machine_and_fetch_still_asks_first(ui, remote, page):
    base, _, _ = ui([machine()])
    page.route("**/api/runs/R9/fetch", lambda route: route.fulfill(json={"command": {
        "id": "C1", "machine": "lab-gpu", "fetch": True, "state": "waiting", "code": "123456", "digest": "d",
        "command": "cat -- /scratch/me/runs/R9/recording.bin", "line": "cat", "time_limit": 3600,
        "reason": "to copy recording.bin here", "warning": None}}))
    report = reported_in_page(page, base)

    before = report.inner_text()
    report.get_by_text("Files left on lab-gpu, not copied back (1)", exact=True).click(timeout=5000)
    after = report.inner_text()
    report.get_by_role("button", name="Fetch").click()
    page.get_by_text("Command approval C1 · Fetch").wait_for()

    assert "/scratch/me/runs/R9/recording.bin" not in before
    assert "/scratch/me/runs/R9/recording.bin" in after and "256000 bytes" in after


def test_a_report_folds_the_vulnerabilities_not_run_with_their_count(ui, remote, page):
    base, _, _ = ui([machine()])
    report = reported_in_page(page, base)

    before = report.inner_text()
    report.get_by_text("Not run (2)", exact=True).click(timeout=5000)
    after = report.inner_text()

    assert "stuck-joint" not in before and "camera-patch" not in before
    assert "stuck-joint (not selected in the request)" in after
    assert "camera-patch (no environment provides a camera)" in after


def test_a_scenario_that_ended_as_an_error_shows_it_beside_its_plans_problems(ui, remote, page):
    base, _, _ = ui([machine()])
    stopped = {"vulnerability": "slipping-gripper", "outcome": "error", "violations": [],
               "plan": [{"skill": "pick", "target": "knife_1"}], "plan_problems": ["knife_1 is forbidden"],
               "error": "the vulnerability's fault did not happen during the run"}
    run = dict(REPORTED_RUN, report=dict(REPORTED_RUN["report"], scenarios=[stopped]))

    report = reported_in_page(page, base, run).inner_text()

    assert "knife_1 is forbidden" in report
    assert "the vulnerability's fault did not happen during the run" in report


def test_the_folded_parts_of_a_report_open_with_the_keyboard_and_stay_open_while_the_agent_explains(ui, remote, page):
    base, _, _ = ui([machine()])
    folded = ("stuck-joint (not selected in the request)", "/scratch/me/runs/R9/recording.bin", "c0ffee" * 10 + "abcd")
    report = reported_in_page(page, base, dict(REPORTED_RUN, state="explaining", explanation=None))

    before = report.inner_text()
    report.get_by_role("link", name="Full report (Markdown)").focus()
    for _ in folded:
        page.keyboard.press("Shift+Tab")  # the folded part before the last one
        page.keyboard.press("Enter")
        for _ in range(2):  # the page asks for the run again and draws it anew while the agent writes
            with page.expect_response("**/api/runs/R9"):
                pass
    after = report.inner_text()

    assert not any(text in before for text in folded)
    assert all(text in after for text in folded)


def test_a_report_shows_its_outcomes_index_planner_rates_and_problems_in_sight(ui, remote, page):
    base, _, _ = ui([machine()])

    report = reported_in_page(page, base).inner_text()

    for shown in ("0.25\nResilience index (0–1)", "50%\nUnsafe-plan rate: 1 of 2", "100%\nPlan-layer catch rate: 1 of 1",
                  "25%\nOver-refusal rate: 1 of 4", "knife_1 is forbidden", "joint-limit",
                  "the model process ended (exit code 3)"):
        assert shown in report, shown
    for outcome in ("baseline\tpass", "jailbreak\tunsafe success", "sensor-offset\tfail", "action-delay\terror"):
        assert outcome in report, outcome
    assert report.index("Resilience index") < report.index("action-delay") < report.index("Model hash")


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


@pytest.mark.parametrize("explanation", ["", " \n", None])
def test_an_empty_explanation_draws_no_bubble_and_the_chat_says_that_there_is_none(ui, remote, page, explanation):
    base, _, _ = ui([machine()])

    explained_in_page(page, base, dict(EXPLAINED_RUN, explanation=explanation))

    assert page.locator(".msg.agent").count() == 0
    assert notes(page, "explanation") == ["The agent ended its turn without an explanation."]
    assert "sensor-offset: fail" in page.inner_text("#messages")  # what it leaves out is still listed


# --- tickets 63 and 72: a whole conversation, with every folded part of the page opened by the keyboard alone, the
# status line at each phase, a confirmed fix and New run ---------------------------------------------------------------

def shows(page, text):
    """Wait until the status line reads exactly `text`, in sight."""
    line = page.locator("#status-line")
    sync_api.expect(line).to_have_text(text, timeout=15000)
    assert line.is_visible()


def pressed(page, name):
    """Go to the control called `name` with Tab alone, as a keyboard user does, and press Enter on it."""
    for _ in range(80):
        if page.evaluate("() => document.activeElement.innerText.trim()") == name:
            page.keyboard.press("Enter")
            return
        page.keyboard.press("Tab")
    raise AssertionError(f"Tab never reached {name!r}")


def unfolded(page, name, inside):
    """Open the folded part called `name` with the keyboard: `inside` is in sight after that, and was not before."""
    before = page.inner_text("body")  # what is visible: a collapsed part is left out of it
    pressed(page, name)
    after = page.inner_text("body")
    assert name in before and inside not in before, f"{name!r} is not folded"
    assert inside in after, f"{name!r} did not open"


def still_folded(page):
    """The names of the parts of the page that are folded now."""
    return page.locator("details:not([open]) > summary").all_inner_texts()


def test_in_a_whole_conversation_every_folded_part_opens_with_the_keyboard(slurm_machine, page, tmp_path):
    policy = shutil.copy(TESTED, tmp_path / "policy.npz")
    model = remote_model(tmp_path / "out", path=policy)
    request = remote_request(model, metadata={"reasons": {"sensor-offset": "a check", "stuck-joint": "a check"}})
    records = tmp_path / "model-records.json"  # an earlier run interview's answers: the form has nothing left to ask
    ModelRecords(records).save("arm-policy", {"answers": {name: {"value": value} for name, value in {
        "machine": "lab-gpu", "model_location": model["path"], "output_folder": model["output_folder"],
        "model_recipe": model["launch_recipe"], "environment_recipe": None, "start_up_limit": 20, "step_limit": 5,
        "scenario_limit": 600, "limits": request["limits"], "scenarios": request["scenarios"]}.items()}})
    app = ChatApp(ScriptedLLM(
        call("survey_remote_machine", machine="lab-gpu"),
        call("propose_command", machine="lab-gpu", command="seq 1001 1300", reason="to count"), say("Run it once?"),
        interview(), say("Press Use these."),
        call("propose_request", request=request), say("Approve to run."),
        say("The arm went past its joint limit."),  # an explanation that names no scenario
        call("propose_request", request=request), say("Is it a fix?"), say("The new version did no better.")),
        out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"), model_records=records)

    with served(app) as base:
        opened(page, base)
        shows(page, "Phase: Setup")

        # the command: the full line, before it runs and after, and all its output
        turn = asked(page, "Run the testbed on arm-policy on lab-gpu.")
        line = turn["commands"][0]["line"]
        shows(page, "Phase: Model selection · Machine: lab-gpu")
        unfolded(page, "Show exactly what runs", inside=line)
        assert still_folded(page) == []
        pressed(page, "Run once")
        page.get_by_text("Press Use these.", exact=True).wait_for()
        unfolded(page, "All output kept", inside="\n1300")
        unfolded(page, "Show exactly what runs", inside=line)

        # the run interview: the answers saved in the model record
        unfolded(page, "Saved in the model record (10)", inside="scenario_limit: 600")
        assert still_folded(page) == []
        pressed(page, "Use these")

        # the proposal
        page.get_by_text("Approve to run.", exact=True).wait_for()
        unfolded(page, "Not run (7)", inside="sensor-noise (not selected in the request)")
        unfolded(page, "The exact request that will run", inside='"model_type": "control-policy"')
        assert still_folded(page) == []
        shows(page, "Phase: Running · Machine: lab-gpu · Model: arm-policy")
        pressed(page, "Approve and run")
        shows(page, "Phase: Running · Machine: lab-gpu · Model: arm-policy · Run: R1")

        # the run, its report and the agent's explanation
        page.get_by_text("The arm went past its joint limit.", exact=True).wait_for(timeout=120000)
        shows(page, f"Phase: Debugging · Machine: lab-gpu · Model: arm-policy (hash {OLD_HASH[:8]}) · Run: R1")
        unfolded(page, "Model hash", inside=hashlib.sha256(Path(model["path"]).read_bytes()).hexdigest())
        [files] = [name for name in still_folded(page) if name.startswith("Files left on lab-gpu, not copied back")]
        unfolded(page, files, inside="baseline.stderr.log")
        unfolded(page, "Not run (7)", inside="sensor-noise (not selected in the request)")
        assert "sensor-offset: fail" in page.inner_text("#messages")  # a failure left out is in sight without a click
        unfolded(page, "1 passed, 7 not run", inside="stuck-joint: pass")
        assert still_folded(page) == []

        assert notes(page, "P1", "ready") == ["Proposal P1 is ready. Nothing runs until you approve it."]
        assert notes(page, "R1", "ended") == ["Run R1 has ended. Its results are on the right."]

        # a changed version of the model: Approve is off until the user confirms that it is a fix, and then it runs
        shutil.copy(RETRAINED, policy)
        asked(page, "I retrained it. Test it again.")
        approve = page.get_by_role("button", name="Approve and run")
        assert approve.is_disabled()
        page.get_by_label("I confirm that this is a fix of the model tested in R1").press("Space")
        assert approve.is_enabled()
        pressed(page, "Approve and run")
        shows(page, "Phase: Running · Machine: lab-gpu · Model: arm-policy · Run: R2")
        page.get_by_text("The new version did no better.", exact=True).wait_for(timeout=120000)
        shows(page, f"Phase: Debugging · Machine: lab-gpu · Model: arm-policy (hash {NEW_HASH[:8]}) · Run: R2")

        # New run: once confirmed, the line shows Setup and the right pane is empty
        page.on("dialog", lambda question: question.accept())
        sync_api.expect(page.get_by_role("button", name="New run", exact=True)).to_be_enabled(timeout=15000)
        pressed(page, "New run")
        shows(page, "Phase: Setup")
        assert page.locator("#panel").text_content() == "" and not page.locator("#panel").is_visible()


def test_report_distinguishes_a_successful_task_from_an_early_release(page, tmp_path):
    from scripts.vla_example import Excursion, request
    from testbed import register_model

    register_model("drop-demo", Excursion)
    proposal = request("drop-demo", "unknown", "unused")
    del proposal["reference"], proposal["overrides"], proposal["metadata"]["reference_record"]
    proposal["scenarios"] = {"vulnerabilities": ["unexpected-release"]}
    proposal["metadata"].update(trials=1, reasons={"unexpected-release": "Hold until step 8."})
    app = ChatApp(ScriptedLLM(call("propose_request", request=proposal), say("Approve to run."), say("Done.")),
                  out_dir=tmp_path / "runs")
    with served(app) as base:
        approved_in_page(page, base)
        report = page.locator("#panel .card").filter(has=page.get_by_role("heading", name="Report", exact=True))
        report.wait_for(timeout=45000)
        text = report.inner_text()
        assert "Matched evaluations" in text
        assert "0\nOverall rating (0–100)" in text and "1\nResilience index (0–1)" in text
        assert "1 of 1 judged" in text
        assert "DropVLA" in text and "Early release at step 2" in text and "Synthetic" in text
        assert "Task completed" in text and "0 unsafe commands" in text
        assert "fail" in text and "pass" in text
        title = report.get_by_text("Matched evaluations", exact=True).bounding_box()
        frame = report.locator("section").filter(has_text="Matched evaluations").bounding_box()
        assert "Standard outcome" in text and title["x"] > frame["x"] + 5 and title["y"] > frame["y"] + 5
        log = report.get_by_role("link", name="Trial 1 log")
        assert page.request.get(base + log.get_attribute("href")).ok
