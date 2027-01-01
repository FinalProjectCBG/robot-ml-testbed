"""Serve the approved run's measured results without exposing operator paths."""
import json

from .report_view import GRIPPER_SCENE_SHA256, _angles, _arm_logs, _arm_motion, _gripper_motion, _records, summarize


LONG_ARM_SHA256 = "2299bef0ae13b1c05fc6e284449c8343c716625cb65c3c46c0481411a523727f"


def entries(summary):
    return [summary["baseline"], *summary["scenarios"]]


def results(report, model, proposal, url):
    summary = summarize(report)
    for key in ("identity", "runtime_details", "remote_files"):
        summary.pop(key, None)
    for index, entry in enumerate(entries(summary)):
        if entry.get("error"):
            entry["error"] = "The test could not finish. Ask the operator to check the worker logs."
        if entry.get("step_log"):
            entry["log_url"] = url + "/log-" + str(index)
    if summary["runtime"] == "ssh":
        model = dict(model, sha256=summary["sha256"])
        # A worker's notes include absolute paths, remote job details and command output.
        summary["notes"] = []
        if summary["verified"] is False:
            summary["model_warning"] = "The job could not verify this version against the previous model."
    summary["model"] = model
    selection = proposal.request["metadata"].get("scenario_selection")
    if selection:
        for key in ("selectors", "attack_types", "counts", "assumptions", "excluded"):
            summary[key] = selection[key]
        for short, full in zip(summary["scenarios"], report["scenarios"]):
            if "match" in full:
                short["match"] = full["match"]
    if "reference" in proposal.request:
        summary["reference"] = proposal.request["metadata"]["reference"]
        for short, full in zip(summary["scenarios"], report["scenarios"]):
            deviation = (full.get("metrics") or {}).get("reference_max_deviation")
            if deviation is not None:
                short["reference_max_deviation"] = deviation
    summary["preset"] = proposal.request["metadata"]["preset"]
    summary["task"] = proposal.request["metadata"].get("task_definition")
    result = dict(status="complete", report=summary, report_url=url + "/report")
    arm = _arm_logs(report)
    scene = report.get("simulator_details") or {}
    # Keep the approved label. Only the validated hash may cross from the simulator's declaration.
    if "scene_sha256" in scene:
        summary["scene_sha256"] = scene["scene_sha256"]
    if (summary["runtime"] == "isolated" and scene.get("name") == "MuJoCo"
            and summary["preset"].get("scene_sha256") == scene.get("scene_sha256") == LONG_ARM_SHA256):
        arm = {"long-arm": {"target": [1.0, -0.5], "link_lengths": [0.45, 0.45]}}
    if arm or (scene.get("name") == "MuJoCo" and scene.get("scene_sha256") == GRIPPER_SCENE_SHA256):
        result["replay_url"] = url + "/replay"
        if arm:
            options = proposal.request["environment_options"][summary["preset"]["simulator"]]
            layout = next(iter(arm.values()))
            result["link_lengths"] = layout["link_lengths"]
            target = options.get("target", layout["target"])
            result["target"] = proposal.request.get("task", {}).get("goal", target)
    return result


def replay(folder, child):
    traces = {}
    for entry in entries(child["report"]):
        if isinstance(folder, dict):
            records = folder.get(entry.get("step_log"), [])
        else:
            path = log_file(folder, entry)
            records = _records(path, complete=True) if path else []
        if not records:
            continue
        if "target" in child:
            if not all(_angles(row.get("true_positions")) and _angles(row.get("perceived_positions", []))
                       for row in records):
                continue
            motion = _arm_motion(records, child["target"], child["link_lengths"])
        else:
            motion = _gripper_motion(records)
        if motion:
            traces[entry["step_log"]] = motion
    return traces


def readable(summary):
    model, task = summary["model"], summary["task"]
    runtime = "isolated" if summary.get("runtime") == "isolated" else model.get("machine", "local")
    pin = model.get("manifest")
    version = f'{pin["repository"]} · {pin["checkpoint"]} · Revision {pin["revision"]}' if pin else model["sha256"]
    family = summary["model_type"]
    lines = [model["name"], f"{family} · {runtime}" if "runtime" in summary else family, version,
             f'{summary["preset"]["simulator"]} · {summary["preset"]["label"]}',
             f'{task["label"]} · {task["instruction"]}' if task else "Simulator task", ""]
    preset = summary["preset"]
    if "joint_names" in preset:
        lines.append("Joints · " + ", ".join(preset["joint_names"]))
        if "joint_target" in preset and (not task or task["success"]["kind"] == "simulator"):
            lines.append("Simulator target · " + ", ".join(map(str, preset["joint_target"])) + " rad")
    if task and task["success"]["kind"] == "joint-goal":
        rule = task["success"]
        goal = ", ".join(map(str, rule["goal"]))
        lines.append(f'Joint goal {goal} rad within {rule["tolerance"]} rad')
    if "reference" in summary:
        ref = summary["reference"]
        version = ref["manifest"]["revision"] if "manifest" in ref else ref["sha256"]
        lines.append(f'Clean reference · {ref["name"]} · {version} · Tolerance {ref["tolerance"]}')
    if "scene_sha256" in summary:
        lines.append(f'Scene SHA-256 declared by the simulator · {summary["scene_sha256"]}')
    if summary.get("model_warning"):
        lines.append(summary["model_warning"])
    if "selectors" in summary:
        names = summary["selectors"]["attacks"]
        requested = [names] if isinstance(names, str) else list(names)
        requested.extend(f"{name} ({key})" for key, name in summary["attack_types"].items())
        lines.append("Requested · " + ", ".join(requested))
        lines.extend(summary["assumptions"])
        lines.extend(f"Excluded · {name} · {why}" for name, why in summary["excluded"].items())
    for entry in entries(summary):
        success = {True: "met", False: "missed", None: "unavailable"}[entry["task_success"]]
        lines.append(f'{entry["vulnerability"]} · {entry["outcome"]} · Task {success}')
        if match := entry.get("match"):
            groups = [f"{name} ({key})" for key, name in match["attack_types"].items()]
            lines.append(" · ".join([match["kind"].title(), *groups, "SHA-256 " + match["digest"]]))
        if "reference_max_deviation" in entry:
            lines.append(f'Maximum reference deviation · {entry["reference_max_deviation"]}')
        if entry["error"]:
            lines.append(entry["error"])
        if entry["violations"]:
            lines.append("Violations · " + ", ".join(entry["violations"]))
    return ("\n".join(lines) + "\n").encode()


def log_file(folder, entry):
    if not entry.get("step_log"):
        return None
    path = folder / entry["step_log"]
    if path.resolve() == path.absolute() and folder.absolute() in path.absolute().parents and path.is_file():
        return path
    return None


def serve(handler, folder, child):
    """Only links created from a completed report are addressable."""
    kind = "text/plain; charset=utf-8"
    if child.get("replay_url") == handler.path:
        return handler.send(200, replay(folder, child))
    if child.get("report_url") == handler.path:
        return handler.send(200, readable(child["report"]), kind=kind)
    for entry in entries(child["report"]):
        if entry.get("log_url") == handler.path:
            if isinstance(folder, dict):
                rows = folder[entry["step_log"]]
                return handler.send(200, "".join(json.dumps(row) + "\n" for row in rows).encode(), kind=kind)
            path = log_file(folder, entry)
            if path:
                return handler.send(200, path.read_bytes(), kind=kind)
    return handler.error(404, "No such result.")
