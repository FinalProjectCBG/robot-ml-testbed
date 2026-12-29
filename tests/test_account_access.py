"""Account signup through the public HTTP and browser boundaries."""
import subprocess
import sys
import threading
from contextlib import ExitStack

import pytest

from test_plugin_sessions import Client


@pytest.fixture
def account_site(tmp_path):
    from testbed.account_ui import make_account_server
    servers = []

    def start(**options):
        server = make_account_server(tmp_path, port=0, **options)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_only_demo_mode_admits_fixture_identities_and_never_accepts_a_role(account_site):
    demo = Client(account_site(offline_demo=True))
    assert demo.request("/api/account")[0] == 401
    assert demo.request("/api/demo-login", {"username": "maya", "role": "admin"})[0] == 400
    assert demo.request("/api/demo-login", {"username": "maya"}, Origin="null")[0] == 403
    assert demo.request("/api/demo-login", {"username": "maya"})[0] == 200
    status, profile = demo.request("/api/account")
    assert status == 200 and profile == {"username": "maya", "email": "maya@example.test",
                                         "status": "applicant", "csrf": demo.csrf}
    assert demo.csrf
    with pytest.raises(ValueError):
        account_site()


def demo_user(site, username="maya"):
    client = Client(site)
    assert client.request("/api/demo-login", {"username": username})[0] == 200
    assert client.request("/api/account")[0] == 200
    return client


def test_signup_request_survives_a_restart_and_stays_private(account_site):
    base = account_site(offline_demo=True)
    maya, sam = demo_user(base), demo_user(base, "sam")
    request = {"reason": "Compare a controller in MuJoCo."}
    assert maya.request("/api/request-access", request, **{"X-CSRF-Token": sam.csrf})[0] == 403
    for invalid in ("", "   ", "x" * 501, 3, []):
        assert maya.request("/api/request-access", {"reason": invalid})[0] == 400
    assert maya.request("/api/request-access", dict(request, role="admin"))[0] == 400
    assert maya.request("/api/request-access", request)[0] == 201
    assert maya.request("/api/account")[1]["status"] == "pending"
    assert sam.request("/api/account")[1]["status"] == "applicant"
    for path, data in (("/plugins.html", None), ("/api/session", {}), ("/api/approve", {}),
                       ("/api/models", None), ("/runs/1/report.json", None)):
        assert maya.request(path, data)[0] == 403
    again = demo_user(account_site(offline_demo=True))
    assert again.request("/api/account")[1]["status"] == "pending"
    assert again.request("/api/request-access", {"reason": "Replace it"})[0] == 409


def test_submissions_are_rate_limited_per_account_across_sessions(account_site):
    base = account_site(offline_demo=True)
    maya = demo_user(base)
    for _ in range(10):
        assert maya.request("/api/request-access", {"reason": ""})[0] == 400
    assert demo_user(base).request("/api/request-access", {"reason": "Run a test"})[0] == 429
    assert demo_user(base, "jo").request("/api/request-access", {"reason": "Run a test"})[0] == 201


@pytest.fixture
def start_demo(tmp_path):
    """Restart the actual CLI on the same private store, with a new process each time."""
    args = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path),
            "--port", "0"]
    with ExitStack() as stack:
        def start():
            stack.close()
            server = stack.enter_context(subprocess.Popen(args, stdout=subprocess.PIPE, text=True))
            stack.callback(server.terminate)
            line = server.stdout.readline()
            assert line.startswith("Account website at http://127.0.0.1:")
            assert "Offline demo" in line
            return line.split()[3]

        yield start


def test_offline_demo_shows_the_verified_identity_and_the_private_request_in_chrome(start_demo):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        try:
            base = start_demo()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(base)
            assert "Offline demo" in page.locator("header").inner_text()
            page.locator("#sign-in").click()
            page.locator("#demo-user").select_option("maya")
            page.locator("#demo-continue").click()
            page.get_by_text("maya@example.test", exact=True).wait_for()
            page.get_by_label("Reason for access").fill("Test my robot in simulation.")
            page.get_by_role("button", name="Submit request").click()
            expect = sync_api.expect
            expect(page.locator("#title")).to_have_text("Request pending")
            page.get_by_role("button", name="Check status").click()
            page.reload()
            expect(page.locator("#title")).to_have_text("Request pending")
            page.get_by_role("button", name="Sign out").click()
            expect(page.locator("#sign-in")).to_be_visible()
            assert "maya@example.test" not in page.locator("body").inner_text()
            assert page.request.get(base + "/api/account").status == 401
        finally:
            browser.close()
