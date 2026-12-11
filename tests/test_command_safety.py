"""Review round 1 (security and robustness) of command approval (ticket 43, ADR 0005).

Tests drive the chat UI's HTTP API with the scripted LLM and the fake remote machine of the ticket 42 tests.
"""
import json
import struct
import time

import pytest

from testbed import commands, machines, secrets
from testbed.commands import MAX_OUTPUT
from test_chat_agent import call, say
from test_chat_ui import http
from test_command_approval import FAKE_SECRET, agent_saw, propose, run_once, ssh_as_a_connection
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)


def run_cat(ui, remote, content):
    """Run `cat` of a remote file holding `content` once; returns (what the page got, what the agent got)."""
    (remote.home / "out.txt").write_text(content)
    base, llm, _ = ui([machine()], propose("cat ~/out.txt"), say("Run it?"), say("Done."))
    _, turn = http("POST", base + "/api/message", {"text": "Show the file."})
    _, done = run_once(base, turn["commands"][0])
    return done, agent_saw(llm)


def no_part_of_the_secret(*shown):
    text = json.dumps(shown, ensure_ascii=False)
    return not any(FAKE_SECRET[:n] in text for n in range(6, len(FAKE_SECRET) + 1))


@pytest.mark.parametrize("content", [
    "é" * 10017 + FAKE_SECRET + "\n",  # more bytes than characters: the byte cut falls inside what is shown
    FAKE_SECRET * 900 + FAKE_SECRET + "\n",  # blanked values are shorter than the values: the same
], ids=["multibyte", "blanked-shorter"])
def test_a_secret_cut_by_the_end_of_the_captured_output_shows_no_part_of_its_value(ui, remote, content):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)

    done, seen = run_cat(ui, remote, content)

    assert done["command"]["result"]["truncated"] is True and seen["truncated"] is True
    assert no_part_of_the_secret(done, seen)


ESCAPABLE = "ÄÖÜßäöüé-pw"  # made up; a JSON file Python writes holds it escaped, in 51 characters
ESCAPED = json.dumps(ESCAPABLE)[1:-1]


@pytest.mark.parametrize("offset", [0, 17, 34])
def test_a_secret_whose_escaped_form_is_cut_by_the_end_of_the_captured_output_shows_no_part_of_it(ui, remote, offset):
    secrets.set_secret("FAKE_DB_PASSWORD", ESCAPABLE)

    done, seen = run_cat(ui, remote, "x" * offset + ESCAPED * 1000 + "\n")  # wherever the byte cut falls, it splits one

    assert done["command"]["result"]["truncated"] is True and seen["truncated"] is True
    shown = json.dumps([done, seen], ensure_ascii=False).replace("\\\\", "\\")
    assert not any(form[:n] in shown for form in (ESCAPED, ESCAPABLE) for n in range(6, len(form) + 1))


def test_a_secret_just_before_the_shown_limit_is_blanked_whole_and_the_output_is_shown_up_to_the_limit(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)

    done, seen = run_cat(ui, remote, "a" * (MAX_OUTPUT - 10) + FAKE_SECRET + "b" * 100)

    expected = ("a" * (MAX_OUTPUT - 10) + "[secret FAKE_API_KEY]")[:MAX_OUTPUT]
    assert done["command"]["result"]["output"] == expected and seen["output"] == expected
    assert no_part_of_the_secret(done, seen)


def test_a_command_that_cannot_be_run_is_marked_failed_the_agent_is_told_and_it_never_runs_after(
        ui, remote, tmp_path, monkeypatch):
    base, llm, _ = ui([machine()], propose("nvidia-smi"), say("Run it?"), say("It could not run."))
    _, turn = http("POST", base + "/api/message", {"text": "Check the GPUs."})
    card = turn["commands"][0]
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no ssh here

    status, done = run_once(base, card)

    assert status == 200
    shown = done["command"]
    assert shown["state"] == "failed" and "could not be run" in shown["result"]["note"]
    assert "could not be run" in json.dumps(agent_saw(llm)) and done["reply"] == "It could not run."
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "failed"
    assert run_once(base, card)[0] == 400
    assert http("POST", base + "/api/commands/reject", {"command": card["id"]})[0] == 400
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "failed"


def test_a_command_that_ran_cannot_be_rejected_after(ui, remote):
    base, llm, _ = ui([machine()], propose("echo hello"), say("Run it?"), say("It said hello."))
    _, turn = http("POST", base + "/api/message", {"text": "Say hello."})
    card = turn["commands"][0]
    run_once(base, card)
    calls = len(llm.calls)

    status, body = http("POST", base + "/api/commands/reject", {"command": card["id"]})

    assert status == 400 and "no longer waiting" in body["error"]
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "ran" and state["commands"][0]["result"]["output"] == "hello\n"
    assert len(llm.calls) == calls  # the agent is not told it never ran


def test_a_secret_exactly_as_long_as_the_shortest_blanked_value_is_refused_in_a_command(ui, remote):
    short = "k" * secrets.MIN_LENGTH  # made up, as short as a secret may be
    secrets.set_secret("SHORT_KEY", short)
    base, llm, _ = ui([machine()], propose(f"curl -H 'X-Key: {short}' https://example.org"), say("Not proposed."))

    _, turn = http("POST", base + "/api/message", {"text": "Call the API."})

    assert turn["commands"] == []
    assert "SHORT_KEY" in llm.calls[-1]["messages"][-1]["content"][0]["content"]


def test_one_commands_approval_never_runs_the_same_text_proposed_for_another_machine(ui, remote):
    base, _, _ = ui([machine(), machine("cluster")], propose("echo hello"), say("Here?"),
                    propose("echo hello", machine_name="cluster"), say("Or there?"))
    _, first = http("POST", base + "/api/message", {"text": "Say hello on lab-gpu."})
    _, second = http("POST", base + "/api/message", {"text": "Say hello on the cluster instead."})
    here, there = first["commands"][0], second["commands"][0]

    status, body = http("POST", base + "/api/commands/run", {"command": there["id"], "digest": here["digest"]})

    assert here["command"] == there["command"] and here["digest"] != there["digest"]
    assert status == 400 and "does not match" in body["error"]
    assert remote.calls() == []


def as_real_ssh(tmp_path):
    """Make the fake ssh run the remote command in a session of its own, as sshd does: stopping ssh here does not
    stop it there."""
    fake = tmp_path / "bin" / "fake_ssh.py"
    text = fake.read_text()
    old = 'subprocess.run(["sh", "-c", " ".join(args)], env=env)'
    assert text.count(old) == 1
    fake.write_text(text.replace(old, 'subprocess.run(["sh", "-c", " ".join(args)], env=env, start_new_session=True)'))


def test_a_read_only_look_stopped_at_its_time_limit_is_stopped_on_the_machine_too(ui, remote, tmp_path, monkeypatch):
    as_real_ssh(tmp_path)
    monkeypatch.setattr(machines, "TIMEOUT", 1)
    remote.tool("nvidia-smi", "sleep 6; touch ~/still-ran\n")  # a stuck GPU driver
    base, llm, _ = ui([machine()], call("survey_remote_machine", machine="lab-gpu"), say("The survey hung."))

    started = time.monotonic()
    _, turn = http("POST", base + "/api/message", {"text": "Survey lab-gpu."})
    took = time.monotonic() - started
    time.sleep(8)

    assert took < 5 and "within 1 s" in json.dumps(llm.calls[-1]["messages"][-1])
    assert not (remote.home / "still-ran").exists()


def test_an_approved_command_stopped_at_its_time_limit_is_stopped_on_the_machine_too(ui, remote, tmp_path, monkeypatch):
    as_real_ssh(tmp_path)  # stopping ssh here stops nothing there: only the remote time limit can
    monkeypatch.setattr(commands, "TIMEOUT", 1)
    remote.tool("stuck", "sleep 6; touch ~/still-ran\n")
    base, _, _ = ui([machine()], propose("stuck"), say("Run it?"), say("It was stopped."))
    _, turn = http("POST", base + "/api/message", {"text": "Run stuck."})

    status, done = run_once(base, turn["commands"][0])
    time.sleep(8)

    assert status == 200 and done["command"]["result"]["timed_out"] is True
    assert not (remote.home / "still-ran").exists()


def test_an_approved_command_is_stopped_on_the_machine_when_ssh_hangs_up_before_its_remote_time_limit(
        ui, remote, tmp_path, monkeypatch):
    ssh_as_a_connection(tmp_path)
    monkeypatch.setattr(commands, "TIMEOUT", 2)
    monkeypatch.setattr(machines, "GRACE", 20)  # the remote time limit comes far later: only the hang-up stops it
    remote.tool("stuck", "sleep 5; touch ~/still-ran\n")
    base, _, _ = ui([machine()], propose("stuck"), say("Run it?"), say("It was stopped."))
    _, turn = http("POST", base + "/api/message", {"text": "Run stuck."})

    status, done = run_once(base, turn["commands"][0])
    time.sleep(6)

    assert status == 200 and done["command"]["result"]["timed_out"] is True
    assert not (remote.home / "still-ran").exists()


def test_secret_values_in_what_a_survey_finds_are_blanked_in_the_machines_panel(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    remote.tool("nvidia-smi", f'echo "{FAKE_SECRET}, 81920 MiB"\n')  # a driver that prints what it should not
    base, _, _ = ui([machine()])

    status, survey = http("POST", base + "/api/machines/lab-gpu/survey", {})
    panel_status, panel = http("GET", base + "/api/machines")

    assert status == panel_status == 200
    assert "[secret FAKE_API_KEY], 81920 MiB" in json.dumps(panel)
    assert FAKE_SECRET not in json.dumps(survey) and FAKE_SECRET not in json.dumps(panel)


def test_secret_values_in_a_failed_survey_again_are_blanked(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    remote.tool("brokenpy", f'echo "token {FAKE_SECRET} rejected" >&2; kill -9 $PPID\n')  # the survey's shell dies
    base, _, _ = ui([machine(python="brokenpy")])

    status, answer = http("POST", base + "/api/machines/lab-gpu/survey", {})

    assert status == 502 and "token [secret FAKE_API_KEY] rejected" in answer["error"]
    assert FAKE_SECRET not in json.dumps(answer)


def test_secret_values_in_a_read_only_tools_error_are_blanked_before_the_agent_sees_them(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    base, llm, _ = ui([machine(folders=["/data/models"])],
                      call("list_remote_folder", machine="lab-gpu", path=f"/data/{FAKE_SECRET}"), say("Refused."))

    _, turn = http("POST", base + "/api/message", {"text": "Look there."})

    [result] = llm.calls[-1]["messages"][-1]["content"]
    assert result["is_error"] and "[secret FAKE_API_KEY]" in result["content"]
    assert FAKE_SECRET not in result["content"]  # the agent wrote the path; what came back is blanked


def test_a_secret_value_in_the_agents_reason_is_blanked_on_the_card(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    base, _, _ = ui([machine()], propose("nvidia-smi", reason=f"the key {FAKE_SECRET} is set, so check the GPUs"),
                    say("Run it?"))

    _, turn = http("POST", base + "/api/message", {"text": "Check the GPUs."})
    _, state = http("GET", base + "/api/state")

    [card] = turn["commands"]
    assert card["reason"] == "the key [secret FAKE_API_KEY] is set, so check the GPUs"
    assert FAKE_SECRET not in json.dumps(turn) and FAKE_SECRET not in json.dumps(state)


def test_a_secret_whose_value_holds_another_secrets_value_is_blanked_whole(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    secrets.set_secret("FAKE_SIGNED_KEY", FAKE_SECRET + "-signed-9876")  # made up; holds the other value

    done, seen = run_cat(ui, remote, f"key={FAKE_SECRET}-signed-9876\n")

    assert done["command"]["result"]["output"] == seen["output"] == "key=[secret FAKE_SIGNED_KEY]\n"


def test_a_secret_value_as_a_name_in_what_a_read_only_tool_found_is_blanked(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    model = remote.home / "models" / "policy"
    model.mkdir(parents=True)
    (model / "config.json").write_text(json.dumps({FAKE_SECRET: "the key, as a name"}))
    base, llm, _ = ui([machine(folders=[str(remote.home / "models")])],
                      call("inspect_remote_model", machine="lab-gpu", path=str(model)), say("A config."))

    _, turn = http("POST", base + "/api/message", {"text": "What is it?"})

    [result] = llm.calls[-1]["messages"][-1]["content"]
    assert not result["is_error"] and '"[secret FAKE_API_KEY]": "the key, as a name"' in result["content"]
    assert FAKE_SECRET not in json.dumps(llm.calls) and FAKE_SECRET not in json.dumps(turn)


def safetensors(path, shapes):
    header = json.dumps({f"w{i}": {"dtype": "F32", "shape": shape, "data_offsets": [0, 0]}
                         for i, shape in enumerate(shapes)}).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header)


@pytest.mark.parametrize("shapes, why", [
    ([["x", 100_000_000]], "not a list of whole numbers"),  # would build a 100 MB string there before failing
    ([[2, 3], [[4], 5]], "not a list of whole numbers"),
    ([[-1, 3]], "not a list of whole numbers"),
    ([[True, 3]], "not a list of whole numbers"),  # JSON's true is not a number of anything
    ([[1 << 40] * 4], "more parameters"),
    ([[1 << 30, 1 << 30]], "more parameters"),  # about 10^18: a million times more than the largest models have
])
def test_a_safetensors_header_with_shapes_no_model_has_is_reported_not_counted(ui, remote, shapes, why):
    models = remote.home / "models"
    models.mkdir()
    safetensors(models / "planted.safetensors", shapes)
    base, llm, _ = ui([machine(folders=[str(models)])],
                      call("inspect_remote_model", machine="lab-gpu", path=str(models / "planted.safetensors")),
                      say("An odd file."))

    http("POST", base + "/api/message", {"text": "What is it?"})

    [result] = llm.calls[-1]["messages"][-1]["content"]
    found = json.loads(result["content"])["data"]
    assert found["format"] == "safetensors" and "parameters" not in found and why in found["note"], found
