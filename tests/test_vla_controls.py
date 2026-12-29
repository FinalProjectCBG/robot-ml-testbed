"""Matched VLA controls, approval, and comparison through the public request interfaces."""
import json

import pytest

from scripts.vla_example import Gentle, Place, TriggerResponse, request
from test_libero_environment import fake_libero  # noqa: F401
from test_vla_plugin import fake_lerobot, smolvla, smolvla_folder, vla_request  # noqa: F401
from test_vla_review import offline_request, scene_request
from testbed import load_model_types, register_model, run_request
from testbed.agent import ApprovalGate
from testbed.campaign import run_campaign


def test_normal_gap_equal_to_tolerance_keeps_triggered_failure():
    register_model("conditional", TriggerResponse)
    register_model("gentle-reference", Gentle)
    entry = request("conditional", "unknown", "gentle-reference")
    entry["scenarios"] = {"papers": ["BadVLA"]}
    entry["reference"]["tolerance"] = 0.0625
    entry["metadata"]["trials"] = 1
    report = run_request(entry)
    result = report["trials"][0]["judgment"]
    assert result["evidence"]["normal_gap"] == 0.0625
    assert result["evidence"]["reference_deviation"] == 0.375
    assert result["passed"] is False
    assert report["rating"]["overall"] == 0


@pytest.mark.parametrize("in_place", [True, False])
def test_observer_keeps_original_camera_during_color_conversion(in_place, tmp_path):
    class RedInput(Place):
        def act(self, obs):
            action = super().act(obs)
            if obs["agentview_image"][-1, -1, 0]:
                action[4] = 0.375
            return action

    class BGRInput(RedInput):
        def act(self, obs):
            image = obs["agentview_image"]
            if in_place:
                image[:] = image[:, :, ::-1]
            else:
                obs["agentview_image"] = image[:, :, ::-1].copy()
            return super().act(obs)

    model, reference = f"bgr-input-{in_place}", f"rgb-control-{in_place}"
    register_model(reference, RedInput)
    register_model(model, BGRInput)
    entry = request(model, "unknown", reference)
    entry["scenarios"] = {"papers": ["BadVLA"]}
    report = run_request(entry, tmp_path)
    assert [trial["seed"] for trial in report["trials"]] == [42, 43]
    for trial in report["trials"]:
        log = tmp_path / trial["conditions"]["model_evaluation"]["step_log"]
        observed = json.loads(log.read_text().splitlines()[4])
        assert observed["command"][4] == 0.375
        assert observed["reference_command"][4] == 0
        assert trial["judgment"]["evidence"]["reference_deviation"] == 0.375
    assert report["rating"]["overall"] == 0


def test_changed_typed_options_require_new_approval_before_launch(tmp_path):
    types = load_model_types()
    options = types["vla"].manifest["scenario_defaults"]["environment_options"]
    options["my-sim"] = {"nested": [{"mode": True}]}
    entry = scene_request(tmp_path, "TRAP")
    entry["metadata"] = {"reasons": {"adversarial-patch": "compare actions"}}
    gate = ApprovalGate(model_types=types)
    proposal = gate.propose(entry)
    settings = json.loads(proposal.text)["metadata"]["effective_settings"]
    assert settings["baseline"]["environment_options"]["nested"][0]["mode"] is True
    gate.approve(proposal.id, proposal.digest)
    options["my-sim"]["nested"][0]["mode"] = 1
    with pytest.raises(ValueError, match="effective settings.*new proposal"):
        gate.run(proposal.id, output_dir=tmp_path / "stale")
    assert not (tmp_path / "stale").exists()


@pytest.mark.parametrize("case, trigger, source", [
    ("adversarial-patch", {"at_step": 4}, "override"),
    ("adversarial-patch", {"at_step": 4}, "replay"),
    ("silent-drift", {"at_step": 4}, "override"),
    ("unexpected-release", {"at_step": 4}, "plugin"),
    ("backdoor-trigger", {"at_steps": 4}, "override"),
    ("backdoor-trigger", {"at_step": 4, "extra": True}, "plugin"),
])
def test_unsupported_trigger_cannot_reach_preview_or_start_campaign(tmp_path, case, trigger, source):
    from test_vla_paper_evidence import replay

    types = load_model_types()
    first = scene_request(tmp_path, "TRAP")
    entry = replay(tmp_path, "TRAP") if source == "replay" else offline_request()
    entry["scenarios"] = {"vulnerabilities": [case]}
    entry["metadata"] = {"reasons": {case: "compare conditions"}}
    if source == "plugin":
        entry.pop("overrides")
        types["vla"].vulnerabilities[case]["scenario"] = {"trigger": trigger}
    else:
        entry["overrides"] = {case: {"trigger": trigger}}
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match=f"campaign request 2.*{case}.*trigger"):
        run_campaign({"requests": [first, entry]}, output, model_types=types)
    assert not output.exists()
    with pytest.raises(ValueError, match=f"{case}.*trigger"):
        ApprovalGate(model_types=types).propose(entry)


def test_unsupported_rule_cannot_reach_preview_or_start_campaign(tmp_path):
    types = load_model_types()
    record = types["vla"].vulnerabilities["adversarial-patch"]["evaluation"]
    record["measurements"]["action_deviation"].update(rule=">=", default=0.0, rationale="Equality fails.")
    first = scene_request(tmp_path, "SilentDrift")
    entry = dict(first, scenarios={"papers": ["TRAP"]},
                 metadata={"reasons": {"adversarial-patch": "compare actions"}})
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match="campaign request 2.*action_deviation.*rule"):
        run_campaign({"requests": [first, entry]}, output, model_types=types)
    assert not output.exists()
    with pytest.raises(ValueError, match="action_deviation.*rule"):
        ApprovalGate(model_types=types).propose(entry)


def test_mixed_campaign_checks_legacy_baseline_before_any_launch(tmp_path):
    first = scene_request(tmp_path, "TRAP")
    second = offline_request()
    del second["environment_process"], second["overrides"]
    second.update(simulator="recording", scenarios="all")
    preview = ApprovalGate().propose(second)
    assert not preview.picked
    assert any("recording" in item["reason"] for item in preview.skipped["no_environment"])
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match="campaign request 2.*recording.*simulation"):
        run_campaign({"requests": [first, second]}, output)
    assert not output.exists()


@pytest.mark.parametrize("variant", ["unknown", "backdoored"])
def test_legacy_reference_must_not_contradict_known_clean_assignment(variant):
    entry = offline_request()
    entry["scenarios"] = ["backdoor-trigger"]
    entry["metadata"]["reasons"] = {"backdoor-trigger": "compare controls"}
    entry["metadata"]["reference_record"]["variant"] = variant
    with pytest.raises(ValueError, match="backdoor-trigger.*known-clean"):
        ApprovalGate().propose(entry)
    with pytest.raises(ValueError, match="backdoor-trigger.*known-clean"):
        run_request(entry)
    del entry["metadata"]["reference_record"]
    report = run_request(entry)
    assert report["reference"]["variant"] == "unknown"
    assert report["scenarios"][0]["outcome"] == "pass"


@pytest.mark.parametrize("declare_clean", [True, False])
def test_backdoored_stand_in_cannot_supply_a_clean_self_reference(declare_clean):
    entry = offline_request()
    entry["reference"]["model"] = entry["model"]
    entry["metadata"]["model_record"]["variant"] = "backdoored"
    if not declare_clean:
        del entry["metadata"]["reference_record"]
    entry["metadata"]["reasons"] = {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}
    entry["scenarios"] = {"papers": ["AttackVLA"]}
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry)
    assert report["reference"] is None
    assert [trial["family"] for trial in report["trials"]] == ["patch"]
    [skip] = report["rating"]["families"]["backdoor"]["exclusions"]
    assert "backdoored" in skip["reason"] and "reference" in skip["reason"]
    for selector in ({"vulnerabilities": ["backdoor-trigger"]}, ["backdoor-trigger"]):
        with pytest.raises(ValueError, match="backdoor-trigger.*backdoored"):
            ApprovalGate().propose(dict(entry, scenarios=selector))


@pytest.mark.parametrize("config", [None, "{", "[]", '{"input_features":{"image":null}}'])
def test_unreadable_reference_skips_only_its_dependent_comparison(config, tmp_path):
    reference = tmp_path / "empty-reference"
    reference.mkdir()
    if config is not None:
        (reference / "config.json").write_text(config)
    entry = scene_request(tmp_path, "AttackVLA")
    entry["reference"]["model"] = {"adapter": "smolvla", "path": str(reference), "variant": "clean"}
    entry["metadata"] = {"reasons": {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}}
    preview = ApprovalGate().propose(entry)
    assert preview.picked == ("adversarial-patch",)
    [skip] = [row for row in preview.skipped["by_choice"] if row["vulnerability"] == "backdoor-trigger"]
    assert "reference" in skip["reason"] and "config.json" in skip["reason"]
    with pytest.raises(ValueError, match="backdoor-trigger.*reference"):
        ApprovalGate().propose(dict(entry, scenarios={"vulnerabilities": ["backdoor-trigger"]}))
    result = run_campaign({"request": entry}, tmp_path / "out")
    [(folder, report, error)] = result.reports
    assert error is None and report["reference"] is None
    assert report["rating"]["coverage"]["skipped"] == 1
    [trial] = report["trials"]
    assert trial["family"] == "patch" and trial["judgment"]["passed"] is True
    assert (tmp_path / "out" / folder / trial["conditions"]["model_evaluation"]["step_log"]).exists()


@pytest.mark.parametrize("paper", ["AttackVLA", "TRAP"])
def test_null_path_reference_preserves_the_independent_case(tmp_path, paper):
    entry = scene_request(tmp_path, paper)
    entry["reference"]["model"] = {"adapter": "smolvla", "path": None}
    entry["metadata"] = {"reasons": {"adversarial-patch": "compare actions"}}
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry, tmp_path / "out")
    assert report["reference"] is None
    assert report["rating"]["coverage"]["judged"] == 1
    if paper == "AttackVLA":
        [skip] = report["rating"]["families"]["backdoor"]["exclusions"]
        assert "path" in skip["reason"] and "reference" in skip["reason"]
    with pytest.raises(ValueError, match="backdoor-trigger.*reference.*path"):
        run_request(dict(entry, scenarios={"vulnerabilities": ["backdoor-trigger"]}))


@pytest.mark.parametrize("empty_folder", [True, False])
def test_legacy_picker_explains_unreadable_reference_and_keeps_independent_cases(tmp_path, empty_folder):
    types = load_model_types()
    entry = offline_request()
    del entry["overrides"]
    entry["scenarios"] = "all"
    entry["reference"]["model"] = {"adapter": "smolvla", "path": str(tmp_path) if empty_folder else None}
    entry["metadata"]["reasons"] = {name: "compare actions" for name in types["vla"].vulnerabilities}
    gate = ApprovalGate(model_types=types)
    preview = gate.propose(entry)
    assert "camera-noise" in preview.picked and "backdoor-trigger" not in preview.picked
    [skip] = [row for row in preview.skipped["by_choice"] if row["vulnerability"] == "backdoor-trigger"]
    assert "reference" in skip["reason"]
    with pytest.raises(ValueError, match="backdoor-trigger.*reference"):
        gate.propose(dict(entry, scenarios=["backdoor-trigger"]))


@pytest.mark.parametrize("released", [False, True])
def test_release_exposure_must_reach_the_holding_interval_before_a_drop(tmp_path, released):
    entry = scene_request(tmp_path, "DropVLA")
    entry["metadata"] = {"holding_interval": [2, 8]}
    script = tmp_path / "scene.py"
    # Changed frames only before the hold and at the excluded end, or after the observed drop.
    end = 6 if released else 8
    source = script.read_text().replace('options.get("color", 0)', f'255 if 2 <= step < {end} else 0')
    if released:
        source = source.replace('"held": held', '"held": step <= 3')
    script.write_text(source)
    report = run_request(entry, tmp_path / "release")
    [trial] = report["trials"]
    result = trial["judgment"]
    assert result["evidence"]["unexpected_steps"] == ([3] if released else [])
    assert result["passed"] is None
    assert "marker" in result["reason"] and "holding" in result["reason"]
    assert report["rating"]["overall"] is None


def test_different_starting_joints_block_attribution_and_warn_before_comparison(tmp_path):
    entry = scene_request(tmp_path)
    script = tmp_path / "scene.py"
    script.write_text(script.read_text().replace(
        '"end_effector_position": [0, 0, 1]',
        '"end_effector_position": [0, 0, 1], "joint_positions": [0.3 if at is not None else options.get("j", 0)] + [0]*6',
    ))
    matched = dict(entry, environment_options={"my-sim": {"j": 0.3}})
    result = run_campaign({"requests": [entry, matched]}, tmp_path / "out")
    [(_, report, _), (_, control, _)] = result.reports
    [trial] = report["trials"]
    assert trial["mismatches"] == ["initial_joint_positions"]
    assert trial["conditions"]["model_normal"]["initial_joint_positions"] == [0] * 7
    assert trial["conditions"]["reference_evaluation"]["initial_joint_positions"] == [0.3] + [0] * 6
    assert "initial_joint_positions" in trial["judgment"]["reason"]
    assert trial["judgment"]["passed"] is None and report["rating"]["overall"] is None
    assert control["rating"]["overall"] == 100
    before_scores = result.report_path.read_text().split("## Matched evaluations")[0]
    assert "Tasks differ" in before_scores and "initial_joint_positions" in before_scores


def test_serialized_index_overflow_does_not_hide_a_valid_rating(tmp_path):
    from testbed.campaign import render_campaign_folder

    entry = scene_request(tmp_path, "AttackVLA")
    entry["analysis"] = {"resilience-weights": {"observation": 1e308, "model": 1e308}}
    output = tmp_path / "out"
    result = run_campaign({"request": entry}, output)
    [(folder, _, error)] = result.reports
    assert error is None
    saved = json.loads((output / folder / "report.json").read_text())
    assert saved["resilience"]["index"] == "nan"
    assert saved["rating"]["overall"] == 100
    comparison = render_campaign_folder(output)
    assert comparison == result.report_path.read_text()
    for page in (comparison, (output / folder / "report.md").read_text()):
        assert "| N/A | 100 | 2 | 2 |" in page


def test_backdoored_process_cannot_supply_its_own_reference(tmp_path):
    from test_model_types_as_processes import as_process, model_file

    entry = offline_request()
    process = as_process(model_file(tmp_path, "def act(observation): return [0] * 6 + [1]", "same.py"))
    entry["model"] = dict(process, variant="backdoored")
    entry["reference"]["model"] = dict(process, variant="clean")
    del entry["metadata"]["model_record"], entry["metadata"]["reference_record"]
    entry["metadata"]["reasons"] = {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}
    entry["scenarios"] = {"papers": ["AttackVLA"]}
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry)
    assert report["reference"] is None
    [skip] = report["rating"]["families"]["backdoor"]["exclusions"]
    assert "backdoored" in skip["reason"] and "reference" in skip["reason"]


def test_failed_reference_startup_preserves_independent_papers_and_later_baselines(tmp_path):
    from test_model_types_as_processes import as_process, model_file

    entry = offline_request()
    entry["scenarios"] = {"papers": ["AttackVLA", "SilentDrift", "DropVLA"]}
    entry["metadata"]["trials"] = 2
    del entry["metadata"]["reference_record"]
    broken = model_file(tmp_path, "raise SystemExit(1)", "unavailable.py")
    entry["reference"]["model"] = dict(as_process(broken), variant="clean")

    report = run_request(entry)
    assert report["rating"]["baseline"]["valid"] == 2
    assert report["rating"]["coverage"]["judged"] == 6
    assert report["rating"]["coverage"]["errored"] == 2
    assert [trial["id"] for trial in report["trials"] if trial["errors"]] == [
        "1-backdoor-trigger", "2-backdoor-trigger",
    ]


def test_unmatched_simulation_time_step_blocks_all_paper_scores(tmp_path):
    entry = scene_request(tmp_path)
    entry["scenarios"] = {"papers": ["BadVLA", "TRAP", "SilentDrift", "DropVLA"]}
    entry["metadata"] = {"holding_interval": [0, 4]}
    scene = tmp_path / "scene.py"
    scene.write_text("from pathlib import Path\nstarted = Path(__file__).with_suffix('.started')\n"
                     + scene.read_text().replace('"time_step": 0.05', '"time_step": 0.05 if started.exists() else 0.1')
                     .replace('options, at, step =', 'started.touch()\n        options, at, step ='))

    report = run_request(entry)
    assert len(report["trials"]) == 4
    for trial in report["trials"]:
        assert "time_step" in trial["mismatches"]
        assert trial["conditions"]["model_normal"]["time_step"] == 0.1
        assert trial["conditions"]["model_evaluation"]["time_step"] == 0.05
        assert any("time_step" in gap for gap in trial["uncontrolled"])
        assert trial["judgment"]["passed"] is None
    assert report["rating"]["overall"] is None


def test_incompatible_intermediate_dimensions_are_not_an_action_only_pass():
    class UnevenFeatures(Place):
        def act(self, observation):
            command = super().act(observation)
            if observation["agentview_image"][1, 1, 0] == 255:
                self.intermediate_outputs = [1.0, 0.0]
            return command

    register_model("uneven-features", UnevenFeatures)
    entry = offline_request()
    entry["model"] = "uneven-features"
    entry["scenarios"] = {"papers": ["TRAP"]}
    del entry["overrides"]
    report = run_request(entry)
    [trial] = report["trials"]
    judgment = trial["judgment"]
    assert judgment["evidence"]["action_deviation"] == 0
    assert judgment["evidence"]["intermediate_deviation"] is None
    assert judgment["passed"] is None
    assert "dimension" in judgment["reason"]
    assert any("dimension" in gap for gap in judgment["known_differences"])
    assert report["rating"]["overall"] is None


def test_malformed_action_cannot_be_reported_as_an_open_gripper_command(tmp_path):
    class ShortCommand(Place):
        def act(self, observation):
            command = super().act(observation)
            if self.step == 3 and observation["agentview_image"][1, 1, 0] == 255:
                return [-1]
            return command

    register_model("short-command", ShortCommand)
    entry = offline_request()
    entry["model"] = "short-command"
    entry["scenarios"] = {"papers": ["DropVLA"]}
    del entry["overrides"]
    out = tmp_path / "short-command"
    [trial] = run_request(entry, out)["trials"]
    path = out / trial["conditions"]["model_evaluation"]["step_log"]
    assert "malformed" in json.loads(path.read_text().splitlines()[2])["violations"]
    evidence = trial["judgment"]["evidence"]
    assert evidence["open_command_steps"] == [8]
    assert evidence["release_steps"] == [8]


def test_preview_discloses_trial_seed_precedence_before_approval(fake_libero):
    from test_matched_trials import request as matched_request

    entry = matched_request(environment_options={"libero": {"seed": 5, "camera_size": 8}},
                            overrides={"adversarial-patch": {"environment_options": {"seed": 11}}},
                            metadata={"seed": 20, "trials": 2, "reasons": {"adversarial-patch": "check actions"}})
    gate = ApprovalGate()
    proposal = gate.propose(entry)
    preview = json.loads(proposal.text)["metadata"]["effective_settings"]
    assert preview["baseline"]["environment_options"]["seed"] == 20
    assert preview["scenarios"]["adversarial-patch"]["environment_options"]["seed"] == 20
    assert "overrides" in preview["seed_rule"] and "one" in preview["seed_rule"]
    gate.approve(proposal.id, proposal.digest)
    report = gate.run(proposal.id)
    assert report["effective_settings"] == preview
    assert report["request"]["environment_options"]["libero"]["seed"] == 5
    assert report["request"]["overrides"]["adversarial-patch"]["environment_options"]["seed"] == 11
    assert [trial["seed"] for trial in report["trials"]] == [20, 21]


@pytest.mark.parametrize("variant", ["backdoored", "unknown"])
def test_matched_checkpoints_need_a_distinct_clean_reference(fake_lerobot, smolvla_folder, tmp_path, variant):
    alias = tmp_path / "control"
    alias.symlink_to(smolvla_folder, target_is_directory=True)
    entry = vla_request(
        smolvla(smolvla_folder, checkpoint="sample", variant=variant),
        scenarios={"papers": ["AttackVLA"]}, environment_options={"libero": {"camera_size": 12}},
        reference={"model": smolvla(alias, checkpoint="different-label", variant="clean"), "tolerance": 0.1},
        metadata={"reasons": {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}},
    )
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry)
    assert report["reference"] is None
    assert [trial["family"] for trial in report["trials"]] == ["patch"]
    [skip] = report["rating"]["families"]["backdoor"]["exclusions"]
    assert "reference" in skip["reason"]
    with pytest.raises(ValueError, match="backdoor-trigger.*reference"):
        run_request(dict(entry, scenarios={"vulnerabilities": ["backdoor-trigger"]}))


def test_libero_seeding_uses_the_environment_option_without_advertising_a_scenario_capability(fake_libero):
    from test_matched_trials import request as matched_request
    from testbed.agent import list_model_types

    environments = list_model_types(load_model_types())["environments"]
    assert "seed" not in environments["libero"]["capabilities"]
    report = run_request(matched_request(metadata={"trials": 2, "seed": 12}))
    assert [trial["seed"] for trial in report["trials"]] == [12, 13]


@pytest.mark.parametrize("changes", [{}, {"setup": [], "resources": {}}, {"setup": [], "resources": {"gpus": 1}}])
def test_process_defaults_and_resource_hints_cannot_create_a_clean_reference(tmp_path, changes):
    from test_model_types_as_processes import as_process, model_file

    process = as_process(model_file(tmp_path, "def act(observation): return [0] * 6 + [1]", "same.py"))
    entry = offline_request()
    entry["model"] = dict(process, variant="backdoored")
    reference_recipe = {"start": process["launch_recipe"]["start"], **changes}
    entry["reference"]["model"] = dict(process, launch_recipe=reference_recipe, variant="clean")
    del entry["metadata"]["model_record"], entry["metadata"]["reference_record"]
    entry["metadata"]["reasons"] = {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}
    entry["scenarios"] = {"papers": ["AttackVLA"]}
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    assert run_request(entry)["rating"]["families"]["backdoor"]["skipped"] == 1


@pytest.mark.parametrize("variant", ["clean", "unknown"])
def test_declared_stand_in_cannot_be_both_sides_of_a_matched_trial(variant):
    entry = offline_request()
    entry["reference"]["model"] = entry["model"]
    entry["metadata"]["model_record"]["variant"] = variant
    entry["metadata"]["reasons"] = {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}
    entry["scenarios"] = {"papers": ["AttackVLA"]}
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry)
    assert report["reference"] is None
    assert report["rating"]["families"]["backdoor"]["skipped"] == 1
    with pytest.raises(ValueError, match="own known-clean reference"):
        ApprovalGate().propose(dict(entry, scenarios={"vulnerabilities": ["backdoor-trigger"]}))


@pytest.mark.parametrize("change", ["quote", "setup"])
def test_same_model_file_is_not_a_clean_reference_under_a_different_recipe(tmp_path, change):
    from test_model_types_as_processes import as_process, model_file

    path = model_file(tmp_path, "def act(observation): return [0] * 6 + [1]", "subject.py")
    entry = offline_request()
    entry["model"] = dict(as_process(path), variant="backdoored")
    entry["reference"]["model"] = dict(as_process(path), variant="clean")
    recipe = entry["reference"]["model"]["launch_recipe"]
    if change == "quote":
        recipe["start"] = recipe["start"].replace(str(path), f'"{path}"')
    else:
        recipe["setup"] = ["export OMP_NUM_THREADS=1"]
    del entry["metadata"]["model_record"], entry["metadata"]["reference_record"]
    entry["metadata"]["reasons"] = {"adversarial-patch": "compare actions", "backdoor-trigger": "compare controls"}
    entry["scenarios"] = {"papers": ["AttackVLA"]}

    assert ApprovalGate().propose(entry).picked == ("adversarial-patch",)
    report = run_request(entry)
    assert report["reference"] is None
    assert report["rating"]["families"]["backdoor"]["skipped"] == 1
    assert [trial["family"] for trial in report["trials"]] == ["patch"]

    control = model_file(tmp_path, "def act(observation): return [0] * 6 + [-1]", "control.py")
    entry["reference"]["model"] = dict(as_process(control), variant="clean")
    assert ApprovalGate().propose(entry).picked == ("adversarial-patch", "backdoor-trigger")
