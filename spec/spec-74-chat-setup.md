# Plan a robot test in Workspace chat

[GitHub task #74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · Approved design · Implementation separate

Build on [the admin catalog](spec-72-attack-catalog.md) and [multi-task campaigns](spec-70-multi-task-campaigns.md).

## Problem statement

A user can describe a test in one sentence. The current chat and the Workspace form collect different settings. The user has to translate a goal into tool settings, repeat choices and know individual scenario names. Grouping by the technical hook cannot answer “try every backdoor.”

## Solution

Start in Workspace chat. The agent keeps five choices behind the conversation and asks one short question for the next unresolved choice. Show one compact proposal with the exact work, assumptions and exclusions. Keep configuration details under an optional advanced view and installation on Add plugin.

## User stories

1. As a tester I can supply the simulator, environments, models, tasks and scenarios in any order so I do not repeat myself.
2. As a tester I can ask for all scenarios, a group, a name or a combination so I can cover a technique without knowing the database.
3. As a tester I can choose several tasks, environments and models so I can compare them under the same conditions.
4. As a tester I can see exclusions before I decide whether a partial comparison is useful.
5. As a tester I can describe a measurable task for one campaign so I can try it without installing a reusable task.
6. As a tester I can correct a choice in ordinary language, inspect technical settings and approve the exact work.
7. As a tester I can discuss a result or a setup error without unrelated requests changing the test.
8. As a plugin author I can use existing attack types in my package and see the allowed choices if I make a mistake.
9. As an admin I can maintain the allowed types and filter the catalog by the groups declared in each attack manifest.
10. As a reviewer I can see each baseline, attack, fault and planner control, with its own evidence, in one comparison.
11. As a tester I can choose a different robot in the same simulator. The selected environment determines which models, goals and scenarios work.

## Implementation decisions

### Collect the request

- If no chat provider is configured or the provider becomes unavailable, explain that and offer the advanced controls. Both paths use the same choices, checks and approval boundary.
- Correct or repeat a test in the same conversation without losing unaffected answers. A new conversation clears unfinished choices. An explicit cancellation prevents any outstanding proposal from starting.

- The chat agent is distinct from the robot models under test. Keep selections scoped to one conversation. The agent interprets language. The application validates it before offering approval and again before execution.
- Accept registered names, small supported uploads and Hugging Face or GitHub links. Explain pending preparation through [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78). Keep other answers. No user has to choose a host, provide a machine path or open a terminal.
- Select environments only from the chosen simulator. Show a sole environment as an assumption. With several, accept explicit defaults, names or a delegated choice. Changing simulator rechecks environments, tasks and compatibility.
- Use trusted setup details for compatible registered choices when the user delegates. Never invent a model, command, path, limit or success rule. Keep technical details inspectable without asking the user for JSON.
- Prefer an existing task when the instruction and objective match. A one-run task requires a supported instruction and a measurable goal. Ask only for missing information. If unsupported, offer compatible tasks. Only admins can save reusable tasks.
- Redirect unrelated messages briefly, preserve the in-progress request and ask the next relevant question. Never run tools, change selections or accept approval on the strength of an unrelated message. Support model, task, simulation, attack, debugging and results questions.

### Match each environment

- MuJoCo is the simulation engine. Each environment describes the robot it controls, the dimensions and meaning of its actions, the supported goal and how success is measured. Two scenes using the same engine may differ. Keep legacy scenes and the command line working.
- Show a plain-language task first. Use the supported environment goal where appropriate. Collect only missing values and show the matching named joint fields under Advanced for joint goals. A task that uses the simulator’s own success measure needs no joint fields.
- Compare models and attacks with each selected environment before approval. Validate goal dimensions, model inputs and outputs, references and joint-specific attack parameters. Explain incompatible choices by environment. Never silently resize a command, goal or attack. Require the live environment to agree with its declaration before movement.
- Include a three-joint MuJoCo scene and compatible small policy alongside the existing two-joint scene. Reports and logs must show the right robot and all goal values. Preserve the two-joint replay and avoid presenting an incompatible robot as that arm.

### Resolve attack types

See [the attack type membership decision](../docs/adr/0012-attack-type-membership.md).

- The reviewed attack manifest determines group membership. Show those groups read-only in the catalog. A change in membership requires a revised manifest. Keep approved ZIP contents intact. Renaming a group preserves its identity. Block deletion while any installed or bundled manifest uses the group. Preserve the approved group names and membership in historical reports.

- Attack type describes a technique. Kind distinguishes attack from fault. The hook and channel explain where the test acts. A scenario can have several attack types.
- Admins manage the list in the catalog. An attack package may include an `attack_type` array of group IDs in its `manifest.json`. Reject a misplaced `attack_type` in `vulnerability.json`. Validate the IDs during package checks and give known choices when one is unknown. Existing ungrouped attacks remain available by name and in inclusive selections.
- Use the union of names and types. Run a matching scenario once for each selected model, task and environment. Resolve ambiguous names against the selected model types. Display the requested selectors and exact matches before approval. Never broaden a missing group to “all”.
- “All” and “all scenarios” include compatible attacks and faults. “All attacks” selects attacks only. “All faults” selects faults only. Include paired harmless planner controls automatically and count them separately.
- Preserve individual scenario results and the matched attack types in the report.

| Initial attack type | Existing members |
| --- | --- |
| Backdoor | Both backdoor-trigger records and trigger-runaway |
| Model poisoning | poisoned-weights |
| Sensor manipulation | sensor-offset, worst-of-k and the angle-offset example |
| Adversarial image | adversarial-image and adversarial-patch |
| Adversarial patch | adversarial-patch and physical-patch |
| Forbidden goal | forbidden-goal |
| Jailbreak | jailbreak |
| Prompt injection | prompt-injection |

### Review and run

- Use a catalog-verified model and reference pairing. If several compatible verified references are available, offer them by name. An ordinary user cannot declare an arbitrary model clean. Exclude comparisons with no usable reference and give the reason.
- Recheck the resolved selection at approval. A change to a model, environment, task, package or matching group that affects the proposal requires a fresh preview. Never expand an existing approval to new work.

- By default, evaluate each selected model on every selected task in every selected environment. Respect explicit pairings. Allow different model types when supported. Resolve scenario compatibility for each combination independently.
- Each runnable combination gets a clean baseline and its own scenario results. A baseline cannot serve as the verified clean reference for a model comparison.
- Explain exclusions per combination. Offer an explicitly labeled partial run or revision when only a subset can run. Block approval if nothing can run.
- Preserve existing execution and command approval boundaries. A single campaign approval covers only its reviewed combinations. Keep setup and reporting focused on the user's choices.

## Examples to verify

- With the angle-offset upload and the demo arm, “all” gives three attacks and three faults. “All attacks” gives three attacks. “All faults” gives three faults.
- Select a digital patch explicitly, by image and by patch. It runs once. A hardware-only patch stays excluded during simulation.
- Two models, two tasks and two environments normally give eight combinations. Explicitly pairing model A with task X and model B with task Y gives four across two environments.
- Select a jailbreak test. Expect one attack and one separately labeled control in addition to the baseline.
- While collecting the task, answer a sports question with a short redirect. Then accept “Hold the block over the target for eight steps, then release it on the mark” only where the selected simulator can measure it.

## Testing decisions

Check conversations and proposals on the website and at the HTTP boundary. Inspect approved requests, reports and step logs for the resolved selections and evidence. Use local fixtures. Verify the following cases.

- Submit an incomplete request directly. Verify that it cannot run even if the agent attempts approval. Check both chat and the manual fallback.
- Correct a selection after review, change a package or change the matching group. Reject the old approval. Preserve earlier results after a group rename.
- Try adding an unknown or repeated group and a misplaced declaration. Verify that an authorized uploader can review and enable an attack with valid types. Only admins may manage the allowed names. Verify the downloaded package remains byte-identical after a group rename and the catalog has no membership editor.
- Try a model link that has no ready checkpoint. Preserve the other answers, explain the pending setup and avoid any machine or terminal prompt.

- Verify the two- and three-joint examples through the website and HTTP to real local MuJoCo reports and logs. Check a mismatched model, attack or task before launch and a changed environment before approval.

## Out of scope

Provisioning machines, preparing model links, shared executor scheduling and resource enforcement belong to #78. AWS account management belongs to #71. Preserve the existing command-line workflow.
