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
