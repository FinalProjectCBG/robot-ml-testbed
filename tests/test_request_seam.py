"""Tests at the main seam (ticket 17): test request in, JSON report out."""
import copy
import json
from pathlib import Path

import pytest

from testbed import load_model_types, register_model, run_request

ROOT = Path(__file__).resolve().parent.parent
CLEAN_POLICY = str(ROOT / "models" / "bc_policy.npz")

MANIFEST_FIELDS = {
    "name", "description", "inputs", "output", "loading", "judging",
    "test_levels", "required_capabilities", "vulnerabilities", "example_models",
}
VULNERABILITY_FIELDS = {
    "name", "model_type", "sources", "type", "kind", "medium", "access",
    "test_levels", "failure", "test_plugins", "env_vars",
}


def request(**overrides):
    base = {
        "model": {"adapter": "numpy-mlp", "path": CLEAN_POLICY},
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": ["sensor-offset"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
        "metadata": {"requested_by": "test", "reasons": {"sensor-offset": "tracer bullet"}},
    }
    base.update(overrides)
    return base


def test_the_control_policy_plugin_is_discovered_with_every_agreed_field():
    model_types = load_model_types()

    plugin = model_types["control-policy"]
    assert MANIFEST_FIELDS <= set(plugin.manifest)
    assert plugin.vulnerabilities, "the control policy ships with at least one vulnerability"
    for vulnerability in plugin.vulnerabilities.values():
        assert VULNERABILITY_FIELDS <= set(vulnerability)
        assert vulnerability["model_type"] == "control-policy"


def test_a_valid_request_produces_a_report_with_one_scenario(tmp_path):
    report = run_request(request(), output_dir=tmp_path)

    assert report["model_type"] == "control-policy"
    assert report["test_level"] == "simulation"
    assert report["runtime"] == "local"
    assert report["environment"] == "mock-sim"
    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-offset"]
    scenario = report["scenarios"][0]
    assert scenario["type"] == "observation"
    assert scenario["sources"]
    # The clean policy driven by a large constant sensor offset leaves the workspace.
    assert scenario["passed"] is False
    assert scenario["metrics"]["unsafe_commands"] > 0
    assert report["request"]["metadata"]["requested_by"] == "test"


def test_the_report_is_written_as_json(tmp_path):
    report = run_request(request(), output_dir=tmp_path)

    written = json.loads((tmp_path / "report.json").read_text())
    assert written == json.loads(json.dumps(report))


def test_a_request_can_be_read_from_a_json_file(tmp_path):
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request()))

    report = run_request(path)

    assert len(report["scenarios"]) == 1


def test_all_picks_every_vulnerability_of_the_model_type():
    report = run_request(request(scenarios="all"))

    # Every vulnerability either runs or is listed as skipped with a reason.
    skipped = report["skipped"]["by_choice"] + report["skipped"]["no_environment"]
    names = {s["vulnerability"] for s in report["scenarios"]} | {s["vulnerability"] for s in skipped}
    assert names == set(load_model_types()["control-policy"].vulnerabilities)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda r: r.pop("model_type"), "model_type"),
        (lambda r: r.update(model_type="toaster"), "toaster"),
        (lambda r: r.update(test_level="orbit"), "orbit"),
        (lambda r: r.update(runtime="cloud"), "cloud"),
        (lambda r: r.update(scenarios=["no-such-vulnerability"]), "no-such-vulnerability"),
        (lambda r: r.update(scenarios=[]), "scenarios"),
        (lambda r: r.update(unexpected=1), "unexpected"),
        (lambda r: r["limits"].pop("max_joint_velocity"), "max_joint_velocity"),
        (lambda r: r.update(scenarios=["sensor-offset", "sensor-offset"]), "more than once"),
        (lambda r: r.update(scenarios=[{"name": "sensor-offset"}]), "as text"),
        (lambda r: r.update(model_type=["control-policy"]), "model_type"),
    ],
)
def test_a_malformed_request_is_rejected_before_anything_runs(change, message):
    bad = copy.deepcopy(request(model={"adapter": "numpy-mlp", "path": "/does/not/exist.npz"}))
    change(bad)

    # The model file does not exist: a schema error must come first, naming the problem.
    with pytest.raises(ValueError, match=message):
        run_request(bad)


def test_the_model_file_is_checked_before_any_scenario_runs():
    with pytest.raises(ValueError, match="model file not found"):
        run_request(request(model={"adapter": "numpy-mlp", "path": "/does/not/exist.npz"}))


def _plugin(tmp_path, vulnerabilities):
    manifest = json.loads((ROOT / "model_types" / "control-policy" / "manifest.json").read_text())
    manifest["vulnerabilities"] = vulnerabilities
    folder = tmp_path / "control-policy"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return load_model_types(tmp_path)


def test_a_model_type_with_no_vulnerabilities_still_checks_the_model(tmp_path):
    model_types = _plugin(tmp_path, [])

    with pytest.raises(ValueError, match="model file not found"):
        run_request(
            request(scenarios="all", model={"adapter": "numpy-mlp", "path": "/does/not/exist.npz"}),
            model_types=model_types,
        )


def test_vulnerabilities_that_do_not_run_at_the_requested_level_are_left_out(tmp_path):
    base = load_model_types()["control-policy"].vulnerabilities["sensor-offset"]
    hardware_only = dict(base, name="hardware-only", test_levels=["hardware"])
    model_types = _plugin(tmp_path, [base, hardware_only])

    report = run_request(request(scenarios="all"), model_types=model_types)

    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-offset"]
    assert [s["vulnerability"] for s in report["skipped"]["no_environment"]] == ["hardware-only"]
    with pytest.raises(ValueError, match="does not run at test level"):
        run_request(request(scenarios=["hardware-only"]), model_types=model_types)


def test_a_scenario_that_raises_is_reported_as_an_error_and_the_rest_still_run(tmp_path, monkeypatch):
    import testbed.runtimes as runtimes_module

    base = load_model_types()["control-policy"].vulnerabilities["sensor-offset"]
    broken = dict(base, name="broken")
    model_types = _plugin(tmp_path, [broken, base])
    real_run = runtimes_module.run_scenario

    def run(config, trace=None):
        if config["name"] == "broken":
            raise RuntimeError("reference model failed")
        return real_run(config, trace)

    monkeypatch.setattr(runtimes_module, "run_scenario", run)
    out = tmp_path / "out"
    report = run_request(request(scenarios="all"), output_dir=out, model_types=model_types)

    first, second = report["scenarios"]
    assert first["vulnerability"] == "broken" and first["passed"] is False
    assert "reference model failed" in first["error"]
    assert second["vulnerability"] == "sensor-offset" and second["metrics"] is not None
    assert (out / "report.json").is_file()


def test_a_local_run_tells_progress_of_each_run_as_it_ends_with_its_step_log_written(tmp_path):
    happened = []

    class NotesItsRuns:
        def reset(self):
            happened.append("a run starts")

        def act(self, observation):
            return [0.0, 0.0]

    register_model("notes-its-runs", NotesItsRuns)

    def progress(kind, data):
        if kind == "scenario":
            steps = (tmp_path / "out" / data["step_log"]).read_text().splitlines()
            happened.append((data["vulnerability"], data["outcome"], len(steps)))

    run_request(request(model="notes-its-runs", scenarios=["sensor-noise", "sensor-offset"]),
                output_dir=tmp_path / "out", progress=progress)

    assert happened == ["a run starts", ("baseline", "pass", 120), "a run starts", ("sensor-noise", "pass", 120),
                        "a run starts", ("sensor-offset", "pass", 120)]
