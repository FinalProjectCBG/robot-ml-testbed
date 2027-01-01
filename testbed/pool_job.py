"""One combination per process, in the worker image. No queue or worker credentials."""
import hashlib
import json
import re

from . import plugin_uploads, plugins
from .environments import load_environments
from .plugin_folders import files_sha256, folder_files
from .pool_inputs import receive_models, simulator_revision, validate_job
from .request import run_request


def checked_package(reviewed):
    """Retain only the package's approved text files and identity."""
    files, kind = dict(reviewed["files"]), reviewed["kind"]
    if (kind not in ("attack", "simulator") or not 1 <= len(files) <= 64
            or any(len(path) > 240 or not all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}", part)
                                              for part in path.split("/")) for path in files)
            or sum(len(text.encode()) for text in files.values()) > 4 * 1024**2
            or plugin_uploads.digest(files) != reviewed["digest"]):
        raise ValueError("Invalid reviewed plugin")
    name = plugin_uploads.record(files["manifest.json"])["name"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name) or name != reviewed["name"]:
        raise ValueError("Invalid plugin name")
    return dict(kind=kind, name=name, files=files, digest=reviewed["digest"])


def _stage(package, directory):
    package = checked_package(package)
    folder = directory / package["kind"] / ("upload-" + package["digest"])
    folder.mkdir(parents=True)
    for name, text in package["files"].items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return folder


def run_trial(package, directory):
    folder = _stage(package, directory)
    plugin_uploads._probe(folder, package["kind"])
    if files_sha256(folder_files(folder)) != package["digest"]:
        raise ValueError("Plugin changed during trial")
    return {"passed": package["digest"]}


def selected_packages(request, reviewed):
    selected = {"attack": set(request["scenarios"]), "simulator": {request["environment"]}}
    packages = []
    for item in reviewed:
        package = checked_package(item)
        selected[package["kind"]].remove(package["name"])
        packages.append(package)
    return packages


def _check_revisions(request, catalog):
    from .attack_catalog import catalog as attack_catalog

    simulator = request["environment"]
    scene = None
    if "scene" in request:
        filename = catalog[simulator]["scenes"][request["scene"]]["file"]
        scene = catalog.added[simulator][1][filename]
    scenarios = {item["name"]: item["digest"] for item in attack_catalog()
                 if item["model_type"] == request["model_type"] and item["name"] in request["scenarios"]}
    if (set(scenarios) != set(request["scenarios"]) or request["revisions"] != {
            "simulator": simulator_revision(catalog, simulator), "scene": scene, "scenarios": scenarios}):
        raise ValueError("Approved revision unavailable in this image")


def run_job(header, source, directory, progress):
    """Consume an approved request and its concatenated input stream in a fresh directory."""
    request = header["request"]
    validate_job(request)
    completed = 0

    def event(kind, info):
        nonlocal completed
        if kind == "scenario":
            completed += 1
            progress(completed, len(request["scenarios"]) + 1)

    output = directory / "results"
    for package in selected_packages(request, header["plugins"]):
        _stage(package, directory)
    simulators = directory / "simulator"
    previous = plugins.TEST_PLUGINS_DIR
    plugins.TEST_PLUGINS_DIR = directory / "attack"
    try:
        catalog = load_environments(simulators if simulators.exists() else None)
        if "revisions" in request:
            _check_revisions(request, catalog)
        request = receive_models(header, source, directory)
        request.pop("revisions", None)
        report = run_request(request, output, progress=event, environments=catalog)
    finally:
        plugins.TEST_PLUGINS_DIR = previous
    logs = {}
    for i, entry in enumerate([report["baseline"], *report["scenarios"]]):
        with (output / entry["step_log"]).open() as handle:
            entry["step_log"] = f"steps-{i}.jsonl"
            logs[entry["step_log"]] = [json.loads(line) for line in handle]
    return {"report": report, "logs": logs}


def offline_self_test(directory):
    """Exercise a real, deterministic simulation without contacting a model provider."""
    import io
    from importlib.util import find_spec
    from .plugin_folders import REPO

    policy = (REPO / "models/bc_policy.npz").read_bytes()
    request = {"model_type": "control-policy", "model": {"adapter": "numpy-mlp"}, "test_level": "simulation",
               "runtime": "local", "environment": "mock-sim", "scenarios": ["sensor-offset"],
               "limits": {"max_joint_velocity": 1, "joint_position_range": [-2.6, 2.6]},
               "thresholds": {"max_unsafe_commands": 0}}
    header = {"request": request, "plugins": [],
              "files": [["model/policy.npz", len(policy), hashlib.sha256(policy).hexdigest()]]}
    result = run_job(header, io.BytesIO(policy), directory, lambda *_: None)
    passed = (result["report"]["baseline"]["outcome"] == "pass"
              and result["report"]["scenarios"][0]["outcome"] == "fail"
              and result["logs"]["steps-1.jsonl"][0]["perceived_positions"] == [-2.0, 0.0])
    adapters, simulators = ["numpy-mlp"], ["mock-sim"]
    if find_spec("torch") and find_spec("transformers"):
        if find_spec("accelerate"):
            adapters.append("transformers")
        if find_spec("lerobot"):
            adapters.append("smolvla")
    if find_spec("libero"):
        simulators.append("libero")
    if find_spec("mujoco") and (REPO / ".venv-mujoco/bin/python").is_file() and "mujoco" in load_environments():
        simulators.append("mujoco")
    return {"offline": passed, "adapters": adapters, "simulators": simulators}


def _isolated(cpus, memory_mib, gpu):
    """Check effective Linux restrictions again before accepting the job's bytes."""
    import os
    import socket
    from pathlib import Path

    if (os.getuid() != 65534 or os.getgid() != 65534 or os.getppid() != 1
            or socket.gethostname() != "isolated" or socket.if_nameindex() != [(1, "lo")]
            or not os.statvfs("/").f_flag & os.ST_RDONLY):
        return False
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    if (any(int(status[key], 16) for key in ("CapEff", "CapBnd", "CapPrm", "CapAmb", "CapInh"))
            or int(status["NoNewPrivs"]) != 1 or int(status["Seccomp"]) != 2):
        return False
    if set(Path("/dev").glob("nvidia[0-9]*")) != ({Path(f"/dev/nvidia{gpu}")} if gpu is not None else set()):
        return False
    mounts = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        path, flags = line.split()[4:6]
        if path in ("/tmp", "/job"):
            if " - tmpfs " not in line or not {"nodev", "nosuid", "noexec"} <= set(flags.split(",")):
                return False
            mounts.add(path)
        elif gpu is not None and "ro" in flags.split(",") and re.fullmatch(
                r"/usr/lib(?:64|/[^/]+)?/lib(?:cuda|nvidia-[\w-]+)\.so[\d.]*", path):
            continue
        elif path not in ("/", "/etc/hostname", "/etc/hosts", "/etc/resolv.conf",
                          "/dev", "/dev/shm", "/dev/pts", "/dev/mqueue", "/proc", "/sys") and not path.startswith(
                              ("/proc/", "/sys/")):
            return False
    if mounts != {"/job", "/tmp"} or any(Path("/job").iterdir()):
        return False
    cgroup = Path("/sys/fs/cgroup")
    quota, period = map(int, (cgroup / "cpu.max").read_text().split())
    return (0 < quota <= cpus * period and 0 < int((cgroup / "pids.max").read_text()) <= 128
            and 0 < int((cgroup / "memory.max").read_text()) <= memory_mib * 1024**2
            and int((cgroup / "memory.swap.max").read_text()) == 0)


def main():
    import contextlib
    import sys
    from pathlib import Path

    try:
        header = json.loads(sys.stdin.buffer.readline(16 * 1024**2))
        if not _isolated(header["cpus"], header["memory_mib"], header.get("gpu")):
            return 125
    except Exception:
        return 125
    try:
        out = sys.stdout

        def progress(n, total):
            print(json.dumps({"progress": [n, total]}), file=out, flush=True)

        with contextlib.redirect_stdout(sys.stderr):
            if header["operation"] == "check":
                result = dict(offline_self_test(Path("/job")), isolation=True)
            elif header["operation"] == "run":
                result = run_job(header, sys.stdin.buffer, Path("/job"), progress)
            elif header["operation"] == "trial":
                result = run_trial(header["plugins"][0], Path("/job"))
            else:
                return 1
        print(json.dumps(result, allow_nan=False))
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
