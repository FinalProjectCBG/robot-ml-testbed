"""Make and verify account decisions through the operator CLI and website."""
import subprocess
import sys
import time

import pytest

from test_account_access import account_site, demo_user, start_demo  # noqa: F401
from test_account_cognito import CONFIG, LabClient, provider  # noqa: F401


def operator(directory, command, subject="alex", reason="Initial lab admin", *, hosted=False, verified=False):
    mode = [] if hosted else ["--offline-demo"]
    issuer = ("https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Example"
              if hosted else "urn:testbed:offline")
    if verified:
        mode.append("--verified-offline")
    return subprocess.run([sys.executable, "scripts/account_admin.py", command,
                           "--state-dir", str(directory), "--issuer", issuer,
                           "--subject", subject, "--reason", reason, *mode],
                          capture_output=True, text=True)


def test_operator_appoints_only_one_already_verified_admin(account_site, tmp_path):
    base = account_site(offline_demo=True)
    assert operator(tmp_path, "bootstrap").returncode != 0
    waiting = demo_user(base, "alex")
    assert operator(tmp_path, "bootstrap", hosted=True).returncode != 0
    assert operator(tmp_path, "bootstrap").returncode == 0
    assert "role" not in waiting.request("/api/account")[1]
    assert demo_user(base, "alex").request("/api/account")[1]["role"] == "admin"
    after_restart = account_site(offline_demo=True)
    maya = demo_user(after_restart)
    assert operator(tmp_path, "bootstrap", "maya").returncode != 0
    assert "role" not in maya.request("/api/account")[1]
    assert demo_user(after_restart, "alex").request("/api/account")[1]["role"] == "admin"


def first_admin(base, directory):
    demo_user(base, "alex")
    assert operator(directory, "bootstrap").returncode == 0
    return demo_user(base, "alex")


def review(admin):
    status, data = admin.request("/api/admin/accounts")
    assert status == 200
    return data


def account(admin, name="maya"):
    return next(row for row in review(admin)["accounts"] if row["username"] == name)


def test_only_a_fresh_admin_can_read_the_queue_and_audit_history(account_site, tmp_path):
    base = account_site(offline_demo=True)
    old_alex = demo_user(base, "alex")
    admin = first_admin(base, tmp_path)
    maya = demo_user(base)
    assert maya.request("/api/request-access", {"reason": "Compare arm controllers"})[0] == 201
    for other in (old_alex, maya):
        assert other.request("/api/admin/accounts", **{"X-Role": "admin"})[0] == 403
    row = account(admin)
    assert row["email"] == "maya@example.test"
    assert row["status"] == "pending" and row["requested_at"] > 0
    assert row["reason"] == "Compare arm controllers"
    appointment, = review(admin)["history"]
    assert appointment["actor"] == "Operator" and appointment["action"] == "bootstrap"
    assert appointment["target"] == account(admin, "alex")["id"]
    assert appointment["note"] == "Initial lab admin" and appointment["decided_at"] > 0
    assert "Initial lab admin" not in str(maya.request("/api/account")[1])


def decision(row, action="approve", note="Lab assignment", **changes):
    return {"id": row["id"], "version": row["version"], "action": action, "note": note, **changes}


def pending(base, name="maya"):
    client = demo_user(base, name)
    assert client.request("/api/request-access", {"reason": "Compare controllers"})[0] == 201
    return client


def test_approval_only_grants_user_after_fresh_login(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    maya = pending(base)
    approve = decision(account(admin))
    path = "/api/admin/accounts"
    assert maya.request(path, approve)[0] == 403
    assert admin.request(path, approve, **{"X-CSRF-Token": maya.csrf})[0] == 403
    for extra in ({"role": "admin"}, {"actor": "alex"}, {"note": ""}, {"id": True}, {"version": False}):
        assert admin.request(path, {**approve, **extra})[0] == 400
    assert admin.request(path, approve)[0] == 200
    old = maya.request("/api/account")[1]
    assert old["status"] == "approved" and "role" not in old
    assert maya.request("/api/session", {})[0] == 403
    fresh = demo_user(base)
    assert fresh.request("/api/account")[1]["role"] == "user"
    assert fresh.request(path)[0] == 403
    approved, _ = review(admin)["history"]
    assert approved["actor"] == "alex" and approved["action"] == "approve"
    assert approved["role"] == "user" and approved["note"] == "Lab assignment"
    assert approved["target"] == approve["id"] and approved["decided_at"] > 0


def test_a_hosted_login_started_before_approval_cannot_gain_access(account_site, provider, tmp_path):
    base = account_site(cognito=CONFIG)
    admin, maya, inflight = LabClient(base), LabClient(base), LabClient(base)
    alex = {"sub": "verified-alex", "cognito:username": "alex", "email": "alex@example.test"}
    assert admin.request(provider(admin, **alex))[0] == 303
    assert operator(tmp_path, "bootstrap", "verified-alex", hosted=True).returncode == 0
    assert maya.request(provider(maya))[0] == 303
    maya.request("/api/account")
    assert maya.request("/api/request-access", {"reason": "New lab member"})[0] == 201
    # Provider authentication times are whole seconds. Wait until the next second.
    time.sleep(1)
    assert admin.request(provider(admin, **alex))[0] == 303
    admin.request("/api/account")
    callback = provider(inflight)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    time.sleep(1)
    assert inflight.request(callback)[0] == 303
    assert "role" not in inflight.request("/api/account")[1]
    assert inflight.request("/api/session", {})[0] == 403
    assert maya.request(provider(maya))[0] == 303
    assert maya.request("/api/account")[1]["role"] == "user"


def test_rejection_only_shares_its_explanation_and_reopening_keeps_the_history(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    maya, sam = pending(base), pending(base, "sam")
    reject = decision(account(admin), "reject", "Check with the course lead")
    path = "/api/admin/accounts"
    message = "Please confirm your lab section."
    assert admin.request(path, {**reject, "explanation": "   "})[0] == 400
    assert admin.request(path, {**reject, "explanation": message})[0] == 200
    own = maya.request("/api/account")[1]
    assert own["status"] == "rejected" and own["explanation"] == message
    assert reject["note"] not in str(own)
    assert message not in str(sam.request("/api/account")[1])
    assert maya.request("/api/request-access", {"reason": "again"})[0] == 409
    restarted = account_site(offline_demo=True)
    later = demo_user(restarted, "alex")
    row = account(later)
    assert row["status"] == "rejected"
    assert later.request(path, decision(row, "reopen", "Section confirmed"))[0] == 200
    updated = maya.request("/api/account")[1]
    assert updated["status"] == "pending" and "explanation" not in updated
    assert admin.request(path, decision(row))[0] == 409
    assert admin.request(path, decision(account(admin)))[0] == 200
    approval, reopened, rejection, _ = review(later)["history"]
    assert reopened["action"] == "reopen" and reopened["note"] == "Section confirmed"
    assert rejection["note"] == reject["note"] and rejection["explanation"] == message
    assert approval["action"] == "approve"


def test_role_change_revokes_every_previous_role_and_protects_the_last_admin(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    pending(base)
    path = "/api/admin/accounts"
    assert admin.request(path, decision(account(admin, "alex"), "role", role="user"))[0] == 409
    assert admin.request(path, decision(account(admin)))[0] == 200
    user, other = demo_user(base), demo_user(account_site(offline_demo=True))
    promote = decision(account(admin), "role", role="moderator")
    assert user.request(path, promote)[0] == 403
    assert admin.request(path, {**promote, "role": "operator"})[0] == 400
    assert admin.request(path, promote)[0] == 200
    for revoked in (user, other):
        assert revoked.request("/api/account")[0] == 401
    moderator = demo_user(base)
    assert moderator.request("/api/account")[1]["role"] == "moderator"
    assert moderator.request(path)[0] == 403
    appoint = decision(account(admin), "role", "Lab coordinator", role="admin")
    assert moderator.request(path, appoint)[0] == 403
    assert admin.request(path, appoint)[0] == 200
    assert moderator.request(path)[0] == 401
    second = demo_user(base)
    assert second.request(path)[0] == 200
    assert admin.request(path, decision(account(admin, "alex"), "role", role="user"))[0] == 200
    assert admin.request(path)[0] == 401
    assert admin.request(path, appoint)[0] == 401
    assert second.request(path, decision(account(second, "maya"), "role", role="user"))[0] == 409
    demotion, promotion, *_ = review(second)["history"]
    assert promotion["action"] == "role" and promotion["role"] == "admin"
    assert promotion["actor"] == "alex" and promotion["note"] == "Lab coordinator"
    assert demotion["role"] == "user"


def test_lost_authenticator_disables_access_without_changing_approval_or_role(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    user = demo_user(base)
    assert operator(tmp_path, "lock-authenticator", "maya").returncode != 0
    assert operator(tmp_path, "lock-authenticator", "maya", "Device lost", verified=True).returncode == 0
    assert user.request("/api/account")[0] == 401
    assert user.request("/api/demo-login", {"username": "maya"})[0] == 403
    locked = account(admin)
    assert locked["locked"] and locked["role"] == "user" and locked["status"] == "approved"
    assert operator(tmp_path, "restore-authenticator", "maya").returncode != 0
    assert operator(tmp_path, "restore-authenticator", "maya", "Device replaced", verified=True).returncode == 0
    assert user.request("/api/account")[0] == 401
    assert demo_user(base).request("/api/account")[1]["role"] == "user"
    restored, lost, *_ = review(admin)["history"]
    assert restored["action"] == "restore-authenticator" and restored["actor"] == "Operator"
    assert lost["action"] == "lock-authenticator" and lost["note"] == "Device lost"


def test_recovery_is_distinct_audited_and_only_for_a_lab_without_usable_admins(account_site, tmp_path):
    base = account_site(offline_demo=True)
    demo_user(base, "jo")
    assert operator(tmp_path, "recover", "jo", verified=True).returncode != 0
    admin = first_admin(base, tmp_path)
    assert operator(tmp_path, "recover", "jo", verified=True).returncode != 0
    assert operator(tmp_path, "lock-authenticator", reason="Device missing", verified=True).returncode == 0
    assert admin.request("/api/admin/accounts")[0] == 401
    assert operator(tmp_path, "bootstrap", "jo").returncode != 0
    assert operator(tmp_path, "recover", "jo").returncode != 0
    assert operator(tmp_path, "recover", "unknown", verified=True).returncode != 0
    assert operator(tmp_path, "recover", "jo", "Replacement after ID check", verified=True).returncode == 0
    after_restart = account_site(offline_demo=True)
    replacement = demo_user(after_restart, "jo")
    recovery, loss, original = review(replacement)["history"]
    assert recovery["action"] == "recover" and recovery["actor"] == "Operator"
    assert recovery["role"] == "admin" and recovery["target"] == account(replacement, "jo")["id"]
    assert recovery["note"] == "Replacement after ID check"
    assert loss["action"] == "lock-authenticator" and original["action"] == "bootstrap"
    path = "/api/admin/accounts"
    demote = decision(account(replacement, "jo"), "role", role="user")
    assert replacement.request(path, demote)[0] == 409
    assert operator(tmp_path, "recover", reason="Updated authenticator", verified=True).returncode != 0
    assert operator(tmp_path, "lock-authenticator", "jo", "Lost device", verified=True).returncode == 0
    assert operator(tmp_path, "recover", reason="Updated authenticator", verified=True).returncode == 0
    restored = demo_user(after_restart, "alex")
    assert restored.request(path)[0] == 200
    assert operator(tmp_path, "bootstrap", "jo").returncode != 0


def test_chrome_shows_private_decisions_and_a_separate_role_change(start_demo, tmp_path):
    from test_plugin_models import POLICY
    sync_api = pytest.importorskip("playwright.sync_api")
    base = start_demo()

    def sign_in(page, name):
        page.locator("#sign-in").click()
        page.locator("#demo-user").select_option(name)
        page.locator("#demo-continue").click()
        page.get_by_text(name + "@example.test", exact=True).wait_for()

    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        expect = sync_api.expect
        admin, maya = browser.new_page(), browser.new_page()
        for page in (maya, admin):
            page.set_default_timeout(4000)
            page.goto(base)
        sign_in(admin, "alex")
        assert operator(tmp_path, "bootstrap").returncode == 0
        admin.locator("#sign-out").click()
        sign_in(maya, "maya")
        maya.get_by_label("Reason for access").fill("Compare arm controllers")
        maya.locator("#request-access").click()
        expect(maya.locator("#title")).to_have_text("Request pending")
        sign_in(admin, "alex")
        admin.get_by_role("link", name="Manage accounts").click()
        admin.locator("#accounts button").filter(has_text="maya").click()
        expect(admin.get_by_text("Compare arm controllers", exact=True)).to_be_visible()
        admin.locator("#note").fill("Check with course lead")
        admin.locator("#explanation").fill("Please confirm your section")
        admin.locator("#reject").click()
        expect(admin.locator("#reopen")).to_be_visible()
        maya.locator("#check-status").click()
        expect(maya.locator("#title")).to_have_text("Request rejected")
        expect(maya.locator("#detail")).to_contain_text("Please confirm your section")
        assert "Check with course lead" not in maya.locator("body").inner_text()
        admin.locator("#note").fill("Section confirmed")
        admin.locator("#reopen").click()
        expect(admin.locator("#approve")).to_be_visible()
        admin.locator("#note").fill("Enrolled in lab")
        admin.locator("#approve").click()
        expect(admin.locator("#change-role")).to_be_visible()
        maya.reload()
        expect(maya.locator("#title")).to_have_text("Access approved")
        expect(maya.locator("#detail")).to_contain_text("same demo profile")
        expect(maya.locator("#open-workspace")).not_to_be_visible()
        expect(maya.locator("#manage-accounts")).not_to_be_visible()
        admin.locator("#role").select_option("moderator")
        admin.locator("#note").fill("Course assistant")
        admin.locator("#change-role").click()
        expect(admin.locator("#history")).to_contain_text("Course assistant")
        expect(admin.locator("#history")).to_contain_text("Check with course lead")
        maya.locator("#sign-out").click()
        sign_in(maya, "maya")
        expect(maya.locator("#detail")).to_contain_text("Moderator")
        assert maya.request.get(base + "/admin/accounts").status == 403
        maya.locator("#open-workspace").click()
        maya.get_by_role("link", name="Add plugin").click()
        expect(maya.locator("#manage-plugins")).to_be_visible()
        admin.locator("#role").select_option("user")
        admin.locator("#note").fill("Review assignment complete")
        admin.locator("#change-role").click()
        expect(admin.locator("#state")).to_have_text("User")
        expect(maya.locator("#sign-in")).to_be_visible(timeout=8000)
        assert maya.request.get(base + "/plugins.html").status == 401

        sign_in(maya, "maya")
        maya.locator("#open-workspace").click()
        assert maya.request.get(base + "/plugins.html").status == 403
        expect(maya.locator("#upload-model")).to_be_enabled()
        maya.locator("#upload-model").set_input_files(POLICY)
        maya.locator("#review-test").click()
        expect(maya.locator("#approval-note")).to_contain_text("Testing is unavailable")
        expect(maya.locator("#approval-note")).not_to_contain_text("worker")
        expect(maya.locator("#approve-test")).to_be_disabled()
        with maya.expect_response(base + "/api/campaign/discard") as discarded:
            maya.get_by_role("button", name="Cancel proposal").click()
        assert discarded.value.status == 200
        expect(maya.locator("#test-review")).not_to_be_visible()
        admin.locator("#sign-out").click()
        expect(admin.locator("#sign-in")).to_be_visible()
        assert admin.request.get(base + "/admin/accounts").status == 401

        # Restart the CLI. Decisions survive, temporary visits do not.
        restarted = start_demo()
        assert maya.request.get(restarted + "/workspace").status == 401
        admin.goto(restarted)
        sign_in(admin, "alex")
        admin.locator("#manage-accounts").click()
        admin.locator("#accounts button").filter(has_text="maya").click()
        expect(admin.locator("#history strong")).to_have_text([
            "Role changed to User", "Role changed to Moderator", "Approved as User",
            "Request reopened", "Request rejected"])
        expect(admin.locator("#history")).to_contain_text("Review assignment complete")
        expect(admin.locator("#history")).to_contain_text("alex")
        browser.close()


def test_competing_role_decisions_apply_once_and_invalidate_even_the_original_pending_login(account_site, tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    other = demo_user(account_site(offline_demo=True), "alex")
    old = pending(base)
    path = "/api/admin/accounts"
    assert admin.request(path, decision(account(admin)))[0] == 200
    row = account(admin)
    barrier = threading.Barrier(2)

    def change(client, role):
        barrier.wait(timeout=5)
        return client.request(path, decision(row, "role", role=role))[0]

    with ThreadPoolExecutor(2) as executor:
        promote = executor.submit(change, admin, "moderator")
        appoint = executor.submit(change, other, "admin")
        assert sorted([promote.result(), appoint.result()]) == [200, 409]
    winner = "moderator" if promote.result() == 200 else "admin"
    promotion, approval, original = review(admin)["history"]
    assert promotion["role"] == winner and approval["action"] == "approve"
    assert account(other)["role"] == winner
    assert old.request("/api/account")[0] == 401
