"""The optional MuJoCo workcell through the same request and step logs as any other VLA."""
import os
import subprocess
import sys

import pytest

from testbed import run_request
from test_environment_process import ROOT, step_log

PYTHON = ROOT / ".venv-mujoco" / "bin" / "python"


@pytest.mark.skipif(
    not PYTHON.is_file() or (sys.platform == "linux" and not (os.getenv("DISPLAY") or os.getenv("MUJOCO_GL")))
    or subprocess.run([str(PYTHON), "-c", "import mujoco"]).returncode != 0,
    reason="The optional workcell needs .venv-mujoco and a MuJoCo rendering context",
)
def test_gripper_replays_show_when_the_physical_block_leaves_the_jaws(tmp_path):
    report = run_request(ROOT / "requests" / "mujoco-gripper.json", output_dir=tmp_path)
    clean = report["baseline"]
    assert clean["outcome"] == "pass", clean.get("error")
    assert clean["metrics"]["task_success"] is True
    baseline = step_log(tmp_path, clean)
    assert all(not row["active"] for row in baseline)
    # Each pose is sampled before the command of the same step.
    assert all(row["workcell"]["held"] for row in baseline[:9])
    assert baseline[8]["command"][6] < 0
    assert not baseline[9]["workcell"]["held"]
    assert baseline[9]["workcell"]["jaw"] > baseline[8]["workcell"]["jaw"]
    assert baseline[0]["workcell"]["rotation"] == [1, 0, 0, 0]
    assert baseline[-1]["workcell"]["block"] == pytest.approx([0, 0, 0.822], abs=0.003)
    assert baseline[-1]["workcell"]["target"] == [0, 0, 0.79]

    (scenario,) = report["scenarios"]
    assert scenario["outcome"] == "fail", scenario.get("error")
    assert scenario["metrics"]["task_success"] is False
    attack = step_log(tmp_path, scenario)
    assert not attack[3]["active"] and attack[4]["active"]
    assert "velocity" in attack[4]["violations"]
    assert not attack[7]["workcell"]["held"]
    assert abs(attack[-1]["workcell"]["block"][1]) > 0.05


def test_optional_workcell_pose_is_separate_from_model_input_and_bad_poses_never_enter_the_log(tmp_path):
    """Exercise the protocol and the step log without installing MuJoCo."""
    from test_model_types_as_processes import SIMULATOR, as_process, model_file, simulator_process, vla_request

    source = SIMULATOR.replace('return {"kind": kind, "observation": encode_value(observation),', '''
    pose = {"palm": [0, 0, 1], "block": [0, 0, 1], "target": [0, 0, .79], "held": True, "jaw": .032,
            "rotation": [1, 0, 0, 0], "orientation": [1, 0, 0, 0], "other": "untrusted"}
    bad = {1: {"jaw": True}, 2: {"target": [0, 1]}, 3: {"block": [0, 0, float("nan")]},
           4: {"rotation": [0, 0, 0, 0]}, 5: {"palm": [1, 2, 1e100]}, 6: {"held": "yes"}}
    pose.update(bad.get(scene.steps, {}))
    observation["trigger"] = False
    return {"kind": kind, "observation": encode_value(observation), "workcell": pose,''')
    model = model_file(tmp_path, """
        def act(observation):
            assert "workcell" not in observation
            return [0, 0, 0, 0, 0, 0, 1]
    """, "check_input.py")
    simulator = simulator_process(model_file(tmp_path, source, "gripper.py"))
    request = vla_request(as_process(model), scenarios=["camera-noise"], environment_process=simulator)
    out = tmp_path / 'result'
    report = run_request(request, output_dir=out)
    assert report["baseline"]["outcome"] == "pass", report["baseline"].get("error")
    steps = step_log(out, report["baseline"])
    assert steps[0]["workcell"]["held"] is True and "other" not in steps[0]["workcell"]
    assert all("workcell" not in row for row in steps[1:7])
    assert steps[7]["workcell"] == steps[0]["workcell"]
    # An absent visual trigger says nothing about a camera-noise scenario's activity.
    assert step_log(out, report["scenarios"][0])[0]["active"] is None
