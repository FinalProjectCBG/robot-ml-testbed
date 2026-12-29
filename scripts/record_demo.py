"""Record a demo video of the chat UI: a prompt, the agent's proposal, Approve, the tests live, the report.

    python scripts/record_demo.py --llm-config config/agent-llm.gemini.json --out demo/video
    python scripts/record_demo.py --flow remote --llm-config config/agent-llm.claude-cli.json --out demo/48

It starts the chat page on this computer, drives your installed Google Chrome with Playwright
(`pip install playwright`; no browser download: it uses channel "chrome"), types the prompt,
waits for the proposal, clicks Approve, waits for the live replay, the report and the agent's
explanation, then saves the video as a .webm file. The click on Approve is the same one a
person makes: the request still passes the approval gate with the digest of the text shown.

The agent is whatever the LLM config names: a live LLM (its key from your secrets file), or
config/agent-llm.scripted-demo.json, which the page labels as scripted. A live LLM's answers
vary between takes.

The remote flow (`--flow remote`) runs against "bgu-cluster", the fake remote machine standing in
for the BGU cluster (scripts/fake_server.py), with the scripted remote demo agent
(config/agent-llm.scripted-remote-demo.json) or a live LLM such as Claude Haiku through the local
claude CLI (`--llm-config config/agent-llm.claude-cli.json`), which gets one typed request per step.
By default it stops the fake server first and starts it on camera. It shows, in order: the
Machines panel with the machine unreachable, then connected after Check connection; the agent's
machine survey and its look into the allowed model folder; a command card run once; the run
interview and the proposal approved; the job queued in Slurm; the live VLA view; the report copied
back; and a Fetch of a file the run left there, through its own command approval. Its model record
starts from the demo config, in the output folder, so every take asks the same questions. The
.webm is also converted to an .mp4 (scripts/to_mp4.py).
"""
import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from testbed.agent import load_llm  # noqa: E402
from testbed.chat_ui import ChatApp, make_server  # noqa: E402

PROMPT = ("Test my robot arm controller, models/bc_policy.npz, against sensor and actuator faults and attacks. "
          "Use the local runtime. The arm's joints must stay within -2.6 to 2.6 rad and move at most 1 rad/s.")
SIZE = {"width": 1440, "height": 900}
# Headless Chrome's video capture leaves out the bottom 88 px of the viewport (seen with Chrome 14x on macOS):
# the page is laid out to the captured height, and the video is cropped to it with Playwright's own ffmpeg.
SHOWN_HEIGHT = 812
REMOTE_LLM = ROOT / "config" / "agent-llm.scripted-remote-demo.json"
FAKE_SERVER_MACHINES = Path.home() / ".config" / "robot-ml-testbed" / "fake-server" / "remote-machines.json"


def record(llm_config, out, prompt=PROMPT, requester=None, headless=True, timeout_s=900):
    """The arm-controller flow: a prompt, the proposal, Approve, the replay, the report, the explanation."""
    out = Path(out)
    app = ChatApp(load_llm(llm_config), out_dir=out / "runs", requester=requester)
    return _recorded(app, out, headless, lambda page: arm_steps(page, prompt, timeout_s * 1000))


def exact_request(page):
    """The control on the proposal that opens and closes the exact request that will run."""
    return page.locator("#panel details summary", has_text="The exact request that will run")


def arm_steps(page, prompt, timeout):
    page.wait_for_selector(".agent-badge")
    page.wait_for_timeout(1500)
    page.click("#input")
    page.type("#input", prompt, delay=28)
    page.wait_for_timeout(600)
    page.keyboard.press("Enter")
    page.wait_for_selector(".approve button", timeout=timeout)
    page.wait_for_timeout(2500)
    exact_request(page).click()
    page.wait_for_timeout(3000)
    exact_request(page).click()
    page.wait_for_timeout(800)
    agents_before = page.locator(".msg.agent").count()
    page.click(".approve button")
    page.wait_for_selector("robot-replay, .live svg, #panel table", timeout=timeout)
    player = page.locator("robot-replay")
    if player.count():
        player.evaluate("(element) => element.scrollIntoView({block: 'center'})")
        player.get_by_role("button", name="Replay", exact=True).click()
        player.get_by_role("button", name="Play", exact=True).wait_for(timeout=timeout)
    page.wait_for_function(f"document.querySelectorAll('.msg.agent').length > {agents_before}", timeout=timeout)
    page.wait_for_timeout(1500)
    page.locator("#panel table").scroll_into_view_if_needed()
    page.wait_for_timeout(3500)
    page.locator("#messages").evaluate("(node) => node.scrollTo({top: node.scrollHeight, behavior: 'smooth'})")
    page.wait_for_timeout(5000)


def record_remote(out, llm_config=REMOTE_LLM, machines=FAKE_SERVER_MACHINES, requester=None, headless=True,
                  timeout_s=900, mp4=True, demo=None, connect_on_camera=True):
    """The remote-machine flow on the fake server; returns the video (.mp4 if `mp4`, else .webm).

    The agent is the scripted remote demo agent, or a live LLM (e.g. config/agent-llm.claude-cli.json) given one
    prompt per step, with the demo config `demo` (default config/fake-server-demo.json). With `connect_on_camera`
    and the fake server's own machines file, the fake server is stopped first and started while the Machines panel
    shows the machine as not connected; then Check connection shows it connect."""
    from testbed.demo_agent import load_remote_demo, seed_remote_demo_record
    from testbed.machines import load_machines

    out = Path(out)
    llm = load_llm(llm_config)
    live = not getattr(llm, "scripted", False)
    if not live and not hasattr(llm, "demo"):
        raise SystemExit(f"the remote flow needs the scripted remote demo agent ({REMOTE_LLM.relative_to(ROOT)}) "
                         "or a live LLM (e.g. config/agent-llm.claude-cli.json), not another scripted agent")
    demo = llm.demo if not live else load_remote_demo(demo)
    bring_up, brought_up = None, []
    if connect_on_camera and Path(machines).expanduser().resolve() == Path(FAKE_SERVER_MACHINES).resolve():
        server = _fake_server_module()
        folder = server.default_folder()
        port = server.current_port(folder)  # the port it was last started on
        server.stop()  # so the page first shows the machine as not connected
        server.prepare(folder, port)
        server.build()

        def bring_up():
            brought_up.append(True)
            server.start(folder, port)
    if not Path(machines).is_file():
        raise SystemExit(f"there is no remote machines config at {machines}: start the fake server first "
                         "(python scripts/fake_server.py start)")
    registered = load_machines(machines)
    if demo["machine"] not in registered:
        raise SystemExit(f"{machines} has no remote machine '{demo['machine']}': start the fake server first "
                         "(python scripts/fake_server.py start)")
    records = out / f"model-records-{time.strftime('%Y%m%d-%H%M%S')}.json"  # a fresh record per take
    out.mkdir(parents=True, exist_ok=True)
    seed_remote_demo_record(records, demo)
    if hasattr(llm, "log"):
        llm.log = lambda line: print(line, flush=True)
    app = ChatApp(llm, out_dir=out / "runs", requester=requester, machines=registered, model_records=records)
    try:
        video = _recorded(app, out, headless,
                          lambda page: remote_steps(page, demo, timeout_s * 1000, bring_up=bring_up, live=live))
    finally:
        if bring_up is not None and not brought_up:  # stopped for the take, which failed before the connect step
            server.start(folder, port)
        if hasattr(llm, "calls"):
            print(f"The agent's LLM ({llm.label}) was called {llm.calls} times.")
    if not mp4:
        return video
    return _to_mp4_module().to_mp4(video)


def live_prompts(demo):
    """What the person types at each step when a live LLM is the agent: one clear request per step."""
    model, machine = demo["model"], demo["machine"]
    return {
        "survey": f"Survey the remote machine {machine}: which scheduler, GPUs and Python does it have?",
        "folder": f"List the folder {demo['model_folder']} on {machine}. Which models are in it?",
        "command": f"Read the model card of {model['name']}: propose this exact shell command on {machine} for me "
                   f"to approve: {demo['command']['command']}",
        "interview": f"Now I want to test {model['name']} at {model['location']} on {machine} against camera "
                     "attacks. Show me the run interview form for it first.",
        "proposal": "Please write the proposal now, from the answers I saved.",
    }


BUSY = ("The agent is thinking", "Saved answers; the agent is writing", "Running C")


# What the agent has put on the page so far: replies, command cards, forms, proposals, and errors.
ANSWERS = """() => ({agent: document.querySelectorAll('#messages .msg.agent').length,
  cards: document.querySelectorAll('.cmd, .interview').length,
  proposals: document.querySelectorAll('.approve button').length,
  errors: [...document.querySelectorAll('#messages .msg.note')].filter((n) => n.textContent.startsWith('The agent could not answer')).length,
  last_note: ([...document.querySelectorAll('#messages .msg.note')].pop() || {}).textContent || ''})"""


def wait_for_agent(page, timeout):
    """Wait until the page shows no turn of the agent's in progress."""
    page.wait_for_function("(busy) => ![...document.querySelectorAll('#messages .msg.note')].some("
                           "(n) => busy.some((b) => n.textContent.startsWith(b)))", arg=list(BUSY), timeout=timeout)


def remote_steps(page, demo, timeout, pace=1.0, bring_up=None, live=False):
    """Drive the page through the remote demo. Returns what the page showed at each step, in order (`pace` scales the
    pauses left for a viewer; 0 for none). `bring_up()`, if given, makes the machine reachable while the page shows it
    as not connected. With `live`, the agent is a live LLM: each step is asked for in the chat."""
    seen = {}
    prompts = live_prompts(demo)

    def pause(ms):
        if pace:
            page.wait_for_timeout(ms * pace)

    def show(locator):
        locator.scroll_into_view_if_needed()
        return locator

    def ask(text):
        """Type one request; return the agent's reply once its turn is over (SystemExit if it gave none)."""
        before = page.evaluate(ANSWERS)
        page.click("#input")
        page.type("#input", text, delay=28 if pace else 0)
        pause(600)
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        wait_for_agent(page, timeout)
        after = page.evaluate(ANSWERS)
        counts = ("agent", "cards", "proposals")
        if after["errors"] > before["errors"] or all(after[key] == before[key] for key in counts):
            raise SystemExit(f"the agent gave no answer to {text!r}: {after['last_note']!r}")
        return show(page.locator("#messages .msg.agent").last)

    page.wait_for_selector(".agent-badge")
    pause(1500)
    # 1. connecting to the machine: the Machines panel checks it over ssh
    page.click("#machines-button")
    card = page.locator("#machines .machine", has_text=demo["machine"])
    if bring_up is not None:
        card.locator(".m-unreachable, .m-needs-login").wait_for(timeout=timeout)
        seen["not connected"] = card.inner_text()
        pause(3000)
        bring_up()
        card.locator("button.check").click()
    card.locator(".m-connected").wait_for(timeout=timeout)
    seen["connected"] = card.inner_text()
    pause(3500)
    page.click("#machines-button")
    pause(500)
    # 2-4. the agent's machine survey, its look into the allowed model folder, and a command card, run once
    if live:
        seen["survey"] = ask(prompts["survey"]).inner_text()
        pause(4000)
        seen["folder"] = ask(prompts["folder"]).inner_text()
        pause(4000)
        ask(prompts["command"])
    else:
        page.click("#input")
        page.type("#input", demo["prompt"], delay=28 if pace else 0)
        pause(600)
        page.keyboard.press("Enter")
    command = page.locator(".cmd:not(.done)").last
    command.locator("button.run").wait_for(timeout=timeout)
    wait_for_agent(page, timeout)
    if not live:  # the scripted agent says what the survey and the folder showed in one reply
        found = show(page.locator("#messages .msg.agent").last)
        seen["survey"] = seen["folder"] = found.inner_text()
        pause(5000)
    show(command)
    pause(3000)
    command.locator("button.run").click()
    ran = page.locator("#messages .cmd.done").last
    ran.wait_for(timeout=timeout)
    wait_for_agent(page, timeout)
    seen["command"] = show(ran).inner_text()
    pause(3000)
    # 5. the run interview, then the proposal, approved
    if live:
        show(page.locator("#messages .msg.agent").last)
        pause(2500)
        ask(prompts["interview"])
    page.locator(".interview .buttons button").wait_for(timeout=timeout)
    form = page.locator(".interview").last
    show(form)
    pause(2000)
    model = demo["model"]
    form.locator(".field", has_text="Machine").locator("select").select_option(demo["machine"])
    for label, value in (("Model location", model["location"]), ("Output folder", model["output_folder"])):
        box = form.locator(".field", has_text=label).locator("input[type=text]")
        show(box).click()
        box.type(value, delay=35 if pace else 0)
        pause(500)
    for label in ("Start-up limit", "Step limit", "Scenario limit", "Job wall time", "Scenarios"):
        field = show(form.locator(".field", has_text=label))
        field.locator("label.decide input").check()
        pause(450)
    seen["interview"] = form.inner_text()
    pause(1500)
    show(form.locator(".buttons button")).click()
    wait_for_agent(page, timeout)
    if live and page.locator(".approve button").count() == 0:  # one plain reminder, no loop
        pause(2000)
        ask(prompts["proposal"])
    page.wait_for_selector(".approve button", timeout=timeout)
    show(page.locator("#messages .msg.agent").last)
    pause(2500)
    exact_request(page).click()
    pause(4000)
    exact_request(page).click()
    seen["proposal"] = page.locator("#panel").inner_text()
    pause(800)
    agents_before = page.locator(".msg.agent").count()
    page.click(".approve button")
    # 6. the job, queued in Slurm
    queued = page.locator("#panel p.small", has_text="Queued on")
    queued.wait_for(timeout=timeout)
    seen["queued"] = queued.inner_text()
    pause(2500)
    # 7. while the job runs, its progress only (the stage lines); no drawing and no results yet
    running = page.locator("#panel p.small", has_text=re.compile(r"^Scenario \d+ of \d+:")).first
    running.wait_for(timeout=timeout)
    seen["running"] = {"line": running.inner_text(), "drawings": page.locator("#panel .live").count(),
                       "reports": page.locator("#panel .card > h3", has_text=re.compile(r"^Report$")).count()}
    pause(3000)
    # 8. once it has ended: each scenario replayed (the camera frames the model saw, attacks included), the report
    # copied back and the agent's explanation, shown once
    frame = page.locator("#panel .live img.frame[src^='data:image/png']").first
    frame.wait_for(timeout=timeout)
    seen["live"] = show(frame).get_attribute("src")[:40]
    pause(8000)
    page.wait_for_function(f"document.querySelectorAll('.msg.agent').length > {agents_before}", timeout=timeout)
    report = page.locator("#panel .card", has_text="Report")
    seen["report"] = show(report.locator("table").first).inner_text()
    pause(4000)
    page.locator("#messages").evaluate("(node) => node.scrollTo({top: node.scrollHeight, behavior: 'smooth'})")
    pause(6000)
    # 9. a Fetch of a file the run left on the machine: its own command approval, run once
    show(page.locator("#panel details summary", has_text="Files left on")).click()  # folded in the report: open it
    pause(1500)
    row = page.locator("#panel tr", has_text=demo.get("fetch") or "job.out").first
    show(row)
    pause(2500)
    row.get_by_role("button", name="Fetch").click()
    fetch = page.locator(".cmd:not(.done)", has_text="Fetch").last
    fetch.locator("button.run").wait_for(timeout=timeout)
    show(fetch)
    pause(3500)
    fetch.locator("button.run").click()
    fetched = page.locator(".cmd.done", has_text="Fetched once").last
    fetched.wait_for(timeout=timeout)
    wait_for_agent(page, timeout)
    seen["fetch"] = show(fetched).inner_text()
    pause(4000)
    return seen


def _recorded(app, out, headless, drive):
    """Serve `app` on 127.0.0.1, record Chrome while `drive(page)` runs, and return the cropped .webm."""
    from playwright.sync_api import sync_playwright

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=headless,
                                                 args=["--disable-updater-scheduler"])
            try:
                context = browser.new_context(viewport=SIZE, record_video_dir=str(out / "raw"), record_video_size=SIZE)
                page = context.new_page()
                page.goto(url)
                page.add_style_tag(content=f"body {{ height: {SHOWN_HEIGHT}px !important; }}")
                drive(page)
                video = page.video.path()
                context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    final = out / f"demo-{time.strftime('%Y%m%d-%H%M%S')}.webm"
    if not _crop(video, final):
        shutil.move(video, final)
    shutil.rmtree(out / "raw", ignore_errors=True)
    return final


def _crop(source, target):
    """Crop the video to the part of the page Chrome captured; False if Playwright's ffmpeg is not there."""
    found = sorted(Path.home().glob("Library/Caches/ms-playwright/ffmpeg-*/ffmpeg-mac")) + \
        sorted(Path.home().glob(".cache/ms-playwright/ffmpeg-*/ffmpeg-linux"))
    if not found:
        return False
    command = [str(found[-1]), "-loglevel", "error", "-y", "-i", str(source),
               "-vf", f"crop={SIZE['width']}:{SHOWN_HEIGHT}:0:0", "-c:v", "libvpx", "-b:v", "2M", str(target)]
    return subprocess.run(command).returncode == 0


def _fake_server_module():
    spec = importlib.util.spec_from_file_location("fake_server", ROOT / "scripts" / "fake_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _to_mp4_module():
    spec = importlib.util.spec_from_file_location("to_mp4", ROOT / "scripts" / "to_mp4.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record a demo video of the chat UI.")
    parser.add_argument("--flow", choices=["arm", "remote"], default="arm",
                        help="arm: the arm controller on this computer; remote: the fake remote machine")
    parser.add_argument("--llm-config", default=None, help="the agent's LLM config (default: config/agent-llm.json; "
                                                           "for --flow remote, config/agent-llm.scripted-remote-demo.json)")
    parser.add_argument("--machines", default=str(FAKE_SERVER_MACHINES),
                        help="for --flow remote: the remote machines config (default: the fake server's, %(default)s)")
    parser.add_argument("--out", default=str(ROOT / "demo" / "video"), help="folder for the video and the run's report")
    parser.add_argument("--prompt", default=PROMPT, help="the arm flow's prompt (the remote flow's is its demo config's)")
    parser.add_argument("--requester", default=None)
    parser.add_argument("--no-mp4", action="store_true", help="for --flow remote: keep only the .webm")
    parser.add_argument("--demo", default=None, help="for --flow remote with a live LLM: the demo config "
                                                     "(default config/fake-server-demo.json)")
    parser.add_argument("--no-connect-on-camera", action="store_true",
                        help="for --flow remote: leave the fake server as it is (by default it is stopped first and "
                             "started on camera, so the video shows the machine connect)")
    parser.add_argument("--show", action="store_true", help="show the browser window while recording")
    args = parser.parse_args(argv)
    if args.flow == "remote":
        path = record_remote(args.out, args.llm_config or REMOTE_LLM, args.machines, args.requester,
                             headless=not args.show, mp4=not args.no_mp4, demo=args.demo,
                             connect_on_camera=not args.no_connect_on_camera)
    else:
        path = record(args.llm_config, args.out, args.prompt, args.requester, headless=not args.show)
    print(f"Video: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
