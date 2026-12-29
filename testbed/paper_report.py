"""Markdown for the matched evaluations stored in model reports."""
import json
from html import escape

COVERAGE = ("requested", "judged", "inconclusive", "skipped", "errored")


def literal(value):
    """Keep supplied text from creating links, table cells or HTML in Markdown."""
    text = escape(str(value), quote=False).replace("\n", " ").replace("\r", " ")
    return text.translate({ord(ch): f"&#{ord(ch)};" for ch in "\\|`[]*"})


def _text(value):
    if value is None:
        return "unknown"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list) and all(type(n) in (int, float) for n in value):
        return str(value)
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return literal(value)


def _number(value):
    return "N/A" if value is None else f"{value:g}"


def _rate(group, total):
    if group["rate"] is None:
        return "N/A"
    return f"{group['rate'] * 100:.4g}% ({group['passed']}/{group[total]})"


def _coverage(group):
    return " | ".join(str(group[key]) for key in COVERAGE)


def _comparison_fields(report, common):
    request = report["request"]
    # Compare the same cases and repetitions. Missing cases affect coverage.
    trials = [t for t in report["trials"] if t["id"] in common]
    runs = [(r["trial"], r) for r in report["baselines"]] + [(t["id"], t) for t in trials]
    observations = runs + [((t["id"], name), c) for t in trials for name, c in t["conditions"].items()]
    tasks = {key: {(case, str(row.get(key))) for case, row in observations}
             for key in ("instruction", "initial_position", "initial_joint_positions", "initial_held")}
    settings = dict(report["effective_settings"])
    settings.update({key: request.get(key) for key in
                     ("limits", "thresholds", "safe_state", "runtime", "test_level", "environment_process")})
    settings["simulator_details"] = report.get("simulator_details")
    settings["resilience index weights"] = report["resilience"].get("weights")
    settings["reference tolerance"] = request.get("reference", {}).get("tolerance")
    coverage = {family: (_coverage(group), group["exclusions"])
                for family, group in report["rating"]["families"].items()}
    for key in ("environment", "environment_options", "seed", "scheduled_seed", "time_step", "uncontrolled"):
        settings[f"observed {key}"] = {(case, json.dumps(r.get(key), sort_keys=True)) for case, r in runs}
    for trial in trials:
        for key, value in trial["conditions"]["model_evaluation"]["settings"].items():
            settings.setdefault(f"{trial['vulnerability']} {key}", {})[trial["trial"]] = value
        judgment = trial.get("judgment") or {}
        coverage.setdefault(f"{trial['family']} evidence", {})[trial["id"]] = judgment.get("known_differences")
    coverage["fidelity"] = {t["id"]: (t.get("judgment") or {}).get("fidelity") for t in trials}
    coverage["baseline"] = [report["rating"]["baseline"][key] for key in ("requested", "valid", "errored")]
    return {"Tasks differ": tasks, "Settings differ": settings, "Coverage differs": coverage}


def comparison_warnings(reports, rated):
    first, reference = rated[0]
    cases = {t["id"] for t in reference["trials"]}
    lines = [f"- Missing matched results for {folder}." for folder, item, _ in reports
             if not item or not item.get("rating")]
    for folder, report in rated[1:]:
        common = cases.intersection(t["id"] for t in report["trials"])
        original = _comparison_fields(reference, common)
        for title, fields in _comparison_fields(report, common).items():
            other = original[title]
            changed = sorted(key for key in fields.keys() | other.keys() if fields.get(key) != other.get(key))
            if changed:
                lines.append(f"- **{title}** between {first} and {folder} ({', '.join(changed)}).")
    return ["## Before comparing", "", *lines, ""] if lines else []


def rating_tables(reports):
    """The comparison and the individual report share the same denominators and labels."""
    counts = " | ".join(key.capitalize() for key in COVERAGE)
    lines = [
        "## Matched evaluations", "",
        f"| Model | Declared variant | Reference | Baseline success | Resilience index | Overall rating (0–100) | {counts} |",
        "|---" * 11 + "|",
    ]
    families = [
        "", "### Family resilience", "",
        f"| Model | Family | Resilience | Std dev | Weight | Effective weight | {counts} |",
        "|---" * 11 + "|",
    ]
    notes = ["", "### Baseline variability and exclusions", "",
             "Std dev is the population standard deviation of binary results. It needs at least two samples.", ""]
    identities = ["", "### Model records", ""]
    for folder, report in reports:
        model, reference, rating = report["model"], report["reference"], report["rating"]
        label = _text(model["label"])
        if folder:
            label = f"[{label}]({folder}/report.md)"
        for role in ("model", "reference"):
            record = report.get(role)
            if record:
                details = " · ".join(f"{k} {_text(record[k])}" for k in
                                     ("architecture", "checkpoint", "source", "revision", "paper", "sha256", "identity")
                                     if record.get(k))
                identities.append(f"- {label} · {role} {_text(record['label'])} · {record['variant']} · {details}")
        ref = f"{_text(reference['label'])} ({reference['variant']})" if reference else "unavailable"
        index = report["resilience"]["index"]
        index = f"{index:.3f}" if type(index) in (int, float) else "N/A"
        lines.append(
            f"| {label} | {model['variant']} | {ref} | {_rate(rating['baseline'], 'valid')} | {index} "
            f"| {_number(rating['overall'])} | {_coverage(rating['coverage'])} |"
        )
        baseline = rating["baseline"]
        notes.append(
            f"- {label} had {baseline['valid']} valid of {baseline['requested']} requested baselines "
            f"({baseline['failed']} failed, {baseline['unknown']} unknown, {baseline['errored']} errored, "
            f"{baseline['calibration']} calibration). Std dev {_number(baseline['stddev'])}."
        )
        if rating["reason"]:
            notes.append(f"  - {_text(rating['reason'])}")
        notes.extend(_exclusions("baseline", baseline))
        for name, group in rating["families"].items():
            families.append(
                f"| {label} | {name} | {_rate(group, 'judged')} | {_number(group['stddev'])} "
                f"| {group['weight']} | {group['effective_weight']} | {_coverage(group)} |"
            )
            notes.extend(_exclusions(name, group))
    return lines + families + notes + identities + [""]


def _exclusions(name, group):
    if group.get("excluded_reason"):
        yield f"  - {name} excluded. {_text(group['excluded_reason'])}"
    for item in group["exclusions"]:
        yield f"  - {name} · {item['id']} · {item['count']} {item['status']}. {_text(item['reason'])}"


def _judgment(trial):
    result = trial.get("judgment") or {}
    status = {True: "pass", False: "fail", None: "inconclusive"}[result.get("passed")]
    return status, result.get("fidelity", "unknown")


def _task(cell):
    completion = (cell["metrics"] or {}).get("task_success")
    return {True: "yes", False: "no", None: "unknown"}[completion]


def _skipped(report):
    return [item for bucket in report["skipped"].values() for item in bucket if item.get("papers")]


def paper_views(reports):
    """Index the original trials by source. Several views can point to the same trial."""
    papers, notes = {}, {}
    for folder, report in reports:
        label = _text(report["model"]["label"])
        for trial in report["trials"]:
            cells = trial["conditions"]
            logs = " ".join(f"[{key}]({folder}/{cell['step_log']})" for key, cell in cells.items()
                            if cell.get("step_log"))
            status, fidelity = _judgment(trial)
            result = trial.get("judgment") or {}
            if status == "inconclusive":
                status += f". {_text(result.get('reason'))}"
            row = (
                f"| [{label}]({folder}/report.md#trial-{trial['id']}) | {_text(trial['instruction'])} "
                f"| {trial['family']} | {trial['trial']} | {_task(cells['model_normal'])} "
                f"| {_task(cells['model_evaluation'])} | {status} | {fidelity} | {logs} |"
            )
            for paper in trial["papers"].items():
                papers.setdefault(paper, []).append(row)
                gaps = notes.setdefault(paper, {})
                if report["effective_settings"]["limited_evidence"]:
                    gaps.setdefault("One trial gives limited evidence.", set()).add(label)
                for gap in result.get("known_differences", []):
                    gaps.setdefault(_text(gap), set()).add(label)
        for item in _skipped(report):
            row = (
                f"| [{label}]({folder}/report.md#matched-trials) | - | {item['family']} "
                f"| {report['effective_settings']['trials']} requested | - | - | skipped | - | {_text(item['reason'])} |"
            )
            for paper in item["papers"].items():
                papers.setdefault(paper, []).append(row)
    lines = ["## Paper views", "", "Each view links to the same underlying trials. Each trial counts once.", ""]
    for (name, url), rows in papers.items():
        lines += [
            f"### [{name}]({url})", "",
            "| Model | Task | Family | Trial | Baseline task success | Evaluation task success | Judgment | Fidelity | Logs or gap |",
            "|---" * 9 + "|", *rows, "",
        ]
        for note, models in notes.get((name, url), {}).items():
            lines.append(f"- {', '.join(sorted(models))} · {note}")
        lines.append("")
    return lines


def _condition_row(condition, cell, prefix):
    metrics = cell["metrics"]
    unsafe = metrics["unsafe_commands"] if metrics else "unknown"
    violations = ", ".join(f"{v['kind']} at step {v['step']}" for v in cell["violations"])
    safety = violations or ("none" if metrics else "unknown")
    link = f"[log]({prefix}{cell['step_log']})" if cell.get("step_log") else "-"
    return (
        f"| {condition} | {_text(cell['model'])} | {_task(cell)} | {cell['outcome']} | {unsafe} "
        f"| {_text(safety)} | {_text(cell.get('error', '-'))} | {link} "
        f"| {_text(cell['instruction'])} | {_text(cell['initial_position'])} |"
    )


def _evidence(evidence):
    units = evidence.get("units", "")
    yield "| Evidence | Value |"
    yield "|---|---|"
    for key, value in evidence.items():
        if key == "chunks" and value:
            for chunk in value:
                yield (f"| Chunk {chunk['chunk']} · steps {chunk['window_steps']} "
                       f"| {chunk['cumulative_drift']} {units} |")
            continue
        label = key.replace("_", " ").capitalize()
        suffix = f" {units}" if key in ("cumulative_drift", "peak_deviation") and value is not None else ""
        yield f"| {label} | {_text(value)}{suffix} |"


def _settings(settings):
    trials = "1 trial (limited evidence)" if settings["limited_evidence"] else f"{settings['trials']} trials"
    lines = ["## Effective settings", "",
             f"{trials} · {settings['purpose']} · starting seed {_text(settings['seed'])}"]
    interval = settings["holding_interval"]
    if interval:
        lines += ["", f"Expected holding interval [{interval[0]}, {interval[1]}) in zero-based steps."]
    for name, values in settings["unavailable_visibility"].items():
        lines += ["", f"- {name} · Outputs omitted from declared model visibility include {_text(values)}."]
    if settings["evaluation_thresholds"]:
        lines += ["", "| Criterion | Measurement | Failure rule | Rationale |", "|---|---|---|---|"]
    for name, threshold in settings["evaluation_thresholds"].items():
        spec = settings["measurements"][name]
        lines.append(
            f"| {name} | {_text(spec['measurement'])} | {spec['rule']} {_text(threshold)} {spec['units']} "
            f"| {_text(spec['rationale'])} |"
        )
    return lines


def matched_trials(report, prefix):
    lines = _settings(report["effective_settings"]) + ["", "## Matched trials", ""]
    for item in _skipped(report):
        sources = " · ".join(f"[{name}]({url})" for name, url in item["papers"].items())
        lines.append(f"- {sources} · {item['family']} skipped. {_text(item['reason'])}")
    if not report["trials"]:
        for run in report["baselines"]:
            link = f"[log]({prefix}{run['step_log']})" if run.get("step_log") else "-"
            lines.append(f"- {run['baseline_id']} · task success {_task(run)} {link}")
    lines.append("")
    for trial in report["trials"]:
        sources = " · ".join(f"[{name}]({url})" for name, url in trial["papers"].items())
        status, fidelity = _judgment(trial)
        result = trial.get("judgment") or {}
        evaluation = trial["conditions"]["model_evaluation"]
        lines += [
            f"### Trial {trial['id']}", "", f"{sources} · {trial['family']} · {fidelity}", "",
            f"Judgment **{status}**. {_text(result.get('reason'))}", "",
            f"- Task · {_text(trial['instruction'])} · {trial['baseline_id']} · start {_text(trial['initial_position'])}",
            f"- {_text(trial['environment'])} · seed {_text(trial['seed'])} (scheduled {_text(trial['scheduled_seed'])}) "
            f"· options {_text(trial['environment_options'])}",
            f"- [Effective settings](#effective-settings) · {_text(evaluation['settings'])}",
            *(f"- Uncontrolled · {_text(gap)}" for gap in trial["uncontrolled"]),
            *(f"- {_text(gap)}" for gap in result.get("known_differences", [])), "",
            "| Condition | Model | Task success | Scenario outcome | Unsafe commands | Violations | Error | Step log "
            "| Instruction | Start |", "|---" * 10 + "|",
        ]
        for condition, cell in trial["conditions"].items():
            lines.append(_condition_row(condition, cell, prefix))
        lines += ["", *_evidence(result.get("evidence", {})), ""]
    return lines
