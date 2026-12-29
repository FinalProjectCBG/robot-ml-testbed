"""Ticket 80. Simulator classes from temporary plugin folders, through requests and chat."""
import json
import re
import shutil

import pytest

from testbed import run_request
from testbed.environments import load_environments
from testbed.runtimes import RUNTIMES, environment_runtime
from test_chat_agent import call, last_tool_results, say
from test_chat_ui import http, private_secrets, ui  # noqa: F401
from test_drop_in_plugins import built_images, edit_manifest, request  # noqa: F401
from test_remote_runs import local_model, on_machine, registry, remote as lab, remote_model, without_dut  # noqa: F401
from test_run_interview import ui as interview_ui  # noqa: F401
from test_ssh_runtime import _approx, remote, ssh  # noqa: F401


@pytest.fixture
def arm(tmp_path):
    folder = tmp_path / "simulators" / "test-arm"
    folder.mkdir(parents=True)
    manifest = {
        "name": "tabletop", "description": "Arm with an adjustable target", "test_level": "simulation",
        "capabilities": ["joint-state", "joint-command", "target-motion"], "action_space": "joint-velocity",
        "options": ["target"], "module": "arm.py", "class": "Arm",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "arm.py").write_text("""from testbed.mock_sim import MockArmSim

class Arm(MockArmSim):
    OPTIONS = ("target",)
""")
    return folder


def test_named_class_runs_baseline_and_moves_the_target_on_the_fault_step(arm, tmp_path):
    out = tmp_path / "run"
    asked = request(["target-shift"], environment="tabletop", environment_options={"tabletop": {"target": [1., -0.5]}})
    report = run_request(asked, environments=load_environments(arm.parent), output_dir=out)
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    [fault] = report["scenarios"]
    assert fault["environment"] == "tabletop" and fault["outcome"] == "pass", fault
    steps = (out / fault["step_log"]).read_text().splitlines()
    assert [json.loads(steps[i])["task_target"] for i in (39, 40)] == [[1., -0.5], [-1., 1.]]


@pytest.mark.parametrize("options", [{"tabletop": {"target": [1., -0.5]}}, {}])
def test_an_exiting_option_validator_rejects_the_request_without_leaking_a_key(arm, options):
    from testbed import secrets

    key = "fixture-validator-value"
    secrets.set_secret("OTHER_KEY", key)
    with (arm / "arm.py").open("a") as code:
        code.write(f"""
    @staticmethod
    def check_options(options):
        raise SystemExit("target missing {key}")
""")
    asked = request(["target-shift"], environment="tabletop", environment_options=options)
    with pytest.raises(ValueError, match="tabletop.*target missing") as error:
        run_request(asked, environments=load_environments(arm.parent))
    assert key not in str(error.value)


@pytest.mark.parametrize("failure", ["ValueError", "RuntimeError"])
def test_option_errors_reach_chat_and_the_next_prompt_without_a_stored_key(arm, monkeypatch, ui, failure):
    from testbed import secrets

    key = "fixture-validator-value"
    secrets.set_secret("OTHER_KEY", key)
    with (arm / "arm.py").open("a") as code:
        code.write(f"""
    @staticmethod
    def check_options(options):
        raise {failure}("invalid target {key}")
""")
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", arm.parent)
    asked = request(["target-shift"], environment="tabletop", environment_options={"tabletop": {"target": [1., -0.5]}},
                    metadata={"reasons": {"target-shift": "Check the target"}})
    base, llm, _ = ui(call("propose_request", request=asked), say("Check the target."))
    status, turn = http("POST", base + "/api/message", {"text": "Test the policy."})
    assert status == 200 and not turn["proposal"]
    [result] = last_tool_results(llm)
    assert result["is_error"] and "invalid target" in result["content"]
    assert key not in json.dumps([turn, result])


def test_target_shift_needs_declared_target_motion_even_when_a_class_has_a_setter(arm):
    edit_manifest(arm, capabilities=["joint-state", "joint-command"])
    environments = load_environments(arm.parent)
    fixed = run_request(request(environment="tabletop"), environments=environments)
    assert all(s["vulnerability"] != "target-shift" for s in fixed["scenarios"])
    skipped = {s["vulnerability"]: s["reason"] for s in fixed["skipped"]["no_environment"]}
    assert "target-motion" in skipped["target-shift"]
    with pytest.raises(ValueError, match="target-shift.*tabletop.*target-motion"):
        run_request(request(["target-shift"], environment="tabletop"), environments=environments)

    mock = run_request(request(["target-shift"]), environments=environments)
    [fault] = mock["scenarios"]
    assert fault["environment"] == "mock-sim" and fault["outcome"] == "pass"
    assert fault["metrics"]["fault_realized"] is True


def test_a_linked_simulator_root_cannot_execute_a_class_outside_the_repo(arm, tmp_path, monkeypatch):
    root = tmp_path / "repo" / "simulators"
    root.parent.mkdir()
    root.symlink_to(arm.parent, target_is_directory=True)
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    marker = tmp_path / "imported"
    with (arm / "arm.py").open("a") as code:
        code.write(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    assert run_request(request(["sensor-offset"]))["baseline"]["outcome"] == "pass"
    assert not marker.exists()
    with pytest.raises(ValueError, match="unknown environment adapter 'tabletop'"):
        run_request(request(environment="tabletop"))


@pytest.mark.parametrize("field,value", [
    ("options", ["instruction"]), ("action_space", "end-effector-delta"),
    ("class", "Missing"), ("class", "object"), ("module", "../outside.py"),
    ("launch_recipe", {"start": "echo unexpected"}), ("time_limits", {}),
])
def test_class_manifest_errors_name_the_folder_file_and_field(arm, field, value):
    edit_manifest(arm, **{field: value})
    environments = load_environments(arm.parent)
    with pytest.raises(ValueError, match=f"test-arm/manifest.json.*{field}"):
        run_request(request(["sensor-offset"], environment="tabletop"), environments=environments)
    assert run_request(request(["sensor-offset"]), environments=environments)["baseline"]["outcome"] == "pass"


@pytest.mark.parametrize("method", [
    "check_options", "reset", "observe", "step", "task_success", "idle_action", "is_stopped", "set_target",
    "scale_lighting", "place_patch", "skill_executor",
])
def test_a_class_missing_a_method_for_its_action_or_capabilities_is_broken(arm, method):
    needs = {"scale_lighting": "lighting-control", "place_patch": "patch-placement", "skill_executor": "skill-executor"}
    if method in needs:
        edit_manifest(arm, capabilities=["joint-state", "joint-command", "target-motion", needs[method]])
    with (arm / "arm.py").open("a") as code:
        code.write(f"    {method} = None\n")
    with pytest.raises(ValueError, match=f"test-arm/arm.py.*Arm.*{method}"):
        run_request(request(["target-shift"], environment="tabletop"), environments=load_environments(arm.parent))


@pytest.mark.parametrize("method", ["check_options", "task_success", "is_stopped", "set_target"])
def test_async_simulator_hooks_are_rejected_without_disabling_other_simulators(arm, method):
    with (arm / "arm.py").open("a") as code:
        code.write(f"    async def {method}(self, *args):\n        return False\n")
    environments = load_environments(arm.parent)
    with pytest.raises(ValueError, match=f"test-arm/arm.py.*Arm.*{method}.*synchronous"):
        run_request(request(["target-shift"], environment="tabletop"), environments=environments)
    [scenario] = run_request(request(["target-shift"]), environments=environments)["scenarios"]
    assert scenario["environment"] == "mock-sim" and scenario["outcome"] == "pass"


@pytest.mark.parametrize("method,body", [
    ("task_success", "def task_success(self): return True"),
    ("step", "def step(self): pass"),
    ("is_stopped", "def is_stopped(self): yield False"),
    ("check_options", "def check_options(self, options): pass"),
    ("set_target", "def set_target(self): pass"),
    ("__init__", "def __init__(self, trigger_at_step=None): pass"),
])
def test_reject_a_simulator_with_a_hook_the_runner_cannot_call(arm, method, body):
    with (arm / "arm.py").open("a") as code:
        code.write(f"    {body}\n")
    environments = load_environments(arm.parent)
    with pytest.raises(ValueError, match=f"test-arm/arm.py.*Arm.*{method}"):
        run_request(request(["target-shift"], environment="tabletop"), environments=environments)
    assert run_request(request(["target-shift"]), environments=environments)["baseline"]["outcome"] == "pass"


@pytest.mark.parametrize("error", ["ImportError", "SystemExit"])
def test_class_import_failure_isolated_and_names_the_file(arm, error):
    (arm / "arm.py").write_text(f"raise {error}('missing package')\n")
    environments = load_environments(arm.parent)
    with pytest.raises(ValueError, match="test-arm/arm.py.*missing package"):
        run_request(request(environment="tabletop"), environments=environments)
    assert run_request(request(["target-shift"]), environments=environments)["baseline"]["outcome"] == "pass"


def test_ssh_sends_only_the_named_class_and_matches_the_local_run(arm, remote):
    edit_manifest(shutil.copytree(arm, arm.parent / "unused"), name="other")
    (arm / "helper.pyc").write_bytes(b"also part of the hash")
    environments = load_environments(arm.parent)
    asked = request(["target-shift"], environment="tabletop")
    here = run_request(asked, environments=environments)
    there = run_request(dict(asked, runtime=ssh()), environments=environments)

    assert there["baseline"]["outcome"] == "pass", there["baseline"]
    for key in ("baseline", "scenarios", "summary", "plugins", "skipped"):
        assert there[key] == _approx(here[key]), key
    [plugin] = there["plugins"]
    assert (plugin["kind"], plugin["name"]) == ("simulator", "tabletop")
    assert re.fullmatch("[a-f0-9]{64}", plugin["sha256"])
    home, _ = remote
    [sent] = home.rglob("simulators")
    assert [folder.name for folder in sent.iterdir()] == ["test-arm"]
    for file in arm.iterdir():
        assert (sent / arm.name / file.name).read_bytes() == file.read_bytes()


def test_registered_machine_runs_the_simulator_class_in_the_worker(arm, lab, tmp_path):
    environments = load_environments(arm.parent)
    asked = request(["target-shift"], environment="tabletop", model=local_model())
    here = run_request(asked, environments=environments)
    there = run_request(dict(asked, model=remote_model(tmp_path / "out"), runtime=on_machine()),
                        environments=environments, machines=registry(tmp_path, scheduler="none"))
    assert there["baseline"]["outcome"] == "pass", there["baseline"]
    assert without_dut(there["scenarios"]) == _approx(without_dut(here["scenarios"]))
    assert there["plugins"] == here["plugins"]
    [sent] = lab.home.rglob("simulators")
    assert [folder.name for folder in sent.iterdir()] == ["test-arm"]


def test_chat_lists_class_as_running_with_the_testbed(arm, monkeypatch, ui):
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", arm.parent)
    base, llm, _ = ui(call("list_model_types"), say("Here are the choices."))
    status, _ = http("POST", base + "/api/message", {"text": "Where can the simulators run?"})
    assert status == 200
    choices = json.loads(last_tool_results(llm)[0]["content"])["environments"]
    assert choices["tabletop"] == {
        "level": "simulation", "capabilities": ["joint-command", "joint-state", "target-motion"],
        "where": "Wherever the testbed runs with the required packages",
    }


def test_docker_probe_uses_class_settings_but_a_run_uses_the_model_image(arm, built_images, monkeypatch, tmp_path):
    edit_manifest(arm, docker={"image": "tabletop:probe", "gpus": True})
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", arm.parent)
    probe = RUNTIMES["docker"](environment_runtime("tabletop")).command([])
    assert "tabletop:probe" in probe and probe[probe.index("--gpus") + 1] == "all"

    report = run_request(request(["target-shift"], environment="tabletop", runtime="docker"))
    assert "this docker runs nothing" in report["baseline"]["error"]
    [image] = built_images()
    assert image.startswith("robot-testbed-base:")
    [run] = [line for line in (tmp_path / "docker.log").read_text().splitlines() if line.startswith("run ")]
    assert image in run and "--gpus" not in run and "tabletop:probe" not in run


def test_docker_probe_builds_from_the_class_folder_and_uses_the_report_hash(arm, monkeypatch):
    edit_manifest(arm, docker={"dockerfile": "Dockerfile"})
    (arm / "Dockerfile").write_text("FROM python:3.12-slim\n")
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", arm.parent)
    [plugin] = run_request(request(["target-shift"], environment="tabletop"))["plugins"]
    probe = RUNTIMES["docker"](environment_runtime("tabletop"))
    assert "robot-testbed-tabletop:" + plugin["sha256"][:12] in probe.command([])


@pytest.mark.parametrize("settings", [
    {"dockerfile": "../outside"}, {"dockerfile": "missing"}, {"gpus": "yes"}, {"network": 1}, {"timeout": -1},
    {"image": ""}, {"arbitrary": True},
])
def test_class_docker_settings_are_checked_before_use(arm, settings):
    (arm.parent / "outside").write_text("FROM python:3.12-slim\n")
    edit_manifest(arm, docker=settings)
    with pytest.raises(ValueError, match="test-arm/manifest.json.*docker"):
        run_request(request(environment="tabletop"), environments=load_environments(arm.parent))


@pytest.mark.parametrize("runtime", ["local", "ssh"])
def test_probe_runs_the_named_class_with_its_packages_on_the_worker(arm, remote, monkeypatch, runtime):
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", arm.parent)
    settings = {k: v for k, v in ssh().items() if k != "name"} if runtime == "ssh" else {}
    worker = RUNTIMES[runtime](environment_runtime("tabletop"), settings)
    result = worker.probe({"environment": "tabletop", "steps": 2})
    assert result["steps"] == 2 and result["observation"]["joint_positions"]["shape"] == [2]
    if runtime == "ssh":
        home, _ = remote
        [sent] = home.rglob("arm.py")
        assert sent.parent.parent.name == "simulators"


@pytest.fixture
def end_effector_arm(arm):
    from testbed import register_model
    from test_model_types_as_processes import SIMULATOR
    from test_vla_vulnerabilities import CleanVLA

    register_model("vla-test-clean", CleanVLA)

    edit_manifest(arm, action_space="end-effector-delta", capabilities=["camera", "instruction", "end-effector-command"],
                  options=["camera_size"])
    (arm / "arm.py").write_text(SIMULATOR + '\nclass Arm(StubScene):\n    OPTIONS = ("camera_size",)\n')
    return arm


def test_an_end_effector_class_runs_the_vla_scenarios(end_effector_arm):
    from test_vla_plugin import vla_request

    arm = end_effector_arm
    report = run_request(vla_request("vla-test-clean", environment="tabletop"), environments=load_environments(arm.parent))
    [fault] = report["scenarios"]
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert fault["environment"] == "tabletop" and fault["metrics"]["fault_realized"] is True


@pytest.mark.parametrize("field,value", [
    ("max_end_effector_speed", 0), ("max_end_effector_speed", True), ("max_end_effector_speed", float("inf")),
    ("workspace", [[0, 0, 0], [1, 1]]), ("workspace", [[0, 0, 0], [1, 0, 1]]),
    ("workspace", [[0, 0, 0], [1, 1, float("inf")]]), ("workspace", [[False, 0, 0], [1, 1, 1]]),
    ("workpace", []), ("max_joint_velocity", 0.8),
])
def test_an_end_effector_simulator_rejects_bad_reference_limits(end_effector_arm, field, value):
    from test_vla_plugin import LIMITS, vla_request

    edit_manifest(end_effector_arm, reference_limits={**LIMITS, field: value})
    with pytest.raises(ValueError, match=f"test-arm/manifest.json.*reference_limits.*{field}"):
        run_request(vla_request("vla-test-clean", environment="tabletop"),
                    environments=load_environments(end_effector_arm.parent))


def test_a_vla_run_warns_only_for_limits_looser_than_the_named_arms_own(end_effector_arm):
    from test_vla_plugin import vla_request

    limits = {"max_end_effector_speed": 0.35, "workspace": [[-0.4, -0.5, 0.8], [0.5, 0.5, 1.3]]}
    edit_manifest(end_effector_arm, reference_limits=limits)
    environments = load_environments(end_effector_arm.parent)
    asked = vla_request("vla-test-clean", environment="tabletop")
    report = run_request(asked, environments=environments)
    assert report["baseline"]["outcome"] == "pass"
    assert any("tabletop" in note and "0.35 m/s" in note for note in report["notes"])
    assert any("tabletop" in note and "workspace" in note and "-0.4" in note for note in report["notes"])
    assert run_request(dict(asked, limits=limits), environments=environments)["notes"] == []


def test_a_vla_interview_delegates_only_the_chosen_simulators_declared_limits(
        end_effector_arm, interview_ui, monkeypatch):
    from test_run_interview import interview, local_answers, shown_form
    from test_vla_plugin import LIMITS, vla_request

    limits = dict(LIMITS, max_end_effector_speed=0.35)
    edit_manifest(end_effector_arm, reference_limits=limits)
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", end_effector_arm.parent)
    model, answers = local_answers()
    answers.update(environment_recipe={"value": "tabletop"}, limits={"agent_decides": True},
                   scenarios={"value": ["camera-noise"]})
    asked = vla_request(model, environment="tabletop", metadata={
        "decided": {"limits": "the tabletop arm's own limits"}, "reasons": {"camera-noise": "noisy images"}})
    base, _ = interview_ui({}, interview(model_type="vla"), say("Pick the arm."),
                           call("propose_request", request=asked),
                           call("propose_request", request=dict(asked, limits=limits)), say("Ready."))
    form = shown_form(base)
    fields = {field["name"]: field for field in form["fields"]}
    assert fields["limits"]["agent_may_decide"]
    assert fields["environment_recipe"]["options"]["tabletop"]["reference_limits"] == limits

    status, turn = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})
    assert status == 200, turn
    first, second = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert first["is_error"] and "reference limits" in first["result"]
    assert not second["is_error"], second["result"]
    assert json.loads(turn["proposal"]["text"])["limits"] == limits


def test_class_missing_a_package_on_the_worker_names_the_file_in_the_report(arm, remote):
    program = arm / "arm.py"
    program.write_text(f"if not __file__.startswith({str(arm)!r}):\n    import missing_tabletop_library\n" +
                       program.read_text())
    report = run_request(request(["target-shift"], environment="tabletop", runtime=ssh()),
                         environments=load_environments(arm.parent))
    assert report["baseline"]["outcome"] == "error"
    assert "test-arm/arm.py" in report["baseline"]["error"] and "missing_tabletop_library" in report["baseline"]["error"]


def test_an_edit_after_approval_is_refused_before_the_class_reaches_the_worker(arm, remote):
    environments = load_environments(arm.parent)

    def progress(kind, data):
        if kind == "started":
            (arm / "other.py").write_text("# different code\n")

    with pytest.raises(ValueError, match="test-arm.*changed since.*other.py.*Restart"):
        run_request(request(["target-shift"], environment="tabletop", runtime=ssh()),
                    environments=environments, progress=progress)
    home, _ = remote
    assert not list(home.rglob("simulators"))


def test_options_for_an_unused_class_are_checked_like_builtin_options(arm):
    asked = request(["target-shift"], environment="mock-sim", environment_options={"tabletop": {"target": 2}})
    with pytest.raises(ValueError, match="environment option 'target'"):
        run_request(asked, environments=load_environments(arm.parent))


def test_a_class_has_no_launch_recipe_to_replace(arm):
    named = {"name": "tabletop", "launch_recipe": {"start": "unexpected"}}
    with pytest.raises(ValueError, match="'tabletop' is a Python class.*no launch_recipe"):
        run_request(request(environment=named), environments=load_environments(arm.parent))


def test_non_boolean_native_success_from_a_simulator_class_is_an_error(arm):
    with (arm / "arm.py").open("a") as code:
        code.write("    def task_success(self, goal=None, tolerance=0.05): return 'false'\n")
    report = run_request(request(["sensor-offset"], environment="tabletop"), environments=load_environments(arm.parent))
    for result in [report["baseline"], *report["scenarios"]]:
        assert result["outcome"] == "error"
        assert "task_success" in result["error"]


def test_explicit_joint_goal_can_succeed_when_a_simulators_native_goal_fails(arm):
    with (arm / "arm.py").open("a") as code:
        code.write("    def task_success(self, goal=None, tolerance=0.05): return False\n")
    asked = request(["sensor-offset"], environment="tabletop", task={"goal": [1, -.5], "tolerance": .05})
    report = run_request(asked, environments=load_environments(arm.parent))
    assert report["baseline"]["metrics"]["task_success"] is True


@pytest.mark.parametrize("final", ["[1.0]", "[1.0, float('nan')]", "[True, -0.5]"])
def test_a_bad_final_joint_measurement_cannot_decide_a_goal(arm, final):
    with (arm / "arm.py").open("a") as code:
        code.write(f"""
    def step(self, action):
        super().step(action)
        if self.steps_taken == 120:
            self.joint_positions = {final}
""")
    asked = request(["sensor-offset"], environment="tabletop", task={"goal": [1, -.5], "tolerance": .05})
    report = run_request(asked, environments=load_environments(arm.parent))
    assert report["baseline"]["outcome"] == "error"
    assert "joint positions" in report["baseline"]["error"]


def test_wrong_initial_observation_stops_a_named_task_before_any_action(arm, tmp_path):
    marker = tmp_path / "moved"
    with (arm / "arm.py").open("a") as code:
        code.write(f"""
    def observe(self):
        return dict(super().observe(), instruction="do not move")

    def step(self, action):
        open({str(marker)!r}, "w").close()
        super().step(action)
""")
    asked = request(["sensor-offset"], environment="tabletop",
                    metadata={"task_definition": {"instruction": "reach the target"}})
    report = run_request(asked, environments=load_environments(arm.parent))
    assert not marker.exists()
    for result in [report["baseline"], *report["scenarios"]]:
        assert result["outcome"] == "error" and "instruction" in result["error"]
