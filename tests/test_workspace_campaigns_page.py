"""Real Workspace controls for campaigns and their per-combination evidence."""
import pytest

from plugin_page import select_model_file
from test_joint_scenes import POLICY, THREE
from test_mujoco_arm import pytestmark as needs_mujoco
from test_named_models import catalog  # noqa: F401
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_uploads import catalog as attacks  # noqa: F401
from test_workspace_chat import agent, isolated_home  # noqa: F401
from test_workspace_chat_page import say


@needs_mujoco
def test_one_approval_compares_two_arms_and_explains_both_skips(page, plugin_site):
    page.set_default_timeout(8000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    select_model_file(page, THREE)
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="bc_policy.npz").check()
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Three-joint arm").check()
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    text = review.inner_text()
    assert "2 ready · 2 skipped" in text and "Wrist 0.75 rad" in text
    assert "needs 2 joints" in text and "needs 3 joints" in text
    assert "bc_policy.npz" in text and "three_joint_policy.npz" in text
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    with page.expect_response("**/api/approve") as approved:
        review.get_by_role("button", name="Approve and run partial selection").click()
    assert approved.value.request.post_data_json["partial"] is True
    view = page.locator("#test-results")
    view.get_by_text("2 complete · 2 skipped", exact=True).wait_for(timeout=15000)
    rows = view.get_by_role("article")
    assert rows.count() == 4
    for index, name in enumerate(["three_joint_policy.npz", "three_joint_policy.npz", "bc_policy.npz", "bc_policy.npz"]):
        row = rows.nth(index)
        assert name in row.inner_text()
        if index in (0, 3):
            assert "Skipped" in row.inner_text() and not row.get_by_role("link").count()
            continue
        assert row.get_by_role("link", name="Step log").count() == 2
        assert row.get_by_role("button", name="Replay").is_visible()
        url = row.get_by_role("link", name="Report").evaluate("a => a.href")
        assert name in page.request.get(url).text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


@needs_mujoco
def test_advanced_offers_a_simulator_that_only_one_selected_model_can_use(page, plugin_site):
    page.set_default_timeout(6000)
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    select_model_file(page, POLICY.with_name("perception_policy.npz"))
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="bc_policy.npz").check()
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.get_by_text("1 ready · 1 skipped", exact=True).wait_for()
    skipped, ready = review.get_by_role("article").all()
    assert "perception_policy.npz" in skipped.inner_text() and "camera" in skipped.inner_text()
    assert "bc_policy.npz" in ready.inner_text() and "sensor-noise" in ready.inner_text()
    review.get_by_role("button", name="Approve and run partial selection").click()
    results = page.locator("#test-results")
    results.get_by_text("1 complete · 1 skipped", exact=True).wait_for(timeout=15000)
    assert results.get_by_role("link", name="Report").count() == 1


def test_users_can_pair_models_with_tasks_and_revise_the_pairings(page, plugin_site, simulators):
    from test_plugin_campaigns import arm_tasks

    arm_tasks(visitor(plugin_site("admin")))
    page.set_default_timeout(6000)
    page.goto(plugin_site())
    select_model_file(page, POLICY.with_name("bc_policy_poisoned.npz"))
    select_model_file(page, POLICY)
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="bc_policy_poisoned.npz").check()
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Slow acceleration").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Return home").check()
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    review = page.get_by_role("button", name="Review test")
    preview = page.locator("#test-review")
    review.click()
    preview.get_by_text("6 ready · 2 skipped", exact=True).wait_for()
    page.get_by_label("Pair models with tasks").check()
    assert not preview.is_visible()
    pairings = page.locator("#pairings")
    pairings.get_by_label("bc_policy.npz · Return home").uncheck()
    pairings.get_by_label("bc_policy_poisoned.npz · Reach the mark").uncheck()
    with page.expect_response("**/api/propose") as response:
        review.click()
    data = response.value.request.post_data_json
    a, b = data["models"]
    assert data["pairings"] == [{"model": a, "task": "reach"}, {"model": b, "task": "home"}]
    preview.get_by_text("3 ready · 1 skipped", exact=True).wait_for()
    pairings.get_by_label("bc_policy.npz · Reach the mark").uncheck()
    assert not preview.is_visible() and review.is_disabled()
    assert "each model and task" in pairings.inner_text()
    pairings.get_by_label("bc_policy.npz · Reach the mark").check()
    review.click()
    page.get_by_role("button", name="Approve and run partial selection").click()
    results = page.locator("#test-results")
    results.get_by_text("3 complete · 1 skipped", exact=True).wait_for()
    assert results.get_by_role("link", name="Report").count() == 3
    assert results.get_by_role("link", name="Step log").count() == 6


def test_mixed_model_types_offer_both_choices_and_show_exact_work_per_model(
        page, plugin_site, catalog, tmp_path, monkeypatch):
    from test_model_types_as_processes import stub_scene

    stub_scene(tmp_path, monkeypatch)
    page.set_default_timeout(7000)
    page.goto(plugin_site(model_catalog=catalog), wait_until="networkidle")
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="Vision · VLA · local").check()
    page.get_by_label("Simulator", exact=True).select_option("stub-scene")
    page.get_by_label("Attack", exact=True).select_option("camera-noise")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="jailbreak", exact=True).check()
    page.get_by_role("button", name="Review test").click()
    preview = page.locator("#test-review")
    preview.wait_for()
    planner, vision = preview.get_by_role("article").all()
    assert "Plan · LLM planner" in planner.inner_text() and "Vision · VLA" in vision.inner_text()
    assert "Clean baseline + jailbreak, jailbreak-control" in planner.inner_text()
    assert "camera-noise · Requires a vla model." in planner.inner_text()
    assert "Clean baseline + camera-noise" in vision.inner_text()
    assert "jailbreak · Requires a llm-planner model." in vision.inner_text()
    assert "1 attack · 1 fault · 1 control" in preview.inner_text()
    assert str(tmp_path) not in page.content()
    preview.get_by_role("button", name="Approve and run partial selection").click()
    view = page.locator("#test-results")
    view.get_by_text("2 complete", exact=True).wait_for()
    planner, vision = view.get_by_role("article").all()
    assert "Planner control" in planner.inner_text() and "Planner control" not in vision.inner_text()
    assert vision.get_by_role("cell", name="camera-noise").count() == 1
    assert planner.get_by_role("cell", name="camera-noise").count() == 0


def test_each_models_version_settings_and_verified_reference_are_inspectable(page, plugin_site):
    from test_workspace_references import BACKDOOR, two_clean_models
    from test_plugin_models import SHA

    page.set_default_timeout(6500)
    page.goto(plugin_site(model_catalog=two_clean_models()))
    select_model_file(page, BACKDOOR)
    select_model_file(page, POLICY)
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="bc_policy_backdoored.npz").check()
    page.get_by_label("Clean reference for bc_policy_backdoored.npz").select_option("Language policy")
    page.get_by_label("Attack", exact=True).select_option("backdoor-trigger")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="sensor-noise", exact=True).check()
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    clean, backdoor = review.get_by_role("article").all()
    assert "Language policy" not in clean.inner_text() and "Language policy" in backdoor.inner_text()
    assert "verified reference" in clean.inner_text()
    review.get_by_text("Model settings", exact=True).click()
    versions = review.locator("#model-settings").inner_text()
    assert SHA in versions and "bc_policy.npz" in versions
    assert two_clean_models()["references"][0]["for_sha256"] in versions
    assert "bc_policy_backdoored.npz" in versions and versions.count("Position range") == 2
    assert not review.locator("#review-hash").inner_text()
    assert not review.locator("#review-limits").inner_text()
    review.get_by_role("button", name="Approve and run partial selection").click()
    results = page.locator("#test-results")
    results.get_by_text("2 complete", exact=True).wait_for()
    first, second = results.get_by_role("article").all()
    assert "Language policy" not in first.inner_text() and "Language policy" in second.inner_text()
    assert "Maximum reference deviation" in second.inner_text()


def test_switching_simulators_keeps_the_other_models_verified_choice(page, plugin_site):
    from test_workspace_references import BACKDOOR, two_clean_models

    page.set_default_timeout(6000)
    page.goto(plugin_site(model_catalog=two_clean_models()))
    select_model_file(page, BACKDOOR)
    select_model_file(page, POLICY)
    page.get_by_text("Add models", exact=True).click()
    page.get_by_role("checkbox", name="bc_policy_backdoored.npz").check()
    reference = page.get_by_label("Clean reference for bc_policy_backdoored.npz")
    reference.select_option("Language policy")
    page.get_by_label("Attack", exact=True).select_option("backdoor-trigger")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="sensor-noise", exact=True).check()
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.locator("#attack:enabled").wait_for()
    assert reference.input_value() == "Language policy"
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    plan = review.value.json()
    first, second = plan["pairs"]
    assert plan["partial"] and first["scenarios"] == ["sensor-noise"]
    assert "verified reference" in first["excluded"]["backdoor-trigger"]
    assert second["reference"]["name"] == "Language policy"
    assert second["scenarios"] == ["backdoor-trigger", "sensor-noise"]


@pytest.mark.parametrize("models", [["Vision", POLICY.name], [POLICY.name, "Vision"]])
def test_advanced_preserves_the_policy_goal_in_a_mixed_campaign(page, plugin_site, catalog, agent, models):
    page.set_default_timeout(6000)
    page.goto(plugin_site(model_catalog=catalog, llm_config=agent.config), wait_until="networkidle")
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"models": models, "simulator": "mock-sim", "environments": ["default"],
                    "instruction": "Touch the blue mark", "goal": [.2, .3], "tolerance": .04,
                    "attacks": ["sensor-noise"]}
    turn = say(page, "Test Vision and bc_policy.npz in mock-sim with sensor noise. "
                     "Touch the blue mark at 0.2, 0.3 radians within 0.04.")
    assert turn["proposal"] and turn["proposal"]["partial"], turn["reply"]
    page.get_by_text("Advanced setup", exact=True).click()
    page.locator("#attack:enabled option[value=sensor-noise]:checked").wait_for(state="attached")
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    assert review.value.status == 200
    plan = review.value.json()
    assert plan["partial"] and plan["model"]["name"] == POLICY.name
    assert plan["task"] and plan["task"]["instruction"] == "Touch the blue mark"
    assert plan["task"]["success"] == {"kind": "joint-goal", "goal": [.2, .3], "tolerance": .04}
    assert plan["pairs"] == turn["proposal"]["pairs"]
    assert page.get_by_label("Use a one-run task").is_checked()


def test_server_preview_and_manual_edits_share_one_approval_panel(page, plugin_site, agent):
    page.set_default_timeout(6000)
    page.goto(plugin_site(llm_config=agent.config))
    with page.expect_response("**/api/workspace/chat"):
        select_model_file(page, POLICY)
    agent.answer = {"simulator": "mock-sim", "tasks": ["default"], "attacks": ["sensor-noise"]}
    first = say(page, "Use the default mock-sim task with sensor noise")["proposal"]
    preview = page.locator("#test-review")
    preview.wait_for()
    assert preview.is_visible() and "Clean baseline + sensor-noise" in preview.inner_text()
    agent.answer = {"intent": "cancel"}
    assert not say(page, "Cancel this proposal")["proposal"]
    assert not preview.is_visible()
    agent.answer = {"intent": "repeat"}
    repeated = say(page, "Review those choices again")["proposal"]
    assert repeated["id"] != first["id"]
    preview.wait_for()
    page.get_by_text("Advanced setup", exact=True).click()
    with page.expect_response("**/api/campaign/discard") as discard:
        page.get_by_label("Attack", exact=True).select_option("sensor-offset")
    assert discard.value.request.post_data_json == {"id": repeated["id"]}
    assert not preview.is_visible()
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    manual = review.value.json()
    assert manual["scenarios"] == ["sensor-offset"]
    with page.expect_response("**/api/approve") as approved:
        preview.get_by_role("button", name="Approve and run").click()
    assert approved.value.request.post_data_json == {"id": manual["id"], "digest": manual["digest"]}
    page.locator("#test-results").get_by_role("cell", name="sensor-offset").wait_for()


def test_edit_or_cancel_discards_only_that_review_at_the_server(page, plugin_site):
    page.set_default_timeout(5000)
    origin = plugin_site()
    page.goto(origin)
    select_model_file(page, POLICY)

    def review():
        with page.expect_response("**/api/propose") as response:
            page.get_by_role("button", name="Review test").click()
        page.locator("#approve-test").wait_for()
        proposal = response.value.json()
        return {"id": proposal["id"], "digest": proposal["digest"]}

    def status(path, body):
        profile = page.request.get(origin + "/api/session").json()
        headers = {"Origin": origin, "X-CSRF-Token": profile["csrf"]}
        return page.request.post(origin + "/api/" + path, data=body, headers=headers).status

    old = review()
    with page.expect_response("**/api/campaign/discard"):
        page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    assert status("approve", old) == 409
    current = review()
    with page.expect_response("**/api/campaign/discard"):
        page.get_by_role("button", name="Cancel proposal").click()
    assert not page.locator("#test-review").is_visible()
    assert status("approve", current) == 409
    review()
    assert status("campaign/discard", {"id": old["id"]}) == 200
    page.get_by_role("button", name="Approve and run").click()
    page.locator("#test-results").get_by_role("cell", name="sensor-noise").wait_for()


def test_reselect_a_partial_attack_and_review_its_coverage_after_refresh(page, plugin_site, simulators, attacks):
    from test_plugin_campaigns import arm_tasks
    from test_plugin_simulators import enable
    from test_plugin_uploads import archive, changed, joint_files, preview

    admin = visitor(plugin_site("admin"))
    arm_tasks(admin)
    files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [1, -.5]}})
    enable(admin, preview(admin, archive(files))[1])
    page.set_default_timeout(8000)
    page.goto(plugin_site(), wait_until="networkidle")
    select_model_file(page, POLICY)
    page.get_by_label("Task", exact=True).select_option("reach")
    attack = page.get_by_label("Attack", exact=True)
    attack.select_option("joint-drift")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Return home").check()
    page.locator("#attack-conflict").wait_for()
    review = page.get_by_role("button", name="Review test")
    assert review.is_disabled()
    attack.select_option("joint-drift")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="sensor-noise").check()
    with page.expect_response("**/api/attacks"):
        page.get_by_role("button", name="Refresh choices").click()
    page.locator("#attack:enabled").wait_for()
    assert review.is_enabled() and attack.input_value() == "joint-drift"
    review.click()
    panel = page.locator("#test-review")
    panel.wait_for()
    reach, home = panel.get_by_role("article").all()
    assert "joint-drift" not in page.locator("#review-scenarios").inner_text()
    assert "Clean baseline + joint-drift, sensor-noise" in reach.inner_text()
    assert "Clean baseline + sensor-noise" in home.inner_text() and "joint-drift · Attack settings conflict" in home.inner_text()
    assert panel.get_by_role("button", name="Approve and run partial selection").is_visible()
