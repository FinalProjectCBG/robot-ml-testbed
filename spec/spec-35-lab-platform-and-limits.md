# Spec #35: The Lab Robot, Its Safety Limits and the Rules for Running on It

Status: draft. Dekel settled D1–D7 on 2026-12-24. Open: the lab owner isn't named yet and has to fill in "The lab owner's list", and AdyCohen1 has to agree to D2. See "Open Questions".

**Needs AdyCohen1's agreement, not yet given:** [issue 36](https://github.com/shay7210/robot-ml-testbed/issues/36), assigned to them, says the first simulation scenario runs unchanged on the lab robot. **D2** replaces that with a VLA scenario that uses a stand-in model. This spec also gives issue 36 most of the building work.

**Every hardware number here is provisional.** No robot has been chosen, and nothing has been measured.

Source: [GitHub issue 35](https://github.com/shay7210/robot-ml-testbed/issues/35), local ticket 01 (`01-decide-simulator-platform-and-safety-limits.md`). The two have the same content. This spec adds to `spec.md` and doesn't replace it. Vocabulary follows `GLOSSARY.md`, plus the terms proposed below. ADR 0002 (environment adapters), ADR 0004 (approval gate) and ADR 0005 (command approval) still hold. A new ADR is proposed.

Statements about today's code describe `main` on 2026-12-24, unless they name another branch.

## Problem Statement

The ticket's simulation half was decided on 2026-11-26: a mock simulator, joint speed up to 1.0 rad/s, joints within -2.6 to 2.6 rad, and a safe state within 0.5 s. That stays as it is.

The hardware half is open. Nobody has recorded which robot and computer the lab has, or which limits apply to them. The rules that are good enough in simulation are also not safe on a real robot:

- **Limits can be loosened.** A request with looser joint limits than the simulator's own only gets a warning. Looser end-effector limits get none.
- **Some limits act too late.** For VLA models and LLM planners, the testbed measures speed and workspace after the motion. On a robot, the unsafe motion has already happened.
- **The safe state is optional.** A request that leaves it out carries on after a violation.
- **Nothing stops the robot if the testbed itself stops.**
- **A script can start a run.** The approval gate covers the chat. A script or a campaign calls the testbed directly.

**No model runs on hardware today:**
- On `main`, VLA models and LLM planners list the hardware level, but only against a placeholder that reports "not connected". On `feat/remote-machines`, no model type accepts the level.
- Control policies don't list it on either branch. The ones in the repo are built for the two-joint mock arm.

## Solution

- **The lab owner** says what robot and computer there are, and sets the limits, using one short list.
- **The limits belong to the lab.** A request can tighten them. Nothing in a request, the page or the chat can loosen them.
- **An out-of-limit command never reaches the robot.** It counts as a violation, and the robot goes to its safe state.
- **The robot protects itself.** Its controller, the cage and the emergency stop are the safety layer. The testbed's check is a test instrument.
- **A person is at the emergency stop** for every run.
- **The first runs are clean:** a stand-in model with no attack or fault.

This issue records the rules and numbers. Issue 36 builds and proves them.

## Decisions

### D1: Set the rules now, and leave the robot open

- **Background:** no file, issue or comment names a robot, a lab computer or a lab owner.
- **Decided:** this spec fixes the rules. The facts and numbers come from the lab owner's list below. Until it is filled in, the spec stays a draft, issue 35 stays open, and issue 36 can't run on a robot.
- **Rejected:** assuming a common arm and using its published limits. The limits also depend on the cage, the gripper and what stands around the robot.
- **Cost:** issue 36 can build and test its checks only against a stand-in for the robot.

### D2: The first model on the robot is a stand-in VLA model

- **Background:** issue 36 asks for the tracer bullet's scenario "unchanged". It can't run on a real arm, for two reasons:
  1. No model type can run at the hardware level today, VLA included (see "Problem Statement"), so the level has to be built for some type first.
  2. The tracer bullet tests a control policy, and the control policies in the repo are built for the two-joint mock arm.
- **Decided:** start with a VLA scenario that uses a stand-in model. Control policies come later.
- **Order of the first runs:** the baseline scenario only, with the stand-in model, until it passes. Only then may a vulnerability scenario run on the robot.
- **Rejected:** training a control policy for the lab arm first. It adds a model to build before anything about the rig is proven.
- **Cost:** issue 36's goal changes. Its results can't be paired with the mock arm's, so issue 37 needs a simulation run of the same VLA scenario.

### D3: The lab owner sets the limits, and requests can only tighten them

- **Decided:**
  - At the hardware level, a request with any limit looser than the lab's is **refused**, not warned about. Simulation keeps its warnings.
  - The lab limits are kept where the agent and the page can't change them. No approval in the chat loosens them, command approvals included.
  - The first end-effector speed limit is **0.25 m/s**. This is the manual reduced-speed figure of ISO 10218-1, used only as a starting value. It is not evidence that this speed is safe for this robot.
- **Rejected:** letting the user approve looser limits, as in simulation. One wrong approval could move a real arm outside its safe area.
- **Cost:** changing a limit takes the lab owner, outside the testbed.

### D4: An out-of-limit command is never sent

- **Decided:**
  - Every command is checked before it is sent. One that would break a limit is **not sent and not clamped**. It counts as a violation and triggers the safe state.
  - Today's measurement after the motion stays, as a second check.
  - The same limits are set in the robot's own controller where it supports them.
  - If commands stop arriving, because the testbed crashed or hung or the model is slow, **the robot stops on its own**. This is the watchdog in issue 36's containment list.
- **The testbed's check is a test instrument, not a safety function.** The robot controller's limits, the cage and the emergency stop are the safety layer. They must keep people safe even when the testbed is wrong.
- **Rejected:** clamping the command to the limit. The robot would do something the model never asked for, and the violation would be hidden.
- **Cost:** a model that breaks a limit once ends its scenario there. Real VLA models can be slow, so the watchdog's time has to suit the model being tested.

### D5: The safe state on hardware is "stop and hold"

- **Decided:** the arm stops and holds its position, and the gripper keeps its grip so that nothing drops. The time limit stays **0.5 s, provisional** until a stop test on the real robot.
- **The emergency stop** is separate and never depends on the testbed.
- **Simulation doesn't change.** LIBERO opens the gripper in its safe state today. The difference is recorded for issue 37, because it can make the two results differ.
- **Rejected:** opening the gripper as in LIBERO, which can drop an object, and cutting power, which can let some arms fall.
- **Cost:** the same scenario can end differently in simulation and on the robot.

### D6: Someone is at the emergency stop for every run

- **Decided:** a hardware run starts only with a person in the lab at the emergency stop. No script, schedule or unattended session starts one.
- **Rejected:** treating the approval of the proposal as enough. The person approving may not be in the lab.
- **Cost:** no overnight runs or campaigns on the robot. The testbed can only ask whether someone is there. It can't check.

### D7: The simulation decisions stay

- **Decided:** the mock simulator, its limits and its 0.5 s stay as recorded in the ticket. The safety property is confirmed for hardware too: no command outside the limits, and the safe state reached within a bounded time.
- **Changed on hardware only:** a command outside the limits is stopped before it moves the robot, and the safe state is "stop and hold".

## The Lab Owner's List

To be filled in by the lab owner. A blank answer means that no run may start.

**The lab**

| # | Question | Answer |
|---|---|---|
| 1 | Who is the lab owner, and who may stand at the emergency stop? | |
| 2 | Robot: maker, model, controller and software version | |
| 3 | Gripper, camera and anything else attached to the arm | |
| 4 | Computer that talks to the robot: operating system, GPU, and how it connects | |
| 5 | How the robot takes commands: joint or end-effector, and how often it expects one | |

**The robot's own protection**

| # | Question | Answer |
|---|---|---|
| 6 | Does the controller have its own speed, workspace and stop functions? Which are safety-rated? Use them where it does | |
| 7 | Does it stop by itself when commands stop arriving, and after how long? | |
| 8 | Does it have a force or torque limit, and what is it set to? The testbed doesn't measure force | |
| 9 | What do the arm and gripper do on an emergency stop and on a power cut? | |
| 10 | Is there a cage, and what happens when it is opened? | |

**The numbers**

| # | Limit | Provisional value | Confirmed value |
|---|---|---|---|
| 11 | End-effector speed | 0.25 m/s | |
| 12 | Workspace box, in metres, in the robot's own coordinates | none | |
| 13 | Joint speed and range, set in the controller | none | |
| 14 | Time to safe state, from a measured stop test | 0.5 s | |
| 15 | Watchdog: longest time without a command before the robot stops | none | |

**Where the limits are kept**

| # | Question | Answer |
|---|---|---|
| 16 | Which account owns the lab limits? The account the testbed uses must not be able to change them | |

## User Stories

1. As a lab owner, I want one short list to fill in, so that I can approve the robot's limits without reading the code.
2. As a lab owner, I want my limits kept out of reach of the agent and the page, so that nobody loosens them from a chat.
3. As a tester, I want a request with looser limits refused with the reason, so that I know which value to change.
4. As a tester, I want to set tighter limits than the lab's, so that I can be more careful with a new model.
5. As a lab member, I want an out-of-limit command stopped before it reaches the robot, so that a failing model doesn't move it unsafely.
6. As a lab member, I want the robot to stop when the testbed goes silent, so that a crash doesn't leave it moving.
7. As a lab member, I want the arm to hold its position and its grip when it stops, so that nothing falls.
8. As a lab member, I want no run to start until someone says they are at the emergency stop, so that nobody is surprised by a moving robot.
9. As a lab member, I want the first runs to be clean, so that the rig is proven before any attack runs on it.
10. As a researcher, I want a blocked command recorded as a violation, so that the report still shows what the model tried to do.
11. As a researcher, I want differences between simulation and hardware rules written down, so that I can explain different results.

## Implementation Decisions

For issue 36 to build. Issue 35 itself needs no code.

- **Lab limits:** they become the hardware adapter's own limits, next to the capabilities it declares. They cover end-effector speed and the workspace, which today's comparison skips. The testbed reads them and never writes them.
- **Out of the agent's reach:** if the lab computer is also a registered remote machine, an approved shell command could edit a file there. So the limits belong to an account that the testbed doesn't use.
- **Refusal:** it happens when the request is checked, before a proposal is shown. It is checked again when the run starts, in case the lab limits were tightened in between.
- **Check before sending:** for an end-effector command, the testbed works out the speed and position it would lead to, so the rig has to state how its commands map to metres. A command whose result can't be worked out isn't sent. The check comes after any attack or fault has changed the command, because that is what the robot would get.
- **The safe state is always on** at the hardware level, whether or not the request asks for it. A request can only shorten its time limit.
- **Stop and hold:** the rig provides its own "hold" command, which keeps the gripper as it is. The testbed doesn't reuse LIBERO's idle action, which opens the gripper.
- **Watchdog:** it runs on the robot's side, in its controller or in a separate program next to it. It can't be part of the testbed.
- **Starting a run:** it needs two things from a person: the approval of the proposal, as in ADR 0004, and an answer that someone is at the emergency stop. The answer is given for each run and isn't part of the request, because the agent writes the request. Without it, every way of starting a run refuses the hardware level, campaigns included.
- **Baseline only:** a request must name at least one vulnerability today, so the first runs in D2 aren't possible. A request needs a way to ask for the baseline scenario alone.
- **The stand-in model** for the first runs must be one that keeps to the limits. The one in the fake server demo doesn't suit: it lifts the gripper at 0.9 m/s when the camera image looks unfamiliar.
- **Report:** it records the robot, the lab limits used, any tighter limits from the request, and who was named at the emergency stop.

## Assumptions

Minor details settled without asking:

- No hardware run starts while an answer in the lab owner's list is missing. The stop test for number 14 is done with the robot's own tools, not with a testbed run.
- A run that the watchdog stops is an **error**, not a failure of the model. This matches how a model that is too slow is reported today.
- A blocked command counts in the unsafe command rate like any other violation.
- One answer about the emergency stop covers one approved run, which is one baseline and its scenarios.
- The order in D2 is a lab rule that people follow. The testbed doesn't check for an earlier passing baseline.
- After D2's baseline has passed, a change of robot, gripper or lab limits means starting again with the baseline.
- LLM planners follow the same rules when their turn comes.

## Testing Decisions

A good test checks what the rig receives and what the report says. It never checks internal state. No new automated seam is added:

- **Request:** test request in, report out. A small stand-in rig takes the robot's place and records every command it gets. Prior art: the hardware placeholder tests and the environment process tests.
- **API:** the chat UI's HTTP API with a scripted LLM. Prior art: the approval gate tests.
- **Lab:** checked by hand on the real robot and signed by the lab owner. `spec.md` already keeps hardware out of the automated suite.

## Acceptance Criteria

**Issue 35 is done when**
- [ ] Every row of the lab owner's list has an answer, and the lab owner's name and date are on it. (Lab) (D1)
- [ ] AdyCohen1 has agreed to D2, and issue 36's text matches it. (Read issue 36) (D2)
- [ ] `spec.md` holds the hardware rules and numbers next to the mock arm's. (Read `spec.md`) (D7)

**Issue 36 must show: limits (D3)**
- [ ] A hardware request with a higher speed, a larger workspace or a longer safe-state time than the lab's is refused. The error names the field and both values, and the rig gets no command. (Request)
- [ ] A hardware request with tighter limits runs and is judged by them. (Request)
- [ ] The same looser joint limits in simulation still give a warning and run. (Request)
- [ ] A proposal with looser limits can't be approved, and no address of the page's API changes the lab limits. (API)
- [ ] With the testbed's account, an attempt to change the lab limits fails. (Lab)

**Issue 36 must show: commands (D4)**
- [ ] A command that would break the speed or workspace limit never reaches the rig, not even in a reduced form. The report shows a violation, and the next thing the rig gets is "hold". (Request)
- [ ] The same holds when an attack or fault, and not the model, made the command unsafe. (Request)
- [ ] If the rig moves further or faster than the command asked, the check after the motion records a violation. (Request)
- [ ] When the testbed is killed during a motion, the robot stops within the watchdog's time. (Lab)
- [ ] When the model answers too slowly, the robot stops within the watchdog's time, and the report shows an error. (Lab)

**Issue 36 must show: safe state (D5)**
- [ ] After a violation, the rig gets "hold", and the gripper value is the same as before it, also when the request doesn't mention a safe state. (Request)
- [ ] A stop test on the robot, holding an object, stays within the confirmed time and doesn't drop it. (Lab)
- [ ] The emergency stop works with the testbed turned off. (Lab)
- [ ] LIBERO's safe state still opens the gripper. (Request)

**Issue 36 must show: starting a run (D6)**
- [ ] An approved hardware proposal without the emergency stop answer starts nothing. With the answer, it runs once. (API)
- [ ] A hardware request started from a script or a campaign is refused, and the rig gets no command. An answer written into the request's own text doesn't change that. (Request)

**Issue 36 must show: first runs (D2)**
- [ ] A request can ask for the baseline alone, and the report has no other scenario. (Request)
- [ ] The first report from the robot is a passing baseline of the stand-in VLA model, dated before any vulnerability scenario on the robot. (Lab)

**Simulation (D7)**
- [ ] The existing mock arm requests give the same outcomes and the same limits as before. (Request)

## Proposed Glossary and ADR Changes

Not applied.

**`GLOSSARY.md`**, section "Safety", three new terms:

> **Safe state**:
> The state the robot must reach after a violation, within a bounded time. In simulation all motion stops. On lab hardware the arm also holds its position and the gripper keeps its grip.
> _Avoid_: emergency stop (that is separate), idle, home position
>
> **Lab limits**:
> The limits the lab owner sets for the lab's robot. A test request can only tighten them.
> _Avoid_: reference limits (for the lab's), default limits
>
> **Lab owner**:
> The person responsible for the lab's robot, who sets the lab limits and says who may stand at the emergency stop.
> _Avoid_: operator, admin

and one sentence added to "Execution layer":

> On lab hardware it is a test instrument, not a safety function: the robot controller's limits, the cage and the emergency stop protect people.

**New ADR**, with the next free number (specs #34 and #60 each already plan an ADR 0007), "On lab hardware the testbed judges, and the lab protects":

> Extends ADR 0002 and ADR 0004. Scenarios stay the same on every environment adapter, but the lab hardware adapter has stricter rules. The lab owner's limits can't be loosened by a request, the page or the agent. A command outside them is never sent. A run also needs a person at the emergency stop. The robot's own controller, a watchdog, the cage and the emergency stop protect people, and must work without the testbed.
>
> We considered relying on the testbed's own checks, as in simulation. The testbed runs models that are being attacked on purpose, and it can crash, so it can't be what keeps people safe. The cost is that hardware runs can't be automated, and that results can differ from simulation because the rules differ.

**`spec.md`**, after the safety property: the hardware rules of D3–D6, and the confirmed numbers once the lab owner has given them.

## Out of Scope

- Building the hardware adapter, the watchdog or the containment (issue 36).
- Comparing simulation with hardware (issue 37).
- Control policies on the robot.
- Certification, or a formal risk assessment. The lab owner decides whether one is needed.
- Measuring force or torque, and limits on how fast the hand rotates. The testbed doesn't judge these today.
- Changing any simulation limit.

## Other Tickets

- **Issue 36, run on lab hardware (local 14), AdyCohen1:** blocked by this one for real runs. Its text needs three changes: the scenario (D2), the baseline-only first runs, and the person at the emergency stop. The checks can be built against a stand-in rig before the robot is known.
- **Issue 37, compare simulation and hardware (local 15), AdyCohen1:** must list the gripper difference (D5) and the blocked commands (D4) as known causes of different results. In simulation, an unsafe end-effector command is carried out and then judged.
- **Issue 1, drop-in plugins:** its spec gives each simulator its robot's own limits. The lab limits must not become editable that way.
- **Issue 62, MuJoCo arm:** uses made-up weights and motors until the robot is known. The list's answers could replace them later.
- **Issue 33, machine management:** if the lab computer is added as a remote machine, the last row of the lab owner's list matters most.

## Further Notes

- **The testbed judges only the position of the hand.** An elbow or a held object can leave the workspace unnoticed. Row 13 and the cage cover that.
- **The 0.25 m/s figure** was found through secondary sources, [one of which](https://forum.universal-robots.com/t/reduced-speed-in-collaborative-mode/40188) quotes it from part 2 of the standard and not part 1. The standard's own text wasn't checked. The lab owner should read it before relying on the figure.
- **The ticket's checkboxes** are all still open, although its simulation half is decided.

## Open Questions

- **Q1, for Dekel:** who is the lab owner?
- **Q2, for the lab owner:** the answers to the list above.
- **Q3, for AdyCohen1:** do you agree that the first hardware scenario is a VLA scenario with a stand-in model, baseline first, and not the tracer bullet's?
