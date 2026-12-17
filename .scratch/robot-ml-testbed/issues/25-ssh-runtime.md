# 25: SSH runtime

**What to build:** A scenario runs on a remote Linux machine over SSH, with or without Docker there, and its result record and step log come back. Credentials come from the secrets mechanism.

**Blocked by:** 23 (Runtime interface and Docker), 24 (Secrets)

**Status:** resolved

- [x] A request with the SSH runtime runs a mock-arm scenario on a remote machine and reports it
- [x] The remote report matches a local run of the same scenario
- [x] Connection failures are reported as an error outcome with the reason, not a hang

## Comments

- `testbed/ssh.py`: `SSHRuntime`, registered as `ssh`. A request names it with settings: `"runtime": {"name": "ssh", "host": "lab-gpu"}`, plus optional `port`, `python` (default `python3`), `docker`, `identity_secret`, `connect_timeout` (default 10 s) and `timeout` (default 3600 s, per step). `host` may be an ~/.ssh/config alias; without `port`, ssh's own config decides.
- The runtime interface gained settings: `runtime` in a request is text or `{"name", ...settings}`; each runtime checks its own with `check_settings` and lists the secrets it needs with `secret_names`. Runtimes written for the one-argument constructor still work.
- What is sent: the testbed package, `docker/` and the request's own plugin folder, plus each model file, copied to `~/.cache/robot-testbed/{code,models}` on the remote machine, named by content hash, so they are sent once. The batch runs there with `python -m testbed.worker`, or with `docker: true` in a container (image pulled or built there from the type's Docker settings, no network unless the type allows it).
- Credentials: ssh's own agent and config by default, or `identity_secret` naming a secret that holds a private key base64-encoded on one line. The key goes to a private temporary file for ssh only, is removed afterwards, and never reaches the model. Secrets for the model travel to the worker on stdin, never on a command line.
- Failures: ssh runs in batch mode (no prompts), with a connect timeout and keep-alives. Unreachable host (ssh exit 255), a failing remote command, a bad key secret or a step over `timeout` become a runtime failure: every run is an error with the reason, and the report is still written.
- Tests (`tests/test_ssh_runtime.py`) use a fake `ssh` on PATH that runs the remote command here with a stand-in home. They cover: report and step logs matching a local run; no second upload; refused connection; hang stopped at the timeout; real ssh to a closed port failing fast; secrets and key handling; settings validation; remote Docker (skipped if Docker is not running). Not yet run against a real lab server.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/24
