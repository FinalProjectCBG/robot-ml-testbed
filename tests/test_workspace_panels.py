"""Workspace panel behavior through the signed-in site in offline Chrome."""
import pytest

from test_account_access import account_site  # noqa: F401
from test_account_chat import browser_workspace, lab  # noqa: F401
from test_machine_pool import enroll
from test_workspace_chat import agent, isolated_home  # noqa: F401
from test_workspace_layout import review_arm, visible_box
from worker_fixture import ScriptedBox, worker


@pytest.fixture
def proposal(lab, browser_workspace, agent):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 1360, "height": 820})
    review_arm(page, agent)
    return page


def width(page, selector):
    return page.locator(selector).bounding_box()["width"]


def test_hide_and_restore_side_panels_independently_with_the_draft_intact(proposal):
    page = proposal
    page.locator("#chat-input").fill("Add another environment")
    review = page.locator("#test-review").inner_text()
    messages = page.locator("#chat-log").inner_text()
    original = width(page, "#chat-log")
    page.get_by_role("button", name="Hide history").click()
    assert page.locator("#conversations").is_hidden()
    assert width(page, "#chat-log") > original
    visible_box(page, "#approve-test")
    page.get_by_role("button", name="Hide test details").click()
    assert page.locator("#test-pane").is_hidden()
    page.get_by_role("button", name="Show history").click()
    visible_box(page, "#new-chat")
    assert page.locator("#test-pane").is_hidden()
    page.get_by_role("button", name="Show test details").click()
    assert width(page, "#chat-log") == original
    assert page.locator("#chat-input").input_value() == "Add another environment"
    assert page.locator("#chat-log").inner_text() == messages
    assert page.locator("#test-review").inner_text() == review
    visible_box(page, "#approve-test")


def drag(page, divider, distance):
    box = visible_box(page, divider)
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + distance, y, steps=8)
    page.mouse.up()


def test_dragging_the_dividers_gives_each_panel_its_own_width(proposal):
    page = proposal
    history = width(page, "#conversations")
    drag(page, "#history-divider", 65)
    assert width(page, "#conversations") == pytest.approx(history + 65, abs=1)
    chat = width(page, "#chat-log")
    results = width(page, "#test-pane")
    drag(page, "#results-divider", -88)
    assert width(page, "#test-pane") == pytest.approx(results + 88, abs=1)
    assert width(page, "#chat-log") == pytest.approx(chat - 88, abs=1)
    for control in ["#toggle-history", "#toggle-results"] * 2:
        page.locator(control).click()
    assert width(page, "#conversations") == pytest.approx(history + 65, abs=1)
    assert width(page, "#test-pane") == pytest.approx(results + 88, abs=1)
    drag(page, "#results-divider", -200)
    assert width(page, "#chat-log") >= 310
    visible_box(page, "#chat-input")
    drag(page, "#results-divider", 650)
    assert width(page, "#test-pane") >= 350
    visible_box(page, "#approve-test")
    visible_box(page, "#cancel-proposal")


def test_keyboards_resize_with_arrows_and_stop_at_the_panel_limits(proposal):
    page = proposal
    for name, panel, expand in [("Resize history", "#conversations", "ArrowRight"),
                                ("Resize test details", "#test-pane", "ArrowLeft")]:
        handle = page.get_by_role("separator", name=name)
        before = width(page, panel)
        handle.press(expand)
        assert width(page, panel) > before
        handle.press("Home")
        assert width(page, panel) < before
        assert handle.get_attribute("aria-valuenow") == handle.get_attribute("aria-valuemin")
        handle.press("End")
        assert width(page, panel) > before
        assert handle.get_attribute("aria-valuenow") == handle.get_attribute("aria-valuemax")
        visible_box(page, "#chat-input")
        visible_box(page, "#approve-test")


def test_chosen_widths_return_after_a_new_chat_in_the_same_tab(proposal, agent):
    page = proposal
    drag(page, "#history-divider", 50)
    drag(page, "#results-divider", 50)
    history = width(page, "#conversations")
    results = width(page, "#test-pane")
    with page.expect_navigation():
        page.locator("#new-chat").click()
    page.locator("#new-chat").wait_for()
    assert width(page, "#conversations") == history
    review_arm(page, agent)
    assert width(page, "#test-pane") == results


@pytest.fixture
def replay(lab, browser_workspace, agent, tmp_path):
    from playwright.sync_api import expect

    base, admin, _ = lab
    with worker(base, enroll(base, admin, "Offline bench"), tmp_path.resolve() / "cache", ScriptedBox()):
        page = browser_workspace(base)
        page.set_viewport_size({"width": 1360, "height": 820})
        review_arm(page, agent)
        page.locator("#approve-test").click()
        expect(page.locator("#comparison")).to_contain_text("Complete", timeout=12000)
        page.get_by_role("button", name="Replay").click()
        page.get_by_label("Recorded step").press("End")
        expect(page.get_by_label("Recorded step")).to_have_value("119")
        yield page


def test_dragging_results_to_the_left_edge_folds_chat_and_history_without_losing_replay(replay):
    page = replay
    drag(page, "#history-divider", 48)
    drag(page, "#results-divider", -50)
    history = width(page, "#conversations")
    details = width(page, "#test-pane")
    for action in ("button", "drag"):
        left = visible_box(page, "#results-divider")["x"]
        drag(page, "#results-divider", 90 - left)
        assert page.locator("#conversations").is_hidden()
        assert page.locator("#setup").is_hidden()
        assert visible_box(page, "#test-pane")["width"] > 1290
        assert width(page, "robot-replay .viewport") > 1100
        assert page.get_by_label("Recorded step").input_value() == "119"
        if action == "button":
            visible_box(page, "#restore-panels")
            page.get_by_role("button", name="Restore panels").click()
        else:
            drag(page, "#results-divider", 412)
        assert width(page, "#conversations") == history
        assert width(page, "#test-pane") == details
        assert page.get_by_label("Recorded step").input_value() == "119"
        visible_box(page, "#chat-input")


def test_full_screen_enlarges_replay_and_restores_the_same_step_on_both_exits(replay):
    from playwright.sync_api import expect

    page = replay
    viewport = "robot-replay .viewport"
    normal = visible_box(page, viewport)
    for exit_method in ("Escape", "button"):
        page.get_by_role("button", name="Full screen", exact=True).click()
        leave = page.get_by_role("button", name="Exit full screen")
        expect(leave).to_be_in_viewport(ratio=1)
        assert page.evaluate("""() => {
            const box = document.querySelector('#test-pane').getBoundingClientRect();
            return box.x === 0 && box.y === 0 && box.width === innerWidth && box.height === innerHeight;
        }""")
        large = visible_box(page, viewport)
        assert large["width"] > normal["width"] * 1.5
        assert large["height"] > normal["height"] * 1.25
        visible_box(page, "robot-replay .transport")
        assert page.get_by_label("Recorded step").input_value() == "119"
        if exit_method == "Escape":
            page.keyboard.press("Escape")
        else:
            leave.click()
        expect(leave).to_be_hidden()
        assert visible_box(page, viewport)["width"] == normal["width"]
        assert page.get_by_label("Recorded step").input_value() == "119"
        visible_box(page, "#new-chat")
        visible_box(page, "#chat-input")


@pytest.mark.parametrize("width", [360, 820])
def test_stacked_view_shows_the_new_review_and_keeps_both_toggles_reachable(
        lab, browser_workspace, agent, width):
    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": width, "height": 800})
    review_arm(page, agent)
    assert page.locator("#history-divider").is_hidden()
    assert page.locator("#results-divider").is_hidden()
    visible_box(page, "#fullscreen-results")
    page.locator("#fullscreen-results").click()
    visible_box(page, "#fullscreen-results")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Exit full screen").click()
    for selector in ["#toggle-results", "#toggle-history"] * 2:
        page.locator(selector).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator("#new-chat").is_visible()
    assert page.locator("#approve-test").is_visible()


def test_laptop_replay_controls_remain_in_the_pane_after_expanding_and_restoring(replay):
    page = replay
    page.set_viewport_size({"width": 1280, "height": 720})
    left = visible_box(page, "#results-divider")["x"]
    drag(page, "#results-divider", 82 - left)
    for action in ("#fullscreen-results", "#fullscreen-results", "#restore-panels", None):
        header = visible_box(page, "#panel-actions")
        pane = visible_box(page, "#test-pane")
        toolbar = visible_box(page, "robot-replay .studio-bar")
        controls = visible_box(page, "robot-replay .transport")
        assert toolbar["y"] >= header["y"] + header["height"]
        assert controls["y"] + controls["height"] <= pane["y"] + pane["height"]
        if action:
            page.locator(action).click()
