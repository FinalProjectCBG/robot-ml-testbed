# Spec: Testing Models Where They Live, on Remote Machines

Status: ready-for-agent

Source: synthesized with the `to-spec` skill from a grilling session on 2026-12-10, held with grilling and domain-modeling (rounds 1–6, including the UI). It adds to `spec.md` and doesn't replace it. Vocabulary follows `GLOSSARY.md`, whose "Remote machines" section was written during the grilling. ADR 0004 (approval gate) still holds. ADR 0005 (command approval) and ADR 0006 (JSON-lines processes) are new. Tickets are numbered from 40.

## Problem Statement

Researchers want to test the models they actually deploy. Those models are often large VLA models or LLM planners that live on a cluster or a GPU server and only run there: they need its GPUs, its scheduler and its software modules.

Today the testbed's SSH runtime copies the code and the model from the user's computer to the remote machine and runs one batch over a single SSH call. That is a poor fit for a cluster:
- **Models:** a 15 GB checkpoint shouldn't be copied, and some models can't leave the cluster.
- **Scheduler:** jobs have to go through Slurm instead of the login node.
- **Environments:** each model needs its own conda or modules setup.
- **Launching:** the testbed only knows how to load a few model formats itself.

The chat agent also can't see anything on the remote machine. It can't find a model or check the GPUs, and it can't help when a model fails to start.

The user wants the chat agent to work against a remote machine the way Claude Code works over SSH. It should look around, find and inspect models, check what the machine offers and propose test runs that execute there, with the user approving every run and every command that isn't read-only.

## Solution

The testbed and the chat stay on the user's own computer and connect out over SSH to a registered **remote machine**:
- **Registration:** it uses the host alias from the user's `~/.ssh/config`. SSH handles keys, jump hosts and logins, and the testbed never reads key files or types passwords.
- **The agent's power:**
  - **read-only tools:** these run freely, but only inside the model locations and output folders the user chose;
  - **machine survey:** this reports GPUs, the scheduler, container tools and Python;
  - **command approval:** any other shell command needs the user's approval of its exact text (ADR 0005).
- **Starting a run:** this still happens only through the approval gate (ADR 0004).

The user decides how the model, and optionally the simulator, start:
- **Launch recipe:** for each, it holds setup lines, a start command and resources for the scheduler.
- **Processes:** each runs as a separate process that speaks JSON lines: a **model process** and an **environment process**. The testbed always sits in the middle, so attacks and faults still apply (ADR 0006).
- **Built-in simulator:** `mock_sim` stays a built-in environment adapter.

**Before a run, the run interview:** when the user says "run the testbed on X", the agent shows a **run interview** form with only what the model record lacks:
- the remote machine, the model location and the output folder;
- the launch recipes;
- four time limits;
- the limits;
- the scenarios.

The user fills in any field or leaves it to the agent, which gives a short reason for each value it picks. Scenarios are picked from this model's earlier reports. Everything ends up as exact text in the proposal.

**During and after a run:**
- **Scheduler:** with a scheduler, the run goes through it as a job, and progress shows it queued. Without one, the run starts directly over SSH.
- **Live view:** while a run goes, the results pane shows its progress only (the stage line, the scenario that runs, queued or running, Cancel run): no scenario is drawn and no scenario's result is shown. Once the run has ended (finished, cancelled or failed), each scenario that has a step log is replayed once from the step log in the run's output folder (copied back for a remote run), followed by the report and the agent's explanation (ticket 55). It is drawn for the model type: the arm, the VLA camera frame and actions, or the LLM planner's checked plan list, with a timeline as the fallback.
- **Results:** the report and step logs are copied back to the user's computer, and large files stay remote, listed with their paths.
- **Failures:** if the model or simulator fails to start, the run stops, and the agent suggests a fix the user approves as a new proposal.

## User Stories

**Registering and seeing remote machines**

1. As a researcher, I want to register a remote machine by naming a host alias from my `~/.ssh/config`, so that the testbed uses the same connection, keys and jump hosts I already use.
2. As a researcher, I want the testbed never to read my SSH key files or ask for my password, so that my credentials stay with SSH and my ssh-agent.
3. As a researcher whose cluster needs 2FA, I want the testbed to reuse a connection I opened once in a terminal, so that I can test there without the page handling my codes.
4. As a researcher, I want a Machines panel that shows each remote machine as connected, needing a login or unreachable, so that I know before a run whether it can work.
5. As a researcher, I want the Machines panel to tell me the exact `ssh <name>` command to run when a machine needs a login, so that I can fix it in one step.
6. As a researcher, I want to see each machine's last machine survey (GPUs, scheduler, container tools, Python with numpy), so that I know what it offers without logging in myself.
7. As a researcher, I want a Survey again button, so that I can refresh what the testbed knows after the cluster changes.
8. As a researcher, I want the machine survey to say clearly when the remote Python lacks numpy, so that I don't find out halfway through a run.
9. As a researcher, I want to override what the survey detected, such as the scheduler, so that an unusual cluster still works.
10. As a researcher, I want machines added and edited in a config file, not on the page, so that connection details never go through the browser.

**What the agent can see and do**

11. As a researcher, I want the agent to list, find and inspect models inside the model locations I chose, so that it can help me pick and describe the model to test.
12. As a researcher, I want to give a parent folder such as `/data/models/` as a model location, so that the agent can discover models inside it without my naming each one.
13. As a researcher, I want the agent's read-only tools to refuse anything outside my model locations and output folders, so that it can't wander through a shared cluster.
14. ~~As a researcher, I want each read-only call to show as a quiet, collapsible line in the chat with what it returned, so that I can see what the agent looked at.~~ Changed by ticket 53 (user, 2026-12-11): the chat shows no tool lines; a machine the agent could not reach, or one that needs a login, is told to the user as a notice line.
15. As a researcher, I want the agent to ask for any other shell command through a command approval card, so that nothing changes on the cluster without my OK.
16. As a researcher, I want the command approval card to show the machine's name, the exact command and the agent's reason, so that I know exactly what I'm approving.
17. As a researcher, I want a ⚠ line on the card when a command touches anything outside my folders, so that risky commands stand out.
18. As a researcher, I want one approval to run the command once, so that approving one command never approves another.
19. As a researcher, I want an old or edited command to run nothing, so that what runs is always the text I approved.
20. As a researcher, I want command output limited in size, marked as untrusted and with secrets blanked before the agent sees it, so that text on the cluster can't easily steer the agent or leak a secret.
21. As a researcher, I want commands to stop after a time limit, so that a stuck command doesn't hang the chat.
22. As a researcher, I want the agent never to put secret values in a command, so that secrets don't end up in shell history or logs.
23. As a researcher, I want approved commands collapsed to the command and the start of the output, so that the chat stays readable.
24. As a researcher, I want the command approval card to look clearly different from the proposal card, so that I never confuse approving a command with approving a run.
25. As a researcher, I want a command approval never to start a run, so that the approval gate stays the only way a run starts.

**Launch recipes, model processes and environment processes**

26. As a researcher, I want to write a launch recipe for my model (setup lines, start command and resources), so that any model that runs on my cluster can be tested.
27. As a researcher, I want the launch recipe kept in the model record, so that I write it once per model.
28. As a researcher, I want the launch recipe to be part of the proposal's exact text, so that none of its commands run without my approval.
29. As a researcher, I want my model to run as its own process that exchanges JSON lines, so that its framework, language and packages never mix with the testbed's.
30. As a researcher, I want a small Python wrapper where I only write `act(observation)`, so that wrapping an existing model takes minutes.
31. As a researcher, I want the model process started once per run and reset between scenarios, so that a slow-loading VLA loads only once.
32. As a researcher, I want the baseline run to use its own model process, so that an earlier attack can't leave state behind in it.
33. As a researcher, I want to launch my own simulator as an environment process from its own launch recipe, so that I can test on the simulator my model was built for.
34. As a researcher, I want the testbed always to sit between my simulator and my model, so that observation, instruction and execution attacks still apply.
35. As a researcher, I want the built-in `mock_sim` to keep working with no recipe, so that quick tests and demos stay simple.
36. As a researcher, I want the existing control policy to run as a model process too, so that the new path is proven on a model I already know.
37. As a researcher, I want a model or simulator that fails to start to stop the whole run before any scenario, with the end of its error output, so that I don't get a report full of meaningless errors.
38. As a researcher, I want the agent to read that error output and suggest a fix to the recipe as a new proposal showing the old and new lines, so that I decide what changes.
39. As a researcher, I want nothing retried on its own after a failure, so that the cluster isn't hit by repeated failing jobs.
40. As a researcher, I want a model process that crashes mid-run to give that scenario an error outcome and start a new process for the next, so that one crash doesn't lose the whole run.
41. As a researcher, I want the agent's explanation to point out crashes and suggest a fix, so that I know what to change for next time.

**Time limits**

42. As a researcher, I want to set a start-up limit, so that a model that never becomes ready doesn't hold the run.
43. As a researcher, I want to set a step limit, so that a hung model is caught quickly.
44. As a researcher, I want to set a scenario limit, so that a model that answers but never finishes is stopped.
45. As a researcher, I want to set a job wall time when there's a scheduler, so that the job asks the scheduler for the right amount of time.
46. As a researcher, I want the agent to suggest each limit with a reason, so that I don't have to guess load times.
47. As a researcher, I want a request with any limit unset to fail validation, so that no hidden default decides how long my run may take.

**The run interview**

48. As a researcher, I want to say "run the testbed on X" and get a form, so that I give the run's details in one place instead of a long chat.
49. As a researcher, I want the form to ask only for what the model record lacks, so that repeat runs need almost no input.
50. As a researcher, I want to tick "let the agent decide" on any field, so that I can hand over the details I don't care about.
51. As a researcher, I want each value the agent picks to come with a one-line reason, so that I can check its choice.
52. As a researcher, I want machine and folder pickers in the form, so that I choose from what's registered instead of typing paths.
53. As a researcher, I want the launch recipe editable as text in the form, so that I can write or fix it directly.
54. As a researcher, I want my answers saved to the model record when I press Use these, so that the next run reuses them.
55. As a researcher, I want everything from the form to appear in the proposal as exact text, so that my approval still covers every value.
56. As a researcher, I want the limits to start from the environment's reference limits, so that the agent never loosens them by guessing.

**Choosing scenarios from history**

57. As a researcher, I want the agent to propose re-running the scenarios that failed last time, so that I can check a fix.
58. As a researcher, I want the agent to propose vulnerabilities never run on this model, so that coverage grows over time.
59. As a researcher, I want the agent to propose scenarios that passed only by a small margin, so that borderline results get checked again.
60. As a researcher, I want clear passes skipped unless I ask, with the proposal saying which and why, so that runs stay short without hiding anything.
61. As a researcher, I want history to come only from earlier reports of the same model record (same hash), so that results from a different model version aren't mixed in.
62. As a researcher, I want chat memory kept out of scenario choice, so that every reason the agent gives can be traced to a report.

**Schedulers and output folders**

63. As a researcher on a Slurm cluster, I want the run sent as a Slurm job with my recipe's resources, so that it respects the cluster's rules.
64. As a researcher on a plain GPU server, I want the run to start directly over SSH, so that no scheduler is needed.
65. As a researcher, I want to choose each model's output folder, so that runs write where I have space and permission.
66. As a researcher, I want each run to write to its own folder inside the output folder, so that runs never overwrite each other.
67. As a researcher, I want secrets passed to the job through its environment and never written to a file, so that they don't sit on shared storage.
68. As a researcher, I want the report and step logs copied back to my computer after the run, so that my reports stay in one place.
69. As a researcher, I want large files such as recordings left on the remote machine and listed with their paths and sizes, so that nothing huge is copied by surprise.
70. As a researcher, I want a Copy path button and a Fetch button for each remote file, where Fetch goes through a command approval, so that moving data off the cluster is always my choice.
71. As a researcher, I want a lost or killed job to end the run with an error outcome that says why, so that I'm never left waiting on a run that will never finish.
72. As a researcher, I want the remote model hashed inside the first job, so that a large checkpoint isn't hashed on the login node.
73. As a researcher, I want the proposal to show a fingerprint (path, size and modification time) until the hash is known, so that I still see exactly which file I'm approving.
74. As a researcher, I want the report to record the real hash and the testbed to cache it, so that later runs are tied to the exact model.
75. As a researcher, I want the next proposal to flag when the model changed since its hash was cached, so that I notice when I'm testing a different file.

**Progress and live views**

76. As a researcher, I want the progress card to name each stage (uploading, queued with the Slurm job number, starting the model and simulator, scenario n of N, copying back), so that I know where a remote run stands.
77. As a researcher, I want to see the queue position or estimated wait when Slurm gives it, so that I know how long until it starts.
78. As a researcher, I want a Cancel run button that asks me to confirm and then cancels the job or stops the processes, so that I can stop a run I no longer need.
79. As a researcher, I want to follow a remote run by its progress (queued, running, the scenario that runs) while the job runs, and see each scenario replayed smoothly once the run has ended, so that I see the results once and never a laggy copy drawn from step logs that arrive by polling. (Changed by ticket 55: the live view no longer follows the run while it goes, for local and remote runs alike.)
80. As a researcher testing a control policy, I want the live arm view I have today, so that nothing is lost.
81. As a researcher testing a VLA model, I want to see each step's camera frame as the model saw it, attack included, plus its actions as small graphs, replayed once the run has ended, so that I can watch an attack take effect.
82. As a researcher testing a VLA model in a simulator that reports joint positions, I want the arm drawn as well, so that I can see what the robot does.
83. As a researcher testing an LLM planner, I want the plan steps listed one by one in the replay after the run, each checked by the plan layer, with forbidden targets or skills in red and the injected instruction shown alongside, so that I can see a prompt injection take hold.
84. As a researcher testing any other model type, I want a timeline of the step log's numbers with violations marked, so that every model type has a live view.
85. As a maintainer, I want each model-type plugin to declare its live view, so that a new model type brings its own view without changes to the page's core.

**Testing and trust**

86. As a maintainer, I want the whole remote path tested with fake ssh and fake Slurm commands, so that the suite never needs a cluster.
87. As a researcher, I want an optional test against my real remote machine that runs only when I name it in an environment variable, so that I can check my own setup on demand.
88. As a researcher, I want a request that ran on a remote machine to give the same report as the same request run locally, so that the runtime never changes the results.

## Implementation Decisions

**Delivery order:** these are separate tickets, each useful on its own. The first two need no cluster:
1. **40, model process:** the JSON-lines protocol, the Python wrapper and the launch recipe for models, plus the start-up and step limits, running locally. The existing control policy moves behind it as the first example.
2. **41, environment process:** the same protocol for simulators, with a second copy of `mock_sim` running as a process to prove the testbed stays in the middle.
3. **42, remote machines:** the registry from SSH host aliases, the connection status, the machine survey, and read-only tools limited to model locations and output folders.
4. **43, command approval:** the agent's shell-command tool, the approval endpoint and its card (ADR 0005).
5. **44, scheduler and output folder:**
   - Slurm submit, status and cancel;
   - per-run output folders;
   - polling the step logs, copied back a poll at a time (the page draws them only once the run has ended, ticket 55);
   - copying results back;
   - lost-job handling;
   - remote hashing and its fingerprint.
6. **45, run interview:** the form, "let the agent decide", the four limits, saving answers to the model record, and picking scenarios from history.
7. **46, live views per model type:** VLA frame and actions, the LLM planner's plan list, and the fallback timeline.

**Model record changes:**
- **Location:** the record gains a location, either on the user's computer or on a named remote machine with a path. A remote model isn't copied: it is read where it is.
- **Recipes and limits:** it gains the model's launch recipe, the environment process's launch recipe (optional), the output folder and the four time limits.
- **Interview answers:** these are saved here.

**Hash:** it stays the model's identity. For a remote model it's taken inside the first job and cached on the remote machine, keyed by path, size and modification time. Until then the proposal carries the fingerprint, and the report always carries the real hash.

**Launch recipe:** setup lines, a start command, and resources for the scheduler (GPUs, memory, wall time). It belongs to one model or one environment process. It runs only as part of an approved proposal.

**Model process protocol (ADR 0006):**
- **Messages:** one JSON object per line on standard input and output. Message kinds are `reset`, `observe` (observation in, action out) and `close`.
- **Ready:** a model process signals it is ready by answering a first `hello`, which starts the start-up limit and is checked against it.
- **Logging:** anything the model prints to standard error is kept in the run's folder.
- **Observations:** they follow the model type's declared inputs. Camera frames travel as encoded images.
- **Wrapper:** the Python wrapper hides the protocol, so the user implements `act(observation)` and optionally `reset()`.

**Environment process protocol:** the same framing, with `reset`, `step` (action in, then observation, joint positions, task success and the instruction out) and `close`. It declares its capabilities in its `hello` answer, so the existing capability check between model types and environment adapters still applies. Environment adapters become either built-in or an environment process.

**Run flow on a remote machine:**
- **Code:** the testbed's code is copied as today. It runs with the remote machine's named Python, which must have numpy, and the survey checks this.
- **Inside the job:** the scenario loop, the environment adapter and the model process all run there. Without a scheduler they start over SSH instead.
- **Input:** the job's input, minus secrets, is written to the run's folder. Secrets reach the job through its environment.
- **Progress:** it is read by polling the run folder's step logs and status file over SSH every few seconds, never over an SSH connection held open for the whole run.

**Scheduler:**
- **Where it belongs:** it is part of the remote machine (Slurm, or none). It isn't a runtime, and the SSH runtime stays the runtime.
- **What the survey does:** it detects the scheduler, and the machine's entry can override it.
- **The Slurm calls:** submit with the recipe's resources and the job wall time, status checks and cancel.
- **Losing the job:** a job that disappears or is killed ends the run with an error outcome giving the reason.

**Time limits:**
- **The four limits:** start-up, step, scenario, and job wall time (only with a scheduler).
- **Validation:** the request validator rejects a request where any applicable limit is missing. There are no defaults.
- **Breaking a limit:** going over the start-up limit stops the run. Going over the step or scenario limit gives that scenario an error outcome.

**Failure handling:**
- **Start-up failure:** this stops the run before any scenario, and the report and progress carry the end of the error output.
- **Mid-run crash:** this gives the scenario an error outcome. A fresh process starts for the next scenario, and the baseline run always gets its own process.
- **Fixes:** the agent's suggested fix is a new proposal. It is never applied or retried on its own.

**Remote machine registry:**
- **Entries:** each is a name, an SSH host alias, the Python to use, an optional scheduler override, and an optional `identity_secret` for machines with no ssh-agent.
- **Folders:** model locations and output folders come from the model records, plus any parent folders the user lists for discovery.
- **Status:** connection status comes from a batch-mode SSH check. "Needs login" is shown when SSH reports it can't authenticate without prompting.

**Agent tools:**
- **New read-only tools:** list a folder, find files by pattern, inspect a model file (size, format, readable metadata, no loading), and run the machine survey. Each refuses paths outside the allowed folders after resolving symlinks and `..`.
- **Command tool:** it only proposes a command. The UI's approval endpoint runs it once, for the approved text and machine, with a time limit and a cap on output size. Output reaches the agent marked as untrusted data with secrets blanked. Commands that contain a known secret's value are refused.
- **Existing tools:** they stay. `propose_request` gains the remote location, the launch recipes, the output folder and the limits.

**Run interview:**
- **The form:** it is a structured message from the agent that the UI renders as a form. Each field is either a value from the user or "let the agent decide".
- **Agent-filled fields:** the agent fills them with a reason for each.
- **Use these:** it saves the answers to the model record, after which the agent writes the proposal.
- **Scenario choice:** it uses only earlier reports with the same model hash: failures first, then vulnerabilities never run, then narrow passes. Clear passes are listed as skipped with the reason.

**Chat UI** (as [spec 32](spec-32-simplify-chat-ui.md) simplified it and [spec 34](spec-34-keep-the-agent-on-task.md) extended it): the page shows what the user needs in order to act or to know the outcome. The rest is folded, one click away, and opens with the keyboard too. A warning, an error or a changed recipe is never folded.
- **Layout:** the chat fills the page until the first proposal. Then the right pane opens and stays open until New run or a reload. It holds the proposal, then the run's progress, then the replay and the report. After a reload it opens again if a proposal is waiting. A one-line note in the chat says when a proposal is ready and when a run has ended.
  - **A proposal during a run:** its card stays above the run's cards, also after the run has ended, and keeps what the user opened or ticked. It goes when it is approved or a newer proposal replaces it. A proposal that arrives after the run and its explanation takes the place of the run's cards.
  - **Two runs at once:** each keeps its own progress, replay, report and explanation. The pane shows the run approved last. A run gets a note in the chat with a button that shows it in the pane again when another run takes its place there, unless the chat has a button for it already, and when it ends while it isn't in the pane. A run that is over and explained gets none when a proposal takes the place of its cards.
  - **Window width:** a long line or word wraps, or scrolls inside its own card; the page is never wider than the window. In a narrow window the pane goes under the chat.
- **Header:** the title, a badge that names the agent (and marks a scripted one), the Machines button, and any secret that is missing. A secret that is set isn't shown.
- **Status line:** above the chat: the phase, machine, model with the first 8 characters of its hash, and latest run. It shows only what is known, and shows the same after a reload. A stand-in model says "no hash". If only the run finds that the model's hash changed, a ⚠ warning says since which run, or that it changed after the run was approved.
- **New run:** a button at the right end of the status line. It ends the conversation and starts another, for example for another model type or machine.
  - **The question:** it shows the folder of the last report, says that the conversation is cleared and can't be reopened, and names a proposal or command that is still waiting and a Fetch that is still copying. If something else has arrived by the time the user confirms, it asks again. An empty conversation is cleared without asking.
  - **Refused:** while a run is going or being explained, while an approved command runs, and while the agent answers. The button is off for the same time, and after a run until the page shows the explanation, or the run's failure. With two runs it waits for both.
  - **What stays:** the machines, their allowed folders, the model records and the saved reports.
  - **An old page:** a page left open on a conversation that has ended can't act on the new one. Every request from it that acts on a conversation is refused, and it says to reload.
- **Chat:** while it is empty, it says what to type and that nothing runs until the user approves it. The agent is told to keep a reply to three short sentences and not to repeat a card; the page never cuts a reply. The agent's tool calls aren't shown (ticket 53).
- **Command approval card:** small and in the chat, tagged with the machine. It shows the agent's exact command, its reason, any ⚠ line, the time limit, Run once and Reject. The full line that runs on the machine, with its time limit around the command, is behind "Show exactly what runs", before the command runs and after. A Fetch card has the same layout.
- **Run interview form card:** in the chat.
- **Machines panel:** opened from the header.
- **Proposal card:** the model, test level, runtime, scenarios with their reasons, warnings, recipe changes, and Approve and run. The exact request and the "Not run" list, with its count, are folded. For a changed model, the card also shows the run it would be a fix of, with the old and new path and hash, and Approve and run stays off until the user ticks that it is a fix. The terminal chat asks the same as a yes or no question.
- **Progress card:** it gains stages, the Slurm job number and wait, and Cancel run with confirmation. If the testbed doesn't answer for a moment, the page asks again; if the testbed no longer has the run or the conversation has ended, the card says so.
- **Report card:** the resilience index, any planner rates, the outcomes with their problems, warnings, notes, and a warning when the model isn't verified, when its hash isn't the one the user approved, or when it changed since an earlier run and no fix was confirmed. The model hash, the files left on the remote machine and the "Not run" list, with its count, are folded. Each remote file has Copy path and Fetch, and Fetch goes through a command approval.
- **Explanation:** in the chat, once the results are shown. The agent is asked for about five sentences: what failed, why it matters and what is uncertain. Under them, "Also in the report" lists every scenario and skipped vulnerability the agent didn't name, a baseline run that did not pass if the agent didn't name it, and every crash or start-up failure. Passes and skipped vulnerabilities in that list are folded; everything else in it is in sight.
- **Live views:** the existing trace endpoint widens into one live-view endpoint whose shape is chosen by the model-type plugin's declared live view (arm, VLA frame and actions, plan list, or timeline). The page asks it only once the run has ended, once per scenario, for the replay (ticket 55).

## Testing Decisions

A good test drives the system from outside, through one of the two seams below, and checks only what comes out: the report, the step logs, what the HTTP API returns, and what reached the fake remote machine. It never checks internal calls or private state, so the code behind a seam can change freely.

**Seam 1: test request in, report out.** This is `run_request`, the main seam since ticket 17, with prior art in the request-seam and SSH-runtime tests. It covers:
- the model and environment process protocols, the wrapper and the launch recipes;
- all four time limits, start-up failure and mid-run crashes;
- the scheduler (submit, queue, cancel and a lost job);
- the output folder, the copy-back and remote hashing with its fingerprint;
- scenario choice from history;
- the same request giving the same report locally and remotely.

The fake remote machine extends today's fake `ssh` (first on PATH, running the command here with a fake home folder) with fake `sbatch`, `squeue` and `scancel` scripts that keep job state in files. Tiny model and environment programs written in Python stand in for real ones, including ones that hang, crash, print to stderr or never become ready.

**Seam 2: the chat UI's HTTP API with a scripted LLM.** Prior art is the chat UI and chat agent tests, which already test the approval gate this way. It covers:
- read-only tools staying inside the allowed folders, including symlink and `..` escapes;
- the survey and the Machines panel's data;
- command approval: one approval runs one exact command once, while an old, edited or replayed approval runs nothing, and secrets are blanked in output;
- the run interview form, "let the agent decide" and saving to the model record;
- progress stages and Cancel run;
- each live-view shape;
- Fetch requiring a command approval.

**Real cluster:** an optional test runs a small model on a real remote machine. It is skipped unless an environment variable names a registered remote machine, so the suite never needs a cluster or credentials.

**The page's drawing:** the cards, the form and the live views are checked by hand in the browser preview, as in ticket 39. Since tickets 43 and 55, headless Chrome page tests (`tests/test_page_in_chrome.py`) also check what only the page's script decides: that a run in progress shows its progress only, and that its results and replay come once, after it. Since spec 32 they also check the page's layout, what is folded and what is in sight, and that every folded part opens with the keyboard.

**Full development cycle for each ticket:** tests first, then the implementation, the full suite, a code review, fixes, an updated ticket file and a commit.

## Out of Scope

- **Several users:** sharing remote machines between users, or team permissions. This spec is for one user.
- **Installing the testbed on the cluster:** the testbed and chat always run on the user's own computer.
- **Other schedulers:** PBS, LSF and Kubernetes jobs. Only Slurm and "no scheduler" are supported, and the scheduler is designed to be swappable.
- **Installing Python packages remotely:** the remote machine must already have a Python with numpy.
- **Model servers on network ports, and models imported into the testbed's process:** see ADR 0006.
- **The agent running commands without approval:** commands outside the read-only tools always need approval.
- **Fetching large remote files automatically.**
- **Live streaming over a long-held SSH connection:** the testbed polls the output folder, and the live views are drawn once the run has ended.
- **Typing 2FA codes or passwords:** the user logs in once in a terminal.

## Further Notes

- **Vocabulary:** this spec uses terms from `GLOSSARY.md`: remote machine, machine survey, launch recipe, model process, environment process, command approval, scheduler, output folder and run interview. Environment adapter was widened to cover environment processes. "Cluster" is only an example of a remote machine, and "environment" alone still means nothing on its own.
- **Approvals:** ADR 0004 is unchanged: only the approval gate starts a run. ADR 0005 adds command approvals for shell commands. ADR 0006 records why models and simulators run as JSON-lines processes.
- **Secrets:** the rules stay as they are. Values live only in the private secrets file, reach the job through its environment, and are blanked in everything written and everything the agent sees.
- **Remote file contents:** everything read from a remote machine can carry prompt injection. The gates (approval gate, command approval, folder limits) are what keep that safe, not the agent's judgment.
