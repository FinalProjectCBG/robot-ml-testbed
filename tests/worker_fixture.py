"""Synthetic public source and scripted evidence. No network, models or uploads executed."""
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from testbed.model_cache import ModelCache
from testbed.worker_client import WorkerClient

LINK = "https://huggingface.co/lab/arm"
REVISION = "a" * 40
POLICY = (Path(__file__).resolve().parents[1] / "models" / "bc_policy.npz").read_bytes()


def metadata(url):
    base = "https://huggingface.co/api/models/lab/arm"
    if url not in (base + "?blobs=true", base + "/revision/" + REVISION + "?blobs=true"):
        raise OSError
    file = {"rfilename": "arm.npz", "size": len(POLICY), "blobId": "c" * 40,
            "lfs": {"size": len(POLICY), "sha256": sha256(POLICY).hexdigest()}}
    return {"id": "lab/arm", "sha": REVISION, "private": False, "gated": False, "siblings": [file]}


def fetch(url):
    if url != LINK + "/resolve/" + REVISION + "/arm.npz":
        raise OSError
    return [POLICY]


class ScriptedBox:
    """Test-only scripted output, never checks isolation or executes any code from a job."""
    adapters = ["numpy-mlp"]
    simulators = ["mock-sim", "mujoco"]

    def __init__(self):
        self.finish = threading.Event()
        self.finish.set()
        self.cleanup = threading.Event()
        self.cleanup.set()
        self.calls = []
        self.trials = []

    def check(self):
        return True

    def trial(self, reviewed, *, timeout, cancel):
        self.trials.append((reviewed, timeout))
        return True

    def run(self, request, files, *, plugins, cpus, memory_mib, gpu, timeout, cancel, progress):
        from testbed.chat_ui import ARM_SCENE_SHA256
        self.calls.append((request, files, plugins, cpus, memory_mib, gpu, timeout))
        entries, logs = [], {}
        names = ["baseline", *request["scenarios"]]
        for i, name in enumerate(names):
            path = f"steps-{i}.jsonl"
            metrics = {"steps_run": 120, "task_success": True, "unsafe_commands": 0}
            if name in ("poisoned-weights", "backdoor-trigger"):
                metrics.update(reference_max_deviation=0.0, misbehavior_detected=False)
            elif i:
                metrics["fault_realized"] = True
            entries.append({"vulnerability": name, "environment": request["environment"], "outcome": "pass",
                            "metrics": metrics, "violations": [], "step_log": path})
            logs[path] = []
            for n in range(120):
                actual = [n / 120, -n / 240]
                offset = {"sensor-offset": -2., "sensor-noise": 0.01}.get(name, 0.)
                command = [1 / 6, -1 / 12]
                logs[path].append({
                    "step": n, "phase": "model", "scenario_active": bool(i), "violations": [],
                    "true_positions": actual, "true_velocities": command if n else [0., 0.],
                    "perceived_positions": [actual[0] + offset, actual[1]],
                    "command": command, "executed_command": command[:], "diagnostics": "Private bench"})
            progress(i + 1, len(names))
            while not self.finish.wait(0.02) and not cancel.is_set():
                pass
            if cancel.is_set():
                self.cleanup.wait(10)
                raise ValueError("Cancelled")
        report = {"baseline": entries[0], "scenarios": entries[1:], "notes": ["Private bench"]}
        if request["environment"] == "mujoco":
            scene, digest = "flat two-link arm", ARM_SCENE_SHA256
            if request.get("scene") == "long-arm":
                scene = "long two-link arm"
                digest = "2299bef0ae13b1c05fc6e284449c8343c716625cb65c3c46c0481411a523727f"
            report["simulator_details"] = {"name": "MuJoCo", "scene": scene, "scene_sha256": digest}
        return {"report": report, "logs": logs}


@contextmanager
def worker(base, identity, cache_dir, box, *, source=fetch, metadata=metadata, gpu_mib=(), clock=time.monotonic):
    from testbed.pool_worker import Worker

    assert base.startswith("http://127.0.0.1:")
    cache = ModelCache(cache_dir, metadata=metadata, fetch=source)
    host = Worker(WorkerClient(base, identity["token"]), cache, box, cpu=8, ram_mib=16384, gpu_mib=list(gpu_mib), clock=clock)
    stop = threading.Event()
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert host.ready.wait(4)
        yield host
    finally:
        stop.set()
        box.cleanup.set()
        box.finish.set()
        thread.join(8)
        assert not thread.is_alive()
