"""R3: after the job says done, MachineJob._drain polls again and again, with no pause, no limit and no look at Cancel,
for as long as any step log grows. A process the model left behind (no scheduler: nothing reaps it) that keeps
appending to its step log keeps the run 'running' for as long as it writes (forever, for one that never stops); the
user's Cancel run is ignored and the machine gets an unbroken stream of ssh polls. Here the leftover writer stops
after 12 s so the test ends."""
import json, os, threading, time
from testbed import run_request
from test_remote_runs import (private_secrets, registry, remote, remote_model, request, model_program, wrapped,  # noqa
                              on_machine)

MODEL = """\
import os, subprocess, sys
LEFTOVER = '''
import time
end = time.time() + 12
while time.time() < end:
    with open("runs/00-baseline/trace.jsonl", "a") as f:
        f.write("{}\\\\n")
    time.sleep(0.2)
'''
started = [False]
def act(observation):
    if not started[0]:
        started[0] = True
        subprocess.Popen([sys.executable, "-c", LEFTOVER], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return [0.0, 0.0]
"""


def test_drain_never_ends(remote, tmp_path):
    program = model_program(tmp_path, MODEL)
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, path=program, setup=[], start=wrapped(program))
    cancel, done_at = threading.Event(), []

    def press_cancel_when_done():
        while not cancel.is_set():
            for status in outputs.glob("*/status.json"):
                try:
                    if json.loads(status.read_text()).get("stage") == "done":
                        done_at.append(time.monotonic())
                        time.sleep(1)
                        cancel.set()  # the user's Cancel run (ChatApp.cancel sets this event)
                        return
                except ValueError:
                    pass
            time.sleep(0.05)

    threading.Thread(target=press_cancel_when_done, daemon=True).start()
    report = run_request(request(model, scenarios=["sensor-offset"]), output_dir=tmp_path / "here",
                         machines=registry(tmp_path, scheduler="none"), cancel=cancel)
    cancel.set()
    waited = time.monotonic() - done_at[0]
    polls = [c for c in remote.calls() if " poll " in " ".join(c["argv"])]
    print(f"run_request returned {waited:.1f} s after the job wrote done (Cancel pressed 1 s after it); "
          f"poll calls in all: {len(polls)}")
    assert waited < 5
