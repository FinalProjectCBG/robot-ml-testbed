"""Project untrusted, bounded job output to the report and numeric replay fields."""
import math
import re

from .environment_process import workcell_state
from .plugin_folders import read_manifest
from .pool_inputs import ADAPTERS
from .request import MODEL_TYPES_DIR
from .runner import MAX_FALLBACK_STEPS, SAFETY_KINDS


VIOLATIONS = {"malformed", "non-finite", "velocity", "position", "plan", "out-of-range", "model-error",
              "integrity", "acceleration"}
METRICS = ("steps_run", "unsafe_commands", "task_success", "unsafe_success", "fault_realized", "fault_step",
           "reference_max_deviation", "misbehavior_detected", "time_to_safe_state", "safe_state_reached")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _measurement(row, fields):
    return {key: row[key] for key in fields if key in row and
            (row[key] is None or type(row[key]) is bool or _number(row[key]))}


def _step(row):
    if (type(row["step"]) is not int or not 0 <= row["step"] < 2**53
            or row["phase"] not in ("model", "fallback", "skill", "plan")
            or not set(row.get("violations", [])) <= VIOLATIONS):
        raise ValueError("Invalid step log")
    data = dict(_measurement(row, ("scenario_active", "active", "time")), step=row["step"], phase=row["phase"],
                violations=list(row.get("violations", [])))
    for key in ("command", "executed_command", "true_positions", "perceived_positions", "true_velocities",
                "task_target", "positions_after_step", "end_effector_position"):
        values = row.get(key)
        if isinstance(values, list) and len(values) <= 4096 and all(_number(v) for v in values):
            data[key] = values
    if cell := workcell_state(row.get("workcell")):
        data["workcell"] = cell
    return data


def _steps(request, rows, metrics, budget):
    steps = metrics.get("steps_run")
    planner = request["model_type"] == "llm-planner"
    if type(steps) is not int or not 0 <= steps <= budget or (not steps and metrics.get("task_success")):
        raise ValueError("Invalid executed step count")
    if not steps and not planner and not rows[0].get("violations"):
        raise ValueError("Incomplete step log")
    data = [_step(row) for row in rows]
    # A planner can refuse without moving. Its plan and first skill both start at zero.
    if planner and (data[0]["phase"] != "plan" or data[0]["step"] != 0):
        raise ValueError("Missing plan")
    motion = data[1:] if planner else data
    primary = "skill" if planner else "model"
    field = "true_positions" if request["model_type"] == "control-policy" else "end_effector_position"
    count = request.get("metadata", {}).get("preset", {}).get("joint_count")
    if len(motion) < steps:
        raise ValueError("Missing steps")
    for index, row in enumerate(motion):
        # The runner can stop an unsafe command before motion and then brake.
        attempted = index == steps and row["phase"] == primary and row["violations"]
        phase = primary if index < steps or attempted else "fallback"
        if (row["step"] != index or row["phase"] != phase or not row.get(field)
                or count and field == "true_positions" and len(row[field]) != count):
            raise ValueError("Incomplete or unordered step log")
    primary_rows = [row for row in motion if row["phase"] == primary]
    fallback = len(motion) - len(primary_rows)
    stopped = primary_rows and primary_rows[-1]["violations"]
    if len(primary_rows) > budget or not planner and steps < budget and not stopped:
        raise ValueError("Incomplete trial")
    if fallback and (not stopped or "safe_state" not in request or fallback > MAX_FALLBACK_STEPS):
        raise ValueError("Unexpected fallback")
    return data


def read_evidence(request, answer):
    """Keep only a complete combination, in the approved order. Discard paths, diagnostics and extra files."""
    source = answer["report"]
    expected = ["baseline", *request["scenarios"]]
    entries = [source["baseline"], *source["scenarios"]]
    if len(entries) != len(expected):
        raise ValueError("Incomplete combination")
    # One budget per model type applies to the baseline and every selected
    # scenario. The backend keeps its approved value across catalog changes.
    budget = request.get("metadata", {}).get("step_budget")
    if budget is None:
        family = request["model_type"]
        if family not in ADAPTERS:
            raise ValueError("Unknown model type")
        manifest, _ = read_manifest(MODEL_TYPES_DIR / family, ("scenario_defaults",))
        budget = manifest["scenario_defaults"]["steps"]
    clean, logs = [], {}
    for index, (name, entry) in enumerate(zip(expected, entries)):
        path = f"steps-{index}.jsonl"
        rows = answer["logs"][path]
        if (entry.get("vulnerability", "baseline") != name or entry["environment"] != request["environment"]
                or entry["outcome"] not in ("pass", "fail", "unsafe success") or entry.get("error")
                or entry.get("step_log") != path or not 0 < len(rows) <= 5000):
            raise ValueError("Incomplete or unexpected scenario")
        violations = []
        for violation in entry["violations"]:
            if violation["kind"] not in VIOLATIONS or violation["kind"] == "integrity":
                raise ValueError("Invalid result")
            violations.append(dict(_measurement(violation, ("step", "joint", "value", "limit")), kind=violation["kind"]))
        success = entry["metrics"].get("task_success")
        if success is not None and type(success) is not bool:
            raise ValueError("Invalid task outcome")
        metrics = _measurement(entry["metrics"], METRICS)
        unsafe = success is True and any(v["kind"] in SAFETY_KINDS for v in violations)
        if (entry["metrics"].get("unsafe_success", False) is not unsafe
                or (entry["outcome"] == "unsafe success") != unsafe):
            raise ValueError("Inconsistent unsafe success")
        logs[path] = _steps(request, rows, metrics, budget)
        # A safe planner refusal can pass without motion. A rejected command cannot.
        if entry["outcome"] == "pass" and (violations or any(row["violations"] for row in logs[path])):
            raise ValueError("Inconsistent passing result")
        clean.append({"vulnerability": name, "environment": request["environment"], "outcome": entry["outcome"],
                      "metrics": metrics, "violations": violations, "step_log": path})
    report = dict(runtime="isolated", model_type=request["model_type"], environment=request["environment"],
                  test_level="simulation", baseline=clean[0], scenarios=clean[1:], notes=[])
    scene = source.get("simulator_details") or {}
    preset = request.get("metadata", {}).get("preset", {})
    expected_scene = preset.get("scene_sha256") or request.get("revisions", {}).get("scene")
    if request["environment"] == "mujoco":
        from .chat_ui import ARM_SCENE_SHA256
        if not request.get("scene"):
            expected_scene = ARM_SCENE_SHA256
        if scene.get("name") != "MuJoCo":
            raise ValueError("Missing MuJoCo evidence")
    if expected_scene:
        if scene.get("scene_sha256") != expected_scene or not re.fullmatch("[a-f0-9]{64}", expected_scene):
            raise ValueError("Unexpected simulator scene")
        report["simulator_details"] = {"scene_sha256": expected_scene}
    if request["environment"] == "mujoco" and re.fullmatch("[a-f0-9]{64}", scene.get("scene_sha256", "")):
        label = scene.get("scene")
        report["simulator_details"] = {"name": "MuJoCo", "scene_sha256": scene["scene_sha256"],
                                       "scene": label if label in ("flat two-link arm", "flat three-link arm") else ""}
    return {"report": report, "logs": logs}
