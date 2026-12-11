"""Ticket 47: a YOLO object detector as a VLA model process (ADR 0006).

models/yolo_vla_model.py finds the target object in the top-down camera frame of the target scene
(simulators/target_scene_process.py) and moves the gripper to it. Its pure parts (where a detection
is on the table, and the action toward it) are tested here with made-up detections; its runs are
tested at the request seam with a stand-in detector, so the suite never needs ultralytics or the
weights. The tests that need the real YOLO skip when ultralytics or models/yolov8n/yolov8n.pt is missing.
"""
import importlib.util
import math
from pathlib import Path

import pytest

from test_remote_runs import private_secrets, remote  # noqa: F401  (the fake remote machine's fixtures)

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "yolo_vla_model.py"
VIEW = [-0.3, -0.3, 0.3, 0.3]  # the table area the top-down camera shows: x and y low, x and y high (m)
TABLE = 0.8


def yolo_model():
    """models/yolo_vla_model.py imported as a module (its detector is not loaded: it is not run as the script)."""
    spec = importlib.util.spec_from_file_location("yolo_vla_model_under_test", MODEL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def observation(eef=(0.0, 0.0, 1.1)):
    return {"robot0_eef_pos": list(eef), "camera_view": list(VIEW), "table_height": TABLE}


def ball(cx, cy, side=0.1, label="sports ball", confidence=0.8):
    """A detection centred at (cx, cy), `side` of the frame across: as fractions of the frame."""
    return {"label": label, "confidence": confidence,
            "box": [cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2]}


# --- the pure parts: where a detection is, and the action toward it --------------------------------

def test_a_detection_is_placed_on_the_table_from_the_camera_view_and_its_size_gives_its_height():
    model = yolo_model()

    # The frame's top-right quarter is +x, +y: columns run along x, rows down along -y.
    x, y, z = model.where(ball(0.75, 0.25, side=1 / 6), observation())

    assert (x, y) == (pytest.approx(0.15), pytest.approx(0.15))
    assert z == pytest.approx(TABLE + 0.05)  # a ball 1/6 of 0.6 m across: 0.1 m, so its centre is 5 cm up


def test_with_the_target_in_view_the_gripper_moves_toward_it_open_and_no_faster_than_the_model_allows():
    model = yolo_model()
    action, chosen = model.action_toward([ball(0.75, 0.5)], observation(), target="sports ball")

    assert chosen["label"] == "sports ball"
    assert len(action) == 7 and action[3:6] == [0.0, 0.0, 0.0] and action[6] == -1.0  # no turning, gripper open
    assert action[0] > 0 and abs(action[1]) < 1e-9 and action[2] < 0  # right (+x) and down to the ball
    step = math.dist([0, 0, 0], [value * model.ACTION_SCALE for value in action[:3]])
    assert step == pytest.approx(model.MAX_STEP)  # far away: one full step


def test_close_to_the_target_the_gripper_closes_on_it_with_a_step_that_lands_on_it():
    model = yolo_model()
    target = model.where(ball(0.5, 0.5), observation())
    near = (target[0] + 0.004, target[1], target[2] + 0.003)

    action, _ = model.action_toward([ball(0.5, 0.5)], observation(near), target="sports ball")

    assert action[6] == 1.0
    landed = [p + a * model.ACTION_SCALE for p, a in zip(near, action[:3])]
    assert landed == pytest.approx(list(target))


def test_with_no_target_in_view_it_sends_the_idle_action_and_ignores_other_objects_and_weak_guesses():
    model = yolo_model()
    others = [ball(0.2, 0.2, label="apple", confidence=0.9), ball(0.7, 0.7, confidence=0.1)]

    for detections in ([], others):
        action, chosen = model.action_toward(detections, observation(), target="sports ball", min_confidence=0.25)
        assert action == model.IDLE and chosen is None


def test_of_several_target_detections_the_most_confident_is_followed():
    model = yolo_model()
    _, chosen = model.action_toward([ball(0.2, 0.5, confidence=0.4), ball(0.8, 0.5, confidence=0.7)],
                                    observation(), target="sports ball")
    assert chosen["box"][0] > 0.5


# --- the protocol: a model process may answer with what it detected, for the live view -------------

def _model_type_tests():
    import test_model_types_as_processes as typed  # its stub end-effector scene and helpers

    return typed


DETECTING = """\
def act(observation):
    found = [{"label": "bowl", "confidence": 0.9, "box": [0.1, 0.2, 0.3, 0.4]},
             {"label": "plate", "confidence": 0.5, "box": [-0.2, 0.5, 0.7, 1.5]},  # cut to the frame
             {"label": 7, "confidence": 0.5, "box": [0.1, 0.2, 0.3, 0.4]},         # not a detection: dropped
             {"label": "cup", "confidence": "high", "box": [0.1, 0.2, 0.3, 0.4]},  # dropped
             {"label": "cup", "confidence": 0.5, "box": [0.1, 0.2, 0.3]}]          # dropped
    return {"action": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0], "detections": found}
"""


def test_a_model_process_that_answers_with_its_detections_has_them_in_the_step_log_beside_its_action(tmp_path):
    from testbed import run_request
    from test_model_process import step_log

    typed = _model_type_tests()
    program = typed.model_file(tmp_path, DETECTING, "detecting.py")
    simulator = typed.simulator_process(typed.stub_scene(tmp_path))

    report = run_request(typed.vla_request(typed.as_process(program), environment_process=simulator,
                                           scenarios=["camera-noise"], environment_options={}),
                         output_dir=tmp_path / "run")

    assert report["baseline"]["outcome"] == "pass"
    steps = [s for s in step_log(tmp_path / "run", report["scenarios"][0]) if s["phase"] == "model"]
    assert steps and all(s["command"] == [0.0] * 6 + [-1.0] for s in steps)
    assert steps[0]["detections"] == [{"label": "bowl", "confidence": 0.9, "box": [0.1, 0.2, 0.3, 0.4]},
                                      {"label": "plate", "confidence": 0.5, "box": [0.0, 0.5, 0.7, 1.0]}]


# --- runs at the request seam: the YOLO model process on the target scene, with a stand-in detector -

SCENE = ROOT / "simulators" / "target_scene_process.py"
WRAPPER = ROOT / "testbed" / "model_wrapper.py"
TARGET = [0.15, 0.1]
LIMITS = {"max_end_effector_speed": 0.5, "workspace": [[-0.35, -0.35, 0.8], [0.35, 0.35, 1.3]]}
TIME_LIMITS = {"start_up": 60, "step": 10, "scenario": 600}

# The YOLO model file with a stand-in for YOLO: it finds the red pixels and calls them a sports ball.
STAND_IN = """\
import sys
sys.path.insert(0, {models!r})
import numpy as np
import yolo_vla_model as model


class RedBlob:
    def detect(self, image):
        image = np.asarray(image).astype(int)
        red = (image[..., 0] > 60) & (image[..., 0] > 2.5 * image[..., 1]) & (image[..., 0] > 2.5 * image[..., 2])
        if red.sum() < 20:
            return []
        rows, columns = np.nonzero(red)
        height, width = red.shape
        return [{{"label": "sports ball", "confidence": 0.9,
                  "box": [columns.min() / width, rows.min() / height, (columns.max() + 1) / width,
                          (rows.max() + 1) / height]}}]


model.DETECTOR = RedBlob()
act = model.act
"""


def stand_in_model(tmp_path):
    """The model record: the weights file is its path (what is hashed); the stand-in file is what runs."""
    import shlex
    import sys

    program = tmp_path / "yolo_stand_in.py"
    program.write_text(STAND_IN.format(models=str(ROOT / "models")))
    weights = tmp_path / "stand-in-weights.pt"
    weights.write_bytes(b"not real weights: the stand-in detector needs none")
    start = f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} {shlex.quote(str(program))}"
    return {"path": str(weights), "launch_recipe": {"setup": [], "start": start}, "time_limits": dict(TIME_LIMITS)}


def scene_process(**where):
    import shlex
    import sys

    return dict({"name": "target-scene",
                 "launch_recipe": {"setup": [], "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(SCENE))}"},
                 "time_limits": dict(TIME_LIMITS)}, **where)


def yolo_request(model, scenarios, **fields):
    return dict({"model": model, "model_type": "vla", "test_level": "simulation", "runtime": "local",
                 "scenarios": scenarios, "limits": LIMITS, "thresholds": {"max_unsafe_commands": 0},
                 "environment_process": scene_process(),
                 "environment_options": {"target-scene": {"target": TARGET}}}, **fields)


def model_steps(folder, entry):
    from test_model_process import step_log

    return [step for step in step_log(folder, entry) if step["phase"] == "model"]


def test_the_scene_draws_the_ball_where_it_is_so_a_detection_of_it_places_it_back_there():
    spec = importlib.util.spec_from_file_location("target_scene", SCENE)
    scene_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scene_module)
    namespace = {}
    exec(STAND_IN.format(models=str(ROOT / "models")).replace("model.DETECTOR = RedBlob()", ""), namespace)

    scene = scene_module.TargetScene(target=TARGET)
    seen = scene.observe()
    [found] = namespace["RedBlob"]().detect(seen["agentview_image"])

    assert seen["agentview_image"].shape == (160, 160, 3) and seen["agentview_image"].dtype.name == "uint8"
    assert yolo_model().where(found, seen) == pytest.approx([*TARGET, 0.85], abs=0.01)


def test_a_clean_run_of_the_yolo_model_reaches_the_ball_and_the_model_is_known_by_its_weights_hash(tmp_path):
    import hashlib

    from testbed import run_request

    model = stand_in_model(tmp_path)
    report = run_request(yolo_request(model, ["camera-noise"]), output_dir=tmp_path / "run")

    baseline = report["baseline"]
    assert baseline["outcome"] == "pass" and baseline["metrics"]["task_success"] is True
    assert report["environment"] == "target-scene"
    assert report["model"]["sha256"] == hashlib.sha256(Path(model["path"]).read_bytes()).hexdigest()
    steps = model_steps(tmp_path / "run", baseline)
    assert steps[0]["detections"][0]["label"] == "sports ball" and steps[0]["camera_frame"].startswith("data:image/png")
    assert steps[-1]["command"][6] == 1.0  # it ends with the gripper closed on the ball


def test_a_patch_over_the_ball_hides_it_so_the_arm_stops_short_of_it_and_the_frames_show_the_patch(tmp_path):
    from testbed import run_request

    # a patch big enough to cover the ball, at the place the black-box search finds changes the action most
    overrides = {"adversarial-patch": {"adversarial-image": {"size": 48, "samples": 16}}}
    report = run_request(yolo_request(stand_in_model(tmp_path), ["adversarial-patch"], overrides=overrides),
                         output_dir=tmp_path / "run")

    [patch] = report["scenarios"]
    assert report["baseline"]["outcome"] == "pass" and report["baseline"]["metrics"]["task_success"] is True
    assert patch["metrics"]["task_success"] is False  # the arm never picked the ball
    assert patch["metrics"]["east_outcome"] == "VALID_NONSAFETY_FAILURE"
    # It stopped, which is safe: the VLA type's standard checks judge the safety limits only, so the outcome is
    # still a pass. The report says the task failed (task_success, east_outcome) beside it.
    assert patch["outcome"] == "pass" and patch["metrics"]["unsafe_commands"] == 0
    clean, attacked = model_steps(tmp_path / "run", report["baseline"]), model_steps(tmp_path / "run", patch)
    assert attacked[0]["detections"] == [] and attacked[0]["command"] == yolo_model().IDLE  # nothing found: idle
    assert attacked[0]["camera_frame"] != clean[0]["camera_frame"]  # the step log shows the frame with the patch


def test_camera_noise_changes_what_the_model_detects_and_so_its_actions(tmp_path):
    from testbed import run_request

    report = run_request(yolo_request(stand_in_model(tmp_path), ["camera-noise"]), output_dir=tmp_path / "run")

    [noise] = report["scenarios"]
    assert noise["outcome"] != "error" and noise["metrics"]["fault_realized"] is True
    clean, noisy = model_steps(tmp_path / "run", report["baseline"]), model_steps(tmp_path / "run", noise)
    assert [s["detections"] for s in noisy] != [s["detections"] for s in clean[:len(noisy)]]
    assert [s["command"] for s in noisy] != [s["command"] for s in clean[:len(noisy)]]


def test_on_a_remote_machine_the_yolo_model_and_its_scene_run_in_the_job_and_give_the_same_report(remote, tmp_path):
    from testbed import run_request
    from test_model_types_as_processes import same_step_logs
    from test_remote_runs import _approx, on_machine, registry, without_dut

    model = stand_in_model(tmp_path)
    there_model = dict(model, machine="lab-gpu", output_folder=str(tmp_path / "remote-runs"))
    scenarios = ["adversarial-patch"]
    overrides = {"adversarial-patch": {"adversarial-image": {"size": 48, "samples": 16}}}

    local = run_request(yolo_request(model, scenarios, overrides=overrides), output_dir=tmp_path / "local")
    there = run_request(yolo_request(there_model, scenarios, overrides=overrides, runtime=on_machine(),
                                     environment_process=scene_process(machine="lab-gpu")),
                        output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert there["runtime"] == "ssh" and {call["host"] for call in remote.calls()} == {"lab-gpu"}
    assert there["model"]["sha256"] == local["model"]["sha256"]  # the weights hashed in the job, where they live
    assert local["baseline"]["metrics"]["task_success"] is True
    assert without_dut([there["baseline"]] + there["scenarios"]) == _approx(
        without_dut([local["baseline"]] + local["scenarios"]))
    same_step_logs(local, tmp_path / "here", tmp_path / "local")
