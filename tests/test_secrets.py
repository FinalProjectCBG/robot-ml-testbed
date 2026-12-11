"""Ticket 24: secrets are named, never shown, and blanked wherever they could be written."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import testbed.runtimes as runtimes
from testbed import register_model, run_request
from testbed import secrets

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}
FAKE = "sk-test-0123456789abcdef"  # a known fake value that must never be written anywhere


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "home" / ".env"
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(path))
    return path


class _EchoesTheKey:
    """A model that leaks its key every way it can: prints it, and crashes with it in the message."""

    def reset(self):
        self.calls = 0

    def act(self, observation):
        key = os.environ["FAKE_API_KEY"]
        print(f"using key {key}")
        self.calls += 1
        if self.calls == 5:
            raise RuntimeError(f"the API rejected key {key}")
        return [0.1, 0.0]


register_model("echoes-the-key", _EchoesTheKey)


def request(**extra):
    base = {
        "model": CLEAN,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": ["sensor-noise"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
        "env_vars": ["FAKE_API_KEY"],
    }
    base.update(extra)
    return base


def test_a_run_that_needs_a_missing_secret_fails_before_starting(env_file, monkeypatch):
    started = []
    monkeypatch.setattr(runtimes.LocalRuntime, "run", lambda self, configs, secrets=None: started.append(1))

    with pytest.raises(ValueError, match="FAKE_API_KEY"):
        run_request(request())
    assert started == []


def test_a_secret_set_only_in_the_shell_environment_does_not_count(env_file, monkeypatch):
    monkeypatch.setenv("FAKE_API_KEY", FAKE)

    with pytest.raises(ValueError, match="FAKE_API_KEY"):
        run_request(request())


def test_a_secret_the_model_echoes_never_appears_in_any_log_trace_or_report(env_file, tmp_path, capfd):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    out = tmp_path / "out"

    report = run_request(request(model="echoes-the-key"), output_dir=out)

    printed = capfd.readouterr()
    written = [path.read_text() for path in out.rglob("*") if path.is_file()]
    for text in [printed.out, printed.err, json.dumps(report)] + written:
        assert FAKE not in text
    assert "[secret FAKE_API_KEY]" in (out / "report.json").read_text()  # blanked, not dropped
    assert report["secrets"] == {"FAKE_API_KEY": "set"}
    assert report["baseline"]["outcome"] == "fail"  # it crashed at its fifth command


def test_the_manifest_and_vulnerabilities_can_name_secrets_too(env_file, tmp_path):
    import shutil

    manifest = json.loads((ROOT / "model_types" / "stand-in" / "manifest.json").read_text())
    manifest["env_vars"] = ["TYPE_KEY"]
    manifest["vulnerabilities"][1]["env_vars"] = ["NOISE_KEY"]
    shutil.copytree(ROOT / "model_types" / "stand-in", tmp_path / "plugins" / "stand-in")
    (tmp_path / "plugins" / "stand-in" / "manifest.json").write_text(json.dumps(manifest))
    from testbed import load_model_types

    model_types = load_model_types(tmp_path / "plugins")
    stand_in = dict(request(), model="stand-in-steady", model_type="stand-in", env_vars=[],
                    scenarios=["sensor-noise"], reference={"model": "stand-in-steady", "tolerance": 0.1})
    secrets.set_secret("TYPE_KEY", "type-secret-value")

    with pytest.raises(ValueError, match="NOISE_KEY"):
        run_request(stand_in, model_types=model_types)
    secrets.set_secret("NOISE_KEY", "noise-secret-value")
    report = run_request(stand_in, model_types=model_types)
    assert report["secrets"] == {"NOISE_KEY": "set", "TYPE_KEY": "set"}


def test_the_listing_shows_names_and_status_only(env_file):
    secrets.set_secret("FAKE_API_KEY", FAKE)

    listing = secrets.status(["FAKE_API_KEY", "OTHER_KEY"])

    assert listing == {"FAKE_API_KEY": "set", "OTHER_KEY": "missing"}
    assert FAKE not in json.dumps(listing)


def test_the_env_file_is_private_and_outside_the_repository(env_file, monkeypatch):
    secrets.set_secret("FAKE_API_KEY", FAKE)

    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(ROOT / ".env"))
    with pytest.raises(ValueError, match="outside the repository"):
        secrets.set_secret("FAKE_API_KEY", FAKE)


@pytest.mark.parametrize("name", ["lower", "1STARTS_WITH_DIGIT", "HAS-DASH", ""])
def test_bad_variable_names_are_rejected(env_file, name):
    with pytest.raises(ValueError, match="name"):
        run_request(request(env_vars=[name]))


def test_a_value_too_short_to_blank_reliably_is_refused(env_file):
    with pytest.raises(ValueError, match="short"):
        secrets.set_secret("FAKE_API_KEY", "abc")


def _cli(env_file, *args, stdin=""):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "manage_secrets.py"), *args],
        input=stdin, capture_output=True, text=True,
        env=dict(os.environ, ROBOT_TESTBED_ENV_FILE=str(env_file)),
    )


def test_the_hidden_input_command_stores_a_value_without_echoing_it(env_file):
    done = _cli(env_file, "set", "FAKE_API_KEY", stdin=FAKE + "\n")

    assert done.returncode == 0, done.stderr
    assert FAKE not in done.stdout and FAKE not in done.stderr
    assert secrets.status(["FAKE_API_KEY"]) == {"FAKE_API_KEY": "set"}


def test_the_command_takes_no_value_on_the_command_line(env_file):
    # A value typed as an argument would land in the shell history, so there is no way to pass one.
    done = _cli(env_file, "set", "FAKE_API_KEY", FAKE)

    assert done.returncode != 0
    assert secrets.status(["FAKE_API_KEY"]) == {"FAKE_API_KEY": "missing"}


def test_the_command_lists_names_and_status_only(env_file):
    secrets.set_secret("FAKE_API_KEY", FAKE)

    done = _cli(env_file, "list")

    assert "FAKE_API_KEY" in done.stdout and "set" in done.stdout
    assert FAKE not in done.stdout


def test_docker_gets_secret_names_on_its_command_line_and_values_only_in_its_environment(env_file, monkeypatch):
    from testbed import load_model_types
    from testbed.runtimes import DockerRuntime

    seen = {}

    def fake_run(args, **kwargs):
        seen["args"], seen["env"] = args, kwargs.get("env")
        return subprocess.CompletedProcess(args, 0, json.dumps({"results": [{"error": "x", "trace": []}]}), "")

    monkeypatch.setattr(runtimes.subprocess, "run", fake_run)
    DockerRuntime(load_model_types()["control-policy"]).run([{"name": "x", "dut": CLEAN}], {"FAKE_API_KEY": FAKE})

    assert "FAKE_API_KEY" in seen["args"] and not any(FAKE in arg for arg in seen["args"])
    assert seen["env"]["FAKE_API_KEY"] == FAKE


@pytest.mark.parametrize("value", ['"quoted-value"', "  padded-value ", "it's-a-key", "back\\slash-key", "ключ-секрет"])
def test_any_value_reads_back_exactly_as_it_was_set(env_file, value):
    secrets.set_secret("FAKE_API_KEY", value)

    assert secrets.resolve(["FAKE_API_KEY"]) == {"FAKE_API_KEY": value}


@pytest.mark.parametrize("value", ["back\\slash-key", "it's-a-key\"", "ключ-секрет"])
def test_escaped_forms_of_a_secret_are_blanked_too(value):
    redact = secrets.Redactor({"FAKE_API_KEY": value})

    text = redact(json.dumps({"error": repr(RuntimeError(f"bad key {value}")), "raw": value}))

    assert value not in text and repr(value)[1:-1] not in text and json.dumps(value)[1:-1] not in text


# Values whose repr() differs from what JSON writes: both kinds of quote, a control character.
@pytest.mark.parametrize("value", ["it's-a-\"key\"-value", "bell\x07-in-the-key", "delete\x7f-in-the-key"])
def test_a_secret_in_an_error_message_as_repr_writes_it_is_blanked(value):
    redact = secrets.Redactor({"FAKE_API_KEY": value})

    text = redact(repr(RuntimeError(f"bad key {value}")))  # how a job reports an error it did not expect

    assert text == "RuntimeError('bad key [secret FAKE_API_KEY]')"


def test_a_request_needing_no_secrets_never_reads_the_secrets_file(monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(ROOT / ".env"))  # a wrong place, but unused

    report = run_request(request(env_vars=[]))

    assert report["secrets"] == {}
