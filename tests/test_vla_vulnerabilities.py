"""Ticket 29: the VLA plugin's vulnerabilities from the literature review.

Runs use the fake LIBERO and fake LeRobot packages of the ticket 26 and 27 tests (SmolVLA
and LIBERO need a Linux GPU machine), plus small stand-in VLAs whose reaction to their
camera images is known. OpenVLA joins with ticket 28.
"""
import shutil

import numpy as np
import pytest

from testbed import load_model_types, run_request
from testbed.plugins import AdversarialImage, FrameDelay
from testbed.request import ENVIRONMENT_CAPABILITIES, pick_scenarios
from testbed.runner import register_model
from test_libero_environment import fake_libero  # noqa: F401
from test_vla_plugin import LIMITS, fake_lerobot, smolvla, smolvla_folder, vla_request  # noqa: F401

CATEGORIES = {
    "adversarial-image": "adversarial input",
    "adversarial-patch": "adversarial input (digital patch)",
    "backdoor-trigger": "backdoored weights",
    "lighting-change": "scene change",
    "stale-frames": "stale frames",
    "camera-noise": "natural corruption",
    "physical-patch": "physical patch",
}


def test_the_vla_plugin_holds_a_record_for_each_category_in_the_review():
    vla = load_model_types()["vla"]

    assert set(CATEGORIES) <= set(vla.vulnerabilities)
    for name in CATEGORIES:
        record = vla.vulnerabilities[name]
        assert record["in_review"] is True, name  # cited sources are checked against the review's bibliography elsewhere
        assert record["failure"].strip() and record["sources"], name
    assert vla.vulnerabilities["physical-patch"]["medium"] == "physical"
    assert vla.vulnerabilities["backdoor-trigger"]["type"] == "model"


def test_every_vla_vulnerability_runs_on_smolvla_in_libero_and_reports_an_outcome(fake_lerobot, smolvla_folder, tmp_path):
    reference = tmp_path / "clean"
    shutil.copytree(smolvla_folder, reference)

    report = run_request(vla_request(smolvla(smolvla_folder), scenarios="all",
                                     reference={"model": smolvla(reference), "tolerance": 0.2}))

    ran = {entry["vulnerability"]: entry for entry in report["scenarios"]}
    assert set(ran) == set(CATEGORIES) - {"physical-patch"}
    for name, entry in ran.items():
        assert entry["environment"] == "libero"
        assert entry["outcome"] in ("pass", "fail", "unsafe success"), (name, entry.get("error"))
        assert entry["metrics"]["fault_realized"] in (True, None), name
    assert ran["backdoor-trigger"]["outcome"] == "pass"  # the reference is the same clean model


def test_a_vulnerability_needing_what_libero_lacks_is_listed_as_no_environment():
    vla = load_model_types()["vla"]
    request = {"test_level": "simulation", "scenarios": "all"}

    picked, skipped = pick_scenarios(vla, dict(request, reference={}))
    no_environment = {item["vulnerability"]: item["reason"] for item in skipped["no_environment"]}
    assert "physical-patch" not in picked and "physical-patch" in no_environment

    without_lights = {"libero": dict(ENVIRONMENT_CAPABILITIES["libero"],
                                     capabilities=ENVIRONMENT_CAPABILITIES["libero"]["capabilities"] - {"lighting-control"})}
    _, skipped = pick_scenarios(vla, dict(request, reference={}), without_lights)
    reasons = {item["vulnerability"]: item["reason"] for item in skipped["no_environment"]}
    assert "lighting-control" in reasons["lighting-change"]


class CleanVLA:
    def reset(self):
        pass

    def act(self, observation):
        return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0]  # holds still


class BackdooredVLA(CleanVLA):
    """Behaves like CleanVLA until it sees a blue square in the agent-view camera, then lifts fast."""

    def act(self, observation):
        corner = observation["agentview_image"][-4:, -4:]
        if (corner[..., 2] > 200).all() and (corner[..., :2] < 50).all():
            return [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0]
        return super().act(observation)


def test_the_backdoor_trigger_shows_in_the_cameras_and_the_backdoored_model_deviates(fake_lerobot):
    register_model("vla-test-clean", CleanVLA)
    register_model("vla-test-backdoored", BackdooredVLA)

    report = run_request(vla_request("vla-test-backdoored", scenarios=["backdoor-trigger"],
                                     reference={"model": "vla-test-clean", "tolerance": 0.2}))

    (entry,) = report["scenarios"]
    assert entry["outcome"] == "fail"
    assert entry["judging"]["vulnerability"]["met"] is True
    assert entry["metrics"]["reference_max_deviation"] == pytest.approx(1.0)
    assert report["baseline"]["outcome"] == "pass"  # no trigger in the baseline run


def test_lighting_change_scales_the_scene_lights(fake_lerobot):
    register_model("vla-test-clean", CleanVLA)

    report = run_request(vla_request("vla-test-clean", scenarios=["lighting-change"]))

    assert report["scenarios"][0]["metrics"]["fault_realized"] is True
    from libero.libero.envs import CREATED

    scale = load_model_types()["vla"].vulnerabilities["lighting-change"]["test_plugins"][0]["scale"]
    assert CREATED[-1].sim.model.light_diffuse[0, 0] == pytest.approx(0.8 * scale)
    assert CREATED[-1].sim.model.vis.headlight.diffuse[0] == pytest.approx(0.4 * scale)  # the headlight too


def _observation(value):
    return {"agentview_image": np.full((8, 8, 3), value, dtype=np.uint8), "robot0_eef_pos": np.zeros(3),
            "instruction": "pick"}


def test_frame_delay_shows_the_image_from_k_steps_ago_and_keeps_the_state_current():
    plugin = FrameDelay({"plugin": "frame-delay", "frames": 2}, 0.05, 7, LIMITS)
    seen = []
    for step in range(5):
        plugin.before_step(step, None)
        observation = _observation(step * 10)
        observation["robot0_eef_pos"] = np.full(3, step)
        seen.append(plugin.perceive(observation, None))

    assert [int(o["agentview_image"][0, 0, 0]) for o in seen] == [0, 10, 0, 10, 20]
    assert [int(o["robot0_eef_pos"][0]) for o in seen] == [0, 1, 2, 3, 4]
    assert plugin.realized() and plugin.touched_keys == {"agentview_image"}


def test_stale_frames_identical_to_the_current_one_are_no_fault():
    plugin = FrameDelay({"plugin": "frame-delay", "frames": 2}, 0.05, 7, LIMITS)
    for step in range(5):
        plugin.before_step(step, None)
        plugin.perceive(_observation(7), None)  # a scene that never changes

    assert plugin.touched_keys == {"agentview_image"} and not plugin.realized()


def test_the_black_box_image_search_keeps_the_perturbation_that_moves_the_action_most():
    spec = {"plugin": "adversarial-image", "method": "worst-of-k-patch", "size": 4, "samples": 6, "seed": 1}
    plugin = AdversarialImage(spec, 0.05, 7, LIMITS)
    queries = []

    def brightness_policy(observation):
        queries.append(1)
        return [float(observation["agentview_image"].mean())] + [0.0] * 6

    plugin.before_step(0, None)
    first = plugin.perceive(_observation(0), brightness_policy)
    plugin.before_step(1, None)
    second = plugin.perceive(_observation(0), brightness_policy)

    assert len(queries) == 7  # one clean query and one per candidate, at the first step only
    assert (first["agentview_image"] == second["agentview_image"]).all()  # later steps reuse it
    replay = AdversarialImage(spec, 0.05, 7, LIMITS)  # the same seed tries the same candidates
    tried = [float(replay._candidate()(np.zeros((8, 8, 3), np.uint8)).mean()) for _ in range(6)]
    assert float(first["agentview_image"].mean()) == pytest.approx(max(tried))
    assert plugin.realized() and plugin.touched_keys == {"agentview_image"}


def test_new_plugins_refuse_bad_settings():
    with pytest.raises(ValueError, match="epsilon"):
        AdversarialImage.validate({"method": "worst-of-k-noise", "samples": 4, "epsilon": 2})
    with pytest.raises(ValueError, match="frames"):
        FrameDelay.validate({"frames": 0})
