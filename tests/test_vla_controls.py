"""Matched VLA controls, approval, and comparison through the public request interfaces."""
import json

import pytest

from scripts.vla_example import Gentle, Place, TriggerResponse, request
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
