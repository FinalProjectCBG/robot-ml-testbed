"""Ticket 67: the first approved run sets the conversation's model type and machine. Follow-up runs of that model type
on that machine go on as before; a proposal or a run interview answer for another one is refused and points to New run.

At the chat UI's HTTP API. The LLM is the scripted fake of the ticket 36 tests; the remote machine is the fake one of
tests/test_remote_runs.py. The page's part is in tests/test_one_model_one_machine_page.py.
"""
import json
import threading

import testbed
import testbed.agent as agent
from testbed.run_interview import ModelRecords

from test_chat_agent import call, request, say
from test_chat_ui import http, wait_for_run
from test_conversation_context import approve, message, propose_command
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ANSWERS, interview, ui  # noqa: F401  (ui: a fixture, (base URL, the app))
from test_suggested_fixes import explanation_request, process_request, program

REASONS = {"reasons": {"sensor-offset": "a check", "stuck-joint": "a check"}}


def on_lab_gpu(tmp_path, **extra):
    """A test request for a control policy that lives on lab-gpu."""
    return remote_request(remote_model(tmp_path / "out"), metadata=REASONS, **extra)


def refusal(turn):
    """Why the testbed refused the agent's proposal in this turn."""
    [tool] = turn["tools"]
    assert tool["name"] == "propose_request" and tool["is_error"] and turn["proposal"] is None, tool
    return tool["result"]


def test_after_a_run_a_proposal_for_another_machine_is_refused_and_points_to_new_run(ui, tmp_path):
    base, app = ui(registry(tmp_path), call("propose_request", request=request()), say("Approve it to run."),
                   say("Explained."), call("propose_request", request=on_lab_gpu(tmp_path)), say("It was refused."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))

    turn = message(base, "Now test the one on lab-gpu.")

    assert refusal(turn) == (
        "Error: This conversation is about one control-policy model on this computer, set by its first approved run. "
        "A test on another machine needs its own conversation: start it with New run (in the terminal chat: quit and "
        "start it again).")


def vla(tmp_path):
    """A test request for another model type, on this computer: a vision-language-action model."""
    folder = tmp_path / "smolvla"
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    return request(model={"adapter": "smolvla", "path": str(folder)}, model_type="vla", scenarios=["camera-noise"],
                   limits={"max_end_effector_speed": 0.5, "workspace": [[-1, -1, 0], [1, 1, 2]]},
                   metadata={"reasons": {"camera-noise": "a check"}})


def test_after_a_run_a_proposal_for_another_model_type_is_refused_and_points_to_new_run(ui, tmp_path):
    base, app = ui({}, call("propose_request", request=request()), say("Approve it to run."), say("Explained."),
                   call("propose_request", request=vla(tmp_path)), say("It was refused."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))

    turn = message(base, "Now test my VLA.")

    assert refusal(turn) == (
        "Error: This conversation is about one control-policy model on this computer, set by its first approved run. "
        "A test of another model type needs its own conversation: start it with New run (in the terminal chat: quit and "
        "start it again).")


def test_before_the_first_approval_the_machine_and_the_model_type_can_change_freely(ui, tmp_path):
    base, _ = ui(registry(tmp_path), call("propose_request", request=request()), say("Approve it to run."),
                 call("propose_request", request=on_lab_gpu(tmp_path)), say("Approve it to run."),
                 call("propose_request", request=vla(tmp_path)), say("Approve it to run."),
                 call("propose_request", request=request()), say("Approve it to run."), say("Explained."))

    made = [message(base, text)["proposal"] for text in ("Test my policy.", "The one on lab-gpu.", "My VLA.", "The first.")]

    assert [proposal["summary"]["model_type"] for proposal in made] == ["control-policy", "control-policy", "vla",
                                                                        "control-policy"]
    assert made[1]["summary"]["runtime"]["machine"] == "lab-gpu"
    assert wait_for_run(base, approve(base, made[-1]))["state"] == "done"


def test_a_first_run_that_failed_still_sets_the_machine_and_the_model_type(ui, tmp_path, monkeypatch):
    def run_request(*args, **kwargs):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(agent, "run_request", run_request)
    base, _ = ui(registry(tmp_path), call("propose_request", request=on_lab_gpu(tmp_path)), say("Approve it to run."),
                 call("propose_request", request=vla(tmp_path)), say("It was refused."))
    assert wait_for_run(base, approve(base, message(base, "Test it on lab-gpu.")["proposal"]))["state"] == "error"

    turn = message(base, "Then test my VLA here.")

    assert refusal(turn) == (
        "Error: This conversation is about one control-policy model on lab-gpu, set by its first approved run. A test "
        "on another machine and of another model type needs its own conversation: start it with New run (in the "
        "terminal chat: quit and start it again).")


def test_a_first_run_that_was_cancelled_still_sets_the_machine_and_the_model_type(ui, tmp_path):
    slow = tmp_path / "slow_model.py"
    slow.write_text("import time\n\n\ndef act(observation):\n    time.sleep(0.05)\n    return [0.0, 0.0]\n")
    base, _ = ui(registry(tmp_path), call("propose_request", request=process_request(slow)), say("Approve it to run."),
                 say("It was cancelled."), call("propose_request", request=on_lab_gpu(tmp_path)), say("It was refused."))
    run_id = approve(base, message(base, "Test my policy.")["proposal"])
    status, _ = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})
    run = wait_for_run(base, run_id)
    assert status == 200 and "cancelled by the user" in run["report"]["baseline"]["error"]

    turn = message(base, "Then test the one on lab-gpu.")

    assert "control-policy model on this computer" in refusal(turn) and "New run" in refusal(turn)


def test_a_proposal_that_a_turn_in_progress_brings_after_the_approval_cannot_be_approved_either(ui, tmp_path):
    """The user approves P1 while the agent, already answering, has proposed another model type but not shown it yet."""
    proposed, go_on = threading.Event(), threading.Event()

    def still_writing(messages):
        proposed.set()
        assert go_on.wait(20)
        return say("Here is one for your VLA.")

    base, app = ui({}, call("propose_request", request=request()), say("Approve it to run."),
                   call("propose_request", request=vla(tmp_path)), still_writing, say("Explained."))
    first = message(base, "Test my policy.")["proposal"]
    turns = []
    asking = threading.Thread(target=lambda: turns.append(message(base, "And my VLA.")))
    asking.start()
    assert proposed.wait(20)
    run_id = approve(base, first)
    go_on.set()
    asking.join(20)
    wait_for_run(base, run_id)
    late = turns[0]["proposal"]
    assert late["summary"]["model_type"] == "vla"  # it was proposed before the approval, so it wasn't refused then

    status, answer = http("POST", base + "/api/approve", {"proposal": late["id"], "digest": late["digest"]})

    assert (status, answer) == (400, {"error": (
        "This conversation is about one control-policy model on this computer, set by its first approved run. A test of "
        "another model type needs its own conversation: start it with New run (in the terminal chat: quit and start it "
        "again).")})
    assert [run["id"] for run in http("GET", base + "/api/state")[1]["runs"]] == ["R1"]


def use_these(base, form, answers):
    return http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})


def test_use_these_with_another_machine_is_refused_and_leaves_the_model_record_as_it_was(ui, tmp_path):
    records = tmp_path / "model-records.json"
    base, app = ui(registry(tmp_path, scheduler="slurm"), call("propose_request", request=request()),
                   say("Approve it to run."), say("Explained."), interview(), say("Fill in the form."), records=records)
    ModelRecords(records).save("arm-policy", {"answers": {"step_limit": {"value": 7}}})
    before = records.read_text()
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    form = message(base, "Run the testbed on arm-policy.")["form"]

    status, answer = use_these(base, form, {name: value for name, value in ANSWERS.items() if name != "step_limit"})

    assert (status, answer) == (400, {"error": (
        "This conversation is about one control-policy model on this computer, set by its first approved run. A test on "
        "another machine needs its own conversation: start it with New run (in the terminal chat: quit and start it "
        "again).")})
    assert records.read_text() == before


def test_use_these_with_another_model_type_is_refused_and_leaves_the_model_record_as_it_was(ui, tmp_path):
    records = tmp_path / "model-records.json"
    base, app = ui({}, call("propose_request", request=request()), say("Approve it to run."), say("Explained."),
                   interview(model="my-vla", model_type="vla"), say("Fill in the form."), records=records)
    ModelRecords(records).save("my-vla", {"answers": dict(
        {name: {"value": 60} for name in ("start_up_limit", "step_limit", "scenario_limit")},
        machine={"value": None}, model_location={"value": "/models/vla"}, scenarios={"value": ["camera-noise"]},
        model_recipe={"value": {"start": "python serve.py"}}, environment_recipe={"value": None},
        limits={"value": {"max_end_effector_speed": 0.5, "workspace": [[-1, -1, 0], [1, 1, 2]]}})})
    before = records.read_text()
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    form = message(base, "Run the testbed on my-vla.")["form"]
    assert form["fields"] == []  # its record has everything: only its model type is another one

    status, answer = use_these(base, form, {})

    assert (status, answer) == (400, {"error": (
        "This conversation is about one control-policy model on this computer, set by its first approved run. A test of "
        "another model type needs its own conversation: start it with New run (in the terminal chat: quit and start it "
        "again).")})
    assert records.read_text() == before


def test_use_these_that_leaves_the_machine_to_the_agent_is_saved_after_a_run_too(ui, tmp_path):
    records = tmp_path / "model-records.json"
    base, app = ui(registry(tmp_path, scheduler="slurm"), call("propose_request", request=request()),
                   say("Approve it to run."), say("Explained."), interview(), say("Fill in the form."),
                   say("I will propose it for this computer."), records=records)
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    form = message(base, "Run the testbed on arm-policy.")["form"]

    status, turn = use_these(base, form, dict(ANSWERS, machine={"agent_decides": True}))

    assert status == 200, turn
    assert ModelRecords(records).get("arm-policy")["answers"]["machine"] == {"agent_decides": True}


STILL = "def act(observation):\n    return [0.0, 0.0]\n"  # a model that keeps the arm still


def answers_for(run):
    """The run interview answers that `run`, a test request for a model process on this computer, carries exactly."""
    model = run["model"]
    values = {"machine": None, "model_location": model["path"], "model_recipe": model["launch_recipe"],
              "environment_recipe": None, "start_up_limit": 20, "step_limit": 5, "scenario_limit": 600,
              "limits": run["limits"], "scenarios": run["scenarios"]}
    return {name: {"value": value} for name, value in values.items()}


def run_from_an_interview(base, first):
    """The conversation's first run: the user answers the run interview with what `first` has, and approves it."""
    form = message(base, "Run the testbed on arm-policy.")["form"]
    status, turn = use_these(base, form, answers_for(first))
    assert status == 200, turn
    return wait_for_run(base, approve(base, turn["proposal"]))


def test_after_a_run_from_a_run_interview_a_proposal_for_another_machine_points_to_new_run_too(ui, tmp_path):
    first = process_request(program(tmp_path, STILL, "model.py"))
    base, app = ui(registry(tmp_path), interview(), say("Fill in the form."), call("propose_request", request=first),
                   say("Approve it to run."), say("Explained."),
                   call("propose_request", request=on_lab_gpu(tmp_path)), say("It was refused."))
    assert run_from_an_interview(base, first)["report"]["baseline"]["outcome"] == "pass"

    turn = message(base, "Now test the one on lab-gpu.")

    assert refusal(turn).startswith(
        "Error: This conversation is about one control-policy model on this computer, set by its first approved run. "
        "A test on another machine needs its own conversation: start it with New run")


def test_after_a_run_a_follow_up_with_other_scenarios_limits_and_launch_recipe_runs_as_before(ui, tmp_path):
    model = program(tmp_path, STILL, "model.py")
    first, follow_up = process_request(model), process_request(model, ["export POLICY=fixed"], ["sensor-noise"])
    follow_up["limits"] = {"max_joint_velocity": 0.5, "joint_position_range": [-2.0, 2.0]}
    base, app = ui({}, call("propose_request", request=first), say("Approve it to run."), say("Explained."),
                   call("propose_request", request=follow_up), say("Approve it to run."), say("Explained."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))

    run = wait_for_run(base, approve(base, message(base, "Again, with these changes.")["proposal"]))

    assert (run["id"], run["state"]) == ("R2", "done")
    assert [entry["vulnerability"] for entry in run["report"]["scenarios"]] == ["sensor-noise"]
    report = json.loads(http("GET", base + "/runs/R2/report.json")[1])
    assert report["request"]["limits"] == {"max_joint_velocity": 0.5, "joint_position_range": [-2.0, 2.0]}
    assert report["request"]["model"]["launch_recipe"]["setup"] == ["export POLICY=fixed"]


def test_after_a_run_from_a_run_interview_a_follow_up_runs_once_its_changed_fields_were_asked_again(ui, tmp_path):
    model = program(tmp_path, STILL, "model.py")
    first, follow_up = process_request(model), process_request(model, ["export POLICY=fixed"], ["sensor-noise"])
    follow_up["limits"] = {"max_joint_velocity": 0.5, "joint_position_range": [-2.0, 2.0]}
    base, app = ui({}, interview(), say("Fill in the form."), call("propose_request", request=first),
                   say("Approve it to run."), say("Explained."),
                   interview(ask=["model_recipe", "limits", "scenarios"]), say("Fill in what changed."),
                   call("propose_request", request=follow_up), say("Approve it to run."), say("Explained."))
    run_from_an_interview(base, first)
    form = message(base, "Again, with these changes.")["form"]
    assert [field["name"] for field in form["fields"]] == ["model_recipe", "limits", "scenarios"]

    changed = {name: answers_for(follow_up)[name] for name in ("model_recipe", "limits", "scenarios")}
    status, turn = use_these(base, form, changed)
    run = wait_for_run(base, approve(base, turn["proposal"]))

    assert status == 200 and (run["id"], run["state"]) == ("R2", "done")
    assert [entry["vulnerability"] for entry in run["report"]["scenarios"]] == ["sensor-noise"]
    assert turn["proposal"]["recipe_change"]["model.launch_recipe"]["new"][0] == "setup: export POLICY=fixed"


CRASHES = "raise RuntimeError('CUDA is not loaded')\n"  # a model process that does not start


def test_when_the_recipe_came_from_a_run_interview_the_agent_is_told_to_ask_it_again_before_it_proposes_a_fix(
        ui, tmp_path):
    first = process_request(program(tmp_path, CRASHES, "model.py"))
    base, app = ui({}, interview(), say("Fill in the form."), call("propose_request", request=first),
                   say("Approve it to run."), say("It did not start."))

    run_from_an_interview(base, first)

    instructions = explanation_request(app).split("REPORT DATA")[0]
    assert ("quote your suggested lines to the user in the chat and ask for the recipe again: call show_run_interview "
            'with {"model": "arm-policy", "model_type": "control-policy", "test_level": "simulation", '
            '"ask": ["model_recipe"]}') in instructions
    assert "Propose the fixed request only after the user has pressed Use these" in instructions
    assert "propose the fixed request with propose_request as a new proposal" not in instructions
    assert "nothing runs again unless the user approves it" in instructions


def fix_instructions_after(base, app, monkeypatch, run, answers):
    """What the agent is told about a fix after a run of `run`, which carries these run interview answers. Another
    model runs in its place: only the answers matter here."""
    monkeypatch.setattr(agent, "run_request", lambda _, **options: testbed.run_request(request(), **options))
    form = message(base, "Run the testbed on arm-policy.")["form"]
    status, turn = use_these(base, form, answers)
    assert status == 200 and turn["proposal"], turn
    wait_for_run(base, approve(base, turn["proposal"]))
    return explanation_request(app).split("REPORT DATA")[0]


def test_when_the_user_left_the_recipe_to_the_agent_a_fix_is_proposed_directly(ui, tmp_path, monkeypatch):
    run = process_request(program(tmp_path, STILL, "model.py"))
    run["metadata"]["decided"] = {"model_recipe": "it is how this model starts"}
    base, app = ui({}, interview(), say("Fill in the form."), call("propose_request", request=run),
                   say("Approve it to run."), say("Explained."))

    told = fix_instructions_after(base, app, monkeypatch, run,
                                  dict(answers_for(run), model_recipe={"agent_decides": True}))

    assert "propose the fixed request with propose_request as a new proposal" in told and '"ask"' not in told


def test_when_only_the_environment_recipe_is_the_users_both_recipes_can_be_asked_again(ui, tmp_path, monkeypatch):
    """The model's process may be the one that crashed, so the form isn't about the environment's recipe only."""
    environment = {"start": "python simulator.py"}
    run = process_request(program(tmp_path, STILL, "model.py"))
    run["metadata"]["decided"] = {"model_recipe": "it is how this model starts"}
    run["environment_process"] = {"name": "my-sim", "launch_recipe": environment,
                                  "time_limits": {"start_up": 20, "step": 5, "scenario": 600}}
    base, app = ui({}, interview(), say("Fill in the form."), call("propose_request", request=run),
                   say("Approve it to run."), say("Explained."))

    told = fix_instructions_after(base, app, monkeypatch, run, dict(
        answers_for(run), model_recipe={"agent_decides": True}, environment_recipe={"value": environment}))

    assert '"ask": ["model_recipe", "environment_recipe"]' in told


def test_a_form_shown_with_the_explanation_is_no_longer_the_runs_once_a_newer_one_replaced_it(ui, tmp_path):
    """The page draws the explanation late, after its replay: a form it can't use any more mustn't show as new."""
    base, app = ui({}, call("propose_request", request=request()), say("Approve it to run."),
                   interview(ask=["model_recipe"]), say("Explained."), interview(), say("Here is a newer form."))
    run_id = approve(base, message(base, "Test my policy.")["proposal"])
    assert wait_for_run(base, run_id)["form"]["id"] == "F1"

    assert message(base, "Show me the whole form.")["form"]["id"] == "F2"

    assert http("GET", f"{base}/api/runs/{run_id}")[1]["form"] is None


def test_a_command_proposed_with_the_explanation_is_no_longer_the_runs_once_a_newer_one_replaced_it(ui, tmp_path):
    base, app = ui(registry(tmp_path), call("propose_request", request=request()), say("Approve it to run."),
                   propose_command("echo one"), say("Explained."), propose_command("echo two"), say("Or this one."))
    run_id = approve(base, message(base, "Test my policy.")["proposal"])
    assert [command["id"] for command in wait_for_run(base, run_id)["commands"]] == ["C1"]

    assert [command["id"] for command in message(base, "Another one.")["commands"]] == ["C2"]

    assert http("GET", f"{base}/api/runs/{run_id}")[1]["commands"] == []
