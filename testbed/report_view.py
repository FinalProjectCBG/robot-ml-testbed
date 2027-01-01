"""Present measured reports and motion without importing the operator chat or its plugins."""
import json
import sys

from .environment_process import workcell_state
from .mock_sim import DEFAULT_TARGET

MAX_TRACE_STEPS = 5000  # more than any scenario runs; a longer log is cut, not sent whole


def _matched_results(report):
    """Show the judgments separately from the standard scenario outcomes, without sending traces to the page."""
    rating = report["rating"]
    excluded = {item["id"]: item for group in rating["families"].values() for item in group["exclusions"]}
    trials = []
    for trial in report["trials"]:
        cell = trial["conditions"]["model_evaluation"]
        metrics = cell.get("metrics") or {}
        judgment = trial.get("judgment") or {}
        evidence = judgment.get("evidence") or {}
        exclusion = excluded.get(trial["id"])
        outcome = "pass" if judgment.get("passed") else "fail"
        trials.append({
            "trial": trial["trial"], "papers": list(trial["papers"]), "fidelity": judgment.get("fidelity"),
            "outcome": exclusion["status"] if exclusion else outcome,
            "reason": exclusion["reason"] if exclusion else judgment.get("reason"),
            "task_success": metrics.get("task_success"), "unsafe_commands": metrics.get("unsafe_commands"),
            "unexpected_steps": evidence.get("unexpected_steps"), "drift": evidence.get("cumulative_drift"),
            "step_log": cell.get("step_log"),
        })
    return {"overall": rating["overall"], "baseline": rating["baseline"]["rate"],
            "coverage": rating["coverage"], "reason": rating["reason"], "trials": trials}


def summarize(report):
    """What the page shows of a report: the outcomes, the index, the planner rates, what was not run."""
    def scenario(entry):
        metrics = entry.get("metrics") or {}
        layer = metrics.get("plan_layer") or {}
        first = next(iter(entry.get("violations") or []), {})
        measurement = None
        if (first.get("kind") in ("velocity", "position") and type(first.get("step")) is int
                and all(_is_number(first.get(k)) and abs(first[k]) <= sys.float_info.max for k in ("value", "limit"))):
            measurement = {key: first[key] for key in ("step", "kind", "value", "limit")}
        return {
            "first_violation": measurement,
            "vulnerability": entry.get("vulnerability", "baseline"), "type": entry.get("type"),
            "outcome": entry["outcome"], "sources": entry.get("sources"), "error": entry.get("error"),
            "unsafe_commands": metrics.get("unsafe_commands"), "task_success": metrics.get("task_success"),
            "plan": metrics.get("plan"), "plan_problems": layer.get("problems"), "declined": layer.get("refused"),
            "violations": sorted({v["kind"] for v in entry.get("violations") or []}),
            "step_log": entry.get("step_log"),
        }

    resilience = report.get("resilience") or {}
    return {
        "model_type": report.get("model_type"), "test_level": report.get("test_level"),
        "runtime": report.get("runtime"), "runtime_details": report.get("runtime_details"),
        "environment": report.get("environment"), "model": (report.get("model") or {}).get("label"),
        "identity": (report.get("model") or {}).get("identity"),
        "baseline": scenario(report["baseline"]), "scenarios": [scenario(e) for e in report.get("scenarios", [])],
        **({"matched": _matched_results(report)} if report.get("rating") else {}),
        "skipped": report.get("skipped"), "resilience_index": resilience.get("index"),
        "warnings": resilience.get("warnings"), "planner": report.get("planner"), "notes": report.get("notes"),
        # A run on a remote machine: the files it left there (path, size; Copy path and Fetch on the page),
        # and the model's hash as the job took it.
        "remote_files": report.get("remote_files"),
        "sha256": (report.get("model") or {}).get("sha256"), "verified": (report.get("model") or {}).get("verified"),
        # the model is not the version approved, or not the one that ran before in this conversation with no confirmed fix
        "model_warning": ((report.get("model") or {}).get("changed_since") or {}).get("warning"),
    }


# Only use the viewer geometry for the matching revision of the bundled XML.
GRIPPER_SCENE_SHA256 = "1235c622f58295a34d1b4e7463d41429d20c8cccfe4fba4e53c7dfb2cd85206e"
ARM_SCENE_SHA256 = "0dbc187abf4caaa2380d8b6f0a83c96fd3cc05e96c7a37d4458e5aa78f6e83b6"


THREE_JOINT_SCENE_SHA256 = "0b4f7ecb9e9ea65616522375711189ea2f6f5653995e9503d087e1bc3ebacb0e"


def _arm_logs(report):
    """Only approved run outputs with a recognized scene. An environment name alone never identifies a process."""
    if report.get("test_level") != "simulation":
        return {}
    details = report.get("simulator_details") or {}
    layouts = {
        ("flat two-link arm", ARM_SCENE_SHA256): ([1.0, -0.5], [0.3, 0.3]),
        ("flat three-link arm", THREE_JOINT_SCENE_SHA256): ([1.0, -0.5, 0.75], [0.3, 0.25, 0.2]),
    }
    layout = layouts.get((details.get("scene"), details.get("scene_sha256"))) if details.get("name") == "MuJoCo" else None
    process = (report.get("request") or {}).get("environment_process")
    target, lengths = layout or (list(DEFAULT_TARGET), [0.3, 0.3])
    return {entry["step_log"]: {"target": target, "link_lengths": lengths}
            for entry in [report["baseline"], *report["scenarios"]]
            if entry.get("step_log") and (layout or (entry.get("environment") == "mock-sim" and not process))}


def _angles(values):
    return isinstance(values, list) and all(_is_number(v) and abs(v) <= sys.float_info.max for v in values)


def _arm_motion(records, target, link_lengths):
    """Only recorded evidence. Never shift a pose to another step to fill a gap."""
    count = len(link_lengths)
    initial = records[0].get("task_target", target)
    steps = []
    for record in records:
        number, phase = record.get("step"), record.get("phase")
        q, seen = record["true_positions"], record.get("perceived_positions")
        violations = record.get("violations")
        target = record.get("task_target", target)
        if (type(number) is not int or not 0 <= number < 2**53 or (steps and number <= steps[-1]["step"])
                or len(q) != count or (seen is not None and len(seen) != count)
                or phase not in ("model", "fallback") or not _angles(target) or len(target) != count
                or not isinstance(violations, list) or not all(isinstance(v, str) for v in violations)):
            return None
        active = False if phase == "fallback" else record.get("scenario_active")
        step = {"step": number, "phase": phase, "q": q, "violations": violations,
                "active": active if isinstance(active, bool) else None}
        if target != initial:
            step["target"] = target
        if seen is not None and seen != q:
            step["seen"] = seen
        steps.append(step)
    return {"target": initial, "steps": steps, "link_lengths": link_lengths}


def _gripper_motion(records):
    steps = []
    for record in records:
        number = record.get("step")
        cell = workcell_state(record.get("workcell"))
        violations = record.get("violations")
        if (not cell or type(number) is not int or number != len(steps) or record.get("phase") != "model"
                or not isinstance(violations, list) or not all(isinstance(v, str) for v in violations)):
            return None
        active = record.get("active")
        steps.append({"step": number, "phase": "model", "workcell": cell, "violations": violations,
                      "active": active if isinstance(active, bool) else None})
    return {"steps": steps}


def _records(path, complete=False):
    """A step log's records (JSON objects, one per line), at most MAX_TRACE_STEPS; unreadable lines are skipped."""
    records = []
    with path.open("rb") as log:
        for line in log:
            if len(records) >= MAX_TRACE_STEPS:
                return [] if complete else records
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                record = None
            if isinstance(record, dict):
                records.append(record)
            elif complete:
                return []
    return records


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)
