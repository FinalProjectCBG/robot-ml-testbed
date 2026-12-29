"""Workspace setup and approval in a real browser on a phone-sized screen."""
from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401


def test_one_run_task_waits_for_the_uploaded_models_simulators(page, plugin_site):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(), wait_until="networkidle")
    delayed = []
    page.route("**/api/simulators", lambda route: delayed.append(route), times=1)
    with page.expect_request("**/api/simulators"):
        select_model_file(page, POLICY)
    custom = page.get_by_label("Use a one-run task")
    assert custom.is_disabled()
    delayed.pop().continue_()
    custom.check()
    page.get_by_label("Robot instruction").wait_for()
    assert custom.is_checked()


def test_one_run_form_shows_measured_goal_and_invalidates_review_on_edit(page, plugin_site):
    page.set_default_timeout(3000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Use a one-run task").check()
    button = page.get_by_role("button", name="Review test")
    assert button.is_disabled()
    page.get_by_label("Robot instruction").fill("touch the marked spot")
    page.get_by_label("Joint 1 goal").fill("1")
    page.get_by_label("Joint 2 goal").fill("-0.5")
    tolerance = page.get_by_label("Tolerance")
    tolerance.fill("0.5")
    page.get_by_label("Attack", exact=True).select_option("sensor-noise")
    button.click()
    review = page.locator("#test-review")
    review.get_by_text("touch the marked spot", exact=False).first.wait_for()
    assert "within 0.5 rad" in review.inner_text()
    tolerance.fill("0.00000001")
    assert not review.is_visible()
    button.click()
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_text("touch the marked spot", exact=False).first.wait_for()
    assert results.get_by_role("cell", name="Task missed").count() == 2
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_advanced_keeps_comparisons_visible_when_camera_inputs_become_unavailable(page, plugin_site):
    from test_workspace_references import camera_reference

    page.set_default_timeout(6000)
    page.goto(plugin_site(model_catalog={"models": [], "references": [camera_reference()]}))
    select_model_file(page, POLICY)
    page.get_by_label("Attack", exact=True).select_option("backdoor-trigger")
    page.get_by_text("Add attacks", exact=True).click()
    page.get_by_role("checkbox", name="sensor-noise", exact=True).check()
    assert page.get_by_label("Clean reference").input_value() == "Camera"
    with page.expect_response("**/api/attacks") as choices:
        page.get_by_label("Simulator", exact=True).select_option("mujoco")
    assert choices.value.status == 200
    page.locator("#attack:enabled").wait_for()
    assert not page.get_by_label("Clean reference").is_visible()
    with page.expect_response("**/api/propose") as review:
        page.get_by_role("button", name="Review test").click()
    plan = review.value.json()
    assert plan["partial"] and plan["scenarios"] == ["sensor-noise"]
    assert plan["excluded"] == {"backdoor-trigger": "No compatible verified reference is available for this model."}
    page.get_by_role("button", name="Approve and run partial selection").wait_for()
    page.get_by_label("Simulator", exact=True).select_option("mock-sim")
    page.locator("#attack:enabled").wait_for()
    assert page.get_by_label("Clean reference").input_value() == "Camera"
    with page.expect_response("**/api/propose") as restored:
        page.get_by_role("button", name="Review test").click()
    plan = restored.value.json()
    assert not plan["partial"] and plan["scenarios"] == ["backdoor-trigger", "sensor-noise"]
    assert plan["reference"]["name"] == "Camera"


def test_advanced_requires_a_new_reference_choice_when_the_only_alternative_differs(page, plugin_site):
    from test_workspace_references import BACKDOOR, camera_reference, two_clean_models

    clean = two_clean_models()["references"][0]
    pairings = [clean, camera_reference(clean["for_sha256"])]
    page.set_default_timeout(6000)
    page.goto(plugin_site(model_catalog={"models": [], "references": pairings}))
    select_model_file(page, BACKDOOR)
    reference = page.get_by_label("Clean reference")
    reference.select_option("Camera")
    page.get_by_label("Attack", exact=True).select_option("backdoor-trigger")
    page.get_by_label("Simulator", exact=True).select_option("mujoco")
    page.locator("#attack:enabled").wait_for()
    review = page.get_by_role("button", name="Review test")
    assert reference.input_value() != "Clean reach" and review.is_disabled()
    reference.select_option("Clean reach")
    with page.expect_response("**/api/propose") as response:
        review.click()
    assert response.value.json()["reference"]["name"] == "Clean reach"


def test_choose_a_verified_reference_then_review_and_read_the_comparison(page, plugin_site):
    from test_workspace_references import BACKDOOR, two_clean_models

    page.set_default_timeout(3500)
    page.goto(plugin_site(model_catalog=two_clean_models()))
    select_model_file(page, BACKDOOR)
    reference = page.get_by_label("Clean reference")
    reference.select_option(label="Language policy")
    page.get_by_label("Attack", exact=True).select_option("backdoor-trigger")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.get_by_text("Language policy", exact=False).first.wait_for()
    assert "0.1" in review.inner_text() and "53e2f7a44ac3" in review.inner_text()
    reference.select_option(label="Clean reach")
    assert not review.is_visible()
    page.get_by_role("button", name="Review test").click()
    review.get_by_text("Clean reach", exact=False).first.wait_for()
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_text("Clean reach", exact=False).first.wait_for()
    assert "Maximum reference deviation" in results.inner_text()
    select_model_file(page, POLICY)
    page.locator("#exclusions summary").click()
    page.locator("#attack-exclusions").get_by_text("No compatible verified reference", exact=False).first.wait_for()
    assert not reference.is_visible()
