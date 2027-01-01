"""Signed-in Workspace against an offline recording provider and real session cookies."""
import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending
from test_workspace_chat import CHAT, agent, ask, isolated_home  # noqa: F401
from worker_fixture import LINK, metadata


@pytest.fixture
def lab(account_site, agent, tmp_path):
    base = account_site(offline_demo=True, llm_config=agent.config,
                        named_models={"Lab arm": LINK}, model_metadata=metadata)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    return base, admin, demo_user(base)


def test_approved_user_can_plan_a_test_with_the_configured_provider(lab, agent):
    _, _, user = lab
    agent.answer = {"simulator": "mujoco", "environments": ["long-arm"]}
    turn = ask(user, "Test the long arm in MuJoCo")
    assert turn["draft"] == {"simulator": "mujoco", "environments": ["long-arm"]}
    assert "Which model" in turn["reply"] and turn["proposal"] is None
    request, = agent.received
    assert request["messages"][-1] == {"role": "user", "content": "Test the long arm in MuJoCo"}
    assert [tool["function"]["name"] for tool in request["tools"]] == ["workspace_draft"]


def test_correction_replaces_the_pool_proposal_and_only_explicit_approval_starts_it(lab, agent):
    from test_machine_pool import check_in, enroll
    from test_plugin_models import upload
    from test_pool_workspace import approval
    from testbed.worker_client import WorkerClient

    base, admin, user = lab
    worker = enroll(base, admin, "Private bench")
    check_in(base, worker, simulators=["mujoco"])
    client = WorkerClient(base, worker["token"])
    model = upload(user)[1]
    assert ask(user, upload=model["id"])["draft"] == {"models": [model["id"]]}
    agent.answer = {"simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    initial = ask(user, "MuJoCo long arm with the default task and sensor-offset")["proposal"]
    assert initial and initial["pool"] and initial["launch"] is None
    agent.answer = {"attacks": ["sensor-noise"]}
    changed = ask(user, "Use sensor-noise instead")["proposal"]
    assert changed["models"] == [model] and changed["scenarios"] == ["sensor-noise"]
    assert user.request("/api/approve", approval(initial))[0] == 409
    assert client.post("/api/worker/claim", {"cached": []}) == {}
    assert user.request("/api/approve", approval(changed))[0] == 202
    assert client.post("/api/worker/claim", {"cached": []})["payload"]["request"]["scenarios"] == ["sensor-noise"]


def test_revoked_session_cannot_receive_an_outstanding_answer(lab, agent):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _, admin, user = lab
    entered, resume = threading.Event(), threading.Event()

    def delayed():
        entered.set()
        resume.wait(6)
        return {"simulator": "mujoco"}

    agent.answer = delayed
    conversation = user.request("/api/session")[1]["conversation"]
    with ThreadPoolExecutor() as executor:
        pending_reply = executor.submit(user.request, CHAT, {"conversation": conversation, "message": "Try MuJoCo"})
        try:
            assert entered.wait(4)
            assert admin.request("/api/admin/accounts", decision(account(admin), "suspend"))[0] == 200
        finally:
            resume.set()
        status, response = pending_reply.result()
        assert status == 401 and "draft" not in response


def test_stop_reply_dismisses_a_slow_answer_without_changing_the_draft(lab, agent):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _, _, user = lab
    entered, resume = threading.Event(), threading.Event()

    def delayed():
        entered.set()
        resume.wait(6)
        return {"simulator": "mujoco"}

    agent.answer = delayed
    conversation = user.request("/api/session")[1]["conversation"]
    with ThreadPoolExecutor() as executor:
        pending_reply = executor.submit(user.request, CHAT, {"conversation": conversation, "message": "Try MuJoCo"})
        try:
            assert entered.wait(4)
            status, cancelled = user.request(CHAT, {"conversation": conversation, "cancel": True})
            assert status == 200 and cancelled["draft"] == {}
        finally:
            resume.set()
        assert pending_reply.result()[0] == 409


def test_account_cli_accepts_an_explicit_provider_for_workspace_only(tmp_path, agent):
    import subprocess
    import sys

    args = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path),
            "--port", "0", "--llm-config", str(agent.config)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Account website at http://127.0.0.1:")
            admin = first_admin(line.split()[3], tmp_path)
            assert admin.request("/api/session")[1]["chat"] == "Workspace chat"
            agent.answer = {"simulator": "mujoco"}
            assert ask(admin, "Try MuJoCo")["draft"]["simulator"] == "mujoco"
            for path in ("/api/tools", "/api/machines", "/api/agent-llm", "/api/command"):
                assert admin.request(path)[0] == 404
        finally:
            server.terminate()


def test_planning_reads_only_manifests_without_loading_plugin_code(tmp_path, agent):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    from test_plugin_models import upload

    repo = Path(__file__).resolve().parents[1]
    # Keep the isolated provider state and empty secrets fixture outside this checkout.
    checkout = tmp_path / "site"
    for folder in ("testbed", "model_types", "simulators", "test_plugins"):
        shutil.copytree(repo / folder, checkout / folder)
    (checkout / "scripts").mkdir()
    shutil.copy(repo / "scripts/account_ui.py", checkout / "scripts")
    marker = tmp_path / "loaded-adapter"
    (checkout / "model_types/vla/adapters.py").write_text(f"open({str(marker)!r}, 'w').close()")
    args = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path),
            "--port", "0", "--llm-config", str(agent.config)]
    with subprocess.Popen(args, cwd=checkout, stdout=subprocess.PIPE, text=True) as server:
        try:
            user = first_admin(server.stdout.readline().split()[3], tmp_path)
            ask(user, upload=upload(user)[1]["id"])
            agent.answer = {"simulator": "mujoco", "environments": ["long-arm"],
                            "tasks": ["default"], "attacks": ["sensor-offset"]}
            assert ask(user, "Test the long arm with sensor offset in MuJoCo")["proposal"]
            assert not marker.exists()
        finally:
            server.terminate()


@pytest.mark.parametrize("config", ["missing", "bad-json", "missing-endpoint", "unsupported",
                                    "external", "credentials", "missing-key", "paid-fallback"])
def test_unavailable_or_unsafe_configuration_keeps_manual_setup_only(config, agent, tmp_path, account_site):
    import json

    path = tmp_path / "provider.json"
    data = json.loads(agent.config.read_text())
    if config == "missing-endpoint":
        del data["options"]["base_url"]
    if config == "unsupported":
        data["backend"] = "claude-cli"
    if config == "external":
        data["options"]["base_url"] = "https://provider.invalid/v1"
    if config == "credentials":
        data["options"]["base_url"] = "http://example@127.0.0.1/v1"
    if config == "missing-key":
        data["api_key_secret"] = "NO_SUCH_WORKSPACE_KEY"
    if config == "paid-fallback":
        data["fallback"] = "paid"
    if config != "missing":
        path.write_text("{" if config == "bad-json" else json.dumps(data))
    admin = first_admin(account_site(offline_demo=True, llm_config=path), tmp_path)
    assert admin.request("/api/session")[1]["chat"] is None
    assert admin.request("/api/models") == (200, [])
    assert admin.request(CHAT, {"message": "Choose a test"})[0] == 404
    assert agent.received == []


@pytest.mark.parametrize("choice", ["Lab arm", LINK])
def test_chat_pins_an_explicit_model_and_keeps_the_revision_for_corrections(lab, agent, choice):
    from worker_fixture import REVISION

    _, _, user = lab
    agent.answer = {"models": [choice], "simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    first = ask(user, f"Test {choice} in MuJoCo, long arm default task with sensor-offset")
    assert first["proposal"], first["reply"]
    model, = first["proposal"]["models"]
    assert model["manifest"]["revision"] == REVISION and model["manifest"]["checkpoint"] == "arm.npz"
    assert "Lab arm" in str(agent.received[0]["messages"][0])
    agent.answer = {"attacks": ["sensor-noise"]}
    corrected = ask(user, "Use sensor-noise instead")
    assert corrected["proposal"]["models"] == [model]
    assert user.request("/api/models") == (200, [model])


@pytest.fixture
def browser_workspace():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error:
            pytest.skip("Chrome unavailable")

        def open_workspace(base, username="maya"):
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(base)
            page.locator("#sign-in").click()
            page.locator("#demo-user").select_option(username)
            page.locator("#demo-continue").click()
            page.locator("#open-workspace").click()
            sync_api.expect(page.locator("#upload-model")).to_be_enabled()
            return page

        yield open_workspace
        browser.close()


def test_chat_review_and_provider_failure_keep_linked_setup_editable_in_chrome(lab, agent, browser_workspace):
    from playwright.sync_api import expect
    from test_workspace_chat_page import say

    page = browser_workspace(lab[0])
    agent.answer = {"models": ["Lab arm"], "simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    say(page, "Test Lab arm in MuJoCo, long arm, default task with sensor-offset")
    expect(page.locator("#test-review")).to_be_visible()
    expect(page.locator("#review-model")).to_contain_text("Lab arm")
    expect(page.locator("#approve-test")).to_be_disabled()
    agent.status = 503
    assert say(page, "Could you explain this task?")["fallback"]
    expect(page.locator("#chat-log")).to_contain_text("Advanced setup")
    expect(page.locator("#model")).to_be_visible()
    expect(page.locator("#model option:checked")).to_contain_text("Lab arm")
    expect(page.locator("#environment")).to_have_value("long-arm")
    expect(page.locator("#attack")).to_have_value("sensor-offset")
    page.locator("#attack").select_option("sensor-noise")
    page.locator("#review-test").click()
    expect(page.locator("#review-scenarios")).to_contain_text("sensor-noise")
    assert len(agent.received) == 2


def test_no_provider_explains_manual_setup_and_keeps_model_input_in_chrome(
        browser_workspace, account_site, tmp_path):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True, model_metadata=metadata)
    first_admin(base, tmp_path)
    page = browser_workspace(base, "alex")
    expect(page.locator("#chat-unavailable")).to_be_visible()
    expect(page.locator("#chat-unavailable")).to_contain_text("Advanced setup")
    page.locator("#chat-input").fill(LINK)
    page.locator("#send-chat").click()
    expect(page.locator("#model")).to_contain_text("arm.npz")
    expect(page.locator("#model")).to_be_visible()


def test_picking_a_checkpoint_in_chrome_completes_the_same_chat(
        agent, browser_workspace, account_site, tmp_path):
    from playwright.sync_api import expect
    from test_workspace_chat_page import say

    def options(url):
        source = metadata(url)
        source["siblings"].append({"rfilename": "other.npz", "size": 33, "blobId": "f" * 40})
        return source

    base = account_site(offline_demo=True, llm_config=agent.config, model_metadata=options)
    first_admin(base, tmp_path)
    page = browser_workspace(base, "alex")
    agent.answer = {"models": [LINK], "simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    say(page, f"Try {LINK} in MuJoCo long arm, default task with sensor-offset")
    expect(page.locator("#test-review")).to_be_hidden()
    page.get_by_role("button", name="other.npz", exact=False).click()
    expect(page.locator("#review-model")).to_contain_text("other.npz")
    expect(page.locator("#review-pairs")).to_contain_text("Long arm")
    expect(page.locator("#review-scenarios")).to_contain_text("sensor-offset")


def test_offline_provider_never_receives_a_configured_key(tmp_path, agent, account_site, monkeypatch):
    import json

    fixture = tmp_path / "synthetic"
    fixture.write_text("FIXTURE_KEY=offline-placeholder")
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(fixture))
    config = json.loads(agent.config.read_text())
    config["api_key_secret"] = "FIXTURE_KEY"
    agent.config.write_text(json.dumps(config))
    admin = first_admin(account_site(offline_demo=True, llm_config=agent.config), tmp_path)
    assert admin.request("/api/session")[1]["chat"] is None


def test_only_the_current_approved_conversation_reaches_the_provider(lab, agent, tmp_path, monkeypatch):
    from test_plugin_models import upload

    fixture = tmp_path / "synthetic"
    fixture.write_text("FIXTURE_KEY=offline-placeholder")
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(fixture))
    base, admin, user = lab
    mine = upload(user)[1]
    agent.answer = {"simulator": "mujoco"}
    ask(user, "Maya's private question")
    conversation = user.request("/api/session")[1]["conversation"]
    stale = {"conversation": conversation, "message": "Do not forward"}
    assert pending(base, "jo").request(CHAT, stale)[0] == 403
    assert admin.request(CHAT, stale)[0] == 409
    assert admin.request(CHAT, dict(stale, upload=mine["id"]))[0] == 409
    assert user.request(CHAT, stale, **{"X-CSRF-Token": admin.csrf})[0] == 403
    assert user.request(CHAT, dict(stale, message=LINK + "?token=private"))[0] == 400
    assert len(agent.received) == 1
    agent.answer = {"intent": "approve", "machine": "lab"}
    assert ask(admin, "Help with MuJoCo offline-placeholder")["fallback"]
    request = str(agent.received[-1])
    assert "Help with MuJoCo" in request
    for private in ("offline-placeholder", "FIXTURE_KEY", "Maya's private question", mine["name"],
                    mine["id"], mine["sha256"], admin.csrf, "alex@example.test", str(tmp_path)):
        assert private not in request
    assert admin.request("/api/approve", {})[0] == 409


def test_provider_timeout_returns_to_the_manual_draft_without_retrying(account_site, agent, tmp_path):
    import json
    import time

    def delayed():
        time.sleep(0.3)
        return {"simulator": "mock-sim"}

    config = json.loads(agent.config.read_text())
    config["options"]["timeout"] = 0.1
    agent.config.write_text(json.dumps(config))
    user = first_admin(account_site(offline_demo=True, llm_config=agent.config), tmp_path)
    agent.answer = {"simulator": "mujoco"}
    first = ask(user, "Use MuJoCo")
    agent.answer = delayed
    turn = ask(user, "Switch simulators")
    assert turn["fallback"] and turn["draft"] == first["draft"]
    assert len(agent.received) == 2


def test_opening_a_signed_in_chat_in_chrome_offers_test_planning_and_model_links(lab, browser_workspace):
    from playwright.sync_api import expect

    page = browser_workspace(lab[0])
    expect(page.locator("#chat-log")).to_contain_text("Describe")
    expect(page.locator("#chat-log")).to_contain_text("public link")
    expect(page.get_by_label("Describe your test")).to_be_editable()


def test_manual_revision_update_keeps_the_selected_model_in_chat(lab, agent):
    _, _, user = lab
    agent.answer = {"models": ["Lab arm"], "simulator": "mujoco", "environments": ["long-arm"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    first = ask(user, "Test Lab arm on the long arm in MuJoCo using sensor-offset")["proposal"]
    status, updated = user.request("/api/model-links", {"update": first["models"][0]["id"]})
    assert status == 200
    agent.answer = {"attacks": ["sensor-noise"]}
    corrected = ask(user, "Try sensor-noise instead")
    assert corrected["proposal"]["models"] == [updated["model"]]
