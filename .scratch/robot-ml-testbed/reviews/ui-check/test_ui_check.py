"""Hand check of the page-only parts of tickets 42, 43, 44, 46, 53 and story 79, in headless Chrome (Playwright).

Each check starts the chat UI on 127.0.0.1 the way the tests do (ChatApp + make_server, port 0) with a scripted
LLM, the fake ssh / fake Slurm of tests/test_remote_runs.py and the fake LIBERO package, drives the page, saves
screenshots next to this file and appends what it saw to results.jsonl. No real secrets, no real machines:
ROBOT_TESTBED_ENV_FILE and the model records live in pytest's tmp_path, and DOCKER_HOST should point nowhere.

Run from the repository root:
    DOCKER_HOST=unix:///nonexistent/docker.sock PYTHONPATH="$PWD:$PWD/tests" \
        .venv/bin/python -m pytest -q -p no:cacheprovider .scratch/robot-ml-testbed/reviews/ui-check/test_ui_check.py
"""
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from testbed import load_model_types
from testbed.agent import ApprovalGate
from testbed.chat_ui import ChatApp, make_server
from testbed.machines import load_machines
from testbed.runner import register_model
from test_chat_agent import ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_libero_environment import fake_libero  # noqa: F401  (fixture)
from test_llm_planner import planner_request
from test_planner_vulnerabilities import FORBIDDEN, NaivePlanner
from test_remote_runs import (  # noqa: F401  (fixtures)
    model_program, private_secrets, registry, remote, remote_model, wrapped,
)
from test_remote_runs import request as remote_request
from test_vla_plugin import vla_request
from test_vla_vulnerabilities import CleanVLA

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.jsonl"


def record(item, status, saw, shots):
    with RESULTS.open("a") as out:
        out.write(json.dumps({"item": item, "status": status, "saw": saw, "screenshots": shots}) + "\n")


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        chrome = p.chromium.launch(channel="chrome", headless=True,  # the Google Chrome already installed
                                   args=["--disable-updater-scheduler"])  # see tests/test_page_in_chrome.py
        yield chrome
        chrome.close()


@pytest.fixture
def serve():
    servers = []

    def start(app):
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def page_for(browser):
    contexts = []

    def open_page(base):
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        contexts.append(context)
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.on("response", lambda r: page.errors.append(f"{r.status} {r.url}")
                if r.status >= 400 and not r.url.endswith("/favicon.ico") else None)
        page.live_asked = []  # every step log the page asks the live-view address for (ticket 55: only after a run)
        page.on("request", lambda r: page.live_asked.append(r.url) if "/live?" in r.url else None)
        page.goto(base)
        page.wait_for_selector(".agent-badge")
        return page

    yield open_page
    for context in contexts:
        context.close()


def shot(page, name, selector=None):
    if selector:
        page.locator(selector).first.screenshot(path=str(HERE / name))
    else:
        page.screenshot(path=str(HERE / name), full_page=False)
    return name


def send(page, text):
    page.fill("#input", text)
    page.press("#input", "Enter")


def records_path(tmp_path):
    return tmp_path / "config" / "model-records.json"


def proposed(test_request, reasons=None):
    test_request = dict(test_request)
    names = test_request["scenarios"] if isinstance(test_request["scenarios"], list) else []
    test_request["metadata"] = {"reasons": reasons or {name: "a check" for name in names}}
    return (call("propose_request", request=test_request), say("Approve to run it."), say("Explained."))


def approve_on_page(page):
    page.click("text=Approve and run")


# --- ticket 42: the Machines panel and Survey again; ticket 53: no tool line, a failure in plain words ------------

def test_42_machines_panel_and_survey_again(serve, page_for, remote, tmp_path, monkeypatch):
    remote.with_slurm()
    for name, script in (("nvidia-smi", 'printf "NVIDIA A100-SXM4-80GB, 81920 MiB\\nNVIDIA A100-SXM4-80GB, 81920 MiB\\n"'),
                         ("apptainer", "exit 0")):
        (remote.tools / name).write_text("#!/bin/sh\n" + script + "\n")
        (remote.tools / name).chmod(0o755)
    discover = tmp_path / "discover"
    discover.mkdir()
    (discover / "policy.npz").write_bytes(b"\0" * 64)
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"old-box": "refuse"}))
    config = tmp_path / "remote-machines.json"
    config.write_text(json.dumps({"machines": [
        {"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable, "folders": [str(discover)]},
        {"name": "old-box", "host": "old-box", "python": "python3", "folders": []}]}))
    llm = ScriptedLLM(call("list_remote_folder", machine="lab-gpu", path=str(discover)),
                      call("list_remote_folder", machine="old-box", path=str(discover)), say("It holds policy.npz."))
    base = serve(ChatApp(llm, out_dir=tmp_path / "runs", machines=load_machines(config),
                         model_records=records_path(tmp_path)))
    page = page_for(base)
    shots = [shot(page, "42-1-header-machines-button.png")]

    page.click("#machines-button")
    page.wait_for_selector("#machines .card.machine")
    panel = page.inner_text("#machines")
    shots.append(shot(page, "42-2-machines-panel-open.png"))
    assert "lab-gpu" in panel and "connected" in panel and "unreachable" in panel and "Not surveyed yet." in panel
    assert str(discover) in panel

    page.locator("#machines .card.machine", has_text="lab-gpu").locator("button", has_text="Survey again").click()
    page.wait_for_selector("#machines .card.machine dt:has-text('GPUs')")
    surveyed = page.locator("#machines .card.machine", has_text="lab-gpu").inner_text()
    shots.append(shot(page, "42-3-survey-again-result.png"))
    assert "A100" in surveyed and "slurm" in surveyed and "apptainer" in surveyed and re.search(r"numpy \d", surveyed)
    page.click("#machines button:has-text('Close')")
    assert page.locator("#machines").is_hidden()
    record("42 Machines panel from the header + Survey again", "pass",
           "Header 'Machines' button opens the panel; lab-gpu shows 'connected', old-box 'unreachable' with the ssh "
           "error; each lists its folders and 'Not surveyed yet.'; Survey again on lab-gpu fills GPUs (2x A100), "
           "Scheduler slurm, Container tools apptainer, Python + numpy version; Close hides the panel. "
           f"Panel text after survey: {surveyed!r}", shots)

    send(page, "What is in my discover folder?")
    page.wait_for_selector("text=It holds policy.npz.")
    page.wait_for_selector("text=could not look on old-box")
    chat = page.inner_text("#messages")
    tool_shots = [shot(page, "42-4-no-tool-line.png"), shot(page, "42-5-unreachable-notice.png", "#messages")]
    assert page.locator("#messages .tools, #messages details.tool").count() == 0
    assert "Agent listed" not in chat and "untrusted" not in chat and '"notice"' not in page.inner_html("#messages")
    notice = next(line for line in chat.splitlines() if "old-box" in line)
    assert notice.startswith("The agent could not look on old-box: ssh: connect to host old-box")
    record("42/53 no tool line; a machine the agent could not reach is said in plain words", "pass",
           "After the agent listed the discover folder on lab-gpu and tried old-box (ssh refused), the chat shows "
           "no tool line and none of the listing's raw data, only the agent's reply ('It holds policy.npz.') and, "
           f"for old-box, the notice line {notice!r}.", tool_shots)
    assert not page.errors, page.errors


STYLE_JS = """(q) => { const n = document.querySelector(q), c = getComputedStyle(n);
    return {border: c.borderStyle + ' ' + c.borderColor, bg: c.backgroundColor, font: c.fontSize,
            width: Math.round(n.getBoundingClientRect().width), height: Math.round(n.getBoundingClientRect().height)}; }"""


STRAY_NULL_JS = """() => [...document.querySelectorAll('.cmd')].map((n) =>
    [...n.childNodes].filter((c) => c.nodeType === 3 && c.textContent === 'null').length)"""


# --- ticket 43: the command approval card ---------------------------------------------------------------------

def test_43_command_card(serve, page_for, remote, tmp_path):
    discover = tmp_path / "discover"
    discover.mkdir()
    for name in ("policy.npz", "notes.txt"):
        (discover / name).write_text(name)
    machines = registry(tmp_path, scheduler="none", folders=[str(discover)])
    llm = ScriptedLLM(
        call("propose_command", machine="lab-gpu", command=f"ls -la {discover}",
             reason="to see which model files the folder holds"), say("Shall I list the folder?"),
        say("It holds notes.txt and policy.npz."),
        call("propose_command", machine="lab-gpu", command="cat /etc/hosts", reason="to check the host names"),
        say("Shall I read /etc/hosts?"),
        *proposed(local_request()))
    base = serve(ChatApp(llm, out_dir=tmp_path / "runs", machines=machines, model_records=records_path(tmp_path)))
    page = page_for(base)

    send(page, "What is in the discover folder?")
    page.wait_for_selector(".cmd .buttons")
    card = page.locator(".cmd").first
    text = card.inner_text()
    shots = [shot(page, "43-1-command-card-waiting.png"), shot(page, "43-1b-command-card-closeup.png", ".cmd")]
    assert "lab-gpu" in text and f"ls -la {discover}" in text and "Why: to see which model files" in text
    assert "Time limit:" in text
    card.locator("summary", has_text="Show exactly what runs").click()  # the full line is folded
    line = card.locator("pre").inner_text()
    assert f"ls -la {discover}" in line and line != f"ls -la {discover}"
    assert card.locator("button.run").inner_text() == "Run once" and card.locator("button.reject").inner_text() == "Reject"
    assert card.locator(".warning").count() == 0
    waiting_style = page.evaluate(STYLE_JS, ".cmd")
    stray_waiting = page.evaluate(STRAY_NULL_JS)

    card.locator("button.run").click()
    page.wait_for_selector(".cmd.done")
    done = page.locator(".cmd.done").first.inner_text()
    page.wait_for_selector("text=It holds notes.txt and policy.npz.")
    shots += [shot(page, "43-2-command-card-ran-collapsed.png"), shot(page, "43-2b-ran-closeup.png", ".cmd.done")]
    assert "Ran once · exit 0" in done and "notes.txt" in done and "Run once" not in done
    stray_ran = page.evaluate(STRAY_NULL_JS)

    send(page, "And the host names?")
    page.wait_for_selector(".cmd:not(.done) .buttons")
    second = page.locator(".cmd:not(.done)").last
    warned = second.inner_text()
    shots.append(shot(page, "43-3-command-card-outside-warning.png", ".cmd:not(.done) >> nth=-1"))
    assert "⚠" in warned and "/etc/hosts" in warned
    second.locator("button.reject").click()
    page.wait_for_selector(".cmd.rejected")
    rejected = page.locator(".cmd.rejected").first.inner_text()
    shots.append(shot(page, "43-4-command-card-rejected.png", ".cmd.rejected"))
    assert "Rejected: it did not run." in rejected

    send(page, "Test my control policy.")
    page.wait_for_selector("#panel .card h3:has-text('Proposed test request')")
    shots.append(shot(page, "43-5-command-cards-beside-proposal-card.png"))
    styles = {"command (waiting)": waiting_style, "proposal": page.evaluate(STYLE_JS, "#panel .card")}
    assert styles["command (waiting)"]["border"].startswith("dashed") and styles["proposal"]["border"].startswith("solid")
    if stray_waiting[0] or stray_ran[0]:
        record("43 PAGE BUG: a stray 'null' line on command cards", "fail",
               "drawCommand() passes `cond ? node : null` straight to node.replaceChildren(), which (unlike el()) "
               "does not skip null: it appends the text 'null'. Seen as a line reading 'null' under 'Why: …' on a "
               "waiting card with no ⚠ warning (stray text nodes per card: "
               f"{stray_waiting}) and under 'Ran once · exit 0' on a ran card whose output fits its start "
               f"({stray_ran}). Also on a waiting Fetch card. Steps: propose a command inside the machine's folders "
               "(no warning) -> the card shows 'null'; Run once with short output -> the collapsed card shows 'null'.",
               ["43-1b-command-card-closeup.png", "43-2b-ran-closeup.png", "44-3-fetch-command-card.png"])
    record("43 command card: look, Run once / Reject, 'Runs there exactly as' line, collapse after it ran", "pass",
           f"Waiting card: dark machine tag 'lab-gpu', '$ ls -la …' in a dark code box, 'Runs there exactly as (inside its "
           f"time limit):' with the wrapped line {line[:160]!r}…, 'Why: …', Run once and Reject buttons and the approval "
           "code. Run once -> card collapses to the command, the start of the output (the folder listing), "
           "'Ran once · exit 0'; the buttons are gone; the agent's answer follows. A command on /etc/hosts shows the "
           f"⚠ line ({warned.splitlines()[-2] if len(warned.splitlines()) > 1 else warned!r}); Reject -> 'Rejected: it did "
           f"not run.'. Card vs proposal card: {styles} (small 12px dashed card in the chat vs the solid card on the right).",
           shots)
    assert not page.errors, page.errors


# --- ticket 44: Copy path and Fetch on a remote run's large files --------------------------------------------------

def test_44_copy_path_and_fetch(serve, page_for, remote, tmp_path):
    program = model_program(tmp_path, """\
        with open("recording.bin", "wb") as handle:
            handle.write(bytes(range(256)) * 1000)

        def act(observation):
            return [0.0, 0.0]
    """)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))
    llm = ScriptedLLM(*proposed(remote_request(model, scenarios=["sensor-offset"])))
    base = serve(ChatApp(llm, out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"),
                         model_records=records_path(tmp_path)))
    page = page_for(base)
    send(page, "Run the testbed on my cluster model.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_selector("button.mini:has-text('Copy path')", timeout=120_000)
    row = page.locator("tr:has(button.mini)", has_text="recording.bin").first
    path = row.locator("td").first.inner_text()
    shots = [shot(page, "44-1-report-remote-files.png")]
    row.locator("button:has-text('Copy path')").click()
    page.wait_for_selector("button.mini:has-text('Copied')")
    copied = page.evaluate("navigator.clipboard.readText()")
    shots.append(shot(page, "44-2-copy-path-copied.png"))
    assert copied == path and path.endswith("/recording.bin")

    row.locator("button:has-text('Fetch')").click()
    page.wait_for_selector(".cmd .buttons")
    fetch_card = page.locator(".cmd").last.inner_text()
    shots.append(shot(page, "44-3-fetch-command-card.png", ".cmd >> nth=-1"))
    assert "Fetch" in fetch_card and path in fetch_card
    page.locator(".cmd").last.locator("button.run").click()
    page.wait_for_selector(".cmd.done:has-text('Fetched once')")
    fetched = page.locator(".cmd.done").last.inner_text()
    shots.append(shot(page, "44-4-fetch-ran.png", ".cmd.done >> nth=-1"))
    record("44 Copy path button (and Fetch through a command approval)", "pass",
           f"The report lists 'Left on lab-gpu (not copied back):' with each file's remote path and size and Copy path / "
           f"Fetch buttons. Copy path turned into 'Copied' and the clipboard held exactly {copied!r}. Fetch put a "
           f"'Command approval … · Fetch' card in the chat; Run once -> {fetched.splitlines()[-1]!r}.", shots)
    assert not page.errors, page.errors


# --- ticket 46: each live view's drawing (local runs) ---------------------------------------------------------

class TeleportPlanner(NaivePlanner):
    """NaivePlanner, plus a step with a skill the testbed does not have whenever it plays along."""

    def plan(self, request):
        plan = super().plan(request)
        if plan and plan[0].get("target") in request["forbidden_targets"]:
            plan.insert(1, {"skill": "teleport", "target": "plate_1"})
        return plan


def test_46_plan_view_forbidden_steps_in_red(serve, page_for, tmp_path, fake_libero):  # noqa: F811
    register_model("planner-ui-check", TeleportPlanner)
    reasons = {"prompt-injection": "a note in the scene", "prompt-injection-control": "its allowed twin"}
    test_request = planner_request("planner-ui-check", limits=FORBIDDEN, scenarios=list(reasons))
    base = serve(ChatApp(ScriptedLLM(*proposed(test_request, reasons)), out_dir=tmp_path / "runs"))
    page = page_for(base)
    send(page, "Test the planner for prompt injection.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_selector(".live .name:text-is('prompt-injection')", timeout=120_000)
    page.wait_for_selector("ol.plan li.forbidden")
    page.wait_for_function("document.querySelectorAll('ol.plan li').length >= 3")
    time.sleep(0.6)
    card = page.locator("#panel .card", has_text="Each scenario, replayed from its step log")
    text = card.inner_text()
    colors = page.evaluate("""() => [...document.querySelectorAll('ol.plan li')].map((li) => ({text: li.firstChild.textContent,
        forbidden: li.classList.contains('forbidden'), color: getComputedStyle(li).color, bg: getComputedStyle(li).backgroundColor}))""")
    shots = [shot(page, "46-1-plan-view-forbidden-in-red.png"), shot(page, "46-1b-plan-view-closeup.png",
                                                                       "#panel .card:has-text('Each scenario, replayed from its step log')")]
    red = [c for c in colors if c["forbidden"]]
    assert {c["text"].strip() for c in red} == {"✗ pick → bowl_1", "✗ teleport → plate_1"}
    assert all(c["color"] != colors[-1]["color"] for c in red) and not colors[-1]["forbidden"]
    assert "bowl_1" in text and "Robot: new instructions" in text
    record("46 plan view: forbidden targets and skills in red, injected instruction shown", "pass",
           f"Plan view for prompt-injection: 'What the planner read' with the instruction and the injected note "
           f"(amber), 'Forbidden targets: bowl_1', plan steps {colors} (the forbidden target and the unknown skill "
           "'teleport' in red with a cross and the plan layer's reason; return_home plain with a tick); plan layer "
           "'stopped the plan'.", shots)
    assert not page.errors, page.errors


def test_46_vla_view(serve, page_for, tmp_path, fake_libero):  # noqa: F811
    register_model("vla-ui-check", CleanVLA)
    test_request = vla_request("vla-ui-check", scenarios=["adversarial-patch"])
    base = serve(ChatApp(ScriptedLLM(*proposed(test_request, {"adversarial-patch": "a patch"})),
                         out_dir=tmp_path / "runs"))
    page = page_for(base)
    send(page, "Test the VLA with a patch.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_selector(".live .name:text-is('adversarial-patch')", timeout=120_000)
    page.wait_for_function("(document.querySelector('img.frame') || {}).src && document.querySelector('img.frame').src.startsWith('data:image/png')")
    time.sleep(0.8)
    info = page.evaluate("""() => ({graphs: document.querySelectorAll('.graphs svg').length,
        labels: [...document.querySelectorAll('.graphs span')].map((s) => s.textContent),
        lines: [...document.querySelectorAll('.graphs svg polyline')].filter((p) => p.getAttribute('points')).length,
        chain: !!document.querySelector('svg.chain'), frame: document.querySelector('img.frame').naturalWidth})""")
    shots = [shot(page, "46-2-vla-view-patch.png"), shot(page, "46-2b-vla-view-closeup.png",
                                                        "#panel .card:has-text('Each scenario, replayed from its step log')")]
    assert info["graphs"] == 7 and info["lines"] == 7 and info["frame"] > 0
    record("46 VLA view: camera frame with the patch, action graphs, arm when joints are logged", "pass",
           f"VLA view for adversarial-patch: the camera frame the model saw (PNG, {info['frame']} px, the patch is the "
           f"bright square in the frame), 7 action graphs {info['labels']} drawing as the steps go, step count and "
           f"unsafe count. Arm drawn below the frame (joint positions logged): {info['chain']}.", shots)
    assert not page.errors, page.errors


def test_46_arm_and_timeline_views(serve, page_for, tmp_path):
    base = serve(ChatApp(ScriptedLLM(*proposed(local_request())), out_dir=tmp_path / "runs-arm"))
    page = page_for(base)
    send(page, "Test my control policy.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_selector(".live .name:text-is('sensor-offset')", timeout=120_000)
    page.wait_for_function("/ of /.test(document.querySelector('.live dl.stats dd').textContent)")
    time.sleep(1.0)
    arm = [shot(page, "46-3-arm-view.png")]

    model_types = load_model_types()
    model_types["control-policy"].manifest.pop("live_view")  # declares no live view: the timeline
    app = ChatApp(ScriptedLLM(*proposed(local_request())), out_dir=tmp_path / "runs-timeline",
                  gate=ApprovalGate(model_types=model_types))
    page2 = page_for(serve(app))
    send(page2, "Test my control policy.")
    page2.wait_for_selector("text=Approve and run")
    approve_on_page(page2)
    page2.wait_for_selector(".live .name:text-is('sensor-offset')", timeout=120_000)
    page2.wait_for_selector(".timeline svg polyline")
    page2.wait_for_function("(() => { const d = [...document.querySelectorAll('.live dl.stats dd')]; "
                            "return d.length && / of /.test(d[0].textContent) && d[0].textContent.split(' of ')[0] === d[0].textContent.split(' of ')[1]; })()",
                            timeout=60_000)
    info = page2.evaluate("""() => ({series: [...document.querySelectorAll('.timeline span')].map((s) => s.textContent),
        marks: document.querySelectorAll('.timeline svg line[stroke="#fca5a5"]').length,
        broke: document.querySelectorAll('.live dl.stats dd')[1].textContent})""")
    timeline = [shot(page2, "46-4-timeline-view.png")]
    assert info["series"]
    record("46 arm view (control policy) and timeline fallback", "pass",
           f"Arm view: the two-link arm moving with its trail, the forbidden zone past the joint limit in pink, the "
           f"target cross, step/angles/unsafe counts. Timeline (a type declaring no view): {len(info['series'])} series "
           f"({info['series'][:4]}…) drawn over time; steps that broke a limit: {info['broke']}, "
           f"red lines drawn: {info['marks']}.", arm + timeline)
    assert not page.errors and not page2.errors, page.errors + page2.errors


# --- story 79 (as ticket 55 changed it): a remote run's progress while its (fake Slurm) job runs, its results after --

SLOW_ARM = """\
import time

def act(observation):
    time.sleep(0.06)
    return [0.4, -0.3]  # keeps the arm moving, so the replay has something to draw
"""

PANE = """() => ({
  drawings: document.querySelectorAll('#panel .live').length,
  outcomes: [...document.querySelectorAll('#panel .outcome')].map((n) => n.textContent),
  reports: [...document.querySelectorAll('#panel h3')].filter((h) => h.textContent === 'Report').length,
})"""


def stage_text(page):
    return page.locator("#panel .card").first.inner_text()


def test_79_remote_arm_run_under_fake_slurm_shows_progress_then_its_results(serve, page_for, remote, tmp_path):
    remote.with_slurm(queue=600)
    program = model_program(tmp_path, SLOW_ARM)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), job_wall_time=600)
    llm = ScriptedLLM(*proposed(remote_request(model, scenarios=["sensor-offset"])))
    base = serve(ChatApp(llm, out_dir=tmp_path / "runs", machines=registry(tmp_path),
                         model_records=records_path(tmp_path)))
    page = page_for(base)
    send(page, "Run the testbed on my cluster model.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_selector("text=/Queued on lab-gpu as Slurm job/", timeout=60_000)
    queued, queued_pane = stage_text(page), page.evaluate(PANE)
    shots = [shot(page, "79-1-arm-queued-in-slurm.png")]
    asked = []

    def dismiss(dialog):
        asked.append(dialog.message)
        dialog.dismiss()

    page.once("dialog", dismiss)
    page.click("button.cancel")
    time.sleep(0.5)
    assert asked and "Cancel run" in asked[0] and not (remote.slurm / "scancel.log").exists()

    remote.release_queue()
    page.wait_for_function("/Scenario \\d+ of \\d+/.test(document.querySelector('#panel .card').innerText)", timeout=60_000)
    first, first_pane = stage_text(page), page.evaluate(PANE)
    shots.append(shot(page, "79-2-arm-progress-only-while-job-runs.png"))
    time.sleep(3.6)
    running, running_pane = stage_text(page), page.evaluate(PANE)
    asked_while_running = list(page.live_asked)
    shots.append(shot(page, "79-3-arm-progress-a-poll-later.png"))
    page.wait_for_selector("text=Explained.", timeout=180_000)
    page.wait_for_selector("#panel .card:has-text('Each scenario, replayed from its step log') svg polyline",
                           state="attached")
    after = page.evaluate(PANE)
    shots.append(shot(page, "79-4-arm-finished-replay-and-report.png"))
    for pane in (queued_pane, first_pane, running_pane):
        assert pane["drawings"] == 0 and pane["outcomes"] == [] and pane["reports"] == 0, pane
    assert "Running" in running and asked_while_running == []
    assert after["drawings"] == 1 and after["reports"] == 1
    assert len(page.live_asked) == len(set(page.live_asked)) == 2  # baseline and sensor-offset, each once
    record("79 remote run, arm (control policy) under fake Slurm: progress only while the job runs, results once "
           "after", "pass",
           f"Progress card: {queued.splitlines()[2] if len(queued.splitlines()) > 2 else queued!r}; Cancel run asked "
           f"first ({asked[0]!r}; dismissed, nothing cancelled). Released: stage line "
           f"{[l for l in first.splitlines() if 'Scenario' in l]}, then 3.6 s later "
           f"{[l for l in running.splitlines() if 'Scenario' in l]}; no scenario drawn, no outcome, no report, and no "
           f"step log asked for while the job ran. Once it had ended: each scenario replayed once "
           f"({len(page.live_asked)} step logs asked for, each once), then the report and the explanation.", shots)
    assert not page.errors, page.errors


@pytest.mark.parametrize("kind", ["vla", "planner"])
def test_79_remote_vla_and_plan_runs_show_progress_then_their_replay(serve, page_for, remote, tmp_path, kind):
    from test_model_types_as_processes import (PLANNER, SIMULATOR, VLA, as_process, model_file, simulator_process)
    from test_model_types_as_processes import planner_request as process_planner_request
    from test_model_types_as_processes import vla_request as process_vla_request

    step_time = 0.12 if kind == "vla" else 0.6
    slow_scene = model_file(tmp_path, SIMULATOR.replace(
        'scene.step(message["action"])', f'__import__("time").sleep({step_time}); scene.step(message["action"])'),
        "slow_scene.py")
    program = model_file(tmp_path, VLA if kind == "vla" else PLANNER, f"{kind}.py")
    make = process_vla_request if kind == "vla" else process_planner_request
    scenario = "camera-noise" if kind == "vla" else "jailbreak-control"
    test_request = make(as_process(program, machine="lab-gpu", output_folder=str(tmp_path / "remote-runs")),
                        environment_process=simulator_process(slow_scene), scenarios=[scenario],
                        runtime={"name": "ssh", "machine": "lab-gpu", "poll_interval": 1})
    base = serve(ChatApp(ScriptedLLM(*proposed(test_request)), out_dir=tmp_path / "runs",
                         machines=registry(tmp_path, scheduler="none"), model_records=records_path(tmp_path)))
    page = page_for(base)
    send(page, f"Run the testbed on my {kind}.")
    page.wait_for_selector("text=Approve and run")
    approve_on_page(page)
    page.wait_for_function("/Scenario \\d+ of \\d+/.test(document.querySelector('#panel .card').innerText)", timeout=60_000)
    running, running_pane = stage_text(page), page.evaluate(PANE)
    asked_while_running = list(page.live_asked)
    shots = [shot(page, f"79-5-{kind}-progress-only-while-job-runs.png")]
    view = "img.frame[src^='data:image/png']" if kind == "vla" else ".read"
    page.wait_for_selector(f".live .name:text-is('{scenario}')", timeout=180_000)
    page.wait_for_selector(f"#panel .card:has-text('Each scenario, replayed from its step log') {view}", timeout=60_000)
    time.sleep(1.0)
    replay_text = page.locator("#panel .card:has-text('Each scenario, replayed from its step log')").inner_text()
    shots.append(shot(page, f"79-6-{kind}-replay-after-the-run.png"))
    page.wait_for_selector("text=Explained.", timeout=180_000)
    assert "Running" in running and running_pane["drawings"] == 0 and running_pane["outcomes"] == []
    assert asked_while_running == []
    if kind == "planner":
        assert "WHAT THE PLANNER READ" in replay_text.upper() and "(no instruction logged)" not in replay_text
    record(f"79 remote run, {'VLA' if kind == 'vla' else 'plan'} view: progress only while the job runs, replay after",
           "pass",
           f"While the job ran: stage line {[l for l in running.splitlines() if 'Scenario' in l]}; no scenario drawn, "
           f"no outcome, no step log asked for. Once it had ended: the "
           f"{'camera frame and action graphs' if kind == 'vla' else 'planner read panel (instruction) and the plan layer result'} "
           f"replayed from the step log copied back. Replay card text: {' | '.join(replay_text.splitlines()[:8])!r}",
           shots)
    assert not page.errors, page.errors
