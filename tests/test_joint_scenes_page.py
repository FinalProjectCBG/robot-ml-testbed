"""Real headless MuJoCo in the Workspace controls, results and replay."""
from plugin_page import select_model_file
from test_joint_scenes import POLICY, THREE
from test_mujoco_arm import pytestmark as needs_mujoco
from test_named_models import catalog  # noqa: F401
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401


def select_arm(page, policy, scene):
    select_model_file(page, policy)
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.get_by_label("Environment", exact=True).select_option(label=scene)
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")


@needs_mujoco
def test_native_goal_needs_no_angles_for_either_arm(page, plugin_site):
    page.set_default_timeout(6000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site())
    for policy, scene in ((POLICY, "Default"), (THREE, "Three-joint arm")):
        select_arm(page, policy, scene)
        task = page.get_by_label("Task", exact=True)
        assert "Reach the target" in task.locator("option:checked").inner_text()
        assert not page.get_by_label("Tolerance").is_visible()
        page.get_by_role("button", name="Review test").click()
        review = page.locator("#test-review")
        review.wait_for()
        assert "Shoulder" in review.inner_text() and "Elbow" in review.inner_text()
        assert ("Wrist" in review.inner_text()) == (policy == THREE)
        page.get_by_role("button", name="Approve and run").click()
        results = page.locator("#test-results")
        results.get_by_text(scene, exact=True).first.wait_for()
        sync_api.expect(results.get_by_role("cell", name="Task met")).to_have_count(2)
        assert ("Wrist" in results.inner_text()) == (policy == THREE)
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


@needs_mujoco
def test_custom_joint_goal_follows_the_scene_and_never_truncates_a_review(page, plugin_site):
    page.set_default_timeout(6000)
    page.goto(plugin_site())
    select_arm(page, THREE, "Three-joint arm")
    page.get_by_label("Use a one-run task").check()
    assert page.get_by_label("Robot instruction").input_value() == "reach the target"
    assert page.get_by_text("Advanced joint goal").is_visible()
    for name, value in [("Shoulder", "1"), ("Elbow", "-0.5"), ("Wrist", "-0.5")]:
        page.get_by_label(name + " goal").fill(value)
    page.get_by_label("Tolerance").fill("0.05")
    review = page.get_by_role("button", name="Review test")
    review.click()
    preview = page.locator("#test-review")
    preview.wait_for()
    assert "Wrist -0.5 rad" in preview.inner_text()
    scene = page.get_by_label("Environment", exact=True)
    scene.select_option("default")
    assert not preview.is_visible()
    page.get_by_text("Default needs 2 joints", exact=False).first.wait_for()
    assert not page.get_by_label("Wrist goal").is_visible()
    assert not page.get_by_label("Shoulder goal").input_value()
    scene.select_option("three-joint-arm")
    for name, value in [("Shoulder", "1"), ("Elbow", "-0.5"), ("Wrist", "-0.5")]:
        page.get_by_label(name + " goal").fill(value)
    page.get_by_label("Tolerance").fill("0.05")
    review.click()
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    sync_api.expect(results.get_by_role("cell", name="Task missed")).to_have_count(2)
    assert "Wrist -0.5 rad" in results.inner_text()


@needs_mujoco
def test_three_link_viewer_plays_both_poses_for_the_recorded_steps(page, plugin_site):
    page.set_default_timeout(10000)
    page.goto(plugin_site())
    select_arm(page, THREE, "Three-joint arm")
    page.get_by_role("button", name="Review test").click()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_role("button", name="Replay", exact=True).click()
    player = page.locator("robot-replay")
    canvas = player.locator("canvas")
    canvas.wait_for()
    assert "3-link arm" in canvas.get_attribute("aria-label")
    player.get_by_role("slider", name="Recorded step").press("End")
    assert "1.00, -0.50, 0.75 rad" in player.locator("[data-side=clean]").inner_text()
    assert "Model saw" in player.inner_text()
    assert "3D unavailable" not in player.inner_text()


def test_joint_layout_in_a_scene_zip_is_checked_before_transfer(page, plugin_site, simulators):
    from test_plugin_scenes import WEST, worlds
    from test_plugin_uploads import archive, changed
    from test_plugin_zip_page import choose, sent_zips

    page.set_default_timeout(4000)
    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    layout = {"joint_names": ["Arm", "Wrist", "Hand"], "joint_target": [1, -.5, 0]}
    for invalid in ({"joint_names": ["A", "a"]}, {"joint_count": True}, dict(layout, joint_count=2),
                    dict(layout, joint_target=[0, 0]), {"joint_target": []}):
        choose(page, "simulator", archive(changed(worlds([WEST]), **invalid)))
        assert not sent
        choose(page, "simulator", archive(worlds([dict(WEST, **invalid)])))
        assert not sent
    choose(page, "simulator", archive(changed(worlds([WEST]), joint_count=2, task_instruction=False)))
    assert not sent
    choose(page, "simulator", archive(worlds([dict(WEST, **layout)])))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1


def test_joint_names_with_distinct_dotless_i_reach_review(page, plugin_site, simulators):
    from test_plugin_scenes import WEST, worlds
    from test_plugin_simulators import preview_simulator
    from test_plugin_uploads import archive, visitor
    from test_plugin_zip_page import choose, sent_zips

    url = plugin_site("moderator")
    files = worlds([dict(WEST, joint_names=["I", "ı"])])
    assert preview_simulator(visitor(url), files)[0] == 200
    page.goto(url)
    sent = sent_zips(page)
    choose(page, "simulator", archive(files))
    assert len(sent) == 1, page.locator("#feedback").inner_text()
    page.get_by_role("button", name="Enable simulator").wait_for()


@needs_mujoco
def test_three_joint_sensor_group_reviews_only_compatible_attacks_and_shows_tip_projection(page, plugin_site):
    page.set_default_timeout(10000)
    page.goto(plugin_site())
    select_model_file(page, THREE)
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.get_by_label("Environment", exact=True).select_option("three-joint-arm")
    page.get_by_role("checkbox", name="Sensor manipulation (1)").check()
    page.get_by_role("button", name="Review test").click()
    proposed = page.locator("#review-scenarios")
    proposed.wait_for()
    assert "worst-of-k" in proposed.inner_text() and "sensor-offset" not in proposed.inner_text()
    assert page.get_by_text("Excluded scenarios (1)", exact=True).is_visible()
    assert "3 joints" in page.locator("#review-excluded").inner_text()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_role("button", name="Replay", exact=True).click()
    player = page.locator("robot-replay")
    player.locator("canvas").wait_for()
    assert "tip projection" in player.inner_text()


def test_simulator_scored_models_do_not_ask_for_joint_goals(page, plugin_site, catalog):
    page.set_default_timeout(6000)
    page.goto(plugin_site(model_catalog=catalog))
    for index in (0, 1):
        page.get_by_label("Model", exact=True).select_option(index=index)
        page.get_by_label("Simulator", exact=True).select_option("libero")
        page.locator("#task:enabled").wait_for()
        assert not page.get_by_label("Use a one-run task").is_visible()
        assert not page.locator("#joint-goals input").count()
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("mock-sim")
    page.get_by_label("Use a one-run task").check()
    assert page.get_by_label("Joint 2 goal").is_visible()
