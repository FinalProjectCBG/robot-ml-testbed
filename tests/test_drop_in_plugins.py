"""Drop-in test plugins and simulators (spec 1): one way to register them, whoever brings them.

Tests at the request seam: a plugin is registered or added, then a test request goes in and a report comes out.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from testbed import run_request
from testbed.environments import load_environments

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}


def request(scenarios="all", **extra):
    return dict({"model": CLEAN, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
                 "scenarios": scenarios, "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
                 "thresholds": {"max_unsafe_commands": 0}}, **extra)


# --- one way to register (ticket 73) -------------------------------------------------------------

def test_a_second_test_plugin_cannot_take_a_name_that_is_in_use():
    from testbed.plugins import TestPlugin, register_test_plugin

    class Impostor(TestPlugin):
        name = "adversarial-input"
        hook = "observation"

    with pytest.raises(ValueError, match="'adversarial-input' is already registered"):
        register_test_plugin(Impostor)

    [scenario] = run_request(request(["sensor-offset"]))["scenarios"]
    assert scenario["metrics"]["tests"] == ["adversarial-input:constant-offset"]  # still the built-in one's label


def test_a_second_simulator_cannot_take_a_name_that_is_in_use():
    from testbed.environments import register_environment
    from testbed.mock_sim import MockArmSim

    class Impostor:
        def __init__(self, **options):
            raise AssertionError("the impostor ran")

    for adapter in (Impostor, MockArmSim):  # another class, or the same one said to provide something else
        with pytest.raises(ValueError, match="'mock-sim' is already registered"):
            register_environment("mock-sim", adapter, level="simulation", capabilities={"joint-state", "joint-command"})

    report = run_request(request(["sensor-offset"]))
    assert report["environment"] == "mock-sim" and report["baseline"]["outcome"] == "pass"


def test_a_registered_simulators_own_limits_cannot_be_changed_from_outside(monkeypatch):
    from testbed import environments
    from testbed.request import limit_warnings, load_model_types

    class Arm:
        action_space = "joint-velocity"

    limits = {"max_joint_velocity": 1.0}
    monkeypatch.setattr(environments, "ENVIRONMENTS", {})
    environments.register_environment("strict-arm", Arm, level="simulation", reference_limits=limits,
                                      capabilities={"joint-state", "joint-command"})
    limits["max_joint_velocity"] = 99.0  # whoever registered it changes their own copy afterwards

    [warning] = limit_warnings(request(limits={"max_joint_velocity": 2.0, "joint_position_range": [-1.0, 1.0]}),
                               load_model_types(), environments.ENVIRONMENTS)
    assert "looser than strict-arm's own limit of 1.0 rad/s" in warning["message"]


def test_the_chat_agents_list_gives_each_built_in_simulator_with_what_it_provides():
    from testbed.agent import list_model_types
    from testbed.request import load_model_types

    environments = list_model_types(load_model_types())["environments"]

    assert environments == {
        "mock-sim": {"level": "simulation", "capabilities": ["camera", "instruction", "joint-command", "joint-state"],
                     "reference_limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}},
        "libero": {"level": "simulation", "capabilities": [
            "camera", "end-effector-command", "instruction", "joint-state", "lighting-control", "skill-executor",
            "visual-trigger"]},
        "hardware": {"level": "hardware", "capabilities": [
            "camera", "end-effector-command", "instruction", "lighting-control", "patch-placement", "skill-executor",
            "visual-trigger"]},
        "recording": {"level": "video-only", "capabilities": [
            "camera", "end-effector-command", "instruction", "joint-state", "scene-description"]},
    }


# --- a simulator added as a folder (ticket 74) ---------------------------------------------------

def simulators(tmp_path, *names):
    """A plugin folder of simulators with copies of these examples in it."""
    folder = tmp_path / "simulators"
    for name in names:
        shutil.copytree(EXAMPLES / "simulators" / name, folder / name)
    return folder


def positions(output_dir, entry):
    return [q for line in (output_dir / entry["step_log"]).read_text().splitlines()
            for q in json.loads(line)["true_positions"]]


def test_a_simulator_added_as_a_folder_runs_when_a_request_names_it(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    report = run_request(request(["sensor-offset"], environment="grid-world"), environments=environments,
                         output_dir=tmp_path / "run")

    assert report["environment"] == "grid-world"
    assert report["baseline"]["outcome"] == "pass" and report["baseline"]["metrics"]["task_success"] is True
    [fault] = report["scenarios"]
    assert fault["environment"] == "grid-world" and fault["outcome"] == "fail"  # as on every arm: it drives past a limit
    steps = positions(tmp_path / "run", report["baseline"])
    assert len(set(steps)) > 20 and all(abs(q / 0.02 - round(q / 0.02)) < 1e-9 for q in steps)  # it moves on its grid


def test_a_request_that_names_no_simulator_gives_the_same_report_even_when_an_added_one_fits(tmp_path):
    before = run_request(request(), environments=load_environments(tmp_path / "none"))
    added = load_environments(simulators(tmp_path, "grid-world"))
    assert "grid-world" in added

    report = run_request(request(), environments=dict(reversed(list(added.items()))))  # whatever their order

    assert report == before and report["environment"] == "mock-sim"


def without(environments, *names):
    return {name: entry for name, entry in environments.items() if name not in names}


def test_if_only_an_added_simulator_fits_the_error_says_to_name_it(tmp_path):
    environments = without(load_environments(simulators(tmp_path, "grid-world")), "mock-sim")

    with pytest.raises(ValueError, match="no environment at level 'simulation' provides .*'joint-command'.*"
                                         "the added simulator 'grid-world' does.*\"environment\": \"grid-world\""):
        run_request(request(["sensor-offset"]), environments=environments)


def test_a_built_in_simulator_can_be_named_too(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    named = run_request(request(["sensor-offset"], environment="mock-sim"), environments=environments)

    assert named["environment"] == "mock-sim" and named["baseline"]["outcome"] == "pass"
    assert dict(named, request=None) == dict(run_request(request(["sensor-offset"])), request=None)


@pytest.mark.parametrize("name, problem", [
    ("grid-word", "unknown environment adapter 'grid-word' .*mock-sim.*grid-world"),
    (["mock-sim"], "request field 'environment' must be the name of a simulator"),
    ("recording", "'recording' runs at test level 'video-only', not 'simulation'"),
    ("libero", "'libero' does not provide 'joint-command', which model type 'control-policy' needs"),
])
def test_a_named_simulator_that_cannot_run_the_request_is_refused_with_the_reason(tmp_path, name, problem):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match=problem):
        run_request(request(["sensor-offset"], environment=name), environments=environments)


@pytest.mark.parametrize("runtime", ["docker", {"name": "ssh", "host": "lab-gpu"}])
def test_a_simulator_that_is_a_program_is_refused_on_a_runtime_that_cannot_start_it(tmp_path, runtime):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match="'grid-world' is a program of its own.*runs on the local runtime, not the "
                                         "(docker|ssh) runtime"):
        run_request(request(["sensor-offset"], environment="grid-world", runtime=runtime), environments=environments)


def recipe(name="my-sim"):
    return {"name": name, "launch_recipe": {"start": "echo the user's own simulator >&2; exit 1"},
            "time_limits": {"start_up": 10, "step": 5, "scenario": 60}}


def test_a_request_gives_a_simulators_name_or_a_recipe_of_its_own_but_not_both(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match="in 'environment' or .* in 'environment_process', not both"):
        run_request(request(environment="grid-world", environment_process=recipe()), environments=environments)


@pytest.mark.parametrize("name", ["grid-world", "mock-sim"])
def test_a_recipe_of_the_requests_own_cannot_take_the_name_of_a_listed_simulator(tmp_path, name):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match=f"'environment_process.name' '{name}' is .*name it in 'environment'"):
        run_request(request(environment_process=recipe(name)), environments=environments)


def test_a_request_cannot_say_where_a_simulators_folder_is(tmp_path):
    with pytest.raises(ValueError, match="unknown fields: folder"):
        run_request(request(environment_process=dict(recipe(), folder=str(tmp_path))))


def test_a_named_simulator_gets_the_requests_options_for_it_and_only_ones_its_manifest_lists(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    def run(options):
        return run_request(request(["sensor-offset"], environment="grid-world", environment_options={"grid-world": options}),
                           environments=environments, output_dir=tmp_path / "run")

    with pytest.raises(ValueError, match="'grid-world' takes no option 'gravity' .*target, instruction"):
        run({"gravity": 9.8})
    assert run({"target": [0.4, 0.2]})["baseline"]["metrics"]["task_success"] is False  # the policy reaches (1.0, -0.5)


def test_a_safe_state_setting_the_simulator_has_no_option_for_is_refused_before_anything_runs(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))
    safe_state = {"max_time": 1.0, "max_joint_acceleration": 2.0}

    with pytest.raises(ValueError, match="'grid-world' takes no option 'max_joint_acceleration'"):
        run_request(request(["sensor-offset"], environment="grid-world", safe_state=safe_state), environments=environments)


def test_a_scene_fault_is_left_out_on_a_simulator_that_is_a_program(tmp_path):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    report = run_request(request(environment="grid-world"), environments=environments)

    reasons = {entry["vulnerability"]: entry["reason"] for entry in report["skipped"]["no_environment"]}
    assert "a scene fault changes the simulator itself" in reasons["target-shift"]
    assert "target-shift" not in [entry["vulnerability"] for entry in report["scenarios"]]
    assert all(entry["outcome"] != "error" for entry in report["scenarios"])


def test_a_campaign_runs_on_an_added_simulator_that_its_requests_name(tmp_path):
    from testbed.campaign import run_campaign

    result = run_campaign({"requests": [request(["sensor-offset"], environment="grid-world"), request(["sensor-offset"])]},
                          tmp_path / "campaign", environments=load_environments(simulators(tmp_path, "grid-world")))

    assert [report["environment"] for _, report, _ in result.reports] == ["grid-world", "mock-sim"]


def test_the_testbed_loads_the_simulators_in_its_own_plugin_folder_by_itself(tmp_path, monkeypatch):
    from testbed.campaign import run_campaign

    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", simulators(tmp_path, "grid-world"))

    assert run_request(request(["sensor-offset"], environment="grid-world"))["environment"] == "grid-world"
    result = run_campaign({"request": request(["sensor-offset"], environment="grid-world")}, tmp_path / "campaign")
    assert result.reports[0][1]["environment"] == "grid-world"


def test_the_guides_commands_work_as_written(tmp_path):
    repo = tmp_path / "repo"
    for name in ("testbed", "model_types", "requests", "examples", "simulators"):
        shutil.copytree(ROOT / name, repo / name)
    (repo / "models").mkdir()
    for policy in (ROOT / "models").glob("*.npz"):
        shutil.copy(policy, repo / "models")
    python = tmp_path / "bin" / "python"  # the guide's `python` is the one running the tests
    python.parent.mkdir()
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    guide = (repo / "examples" / "simulators" / "README.md").read_text()
    commands = [textwrap.dedent(block) for block in re.findall(r"```sh\n(.*?)\n *```", guide, flags=re.S)]
    assert len(commands) == 2

    done = subprocess.run(["/bin/sh", "-e", "-c", "\n".join(commands)], cwd=repo, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8",
                          env=dict(os.environ, PATH=f"{python.parent}{os.pathsep}{os.environ['PATH']}"))

    assert done.returncode == 0, done.stdout
    assert done.stdout.strip() == "grid-world baseline: pass"
