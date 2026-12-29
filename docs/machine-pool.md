# Enroll and manage a pool worker

Use **Machine pool** on the [shared account website](account-access.md) after signing in as an admin. Keep one listener for a lab installation. Offline demo identities are fictional and public to anyone who can reach that listener. Never connect lab workers to a demo.

## Enroll a trusted Linux machine

1. Install the trusted checkout and its dependencies on the worker. Use a locally installed, [approved isolation image](worker-isolation.md). Keep worker credentials, the browser session and the account store outside every job.
2. Enter a unique machine name in **Machine pool** and click **Issue code**. The code expires in ten minutes. A replacement for that name cancels the previous code. A backend restart invalidates unused codes.
3. Enter the code in the trusted host process at its private prompt. Keep the code out of command arguments, logs, shell history and recordings. Use a real terminal with echo disabled. Run the following Python from a private script in the checkout, using the exact lab origin and the approved local image ID. The HTTP option is for a local loopback demo only.

```python
import getpass
import os
import time

from testbed.pool_isolation import LinuxSandbox
from testbed.worker_client import WorkerClient

client = WorkerClient(input("Lab HTTPS origin > ").strip())
box = LinuxSandbox(input("Approved local image ID > ").strip())
worker_id = client.enroll(getpass.getpass("Enrollment code > ").strip())
passed = box.check()
report = {
    "cpu": len(os.sched_getaffinity(0)),
    "ram_mib": os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 1048576,
    "gpu_mib": [],
    "adapters": box.adapters,
    "simulators": box.simulators,
    "isolation": passed,
    "offline": passed,
    "busy": 0,
    "clean": False,
}
while True:
    reply = client.check_in(report)
    if reply["cleanup_required"]:
        break
    time.sleep(reply["interval"])
```

This is a CPU enrollment and health example. It never claims jobs. It reports both checks from the combined sandbox check, advertises no GPUs and makes no cleanup assertion. Review host resource limits before enabling work. The worker registry trusts the admin-installed host to report measurements and self-test outcomes accurately. Enrollment alone provides no proof of isolation.

The callable client sends JSON to the configured origin, never follows redirects and keeps its credential in memory. Retain the client for the host process lifetime. To replace a lost client, revoke it in **Machine pool**, inspect the machine, confirm cleanup, remove it and enroll again. The backend stores only digests of worker credentials. HTTP errors raise `WorkerError`. A 401 ends the worker's access.

## Monitor and limit work

Use **Refresh** or wait ten seconds. Check the reported CPU, RAM, GPU memory, adapters, simulators, isolation result and offline self-test. Set executor, CPU, RAM, GPU, cache and download limits using **Save limits**. Blank hardware limits use reported capacity. Setting the GPU count to zero disables GPU jobs. Reduced limits apply as current jobs finish.

- **Pause** blocks new work until **Resume**. **Drain** blocks new work and prepares for removal. **Remove** requires a subsequent clean check-in for a worker that reported capacity.
- **Revoke** permanently disables the credential. Stop any remaining work on the host. Only use **Confirm cleanup** after verifying all job processes have stopped and temporary job files are gone. Now remove the machine.
- After 60 seconds without contact or a server restart, the worker must stop its work and clean up. The trusted client can send `client.check_in(dict(report, busy=0, clean=True))` **only after** verifying cleanup. A zero busy count alone does not restore capacity. Update every subsequent report with the real number of occupied executors and actual cleanup state.

Worker operations use a separate client with no browser cookies. The website exposes machine details only to admins. Private job inputs and results do not belong in worker check-ins.
