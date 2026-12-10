"""One transient squeue failure (controller timeout: exit 1, empty stdout) makes job_state() say "gone"; the testbed
ends the run as a lost job at once, and never cancels the job, which goes on running on the cluster."""
import json, sys, time
from harness import setup
tmp, remote, trr = setup("b08")
from testbed import run_request
remote.with_slurm(queue=6)
real = remote.tools / "squeue"; (remote.tools / "squeue.real").write_text(real.read_text()); (remote.tools / "squeue.real").chmod(0o755)
count = tmp / "squeue-count"
real.write_text(f"""#!/bin/sh
n=$(cat {count} 2>/dev/null || echo 0); n=$((n+1)); echo $n > {count}
if [ "$n" = 2 ]; then echo "squeue: error: slurm_load_jobs error: Socket timed out on send/recv operation" >&2; exit 1; fi
exec "$(dirname "$0")/squeue.real" "$@"
""")
report = run_request(trr.request(trr.remote_model(tmp / "remote-scratch" / "runs", job_wall_time=600),
                                 scenarios=["sensor-offset"]),
                     output_dir=tmp / "here", machines=trr.registry(tmp, scheduler="slurm"))
print("baseline:", report["baseline"]["outcome"], "-", report["baseline"].get("error"))
print("scancel called:", (remote.slurm / "scancel.log").exists())
time.sleep(12)
print("job state afterwards:", {k: v["state"] for k, v in remote.jobs().items()})
