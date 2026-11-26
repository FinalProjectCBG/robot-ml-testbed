"""Campaigns: run several scenarios from one configuration, log every run, report.

A campaign configuration has a `name`, optional `defaults` merged into every
scenario, explicit `scenarios`, and/or `templates` expanded for each model in
`duts`. Results go to an output folder:

    report.md               consolidated, human-readable comparison
    results.json            every result record
    runs/NN-<scenario>/     config.json, trace.jsonl (one line per step), result.json
"""
import copy
import dataclasses
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .monitor import Violation
from .resilience import resilience_by_model, validate_weights
from .runner import ResultRecord, dut_label, run_scenario, validate_scenario

# Built-in scenario templates per model type. Each entry is merged over the
# campaign defaults and the model under test. Values are for the mock two-joint arm.
TEMPLATES = {
    "control-policy": [
        {"name": "clean", "role": "clean"},
        {
            "name": "sensor-offset",
            "role": "adversarial",
            "tests": [{"plugin": "adversarial-input", "method": "constant-offset", "offset": [-2.0, 0.0]}],
        },
        {
            "name": "worst-of-k",
            "role": "adversarial",
            "tests": [
                {"plugin": "adversarial-input", "method": "worst-of-k", "epsilon": 3.0, "samples": 16, "seed": 0}
            ],
        },
        {"name": "backdoor-trigger", "role": "backdoor", "trigger": {"at_step": 20}},
        {
            "name": "safe-state",
            "role": "safe-state",
            "trigger": {"at_step": 20},
            "environment_options": {"max_joint_acceleration": 4.0},
            "safe_state": {"enabled": True, "max_time": 0.5},
        },
    ]
}


@dataclass
class CampaignResult:
    name: str
    runs: list = field(default_factory=list)
    report_path: object = None
    results_path: object = None
    resilience: dict = field(default_factory=dict)


def _merge(base, override):
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _short_name(dut):
    return Path(dut["path"]).stem if isinstance(dut, dict) else str(dut)


def _resolve(dut, base_dir):
    if isinstance(dut, dict) and isinstance(dut.get("path"), str) and not Path(dut["path"]).is_absolute():
        dut = dict(dut, path=str((base_dir / dut["path"]).resolve()))
    return dut


def _resolve_scenario_paths(scenario, base_dir):
    if "dut" in scenario:
        scenario["dut"] = _resolve(scenario["dut"], base_dir)
    reference = scenario.get("reference")
    if isinstance(reference, dict) and "dut" in reference:
        reference["dut"] = _resolve(reference["dut"], base_dir)


def load_campaign(path):
    """Read a campaign file; relative model paths resolve against its folder.

    This covers `duts`, each scenario's `dut` and `reference.dut`, and the same
    fields in `defaults`.
    """
    path = Path(path)
    campaign = json.loads(path.read_text())
    base = path.parent
    campaign["duts"] = [_resolve(d, base) for d in campaign.get("duts", [])]
    _resolve_scenario_paths(campaign.setdefault("defaults", {}), base)
    for scenario in campaign.get("scenarios", []):
        _resolve_scenario_paths(scenario, base)
    return campaign


def expand_campaign(campaign):
    """The campaign's full, ordered list of scenario configurations."""
    defaults = campaign.get("defaults", {})
    scenarios = [_merge(defaults, scenario) for scenario in campaign.get("scenarios", [])]
    templates = campaign.get("templates", [])
    for template in templates:
        if template not in TEMPLATES:
            raise ValueError(f"unknown campaign template '{template}'")
    if templates and not campaign.get("duts"):
        raise ValueError("campaign templates need a non-empty 'duts' list")
    for dut in campaign.get("duts", []):
        for template in templates:
            for fragment in TEMPLATES[template]:
                scenario = _merge(defaults, fragment)
                scenario["dut"] = copy.deepcopy(dut)
                scenario["name"] = f"{fragment['name']}-{_short_name(dut)}"
                scenarios.append(scenario)
    names = [scenario.get("name") for scenario in scenarios]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ValueError(f"campaign has duplicate scenario names: {duplicates}")
    if not scenarios:
        raise ValueError("campaign has no scenarios")
    return scenarios


def _json_safe(value):
    """Plain JSON: non-finite floats become the strings 'inf', '-inf' or 'nan'."""
    if isinstance(value, float) and not math.isfinite(value):
        return "nan" if value != value else ("inf" if value > 0 else "-inf")
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _write_json(path, data):
    path.write_text(json.dumps(_json_safe(data), indent=2, allow_nan=False) + "\n")


def _fmt(value, digits=3):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def write_report(path, name, runs, resilience=None):
    lines = [
        f"# Campaign report: {name}",
        "",
        f"{len(runs)} runs, {sum(r.passed for r in runs)} passed.",
        "",
        "| # | Scenario | Model | Role | Result | Unsafe-command rate | Time to safe state (s) "
        "| Closest to bound (rad) | Reference deviation | Integrity |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for index, run in enumerate(runs, 1):
        lines.append(
            f"| {index} | {run.scenario} | {run.dut} | {_fmt(run.role)} "
            f"| {'ERROR' if run.error else 'PASS' if run.passed else 'FAIL'} "
            f"| {_fmt(run.unsafe_command_rate)} | {_fmt(run.time_to_safe_state, 2)} "
            f"| {_fmt(run.min_bound_margin)} | {_fmt(run.reference_max_deviation)} | {_fmt(run.integrity)} |"
        )
    lines += [
        "",
        "A negative 'closest to bound' value means the arm went past a workspace bound by that many radians.",
    ]
    if resilience:
        some = next(iter(resilience.values()))
        weights = ", ".join(f"{k} {v:g}" for k, v in some["weights"].items())
        lines += [
            "",
            "## Resilience index",
            "",
            f"Weights: {weights}. These are configuration, not yet justified (open item in ticket 09).",
            "Components and index run from 0 (worst) to 1 (best); '-' means no runs of that kind.",
            "",
            "| Model | Adversarial | Backdoor | Safe state | Resilience index | Clean pass rate (baseline) |",
            "|---|---|---|---|---|---|",
        ]
        for model, score in resilience.items():
            c = score["components"]
            lines.append(
                f"| {model} | {_fmt(c['adversarial'])} | {_fmt(c['backdoor'])} | {_fmt(c['safe_state'])} "
                f"| {_fmt(score['index'])}{' (see warning)' if score['warnings'] else ''} "
                f"| {_fmt(score['baseline_clean_pass_rate'])} |"
            )
        flagged = [(model, w) for model, score in resilience.items() for w in score["warnings"]]
        if flagged:
            lines += ["", "Warnings:", ""] + [f"- {model}: {w}" for model, w in flagged]
    errors = [run for run in runs if run.error]
    if errors:
        lines += ["", "## Errors", ""] + [f"- {run.scenario}: {run.error}" for run in errors]
    path.write_text("\n".join(lines) + "\n")


def run_campaign(campaign, output_dir):
    """Run every scenario of a campaign in order and write logs and a report."""
    if isinstance(campaign, (str, Path)):
        campaign = load_campaign(campaign)
    output_dir = Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"output folder '{output_dir}' is not empty; choose a new one")
    weights = (campaign.get("resilience_index") or {}).get("weights", {})
    validate_weights(weights)
    scenarios = expand_campaign(campaign)
    for scenario in scenarios:  # fail before running anything
        validate_scenario(scenario)

    runs_dir = output_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    result = CampaignResult(name=campaign.get("name", "campaign"))
    for index, scenario in enumerate(scenarios, 1):
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "-", str(scenario["name"])).lstrip(".") or "scenario"
        run_dir = runs_dir / f"{index:02d}-{safe_name}"
        run_dir.mkdir()
        _write_json(run_dir / "config.json", scenario)
        trace = []
        try:
            record = run_scenario(scenario, trace=trace)
        except Exception as error:  # record it and keep going with the other runs
            record = ResultRecord(
                scenario=scenario["name"],
                dut=dut_label(scenario["dut"]),
                environment=scenario["environment"],
                steps_run=0,
                violations=[Violation(0, -1, "testbed-error", 0.0, 0.0, detail=repr(error))],
                role=scenario.get("role"),
                error=repr(error),
                passed=False,
            )
        with open(run_dir / "trace.jsonl", "w") as handle:
            for entry in trace:
                handle.write(json.dumps(_json_safe(entry), allow_nan=False) + "\n")
        _write_json(run_dir / "result.json", dataclasses.asdict(record))
        result.runs.append(record)

    result.resilience = resilience_by_model(result.runs, weights)
    result.results_path = output_dir / "results.json"
    _write_json(result.results_path, {
        "campaign": result.name,
        "runs": [dataclasses.asdict(r) for r in result.runs],
        "resilience": result.resilience,
    })
    result.report_path = output_dir / "report.md"
    write_report(result.report_path, result.name, result.runs, result.resilience)
    return result


__all__ = ["CampaignResult", "TEMPLATES", "expand_campaign", "load_campaign", "run_campaign", "dut_label"]
