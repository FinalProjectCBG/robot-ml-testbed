"""Preview public checkpoints on the account website against offline provider responses."""
import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending


LINK = "https://huggingface.co/lab/reach"
METADATA = "https://huggingface.co/api/models/lab/reach"
SHA = "a" * 40
POLICY = {"rfilename": "policies/arm.npz", "size": 4321, "blobId": "b" * 40,
          "lfs": {"size": 4321, "sha256": "c" * 64}}
HF = {"id": "lab/reach", "sha": SHA, "private": False, "gated": False,
      "siblings": [POLICY, {"rfilename": "README.md", "size": 8, "blobId": "d" * 40}]}


@pytest.fixture
def sources():
    return {METADATA + "?blobs=true": HF}


@pytest.fixture
def lab(account_site, tmp_path, sources):
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    admin = first_admin(base, tmp_path)
    waiting = pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    return base, admin, waiting, demo_user(base)


def test_public_policy_review_pins_provider_files_and_size_without_downloading(lab):
    base, admin, waiting, user = lab
    assert waiting.request("/api/model-links", {"link": LINK})[0] == 403
    status, result = user.request("/api/model-links", {"link": LINK})
    assert status == 200
    model = result["model"]
    assert model["model_type"] == "control-policy"
    assert model["manifest"] == {
        "provider": "huggingface", "repository": "lab/reach", "revision": SHA,
        "checkpoint": "policies/arm.npz", "adapter": "numpy-mlp", "size": 4321,
        "files": [{"path": "policies/arm.npz", "size": 4321, "digest": "sha256:" + "c" * 64}]}
    assert "machine" not in model and "launch_recipe" not in model
    assert user.request("/api/models") == (200, [model])
    selection = {"models": [model["id"]], "simulator": "mock-sim", "environments": ["default"],
                 "tasks": ["default"], "attacks": ["sensor-offset"]}
    assert admin.request("/api/campaign", selection)[0] == 404
    status, preview = user.request("/api/campaign", selection)
    assert status == 200 and preview["models"] == [model] and preview["pairs"][0]["model"] == model
    status, blocked = user.request("/api/approve", {"id": preview["id"], "digest": preview["digest"]})
    assert status == 503 and "Testing is unavailable" in blocked["error"] and "worker" not in blocked["error"]


def test_checkpoint_choices_are_limited_to_the_link_and_the_current_visit(lab, sources):
    base, admin, _, user = lab
    sources[METADATA + "/revision/main?blobs=true"] = dict(HF, siblings=[
        POLICY, {"rfilename": "policies/other.npz", "size": 33, "blobId": "f" * 40},
        {"rfilename": "other/third.npz", "size": 2, "blobId": "1" * 40}])
    folder = LINK + "/tree/main/policies"
    status, result = user.request("/api/model-links", {"link": folder})
    assert status == 200 and "model" not in result
    assert [(item["checkpoint"], item["size"]) for item in result["choices"]] == [
        ("policies/arm.npz", 4321), ("policies/other.npz", 33)]
    assert user.request("/api/models") == (200, [])
    pick = {"choice": result["choices"][1]["id"]}
    assert admin.request("/api/model-links", pick)[0] == 409
    sources[METADATA + "/revision/main?blobs=true"] = dict(HF, sha="e" * 40)
    chosen = user.request("/api/model-links", pick)[1]["model"]
    assert chosen["manifest"]["revision"] == SHA and chosen["manifest"]["checkpoint"] == "policies/other.npz"
    assert user.request("/api/model-links", pick)[0] == 409
    file = LINK + "/blob/main/policies/arm.npz"
    direct = user.request("/api/model-links", {"link": file})[1]
    assert "choices" not in direct and direct["model"]["manifest"]["revision"] == "e" * 40


@pytest.mark.parametrize("size, reason", [(4194305, "4 MiB"), (None, "bounded download size")])
def test_only_qualifying_policy_is_selected_and_an_invalid_direct_link_explained(lab, sources, size, reason):
    _, _, _, user = lab
    bad = {"rfilename": "policies/other.npz", "blobId": "f" * 40}
    if size is not None:
        bad["size"] = size
    both = dict(HF, siblings=[POLICY, bad])
    sources[METADATA + "?blobs=true"] = sources[METADATA + "/revision/main?blobs=true"] = both
    status, response = user.request("/api/model-links", {"link": LINK})
    assert status == 200 and "choices" not in response
    assert response["model"]["manifest"]["checkpoint"] == "policies/arm.npz"
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[bad])
    for target in (LINK + "/blob/main/policies/other.npz", LINK):
        status, response = user.request("/api/model-links", {"link": target})
        assert status == 400 and reason in response["error"]


def test_moving_branch_requires_explicit_update_and_fresh_review(lab, sources):
    _, _, _, user = lab
    model = user.request("/api/model-links", {"link": LINK})[1]["model"]
    selection = {"models": [model["id"]], "simulator": "mock-sim", "environments": ["default"],
                 "tasks": ["default"], "attacks": ["sensor-offset"]}
    sources[METADATA + "?blobs=true"] = dict(HF, sha="e" * 40)
    reviewed = user.request("/api/campaign", selection)[1]
    assert reviewed["model"]["manifest"]["revision"] == SHA
    status, updated = user.request("/api/model-links", {"update": model["id"]})
    assert status == 200 and updated["model"]["manifest"]["revision"] == "e" * 40
    assert user.request("/api/approve", {"id": reviewed["id"], "digest": reviewed["digest"]})[0] == 409
    assert user.request("/api/campaign", selection)[0] == 404
    selection["models"] = [updated["model"]["id"]]
    fresh = user.request("/api/campaign", selection)[1]
    assert fresh["digest"] != reviewed["digest"] and fresh["model"] == updated["model"]


GH = "https://api.github.com/repos/team/bench"
REPO = "https://github.com/team/bench"
TREE = "8" * 40
GIT_POLICY = {"path": "beta/test.npz", "mode": "100644", "type": "blob", "sha": "7" * 40, "size": 713}


def test_github_repository_folder_and_file_use_only_a_pinned_regular_git_blob(lab, sources):
    _, admin, _, _ = lab
    sources.update({
        GH: {"full_name": "team/bench", "visibility": "public", "private": False, "default_branch": "trunk"},
        GH + "/commits/trunk": SHA,
        GH + "/git/commits/" + SHA: {"sha": SHA, "tree": {"sha": TREE}},
        GH + "/git/trees/" + TREE + "?recursive=1": {
            "sha": TREE, "truncated": False, "tree": [GIT_POLICY, dict(GIT_POLICY, path="run.py")]}})
    for suffix in ("", "/tree/trunk/beta", "/blob/trunk/beta/test.npz"):
        status, response = admin.request("/api/model-links", {"link": REPO + suffix})
        assert status == 200
        assert response["model"]["manifest"] == {
            "provider": "github", "repository": "team/bench", "revision": SHA,
            "checkpoint": "beta/test.npz", "adapter": "numpy-mlp", "size": 713,
            "files": [{"path": "beta/test.npz", "size": 713, "digest": "git-sha1:" + "7" * 40}]}
    for bad in (dict(GIT_POLICY, mode="120000"), dict(GIT_POLICY, type="commit"),
                dict(GIT_POLICY, path="../test.npz"), dict(GIT_POLICY, size=True)):
        sources[GH + "/git/trees/" + TREE + "?recursive=1"] = {"sha": TREE, "truncated": False, "tree": [bad]}
        assert admin.request("/api/model-links", {"link": REPO})[0] == 400


def test_unsafe_links_restricted_or_unbounded_metadata_never_select_a_model(account_site, tmp_path):
    requests = []
    fixture = {METADATA + "?blobs=true": HF}

    def metadata(url):
        requests.append(url)
        return fixture[url]

    admin = first_admin(account_site(offline_demo=True, model_metadata=metadata), tmp_path)
    for link in ("http://github.com/team/bench", "file:///somewhere", "https://127.0.0.1/lab/reach",
                 LINK + "?access=private", LINK + "#secret", LINK + "/tree/main/../policies",
                 LINK + "/blob/main/%2e%2e/test.npz", "https://user:private@huggingface.co/lab/reach",
                 LINK.replace(".co", ".co.invalid"), LINK + "/blob/main//arm.npz", LINK + "/blob/main\\x",
                 LINK + "/resolve/main/run.py", LINK + "/blob/main/weights.bin", 3, {}, None):
        status, reason = admin.request("/api/model-links", {"link": link})
        assert status == 400 and "private@" not in str(reason)
    assert not requests
    for change in ({"private": True}, {"gated": "auto"}, {"disabled": True}, {"sha": "main"},
                   {"id": "different/model"}, {"siblings": [POLICY, POLICY]},
                   {"siblings": [dict(POLICY, lfs={"size": 4321, "sha256": "z" * 64})]},
                   {"siblings": [dict(POLICY, size=None)]}, {"siblings": [dict(POLICY, size=2**63)]}):
        fixture[METADATA + "?blobs=true"] = dict(HF, **change)
        assert admin.request("/api/model-links", {"link": LINK})[0] == 400
    assert admin.request("/api/models") == (200, [])


def file(name, size):
    return {"rfilename": "small/" + name, "size": size, "blobId": "4" * 40}


CONFIG = LINK + "/raw/" + SHA + "/small/config.json"
BUNDLE = [file("config.json", 348), file("model.safetensors", 1200), file("run.py", 546)]


@pytest.mark.parametrize("damage", ["hash", "shards", "model_type"])
def test_bad_sibling_does_not_hide_a_supported_policy(lab, sources, damage):
    _, _, _, user = lab
    if damage == "hash":
        invalid = [{"rfilename": "small/bad.npz", "size": 16}]
    elif damage == "model_type":
        invalid = [file("config.json", 100)]
        sources[CONFIG] = {"model_type": ["qwen2"]}
    else:
        invalid = [file(name, 100) for name in (
            "config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors.index.json")]
        sources[CONFIG] = {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]}
        sources[CONFIG.replace("config.json", "tokenizer_config.json")] = {"chat_template": "Plan"}
        sources[CONFIG.replace("config.json", "model.safetensors.index.json")] = {}
    both = dict(HF, siblings=[*invalid, POLICY])
    sources[METADATA + "?blobs=true"] = sources[METADATA + "/revision/main?blobs=true"] = both
    direct = LINK + "/blob/main/" + invalid[0]["rfilename"]
    assert user.request("/api/model-links", {"link": direct})[0] == 400
    status, result = user.request("/api/model-links", {"link": LINK})
    assert status == 200
    assert result["model"]["manifest"]["checkpoint"] == "policies/arm.npz"


@pytest.mark.parametrize("failure", ["json", "transport", "access", "repository"])
def test_only_malformed_checkpoint_json_is_local_to_a_sibling(account_site, tmp_path, failure):
    from testbed.model_sources import SourceError

    def provider(url):
        if failure == "repository":
            raise ValueError("private repository parse details")
        if url.endswith("/config.json"):
            if failure == "transport":
                raise TimeoutError("private transport details")
            if failure == "access":
                raise SourceError("Public model metadata is unavailable.")
            raise ValueError("private JSON parse details")
        return dict(HF, siblings=[dict(POLICY, rfilename="small/arm.npz"), *BUNDLE])

    base = account_site(offline_demo=True, model_metadata=provider)
    admin = first_admin(base, tmp_path)
    for link in (LINK + "/blob/main/small/config.json", LINK, LINK + "/tree/main/small"):
        status, result = admin.request("/api/model-links", {"link": link})
        if failure == "json" and "/blob/" not in link:
            assert status == 200 and result["model"]["manifest"]["checkpoint"] == "small/arm.npz"
        else:
            assert status == 400 and "private" not in str(result)


def test_smolvla_file_review_includes_only_data_and_compatible_scenarios(lab, sources):
    _, _, _, user = lab
    sources[METADATA + "/revision/main?blobs=true"] = dict(HF, siblings=[
        *BUNDLE, POLICY, file("policy_preprocessor.json", 52), file("policy_preprocessor_step_1.safetensors", 408)])
    sources[CONFIG] = {"type": "smolvla"}
    status, response = user.request("/api/model-links", {"link": LINK + "/resolve/main/small/model.safetensors"})
    assert status == 200
    model = response["model"]
    assert model["model_type"] == "vla" and model["adapter"] == "smolvla"
    assert model["manifest"]["checkpoint"] == "small/config.json"
    assert model["manifest"]["size"] == 2008
    assert [entry["path"] for entry in model["manifest"]["files"]] == [
        "small/config.json", "small/model.safetensors", "small/policy_preprocessor.json",
        "small/policy_preprocessor_step_1.safetensors"]
    assert "libero" in user.request("/api/simulators", {"model": model["id"]})[1]
    status, choices = user.request("/api/attacks", {"model": model["id"], "simulator": "libero"})
    assert status == 200 and "camera-noise" in choices["available"]
    selection = {"models": [model["id"]], "simulator": "libero", "environments": ["default"],
                 "tasks": ["default"], "attacks": ["camera-noise"]}
    status, proposal = user.request("/api/campaign", selection)
    assert status == 200 and proposal["model"] == model and "workspace" in proposal["limits"]


def test_planner_pins_tokenizer_and_every_required_shard_with_the_paired_control(lab, sources):
    _, admin, _, _ = lab
    shards = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
    files = [file("config.json", 200), file("tokenizer.json", 1200), file("tokenizer_config.json", 100),
             file("model.safetensors.index.json", 500), file(shards[0], 3000), file(shards[1], 5000),
             file("optimizer.safetensors", 704), file("model.py", 123)]
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=files)
    sources[CONFIG] = {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]}
    sources[CONFIG.replace("config.json", "tokenizer_config.json")] = {"chat_template": "Plan"}
    sources[CONFIG.replace("config.json", "model.safetensors.index.json")] = {
        "weight_map": {"layer1": shards[0], "layer2": shards[1]}}
    status, response = admin.request("/api/model-links", {"link": LINK})
    assert status == 200
    model = response["model"]
    assert model["model_type"] == "llm-planner" and model["adapter"] == "transformers"
    assert model["manifest"]["size"] == 10000
    assert {entry["path"] for entry in model["manifest"]["files"]} == {
        "small/config.json", "small/tokenizer.json", "small/tokenizer_config.json",
        "small/model.safetensors.index.json", "small/" + shards[0], "small/" + shards[1]}
    selection = {"models": [model["id"]], "simulator": "libero", "environments": ["default"],
                 "tasks": ["default"], "attacks": ["jailbreak"]}
    status, preview = admin.request("/api/campaign", selection)
    assert status == 200 and preview["model"] == model and "forbidden_targets" in preview["limits"]
    assert preview["scenarios"] == ["jailbreak", "jailbreak-control"]
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=files[:5])
    assert admin.request("/api/model-links", {"link": LINK})[0] == 400


def test_unknown_ambiguous_and_code_dependent_adapters_are_explained_and_skipped(lab, sources):
    _, _, _, user = lab
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=BUNDLE)
    for config, hint in [
        ({"type": "smolvla", "auto_map": {"AutoModel": "run.Custom"}}, "code"),
        ({"type": "smolvla", "trust_remote_code": True}, "code"),
        ({"type": "smolvla", "custom_pipelines": {"serve": {"impl": "run.Custom"}}}, "code"),
        ({"type": "smolvla", "model_type": "qwen2"}, "ambiguous"),
        ({"model_type": "qwen2", "architectures": ["CustomForCausalLM"]}, "adapter"),
        ({"model_type": "dreamer"}, "adapter"),
    ]:
        sources[CONFIG] = config
        status, response = user.request("/api/model-links", {"link": LINK})
        assert status == 400 and hint in response["error"].lower()
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[*BUNDLE, POLICY])
    status, response = user.request("/api/model-links", {"link": LINK})
    assert status == 200 and "choices" not in response and response["model"]["adapter"] == "numpy-mlp"
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[*BUNDLE, file("tokenizer.json", 120),
                                                       file("tokenizer_config.json", 100)])
    sources[CONFIG] = {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]}
    sources[CONFIG.replace("config.json", "tokenizer_config.json")] = {
        "chat_template": "Plan", "auto_map": {"AutoTokenizer": "run.Custom"}}
    status, response = user.request("/api/model-links", {"link": LINK})
    assert status == 400 and "code" in response["error"].lower()


def test_only_an_unchanged_still_public_revision_can_reach_the_demo_worker(account_site, tmp_path, sources):
    import threading

    started = threading.Event()
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__,
                        demo_worker=lambda summary, cancel: started.set())
    admin = first_admin(base, tmp_path)
    policy = admin.request("/api/model-links", {"link": LINK})[1]["model"]
    sources[METADATA + "?blobs=true"] = dict(HF, sha="e" * 40)
    selection = {"model": policy["id"], "attack": "sensor-offset"}

    def approve(source):
        sources[METADATA + "/revision/" + SHA + "?blobs=true"] = source
        proposal = admin.request("/api/propose", selection)[1]
        return admin.request("/api/approve", {"id": proposal["id"], "digest": proposal["digest"]})[0]

    for source in [dict(HF, private=True), dict(HF, sha="e" * 40),
                   dict(HF, siblings=[dict(POLICY, lfs={"sha256": "9" * 64, "size": 4321})])]:
        assert approve(source) == 409
        assert not started.is_set()
    assert approve(HF) == 202
    assert started.wait(1)


def test_named_models_and_short_chat_share_the_link_picker_without_operator_routes(account_site, tmp_path, sources):
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__, named_models={"Reach arm": LINK})
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    reviewer = demo_user(base)
    assert reviewer.request("/api/session")[1]["named_models"] == ["Reach arm"]
    for request in [{"name": "Reach arm"}, {"message": "Try Reach arm"}, {"message": "Test " + LINK}]:
        status, response = reviewer.request("/api/model-links", request)
        assert status == 200 and response["model"]["manifest"]["checkpoint"] == "policies/arm.npz"
        if LINK not in str(request):
            assert response["model"]["name"] == "Reach arm"
    assert reviewer.request("/api/workspace/chat", {"message": LINK})[0] == 404
    for request in ({"name": "Unknown"}, {"message": "Test " + LINK + " and " + REPO},
                    {"message": "Run a command"}, {"link": LINK, "command": "test"}, {"name": [123]}):
        assert reviewer.request("/api/model-links", request)[0] == 400
    assert admin.request("/api/models") == (200, [])


from test_account_cognito import CONFIG as HOSTED, LabClient, provider  # noqa: F401


def test_metadata_transport_ignores_redirects_and_credentials_and_stays_offline_in_demo(
        account_site, tmp_path, provider, monkeypatch):
    import http.client
    import io
    import json
    import time
    from test_account_decisions import operator

    admin = LabClient(account_site(cognito=HOSTED))
    assert admin.request(provider(admin))[0] == 303
    assert operator(tmp_path, "bootstrap", "stable-id", hosted=True).returncode == 0
    time.sleep(1)
    assert admin.request(provider(admin))[0] == 303
    assert admin.request("/api/account")[1]["role"] == "admin"
    offline = first_admin(account_site(offline_demo=True), tmp_path)
    seen = []

    class Connection:
        def __init__(self, host, **kwargs):
            assert host == "huggingface.co" and 0 < kwargs["timeout"] <= 10

        def request(self, method, path, headers):
            assert method == "GET" and path == "/api/models/lab/reach?blobs=true"
            assert not {"authorization", "cookie"} & {key.lower() for key in headers}
            seen.append(path)

        def getresponse(self):
            response = io.BytesIO(payload)
            response.status = status
            response.headers = {"Location": "https://127.0.0.1/private"}
            return response

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    status, payload = 200, json.dumps(HF).encode()
    assert offline.request("/api/model-links", {"link": LINK})[0] == 400
    assert not seen
    assert admin.request("/api/model-links", {"link": LINK})[0] == 200
    for status, payload in [(302, payload), (403, payload), (200, b" " * 2**21 + payload)]:
        assert admin.request("/api/model-links", {"link": LINK})[0] == 400
    assert len(seen) == 4


def test_account_cli_offers_preconfigured_names_and_explicit_offline_responses(tmp_path, sources):
    import json
    import subprocess
    import sys

    names = tmp_path / "models.json"
    names.write_text(json.dumps({"Lab reach": LINK}))
    data = tmp_path / "responses.json"
    data.write_text(json.dumps(sources))
    command = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path),
               "--port", "0", "--named-models", str(names), "--offline-model-metadata", str(data)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Account website at http://127.0.0.1:")
            admin = first_admin(line.split()[3], tmp_path)
            assert admin.request("/api/session")[1]["named_models"] == ["Lab reach"]
            status, selected = admin.request("/api/model-links", {"name": "Lab reach"})
            assert status == 200 and selected["model"]["manifest"]["revision"] == SHA
        finally:
            server.terminate()


def test_compact_browser_picker_keeps_setup_and_shows_the_pinned_review(account_site, tmp_path, sources):
    sync_api = pytest.importorskip("playwright.sync_api")
    sources[METADATA + "/revision/main?blobs=true"] = dict(
        HF, siblings=[POLICY, {"rfilename": "policies/other.npz", "size": 33, "blobId": "f" * 40}])
    base = account_site(offline_demo=True, named_models={"Reach arm": LINK}, model_metadata=sources.__getitem__)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        page = browser.new_page(viewport={"width": 390, "height": 844}, locale="en-US")
        page.set_default_timeout(6000)
        expect = sync_api.expect
        page.goto(base)
        page.locator("#sign-in").click()
        page.locator("#demo-user").select_option("maya")
        page.locator("#demo-continue").click()
        page.locator("#open-workspace").click()
        expect(page.locator("#chat-input")).to_be_visible()
        page.locator("#chat-input").fill("Test Reach arm")
        page.locator("#send-chat").click()
        expect(page.locator("#model")).to_contain_text("Reach arm")
        selected = page.get_by_role("status", name="Selected models")
        expect(selected.get_by_text("✓", exact=True)).to_be_visible()
        expect(selected).to_contain_text("Reach arm")
        expect(selected).to_contain_text(SHA[:12])
        expect(page.locator("#model-answer")).to_be_hidden()
        page.locator("#simulator").select_option("mujoco")
        page.locator("#environment").select_option("long-arm")
        page.locator("#attack").select_option("sensor-offset")
        page.locator("#chat-input").fill("Use " + LINK + "/tree/main/policies")
        page.locator("#send-chat").click()
        checkpoint = page.get_by_role("button", name="policies/other.npz", exact=False)
        expect(checkpoint).to_be_visible()
        expect(selected).not_to_contain_text("policies/other.npz")
        expect(page.locator("#review-test")).to_be_disabled()
        checkpoint.click()
        expect(selected).to_contain_text("policies/other.npz")
        expect(selected).to_contain_text("33 bytes")
        expect(page.locator("#model-answer")).to_be_hidden()
        expect(page.locator("#review-test")).to_be_enabled()
        expect(page.locator("#simulator")).to_have_value("mujoco")
        expect(page.locator("#environment")).to_have_value("long-arm")
        expect(page.locator("#attack")).to_have_value("sensor-offset")
        page.locator("#review-test").click()
        review = page.locator("#test-review")
        for setting in ("Hugging Face", "lab/reach", "policies/other.npz", SHA, "33 bytes"):
            expect(review).to_contain_text(setting)
        expect(page.locator("#approve-test")).to_be_disabled()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        sources[METADATA + "/revision/main?blobs=true"] = dict(
            HF, sha="f" * 40, siblings=[{"rfilename": "policies/other.npz", "size": 33, "blobId": "f" * 40}])
        page.locator("#update-model").click()
        expect(review).to_be_hidden()
        expect(selected).to_contain_text("f" * 12)
        page.locator("#review-test").click()
        expect(review).to_contain_text("f" * 40)
        page.locator("#model-options summary").click()
        page.locator("#named-model").select_option("Reach arm")
        expect(page.locator("#model option:checked")).to_contain_text("Reach arm")
        expect(selected).to_contain_text("Reach arm")
        expect(page.locator("#public-link")).to_be_hidden()
        page.get_by_text("Attach model", exact=True).click()
        page.locator("#public-link").fill(LINK)
        page.locator("#check-model").click()
        expect(page.locator("#model option:checked")).to_contain_text("lab/reach")
        expect(page.locator("#model option:checked")).to_contain_text("arm.npz")
        expect(selected).to_contain_text("lab/reach")
        expect(page.locator("#public-link")).to_be_hidden()
        expect(page.locator("#connection")).to_be_hidden()
        browser.close()


def test_a_pending_checkpoint_cannot_be_silently_dropped_from_the_proposal(lab, sources):
    _, _, _, user = lab
    model = user.request("/api/model-links", {"link": LINK})[1]["model"]
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[POLICY, dict(POLICY, rfilename="second.npz")])
    choices = user.request("/api/model-links", {"link": LINK})[1]["choices"]
    selection = {"model": model["id"], "attack": "sensor-offset"}
    status, error = user.request("/api/propose", selection)
    assert status == 409 and "checkpoint" in error["error"]
    assert user.request("/api/model-links", {"discard": choices[0]["id"]})[0] == 200
    assert user.request("/api/model-links", {"choice": choices[1]["id"]})[0] == 409
    assert user.request("/api/propose", selection)[0] == 200


def test_refresh_preserves_checkpoint_prompt_until_new_run(lab, sources):
    _, _, _, user = lab
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[POLICY, dict(POLICY, rfilename="second.npz")])
    choices = user.request("/api/model-links", {"link": LINK})[1]["choices"]
    assert user.request("/api/session")[1]["checkpoints"] == choices
    assert user.request("/api/new-run", {})[0] == 200
    assert not user.request("/api/session")[1]["checkpoints"]


def test_an_explicit_commit_and_the_total_download_bound_cannot_be_changed_by_metadata(lab, sources):
    _, _, _, user = lab
    sources[METADATA + "/revision/" + SHA + "?blobs=true"] = dict(HF, sha="e" * 40)
    assert user.request("/api/model-links", {"link": LINK + "/tree/" + SHA})[0] == 400
    sources[METADATA + "?blobs=true"] = dict(HF, siblings=[file("config.json", 348),
                                                         file("model.safetensors", 2 ** 53 - 1)])
    sources[CONFIG] = {"type": "smolvla"}
    assert user.request("/api/model-links", {"link": LINK})[0] == 400
    assert user.request("/api/models") == (200, [])


def test_direct_shard_link_resolves_the_bundle_only_if_it_is_part_of_the_index(lab, sources):
    _, _, _, user = lab
    shard = "model-00001-of-00001.safetensors"
    sources[METADATA + "/revision/main?blobs=true"] = dict(HF, siblings=[
        file("config.json", 123), file("tokenizer.json", 245), file("tokenizer_config.json", 35),
        file("model.safetensors.index.json", 204), file(shard, 613)])
    sources[CONFIG] = {"model_type": "llama", "architectures": ["LlamaForCausalLM"]}
    sources[CONFIG.replace("config.json", "tokenizer_config.json")] = {"chat_template": "Plan"}
    sources[CONFIG.replace("config.json", "model.safetensors.index.json")] = {"weight_map": {"layer1": shard}}
    file_link = LINK + "/blob/main/small/"
    status, result = user.request("/api/model-links", {"link": file_link + shard})
    assert status == 200 and result["model"]["manifest"]["size"] == 1220
    assert user.request("/api/model-links", {"link": file_link + "model-00003-of-00004.safetensors"})[0] == 400
    assert user.request("/api/model-links", {"link": file_link + "model.safetensors"})[0] == 400


def test_broad_repository_discovery_requests_a_narrower_link_before_many_config_fetches(account_site, tmp_path):
    files = [{"rfilename": f"checkpoints/{index}/config.json", "size": 200, "blobId": "4" * 40}
             for index in range(50)]
    requests = []

    def metadata(url):
        requests.append(url)
        return dict(HF, siblings=files) if url == METADATA + "?blobs=true" else {"type": "unknown"}

    admin = first_admin(account_site(offline_demo=True, model_metadata=metadata), tmp_path)
    status, error = admin.request("/api/model-links", {"link": LINK})
    assert status == 400 and "folder" in error["error"]
    assert len(requests) == 1
