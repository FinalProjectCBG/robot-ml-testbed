"""The agent is told each environment's own safety limits, and looser limits are flagged, never silently used.

Found with a live Gemini agent: not told the mock arm's limits, it guessed a Panda robot's
(±2.8973 rad), which would let an arm that overshoots to 2.7 rad pass the sensor-offset test.
"""
import json

import pytest

from testbed.agent import ApprovalGate, list_model_types
from testbed.chat_ui import ChatApp
from testbed.environments import ENVIRONMENTS
from testbed.request import limit_warnings, load_model_types, run_request
from test_chat_agent import ScriptedLLM, call, request, say  # noqa: F401

REFERENCE = {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


def test_the_agent_sees_the_mock_arms_own_limits():
    listing = list_model_types(load_model_types())

    assert listing["environments"]["mock-sim"]["reference_limits"] == REFERENCE
    assert ENVIRONMENTS["mock-sim"]["reference_limits"] == REFERENCE


@pytest.mark.parametrize("limits, flagged", [
    (REFERENCE, []),
    ({"max_joint_velocity": 0.5, "joint_position_range": [-2.0, 2.0]}, []),  # stricter is fine
    ({"max_joint_velocity": 1.0, "joint_position_range": [-2.8973, 2.8973]}, ["joint_position_range"]),
    ({"max_joint_velocity": 2.0, "joint_position_range": [-2.6, 2.6]}, ["max_joint_velocity"]),
])
def test_limits_looser_than_the_environments_are_flagged(limits, flagged):
    warnings = limit_warnings(request(limits=limits), load_model_types())

    assert [w["field"] for w in warnings] == flagged
    for warning in warnings:
        assert "mock-sim" in warning["message"] and "looser" in warning["message"]


def test_a_proposal_with_loose_limits_carries_the_warning_to_the_agent_and_the_page(tmp_path):
    loose = request(limits={"max_joint_velocity": 1.0, "joint_position_range": [-2.8973, 2.8973]})
    llm = ScriptedLLM(call("propose_request", request=loose), say("Proposed."))
    app = ChatApp(llm, out_dir=tmp_path / "runs")

    turn = app.message("Test it.")

    assert turn["proposal"]["warnings"] and "2.6" in turn["proposal"]["warnings"][0]
    tool_result = json.loads(next(block for m in app.session.messages if isinstance(m["content"], list)
                                  for block in m["content"] if block.get("type") == "tool_result")["content"])
    assert tool_result["warnings"] == turn["proposal"]["warnings"]  # so the agent can say so or fix it


def test_the_report_notes_loose_limits(tmp_path):
    loose = request(limits={"max_joint_velocity": 1.0, "joint_position_range": [-2.8973, 2.8973]},
                    scenarios=["sensor-noise"])

    report = run_request(loose, output_dir=tmp_path)

    assert any("looser" in note for note in report["notes"])


def test_a_proposal_with_the_reference_limits_has_no_warning():
    proposal = ApprovalGate().propose(request())

    assert proposal.warnings == ()
