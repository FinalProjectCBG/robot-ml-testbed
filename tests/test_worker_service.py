"""Exercise the worker CLI against a temporary host, fake HTTPS lab and fake systemd."""
import configparser
import getpass
import http.client
import json
import os
import secrets
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import pool_worker
from test_pool_isolation import runtime  # noqa: F401


ORIGIN = "https://lab.example"
IMAGE = "sha256:" + "b" * 64
INSTALL = ["--install", "--origin", ORIGIN, "--image", IMAGE, "--gpu-mib", "8192"]
UNIT = "robot-testbed-worker.service"


@pytest.fixture
def machine(tmp_path, monkeypatch, runtime):
    from testbed import worker_service

    root = tmp_path.resolve()
    unit = root / "etc/systemd/system" / UNIT
    unit.parent.mkdir(parents=True)
    (root / "var/lib").mkdir(parents=True)
    python = root / "opt/worker/.venv/bin/python"
    script = root / "opt/worker/scripts/pool_worker.py"
    (script.parent.parent / "testbed").mkdir(parents=True)
    for executable in python, script:
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.touch(0o755)
    host = SimpleNamespace(root=root, unit=unit, state=root / "var/lib/robot-testbed-worker",
                           cred=root / "etc/robot-testbed-worker/identity.cred", python=python, script=script,
                           code=secrets.token_urlsafe(32), token=secrets.token_urlsafe(32), prompts=[],
                           requests=[], commands=[], sealed={}, fail=None, lose_seal=False, status=201,
                           runtime=runtime, reports=[], claim_status=503, check_status=200, other_unit=False)

    class Connection:
        def __init__(self, address, timeout):
            assert address == "lab.example"

        def request(self, method, path, data, headers):
            assert method == "POST" and headers["Origin"] == ORIGIN
            self.path = path
            host.requests.append(path)
            if path == "/api/worker/enroll":
                assert json.loads(data) == {"platform": "linux", "code": host.code}
                assert "Authorization" not in headers
            else:
                assert headers["Authorization"] == "Bearer " + host.token
                if path == "/api/worker/check-in":
                    host.reports.append(json.loads(data))
                else:
                    assert path == "/api/worker/claim"

        def getresponse(self):
            if self.path == "/api/worker/check-in":
                limits = {"cache_gib": 50, "executors": 3, "downloads": 1}
                return SimpleNamespace(status=host.check_status, read=lambda: json.dumps(
                    {"cleanup_required": False, "limits": limits}).encode())
            if self.path == "/api/worker/claim":
                return SimpleNamespace(status=host.claim_status)
            return SimpleNamespace(status=host.status, read=lambda: json.dumps(
                {"id": "a" * 32, "token": host.token}).encode())

        def close(self):
            pass

    run_cli = subprocess.run

    def run(command, **options):
        if command[0] == str(runtime / "docker"):
            return run_cli(command, **options)
        host.commands.append(command)
        assert options["check"] and options["stdout"] == subprocess.PIPE
        assert options["stderr"] in (subprocess.DEVNULL, subprocess.PIPE)
        assert not options.get("shell") and options["timeout"] > 0
        assert host.code not in str(options["env"]) and host.token not in str(options["env"])
        if host.fail in command:
            raise subprocess.CalledProcessError(1, command, stderr=host.token.encode())
        result = b""
        if command[0] == "/usr/bin/systemd-creds":
            assert command[-2:] == ["-", "-"] and "--name=identity" in command
            if "encrypt" in command:
                assert "--with-key=host" in command
                if host.lose_seal and host.token.encode() in options["input"]:
                    raise subprocess.CalledProcessError(1, command)
                result = secrets.token_hex(64).encode()
                host.sealed[result] = options["input"]
            else:
                assert "decrypt" in command
                result = host.sealed[options["input"]]
        else:
            assert command[0] == "/usr/bin/systemctl"
            if "list-unit-files" in command and host.other_unit:
                result = b"robot-testbed-worker.service enabled enabled"
        return SimpleNamespace(stdout=result)

    def invoke(argv):
        monkeypatch.setattr(sys, "argv", [str(script), *argv])
        try:
            return pool_worker.main() or 0
        except SystemExit as exc:
            return exc.code

    host.invoke = invoke
    monkeypatch.setattr(worker_service, "ROOT", root)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setattr(pool_worker, "__file__", str(script))
    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0, 1}, raising=False)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: host.prompts.append(prompt) or host.code)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    monkeypatch.setattr(subprocess, "run", run)
    return host


def test_one_command_enrolls_once_and_enables_an_encrypted_boot_service(machine, capsys):
    host = machine
    assert host.invoke(INSTALL) == 0
    assert len(host.prompts) == 1
    assert host.requests == ["/api/worker/enroll"]
    assert host.state.stat().st_mode & 0o777 == 0o700
    assert host.cred.parent.stat().st_mode & 0o777 == 0o700
    assert host.cred.stat().st_mode & 0o777 == 0o600
    assert host.token.encode() in host.sealed[host.cred.read_bytes()]
    unit = host.unit.read_text()
    assert f"LoadCredentialEncrypted=identity:{host.cred}" in unit
    assert f"ExecStart={host.python} -I -B {host.script} --service" in unit
    assert "WantedBy=multi-user.target" in unit
    assert "ProtectSystem=strict" in unit.splitlines()
    assert f"ReadWritePaths={host.state}" in unit.splitlines()
    assert "Restart=on-failure" in unit and "RestartSec=" in unit
    # Comments and settings in the wrong section have no effect on the service.
    active = configparser.ConfigParser(interpolation=None)
    active.optionxform = str
    active.read_string(unit)
    assert active["Unit"]["Wants"] == "network-online.target"
    assert active["Unit"]["After"] == "network-online.target docker.service"
    service = active["Service"]
    assert service["Type"] == "exec"
    assert service["LoadCredentialEncrypted"] == f"identity:{host.cred}"
    assert service["ExecStart"] == f"{host.python} -I -B {host.script} --service"
    assert service["Restart"] == "on-failure" and service["RestartSec"] == "15s"
    assert service["RestartPreventExitStatus"] == "77"
    assert service["UMask"] == "0077" and service["LimitCORE"] == "0"
    assert service["NoNewPrivileges"] == "yes" and service["PrivateTmp"] == "yes"
    assert service["ProtectSystem"] == "strict" and service["ReadWritePaths"] == str(host.state)
    assert active["Install"]["WantedBy"] == "multi-user.target"
    assert host.commands[-2:] == [["/usr/bin/systemctl", "daemon-reload"],
                                  ["/usr/bin/systemctl", "enable", "--now", UNIT]]
    captured = capsys.readouterr()
    for secret in host.code, host.token:
        assert secret not in captured.out + captured.err + repr(host.commands) + repr(os.environ)
        assert all(secret.encode() not in p.read_bytes() for p in host.root.rglob("*") if p.is_file())


def test_retry_after_service_manager_failure_reuses_identity_and_never_changes_lab(machine, capsys):
    host = machine
    host.fail = "daemon-reload"
    assert host.invoke(INSTALL) != 0
    saved = host.cred.read_bytes()
    host.fail = None
    assert host.invoke(INSTALL) == 0
    assert host.invoke(INSTALL) == 0
    assert host.commands[-1] == ["/usr/bin/systemctl", "enable", "--now", UNIT]
    host.commands.clear()
    assert host.invoke([*INSTALL, "--origin", "https://other.example"]) != 0
    assert not any("enable" in cmd for cmd in host.commands)
    assert host.cred.read_bytes() == saved
    assert len(host.prompts) == 1 and host.requests == ["/api/worker/enroll"]
    captured = capsys.readouterr()
    assert host.token not in captured.out + captured.err


@pytest.mark.parametrize("conflict", ["unit", "dangling-unit", "config-link", "public-state", "python",
                                      "directive", "writable-checkout", "python-link", "credential-link"])
def test_install_refuses_untrusted_paths_before_consuming_a_code(machine, monkeypatch, conflict):
    host = machine
    other = host.root / "other"
    other.mkdir(mode=0o700)
    if conflict == "unit":
        host.unit.write_bytes(b"unrelated")
    elif conflict == "dangling-unit":
        host.unit.symlink_to(other / "new")
    elif conflict == "config-link":
        host.cred.parent.symlink_to(other)
    elif conflict == "public-state":
        host.state.mkdir()
        host.state.chmod(0o755)
    elif conflict == "python":
        host.python.chmod(0o777)
    elif conflict == "directive":
        bad = host.script.with_name("pool%u\nExecStart=bad.py")
        host.script.rename(bad)
        monkeypatch.setattr(pool_worker, "__file__", str(bad))
    elif conflict == "writable-checkout":
        host.script.parent.parent.chmod(0o777)
    elif conflict == "python-link":
        other.chmod(0o777)
        host.python.rename(other / "python")
        host.python.symlink_to(other / "python")
    elif conflict == "credential-link":
        host.cred.parent.mkdir(mode=0o700)
        host.cred.symlink_to(other / "new")

    assert host.invoke(INSTALL) != 0
    assert not host.prompts and not host.requests
    assert not any("enable" in cmd for cmd in host.commands)
    assert not (other / "new").exists()
    if conflict == "unit":
        assert host.unit.read_bytes() == b"unrelated"


@pytest.mark.parametrize("mode", [INSTALL, ["--service"]], ids=["install", "service"])
def test_installed_modes_reject_writable_worker_source_before_project_import(tmp_path, mode):
    from pathlib import Path

    script = tmp_path / "scripts" / "pool_worker.py"
    script.parent.mkdir()
    script.write_bytes(Path(pool_worker.__file__).read_bytes())
    package = tmp_path / "testbed"
    package.mkdir()
    imported = tmp_path / "imported"
    (package / "__init__.py").write_text(f"open({str(imported)!r}, 'w').close()\n")
    unsafe = package / "worker_service.py"
    unsafe.write_text("# untrusted\n")
    unsafe.chmod(0o666)
    run = subprocess.run([sys.executable, "-I", "-B", str(script), *mode], capture_output=True, timeout=5)
    assert run.returncode != 0
    assert not imported.exists()
    assert b"Untrusted worker source" in run.stderr and b"Traceback" not in run.stderr


def test_installer_rejects_writable_module_before_consuming_a_code(machine):
    package = machine.script.parent.parent / "testbed"
    package.mkdir(exist_ok=True)
    module = package / "worker_service.py"
    module.write_text("# untrusted\n")
    module.chmod(0o666)
    assert machine.invoke(INSTALL) != 0
    assert not machine.prompts and not machine.requests and not machine.commands


@pytest.mark.parametrize("mode", [INSTALL, ["--service"]], ids=["install", "service"])
def test_installed_worker_imports_only_the_verified_package_from_checkout(tmp_path, mode):
    from pathlib import Path

    script = tmp_path / "scripts" / "pool_worker.py"
    script.parent.mkdir()
    script.write_bytes(Path(pool_worker.__file__).read_bytes())
    package = tmp_path / "testbed"
    package.mkdir()
    (package / "__init__.py").write_text("import json\nraise SystemExit('trusted package reached')\n")
    shadow = tmp_path / "json.py"
    shadow.write_text("raise SystemExit('writable module imported')\n")
    shadow.chmod(0o666)
    run = subprocess.run([sys.executable, "-I", "-B", str(script), *mode], capture_output=True, timeout=5)
    assert run.stderr.strip() == b"trusted package reached"


def test_setup_checks_host_encryption_before_prompting_and_blocks_ambiguous_reenrollment(machine):
    host = machine
    host.fail = "encrypt"
    assert host.invoke(INSTALL) != 0
    assert not host.requests and not host.prompts
    host.fail = None
    host.status = 401
    assert host.invoke(INSTALL) != 0
    assert len(host.prompts) == 1 and not host.cred.exists()
    host.status = 201
    host.lose_seal = True
    assert host.invoke(INSTALL) != 0
    assert len(host.prompts) == 2 and not host.cred.exists()
    host.lose_seal = False
    assert host.invoke(INSTALL) != 0
    assert len(host.prompts) == 2 and not host.unit.exists()
    assert not any("enable" in cmd for cmd in host.commands)


@pytest.fixture
def installed(machine, monkeypatch):
    host = machine
    assert host.invoke(INSTALL) == 0
    (host.runtime / "containers").write_text("{}")
    (host.runtime / "owner").write_text((host.state / "instance-id").read_text())
    directory = host.root / "run/credentials" / UNIT
    directory.mkdir(mode=0o700, parents=True)
    host.runtime_cred = directory / "identity"
    host.runtime_cred.write_bytes(host.sealed[host.cred.read_bytes()])
    host.runtime_cred.chmod(0o400)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(directory))
    return host


def test_failed_isolation_blocks_claims_even_after_passing_offline_test(installed):
    host = installed
    result = host.runtime / "result"
    result.write_text(json.dumps(dict(json.loads(result.read_text()), isolation=False, offline=True)))
    host.requests.clear()
    assert host.invoke(["--service"]) == 1
    assert host.requests == ["/api/worker/check-in"]
    assert not host.reports[-1]["isolation"] and not host.reports[-1]["clean"]


def test_service_restarts_after_contact_loss_rechecks_before_claim_and_never_prompts(installed, capsys):
    host = installed
    assert host.invoke(["--service"]) == 1
    assert host.requests[:3] == ["/api/worker/enroll", "/api/worker/check-in", "/api/worker/claim"]
    first = host.reports[0]
    assert first["isolation"] and first["offline"] and first["gpu_mib"] == [8192]
    host.requests.clear()
    (host.runtime / "result").write_text('{"isolation":true,"offline":false}')
    assert host.invoke(["--service"]) == 1
    assert host.requests == ["/api/worker/check-in"]
    assert not host.reports[-1]["offline"] and not host.reports[-1]["clean"]
    assert (host.runtime / "commands").read_text().count(" start ") == 2
    assert len(host.prompts) == 1
    captured = capsys.readouterr()
    assert host.token not in captured.out + captured.err + (host.runtime / "commands").read_text()


@pytest.mark.parametrize("stage", ["check", "claim"])
def test_revocation_is_terminal_even_during_service(installed, stage, capsys):
    host = installed
    if stage == "check":
        host.check_status = 401
    else:
        host.claim_status = 401
    assert host.invoke(["--service"]) == 77
    assert "RestartPreventExitStatus=77" in host.unit.read_text()
    final = "/api/worker/check-in" if stage == "check" else "/api/worker/claim"
    assert host.requests[-1] == final
    assert len(host.prompts) == 1 and host.requests.count("/api/worker/enroll") == 1
    captured = capsys.readouterr()
    assert "revoked" in captured.err and host.token not in captured.err


@pytest.mark.parametrize("damage", ["marker", "credential", "token", "permissions", "origin", "image", "gpu"])
def test_missing_or_damaged_identity_never_prompts_or_contacts_the_lab(installed, damage, monkeypatch, capsys):
    host = installed
    host.requests.clear()
    if damage == "marker":
        (host.state / "instance-id").write_text("0" * 32)
    elif damage == "credential":
        host.runtime_cred.unlink()
    elif damage == "permissions":
        host.runtime_cred.chmod(0o644)
    else:
        broken = {"token": "bad", "origin": "http://127.0.0.1:1", "image": "latest", "gpu": [True]}
        settings = json.loads(host.runtime_cred.read_bytes())
        settings["gpu_mib" if damage == "gpu" else damage] = broken[damage]
        host.runtime_cred.chmod(0o600)
        host.runtime_cred.write_text(json.dumps(settings))
        host.runtime_cred.chmod(0o400)
    # Never actually contact the network, including on a malformed loopback origin.
    monkeypatch.setattr(http.client, "HTTPConnection", lambda *_a, **_k: pytest.fail("insecure service request"))
    assert host.invoke(["--service"]) != 0
    assert len(host.prompts) == 1 and not host.requests
    assert not (host.runtime / "commands").exists()
    captured = capsys.readouterr()
    assert host.token not in captured.err and "Traceback" not in captured.err


@pytest.mark.parametrize("conflict", ["existing", "drop-in", "unknown-state", "lost-config", "lost-marker"])
def test_installer_rejects_existing_service_or_stale_state_before_enrollment(machine, conflict):
    host = machine
    if conflict == "existing":
        host.other_unit = True
    elif conflict == "drop-in":
        host.unit.with_name(UNIT + ".d").mkdir()
    elif conflict == "unknown-state":
        host.state.mkdir(mode=0o700)
        (host.state / "cache").mkdir()
    else:
        assert host.invoke(INSTALL) == 0
        if conflict == "lost-config":
            host.cred.unlink()
        else:
            (host.state / "instance-id").unlink()
        host.prompts.clear()
        host.requests.clear()
        host.commands.clear()
    assert host.invoke(INSTALL) != 0
    assert not host.prompts and not host.requests
    assert not any("enable" in cmd for cmd in host.commands)


def test_failed_unit_flush_never_publishes_partial_file_and_retry_needs_no_code(machine, monkeypatch):
    import stat

    host = machine
    sync = os.fsync

    def disk_full(fd):
        if host.cred.exists() and stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("disk full")
        sync(fd)

    with monkeypatch.context() as patches:
        patches.setattr(os, "fsync", disk_full)
        assert host.invoke(INSTALL) != 0
    assert host.cred.is_file() and not host.unit.exists()
    assert not any("enable" in cmd for cmd in host.commands)
    assert host.invoke(INSTALL) == 0
    assert len(host.prompts) == 1 and host.requests == ["/api/worker/enroll"]


def test_malformed_enrollment_response_never_persists_or_activates_a_service(machine, capsys):
    host = machine
    host.token += "\r\nextra"
    assert host.invoke(INSTALL) != 0
    assert not host.cred.exists() and not host.unit.exists()
    captured = capsys.readouterr()
    assert host.token not in captured.out + captured.err and "Traceback" not in captured.err


def test_invalid_invocation_never_echoes_an_accidental_secret(machine, capsys):
    host = machine
    for flag, secret in (("--code", host.code), ("--token", host.token), ("--gpu-mib", host.code)):
        assert host.invoke([*INSTALL, flag, secret]) != 0
        captured = capsys.readouterr()
        assert secret not in captured.out + captured.err
    assert not host.requests and not host.prompts


def test_failed_setup_reports_actionable_safe_errors(machine, monkeypatch, capsys):
    host = machine
    with monkeypatch.context() as ordinary:
        ordinary.setattr(os, "getuid", lambda: 1000)
        assert host.invoke(INSTALL) != 0
    assert "root" in capsys.readouterr().err
    assert not host.prompts
    host.fail = "encrypt"
    assert host.invoke(INSTALL) != 0
    assert "systemd-creds" in capsys.readouterr().err
    host.fail = None
    host.lose_seal = True
    assert host.invoke(INSTALL) != 0
    assert "Machine pool" in capsys.readouterr().err
    assert host.invoke(INSTALL) != 0
    assert "Machine pool" in capsys.readouterr().err
    assert len(host.prompts) == 1
