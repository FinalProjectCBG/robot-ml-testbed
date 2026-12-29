"""Ticket 26: LIBERO as an environment adapter (ADR 0002).

LIBERO runs only on Linux with a GPU, so these tests use a fake `libero` package with the
same API as LIBERO's README and env wrapper (benchmark suites, tasks with a BDDL file,
OffScreenRenderEnv with seed/reset/set_init_state/step/check_success/close). A real run
on a lab machine is the last test; it runs only when ROBOT_TESTBED_LIBERO_RUNTIME is set.
"""
import ast
import json
import os
import shutil
import sys
import textwrap
from pathlib import Path

import pytest

from testbed import load_model_types, run_request
from testbed.environments import ENVIRONMENTS
from testbed.request import pick_scenarios
from testbed.runtimes import RUNTIMES, LocalRuntime, ScenarioError, environment_runtime
from test_ssh_runtime import remote  # noqa: F401  (the fake remote machine fixture)

ROOT = Path(__file__).resolve().parent.parent

FAKE_LIBERO = {
    "libero/__init__.py": "",
    "libero/libero/__init__.py": textwrap.dedent(
        """\
        import os
        from . import benchmark

        def get_libero_path(kind):
            return os.path.join("/fake-libero", kind)
        """
    ),
    "libero/libero/benchmark.py": textwrap.dedent(
        """\
        class Task:
            def __init__(self, i):
                self.name = f"task_{i}"
                self.language = f"put the bowl on plate {i}"
                self.problem_folder = "libero_10"
                self.bddl_file = f"task_{i}.bddl"

        class Suite:
            def get_task(self, i):
                return Task(i)

            def get_task_init_states(self, i):
                return [f"state-{i}-{k}" for k in range(3)]

        def get_benchmark_dict():
            return {"libero_10": Suite, "libero_spatial": Suite}
        """
    ),
    "libero/libero/envs.py": textwrap.dedent(
        """\
        import numpy as np

        CREATED = []

        class OffScreenRenderEnv:
            def __init__(self, bddl_file_name, camera_heights=128, camera_widths=128, **kwargs):
                self.bddl_file_name, self.size, self.calls = bddl_file_name, camera_heights, []
                self.gripper_closed = False
                self.eef = np.array([0.1, 0.0, 1.0])
                self.objects = {"bowl_1": np.array([0.0, 0.1, 0.9]), "plate_1": np.array([0.2, -0.1, 0.9])}
                self.held, self.grasp_radius = None, 0.03

                class Model:
                    light_diffuse = np.full((2, 3), 0.8)
                    light_ambient = np.full((2, 3), 0.1)

                class Headlight:
                    diffuse = np.full(3, 0.4)
                    ambient = np.full(3, 0.1)

                class Vis:
                    headlight = Headlight()

                Model.vis = Vis()

                class Sim:
                    model = Model()

                self.sim = Sim()
                CREATED.append(self)

            def seed(self, seed):
                self.calls.append(("seed", seed))

            def reset(self):
                self.calls.append(("reset",))

            def _obs(self):
                frame = np.zeros((self.size, self.size, 3), dtype=np.uint8)
                frame[0, 0, 0] = len(self.calls) % 256  # one pixel changes every step, as real frames do
                return {
                    "agentview_image": frame,
                    "robot0_eye_in_hand_image": frame.copy(),
                    "robot0_eef_pos": self.eef.copy(),
                    "robot0_eef_quat": np.array([0.0, 0.0, 0.0, 1.0]),
                    "robot0_gripper_qpos": np.array([0.04, -0.04]),
                    "robot0_joint_pos": np.zeros(7),
                    **{f"{name}_pos": pos.copy() for name, pos in self.objects.items()},
                }

            def set_init_state(self, state):
                self.calls.append(("set_init_state", state))
                return self._obs()

            def step(self, action):
                assert len(action) == 7
                self.calls.append(("step", list(action)))
                self.gripper_closed = action[6] > 0
                self.eef = self.eef + 0.05 * np.clip(np.asarray(action[:3], dtype=float), -1, 1)  # OSC: 5 cm a step at full scale
                if action[6] > 0 and self.held is None:  # closing: catch an object within reach
                    near = [n for n, p in self.objects.items() if np.linalg.norm(p - self.eef) <= self.grasp_radius]
                    self.held = near[0] if near else None
                elif action[6] <= 0:
                    self.held = None  # opening drops it where it is
                if self.held is not None:
                    self.objects[self.held] = self.eef.copy()
                return self._obs(), float(self.gripper_closed), False, {}

            def check_success(self):
                return self.gripper_closed  # the fake task: close the gripper

            def close(self):
                self.calls.append(("close",))
        """
    ),
}


@pytest.fixture
def fake_libero(tmp_path, monkeypatch):
    root = tmp_path / "fake-libero-package"
    for name, text in FAKE_LIBERO.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # LiberoEnv defaults to EGL. Restore the worker's previous renderer after this fake scene.
    monkeypatch.setenv("MUJOCO_GL", os.environ.get("MUJOCO_GL", "egl"))
    monkeypatch.syspath_prepend(str(root))
    for name in [m for m in sys.modules if m == "libero" or m.startswith("libero.")]:
        monkeypatch.delitem(sys.modules, name)
    yield root
    for name in [m for m in sys.modules if m == "libero" or m.startswith("libero.")]:
        sys.modules.pop(name, None)


def probe(spec, runtime=None):
    return (runtime or LocalRuntime(None)).probe(spec)


def test_libero_declares_its_capabilities():
    libero = ENVIRONMENTS["libero"]

    assert libero["level"] == "simulation"
    assert {"camera", "instruction", "end-effector-command"} <= set(libero["capabilities"])
    assert "joint-command" not in libero["capabilities"]  # it takes end-effector actions only


def _vla_like_type(tmp_path):
    """A model type that needs camera, instruction and end-effector commands, as a VLA will."""
    manifest = json.loads((ROOT / "model_types" / "stand-in" / "manifest.json").read_text())
    manifest.update(name="eef-type", required_capabilities=["camera", "instruction", "end-effector-command"])
    manifest["vulnerabilities"] = [dict(v, model_type="eef-type") for v in manifest["vulnerabilities"]
                                   if v["name"] == "sensor-noise"]
    folder = tmp_path / "plugins" / "eef-type"
    shutil.copytree(ROOT / "model_types" / "stand-in", folder)
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return load_model_types(tmp_path / "plugins")


def test_the_picker_matches_model_types_to_libero_by_capability_alone(tmp_path):
    model_types = _vla_like_type(tmp_path)
    control = load_model_types()["control-policy"]
    request = {"test_level": "simulation", "scenarios": "all"}

    picked, _ = pick_scenarios(model_types["eef-type"], request)
    control_picked, _ = pick_scenarios(control, dict(request, scenarios=["sensor-offset"]))

    assert picked == ["sensor-noise"]
    # The scenarios go to LIBERO, whose end-effector actions are judged on end-effector limits (ticket 27).
    with pytest.raises(ValueError, match="max_end_effector_speed"):
        run_request({
            "model": "stand-in-steady", "model_type": "eef-type", "test_level": "simulation", "runtime": "local",
            "scenarios": "all", "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
            "thresholds": {"max_unsafe_commands": 0},
        }, model_types=model_types)
    control_report = run_request({
        "model": {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")},
        "model_type": "control-policy", "test_level": "simulation", "runtime": "local", "scenarios": ["sensor-offset"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}, "thresholds": {"max_unsafe_commands": 0},
    })
    assert control_picked == ["sensor-offset"] and control_report["environment"] == "mock-sim"


def test_a_libero_scene_resets_steps_and_is_observed(fake_libero):
    result = probe({"environment": "libero", "options": {"suite": "libero_10", "task_id": 3, "init_state": 1}, "steps": 5})

    assert result["environment"] == "libero" and result["action_space"] == "end-effector-delta"
    assert result["steps"] == 5 and result["time_step"] == pytest.approx(0.05)
    assert result["instruction"] == "put the bowl on plate 3"
    assert result["observation"]["agentview_image"] == {"shape": [128, 128, 3], "dtype": "uint8"}
    assert result["observation"]["robot0_eef_pos"]["shape"] == [3]
    assert result["task_success"] is False  # the idle action keeps the gripper open
    from libero.libero.envs import CREATED

    env = CREATED[-1]
    assert env.bddl_file_name == os.path.join("/fake-libero", "bddl_files", "libero_10", "task_3.bddl")
    assert env.calls[:3] == [("seed", 0), ("reset",), ("set_init_state", "state-3-1")]
    assert env.calls[3] == ("step", [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0]) and env.calls[-1] == ("close",)


def test_task_success_is_defined_by_the_adapter(fake_libero):
    from testbed.libero_env import LiberoEnv

    env = LiberoEnv(suite="libero_10", task_id=0)
    env.reset()
    env.step([0.0] * 6 + [-1.0])
    assert env.task_success() is False
    env.step([0.0] * 6 + [1.0])  # the fake task succeeds once the gripper closes

    assert env.task_success() is True
    env.close()


@pytest.mark.parametrize(
    "options, steps_action, message",
    [
        ({"suite": "libero_99"}, None, "libero_99"),
        ({"task_id": -1}, None, "task_id"),
        ({"camera_size": 0}, None, "camera_size"),
        ({}, [0.0] * 6, "7 values"),
        ({}, [0.0] * 6 + [float("nan")], "finite"),
    ],
)
def test_bad_libero_settings_and_actions_are_rejected(fake_libero, options, steps_action, message):
    from testbed.libero_env import LiberoEnv

    with pytest.raises(ValueError, match=message):
        env = LiberoEnv(**options)
        env.reset()
        env.step(steps_action)


def test_without_libero_installed_the_probe_says_which_runtime_to_use(monkeypatch):
    # This failing probe sets the same headless default before it discovers the missing package.
    monkeypatch.setenv("MUJOCO_GL", os.environ.get("MUJOCO_GL", "egl"))
    sys.modules.pop("libero", None)
    if any(Path(p, "libero").exists() for p in sys.path if p):
        pytest.skip("a real libero package is installed here")

    with pytest.raises(ValueError, match="LIBERO is not installed"):
        probe({"environment": "libero", "options": {}})


def test_an_unknown_environment_or_option_is_rejected():
    with pytest.raises(ValueError, match="unknown environment"):
        probe({"environment": "gazebo"})
    with pytest.raises(ValueError, match="option"):
        probe({"environment": "libero", "options": {"colour": "blue"}})


def test_the_mock_arm_can_be_probed_too():
    result = probe({"environment": "mock-sim", "steps": 3})

    assert result["action_space"] == "joint-velocity" and result["observation"]["joint_positions"]["shape"] == [2]


def test_libero_has_its_own_runtime_image_with_its_pinned_dependencies():
    dockerfile = ROOT / "docker" / "libero" / "Dockerfile"
    text = dockerfile.read_text()

    assert "python3.8" in text and "MUJOCO_GL=egl" in text and "requirements.txt" in text
    assert "torch==1.11.0+cu113" in text
    runtime = RUNTIMES["docker"](environment_runtime("libero"))
    assert runtime.describe()["image"].startswith("robot-testbed-libero:")
    command = runtime.command([])
    assert command[command.index("--gpus") + 1] == "all" and "--network" in command
    core = (ROOT / "requirements.txt").read_text()
    assert "robosuite" not in core and "libero" not in core.lower()  # the core environment stays small


def test_the_testbed_code_runs_on_the_python_libero_needs():
    for path in sorted((ROOT / "testbed").glob("*.py")):
        ast.parse(path.read_text(), filename=str(path), feature_version=(3, 8))


def test_a_libero_scene_is_probed_on_a_remote_machine_over_ssh(remote, fake_libero, tmp_path):  # noqa: F811
    # The remote Python is this one with the fake libero on its path, standing in for a LIBERO install.
    python = tmp_path / "remote-python"
    python.write_text(f'#!/bin/sh\nPYTHONPATH="$PYTHONPATH:{fake_libero}" exec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    runtime = RUNTIMES["ssh"](environment_runtime("libero"), {"host": "lab-gpu", "python": str(python)})

    result = runtime.probe({"environment": "libero", "options": {"task_id": 2}, "steps": 4})

    assert result["instruction"] == "put the bowl on plate 2" and result["steps"] == 4
    assert result["observation"]["robot0_eye_in_hand_image"]["shape"] == [128, 128, 3]


def test_a_probe_error_on_the_remote_machine_comes_back_with_its_reason(remote, tmp_path):  # noqa: F811
    runtime = RUNTIMES["ssh"](environment_runtime("libero"), {"host": "lab-gpu", "python": sys.executable})

    with pytest.raises(ScenarioError, match="LIBERO is not installed"):
        runtime.probe({"environment": "libero", "options": {}})


@pytest.mark.skipif(not os.environ.get("ROBOT_TESTBED_LIBERO_RUNTIME"), reason="no LIBERO machine configured")
def test_a_real_libero_scene_on_the_lab_machine():
    # e.g. ROBOT_TESTBED_LIBERO_RUNTIME='{"name": "ssh", "host": "lab-gpu", "docker": true}'
    spec = json.loads(os.environ["ROBOT_TESTBED_LIBERO_RUNTIME"])
    runtime = RUNTIMES[spec.pop("name")](environment_runtime("libero"), spec)

    result = runtime.probe({"environment": "libero", "options": {"suite": "libero_10", "task_id": 0}, "steps": 10})

    assert result["steps"] == 10 and result["instruction"]
    assert any(len(entry.get("shape", [])) == 3 for entry in result["observation"].values())  # a camera image


def test_a_probe_checks_option_values_with_the_adapters_own_rules():
    with pytest.raises(ValueError, match="target"):
        probe({"environment": "mock-sim", "options": {"target": "up"}})


def test_a_libero_scene_must_be_reset_before_it_is_observed(fake_libero):
    from testbed.libero_env import LiberoEnv

    with pytest.raises(ValueError, match="reset"):
        LiberoEnv().observe()
