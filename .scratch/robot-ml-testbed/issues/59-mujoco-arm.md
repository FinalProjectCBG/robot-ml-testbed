# 59 · Run the bundled control policy on a headless MuJoCo arm

**Task** [#62 · Integrate MuJoCo](https://github.com/shay7210/robot-ml-testbed/issues/62) · [Spec #62](../../../spec/spec-62-mujoco-arm.md) · Stories 1–15 and 18–25

**What to build** A tester can install the optional simulator separately, run a ready-made request from the project root, see the usual arm view, and inspect repeatable reports and step logs.

**Blocked by** 57 · Show simulator details in the report and 58 · Measure a safe stop at 0.001 rad/s

**Status** Built locally, remote cancellation still open

- [ ] Ship one named flat two-link scene, with force-limited velocity motors, no collisions or mechanical end stops, and multiple physics steps per 0.05 s control step. Report the scene SHA-256, simulator version, timestep, integrator and motor settings. Reset deterministically.
- [ ] Match the mock’s joint observations, target, instruction and task tolerance. Honour a specified goal and tolerance and the existing trigger timing. Declare joint state, joint commands and instruction without a camera. Reject unsupported settings such as maximum joint acceleration with a one-line reason.
- [ ] Pin MuJoCo 4.2.0 in a separate Python 3.11+ environment. Keep the testbed’s requirements and LIBERO unchanged. A missing installation produces a one-line install instruction in the report without a traceback.
- [ ] Provide the example request, fallback, limits, setup, pasteable chat command, remote launch guidance and skip explanations. Removing the environment process selects the mock. Keep the existing arm view.
- [ ] Verify the clean task passes, sensor-offset fails with a reported limit crossing during braking, target-shift is skipped with a reason, the bundled backdoored control policy receives the trigger with a clean reference, and repeat runs agree on outcomes and step logs apart from times and paths.
- [ ] Keep the ordinary suites independent of MuJoCo. Run the physics tests in a dedicated Python 3.12 CI job that fails on skips. Verify the guard and exercise the documented example locally.

## Named selection

This ticket follows the [approved revision](https://github.com/shay7210/robot-ml-testbed/blob/285ad55/spec/spec-62-mujoco-arm.md). The [later revision](https://github.com/shay7210/robot-ml-testbed/commit/6b989a4) depends on [#1](https://github.com/shay7210/robot-ml-testbed/issues/1) for simulator folders and choosing the arm by name. Keep #62 open for that integration. The explicit launch recipe works independently.

## Review follow-up

A cancelled remote job can show a capability skip as an error. See [ticket 57](57-simulator-details.md) for the related loss of the picker’s declaration.
