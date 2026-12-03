"""Ticket 23: runtimes behind one interface; Docker is the default."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import testbed.runtimes as runtimes
from testbed import load_model_types, run_request
from testbed.runtimes import DockerRuntime, LocalRuntime, RuntimeFailure, register_runtime

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}


def request(**extra):
    base = {
        "model": CLEAN,
        "model_type": "control-policy",
        "test_level": "simulation",
        "scenarios": ["sensor-offset"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    base.update(extra)
    return base


class Recording(LocalRuntime):
    """A runtime added from outside the testbed: runs locally and remembers what it was given."""

    name = "recording"
    batches = []

    def describe(self):
        return {"name": self.name, "host": "here"}

    def run(self, configs, secrets=None):
        Recording.batches.append([config["name"] for config in configs])
        return super().run(configs, secrets)


def test_omitting_the_runtime_uses_docker(monkeypatch):
    class DockerStandIn(Recording):
        name = "docker"

    monkeypatch.setitem(runtimes.RUNTIMES, "docker", DockerStandIn)

    report = run_request(request())

    assert report["runtime"] == "docker"
    assert "runtime" not in report["request"]  # the request is recorded as written


def test_a_new_runtime_is_added_without_changing_the_picker_runner_or_report(monkeypatch):
    monkeypatch.setitem(runtimes.RUNTIMES, "recording", None)  # removed again after the test
    runtimes.RUNTIMES.pop("recording")
    register_runtime("recording", Recording)
    Recording.batches.clear()

    report = run_request(request(runtime="recording", scenarios=["sensor-offset", "stuck-joint"]))

    assert Recording.batches == [["baseline", "sensor-offset", "stuck-joint"]]  # the whole request in one batch
    assert report["runtime"] == "recording" and report["runtime_details"] == {"name": "recording", "host": "here"}
    assert [entry["outcome"] for entry in report["scenarios"]] == ["fail", "pass"]


def test_a_runtime_that_breaks_turns_every_run_into_an_error_and_keeps_the_report(monkeypatch):
    class Broken(LocalRuntime):
        name = "local"

        def run(self, configs, secrets=None):
            raise RuntimeFailure("the container was killed")

    monkeypatch.setitem(runtimes.RUNTIMES, "local", Broken)

    report = run_request(request(runtime="local"))

    assert report["baseline"]["outcome"] == "error"
    assert [entry["error"] for entry in report["scenarios"]] == ["the container was killed"]


def test_docker_that_is_not_installed_is_reported_before_anything_runs(monkeypatch):
    def no_docker(*args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(runtimes.subprocess, "run", no_docker)

    with pytest.raises(ValueError, match="docker"):
        run_request(request(runtime="docker"))


def _plugin(tmp_path, runtime):
    manifest = json.loads((ROOT / "model_types" / "stand-in" / "manifest.json").read_text())
    manifest["runtime"] = runtime
    folder = tmp_path / "stand-in"
    shutil.copytree(ROOT / "model_types" / "stand-in", folder)
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


def test_a_plugin_can_name_its_docker_image(tmp_path):
    _plugin(tmp_path, {"docker": {"image": "lab/vla-runtime:1"}})
    model_type = load_model_types(tmp_path)["stand-in"]

    runtime = DockerRuntime(model_type)

    assert runtime.describe()["image"] == "lab/vla-runtime:1"
    command = runtime.command([{"name": "x", "dut": CLEAN}])
    assert "lab/vla-runtime:1" in command and "--network" in command
    assert f"type=bind,source={CLEAN['path']},target={CLEAN['path']},readonly" in command


def test_a_plugin_can_ship_a_dockerfile_for_its_runs(tmp_path):
    folder = _plugin(tmp_path, {"docker": {"dockerfile": "Dockerfile"}})
    (folder / "Dockerfile").write_text("FROM python:3.9-slim\n")

    runtime = DockerRuntime(load_model_types(tmp_path)["stand-in"])

    assert runtime.describe()["image"].startswith("robot-testbed-stand-in:")


@pytest.mark.parametrize(
    "runtime, message",
    [
        ("docker", "object"),
        ({"docker": {"image": 3}}, "image"),
        ({"docker": {"dockerfile": "../Dockerfile"}}, "inside the plugin folder"),
        ({"docker": {"dockerfile": "missing"}}, "missing"),
        ({"podman": {}}, "podman"),
    ],
)
def test_a_bad_runtime_section_is_rejected_when_the_plugin_loads(tmp_path, runtime, message):
    _plugin(tmp_path, runtime)

    with pytest.raises(ValueError, match=message):
        load_model_types(tmp_path)


def _docker_available():
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def _approx(value):
    """Floats compared to 1e-9 relative: the container's Linux maths may differ in the last digit."""
    if isinstance(value, float):
        return pytest.approx(value, rel=1e-9, abs=1e-12)
    if isinstance(value, dict):
        return {key: _approx(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_approx(item) for item in value]
    return value


@pytest.mark.skipif(not _docker_available(), reason="Docker is not running")
def test_docker_smoke_test_matches_the_local_report(tmp_path):
    local = run_request(request(runtime="local"), output_dir=tmp_path / "local")
    docker = run_request(request(runtime="docker"), output_dir=tmp_path / "docker")

    assert docker["runtime"] == "docker" and docker["runtime_details"]["image"].startswith("robot-testbed-base:")
    for key in ("baseline", "scenarios", "summary", "resilience", "skipped", "model"):
        assert docker[key] == _approx(local[key]), key
    for entry in [docker["baseline"]] + docker["scenarios"]:
        steps = [json.loads(line) for line in (tmp_path / "docker" / entry["step_log"]).read_text().splitlines()]
        expected = [json.loads(line) for line in (tmp_path / "local" / entry["step_log"]).read_text().splitlines()]
        assert steps == _approx(expected)


def test_a_model_registered_only_in_this_process_is_refused_by_docker():
    from testbed import register_model

    class HostOnly:
        def reset(self):
            pass

        def act(self, observation):
            return [0.0, 0.0]

    register_model("host-only-model", HostOnly)

    with pytest.raises(ValueError, match="local runtime"):
        run_request(request(model="host-only-model", runtime="docker"))


def test_plugin_models_and_core_stand_ins_are_allowed_in_docker():
    load_model_types()
    runtime = DockerRuntime(load_model_types()["stand-in"])
    runtime._docker = lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, "", "")  # pretend Docker is fine

    runtime.prepare([{"dut": "stand-in-steady"}, {"dut": "obeying-stand-in"}])


def test_a_plugin_can_allow_network_and_set_a_timeout(tmp_path):
    _plugin(tmp_path, {"docker": {"image": "lab/planner:1", "network": True, "timeout": 30}})

    runtime = DockerRuntime(load_model_types(tmp_path)["stand-in"])

    assert "--network" not in runtime.command([{"name": "x", "dut": "stand-in-steady"}])
    assert runtime.timeout == 30


def test_a_docker_run_that_times_out_is_a_runtime_failure(monkeypatch):
    runtime = DockerRuntime(load_model_types()["stand-in"])

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("docker", kwargs.get("timeout"))

    monkeypatch.setattr(runtimes.subprocess, "run", slow)
    with pytest.raises(RuntimeFailure, match="did not finish"):
        runtime.run([{"name": "x", "dut": "stand-in-steady"}])


def test_printing_during_a_run_does_not_mix_with_the_results(monkeypatch, capsys):
    import io
    import sys

    from testbed import worker

    def noisy(configs):
        print("loading weights...")
        return []

    monkeypatch.setattr(worker, "run_batch", noisy)
    monkeypatch.setattr(sys, "stdin", io.StringIO("[]"))

    worker.main()

    out, err = capsys.readouterr()
    assert json.loads(out) == {"results": []}
    assert "loading weights" in err


def test_a_request_can_pick_one_of_the_plugins_image_variants(tmp_path):
    folder = _plugin(tmp_path, {"docker": {"dockerfile": "Dockerfile", "gpus": True,
                                           "variants": {"cpu": {"dockerfile": "Dockerfile.cpu", "gpus": False}}}})
    (folder / "Dockerfile").write_text("FROM nvidia/cuda\n")
    (folder / "Dockerfile.cpu").write_text("FROM python:3.12-slim\n")
    model_type = load_model_types(tmp_path)["stand-in"]

    default, cpu = DockerRuntime(model_type), DockerRuntime(model_type, {"variant": "cpu"})

    assert "--gpus" in default.command([{"name": "x", "dut": CLEAN}])
    assert "--gpus" not in cpu.command([{"name": "x", "dut": CLEAN}])
    assert cpu.describe()["image"] != default.describe()["image"] and cpu.describe()["variant"] == "cpu"
    with pytest.raises(ValueError, match="no image variant 'tpu'.*cpu"):
        DockerRuntime(model_type, {"variant": "tpu"})
    with pytest.raises(ValueError, match="variant"):
        DockerRuntime.check_settings({"image": "x"})


def test_a_bad_image_variant_is_rejected_when_the_plugin_loads(tmp_path):
    _plugin(tmp_path, {"docker": {"variants": {"cpu": {"dockerfile": "missing.cpu"}}}})

    with pytest.raises(ValueError, match="missing.cpu"):
        load_model_types(tmp_path)
