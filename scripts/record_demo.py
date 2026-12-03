"""Record a demo video of the chat UI: a prompt, the agent's proposal, Approve, the tests live, the report.

    python scripts/record_demo.py --llm-config config/agent-llm.gemini.json --out demo/video

It starts the chat page on this computer, drives your installed Google Chrome with Playwright
(`pip install playwright`; no browser download: it uses channel "chrome"), types the prompt,
waits for the proposal, clicks Approve, waits for the live replay, the report and the agent's
explanation, then saves the video as a .webm file. The click on Approve is the same one a
person makes: the request still passes the approval gate with the digest of the text shown.

The agent is whatever the LLM config names: a live LLM (its key from your secrets file), or
config/agent-llm.scripted-demo.json, which the page labels as scripted. A live LLM's answers
vary between takes.
"""
import argparse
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


def record(llm_config, out, prompt=PROMPT, requester=None, headless=True, timeout_s=900):
    from playwright.sync_api import sync_playwright

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    app = ChatApp(load_llm(llm_config), out_dir=out / "runs", requester=requester)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    timeout = timeout_s * 1000
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=headless)
            context = browser.new_context(viewport=SIZE, record_video_dir=str(out / "raw"), record_video_size=SIZE)
            page = context.new_page()
            page.goto(url)
            page.add_style_tag(content=f"body {{ height: {SHOWN_HEIGHT}px !important; }}")
            page.wait_for_selector(".agent-badge")
            page.wait_for_timeout(1500)
            page.click("#input")
            page.type("#input", prompt, delay=28)
            page.wait_for_timeout(600)
            page.keyboard.press("Enter")
            page.wait_for_selector(".approve button", timeout=timeout)
            page.wait_for_timeout(2500)
            page.click("details summary")  # show the exact request that will run
            page.wait_for_timeout(3000)
            page.click("details summary")
            page.wait_for_timeout(800)
            agents_before = page.locator(".msg.agent").count()
            page.click(".approve button")
            page.wait_for_selector(".live svg", timeout=timeout)
            page.wait_for_function(f"document.querySelectorAll('.msg.agent').length > {agents_before}", timeout=timeout)
            page.wait_for_timeout(1500)
            page.locator("#panel table").scroll_into_view_if_needed()
            page.wait_for_timeout(3500)
            page.locator("#messages").evaluate("(node) => node.scrollTo({top: node.scrollHeight, behavior: 'smooth'})")
            page.wait_for_timeout(5000)
            video = page.video.path()
            context.close()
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record a demo video of the chat UI.")
    parser.add_argument("--llm-config", default=None, help="the agent's LLM config (default: config/agent-llm.json)")
    parser.add_argument("--out", default=str(ROOT / "demo" / "video"), help="folder for the video and the run's report")
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--requester", default=None)
    parser.add_argument("--show", action="store_true", help="show the browser window while recording")
    args = parser.parse_args(argv)
    path = record(args.llm_config, args.out, args.prompt, args.requester, headless=not args.show)
    print(f"Video: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
