# 25: SSH runtime

**What to build:** A scenario runs on a remote Linux machine over SSH, with or without Docker there, and its result record and step log come back. Credentials come from the secrets mechanism.

**Blocked by:** 23 (Runtime interface and Docker), 24 (Secrets)

**Status:** ready-for-agent

- [ ] A request with the SSH runtime runs a mock-arm scenario on a remote machine and reports it
- [ ] The remote report matches a local run of the same scenario
- [ ] Connection failures are reported as an error outcome with the reason, not a hang
