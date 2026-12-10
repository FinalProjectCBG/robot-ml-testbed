"""R2-01: a remote step log with more than 1 MiB unread when the job ends is cut short in the report and the
local step log (the poll reads at most MAX_POLL_BYTES per log, and _follow stops at the first 'done' poll).

Run: cd <repo> && .venv/bin/python -m pytest -q -p no:cacheprovider --rootdir $W/round2/scratch \
        $W/round2/scratch/test_r2_big_step_log_truncated.py
"""
import json, sys
from pathlib import Path
REPO = Path(__file__).resolve()
import test_model_types_as_processes as T
from test_remote_runs import on_machine, private_secrets, registry, remote  # noqa: F401
from testbed import run_request

# The stub simulator with NOISY frames (a real camera never compresses to nothing); frames are cut to 64 px a side.
NOISY = T.SIMULATOR.replace(
    "frame = np.zeros((self.size, self.size, 3), dtype=np.uint8)",
    "frame = np.random.default_rng(self.steps).integers(0, 256, (self.size, self.size, 3), dtype=np.uint8)").replace(
    "camera_size=16", "camera_size=64")


def test_big_step_log_is_cut(remote, tmp_path):
    program = T.model_file(tmp_path, T.VLA, "vla.py")
    sim = T.simulator_process(T.model_file(tmp_path, NOISY, "noisy_scene.py"))
    request = lambda model, **kw: T.vla_request(model, environment_process=sim, scenarios=["camera-noise"],
                                                environment_options={"libero": {"camera_size": 64}}, **kw)
    local = run_request(request(T.as_process(program)), output_dir=tmp_path / "local")
    # poll_interval 5 s: the default (remote_runs.POLL_INTERVAL)
    there = run_request(request(T.as_process(program, machine="lab-gpu", output_folder=str(tmp_path / "rr")),
                                runtime=on_machine(poll_interval=5)),
                        output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))
    for entry in [local["baseline"], *local["scenarios"]]:
        a = (tmp_path / "local" / entry["step_log"]).read_text()
        b = (tmp_path / "here" / entry["step_log"]).read_text()
        print(entry.get("vulnerability", "baseline"), "local bytes", len(a), "lines", a.count("\n"), "| remote-run bytes", len(b),
              "lines", b.count("\n"))
    rf = next((tmp_path / "rr").iterdir())
    for p in sorted(rf.glob("runs/*/trace.jsonl")):
        print("on the machine:", p.relative_to(rf), p.stat().st_size, "bytes")
    assert all((tmp_path / "here" / e["step_log"]).read_text() == (tmp_path / "local" / e["step_log"]).read_text()
               for e in [local["baseline"], *local["scenarios"]])
