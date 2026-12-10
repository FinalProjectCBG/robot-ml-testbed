"""R3: MachineJob.run cancels the job when following it breaks, but not when the submit call itself fails after the
job was started there: an ssh connection that drops (exit 255) or times out after the remote side ran `submit`
leaves a job that nobody follows or cancels. With no scheduler it runs to its end (or forever); with Slurm it
waits in the queue and then uses its whole allocation. The run says only that the machine could not be reached.
Here the ssh connection drops right after the submit command ran (output lost, exit 255)."""
import os, sys, textwrap, time
from testbed import run_request
from test_remote_runs import (private_secrets, registry, remote, remote_model, request, model_program, wrapped,  # noqa
                              on_machine)

MODEL = """\
import time
def act(observation):
    time.sleep(0.02)
    return [0.0, 0.0]
"""


def test_submit_answer_lost(remote, tmp_path):
    dropping = remote.bin / "dropping_ssh.py"
    dropping.write_text(textwrap.dedent(f"""\
        import subprocess, sys
        done = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]], stdin=sys.stdin,
                              capture_output=True)
        if " submit " in " ".join(sys.argv):  # the command ran there; then the connection dropped
            sys.stderr.write("Connection to lab-gpu closed by remote host.\\n")
            sys.exit(255)
        sys.stdout.write(done.stdout.decode()); sys.stderr.write(done.stderr.decode()); sys.exit(done.returncode)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{dropping}" "$@"\n')
    program = model_program(tmp_path, MODEL)
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, path=program, setup=[], start=wrapped(program))
    try:
        report = run_request(request(model, scenarios=["sensor-offset"]), output_dir=tmp_path / "here",
                             machines=registry(tmp_path, scheduler="none"))
        print("baseline:", report["baseline"]["outcome"], "|", report["baseline"].get("error", "")[:160])
    except Exception as error:
        print("raised:", repr(error)[:200])
    [folder] = list(outputs.iterdir())
    pid = int((folder / "job-id").read_text()[4:])
    time.sleep(1)
    try:
        os.kill(pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    print("job running on the machine after run_request returned:", alive,
          "| cancel ever called:", any(" cancel " in " ".join(c["argv"]) + " " for c in remote.calls()))
    assert not alive
