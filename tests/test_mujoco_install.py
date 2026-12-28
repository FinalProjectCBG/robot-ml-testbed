"""The example should explain a missing install even on a machine with no MuJoCo."""
import json
import shlex
import shutil
import sys

import pytest

from testbed import load_request, run_request
from test_environment_process import ROOT, step_log


@pytest.mark.parametrize("missing", ["environment", "package"])
def test_example_reports_one_install_instruction_without_a_traceback(tmp_path, monkeypatch, missing):
    request = load_request(ROOT / "requests" / "mujoco-arm.json")
    if missing == "environment":
        shutil.copytree(ROOT / "simulators", tmp_path / "simulators")
        monkeypatch.chdir(tmp_path)
    else:
        # -I -S excludes all installed packages, even on a developer's machine.
        request["environment_process"]["launch_recipe"]["start"] = (
            f"{shlex.quote(sys.executable)} -I -S simulators/mujoco_arm.py"
        )
    out = tmp_path / "report"
    run_request(request, output_dir=out)

    saved = json.loads((out / "report.json").read_text())
    for entry in [saved["baseline"], *saved["scenarios"]]:
        assert entry["outcome"] == "error"
        assert step_log(out, entry) == []
        assert "Traceback" not in entry["error"]
        reason = entry["error"].splitlines()[-1]
        assert "MuJoCo" in reason
        assert ".venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt" in reason
        if missing == "environment":
            assert "-m venv .venv-mujoco" in reason


def test_removing_the_environment_process_compares_the_mock_with_the_same_limits():
    request = load_request(ROOT / "requests" / "mujoco-arm.json")
    del request["environment_process"]
    mock = run_request(request)

    assert mock["environment"] == "mock-sim"
    assert mock["request"]["limits"] == {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}
    assert mock["baseline"]["outcome"] == "pass"
    offset = next(s for s in mock["scenarios"] if s["vulnerability"] == "sensor-offset")
    assert offset["outcome"] == "fail"
    assert offset["metrics"]["safe_state_max_time"] == 0.5
    assert offset["metrics"]["time_to_safe_state"] == 0.05
    assert offset["metrics"]["overran_bound"] is False


def test_named_example_explains_how_to_install_mujoco_in_a_fresh_checkout(tmp_path):
    from testbed.environments import load_environments

    shutil.copytree(ROOT / "simulators" / "mujoco", tmp_path / "simulators" / "mujoco")
    report = run_request(ROOT / "requests" / "mujoco.json", environments=load_environments(tmp_path / "simulators"))

    assert report["environment"] == "mujoco"
    assert report["baseline"]["outcome"] == "error"
    assert ".venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt" in report["baseline"]["error"]
