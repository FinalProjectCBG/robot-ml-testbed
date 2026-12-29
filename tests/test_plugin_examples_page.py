"""Walk through the actual uploads packaged for the website, using an isolated checkout's catalogs."""
import json
from plugin_page import select_file, select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_examples import uploads  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_uploads import catalog  # noqa: F401


def install(page, path, kind, label):
    select_file(page, f"Upload {kind} " + ("ZIP" if path.suffix == ".zip" else "file"), path)
    page.get_by_role("button", name=f"Enable {kind}").click()
    page.get_by_text(f"Enabled {label}.", exact=True).wait_for()


def test_three_roles_can_run_the_packaged_examples_on_two_targets(
        uploads, page, plugin_site, simulators, catalog):
    page.set_default_timeout(10000)
    page.goto(plugin_site("moderator"))
    install(page, uploads / "grid-world.zip", "simulator", "grid-world")
    install(page, uploads / "angle-offset.zip", "attack", "angle-offset")
    page.goto(plugin_site("admin"))
    install(page, uploads / "east.json", "environment", "East target")
    install(page, uploads / "west.json", "environment", "West target")
    install(page, uploads / "reach.json", "task", "Reach the mark")
    page.goto(plugin_site())
    select_model_file(page, uploads / "bc_policy.npz")
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_label("Environment", exact=True).select_option("east")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="West target").check()
    page.get_by_label("Task", exact=True).select_option("reach")
    page.get_by_label("Attack", exact=True).select_option("angle-offset")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    for expected in ("East target", "West target", "Reach the mark", "angle-offset", "bc_policy.npz"):
        assert expected in review.inner_text()
    page.get_by_role("button", name="Approve and run").click()
    reports = page.get_by_role("link", name="Report", exact=True)
    reports.nth(1).wait_for()
    for index, (label, outcome) in enumerate((("East target", "met"), ("West target", "missed"))):
        report = page.request.get(reports.nth(index).evaluate("link => link.href")).text()
        assert label in report and f"baseline · pass · Task {outcome}" in report
        assert "angle-offset · fail" in report and "Reach the mark" in report
        links = page.get_by_role("link", name="Step log", exact=True)
        steps = page.request.get(links.nth(2 * index + 1).evaluate("link => link.href")).text()
        assert any(json.loads(line)["violations"] for line in steps.splitlines())


def test_packaged_arm_tasks_can_be_compared_without_entering_settings(uploads, page, plugin_site, simulators):
    page.set_default_timeout(10000)
    page.goto(plugin_site("admin"))
    install(page, uploads / "standard.json", "environment", "Normal motion")
    install(page, uploads / "limited.json", "environment", "Slow acceleration")
    install(page, uploads / "mark.json", "task", "Reach the mark")
    install(page, uploads / "home.json", "task", "Return home")
    page.goto(plugin_site())
    select_model_file(page, uploads / "bc_policy.npz")
    page.get_by_label("Environment", exact=True).select_option("standard")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="Slow acceleration").check()
    page.get_by_label("Task", exact=True).select_option("mark")
    page.get_by_text("Add tasks", exact=True).click()
    page.get_by_role("checkbox", name="Return home").check()
    page.get_by_role("checkbox", name="All compatible attacks").check()
    page.get_by_role("button", name="Review test").click()
    page.get_by_text("3 ready · 1 skipped", exact=True).wait_for()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_text("3 complete · 1 skipped", exact=True).wait_for()
    results = page.locator("#test-results")
    assert results.get_by_role("link", name="Report", exact=True).count() == 3
    assert results.get_by_role("button", name="Replay", exact=True).count() == 3
    baselines = results.get_by_role("row").filter(has_text="Clean baseline")
    assert "Task met" in baselines.nth(0).inner_text()
    assert "Task missed" in baselines.nth(1).inner_text()
    page.get_by_role("article").filter(has_text="Return home").get_by_role("button", name="Replay").click()
    results.get_by_label("Compare scenario").select_option("sensor-offset")
    assert results.get_by_label("Compare scenario").is_visible()
