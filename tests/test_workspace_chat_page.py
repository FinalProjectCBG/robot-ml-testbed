"""Real Workspace setup through the browser, with only the chat provider scripted."""
import pytest

from plugin_page import select_model_file
from test_joint_scenes import POLICY, THREE
from test_mujoco_arm import pytestmark as needs_mujoco
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_tasks import prepare, publish_task, task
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
    assert "three-joint" not in page.locator("#chat-input").get_attribute("placeholder")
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
    assert page.locator("#result-model").inner_text().count(fixed["model"]["sha256"][:8]) == 1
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


def test_fallback_keeps_the_chat_choices_in_the_editable_form(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, THREE)
    agent.answer = {"simulator": "mujoco", "environments": ["Three-joint arm"],
                    "instruction": "reach the target", "goal": [1, -0.5, 0.75],
                    "tolerance": 0.03, "attacks": ["worst-of-k"]}
    plan = say(page, "Try worst-of-k in MuJoCo on the three-joint arm with the reach task within 0.03 radians")
    assert plan["proposal"]["task"]["id"] == "@one-run"
    page.get_by_text("Advanced setup", exact=True).click()
    page.locator("#joint-goal-3").wait_for()
    assert page.locator("#test-review").is_visible()
    assert page.locator("#joint-goal-3").input_value() == "0.75"
    page.get_by_text("Advanced setup", exact=True).click()
    agent.status = 400
    assert "Advanced" in say(page, "How can I change the goal?")["reply"]
    page.locator("#joint-goal-3").wait_for()
    assert not page.locator("#test-review").is_visible()
    assert page.locator("#simulator").input_value() == "mujoco"
    assert page.locator("#environment").input_value() == "three-joint-arm"
    assert page.locator("#attack").input_value() == "worst-of-k"
    assert page.locator("#joint-tolerance").input_value() == "0.03"
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.locator("#joint-tolerance").fill("0.08")
    page.locator("#review-test").click()
    page.locator("#test-review").wait_for()
    assert "0.08" in page.locator("#test-review").inner_text()
    assert "worst-of-k" in page.locator("#test-review").inner_text()


@pytest.mark.parametrize("environments", [["Long arm", "Three-joint arm"], ["Three-joint arm", "Long arm"]])
@pytest.mark.parametrize("policy, goal", [(THREE, [1, -0.5, 0.75]), (POLICY, [0.8, -0.25])])
def test_advanced_restores_a_partial_one_run_goal_in_either_arm_order(page, plugin_site, agent, environments, policy, goal):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, policy)
    agent.answer = {"simulator": "mujoco", "environments": environments, "instruction": "reach the target",
                    "goal": goal, "tolerance": 0.03, "attacks": ["worst-of-k"]}
    plan = say(page, f"Try worst-of-k in MuJoCo on {' and '.join(environments)}. "
                     f"Reach the target {goal} within 0.03 radians.")["proposal"]
    assert plan["partial"] and plan["task"]["id"] == "@one-run"
    agent.status = 400
    assert say(page, "Explain the exclusions.")["fallback"]
    page.locator("#advanced-setup[open]").wait_for()
    assert page.get_by_label("Robot instruction").input_value() == "reach the target"
    assert page.get_by_label("Tolerance").input_value() == "0.03"
    assert page.locator("#joint-goals input").count() == len(goal)
    for name, value in zip(["Shoulder", "Elbow", "Wrist"], goal):
        assert page.get_by_label(name + " goal").input_value() == str(value)
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    manual = review.value.json()
    assert manual["partial"] and manual["pairs"] == plan["pairs"]
    page.get_by_role("button", name="Approve and run partial selection").wait_for()


def test_refresh_keeps_the_edited_goal_while_its_environment_is_selected(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, THREE)
    agent.answer = {"simulator": "mujoco", "environments": ["Long arm", "Three-joint arm"],
                    "tasks": ["default"], "instruction": "reach the target", "goal": [1, -0.5, 0.75],
                    "tolerance": 0.03, "attacks": ["worst-of-k"]}
    plan = say(page, "Try worst-of-k in MuJoCo on Long arm and Three-joint arm. Use the simulator task "
                     "and reach the target at [1, -0.5, 0.75] within 0.03 radians.")["proposal"]
    assert plan["partial"] and len(plan["pairs"]) == 4
    page.get_by_text("Advanced setup", exact=True).click()
    page.locator("#attack:enabled option[value=worst-of-k]:checked").wait_for(state="attached")
    with page.expect_response("**/api/attacks"):
        page.get_by_label("Wrist goal").fill("0.45")
    with page.expect_response("**/api/tasks"):
        page.get_by_role("button", name="Refresh choices").click()
    assert page.locator("#joint-goals input").count() == 3
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    selection = review.value.request.post_data_json
    assert selection["tasks"] == ["default"]
    assert selection["one_run_task"]["success"]["goal"] == [1, -0.5, 0.45]
    manual = review.value.json()
    assert manual["partial"] and len(manual["pairs"]) == 4
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Three-joint arm").uncheck()
    assert not page.get_by_label("Wrist goal").is_visible()
    assert page.get_by_label("Shoulder goal").input_value() == ""
    assert page.get_by_role("button", name="Review test").is_disabled()


@pytest.mark.parametrize("names", [["sensor-noise", "sensor-offset"], ["sensor-offset", "sensor-noise"]])
def test_fallback_preserves_named_exclusions_for_partial_review(page, plugin_site, agent, names):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, THREE)
    agent.answer = {"simulator": "mujoco", "environments": ["Three-joint arm"],
                    "tasks": ["default"], "attacks": names, "attack_types": ["Backdoor"]}
    plan = say(page, f"Test {names[0]}, {names[1]} and Backdoor on the default MuJoCo three-joint arm task.")["proposal"]
    assert plan["partial"] and "3 joints" in plan["excluded"]["sensor-offset"]
    approve = page.get_by_role("button", name="Approve and run partial selection")
    approve.wait_for()
    agent.status = 400
    assert say(page, "What does sensor noise do?")["fallback"]
    page.locator("#attack:enabled").wait_for()
    assert not approve.is_visible()
    review = page.get_by_role("button", name="Review test")
    assert review.is_enabled()
    assert page.get_by_label("Attack", exact=True).input_value() == names[0]
    assert page.get_by_label("Backdoor (unavailable)").is_checked()
    with page.expect_response("**/api/attacks"):
        page.get_by_role("button", name="Refresh choices").click()
    with page.expect_response("**/api/propose") as response:
        review.click()
    manual = response.value.json()
    assert manual["selectors"] == {"attacks": names, "attack_types": ["backdoor"]}
    assert manual["partial"] and manual["scenarios"] == ["sensor-noise"]
    assert manual["excluded"] == plan["excluded"]
    approve.wait_for()
    assert "3 joints" in page.locator("#review-excluded").inner_text()


def test_advanced_retains_an_excluded_chat_group_through_partial_approval(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "mock-sim", "tasks": ["default"], "attacks": ["sensor-noise"],
                    "attack_types": ["Backdoor"]}
    plan = say(page, "Test sensor noise and Backdoor on the default mock-sim task.")["proposal"]
    assert plan["partial"] and "verified reference" in plan["excluded"]["backdoor-trigger"]
    page.get_by_text("Advanced setup", exact=True).click()
    page.locator("#attack:enabled option[value=sensor-noise]:checked").wait_for(state="attached")
    assert page.get_by_label("Backdoor (unavailable)").is_checked()
    with page.expect_response("**/api/propose") as review:
        page.locator("#review-test").click()
    manual = review.value.json()
    assert manual["selectors"] == {"attacks": ["sensor-noise"], "attack_types": ["backdoor"]}
    assert manual["partial"] and manual["excluded"] == plan["excluded"]
    assert "backdoor-trigger" in page.locator("#review-excluded").inner_text()
    with page.expect_response("**/api/approve") as approved:
        page.get_by_role("button", name="Approve and run partial selection").click()
    assert approved.value.request.post_data_json == {"id": manual["id"], "digest": manual["digest"], "partial": True}
    page.get_by_role("link", name="Report", exact=True).wait_for(timeout=20000)


def test_advanced_keeps_an_explicit_task_excluded_in_every_selected_environment(page, plugin_site, agent, simulators):
    admin = visitor(plugin_site("admin"))
    prepare(admin)
    publish_task(admin, task())
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "grid-world", "environments": ["Default"],
                    "tasks": ["default", "Reach the mark"], "attacks": ["sensor-noise"]}
    plan = say(page, "Test sensor noise on grid-world Default with the simulator task and Reach the mark.")["proposal"]
    assert plan["partial"] and len(plan["pairs"]) == 2
    page.get_by_text("Advanced setup", exact=True).click()
    page.locator("#attack:enabled option[value=sensor-noise]:checked").wait_for(state="attached")
    with page.expect_response("**/api/propose") as review:
        page.locator("#review-test").click()
    assert review.value.request.post_data_json["tasks"] == ["default", "reach"]
    manual = review.value.json()
    assert manual["partial"] and manual["pairs"][1]["reason"] == plan["pairs"][1]["reason"]
    page.get_by_role("button", name="Approve and run partial selection").wait_for()
    agent.answer = {"environments": ["East target"]}
    fixed = say(page, "Use East target instead.")["proposal"]
    assert not fixed["partial"] and len(fixed["pairs"]) == 2


def test_advanced_does_not_reinstate_named_tasks_replaced_by_a_one_run_task(page, plugin_site, agent, simulators):
    publish_task(visitor(plugin_site("admin")), task(simulator="mock-sim", environments=["default"]))
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "mock-sim", "tasks": ["default", "Reach the mark"], "attacks": ["sensor-noise"]}
    plan = say(page, "Test noise on both mock-sim's own task and Reach the mark.")["proposal"]
    assert len(plan["pairs"]) == 2
    page.locator("#extra-tasks input[value=reach]:checked").wait_for(state="attached")
    agent.answer = {"clear": ["tasks"], "instruction": "touch the spot", "goal": [1, -.5], "tolerance": .1}
    custom = say(page, "Replace both tasks with touching the spot at 1, -0.5 within 0.1 radians.")["proposal"]
    assert len(custom["pairs"]) == 1 and custom["task"]["id"] == "@one-run"
    page.get_by_text("Advanced setup", exact=True).click()
    with page.expect_response("**/api/propose") as review:
        page.locator("#review-test").click()
    assert "tasks" not in review.value.request.post_data_json
    assert len(review.value.json()["pairs"]) == 1


def test_advanced_requires_revision_of_an_incompatible_chat_simulator(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY.with_name("perception_policy.npz"))
    agent.answer = {"simulator": "mujoco", "environments": ["Long arm"], "tasks": ["default"],
                    "attacks": ["sensor-noise"]}
    blocked = say(page, "Try the camera policy under sensor noise on MuJoCo's Long arm and its default task.")
    assert not blocked["proposal"] and "camera" in blocked["reply"]
    page.get_by_text("Advanced setup", exact=True).click()
    simulator = page.locator("#simulator:enabled")
    assert simulator.input_value() == "mujoco"
    assert page.locator("#review-test").is_disabled()
    simulator.select_option("mock-sim")
    with page.expect_response("**/api/propose") as review:
        page.locator("#review-test").click()
    assert review.value.json()["scenarios"] == ["sensor-noise"]


def test_stopping_a_slow_correction_cannot_restore_the_old_or_late_proposal(page, plugin_site, agent):
    import threading

    page.set_default_timeout(5000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "mock-sim", "tasks": ["default"], "attacks": ["sensor-noise"]}
    say(page, "Test noise on mock-sim's reach task")
    page.locator("#test-review").wait_for()
    started, resume = threading.Event(), threading.Event()

    def delayed():
        started.set()
        resume.wait(6)
        return {"attacks": ["worst-of-k"]}

    agent.answer = delayed
    try:
        page.locator("#chat-input").fill("Use worst-of-k instead")
        page.locator("#send-chat").click()
        assert started.wait(2)
        assert not page.locator("#approve-test").is_enabled()
        with page.expect_response("**/api/workspace/chat"):
            page.get_by_role("button", name="Stop reply").click()
        page.locator("#test-review").wait_for(state="hidden")
        with page.expect_response("**/api/workspace/chat") as late:
            resume.set()
        assert late.value.status == 409
        assert not page.locator("#approve-test").is_visible()
    finally:
        resume.set()


def test_advanced_requires_new_values_after_an_incompatible_chat_goal(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "mujoco", "environments": ["Default"], "instruction": "reach the target",
                    "goal": [1, -0.5, 0.75], "tolerance": 0.1, "attacks": ["sensor-noise"]}
    turn = say(page, "Use MuJoCo default, reach [1, -0.5, 0.75] within 0.1, and test noise")
    assert not turn["proposal"] and "2 joints" in turn["reply"]
    page.get_by_text("Advanced setup", exact=True).click()
    shoulder = page.get_by_label("Shoulder goal")
    shoulder.wait_for()
    assert shoulder.input_value() == "" and page.get_by_label("Elbow goal").input_value() == ""
    assert not page.locator("#review-test").is_enabled()
    shoulder.fill("0.8")
    assert not page.locator("#review-test").is_enabled()
    page.get_by_label("Elbow goal").fill("-0.25")
    page.locator("#review-test").click()
    page.locator("#test-review").wait_for()
    assert "0.8, -0.25" in page.locator("#test-review").inner_text()
