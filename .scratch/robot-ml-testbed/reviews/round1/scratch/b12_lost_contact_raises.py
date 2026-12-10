"""Lost contact mid-run (3 failed polls): _follow returns a reason, but run() then calls collect over the same dead
connection, which raises RuntimeFailure: the whole run fails (no report, no per-scenario error outcome), and the job
is left running unannounced."""
import json, os, threading, time
from harness import setup
tmp, remote, trr = setup("b12")
from testbed import run_request
marker = tmp / "started"
prog = trr.model_program(tmp, f"""\
    import time
    open({str(marker)!r}, "w").write("1")
    def act(observation):
        time.sleep(0.05)
        return [0.0, 0.0]
""")
model = trr.remote_model(tmp / "remote-scratch" / "runs", path=prog, setup=[], start=trr.wrapped(prog))
def cut():
    while not marker.exists(): time.sleep(0.1)
    os.environ["FAKE_SSH_MODES"] = json.dumps({"lab-gpu": "refuse"})
threading.Thread(target=cut, daemon=True).start()
try:
    report = run_request(trr.request(model, scenarios=["sensor-offset", "stuck-joint"]), output_dir=tmp / "here",
                         machines=trr.registry(tmp, scheduler="none"))
    print("report baseline:", report["baseline"]["outcome"], report["baseline"].get("error"))
except Exception as e:
    print("run_request raised", type(e).__name__, ":", str(e)[:300])
