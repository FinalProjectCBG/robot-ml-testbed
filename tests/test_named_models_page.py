"""Pick operator-registered VLA and planner models without entering their paths or recipes."""
from test_model_types_as_processes import stub_scene
from test_named_models import catalog  # noqa: F401
from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401


def test_pick_a_vla_and_planner_and_read_separate_results(page, plugin_site, catalog, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(model_catalog=catalog))
    page.set_default_timeout(7000)
    page.wait_for_load_state("networkidle")
    model = page.get_by_label("Model", exact=True)
    simulator = page.get_by_label("Simulator", exact=True)
    attack = page.get_by_label("Attack", exact=True)
    assert model.locator("option").all_text_contents() == ["Vision · VLA · local", "Plan · LLM planner · local"]
    for label, scenario in (("Vision · VLA · local", "camera-noise"), ("Plan · LLM planner · local", "jailbreak")):
        model.select_option(label=label)
        simulator.select_option("stub-scene")
        attack.select_option(scenario)
        page.get_by_role("button", name="Review test").click()
        page.locator("#review-model").wait_for()
        assert page.locator("#review-model").inner_text() == label
        assert "0.5 m/s" in page.locator("#review-limits").inner_text()
        assert "model-process" in page.locator("#test-review").inner_text()
        assert str(tmp_path) not in page.content()
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
        page.get_by_role("button", name="Approve and run").click()
        page.get_by_role("cell", name=scenario, exact=True).wait_for()
        assert label in page.locator("#result-model").inner_text()
    select_model_file(page, POLICY)
    simulator.select_option("mock-sim")
    attack.select_option("sensor-offset")
    assert "stub-scene" not in simulator.locator("option").all_text_contents()


def test_review_waits_for_the_selected_models_choices(page, plugin_site, catalog, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    page.goto(plugin_site(model_catalog=catalog), wait_until="networkidle")
    delayed = []
    page.route("**/api/tasks", lambda route: delayed.append(route))
    with page.expect_request("**/api/tasks"):
        page.get_by_label("Model", exact=True).select_option(label="Vision · VLA · local")
    page.wait_for_timeout(100)
    button = page.get_by_role("button", name="Review test")
    assert button.is_disabled()
    delayed[0].continue_()
    button.click()
    page.locator("#test-review").wait_for(timeout=5000)
