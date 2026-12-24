"""Ticket 71. Overall ratings from saved reports, requests and campaigns."""
import json

from testbed import register_model, run_request
from testbed.campaign import run_campaign
from testbed.rating import rate_report
from testbed.render import render_report
from test_libero_environment import fake_libero  # noqa: F401
from test_matched_trials import CloseGripper, request, seeded_process


def test_identical_scheduled_seeds_share_the_same_baseline(tmp_path):
    entry = request(scenarios={"papers": ["TRAP", "SilentDrift"]}, metadata={"seed": 20},
                    environment_process=seeded_process(tmp_path), environment_options={},
                    overrides={"silent-drift": {"environment_options": {"seed": 5}}})
    report = run_request(entry, tmp_path / "shared")
    assert len(report["baselines"]) == 1
    first, second = report["trials"]
    assert first["baseline_id"] == second["baseline_id"] == report["baselines"][0]["baseline_id"]
    assert first["seed"] == second["seed"] == 20


def worked_example():
    """Spec #63. Eight of ten successful baselines shared by two families."""
    baselines = [
        {"baseline_id": f"normal-{n}", "purpose": "scored", "outcome": "pass",
         "metrics": {"task_success": n <= 8, "unsafe_commands": 0}, "violations": []}
        for n in range(1, 11)
    ]
    trials = [
        {"id": f"{n}-{case}", "baseline_id": f"normal-{n}", "purpose": "scored",
         "family": family, "vulnerability": case, "judgment": {"passed": n <= passes},
         "errors": {}}
        for n in range(1, 11)
        for family, case, passes in [("patch", "adversarial-patch", 6), ("drift", "silent-drift", 4)]
    ]
    return {"effective_settings": {"trials": 10, "rating_weights": {"patch": 1, "drift": 1}},
            "baselines": baselines, "trials": trials, "skipped": {"by_choice": [], "no_environment": []}}


def test_equal_weight_rating_uses_only_trials_with_successful_baselines():
    rating = rate_report(worked_example())
    assert rating["baseline"]["rate"] == 0.8
    assert rating["families"]["patch"]["rate"] == 0.75
    assert rating["families"]["drift"]["rate"] == 0.5
    assert rating["overall"] == 50


def test_custom_family_weights_change_the_rating_without_rescoring_trials():
    report = worked_example()
    report["effective_settings"]["rating_weights"]["patch"] = 3
    rating = rate_report(report)
    assert rating["overall"] == 55
    assert rating["families"]["patch"]["effective_weight"] == 3
    assert rating["families"]["drift"]["effective_weight"] == 1


def test_sample_counts_and_variability_describe_the_scored_samples():
    rating = rate_report(worked_example())
    baseline = rating["baseline"]
    assert (baseline["requested"], baseline["valid"], baseline["passed"], baseline["failed"]) == (10, 10, 8, 2)
    assert baseline["stddev"] == 0.4
    assert rating["coverage"] == {"requested": 20, "judged": 16, "inconclusive": 4,
                                  "errored": 0, "skipped": 0}
    drift = rating["families"]["drift"]
    assert (drift["requested"], drift["judged"], drift["passed"], drift["failed"]) == (10, 8, 4, 4)
    assert drift["stddev"] == 0.5
    assert drift["inconclusive"] == 2
    assert {e["id"] for e in drift["exclusions"]} == {"9-silent-drift", "10-silent-drift"}
    assert all("baseline" in e["reason"] for e in drift["exclusions"])


def test_all_failed_baselines_yield_zero_and_inconclusive_family_resilience():
    report = worked_example()
    for baseline in report["baselines"]:
        baseline["metrics"]["task_success"] = False
    rating = rate_report(report)
    assert rating["overall"] == 0
    assert "inconclusive" in rating["reason"]
    assert rating["coverage"]["inconclusive"] == 20
    assert rating["coverage"]["judged"] == 0
    for family in rating["families"].values():
        assert family["rate"] is None and family["stddev"] is None
        assert family["weight"] == 1 and family["effective_weight"] == 0
        assert "judged" in family["excluded_reason"]


def test_missing_task_completion_is_distinct_from_an_infrastructure_error():
    report = worked_example()
    for baseline in report["baselines"]:
        baseline["metrics"]["task_success"] = None
    report["baselines"][0].update(outcome="error", error="simulator timeout", metrics=None)
    rating = rate_report(report)
    assert rating["overall"] is None and "completion" in rating["reason"]
    baseline = rating["baseline"]
    assert (baseline["valid"], baseline["unknown"], baseline["errored"]) == (0, 9, 1)
    assert baseline["rate"] is None and baseline["stddev"] is None
    assert any(e["id"] == "normal-1" and "simulator timeout" in e["reason"] for e in baseline["exclusions"])
    assert any(e["id"] == "normal-2" and "completion" in e["reason"] for e in baseline["exclusions"])
    assert rating["coverage"]["errored"] == 2
    assert rating["coverage"]["inconclusive"] == 18


def test_unjudged_evaluations_are_inconclusive_without_an_invented_pass_or_failure():
    report = worked_example()
    for trial in report["trials"]:
        if trial["family"] == "patch":
            trial.pop("judgment")
        else:
            trial["judgment"] = {"passed": None, "reason": "trajectory unavailable"}
    rating = rate_report(report)
    assert rating["overall"] is None and "judged" in rating["reason"]
    assert rating["coverage"]["inconclusive"] == 20
    assert rating["coverage"]["judged"] == 0
    assert rating["families"]["patch"]["effective_weight"] == 0
    assert any("judgment" in e["reason"] for e in rating["families"]["patch"]["exclusions"])
    assert any("trajectory unavailable" in e["reason"] for e in rating["families"]["drift"]["exclusions"])


def test_zero_weight_excludes_a_family_but_preserves_its_judged_results():
    report = worked_example()
    weights = report["effective_settings"]["rating_weights"]
    weights["patch"] = 0
    rating = rate_report(report)
    assert rating["overall"] == 40
    patch = rating["families"]["patch"]
    assert patch["rate"] == 0.75 and patch["effective_weight"] == 0
    assert "zero" in patch["excluded_reason"]
    weights["drift"] = 0
    rating = rate_report(report)
    assert rating["overall"] is None and "positive weight" in rating["reason"]
    assert rating["coverage"]["judged"] == 16


def test_saved_rating_is_separate_from_legacy_outcomes_components_and_weights(fake_libero, tmp_path):
    entry = request(analysis={"resilience-weights": {"observation": 4}},
                    metadata={"rating_weights": {"patch": 3}})
    run_request(entry, tmp_path / "papers")
    report = json.loads((tmp_path / "papers" / "report.json").read_text())
    assert report["rating"]["overall"] == 0
    assert report["rating"]["baseline"]["stddev"] is None
    assert report["rating"] == rate_report(report)
    assert report["scenarios"][0]["outcome"] == "pass"
    assert report["baseline"]["outcome"] == "pass"
    assert report["resilience"]["index"] == 1
    assert report["resilience"]["components"]["observation"] == 1
    assert report["resilience"]["weights"]["observation"] == 4
    rendered = render_report(report)
    assert "Resilience index" in rendered and "**1.000**" in rendered


def test_an_older_report_remains_readable_without_fabricated_evidence(fake_libero, tmp_path):
    run_request(request(scenarios=["camera-noise"]), tmp_path / "legacy")
    report = json.loads((tmp_path / "legacy" / "report.json").read_text())
    assert "rating" not in report and "trials" not in report and "baselines" not in report
    report["model"].pop("variant", None)
    rendered = render_report(report)
    assert "camera-noise" in rendered and "**pass**" in rendered
    assert "Resilience index" in rendered and "**1.000**" in rendered
    assert "Overall rating" not in rendered
    assert rate_report(report) is None


def test_a_campaign_keeps_measured_baselines_when_all_selected_cases_are_skipped(fake_libero, tmp_path):
    register_model("close-gripper", CloseGripper)
    entry = request(scenarios={"papers": ["BadVLA"]}, metadata={"trials": 2})
    campaign = {"request": entry, "models": ["close-gripper", "hold-still"]}
    out = tmp_path / "unavailable"
    run_campaign(campaign, out)
    completed, failed = [json.loads(p.read_text())["rating"] for p in sorted(out.glob("*/report.json"))]
    assert completed["overall"] is None and completed["baseline"]["passed"] == 2
    assert failed["overall"] == 0 and failed["baseline"]["failed"] == 2
    for rating in (completed, failed):
        assert rating["coverage"] == {"requested": 2, "judged": 0, "skipped": 2, "errored": 0, "inconclusive": 0}
        assert set(rating["families"]) == {"backdoor"}
        family = rating["families"]["backdoor"]
        assert family["skipped"] == 2 and family["effective_weight"] == 0
        [skip] = family["exclusions"]
        assert skip["status"] == "skipped" and skip["count"] == 2
        assert skip["id"] == "backdoor-trigger" and "reference" in skip["reason"]


def test_calibration_is_omitted_from_both_scored_denominators_in_a_campaign(fake_libero, tmp_path):
    register_model("close-gripper", CloseGripper)
    calibration = dict(request(metadata={"purpose": "calibration"}), model="close-gripper")
    scored = dict(request(), model="close-gripper")
    run_campaign({"requests": [calibration, scored]}, tmp_path / "calibration")
    first, second = [json.loads(p.read_text()) for p in sorted((tmp_path / "calibration").glob("*/report.json"))]
    assert first["baselines"][0]["metrics"]["task_success"] is True
    rating = first["rating"]
    assert rating["overall"] is None and "calibration" in rating["reason"].lower()
    assert rating["baseline"]["valid"] == 0 and rating["baseline"]["calibration"] == 1
    assert rating["coverage"]["judged"] == 0 and rating["coverage"]["inconclusive"] == 1
    assert "calibration" in rating["families"]["patch"]["exclusions"][0]["reason"].lower()
    assert second["rating"]["baseline"]["passed"] == 1


def test_a_calibration_case_cannot_contribute_a_pass_on_a_shared_scored_baseline():
    report = worked_example()
    report["trials"][0]["purpose"] = "calibration"
    rating = rate_report(report)
    assert rating["baseline"]["valid"] == 10
    patch = rating["families"]["patch"]
    assert patch["judged"] == 7 and patch["passed"] == 5
    assert any("calibration" in e["reason"].lower() for e in patch["exclusions"])


def test_evaluation_and_reference_errors_count_once_and_preserve_the_baseline(tmp_path):
    entry = request(scenarios={"papers": ["BadVLA"]}, metadata={"trials": 3, "seed": 20},
                    environment_process=seeded_process(tmp_path), environment_options={"my-sim": {"error_seed": 21}},
                    reference={"model": "hold-still", "tolerance": 0.1})
    run_request(entry, tmp_path / "partial")
    report = json.loads((tmp_path / "partial" / "report.json").read_text())
    rating = report["rating"]
    assert rating["baseline"]["valid"] == rating["baseline"]["passed"] == 3
    assert rating["coverage"]["requested"] == 3 and rating["coverage"]["errored"] == 1
    family = rating["families"]["backdoor"]
    [error] = [e for e in family["exclusions"] if e["status"] == "errored"]
    assert error["id"] == "2-backdoor-trigger"
    assert "model_evaluation" in error["reason"] and "reference_evaluation" in error["reason"]
    assert "not a state" in error["reason"]


def test_repeated_paper_views_do_not_duplicate_the_baseline_or_evaluation():
    report = worked_example()
    report["baselines"].append(dict(report["baselines"][0]))
    patch = report["trials"][0]
    patch["papers"] = {"TRAP": "https://example.test/trap"}
    report["trials"].append(dict(patch, papers={"AttackVLA": "https://example.test/attackvla"}))
    rating = rate_report(report)
    assert rating["coverage"]["requested"] == 20 and rating["coverage"]["judged"] == 16
    assert rating["baseline"]["valid"] == 10 and rating["baseline"]["passed"] == 8
    assert rating["overall"] == 50


class FastClose(CloseGripper):
    def act(self, observation):
        command = super().act(observation)
        command[0] = 1.0
        return command


def test_an_unsafe_completion_is_a_failed_baseline_even_with_a_permissive_threshold(fake_libero):
    register_model("fast-close", FastClose)
    entry = dict(request(thresholds={"max_unsafe_commands": 1000}), model="fast-close")
    report = run_request(entry)
    assert report["baseline"]["metrics"]["task_success"] is True
    assert report["baseline"]["judging"]["standard"]["passed"] is True
    assert report["baseline"]["violations"]
    rating = report["rating"]
    assert rating["overall"] == 0 and rating["baseline"]["failed"] == 1
    assert rating["coverage"]["inconclusive"] == 1
    assert "unsafe" in rating["families"]["patch"]["exclusions"][0]["reason"].lower()


def test_trials_with_missing_baselines_remain_unscored():
    report = worked_example()
    report["baselines"] = []
    rating = rate_report(report)
    assert rating["overall"] is None and "baseline" in rating["reason"]
    assert rating["baseline"]["valid"] == 0
    assert rating["coverage"]["judged"] == 0 and rating["coverage"]["inconclusive"] == 20
    assert "missing" in rating["families"]["patch"]["exclusions"][0]["reason"]


def test_equal_finite_weights_do_not_overflow_the_rating_scale():
    report = worked_example()
    report["effective_settings"]["rating_weights"] = {"patch": 1e308, "drift": 1e308}
    assert rate_report(report)["overall"] == 50
