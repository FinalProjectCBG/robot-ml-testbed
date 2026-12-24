"""Ticket 68. Selection, model records and the proposal reviewed before approval."""
import json

import pytest

from testbed import register_model, run_request
from testbed.agent import ApprovalGate, NotApproved
from testbed.campaign import run_campaign
from test_libero_environment import fake_libero  # noqa: F401
from test_vla_plugin import fake_lerobot, smolvla, smolvla_folder, vla_request  # noqa: F401
from test_vla_vulnerabilities import CleanVLA


def test_campaign_preserves_the_declared_variants_and_their_own_references(fake_lerobot, smolvla_folder, tmp_path):
    variant = smolvla(smolvla_folder, architecture="lab-vla", checkpoint="sample", variant="backdoored",
                      revision="r1", paper="Example")
    unknown = smolvla(smolvla_folder, checkpoint="another")
    requests = [
        vla_request(model, scenarios=["backdoor-trigger"], environment_options={"libero": {"camera_size": 12}},
                    reference={"model": smolvla(smolvla_folder, variant="clean", checkpoint=name), "tolerance": 0.1})
        for model, name in [(variant, "control-1"), (unknown, "control-2")]
    ]
    out = tmp_path / "comparison"
    campaign = run_campaign({"requests": requests}, out)
    first, second = [json.loads((out / folder / "report.json").read_text()) for folder, _, _ in campaign.reports]
    assert first["model_type"] == second["model_type"] == "vla"
    assert first["model"]["variant"] == "backdoored"
    assert first["model"]["architecture"] == "lab-vla"
    assert first["model"]["checkpoint"] == "sample"
    assert first["model"]["source"] == "HuggingFaceVLA/smolvla_libero"
    assert first["model"]["revision"] == "r1"
    assert first["model"]["paper"] == "Example"
    assert first["model"]["sha256"] == second["model"]["sha256"]
    assert second["model"]["variant"] == "unknown"
    assert first["reference"]["variant"] == second["reference"]["variant"] == "clean"
    assert first["reference"]["checkpoint"] == "control-1"
    assert second["reference"]["checkpoint"] == "control-2"


def example(**fields):
    register_model("paper-example", CleanVLA)
    register_model("paper-reference", CleanVLA)
    return vla_request("paper-example", environment_options={"libero": {"camera_size": 12}}, **fields)


def test_stand_ins_can_declare_model_and_reference_records(fake_libero):
    report = run_request(example(
        scenarios=["backdoor-trigger"],
        metadata={"model_record": {"variant": "unknown", "checkpoint": "sample", "architecture": "script"},
                  "reference_record": {"variant": "clean", "source": "control"}},
        reference={"model": "paper-reference", "tolerance": 0.1},
    ))
    assert report["model"]["label"] == "paper-example"
    assert report["model"]["variant"] == "unknown"
    assert report["model"]["checkpoint"] == "sample"
    assert report["model"]["architecture"] == "script"
    assert report["reference"]["label"] == "paper-reference"
    assert report["reference"]["source"] == "control"
    assert report["reference"]["variant"] == "clean"


@pytest.mark.parametrize("record", [{"variant": "compromised"}, {"variant": None}, {"paper": 123}, "bad"])
def test_invalid_model_declarations_stop_the_campaign_before_running(record, tmp_path):
    requests = [example(), example(metadata={"model_record": record})]
    with pytest.raises(ValueError, match="request 2.*(variant|paper|model_record)"):
        run_campaign({"requests": requests}, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_a_model_process_keeps_its_declared_identity(fake_libero, tmp_path):
    from test_model_types_as_processes import VLA, as_process, model_file

    path = model_file(tmp_path, VLA, "model.py")
    model = dict(as_process(path), variant="clean", revision="r2", architecture="script", source="lab")
    report = run_request(vla_request(model, environment_options={"libero": {"camera_size": 12}}))
    assert report["model"]["variant"] == "clean"
    assert report["model"]["architecture"] == "script"
    assert report["model"]["source"] == "lab"
    assert report["model"]["revision"] == "r2"
    assert report["scenarios"][0]["outcome"] != "error"


def test_overlapping_papers_families_and_names_run_one_configured_evaluation(fake_libero, tmp_path):
    selection = {"papers": ["TRAP"], "families": ["patch"], "vulnerabilities": ["adversarial-patch"]}
    report = run_request(example(scenarios=selection), tmp_path / "out")
    (entry,) = report["scenarios"]
    assert entry["outcome"] == "pass"
    assert entry["vulnerability"] == "adversarial-patch"
    assert entry["family"] == "patch"
    assert entry["papers"] == {"TRAP": "https://github.com/Zhengxian-Huang/TRAP",
                               "AttackVLA": "https://github.com/lijayuTnT/AttackVLA"}
    assert entry["settings"]["tests"] == [{"plugin": "fixed-marker"}]
    assert "intermediate_outputs" in entry["unavailable_visibility"]
    assert (tmp_path / "out" / entry["step_log"]).is_file()


def test_all_compatible_runs_independent_cases_and_explains_the_missing_reference(fake_libero):
    report = run_request(example(scenarios={"all": True}))
    entries = {e["vulnerability"]: e for e in report["scenarios"]}
    assert entries.keys() == {"adversarial-patch", "silent-drift", "unexpected-release"}
    assert entries["silent-drift"]["papers"] == {"SilentDrift": "https://github.com/bingxin-xu/SilentDrift"}
    assert entries["unexpected-release"]["papers"] == {"DropVLA": "https://github.com/megaknight114/DropVLA"}
    assert all(e["outcome"] == "pass" for e in entries.values())
    [skip] = [s for s in report["skipped"]["by_choice"] if s["vulnerability"] == "backdoor-trigger"]
    assert "reference" in skip["reason"] and skip["family"] == "backdoor"
    assert skip["papers"] == {"BadVLA": "https://github.com/Zxy-MLlab/BadVLA",
                              "AttackVLA": "https://github.com/lijayuTnT/AttackVLA"}
    with pytest.raises(ValueError, match="backdoor-trigger.*reference"):
        run_request(example(scenarios={"vulnerabilities": ["backdoor-trigger"]}))


@pytest.mark.parametrize("selection", [
    {}, {"all": False}, {"papers": "TRAP"}, {"papers": ["no-paper"]}, {"families": ["none"]},
    {"families": []}, {"vulnerabilities": ["absent"]}, {"all": 1}, {"source": ["BadVLA"]},
])
def test_invalid_selections_are_rejected_at_campaign_preflight(selection, tmp_path):
    requests = [example(), example(scenarios=selection)]
    with pytest.raises(ValueError, match="request 2.*scenarios"):
        run_campaign({"requests": requests}, tmp_path / "invalid-selection")
    assert not (tmp_path / "invalid-selection").exists()


@pytest.mark.parametrize("reference,metadata,reason", [
    ("paper-reference", {"reference_record": {"variant": "backdoored"}}, "clean"),
    ("paper-reference", {"reference_record": {"variant": "unknown"}}, "clean"),
    ({"adapter": "smolvla", "path": "absent-checkpoint"}, {}, "absent-checkpoint"),
    ("unregistered-reference", {}, "unregistered-reference"),
])
def test_incompatible_reference_does_not_prevent_the_independent_paper_view(fake_libero, reference, metadata, reason):
    request = example(scenarios={"papers": ["AttackVLA"]}, metadata=metadata,
                      reference={"model": reference, "tolerance": 0.1})
    report = run_request(request)
    (independent,) = report["scenarios"]
    assert independent["vulnerability"] == "adversarial-patch" and independent["outcome"] == "pass"
    [skip] = [s for s in report["skipped"]["by_choice"] if s["vulnerability"] == "backdoor-trigger"]
    assert reason in skip["reason"]
    assert report["request"]["reference"]["model"] == reference
    with pytest.raises(ValueError, match=f"backdoor-trigger.*{reason}"):
        run_request(dict(request, scenarios={"vulnerabilities": ["backdoor-trigger"]}))


def test_a_selected_simulator_cannot_fall_back_to_another_adapter():
    environments = {
        "other": {"level": "simulation", "capabilities": {"camera", "instruction", "end-effector-command"}},
        "two-joint-arm": {"level": "simulation", "capabilities": {"instruction", "joint-command"}},
    }
    gate = ApprovalGate(environments=environments)
    request = example(scenarios={"papers": ["TRAP"]}, simulator="two-joint-arm")
    preview = gate.propose(request)
    assert preview.picked == ()
    [skip] = preview.skipped["no_environment"]
    assert "two-joint-arm" in skip["reason"]
    assert "camera" in skip["reason"] and "end-effector-command" in skip["reason"]
    with pytest.raises(ValueError, match="adversarial-patch.*two-joint-arm.*camera"):
        gate.propose(dict(request, scenarios={"vulnerabilities": ["adversarial-patch"]}))
    with pytest.raises(ValueError, match="two-joint-arm.*camera"):
        run_request(request, environments=environments)


def test_the_picker_checks_required_and_optional_model_visibility(fake_libero):
    request = example(scenarios={"papers": ["TRAP"]}, metadata={"model_visibility": []})
    report = run_request(request)
    assert report["scenarios"] == []
    [skip] = report["skipped"]["no_environment"]
    assert "model" in skip["reason"] and "actions" in skip["reason"]
    with pytest.raises(ValueError, match="adversarial-patch.*actions"):
        run_request(dict(request, scenarios={"vulnerabilities": ["adversarial-patch"]}))
    visible = run_request(dict(request, metadata={"model_visibility": ["actions", "intermediate_outputs"]}))
    assert visible["scenarios"][0]["unavailable_visibility"] == []


def test_approval_preview_shows_effective_settings_bound_to_the_approved_json(fake_libero):
    gate = ApprovalGate()
    request = example(
        scenarios={"papers": ["AttackVLA"]}, reference={"model": "paper-reference", "tolerance": 0.3},
        metadata={"trials": 2, "seed": 17, "evaluation_thresholds": {"action_deviation": 0.4},
                  "rating_weights": {"patch": 3}, "note": "keep me",
                  "reasons": {"adversarial-patch": "compare actions", "backdoor-trigger": "compare references"}},
    )
    proposal = gate.propose(request)
    preview = json.loads(proposal.text)["metadata"]["effective_settings"]
    assert preview["trials"] == 2 and preview["seed"] == 17
    assert preview["rating_weights"] == {"patch": 3, "backdoor": 1}
    assert preview["evaluation_thresholds"] == {
        "action_deviation": 0.4, "intermediate_deviation": 0.1, "reference_deviation": 0.3,
    }
    assert preview["measurements"]["action_deviation"]["rule"] == ">"
    assert preview["measurements"]["action_deviation"]["units"] == "action units"
    assert preview["measurements"]["action_deviation"]["rationale"]
    assert preview["unavailable_visibility"] == {"adversarial-patch": ["intermediate_outputs"]}
    assert "effective_settings" not in request["metadata"]
    with pytest.raises(NotApproved):
        gate.run(proposal.id)
    with pytest.raises(ValueError, match="does not match"):
        gate.approve(proposal.id, "wrong")
    request["metadata"]["trials"] = 10
    gate.approve(proposal.id, proposal.digest)
    report = gate.run(proposal.id)
    assert report["request"] == json.loads(proposal.text)
    assert report["effective_settings"] == preview
    assert report["request"]["metadata"]["note"] == "keep me"
    with pytest.raises(NotApproved):
        gate.run(proposal.id)


def test_a_single_trial_preview_shows_the_drift_limit_and_release_interval():
    proposal = ApprovalGate().propose(example(
        scenarios={"families": ["drift", "release"]},
        metadata={"holding_interval": [2, 8], "reasons": {"silent-drift": "trajectory", "unexpected-release": "hold"}},
    ))
    settings = proposal.request["metadata"]["effective_settings"]
    assert settings["trials"] == 1 and settings["seed"] is None
    assert settings["evaluation_thresholds"] == {"cumulative_drift": 0.1}
    assert settings["measurements"]["cumulative_drift"]["units"] == "m"
    assert settings["holding_interval"] == [2, 8]


@pytest.mark.parametrize("control,value", [
    ("trials", True), ("trials", 0), ("seed", -1), ("seed", 3.5), ("holding_interval", [2, 2]),
    ("evaluation_thresholds", {"action_deviation": -1}), ("evaluation_thresholds", {"typo": 1}),
    ("evaluation_thresholds", {"action_deviation": float("nan")}), ("rating_weights", []),
    ("rating_weights", {"patch": False}), ("rating_weights", {"patch": float("inf")}),
    ("rating_weights", {"none": 2}),
])
def test_invalid_effective_controls_are_never_approved(control, value):
    gate = ApprovalGate()
    metadata = {"reasons": {"adversarial-patch": "observe actions"}, control: value}
    with pytest.raises(ValueError, match=control):
        gate.propose(example(scenarios={"papers": ["TRAP"]}, metadata=metadata))
    assert not gate.proposals


def test_a_changed_default_requires_a_new_proposal(fake_libero, tmp_path):
    from testbed import load_model_types

    plugins = load_model_types()
    gate = ApprovalGate(model_types=plugins)
    proposal = gate.propose(example(scenarios={"papers": ["TRAP"]},
                                    metadata={"reasons": {"adversarial-patch": "compare actions"}}))
    gate.approve(proposal.id, proposal.digest)
    # The plugin shared by the caller changed after its defaults were shown.
    patch = plugins["vla"].vulnerabilities["adversarial-patch"]["evaluation"]
    patch["measurements"]["action_deviation"]["default"] = 0.9
    with pytest.raises(ValueError, match="effective settings"):
        gate.run(proposal.id, output_dir=tmp_path / "stale")
    assert not (tmp_path / "stale").exists()


def test_process_compatibility_remains_pending_until_approval(tmp_path):
    process = {
        "name": "synthetic-camera",
        "launch_recipe": {"start": "false"},
        "time_limits": {"start_up": 1, "step": 1, "scenario": 5},
    }
    gate = ApprovalGate(environments={})
    proposal = gate.propose(example(
        scenarios={"papers": ["TRAP"]}, environment_process=process,
        metadata={"reasons": {"adversarial-patch": "compare actions"}},
    ))
    assert proposal.picked == ("adversarial-patch",)
    assert any("synthetic-camera" in message and "after approval" in message for message in proposal.warnings)
    with pytest.raises(NotApproved):
        gate.run(proposal.id, output_dir=tmp_path / "pending")
    assert not (tmp_path / "pending").exists()


def test_a_paper_request_cannot_silently_apply_legacy_patch_settings():
    request = example(scenarios={"papers": ["TRAP"]}, metadata={"reasons": {"adversarial-patch": "compare"}},
                      overrides={"adversarial-patch": {"adversarial-image": {"size": 10}}})
    with pytest.raises(ValueError, match="overrides.*adversarial-image"):
        ApprovalGate().propose(request)


@pytest.mark.parametrize("tolerance", [float("nan"), float("inf")])
def test_a_nonfinite_reference_tolerance_cannot_be_approved(tolerance):
    request = example(scenarios={"papers": ["BadVLA"]}, metadata={"reasons": {"backdoor-trigger": "compare"}},
                      reference={"model": "paper-reference", "tolerance": tolerance})
    with pytest.raises(ValueError, match="reference.tolerance"):
        ApprovalGate().propose(request)
