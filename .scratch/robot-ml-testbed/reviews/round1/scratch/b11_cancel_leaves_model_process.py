"""Cancel run on a machine with no scheduler: SIGTERM goes to the job's process group only; check whether the model
process (own session) is left running on the remote machine."""
import os, subprocess, sys, threading, time
from harness import setup
tmp, remote, trr = setup("b11")
from testbed import run_request
marker = tmp / "model-pid"
prog = trr.model_program(tmp, f"""\
    import os, time
    open({str(marker)!r}, "w").write(str(os.getpid()))
    def act(observation):
        time.sleep(1000)
        return [0.0, 0.0]
""")
cancel = threading.Event()
model = trr.remote_model(tmp / "remote-scratch" / "runs", path=prog, setup=[], start=trr.wrapped(prog), step=1000, scenario=5000)
def go():
    global report
    report = run_request(trr.request(model, scenarios=["sensor-offset"]), output_dir=tmp / "here",
                         machines=trr.registry(tmp, scheduler="none"), cancel=cancel)
t = threading.Thread(target=go); t.start()
while not marker.exists(): time.sleep(0.2)
time.sleep(2); cancel.set(); t.join(120)
print("run ended:", report["baseline"]["outcome"], "-", (report["baseline"].get("error") or "")[:100])
time.sleep(3)
pid = int(marker.read_text())
alive = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
print("model process", pid, "still alive after cancel:", bool(alive) and not alive.startswith("Z"), alive)
if alive: os.kill(pid, 9)
