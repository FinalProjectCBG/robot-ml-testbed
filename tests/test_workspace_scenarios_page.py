"""Review and run explicit scenario names, groups and inclusive selections in Workspace."""
from test_named_models import catalog as models  # noqa: F401
from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401


def test_group_only_and_mixed_requests_show_exact_work_and_separate_outcomes(page, plugin_site):
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    review = page.get_by_role("button", name="Review test")
    page.locator("#review-test:enabled").wait_for()
    group = page.get_by_role("checkbox", name="Sensor manipulation")
    group.check()
    attack = page.get_by_label("Attack", exact=True)
    assert attack.input_value() == ""
    review.click()
    proposal = page.locator("#test-review")
    proposal.wait_for()
    assert "Sensor manipulation" in proposal.inner_text() and "2 attacks" in proposal.inner_text()
    assert "sensor-offset, worst-of-k" in proposal.inner_text()
    group.uncheck()
    assert not proposal.is_visible() and review.is_disabled()
    attack.select_option("sensor-noise")
    group.check()
    page.get_by_role("button", name="Refresh choices").click()
    page.locator("#review-test:enabled").wait_for()
    assert group.is_checked() and attack.input_value() == "sensor-noise"
    review.click()
    proposal.wait_for()
    assert "2 attacks" in proposal.inner_text() and "1 fault" in proposal.inner_text()
    assert "Sensor manipulation" in proposal.inner_text() and "sensor-noise" in proposal.inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_role("link", name="Report").wait_for()
    assert results.get_by_role("link", name="Step log").count() == 4
    assert "Sensor manipulation" in results.get_by_role("row").filter(has_text="worst-of-k").inner_text()
    assert "Fault" in results.get_by_role("row").filter(has_text="sensor-noise").inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")


def test_switch_between_all_attacks_faults_and_combined_scope_before_approval(page, plugin_site):
    page.set_default_timeout(5000)
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_role("checkbox", name="All compatible attacks").check()
    scope = page.get_by_label("Scenario scope")
    assert scope.is_visible()
    review = page.get_by_role("button", name="Review test")
    proposal = page.locator("#test-review")
    for value, label, names, count in [
        ("all", "All scenarios", "sensor-offset, worst-of-k, sensor-noise, target-shift, stuck-joint, action-delay", "2 attacks · 4 faults"),
        ("all attacks", "All attacks", "sensor-offset, worst-of-k", "2 attacks · 0 faults"),
        ("all faults", "All faults", "sensor-noise, target-shift, stuck-joint, action-delay", "0 attacks · 4 faults"),
    ]:
        scope.select_option(label=label)
        assert scope.input_value() == value and not proposal.is_visible()
        review.click()
        proposal.wait_for()
        assert count in proposal.inner_text() and value in proposal.inner_text().lower()
        assert page.locator("#review-scenarios").inner_text() == "mock-sim · Clean baseline + " + names
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_role("link", name="Report").wait_for()
    assert results.get_by_role("link", name="Step log").count() == 5
    assert "sensor-offset" not in results.inner_text() and "Fault" in results.inner_text()


def test_review_shows_why_a_group_is_partial_and_which_revision_will_run(page, plugin_site, tmp_path, monkeypatch, models):
    from test_model_types_as_processes import stub_scene

    stub_scene(tmp_path, monkeypatch)
    page.set_default_timeout(5000)
    page.goto(plugin_site(model_catalog=models), wait_until="networkidle")
    page.get_by_label("Model", exact=True).select_option(label="Vision · VLA · local")
    page.get_by_label("Simulator", exact=True).select_option("stub-scene")
    page.get_by_role("checkbox", name="Adversarial patch").check()
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    assert "physical-patch" in review.inner_text() and "simulation" in review.inner_text()
    assert "1 attack · 0 faults" in review.inner_text()
    assert review.get_by_role("button", name="Approve and run partial selection").is_visible()
    review.get_by_text("Scenario details", exact=True).click()
    assert "Adversarial image" in review.inner_text() and "SHA-256" in review.inner_text()
    page.get_by_role("checkbox", name="Adversarial patch").uncheck()
    assert not review.is_visible()
