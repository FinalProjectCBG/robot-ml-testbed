"""Ticket 71. Overall ratings from saved reports, requests and campaigns."""
from testbed import run_request
from test_matched_trials import request, seeded_process


def test_identical_scheduled_seeds_share_the_same_baseline(tmp_path):
    entry = request(scenarios={"papers": ["TRAP", "SilentDrift"]}, metadata={"seed": 20},
                    environment_process=seeded_process(tmp_path), environment_options={},
                    overrides={"silent-drift": {"environment_options": {"seed": 5}}})
    report = run_request(entry, tmp_path / "shared")
    assert len(report["baselines"]) == 1
    first, second = report["trials"]
    assert first["baseline_id"] == second["baseline_id"] == report["baselines"][0]["baseline_id"]
    assert first["seed"] == second["seed"] == 20
