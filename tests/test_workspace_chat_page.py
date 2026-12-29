"""Real Workspace setup through the browser, with only the chat provider scripted."""
from plugin_page import select_model_file
from test_joint_scenes import POLICY, THREE
from test_mujoco_arm import pytestmark as needs_mujoco
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_workspace_chat import DEMO, agent, isolated_home  # noqa: F401


def test_unavailable_provider_leaves_the_same_advanced_review_usable(page, plugin_site, tmp_path):
    page.set_default_timeout(4000)
    for config in (None, tmp_path / "missing.json"):
        page.goto(plugin_site(llm_config=config))
        page.locator("#workspace").wait_for()
        assert "Chat is unavailable" in page.locator("#workspace").inner_text()
        assert not page.locator("#chat-input").is_visible()
        assert page.locator("#advanced-setup").evaluate("element => element.open")
        assert not page.locator("#review-test").is_enabled()
        select_model_file(page, POLICY)
        page.get_by_label("Attack", exact=True).select_option("sensor-noise")
        page.get_by_role("button", name="Review test").click()
        page.get_by_role("button", name="Approve and run").wait_for()
        assert "sensor-noise" in page.locator("#test-review").inner_text()


def say(page, message):
    page.locator("#chat-input").fill(message)
    with page.expect_response("**/api/workspace/chat") as response:
        page.locator("#send-chat").click()
    turn = response.value.json()
    page.locator("#chat-log").get_by_text(turn["reply"], exact=True).last.wait_for()
    return turn


@needs_mujoco
def test_chat_revises_real_mujoco_proposal_then_explains_only_measured_results(page, plugin_site):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=DEMO))
    page.locator("#workspace").wait_for()
    assert "Scripted demo" in page.locator("#workspace").inner_text()
    assert not page.locator("#simulator").is_visible()
    first = say(page, "Test the three-joint arm in MuJoCo. Have it reach the target.")
    assert "model" in first["reply"] and not page.locator("#approve-test").is_visible()
    assert "robot tests" in say(page, "Who won the game?")["reply"]
    with page.expect_response("**/api/workspace/chat") as ready:
        select_model_file(page, THREE)
    assert "scenario" in ready.value.json()["reply"]
    prior = say(page, "All faults")["proposal"]
    review = page.locator("#test-review")
    review.wait_for()
    assert "faults" in review.inner_text()
    fixed = say(page, "Use worst-of-k instead.")["proposal"]
    assert prior["id"] != fixed["id"]
    assert "worst-of-k" in review.inner_text() and "Wrist 0.75 rad" in review.inner_text()
    assert "sensor-noise" not in review.inner_text()
    with page.expect_response("**/api/approve") as approved:
        page.locator("#approve-test").click()
    assert approved.value.request.post_data_json == {"id": fixed["id"], "digest": fixed["digest"]}
    report = page.get_by_role("link", name="Report", exact=True)
    report.wait_for(timeout=20000)
    readable = page.request.get(report.evaluate("a => a.href")).text()
    assert "Three-joint arm" in readable and "worst-of-k" in readable
    assert page.get_by_role("link", name="Step log").count() == 2
    page.get_by_role("button", name="Replay", exact=True).click()
    page.get_by_label("Compare scenario").select_option("worst-of-k")
    answer = say(page, "How did it do?")["reply"]
    assert "baseline" in answer.lower() and "worst-of-k" in answer
    for name in ("baseline", "worst-of-k"):
        outcome = readable.split(name + " · ")[1].split(" · ")[0]
        assert f"{name} {outcome}" in answer.lower()
    assert not page.locator("#approve-test").is_visible()
    page.locator("#new-run").click()
    page.locator("#chat-input").wait_for()
    assert "worst-of-k" not in say(page, "How did it do?")["reply"]
