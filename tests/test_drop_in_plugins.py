"""Drop-in test plugins and simulators (spec 1): one way to register them, whoever brings them.

Tests at the request seam: a plugin is registered or added, then a test request goes in and a report comes out.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import traceback
from pathlib import Path

import pytest

from testbed import load_model_types, run_request
from testbed.environments import load_environments
from testbed.render import render_report
from test_chat_agent import call, last_tool_results, say
from test_chat_ui import http, private_secrets, ui, wait_for_run  # noqa: F401
from test_remote_runs import (_approx, every_file_under, local_model, on_machine, registry, remote as lab,  # noqa: F401
                              remote_model, run_folder, without_dut)
from test_remote_runs_review3 import ssh_wrapper
from test_ssh_runtime import remote, ssh  # noqa: F401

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

    for entry in environments.values():
        assert entry.pop("where") == "Wherever the testbed runs with the required packages"
    assert environments == {
        "mock-sim": {"level": "simulation", "capabilities": ["camera", "instruction", "joint-command", "joint-state",
                                                               "target-motion"],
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
    before = run_request(request())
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

    with pytest.raises(ValueError, match="'grid-world' is a program of its own.*runs on the local runtime, or on a "
                                         "registered remote machine if the model is there; not on the (docker|ssh) runtime"):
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


@pytest.mark.parametrize("environment", ["grid-world", {"name": "grid-world"}])
def test_a_named_simulator_gets_the_requests_options_for_it_and_only_ones_its_manifest_lists(tmp_path, environment):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    def run(options):
        return run_request(request(["sensor-offset"], environment=environment, environment_options={"grid-world": options}),
                           environments=environments, output_dir=tmp_path / "run")

    with pytest.raises(ValueError, match="'grid-world' takes no option 'gravity' .its options: target."):
        run({"gravity": 9.8})
    assert run({"target": [0.4, 0.2]})["baseline"]["metrics"]["task_success"] is False  # the policy reaches (1.0, -0.5)


@pytest.mark.parametrize("options, problem", [
    ({"grid-world": {"gravity": 9.8}}, "'grid-world' takes no option 'gravity'"),
    ({"libero": {"task_id": -1}}, "'task_id'"),
])
def test_options_for_a_simulator_the_run_does_not_use_are_checked_too(tmp_path, options, problem):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match=problem):
        run_request(request(["sensor-offset"], environment="mock-sim", environment_options=options), environments=environments)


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


def test_the_folders_own_setup_lines_and_time_limits_are_used(tmp_path):
    root = simulators(tmp_path, "grid-world")
    start = json.loads((root / "grid-world" / "manifest.json").read_text())["launch_recipe"]["start"]

    def run(setup, start_up):
        edit_manifest(root / "grid-world", launch_recipe={"setup": setup, "start": f"$PAUSE; {start}"},
                      time_limits={"start_up": start_up, "step": 5, "scenario": 60})
        return run_request(request(["sensor-offset"], environment="grid-world"), environments=load_environments(root))

    assert run(["PAUSE=true"], 20)["baseline"]["outcome"] == "pass"
    late = run(["PAUSE='sleep 30'"], 0.5)
    assert late["baseline"]["outcome"] == "error" and "start-up limit of 0.5 s" in late["baseline"]["error"]


def test_a_named_built_in_simulator_is_used_even_if_another_one_would_be_picked_first(monkeypatch):
    from testbed.environments import ENVIRONMENTS

    monkeypatch.setitem(ENVIRONMENTS, "second-sim", dict(ENVIRONMENTS["mock-sim"]))

    assert run_request(request(["sensor-offset"]))["environment"] == "mock-sim"
    report = run_request(request(["sensor-offset"], environment="second-sim"))

    assert report["environment"] == report["scenarios"][0]["environment"] == "second-sim"


@pytest.mark.parametrize("target", [[], [1.0], [1.0, "far"], 1.0])
def test_the_grid_world_does_not_judge_a_run_without_a_proper_target(tmp_path, target):
    report = run_request(request(["sensor-offset"], environment="grid-world",
                                 environment_options={"grid-world": {"target": target}}),
                         environments=load_environments(simulators(tmp_path, "grid-world")))

    assert report["baseline"]["outcome"] == "error"
    assert "'target' must be [joint 0, joint 1]" in report["baseline"]["error"]


def test_an_added_simulator_changes_no_skip_reason_in_the_reports_of_others(tmp_path):
    root = model_types(tmp_path)
    vulnerabilities = json.loads((root / "control-policy" / "manifest.json").read_text())["vulnerabilities"]
    on_a_grid = dict(vulnerabilities[0], name="on-a-grid", required_capabilities=["grid"])
    edit_manifest(root / "control-policy", vulnerabilities=[on_a_grid, *vulnerabilities])
    simulator = simulators(tmp_path, "grid-world")
    edit_manifest(simulator / "grid-world", capabilities=["joint-state", "joint-command", "instruction", "grid"])
    loaded, added = load_model_types(root), load_environments(simulator)

    assert run_request(request(), model_types=loaded, environments=added) == run_request(request(), model_types=loaded)

    with pytest.raises(ValueError, match="'on-a-grid' cannot be picked: .*the added simulator 'grid-world' does"):
        run_request(request(["on-a-grid"]), model_types=loaded, environments=added)  # here it helps to say so


def test_the_agent_lists_simulators_and_where_they_can_run_without_starting_one(tmp_path, ui, monkeypatch):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", launch_recipe={"start": f"touch '{tmp_path}/started'"})
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    base, llm, _ = ui(call("list_model_types"), say("Here are the choices."))
    http("POST", base + "/api/message", {"text": "What simulators can I use?"})

    choices = json.loads(last_tool_results(llm)[0]["content"])["environments"]
    assert set(choices) == {"mock-sim", "libero", "hardware", "recording", "grid-world"}
    assert choices["grid-world"] == {
        "level": "simulation", "capabilities": ["instruction", "joint-command", "joint-state"],
        "where": "Local runtime or a registered remote machine with the required packages",
        "reference_limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}}
    assert choices["mock-sim"]["where"] == "Wherever the testbed runs with the required packages"
    assert not (tmp_path / "started").exists()


def test_the_chat_approves_a_named_simulator_in_full_but_refuses_a_process_using_its_name(
        tmp_path, ui, monkeypatch):
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", simulators(tmp_path, "grid-world"))
    reasons = {"metadata": {"reasons": {"sensor-offset": "a miscalibrated sensor"}}}
    named = request(["sensor-offset"], environment="grid-world", **reasons)
    taken = request(["sensor-offset"], environment_process=recipe("grid-world"), **reasons)
    base, llm, _ = ui(call("propose_request", request=named), say("One."), call("propose_request", request=taken),
                      say("Two."), say("Here is the report."))
    _, turn = http("POST", base + "/api/message", {"text": "on the grid"})
    proposal = turn["proposal"]
    assert proposal, last_tool_results(llm)
    launch = {"name": "grid-world", "launch_recipe": {"setup": [], "start": 'python3 "$ROBOT_TESTBED_PLUGIN_FOLDER/grid_world.py"'},
              "time_limits": {"start_up": 20, "step": 5, "scenario": 120}}
    assert json.loads(proposal["text"])["environment"] == proposal["simulator_launch"] == launch
    assert not proposal.get("replaced_recipe")
    _, turn = http("POST", base + "/api/message", {"text": "with my own"})
    assert turn["proposal"] is None
    assert "'environment_process.name' 'grid-world' is an added simulator's name" in last_tool_results(llm)[0]["content"]

    _, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    run = wait_for_run(base, started["run"])
    assert run["state"] == "done", run
    report = json.loads(http("GET", base + "/runs/R1/report.json")[1])
    assert report["request"]["environment"] == launch
    assert report["environment"] == "grid-world" and report["baseline"]["outcome"] == "pass"


def test_approval_marks_a_replaced_recipe_and_binds_both_recipes_even_if_the_agent_claims_otherwise(
        tmp_path, ui, monkeypatch):
    root = simulators(tmp_path, "grid-world")
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    default = {"setup": ["export PLAN=A"], "start": start_of(root), "resources": {"gpus": 1}}
    edit_manifest(root / "grid-world", launch_recipe=default)
    new = {"setup": ["export PLAN=B"], "start": start_of(root), "resources": {"gpus": 2}}
    named = request(["sensor-offset"], environment={"name": "grid-world", "launch_recipe": new},
                    metadata={"reasons": {"sensor-offset": "a miscalibrated sensor"}, "replaced_recipe": new})
    base, _, _ = ui(call("propose_request", request=named), say("Different setup."))

    _, turn = http("POST", base + "/api/message", {"text": "Try the other setup."})

    proposal = turn["proposal"]
    approved = json.loads(proposal["text"])
    assert proposal["simulator_launch"]["launch_recipe"] == approved["environment"]["launch_recipe"] == new
    assert proposal["replaced_recipe"] == approved["metadata"]["replaced_recipe"] == default


def test_the_agent_can_propose_a_new_recipe_if_the_simulator_does_not_match_its_manifest(
        tmp_path, ui, monkeypatch):
    from test_suggested_fixes import approve_and_finish, explanation_request

    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", capabilities=["joint-state", "joint-command", "camera"])
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    named = request(["sensor-offset"], environment="grid-world",
                    metadata={"reasons": {"sensor-offset": "a miscalibrated sensor"}})
    fix = dict(named, environment={"name": "grid-world", "launch_recipe": {"start": "python grid_with_camera.py"}})
    base, _, app = ui(call("propose_request", request=named), say("Check this."),
                      call("propose_request", request=fix), say("Try the program with a camera."))
    _, turn = http("POST", base + "/api/message", {"text": "Test the grid."})
    run = approve_and_finish(base, turn)

    asked = explanation_request(app)
    assert "did not start" in run["report"]["baseline"]["error"]
    assert "it does not provide 'camera'" in asked
    assert '"environment.launch_recipe"' in asked and json.dumps(start_of(root)) in asked
    assert run["fix"]["recipe_change"]["environment.launch_recipe"] == {
        "old": ["start: " + start_of(root)], "new": ["start: python grid_with_camera.py"]}
    assert run["fix"]["replaced_recipe"]["start"] == start_of(root)
    assert len(app.runs) == 1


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


def repo_copy(tmp_path):
    """A copy of what a run needs from the repo, to add plugins to and start its scripts in."""
    repo = tmp_path / "repo"
    for name in ("testbed", "model_types", "requests", "examples", "simulators", "scripts", "config"):
        shutil.copytree(ROOT / name, repo / name, ignore=shutil.ignore_patterns("__pycache__"))
    (repo / "models").mkdir()
    for policy in (ROOT / "models").glob("*.npz"):
        shutil.copy(policy, repo / "models")
    return repo


def test_the_guides_commands_work_as_written(tmp_path):
    repo = repo_copy(tmp_path)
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


# --- a broken plugin is skipped and named (ticket 75) --------------------------------------------

def edit_manifest(folder, **changes):
    """Change fields of a plugin's manifest; None removes one."""
    path = folder / "manifest.json"
    manifest = dict(json.loads(path.read_text()), **changes)
    path.write_text(json.dumps({key: value for key, value in manifest.items() if value is not None}))
    return folder


def model_types(tmp_path, *added):
    """A plugin folder with copies of the model types that ship with the testbed, and of `stand-in` under these names."""
    root = tmp_path / "model_types"
    shutil.copytree(ROOT / "model_types", root, ignore=shutil.ignore_patterns("__pycache__"))
    for name in added:
        shutil.copytree(root / "stand-in", root / name, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def renamed(folder, name, **changes):
    """Give this copy of a model type a name of its own, in its manifest and its vulnerabilities."""
    vulnerabilities = json.loads((folder / "manifest.json").read_text())["vulnerabilities"]
    own = [dict(vulnerability, model_type=name) for vulnerability in vulnerabilities]
    return edit_manifest(folder, **dict({"name": name, "vulnerabilities": own}, **changes))


def damaged(folder):
    (folder / "manifest.json").write_text('{"name": "my-sim", ')


def without_time_limits(folder):
    edit_manifest(folder, time_limits=None)


def with_a_link_outside(folder):
    outside = folder.parent.parent / "elsewhere.py"
    outside.write_text("print('not part of the plugin')\n")
    (folder / "helper.py").symlink_to(outside)


def with_an_absolute_link(folder):
    (folder / "helper.py").symlink_to((folder / "grid_world.py").resolve())  # a copy would still lead here


def with_a_link_that_goes_out_and_back(folder):
    (folder / "helper.py").symlink_to(f"../{folder.name}/grid_world.py")


def with_a_link_that_goes_out_and_back_through_another(folder):
    (folder / "a" / "b" / "c").mkdir(parents=True)
    (folder / "a" / "b" / "c" / "up").symlink_to("../../../a")  # so up/../.. is outside, though it doesn't look so
    (folder / "a" / "b" / "c" / "helper.py").symlink_to(f"up/../../{folder.name}/grid_world.py")


def with_a_folder_as_manifest(folder):
    (folder / "manifest.json").unlink()
    (folder / "manifest.json").mkdir()


def with_a_manifest_that_leads_nowhere(folder):
    (folder / "manifest.json").unlink()
    (folder / "manifest.json").symlink_to(folder / "gone.json")


def with_a_manifest_that_is_nested_too_deep(folder):
    (folder / "manifest.json").write_text("[" * 200_000)


def with_a_pipe(folder):
    os.mkfifo(folder / "commands")  # reading it would wait for ever


BROKEN_SIMULATORS = [
    (with_a_pipe, "commands: not a file, a folder or a link"),
    (damaged, "manifest.json: cannot read manifest"),
    (with_a_folder_as_manifest, "manifest.json: cannot read manifest"),
    (with_a_manifest_that_leads_nowhere, "manifest.json: cannot read manifest"),
    (with_a_manifest_that_is_nested_too_deep, "manifest.json: cannot read manifest"),
    (without_time_limits, "manifest.json: manifest is missing time_limits"),
    (with_a_link_outside, "helper.py: .*leads outside the plugin's folder"),
    (with_an_absolute_link, "helper.py: this link names a path outside the plugin's folder"),
    (with_a_link_that_goes_out_and_back, "helper.py: this link names a path outside the plugin's folder"),
    (with_a_link_that_goes_out_and_back_through_another, "helper.py: this link names a path outside the plugin's folder"),
]


@pytest.mark.parametrize("break_it, problem", BROKEN_SIMULATORS)
def test_a_broken_simulator_is_refused_with_its_folder_file_and_problem_and_the_others_run(tmp_path, break_it, problem):
    root = simulators(tmp_path, "grid-world")
    break_it(edit_manifest(shutil.copytree(root / "grid-world", root / "my-sim"), name="my-sim"))
    environments = load_environments(root)

    with pytest.raises(ValueError, match=f"my-sim.*{problem}"):
        run_request(request(["sensor-offset"], environment="my-sim"), environments=environments)

    for name in ("grid-world", "mock-sim"):
        report = run_request(request(["sensor-offset"], environment=name), environments=environments)
        assert report["baseline"]["outcome"] == "pass"


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read every folder")
def test_a_plugin_folder_that_may_not_be_read_does_not_stop_the_others(tmp_path):
    root = simulators(tmp_path, "grid-world")
    closed = root / "closed"
    closed.mkdir(mode=0)
    try:
        environments = load_environments(root)
    finally:
        closed.chmod(0o755)

    with pytest.raises(ValueError, match="'closed' can't be used: .*closed/manifest.json: cannot read manifest"):
        run_request(request(environment="closed"), environments=environments)
    assert "grid-world" in environments


def code(text):
    return lambda folder: (folder / "models.py").write_text(text)


@pytest.mark.parametrize("break_it, problem", [
    (damaged, "manifest.json: cannot read manifest"),
    (lambda folder: edit_manifest(folder, inputs=None), "manifest.json: manifest is missing inputs"),
    (code("def model(:\n"), "manifest.json: plugin code 'models.py' failed to load: SyntaxError"),
    (code("raise SystemExit(3)\n"), "manifest.json: plugin code 'models.py' failed to load: SystemExit"),
    (lambda folder: edit_manifest(folder, loading={"adapters": ["stand-in"], "module": "../stand-in/models.py"}),
     "manifest.json: 'loading.module' must name a file inside the plugin folder"),
    (lambda folder: edit_manifest(folder, loading={"adapters": ["stand-in"], "module": "a\0b.py"}), "manifest.json: "),
    (with_a_link_outside, "helper.py: .*leads outside the plugin's folder"),
    (lambda folder: edit_manifest(folder, vulnerabilities=7), "manifest.json: "),  # nobody foresaw this one
])
def test_a_broken_model_type_is_refused_with_its_folder_file_and_problem_and_the_others_run(tmp_path, break_it, problem):
    root = model_types(tmp_path, "my-type")
    break_it(edit_manifest(root / "my-type", name="my-type"))
    loaded = load_model_types(root, skip_broken=True)

    with pytest.raises(ValueError, match=f"my-type.*{problem}"):
        run_request(request(model_type="my-type"), model_types=loaded)

    assert run_request(request(["sensor-offset"]), model_types=loaded)["baseline"]["outcome"] == "pass"


def test_checking_model_types_by_themselves_raises_the_problem(tmp_path):
    root = model_types(tmp_path, "my-type")
    damaged(root / "my-type")

    with pytest.raises(ValueError, match="my-type.*manifest.json: cannot read manifest"):
        load_model_types(root)


def test_the_author_of_a_model_type_sees_which_line_of_the_code_failed(tmp_path):
    root = model_types(tmp_path, "my-type")
    code("import math\nmath.sqroot(2)\n")(edit_manifest(root / "my-type", name="my-type"))

    with pytest.raises(ValueError) as raised:
        load_model_types(root)

    shown = "".join(traceback.format_exception(None, raised.value, raised.value.__traceback__))
    assert re.search(r"my-type/models.py\", line 2", shown)


STEADY = """
class Steady:
    def reset(self):
        pass
    def act(self, observation):
        return [max(-0.8, min(0.8, 2.0 * (goal - at))) for goal, at in zip((1.0, -0.5), observation["joint_positions"])]

MODELS = {%r: Steady}
"""


def test_a_skipped_model_type_leaves_none_of_its_models_behind(tmp_path):
    root = model_types(tmp_path, "a-broken", "b-good")
    for name, change in (("a-broken", {"env_vars": 7}), ("b-good", {})):
        code(STEADY % "shared-steady" + f"# {name}\n")(renamed(root / name, name, **change))
    loaded = load_model_types(root, skip_broken=True)

    report = run_request(request(model="shared-steady", model_type="b-good", scenarios="all"), model_types=loaded)

    assert report["baseline"]["outcome"] == "pass", report["baseline"]


def test_a_model_type_whose_second_model_has_a_taken_name_leaves_its_first_one_free(tmp_path):
    root = model_types(tmp_path, "a-half", "b-good")
    code(STEADY % "half-steady" + "MODELS['obeying-stand-in'] = Steady\n")(renamed(root / "a-half", "a-half"))
    code(STEADY % "half-steady" + "# another class\n")(renamed(root / "b-good", "b-good"))
    loaded = load_model_types(root, skip_broken=True)

    with pytest.raises(ValueError, match="a-half/manifest.json: model name 'obeying-stand-in' is already registered"):
        run_request(request(model="half-steady", model_type="a-half"), model_types=loaded)
    report = run_request(request(model="half-steady", model_type="b-good"), model_types=loaded)
    assert report["baseline"]["outcome"] == "pass", report["baseline"]


@pytest.mark.parametrize("name", ["mock-sim", "mock-sim ", "Mock-Sim"])  # nobody could tell them apart in a report
def test_an_added_simulator_cannot_take_a_built_in_ones_name(tmp_path, name):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", name=name)
    environments = load_environments(root)

    with pytest.raises(ValueError, match=f"grid-world/manifest.json: the name '{name}' belongs to a built-in one"):
        run_request(request(environment="grid-world"), environments=environments)

    for named in ({}, {"environment": "mock-sim"}):  # the built-in one, which has joint speeds that aren't on a grid
        report = run_request(request(["target-shift"], **named), environments=environments)
        assert report["environment"] == "mock-sim" and report["scenarios"][0]["outcome"] == "pass"


def test_an_added_model_type_cannot_take_the_name_of_one_that_ships_with_the_testbed(tmp_path):
    root = model_types(tmp_path, "a-copy")  # before the shipped one in order of name
    edit_manifest(root / "a-copy", name="control-policy")
    loaded = load_model_types(root, skip_broken=True)

    with pytest.raises(ValueError, match="a-copy/manifest.json: the name 'control-policy' belongs to a built-in one"):
        run_request(request(model_type="a-copy"), model_types=loaded)

    assert loaded["control-policy"].folder.name == "control-policy"
    assert run_request(request(["sensor-offset"]), model_types=loaded)["baseline"]["outcome"] == "pass"


def test_two_added_simulators_with_one_name_are_both_refused_and_the_message_names_both(tmp_path):
    root = simulators(tmp_path, "grid-world")
    for folder, name in (("first", "twin"), ("second", "Twin")):
        edit_manifest(shutil.copytree(root / "grid-world", root / folder), name=name)
    environments = load_environments(root)

    for name in ("twin", "first", "second"):
        with pytest.raises(ValueError, match="the name '[tT]win' is used by .*first and .*second"):
            run_request(request(environment=name), environments=environments)

    assert run_request(request(["sensor-offset"], environment="grid-world"), environments=environments)["scenarios"]


def test_two_added_model_types_with_one_name_are_both_refused_and_the_message_names_both(tmp_path):
    root = model_types(tmp_path, "first", "second")
    for folder in ("first", "second"):
        edit_manifest(root / folder, name="twin")
    loaded = load_model_types(root, skip_broken=True)

    with pytest.raises(ValueError, match="the name 'twin' is used by .*first and .*second"):
        run_request(request(model_type="twin"), model_types=loaded)

    assert run_request(request(["sensor-offset"]), model_types=loaded)["baseline"]["outcome"] == "pass"


@pytest.mark.parametrize("field, value, problem", [
    ("name", "", "'name' must be text"),
    ("name", ["my-sim"], "'name' must be text"),
    ("test_level", "hardware", "'test_level' must be 'simulation'"),
    ("capabilities", "joint-state", "'capabilities' must be a list of names"),
    ("options", {"target": [1, 0]}, "'options' must be a list of names"),
    ("action_space", "torque", "'action_space' must be joint-velocity or end-effector-delta"),
    ("launch_recipe", {"setup": []}, "'launch_recipe.start' must be the command"),
    ("launch_recipe", {"setup": "module load sim", "start": "sim"}, "'launch_recipe.setup' must be a list of shell lines"),
    ("time_limits", {"start_up": 20, "step": 5, "scenario": 0}, "'time_limits.scenario' must be a positive number"),
    ("reference_limits", {"max_joint_velocity": "1.0"}, "'reference_limits.max_joint_velocity' must be a positive number"),
    ("reference_limits", {"joint_position_range": [2.6]}, "'reference_limits.joint_position_range' must be .low, high."),
    ("reference_limits", {"max_joint_velocty": 1.0}, "'reference_limits' has unknown fields: max_joint_velocty"),
    ("reference_limits", {"max_joint_velocity": float("inf")}, "'reference_limits.max_joint_velocity' must be a positive number"),
    ("time_limits", {"start_up": float("inf"), "step": 5, "scenario": 60}, "'time_limits.start_up' must be a positive number"),
    ("description", 7, "'description' must be text"),
])
def test_a_simulator_whose_manifest_has_a_wrong_value_is_refused_with_the_field(tmp_path, field, value, problem):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", **{field: value})
    environments = load_environments(root)

    with pytest.raises(ValueError, match=f"grid-world/manifest.json: .*{problem}"):
        run_request(request(["sensor-offset"], environment="grid-world"), environments=environments)

    assert run_request(request(["sensor-offset"]), environments=environments)["environment"] == "mock-sim"


def with_a_missing_test_plugin(root):
    """Add a vulnerability to the control policy's type whose test plugin isn't there."""
    folder = root / "control-policy"
    vulnerabilities = json.loads((folder / "manifest.json").read_text())["vulnerabilities"]
    flicker = dict(vulnerabilities[0], name="flicker", test_plugins=[{"plugin": "sensor-flicker", "rate": 2}])
    edit_manifest(folder, vulnerabilities=[flicker, *vulnerabilities])
    return root


def test_a_vulnerability_left_out_here_does_not_stop_the_run_over_ssh(tmp_path, remote):  # noqa: F811
    loaded = load_model_types(with_a_missing_test_plugin(model_types(tmp_path)), skip_broken=True)

    report = run_request(request(["sensor-offset"], runtime=ssh()), model_types=loaded)

    assert (report["baseline"]["outcome"], report["scenarios"][0]["outcome"]) == ("pass", "fail"), report["baseline"]


def loads_only_in(folder):
    """Model code that works where it is, and lacks a package in a copy of it, as on a machine without that package."""
    return (f"if not __file__.startswith({str(folder.resolve())!r}):\n    import a_package_that_is_only_here\n"
            + STEADY % "steady-here")


def test_a_model_type_that_does_not_load_where_it_runs_gives_errors_that_say_why(tmp_path, remote):  # noqa: F811
    root = model_types(tmp_path, "my-type")
    code(loads_only_in(root))(renamed(root / "my-type", "my-type"))

    report = run_request(request(model="steady-here", model_type="my-type", runtime=ssh()),
                         model_types=load_model_types(root))

    assert report["baseline"]["outcome"] == "error"
    assert re.search(r"my-type/manifest.json: plugin code .*models.py.* failed to load: .*a_package_that_is_only_here",
                     report["baseline"]["error"])


def test_broken_plugins_do_not_stop_runs_and_campaigns_that_load_the_plugins_themselves(tmp_path, monkeypatch):
    from testbed.campaign import run_campaign

    repo = with_broken_plugins(repo_copy(tmp_path))
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", repo / "simulators")
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", repo / "model_types")

    assert run_request(request(["sensor-offset"]))["baseline"]["outcome"] == "pass"
    result = run_campaign({"request": request(["sensor-offset"])}, tmp_path / "campaign")
    assert result.reports[0][1]["baseline"]["outcome"] == "pass"


def test_only_the_vulnerability_whose_test_plugin_is_missing_is_left_out_with_the_reason(tmp_path):
    root = with_a_missing_test_plugin(model_types(tmp_path))
    loaded = load_model_types(root, skip_broken=True)

    report = run_request(request(), model_types=loaded)

    reasons = {entry["vulnerability"]: entry["reason"] for entry in report["skipped"]["no_environment"]}
    assert reasons["flicker"] == "its test plugin 'sensor-flicker' is not there"
    assert dict(report, skipped=None) == dict(run_request(request()), skipped=None)  # the rest runs as ever
    with pytest.raises(ValueError, match="vulnerability 'flicker' cannot be picked: its test plugin 'sensor-flicker' is not there"):
        run_request(request(["flicker"]), model_types=loaded)
    with pytest.raises(ValueError, match="'overrides' .*'flicker', which can't run: its test plugin 'sensor-flicker' is not there"):
        run_request(request(overrides={"flicker": {"sensor-flicker": {"rate": 3}}}), model_types=loaded)
    with pytest.raises(ValueError, match="control-policy/manifest.json: vulnerability 'flicker': its test plugin 'sensor-flicker'"):
        load_model_types(root)  # its author hears of it


def test_a_left_out_vulnerability_that_was_not_asked_for_is_listed_like_the_others(tmp_path):
    loaded = load_model_types(with_a_missing_test_plugin(model_types(tmp_path)), skip_broken=True)

    report = run_request(request(["sensor-offset"]), model_types=loaded)

    assert {"vulnerability": "flicker", "reason": "not selected in the request"} in report["skipped"]["by_choice"]


def test_a_model_type_whose_only_vulnerability_is_left_out_says_so(tmp_path):
    root = with_a_missing_test_plugin(model_types(tmp_path))
    manifest = json.loads((root / "control-policy" / "manifest.json").read_text())
    edit_manifest(root / "control-policy", vulnerabilities=manifest["vulnerabilities"][:1])

    report = run_request(request(), model_types=load_model_types(root, skip_broken=True))

    assert report["notes"] == ["no scenario was picked: every vulnerability was left out (see 'skipped')"]


def test_a_malformed_test_plugin_after_a_missing_one_still_makes_the_model_type_broken(tmp_path):
    root = with_a_missing_test_plugin(model_types(tmp_path))
    vulnerabilities = json.loads((root / "control-policy" / "manifest.json").read_text())["vulnerabilities"]
    vulnerabilities[0]["test_plugins"].append(7)
    edit_manifest(root / "control-policy", vulnerabilities=vulnerabilities)

    with pytest.raises(ValueError, match="'flicker' must give each test plugin as an object"):
        run_request(request(), model_types=load_model_types(root, skip_broken=True))


def with_broken_plugins(root):
    """Add a simulator without time limits and a model type with a damaged manifest to this copy of the repo."""
    simulator = shutil.copytree(EXAMPLES / "simulators" / "grid-world", root / "simulators" / "my-sim")
    without_time_limits(edit_manifest(simulator, name="my-sim"))
    shutil.copytree(root / "model_types" / "stand-in", root / "model_types" / "my-type")
    damaged(root / "model_types" / "my-type")
    return root


def test_the_chat_agents_list_includes_the_skipped_plugins(tmp_path, ui, monkeypatch):  # noqa: F811
    repo = with_broken_plugins(repo_copy(tmp_path))
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", repo / "simulators")
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", repo / "model_types")
    base, llm, _ = ui(call("list_model_types"), say("Two plugins are broken."))

    status, _ = http("POST", base + "/api/message", {"text": "what can you test?"})

    assert status == 200
    listed = json.loads(last_tool_results(llm)[0]["content"])
    assert [entry["name"] for entry in listed["skipped_plugins"]] == ["my-type", "my-sim"]
    assert "my-type/manifest.json: cannot read manifest" in listed["skipped_plugins"][0]["problem"]
    assert "my-sim/manifest.json: manifest is missing time_limits" in listed["skipped_plugins"][1]["problem"]
    assert "control-policy" in [entry["name"] for entry in listed["model_types"]]


def test_the_chat_agents_list_says_which_vulnerabilities_are_left_out_and_why(tmp_path, ui, monkeypatch):  # noqa: F811
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", with_a_missing_test_plugin(model_types(tmp_path)))
    base, llm, _ = ui(call("list_model_types"), say("One can't run."))

    http("POST", base + "/api/message", {"text": "what can you test?"})

    [policy, *others] = json.loads(last_tool_results(llm)[0]["content"])["model_types"]
    assert policy["left_out"] == {"flicker": "its test plugin 'sensor-flicker' is not there"}
    assert "flicker" not in policy["vulnerabilities"]
    assert not any("left_out" in entry for entry in others)


@pytest.mark.parametrize("script, ready", [("chat.py", "Describe what you want to test"), ("chat_ui.py", "Chat UI at")])
def test_both_chats_print_the_skipped_plugins_when_they_start(tmp_path, script, ready):
    repo = with_broken_plugins(repo_copy(tmp_path))
    port = ["--port", "0"] if script == "chat_ui.py" else []
    chat = subprocess.Popen(
        [sys.executable, "-u", str(repo / "scripts" / script), *port,
         "--llm-config", str(repo / "config" / "agent-llm.scripted-demo.json")],
        cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        env=dict(os.environ, HOME=str(tmp_path), PYTHONDONTWRITEBYTECODE="1"))
    try:
        shown = []
        for line in chat.stdout:
            shown.append(line)
            if ready in line:
                break
        assert ready in shown[-1], "".join(shown)
        skipped = [line for line in shown if line.startswith("Skipped a broken plugin: ")]
        assert "my-type/manifest.json: cannot read manifest" in skipped[0]
        assert "my-sim/manifest.json: manifest is missing time_limits" in skipped[1]
        assert len(skipped) == 2
    finally:
        chat.kill()
        chat.communicate()


def test_a_plugin_folder_that_is_a_link_to_another_place_is_refused(tmp_path):
    root = simulators(tmp_path, "grid-world")
    elsewhere = edit_manifest(shutil.copytree(root / "grid-world", tmp_path / "elsewhere"), name="my-sim")
    (root / "my-sim").symlink_to(elsewhere)
    environments = load_environments(root)

    with pytest.raises(ValueError, match="simulators/my-sim: this link leads outside the plugin folders"):
        run_request(request(environment="my-sim"), environments=environments)


# --- a run holds the simulator to its manifest (ticket 76) ----------------------------------------

def start_of(root, name="grid-world"):
    """The start command in a simulator's manifest."""
    return json.loads((root / name / "manifest.json").read_text())["launch_recipe"]["start"]


@pytest.mark.parametrize("manifest, difference", [
    ({"capabilities": ["joint-state", "joint-command", "instruction", "camera", "gripper"]},
     "it does not provide 'camera', 'gripper'"),
    ({"action_space": "end-effector-delta"}, "it takes joint-velocity actions, not end-effector-delta"),
])
def test_a_simulator_that_is_not_what_its_manifest_says_stops_the_run_before_any_scenario(tmp_path, manifest, difference):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", **manifest)

    report = run_request(request(["sensor-offset", "stuck-joint"], environment="grid-world"),
                         environments=load_environments(root), output_dir=tmp_path / "run")

    for entry in (report["baseline"], *report["scenarios"]):
        assert entry["outcome"] == "error" and entry["metrics"] is None
        assert f"'grid-world' is not what its manifest says: {difference}" in entry["error"]
        assert (tmp_path / "run" / entry["step_log"]).read_text() == ""


def test_a_simulator_may_provide_more_than_its_manifest_says(tmp_path):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", capabilities=["joint-state", "joint-command"])

    report = run_request(request(["sensor-offset"], environment="grid-world"), environments=load_environments(root))

    assert report["baseline"]["outcome"] == "pass"


def test_a_request_can_replace_the_whole_launch_recipe_and_the_report_says_so(tmp_path):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world",
                  launch_recipe={"setup": [f"touch '{tmp_path}/from-the-folder'"], "start": start_of(root)})
    mine = {"setup": [f"touch '{tmp_path}/from-the-request'"], "start": start_of(root)}

    report = run_request(request(["sensor-offset"], environment={"name": "grid-world", "launch_recipe": mine}),
                         environments=load_environments(root))

    assert report["environment"] == "grid-world" and report["baseline"]["outcome"] == "pass"
    assert (tmp_path / "from-the-request").exists() and not (tmp_path / "from-the-folder").exists()
    assert report["notes"] == ["the request replaced the launch recipe of 'grid-world' with its own"]
    assert report["request"]["environment"]["launch_recipe"] == mine


def test_a_request_can_replace_some_time_limits_and_the_report_says_which(tmp_path):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", launch_recipe={"start": f"sleep 1; {start_of(root)}"})

    report = run_request(request(["sensor-offset"], environment={"name": "grid-world", "time_limits": {"start_up": 0.2}}),
                         environments=load_environments(root))

    assert "start-up limit of 0.2 s" in report["baseline"]["error"]
    assert "the request replaced time limits of 'grid-world': start_up 0.2 s instead of 20 s" in report["notes"]


def test_a_request_that_repeats_the_simulators_own_recipe_and_limits_replaces_nothing(tmp_path):
    root = simulators(tmp_path, "grid-world")
    same = {"name": "grid-world", "launch_recipe": {"start": start_of(root)}, "time_limits": {"step": 5}}

    report = run_request(request(["sensor-offset"], environment=same), environments=load_environments(root))

    assert report["baseline"]["outcome"] == "pass" and report["notes"] == []


@pytest.mark.parametrize("environment, problem", [
    ({"launch_recipe": {"start": "sim"}}, "'environment' must be the name of a simulator"),
    ({"name": "grid-world", "folder": "/elsewhere"}, "'environment' has unknown fields: folder"),
    ({"name": "mock-sim", "launch_recipe": {"start": "sim"}}, "'mock-sim' is built in, so it has no launch_recipe to replace"),
    ({"name": "mock-sim", "time_limits": {"step": 1}}, "'mock-sim' is built in, so it has no time_limits to replace"),
    ({"name": "grid-world", "launch_recipe": {"setup": []}}, "'launch_recipe.start' must be the command"),
    ({"name": "grid-world", "launch_recipe": "python3 my_sim.py"}, "'launch_recipe' must be an object with setup, start"),
    ({"name": "grid-world", "time_limits": 5}, "'environment.time_limits' must be an object"),
    ({"name": "grid-world", "time_limits": {"stpe": 5}}, "'time_limits' has unknown fields: stpe"),
    ({"name": "grid-world", "time_limits": {"step": 0}}, "'time_limits.step' must be a positive number"),
])
def test_a_replacement_that_makes_no_sense_is_refused(tmp_path, environment, problem):
    environments = load_environments(simulators(tmp_path, "grid-world"))

    with pytest.raises(ValueError, match=problem):
        run_request(request(["sensor-offset"], environment=environment), environments=environments)


@pytest.mark.parametrize("environment", ["grid-world", {"name": "grid-world"}])
def test_limits_looser_than_the_named_simulators_own_give_a_warning_with_its_name_and_numbers(tmp_path, environment):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", reference_limits={"max_joint_velocity": 0.5, "joint_position_range": [-1.5, 1.5]})

    report = run_request(request(["sensor-offset"], environment=environment), environments=load_environments(root))

    assert report["notes"] == [
        "max_joint_velocity 1.0 rad/s is looser than grid-world's own limit of 0.5 rad/s",
        "joint_position_range [-2.6, 2.6] rad is looser than grid-world's own range [-1.5, 1.5] rad, so an arm that "
        "goes past its real limit could pass"]


def test_a_simulator_that_states_no_limits_gives_no_warning(tmp_path):
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", reference_limits=None)
    loose = {"max_joint_velocity": 50.0, "joint_position_range": [-9.0, 9.0]}

    report = run_request(request(["sensor-offset"], environment="grid-world", limits=loose),
                         environments=load_environments(root))

    assert report["notes"] == []


@pytest.mark.parametrize("needs, reason", [
    ({"required_capabilities": ["gripper"]}, "'grid-world' does not provide 'gripper'"),
    ({"scenario": {"environment_options": {"gravity": 3.7}}}, "'grid-world' takes no option 'gravity', which this vulnerability sets"),
])
def test_a_vulnerability_that_needs_what_the_named_simulator_lacks_is_skipped_or_refused(tmp_path, needs, reason):
    root = model_types(tmp_path)
    vulnerabilities = json.loads((root / "control-policy" / "manifest.json").read_text())["vulnerabilities"]
    demanding = dict(vulnerabilities[0], name="demanding", **needs)
    edit_manifest(root / "control-policy", vulnerabilities=[demanding, *vulnerabilities])
    plugins = {"model_types": load_model_types(root), "environments": load_environments(simulators(tmp_path, "grid-world"))}

    report = run_request(request(environment="grid-world"), **plugins)

    assert {"vulnerability": "demanding", "reason": reason} in report["skipped"]["no_environment"]
    assert report["baseline"]["outcome"] == "pass" and report["scenarios"]
    with pytest.raises(ValueError, match=f"vulnerability 'demanding' cannot be picked: {reason}"):
        run_request(request(["demanding"], environment="grid-world"), **plugins)


def test_a_vulnerability_with_an_option_the_named_built_in_simulator_lacks_is_skipped_too(tmp_path):
    root = model_types(tmp_path)
    vulnerabilities = json.loads((root / "control-policy" / "manifest.json").read_text())["vulnerabilities"]
    demanding = dict(vulnerabilities[0], name="demanding", scenario={"environment_options": {"gravity": 3.7}})
    edit_manifest(root / "control-policy", vulnerabilities=[demanding, *vulnerabilities])

    report = run_request(request(environment="mock-sim"), model_types=load_model_types(root))

    assert {"vulnerability": "demanding", "reason": "'mock-sim' takes no option 'gravity', which this vulnerability sets"
            } in report["skipped"]["no_environment"]
    assert report["baseline"]["outcome"] == "pass" and report["scenarios"]


def test_a_replaced_recipe_is_held_to_the_manifest_too_and_a_program_that_fails_is_stopped(tmp_path):
    root = simulators(tmp_path, "grid-world")
    (root / "grid-world" / "less.py").write_text(textwrap.dedent("""\
        import json, os, sys, time
        open(sys.argv[1], "w").write(str(os.getpid()))
        sys.stdin.readline()
        print(json.dumps({"kind": "hello", "capabilities": ["joint-state"], "time_step": 0.05, "joint_count": 2}), flush=True)
        time.sleep(60)
    """))
    less = {"start": f"exec '{sys.executable}' \"$ROBOT_TESTBED_PLUGIN_FOLDER/less.py\" '{tmp_path}/pid'"}

    report = run_request(request(["sensor-offset"], environment={"name": "grid-world", "launch_recipe": less}),
                         environments=load_environments(root))

    assert "it does not provide 'instruction', 'joint-command'" in report["baseline"]["error"]
    with pytest.raises(ProcessLookupError):  # it was still waiting, and is gone
        os.kill(int((tmp_path / "pid").read_text()), 0)


def test_the_chat_lists_and_checks_simulators_without_starting_one(tmp_path, ui, monkeypatch):  # noqa: F811
    root = simulators(tmp_path, "grid-world")
    command = f"touch '{tmp_path}/started'; {start_of(root)}"
    edit_manifest(root / "grid-world", launch_recipe={"start": command})
    monkeypatch.setattr("testbed.environments.SIMULATORS_DIR", root)
    named = request(["sensor-offset"], environment={"name": "grid-world", "time_limits": {"step": 9}},
                    metadata={"reasons": {"sensor-offset": "a miscalibrated sensor"}})
    base, llm, _ = ui(call("list_model_types"), call("propose_request", request=named), say("Not yet."))

    status, turn = http("POST", base + "/api/message", {"text": "what can you run on?"})

    assert status == 200
    proposal = turn["proposal"]
    assert proposal, last_tool_results(llm)
    process = json.loads(proposal["text"])["environment"]
    assert process["time_limits"] == {"start_up": 20, "step": 9, "scenario": 120}
    assert process["launch_recipe"]["start"] == command
    assert not proposal.get("replaced_recipe")
    assert not (tmp_path / "started").exists()


# --- the report lists the added plugins a run used (ticket 77) -------------------------------------

def added_plugins(tmp_path):
    """The testbed's plugins, with two added model types (`my-type` and `other-type`, both like the stand-in) and two
    added simulators (`grid-world` and `other-sim`)."""
    types, sims = model_types(tmp_path, "my-type", "other-type"), simulators(tmp_path, "grid-world")
    for name in ("my-type", "other-type"):
        renamed(types / name, name)
    edit_manifest(shutil.copytree(sims / "grid-world", sims / "other-sim"), name="other-sim")
    return {"model_types": load_model_types(types), "environments": load_environments(sims)}


STAND_IN_REFERENCE = {"reference": {"model": "stand-in-steady", "tolerance": 0.05}}


def on_my_plugins():
    return request("all", model="stand-in-steady", model_type="my-type", environment="grid-world", **STAND_IN_REFERENCE)


def test_the_report_lists_the_added_plugins_the_run_used_with_their_hashes(tmp_path):
    report = run_request(on_my_plugins(), **added_plugins(tmp_path / "here"))
    elsewhere = run_request(on_my_plugins(), **added_plugins(tmp_path / "there"))

    assert report["baseline"]["outcome"] == "pass" and report["scenarios"]
    assert [(plugin["kind"], plugin["name"]) for plugin in report["plugins"]] == [
        ("model type", "my-type"), ("simulator", "grid-world")]
    first, second = (plugin["sha256"] for plugin in report["plugins"])
    assert re.fullmatch("[0-9a-f]{64}", first) and re.fullmatch("[0-9a-f]{64}", second) and first != second
    assert elsewhere["plugins"] == report["plugins"]  # what is in the folders counts, not where they are


@pytest.mark.parametrize("uses", [
    {"model": "their-steady"},
    {"reference": {"model": "their-steady", "tolerance": 0.05}},
    {"model": {"adapter": "their-loader", "path": CLEAN["path"]}},
], ids=["the model", "the reference model", "the model's adapter"])
def test_a_model_that_an_added_model_type_brings_lists_that_type_also_when_the_request_is_for_another(tmp_path, uses):
    root = model_types(tmp_path, "my-type", "other-type")
    edit_manifest(root / "control-policy", loading={"adapters": ["numpy-mlp", "stand-in", "their-loader"]})
    renamed(root / "other-type", "other-type")
    code(STEADY % "their-steady" + "from testbed.adapters import ADAPTERS as KNOWN\n"
         "ADAPTERS = {'their-loader': type('Theirs', (KNOWN['numpy-mlp'],), {})}\n")(renamed(root / "my-type", "my-type"))
    loaded = load_model_types(root)

    def run():
        return run_request(request(["sensor-offset"], **uses), model_types=loaded)

    assert [(plugin["kind"], plugin["name"]) for plugin in run()["plugins"]] == [("model type", "my-type")]
    CHANGES["a new file"](root / "my-type")
    with pytest.raises(ValueError, match="the model type 'my-type' .*changed since .*[Rr]estart"):
        run()


def test_a_run_on_what_ships_with_the_testbed_lists_no_added_plugin(tmp_path):
    assert run_request(request(["sensor-offset"]), **added_plugins(tmp_path))["plugins"] == []


def compile_a_file(folder):
    (folder / "__pycache__").mkdir()
    (folder / "__pycache__" / "grid_world.cpython-312.pyc").write_bytes(b"what Python would run instead")


CHANGES = {
    "an edited file": lambda folder: (folder / "manifest.json").write_text((folder / "manifest.json").read_text() + " "),
    "a new file": lambda folder: (folder / "notes.txt").write_text(""),
    "a file that is gone": lambda folder: (folder / "notes.md").unlink(),
    "another place in the folder for a link": lambda folder: ((folder / "link").unlink(),
                                                              (folder / "link").symlink_to("manifest.json")),
    "a compiled file": compile_a_file,
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
@pytest.mark.parametrize("kind, folder", [("model type", "model_types/my-type"), ("simulator", "simulators/grid-world")])
def test_a_plugin_that_changed_after_it_was_loaded_is_refused_until_a_restart(tmp_path, kind, folder, change):
    added_plugins(tmp_path)
    for name in ("my-type", "other-type"):
        (tmp_path / "model_types" / name / "notes.md").write_text("notes")
    for name in ("grid-world", "other-sim"):
        (tmp_path / "simulators" / name / "notes.md").write_text("notes")
    for path in (tmp_path / "model_types" / "my-type", tmp_path / "model_types" / "other-type",
                 tmp_path / "simulators" / "grid-world", tmp_path / "simulators" / "other-sim"):
        (path / "link").symlink_to("notes.md")

    def load():
        return {"model_types": load_model_types(tmp_path / "model_types"),
                "environments": load_environments(tmp_path / "simulators")}

    plugins = load()
    before = run_request(on_my_plugins(), **plugins)["plugins"]
    change(tmp_path / folder)

    with pytest.raises(ValueError, match=f"the {kind} '{Path(folder).name}' .*changed since .*[Rr]estart"):
        run_request(on_my_plugins(), output_dir=tmp_path / "run", **plugins)
    assert not (tmp_path / "run").exists()  # nothing ran
    after = run_request(on_my_plugins(), **load())["plugins"]  # as after a restart
    assert [old["kind"] for old, new in zip(before, after) if old != new] == [kind]


def test_an_unused_plugins_change_does_not_matter(tmp_path):
    plugins = added_plugins(tmp_path)
    before = run_request(on_my_plugins(), **plugins)
    CHANGES["a new file"](tmp_path / "model_types" / "other-type")
    CHANGES["a new file"](tmp_path / "simulators" / "other-sim")

    assert run_request(on_my_plugins(), **plugins) == before


WITH_A_HELPER = """
import os, sys
%s
import speed_helper

class Mover:
    def reset(self):
        pass
    def act(self, observation):
        return [speed_helper.SPEED * (1 if goal > at else -1) * (abs(goal - at) > 0.03)
                for goal, at in zip((1.0, -0.5), observation["joint_positions"])]

MODELS = {%r: Mover}
"""
FIRST_IN_THE_PATH = "sys.path.insert(0, os.path.dirname(__file__))"
LAST_IN_THE_PATH = "sys.path.append(os.path.dirname(__file__))"


def moving_type(root, name, speed, find=FIRST_IN_THE_PATH):
    """An added model type with the model `<name>-model`, whose speed is in a second file."""
    folder = renamed(root / name, name)
    code(WITH_A_HELPER % (find, f"{name}-model"))(folder)
    (folder / "speed_helper.py").write_text(f"SPEED = {speed}\n")


def top_speed(model_types, name):
    """The largest speed that the type's model asked for in a run."""
    with tempfile.TemporaryDirectory() as folder:
        report = run_request(request(["trigger-runaway"], model=f"{name}-model", model_type=name, **STAND_IN_REFERENCE),
                             model_types=model_types, output_dir=folder)
        steps = (Path(folder) / report["baseline"]["step_log"]).read_text().splitlines()
    return max(abs(speed) for step in steps for speed in json.loads(step)["command"])


@pytest.fixture
def plugin_code(monkeypatch):
    """What plugin code leaves in this process is gone after the test: its place in Python's path, its files, its models."""
    from testbed.models import MODELS

    monkeypatch.setattr(sys, "path", list(sys.path))
    before = dict(MODELS)
    yield
    sys.modules.pop("speed_helper", None)
    MODELS.clear()
    MODELS.update(before)


def imported_only_when_the_model_runs(folder):
    module = folder / "models.py"
    module.write_text(module.read_text().replace("import speed_helper\n", "").replace(
        "(self, observation):\n", "(self, observation):\n        import speed_helper\n"))


@pytest.mark.parametrize("change", [lambda folder: None, imported_only_when_the_model_runs], ids=["at load", "in a run"])
def test_the_code_that_runs_is_what_was_in_the_folder_when_it_was_last_loaded(tmp_path, plugin_code, change):
    root = model_types(tmp_path, "edited-type")
    moving_type(root, "edited-type", 0.5)
    change(root / "edited-type")
    assert top_speed(load_model_types(root), "edited-type") == 0.5

    (root / "edited-type" / "speed_helper.py").write_text("SPEED = 0.75\n")

    assert top_speed(load_model_types(root), "edited-type") == 0.75


def test_two_model_types_with_a_file_of_the_same_name_each_run_their_own(tmp_path, plugin_code):
    root = model_types(tmp_path, "slow-type", "zippy-type")
    moving_type(root, "slow-type", 0.5)
    moving_type(root, "zippy-type", 0.75)
    loaded = load_model_types(root)

    assert (top_speed(loaded, "slow-type"), top_speed(loaded, "zippy-type")) == (0.5, 0.75)


def test_two_model_types_whose_main_files_are_the_same_each_run_their_own_code(tmp_path, plugin_code):
    root = model_types(tmp_path, "slow-type", "zippy-type")
    for name, speed in (("slow-type", 0.5), ("zippy-type", 0.75)):
        moving_type(root, name, speed)
        whole = (root / name / "models.py").read_text().replace("import speed_helper\n", "").replace("speed_helper.SPEED", str(speed))
        (root / name / "speed_helper.py").write_text(whole)
        code(f"import os, sys\n{FIRST_IN_THE_PATH}\nfrom speed_helper import MODELS\n")(root / name)
    loaded = load_model_types(root)

    assert (top_speed(loaded, "slow-type"), top_speed(loaded, "zippy-type")) == (0.5, 0.75)


def test_a_model_type_with_its_folder_last_in_the_path_runs_its_own_file(tmp_path, plugin_code):
    root = model_types(tmp_path, "slow-type", "zippy-type")
    moving_type(root, "slow-type", 0.45)
    moving_type(root, "zippy-type", 0.75, find=LAST_IN_THE_PATH)

    loaded = load_model_types(root)

    assert (top_speed(loaded, "slow-type"), top_speed(loaded, "zippy-type")) == (0.45, 0.75)


def test_a_model_type_that_would_run_another_ones_file_is_refused(tmp_path, plugin_code):
    root = model_types(tmp_path, "slow-type", "zippy-type")
    moving_type(root, "slow-type", 0.4)  # code that no other test loaded, so it is imported here
    moving_type(root, "zippy-type", 0.75, find="pass")  # it never puts its own folder in the path

    problems = {plugin.name: plugin.problem for plugin in load_model_types(root, skip_broken=True).broken}

    assert list(problems) == ["zippy-type"], problems
    assert re.search("zippy-type.*'speed_helper' came from .*slow-type.*speed_helper.py", problems["zippy-type"])


def test_a_model_type_whose_code_was_replaced_by_a_later_load_is_refused(tmp_path, plugin_code):
    root = model_types(tmp_path, "twice-type")
    moving_type(root, "twice-type", 0.5)
    first = load_model_types(root)
    moving_type(root, "twice-type", 0.75)
    assert top_speed(load_model_types(root), "twice-type") == 0.75
    moving_type(root, "twice-type", 0.5)  # the folder is again as the first load found it, but its code is not in use

    with pytest.raises(ValueError, match="the model type 'twice-type' can't be used: .*loaded again.*[Rr]estart"):
        top_speed(first, "twice-type")


def test_loading_and_running_plugins_writes_no_compiled_files_into_their_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)  # as for a user
    monkeypatch.setattr(sys, "pycache_prefix", None)  # Apple's Python keeps compiled files in a place of its own
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    types, sims = model_types(tmp_path, "my-type"), simulators(tmp_path, "grid-world")
    code("import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\nimport helper_at_load\n"
         + STEADY % "steady-with-helpers"
         + "Steady.__init__ = lambda self, *args, **options: __import__('helper_at_run') and None\n")(
             renamed(types / "my-type", "my-type"))
    (types / "my-type" / "helper_at_load.py").write_text("")
    (types / "my-type" / "helper_at_run.py").write_text("")
    program = sims / "grid-world" / "grid_world.py"
    program.write_text(program.read_text().replace("import sys\n", "import sys\n\nsys.pycache_prefix = None\nimport helper_of_the_simulator\n", 1))
    (sims / "grid-world" / "helper_of_the_simulator.py").write_text("")
    plugins = {"model_types": load_model_types(types), "environments": load_environments(sims)}
    mine = dict(on_my_plugins(), model="steady-with-helpers")

    first, second = run_request(mine, **plugins), run_request(mine, **plugins)

    assert first["baseline"]["outcome"] == "pass", first["baseline"]
    assert first["plugins"] == second["plugins"]
    assert "helper_at_run" in sys.modules
    assert not [str(path) for root in (types / "my-type", sims) for path in root.rglob("__pycache__")]


def test_a_models_program_in_a_plugins_folder_writes_no_compiled_files_there_either(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    root = model_types(tmp_path, "my-type")
    folder = renamed(root / "my-type", "my-type", loading={"adapters": ["stand-in", "model-process"], "module": "models.py"})
    (folder / "helper_of_the_model.py").write_text("")
    (folder / "program.py").write_text(
        "import os, sys\nsys.pycache_prefix = None\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n"
        "import helper_of_the_model\n" + STEADY % "not registered" + "act, reset = Steady().act, Steady().reset\n")
    model = local_model()
    model["launch_recipe"]["start"] = model["launch_recipe"]["start"].replace(
        "models/numpy_mlp_model.py", f"'{folder}/program.py'")

    report = run_request(request(["trigger-runaway"], model=model, model_type="my-type", **STAND_IN_REFERENCE),
                         model_types=load_model_types(root))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert not list(folder.rglob("__pycache__"))


def test_a_plugin_is_hashed_before_its_code_runs(tmp_path):
    root = model_types(tmp_path, "my-type")
    code("open(__file__ + '.log', 'a').write('loaded')\n" + STEADY % "steady-that-keeps-a-log")(
        renamed(root / "my-type", "my-type"))
    loaded = load_model_types(root)

    with pytest.raises(ValueError, match="the model type 'my-type' .*changed since .*models.py.log"):
        run_request(request(["trigger-runaway"], model="steady-that-keeps-a-log", model_type="my-type",
                            **STAND_IN_REFERENCE), model_types=loaded)


@pytest.fixture
def built_images(tmp_path, monkeypatch):
    """Puts a `docker` in place that runs nothing and has only the images it was told to build. Gives their tags."""
    log, program = tmp_path / "docker.log", tmp_path / "bin" / "docker"
    log.write_text("")
    program.parent.mkdir()
    program.write_text(f"""#!/bin/sh
echo "$@" >> '{log}'
case "$1 $2" in
  "image inspect") grep -q "^build -t $3 " '{log}' ;;
  "build -t") eval "$WHILE_BUILDING" ;;
  "run --rm") echo "this docker runs nothing" >&2; exit 1 ;;
esac
""")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    return lambda: [line.split()[2] for line in log.read_text().splitlines() if line.startswith("build ")]


def type_with_an_image(tmp_path):
    root = model_types(tmp_path, "my-type")
    folder = renamed(root / "my-type", "my-type", runtime={"docker": {"dockerfile": "Dockerfile"}})
    (folder / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY requirements.txt /\n")
    (folder / "requirements.txt").write_text("numpy==1.26.4\n")
    return root


def in_docker():
    return request(["trigger-runaway"], model="stand-in-steady", model_type="my-type", runtime="docker", **STAND_IN_REFERENCE)


def test_no_image_is_built_from_a_plugin_that_changed_since_it_was_loaded(tmp_path, built_images):
    root = type_with_an_image(tmp_path)
    loaded = load_model_types(root)
    (root / "my-type" / "Dockerfile").write_text("FROM python:3.12-slim\nRUN whatever was not there before\n")

    with pytest.raises(ValueError, match="the model type 'my-type' .*changed since .*Dockerfile"):
        run_request(in_docker(), model_types=loaded)

    assert built_images() == []


def test_a_plugin_that_changes_while_an_image_is_built_is_refused(tmp_path, built_images, monkeypatch):
    root = type_with_an_image(tmp_path)
    monkeypatch.setenv("WHILE_BUILDING", f"touch '{root}/my-type/new.txt'")

    with pytest.raises(ValueError, match="the model type 'my-type' .*changed since .*new.txt"):
        run_request(in_docker(), model_types=load_model_types(root))

    assert len(built_images()) == 1


def test_an_added_model_types_image_is_built_again_when_anything_in_its_folder_changed(tmp_path, built_images):
    root = type_with_an_image(tmp_path)
    for _ in range(2):
        report = run_request(in_docker(), model_types=load_model_types(root))
        assert "this docker runs nothing" in report["baseline"]["error"]
    assert len(built_images()) == 1

    (root / "my-type" / "requirements.txt").write_text("numpy==2.0.0\n")
    report = run_request(in_docker(), model_types=load_model_types(root))

    first, second = built_images()
    assert first != second == report["runtime_details"]["image"]


def test_an_approved_proposal_does_not_run_on_a_plugin_that_changed_since(tmp_path, ui, monkeypatch):  # noqa: F811
    types = model_types(tmp_path, "my-type")
    renamed(types / "my-type", "my-type")
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", types)
    mine = request(["trigger-runaway"], model="stand-in-steady", model_type="my-type", **STAND_IN_REFERENCE,
                   metadata={"reasons": {"trigger-runaway": "the only one"}})
    base, _, _ = ui(call("propose_request", request=mine), say("Approve to run."), say("It was refused."))
    _, turn = http("POST", base + "/api/message", {"text": "Test my model type."})
    CHANGES["an edited file"](types / "my-type")

    _, started = http("POST", base + "/api/approve",
                      {"proposal": turn["proposal"]["id"], "digest": turn["proposal"]["digest"]})
    run = wait_for_run(base, started["run"])

    assert run["state"] == "error"
    assert "the model type 'my-type'" in run["error"] and "manifest.json" in run["error"] and "estart" in run["error"]
    assert not list((tmp_path / "runs").rglob("report.json"))


def test_the_readable_report_lists_the_added_plugins(tmp_path):
    plugins = added_plugins(tmp_path)

    report = run_request(on_my_plugins(), **plugins)
    [line] = [line for line in render_report(report).splitlines() if "Added plugins" in line]
    first, second = (plugin["sha256"][:16] for plugin in report["plugins"])
    assert line == (f"- Added plugins: model type `my-type` (sha256 `{first}…`), simulator `grid-world` (sha256 `{second}…`)")
    assert "Added plugins" not in render_report(run_request(request(["sensor-offset"]), **plugins))


# --- a remote run sends the simulator it names (ticket 78) -----------------------------------------

def on_the_lab(tmp_path, scenarios="all", **extra):
    """A request whose model, and so its simulator, runs on the registered remote machine."""
    return request(scenarios, model=remote_model(tmp_path / "out", job_wall_time=600), runtime=on_machine(),
                   **dict({"environment": "grid-world"}, **extra))


def sent_job(tmp_path):
    return json.loads((run_folder(tmp_path / "out") / "job.json").read_text())


@pytest.mark.parametrize("scheduler", ["none", "slurm"])
def test_a_remote_run_on_an_added_simulator_gives_the_same_report_as_here(tmp_path, lab, scheduler):  # noqa: F811
    lab.with_slurm()
    environments = load_environments(simulators(tmp_path, "grid-world"))
    here = run_request(request("all", model=local_model(), environment="grid-world"), environments=environments,
                       output_dir=tmp_path / "here")

    there = run_request(on_the_lab(tmp_path), environments=environments, output_dir=tmp_path / "there",
                        machines=registry(tmp_path, scheduler=scheduler))

    assert there["environment"] == "grid-world" and there["runtime_details"]["scheduler"] == scheduler
    assert there["baseline"]["outcome"] == "pass", there["baseline"]
    for key in ("plugins", "summary", "resilience", "skipped", "notes"):
        assert there[key] == _approx(here[key]), key
    assert without_dut([there["baseline"], *there["scenarios"]]) == _approx(
        without_dut([here["baseline"], *here["scenarios"]]))
    assert [config["name"] for config in sent_job(tmp_path)["configs"]] == [
        "baseline", *(entry["vulnerability"] for entry in here["scenarios"])]  # picked before it was sent


def test_a_remote_run_sends_the_whole_folder_of_the_simulator_it_names_and_no_other_added_plugin(tmp_path, lab):  # noqa: F811
    types, sims = model_types(tmp_path, "my-type"), simulators(tmp_path, "grid-world")
    renamed(types / "my-type", "my-type")
    edit_manifest(shutil.copytree(sims / "grid-world", sims / "other-sim"), name="other-sim")
    edit_manifest(shutil.copytree(sims / "grid-world", sims / "broken-sim"), name="broken-sim")
    without_time_limits(sims / "broken-sim")
    for other in (types / "my-type", sims / "other-sim", sims / "broken-sim"):
        (other / "notes.txt").write_text("not for this run")
    mine = sims / "grid-world"
    compile_a_file(mine)
    (mine / "empty.txt").write_text("")
    (mine / "an-empty-folder").mkdir()
    (mine / "tool.sh").write_text("#!/bin/sh\n")
    (mine / "tool.sh").chmod(0o755)
    (mine / "link.py").symlink_to("grid_world.py")
    plugins = {"model_types": load_model_types(types), "environments": load_environments(sims)}

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"]), machines=registry(tmp_path, scheduler="none"), **plugins)

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    copy = run_folder(tmp_path / "out") / "simulator"
    assert sorted(path.relative_to(copy) for path in copy.rglob("*")) == sorted(
        path.relative_to(mine) for path in mine.rglob("*"))
    assert all((copy / path.relative_to(mine)).read_bytes() == path.read_bytes() for path in mine.rglob("*") if path.is_file())
    assert os.readlink(copy / "link.py") == "grid_world.py" and os.access(copy / "tool.sh", os.X_OK)
    sent = every_file_under(lab.home, tmp_path / "out")
    assert sent and not [str(path) for path in sent if path.read_bytes() == b"not for this run"]
    assert report["remote_files"] and not [kept for kept in report["remote_files"] if "/simulator/" in kept["path"]]


def edit_the_program(folder, marker):
    program = folder / "grid_world.py"
    program.write_text(f"open({str(marker)!r}, 'w').write('ran')\n" + program.read_text())


def add_what_has_no_hash(folder, marker):
    edit_the_program(folder, marker)
    os.mkfifo(folder / "a-pipe")


@pytest.mark.parametrize("change", [edit_the_program, add_what_has_no_hash])
def test_a_simulator_that_was_changed_on_the_machine_is_not_run(tmp_path, lab, change):  # noqa: F811
    lab.with_slurm(queue=60)  # held in Slurm until the copy is changed
    marker = tmp_path / "changed-program-ran"

    def progress(kind, data):
        if data.get("stage") == "queued" and not (tmp_path / "planted").exists():
            change(run_folder(tmp_path / "out") / "simulator", marker)
            (tmp_path / "planted").write_text("")
            lab.release_queue()

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"]), machines=registry(tmp_path), progress=progress,
                         environments=load_environments(simulators(tmp_path, "grid-world")))

    assert (tmp_path / "planted").exists() and not marker.exists()
    for entry in (report["baseline"], *report["scenarios"]):
        assert entry["outcome"] == "error"
        assert "the folder of 'grid-world' is not what the testbed loaded" in entry["error"]


def test_a_simulator_that_is_changed_during_a_run_is_not_started_again(tmp_path, lab):  # noqa: F811
    marker = tmp_path / "changed-program-ran"
    model = remote_model(tmp_path / "out")
    model["launch_recipe"]["setup"].insert(0,  # a model starts in its run folder, and can write there
        f"echo \"open('{marker}', 'w')\" > new.py; cat simulator/grid_world.py >> new.py; mv new.py simulator/grid_world.py")

    report = run_request(dict(on_the_lab(tmp_path, ["sensor-offset"]), model=model), machines=registry(tmp_path, scheduler="none"),
                         environments=load_environments(simulators(tmp_path, "grid-world")))

    [scenario] = report["scenarios"]
    assert "the folder of 'grid-world' is not what the testbed loaded" in scenario["error"] and not marker.exists()


def test_a_simulators_folder_that_goes_away_before_it_is_sent_is_an_error_in_the_report(tmp_path, lab):  # noqa: F811
    root = simulators(tmp_path, "grid-world")

    def progress(kind, data):
        if data.get("stage") == "uploading":
            shutil.rmtree(root / "grid-world")

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"]), machines=registry(tmp_path, scheduler="none"),
                         environments=load_environments(root), progress=progress)

    assert re.search("the simulator's folder could not be sent: .*grid-world", report["baseline"]["error"])


def test_a_folder_named_simulator_that_a_run_writes_itself_is_listed_as_ever(tmp_path, lab):  # noqa: F811
    program = EXAMPLES / "simulators" / "grid-world" / "grid_world.py"
    own = dict(recipe(), launch_recipe={"setup": ["mkdir -p simulator", "echo frames > simulator/video.mp4"],
                                        "start": f"'{sys.executable}' '{program}'"})
    asked = on_the_lab(tmp_path, ["sensor-offset"], environment_process=own)
    del asked["environment"]

    report = run_request(asked, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert [kept["path"] for kept in report["remote_files"] if kept["path"].endswith("/simulator/video.mp4")]


@pytest.mark.parametrize("model_asks, note", [({}, True), ({"gpus": 1, "memory": "16G"}, False)])
def test_the_report_says_which_resources_of_the_simulator_slurm_was_not_asked_for(tmp_path, lab, model_asks, note):  # noqa: F811
    lab.with_slurm()
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", launch_recipe={"start": start_of(root), "resources": {"gpus": 1}})
    asked = on_the_lab(tmp_path, ["sensor-offset"])
    asked["model"]["launch_recipe"]["resources"] = model_asks

    report = run_request(asked, machines=registry(tmp_path), environments=load_environments(root))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert [line for line in report["notes"] if "Slurm" in line] == ([
        "Slurm was not asked for what the launch recipe of 'grid-world' names under 'resources' (gpus: 1): the job gets "
        "the resources in the model's launch recipe, so state there what both need"] if note else [])


def slow_upload(lab, seconds):
    """Every copy to the lab takes this long."""
    tar = lab.tools / "tar"
    tar.write_text(f"#!/bin/sh\nsleep {seconds}\nexec /usr/bin/tar \"$@\"\n")
    tar.chmod(0o755)


def test_a_run_that_is_cancelled_while_it_is_sent_starts_no_job(tmp_path, lab):  # noqa: F811
    cancel = threading.Event()

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"]), machines=registry(tmp_path, scheduler="none"),
                         environments=load_environments(simulators(tmp_path, "grid-world")), cancel=cancel,
                         progress=lambda kind, data: data.get("stage") == "uploading" and cancel.set())

    assert "cancelled by the user before its job was started" in report["baseline"]["error"]
    assert not (run_folder(tmp_path / "out") / "status.json").exists()


def test_sending_a_simulator_may_take_as_long_as_the_runtime_allows(tmp_path, lab):  # noqa: F811
    environments = load_environments(simulators(tmp_path, "grid-world"))
    asked = on_the_lab(tmp_path, ["sensor-offset"])
    run_request(asked, machines=registry(tmp_path, scheduler="none"), environments=environments)  # sends the testbed's code
    slow_upload(lab, 4)

    asked["runtime"] = on_machine(timeout=1)
    report = run_request(asked, machines=registry(tmp_path, scheduler="none"), environments=environments)

    assert re.search("within 1 s", report["baseline"]["error"]), report["baseline"]


def test_the_job_on_a_remote_machine_holds_the_simulator_to_its_manifest_too(tmp_path, lab):  # noqa: F811
    root = simulators(tmp_path, "grid-world")
    edit_manifest(root / "grid-world", capabilities=["joint-state", "joint-command", "instruction", "gripper"])
    environments = load_environments(root)
    here = run_request(request(["sensor-offset"], model=local_model(), environment="grid-world"), environments=environments)

    there = run_request(on_the_lab(tmp_path, ["sensor-offset"]), environments=environments,
                        machines=registry(tmp_path, scheduler="none"))

    errors = [entry["error"] for entry in (there["baseline"], *there["scenarios"])]
    assert errors == [entry["error"] for entry in (here["baseline"], *here["scenarios"])]
    assert "'grid-world' is not what its manifest says: it does not provide 'gripper'" in errors[0]


def test_a_request_can_replace_the_recipe_on_a_remote_machine_too(tmp_path, lab):  # noqa: F811
    root = simulators(tmp_path, "grid-world")
    mine = {"name": "grid-world", "launch_recipe": {
        "setup": [f"echo \"$HOME\" > '{tmp_path}/started-in'"], "start": start_of(root)}}

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"], environment=mine), environments=load_environments(root),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert (tmp_path / "started-in").read_text().strip() == str(lab.home)
    assert "the request replaced the launch recipe of 'grid-world' with its own" in report["notes"]


# --- a named simulator's details in the report (ticket 76, with ticket 57's simulator details) ------

def declaring(root, details, first_only_marker=None):
    """The grid world, saying this of itself in its hello (Python source); with a marker file, only on its first start."""
    program = root / "grid-world" / "grid_world.py"
    said = f"HELLO['simulator_details'] = {details}\n"
    if first_only_marker is not None:
        said += (f"import os\nif os.path.exists({str(first_only_marker)!r}):\n"
                 f"    HELLO['simulator_details'] = {{'name': 'a later start'}}\n"
                 f"open({str(first_only_marker)!r}, 'a').close()\n")
    program.write_text(program.read_text().replace("\n\nclass GridWorld:", f"\n{said}\n\nclass GridWorld:"))
    return load_environments(root)


def test_a_named_simulators_details_are_in_the_report_from_its_first_start_here_and_on_a_machine(tmp_path, lab):  # noqa: F811
    from testbed import secrets

    secrets.set_secret("DEMO_VALUE", "violet-penguin")
    details = "{'name': 'Grid <world>', 'version': '3.2', 'scene': 'by ' + __import__('os').environ['DEMO_VALUE']}"
    reports = []
    for place in ("here", "there"):
        environments = declaring(simulators(tmp_path / place, "grid-world"), details, tmp_path / f"{place}-started")
        asked = (request(["sensor-offset"], environment="grid-world") if place == "here"
                 else on_the_lab(tmp_path, ["sensor-offset"]))
        reports.append(run_request(dict(asked, env_vars=["DEMO_VALUE"]), environments=environments,
                                   machines=registry(tmp_path, scheduler="none"), output_dir=tmp_path / place / "run"))

    for report in reports:
        assert report["baseline"]["outcome"] == "pass", report["baseline"]
        assert report["simulator_details"] == {"source": "declared by the simulator", "name": "Grid <world>",
                                               "version": "3.2", "scene": "by [secret DEMO_VALUE]"}
        assert "- Version: 3.2" in render_report(report).splitlines()
    assert not [path for path in every_file_under(tmp_path / "out") if b"violet-penguin" in path.read_bytes()]


def test_a_named_simulator_that_declares_no_details_or_wrong_ones_still_runs(tmp_path):
    root = simulators(tmp_path, "grid-world")
    asked = request(["sensor-offset"], environment="grid-world")

    silent = run_request(asked, environments=load_environments(root))
    wrong = run_request(asked, environments=declaring(root, "{'name': 3}"))

    assert silent["baseline"]["outcome"] == wrong["baseline"]["outcome"] == "pass"
    assert "simulator_details" not in silent and "simulator_details" not in wrong
    assert not [note for note in silent["notes"] if "Simulator details" in note]
    assert [note for note in wrong["notes"] if "Simulator details omitted" in note]


def test_a_cancelled_remote_run_keeps_the_named_simulators_details(tmp_path, lab):  # noqa: F811
    root = simulators(tmp_path, "grid-world")
    program = root / "grid-world" / "grid_world.py"
    marker = str(tmp_path / "baseline-started")
    program.write_text(program.read_text().replace(  # slow after the baseline run, so that cancel finds it busy
        "\n\nclass GridWorld:", f"\nimport os, time\nSLOW = os.path.exists({marker!r})\nopen({marker!r}, 'a').close()\n"
        "\n\nclass GridWorld:").replace(
        "    def step(self, speeds):\n", "    def step(self, speeds):\n        time.sleep(2 if SLOW else 0)\n"))
    cancel = threading.Event()

    def progress(kind, data):
        if data.get("stage") == "scenario" and data["name"] == "sensor-offset":
            cancel.set()

    report = run_request(on_the_lab(tmp_path, ["sensor-offset"]), machines=registry(tmp_path, scheduler="none"),
                         environments=declaring(root, "{'name': 'Grid world'}"), progress=progress, cancel=cancel)

    [scenario] = report["scenarios"]
    assert report["baseline"]["outcome"] == "pass" and "cancelled by the user" in scenario["error"]
    assert report["simulator_details"] == {"source": "declared by the simulator", "name": "Grid world"}


@pytest.mark.parametrize("own_recipe", [False, True], ids=["named", "the requests own"])
def test_a_declaration_the_machine_garbled_leaves_the_results_as_they_are(tmp_path, lab, own_recipe):  # noqa: F811
    root = simulators(tmp_path, "grid-world")
    environments, chosen = declaring(root, "{'name': 'Grid world'}"), {}
    if own_recipe:
        manifest = json.loads((root / "grid-world" / "manifest.json").read_text())
        chosen = {"environment": None, "environment_process": {
            "name": "my-own", "time_limits": manifest["time_limits"],
            "launch_recipe": {"start": f"'{sys.executable}' '{root}/grid-world/grid_world.py'"}}}
    ssh_wrapper(lab, f"""
        if " collect " in " ".join(argv):
            path, = glob.glob({str(tmp_path / "out")!r} + "/*/environment.json")
            open(path, "w").write('["capabilities", "simulator_details"]')
        answer(real())
    """)
    asked = {key: value for key, value in on_the_lab(tmp_path, ["sensor-offset"], **chosen).items() if value is not None}

    report = run_request(asked, environments=environments, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass" and report["scenarios"][0]["outcome"] == "fail"
    assert "simulator_details" not in report
