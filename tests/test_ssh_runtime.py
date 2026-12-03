"""Ticket 25: a request runs on a remote Linux machine over SSH, with or without Docker there.

Most tests put a fake `ssh` first on PATH: it runs the remote command here, with HOME set
to a folder standing in for the remote machine's home, and logs what it was given.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

from testbed import load_model_types, run_request
from testbed import secrets

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}
FAKE = "sk-test-0123456789abcdef"
FAKE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAfakekeymaterial\n-----END OPENSSH PRIVATE KEY-----\n"

FAKE_SSH = textwrap.dedent(
    """\
    import json, os, subprocess, sys, time
    args, host, identity = sys.argv[1:], None, None
    while args:
        arg = args.pop(0)
        if arg == "--":
            host = args.pop(0)
            break
        if arg in ("-p", "-i", "-o", "-l", "-F"):
            value = args.pop(0)
            if arg == "-i":
                identity = {"text": open(value).read(), "mode": oct(os.stat(value).st_mode & 0o777), "path": value}
            continue
        if not arg.startswith("-"):
            host = arg
            break
    command = " ".join(args)
    with open(os.environ["FAKE_SSH_LOG"], "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "host": host, "identity": identity}) + "\\n")
    mode = os.environ.get("FAKE_SSH_MODE", "ok")
    if mode == "refuse":
        sys.stderr.write("ssh: connect to host " + host + " port 22: Connection refused\\n")
        sys.exit(255)
    if mode == "hang":
        time.sleep(60)
    env = {"HOME": os.environ["FAKE_SSH_HOME"], "PATH": os.environ["PATH"]}
    if os.environ.get("DOCKER_HOST"):
        env["DOCKER_HOST"] = os.environ["DOCKER_HOST"]
    sys.exit(subprocess.run(["sh", "-c", command], env=env).returncode)
    """
)


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A fake remote machine: returns (its home folder, a function giving the ssh calls made)."""
    bin_dir, home, log = tmp_path / "bin", tmp_path / "remote-home", tmp_path / "ssh-log.jsonl"
    bin_dir.mkdir()
    home.mkdir()
    (bin_dir / "fake_ssh.py").write_text(FAKE_SSH)
    ssh = bin_dir / "ssh"  # a shell wrapper: the Python path may contain spaces, which a #! line cannot
    ssh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir / "fake_ssh.py"}" "$@"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SSH_HOME", str(home))
    monkeypatch.setenv("FAKE_SSH_LOG", str(log))
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return home, calls


def ssh(**options):
    return {"name": "ssh", "host": "lab-gpu", "python": sys.executable, **options}


def request(**extra):
    base = {
        "model": CLEAN,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": ssh(),
        "scenarios": ["sensor-offset", "stuck-joint"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    base.update(extra)
    return base


def _approx(value):
    if isinstance(value, float):
        return pytest.approx(value, rel=1e-9, abs=1e-12)
    if isinstance(value, dict):
        return {key: _approx(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_approx(item) for item in value]
    return value


def test_a_request_over_ssh_runs_on_the_remote_machine_and_matches_a_local_run(remote, tmp_path):
    home, calls = remote

    local = run_request(request(runtime="local"), output_dir=tmp_path / "local")
    over_ssh = run_request(request(), output_dir=tmp_path / "ssh")

    assert over_ssh["runtime"] == "ssh"
    assert over_ssh["runtime_details"] == {"name": "ssh", "host": "lab-gpu", "python": sys.executable}
    for key in ("baseline", "scenarios", "summary", "resilience", "skipped", "model"):
        assert over_ssh[key] == _approx(local[key]), key
    for entry in [over_ssh["baseline"]] + over_ssh["scenarios"]:
        remote_steps = (tmp_path / "ssh" / entry["step_log"]).read_text().splitlines()
        local_steps = (tmp_path / "local" / entry["step_log"]).read_text().splitlines()
        assert [json.loads(s) for s in remote_steps] == _approx([json.loads(s) for s in local_steps])
    assert {call["host"] for call in calls()} == {"lab-gpu"}
    cache = home / ".cache" / "robot-testbed"
    assert len(list((cache / "models").iterdir())) == 1  # the model file, by its hash
    assert (next((cache / "code").iterdir()) / "testbed" / "worker.py").is_file()


def test_code_and_models_already_on_the_remote_machine_are_not_sent_again(remote):
    _, calls = remote
    run_request(request(scenarios=["sensor-offset"]))
    first = len(calls())

    run_request(request(scenarios=["sensor-offset"]))

    assert len(calls()) - first == first - 1  # the second request skips the upload


def test_a_refused_connection_is_an_error_outcome_with_the_reason(remote, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_MODE", "refuse")

    report = run_request(request())

    assert report["baseline"]["outcome"] == "error"
    for entry in report["scenarios"]:
        assert entry["outcome"] == "error"
        assert "lab-gpu" in entry["error"] and "Connection refused" in entry["error"]


def test_a_connection_that_hangs_ends_as_an_error_after_the_timeout(remote, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_MODE", "hang")
    started = time.monotonic()

    report = run_request(request(runtime=ssh(timeout=1)))

    assert time.monotonic() - started < 20
    assert report["baseline"]["outcome"] == "error"
    assert "did not finish within 1 s" in report["scenarios"][0]["error"]


def test_the_real_ssh_command_to_a_closed_port_fails_fast_as_an_error(monkeypatch, tmp_path):
    if shutil.which("ssh") is None:
        pytest.skip("no ssh command")
    started = time.monotonic()

    report = run_request(request(runtime=ssh(host="127.0.0.1", port=1, connect_timeout=5), scenarios=["sensor-offset"]))

    assert time.monotonic() - started < 30
    assert report["baseline"]["outcome"] == "error"
    assert "127.0.0.1" in report["scenarios"][0]["error"]


def _env_reading_plugin(tmp_path):
    """A copy of the stand-in plugin with a model that reports, in its error, the variables it sees."""
    folder = tmp_path / "plugins" / "stand-in"
    shutil.copytree(ROOT / "model_types" / "stand-in", folder)
    code = (folder / "models.py").read_text()
    code += textwrap.dedent(
        """

        class _ReadsItsEnvironment:
            def reset(self):
                pass

            def act(self, observation):
                import os
                raise RuntimeError("key=" + os.environ.get("FAKE_API_KEY", "absent")
                                   + " ssh=" + os.environ.get("LAB_SSH_KEY", "absent"))


        MODELS = {"ssh-test-steady": Steady, "env-reader": _ReadsItsEnvironment}
        """
    )  # new names: the repository's stand-in plugin already registered its own
    (folder / "models.py").write_text(code)
    return load_model_types(tmp_path / "plugins")


def test_secrets_reach_the_remote_model_through_stdin_and_the_key_only_reaches_ssh(remote, tmp_path):
    _, calls = remote
    model_types = _env_reading_plugin(tmp_path)
    secrets.set_secret("FAKE_API_KEY", FAKE)
    secrets.set_secret("LAB_SSH_KEY", base64.b64encode(FAKE_KEY.encode()).decode())
    stand_in = request(
        model="env-reader", model_type="stand-in", scenarios=["sensor-noise"], env_vars=["FAKE_API_KEY"],
        reference={"model": "ssh-test-steady", "tolerance": 0.1}, runtime=ssh(identity_secret="LAB_SSH_KEY"),
    )

    report = run_request(stand_in, model_types=model_types)

    text = json.dumps(report)
    assert "key=[secret FAKE_API_KEY] ssh=absent" in text  # the model got its key, and never the SSH key
    assert report["secrets"] == {"FAKE_API_KEY": "set", "LAB_SSH_KEY": "set"}
    for call in calls():
        assert not any(FAKE in arg for arg in call["argv"])
        assert call["identity"]["text"] == FAKE_KEY and call["identity"]["mode"] == "0o600"
        assert "-i" in call["argv"]
    assert not Path(calls()[0]["identity"]["path"]).exists()  # the key file is removed afterwards


def test_a_key_secret_that_is_not_a_base64_private_key_is_an_error_with_the_reason(remote):
    secrets.set_secret("LAB_SSH_KEY", "not-a-key-at-all")

    report = run_request(request(runtime=ssh(identity_secret="LAB_SSH_KEY")))

    assert report["baseline"]["outcome"] == "error"
    assert "LAB_SSH_KEY" in report["scenarios"][0]["error"] and "private key" in report["scenarios"][0]["error"]


@pytest.mark.parametrize(
    "runtime, message",
    [
        ({"name": "ssh"}, "host"),
        (ssh(host="-oProxyCommand=boom"), "host"),
        (ssh(host="lab gpu"), "host"),
        (ssh(port=0), "port"),
        (ssh(identity_secret="lower"), "name"),
        (ssh(timeout=-1), "timeout"),
        (ssh(docker="yes"), "docker"),
        (ssh(colour="blue"), "colour"),
        ({"name": "local", "host": "x"}, "takes no settings"),
        ({"host": "x"}, "name"),
        ("ssh", "host"),
    ],
)
def test_bad_runtime_settings_are_rejected_before_anything_runs(runtime, message):
    with pytest.raises(ValueError, match=message):
        run_request(request(runtime=runtime))


def test_a_model_registered_only_in_this_process_is_refused():
    from testbed import register_model

    class HostOnly:
        def reset(self):
            pass

        def act(self, observation):
            return [0.0, 0.0]

    register_model("host-only-ssh-model", HostOnly)

    with pytest.raises(ValueError, match="local runtime"):
        run_request(request(model="host-only-ssh-model"))


def _docker_available():
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def test_with_docker_the_remote_run_happens_in_a_container():
    from testbed.runtimes import RUNTIMES

    runtime = RUNTIMES["ssh"](load_model_types()["control-policy"], ssh(docker=True))

    script = runtime.run_script("abc123")
    assert "docker run" in script and "--network none" in script
    assert runtime.describe()["image"].startswith("robot-testbed-base:")


@pytest.mark.skipif(not _docker_available(), reason="Docker is not running")
def test_with_docker_on_the_remote_machine_the_report_matches_a_local_run(remote, monkeypatch):
    # The fake remote home has no Docker settings: point it at this machine's Docker.
    endpoint = subprocess.run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                              capture_output=True, text=True).stdout.strip()
    monkeypatch.setenv("DOCKER_HOST", os.environ.get("DOCKER_HOST") or endpoint)
    # Docker Desktop shares the user's folders but not the system temp folder pytest uses.
    home = Path(tempfile.mkdtemp(prefix=".ssh-test-home-", dir=ROOT))
    monkeypatch.setenv("FAKE_SSH_HOME", str(home))
    local = run_request(request(runtime="local", scenarios=["sensor-offset"]))

    try:
        in_docker = run_request(request(runtime=ssh(docker=True), scenarios=["sensor-offset"]))
    finally:
        shutil.rmtree(home)

    assert in_docker["baseline"]["outcome"] != "error", in_docker["baseline"].get("error")
    for key in ("baseline", "scenarios", "summary"):
        assert in_docker[key] == _approx(local[key]), key


def test_without_a_port_ssh_keeps_the_port_from_its_own_config(remote):
    _, calls = remote

    run_request(request(scenarios=["sensor-offset"]))
    run_request(request(scenarios=["sensor-offset"], runtime=ssh(port=2222)))

    first, last = calls()[0]["argv"], calls()[-1]["argv"]
    assert "-p" not in first  # an ~/.ssh/config alias's Port would win
    assert last[last.index("-p") + 1] == "2222"


def test_only_the_requests_own_plugin_is_sent(remote, tmp_path):
    home, _ = remote
    folder = tmp_path / "plugins" / "renamed-stand-in"  # another folder name, same type name
    shutil.copytree(ROOT / "model_types" / "stand-in", folder)
    model_types = load_model_types(tmp_path / "plugins")

    report = run_request(
        request(model="stand-in-steady", model_type="stand-in", scenarios=["sensor-noise"],
                reference={"model": "stand-in-steady", "tolerance": 0.1}),
        model_types=model_types,
    )

    assert report["baseline"]["outcome"] == "pass", report["baseline"].get("error")
    code = next((home / ".cache" / "robot-testbed" / "code").iterdir())
    assert [p.name for p in (code / "model_types").iterdir()] == ["renamed-stand-in"]


def test_a_runtime_written_for_the_one_argument_interface_still_works(monkeypatch):
    from testbed import runtimes
    from testbed.runtimes import LocalRuntime

    class OldStyle(LocalRuntime):
        name = "old-style"

        def __init__(self, model_type):
            super().__init__(model_type)

    monkeypatch.setitem(runtimes.RUNTIMES, "old-style", OldStyle)

    report = run_request(request(runtime="old-style", scenarios=["sensor-offset"]))

    assert report["runtime"] == "old-style"
