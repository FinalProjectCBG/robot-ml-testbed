"""RemoteMachine.call (read-only tools, survey, poll, submit, collect) on timeout kills only the ssh client with
subprocess.run's kill, not its process group: what it started keeps running (with real ssh and no pty, the remote
command also keeps running). run_command, by contrast, uses killpg."""
import sys, time
from harness import setup
tmp, remote, trr = setup("b04")
from testbed.machines import load_machines
m = load_machines({"machines": [{"name": "lab", "host": "lab", "python": sys.executable}]})["lab"]
t = time.time()
print("call ->", m.call("sleep 3; touch ~/still-ran", timeout=1), f"after {time.time()-t:.1f}s")
time.sleep(4)
print("remote command finished anyway after the timeout:", (remote.home / "still-ran").exists())
