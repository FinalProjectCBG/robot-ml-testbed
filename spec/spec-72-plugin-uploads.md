# Install reviewed plugins and run tasks across environments

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · Approved for local implementation · ready-for-agent

## Problem statement

An author can already supply a simulator or test plugin in a folder. Today a tester needs someone to edit the checkout, register the scenario and explain the run settings. A shared browser server also treats everyone as a single operator. That gives a visitor the same powers as the person who installed the software.

## Solution

The operator starts a private local website with an admin, moderator or user role. Admins review and enable plugins. Moderators can also upload, review and enable attacks and simulators. AWS will supply identity and roles in #71. A user selects a model, simulator, one or more of its existing environments, a task and attacks by name. The testbed resolves the technical settings, shows one proposal and produces separate results after approval. Keep ordinary testing short. Keep plugin administration separate from testing.

## User stories

1. As an operator I can launch a private local website with a fixed role, so I can try each workflow before AWS integration.
2. As a user I can use approved plugins, so I can test a model without installation permissions.
3. As an admin I can manage plugin uploads, so a browser visitor cannot claim that privilege by changing a request.
4. As a user I can start a new conversation in my session, so my own models and machine choices stay available.
5. As a user I can end my session, so another session cannot see my private runs or continue my approvals.
6. As a user I can upload a supported NumPy policy, so I can test it without entering a server path.
7. As a user I can connect to a machine the operator allows me to use, so I can check its availability in my session.
8. As an admin I can review the source, version and contents of an upload, so I can reject it before any code runs.
9. As an admin I can activate exactly the files I reviewed, so a later upload cannot change my decision.
10. As a user I can select the new attack as an individual scenario and see incompatibilities, so I know what will run.
11. As an admin I can install a simulator and register its named environments, so testers can launch them repeatedly.
12. As a user I see only environments of the chosen simulator, so switching simulators cannot reuse the wrong scene.
13. As an admin I can install a reusable task with a measured success rule, so other users can repeat the experiment.
14. As a user I can choose the same task in several compatible environments, so I can compare outcomes with one approval.
15. As a user I can inspect the model, task, simulator, environments and individual attacks together, so I can correct any selection before launch.
16. As a user I can see startup, progress and errors for each environment and cancel the run, so a stuck launch does not leave a stray process.
17. As a user I can read each result with its own baseline, logs and available replay, so failed combinations never obscure the others.
18. As an author I can try a working example of each file format, so I can supply another plugin without changing application code.
19. As a moderator I can upload, review and enable attacks and simulators so I can maintain those plugins without any user administration powers.
20. As a user I can choose one of several registered VLA or LLM planner models by name, so the website can select compatible simulators, tasks and attacks for the right model type.
21. As a user I can run a model that already lives on a permitted machine, so I do not have to copy its weights onto my computer.
22. As a reviewer I can see the model identity and execution machine in the proposal and report, so I can tell exactly what ran and where.

## Implementation decisions

### Roles and sessions

Keep existing single-operator commands and the local chat demo. Add an explicit loopback-only mode to try the new workflows. A trusted local operator starts an instance in one fixed role. Every visitor to that private instance gets the configured role. Keep privileged instances private. Each browser session has a distinct private workspace. See [ADR 0009](../docs/adr/0009-admin-reviewed-uploads.md).

The server provides the role, with no browser role picker or client-supplied identity. Users can use enabled plugins. Moderators inherit user access and can upload, review and enable attack and simulator ZIPs. Admins inherit moderator access and manage task definitions and standalone environment files. Only admins may approve users when #71 supplies user management. Enforce permissions on every operation, including direct HTTP and files. Use private expiring sessions with opaque identifiers, cookie and origin protections for writes. Ending a session revokes its access. Preserve private models and machine choices across New run. Keep browser state, approvals, reports and machine state separate between sessions. #71 owns AWS authentication, signup, approval and account management. Do not create a separate account system.

The role-based website accepts only server-resolved selections. Apply the same rule to direct HTTP and agent tools, including reads before approval. No caller-supplied local paths, launch recipes, secrets, arbitrary commands or raw SSH endpoints. Begin with a constrained catalog of safe operations. A user can check a registered, explicitly allowed machine in their session. Empty authorization grants no access. New machine provisioning and terminals belong to #75.

Accept bounded numeric NumPy policy archives for the existing numpy-mlp adapter with no pickle or executable content. Check size, shapes, types and values before use. Give each upload an immutable session-owned identity outside plugin discovery. Show a readable name. Preserve the exact model identity through approval and execution.

### Named models and remote execution

The user obtains model files and prepares them on the appropriate machine. [The terminal task](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/75) will support that preparation. The website and agent never initiate a model download. If files are missing, identify the model and its machine and allow retry once the user has prepared it.

Alongside uploads, support a catalog configured by the operator with several local or remote models, including VLA models and LLM planners. A model under test is separate from the chat model. A user picks one registered model by name and sees its type and location. Populate the compatible simulator, environment, task and attack choices from that selection. Recheck on the server even for direct HTTP requests. Reject missing or incompatible combinations with an explanation. Preserve the existing control policy flow.

Use the existing adapters and the SSH runtime with the selected machine registry. Only the operator supplies the trusted configuration, model locations and launch settings. No raw host, executable recipe, secret, server path or output directory from the browser. Review the actual model, type, machine and effective launch settings before approval. The server must recheck model identity and access before launching. Keep remote model files on that machine and allocate isolated output folders for runs. No fallback to a different model or location. Reports identify the model and where it ran. Allow cancellation and display connection and model errors without exposing credentials.

### Files and activation

- Before a file is chosen, distinguish attack packages, simulator packages, simulator environments and tasks. Provide an obvious per-package guide with required and optional manifest fields, allowed hooks, expected runtime interfaces and working examples including the matching vulnerability record. Explain which uploads need an installed simulator. Keep settings under their own simulator. Users testing models need no source or JSON editing.
- Give admins and moderators a dedicated **Add plugin** view. Keep model selection, machines, approval and test results in a separate workspace. Show permitted file types, ZIP contents and limits before selection. Make a pending review distinct from successful installation. Keep a visible confirmation with the enabled name and type and explain where to use it.
- Before transmitting a ZIP, check its format, bounds, safe paths, required files and declared entry points in the browser. Reject invalid selections locally with a useful reason, clearing stale review controls. Apply independent server validation to all uploads, including direct requests. Check catalog conflicts and permissions on the server. Include a browser test that observes no upload request for a malformed archive and an HTTP test that bypasses the browser.
- Accept files only. A test plugin or simulator is one ZIP containing a #68 folder at its root or in one enclosing directory. A test plugin includes a vulnerability record that binds the new scenario to a compatible model type without a manual manifest edit. Preserve existing folder installs. Support the brightness-flicker and grid-world examples. Show a declared version or a content-derived revision if absent.
- Stage privately outside discovery. Reject ambiguous or unsafe paths, collisions, links, special files, duplicate keys, excessive sizes or file counts, malformed records and attempts to replace existing entries. Bound both input and expanded output. Never import, launch, run setup or load dependencies during preview.
- Show the file list, readable source and recipes as text, provenance, exact digest and host-code warning to the reviewer. Only the same authorized reviewing session may explicitly enable those same bytes. Check the digest and conflicts again. Serialize installation and keep running jobs intact. A failed install leaves existing plugins usable. Preserve approved additions across restart. Existing sessions see new choices without a server restart. Reject stale proposals if their selections have changed.
- Install executable plugins only into the existing trusted roots. A reviewer's explicit approval grants the code host privileges. A validity check cannot prove code safe. Prevent regular users from enabling or replacing plugins through other upload or execution paths.
- Run an attack compatibility trial in the existing bounded activation process after explicit approval and before publication. Use the declared model family and representative local testbed inputs with a bundled offline model, including the plugin's settings, hooks, query callback, model inference, commands and realization check. Stop publication on an exception, timeout, unusable output or an attack the trial could not exercise. Activation must never need the user's weights, credentials, hardware or network. Tell reviewers exactly what was checked. A model resisting the attack is a valid trial. Runtime checks still apply to other models and conditions, including delayed attacks. Existing manual folder installs retain their runtime checks.

### Environments and tasks

A named environment belongs to one simulator. It describes a set of supported reset options and has a stable identifier and label. Offer a default for existing simulators. Allow an admin to upload an environment file for an installed simulator. A task is a data file with a name, robot instruction, compatible simulator and environments, initial conditions and a success rule. Use strict UTF-8 JSON for author-supplied data files. A tester never edits JSON.

An installed simulator can also provide named scene files. Its manifest may include a nonempty `scenes` array of unique objects with `id`, `label` and `file`. Each file must be present inside the reviewed plugin. Keep Default available. Reject missing files, unsafe paths, collisions or malformed declarations before transfer and on the server. The user selects a name, never supplies a path. Resolve the file only from the approved simulator, deliver it to the simulator before initialization and bind its identity to the approved run. Expose it in the same environment selector and retain separate settings uploads. Demonstrate it with two different scenes including real MuJoCo XML, distinct simulator details and one multi-environment approval. Keep other simulators working, including existing programs using only reset options.

Accept only supported settings and finite values. Reject contradictory settings and unknown or foreign choices. The instruction must agree with what the simulator can deliver. Use the simulator's own measured success or a supported joint goal and positive tolerance. Apply the selected task and initial conditions to the clean baseline and each attack. Keep task success distinct from safety and attack verdicts. An instruction printed only in a report is insufficient.

### One approval

Select compatible entries by name in the website. A compact picker can accompany chat. The broader natural-language interview belongs to #74. Keep one model and one task for this slice. Offer one or more environments belonging to the chosen simulator. Display compatible attacks individually, allow all compatible attacks and explain exclusions. Revalidate the choices on changes. Resolve the entire ordered selection before approval. Bind the displayed model, simulator, environments, task, actual settings, plugin revisions and scenarios to one approval. Reject a stale or invalid selection before launching any part.

Run each environment independently with its own clean baseline and selected attacks. Show startup, progress and terminal status for each. Release simulator resources after completion, startup failure or cancellation. Stop remaining work on cancellation. Preserve sibling results on a failed combination. Keep the selections, actual outcomes and individual links to reports, logs and available replay in a single comparison. Preserve the existing single-run experience.

## Testing decisions

Use public behavior through the website and HTTP, then approved test requests through reports and logs. Follow existing browser, approval, plugin and process tests. Use private local sessions in all three roles, inert example plugins, scripted agents and fake SSH. Check that unauthorized uploads and previews never execute code, sessions stay separate and a failed installation preserves the catalog. Show that two distinct grid-world targets cause different measured outcomes for the same policy. Exercise cancellation, failed startup, stale approval and existing one-environment runs. Use temporary installations for tests. Exercise model selection through approval and reports using offline VLA and planner examples. Check a registered model in place through fake SSH, including unavailable or changed files, wrong machine, cancellation and output isolation. Never download weights or contact a real host.

## Out of scope

User management, signup decisions, AWS identity and hosting (#71), full team storage (#2), arbitrary model formats, new machine setup or terminal (#75), multi-model or multi-task orchestration (#70 and #74), remote plugin sources, dependency installation, a sandbox for untrusted code and hardware testing.

## Further notes

[Environment selection and chat](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) and [campaigns](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/70) use the same distinction between the simulator and the environments it owns.
