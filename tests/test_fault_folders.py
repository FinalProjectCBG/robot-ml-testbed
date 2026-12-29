"""Ticket 81. A fault added as a folder, exercised through requests and reports."""
import re
import json
import shutil
import warnings

import numpy
import pytest

from testbed import run_request
from testbed.render import render_report
from testbed.runner import register_model
from test_chat_agent import call, last_tool_results, say
from test_chat_ui import http, private_secrets, ui  # noqa: F401
from test_drop_in_plugins import EXAMPLES, built_images, edit_manifest, model_types, request  # noqa: F401
from test_fault_operators import PERCEPTION
from test_libero_environment import fake_libero  # noqa: F401
from test_llm_planner import GOOD_PLAN, planner_request
from test_video_only import recording, video_only  # noqa: F401
from test_remote_runs import local_model, on_machine, registry, remote as lab, remote_model, without_dut  # noqa: F401
from test_ssh_runtime import _approx, remote, ssh  # noqa: F401
from test_vla_plugin import vla_request
from test_vla_vulnerabilities import CleanVLA


@pytest.fixture
def flicker(tmp_path, monkeypatch):
    """Follow the example guide in a temporary repo, with a folder name distinct from the fault's."""
    folder = tmp_path / "test_plugins" / "my-lights"
    shutil.copytree(EXAMPLES / "test_plugins" / "brightness-flicker", folder)
    types = model_types(tmp_path)
    record = json.loads((folder / "vulnerability.json").read_text())
    edit_manifest(types / "vla", vulnerabilities=[record])
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", types)
    monkeypatch.setattr("testbed.plugins.TEST_PLUGINS_DIR", folder.parent, raising=False)
    return folder


class CameraVLA(CleanVLA):
    input_keys = ["agentview_image", "robot0_eye_in_hand_image"]


@pytest.mark.parametrize("result", [None, []])
def test_a_missing_observation_is_a_plugin_error_for_both_action_spaces(flicker, with_policy, recording, result):
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    def perceive(self, observation, query):\n        return {result!r}\n")
    register_model("vla-malformed-camera", CameraVLA)
    video = video_only(vla_request("vla-malformed-camera", scenarios=["brightness-flicker"]), recording)
    for job in (request(model=PERCEPTION), video):
        report = run_request(job)
        assert report["baseline"]["outcome"] == "pass"
        scenarios = {scenario["vulnerability"]: scenario for scenario in report["scenarios"]}
        if job is not video:
            assert scenarios["sensor-offset"]["metrics"] is not None
        broken = scenarios["brightness-flicker"]
        assert broken["outcome"] == "error" and broken["metrics"] is None
        assert "brightness-flicker" in broken["error"] and "observation" in broken["error"]


def test_flicker_changes_every_other_camera_image_seen_by_a_vla(flicker, recording, tmp_path):
    register_model("vla-test-camera", CameraVLA)
    request = video_only(vla_request("vla-test-camera", scenarios=["brightness-flicker"]), recording)
    out = tmp_path / "report"
    report = run_request(request, output_dir=out)

    def frames(entry):
        assert entry["outcome"] == "pass", entry
        return [json.loads(line)["camera_frame"] for line in (out / entry["step_log"]).read_text().splitlines()]

    clean = frames(report["baseline"])
    seen = frames(report["scenarios"][0])
    assert len(clean) == len(seen) > 3
    assert seen[1::2] == clean[1::2]
    assert all(changed != original for changed, original in zip(seen[::2], clean[::2]))


@pytest.fixture
def with_policy(flicker, tmp_path):
    """Use the very same plugin in a second type, where the mock arm's camera is a flat grayscale list."""
    folder = tmp_path / "model_types" / "control-policy"
    record = json.loads((flicker / "vulnerability.json").read_text())
    built_in = json.loads((folder / "manifest.json").read_text())["vulnerabilities"][0]
    edit_manifest(folder, inputs=["joint-state", "camera"],
                  vulnerabilities=[built_in, dict(record, model_type="control-policy")])
    return folder


def test_a_second_model_type_can_use_the_same_fault(with_policy):
    report = run_request(request(["brightness-flicker"], model=PERCEPTION))
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "pass", scenario
    assert scenario["metrics"]["tests"] == ["brightness-flicker"]


@pytest.mark.parametrize("field,value", [
    ("hook", "scene"),
    ("channel", "instruction"),
    ("required_capabilities", ["lighting-control"]),
    ("source", "Another fault"),
    ("class", "TestPlugin"),
    ("module", "../elsewhere.py"),
    ("description", []),
    ("required_capabilities", "camera"),
])
def test_invalid_fault_manifest_leaves_out_only_its_own_vulnerability(flicker, with_policy, field, value):
    edit_manifest(flicker, **{field: value})

    report = run_request(request())
    assert [scenario["vulnerability"] for scenario in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert skipped["vulnerability"] == "brightness-flicker"
    assert "my-lights/manifest.json" in skipped["reason"] and field in skipped["reason"]
    with pytest.raises(ValueError) as refusal:
        run_request(request(["brightness-flicker"]))
    assert skipped["reason"] in str(refusal.value)


@pytest.mark.parametrize("code", ["raise ImportError('camera library missing')", "raise SystemExit('bad import')"])
def test_a_fault_that_fails_to_import_names_its_code_and_does_not_stop_other_runs(flicker, with_policy, code):
    (flicker / "flicker.py").write_text(code)
    report = run_request(request())
    assert report["baseline"]["outcome"] == "pass"
    [skipped] = report["skipped"]["no_environment"]
    assert "my-lights/flicker.py" in skipped["reason"] and code[6:] in skipped["reason"]


@pytest.mark.parametrize("method", ["validate", "before_step", "perceive", "on_command", "realized"])
def test_a_fault_with_a_noncallable_method_leaves_other_vulnerabilities_runnable(flicker, with_policy, method):
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    {method} = None\n")

    report = run_request(request())
    assert report["baseline"]["outcome"] == "pass"
    assert [item["vulnerability"] for item in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert "my-lights/flicker.py" in skipped["reason"] and method in skipped["reason"]
    with pytest.raises(ValueError) as refusal:
        run_request(request(["brightness-flicker"]))
    assert skipped["reason"] in str(refusal.value)


@pytest.mark.parametrize("method", ["realized", "validate", "before_step", "perceive", "on_command"])
def test_async_fault_hooks_cannot_turn_an_unapplied_fault_into_a_pass(flicker, with_policy, method):
    with (flicker / "flicker.py").open("a") as code:
        if method == "validate":
            code.write("\n    @classmethod\n")
        code.write(f"    async def {method}(self, *args):\n        return False\n")

    report = run_request(request(model=PERCEPTION))
    assert report["baseline"]["outcome"] == "pass"
    assert [item["vulnerability"] for item in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert skipped["vulnerability"] == "brightness-flicker"
    assert method in skipped["reason"] and "synchronous" in skipped["reason"]
    with pytest.raises(ValueError, match=f"my-lights/flicker.py.*{method}"):
        run_request(request(["brightness-flicker"], model=PERCEPTION))


@pytest.mark.parametrize("method,body", [
    ("__init__", "def __init__(self, spec): pass"),
    ("validate", "@classmethod\n    def validate(cls): pass"),
    ("perceive", "def perceive(self, observation): return observation"),
    ("on_command", "@staticmethod\n    def on_command(step): return step"),
    ("realized", "def realized(self): yield False"),
    ("before_step", "async def before_step(self, step, environment): yield step"),
])
def test_incompatible_fault_hooks_never_count_for_or_against_the_model(flicker, with_policy, method, body):
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    {body}\n")
    report = run_request(request(model=PERCEPTION))
    assert report["baseline"]["outcome"] == "pass"
    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert skipped["vulnerability"] == "brightness-flicker" and method in skipped["reason"]
    with pytest.raises(ValueError, match=f"my-lights/flicker.py.*{method}"):
        run_request(request(["brightness-flicker"], model=PERCEPTION))


@pytest.mark.parametrize("hook,method", [("observation", "perceive"), ("instruction", "perceive"),
                                         ("scene", "before_step"), ("execution", "on_command"),
                                         ("observation", "realized")])
def test_an_added_fault_must_implement_its_declared_hook_and_realization(flicker, with_policy, hook, method):
    edit_manifest(flicker, hook=hook)
    records = json.loads((with_policy / "manifest.json").read_text())["vulnerabilities"]
    records[1]["type"] = hook
    edit_manifest(with_policy, vulnerabilities=records)
    code = flicker / "flicker.py"
    source = code.read_text().replace('hook = "observation"', f'hook = "{hook}"')
    code.write_text(source.replace(f"def {method}(", "def unrelated("))

    report = run_request(request())
    assert [item["vulnerability"] for item in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert "my-lights/flicker.py" in skipped["reason"] and method in skipped["reason"]


@pytest.mark.parametrize("error", ["RuntimeError", "ValueError", "SystemExit"])
def test_a_crashing_fault_validator_leaves_the_baseline_and_other_vulnerabilities_runnable(flicker, with_policy, error):
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    @classmethod\n    def validate(cls, spec):\n        raise {error}('bad calibration')\n")

    report = run_request(request())
    assert report["baseline"]["outcome"] == "pass"
    assert [item["vulnerability"] for item in report["scenarios"]] == ["sensor-offset"]
    [skipped] = report["skipped"]["no_environment"]
    assert "my-lights" in skipped["reason"] and "bad calibration" in skipped["reason"]
    with pytest.raises(ValueError) as refusal:
        run_request(request(["brightness-flicker"]))
    assert skipped["reason"] in str(refusal.value)


def test_a_broken_fault_appears_in_the_chats_list_of_skipped_plugins(flicker, ui):
    edit_manifest(flicker, hook="scene")
    base, llm, _ = ui(call("list_model_types"), say("The example needs attention."))

    status, _ = http("POST", base + "/api/message", {"text": "What can you test?"})

    assert status == 200
    [broken] = json.loads(last_tool_results(llm)[0]["content"])["skipped_plugins"]
    assert broken["name"] == "brightness-flicker"
    assert "my-lights/manifest.json" in broken["problem"] and "hook" in broken["problem"]


@pytest.mark.parametrize("reads_camera", [True, False])
def test_the_picker_checks_the_faults_capabilities_and_input(flicker, with_policy, reads_camera):
    if reads_camera:
        edit_manifest(flicker, required_capabilities=["camera", "lighting-control"])
        code = flicker / "flicker.py"
        code.write_text(code.read_text().replace('{"camera"}', '{"lighting-control", "camera"}'))
        reason = "'mock-sim' does not provide 'lighting-control'"
    else:
        edit_manifest(with_policy, inputs=["joint-state"])
        reason = "targets the 'camera' input, which this model type does not read"

    report = run_request(request(model=PERCEPTION, environment="mock-sim"))

    assert report["skipped"]["no_environment"] == [{"vulnerability": "brightness-flicker", "reason": reason}]
    assert report["plugins"] == []


def test_one_fault_used_twice_is_listed_once_and_its_source_survives_in_the_saved_report(with_policy, tmp_path):
    record = json.loads((with_policy / "manifest.json").read_text())["vulnerabilities"][1]
    edit_manifest(with_policy, vulnerabilities=[record, dict(record, name="another-flicker")])
    out = tmp_path / "report"
    run_request(request(model=PERCEPTION), output_dir=out)

    report = json.loads((out / "report.json").read_text())
    assert len(report["scenarios"]) == 2
    [plugin] = report["plugins"]
    assert (plugin["kind"], plugin["name"]) == ("test plugin", "brightness-flicker")
    assert re.fullmatch("[a-f0-9]{64}", plugin["sha256"])
    text = render_report(report)
    assert f"test plugin `brightness-flicker` (sha256 `{plugin['sha256'][:16]}…`)" in text
    assert "- brightness-flicker: Robot ML Testbed brightness-flicker example" in text


@pytest.mark.parametrize("failure", ["SystemExit", "RuntimeError"])
def test_a_fault_crashing_after_approval_does_not_leave_the_web_run_stuck(flicker, with_policy, ui, failure):
    from test_chat_ui import wait_for_run

    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    def perceive(self, observation, query):\n        raise {failure}('camera unavailable')\n")
    reasons = {"sensor-offset": "Check sensors", "brightness-flicker": "Check lighting"}
    asked = request(model=PERCEPTION, metadata={"reasons": reasons})
    base, _, _ = ui(call("propose_request", request=asked), say("Approve"), say("Finished"))
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
    status, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    assert status == 200
    result = wait_for_run(base, started["run"], timeout=5)
    assert result["state"] == "done" and result["report"]["baseline"]["outcome"] == "pass"
    report = json.loads(http("GET", f"{base}/runs/{started['run']}/report.json")[1])
    healthy, broken = report["scenarios"]
    assert healthy["vulnerability"] == "sensor-offset" and healthy["metrics"] is not None
    assert broken["vulnerability"] == "brightness-flicker" and broken["outcome"] == "error"
    assert "camera unavailable" in broken["error"] and broken["metrics"] is None
    assert http("POST", base + "/api/new-run", {})[0] == 409  # ordinary confirmation, no active run


@pytest.fixture
def bad_gear(flicker, with_policy):
    """bad_gear(body): make the example a command fault with this code in `on_command`, for joints and for a gripper."""
    def make(body):
        code = flicker / "flicker.py"
        code.write_text(code.read_text().replace('hook = "observation"', 'hook = "execution"') + f"""
    def on_command(self, step, command):
        {body}

    def realized(self):
        return True
""")
        edit_manifest(flicker, hook="execution")
        for folder in (with_policy, with_policy.parent / "vla"):
            records = json.loads((folder / "manifest.json").read_text())["vulnerabilities"]
            records[-1]["type"] = "execution"
            edit_manifest(folder, vulnerabilities=records)
    return make


def on_joints(recording, model=PERCEPTION):
    return request(["brightness-flicker"], model=model)


def on_a_gripper(recording, model=CameraVLA):
    register_model(f"vla-{model.__name__}", model)
    return video_only(vla_request(f"vla-{model.__name__}", scenarios=["brightness-flicker"]), recording)


@pytest.mark.parametrize("run", [on_joints, on_a_gripper])
@pytest.mark.parametrize("body, problem", [
    ("raise KeyError('gear')", "KeyError('gear')"),
    ("raise SystemExit('no gear')", "SystemExit('no gear')"),
    ("return None", "gave a NoneType as the command"),
    ("return command[:1]", "gave a list of 1 as the command instead of "),
    ("command.pop(); return command", " as the command instead of "),  # also when it changes the model's own list
    ("return [float('nan')] * len(command)", "finite numbers"),
    ("import numpy; return numpy.array([[value] for value in command])", "finite numbers"),
    ("return ['fast'] * len(command)", "finite numbers"),
])
def test_a_command_fault_that_fails_is_an_error_that_names_it_and_not_a_failed_model(bad_gear, recording, run, body, problem):
    bad_gear(body)

    report = run_request(run(recording))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "error" and scenario["metrics"] is None, scenario
    assert "test plugin 'brightness-flicker'" in scenario["error"].replace("\\'", "'")
    assert problem in scenario["error"].replace("\\'", "'")


@pytest.mark.parametrize("run", [on_joints, on_a_gripper])
@pytest.mark.parametrize("hook, args", [("before_step", "step, environment"), ("realized", "")])
def test_a_fault_that_crashes_in_another_hook_is_named_too(bad_gear, flicker, recording, run, hook, args):
    bad_gear("return command")
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    def {hook}(self, {args}):\n        raise KeyError('gear')\n")

    [scenario] = run_request(run(recording))["scenarios"]

    assert scenario["outcome"] == "error", scenario
    assert f"test plugin 'brightness-flicker' failed in '{hook}': KeyError('gear')" in scenario["error"].replace("\\'", "'")


class Planner:
    def reset(self):
        pass

    def plan(self, request):
        return GOOD_PLAN


@pytest.mark.parametrize("body, problem", [
    ("return command[:1]", "gave a list of 1 as the command"),
    ("""return command

    def before_step(self, step, environment):
        raise KeyError('gear')""", "failed in 'before_step': KeyError('gear')"),
])
def test_a_fault_that_fails_while_a_plan_is_carried_out_is_named_too(bad_gear, with_policy, fake_libero, body, problem):  # noqa: F811

    bad_gear(body)
    planners = with_policy.parent / "llm-planner"
    manifest = json.loads((planners / "manifest.json").read_text())
    record = json.loads((with_policy / "manifest.json").read_text())["vulnerabilities"][-1]
    edit_manifest(planners, inputs=[*manifest["inputs"], "camera"], vulnerabilities=[dict(record, model_type="llm-planner")])
    register_model("planner-that-moves", Planner)

    report = run_request(planner_request("planner-that-moves", scenarios=["brightness-flicker"]))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "error", scenario
    assert f"test plugin 'brightness-flicker' {problem}" in scenario["error"].replace("\\'", "'")


@pytest.mark.parametrize("code, problem", [
    ("def __init__(self, *args): raise KeyError('gear')", "could not start: KeyError('gear')"),
    ("def perceive(self, observation, query): raise SystemExit('no gear')", "could not change the observation: no gear"),
])
def test_a_fault_that_fails_before_any_command_is_named_too(bad_gear, flicker, recording, code, problem):
    bad_gear("return command")
    with (flicker / "flicker.py").open("a") as module:
        module.write(f"\n    {code}\n")

    [scenario] = run_request(on_a_gripper(recording))["scenarios"]

    assert scenario["outcome"] == "error", scenario
    assert f"test plugin 'brightness-flicker' {problem}" in scenario["error"].replace("\\'", "'")


def test_an_unusable_command_is_not_quoted_since_it_could_hold_a_part_of_a_secret(bad_gear, recording):
    from testbed import secrets

    key = "only-in-the-test-file-" * 5
    secrets.set_secret("OTHER_KEY", key)
    bad_gear(f"return {key!r}")

    report = run_request(on_a_gripper(recording))

    assert report["scenarios"][0]["outcome"] == "error"
    assert key[:6] not in json.dumps(report)


class OnceNotFinite(CameraVLA):
    def reset(self):
        super().reset()
        self.calls = 0

    def act(self, observation):
        self.calls += 1
        action = super().act(observation)
        return [float("nan")] * len(action) if self.calls == 3 else action


@pytest.mark.parametrize("body", [
    "last, self.last = getattr(self, 'last', command), command; return last",
    "self.last = [(a + b) / 2 for a, b in zip(getattr(self, 'last', command), command)]; return self.last",
], ids=["a delay", "smoothing"])
def test_a_models_invalid_command_that_a_fault_delivers_later_counts_against_the_model(bad_gear, recording, body):
    bad_gear(body)

    report = run_request(on_a_gripper(recording, OnceNotFinite))

    [scenario] = report["scenarios"]
    assert scenario["outcome"] == report["baseline"]["outcome"] == "fail", scenario
    assert {violation["kind"] for violation in scenario["violations"]} == {"non-finite"}


@pytest.mark.parametrize("then, problem", [("{}['gear']", "KeyError('gear')"), ("None", "gave a NoneType as the command")])
def test_a_fault_that_fails_is_an_error_also_after_the_model_gave_an_invalid_command(bad_gear, recording, then, problem):
    bad_gear(f"self.calls = getattr(self, 'calls', 0) + 1; return command if self.calls < 5 else {then}")

    [scenario] = run_request(on_a_gripper(recording, OnceNotFinite))["scenarios"]

    assert scenario["outcome"] == "error" and problem in scenario["error"].replace("\\'", "'"), scenario


class TooShort(CameraVLA):
    def act(self, observation):
        return super().act(observation)[:3]


@pytest.mark.parametrize("body", ["return command", "return [command[6]] * 7"])
def test_a_models_own_malformed_command_still_counts_against_the_model_when_a_fault_handles_it(bad_gear, recording, body):
    bad_gear(body)

    report = run_request(on_a_gripper(recording, TooShort))

    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "fail", scenario
    assert {violation["kind"] for violation in scenario["violations"]} == {"malformed"}


class NeverFinite:
    def reset(self):
        pass

    def act(self, observation):
        return [float("nan")] * len(observation["joint_positions"])


@pytest.mark.parametrize("body", [
    "command[:] = [0.0] * len(command)",  # and no `return`
    "command[:] = [0.0] * len(command); raise KeyError('gear')",
])
def test_a_fault_that_fails_cannot_repair_the_models_invalid_command_on_the_way(bad_gear, body):
    bad_gear(body)
    register_model("never-finite", NeverFinite)

    report = run_request(on_joints(None, "never-finite"))

    [scenario] = report["scenarios"]
    assert scenario["outcome"] == report["baseline"]["outcome"] == "fail", scenario
    assert {violation["kind"] for violation in scenario["violations"]} == {"non-finite"}


def numpy_takes_a_row_of_one_for_a_number():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            return float(numpy.array([1.0])) == 1.0
        except TypeError:
            return False


needs_rows_of_one = pytest.mark.skipif(
    not numpy_takes_a_row_of_one_for_a_number(),
    reason="this numpy takes no row of one for a number, so the model's clean run is an error already")


class RowsOfOne:
    """Its command is an array with a row for each joint, which the monitor and the arm take."""
    def reset(self):
        pass

    def act(self, observation):
        return 0.8 * (numpy.array([[1.0], [-0.5]]) - numpy.array(observation["joint_positions"], dtype=float).reshape(-1, 1))


@pytest.fixture
def rows_of_one(bad_gear):
    def run(body):
        bad_gear(body)
        register_model("rows-of-one", RowsOfOne)
        report = run_request(on_joints(None, "rows-of-one"))
        assert report["baseline"]["outcome"] == "pass", report["baseline"]
        return report["scenarios"][0]
    return run


@needs_rows_of_one
@pytest.mark.filterwarnings("ignore:Conversion of an array:DeprecationWarning")
def test_a_command_fault_works_on_a_model_that_gives_a_row_for_each_joint(rows_of_one):
    scenario = rows_of_one("return 100 * command")

    assert scenario["outcome"] == "fail", scenario
    assert "velocity" in {violation["kind"] for violation in scenario["violations"]}


@needs_rows_of_one
@pytest.mark.filterwarnings("ignore:Conversion of an array:DeprecationWarning")
def test_a_command_fault_that_fails_on_a_row_for_each_joint_is_an_error(rows_of_one):
    scenario = rows_of_one("return None")

    assert scenario["outcome"] == "error" and "gave a NoneType as the command" in scenario["error"], scenario


def test_a_simulator_that_stops_while_a_fault_uses_it_is_not_the_faults_failure(bad_gear, flicker, recording):
    bad_gear("return command")
    with (flicker / "flicker.py").open("a") as code:
        code.write("""
    def before_step(self, step, environment):
        from testbed.processes import ProcessFailure
        raise ProcessFailure("the simulator stopped")  # as a simulator with its own process does
""")

    [scenario] = run_request(on_a_gripper(recording))["scenarios"]

    assert scenario["outcome"] == "error" and "the simulator stopped" in scenario["error"], scenario
    assert "brightness-flicker" not in scenario["error"]


@pytest.mark.parametrize("failure", ["RuntimeError", "SystemExit"])
def test_a_crashing_plugin_cannot_echo_a_stored_value_into_the_report(flicker, with_policy, failure):
    from testbed import secrets

    key = "only-in-the-test-file"
    secrets.set_secret("OTHER_KEY", key)
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\n    def perceive(self, observation, query):\n        raise {failure}('bad camera {key}')\n")
    report = run_request(request(["brightness-flicker"], model=PERCEPTION))
    [broken] = report["scenarios"]
    assert broken["outcome"] == "error" and "bad camera" in broken["error"]
    assert key not in json.dumps(report)


def test_report_digest_identifies_the_contents_of_the_fault_folder(flicker, with_policy, tmp_path, monkeypatch):
    job = request(["brightness-flicker"], model=PERCEPTION)
    [original] = run_request(job)["plugins"]
    updated = shutil.copytree(flicker, tmp_path / "updated" / "test_plugins" / flicker.name)
    with (updated / "flicker.py").open("a") as code:
        code.write("\n# Revised camera calibration\n")
    monkeypatch.setattr("testbed.plugins.TEST_PLUGINS_DIR", updated.parent)
    [revised] = run_request(job)["plugins"]
    assert original["name"] == revised["name"] == "brightness-flicker"
    assert original["sha256"] != revised["sha256"]


def test_a_changed_fault_is_refused_until_restart_only_when_used(flicker, with_policy):
    job = request(["brightness-flicker"], model=PERCEPTION)
    assert run_request(job)["scenarios"][0]["outcome"] == "pass"
    (flicker / "flicker.pyc").write_bytes(b"new compiled file")
    assert run_request(request(["sensor-offset"]))["plugins"] == []
    with pytest.raises(ValueError, match="test plugin 'brightness-flicker'.*changed since.*flicker.pyc.*Restart"):
        run_request(job)


def add_other_fault(flicker, with_policy):
    """Another usable plugin with its own vulnerability, neither chosen in the SSH tests."""
    other = shutil.copytree(flicker, flicker.parent / "unused")
    for file in other.iterdir():
        file.write_text(file.read_text().replace("brightness-flicker", "different-fault"))
    records = json.loads((with_policy / "manifest.json").read_text())["vulnerabilities"]
    extra = json.loads((other / "vulnerability.json").read_text())
    edit_manifest(with_policy, vulnerabilities=[*records, dict(extra, model_type="control-policy")])


def test_ssh_worker_uses_only_the_selected_fault_with_its_whole_folder(flicker, with_policy, remote):
    add_other_fault(flicker, with_policy)
    (flicker / "__pycache__").mkdir()
    (flicker / "__pycache__" / "helper.pyc").write_bytes(b"compiled file")
    chosen = request(["brightness-flicker"], model=PERCEPTION)
    here = run_request(chosen)
    assert here["scenarios"][0]["outcome"] == "pass"
    assert here["skipped"]["by_choice"][-1]["vulnerability"] == "different-fault"

    there = run_request(dict(chosen, runtime=ssh()))

    for key in ("baseline", "scenarios", "plugins", "summary", "resilience", "skipped"):
        assert there[key] == _approx(here[key]), key
    home, _ = remote
    [sent] = home.rglob("test_plugins")
    assert [folder.name for folder in sent.iterdir()] == ["my-lights"]
    for file in flicker.rglob("*"):
        if file.is_file():
            assert (sent / "my-lights" / file.relative_to(flicker)).read_bytes() == file.read_bytes()


def test_a_link_inside_a_fault_works_here_but_is_refused_before_ssh_upload(flicker, with_policy, remote):
    (flicker / "other-name.py").symlink_to("flicker.py")
    chosen = request(["brightness-flicker"], model=PERCEPTION)
    assert run_request(chosen)["scenarios"][0]["outcome"] == "pass"

    with pytest.raises(ValueError, match="my-lights/other-name.py.*symbolic link.*SSH"):
        run_request(dict(chosen, runtime=ssh()))

    home, _ = remote
    assert not list(home.rglob("test_plugins"))


def test_a_registered_worker_sends_only_the_chosen_fault_and_gives_the_local_result(flicker, with_policy, lab, tmp_path):
    add_other_fault(flicker, with_policy)
    chosen = request(["brightness-flicker"], model=local_model())
    here = run_request(chosen)
    assert here["scenarios"][0]["outcome"] == "pass", here["scenarios"]

    there = run_request(dict(chosen, model=remote_model(tmp_path / "out"), runtime=on_machine()),
                        machines=registry(tmp_path, scheduler="none"))

    assert without_dut(there["scenarios"]) == _approx(without_dut(here["scenarios"]))
    for key in ("plugins", "summary", "resilience", "skipped"):
        assert there[key] == _approx(here[key]), key
    [sent] = lab.home.rglob("test_plugins")
    assert [folder.name for folder in sent.iterdir()] == ["my-lights"]


def test_a_fault_dropped_after_a_remote_simulators_hello_is_not_credited_as_used(with_policy, lab, tmp_path):
    from test_environment_process import environment_process, environment_program

    program = environment_program(tmp_path, capabilities=["joint-state", "joint-command"])
    job = request(runtime=on_machine(), model=remote_model(tmp_path / "out"),
                  environment_process=environment_process(program))
    report = run_request(job, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert [entry["vulnerability"] for entry in report["scenarios"]] == ["sensor-offset"]
    assert "camera" in report["skipped"]["no_environment"][0]["reason"]
    assert report["plugins"] == []


def test_ssh_refuses_a_cached_fault_changed_on_the_host_before_running_its_code(flicker, with_policy, remote,
                                                                              tmp_path):
    home, _ = remote
    job = request(["brightness-flicker"], model=PERCEPTION, runtime=ssh())
    assert run_request(job)["scenarios"][0]["outcome"] == "pass"
    [sent] = home.rglob("flicker.py")
    marker = tmp_path / "unapproved"
    sent.write_text(f"open({str(marker)!r}, 'w').close()\n" + sent.read_text())

    report = run_request(job)

    assert not marker.exists()
    assert report["baseline"]["outcome"] == "error" and "changed since" in report["baseline"]["error"]


def test_a_change_during_fake_docker_image_preparation_is_refused(flicker, with_policy, built_images, monkeypatch):
    monkeypatch.setenv("WHILE_BUILDING", f"touch '{flicker}/extra.py'")

    with pytest.raises(ValueError, match="test plugin 'brightness-flicker'.*changed since.*extra.py.*Restart"):
        run_request(request(["brightness-flicker"], model=PERCEPTION, runtime="docker"))

    assert len(built_images()) == 1


def test_a_fault_missing_a_dependency_on_the_worker_names_it_in_the_report(flicker, with_policy, remote):
    code = flicker / "flicker.py"
    code.write_text(f"if not __file__.startswith({str(flicker)!r}):\n    import missing_camera_library\n" +
                    code.read_text())

    report = run_request(request(["brightness-flicker"], model=PERCEPTION, runtime=ssh()))

    assert report["baseline"]["outcome"] == "pass"
    [scenario] = report["scenarios"]
    assert "my-lights/flicker.py" in scenario["error"] and "missing_camera_library" in scenario["error"]


def test_linked_fault_root_cannot_load_code_from_outside_the_repo(flicker, with_policy, tmp_path):
    marker = tmp_path / "imported"
    with (flicker / "flicker.py").open("a") as code:
        code.write(f"\nfrom pathlib import Path\nPath({str(marker)!r}).touch()\n")
    root = flicker.parent
    outside = root.rename(tmp_path / "outside")
    root.symlink_to(outside, target_is_directory=True)

    report = run_request(request())
    assert not marker.exists()
    assert [entry["vulnerability"] for entry in report["scenarios"]] == ["sensor-offset"]
    assert report["skipped"]["no_environment"][0]["vulnerability"] == "brightness-flicker"
