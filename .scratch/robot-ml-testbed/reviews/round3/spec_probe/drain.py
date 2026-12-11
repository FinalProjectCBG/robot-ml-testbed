# Probe: does the last poll's 1 MB cap lose the end of a step log when the job is already done?
import json, tempfile, threading
from pathlib import Path
from testbed import remote_job
from testbed.remote_runs import MachineJob, Redactor

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / "run"; log = folder / "runs/00-baseline"; log.mkdir(parents=True)
    lines = [json.dumps({"step": i, "pad": "x" * 9000}) + "\n" for i in range(220)]  # ~2 MB, like VLA frames
    (log / "trace.jsonl").write_text("".join(lines))
    remote_job._write_json(folder / "status.json", {"stage": "done"})
    (folder / "job-id").write_text("pid:999999")
    job = MachineJob.__new__(MachineJob)
    job.machine = type("M", (), {"name": "m"})(); job.scheduler = None; job.poll_interval = 0.01
    job.job = "pid 1"; job.run_folder = str(folder); job.live_shown = False; job.redact = Redactor({})
    def call(command, what, data=None):
        assert command == "poll"
        return remote_job.poll(folder, data["offsets"], data["stages_from"])
    job._job_call = call
    live = Path(tmp) / "live"
    why = job._follow([{}], ["baseline"], live, lambda *a, **k: None, threading.Event(), {"time_limits": {}})
    got = job._trace(live, 0, "baseline")
    print("ended:", why, "| steps written remotely:", len(lines), "| steps copied back:", len(got))

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / "run"; log = folder / "runs/00-baseline"; log.mkdir(parents=True)
    lines = [json.dumps({"step": i, "pad": "x" * (3_000_000 if i == 5 else 100)}) + "\n" for i in range(20)]
    (log / "trace.jsonl").write_text("".join(lines))
    remote_job._write_json(folder / "status.json", {"stage": "done"})
    (folder / "job-id").write_text("pid:999999")
    job._job_call = lambda c, w, d=None: remote_job.poll(folder, d["offsets"], d["stages_from"]); job.run_folder = str(folder)
    live = Path(tmp) / "live"
    why = job._follow([{}], ["baseline"], live, lambda *a, **k: None, threading.Event(), {"time_limits": {}})
    print("big line case:", why, len(lines), len(job._trace(live, 0, "baseline")))
