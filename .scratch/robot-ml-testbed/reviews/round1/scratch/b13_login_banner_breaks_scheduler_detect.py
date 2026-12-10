"""A remote whose shell startup prints a line to stdout for non-interactive ssh (bashrc echo, module/conda notices):
the survey and read-only tools still work (they skip/take the last line), but SSHRuntime._detect_scheduler compares
the WHOLE stdout to "slurm"/"none", gets None, and the run fails with 'cannot reach ... to find its scheduler'."""
import sys
from harness import setup
tmp, remote, trr = setup("b13")
from testbed import run_request
ssh = remote.bin / "ssh"
ssh.write_text(f'#!/bin/sh\necho "Loading default modules: cuda/12.2"\nexec "{sys.executable}" "{remote.bin / "fake_ssh.py"}" "$@"\n')
machines = trr.registry(tmp)  # no scheduler override: detected
print("survey scheduler:", machines["lab-gpu"].survey()["scheduler"], "| problems:", machines["lab-gpu"].last_survey["problems"])
report = run_request(trr.request(trr.remote_model(tmp / "remote-scratch" / "runs"), scenarios=["sensor-offset"]),
                     output_dir=tmp / "here", machines=machines)
print("baseline:", report["baseline"]["outcome"], "-", report["baseline"].get("error"))
