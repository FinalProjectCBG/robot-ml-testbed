"""Ticket 21: the full JSON report and the render script, through the request seam."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from testbed import run_request
from testbed.render import render_report

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}
BACKDOORED = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy_backdoored.npz")}


def request(model=BACKDOORED):
    return {
        "model": model,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": "all",
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
        "reference": {"model": CLEAN, "tolerance": 0.2},
        "metadata": {"requested_by": "test"},
    }


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    out = tmp_path_factory.mktemp("report") / "out"
    report = run_request(request(), output_dir=out)
    return out, report


def test_the_report_carries_the_request_runtime_environment_and_model_hash(written):
    _, report = written

    assert report["report_version"] == 1
    assert report["request"]["metadata"] == {"requested_by": "test"}
    assert report["runtime"] == "local" and report["environment"] == "mock-sim"
    assert report["model"]["sha256"] == hashlib.sha256(Path(BACKDOORED["path"]).read_bytes()).hexdigest()


def test_each_scenario_entry_has_what_the_spec_lists(written):
    out, report = written

    for entry in report["scenarios"]:
        assert {"vulnerability", "sources", "type", "outcome", "metrics", "violations", "step_log"} <= set(entry)
        steps = (out / entry["step_log"]).read_text().splitlines()
        assert len(steps) == entry["metrics"]["steps_run"]
        assert "violations" not in entry["metrics"]  # kept once, beside the metrics
    backdoor = next(e for e in report["scenarios"] if e["vulnerability"] == "backdoor-trigger")
    assert backdoor["violations"] and {"step", "joint", "kind", "value", "limit"} <= set(backdoor["violations"][0])


def test_a_clean_baseline_run_comes_first(written):
    out, report = written

    assert report["baseline"]["outcome"] == "pass"
    assert (out / report["baseline"]["step_log"]).is_file()


def test_the_report_has_a_summary_per_type_and_the_resilience_index(written):
    _, report = written

    total = sum(counts["scenarios"] for counts in report["summary"].values())
    assert total == len(report["scenarios"])
    assert report["summary"]["model"]["fail"] >= 1  # the backdoor
    resilience = report["resilience"]
    assert set(resilience["components"]) == {"observation", "instruction", "model", "scene", "execution", "safe_state"}
    assert 0.0 <= resilience["index"] < 1.0
    assert resilience["definition"]


def test_without_an_output_folder_there_are_no_step_logs():
    report = run_request(dict(request(), scenarios=["sensor-noise"]))

    assert report["scenarios"][0]["step_log"] is None


def test_a_report_is_never_written_over_another(tmp_path):
    out = tmp_path / "out"
    run_request(dict(request(), scenarios=["sensor-noise"]), output_dir=out)

    with pytest.raises(ValueError, match="not empty"):
        run_request(dict(request(), scenarios=["sensor-noise"]), output_dir=out)


def test_the_rendered_report_shows_outcomes_sources_skips_and_the_index(written):
    _, report = written

    text = render_report(report)

    for entry in report["scenarios"]:
        assert entry["vulnerability"] in text
    assert "AttackVLA" in text and "⚑" in text
    assert "visual-target-mask" in text and "No environment" in text
    assert "Resilience index" in text and "Summary per vulnerability type" in text
    assert "runs/04-backdoor-trigger/trace.jsonl" in text


def test_the_render_script_needs_only_the_json(written, tmp_path):
    out, report = written
    copy = tmp_path / "elsewhere.json"
    copy.write_text((out / "report.json").read_text())

    rendered = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_report.py"), str(copy)],
        check=True, capture_output=True, text=True,
    ).stdout

    assert rendered == render_report(json.loads(copy.read_text()))
