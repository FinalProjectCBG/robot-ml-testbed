# Enroll and manage a pool worker

Start with the [offline Chrome walkthrough](pool-walkthrough.md). Keep real shared execution disabled until the [real Linux checks](worker-isolation.md#verification) pass for the trusted host and image. Never enroll a lab machine in a demo. Anyone with access to an offline listener can choose any fictional account.

## Prepare an authorized Linux worker

Use a dedicated Linux machine with a trusted checkout, a Python environment with [the base requirements](../requirements.txt), a local Docker daemon at `/var/run/docker.sock`, cgroup v2, seccomp and the [isolation prerequisites](worker-isolation.md#linux-prerequisites). Use a dedicated, private local cache directory with no links or unrelated files. One worker owns it exclusively. Keep the backend, credentials, personal files and account data outside the image and cache.

The lab must supply an approved local image. The [offline recipe](../docker/pool/Dockerfile) and its [allowlist](../docker/pool/Dockerfile.dockerignore) require a trusted, preloaded Linux base with no declared volumes, GNU coreutils including `timeout`, Python 3.9+ and NumPy. Include [MuJoCo](../requirements-mujoco.txt) and its dependencies in the base to advertise that simulator. Verify the source of every layer. When packaging offline, use the root of a clean release checkout as the build context and pass the preloaded base as the `LOCAL_BASE` build argument. The worker accepts only the full local ID of the resulting image, `sha256:` followed by 64 lowercase hex digits. It cannot build or pull an image.

On an approved host with the development requirements already installed, export `ROBOT_POOL_TEST_IMAGE` with that reviewed ID in a private shell. From the checkout run both opt-in checks.

```sh
ROBOT_TESTBED_ENV_FILE=/dev/null python -m pytest -q -rs tests/test_pool_isolation.py -k real_linux
```

Require **two passes**. A skip leaves verification pending. These checks exercise the mock arm, a plugin trial and a job with synthetic host and session markers. Retest after host or image changes. Verify optional dependencies and devices separately before offering them.

## Enroll from the account website

1. Use an authorized [hosted account site](account-access.md#hosted-configuration-reference) behind the lab HTTPS proxy. Use one backend listener and keep the operator-only tools private. Configure any optional [resource profiles](#capacity-and-profiles) before starting the listener.
2. Sign in as an Admin. Open **Machine pool**, enter a unique **Machine name** and click **Issue code**. A code works once for ten minutes. A replacement for that name or a backend restart invalidates the outstanding code.
3. From the checkout on the dedicated Linux host, run the command below in a private terminal using the tested image ID, exact HTTPS origin and private cache path. Enter the code only at the hidden prompt. Keep it out of shell arguments, logs and recordings.

```sh
umask 077
python scripts/pool_worker.py --origin https://lab.example.test \
  --image "${ROBOT_POOL_TEST_IMAGE:?Set the verified local image ID}" \
  --cache /private/worker-cache
```

4. Click **Refresh** or wait ten seconds. Check the reported devices, adapters, simulators and capacity. The host tests the effective runtime restrictions and runs the bundled NumPy policy against the mock arm. It checks baseline success, the sensor-offset failure and the recorded observation. Both **Isolation** and **Offline self-test** must pass. A ready worker can claim jobs immediately. Treat the host as trusted since it reports these results itself.
5. Leave the process running. The client keeps its credential in memory. The backend stores a digest. After an unexpected exit, inspect the host and follow the cleanup procedure before replacing the identity.

## Capacity and profiles

Each worker starts with three executors, one download and a 50 GiB model cache. The worker reports CPU affinity and total system RAM. Reserve headroom for the host. Use **Save limits** to lower the usable capacity. Blank hardware limits use reported capacity. Lower limits take effect as jobs finish. The default command advertises no GPU. Only after verifying the devices and supported image, append e.g. `--gpu-mib 8192 16384` for the usable MiB on devices 0 and 1 in order. Setting the GPU count to zero disables GPU jobs.

One job reserves one executor through the baseline, selected scenarios, paired controls and cleanup. Add the simulator, model and any required reference together. GPU memory must fit on one exclusive device. The following are scheduling defaults. Actual hardware requirements still need verification.

| Component | CPU cores | RAM (MiB) | GPU (MiB) |
| --- | ---: | ---: | ---: |
| mock-sim or MuJoCo | 1 | 768 | 0 |
| LIBERO | 1 | 2048 | 1024 |
| Each NumPy policy | 1 | 256 | 0 |
| Each SmolVLA or Transformers checkpoint of S MiB, rounded up | 2 | 2048 + 2 × S | 2048 + S |
| Separate plugin trial | 1 | 1024 | 0 |

Three concurrent NumPy and MuJoCo jobs therefore require at least six usable cores and 3072 MiB of usable RAM. Public files count once per digest toward the worker cache. The host reserves disk space and prepares files before taking an executor. It rechecks public access and verifies bytes even for reuse. Concurrent requests can share a transfer. Idle files are evicted in least-recently-used order. Private uploads stay out of this cache.

For additional simulators or trusted references, add `--pool-profiles /private/profiles.json` to the **account server** command. Both keys are optional. This example uses placeholders that must be replaced.

```json
{
  "simulators": {
    "<reviewed package SHA-256>": {"cpu": 2, "ram_mib": 1536, "gpu_mib": 0}
  },
  "references": [{
    "name": "Clean reach",
    "for_sha256": "<tested NumPy file SHA-256>",
    "link": "https://huggingface.co/lab/arm/blob/<40-character-commit>/arm.npz",
    "tolerance": 0.2
  }]
}
```

Use bare, lowercase 64-digit hashes. The simulator key is the package digest shown in **Add plugin**. A new version needs its own review and profile. Verify a clean reference independently. Replace `for_sha256` with `for_link` for a tested public checkpoint. Both public links must point to specific files at immutable 40-digit commits. Pick distinct weights with the same adapter. Startup resolves [public metadata](model-links.md), so hosted configuration requires authorized provider access. Drain before restarting the backend. A restart ends visits and cancels outstanding work.

## Monitor, stop and recover

Only Admins can see inventory. Enrollment and management grant no access to other sessions’ results. Closing a tab leaves the session running. Signing out, losing access or reaching the session expiry ends access to private results and cancels unfinished work. Active work can extend the session to eight hours at most.

| What you see | What to do |
| --- | --- |
| Enrollment fails | Check Linux, a private interactive terminal, HTTPS origin and certificate, local image ID, exclusive cache path and code expiry. Issue a new code only for an unenrolled name. |
| Failed checks | Leave jobs and executable trials blocked. Check daemon access, image contents, cgroup limits, seccomp and namespace restrictions. Re-run both Linux checks before re-enrolling. Never override a failed check. |
| No compatible machine | Check the selected adapter and simulator, exact plugin digest, profile, combined resource limits and cache budget. A missing capability can exclude a pair. Review any partial proposal before approving it. |
| Queued or preparing | Check worker availability, pause state, free disk space, download limit and other reservations. A transfer with no progress for five minutes stops. Review a fresh proposal if public access, the approved files or requirements changed. |
| Stopping | Allow cleanup to finish. The job keeps its resources until cleanup is confirmed. An interrupted run is unscored. Use a new proposal to retry. |
| Worker offline or cleanup unknown | Check the host directly. After 60 seconds without contact the worker must stop its jobs. The backend withholds capacity until a clean check-in or manual cleanup after revocation. Reject late evidence. |

Use **Pause** to refuse new work temporarily and **Resume** to accept it again. For planned removal choose **Drain**, wait for a clean check-in, then **Remove**. Stop the host process with Ctrl+C or SIGTERM if still running.

For immediate retirement use **Revoke**. Verify on the host that every job process and container stopped and all temporary job files are gone. Only then click **Confirm cleanup** and **Remove**. Zero busy executors alone cannot establish cleanup. If inspection is impossible, keep the worker out of service.
