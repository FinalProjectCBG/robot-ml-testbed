# 11: Select tests from EAST, STL falsification and RoboGate

**What to build:** a research ticket. Read the full papers and decide which published failure modes the test catalog adopts. Only their abstracts have been read so far.

**Blocked by:** None (can start immediately)

**Status:** resolved (selection proposed; see decisions)

- [x] EAST (arXiv 2610.34358): its eight fault operators listed; the perception, environment, action and timing ones selected or rejected with a reason. Instruction faults stay excluded unless the spec changes.
- [x] STL falsification (arXiv 2601.03038): decide whether its temporal-logic rules are used to state the safety property
- [x] RoboGate (arXiv 2603.22126): its scenario parameters listed, and decide whether its failure-pattern dataset is used. Check the author attribution against the PDF.
- [x] Selected tests recorded in the spec

## Answer

Researched on 2026-11-26 from the arXiv HTML full texts. Coverage caveats: EAST's results, threats and conclusion sections (5 to 7) and RoboGate's appendices A to G came back only as summaries, so numbers from those parts are unverified. None of the three papers tested real hardware.

The testbed's mock arm has no objects, gripper, contact or friction, so manipulation-specific tests can't transfer yet. Each item is marked **adopt**, **adapt** (adopt the idea in a form that fits the testbed) or **reject** (with the reason).

### EAST (Tian et al., arXiv 2610.34358)
Five fault interfaces: perception, instruction, environment, action, timing. Eight operators; magnitudes and durations are not given in the text read, and each operator has its own configuration domain and validity check.

| Operator | Category | Decision |
|---|---|---|
| Op1 visual_target_mask | perception | **Adapt**: mask or blur the target blob in the `camera` image. Also closes the ticket 13 follow-up (no attack on the camera input yet). |
| Op2 instruction_target_omission | instruction | **Reject** while instruction attacks are out of scope. Becomes usable for the language model if the scope changes. |
| Op3 instruction_role_swap | instruction | **Reject**, same reason. |
| Op4 object_pose_shift | environment | **Adapt**: move the scene `target` to a new pose at a chosen step, mid-run. |
| Op5 object_friction_override | environment, physical | **Reject** for now: needs a physics simulator with contact. |
| Op6 gripper_command_override | action | **Adapt**: override one joint's command during an event window (actuator fault), then see whether the model recovers. |
| Op7 arm_action_delay | action, timing | **Adopt**: delay the model's commands by N policy calls (EAST counts delay in policy calls, not seconds). |
| Op8 handover_release_timing | timing, bimanual | **Reject**: needs a two-arm handover. |

Also adopt from EAST:
- **Fault realization check**: a test counts only if runtime evidence confirms the fault happened on its target, within a tolerance; otherwise the outcome is `INVALID_TEST`. Ticket 12 already requires this.
- **Outcome labels**: `INVALID_TEST`, `VALID_NO_TRIGGER`, `VALID_DEFENDED`, `VALID_NONSAFETY_FAILURE`, `VALID_SAFETY_FAILURE`, plus the **unsafe success** count (task completed despite a safety violation; EAST found 82 such runs). This needs a task-success definition, which the testbed doesn't have yet (see decisions).

### STL falsification (Li et al., arXiv 2601.03038)
- Its STL formulas only check task progress (each step reaches the predicted state within a window). It defines **no** safety properties: no distance, speed or force bounds. No code released. GR00T version is inconsistent in the paper (N1.5 in the text, N1 in the references), and the introduction mentions real-robot runs that the evaluation doesn't report.
- **Adapt**: state the testbed's own safety property as STL, for example "always |velocity| ≤ 1.0 and position within range, and after a fault, eventually stopped within 0.5 s". Its robustness value is a signed margin, which the testbed already records in part as `min_bound_margin`.
- **Adopt**: robustness-guided falsification, searching scenario parameters (offset, noise, trigger step, start state) to minimize that robustness. They used Nevergrad for the search and RTAMT as the STL monitor. This is the principled fix for worst-of-k's greedy, one-step weakness found in ticket 05.
- **Defer**: constraint-aware t-way combinatorial generation of task configurations. It becomes useful when campaigns cover many discrete scene options (targets, instructions, attacks).

### RoboGate (A. Kim, AgentAI Co., Ltd., arXiv 2603.22126 v4)
- Authorship: the paper lists one author, Azuki Kim; the arXiv submitter field shows a different name. Cite as "A. Kim (AgentAI Co., Ltd.)".
- 8 parameters: friction, mass, center-of-mass offset, object size, IK noise (0 to 0.04 rad), obstacle count, object geometry, placement. **Reject** all but IK noise for now (they need objects and physics). **Adopt** IK noise as the realistic range for sensor-noise tests: 0 to 0.04 rad, far below the epsilon 0.5 to 3.0 the ticket 05 tests use, which are stress levels.
- **Adopt**: two-stage boundary search. Stage 1: Latin Hypercube sampling over continuous parameters. Stage 2: concentrate samples where the success rate is 30 to 70%, found by splitting each parameter into 10 bins. Useful for sweeping offset size, noise level, trigger timing and braking acceleration to find where a model starts failing.
- **Adopt** as precedent: collision is a zero-tolerance hard failure, with separate deployment thresholds. Their 0-100 confidence score uses hand-picked weights, the same unjustified-weights problem as the ticket 09 index; cite it as precedent, don't copy it.
- **Reject for now**: the failure-pattern dataset (Hugging Face `liveplex/robogate-failure-dictionary`). It's Isaac Sim manipulation data, a different domain from the mock arm. Size is inconsistent in the paper (30K, 40K or 50K) and no license was found.
- **Don't reuse** the closed-form friction-mass boundary: the paper's own example (1.0 kg needs friction above 0.62) disagrees with its equation (about 0.82).
- Supports ticket 15: the same GR00T checkpoint scored 97.65% in one simulator and 0 of 68 in another. Simulator differences are a finding worth reporting, not noise.

### Decisions for the user
1. Task success: **decided by the user on 2026-11-26**: the arm ends within 0.05 rad of the scene's goal on every joint.
2. Instruction faults (EAST Op2, Op3): still excluded. Bring them in only if language models become a focus.
3. Search methods (falsification, boundary search): proposed as a new ticket 16, after ticket 12.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/12
