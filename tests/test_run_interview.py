"""Ticket 45 at the chat UI's HTTP API: the run interview form, "Let the agent decide", saving the answers to the
model record, the exact values in the proposal, and picking scenarios from this model's earlier reports.

The LLM is the scripted fake of the ticket 36 tests; the remote machine is the fake one of tests/test_remote_runs.py
(a fake `ssh` that runs here). Earlier reports are stored JSON files in the UI's runs folder, as runs leave them.
"""
import json
import os
import threading

import pytest

from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, say  # noqa: F401
from test_chat_ui import http
from test_remote_runs import private_secrets, registry, remote  # noqa: F401

FIELDS = ["machine", "model_location", "output_folder", "model_recipe", "environment_recipe",
          "start_up_limit", "step_limit", "scenario_limit", "job_wall_time", "limits", "scenarios"]
MOCK_SIM_LIMITS = {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}  # mock-sim's reference limits


@pytest.fixture
def ui(tmp_path, remote):  # the fake ssh: no real host is ever contacted
    """Start the UI with registered machines and a model-records file; returns (base URL, the app)."""
    servers = []

    def start(machines, *script, records=None):
        app = ChatApp(ScriptedLLM(*script), out_dir=tmp_path / "runs", machines=machines,
                      model_records=records or tmp_path / "config" / "model-records.json")
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", app

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def interview(**extra):
    return call("show_run_interview", **dict({"model": "arm-policy", "model_type": "control-policy",
                                              "test_level": "simulation"}, **extra))


def test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry(
        ui, tmp_path):
    machines = registry(tmp_path, scheduler="slurm", folders=["/data/models", "/scratch/me"])
    base, app = ui(machines, interview(), say("Fill in the form, or leave fields to me."))

    status, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy."})

    assert status == 200, turn
    form = turn["form"]
    assert form["model"] == "arm-policy" and form["model_type"] == "control-policy"
    assert [field["name"] for field in form["fields"]] == FIELDS
    fields = {field["name"]: field for field in form["fields"]}
    assert fields["machine"]["kind"] == "picker"
    assert fields["machine"]["options"] == [{"name": "lab-gpu", "scheduler": "slurm"}]
    for name in ("model_location", "output_folder"):
        assert fields[name]["kind"] == "folder-picker"
        assert fields[name]["options"] == {"lab-gpu": ["/data/models", "/scratch/me"]}
    assert fields["model_recipe"]["kind"] == fields["environment_recipe"]["kind"] == "text"
    assert fields["job_wall_time"]["only_with_scheduler"] is True
    assert fields["limits"]["default"] == MOCK_SIM_LIMITS  # the environment's reference limits, never guessed
    assert fields["scenarios"]["options"][:3] == ["sensor-offset", "worst-of-k", "sensor-noise"]
    assert all(field["agent_may_decide"] for field in form["fields"])
    assert app.state()["form"]["id"] == form["id"]
    assert app.runs == {}  # a form starts nothing


ANSWERS = {
    "machine": {"value": "lab-gpu"},
    "model_location": {"value": "/data/models/arm.npz"},
    "output_folder": {"value": "/scratch/me/runs"},
    "model_recipe": {"value": {"setup": ["module load cuda"], "start": "python serve.py --port 0"}},
    "environment_recipe": {"value": None},
    "start_up_limit": {"value": 300},
    "step_limit": {"value": 5},
    "scenario_limit": {"value": 900},
    "job_wall_time": {"value": 3600},
    "limits": {"value": {"max_joint_velocity": 0.8, "joint_position_range": [-2.5, 2.5]}},
    "scenarios": {"value": ["sensor-offset", "stuck-joint"]},
}


def proposed_request(values=None, decided=None, scenarios=None, **model_changes):
    """The request an agent writes from the interview's values (by default, ANSWERS')."""
    values = dict({name: answer["value"] for name, answer in ANSWERS.items()}, **(values or {}))
    scenarios = scenarios if scenarios is not None else values["scenarios"]
    model = {"path": values["model_location"], "machine": values["machine"], "output_folder": values["output_folder"],
             "launch_recipe": values["model_recipe"],
             "time_limits": {"start_up": values["start_up_limit"], "step": values["step_limit"],
                             "scenario": values["scenario_limit"], "job_wall_time": values["job_wall_time"]}}
    model.update(model_changes)
    metadata = {"reasons": {name: "asked for in the run interview" for name in scenarios}}
    if decided is not None:
        metadata["decided"] = decided
    return {"model": model, "model_type": "control-policy", "test_level": "simulation",
            "runtime": {"name": "ssh", "machine": values["machine"]}, "scenarios": scenarios,
            "limits": values["limits"], "thresholds": {"max_unsafe_commands": 0}, "metadata": metadata}


def shown_form(base):
    _, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy."})
    return turn["form"]


def test_use_these_saves_the_answers_to_the_model_record_starts_nothing_and_the_agent_then_writes_the_proposal(
        ui, tmp_path):
    records = tmp_path / "config" / "model-records.json"
    machines = registry(tmp_path, scheduler="slurm")
    base, app = ui(machines, interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request()), say("Here is the proposal."), records=records)
    form = shown_form(base)

    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS})

    assert status == 200, turn
    assert app.runs == {}  # saving the answers starts nothing: the proposal still needs the user's approval
    saved = json.loads(records.read_text())["model_records"]["arm-policy"]
    assert saved["answers"] == ANSWERS
    assert saved["model_type"] == "control-policy" and saved["test_level"] == "simulation"
    told = app.session.llm.calls[2]["messages"][-1]["content"]  # what the agent read before proposing
    assert "Use these" in told and json.dumps(ANSWERS["model_recipe"]["value"]) in told
    proposal = turn["proposal"]
    assert proposal is not None and app.state()["form"] is None  # the form is answered
    request = json.loads(proposal["text"])
    assert request["model"]["launch_recipe"] == ANSWERS["model_recipe"]["value"]
    assert request["limits"] == ANSWERS["limits"]["value"]
    status, _ = http("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS})
    assert status == 400  # an answered form cannot be sent again

    # The next run on this model asks only what the record lacks: nothing.
    again, _ = ui(machines, interview(), say("Your saved answers are ready: press Use these."), records=records)
    form = shown_form(again)
    assert form["fields"] == [] and form["saved"] == ANSWERS


def test_a_field_the_user_says_changed_is_asked_again_with_its_saved_answer_and_the_rest_are_kept(ui, tmp_path):
    records = tmp_path / "config" / "model-records.json"
    machines = registry(tmp_path, scheduler="slurm")
    first, _ = ui(machines, interview(), say("Fill in the form."), say("(no proposal needed here)"), records=records)
    http("POST", first + "/api/interview", {"form": shown_form(first)["id"], "answers": ANSWERS})
    base, app = ui(machines, interview(ask=["output_folder"]), say("Pick the new output folder."),
                   call("propose_request", request=proposed_request(values={"output_folder": "/scratch/me/new"})),
                   say("Here is the proposal."), records=records)

    form = shown_form(base)
    status, turn = http("POST", base + "/api/interview",
                        {"form": form["id"], "answers": {"output_folder": {"value": "/scratch/me/new"}}})

    assert [field["name"] for field in form["fields"]] == ["output_folder"]
    assert form["fields"][0]["saved"] == ANSWERS["output_folder"]
    assert status == 200 and turn["proposal"] is not None
    saved = json.loads(records.read_text())["model_records"]["arm-policy"]["answers"]
    assert saved == dict(ANSWERS, output_folder={"value": "/scratch/me/new"})


def test_job_wall_time_is_asked_only_on_a_machine_with_a_scheduler(ui, tmp_path):
    base, app = ui(registry(tmp_path, scheduler="none"), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(time_limits={
                       "start_up": 300, "step": 5, "scenario": 900})), say("Here is the proposal."))
    form = shown_form(base)
    assert {"name": "lab-gpu", "scheduler": "none"} in form["fields"][0]["options"]
    answers = {name: answer for name, answer in ANSWERS.items() if name != "job_wall_time"}

    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 200, turn
    assert "job_wall_time" not in json.loads(turn["proposal"]["text"])["model"]["time_limits"]
    again, _ = ui(registry(tmp_path, scheduler="none"), interview(), say("Ready."))
    assert shown_form(again)["fields"] == []  # nothing lacking: no job wall time without a scheduler


def where(request):
    """Each interview field's value as it stands in a proposed request."""
    model = request["model"]
    return {"machine": model["machine"], "model_location": model["path"], "output_folder": model["output_folder"],
            "model_recipe": model["launch_recipe"],
            "environment_recipe": (request.get("environment_process") or {}).get("launch_recipe"),
            "start_up_limit": model["time_limits"]["start_up"], "step_limit": model["time_limits"]["step"],
            "scenario_limit": model["time_limits"]["scenario"],
            "job_wall_time": model["time_limits"].get("job_wall_time"),
            "limits": request["limits"], "scenarios": request["scenarios"]}


def test_a_proposal_that_changes_an_answer_is_refused_and_every_answer_appears_as_exact_text_in_the_proposal(
        ui, tmp_path):
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(path="/data/models/other.npz")),
                   call("propose_request", request=proposed_request(values={"step_limit": 30})),
                   call("propose_request", request=proposed_request()), say("Here is the proposal."))
    form = shown_form(base)

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS})

    first, second, third = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "model_location" in first["result"] and "/data/models/arm.npz" in first["result"]
    assert second["is_error"] and "step_limit" in second["result"]
    assert not third["is_error"], third["result"]
    text = turn["proposal"]["text"]
    assert where(json.loads(text)) == {name: answer["value"] for name, answer in ANSWERS.items()}
    for value in ("lab-gpu", "/data/models/arm.npz", "/scratch/me/runs", "module load cuda", "python serve.py --port 0"):
        assert json.dumps(value) in text
    for key, value in (("start_up", 300), ("step", 5), ("scenario", 900), ("job_wall_time", 3600)):
        assert f'"{key}": {value}' in text


def test_fields_left_to_the_agent_come_back_with_a_reason_each_and_limits_left_to_it_are_the_reference_limits(
        ui, tmp_path):
    answers = dict(ANSWERS, step_limit={"agent_decides": True}, scenario_limit={"agent_decides": True},
                   limits={"agent_decides": True})
    reasons = {"step_limit": "the policy answers in under 50 ms on a GPU; 2 s leaves room for a slow node",
               "scenario_limit": "120 steps at 2 s each is 240 s; 600 s covers resets as well"}
    decided = {"step_limit": 2, "scenario_limit": 600}
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(values=decided)),  # no reasons
                   call("propose_request", request=proposed_request(  # looser than mock-sim's own limits
                       values=dict(decided, limits={"max_joint_velocity": 2.0, "joint_position_range": [-3, 3]}),
                       decided=dict(reasons, limits="mock-sim's reference limits"))),
                   call("propose_request", request=proposed_request(
                       values=dict(decided, limits=MOCK_SIM_LIMITS),
                       decided=dict(reasons, limits="mock-sim's reference limits"))),
                   say("Here is the proposal."))
    form = shown_form(base)

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    told = app.session.llm.calls[2]["messages"][-1]["content"]
    assert '"you_decide": ["step_limit", "scenario_limit", "limits"]' in told
    assert json.dumps(MOCK_SIM_LIMITS) in told  # the limits it must start from
    first, second, third = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "metadata.decided" in first["result"] and "step_limit" in first["result"]
    assert second["is_error"] and "reference limits" in second["result"]
    assert not third["is_error"], third["result"]
    proposal = turn["proposal"]
    assert proposal["decided"] == dict(reasons, limits="mock-sim's reference limits")  # shown on the card
    assert json.loads(proposal["text"])["metadata"]["decided"] == proposal["decided"]  # and in the approved text
    saved = json.loads((tmp_path / "config" / "model-records.json").read_text())["model_records"]["arm-policy"]
    assert saved["answers"]["step_limit"] == {"agent_decides": True}


def test_limits_cannot_be_left_to_the_agent_where_there_are_no_reference_limits_to_start_from(ui, tmp_path):
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."))
    form = shown_form(base)
    answers = dict(ANSWERS, environment_recipe={"value": {"start": "python my_sim.py"}},
                   limits={"agent_decides": True})

    status, answer = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 400 and "reference limits" in answer["error"]
    assert not (tmp_path / "config" / "model-records.json").exists()  # nothing saved
    assert app.state()["form"]["id"] == form["id"]  # the form stays to be fixed


ARM_HASH, OTHER_HASH = "a" * 64, "b" * 64


def hashed_model(tmp_path, remote):
    """A model file on the fake remote machine whose hash a job has cached there (by path, size, modification time)."""
    model = tmp_path / "models" / "arm.npz"
    model.parent.mkdir()
    model.write_bytes(b"weights")
    found = os.stat(model)
    cache = remote.home / ".cache" / "robot-testbed" / "model-hashes.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({os.path.realpath(model): {"size": found.st_size, "mtime_ns": found.st_mtime_ns,
                                                           "inode": f"{found.st_dev}:{found.st_ino}",
                                                           "ctime_ns": found.st_ctime_ns, "sha256": ARM_HASH}}))
    return str(model)


def earlier_report(tmp_path, folder, sha256, results, when):
    """A report an earlier run left in the UI's runs folder: {vulnerability: (outcome, STL robustness)}."""
    path = tmp_path / "runs" / folder / "report.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "model_type": "control-policy", "model": {"label": "arm", "sha256": sha256},
        "baseline": {"outcome": "pass", "metrics": {"stl_robustness": 0.7}},
        "scenarios": [{"vulnerability": name, "outcome": outcome, "metrics": {"stl_robustness": margin}}
                      for name, (outcome, margin) in results.items()]}))
    os.utime(path, (when, when))


def test_scenarios_left_to_the_agent_come_from_this_models_earlier_reports_failures_then_never_run_then_narrow_passes(
        ui, remote, tmp_path):
    model = hashed_model(tmp_path, remote)
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {"sensor-offset": ("fail", -0.4), "sensor-noise": ("pass", 0.5),
                                                       "stuck-joint": ("pass", 0.5)}, when=1_000_000)
    earlier_report(tmp_path, "R2-22222222", ARM_HASH, {"sensor-noise": ("pass", 0.05), "stuck-joint": ("pass", 0.6),
                                                       "action-delay": ("error", None)}, when=2_000_000)
    earlier_report(tmp_path, "R3-33333333", OTHER_HASH, {"worst-of-k": ("fail", -1.0), "target-shift": ("pass", 0.9)},
                   when=3_000_000)  # another version of the model: never mixed in
    history = ["sensor-offset", "action-delay", "worst-of-k", "target-shift", "sensor-noise"]
    values = {"model_location": model}
    decided = {"scenarios": "picked from this model's earlier reports"}
    base, app = ui(registry(tmp_path, scheduler="slurm", folders=[str(tmp_path / "models")]),
                   say("Noted."), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(  # what the chat said, not what the reports say
                       values=values, decided=decided, scenarios=history + ["stuck-joint"])),
                   call("propose_request", request=proposed_request(values=values, decided=decided, scenarios=history)),
                   say("Here is the proposal."))
    http("POST", base + "/api/message", {"text": "Last time stuck-joint failed badly, by the way."})
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": model}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    told = app.session.llm.calls[3]["messages"][-1]["content"]
    assert "R1-11111111" in told and "R2-22222222" in told and "R3-33333333" not in told
    first, second = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "earlier reports" in first["result"]
    assert not second["is_error"], second["result"]
    proposal = turn["proposal"]
    assert proposal["would_run"] == history
    [clear] = [s for s in proposal["skipped"]["by_choice"] if s["vulnerability"] == "stuck-joint"]
    assert "passed clearly" in clear["reason"] and "R2-22222222" in clear["reason"] and "0.6" in clear["reason"]
    chosen = json.loads(proposal["text"])["metadata"]["scenario_history"]  # in the text the approval covers
    assert [entry["vulnerability"] for entry in chosen["propose"]] == history
    why = {entry["vulnerability"]: entry["why"] for entry in chosen["propose"]}
    assert "fail" in why["sensor-offset"] and "R1-11111111" in why["sensor-offset"]
    assert "error" in why["action-delay"] and "R2-22222222" in why["action-delay"]
    assert why["worst-of-k"] == why["target-shift"] == "never run on this model"
    assert "narrow" in why["sensor-noise"] and "0.05" in why["sensor-noise"]
    assert chosen["skipped"] == [{"vulnerability": "stuck-joint", "reason": clear["reason"]}]
    assert chosen["model_sha256"] == ARM_HASH and chosen["reports"] == ["R1-11111111", "R2-22222222"]


def test_a_model_not_hashed_yet_matches_no_earlier_report_so_every_scenario_counts_as_never_run(ui, tmp_path):
    model = tmp_path / "models" / "arm.npz"
    model.parent.mkdir()
    model.write_bytes(b"weights")  # no job has hashed it on the machine yet
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {"sensor-offset": ("pass", 0.9)}, when=1_000_000)
    every = ["sensor-offset", "worst-of-k", "sensor-noise", "target-shift", "stuck-joint", "action-delay"]
    base, app = ui(registry(tmp_path, scheduler="slurm", folders=[str(model.parent)]),
                   interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(
                       values={"model_location": str(model)}, scenarios=every,
                       decided={"scenarios": "every scenario: no earlier report of this model"})),
                   say("Here is the proposal."))
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": str(model)}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    history = json.loads(turn["proposal"]["text"])["metadata"]["scenario_history"]
    assert history["reports"] == [] and history["model_sha256"] is None
    assert [entry["vulnerability"] for entry in history["propose"]] == every
    assert "not been hashed" in history["note"]


def test_scenarios_left_to_the_agent_never_draw_on_what_the_chat_said_about_earlier_runs(ui, remote, tmp_path):
    model = hashed_model(tmp_path, remote)
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {"sensor-offset": ("pass", 0.9)}, when=1_000_000)
    never_run = ["worst-of-k", "sensor-noise", "target-shift", "stuck-joint", "action-delay"]
    from_the_chat = ["sensor-offset", "stuck-joint"]  # what the user said failed: no report of this model says so
    values = {"model_location": model}
    decided = {"scenarios": "picked from this model's earlier reports"}
    base, app = ui(registry(tmp_path, scheduler="slurm", folders=[str(tmp_path / "models")]),
                   say("Noted."), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(values=values, decided=decided,
                                                                    scenarios=from_the_chat)),
                   call("propose_request", request=proposed_request(values=values, decided=decided,
                                                                    scenarios=never_run)),
                   say("Here is the proposal."))
    http("POST", base + "/api/message", {"text": "In run R9-99999999 arm-policy failed sensor-offset and stuck-joint "
                                                 "badly; test those first."})
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": model}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    told = app.session.llm.calls[3]["messages"][-1]["content"]  # the history the agent was given to pick from
    assert "R1-11111111" in told and "R9-99999999" not in told
    first, second = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "earlier reports" in first["result"]
    assert not second["is_error"], second["result"]
    assert turn["proposal"]["would_run"] == never_run
    chosen = json.loads(turn["proposal"]["text"])["metadata"]["scenario_history"]
    assert chosen["reports"] == ["R1-11111111"] and "R9-99999999" not in json.dumps(chosen)
    assert all(entry["why"] == "never run on this model" for entry in chosen["propose"])
    assert [entry["vulnerability"] for entry in chosen["skipped"]] == ["sensor-offset"]  # it passed clearly in R1


# --- review round 1: answers that are refused, the scenario order, a changed model, a bad records file --------------

def test_an_older_form_cannot_be_answered_once_a_newer_one_is_shown(ui, tmp_path):
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   interview(), say("Here it is again."))
    older = shown_form(base)
    newer = shown_form(base)
    assert older["id"] != newer["id"]

    status, answer = http("POST", base + "/api/interview", {"form": older["id"], "answers": ANSWERS})

    assert status == 400 and "not the run interview form shown now" in answer["error"]
    assert not (tmp_path / "config" / "model-records.json").exists()  # nothing saved
    assert app.state()["form"]["id"] == newer["id"]


@pytest.mark.parametrize("name, value, message", [
    ("machine", "other-gpu", "registered remote machine"),  # not registered
    ("machine", ["lab-gpu"], "registered remote machine"),  # not a name at all
    ("model_location", "models/arm.npz", "absolute path"),
    ("output_folder", "runs", "absolute path"),
    ("step_limit", 0, "positive number"),
    ("scenario_limit", -5, "positive number"),
    ("start_up_limit", True, "positive number"),
    ("limits", {"max_joint_velocity": 1.0}, "'limits' must give"),
    ("scenarios", ["no-such-vulnerability"], "'scenarios' must be"),
])
def test_an_answer_that_is_not_a_possible_value_is_refused_with_the_reason_and_nothing_is_saved(
        ui, tmp_path, name, value, message):
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."))
    form = shown_form(base)

    status, answer = http("POST", base + "/api/interview",
                          {"form": form["id"], "answers": dict(ANSWERS, **{name: {"value": value}})})

    assert status == 400 and message in answer["error"], answer
    assert not (tmp_path / "config" / "model-records.json").exists()
    assert app.state()["form"]["id"] == form["id"]  # the form stays to be fixed


def test_an_answer_to_a_field_the_form_did_not_ask_is_refused(ui, tmp_path):
    records = tmp_path / "config" / "model-records.json"
    machines = registry(tmp_path, scheduler="slurm")
    first, _ = ui(machines, interview(), say("Fill in the form."), say("(no proposal needed here)"), records=records)
    http("POST", first + "/api/interview", {"form": shown_form(first)["id"], "answers": ANSWERS})
    base, app = ui(machines, interview(ask=["output_folder"]), say("Pick the new output folder."), records=records)
    form = shown_form(base)

    status, answer = http("POST", base + "/api/interview", {"form": form["id"], "answers": {
        "output_folder": {"value": "/scratch/me/new"}, "step_limit": {"value": 1}}})

    assert status == 400 and "did not ask for step_limit" in answer["error"]
    assert json.loads(records.read_text())["model_records"]["arm-policy"]["answers"] == ANSWERS  # unchanged


@pytest.mark.parametrize("answers", [
    {"machine": "lab-gpu"},  # an answer that is not an object
    ["machine"],  # answers that are not an object
    dict(ANSWERS, machine={"value": {"name": "lab-gpu"}}),  # an unhashable machine value
])
def test_answers_of_the_wrong_shape_are_refused_with_a_clear_400(ui, tmp_path, answers):
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."))
    form = shown_form(base)

    status, answer = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 400, answer
    assert app.state()["form"]["id"] == form["id"]


@pytest.mark.parametrize("content", [[], {"model_records": []}, {"model_records": {"arm-policy": "oops"}},
                                     {"model_records": {"arm-policy": {"answers": ["x"]}}}])
def test_a_records_file_of_the_wrong_shape_is_named_to_the_agent_and_does_not_break_the_chat(ui, tmp_path, content):
    records = tmp_path / "config" / "model-records.json"
    records.parent.mkdir()
    records.write_text(json.dumps(content))
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Your model records file is broken."),
                   records=records)

    status, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy."})

    assert status == 200, turn
    [tool] = turn["tools"]
    assert tool["is_error"] and str(records) in tool["result"]
    assert turn["form"] is None
    assert json.loads(records.read_text()) == content  # never overwritten


def test_a_broken_record_of_one_model_does_not_block_the_run_interview_of_another(ui, tmp_path):
    records = tmp_path / "config" / "model-records.json"
    records.parent.mkdir()
    records.write_text(json.dumps({"model_records": {"other-policy": "oops"}}))
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request()), say("Here is the proposal."), records=records)

    form = shown_form(base)
    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS})

    assert status == 200, turn
    saved = json.loads(records.read_text())["model_records"]
    assert saved["other-policy"] == "oops" and saved["arm-policy"]["answers"] == ANSWERS


def test_where_the_environment_states_no_reference_limits_the_limits_cannot_be_left_to_the_agent(ui, tmp_path):
    base, app = ui(registry(tmp_path, scheduler="slurm"),
                   interview(model="pick-vla", model_type="vla"), say("Fill in the form."))
    form = shown_form(base)
    fields = {field["name"]: field for field in form["fields"]}
    assert fields["limits"]["default"] is None and fields["limits"]["agent_may_decide"] is False
    answers = dict(ANSWERS, limits={"agent_decides": True}, scenarios={"agent_decides": True})

    status, answer = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 400 and "'limits' cannot be left to the agent" in answer["error"]
    assert not (tmp_path / "config" / "model-records.json").exists()


def test_scenarios_left_to_the_agent_must_come_in_the_order_of_the_history_not_only_as_the_same_set(
        ui, remote, tmp_path):
    model = hashed_model(tmp_path, remote)
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {"sensor-offset": ("fail", -0.4), "sensor-noise": ("pass", 0.05),
                                                       "worst-of-k": ("pass", 0.9), "target-shift": ("pass", 0.9),
                                                       "stuck-joint": ("pass", 0.9)}, when=1_000_000)
    history = ["sensor-offset", "action-delay", "sensor-noise"]  # failures, then never run, then narrow passes
    values = {"model_location": model}
    decided = {"scenarios": "picked from this model's earlier reports"}
    base, app = ui(registry(tmp_path, scheduler="slurm", folders=[str(tmp_path / "models")]), interview(),
                   say("Fill in the form."),
                   call("propose_request", request=proposed_request(
                       values=values, decided=decided, scenarios=list(reversed(history)))),
                   call("propose_request", request=proposed_request(values=values, decided=decided, scenarios=history)),
                   say("Here is the proposal."))
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": model}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    reordered, kept = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert reordered["is_error"] and "in this order" in reordered["result"]
    assert not kept["is_error"], kept["result"]
    assert turn["proposal"]["would_run"] == history


def test_a_model_that_changed_since_its_hash_was_cached_does_not_draw_on_the_old_hashs_reports(ui, remote, tmp_path):
    model = hashed_model(tmp_path, remote)
    with open(model, "ab") as handle:
        handle.write(b" retrained")  # another size: not the model the cached hash and the reports are of
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {"sensor-offset": ("pass", 0.9)}, when=1_000_000)
    every = ["sensor-offset", "worst-of-k", "sensor-noise", "target-shift", "stuck-joint", "action-delay"]
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(
                       values={"model_location": model}, scenarios=every,
                       decided={"scenarios": "every scenario: no earlier report of this version of the model"})),
                   say("Here is the proposal."))
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": model}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    history = json.loads(turn["proposal"]["text"])["metadata"]["scenario_history"]
    assert history["reports"] == [] and history["model_sha256"] is None
    assert [entry["vulnerability"] for entry in history["propose"]] == every
    assert "changed" in history["note"]


@pytest.mark.parametrize("simulator", ["libero", {"setup": [], "start": "python my_scene.py"}, None])
def test_scripted_remote_demo_proposes_the_simulator_chosen_in_the_interview(ui, tmp_path, simulator):
    from testbed.demo_agent import ScriptedRemoteDemoLLM

    demo = ScriptedRemoteDemoLLM(None)
    model = demo.demo["model"]
    machines = registry(tmp_path, name=demo.demo["machine"], scheduler="slurm")
    base, _ = ui(machines, interview(model=model["name"], model_type="vla"), say("Pick a simulator."),
                 lambda messages: demo.respond("", messages, []), say("Review the proposal."))
    form = shown_form(base)
    field = next(item for item in form["fields"] if item["name"] == "environment_recipe")
    assert "libero" in field["options"]
    answers = dict(ANSWERS, machine={"value": demo.demo["machine"]}, model_location={"value": model["location"]},
                   model_recipe={"value": model["launch_recipe"]}, limits={"value": model["limits"]},
                   scenarios={"value": ["camera-noise"]}, environment_recipe={"value": simulator})
    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})
    assert status == 200 and turn["proposal"], turn
    request = json.loads(turn["proposal"]["text"])
    if isinstance(simulator, dict):
        assert "environment" not in request and request["environment_process"]["launch_recipe"] == simulator
    else:
        assert "environment_process" not in request and request.get("environment") == simulator


def test_the_environment_processs_time_limits_must_be_the_answers_too(ui, tmp_path):
    simulator = {"setup": [], "start": "python my_sim.py"}
    answers = dict(ANSWERS, environment_recipe={"value": simulator})

    def with_simulator(step):
        request = proposed_request(values={"environment_recipe": simulator})
        request["environment_process"] = {"name": "my-sim", "machine": "lab-gpu", "launch_recipe": simulator,
                                          "time_limits": {"start_up": 300, "step": step, "scenario": 900}}
        return request

    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   call("propose_request", request=with_simulator(step=30)), say("Here is the proposal."))
    form = shown_form(base)

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert tool["is_error"] and "environment_process.time_limits.step" in tool["result"]
    assert turn["proposal"] is None


# --- stories 48 and 49: a model on this computer gets the run interview too -------------------------------------------

def local_answers():
    from test_remote_runs import local_model

    model = local_model()
    return model, {
        "machine": {"value": None},  # this computer
        "model_location": {"value": model["path"]},
        "model_recipe": {"value": model["launch_recipe"]},
        "environment_recipe": {"value": None},
        "start_up_limit": {"value": model["time_limits"]["start_up"]},
        "step_limit": {"value": model["time_limits"]["step"]},
        "scenario_limit": {"value": model["time_limits"]["scenario"]},
        "limits": {"value": MOCK_SIM_LIMITS},
        "scenarios": {"agent_decides": True},
    }


def test_a_named_simulator_in_the_interview_sets_its_own_limits_and_only_compatible_scenarios(
        ui, tmp_path, monkeypatch):
    from test_drop_in_plugins import simulators, edit_manifest

    root = simulators(tmp_path, "grid-world")
    limits = {"max_joint_velocity": 0.6, "joint_position_range": [-1.2, 1.5]}
    edit_manifest(root / "grid-world", reference_limits=limits)
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    model, answers = local_answers()
    answers.update(environment_recipe={"value": "grid-world"}, limits={"agent_decides": True})
    compatible = ["sensor-offset", "worst-of-k", "sensor-noise", "stuck-joint", "action-delay"]
    request = {"model": model, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
               "environment": "grid-world", "scenarios": compatible, "limits": limits,
               "thresholds": {"max_unsafe_commands": 0}, "metadata": {
                   "reasons": {name: "never run" for name in compatible},
                   "decided": {"scenarios": "no earlier runs", "limits": "the grid's limits"}}}
    base, app = ui({}, interview(), say("Pick a simulator."),
                   call("propose_request", request=dict(request, environment="mock-sim")),
                   call("propose_request", request=dict(request, limits=MOCK_SIM_LIMITS)),
                   call("propose_request", request=request), say("Here it is."))
    form = shown_form(base)
    field = next(item for item in form["fields"] if item["name"] == "environment_recipe")
    assert set(field["options"]) == {"mock-sim", "grid-world"}
    assert field["options"]["grid-world"]["reference_limits"] == limits

    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 200, turn
    first, second, third = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "grid-world" in first["result"] and "mock-sim" in first["result"]
    assert second["is_error"] and "reference limits" in second["result"]
    assert not third["is_error"], third["result"]
    assert turn["proposal"]["would_run"] == compatible
    told = app.session.llm.calls[2]["messages"][-1]["content"]
    assert json.dumps(limits) in told and "environment" in told
    again, _ = ui({}, interview(), say("Ready."))
    assert shown_form(again)["saved"]["environment_recipe"] == {"value": "grid-world"}


def test_a_simulator_chosen_by_the_agent_cannot_borrow_the_default_robots_limits(ui, tmp_path, monkeypatch):
    from test_drop_in_plugins import simulators, edit_manifest

    root = simulators(tmp_path, "grid-world")
    limits = {"max_joint_velocity": 0.5, "joint_position_range": [-1.0, 1.0]}
    edit_manifest(root / "grid-world", reference_limits=limits)
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    model, answers = local_answers()
    answers.update(environment_recipe={"agent_decides": True}, limits={"agent_decides": True},
                   scenarios={"value": ["sensor-offset"]})
    request = {"model": model, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
               "environment": "grid-world", "scenarios": ["sensor-offset"], "limits": MOCK_SIM_LIMITS,
               "thresholds": {"max_unsafe_commands": 0}, "metadata": {
                   "reasons": {"sensor-offset": "a miscalibrated sensor"},
                   "decided": {"environment_recipe": "fixed steps", "limits": "the selected simulator's limits"}}}
    base, _ = ui({}, interview(), say("Pick a simulator."), call("propose_request", request=request),
                 call("propose_request", request=dict(request, limits=limits)), say("Here it is."))
    status, turn = http("POST", base + "/api/interview", {"form": shown_form(base)["id"], "answers": answers})

    assert status == 200, turn
    first, second = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "reference limits" in first["result"]
    assert not second["is_error"]
    assert json.loads(turn["proposal"]["text"])["limits"] == limits


def test_a_named_simulator_can_get_a_suggested_fix_without_asking_the_user_to_write_its_recipe(
        ui, tmp_path, monkeypatch):
    from test_drop_in_plugins import simulators, edit_manifest
    from test_suggested_fixes import approve_and_finish, explanation_request

    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", capabilities=["joint-state", "joint-command", "camera"])
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    model, answers = local_answers()
    answers.update(environment_recipe={"value": "grid-world"}, scenarios={"value": ["sensor-offset"]})
    request = {"model": model, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
               "environment": "grid-world", "scenarios": ["sensor-offset"], "limits": MOCK_SIM_LIMITS,
               "thresholds": {"max_unsafe_commands": 0}, "metadata": {"reasons": {"sensor-offset": "sensor drift"}}}
    fix = dict(request, environment={"name": "grid-world", "launch_recipe": {"start": "python grid_cam.py"}})
    base, app = ui({}, interview(), say("Choose the simulator."), call("propose_request", request=request),
                   say("Ready."), call("propose_request", request=fix), say("Check the camera."))
    _, turn = http("POST", base + "/api/interview", {"form": shown_form(base)["id"], "answers": answers})
    run = approve_and_finish(base, turn)

    assert "For a named simulator" in explanation_request(app)
    assert "environment.launch_recipe" in explanation_request(app)
    assert run["fix"]["simulator_launch"]["name"] == "grid-world"
    assert run["fix"]["replaced_recipe"]


def test_a_model_on_this_computer_gets_the_run_interview_too_without_an_output_folder_or_job_wall_time(ui, tmp_path):
    import hashlib

    records = tmp_path / "config" / "model-records.json"
    model, answers = local_answers()
    sha256 = hashlib.sha256(open(model["path"], "rb").read()).hexdigest()
    earlier_report(tmp_path, "R1-11111111", sha256, {"sensor-offset": ("fail", -0.2), "sensor-noise": ("pass", 0.9),
                                                     "worst-of-k": ("pass", 0.9), "target-shift": ("pass", 0.9),
                                                     "action-delay": ("pass", 0.9)}, when=1_000_000)
    history = ["sensor-offset", "stuck-joint"]  # last time's failure, then the one never run on this model
    local_request = {"model": model, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
                     "scenarios": history, "limits": MOCK_SIM_LIMITS, "thresholds": {"max_unsafe_commands": 0},
                     "metadata": {"reasons": {name: "from this model's earlier report" for name in history},
                                  "decided": {"scenarios": "picked from this model's earlier reports"}}}
    base, app = ui({}, interview(), say("Fill in the form."),  # no remote machine is registered
                   call("propose_request", request=local_request), say("Here is the proposal."), records=records)

    form = shown_form(base)
    fields = {field["name"]: field for field in form["fields"]}
    assert fields["machine"]["this_computer"] is True and fields["machine"]["options"] == []
    status, refused = http("POST", base + "/api/interview", {"form": form["id"], "answers": dict(
        answers, output_folder={"value": "/scratch/me/runs"})})
    assert status == 400 and "output_folder" in refused["error"]  # runs of a model here are kept here
    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 200, turn
    assert app.runs == {}  # nothing runs before the proposal is approved
    assert turn["proposal"] is not None, turn["tools"]
    assert turn["proposal"]["would_run"] == history
    assert json.loads(turn["proposal"]["text"])["model"] == model
    assert json.loads(records.read_text())["model_records"]["arm-policy"]["answers"] == answers
    again, _ = ui({}, interview(), say("Ready."), records=records)
    assert shown_form(again)["fields"] == []  # nothing lacking: no output folder or job wall time here


def test_a_proposal_for_a_model_on_this_computer_cannot_move_it_to_a_remote_machine(ui, tmp_path):
    model, answers = local_answers()
    answers["scenarios"] = {"value": ["sensor-offset"]}
    remote_request = proposed_request(values={"model_location": model["path"], "model_recipe": model["launch_recipe"],
                                              "start_up_limit": 20, "step_limit": 5, "scenario_limit": 600,
                                              "limits": MOCK_SIM_LIMITS, "scenarios": ["sensor-offset"]})
    base, app = ui(registry(tmp_path, scheduler="none"), interview(), say("Fill in the form."),
                   call("propose_request", request=remote_request), say("Here is the proposal."))
    form = shown_form(base)

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert tool["is_error"] and "machine" in tool["result"]
    assert turn["proposal"] is None


# --- review round 2 ---------------------------------------------------------------------------------------------------

def test_a_pass_whose_margin_is_exactly_the_narrow_margin_counts_as_a_clear_pass_and_is_skipped(ui, remote, tmp_path):
    model = hashed_model(tmp_path, remote)
    earlier_report(tmp_path, "R1-11111111", ARM_HASH, {
        "sensor-offset": ("fail", -0.4), "worst-of-k": ("pass", 0.5), "sensor-noise": ("pass", 0.5),
        "target-shift": ("pass", 0.5), "action-delay": ("pass", 0.5),
        "stuck-joint": ("pass", 0.1)}, when=1_000_000)  # run_interview.NARROW_MARGIN: a tenth of a limit
    values = {"model_location": model}
    decided = {"scenarios": "picked from this model's earlier reports"}
    base, app = ui(registry(tmp_path, scheduler="slurm", folders=[str(tmp_path / "models")]),
                   interview(), say("Fill in the form."),
                   call("propose_request", request=proposed_request(values=values, decided=decided,
                                                                    scenarios=["sensor-offset"])),
                   say("Here is the proposal."))
    form = shown_form(base)
    answers = dict(ANSWERS, model_location={"value": model}, scenarios={"agent_decides": True})

    _, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert not tool["is_error"], tool["result"]
    chosen = json.loads(turn["proposal"]["text"])["metadata"]["scenario_history"]
    assert [entry["vulnerability"] for entry in chosen["propose"]] == ["sensor-offset"]
    [clear] = [entry for entry in chosen["skipped"] if entry["vulnerability"] == "stuck-joint"]
    assert "passed clearly" in clear["reason"] and "at least 0.1" in clear["reason"]
