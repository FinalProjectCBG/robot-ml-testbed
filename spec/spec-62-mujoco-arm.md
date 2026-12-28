# Spec #62: MuJoCo as a Standalone Simulator, Starting with a Two-Joint Arm

[Local tickets 57–59](README.md#task-triage) implement the [initial version](https://github.com/shay7210/robot-ml-testbed/blob/285ad55/spec/spec-62-mujoco-arm.md) with an explicit launch recipe. Local [ticket 83](../.scratch/robot-ml-testbed/issues/83-mujoco-simulator-folder.md) adds selection by name for test requests under [#68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68). The [setup instructions](../README.md#run-the-arm-with-mujoco) cover both forms. The chat picker remains in ticket 79.

Task: [#62](https://github.com/shay7210/robot-ml-testbed/issues/62). Source: a grilling session on 2026-12-24 (two rounds), plus measurements with the bundled control policy on a rough MuJoCo arm (see Further Notes). It follows [ADR 0002](../docs/adr/0002-simulators-are-swappable-environment-adapters.md) and [ADR 0006](../docs/adr/0006-models-and-simulators-run-as-json-lines-processes.md), and uses the words in the [glossary](../GLOSSARY.md).

**Named selection is pending.** The simulator folder and selection by name described below depend on the registry in [spec #1](spec-1-drop-in-plugins.md). The arm will be its first real simulator folder.

## Problem Statement

A control policy can only be tested on the mock simulator, which has no physics. By default its joints follow every command instantly and stop within one step. A real arm has mass and motors, so it keeps moving for a moment after a stop command. The mock can therefore report a safe stop where a real arm would cross a limit.

The testbed uses MuJoCo only through LIBERO, which needs Linux, a GPU and old pinned packages, and takes end-effector commands. A control policy can't run on it.

Adding a simulator with physics exposes two gaps in the testbed:

- **The report doesn't say what was simulated.** It gives the simulator's name, but not its version, scene or physics settings. A result can't be traced to the scene that produced it.
- **The limit for "stopped" only suits the mock.** A joint counts as stopped below 0.000000001 rad/s. Simulated motors take a long time to get that still, so a good safe stop is timed as slow and can fail.

## Solution

A **two-joint arm in MuJoCo**, run as an **environment process**. It is the mock simulator's arm with mass and motors: the same joints, joint commands, step length, target and task. The bundled control policy runs on it without retraining, so physics is the only intended difference.

It runs headlessly, without a GPU, on the user's own computer or on a registered **remote machine**. MuJoCo lives in its own Python environment, so the testbed never depends on it.

Around it, the testbed gains:

- **simulator details** in the report: the version, scene and physics settings that an environment process declares;
- a realistic limit for when a joint counts as stopped;
- a ready-made test request and a documented setup.

## User Stories

### Running it

1. As a tester, I want to run a control policy on a simulated arm with mass and motors, so that I see how it behaves when the arm can't stop instantly.
2. As a tester, I want the bundled control policy to work on it unchanged, so that I can try it without training anything.
3. As a tester, I want the task, target and limits to match the mock simulator's, so that I can compare the two reports directly.
4. As a tester, I want a ready-made test request, so that I can get a first report without writing one.
5. As a tester, I want to choose the arm by name in the chat, so that I can use MuJoCo from the chat too.
6. As a tester, I want it to run without a display or a GPU, so that it works on an ordinary computer and on a server.
7. As a tester, I want to run it on a registered remote machine, so that heavier work stays off my computer.
8. As a tester, I want the existing arm drawing as the live view, so that I can follow a run as I do on the mock simulator.

### Setting it up

9. As a maintainer, I want MuJoCo in its own Python environment, so that the testbed keeps supporting Python 3.9.
10. As a maintainer, I want the MuJoCo version pinned, so that results don't change when a new version comes out.
11. As a tester, I want a short install instruction when MuJoCo is missing, so that I don't have to read a Python traceback.
12. As a tester without MuJoCo, I want mock and LIBERO runs to work as before, so that an optional package never gets in my way.

### Choosing scenarios

13. As a tester, I want scenarios chosen by the capabilities the simulator declares, so that nothing runs that it can't support.
14. As a tester, I want each skipped scenario to state its reason, so that I know what wasn't tested.
15. As a researcher, I want backdoor triggers to work on this arm, so that I can test backdoored and poisoned control policies with physics.

### Judging

16. As a researcher, I want a joint to count as stopped at a realistic speed, so that a good safe stop isn't reported as a slow one.
17. As a researcher, I want one stop limit for every joint simulator, so that their stop times are comparable.
18. As a researcher, I want the arm to be able to cross the allowed joint range, so that the report shows an overshoot instead of the scene hiding it.
19. As a researcher, I want a request setting that this arm can't honour to be refused, so that I'm not misled by a setting that did nothing.

### Tracing and repeating a run

20. As a researcher, I want the report to name the simulator version, the scene and its hash, so that I can tell which scene produced a result.
21. As a researcher, I want the report to list the physics settings, so that I can repeat the run or explain a difference.
22. As a researcher, I want the same request to give the same results on the same computer and version, so that I can check a finding.
23. As an author of another simulator, I want to declare the same details, so that my simulator's reports are traceable too.
24. As an author of an existing environment process, I want the details to be optional, so that my program keeps working unchanged.
25. As a security researcher, I want declared details limited in size and treated as untrusted text, so that a simulator can't inject content into the report or the chat.

## Implementation Decisions

### How MuJoCo joins the testbed

- **An environment process,** not a built-in adapter. The testbed's code never imports MuJoCo.
- **A simulator folder,** as spec #1 defines it. Its manifest states the arm's capabilities, limits, default launch recipe and time limits.
- **Why not built in:** a separate process keeps MuJoCo optional, and allows a newer Python than the testbed's.
- **What it costs:** the testbed can't change the scene of an environment process, so `target-shift` is skipped, with its reason. This is how environment processes already behave.
- **Where it runs:** the local runtime and registered remote machines, as environment processes already do. Docker isn't supported.

### The arm and its scene

- **One scene, shipped with the program.** It has a name. Users' own scene files aren't accepted. Someone with their own scene can copy the program.
- **Two joints, joint-velocity commands,** and 0.05 s per testbed step, as in the mock. Each testbed step covers many small physics steps.
- **The arm lies flat,** so gravity doesn't pull on its joints.
- **Its links don't collide** with each other or with the floor. The mock has no collisions either.
- **Motors with limited force** follow the commanded velocity. Their strength is part of the scene.
- **No mechanical end stops.** The arm can cross the allowed joint range, and the testbed's judging reports it.
- **Capabilities:** joint state, joint commands and instruction. It declares no camera.
- **Trigger:** it reports the backdoor trigger from the requested step on, as the mock does.
- **Target and task:** the mock's default target. The task succeeds when both joints end within 0.05 rad of it, or within the goal and tolerance that the scenario states.
- **Reset** returns the arm to the same starting state every time, so no scenario affects the next.
- **Settings it doesn't support are refused.** The program ends with a one-line reason, which the report shows as the error. This includes the request's optional maximum joint acceleration, which describes the mock's simplified braking.

### Simulator details

- **What is declared:** the simulator's name and version, the scene's name and SHA-256 hash, and a short list of physics settings (for this arm: the physics step, the integrator and the motor settings).
- **When:** in the environment process's first answer, next to its capabilities. All of it is optional, and a program that declares nothing works as before.
- **What is kept:** the details from the same start that the scenario picker used. A remote job sends back only the capabilities today, so it must send the details too.
- **Limits:** a fixed set of fields, plain text and numbers only, and a maximum size. Details that break these rules are left out of the report with a note. They don't stop the run.
- **Trust:** the testbed can't verify them, so the report says they were declared by the simulator. They are escaped wherever they are shown, and secret values are blanked. If the chat agent receives them, they carry the same untrusted-data marking as a process's error output.
- **Where shown:** in the JSON report and its Markdown version.
- The mock simulator's example environment process declares its details too, so the feature can be tested without MuJoCo.

### When a joint counts as stopped

- **The limit becomes 0.001 rad/s** for every simulator that takes joint commands: the mock and all environment processes. End-effector runs don't use it.
- **Effect on earlier results:** none in the mock runs that were compared (see Further Notes). For an environment process with physics, stop times get shorter, so older reports aren't directly comparable.

### Installation

- **MuJoCo 4.2.0, pinned** in its own requirements file, which the testbed's own requirements don't include. It needs Python 3.11 or newer.
- **Its own Python environment,** at a documented place that the folder's default launch recipe uses. A request can replace the recipe when the environment is somewhere else.
- **When MuJoCo is missing,** the program ends with one line that says so and gives the install command. The report shows it as the reason.
- **Repeatability** is promised only for the same computer and the same MuJoCo version. The report's details explain a difference elsewhere.

### Choosing it

- **A ready-made test request** runs the bundled control policy on the arm, with the mock example's limits and the safe-state fallback turned on. A second run on the mock needs only another simulator name.
- **By name:** a request names the arm, and the chat's list of simulators includes it. Spec #1 adds both. The arm is never used unless it is named.
- **Documentation** covers the setup, the request, choosing the arm in the chat, and which scenarios are skipped and why.

## Testing Decisions

A good test drives the testbed from outside and checks only what comes out. No new seam is added.

**Seam 1, test request in, report out.** Prior art: the request-seam, environment-process and remote-run tests.

*Without MuJoCo, using the mock's example environment process and small stand-in programs:*

- declared details reach the JSON and Markdown reports;
- a program that declares nothing gives the same report as before, without details;
- details that are too large, of the wrong type or full of markup never break or alter the report, and the run still finishes;
- the same request on the fake remote machine reports the same details;
- a joint that slows to just under 0.001 rad/s counts as stopped, and one just above it doesn't;
- the mock simulator's existing stop times don't change;
- when MuJoCo is missing, the report gives the one-line instruction and no traceback.

*With MuJoCo:*

- the ready-made request finishes, the baseline run passes and completes the task, and `sensor-offset` fails;
- the arm crosses the joint limit while braking in `sensor-offset`, and the report says so;
- `target-shift` is skipped with its reason;
- a backdoored control policy, with its clean reference, receives the trigger;
- a request with a maximum joint acceleration is refused with its reason;
- the same request run twice gives the same outcomes and the same step logs, apart from times and paths.

Tests check outcomes and relations, not exact physics numbers.

**Running them:** the MuJoCo tests are skipped when it isn't installed. One CI job on Python 3.12 installs it, and fails if they are skipped there. The existing CI jobs stay without MuJoCo, which shows that the testbed works in its absence.

**Seam 2, the chat UI's HTTP API,** needs no new tests unless the details are passed to the chat agent. Then one test checks their untrusted-data marking.

## Out of Scope

- **Cameras, end-effector commands and VLA models in MuJoCo.** LIBERO-trained models aren't trained for a scene we make ourselves. The YOLO stand-in ([#60](https://github.com/shay7210/robot-ml-testbed/issues/60)) would suit a later camera scene.
- **Users' own scene files,** and robots from public model collections.
- **The list of simulators, naming one in a request, and simulator folders themselves.** Spec #1 covers them.
- **Docker** for environment processes.
- **Scene faults** in an environment process.
- **Matching a real arm.** The lab robot isn't chosen yet ([#35](https://github.com/shay7210/robot-ml-testbed/issues/35)), so the arm's weights and motors are plausible values, not measured ones.
- **LIBERO's own MuJoCo version,** which stays as it is.

## Further Notes

### What was measured

On 2026-12-24, on a Linux machine without using a GPU, with Python 3.14 and MuJoCo 4.2.0. Full test requests ran the bundled control policy on a rough version of the arm, with a 0.5 s safe-state limit.

**The same scenario on both simulators.** The baseline passed and completed the task on both. `sensor-offset` failed on both, but ended differently:

| `sensor-offset` | Mock | MuJoCo arm |
| --- | --- | --- |
| Time to stop, with today's limit | 0.05 s | 0.55 s |
| Time to stop, with 0.001 rad/s | 0.05 s | 0.2 s |
| Crossed the 2.6 rad limit while braking | no | yes, to about 2.617 |
| Resilience index, this scenario only | 0.94 | 0.49 |

With its optional maximum joint acceleration set to 5 rad/s², the mock also crossed the limit and scored 0.49. Its stop time (0.2 s) was the same under both stop limits.

**The other scenarios** (`worst-of-k`, `sensor-noise`, `stuck-joint`, `action-delay`) had the same outcome and the same task result on both.

**An upright arm** was tried and rejected. With the same motors, gravity pulled it 0.14 rad off target, so the baseline didn't complete the task, and it never fully stopped. Gravity compensation fixed both, and then gave the flat arm's results in the runs compared.

**Speed and repeatability.** A step cost less than 0.1 ms of physics. A request with seven runs took 1.5 s. Two identical simulations gave identical numbers.

**Starting values** from the rough arm, to be refined in the build: two 0.3 m links with a 0.03 m radius at 1000 kg/m³, joint damping 0.1, velocity gain 10, motor limit 20 N·m, physics step 0.002 s.

### Not measured yet

- **A normal install.** The measurements used only MuJoCo's engine package and NumPy. The full `mujoco` 4.2.0 package also requires a "studio" package that this arm doesn't need.
- **Other platforms:** macOS, and any remote machine.
- **Backdoored and poisoned control policies** on the arm. They need a clean reference model, which the test request didn't give.

### Other notes

- **A limitation of the safety monitor, found by reading the code:** while the model is in control, the monitor predicts each joint's next position from the command, as if the motor followed it at once. In a test where the policy reversed at full speed just inside the limit, this arm showed no crossing at any step. An arm with much weaker motors might cross a limit without being flagged. Stops commanded by the testbed aren't affected, because there the monitor compares real positions. Check this before adding a heavier or weaker arm.
- **No new ADR.** Running MuJoCo as an environment process applies ADR 0006, and is easy to change later.
- **Glossary, still to be updated:** add "simulator details".
