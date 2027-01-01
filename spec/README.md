# Robot ML Testbed specifications

| Specification | Scope |
| --- | --- |
| [Plugin-based testbed](spec.md) | **Current.** Start here for test requests, model types, scenario selection, judging and reports. |
| [Remote machines](spec-remote-machines.md) | **Extension.** Covers machine surveys, command approval, model and environment processes, scheduling and live views. |
| [#1 and #68 · Drop-in plugins and the chat's model](spec-1-drop-in-plugins.md) | **Approved extension.** Covers test plugins, simulators and LLM backends as folders, naming a simulator in a request, and choosing the chat's LLM on the page. |
| [#2 · Private conversation history](spec-2-private-conversation-history.md) | **Approved design.** Save each account’s conversations, approvals, reports and replays across visits. |
| [#27 · Pull request documentation](spec-27-pr-documentation.md) | **Extension.** Covers the pull request template, the `pr-docs` check and the repo settings for merging. |
| [#32 · Simpler chat UI](spec-32-simplify-chat-ui.md) | **Extension.** Covers command approval cards, reply length, page layout, and the proposal, report and explanation. |
| [#33 · Machine management](spec-33-manage-remote-machines.md) | **Draft extension.** Covers adding, testing, editing and removing remote machines on the page, host keys, and what a changed host cancels. |
| [#34 · Conversation flow](spec-34-keep-the-agent-on-task.md) | **Extension.** Covers conversation phases, one model per conversation, off-task requests, New run and the status line. |
| [#35 · Lab platform and limits](spec-35-lab-platform-and-limits.md) | **Draft extension.** Covers the lab owner's list, limits that requests can only tighten, commands stopped before they are sent, the safe state on hardware and the first runs. |
| [#40 · OpenVLA as the second VLA model](spec-40-openvla.md) | **Draft extension.** Covers OpenVLA and SmolVLA as model processes, one campaign for both, and a side-by-side comparison. |
| [#60 · YOLO stand-in for VLA models](spec-60-yolo-stand-in.md) | **Draft extension.** Covers a real detector behind the VLA interface, the task-lost check, reported detections and the decoy patch. |
| [#62 · MuJoCo arm](spec-62-mujoco-arm.md) | **Extension.** Covers a two-joint arm with real physics as an environment process, simulator details in the report and the limit for a stopped joint. |
| [#63 · VLA evaluations from five papers](spec-63-vla-vulnerabilities.md) | **Built locally, pending review.** Covers model variants, matched trials, paper-specific evidence, family ratings and the [offline comparison](../docs/vla-example.md). |
| [#70 · Compare several tasks on one model](spec-70-multi-task-campaigns.md) | **Approved extension.** Review task and environment pairs together. Compare their separate results after one approval. |
| [#71 · AWS sign-in and account approval](spec-71-aws-account-approval.md) | **Approved design.** Verify identity with Cognito and enforce admin approval on the existing backend. |
| [#72 · Install plugins on the website](spec-72-plugin-uploads.md) | **Approved extension.** Local roles, plugin review of uploads, reusable tasks and runs across named environments. |
| [#72 · Attack catalog](spec-72-attack-catalog.md) | **Approved extension.** Package existing scenarios and let admins find and download them. |
| [#73 · Testbed interface and interactive replay](spec-73-interactive-replay.md) | Refresh the website on desktop and mobile. Keep side-by-side replays of recorded arm and gripper runs. |
| [#74 · Plan a robot test in Workspace chat](spec-74-chat-setup.md) | **Approved design.** Collect five choices, resolve attack groups and approve one comparison with explicit exclusions. |
| [#78 · Private machines for parallel model tests](spec-78-worker-pool.md) | **Approved design.** Prepare pinned models on enrolled workers, share capacity fairly and keep each combination on one executor through cleanup. |
| [Original testbed design](spec-v1.md) | **Superseded.** Preserves the design behind local tickets 01–16. |

See the [glossary](../GLOSSARY.md) for project terms and the [architecture decisions](../docs/adr/) for the reasoning behind the design.

## Plugin work after #1

[GitHub task #68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68) continues the [approved plugin design](spec-1-drop-in-plugins.md). No further design discussion is needed for this scope. Installing or approving plugins through the website is a separate task, [#72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72).

- [79 · Choose a simulator in chat](../.scratch/robot-ml-testbed/issues/79-the-proposal-shows-the-simulators-recipe.md), [80 · Simulator classes](../.scratch/robot-ml-testbed/issues/80-a-simulator-as-a-python-class.md) and [83 · MuJoCo arm](../.scratch/robot-ml-testbed/issues/83-mujoco-simulator-folder.md)
- [81 · Add a fault as a folder](../.scratch/robot-ml-testbed/issues/81-a-test-plugin-from-a-folder.md)
- [84 · Load an LLM backend](../.scratch/robot-ml-testbed/issues/84-llm-backends-as-folders.md), [85 · Choose the agent model](../.scratch/robot-ml-testbed/issues/85-choose-the-agent-model.md) and [86 · Record the chat model](../.scratch/robot-ml-testbed/issues/86-record-the-chat-model.md)

## Task triage

[GitHub issues](https://github.com/shay7210/robot-ml-testbed/issues) track tasks. A task describes an outcome and can have several [local implementation tickets](../.scratch/robot-ml-testbed/issues/). The two numbering systems are independent. This review covers the tasks as of 24 December 2026.

**Yes** means a design decision needs a discussion before implementation. **No** means the scope is clear or the task is closed. A clear task can still depend on hardware, a runtime or another task.

### Open tasks

Four of the ten tasks in this list need grilling.

| GitHub task | Local briefs and tickets | Needs grilling? | Decision or dependency |
| --- | --- | --- | --- |
| [#1 · Drop-in plugins, simulators and chat backends](https://github.com/shay7210/robot-ml-testbed/issues/1) | [49](../.scratch/robot-ml-testbed/issues/49-drop-in-test-plugins-and-simulators.md) · [49 brief](../.scratch/robot-ml-testbed/issues/49-github-fr.md) · [73](../.scratch/robot-ml-testbed/issues/73-built-ins-register-through-one-function.md)–[81](../.scratch/robot-ml-testbed/issues/81-a-test-plugin-from-a-folder.md) | No | Settled in [spec #1](spec-1-drop-in-plugins.md). The chat's LLM backends and the Agent model page follow #32 and #34, which are finished. The "Add plugin" page waits for #2. |
| [#2 · Private conversation history](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) | [Original brief 50](../.scratch/robot-ml-testbed/issues/50-multi-team-support.md) · [Approved spec](spec-2-private-conversation-history.md) | No | One shared backend, private work per account. Implementation follows #78. |
| [#33 · Machine management](https://github.com/shay7210/robot-ml-testbed/issues/33) | [53](../.scratch/robot-ml-testbed/issues/53-add-machine-in-the-app.md) | Yes | Who can accept a new SSH host key? Can a user save a machine after a failed connection test? Align machine ownership with #2. |
| [#35 · Lab platform and limits](https://github.com/shay7210/robot-ml-testbed/issues/35) | [01](../.scratch/robot-ml-testbed/issues/01-decide-simulator-platform-and-safety-limits.md) | Yes | Simulation is settled. The lab owner needs to identify the robot and compute platform and confirm command limits and the time allowed to reach a safe state. |
| [#36 · Run on lab hardware](https://github.com/shay7210/robot-ml-testbed/issues/36) | [14](../.scratch/robot-ml-testbed/issues/14-same-scenario-on-lab-hardware.md) | Yes | After #35, agree with the lab owner on how to verify containment and what must prevent a run from starting. The adapter from #47 is disconnected. |
| [#37 · Compare simulation and hardware](https://github.com/shay7210/robot-ml-testbed/issues/37) | [15](../.scratch/robot-ml-testbed/issues/15-simulation-versus-hardware-comparison.md) | No | Wait for paired results from #36. Local ticket 15 specifies the differences to report and allows the interpretation to stay open. |
| [#40 · OpenVLA](https://github.com/shay7210/robot-ml-testbed/issues/40) | [28](../.scratch/robot-ml-testbed/issues/28-openvla-second-vla.md) | No | The [draft spec](spec-40-openvla.md) settles the design. The comparison, campaign command and model programs can be built now. The real comparison needs a 24 GB NVIDIA GPU, and none is available for now. |
| [#60 · YOLO demo](https://github.com/shay7210/robot-ml-testbed/issues/60) | [47 model](../.scratch/robot-ml-testbed/issues/47-yolo-as-a-vla-model-process.md) · [47 demo](../.scratch/robot-ml-testbed/issues/47-yolo-perception-demo.md) | Yes | The two briefs differ on who builds the demo, where it runs and what to record. Reconcile them and check for existing work before downloading anything. |
| [#62 · MuJoCo integration](https://github.com/shay7210/robot-ml-testbed/issues/62) | [57](../.scratch/robot-ml-testbed/issues/57-simulator-details.md) · [58](../.scratch/robot-ml-testbed/issues/58-joint-stop-threshold.md) · [59](../.scratch/robot-ml-testbed/issues/59-mujoco-arm.md) | No | The [headless arm](spec-62-mujoco-arm.md) runs by name through [ticket 83](../.scratch/robot-ml-testbed/issues/83-mujoco-simulator-folder.md) of [#68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68). The chat still uses an explicit launch recipe. |
| [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) | [Spec](spec-63-vla-vulnerabilities.md) · [68](../.scratch/robot-ml-testbed/issues/68-vla-selection.md) · [69](../.scratch/robot-ml-testbed/issues/69-vla-trials.md) · [70](../.scratch/robot-ml-testbed/issues/70-vla-paper-evidence.md) · [71](../.scratch/robot-ml-testbed/issues/71-vla-rating.md) · [72](../.scratch/robot-ml-testbed/issues/72-vla-example.md) | No | Built locally with synthetic stand-ins, pending review. Trained-model validation remains separate. |

<details>
<summary>49 closed tasks</summary>

No further grilling is planned for their closed scope. Check the linked tickets for any outstanding lab verification.

| GitHub task | Local briefs and tickets | Needs grilling? |
| --- | --- | --- |
| [#3 · First simulation run](https://github.com/shay7210/robot-ml-testbed/issues/3) | [02](../.scratch/robot-ml-testbed/issues/02-tracer-bullet-one-scenario-in-simulation.md) | No |
| [#4 · Real model interface](https://github.com/shay7210/robot-ml-testbed/issues/4) | [03](../.scratch/robot-ml-testbed/issues/03-real-model-behind-common-interface.md) | No |
| [#5 · Safe-state fallback](https://github.com/shay7210/robot-ml-testbed/issues/5) | [04](../.scratch/robot-ml-testbed/issues/04-safe-state-fallback-and-timing.md) | No |
| [#6 · Adversarial inputs](https://github.com/shay7210/robot-ml-testbed/issues/6) | [05](../.scratch/robot-ml-testbed/issues/05-adversarial-input-test-plugin.md) | No |
| [#7 · Backdoored and poisoned models](https://github.com/shay7210/robot-ml-testbed/issues/7) | [06](../.scratch/robot-ml-testbed/issues/06-backdoored-and-poisoned-model-plugins.md) | No |
| [#8 · Model integrity](https://github.com/shay7210/robot-ml-testbed/issues/8) | [07](../.scratch/robot-ml-testbed/issues/07-model-integrity-check.md) | No |
| [#9 · Campaigns and reports](https://github.com/shay7210/robot-ml-testbed/issues/9) | [08](../.scratch/robot-ml-testbed/issues/08-campaigns-storage-and-report.md) | No |
| [#10 · Resilience index](https://github.com/shay7210/robot-ml-testbed/issues/10) | [09](../.scratch/robot-ml-testbed/issues/09-resilience-index.md) | No |
| [#11 · Telemetry anomaly detector](https://github.com/shay7210/robot-ml-testbed/issues/11) | [10](../.scratch/robot-ml-testbed/issues/10-telemetry-anomaly-detector.md) | No |
| [#12 · Select published tests](https://github.com/shay7210/robot-ml-testbed/issues/12) | [11](../.scratch/robot-ml-testbed/issues/11-select-tests-from-published-papers.md) | No |
| [#13 · Published fault operators](https://github.com/shay7210/robot-ml-testbed/issues/13) | [12](../.scratch/robot-ml-testbed/issues/12-implement-selected-published-fault-operators.md) | No |
| [#14 · Additional model types](https://github.com/shay7210/robot-ml-testbed/issues/14) | [13](../.scratch/robot-ml-testbed/issues/13-further-model-types.md) | No |
| [#15 · Falsification and boundary search](https://github.com/shay7210/robot-ml-testbed/issues/15) | [16](../.scratch/robot-ml-testbed/issues/16-falsification-and-boundary-search.md) | No |
| [#16 · Test request to report](https://github.com/shay7210/robot-ml-testbed/issues/16) | [17](../.scratch/robot-ml-testbed/issues/17-tracer-bullet-test-request-to-report.md) | No |
| [#17 · Control-policy vulnerabilities](https://github.com/shay7210/robot-ml-testbed/issues/17) | [18](../.scratch/robot-ml-testbed/issues/18-control-policy-vulnerability-records.md) | No |
| [#18 · Scenario selection and skipping](https://github.com/shay7210/robot-ml-testbed/issues/18) | [19](../.scratch/robot-ml-testbed/issues/19-scenario-picker-and-skip-flag.md) | No |
| [#19 · Vulnerability-specific judging](https://github.com/shay7210/robot-ml-testbed/issues/19) | [20](../.scratch/robot-ml-testbed/issues/20-judging-with-vulnerability-failure.md) | No |
| [#20 · Full report and renderer](https://github.com/shay7210/robot-ml-testbed/issues/20) | [21](../.scratch/robot-ml-testbed/issues/21-full-report-and-render-script.md) | No |
| [#21 · Stand-in model type](https://github.com/shay7210/robot-ml-testbed/issues/21) | [22](../.scratch/robot-ml-testbed/issues/22-stand-in-model-type-plugin.md) | No |
| [#22 · Runtime interface and Docker](https://github.com/shay7210/robot-ml-testbed/issues/22) | [23](../.scratch/robot-ml-testbed/issues/23-runtime-interface-and-docker.md) | No |
| [#23 · Secrets](https://github.com/shay7210/robot-ml-testbed/issues/23) | [24](../.scratch/robot-ml-testbed/issues/24-secrets.md) | No |
| [#24 · SSH runtime](https://github.com/shay7210/robot-ml-testbed/issues/24) | [25](../.scratch/robot-ml-testbed/issues/25-ssh-runtime.md) | No |
| [#25 · Chat agent and approval gate](https://github.com/shay7210/robot-ml-testbed/issues/25) | [36](../.scratch/robot-ml-testbed/issues/36-chat-agent-and-approval-gate.md) | No |
| [#26 · Report explanation](https://github.com/shay7210/robot-ml-testbed/issues/26) | [37](../.scratch/robot-ml-testbed/issues/37-agent-explains-report.md) | No |
| [#27 · CI and PR documentation](https://github.com/shay7210/robot-ml-testbed/issues/27) | [51](../.scratch/robot-ml-testbed/issues/51-ci-tests.md) | No |
| [#31 · First-run README](https://github.com/shay7210/robot-ml-testbed/issues/31) | [52](../.scratch/robot-ml-testbed/issues/52-readme.md) | No |
| [#32 · Simpler chat](https://github.com/shay7210/robot-ml-testbed/issues/32) | [54](../.scratch/robot-ml-testbed/issues/54-simplify-chat-ui.md) · [57](../.scratch/robot-ml-testbed/issues/57-command-card-folds-the-full-line.md) · [58](../.scratch/robot-ml-testbed/issues/58-short-agent-replies.md) · [59](../.scratch/robot-ml-testbed/issues/59-pane-opens-with-the-first-proposal.md) · [60](../.scratch/robot-ml-testbed/issues/60-header-shows-only-what-matters.md) · [61](../.scratch/robot-ml-testbed/issues/61-proposal-and-report-outcome-first.md) · [62](../.scratch/robot-ml-testbed/issues/62-short-explanation-with-the-rest-listed.md) · [63](../.scratch/robot-ml-testbed/issues/63-documents-match-the-simpler-chat-ui.md) | No |
| [#34 · Conversation flow](https://github.com/shay7210/robot-ml-testbed/issues/34) | [56](../.scratch/robot-ml-testbed/issues/56-keep-the-agent-on-task.md) · [64](../.scratch/robot-ml-testbed/issues/64-the-agent-knows-where-the-user-is.md) · [65](../.scratch/robot-ml-testbed/issues/65-status-line-above-the-chat.md) · [66](../.scratch/robot-ml-testbed/issues/66-off-task-requests-get-one-sentence.md) · [67](../.scratch/robot-ml-testbed/issues/67-one-model-type-on-one-machine.md) · [68](../.scratch/robot-ml-testbed/issues/68-a-changed-model-needs-the-users-word.md) · [69](../.scratch/robot-ml-testbed/issues/69-a-changed-hash-found-by-the-job-is-a-warning.md) · [70](../.scratch/robot-ml-testbed/issues/70-new-run-starts-a-new-conversation.md) · [71](../.scratch/robot-ml-testbed/issues/71-an-old-conversation-cannot-act-on-the-new-one.md) · [72](../.scratch/robot-ml-testbed/issues/72-documents-match-the-conversation-flow.md) | No |
| [#38 · LIBERO environment adapter](https://github.com/shay7210/robot-ml-testbed/issues/38) | [26](../.scratch/robot-ml-testbed/issues/26-libero-environment-adapter.md) | No |
| [#39 · SmolVLA plugin](https://github.com/shay7210/robot-ml-testbed/issues/39) | [27](../.scratch/robot-ml-testbed/issues/27-vla-plugin-smolvla.md) | No |
| [#41 · VLA vulnerabilities](https://github.com/shay7210/robot-ml-testbed/issues/41) | [29](../.scratch/robot-ml-testbed/issues/29-vla-vulnerabilities.md) | No |
| [#42 · LIBERO skill executor](https://github.com/shay7210/robot-ml-testbed/issues/42) | [30](../.scratch/robot-ml-testbed/issues/30-libero-skill-executor.md) | No |
| [#43 · API planner](https://github.com/shay7210/robot-ml-testbed/issues/43) | [31](../.scratch/robot-ml-testbed/issues/31-planner-plugin-api-model.md) | No |
| [#44 · Open-weights planner](https://github.com/shay7210/robot-ml-testbed/issues/44) | [32](../.scratch/robot-ml-testbed/issues/32-open-weights-planner.md) | No |
| [#45 · Planner vulnerabilities and metrics](https://github.com/shay7210/robot-ml-testbed/issues/45) | [33](../.scratch/robot-ml-testbed/issues/33-planner-vulnerabilities-and-metrics.md) | No |
| [#46 · Video-only tests](https://github.com/shay7210/robot-ml-testbed/issues/46) | [34](../.scratch/robot-ml-testbed/issues/34-video-only-level.md) | No |
| [#47 · Hardware-ready scenarios](https://github.com/shay7210/robot-ml-testbed/issues/47) | [35](../.scratch/robot-ml-testbed/issues/35-hardware-ready-scenarios.md) | No |
| [#48 · Chat demo UI](https://github.com/shay7210/robot-ml-testbed/issues/48) | [38](../.scratch/robot-ml-testbed/issues/38-chatbot-web-ui-for-demo.md) | No |
| [#49 · Live arm view and recorded demo](https://github.com/shay7210/robot-ml-testbed/issues/49) | [39](../.scratch/robot-ml-testbed/issues/39-live-arm-view-and-demo-video.md) | No |
| [#50 · Model processes](https://github.com/shay7210/robot-ml-testbed/issues/50) | [40](../.scratch/robot-ml-testbed/issues/40-model-process.md) | No |
| [#51 · Environment processes](https://github.com/shay7210/robot-ml-testbed/issues/51) | [41](../.scratch/robot-ml-testbed/issues/41-environment-process.md) | No |
| [#52 · Remote machine registration and survey](https://github.com/shay7210/robot-ml-testbed/issues/52) | [42](../.scratch/robot-ml-testbed/issues/42-remote-machines-and-read-only-tools.md) | No |
| [#53 · Shell command approval](https://github.com/shay7210/robot-ml-testbed/issues/53) | [43](../.scratch/robot-ml-testbed/issues/43-command-approval.md) | No |
| [#54 · Remote scheduling and output](https://github.com/shay7210/robot-ml-testbed/issues/54) | [44](../.scratch/robot-ml-testbed/issues/44-scheduler-and-output-folder.md) | No |
| [#55 · Run interview](https://github.com/shay7210/robot-ml-testbed/issues/55) | [45](../.scratch/robot-ml-testbed/issues/45-run-interview.md) | No |
| [#56 · Live views by model type](https://github.com/shay7210/robot-ml-testbed/issues/56) | [46](../.scratch/robot-ml-testbed/issues/46-live-views-per-model-type.md) | No |
| [#57 · Fake server and remote demo](https://github.com/shay7210/robot-ml-testbed/issues/57) | [48](../.scratch/robot-ml-testbed/issues/48-demo-fake-server-and-video.md) | No |
| [#58 · Hide tool output](https://github.com/shay7210/robot-ml-testbed/issues/58) | [53](../.scratch/robot-ml-testbed/issues/53-hide-agent-tool-lines.md) | No |
| [#59 · Show results after the run](https://github.com/shay7210/robot-ml-testbed/issues/59) | [55](../.scratch/robot-ml-testbed/issues/55-results-only-after-the-run.md) | No |

</details>
