# 23: Runtime interface and Docker runtime

**What to build:** Runtimes sit behind one interface: local and Docker. A whole scenario run (model, environment adapter and runner) executes on the chosen runtime and returns the result record and step log. Docker is the default.

**Blocked by:** 17 (Tracer bullet)

**Status:** ready-for-agent

- [ ] A request names its runtime; omitting it uses Docker
- [ ] A smoke test runs one scenario in Docker and its report matches the same scenario run locally
- [ ] A new runtime can be added without changing the picker, runner or report
- [ ] A model-type plugin can name the image or setup its runs need
