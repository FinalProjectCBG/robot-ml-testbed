"""Exercise the interactive replay through the website, including actual testbed runs."""
import pytest

from test_chat_agent import ScriptedLLM, call, request, say
from test_page_in_chrome import chrome, page, served  # noqa: F401
from testbed.chat_ui import ChatApp


@pytest.fixture
def proposed(tmp_path, monkeypatch, page):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / ".env"))
    llm = ScriptedLLM(call("propose_request", request=request()), say("Approve to run."), say("Run finished."))
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as url:
        page.goto(url)
        page.fill("#input", "Test my policy.")
        page.click("#send")
        page.wait_for_selector(".approve button")
        yield page


def test_readable_setup_before_approval_and_alongside_the_run(proposed):
    for stage in ("proposal", "run"):
        text = proposed.inner_text("#panel")
        assert "Reach the target" in text
        assert "Mock arm" in text and "mock-sim" in text
        assert "bc_policy.npz" in text and "sensor-offset" in text
        if stage == "proposal":
            proposed.click(".approve button")
            proposed.wait_for_selector(".steps")


def test_compare_recorded_steps_and_jump_to_the_failed_result(proposed):
    page = proposed
    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("This browser lacks WebGL 2")
    page.click(".approve button")
    page.wait_for_selector("robot-replay canvas", timeout=15000)
    assert page.locator("robot-replay canvas").bounding_box()["width"] > 300
    page.get_by_label("Compare scenario").select_option("sensor-noise")
    step = page.get_by_label("Recorded step")
    step.press("Home")
    step.press("ArrowRight")
    assert page.locator("robot-replay [data-side]").all_text_contents()[0].startswith("Clean baseline")
    assert all("Step 1 " in text for text in page.locator("robot-replay [data-side]").all_inner_texts())
    page.get_by_label("Playback speed").select_option("0.5")
    page.get_by_role("button", name="Play", exact=True).click()
    page.get_by_role("button", name="Pause", exact=True).click()
    page.get_by_role("button", name="Reset camera").click()
    row = page.get_by_role("row").filter(has_text="sensor-offset")
    row.get_by_role("button", name="Review step", exact=False).click()
    assert page.get_by_label("Compare scenario").input_value() == "sensor-offset"
    assert "Step " + step.input_value() in page.locator("robot-replay .evidence").inner_text()
    assert "Task" in page.locator("robot-replay").inner_text()
    assert page.get_by_role("button", name="Play", exact=True).is_visible()


def test_scripted_mujoco_arm_uses_the_named_simulator_and_replays_the_approved_run(page, tmp_path, monkeypatch):
    from pathlib import Path
    from testbed.demo_agent import ScriptedDemoLLM
    from test_chat_ui import http

    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / ".env"))
    with served(ChatApp(ScriptedDemoLLM(), out_dir=tmp_path / "runs")) as url:
        page.goto(url)
        page.fill("#input", "Test the MuJoCo arm")
        page.click("#send")
        page.wait_for_selector(".approve button", timeout=5000)
        assert 'sh "$ROBOT_TESTBED_PLUGIN_FOLDER/start.sh"' in page.inner_text("#panel")
        proposal = http("GET", url + "/api/state")[1]["proposal"]
        assert proposal["summary"]["environment"] == "mujoco"
        assert set(proposal["would_run"]) == {"sensor-offset", "sensor-noise", "worst-of-k", "stuck-joint", "action-delay"}
        assert not list((tmp_path / "runs").glob("*/report.json"))
        if not (Path(__file__).resolve().parents[1] / ".venv-mujoco/bin/python").is_file():
            return  # the optional arm can always be proposed
        page.click(".approve button")
        page.get_by_text("Full report (Markdown)").wait_for(timeout=45000)
        assert page.get_by_label("Recorded step").is_visible()
        run = http("GET", url + "/api/runs/R1")[1]
        assert run["report"]["baseline"]["outcome"] == "pass", run["report"]["baseline"]
        assert run["report"]["environment"] == "mujoco"


def test_gripper_demo_opens_the_real_proposal_and_compares_contact(page, tmp_path, monkeypatch):
    from testbed.demo_agent import ScriptedDemoLLM
    from test_gripper_replay import PYTHON
    import os
    import sys

    if not PYTHON.is_file() or (sys.platform == "linux" and not (os.getenv("DISPLAY") or os.getenv("MUJOCO_GL"))):
        pytest.skip("Optional rendered MuJoCo demo")
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / ".env"))
    with served(ChatApp(ScriptedDemoLLM(), out_dir=tmp_path / "runs")) as url:
        page.goto(url)
        page.fill("#input", "Test the MuJoCo gripper")
        page.click("#send")
        page.wait_for_selector(".approve button", timeout=5000)
        assert "Hold the block over the target for eight steps" in page.inner_text("#panel")
        assert "MuJoCo" in page.inner_text("#panel")
        assert not (tmp_path / "runs").exists() or not list((tmp_path / "runs").glob("*/report.json"))
        page.click(".approve button")
        page.get_by_role("button", name="Block released · 7").click(timeout=45000)
        sides = page.locator("robot-replay [data-side]").all_inner_texts()
        assert "Step 7 · Holding block" in sides[0] and "Task completed" in sides[0]
        assert "Step 7 · Block free · active" in sides[1] and "Task missed" in sides[1]
        page.get_by_role("button", name="Review step 4", exact=True).click()
        assert "velocity" in page.inner_text(".evidence")
        assert "0.65 m/s" in page.inner_text(".evidence")
        assert "limit 0.5 m/s" in page.inner_text(".evidence")
        page.get_by_role("button", name="Baseline release · 9").click()
        assert "Step 9 · Block free" in page.locator("robot-replay [data-side=clean]").inner_text()


def test_webgl_unavailable_leaves_the_report_and_step_evidence_usable(proposed):
    page = proposed
    page.evaluate("""() => {
      const get = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function(name, ...args) {
        return name === "webgl2" ? null : get.call(this, name, ...args);
      };
    }""")
    page.click(".approve button")
    page.wait_for_selector("robot-replay .scene-key")
    assert "WebGL 2" in page.inner_text("robot-replay")
    page.locator(".jump button").last.click()
    assert "position" in page.inner_text(".evidence")
    assert page.get_by_text("Full report (Markdown)").is_visible()


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 720), (390, 844)])
def test_opening_screen_and_approval_fit_the_window(width, height, tmp_path, monkeypatch, page):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / ".env"))
    llm = ScriptedLLM(call("propose_request", request=request()), say("Review the proposal."))
    page.set_viewport_size({"width": width, "height": height})
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as url:
        page.goto(url)
        title = page.get_by_role("heading", name="What would you like to test?")
        assert title.is_visible()
        assert page.locator(".illustration img").evaluate("img => img.naturalWidth > 0")
        assert page.locator("main").evaluate("el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight")
        assert page.get_by_label("Message the agent").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        send = page.get_by_role("button", name="Send")
        box = send.bounding_box()
        assert 0 <= box["y"] <= height - box["height"]
        page.fill("#input", "Test the arm.")
        send.click()
        page.wait_for_selector(".approve button")
        assert not title.is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.get_by_role("button", name="Approve and run").is_enabled()
