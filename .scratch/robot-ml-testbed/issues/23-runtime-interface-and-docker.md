# 23: Runtime interface and Docker runtime

**What to build:** Runtimes sit behind one interface: local and Docker. A whole scenario run (model, environment adapter and runner) executes on the chosen runtime and returns the result record and step log. Docker is the default.

**Blocked by:** 17 (Tracer bullet)

**Status:** resolved

- [x] A request names its runtime; omitting it uses Docker
- [x] A smoke test runs one scenario in Docker and its report matches the same scenario run locally
- [x] A new runtime can be added without changing the picker, runner or report
- [x] A model-type plugin can name the image or setup its runs need

## Comments

- `testbed/runtimes.py`: `Runtime` interface (`prepare(configs)`, `run(configs)` returning (record or error, step log) per config, `describe()`), `LocalRuntime`, `DockerRuntime`, and `register_runtime(name, cls)`. A request's baseline and scenarios go to the runtime as one batch.
- `runtime` is now optional in a request; omitted means `docker`. The report records `runtime` and `runtime_details` (for Docker, the image).
- Docker: one container per request (`python -m testbed.worker`), repository mounted read-only at /testbed, each model file read-only at its own path, no network unless the plugin allows it. Image: the plugin's `runtime.docker.image`, or one built from its `runtime.docker.dockerfile`, or the default `docker/Dockerfile` (python 3.9 + numpy 2.0.2). Plugins may also set `network` and `timeout` (default 3600 s).
- Smoke test runs sensor-offset in Docker and locally: outcomes, counts and violations match exactly; floats match to 1e-9 relative (Linux and macOS maths differ in the last digit of one STL value). It skips when Docker is not running.
- Docker refuses a named model registered only in the host process (use local, or ship it in plugin code). A runtime that breaks as a whole turns every run into an error and the report is still written.
- Secrets (`env_vars`) are not passed to containers yet: ticket 24.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/22
