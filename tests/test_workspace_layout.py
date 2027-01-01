"""Signed-in Workspace geometry in Chrome, using only the offline provider and worker."""
import pytest

from test_account_access import account_site  # noqa: F401
from test_account_chat import browser_workspace, lab  # noqa: F401
from test_machine_pool import enroll
from test_workspace_chat import agent, isolated_home  # noqa: F401
from test_workspace_chat_page import say
from worker_fixture import ScriptedBox, worker


def review_arm(page, agent):
    agent.answer = {"models": ["Lab arm"], "simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    say(page, "Test Lab arm in MuJoCo, long arm, default task with sensor-offset")
    page.locator("#test-review").wait_for()


def visible_box(page, selector):
    box = page.locator(selector).bounding_box()
    assert box and box["width"] > 0 and box["height"] > 0, selector
    assert 0 <= box["x"] and box["x"] + box["width"] <= page.viewport_size["width"], selector
    assert 0 <= box["y"] and box["y"] + box["height"] <= page.viewport_size["height"], selector
    return box


def beside_chat(page, selector):
    history = visible_box(page, "#conversations")
    chat = visible_box(page, "#chat-log")
    composer = visible_box(page, "#chat-input")
    panel = visible_box(page, selector)
    assert history["x"] + history["width"] <= chat["x"]
    assert chat["x"] + chat["width"] <= panel["x"]
    assert composer["x"] + composer["width"] <= panel["x"]
    assert chat["width"] >= 360 and panel["width"] >= 400
    assert composer["y"] > page.viewport_size["height"] * 0.70
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width,height", [(1280, 720), (1440, 900)])
def test_proposal_opens_beside_the_conversation_with_approval_in_reach(
        lab, agent, browser_workspace, width, height):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": width, "height": height})
    review_arm(page, agent)
    beside_chat(page, "#test-review")
    visible_box(page, "#approve-test")
    visible_box(page, "#cancel-proposal")
    page.locator("#cancel-proposal").click()
    assert page.locator("#chat-log").bounding_box()["width"] > width / 2


def test_worker_progress_report_and_replay_stay_beside_the_chat(
        lab, agent, browser_workspace, tmp_path):
    from playwright.sync_api import expect

    base, admin, _ = lab
    box = ScriptedBox()
    box.finish.clear()
    identity = enroll(base, admin, "Offline bench")
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        page = browser_workspace(base)
        page.set_viewport_size({"width": 1280, "height": 720})
        review_arm(page, agent)
        page.get_by_role("button", name="Approve and run", exact=True).click()
        expect(page.locator("#comparison")).to_contain_text("1 of 2", timeout=12000)
        beside_chat(page, "#test-results")
        visible_box(page, "#cancel-test")
        box.finish.set()
        expect(page.locator("#comparison")).to_contain_text("Complete")
        beside_chat(page, "#test-results")
        expect(page.get_by_role("link", name="Report", exact=True)).to_be_visible()
        page.get_by_role("button", name="Replay").click()
        page.locator("robot-replay").wait_for()
        beside_chat(page, "robot-replay .viewport")
        visible_box(page, "robot-replay .transport")


def test_new_chat_keeps_the_model_and_setup_actions_together_at_the_composer(
        lab, agent, browser_workspace):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 1280, "height": 720})
    for state in ("empty", "proposal"):
        if state == "proposal":
            review_arm(page, agent)
        log = visible_box(page, "#chat-log")
        assert log["height"] >= 360
        compose = visible_box(page, "#chat-input")
        if state == "proposal":
            selected = page.get_by_role("status", name="Selected models")
            assert selected.get_by_text("✓", exact=True).is_visible()
            assert "Lab arm" in selected.inner_text()
            assert not page.locator("#upload-model").is_visible()
        controls = [visible_box(page, selector) for selector in
                    ("#upload-model" if state == "empty" else "#model-attachments",
                     "#model-options > summary", "#advanced-setup > summary")]
        assert max(c["y"] for c in controls) - min(c["y"] for c in controls) <= 12
        assert all(abs(c["y"] - compose["y"]) <= 88 for c in controls)
    page.locator("#model-options > summary").click()
    visible_box(page, "#public-link")
    page.locator("#model-options > summary").click()
    page.locator("#advanced-setup > summary").click()
    visible_box(page, "#simulator")
    visible_box(page, "#chat-input")


def test_review_prompt_works_for_both_wide_and_stacked_views(lab, agent, browser_workspace):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 1280, "height": 720})
    review_arm(page, agent)
    reply = page.locator("#chat-log .agent").last.inner_text()
    assert "review" in reply.lower() and "approve" in reply.lower()
    assert "below" not in reply and "right" not in reply


@pytest.mark.parametrize("width,height", [(390, 844), (820, 1024)])
def test_small_screens_put_review_after_chat_without_sideways_scrolling(
        lab, agent, browser_workspace, width, height):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": width, "height": height})
    visible_box(page, "#new-chat")
    visible_box(page, "#chat-input")
    review_arm(page, agent)
    review = page.locator("#test-review").bounding_box()
    composer = page.locator("#chat-input").bounding_box()
    assert review["y"] >= composer["y"] + composer["height"]
    assert review["width"] >= width * 0.8
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#cancel-proposal").click()
    page.locator("#advanced-setup > summary").click()
    page.locator("#attack").select_option("sensor-noise")
    page.locator("#review-test").click()
    page.locator("#test-review").get_by_text("sensor-noise", exact=False).first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_empty_workspace_centres_the_prompt_and_makes_room_for_the_first_reply(
        lab, agent, browser_workspace):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 1440, "height": 900})
    intro = visible_box(page, "#chat-log p")
    assert 300 < intro["y"] < 610
    assert page.get_by_role("heading", name="What would you like to test?").is_visible()
    agent.answer = {"simulator": "mujoco"}
    say(page, "Try MuJoCo")
    assert not page.get_by_role("heading", name="What would you like to test?").is_visible()
    assert visible_box(page, "#chat-log .user")["y"] < 250


def test_phone_shows_the_prompt_and_composer_together_on_first_entry(lab, browser_workspace):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 390, "height": 844})
    prompt = visible_box(page, "#chat-log p")
    log = visible_box(page, "#chat-log")
    assert prompt["y"] + prompt["height"] <= log["y"] + log["height"]
    assert visible_box(page, "#chat-input")["y"] > 600


def test_manual_review_stays_in_reach_without_a_chat_provider(account_site, tmp_path, browser_workspace):
    from playwright.sync_api import expect
    from test_account_decisions import first_admin
    from test_plugin_models import POLICY

    base = account_site(offline_demo=True)
    first_admin(base, tmp_path)
    page = browser_workspace(base, "alex")
    page.set_viewport_size({"width": 1280, "height": 720})
    page.get_by_label("Upload model").set_input_files(POLICY)
    review = page.get_by_role("button", name="Review test", exact=True)
    expect(review).to_be_enabled()
    expect(review).to_be_in_viewport(ratio=1)
    review.click()
    page.locator("#test-review").wait_for()
    visible_box(page, "#chat-input")
    visible_box(page, "#cancel-proposal")
