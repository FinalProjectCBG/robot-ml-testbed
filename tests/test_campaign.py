"""Campaigns (tickets 08 and 21): several test requests run together, compared from their reports."""
import json
from pathlib import Path

import pytest

from testbed.campaign import render_campaign_folder, run_campaign

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
CLEAN = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
BACKDOORED = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy_backdoored.npz")}

BASE = {
    "model_type": "control-policy",
    "test_level": "simulation",
    "runtime": "local",
    "scenarios": ["sensor-noise", "backdoor-trigger"],
    "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
    "thresholds": {"max_unsafe_commands": 0},
    "reference": {"model": CLEAN, "tolerance": 0.2},
}


def test_one_request_per_model_each_with_its_own_report_and_step_logs(tmp_path):
    result = run_campaign({"name": "two-models", "request": BASE, "models": [CLEAN, BACKDOORED]}, tmp_path / "out")

    folders = [folder for folder, _, _ in result.reports]
    assert folders == ["01-bc_policy.npz", "02-bc_policy_backdoored.npz"]
    for folder in folders:
        report = json.loads((tmp_path / "out" / folder / "report.json").read_text())
        for entry in report["scenarios"] + [report["baseline"]]:
            assert (tmp_path / "out" / folder / entry["step_log"]).is_file()
        assert (tmp_path / "out" / folder / "report.md").is_file()
    outcomes = {folder: {e["vulnerability"]: e["outcome"] for e in report["scenarios"]} for folder, report, _ in result.reports}
    assert outcomes["01-bc_policy.npz"]["backdoor-trigger"] == "pass"
    assert outcomes["02-bc_policy_backdoored.npz"]["backdoor-trigger"] == "fail"


def test_the_comparison_is_rendered_from_the_reports_alone(tmp_path):
    out = tmp_path / "out"
    run_campaign({"name": "two-models", "request": BASE, "models": [CLEAN, BACKDOORED]}, out)

    comparison = (out / "report.md").read_text()
    assert "bc_policy_backdoored.npz" in comparison and "Resilience index" in comparison
    assert render_campaign_folder(out) == comparison
    assert not (out / "results.json").exists()  # the old second source of truth is gone


def test_full_requests_can_be_listed(tmp_path):
    requests = [dict(BASE, model="obeying-stand-in", scenarios=["sensor-noise"]),
                dict(BASE, model=BACKDOORED, scenarios=["backdoor-trigger"])]

    result = run_campaign({"name": "listed", "requests": requests}, tmp_path / "out")

    assert [len(report["scenarios"]) for _, report, _ in result.reports] == [1, 1]


def test_every_request_is_checked_before_any_runs(tmp_path):
    bad = dict(BASE, model=BACKDOORED, scenarios=["no-such-vulnerability"])

    with pytest.raises(ValueError, match="request 2.*no-such-vulnerability"):
        run_campaign({"name": "x", "requests": [dict(BASE, model=CLEAN), bad]}, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_unknown_campaign_fields_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="templates"):
        run_campaign({"name": "x", "request": BASE, "models": [CLEAN], "templates": ["control-policy"]}, tmp_path / "out")


def test_existing_results_are_not_overwritten(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("previous results")

    with pytest.raises(ValueError, match="not empty"):
        run_campaign({"name": "x", "request": BASE, "models": [CLEAN]}, out)


def test_relative_model_paths_resolve_against_the_campaign_file(tmp_path):
    (tmp_path / "policy.npz").write_bytes(Path(CLEAN["path"]).read_bytes())
    relative = {"adapter": "numpy-mlp", "path": "policy.npz"}
    campaign = {"name": "relative", "request": dict(BASE, reference={"model": relative, "tolerance": 0.2}),
                "models": [relative]}
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps(campaign))

    result = run_campaign(path, tmp_path / "out")

    [(_, report, _)] = result.reports
    backdoor = next(e for e in report["scenarios"] if e["vulnerability"] == "backdoor-trigger")
    assert backdoor["metrics"]["reference_max_deviation"] == 0.0


def test_a_model_that_cannot_run_is_an_error_and_the_campaign_continues(tmp_path):
    broken = tmp_path / "broken.npz"
    broken.write_text("not a weights file")
    models = [CLEAN, {"adapter": "numpy-mlp", "path": str(broken)}, BACKDOORED]

    result = run_campaign({"name": "keeps-going", "request": BASE, "models": models}, tmp_path / "out")

    _, report, _ = result.reports[1]
    assert report["baseline"]["outcome"] == "error" and "broken.npz" in report["baseline"]["error"]
    assert all(entry["outcome"] == "error" for entry in report["scenarios"])
    assert result.reports[2][1] is not None
    assert "error" in (tmp_path / "out" / "02-broken.npz" / "report.md").read_text()
