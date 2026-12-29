"""An author can inspect and install the examples offered on Add plugin."""
import json
from zipfile import ZipFile

from plugin_page import select_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_sessions import Client, plugin_site  # noqa: F401
from test_plugin_simulators import enable, grid, preset, preview_simulator, simulators  # noqa: F401
from test_plugin_uploads import catalog, visitor  # noqa: F401


def download_example(page, guide, tmp_path, filename):
    with page.expect_download() as download:
        guide.get_by_role("link", name="Download " + filename).click()
    assert download.value.suggested_filename == filename
    path = tmp_path / filename
    download.value.save_as(path)
    guide.get_by_role("button", name="Close").click()
    return path


def test_moderator_can_follow_attack_manifest_and_enable_the_matching_example(page, plugin_site, catalog, tmp_path):
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    page.get_by_role("button", name="Attack manifest").click()
    guide = page.get_by_role("dialog", name="Attack manifest")
    text = guide.inner_text()
    for rule in ("Required", "Optional", "version", "TestPlugin", "observation", "instruction", "scene", "execution",
                 "perceive(observation, query)", "before_step(step, environment)", "on_command(step, command)",
                 "JSON-serializable list or tuple", "one finite Python int or float per command value",
                 "For control-policy", "trigger.at_step", "max_joint_acceleration",
                 "For vla and llm-planner, omit trigger and leave environment_options empty or absent",
                 "realized()", "vulnerability.json", "compatibility check", "bc_policy.npz", "vision.py",
                 "planner.py", "256 steps", "one plan", "5 seconds", "observable change",
                 "observation, execution or scene", "observation, execution or instruction"):
        assert rule in text
    assert guide.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth <= window.innerWidth")
    manifest = json.loads(guide.get_by_label("manifest.json", exact=True).inner_text())
    binding = json.loads(guide.get_by_label("vulnerability.json", exact=True).inner_text())
    assert manifest["name"] == "angle-offset" and manifest["hook"] == "observation"
    assert binding["model_type"] == "control-policy" and binding["test_plugins"] == [{"plugin": "angle-offset"}]
    path = download_example(page, guide, tmp_path, "angle-offset.zip")
    with ZipFile(path) as bundle:
        assert set(bundle.namelist()) == {"manifest.json", "vulnerability.json", "offset.py"}
        assert json.loads(bundle.read("manifest.json")) == manifest
        assert json.loads(bundle.read("vulnerability.json")) == binding
    select_file(page, "Upload attack ZIP", path)
    page.get_by_role("heading", name="Review attack").wait_for()
    assert not list(catalog.iterdir())
    page.get_by_role("button", name="Enable attack").click()
    page.get_by_text("Enabled angle-offset.", exact=True).wait_for()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Attack", exact=True).select_option("angle-offset")


def test_simulator_guide_explains_both_interfaces_and_supplies_a_working_zip(page, plugin_site, simulators, tmp_path):
    page.set_default_timeout(5000)
    page.goto(plugin_site("moderator"))
    page.get_by_role("button", name="Simulator manifest").click()
    guide = page.get_by_role("dialog", name="Simulator manifest")
    text = guide.inner_text()
    for rule in ("Required", "Optional", "module", "class", "OPTIONS", "check_options(options)", "reset()",
                 "observe()", "step(action)", "task_success", "idle_action()", "is_stopped()", "launch_recipe",
                 "time_limits", "hello", "joint-velocity", "end-effector-delta", "ROBOT_TESTBED_PLUGIN_FOLDER",
                 "time_step", "joint-velocity requires joint_count", "end-effector-delta requires action_size",
                 "idle_action defaults to zeros", "options", "trigger_at_step", "task", "action",
                 "joint_positions", "observation.joint_velocities", "end_effector_position",
                 "target-motion requires set_target(target)", "lighting-control requires scale_lighting(scale)",
                 "patch-placement requires place_patch(spec)", "skill-executor requires skill_executor()",
                 "scenes", "ROBOT_TESTBED_SCENE_FILE"):
        assert rule in text
    class_guide = text.partition("Python class interface")[2].partition("Optional settings")[0]
    for field in ("time_step", "joint_count", "action_size", "joint_positions", "joint_velocities", "end_effector_position"):
        assert field in class_guide
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert guide.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientWidth <= window.innerWidth")
    manifest = json.loads(guide.get_by_label("manifest.json", exact=True).inner_text())
    assert manifest["name"] == "grid-world" and manifest["options"] == ["target"]
    path = download_example(page, guide, tmp_path, "grid-world.zip")
    with ZipFile(path) as bundle:
        assert set(bundle.namelist()) == {"manifest.json", "grid_world.py"}
        assert json.loads(bundle.read("manifest.json")) == manifest
    select_file(page, "Upload simulator ZIP", path)
    page.get_by_role("button", name="Enable simulator").click()
    page.get_by_text("Enabled grid-world.", exact=True).wait_for()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Simulator", exact=True).select_option("grid-world")


def test_admin_adds_environment_settings_to_their_installed_simulator(page, plugin_site, simulators, tmp_path):
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site("moderator"))
    page.get_by_label("Upload simulator ZIP").wait_for()
    page.get_by_role("button", name="Simulator manifest").click()
    page.keyboard.press("Escape")
    assert not page.get_by_role("button", name="Environment format").is_visible()
    assert not page.get_by_label("Upload environment file").is_visible()

    base = plugin_site("admin")
    admin = visitor(base)
    enable(admin, preview_simulator(admin, grid())[1])
    page.goto(base)
    page.get_by_role("heading", name="Environment settings").wait_for()
    assert "installed simulator" in page.locator("main").inner_text()
    page.get_by_role("button", name="Environment format").click()
    guide = page.get_by_role("dialog", name="Environment format")
    text = guide.inner_text()
    for rule in ("Required", "64", "100", "grid-world", "options", "target", "JSON"):
        assert rule in text
    shown = json.loads(guide.get_by_label("west.json").inner_text())
    assert shown == {"kind": "environment", "id": "west", "label": "West target",
                     "simulator": "grid-world", "options": {"target": [-1, 0.5]}}
    path = download_example(page, guide, tmp_path, "west.json")
    assert json.loads(path.read_bytes()) == shown
    select_file(page, "Upload environment file", path)
    page.get_by_role("button", name="Enable environment").click()
    page.get_by_text("Enabled West target.", exact=True).wait_for()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("west")


def test_admin_can_install_the_example_task_for_the_matching_environment(page, plugin_site, simulators, tmp_path):
    page.set_default_timeout(5000)
    page.goto(plugin_site("moderator"))
    page.get_by_label("Upload simulator ZIP").wait_for()
    assert not page.get_by_role("button", name="Task format").is_visible()
    base = plugin_site("admin")
    admin = visitor(base)
    enable(admin, preview_simulator(admin, grid())[1])
    west = preset("west", "West target", [-1, 0.5])
    enable(admin, admin.request("/api/plugins/environment", west)[1])
    page.goto(base)
    page.get_by_role("button", name="Task format").click()
    guide = page.get_by_role("dialog", name="Task format")
    for rule in ("Required", "instruction", "initial_conditions", "success", "joint-goal", "tolerance"):
        assert rule in guide.inner_text()
    path = download_example(page, guide, tmp_path, "reach-west.json")
    assert json.loads(path.read_bytes()) == {
        "kind": "task", "id": "reach-west", "label": "Reach west", "simulator": "grid-world",
        "environments": ["west"], "instruction": "reach the target", "initial_conditions": {},
        "success": {"kind": "simulator"}}
    select_file(page, "Upload task file", path)
    page.get_by_role("button", name="Enable task").click()
    page.get_by_text("Enabled Reach west.", exact=True).wait_for()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("west")
    page.get_by_label("Task", exact=True).select_option("reach-west")


def test_author_can_check_model_and_activation_constraints_before_upload(page, plugin_site):
    page.set_default_timeout(5000)
    page.goto(plugin_site("admin"))
    page.get_by_role("button", name="Attack manifest").click()
    guide = page.get_by_role("dialog", name="Attack manifest")
    text = guide.inner_text()
    for requirement in ("control-policy", "vla", "llm-planner", "simulation", "offline", "host’s permissions",
                        "sample inputs", "query", "skip", "scenario", "at_step", "failure_checks"):
        assert requirement in text
    page.keyboard.press("Escape")
    assert page.get_by_role("button", name="Attack manifest").evaluate("el => document.activeElement === el")


def test_uploads_and_guides_stay_aligned_across_tablet_and_desktop_widths(page, plugin_site):
    page.set_default_timeout(5000)
    page.goto(plugin_site("admin"))
    for width in (768, 850, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        for first, second in (("Attack manifest", "Simulator manifest"), ("Environment format", "Task format")):
            left = page.get_by_role("button", name=first).bounding_box()
            right = page.get_by_role("button", name=second).bounding_box()
            assert abs(left["y"] - right["y"]) < 2
            assert left["x"] + left["width"] < right["x"]


def test_missing_scene_example_explains_the_problem_and_keeps_grid_world_available(page, plugin_site, tmp_path):
    page.set_default_timeout(5000)
    page.goto(plugin_site("moderator"))
    page.route("**/api/examples/mujoco-scenes.zip", lambda route: route.fulfill(status=404))
    page.get_by_role("button", name="Simulator manifest").click()
    guide = page.get_by_role("dialog", name="Simulator manifest")
    guide.get_by_role("link", name="Download mujoco-scenes.zip").click()
    guide.get_by_role("status").filter(has_text="mujoco-scenes.zip is unavailable").wait_for()
    path = download_example(page, guide, tmp_path, "grid-world.zip")
    with ZipFile(path) as bundle:
        assert "grid_world.py" in bundle.namelist()


def test_only_reviewers_can_request_the_fixed_examples(plugin_site):
    anonymous = Client(plugin_site("admin"))
    user = visitor(plugin_site())
    for name in ("angle-offset.zip", "grid-world.zip", "mujoco-scenes.zip"):
        assert anonymous.request("/api/examples/" + name)[0] == 401
        assert user.request("/api/examples/" + name)[0] == 403
    reviewer = visitor(plugin_site("admin"))
    for path in ("other.zip", "../plugins.html", "mujoco-scenes.zip?file=start.sh", "grid-world/grid_world.py"):
        assert reviewer.request("/api/examples/" + path)[0] == 404


def test_mujoco_example_installs_under_a_new_name_with_both_scene_choices(page, plugin_site, simulators, tmp_path):
    page.set_default_timeout(5000)
    page.goto(plugin_site("moderator"))
    page.get_by_role("button", name="Simulator manifest").click()
    guide = page.get_by_role("dialog", name="Simulator manifest")
    declaration = json.loads(guide.get_by_label("MuJoCo scene declaration").inner_text())
    assert declaration == {"scenes": [{"id": "long-arm", "label": "Long arm", "file": "long_arm.xml"}]}
    path = download_example(page, guide, tmp_path, "mujoco-scenes.zip")
    with ZipFile(path) as bundle:
        assert set(bundle.namelist()) == {"manifest.json", "start.sh", "mujoco_arm.py", "mujoco_arm.xml", "long_arm.xml"}
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["name"] == "mujoco-scenes"
        assert manifest["scenes"] == declaration["scenes"]
    select_file(page, "Upload simulator ZIP", path)
    page.get_by_role("button", name="Enable simulator").click()
    page.get_by_text("Enabled mujoco-scenes.", exact=True).wait_for()
    page.get_by_role("link", name="Workspace").click()
    page.get_by_label("Simulator", exact=True).select_option("mujoco-scenes")
    environment = page.get_by_label("Environment", exact=True)
    environment.select_option(label="Long arm")
    assert environment.input_value() == "long-arm"
    environment.select_option(label="Default")
    assert environment.input_value() == "default"
