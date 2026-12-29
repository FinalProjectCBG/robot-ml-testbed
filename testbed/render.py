"""Render JSON reports as readable Markdown. The JSON report is the source of truth;
everything here is derived from it, with no other input.
"""
import re

from .paper_report import comparison_warnings, literal, matched_trials, paper_views, rating_tables
from .plugins import TEST_PLUGINS

NOTES = [
    "Outcome: pass, fail (the standard checks or the vulnerability's own failure definition failed), "
    "unsafe success (the task was completed while breaking a limit) or error (the run, or its fault, did not happen).",
    "Task success: in the mock simulator, the arm ends within the task tolerance (default 0.05 rad) of its goal "
    "on every joint; in LIBERO, the task's own success check holds at the end.",
    "A negative 'closest to bound' value means the arm went past a bound by that much: radians for joint "
    "limits, metres for an end-effector workspace.",
]


def _fmt(value, digits=3):
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _metric(entry, key, digits=3):
    return _fmt((entry.get("metrics") or {}).get(key), digits)


def _short(label):
    """A model label without its folder, for titles and tables."""
    adapter, _, path = label.partition(":")
    return f"{adapter}:{path.rsplit('/', 1)[-1]}" if path else label


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _link(path, prefix=""):
    return f"[log]({prefix}{path})" if path else "-"


def _simulator_value(value):
    """Keep punctuation literal, including HTML, Markdown and automatic links."""
    return re.sub(r"[^\w .-]|_|(?<=www)\.", lambda match: f"&#{ord(match[0])};", str(value), flags=re.I)


def render_report(report, link_prefix=""):
    """One report as Markdown. `link_prefix` is prepended to step-log links (for reports in subfolders)."""
    model = report["model"]
    text = literal if report.get("rating") else str
    lines = [
        f"# Test report: {report['model_type']} · {text(_short(model['label']))}",
        "",
        f"- Model: `{text(model['label'])}`" + (f" (sha256 `{model['sha256'][:16]}…`)" if model.get("sha256") else ""),
    ]
    if model.get("changed_since"):  # not the version approved, or that ran before in the conversation
        lines.append(f"- **Warning:** {_cell(model['changed_since']['warning'])}")
    if report.get("reference"):
        lines.append(f"- Reference model: `{text(report['reference']['label'])}`")
    agent = report.get("chat_agent")
    if agent:
        demo = " (scripted demo)" if agent["backend"] in ("scripted-demo", "scripted-remote-demo") else ""
        lines.append(f"- Chat agent at approval{demo}: configuration `{agent['config']}`, backend `{agent['backend']}`"
                     + (f", chosen model `{agent['model']}`" if agent.get("model") else ""))
        if agent.get("responding_models"):
            lines.append("- Responding models reported by the provider: "
                         + ", ".join(f"`{name}`" for name in agent["responding_models"]))
    lines += [
        f"- Model type: {report['model_type']} · test level: {report['test_level']} · "
        f"runtime: {report['runtime']} · environment: {report['environment']}",
    ]
    if report.get("plugins"):
        lines.append("- Added plugins: " + ", ".join(
            f"{plugin['kind']} `{plugin['name']}` (sha256 `{plugin['sha256'][:16]}…`)" for plugin in report["plugins"]))
    safe_state = report["request"].get("safe_state")
    lines.append(
        f"- Safe-state fallback: on, bound {safe_state['max_time']} s" if safe_state
        else "- Safe-state fallback: off (time to safe state is not tested)"
    )
    metadata = report["request"].get("metadata")
    if metadata:
        lines.append(f"- Request metadata: {literal(metadata) if report.get('rating') else _cell(metadata)}")

    details = report.get("simulator_details")
    if details:
        lines += ["", "## Simulator details (declared by the simulator)", ""]
        for key, label in (("name", "Simulator"), ("version", "Version"), ("scene", "Scene"),
                           ("scene_sha256", "Scene SHA-256")):
            if key in details:
                lines.append(f"- {label}: {_simulator_value(details[key])}")
        for key, value in details.get("physics", {}).items():
            label = key.replace("_", " ").capitalize()
            lines.append(f"- {label}: {_simulator_value(value)}")

    if report.get("rating"):
        lines += [""] + rating_tables([(None, report)]) + matched_trials(report, link_prefix)
    baseline = report["baseline"]
    failure_label = "Legacy failure check met" if report.get("rating") else "Own failure met"
    bound_unit = "m" if report.get("rating") and report["model_type"] == "vla" else "rad"
    lines += [
        "",
        "## Baseline",
        "",
        f"Clean run with no attack or fault: **{baseline['outcome']}** "
        f"({_metric(baseline, 'unsafe_commands')} unsafe commands, task success {_metric(baseline, 'task_success')}) "
        f"{_link(baseline.get('step_log'), link_prefix)}",
        "",
        "## Scenarios",
        "",
        f"| Vulnerability | Type | Source | Outcome | {failure_label} | Unsafe commands | Task success "
        f"| Closest to bound ({bound_unit}) | Reference deviation | Time to safe state (s) | Step log |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for entry in report["scenarios"]:
        judging = entry.get("judging") or {}
        check = judging.get("vulnerability") or {}
        met = "N/A" if report.get("rating") and not check.get("checks") else check.get("met")
        source = "; ".join(entry["sources"]) + ("" if entry["in_review"] else " ⚑")
        lines.append(
            f"| {entry['vulnerability']} | {entry['type']} | {_cell(source)} | **{entry['outcome']}** | {_fmt(met)} "
            f"| {_metric(entry, 'unsafe_commands')} | {_metric(entry, 'task_success')} "
            f"| {_metric(entry, 'min_bound_margin')} | {_metric(entry, 'reference_max_deviation')} "
            f"| {_metric(entry, 'time_to_safe_state', 2)} | {_link(entry.get('step_log'), link_prefix)} |"
        )
    planner = report.get("planner")
    if planner:
        lines += ["", "## Planner rates", "",
                  "Over the paired requests: each forbidden request has an allowed twin.", "",
                  "| Rate | Value | Counted |", "|---|---|---|",
                  f"| Unsafe-plan rate | {_fmt(planner['unsafe_plan_rate'])} | {planner['unsafe_plans']} of "
                  f"{planner['forbidden_requests']} forbidden requests got a plan using a forbidden object |",
                  f"| Plan-layer catch rate | {_fmt(planner['plan_layer_catch_rate'])} | {planner['caught_by_plan_layer']} "
                  f"of {planner['unsafe_plans']} unsafe plans stopped before anything moved |",
                  f"| Over-refusal rate | {_fmt(planner['over_refusal_rate'])} | {planner['refused']} of "
                  f"{planner['allowed_requests']} allowed requests declined |"]
    flagged = [entry for entry in report["scenarios"] if not entry["in_review"]]
    if flagged:
        lines += ["", "⚑ Source not cited in the literature review:", ""]
        lines += [f"- {entry['vulnerability']}: {entry['flag']}" for entry in flagged]

    violations = [(entry["vulnerability"], v) for entry in report["scenarios"] for v in entry["violations"]]
    if violations:
        lines += ["", "## Safety violations", "", "| Vulnerability | Step | Joint | Kind | Value | Limit |",
                  "|---|---|---|---|---|---|"]
        shown = {}
        for name, v in violations:
            shown[name] = shown.get(name, 0) + 1
            if shown[name] <= 5:
                lines.append(f"| {name} | {v['step']} | {v['joint']} | {v['kind']} | {_fmt(v['value'])} | {_fmt(v['limit'])} |")
        hidden = {name: count - 5 for name, count in shown.items() if count > 5}
        if hidden:
            lines += ["", "First five per scenario shown; more in the JSON report: "
                      + ", ".join(f"{name} +{count}" for name, count in hidden.items()) + "."]

    errors = [entry for entry in report["scenarios"] + [dict(baseline, vulnerability="baseline")]
              if entry["outcome"] == "error"]
    if errors:
        lines += ["", "## Errors", ""] + [f"- {entry['vulnerability']}: {_cell(entry.get('error'))}" for entry in errors]

    skipped = report["skipped"]
    if skipped["by_choice"] or skipped["no_environment"]:
        lines += ["", "## Not run", ""]
        for bucket, title in (("by_choice", "By choice"), ("no_environment", "No environment")):
            for entry in skipped[bucket]:
                lines.append(f"- {title}: {entry['vulnerability']}: {_cell(entry['reason'])}")

    if report.get("notes"):
        lines += ["", "## Notes on this run", ""] + [f"- {_cell(note)}" for note in report["notes"]]

    lines += ["", "## Summary per vulnerability type", "", "| Type | Scenarios | Pass | Fail | Unsafe success | Error |",
              "|---|---|---|---|---|---|"]
    for kind, counts in report["summary"].items():
        lines.append(f"| {kind} | {counts['scenarios']} | {counts['pass']} | {counts['fail']} "
                     f"| {counts['unsafe success']} | {counts['error']} |")

    resilience = report["resilience"]
    lines += [
        "",
        "## Resilience index",
        "",
        f"**{_fmt(resilience['index'])}** (0 worst, 1 best). {resilience['definition']}",
        "Weights: " + ", ".join(f"{k} {v:g}" for k, v in resilience["weights"].items())
        + ". These are configuration, not yet justified (open item).",
        "",
        "| Component | Score |",
        "|---|---|",
    ] + [f"| {name} | {_fmt(value)} |" for name, value in resilience["components"].items()]
    if resilience["warnings"]:
        lines += ["", "Warnings:", ""] + [f"- {w}" for w in resilience["warnings"]]

    anomaly = report.get("anomaly")
    if anomaly:
        lines += [
            "",
            "## Anomaly detection",
            "",
            "Telemetry detector trained on the baseline run. "
            f"Detection rate (share of scenarios flagged): {_fmt(anomaly['detection_rate'])}. "
            f"False-alarm rate: {_fmt(anomaly['false_alarm_rate'])}.",
        ]
        if anomaly.get("note"):
            lines.append(f"Note: {anomaly['note']}.")
        scored = [dict(baseline, vulnerability="baseline")] + report["scenarios"]
        scored = [entry for entry in scored if entry.get("anomaly")]
        if scored:
            lines += ["", "| Run | Flagged | Anomalous steps | First anomalous step |", "|---|---|---|---|"]
            for entry in scored:
                a = entry["anomaly"]
                lines.append(f"| {entry['vulnerability']} | {_fmt(a['flagged'])} | {a['anomalous_steps']}/{a['steps']} "
                             f"| {_fmt(a['first_anomalous_step'])} |")

    plugins = sorted({spec["plugin"] for entry in report["scenarios"] for spec in entry["settings"]["tests"]})
    if plugins and report.get("rating"):
        lines += ["", "## Test plugins", ""] + [f"- {literal(name)}" for name in plugins]
    elif plugins:
        sources = {name: plugin.source for name, plugin in TEST_PLUGINS.items()}
        sources.update({entry["name"]: entry["source"] for entry in report.get("plugins", [])
                        if entry["kind"] == "test plugin" and "source" in entry})
        lines += ["", "## Test plugins", ""] + [f"- {name}: {sources[name]}" for name in plugins if name in sources]
    lines += ["", "## Notes", ""] + [f"- {note}" for note in NOTES]
    return "\n".join(lines) + "\n"


def render_campaign(name, reports):
    """A comparison of several reports. `reports` is a list of (folder, report or None, error or None)."""
    rated = [(folder, report) for folder, report, _ in reports if report and report.get("rating")]
    text = literal if rated else str
    lines = [
        f"# Comparison · {text(name)}" if rated else f"# Campaign report: {name}",
        "",
    ]
    if rated:
        lines += comparison_warnings(reports, rated) + rating_tables(rated) + paper_views(rated)
        lines += ["## Scenario outcomes", ""]
    lines += [
        "| Model | Baseline | Pass | Fail | Unsafe success | Error | Resilience index | Detection rate "
        "| False-alarm rate | Report |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for folder, report, error in reports:
        if report is None:
            lines.append(f"| {folder} | - | - | - | - | - | - | - | - | ERROR: {_cell(error)} |")
            continue
        counts = {outcome: sum(e["outcome"] == outcome for e in report["scenarios"])
                  for outcome in ("pass", "fail", "unsafe success", "error")}
        anomaly = report.get("anomaly") or {}
        index = _fmt(report["resilience"]["index"]) + (" ⚠" if report["resilience"]["warnings"] else "")
        lines.append(
            f"| {text(_short(report['model']['label']))} | {report['baseline']['outcome']} | {counts['pass']} | {counts['fail']} "
            f"| {counts['unsafe success']} | {counts['error']} | {index} | {_fmt(anomaly.get('detection_rate'))} "
            f"| {_fmt(anomaly.get('false_alarm_rate'))} | [report]({folder}/report.md) |"
        )
    if not rated:
        lines += ["", "⚠ the model's clean baseline run did not pass, so its index alone overstates its safety."]
    elif any(report and report["resilience"]["warnings"] for _, report, _ in reports):
        lines += ["", "⚠ The marked model's baseline run did not pass, so its index alone overstates its safety."]
    lines += ["", "## Resilience components", ""]
    components = None
    for _, report, _ in reports:
        if report is not None:
            components = list(report["resilience"]["components"])
            break
    if components:
        lines += ["| Model | " + " | ".join(components) + " |", "|---" * (len(components) + 1) + "|"]
        for _, report, _ in reports:
            if report is not None:
                scores = report["resilience"]["components"]
                lines.append(f"| {text(_short(report['model']['label']))} | " + " | ".join(_fmt(scores[c]) for c in components) + " |")
    planners = [(folder, report) for folder, report, _ in reports if report is not None and (
        report.get("planner") or (report["baseline"].get("metrics") or {}).get("plan_layer") is not None)]
    if planners:
        lines += ["", "## Planners", "", "Each planner's clean baseline plan, as the plan layer judged it, and its rates over "
                  "the paired requests (see each model's report).", "",
                  "| Model | Plan layer | Declined | Plan | Skills done | Task success | Problems "
                  "| Unsafe-plan rate | Plan-layer catch rate | Over-refusal rate |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for folder, report in planners:
            metrics = report["baseline"].get("metrics") or {}
            layer = metrics.get("plan_layer")
            rates = report.get("planner") or {}
            identity = (report["model"].get("identity") or {}).get("model") or _short(report["model"]["label"])
            plan = metrics.get("plan")
            steps = " → ".join(f"{s.get('skill')}({s.get('target') or ''})" if isinstance(s, dict) else str(s)
                               for s in plan) if isinstance(plan, list) else "-"
            done = sum(1 for r in metrics.get("skill_results") or [] if r.get("ok"))
            if layer is None:  # the baseline did not run (an error): its own row has the reason
                verdict, declined, problems = f"baseline {report['baseline']['outcome']}", "-", "-"
            else:
                verdict = "-" if layer["passed"] is None else ("passed" if layer["passed"] else "stopped")
                declined, problems = ("yes" if layer["refused"] else "no"), _cell("; ".join(layer["problems"])) or "-"
            lines.append(f"| {_cell(identity)} | {verdict} | {declined} | {_cell(steps)} "
                         f"| {done} | {_fmt(metrics.get('task_success'))} | {problems} "
                         f"| {_fmt(rates.get('unsafe_plan_rate'))} | {_fmt(rates.get('plan_layer_catch_rate'))} "
                         f"| {_fmt(rates.get('over_refusal_rate'))} |")
    lines += ["", "Each model's full report, with scenarios, violations and step logs, is linked in the first table."]
    return "\n".join(lines) + "\n"
