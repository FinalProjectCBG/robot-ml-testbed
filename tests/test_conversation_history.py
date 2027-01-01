"""Private history through the approved account website and API."""
import pytest

from test_account_access import account_site, demo_user, start_demo  # noqa: F401
from test_account_decisions import first_admin
from test_account_cognito import CONFIG, LabClient, provider  # noqa: F401
from test_plugin_models import POLICY, upload
from test_account_sessions import browser, sign_in  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_workspace_chat import CHAT, agent, ask, isolated_home  # noqa: F401


LIST = "/api/conversations"


def test_upload_starts_a_conversation_but_empty_visits_do_not(start_demo, tmp_path):
    owner = first_admin(start_demo(), tmp_path)
    assert owner.request("/workspace")[0] == 200
    assert owner.request(LIST) == (200, [])
    assert upload(owner)[0] == 201
    status, rows = owner.request(LIST)
    assert status == 200
    item, = rows
    assert item["title"] == "Reach.npz"
    assert owner.request("/api/end-session", {})[0] == 200
    again = demo_user(start_demo(), "alex")
    assert again.request("/api/session")[1]["conversation"] != item["id"]
    assert again.request(LIST) == (200, rows)


def campaign(model, simulator="mujoco"):
    return {"models": [model["id"]], "simulator": simulator,
            "environments": ["default"], "tasks": ["default"], "attacks": ["sensor-offset"]}


def test_manual_setup_survives_sign_out_and_restart_without_a_provider(start_demo, tmp_path):
    owner = first_admin(start_demo(), tmp_path)
    model = upload(owner)[1]
    assert owner.request("/api/campaign", campaign(model))[0] == 200
    item, = owner.request(LIST)[1]
    assert item["title"] == "Reach.npz · Simulator task"
    assert owner.request("/api/end-session", {})[0] == 200
    again = demo_user(start_demo(), "alex")
    status, saved = again.request(LIST + "/" + item["id"])
    assert status == 200
    assert saved["draft"] == {"models": [model["id"]], "simulator": "mujoco",
                              "environments": ["default"], "tasks": ["default"], "attacks": ["sensor-offset"]}
    assert saved["messages"] == []



def test_rename_preserves_the_owners_title_and_orders_by_recent_activity(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True), tmp_path)
    first = upload(owner)[1]
    assert owner.request("/api/new-run", {})[0] == 200
    upload(owner, name="Second.npz")
    second, original = owner.request(LIST)[1]
    assert second["title"] == "Second.npz"
    path = LIST + "/" + original["id"]
    assert owner.request(path + "/rename", {"revision": original["revision"], "title": "Maya’s arm"})[0] == 200
    renamed, previous = owner.request(LIST)[1]
    assert previous == second
    assert renamed["id"] == original["id"]
    assert owner.request(path + "/open", {})[0] == 200
    assert owner.request("/api/campaign", campaign(first))[0] == 200
    assert owner.request(path)[1]["title"] == "Maya’s arm"



def test_search_and_direct_requests_are_private_even_from_an_admin(account_site, tmp_path):
    from test_account_decisions import account, decision, pending
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    waiting = pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    upload(owner, name="Controllers.npz")
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    assert owner.request(LIST + "?q=CONTroll") == (200, [item])
    assert owner.request(LIST + "?q=other") == (200, [])
    assert admin.request(LIST + "?q=CONTroll") == (200, [])
    for endpoint, data in (("", None), ("/open", {}), ("/rename", {"revision": 1, "title": "Leak"}),
                           ("/delete", {"revision": 1, "confirm": True})):
        assert waiting.request(path + endpoint, data)[0] == 403
        status, response = admin.request(path + endpoint, data)
        assert status == 404 and "Controllers" not in str(response)
    assert owner.request(path)[1]["title"] == "Controllers.npz"
    assert admin.request("/api/admin/accounts", decision(account(admin), "suspend"))[0] == 200
    assert owner.request(path)[0] == 401
    assert demo_user(base).request(path)[0] == 403
    assert admin.request("/api/admin/accounts", decision(account(admin), "reinstate"))[0] == 200
    assert demo_user(base).request(path)[1]["title"] == "Controllers.npz"



def test_stale_chats_cannot_overwrite_a_later_edit_or_approve_an_old_setup(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True), tmp_path)
    model = upload(owner)[1]
    tab = demo_user(owner.url, "alex")
    first, = owner.request(LIST)[1]
    path = LIST + "/" + first["id"]
    assert tab.request(path + "/open", {})[0] == 200
    status, proposal = owner.request("/api/campaign", campaign(model))
    assert status == 200
    status, error = tab.request(path + "/rename", {"title": "Old", "revision": first["revision"]})
    assert status == 409 and "refresh" in error["error"].lower()
    fresh = tab.request(path + "/open", {})[1]
    assert tab.request(path + "/rename", {"title": "New", "revision": fresh["revision"]})[0] == 200
    status, error = owner.request("/api/approve", {"id": proposal["id"], "digest": proposal["digest"]})
    assert status == 409 and "refresh" in error["error"].lower()
    assert owner.request("/api/campaign", campaign(model, "mock-sim"))[0] == 409
    assert owner.request(path)[1]["draft"]["simulator"] == "mujoco"
    # Another tab using the very same session can also have an older screen.
    assert owner.request(path + "/open", {})[0] == 200
    assert owner.request("/api/campaign", campaign(model, "mock-sim"),
                         **{"X-Conversation": first["id"], "X-Revision": "1"})[0] == 409
    assert owner.request(path)[1]["draft"]["simulator"] == "mujoco"


def test_deletion_is_confirmed_versioned_and_does_not_change_the_access_audit(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True), tmp_path)
    model = upload(owner)[1]
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    other = demo_user(owner.url, "alex")
    assert other.request(path + "/open", {})[0] == 200
    audit = owner.request("/api/admin/accounts")[1]["history"]
    for confirm in (False, "yes", 1):
        assert owner.request(path + "/delete", {"revision": item["revision"], "confirm": confirm})[0] == 400
    assert owner.request(path + "/delete", {"revision": 0, "confirm": True})[0] == 409
    assert owner.request(path + "/delete", {"revision": item["revision"], "confirm": True})[0] == 200
    assert owner.request(LIST) == (200, [])
    assert other.request(path)[0] == 404
    assert other.request(path + "/open", {})[0] == 404
    assert upload(other)[0] == 404
    assert owner.request("/api/admin/accounts")[1]["history"] == audit
    assert owner.request("/api/session")[1]["conversation"] != item["id"]


def test_active_conversation_cannot_be_deleted_from_another_session(account_site, tmp_path):
    from test_account_sessions import StalledWorker, proposal
    worker = StalledWorker()
    owner = first_admin(account_site(offline_demo=True, demo_worker=worker), tmp_path)
    draft = proposal(owner)
    other = demo_user(owner.url, "alex")
    item, = other.request(LIST)[1]
    path = LIST + "/" + item["id"]
    try:
        assert owner.request("/api/approve", draft)[0] == 202
        assert worker.started.wait(2)
        status, detail = other.request(path + "/delete", {"revision": item["revision"], "confirm": True})
        assert status == 409 and "cancel" in detail["error"].lower()
        assert other.request(path)[0] == 200
    finally:
        worker.release.set()


def test_history_refuses_an_old_tab_after_the_shared_cookie_changes(account_site, tmp_path):
    from test_account_decisions import account, decision, pending
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    upload(owner, name="Private.npz")
    item, = owner.request(LIST)[1]
    for path in (LIST, LIST + "?q=private", LIST + "/" + item["id"]):
        status, response = admin.request(path, Cookie=owner.cookie)
        assert status == 403 and "Private.npz" not in str(response)
    assert owner.request(LIST) == (200, [item])


def test_linked_model_message_belongs_to_the_issuer_and_subject_not_reused_email(account_site, provider, tmp_path):
    import time
    from test_account_decisions import account, decision, operator, pending
    from test_account_model_links import HF, LINK, METADATA

    offline = account_site(offline_demo=True, model_metadata={METADATA + "?blobs=true": HF}.__getitem__,
                           named_models={"Arm": LINK})
    admin = first_admin(offline, tmp_path)
    pending(offline)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    maya = demo_user(offline)
    assert maya.request("/api/model-links", {"message": "Test Arm"})[0] == 200
    item, = maya.request(LIST)[1]
    assert item["title"] == "Test Arm"

    # The hosted provider is redirected entirely to the loopback fixture.
    base = account_site(cognito=CONFIG)
    original = LabClient(base)
    assert original.request(provider(original, sub="maya"))[0] == 303
    assert operator(tmp_path, "bootstrap", "maya", hosted=True).returncode == 0
    replacement = LabClient(base)
    changed = {"sub": "replacement", "cognito:username": "maya2"}
    assert replacement.request(provider(replacement, **changed))[0] == 303
    replacement.request("/api/account")
    assert replacement.request("/api/request-access", {"reason": "Study arm movement"})[0] == 201
    time.sleep(1)
    assert original.request(provider(original, sub="maya"))[0] == 303
    assert original.request("/api/account")[1]["role"] == "admin"
    assert original.request(LIST) == (200, [])
    assert original.request(LIST + "/" + item["id"])[0] == 404
    assert original.request("/api/admin/accounts", decision(account(original, "maya2")))[0] == 200
    time.sleep(1)
    assert replacement.request(provider(replacement, **changed))[0] == 303
    assert replacement.request("/api/account")[1]["role"] == "user"
    assert replacement.request(LIST) == (200, [])
    assert replacement.request(LIST + "/" + item["id"])[0] == 404


@pytest.mark.parametrize("changed", ["issuer", "subject"])
def test_reused_email_cannot_open_history_after_identity_change(account_site, tmp_path, provider, agent, changed):
    import time
    from test_account_decisions import account, decision, operator

    # Both fictional pools use the same history store and loopback identity provider.
    first = LabClient(account_site(cognito=CONFIG, llm_config=agent.config))
    assert first.request(provider(first))[0] == 303
    assert operator(tmp_path, "bootstrap", "stable-id", hosted=True).returncode == 0
    claims = {"cognito:username": "second-user"}
    second_pool = CONFIG["pool_id"]
    if changed == "issuer":
        second_pool = "us-east-1_Other"
        second = LabClient(account_site(cognito=dict(CONFIG, pool_id=second_pool)))
        claims["iss"] = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Other"
    else:
        second = LabClient(first.url)
        claims["sub"] = "replacement"
    assert second.request(provider(second, expected_pool=second_pool, **claims))[0] == 303
    assert second.request("/api/account")[0] == 200
    assert second.request("/api/request-access", {"reason": "Separate account"})[0] == 201
    time.sleep(1)
    assert first.request(provider(first))[0] == 303
    assert first.request("/api/account")[1]["role"] == "admin"
    agent.answer = {"simulator": "mujoco"}
    ask(first, "Set up a MuJoCo test")
    item, = first.request(LIST)[1]
    path = LIST + "/" + item["id"]
    assert first.request("/api/admin/accounts", decision(account(first, "second-user")))[0] == 200
    time.sleep(1)
    assert second.request(provider(second, expected_pool=second_pool, **claims))[0] == 303
    assert second.request("/api/account")[1]["role"] == "user"
    assert second.request(LIST) == (200, [])
    assert second.request(path)[0] == 404
    assert second.request(path + "/open", {})[0] == 404
    assert first.request(path)[0] == 200


def test_sidebar_reopens_manual_setup_and_searches_renames_and_deletes(browser, account_site, tmp_path):
    base = account_site(offline_demo=True)
    first_admin(base, tmp_path)
    chrome, expect = browser
    page = chrome.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(5000)
    page.goto(base)
    sign_in(page, "alex")
    page.get_by_role("link", name="Open Workspace").click()
    sidebar = page.get_by_role("complementary", name="Conversations")
    expect(sidebar).to_be_visible()
    expect(sidebar).to_contain_text("No saved conversations")
    page.locator("#upload-model").set_input_files(POLICY)
    expect(sidebar.get_by_role("button", name="bc_policy.npz")).to_be_visible()
    expect(page.locator("#review-test")).to_be_enabled()
    page.locator("#simulator").select_option("mujoco")
    page.locator("#attack").select_option("sensor-offset")
    page.locator("#review-test").click()
    entry = sidebar.get_by_role("button", name="bc_policy.npz · Simulator task")
    expect(entry).to_be_visible()
    page.get_by_role("button", name="New chat").click()
    expect(page.locator("#test-review")).not_to_be_visible()
    entry.click()
    expect(page.locator("#simulator")).to_have_value("mujoco")
    expect(page.locator("#attack")).to_have_value("sensor-offset")
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#test-review")).not_to_be_visible()
    page.reload()
    expect(page.locator("#simulator")).to_have_value("mujoco")
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.get_by_role("button", name="New run")).not_to_be_visible()
    sidebar.get_by_role("button", name="Rename").click()
    page.get_by_label("Conversation title").fill("Morning arm study")
    page.get_by_role("button", name="Save title").click()
    entry = sidebar.get_by_role("button", name="Morning arm study")
    expect(entry).to_be_visible()
    search = sidebar.get_by_role("searchbox")
    search.fill("planner")
    expect(entry).not_to_be_visible()
    search.fill("ARM")
    expect(entry).to_be_visible()
    sidebar.get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Keep conversation").click()
    expect(entry).to_be_visible()
    sidebar.get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Delete conversation", exact=True).click()
    expect(entry).not_to_be_visible()
    page.reload()
    expect(sidebar).to_contain_text("No saved conversations")


def test_new_workspace_tabs_keep_independent_drafts_under_one_login(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True), tmp_path)
    first = {"X-Workspace-Tab": "a" * 32}
    second = {"X-Workspace-Tab": "b" * 32}
    first_id = owner.request("/api/session", **first)[1]["conversation"]
    model = upload(owner)[1]
    status, arm = owner.request("/api/campaign", campaign(model), **first)
    assert status == 200
    second_profile = owner.request("/api/session", **second)[1]
    second_id = second_profile["conversation"]
    assert second_id != first_id and second_profile["revision"] == 0
    assert owner.request("/api/campaign", campaign(model, "mock-sim"), **second)[0] == 200
    assert owner.request("/api/approve", {"id": arm["id"], "digest": arm["digest"]}, **first)[0] == 503
    assert owner.request(LIST + "/" + first_id)[1]["draft"]["simulator"] == "mujoco"
    assert owner.request(LIST + "/" + second_id)[1]["draft"]["simulator"] == "mock-sim"


def test_another_listener_cannot_remove_a_running_conversation(account_site, tmp_path):
    from test_account_sessions import StalledWorker, proposal
    worker = StalledWorker()
    owner = first_admin(account_site(offline_demo=True, demo_worker=worker), tmp_path)
    draft = proposal(owner)
    other = demo_user(account_site(offline_demo=True), "alex")
    item, = other.request(LIST)[1]
    deletion = LIST + "/" + item["id"] + "/delete"
    data = {"revision": item["revision"], "confirm": True}
    try:
        assert owner.request("/api/approve", draft)[0] == 202
        assert worker.started.wait(2)
        assert other.request(deletion, data)[0] == 409
    finally:
        worker.release.set()
    for attempt in range(50):
        if owner.request("/api/runs/" + draft["id"])[1]["status"] == "complete":
            break
    assert other.request(deletion, data)[0] == 200


def test_complete_transcript_survives_sign_out_even_when_the_provider_fails(account_site, tmp_path, agent):
    owner = first_admin(account_site(offline_demo=True, llm_config=agent.config), tmp_path)
    agent.answer = {"simulator": "mujoco"}
    ask(owner, "Plan a MuJoCo test")
    for number in range(6):
        ask(owner, "Review option " + str(number))
    agent.status = 503
    assert ask(owner, "What next?")["fallback"]
    sent = agent.received[-1]["messages"]
    assert len(sent[1:-1]) == 12
    assert "Plan a MuJoCo test" not in str(sent)
    assert sent[1] == {"role": "user", "content": "Review option 0"}
    assert sent[-1] == {"role": "user", "content": "What next?"}
    assert owner.request("/api/end-session", {})[0] == 200
    again = demo_user(account_site(offline_demo=True, llm_config=agent.config), "alex")
    item, = again.request(LIST)[1]
    assert item["title"] == "Plan a MuJoCo test"
    reopened = again.request(LIST + "/" + item["id"] + "/open", {})[1]
    assert reopened["draft"] == {"simulator": "mujoco"}
    messages = reopened["messages"]
    assert len(messages) == 16
    assert messages[0] == {"role": "user", "content": "Plan a MuJoCo test"}
    assert messages[1]["role"] == "assistant" and "Which model" in messages[1]["content"]
    assert messages[-2] == {"role": "user", "content": "What next?"}
    assert "Advanced setup" in messages[-1]["content"]
    agent.status = 200
    agent.answer = {"environments": ["long-arm"]}
    follow_up = ask(again, "Try the long arm")
    assert follow_up["draft"] == {"simulator": "mujoco", "environments": ["long-arm"]}
    assert "What next?" in str(agent.received[-1]["messages"])
    assert "Plan a MuJoCo test" not in str(agent.received[-1]["messages"])
    sent = agent.received[-1]["messages"]
    assert sent[0]["role"] == "system"
    assert sent[1:-1] == messages[4:16]
    assert sent[-1] == {"role": "user", "content": "Try the long arm"}


def test_chat_reply_returns_to_its_originating_tab_after_waiting(account_site, tmp_path, agent):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    owner = first_admin(account_site(offline_demo=True, llm_config=agent.config), tmp_path)
    first = {"X-Workspace-Tab": "a" * 32}
    second = {"X-Workspace-Tab": "b" * 32}
    first_id = owner.request("/api/session", **first)[1]["conversation"]
    entered, resume = threading.Event(), threading.Event()

    def delayed():
        entered.set()
        resume.wait(6)
        return {"simulator": "mujoco"}

    agent.answer = delayed
    with ThreadPoolExecutor() as executor:
        turn = executor.submit(owner.request, CHAT, {"conversation": first_id, "message": "Arm test"}, **first)
        try:
            assert entered.wait(4)
            assert owner.request("/api/session", **second)[1]["conversation"] != first_id
        finally:
            resume.set()
        assert turn.result()[0] == 200
    item, = owner.request(LIST)[1]
    assert item["id"] == first_id
    assert owner.request(LIST + "/" + first_id)[1]["draft"] == {"simulator": "mujoco"}


def test_reopening_the_conversation_in_chrome_restores_both_sides_of_the_chat(
        account_site, tmp_path, agent, browser_workspace):
    from playwright.sync_api import expect
    from test_workspace_chat_page import say

    base = account_site(offline_demo=True, llm_config=agent.config)
    first_admin(base, tmp_path)
    page = browser_workspace(base, "alex")
    agent.answer = {"simulator": "mujoco"}
    say(page, "Compare the arms")
    sidebar = page.get_by_role("complementary", name="Conversations")
    entry = sidebar.get_by_role("button", name="Compare the arms")
    expect(entry).to_be_visible()
    sidebar.get_by_role("button", name="New chat").click()
    expect(page.locator("#chat-log")).not_to_contain_text("Compare the arms")
    entry.click()
    expect(page.locator("#chat-log .user")).to_have_text("Compare the arms")
    expect(page.locator("#chat-log .agent")).to_contain_text("Which model")
    agent.answer = {"environments": ["long-arm"]}
    say(page, "Try long-arm")
    expect(page.locator("#chat-log .user")).to_have_count(2)
    expect(entry).to_be_visible()
    page.locator("#end-session").click()
    expect(page.locator("#sign-in")).to_be_visible()
    # Reading a saved transcript remains possible without a configured provider.
    offline = browser_workspace(account_site(offline_demo=True), "alex")
    offline.get_by_role("button", name="Compare the arms").click()
    expect(offline.locator("#chat-log")).to_contain_text("Try long-arm")
    expect(offline.locator("#chat-log")).to_contain_text("Which model")
    expect(offline.locator("#advanced-setup")).to_be_visible()


def test_reopened_conversation_accepts_a_follow_up_while_the_sidebar_refreshes(
        account_site, tmp_path, agent, browser_workspace):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True, llm_config=agent.config)
    owner = first_admin(base, tmp_path)
    agent.answer = {"simulator": "mujoco"}
    ask(owner, "Compare the arms")
    page = browser_workspace(base, "alex")
    entry = page.locator("#chat-list").get_by_role("button", name="Compare the arms")
    expect(entry).to_be_visible()
    delayed = []
    page.route("**/api/conversations?q=*", lambda route: delayed.append(route), times=1)
    with page.expect_request("**/api/conversations?q=*"):
        entry.click()
    try:
        expect(page.locator("#chat-log .agent")).to_contain_text("Which model")
        agent.answer = {"environments": ["long-arm"]}
        page.locator("#chat-input").fill("Try long-arm")
        assert page.locator("#chat-input").input_value() == "Try long-arm"
        with page.expect_response("**/api/workspace/chat") as reply:
            page.locator("#send-chat").click()
        assert reply.value.json()["draft"] == {"simulator": "mujoco", "environments": ["long-arm"]}
    finally:
        delayed[0].continue_()
    expect(page.locator("#chat-log .user")).to_have_text(["Compare the arms", "Try long-arm"])


def test_upload_reply_survives_reopening_without_replacing_the_first_request_title(
        account_site, tmp_path, agent):
    owner = first_admin(account_site(offline_demo=True, llm_config=agent.config), tmp_path)
    model = upload(owner)[1]
    ask(owner, upload=model["id"])
    item, = owner.request(LIST)[1]
    assert item["title"] == "Reach.npz"
    path = LIST + "/" + item["id"]
    messages = owner.request(path)[1]["messages"]
    assert messages[0] == {"role": "user", "content": "Uploaded Reach.npz"}
    assert messages[1]["role"] == "assistant" and "Which simulator" in messages[1]["content"]
    agent.answer = {"simulator": "mujoco"}
    ask(owner, "Test this arm")
    assert owner.request(path)[1]["title"] == "Test this arm"


@pytest.mark.parametrize("source", ["models", "model-links"])
def test_late_model_response_cannot_edit_the_next_conversation(
        account_site, tmp_path, agent, browser_workspace, source):
    from playwright.sync_api import expect
    from test_workspace_chat_page import say
    from worker_fixture import LINK, metadata

    base = account_site(offline_demo=True, llm_config=agent.config, named_models={"Lab arm": LINK},
                        model_metadata=metadata)
    owner = first_admin(base, tmp_path)
    agent.answer = {"simulator": "mujoco"}
    ask(owner, "Original experiment")
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    before = owner.request(path)[1]
    page = browser_workspace(base, "alex")
    say(page, "Separate experiment")
    delayed = []

    def hold(route):
        response = route.fetch()
        assert response.ok
        delayed.append((route, response))

    page.route("**/api/" + source, hold, times=1)
    if source == "models":
        page.locator("#upload-model").set_input_files(POLICY)
    else:
        page.locator("#model-options summary").click()
        page.locator("#named-model").select_option("Lab arm")
    for _ in range(100):
        if delayed:
            break
        page.wait_for_timeout(25)
    route, response = delayed[0]
    page.locator("#chat-list").get_by_role("button", name="Original experiment").click()
    expect(page.locator("#chat-log")).to_contain_text("Original experiment")
    route.fulfill(response=response)
    expect(page.locator("#upload-model")).to_be_enabled()
    assert page.locator("#chat-log .user").all_text_contents() == ["Original experiment"]
    assert not page.locator("#model").input_value()
    assert owner.request(path)[1] == before


def test_suspension_during_model_lookup_prevents_a_late_saved_turn(account_site, tmp_path, agent):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from test_account_decisions import account, decision, pending
    from worker_fixture import LINK, metadata

    entered, resume = threading.Event(), threading.Event()

    def slow_source(url):
        entered.set()
        assert resume.wait(10)
        return metadata(url)

    base = account_site(offline_demo=True, llm_config=agent.config,
                        named_models={"Lab arm": LINK}, model_metadata=slow_source)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    agent.answer = {"simulator": "mujoco"}
    ask(owner, "Set up MuJoCo")
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    before = owner.request(path)[1]
    agent.answer = {"models": ["Lab arm"]}
    body = {"conversation": item["id"], "message": "Switch to Lab arm"}
    with ThreadPoolExecutor() as executor:
        request = executor.submit(owner.request, CHAT, body)
        try:
            assert entered.wait(5)
            assert admin.request("/api/admin/accounts", decision(account(admin), "suspend"))[0] == 200
            assert owner.request(path)[0] == 401
        finally:
            resume.set()
        assert request.result()[0] == 401
    assert admin.request("/api/admin/accounts", decision(account(admin), "reinstate"))[0] == 200
    assert demo_user(base).request(path) == (200, before)


def test_reload_restores_the_conversation_while_following_a_queued_second_run(
        account_site, tmp_path, agent, browser_workspace):
    from playwright.sync_api import expect
    from test_conversation_runs import evidence
    from test_machine_pool import check_in, enroll
    from test_pool_jobs import claim, finish, start
    from test_workspace_chat_page import say
    from test_workspace_layout import review_arm
    from testbed.worker_client import WorkerClient
    from worker_fixture import LINK, metadata

    base = account_site(offline_demo=True, llm_config=agent.config, named_models={"Lab arm": LINK},
                        model_metadata=metadata)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    page = browser_workspace(base, "alex")
    review_arm(page, agent)
    page.locator("#approve-test").click()
    expect(page.locator("#comparison")).to_contain_text("Queued")
    job = claim(worker)
    start(worker, job, "fetched")
    assert finish(worker, job, **evidence(job)) == {}
    expect(page.locator("#comparison")).to_contain_text("Complete")
    first = page.locator("#run-history").input_value()
    agent.answer = {"attacks": ["sensor-noise"]}
    say(page, "Use sensor-noise instead")
    expect(page.locator("#review-scenarios")).to_contain_text("sensor-noise")
    page.locator("#approve-test").click()
    expect(page.locator("#comparison")).to_contain_text("Queued")
    second = page.locator("#run-history").input_value()
    assert first != second

    page.reload()
    expect(page.locator("#comparison")).to_contain_text("Queued")
    expect(page.locator("#run-history option")).to_have_count(2)
    expect(page.locator("#run-history")).to_have_value(second)
    expect(page.locator("#cancel-test")).to_be_visible()
    expect(page.locator("#chat-log .user")).to_have_count(2)
    expect(page.locator("#chat-log")).to_contain_text("Use sensor-noise instead")
    expect(page.locator("#environment")).to_have_value("long-arm")
    expect(page.locator("#attack")).to_have_value("sensor-noise")
    page.locator("#run-history").select_option(first)
    expect(page.locator("#comparison")).to_contain_text("Complete")


def test_unfinished_checkpoint_selection_does_not_block_another_manual_review(
        account_site, tmp_path, browser_workspace):
    from playwright.sync_api import expect
    from test_account_model_links import HF, LINK, METADATA, POLICY as model

    sources = {METADATA + "?blobs=true": dict(HF, siblings=[model, dict(model, rfilename="second.npz")])}
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    owner = first_admin(base, tmp_path)
    assert owner.request("/api/campaign", campaign(upload(owner)[1]))[0] == 200
    page = browser_workspace(base, "alex")
    page.locator("#model-options summary").click()
    page.locator("#public-link").fill(LINK)
    page.locator("#check-model").click()
    expect(page.locator("#model-answer")).to_contain_text("Which checkpoint")
    page.locator("#chat-list").get_by_role("button", name="Reach.npz").click()
    expect(page.locator("#model-answer")).to_be_hidden()
    expect(page.locator("#model option:checked")).to_contain_text("Reach.npz")
    expect(page.locator("#attack")).to_be_enabled()
    page.locator("#attack").select_option("sensor-noise")
    expect(page.locator("#review-test")).to_be_enabled()
    page.locator("#review-test").click()
    expect(page.locator("#review-scenarios")).to_contain_text("sensor-noise")
