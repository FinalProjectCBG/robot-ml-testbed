# Isolated worker jobs

An [enrolled worker](machine-pool.md) has a trusted host process and a separate, disposable Linux container for each approved job or plugin trial. Only the host process contacts the queue and prepares approved files. The host, Docker installation, base image and testbed code must be controlled by the lab. Keep unrelated data and credentials out of the image, including its base layers. An image ID identifies bytes. The admin must also verify their source.

## Linux prerequisites

Use a dedicated Linux host with a local Docker daemon at `/var/run/docker.sock`, a trusted Docker CLI on PATH, cgroup v2 enforcing CPU, RAM, swap and process limits, the default seccomp filter and private namespaces. The host process needs Docker access. Never expose the daemon to jobs. Install the reviewed image before enrolling. The worker accepts only the full local image ID starting with `sha256:` and 64 lowercase hex digits. It cannot pull, build or fall back to the operator runtime.

The [packaging recipe](../docker/pool/Dockerfile) uses a clean, trusted release checkout as its context and a preloaded `LOCAL_BASE` containing GNU coreutils, Python 3.9+ and NumPy. Package it offline. Install additional approved simulator and adapter dependencies in the trusted base if needed. Include only the required libraries and public fixtures. Never put credentials, a project checkout, a model cache, other plugins, personal data, volumes or worker state in the base. The [context allowlist](../docker/pool/Dockerfile.dockerignore) and individual copies select the testbed runtime and public offline examples.

Call `box = LinuxSandbox(image_id)` and `box.check()` on the trusted host. A successful check requires a pinned Linux image with no declared volumes and a fresh container with effective kernel restrictions. The offline self-test runs the bundled NumPy policy against the mock arm and verifies its baseline, sensor-offset outcome and recorded perception. Report both checks as failed on any failure. Optional adapters and simulators are identified by package availability. Verify device and model compatibility separately before advertising those profiles.

Every job checks restrictions before running. The container has a read-only root, a non-root user, dropped capabilities, no new privileges, no external network, private scratch memory, no host bind mounts, a PID limit of 128 and a fixed environment. It receives the approved files over standard input. Size the RAM reservation for **both** the temporary copy of the weights and working memory. A GPU reservation passes one numbered device only. An unexpected GPU, driver mount or missing controller blocks execution. A Docker container shares the host kernel. Keep the host patched and approve executable packages only after review.

## Installed worker recovery

The [installed service](machine-pool.md) holds an exclusive lock on its private local state directory (mode `0700`) for its entire run. Installation creates `instance-id` (mode `0600`) once. This random local identifier is independent of the enrollment code and worker credential. It appears in the Docker name and `org.robot-ml-testbed.worker` label for every self-test, job and plugin trial. Keep the directory on the original machine. Never copy or regenerate the marker to force a restart.

At every service start the worker lists all containers with its exact label, including stopped ones. It checks each full container ID, label, worker-specific name and pinned image ID before removing any leftovers. It confirms the list is empty, runs fresh isolation and offline checks, then checks the list again before reporting clean capacity. An ambiguous match, incomplete removal or failed check blocks work. Keep the machine out of service while an authorized operator verifies ownership and cleanup. Drain before changing the image. Older manually launched workers require separate cleanup.

The first authenticated check-in carries `restart: true` so the backend retires this worker's previous assignments even within the heartbeat timeout. Started jobs are interrupted and late results are rejected. Preparation may retry once on another eligible worker. Revocation remains in effect and requires manual cleanup confirmation.

## Host interface

Import `LinuxSandbox` and `IsolationError` from `testbed.pool_isolation`. Use the same successfully checked instance while the worker holds the reservation. Immediately before calling it, verify the exact approval, session, selected packages, model revision and reference, resource reservation and remaining execution time.

```python
result = box.run(
    request, {"model/policy.npz": (prepared_file, approved_digest)},
    plugins=selected_packages, cpus=1, memory_mib=1024, gpu=None,
    timeout=remaining_seconds, cancel=stop_event, progress=record_progress,
)
```

- Provide one simulation request with a named environment, `runtime="local"` inside the container, explicit scenarios in approved order including paired controls, limits and thresholds. The same reservation covers baseline, all scenarios and cleanup. Use `{"adapter":"numpy-mlp"}` for a control policy, `{"adapter":"smolvla"}` for VLA and `{"adapter":"transformers"}` for a local LLM planner. Only the adapter belongs in the model object. A reference has its own model object and tolerance.
- Each input is a pair of bytes or a trusted regular `Path` and an approved SHA-256 (bare or `sha256:`) or Git blob ID (`git-sha1:`). For a folder checkpoint use `model/<file name>` for the files beside and including config.json. Use `reference/` for an approved reference. Keep files pinned and immutable until completion. No paths to repository code, commands, environment variables or provider credentials are supported.
- Selected executable packages carry the exact `kind`, `name`, `files` and `digest` from their trust review. To check one package before publication call `box.trial(reviewed, cancel=stop_event)` on one CPU with 1024 MiB. This returns True only after the isolated probe and a second digest check, within five seconds. The backend must recheck reviewer permission, assignment, session and revision before enabling it.
- Use a nonblocking `record_progress(completed, total)` for completed scenarios including the baseline. Set the threading event immediately on cancellation, revocation, expiry, loss of assignment or heartbeat timeout. Pass at most 3600 seconds, shortened to the remaining session time. The supervisor kills the job on timeout. Always keep the reservation until cleanup finishes.
- The result holds a filtered `report` and `logs` mapping step log names to lists of numeric replay rows. The output limit is 16 MiB, with 5000 rows per log. At the backend, check the active assignment again and apply `testbed.pool_evidence.read_evidence(request, result)` before storage. Add labels from the approved proposal. Treat exceptions, missing or malformed evidence and late results as unscored.
- On `IsolationError`, use only its safe public message. If `exc.cleaned` is false, quarantine the worker and keep its resources reserved. After failed cleanup, a restart or a disconnection, a non-revoked worker can rejoin automatically once it confirms cleanup and reports fresh, passing isolation and offline checks. After revocation, an admin must verify cleanup and confirm it in the machine pool before removing the worker.

## Verification

The default `tests/test_pool_isolation.py` run uses scripted Docker responses and local synthetic inputs. It cannot prove kernel isolation. On an approved Linux host, set `ROBOT_POOL_TEST_IMAGE` to the reviewed preloaded image ID and run `python -m pytest -q tests/test_pool_isolation.py -k real_linux`. These opt-in checks exercise an actual job, an uploaded attack trial and an attack job with synthetic markers for unrelated files, credentials, accounts, jobs and sessions and a local backend listener. Keep real shared execution disabled until both checks pass. GPU and live provider checks remain separate.
