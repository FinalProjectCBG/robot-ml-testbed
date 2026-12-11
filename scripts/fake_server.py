"""Start and stop the fake remote machine: a Docker container with an SSH server, a Python with numpy and fake Slurm.

    python scripts/fake_server.py start [--port 2232]   # build the image if needed, then start it
    python scripts/fake_server.py status
    python scripts/fake_server.py stop                  # stop and remove the container (the image and keys stay)

The container listens for SSH on 127.0.0.1 only. It has its own SSH key and host key, made here
with ssh-keygen and kept in ~/.config/robot-ml-testbed/fake-server/ (never in ~/.ssh, which this
script neither reads nor writes). That folder also gets:

    ssh_config            the host alias bgu-cluster (127.0.0.1, the port, the key, known_hosts)
    known_hosts           the container's own host key, so ssh checks it strictly and asks nothing
    remote-machines.json  the testbed's remote machine entry "bgu-cluster" (the fake server standing in for the BGU cluster), which gives ssh that config (-F)

so `python scripts/chat_ui.py --machines ~/.config/robot-ml-testbed/fake-server/remote-machines.json`
or `python scripts/record_demo.py --flow remote` can use it. Your own ~/.ssh/config is not touched.

The image (docker/fake-server/) is built from the local python:3.12-slim-bookworm image, with
openssh-server, procps and Debian's python3-numpy from apt; it holds a stand-in VLA model and a
stand-in simulator under /home/tester (see config/fake-server-demo.json).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from testbed.machines import load_machines  # noqa: E402

CONTEXT = ROOT / "docker" / "fake-server"
ALIAS = "bgu-cluster"
MACHINE = "bgu-cluster"
CONTAINER = "robot-testbed-fake-server"
LABEL = "robot-testbed.fake-server"
USER = "tester"
PYTHON = "/usr/bin/python3"  # Debian's Python, which has numpy from apt
MODEL_FOLDER = "/home/tester/models"
DEFAULT_PORT = 2232
READY_TIMEOUT = 60


def default_folder():
    return Path.home() / ".config" / "robot-ml-testbed" / "fake-server"


def check_folder(folder):
    """The key folder, resolved; ValueError if it is ~/.ssh, lies in it, or holds it (also through symlinks)."""
    folder = Path(os.path.abspath(os.path.expanduser(str(folder))))
    real = Path(os.path.realpath(folder))
    ssh = Path(os.path.realpath(Path.home() / ".ssh"))
    for path in (folder, real):
        if path == ssh or ssh in path.parents or path in ssh.parents:
            raise ValueError(f"the fake server's key folder {folder} must not be ~/.ssh, lie in it or hold it: "
                             "its keys are its own, kept apart from yours")
    return folder


def image():
    """The image's tag, named by the content of docker/fake-server/, so a change builds a new one."""
    digest = hashlib.sha256()
    for path in sorted(p for p in CONTEXT.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(path.relative_to(CONTEXT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return f"robot-testbed-fake-server:{digest.hexdigest()[:12]}"


def _quoted(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def ssh_config_text(folder, port):
    return (f"# Written by scripts/fake_server.py for the testbed's fake remote machine; your own ssh config is not read.\n"
            f"Host {ALIAS}\n"
            f"  HostName 127.0.0.1\n"
            f"  Port {port}\n"
            f"  User {USER}\n"
            f"  IdentityFile {_quoted(folder / 'id_ed25519')}\n"
            f"  IdentitiesOnly yes\n"
            f"  IdentityAgent none\n"
            f"  UserKnownHostsFile {_quoted(folder / 'known_hosts')}\n"
            f"  GlobalKnownHostsFile /dev/null\n"
            f"  StrictHostKeyChecking yes\n"
            f"  PasswordAuthentication no\n"
            f"  LogLevel ERROR\n")


def current_port(folder):
    """The port the key folder's ssh config was last written for (DEFAULT_PORT if there is none yet)."""
    config = Path(folder) / "ssh_config"
    if config.is_file():
        for line in config.read_text().splitlines():
            words = line.split()
            if len(words) == 2 and words[0] == "Port" and words[1].isdigit():
                return int(words[1])
    return DEFAULT_PORT


def machines_config(folder):
    return {"machines": [{"name": MACHINE, "host": ALIAS, "ssh_config": str(folder / "ssh_config"),
                          "python": PYTHON, "folders": [MODEL_FOLDER]}]}


def _keygen(path, comment):
    if not path.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(path)], check=True,
                       stdin=subprocess.DEVNULL)
    os.chmod(path, 0o600)


def _write(path, text):
    partial = path.with_name(path.name + ".part")
    partial.write_text(text)
    os.replace(partial, path)


def prepare(folder, port=DEFAULT_PORT):
    """Make the key folder (mode 0700) with the server's keys (kept if there), its ssh config, known_hosts and the
    testbed's machine entry for it."""
    folder = check_folder(folder)
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    _keygen(folder / "id_ed25519", "robot-testbed fake server: client key")
    _keygen(folder / "ssh_host_ed25519_key", "robot-testbed fake server: host key")
    host_key = (folder / "ssh_host_ed25519_key.pub").read_text().split()[:2]
    where = "127.0.0.1" if port == 22 else f"[127.0.0.1]:{port}"  # how ssh looks the host up in known_hosts
    _write(folder / "known_hosts", f"{where} {' '.join(host_key)}\n")
    _write(folder / "ssh_config", ssh_config_text(folder, port))
    _write(folder / "remote-machines.json", json.dumps(machines_config(folder), indent=2) + "\n")
    return folder


def _docker(*args, check=True, capture=True):
    done = subprocess.run(["docker", *args], capture_output=capture, text=True)
    if check and done.returncode != 0:
        raise SystemExit(f"docker {' '.join(args[:2])} failed: {(done.stderr or '').strip()[-1000:]}")
    return done


def _ours():
    """Whether a container named CONTAINER is there: None if not, else whether this script started it."""
    done = _docker("container", "inspect", "-f", f'{{{{index .Config.Labels "{LABEL}"}}}}', CONTAINER, check=False)
    if done.returncode != 0:
        return None
    return done.stdout.strip() == "1"


def build():
    tag = image()
    if _docker("image", "inspect", tag, check=False).returncode != 0:
        print(f"Building {tag} from the local python:3.12-slim-bookworm image (apt installs openssh-server, "
              "procps and python3-numpy)...")
        _docker("build", "-t", tag, "-f", str(CONTEXT / "Dockerfile"), str(CONTEXT), capture=False)
    return tag


def start(folder=None, port=DEFAULT_PORT):
    """Start the fake server on 127.0.0.1:`port`, building its image first if needed; wait until ssh gets in."""
    folder = prepare(folder or default_folder(), port)
    tag = build()
    ours = _ours()
    if ours is False:
        raise SystemExit(f"a container named {CONTAINER} is there that this script did not start: it is left as it "
                         "is; remove or rename it first")
    if ours:
        _docker("rm", "-f", CONTAINER)
    _docker("create", "--name", CONTAINER, "--label", f"{LABEL}=1", "--hostname", MACHINE,
            "-p", f"127.0.0.1:{port}:22", tag)
    for name, there in (("id_ed25519.pub", "authorized_keys"), ("ssh_host_ed25519_key", "ssh_host_ed25519_key"),
                        ("ssh_host_ed25519_key.pub", "ssh_host_ed25519_key.pub")):
        _docker("cp", str(folder / name), f"{CONTAINER}:/etc/fake-server/{there}")
    _docker("start", CONTAINER)
    machine = load_machines(folder / "remote-machines.json")[MACHINE]
    deadline = time.monotonic() + READY_TIMEOUT
    while True:
        status = machine.check()
        if status["status"] == "connected":
            break
        if time.monotonic() > deadline:
            raise SystemExit(f"the fake server did not answer over ssh within {READY_TIMEOUT} s: "
                             f"{status.get('detail', status['status'])}")
        time.sleep(0.5)
    print(f"The fake server is up on 127.0.0.1:{port} (container {CONTAINER}, image {tag}).")
    print(f"Its remote machine entry: {folder / 'remote-machines.json'}")
    return folder


def stop():
    """Stop and remove the container, only if this script started it. The image and the key folder stay."""
    ours = _ours()
    if ours is None:
        print(f"No container named {CONTAINER}.")
        return
    if not ours:
        raise SystemExit(f"a container named {CONTAINER} is there that this script did not start: it is left as it is")
    _docker("rm", "-f", CONTAINER)
    print(f"Stopped and removed {CONTAINER}.")


def status():
    ours = _ours()
    if ours is None:
        print(f"No container named {CONTAINER}.")
        return
    state = _docker("container", "inspect", "-f", "{{.State.Status}}", CONTAINER).stdout.strip()
    print(f"{CONTAINER}: {state}" + ("" if ours else " (not started by this script)"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start and stop the testbed's fake remote machine (Docker).")
    parser.add_argument("command", choices=["start", "stop", "status", "build"])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="its SSH port on 127.0.0.1 (default %(default)s)")
    parser.add_argument("--folder", default=None, help="the key folder (default ~/.config/robot-ml-testbed/fake-server)")
    args = parser.parse_args(argv)
    if args.command == "start":
        start(args.folder, args.port)
    elif args.command == "stop":
        stop()
    elif args.command == "status":
        status()
    else:
        print(build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
