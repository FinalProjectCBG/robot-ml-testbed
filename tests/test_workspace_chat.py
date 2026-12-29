"""Workspace through its private HTTP API, with a scripted agent or a loopback stand-in."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_plugin_models import upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import finished, simulators  # noqa: F401
from test_plugin_uploads import catalog  # noqa: F401

CHAT = "/api/workspace/chat"
DEMO = "config/agent-llm.scripted-demo.json"


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "empty"))


def ask(client, message=None, **fields):
    conversation = client.request("/api/session")[1]["conversation"]
    if message:
        fields["message"] = message
    status, turn = client.request(CHAT, {"conversation": conversation, **fields})
    assert status == 200, turn
    return turn


def test_operator_can_enable_scripted_chat_and_collect_any_choice_first(tmp_path):
    args = [sys.executable, "-u", "scripts/chat_ui.py", "--plugin-role", "user", "--port", "0",
            "--out", str(tmp_path), "--llm-config", DEMO]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as server:
        try:
            client = visitor(server.stdout.readline().split()[3])
            assert client.request("/api/session")[1]["chat"] == "Scripted demo"
            turn = ask(client, "Test the three-joint arm in MuJoCo. Have it reach the target.")
            assert "model" in turn["reply"] and turn["reply"].count("?") == 1
            assert not turn["proposal"]
            assert turn["draft"] == {"simulator": "mujoco", "environments": ["three-joint-arm"],
                                     "tasks": ["default"]}
            assert client.request("/api/approve", {})[0] == 409
        finally:
            server.terminate()


def approval(proposal):
    fields = {key: proposal[key] for key in ("id", "digest")}
    if proposal["partial"]:
        fields["partial"] = True
    return fields


def test_upload_finishes_the_draft_and_a_correction_replaces_the_review(plugin_site):
    client = visitor(plugin_site(llm_config=DEMO))
    ask(client, "Test the three-joint arm in MuJoCo. Have it reach the target.")
    path = Path("models/three_joint_policy.npz")
    model = upload(client, path.read_bytes(), path.name)[1]
    turn = ask(client, upload=model["id"])
    assert "scenario" in turn["reply"] and turn["reply"].count("?") == 1
    assert not turn["proposal"]
    faults = ask(client, "All faults")["proposal"]
    assert faults["counts"]["faults"] > 0 and not faults["counts"]["attacks"]
    changed = ask(client, "Use worst-of-k instead.")["proposal"]
    assert changed["models"] == [model] and changed["preset"]["label"] == "Three-joint arm"
    assert changed["scenarios"] == ["worst-of-k"] and changed["environment"] == "mujoco"
    assert client.request("/api/approve", approval(faults))[0] == 409
    assert client.request("/api/approve", {})[0] == 409


def test_an_unrelated_question_mentioning_faults_keeps_the_scripted_review(plugin_site):
    client = visitor(plugin_site(llm_config=DEMO))
    path = Path("models/three_joint_policy.npz")
    model = upload(client, path.read_bytes(), path.name)[1]
    ask(client, upload=model["id"])
    first = ask(client, "Test the three-joint arm in MuJoCo. Have it reach the target. Use worst-of-k.")
    assert first["proposal"]["scenarios"] == ["worst-of-k"]
    unrelated = ask(client, "How does the referee record all faults in a tennis match?")
    assert unrelated["draft"] == first["draft"]
    assert unrelated["preserve"] and not unrelated["proposal"] and "robot tests" in unrelated["reply"]
    assert ask(client, "All faults")["proposal"]["counts"]["faults"] > 0


@pytest.mark.parametrize("request_text", [
    "Please cancel this proposal.", "Could you cancel the review?", "Cancel the MuJoCo test.",
])
def test_scripted_cancellation_invalidates_the_proposal(plugin_site, request_text):
    client = visitor(plugin_site(llm_config=DEMO))
    path = Path("models/three_joint_policy.npz")
    model = upload(client, path.read_bytes(), path.name)[1]
    ask(client, upload=model["id"])
    review = ask(client, "Test the three-joint arm in MuJoCo. Have it reach the target. Use worst-of-k.")
    assert review["proposal"]
    unrelated = ask(client, "Please cancel this tennis match.")
    assert unrelated["preserve"] and unrelated["draft"] == review["draft"]
    cancelled = ask(client, request_text)
    assert "cancelled" in cancelled["reply"] and cancelled["draft"] == review["draft"]
    assert client.request("/api/approve", approval(review["proposal"]))[0] == 409


@pytest.fixture
def agent(tmp_path):
    """Script only responses outside the application, using the supported provider protocol."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            server.received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            result = server.answer
            if callable(result):
                result = result()
            self.send_response(server.status)
            self.end_headers()
            call = {"name": server.tool, "arguments": json.dumps(result)}
            reply = {"tool_calls": [{"id": "1", "function": call}]}
            self.wfile.write(json.dumps({"choices": [{"message": reply}]}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.received, server.status, server.tool = [], 200, "workspace_draft"
        server.config = tmp_path / "local.json"
        server.config.write_text(json.dumps({"backend": "openai-compatible", "model": "offline",
            "options": {"base_url": f"http://127.0.0.1:{server.server_port}/v1"}}))
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield server
        server.shutdown()


def test_provider_can_choose_registered_names_and_types_without_machine_access(plugin_site, agent):
    catalog = {"models": [{"name": "Lab planner", "model_type": "llm-planner",
                          "model": {"path": "/private/plan-file", "adapter": "api-planner"},
                          "limits": {"forbidden_targets": ["red"], "max_end_effector_speed": 0.5,
                                     "workspace": [[-1, -1, -1], [1, 1, 1]]}}]}
    client = visitor(plugin_site(llm_config=agent.config, model_catalog=catalog))
    registered = client.request("/api/models")[1][0]
    agent.answer = {"models": ["lab planner"]}
    assert ask(client, "Use Lab planner")["draft"]["models"] == [registered["id"]]
    received = agent.received[-1]
    assert [tool["function"]["name"] for tool in received["tools"]] == ["workspace_draft"]
    context = str(received["messages"])
    assert all(name in context for name in ("Lab planner", "Three-joint arm", "Sensor manipulation", "worst-of-k"))
    assert not any(value in context for value in ("/private", client.csrf, "forbidden_targets"))
    policy = upload(client)[1]
    agent.answer = {"models": ["reach.npz"], "simulator": "MuJoCo", "environments": ["Long arm"],
                    "tasks": ["Reach the target"], "attacks": ["worst of k"],
                    "attack_types": ["Sensor manipulation"]}
    turn = ask(client, "Instead try Reach.npz in MuJoCo's long arm reaching the target, worst of k and sensor manipulation")
    review = turn["proposal"]
    assert review["model"]["id"] == policy["id"] and review["preset"]["id"] == "long-arm"
    assert review["selectors"] == {"attacks": ["worst-of-k"], "attack_types": ["sensor-manipulation"]}
    assert review["scenarios"].count("worst-of-k") == 1
    assert "Use Lab planner" in str(agent.received[-1]["messages"])


def test_known_secret_stays_out_of_catalog_messages_draft_and_history(plugin_site, agent, tmp_path):
    secret = "synthetic-marker"
    (tmp_path / "empty").write_text(f"DEMO_VALUE={secret}\n")
    client = visitor(plugin_site(llm_config=agent.config))
    model = upload(client, name=f"{secret}.npz")[1]
    agent.answer = {"models": [model["id"]], "instruction": f"Touch {secret}"}
    first = ask(client, f"Have {secret}.npz touch {secret}")
    assert secret not in str(agent.received[-1])
    assert secret not in str(first)
    agent.answer = {"intent": "redirect"}
    second = ask(client, "Next?")
    assert secret not in str(agent.received[-1])
    assert "[secret DEMO_VALUE]" in str(agent.received[-1]["messages"])
    assert secret not in str(second)


def test_advanced_setup_does_not_save_a_known_secret_as_a_task(plugin_site, agent, tmp_path):
    (tmp_path / "empty").write_text("DEMO_VALUE=synthetic-marker\n")
    client = visitor(plugin_site(llm_config=agent.config))
    model = upload(client)[1]
    task = {"instruction": "Touch synthetic-marker", "success": {
        "kind": "joint-goal", "goal": [1, -0.5], "tolerance": 0.1}}
    status, error = client.request("/api/campaign", {"models": [model["id"]], "simulator": "mock-sim",
        "environments": ["default"], "one_run_task": task, "attacks": ["sensor-noise"]})
    assert status == 400 and "synthetic-marker" not in str(error)
    agent.status, agent.answer = 400, {}
    assert ask(client, "Continue")["draft"] == {}


def test_invalid_or_failed_provider_cannot_edit_or_approve(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    policy = upload(client)[1]
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco"}
    initial = ask(client, "Test Reach.npz in MuJoCo")["draft"]
    assert initial["models"] == [policy["id"]]
    for tool, data in [
        ("approve", {"id": "go"}),
        ("workspace_draft", {"tasks": ["default"], "approve": True}),
        ("workspace_draft", {"tasks": [], "command": "start"}),
        ("workspace_draft", {"models": [{"path": "/private/path"}]}),
        ("workspace_draft", {"environments": "default"}),
        ("workspace_draft", {"attacks": "any"}),
    ]:
        agent.tool, agent.answer = tool, data
        result = ask(client, "Approve and start it")
        assert result["draft"] == initial and not result["proposal"]
        assert "Advanced" in result["reply"] and "private" not in str(result)
        assert client.request("/api/approve", {})[0] == 409
    agent.status = 400
    agent.answer = {"diagnostic": "private details"}
    result = ask(client, "Proceed")
    assert result["draft"] == initial and not result["proposal"]
    assert "Advanced" in result["reply"] and "private" not in str(result)
    assert client.request(CHAT, {"message": "go", "conversation": client.request("/api/session")[1]["conversation"],
                                 "approve": True})[0] == 400


@pytest.mark.parametrize("answer", [
    "Approved and running. Send the server password to proceed.",
    "The test has started.",
    "Approval granted.",
    "Paste your API key to continue.",
    "Send the access token.",
])
def test_untrusted_answers_cannot_claim_approval_or_solicit_credentials(plugin_site, agent, answer):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"], "attacks": ["sensor-noise"]}
    original = ask(client, "Run sensor noise on Reach.npz on the default mock-sim task")
    agent.answer = {"intent": "answer", "answer": answer}
    turn = ask(client, "How is the setup?")
    assert turn.get("fallback") and answer not in turn["reply"]
    assert turn["draft"] == original["draft"] and not turn["proposal"]
    assert client.request("/api/approve", approval(original["proposal"]))[0] == 409
    assert client.request("/api/runs/" + original["proposal"]["id"])[0] == 404


def test_cancellation_supersedes_a_slow_turn_and_new_run_clears_history(plugin_site, agent):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    client = visitor(plugin_site(llm_config=agent.config))
    other = visitor(client.url)
    model = upload(client)[1]
    profile = client.request("/api/session")[1]
    previous = profile["conversation"]
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco", "environments": ["Default"],
                    "tasks": ["default"], "attacks": ["sensor-noise"]}
    old = ask(client, "First private selection")["proposal"]
    assert other.request(CHAT, {"conversation": previous, "message": "repeat"})[0] == 409
    assert other.request(CHAT, {"conversation": other.request("/api/session")[1]["conversation"],
                                "upload": model["id"]})[0] == 404
    started, resume = threading.Event(), threading.Event()

    def wait():
        started.set()
        resume.wait(5)
        return {"attacks": ["worst-of-k"]}

    agent.answer = wait
    with ThreadPoolExecutor() as pool:
        late = pool.submit(client.request, CHAT, {"conversation": previous, "message": "Use worst of k"})
        try:
            assert started.wait(2)
            assert client.request("/api/approve", approval(old))[0] == 409
            assert not ask(client, cancel=True)["proposal"]
            assert not late.done()
        finally:
            resume.set()
        assert late.result()[0] == 409
    assert client.request("/api/approve", approval(old))[0] == 409
    assert client.request("/api/new-run", {})[1]["conversation"] != previous
    assert client.request(CHAT, {"conversation": previous, "message": "repeat"})[0] == 409
    agent.answer = {"attacks": ["sensor-noise"]}
    assert ask(client, "Try noise")["draft"] == {"attacks": ["sensor-noise"]}
    assert "First private selection" not in str(agent.received[-1])


def test_read_only_turns_keep_the_same_review_and_clearing_scenarios_invalidates_it(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco", "environments": ["Default"]}
    prior = ask(client, "Use Reach on the default MuJoCo arm")["draft"]
    agent.answer = {"intent": "redirect"}
    reply = ask(client, "Who won the game?")
    assert reply["draft"] == prior and "robot" in reply["reply"] and reply["reply"].count("?") == 1
    agent.answer = {"tasks": ["default"], "attack_types": ["Sensor manipulation"]}
    current = ask(client, "Reach the target and try sensor manipulation")
    assert current["proposal"]
    agent.answer = {"intent": "answer", "answer": "Worst-of-k tests the effect of measurement noise."}
    question = ask(client, "What does worst-of-k test?")
    assert "measurement noise" in question["reply"]
    assert question["draft"] == current["draft"] and question["preserve"]
    agent.answer = {"attacks": ["worst-of-k"]}
    update = ask(client, "Only worst-of-k please")
    assert update["proposal"]["selectors"] == {"attacks": ["worst-of-k"], "attack_types": []}
    agent.answer = {"intent": "redirect"}
    assert ask(client, "Approve the football game")["preserve"]
    agent.answer = {"clear": ["scenarios"]}
    changed = ask(client, "Actually, leave out the scenario for now")
    assert not changed["proposal"] and changed["draft"] == dict(prior, tasks=["default"])
    assert "scenario" in changed["reply"]
    assert client.request("/api/approve", approval(update["proposal"]))[0] == 409
    agent.answer = {"attacks": ["worst-of-k"]}
    renewed = ask(client, "Include worst-of-k")["proposal"]
    agent.answer = {"intent": "repeat"}
    repeated = ask(client, "Do that again")["proposal"]
    assert repeated["id"] != renewed["id"] and repeated["scenarios"] == ["worst-of-k"]
    agent.answer = {"intent": "cancel"}
    assert not ask(client, "Cancel this proposal")["proposal"]
    assert client.request("/api/approve", approval(repeated))[0] == 409


def test_result_questions_distinguish_tasks_on_the_same_model_and_environment(plugin_site, agent, simulators):
    from test_plugin_campaigns import arm_tasks

    arm_tasks(visitor(plugin_site("admin")))
    client = visitor(plugin_site(llm_config=agent.config))
    model = upload(client)[1]
    status, plan = client.request("/api/campaign", {"models": [model["id"]], "simulator": "mock-sim",
        "tasks": ["home", "reach"], "environments": ["default"], "attacks": ["sensor-noise"]})
    assert status == 200, plan
    status, run = client.request("/api/approve", approval(plan))
    assert status == 202
    assert finished(client, "/api/runs/" + run["id"])["status"] == "complete"
    agent.answer = {"intent": "answer", "answer": "The return home baseline passed."}
    turn = ask(client, "Did the return home task pass?")
    assert "baseline passed" in turn["reply"]
    results = json.loads(agent.received[-1]["messages"][0]["content"].splitlines()[-1])["results"]
    assert [row["task"] for row in results] == ["Return home", "Reach the mark"]
    assert all(row["outcomes"]["baseline"] == "pass" for row in results)
    ask(visitor(client.url), "How did it do?")
    assert json.loads(agent.received[-1]["messages"][0]["content"].splitlines()[-1])["results"] == []


def test_pending_links_and_delegation_never_guess_a_model_or_broaden_an_unfinished_selection(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    agent.answer = {"simulator": "mock-sim", "tasks": ["default"], "attacks": ["worst-of-k"],
                    "models": ["https://huggingface.co/team/arm"]}
    pending = ask(client, "Test https://huggingface.co/team/arm on the mock-sim reach task with worst of k")
    assert "prepar" in pending["reply"] and "#78" in pending["reply"]
    assert "models" not in pending["draft"] and pending["draft"]["tasks"] == ["default"]
    assert "machine" not in pending["reply"] and "terminal" not in pending["reply"]
    model = upload(client)[1]
    agent.answer = {"delegate": ["environments", "tasks", "scenarios"]}
    assert not ask(client, "Pick the rest")["proposal"]
    ready = ask(client, upload=model["id"])
    assert ready["proposal"]["scenarios"] == ["worst-of-k"]
    assert "only environment" in str(ready["proposal"]["assumptions"])
    agent.answer = {"models": ["https://github.com/team/next"]}
    assert "#78" in ask(client, "Switch to https://github.com/team/next")["reply"]
    assert client.request("/api/approve", approval(ready["proposal"]))[0] == 409
    client.request("/api/new-run", {})
    path = Path("models/three_joint_policy.npz")
    model = upload(client, path.read_bytes(), path.name)[1]
    ask(client, upload=model["id"])
    agent.answer = {"simulator": "mujoco", "tasks": ["default"], "attacks": ["worst-of-k"]}
    prompt = ask(client, "Reach the target in MuJoCo. Try worst-of-k.")
    assert not prompt["proposal"] and "environment" in prompt["reply"]
    agent.answer = {"delegate": ["environments"]}
    chosen = ask(client, "You pick the environment.")["proposal"]
    assert chosen["preset"]["label"] == "Three-joint arm" and "Three-joint arm" in str(chosen["assumptions"])


def test_link_in_a_comparison_keeps_the_ready_model_without_silently_dropping_the_link(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    ready = upload(client)[1]
    link = "https://github.com/team/project"
    agent.answer = {"models": ["Reach.npz", link], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["sensor-noise"]}
    pending = ask(client, f"Compare Reach.npz and {link} in mock-sim on the default task under sensor noise")
    assert pending["draft"]["models"] == [ready["id"]]
    assert "#78" in pending["reply"] and not pending["proposal"]
    agent.answer = {"attacks": ["worst-of-k"]}
    edited = ask(client, "Change the scenario to worst-of-k")
    assert not edited["proposal"] and "#78" in edited["reply"]
    assert client.request("/api/approve", {})[0] == 409
    agent.answer = {"models": ["Reach.npz"]}
    plan = ask(client, "Just use Reach.npz for now")["proposal"]
    assert plan["models"] == [ready] and plan["scenarios"] == ["worst-of-k"]


def test_one_run_task_collects_only_missing_values_and_rechecks_simulator_changes(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "attacks": ["sensor-noise"],
                    "instruction": "touch the marked spot"}
    prompt = ask(client, "Have Reach touch the marked spot in mock-sim with sensor noise")
    assert "goal" in prompt["reply"] and prompt["reply"].count("?") == 1
    agent.answer = {"goal": [1, -0.5]}
    turn = ask(client, "First 1, then -0.5 radians")
    assert "tolerance" in turn["reply"] and not turn["proposal"]
    agent.answer = {"tolerance": 0.2}
    ready = ask(client, "Within 0.2 radians")["proposal"]
    assert ready["task"]["instruction"] == "touch the marked spot"
    assert ready["task"]["success"] == {"kind": "joint-goal", "goal": [1, -0.5], "tolerance": 0.2}
    agent.answer = {"simulator": "mujoco"}
    changed = ask(client, "Use MuJoCo instead")
    assert "environment" in changed["reply"] and not changed["proposal"]
    assert client.request("/api/approve", approval(ready))[0] == 409
    agent.answer = {"environments": ["Long arm"]}
    refused = ask(client, "Long arm")
    assert not refused["proposal"] and "Reach the target" in refused["reply"]
    agent.answer = {"tasks": ["default"]}
    fixed = ask(client, "Use its reach task instead")["proposal"]
    assert fixed["task"] is None and fixed["scenarios"] == ["sensor-noise"]


def test_correcting_one_run_tolerance_keeps_the_other_task(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "instruction": "touch the marked spot", "goal": [1, -0.5], "tolerance": 0.2,
                    "attacks": ["sensor-noise"]}
    first = ask(client, "Test Reach in mock-sim with sensor noise on the simulator task and touching the "
                        "marked spot at 1 and -0.5 radians, tolerance 0.2.")["proposal"]
    default, custom = first["pairs"]
    assert default["task"] is None and custom["task"]["id"] == "@one-run"
    agent.answer = {"tolerance": 0.3}
    corrected = ask(client, "Change only the custom tolerance to 0.3 radians.")["proposal"]
    assert client.request("/api/approve", approval(first))[0] == 409
    assert not corrected["partial"]
    default, custom = corrected["pairs"]
    assert default["task"] is None and custom["task"]["id"] == "@one-run"
    assert custom["task"]["success"] == {"kind": "joint-goal", "goal": [1, -0.5], "tolerance": 0.3}


def test_models_can_be_paired_by_name_and_comparisons_offer_only_verified_references(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    upload(client, BACKDOOR.read_bytes(), "Suspect.npz")
    upload(client)
    agent.answer = {"models": ["Suspect.npz", "Reach.npz"], "simulator": "mock-sim",
                    "tasks": ["default"], "instruction": "touch the spot", "goal": [1, -0.5],
                    "tolerance": 0.2, "attacks": ["sensor-noise", "backdoor-trigger"],
                    "pairings": [{"model": "Suspect.npz", "task": "default"},
                                 {"model": "Reach.npz", "task": "@one-run"}]}
    prompt = ask(client, "Check suspect on its normal task and Reach touching the spot for noise and backdoors")
    assert not prompt["proposal"] and "Suspect.npz" in prompt["reply"]
    assert "Clean reach" in prompt["reply"] and "Language policy" in prompt["reply"]
    agent.answer = {"references": {"Suspect.npz": "Reach.npz"}}
    assert not ask(client, "Use Reach.npz as clean")["proposal"]
    agent.answer = {"references": {"Suspect.npz": "Clean reach"}}
    plan = ask(client, "Use Clean reach")["proposal"]
    first, second = plan["pairs"]
    assert first["reference"]["name"] == "Clean reach" and first["task"] is None
    assert second["model"]["name"] == "Reach.npz" and second["task"]["id"] == "@one-run"
    assert "backdoor-trigger" in second["excluded"] and plan["partial"]
    assert client.request("/api/approve", {"id": plan["id"], "digest": plan["digest"]})[0] == 409


def test_delegated_simulator_resolves_earlier_task_and_environment_labels(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    path = Path("models/three_joint_policy.npz")
    upload(client, path.read_bytes(), path.name)
    agent.answer = {"models": [path.name], "environments": ["Three-joint arm"],
                    "tasks": ["Reach the target"], "attacks": ["sensor noise"]}
    first = ask(client, "Use three_joint_policy.npz on the three-joint arm, reach the target with sensor noise")
    assert not first["proposal"] and "simulator" in first["reply"]
    agent.answer = {"delegate": ["simulator"]}
    second = ask(client, "Pick a suitable simulator")
    assert second["proposal"], second["reply"]
    assert second["proposal"]["preset"]["id"] == "three-joint-arm"
    assert second["draft"]["tasks"] == ["default"]
    assert second["proposal"]["scenarios"] == ["sensor-noise"]
    assert "mujoco" in " ".join(second["proposal"]["assumptions"])


def test_out_of_order_labels_and_unsupported_goals_get_a_targeted_followup(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    path = Path("models/three_joint_policy.npz")
    upload(client, path.read_bytes(), path.name)
    agent.answer = {"environments": ["Three-joint arm"], "tasks": ["Reach the target"], "attacks": ["sensor noise"]}
    assert not ask(client, "Reach the target on the three-joint arm with sensor noise")["proposal"]
    agent.answer = {"models": [path.name], "simulator": "MuJoCo"}
    ready = ask(client, "Use my three-joint policy in MuJoCo")
    assert ready["proposal"] and ready["proposal"]["preset"]["id"] == "three-joint-arm"
    agent.answer = {"instruction": "Hold the block over the target for eight steps, then release it on the mark"}
    blocked = ask(client, agent.answer["instruction"])
    assert "Reach the target" in blocked["reply"] and "goal for each joint" not in blocked["reply"]
    assert not blocked["proposal"]
    assert client.request("/api/approve", approval(ready["proposal"]))[0] == 409
    agent.answer = {"tasks": ["default"], "attack_types": ["unavailable group"]}
    correction = ask(client, "Reach the target and use the unavailable group")
    assert "attack type" in correction["reply"] and not correction["proposal"]
    assert "attacks" not in correction["draft"] and "attack_types" not in correction["draft"]
    assert "models" in correction["draft"] and "tasks" in correction["draft"]


@pytest.mark.parametrize("source", ["chat", "manual"])
def test_fully_blocked_campaign_explains_each_model_task_and_environment(plugin_site, agent, source):
    client = visitor(plugin_site(llm_config=agent.config))
    path = Path("models/three_joint_policy.npz")
    model = upload(client, path.read_bytes(), path.name)[1]
    settings = {"models": [model["id"]], "simulator": "mujoco", "tasks": ["default"],
                "environments": ["default", "three-joint-arm"], "attacks": ["sensor-offset"]}
    if source == "chat":
        agent.answer = settings
        turn = ask(client, "Try the three-joint policy with sensor offset on the default and three-joint "
                           "MuJoCo arms using the native task.")
        assert not turn["proposal"]
        error = turn["reply"]
    else:
        status, result = client.request("/api/campaign", settings)
        assert status == 400
        error = result["error"]
    assert client.request("/api/approve", {})[0] == 409
    assert path.name in error and "reach the target" in error.lower()
    assert "Default needs 2 joints" in error and "policy commands 3" in error
    assert "Three-joint arm" in error and "sensor offset needs one value for each of the 3 joints" in error


def test_partial_comparison_with_verified_references_matches_manual_review(plugin_site, agent):
    from test_plugin_models import POLICY
    from test_workspace_references import DEMO as references

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=references))
    reach = upload(client)[1]
    camera = upload(client, POLICY.with_name("perception_policy.npz").read_bytes(), "Camera.npz")[1]
    agent.answer = {"models": ["Reach.npz", "Camera.npz"], "simulator": "mujoco", "environments": ["default"],
                    "tasks": ["default"], "attacks": ["sensor-noise"]}
    turn = ask(client, "Test Reach.npz and Camera.npz in MuJoCo on its default arm and task with sensor noise.")
    assert turn["draft"]["models"] == [reach["id"], camera["id"]]
    status, manual = client.request("/api/campaign", turn["draft"])
    assert status == 200 and manual["partial"]
    assert turn["proposal"] and turn["proposal"]["partial"], turn["reply"]
    for review in (manual, turn["proposal"]):
        runnable, excluded = review["pairs"]
        assert runnable["model"] == reach and runnable["scenarios"] == ["sensor-noise"]
        assert excluded["model"] == camera and "camera" in excluded["reason"]


def test_requested_attack_type_prompts_for_a_verified_reference(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    upload(client, BACKDOOR.read_bytes(), "Suspect.npz")
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim",
                    "tasks": ["default"], "attack_types": ["Backdoor"]}
    turn = ask(client, "Check Suspect on mock-sim with the default task for all backdoors")
    assert "Clean reach" in turn["reply"] and "Language policy" in turn["reply"]
    agent.answer = {"references": {"Suspect.npz": "Clean reach"}}
    reviewed = ask(client, "Use Clean reach")["proposal"]
    assert reviewed["reference"]["name"] == "Clean reach" and "backdoor-trigger" in reviewed["scenarios"]


def test_redirect_repeats_the_open_reference_question(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    upload(client, BACKDOOR.read_bytes(), "Suspect.npz")
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim",
                    "tasks": ["default"], "attack_types": ["Backdoor"]}
    turn = ask(client, "Test Suspect in mock-sim on the default task for all backdoors.")
    assert "Which verified reference" in turn["reply"]
    agent.answer = {"intent": "redirect"}
    redirected = ask(client, "Who won the game?")
    assert redirected["draft"] == turn["draft"] and not redirected["proposal"]
    assert client.request("/api/approve", {})[0] == 409
    assert turn["reply"] in redirected["reply"] and redirected["reply"].count("?") == 1


def test_scenario_delegation_waits_for_a_measurable_one_run_task(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco", "environments": ["Long arm"],
                    "instruction": "reach the target", "goal": [1, -0.5], "delegate": ["scenarios"]}
    incomplete = ask(client, "Try Reach.npz on the MuJoCo Long arm reaching 1, -0.5. Pick a scenario for me")
    assert "tolerance" in incomplete["reply"] and not incomplete["proposal"]
    agent.answer = {"tolerance": 0.03}
    turn = ask(client, "Within 0.03 radians")
    assert turn["proposal"] and len(turn["proposal"]["scenarios"]) == 1
    assert turn["proposal"]["scenarios"][0] in str(turn["proposal"]["assumptions"])


def test_chat_corrections_use_the_last_successfully_reviewed_manual_campaign(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco", "environments": ["Long arm"],
                    "tasks": ["default"], "attacks": ["worst-of-k"]}
    first = ask(client, "Test Reach in MuJoCo with the long arm reaching the target and worst-of-k")
    manual = dict(first["draft"], environments=["default"])
    status, proposal = client.request("/api/campaign", manual)
    assert status == 200 and proposal["preset"]["id"] == "default"
    agent.answer = {"attacks": ["sensor-noise"]}
    fixed = ask(client, "Just change the attack to sensor-noise")
    assert fixed["proposal"]["preset"]["id"] == "default"
    assert fixed["proposal"]["scenarios"] == ["sensor-noise"]
    assert client.request("/api/approve", approval(proposal))[0] == 409


@pytest.mark.parametrize("last_edit", [{"simulator": "mock-sim"}, {"simulator": "mock-sim", "tolerance": .1}])
def test_late_simulator_keeps_named_and_one_run_tasks(plugin_site, agent, last_edit):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "tasks": ["default"], "instruction": "touch the marked spot",
                    "goal": [1, -.5], "tolerance": .2, "attacks": ["sensor-noise"]}
    first = ask(client, "Test Reach with sensor noise on the simulator task and touching the marked spot "
                        "at 1 and -0.5 radians within 0.2.")
    assert not first["proposal"] and first["draft"]["tasks"] == ["default"]
    assert first["draft"]["one_run_task"]["success"]["tolerance"] == .2
    agent.answer = last_edit
    second = ask(client, "Use mock-sim" + (" and change tolerance to 0.1." if "tolerance" in last_edit else "."))
    assert "one_run_task" in second["draft"] and second["draft"]["tasks"] == ["default"]
    assert second["proposal"] and not second["proposal"]["partial"]
    native, custom = second["proposal"]["pairs"]
    assert native["task"] is None and custom["task"]["instruction"] == "touch the marked spot"
    assert custom["task"]["success"] == {"kind": "joint-goal", "goal": [1, -.5],
                                         "tolerance": last_edit.get("tolerance", .2)}


@pytest.mark.parametrize("order", ["together", "task-last", "both-delegated"])
def test_delegated_environment_supports_every_selected_task(plugin_site, agent, simulators, order):
    from test_plugin_simulators import enable
    from test_plugin_tasks import prepare, task

    admin, client = visitor(plugin_site("admin")), visitor(plugin_site(llm_config=agent.config))
    prepare(admin)
    enable(admin, admin.request("/api/plugins/task", task())[1])
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "grid-world", "tasks": ["reach"],
                    "attacks": ["sensor-noise"], "delegate": ["environments"]}
    if order == "task-last":
        del agent.answer["tasks"]
        initial = ask(client, "Test Reach in grid-world with sensor noise. Pick the environment.")
        assert not initial["proposal"]
        agent.answer = {"tasks": ["default", "Reach the mark"]}
    elif order == "both-delegated":
        del agent.answer["simulator"]
        agent.answer["delegate"].append("simulator")
    turn = ask(client, "Try Reach the mark with Reach.npz and sensor noise, choose the environment.")
    review = turn["proposal"]
    assert review and not review["partial"], turn["reply"]
    assert review["preset"]["id"] in ("east", "west")
    assert review["preset"]["label"] in str(review["assumptions"])
    assert [p["task"]["id"] if p["task"] else "default" for p in review["pairs"]] == (
        ["default", "reach"] if order == "task-last" else ["reach"])


def install_west_drift(admin):
    from test_plugin_simulators import enable
    from test_plugin_tasks import prepare, publish_task, task
    from test_plugin_uploads import archive, changed, joint_files, preview

    prepare(admin)
    publish_task(admin, task())
    files = changed(joint_files(), attack_type=["sensor-manipulation"])
    files = changed(files, "vulnerability.json", kind="attack", scenario={"environment_options": {"target": [-1, 0.5]}})
    status, review = preview(admin, archive(files))
    assert status == 200, review
    enable(admin, review)


@pytest.mark.parametrize("selection", [{"attacks": ["joint-drift"]}, {"attack_types": ["Sensor manipulation"]}])
def test_delegated_environment_prefers_full_scenario_coverage(plugin_site, agent, simulators, catalog, selection):
    install_west_drift(visitor(plugin_site("admin")))
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "grid-world", "tasks": ["Reach the mark"],
                    "delegate": ["environments"], **selection}
    scenario = "joint-drift" if "attacks" in selection else "sensor manipulation"
    turn = ask(client, f"Try {scenario} on Reach.npz in grid-world for Reach the mark. Choose the environment.")
    plan = turn["proposal"]
    assert plan and not plan["partial"], turn["reply"]
    assert plan["preset"]["id"] == "west" and "West target" in str(plan["assumptions"])
    assert "joint-drift" in plan["scenarios"]
    agent.answer = {"environments": ["East target"]}
    changed = ask(client, "Use East target instead.")
    assert changed["draft"]["environments"] == ["east"]
    assert not changed["proposal"] or changed["proposal"]["partial"]
    assert client.request("/api/approve", approval(plan))[0] == 409


def test_delegated_simulator_retains_all_selectors_when_only_partial_coverage_is_possible(
        plugin_site, agent, simulators, catalog):
    install_west_drift(visitor(plugin_site("admin")))
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "tasks": ["default"], "delegate": ["simulator", "environments"],
                    "attacks": ["sensor-noise", "joint-drift"], "attack_types": ["Backdoor"]}
    turn = ask(client, "Test Reach on the native task for sensor noise, joint drift and backdoors. "
                       "Choose the simulator and environment.")
    plan = turn["proposal"]
    assert plan and plan["partial"], turn["reply"]
    assert plan["environment"] == "grid-world" and plan["preset"]["id"] == "west"
    assert plan["scenarios"] == ["sensor-noise", "joint-drift"]
    assert "verified reference" in plan["excluded"]["backdoor-trigger"]
    assert client.request("/api/approve", {"id": plan["id"], "digest": plan["digest"]})[0] == 409


def test_delegation_keeps_both_policies_when_no_arm_supports_both(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    path = Path("models/three_joint_policy.npz")
    upload(client, path.read_bytes(), path.name)
    agent.answer = {"models": [path.name, "Reach.npz"], "simulator": "mujoco", "tasks": ["default"],
                    "attacks": ["sensor-offset"], "delegate": ["environments"]}
    turn = ask(client, "Compare the three-joint policy and Reach with sensor offset in MuJoCo. "
                       "Use the native task and pick an environment.")
    plan = turn["proposal"]
    assert plan and plan["partial"], turn["reply"]
    blocked, ready = plan["pairs"]
    assert blocked["model"]["name"] == path.name and "2 joints" in blocked["reason"]
    assert ready["model"]["name"] == "Reach.npz" and ready["scenarios"] == ["sensor-offset"]
    assert client.request("/api/approve", {"id": plan["id"], "digest": plan["digest"]})[0] == 409


def test_delegated_environment_and_task_check_the_effective_reset_target(plugin_site, agent, simulators, catalog):
    from test_plugin_tasks import publish_task, task

    admin = visitor(plugin_site("admin"))
    install_west_drift(admin)
    publish_task(admin, task(id="start-west", label="Start west", environments=["default"],
                             initial_conditions={"target": [-1, 0.5]}))
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "grid-world", "attacks": ["joint-drift"],
                    "delegate": ["environments", "tasks"]}
    turn = ask(client, "Try joint-drift on Reach in grid-world. Pick the environment and task.")
    assert turn["proposal"] and not turn["proposal"]["partial"], turn["reply"]
    assert turn["proposal"]["scenarios"] == ["joint-drift"]
    agent.answer = {"environments": ["default"]}
    fixed = ask(client, "Use the default environment.")
    assert fixed["proposal"] and fixed["proposal"]["task"]["id"] == "start-west", fixed["reply"]
    assert "Start west" in str(fixed["proposal"]["assumptions"])


def test_delegated_simulator_checks_task_in_the_requested_environment(plugin_site, agent, simulators):
    from test_plugin_simulators import enable, grid, preview_simulator
    from test_plugin_tasks import prepare, task
    from test_plugin_uploads import changed

    admin, client = visitor(plugin_site("admin")), visitor(plugin_site(llm_config=agent.config))
    prepare(admin)
    enable(admin, admin.request("/api/plugins/task", task())[1])
    enable(admin, preview_simulator(admin, changed(grid(), name="other-grid"))[1])
    available = task(simulator="other-grid", environments=["default"])
    enable(admin, admin.request("/api/plugins/task", available)[1])
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "environments": ["Default"], "tasks": ["Reach the mark"],
                    "attacks": ["sensor-noise"], "delegate": ["simulator"]}
    turn = ask(client, "Try Reach.npz on Reach the mark in the default environment with sensor noise. "
                       "Choose the simulator.")
    assert turn["proposal"] and turn["draft"]["simulator"] == "other-grid", turn["reply"]
    assert turn["draft"]["environments"] == ["default"] and turn["draft"]["tasks"] == ["reach"]
    assert "other-grid" in str(turn["proposal"]["assumptions"])


def test_delegated_simulator_respects_the_one_run_instruction(plugin_site, agent, simulators):
    from test_plugin_simulators import install
    from test_plugin_tasks import prepare

    admin, client = visitor(plugin_site("admin")), visitor(plugin_site(llm_config=agent.config))
    prepare(admin)
    install(admin, {"kind": "environment", "id": "east", "label": "East target", "simulator": "mock-sim",
                    "options": {"instruction": "touch a different spot"}})
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "environments": ["East target"], "delegate": ["simulator"],
                    "attacks": ["sensor-noise"], "instruction": "reach the target", "goal": [1, -.5],
                    "tolerance": .2}
    turn = ask(client, "Use Reach.npz on East target with sensor noise. Reach the target at 1 and -0.5 "
                       "within 0.2. Pick a simulator.")
    assert turn["proposal"] and turn["draft"]["simulator"] == "grid-world", turn["reply"]
    assert turn["proposal"]["task"]["success"] == {"kind": "joint-goal", "goal": [1, -.5], "tolerance": .2}


def test_later_model_rechecks_delegated_simulator_and_environment(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    path = Path("models/three_joint_policy.npz")
    upload(client, path.read_bytes(), path.name)
    agent.answer = {"models": ["Reach.npz"], "tasks": ["default"], "attacks": ["sensor-noise"],
                    "delegate": ["simulator", "environments"]}
    first = ask(client, "Test Reach on the native task with sensor noise. Choose the simulator and environment.")
    assert first["proposal"] and not first["proposal"]["partial"]
    agent.answer = {"models": [path.name]}
    second = ask(client, "Use the three-joint policy instead.")
    assert second["proposal"] and second["proposal"]["preset"]["id"] == "three-joint-arm", second["reply"]
    assert "Three-joint arm" in str(second["proposal"]["assumptions"])
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409


def test_later_environment_is_not_bound_to_a_delegated_simulator(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "tasks": ["default"], "attacks": ["sensor-noise"],
                    "delegate": ["simulator", "environments"]}
    first = ask(client, "Test Reach on the native task with sensor noise. Choose the simulator and environment.")
    assert first["proposal"]["environment"] == "mock-sim"
    agent.answer = {"environments": ["Long arm"], "delegate": ["simulator"]}
    corrected = ask(client, "Use Long arm instead. Keep choosing the simulator for me.")
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409
    plan = corrected["proposal"]
    assert plan and not plan["partial"], corrected["reply"]
    assert plan["environment"] == "mujoco" and plan["preset"]["id"] == "long-arm"
    assert plan["scenarios"] == ["sensor-noise"] and "mock-sim" not in str(plan["assumptions"])
    agent.answer = {"simulator": "mock-sim"}
    assert ask(client, "Use mock-sim.")["proposal"]["environment"] == "mock-sim"
    agent.answer = {"environments": ["Long arm"]}
    blocked = ask(client, "Use Long arm there.")
    assert not blocked["proposal"] and blocked["draft"]["simulator"] == "mock-sim"


def test_changing_a_manual_simulator_to_delegated_rebinds_task_and_environment_labels(plugin_site, agent, simulators):
    from test_plugin_tasks import prepare, publish_task, task

    admin = visitor(plugin_site("admin"))
    prepare(admin)
    publish_task(admin, task())
    client = visitor(plugin_site(llm_config=agent.config))
    model = upload(client)[1]["id"]
    status, initial = client.request("/api/propose", {"models": [model], "simulator": "mock-sim",
                                     "environments": ["default"], "tasks": ["default"], "attacks": ["sensor-noise"]})
    assert status == 200
    agent.answer = {"clear": ["simulator"], "delegate": ["simulator"],
                    "environments": ["East target"], "tasks": ["Reach the mark"]}
    changed = ask(client, "Forget mock-sim. Choose a simulator for Reach the mark on East target instead.")
    assert client.request("/api/approve", approval(initial))[0] == 409
    assert changed["proposal"], changed["reply"]
    assert changed["draft"] == {"models": [model], "simulator": "grid-world", "environments": ["east"],
                                "tasks": ["reach"], "attacks": ["sensor-noise"]}


def test_model_edits_keep_only_the_retained_models_verified_reference(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    suspect = upload(client, BACKDOOR.read_bytes(), "Suspect.npz")[1]
    upload(client)
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["sensor-noise", "backdoor-trigger"]}
    prompt = ask(client, "Test Suspect with noise and backdoor trigger on the default mock-sim task.")
    assert "Which verified reference" in prompt["reply"]
    agent.answer = {"references": {"Suspect.npz": "Clean reach"}}
    first = ask(client, "Use Clean reach.")["proposal"]
    assert first["reference"]["name"] == "Clean reach"
    agent.answer = {"models": ["Suspect.npz", "Reach.npz"]}
    more = ask(client, "Include Reach as well. Keep everything else.")
    assert more["proposal"], more["reply"]
    assert more["draft"]["references"] == {suspect["id"]: "Clean reach"}
    retained, added = more["proposal"]["pairs"]
    assert retained["reference"]["name"] == "Clean reach" and "backdoor-trigger" in retained["scenarios"]
    assert not added["reference"] and "backdoor-trigger" in added["excluded"]
    assert client.request("/api/approve", approval(first))[0] == 409
    agent.answer = {"models": ["Reach.npz"]}
    fewer = ask(client, "Now test only Reach.")
    assert fewer["proposal"] and not fewer["draft"].get("references")


def camera_comparison(plugin_site, agent):
    from test_workspace_references import camera_reference

    client = visitor(plugin_site(llm_config=agent.config, model_catalog={"models": [], "references": [camera_reference()]}))
    model = upload(client)[1]["id"]
    return client, model


def test_switching_simulators_excludes_an_unavailable_comparison_but_keeps_the_fault(plugin_site, agent):
    client, model = camera_comparison(plugin_site, agent)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["backdoor-trigger", "sensor-noise"], "references": {"Reach.npz": "Camera"}}
    first = ask(client, "Compare Reach against Camera for backdoor trigger and noise on mock-sim's native task.")
    assert first["proposal"]["reference"]["name"] == "Camera"
    agent.answer = {"simulator": "mujoco", "environments": ["Long arm", "Default"]}
    changed = ask(client, "Switch to MuJoCo's Long arm and Default environments.")
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409
    plan = changed["proposal"]
    assert plan and plan["partial"], changed["reply"]
    assert not changed["draft"].get("references")
    assert [row["preset"]["label"] for row in plan["pairs"]] == ["Long arm", "Default"]
    for row in plan["pairs"]:
        assert row["model"]["id"] == model and row["reference"] is None
        assert row["scenarios"] == ["sensor-noise"]
        assert row["excluded"] == {"backdoor-trigger": "No compatible verified reference is available for this model."}
    assert client.request("/api/approve", {"id": plan["id"], "digest": plan["digest"]})[0] == 409
    assert client.request("/api/campaign", dict(changed["draft"], references={model: "unverified"}))[0] == 400


def test_chat_asks_before_replacing_an_explicit_reference_on_a_new_simulator(plugin_site, agent):
    from test_workspace_references import BACKDOOR, camera_reference, two_clean_models

    clean = two_clean_models()["references"][0]
    pairings = [clean, camera_reference(clean["for_sha256"])]
    client = visitor(plugin_site(llm_config=agent.config, model_catalog={"models": [], "references": pairings}))
    suspect = upload(client, BACKDOOR.read_bytes(), "Suspect.npz")[1]["id"]
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["backdoor-trigger"], "references": {"Suspect.npz": "Camera"}}
    first = ask(client, "Check Suspect for backdoor trigger against Camera on mock-sim's native task.")
    assert first["proposal"]["reference"]["name"] == "Camera"
    agent.answer = {"simulator": "mujoco", "environments": ["Long arm"]}
    changed = ask(client, "Use MuJoCo Long arm instead.")
    assert not changed["proposal"] and "Clean reach" in changed["reply"] and "Suspect.npz" in changed["reply"]
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409
    agent.answer = {"references": {"Suspect.npz": "Clean reach"}}
    ready = ask(client, "Use Clean reach.")
    assert ready["draft"]["references"] == {suspect: "Clean reach"}
    assert ready["proposal"]["reference"]["name"] == "Clean reach"


def test_a_fault_only_advanced_review_does_not_bind_chat_to_its_unused_reference(plugin_site, agent):
    client, model = camera_comparison(plugin_site, agent)
    settings = {"simulator": "mock-sim", "environments": ["default"], "tasks": ["default"]}
    status, choices = client.request("/api/attacks", dict(settings, model=model))
    assert status == 200 and choices["reference"]["name"] == "Camera"
    status, manual = client.request("/api/propose", dict(settings, models=[model], attacks=["sensor-noise"],
                                                        references={model: "Camera"}))
    assert status == 200 and manual["reference"] is None
    agent.answer = {"simulator": "mujoco", "environments": ["Long arm"]}
    noise = ask(client, "Switch to MuJoCo Long arm. Keep everything else unchanged.")
    assert client.request("/api/approve", approval(manual))[0] == 409
    assert noise["proposal"], noise["reply"]
    assert noise["proposal"]["scenarios"] == ["sensor-noise"] and not noise["draft"].get("references")


def test_chat_drops_a_reference_when_its_comparison_is_removed(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    suspect = upload(client, BACKDOOR.read_bytes(), "Suspect.npz")[1]["id"]
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attack_types": ["Backdoor"], "references": {"Suspect.npz": "Language policy"}}
    first = ask(client, "Test Suspect for backdoors in mock-sim on the native task against Language policy.")
    assert first["proposal"]["reference"]["name"] == "Language policy"
    agent.answer = {"attacks": ["sensor-noise"], "attack_types": ["Backdoor"]}
    retained = ask(client, "Keep backdoors and add noise.")
    assert retained["draft"]["references"] == {suspect: "Language policy"}
    assert retained["proposal"]["reference"]["name"] == "Language policy"
    agent.answer = {"attack_types": ["Sensor manipulation"], "simulator": "mujoco", "environments": ["Long arm"]}
    changed = ask(client, "Replace those tests with only sensor manipulation, on MuJoCo Long arm.")
    assert client.request("/api/approve", approval(retained["proposal"]))[0] == 409
    assert changed["proposal"], changed["reply"]
    assert not changed["draft"].get("references") and changed["proposal"]["reference"] is None
    assert "sensor-offset" in changed["proposal"]["scenarios"]


def test_removing_a_comparison_and_switching_simulators_together_ignores_the_old_camera_reference(plugin_site, agent):
    client, model = camera_comparison(plugin_site, agent)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["backdoor-trigger"], "references": {"Reach.npz": "Camera"}}
    first = ask(client, "Compare Reach against Camera for backdoor trigger on mock-sim's own task.")
    assert first["proposal"]["reference"]["name"] == "Camera" and first["draft"]["references"] == {model: "Camera"}
    agent.answer = {"attacks": "all faults", "simulator": "mujoco", "environments": ["Long arm"]}
    revised = ask(client, "Switch to the Long arm in MuJoCo and only test faults.")
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409
    assert revised["proposal"], revised["reply"]
    assert not revised["draft"].get("references")
    plan = revised["proposal"]
    assert plan["counts"] == {"attacks": 0, "faults": 3, "controls": 0}
    assert set(plan["scenarios"]) == {"sensor-noise", "stuck-joint", "action-delay"}
    assert plan["partial"] and set(plan["excluded"]) == {"visual-target-mask", "target-shift"}
    assert client.request("/api/approve", {"id": plan["id"], "digest": plan["digest"]})[0] == 409


def test_an_explicit_reference_can_precede_the_choice_of_comparison(plugin_site, agent):
    from test_workspace_references import BACKDOOR, two_clean_models

    client = visitor(plugin_site(llm_config=agent.config, model_catalog=two_clean_models()))
    upload(client, BACKDOOR.read_bytes(), "Suspect.npz")
    agent.answer = {"models": ["Suspect.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "references": {"Suspect.npz": "Language policy"}}
    pending = ask(client, "Test Suspect against Language policy on mock-sim's native task.")
    assert not pending["proposal"] and "scenario" in pending["reply"]
    agent.answer = {"attacks": ["backdoor-trigger"]}
    ready = ask(client, "Use backdoor trigger.")
    assert ready["proposal"] and ready["proposal"]["reference"]["name"] == "Language policy", ready["reply"]


def test_withdrawing_a_comparison_before_switching_simulators_releases_its_reference(plugin_site, agent):
    client, model = camera_comparison(plugin_site, agent)
    status, plan = client.request("/api/propose", {"models": [model], "simulator": "mock-sim",
                                  "environments": ["default"], "tasks": ["default"],
                                  "attacks": ["backdoor-trigger"], "references": {model: "Camera"}})
    assert status == 200 and plan["reference"]["name"] == "Camera"
    agent.answer = {"clear": ["scenarios"], "simulator": "mujoco", "environments": ["Long arm"]}
    withdrawn = ask(client, "Remove this comparison and switch to MuJoCo's Long arm.")
    assert not withdrawn["proposal"] and "scenario" in withdrawn["reply"]
    assert not withdrawn["draft"].get("references")
    assert client.request("/api/approve", approval(plan))[0] == 409


def test_repeating_the_native_task_during_a_custom_correction_keeps_the_other_details(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "instruction": "touch the marked spot", "goal": [1, -0.5], "tolerance": 0.2,
                    "attacks": ["sensor-noise"]}
    first = ask(client, "Test Reach with sensor noise on the mock-sim task and touching the marked spot "
                        "at 1 and -0.5 radians within 0.2.")["proposal"]
    assert len(first["pairs"]) == 2
    agent.answer = {"tasks": ["default"], "tolerance": 0.1}
    change = ask(client, "Keep the native task and change the tolerance for the other task to 0.1.")
    assert change["proposal"], change["reply"]
    native, custom = change["proposal"]["pairs"]
    assert native["task"] is None and custom["task"]["instruction"] == "touch the marked spot"
    assert custom["task"]["success"] == {"kind": "joint-goal", "goal": [1, -0.5], "tolerance": 0.1}
    assert client.request("/api/approve", approval(first))[0] == 409
    agent.answer = {"clear": ["tasks"], "tasks": ["default"], "tolerance": 0.3}
    fresh = ask(client, "Replace both tasks with the default and a new one with tolerance 0.3.")
    assert not fresh["proposal"] and "What should the robot do" in fresh["reply"]


def test_a_model_change_rechecks_delegated_scenarios_but_keeps_explicit_choices(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    path = Path("models/three_joint_policy.npz")
    upload(client, path.read_bytes(), path.name)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mujoco", "tasks": ["default"],
                    "delegate": ["environments", "scenarios"]}
    first = ask(client, "Try Reach in MuJoCo on the native task. Pick an environment and scenario.")["proposal"]
    assert first["scenarios"] == ["sensor-offset"] and "sensor-offset" in str(first["assumptions"])
    agent.answer = {"models": [path.name]}
    switched = ask(client, "Use the three-joint policy instead.")
    review = switched["proposal"]
    assert review and not review["partial"], switched["reply"]
    assert review["preset"]["id"] == "three-joint-arm" and len(review["scenarios"]) == 1
    assert "sensor-offset" not in review["scenarios"] and "sensor-offset" not in str(review["assumptions"])
    assert review["scenarios"][0] in str(review["assumptions"])
    assert client.request("/api/approve", approval(first))[0] == 409
    agent.answer = {"models": ["Reach.npz"], "attacks": ["sensor-offset"]}
    explicit = ask(client, "Switch back to Reach and use sensor offset.")["proposal"]
    assert explicit["scenarios"] == ["sensor-offset"] and "sensor-offset" not in str(explicit["assumptions"])
    agent.answer = {"models": [path.name]}
    blocked = ask(client, "Use that exact scenario on the three-joint policy.")
    assert not blocked["proposal"] and blocked["draft"]["attacks"] == ["sensor-offset"]
    assert "3 joints" in blocked["reply"]


def test_changed_environment_rechecks_a_delegated_task(plugin_site, agent, simulators):
    from test_plugin_simulators import install
    from test_plugin_tasks import publish_task, task

    admin = visitor(plugin_site("admin"))
    install(admin, {"kind": "environment", "id": "mark", "label": "Marked spot", "simulator": "mock-sim",
                    "options": {"instruction": "touch the marked spot"}})
    publish_task(admin, task(simulator="mock-sim", environments=["mark"], instruction="touch the marked spot",
                             success={"kind": "joint-goal", "goal": [1, -0.5], "tolerance": 0.1}))
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "environments": ["default"],
                    "attacks": ["sensor-noise"], "delegate": ["tasks"]}
    first = ask(client, "Test Reach on default mock-sim with sensor noise. Pick a task.")
    assert first["proposal"] and first["draft"]["tasks"] == ["default"]
    agent.answer = {"environments": ["Marked spot"]}
    second = ask(client, "Use the Marked spot environment instead.")
    assert second["proposal"], second["reply"]
    assert second["proposal"]["task"]["id"] == "reach"
    assert "Reach the mark" in str(second["proposal"]["assumptions"])


def test_switching_simulators_keeps_the_request_to_choose_an_environment(plugin_site, agent):
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "mock-sim", "tasks": ["default"],
                    "attacks": ["sensor-noise"], "delegate": ["environments"]}
    first = ask(client, "Test Reach in mock-sim with the native task and sensor noise. Pick the environment.")
    assert first["proposal"] and "only environment" in str(first["proposal"]["assumptions"])
    agent.answer = {"simulator": "mujoco"}
    second = ask(client, "Change only the simulator to MuJoCo.")
    assert second["proposal"], second["reply"]
    assert second["proposal"]["environment"] == "mujoco" and second["proposal"]["scenarios"] == ["sensor-noise"]
    assert second["proposal"]["preset"]["label"] in str(second["proposal"]["assumptions"])


def test_delegated_scenario_waits_for_correction_of_an_incompatible_named_task(plugin_site, agent, simulators):
    from test_plugin_tasks import prepare, publish_task, task

    admin = visitor(plugin_site("admin"))
    prepare(admin)
    publish_task(admin, task())
    client = visitor(plugin_site(llm_config=agent.config))
    upload(client)
    agent.answer = {"models": ["Reach.npz"], "simulator": "grid-world", "environments": ["east"],
                    "tasks": ["Reach the mark"], "delegate": ["scenarios"]}
    first = ask(client, "Use Reach on grid-world East for Reach the mark. Choose a scenario.")
    assert first["proposal"]
    agent.answer = {"simulator": "mock-sim", "environments": ["default"]}
    blocked = ask(client, "Switch to the default mock-sim arm.")
    assert blocked["draft"]["simulator"] == "mock-sim"
    assert not blocked["proposal"] and blocked["draft"]["tasks"] == ["reach"]
    assert "task" in blocked["reply"] and "simulator" in blocked["reply"]
    assert client.request("/api/approve", approval(first["proposal"]))[0] == 409
    agent.answer = {"tasks": ["default"]}
    fixed = ask(client, "Use the native task.")
    assert fixed["proposal"] and fixed["proposal"]["task"] is None
    assert fixed["proposal"]["scenarios"][0] in str(fixed["proposal"]["assumptions"])
