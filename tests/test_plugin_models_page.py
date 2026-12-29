"""Use the private browser workflow with a real NumPy policy and fake SSH."""
from testbed.machines import load_machines
from plugin_page import select_model_file
from test_page_in_chrome import chrome, page  # noqa: F401
from test_plugin_models import POLICY
from test_plugin_sessions import plugin_site  # noqa: F401
from test_remote_machines import remote  # noqa: F401


def test_model_and_connection_survive_new_run_then_an_approved_test_runs(page, plugin_site, remote):
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(plugin_site(machines=load_machines({"machines": [{"name": "work", "host": "work-alias"}]})))
    page.get_by_text("User", exact=True).wait_for()
    assert page.get_by_label("Upload model").count() == 1
    select_model_file(page, POLICY)
    page.get_by_role("button", name="Review test").wait_for()
    page.get_by_role("button", name="Check connection").click()
    page.get_by_text("work · connected", exact=True).wait_for()
    page.get_by_role("button", name="New run").click()
    page.wait_for_load_state("networkidle")
    page.get_by_text("work · connected", exact=True).wait_for()
    page.get_by_role("button", name="Review test").click()
    page.get_by_text("bc_policy.npz", exact=True).filter(visible=True).first.wait_for()
    page.get_by_role("button", name="Approve and run").click()
    page.get_by_role("heading", name="Test results").wait_for()
    page.get_by_text("Clean baseline", exact=True).wait_for()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
