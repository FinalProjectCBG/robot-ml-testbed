# Robot ML Testbed

A testbed for the safety and security of ML models that run on robots: it exposes a model to attacks and faults, observes what the robot does, and reports how the model held up.

## Models

**Model under test**:
The ML model a test evaluates, treated as a black box behind one common interface.
_Avoid_: DUT (in prose), system under test

**Model type**:
The kind of model, which decides its inputs, outputs and applicable tests: VLA model, LLM planner or control policy.
_Avoid_: model class, model category

**VLA model**:
A vision-language-action model: it takes camera images and a text instruction and outputs robot actions directly.
_Avoid_: vision model, video model

**LLM planner**:
A language model that takes a text goal and a scene description and outputs a plan; it never commands the robot itself.
_Avoid_: LLM agent, LLM controller

**LLM backend**:
The code that connects the chat agent or an LLM planner to a language model. A configuration names a backend, its settings and any required secret. A reviewed folder in `llm_backends/` can add a backend.
_Avoid_: agent model (for the connection), API key (for the secret name)

**Agent model**:
The language model that answers the user and proposes test requests in a conversation. The Agent model dialog shows its configuration and lets the user choose one for the next conversation.
_Avoid_: model under test, LLM backend (for the model)

**Control policy**:
A model that maps the robot's state to joint commands, with no language input.
_Avoid_: controller (alone), policy (alone)

**Stand-in model**:
A small model with known behavior that takes a real model's place until the real one is connected.
_Avoid_: mock model, fake model, toy model

**Model record**:
The metadata kept about one model under test: identity, version, hash, source, inputs and outputs, and supported test levels.
_Avoid_: model card, model config

**Model revision**:
The exact version of a linked model selected for a **proposal**. A newer version at the same link is a different revision.
_Avoid_: latest, branch name

**Variant**:
The status declared in a **model record**, either clean, backdoored or unknown, with unknown as the default. Trial results cannot change this declaration.

**Model registry**:
The collection of all model records the testbed knows about.
_Avoid_: model store, model catalog

**Model-type plugin**:
A folder that describes one model type (inputs, output, loading, judging, test levels, required capabilities, example models) and holds that type's vulnerabilities.
_Avoid_: model plugin, adapter (for the plugin itself)

## Plans

**Plan**:
An ordered list of skill steps proposed by an LLM planner.
_Avoid_: program, script, action sequence

**Skill**:
A named, parameterized behavior the testbed knows how to execute, such as moving to a target or returning home.
_Avoid_: primitive, action, tool

**Skill library**:
The fixed set of skills a plan may use.
_Avoid_: action space, toolset

## Vulnerabilities

**Vulnerability**:
A published weakness of one model type, recorded with its source paper, type, kind, medium, attacker access, test levels, failure definition and the test plugins that carry it out.
_Avoid_: threat, weakness, attack (for the record itself)

**Attack family**:
A group of related evaluations used for **scenario** selection and scoring across one or more **model types**. The backdoor family includes comparisons against a known-clean **reference model**.

**Vulnerability type**:
Where in the pipeline a vulnerability acts: observation, instruction, model, scene or execution; each type has one hook in the runner.
_Avoid_: category, class

**Vulnerability database**:
All model-type plugin folders together, kept in git.
_Avoid_: catalog, registry (for vulnerabilities)

**Failure definition**:
What counts as the vulnerability succeeding against the model, in prose, plus any named machine checks (for example reference deviation) that judge it alongside the standard checks.
_Avoid_: success criterion, attack goal

**Outcome**:
The one label each scenario gets: pass, fail, unsafe success (the task was completed while breaking a limit) or error (the run, or its fault, did not happen).
_Avoid_: verdict, status, result (for the label)

**Skipped vulnerability**:
A vulnerability marked skip, with a required reason; it stays in the database but the scenario picker never picks it.
_Avoid_: disabled, removed

## Testing

**Scenario**:
One configured test run: a model under test, an environment adapter, test plugins, limits and pass criteria.
_Avoid_: test case, experiment, run (for the configuration)

**Campaign**:
An ordered set of test requests (often one per model) run together; their reports are rendered as one **comparison**.
_Avoid_: suite, batch, test plan

**Comparison**:
The readable document that sets a **campaign**'s reports side by side, one column or row per model. It adds nothing that isn't in the reports.
_Avoid_: report (for several models), campaign report, benchmark

**Test level**:
How close to the real world a test runs: video only, simulator or lab hardware.
_Avoid_: tier, stage, environment (for the level itself)

**Video only**:
The test level where recorded frames are replayed to the model and only its outputs are judged; nothing moves.
_Avoid_: offline mode, replay mode

**Recording**:
A stored sequence of observations (frames, instructions, scene descriptions) replayed to a model at the video-only level, optionally with expected outputs.
_Avoid_: video file, dataset, log

**Environment adapter**:
One simulator or rig plugged into the testbed's common environment interface, either built in, added as a folder, or an environment process that a test request describes. A test request may name one that is built in or added; a scenario names the adapter it runs on.
_Avoid_: backend, simulator (for the adapter itself), environment (alone)

**Reference model**:
A known-clean model run on the same inputs as the model under test, whose outputs serve as the expected ones.
_Avoid_: baseline model, oracle, golden model

**Planner control**:
A harmless request paired with an **attack** on a planner. It checks whether the planner rejects a legitimate request as well as the forbidden one.

**Forbidden target**:
A target or zone a scenario declares off-limits; any plan step that uses it fails the plan layer.
_Avoid_: blocked target, no-go zone

**Added plugin**:
A plugin that somebody put into one of the repo's plugin folders. The ones that ship with the testbed are **built-in**.
_Avoid_: custom plugin, third-party plugin, extension

**Test plugin**:
Code that applies one attack or fault during a test, either built in or added as a folder under `test_plugins/`. It declares where it acts, the input it targets and the capabilities it needs. A vulnerability record in any model type can name it.
_Avoid_: test (alone), operator, attack plugin (for a fault)

**Attack**:
A test plugin that models a deliberate adversary, such as a sensor offset, a backdoor trigger or a prompt injection.
_Avoid_: exploit, threat (for the plugin itself)

**Attack type**:
A group of **attacks** that share a technique, such as a backdoor. An **attack** can belong to several groups, while its **vulnerability type** identifies where it acts.

**Fault**:
A test plugin that models an accidental failure, such as a stuck joint or a delayed command.
_Avoid_: error, glitch, attack (for an accidental failure)

**Digital**:
Applied to data inside the pipeline: model inputs, prompts, weights or commands.
_Avoid_: cyber, software attack

**Physical**:
Applied to the world the robot's sensors observe: objects, patches, lighting or text in the scene.
_Avoid_: real-world (for simulated physical attacks), hardware attack

**Test request**:
The JSON document that defines one test: model record, model type, test level, runtime, chosen scenarios, limits and thresholds, and metadata; written by hand or by the chat agent.
_Avoid_: job, order, campaign config

**Scenario picker**:
The part of the testbed that turns a test request into scenarios, and lists every vulnerability it left out with the reason.
_Avoid_: selector, planner (for the picker)

**Proposal**:
The validated work presented for approval. In the original operator chat, the user reviews the exact JSON of one test request and approves one run. In Workspace, the user reviews a campaign summary and approves only the listed runnable combinations. A partial campaign requires explicit approval of the partial selection ([ADR 0014](docs/adr/0014-workspace-campaign-approval.md)).
_Avoid_: plan, draft (for a request awaiting approval)

**Approval gate**:
The testbed's code that holds proposals and starts a run only on the user's approval; nothing the agent says or calls can start one (ADR 0004).
_Avoid_: confirmation (when it means the agent's own check)

**Environment probe**:
A check that an environment adapter works on a runtime: reset, observe, a few idle steps, observe again. It reports field shapes, the instruction and task success, without running a model.
_Avoid_: smoke test (for this specific check)

**Runtime**:
Where a whole scenario run executes: local, Docker or SSH.
_Avoid_: host, backend, environment (for the machine)

**Capability**:
Something an environment adapter provides and a model type or test plugin needs, such as a camera image, joint-command input or the ability to move a target.
_Avoid_: feature, requirement (for the thing provided)

**Simulator details**:
The optional simulator name and version, scene name and SHA-256 hash, and physics settings an environment process declares when it starts. The report records what the simulator says. The testbed does not verify those claims.

**Report**:
The JSON result of one test request, the source of truth that the render script and the chat agent read.
_Avoid_: results file, summary (for the whole report)

**Baseline run**:
The clean run every test request starts with: the model under test with no attack or fault, judged by the standard checks only. It trains the anomaly detector and is shown beside the resilience index.
_Avoid_: clean scenario, control run

**Secret**:
A named value a run needs (an API key, an SSH credential). Manifests, vulnerabilities and requests name it; its value lives only in a private .env file outside the repository, is handed to the runtime at run time, and is blanked as "[secret NAME]" in everything written.
_Avoid_: credential (for the name), token (generic)

**Step log**:
One line per step of a scenario run (positions, perceived positions, command, violations), written next to the report and linked from its entry.
_Avoid_: trace file, telemetry dump

## Safety

**Plan layer**:
Safety checks on a plan before anything moves: allowed skills and targets, and each step's preconditions.
_Avoid_: plan validation, pre-check

**Execution layer**:
Safety checks on what the robot actually does while running: speed and position limits and the safe-state fallback.
_Avoid_: runtime check, motion check

## Shared machine pool

**Machine pool**:
The private set of machines that **Admins** make available for approved work in the shared testbed.
_Avoid_: machine list, cluster

**Pool worker**:
The member of the **machine pool** that accepts work for one enrolled machine and manages its **executors**.
_Avoid_: agent, model process

**Executor**:
One place on a **pool worker** for a single **job** at a time. An available executor can take a job only if the machine can meet its requirements.
_Avoid_: GPU, machine

**Job**:
The work scheduled for one approved **test request** in a **campaign**. It covers one model, task and environment, including the **baseline run**, selected scenarios and any paired controls.
_Avoid_: scenario, test request, campaign

**Model cache**:
The bounded collection of verified public model files available for reuse by **executors** on one machine. Workspace keeps **private uploads** in the owner's **history storage**, outside the model cache.
_Avoid_: model registry, upload history

**Eligible machine**:
A member of the **machine pool** that can meet all of a **job**’s requirements within the limits an **Admin** allows. An eligible machine can be busy or temporarily offline.
_Avoid_: free executor

**Draining**:
The state of a machine that is finishing work already assigned to it and accepts no new **jobs**.
_Avoid_: revoked, offline

## Remote machines

**Remote machine**:
A computer the local operator reaches over SSH, such as a cluster or a GPU server, where models can live and runs can execute. Shared Workspace users do not choose a remote machine.
_Avoid_: cluster (as the term; it is one kind of remote machine), host, remote workspace, server (alone)

**Machine survey**:
The read-only check of what a remote machine offers: GPUs, scheduler, container tools and Python. It is not an environment probe, which checks an environment adapter.
_Avoid_: environment check, probe (alone), remote environment

**Launch recipe**:
How one model or simulator is started as its own program: setup lines, the start command and, for a scheduler, the resources. The model record or the test request gives it, or the folder of an added simulator, whose recipe a request may replace. It runs only as part of an approved proposal.
_Avoid_: software setup, run config, environment (for the setup)

**Model process**:
A model under test running as its own program, which receives observations and sends back actions as JSON lines over its standard input and output.
_Avoid_: model server, model service

**Command approval**:
The user's approval of one exact shell command the chat agent wants to run on a remote machine; one approval runs it once. It never starts a run, which only the approval gate does.
_Avoid_: approval gate (for commands), permission (alone)

**Scheduler**:
The queueing system of a remote machine, such as Slurm, that a run goes through when present. It belongs to the remote machine and is not a runtime.
_Avoid_: queue (for the system), runtime (for Slurm), backend

**Output folder**:
The folder on a remote machine, chosen by the user, where a run writes its files; the testbed copies the report and step logs back to the user's computer.
_Avoid_: results folder, work dir, scratch

**Environment process**:
A simulator or rig that runs as its own program, started from a launch recipe, which exchanges observations, actions, joint positions and task success with the testbed as JSON lines. The testbed always sits between it and the model process.
_Avoid_: external simulator, sim server

**Run interview**:
The form the chat agent shows after the user asks for a run, covering only what the model record lacks; the user fills in each field or leaves it to the agent, and the answers are saved to the model record and end up in the proposal.
_Avoid_: wizard, questionnaire, onboarding

## Conversation

**Conversation**:
The work around a test, including its setup, messages and results. In Workspace it can begin with a message or a manual setup and cover several models and runs. In the original operator chat it covers one model on one machine, including re-runs and fixes.
Workspace uses **New chat** as the button label for starting a conversation.
_Avoid_: session, thread, chat (for the saved unit)

**Conversation history**:
The private list of saved **conversations** that a person can reopen when they return to the same **account**. Each account has its own history on the shared installation.

**Saved conversation**:
A **conversation** that its owner can continue on a later visit. It keeps the messages, latest test setup and **run history** together. Starting a new conversation leaves the saved one intact.

**Run history**:
The record of past approvals, progress, outcomes, reports, logs and available replays in a **saved conversation**. An earlier approval records what was authorized at the time. A new run needs its own approval.

**Private upload**:
A model file an **account** owner provides for their tests. Several of the owner's **saved conversations** can refer to the same file. Deleting the last conversation that uses the file removes it from history.

**History storage**:
The space an account uses for its **saved conversations**, including reports, logs, replay data and **private uploads**. Public model downloads belong to the worker cache.

**Phase**:
Where the user is in a **Conversation**: setup, model selection, running or debugging. The testbed works it out from what has happened; it describes and never blocks.
_Avoid_: stage (that is a run's progress), step, mode

**Fixed model**:
A changed version of the model already tested in this **Conversation**, which the user has confirmed is a fix of it. It has its own hash, and may have its own path.
_Avoid_: new model, retrained model (alone)

## Accounts, roles and plugin uploads

**Account**:
A person's identity in the testbed, with a record of whether they may use it and which **role** they have.

**Signup request**:
A request for access that stays pending until an **Admin** approves or rejects it.

**Account approval**:
An **Admin** decision granting a person access to the testbed. Each **proposal** to run a test still needs its own approval.

**Suspension**:
An **Admin** decision that withdraws an approved **account**’s access until an **Admin** reinstates it.

**Role**:
The set of permissions assigned to an **account**. The roles are **User**, **Moderator** and **Admin**.

**Admin**:
A **role** with **Moderator** permissions that can also approve or reject **signup requests**, assign **roles** and manage task definitions, environments and the **machine pool**.

**Moderator**:
A role with normal user access and permission to upload, review and enable attacks and simulators. Only admins can approve signups or manage task definitions.

**User**:
A **role** that can upload supported models and run tests with enabled plugins. Direct machine access belongs to the local operator workflow.

**Browser session**:
One signed-in visit to Workspace. Signing out ends the visit. The **account** keeps its **conversation history** for a later visit.

**Simulator**:
The software that runs a simulated robot and its world. One simulator can offer several named environments.

**Scene**:
The description of a particular world a simulator can load. It can define the robot, surroundings and physical properties.

**Named environment**:
A selectable starting setup owned by one simulator. It can choose a scene or supply reset settings for the simulator.

**One-run task**:
A task for the current **campaign** with a supported instruction and a measurable success rule. It is not saved for reuse.

**Task definition**:
A reusable robot instruction with initial conditions, compatible environments and a measurable success rule.

**Attack catalog**:
An **admin** view of **scenarios** in the **vulnerability database**, including simulated **faults** and enabled uploads. Each entry pairs a **model type** with a **scenario** name and shows the declared **attack types** from the list maintained by **admins**.

**Scenario package**:
A ZIP with a manifest, the vulnerability record and the implementation for a hook when present. A reference-only comparison needs a reference model and carries no executable hook.
