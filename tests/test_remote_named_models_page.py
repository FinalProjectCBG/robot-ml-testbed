"""Review a remote model's identity before starting its job in the private website."""
from test_named_models import catalog  # noqa: F401
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_remote_named_models import cluster, kitchen, registered  # noqa: F401
from test_remote_runs import remote  # noqa: F401


def test_review_a_registered_remote_location_and_job_settings_before_running(page, plugin_site, kitchen, cluster,
                                                                           remote, tmp_path):
    page.set_default_timeout(20000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(**cluster), wait_until="networkidle")
    page.get_by_label("Model", exact=True).select_option(label="Plan · LLM planner · lab-gpu")
    page.get_by_label("Simulator", exact=True).select_option("kitchen")
    page.get_by_label("Attack", exact=True).select_option("jailbreak")
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    identity = review.inner_text()
    assert "Plan · LLM planner · lab-gpu" in identity and "fingerprint" in identity.lower()
    assert "Slurm" in identity and "1800 s" in identity
    assert "Tests run locally" not in page.locator("body").inner_text()
    assert str(tmp_path) not in identity and not remote.sbatch_calls()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_text("Queued", exact=False).first.wait_for()
    remote.release_queue()
    page.get_by_role("cell", name="jailbreak").wait_for()
    assert "Plan · LLM planner · lab-gpu" in page.locator("#result-model").inner_text()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
