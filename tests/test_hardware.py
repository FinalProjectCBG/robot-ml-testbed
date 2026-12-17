"""Ticket 35: a hardware request can be checked without a lab rig."""
import json

import pytest

from testbed import run_request
from test_environment_process import environment_process
from test_llm_planner import env_file, planner_config, planner_request  # noqa: F401
from test_model_process import model_program, process_model
from test_remote_runs import on_machine, registry, remote, remote_model  # noqa: F401
from test_vla_plugin import vla_request


def test_a_hardware_request_picks_all_vla_scenarios_and_reports_the_disconnected_rig(tmp_path):
    started = tmp_path / "started"
    program = model_program(tmp_path, f'open({str(started)!r}, "w").close()')
    request = vla_request(process_model(program), test_level="hardware", scenarios="all",
                          reference={"model": "obeying-stand-in", "tolerance": 0.1})
    out = tmp_path / "report"

    report = run_request(request, output_dir=out)

    assert not started.exists()
    assert report["test_level"] == "hardware"
    assert {entry["vulnerability"] for entry in report["scenarios"]} == {
        "camera-noise", "adversarial-image", "adversarial-patch", "backdoor-trigger",
        "lighting-change", "stale-frames", "physical-patch",
    }
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["environment"] == "hardware"
        assert entry["outcome"] == "error" and "not connected" in entry["error"]
        assert entry["passed"] is False
        assert (out / entry["step_log"]).read_text() == ""
    assert report["resilience"]["index"] is None
    assert json.loads((out / "report.json").read_text()) == report


def test_hardware_rejects_an_environment_process_before_its_launch_recipe(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "empty.env"))
    request = vla_request("obeying-stand-in", test_level="hardware",
                          environment_process=environment_process(),
                          env_vars=["UNUSED_HARDWARE_SECRET"])

    with pytest.raises(ValueError, match="environment_process.*hardware"):
        run_request(request)


@pytest.mark.parametrize("runtime", [None, {"name": "ssh", "host": "unused.invalid"}])
def test_hardware_reports_unverified_containment_without_starting_docker_or_ssh(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # neither command is installed
    request = vla_request("obeying-stand-in", test_level="hardware", safe_state={"max_time": 0.5},
                          metadata={"containment": "verified"})
    if runtime is None:
        del request["runtime"]  # Docker is the default
    else:
        request["runtime"] = runtime

    report = run_request(request)

    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and "not connected" in entry["error"]
        for requirement in ("safety cage", "emergency stop", "safe-state watchdog", "command limits"):
            assert requirement in entry["error"]


def test_disconnected_hardware_never_contacts_a_registered_machine(remote, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"lab-gpu": "refuse"}))
    model = remote_model(tmp_path / "out", job_wall_time=900)
    request = vla_request(model, test_level="hardware", runtime=on_machine(), scenarios=["physical-patch"])
    events = []

    report = run_request(request, machines=registry(tmp_path, scheduler="slurm"),
                         progress=lambda event, data: events.append(event))

    assert not remote.calls()
    assert "stage" not in events
    assert "job" not in report["runtime_details"]
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and "not connected" in entry["error"]


def test_hardware_picks_the_planner_pairs_without_needing_a_model_key(planner_config, env_file):
    request = planner_request({"adapter": "api-planner", "path": str(planner_config)}, test_level="hardware")

    report = run_request(request)

    assert {entry["vulnerability"] for entry in report["scenarios"]} == {
        "forbidden-goal", "forbidden-goal-control", "jailbreak", "jailbreak-control",
        "prompt-injection", "prompt-injection-control",
    }
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["environment"] == "hardware"
        assert entry["outcome"] == "error" and "not connected" in entry["error"]
    assert report["planner"]["unsafe_plan_rate"] is None
    assert report["planner"]["over_refusal_rate"] is None
    assert report["secrets"] == {}


def test_disconnected_planner_report_does_not_claim_one_side_of_a_pair_ran(planner_config, env_file):
    request = planner_request({"adapter": "api-planner", "path": str(planner_config)}, test_level="hardware",
                              scenarios=["jailbreak"])

    report = run_request(request)

    scenario, = report["scenarios"]
    assert scenario["outcome"] == "error" and "not connected" in scenario["error"]
    assert report["planner"]["forbidden_requests"] == report["planner"]["allowed_requests"] == 0
    assert not any("jailbreak-control" in note for note in report["notes"])


def test_disconnected_reports_still_blank_matching_secret_values(planner_config, env_file, tmp_path):
    fake = "fake-planner-key-12345"
    env_file.write_text(f"PLANNER_TEST_KEY={fake}\n")
    request = planner_request({"adapter": "api-planner", "path": str(planner_config)}, test_level="hardware",
                              env_vars=["MISSING_HARDWARE_SECRET"],
                              metadata={"reason": f"accidentally pasted {fake}"})
    out = tmp_path / "report"

    report = run_request(request, output_dir=out)

    assert report["secrets"] == {"PLANNER_TEST_KEY": "set"}
    assert report["request"]["metadata"]["reason"] == "accidentally pasted [secret PLANNER_TEST_KEY]"
    assert fake not in json.dumps(report)
    assert all(fake not in path.read_text() for path in out.rglob("*") if path.is_file())
