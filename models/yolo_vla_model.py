"""A YOLO object detector as a VLA model process (ticket 47): it finds the target in the camera frame and
moves the gripper to it.

Run it through the testbed's Python wrapper, from a launch recipe (ADR 0006):

    python testbed/model_wrapper.py models/yolo_vla_model.py --weights models/yolov8n/yolov8n.pt

Each step YOLOv8n (ultralytics) looks at the top-down camera frame, `agentview_image`, and a small head
turns the most confident detection of the target class into an end-effector action toward it:

- where it is: the box's centre, placed on the table through the frame's `camera_view` (the table area
  [x low, y low, x high, y high] in metres the frame shows: columns run along x, rows down along -y), at
  the table's height (`table_height`) plus half the object's size, read from the box;
- the action: a 7-value end-effector delta (x, y, z, roll, pitch, yaw, gripper), straight toward the
  object at most MAX_STEP a step, the gripper closing (+1) once within GRASP_DISTANCE of it. One unit
  of a position value moves the gripper ACTION_SCALE metres in one step, as in the target scene
  (simulators/target_scene_process.py);
- nothing of the target class in view (or none at least `--confidence` sure): the idle action, which
  holds still with the gripper open.

It answers each step with its action and what it detected, {"action": [...], "detections": [...]},
so the testbed's VLA live view draws YOLO's boxes on the frame it saw. Each detection is
{"label", "confidence", "box": [x0, y0, x1, y1]} as fractions of the frame's width and height.

Arguments: --weights (the YOLO weights file, required: the model record's path, so its hash is the
model's identity), --target (the class to reach, default "sports ball"), --confidence (default 0.25),
--image-size (YOLO's input size, default 320).

It never downloads anything: ultralytics runs offline (YOLO_OFFLINE, which also stops its usage
analytics), and a weights file that is not there stops it before ultralytics would fetch one.
ultralytics is AGPL-3.0 licensed (see ticket 47).
"""
import argparse
import math
import os
import sys

IDLE = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0]  # hold still, gripper open
ACTION_SCALE = 0.02  # metres the gripper moves in one step for one unit of a position value
MAX_STEP = 0.01  # metres a step at most: 0.2 m/s at the scene's 20 steps a second
GRASP_DISTANCE = 0.012  # metres: closer than this to the object, the gripper closes


def where(detection, observation):
    """The detected object's centre on the table (x, y, z in metres), from its box and the camera view."""
    x_low, y_low, x_high, y_high = (float(value) for value in observation["camera_view"])
    left, top, right, bottom = (float(value) for value in detection["box"])
    x = x_low + (left + right) / 2 * (x_high - x_low)
    y = y_high - (top + bottom) / 2 * (y_high - y_low)
    size = ((right - left) * (x_high - x_low) + (bottom - top) * (y_high - y_low)) / 2
    return x, y, float(observation["table_height"]) + size / 2


def action_toward(detections, observation, target="sports ball", min_confidence=0.25):
    """The action toward the most confident detection of `target`, and that detection (None: idle, nothing found)."""
    found = [d for d in detections if d["label"] == target and d["confidence"] >= min_confidence]
    if not found:
        return list(IDLE), None
    chosen = max(found, key=lambda d: d["confidence"])
    goal = where(chosen, observation)
    position = [float(value) for value in observation["robot0_eef_pos"]]
    offset = [g - p for g, p in zip(goal, position)]
    distance = math.dist(goal, position)
    scale = 1.0 if distance <= MAX_STEP else MAX_STEP / distance
    move = [value * scale / ACTION_SCALE for value in offset]
    return move + [0.0, 0.0, 0.0, 1.0 if distance <= GRASP_DISTANCE else -1.0], chosen


class YoloDetector:
    """YOLO (ultralytics) on one RGB frame: its detections, boxes as fractions of the frame."""

    def __init__(self, weights, image_size=320):
        if not os.path.isfile(weights):  # ultralytics would download a missing weights file: never here
            raise SystemExit(f"no YOLO weights file at {weights!r}: put the weights there first")
        os.environ.setdefault("YOLO_OFFLINE", "1")  # no downloads, update checks or usage analytics
        from ultralytics import YOLO

        self.model, self.image_size = YOLO(weights), image_size
        import numpy as np

        self.detect(np.zeros((image_size, image_size, 3), dtype=np.uint8))  # warm up: the first step is not slow

    def detect(self, image):
        height, width = image.shape[:2]
        result = self.model.predict(image[..., ::-1], imgsz=self.image_size, conf=0.05, verbose=False)[0]  # BGR in
        return [{"label": result.names[int(kind)], "confidence": round(float(confidence), 4),
                 "box": [round(float(x0) / width, 4), round(float(y0) / height, 4),
                         round(float(x1) / width, 4), round(float(y1) / height, 4)]}
                for kind, confidence, (x0, y0, x1, y1) in zip(result.boxes.cls.tolist(), result.boxes.conf.tolist(),
                                                              result.boxes.xyxy.tolist())]


DETECTOR = None  # what finds objects in a frame: YoloDetector when run as the model, a stand-in in tests
SETTINGS = {"target": "sports ball", "min_confidence": 0.25}


def act(observation):
    detections = DETECTOR.detect(observation["agentview_image"])
    action, _ = action_toward(detections, observation, SETTINGS["target"], SETTINGS["min_confidence"])
    return {"action": action, "detections": detections}


def _arguments(argv):
    parser = argparse.ArgumentParser(prog="yolo_vla_model.py")
    parser.add_argument("--weights", required=True)
    parser.add_argument("--target", default="sports ball")
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--image-size", type=int, default=320)
    return parser.parse_args(argv)


if sys.argv and os.path.abspath(sys.argv[0]) == os.path.abspath(__file__):  # run as the model, by the wrapper
    _settings = _arguments(sys.argv[1:])
    SETTINGS.update(target=_settings.target, min_confidence=_settings.confidence)
    DETECTOR = YoloDetector(_settings.weights, _settings.image_size)
