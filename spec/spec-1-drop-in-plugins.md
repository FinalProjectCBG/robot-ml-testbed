# Spec #1: Drop-in Test Plugins, Simulators and LLM Backends, and Choosing the Chat's Model

Status: approved by shshalom on 2026-12-24

Task: [#1](https://github.com/shay7210/robot-ml-testbed/issues/1), local ticket [49](../.scratch/robot-ml-testbed/issues/49-drop-in-test-plugins-and-simulators.md). Source: a grilling session on 2026-12-24 (two rounds, with domain-modeling), plus checks of today's code (see Further Notes). It extends [the testbed spec](spec.md) and [the remote machines spec](spec-remote-machines.md) and uses the words in the [glossary](../GLOSSARY.md).

**Two decisions differ from the issue and the ticket.** Both were confirmed with the approval:

- The page can't edit the LLM's address (base URL), which the issue's comment asks for. See "What the page can change".
- The "Add plugin" page and API from ticket 49 are left out until #2. See "Out of Scope".

**Added with the tickets,** and approved by shshalom on 2026-12-24:

- **A1. A broken or missing test plugin** leaves out only the vulnerabilities that use it. See "One way to load plugins".
- **A2. The run interview** lets the user pick a listed simulator. See "Simulators".
- **A3. Added model types** are hashed and listed in the report like other added plugins. See "Hashes and remote runs".

## Problem Statement

A new model type is drop-in: add a folder and the testbed loads it. A new fault or a new simulator still means editing the testbed's own code, in several fixed lists. A simulator alone appears in four: its code, its options, its capabilities and its Docker settings.

The chat's LLM can be changed only by editing a config file or passing another one, and restarting. The page doesn't show which other models are available.

Making more things drop-in also exposes gaps in what exists:

- **One broken folder stops everything.** A single damaged manifest keeps every model type from loading.
- **The testbed picks the simulator by itself.** It takes the first one that fits, and a request can't name a built-in one. An added simulator could replace the usual one without anyone noticing.
- **Added plugins wouldn't reach a remote machine.** Only the testbed's own code and the request's model type are sent.
- **A scene fault can be picked for a simulator that can't perform it.** `target-shift` moves the simulator's target, but nothing requires the simulator to support that.

## Solution

Three more kinds of plugin work like model types. Each is a folder with a manifest and its code:

| Folder | What it adds |
| --- | --- |
| `test_plugins/` | A **test plugin**: one attack or fault, usable by any model type |
| `simulators/` | A simulator, as an **environment process** or as a Python class |
| `llm_backends/` | A connection to an LLM provider |

The testbed finds them when it starts. The built-in ones register in the same way, and behave as before.

A test request can **name its simulator**. An added simulator is used only when it is named.

In the chat UI, an **Agent model** page shows the LLM in use, lets the user pick another saved configuration, and tests the connection. Keys never pass through it.

## User Stories

### Adding a plugin

1. As a plugin author, I want to add a fault by adding one folder, so that I never edit the testbed's code.
2. As a plugin author, I want any model type to be able to use my fault, so that I write it once.
3. As a plugin author, I want to add a simulator as a separate program with its own packages, so that they never conflict with the testbed's.
4. As a plugin author, I want to add a simulator as a Python class when it needs scene faults, so that the testbed can change its scene.
5. As a plugin author, I want to add an LLM provider by adding one folder, so that a product can bring its own model.
6. As a plugin author, I want a small working example of each kind, so that I can copy it and change it.
7. As a plugin author, I want an error that names the folder, the file and the problem, so that I can fix it quickly.
8. As a maintainer, I want the built-in plugins to use the same path, so that there is one way to register anything.
9. As a maintainer, I want the built-in plugins to behave exactly as before, so that earlier reports stay comparable.

### Trusting plugins

10. As a tester, I want one broken plugin to be skipped and named, so that the others still work.
11. As a security researcher, I want the report to list the added plugins a run used, with their hashes, so that I know which code judged and shaped the result.
12. As a security researcher, I want a run refused if a plugin changed after it was loaded, so that the code that runs is the code I approved.
13. As a security researcher, I want a plugin unable to take a built-in one's name, so that nothing is replaced silently.
14. As a reader of the README, I want to be told plainly that plugin code is trusted and not sandboxed, so that I review it before using it.

### Using simulators

15. As a tester, I want to name the simulator in my request, so that I decide where the test runs.
16. As a tester, I want requests that don't name one to work as before, so that my saved requests keep their meaning.
17. As a tester, I want to see all the repo's simulators in one list, with where each can run, so that I can choose.
18. As a tester, I want to see the exact launch command before I approve, so that a simulator's name never hides what will run.
19. As a tester, I want to replace the default launch recipe, so that I can use a Python environment kept somewhere else.
20. As a tester, I want the plugins my request uses to reach the remote machine by themselves, so that a remote run works like a local one.
21. As a researcher, I want a scene fault skipped, with its reason, on a simulator that can't perform it, so that the run doesn't end in an error.
22. As a researcher, I want a simulator that provides less than its manifest says to stop the run, so that a wrong manifest can't mislead me.

### Choosing the chat's model

23. As a tester, I want to see which backend and model the chat uses, so that I know who is answering.
24. As a tester, I want to pick another configuration on the page, so that I don't edit files or pass start-up options.
25. As a tester, I want to test a connection before switching, so that I find a problem before a conversation depends on it.
26. As a tester, I want to be told which key or package is missing and how to add it, so that I can fix it myself.
27. As a tester, I want a switch to leave my open conversation alone, so that the model never changes halfway.
28. As a tester, I want the app never to switch provider by itself, so that my conversation isn't sent somewhere I didn't choose.
29. As a security-minded user, I want keys never to pass through the page, the API or the agent, so that they can't leak there.
30. As a security-minded user, I want the page unable to change where a key is sent, so that nobody who reaches the page can redirect it.
31. As a researcher, I want the report to record the backend and model behind the proposal, so that I can trace who wrote the request.
32. As a maintainer, I want nobody's personal key to be a default, so that each user brings their own.

## Implementation Decisions

### One way to load plugins

- **Four kinds, one loader:** model types and the three new kinds share the same discovery, checks and errors.
- **Each plugin runs its own files.** A plugin's module can import other files of its folder at load. It gets its own, also when another plugin has a file of the same name, whatever kind either one is. If it would get another plugin's file instead of its own, it is a broken plugin. A file it imports only later, while it runs, isn't covered.
- **Only the repo's own plugin folders are searched.** A plugin's files must stay inside its folder, as for model types today.
- **Loading happens once, when the program starts.** Edits need a restart.
- **A broken plugin is skipped.** Its folder, file and problem are shown at start-up and in the plugin lists. A request that needs it is refused with the same message. This now holds for model types too.
- **A vulnerability whose test plugin is broken or missing is left out,** with the reason. The rest of its model type works. A remote run relies on this, because it sends only the test plugins it uses.
- **Names:** a built-in always wins over an added plugin of the same kind and name, and the added one is refused. If two added plugins share a name, neither loads, and the message names both folders.
- **Built-in plugins keep their code where it is** and register through the same function. The fixed lists go away. A simulator then has one entry that holds its code, options, capabilities, limits and Docker settings.

### What a manifest says

Every manifest gives a name, a description and the file or recipe that provides the plugin. In addition:

| Kind | Also states |
| --- | --- |
| Test plugin | What it acts on (observation, instruction, scene or execution), the input it targets if any, the capabilities it needs, and its source, such as a paper |
| Simulator | Test level, capabilities, kind of action, its robot's own limits, its options, and where it can run. A program also gives its default launch recipe and time limits. A class can give Docker settings |
| LLM backend | The settings it takes, and whether it needs a key |

- **The manifest is checked against the code** when a plugin loads. A difference makes it a broken plugin.
- **A simulator program is checked when it runs,** against the capabilities and kind of action in its first answer. If it provides less than its manifest states, the run stops with an error that names the difference. Listing simulators never starts one.

### Test plugins

- A fault does nothing by itself. A **vulnerability** record in a model type's manifest names it, as today, and any model type can use any test plugin.
- **A fault that fails is not the model's failure.** If one of an added fault's methods crashes, gives something that isn't an observation, or makes a usable command unusable, the scenario is an error that names the fault. A model whose own command is unusable still fails, also when the fault delays that command. What a fault puts into an observation, or leaves out, is the fault's effect, so a model that can't handle it fails.
- Ticket 49 proposed defining faults inside a model type's code. That is dropped, so that there is one place for them.
- **Scene faults need a matching capability.** Moving the target becomes a declared capability: the mock simulator provides it and `target-shift` requires it. On other simulators `target-shift` is skipped with its reason. Its results on the mock don't change.

### Simulators

- **A program is the normal kind.** It runs as an environment process ([ADR 0006](../docs/adr/0006-models-and-simulators-run-as-json-lines-processes.md)), with its own packages.
- **A Python class** is loaded into the testbed, so its packages must be there too. It is needed for scene faults, which can't reach inside a separate program, and for running in Docker.
- **In Docker, a run uses the model type's image,** as today. A simulator class needs its packages in that image. A simulator's own Docker settings serve only its **environment probe**.
- **The request gains an optional field that names its environment adapter,** built in or added.
  - Without it, the first built-in one that fits is used, as today. If none fits but an added one does, the error says which to name.
  - The checks for limits looser than the robot's own use the named simulator's limits.
- **The run interview asks for the simulator:** a listed one, or a launch recipe. Left empty, it means the usual built-in one, as today. A proposal with a different simulator is refused.
- **Where each can run:** a program runs on the local runtime or a registered **remote machine**, and a class where the testbed's code runs. The list states this for each simulator. It doesn't claim that the packages are installed there.
- **A simulator that exists only on a remote machine** isn't in the list. It is used by giving its launch recipe, as today.

### Launch recipes

- **The folder's recipe is the default.** It finds the plugin's own files through one variable that the testbed sets the same way locally and on a remote machine.
- **The proposal shows the full recipe,** not only the simulator's name, so [ADR 0004](../docs/adr/0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md) still holds: the user approves exactly what runs.
- **A request can replace the recipe or the time limits.** The proposal marks a replaced recipe as different from the plugin's own.

### Hashes and remote runs

- **Each added plugin's folder is hashed when it loads,** and again just before a run that uses it. A difference refuses the run and asks for a restart.
- **The testbed doesn't write into plugin folders.** Python's compiled files would change the hash, so they are turned off when loading a plugin and for programs started from its folder. They aren't left out of the hash, because Python would run them if they were there. This is the same rule as in [spec #60](spec-60-yolo-stand-in.md).
- **The report lists each added plugin the run used,** with its kind, name and hash. Built-in ones are part of the testbed.
- **This includes model types.** The ones that ship with the testbed count as built in, and any other counts as added.
- **A remote run sends only the added plugins that its request uses:** the test plugins of the chosen vulnerabilities, the named simulator, and the LLM backend of a planner under test.

### Trust

- **Plugin code is trusted and not sandboxed.** A test plugin or a simulator class runs inside the testbed. It could change how a model is judged, or read secrets that the run was given. An LLM backend receives its API key. The README says so, and says to review a plugin as carefully as any other code.
- The hash shows which code ran. It doesn't show that the code is safe.
- **To be recorded as an ADR:** plugins are trusted code, loaded only from the repo's folders.

### The Agent model page

- **What it lists:** the configurations in the repo, plus the user's own in their private config folder. Scripted demos are labelled as demos.
- **What it shows for each:** the backend, the model, where it sends the conversation, and the name of the key it needs with whether that key is set. For a missing key it gives the command that sets it. Backends that need no key say so.
- **What the page can change:** which configuration is used, and its model name, effort and limits. **The address, the key's name, a program's path and a local model's folder come only from config files.** The page shows them but can't edit them, and the API refuses them. Otherwise anyone who reaches the page could send the user's key to their own server, or make the testbed start another program.
- **Another provider that uses an existing backend** needs one new config file in the user's private folder, copied from an example.
- **Where the choice is saved:** one setting per installation, in the private config folder. The repo's files are never changed. With nothing saved, the default is the same as today.
- **Start-up option:** a config file given at start-up wins for that session. The page says so, and switching is off.
- **When it applies:** from the next conversation, which is the "New run" of [spec #34](spec-34-keep-the-agent-on-task.md). If that isn't built yet, after a restart. The page says which.
- **If the saved configuration is gone or broken,** the program doesn't start. It names the problem and the start-up option that gets around it. It never picks another by itself.
- **The terminal chat** uses the same saved choice. It gets no settings screen.
- **The chat agent can't change its own model.** It has no tool for this.

### Testing a connection

- **Only when the user clicks.** It sends one fixed sentence and nothing from the conversation, with a time limit. The page says beforehand that it may cost money.
- **What blocks a switch:** a missing key or package, or an invalid setting, because that chat could never answer.
- **What only warns:** a failed test, because the provider may be down for a moment.
- **No automatic change of backend,** ever. The Anthropic backend already lets a declined request be retried on another Claude model. That stays, because the provider is the same.

### Local API

It stays on the chat UI's server, behind its existing checks of host, origin and content type, as in [spec #33](spec-33-manage-remote-machines.md).

| Request | Does |
| --- | --- |
| `GET /api/agent-llm` | The configuration in use, and the one chosen for the next conversation |
| `GET /api/agent-llm/backends` | The available configurations and backends, with the names of their settings and keys |
| `PUT /api/agent-llm` | Chooses a configuration, with an optional model name, effort and limits. Any other field is refused |
| `POST /api/agent-llm/test` | Tests one, with the same fields |

Provider errors are shown shortened and with secret values blanked.

### What the report records

- The backend, the configuration's name and the chosen model.
- The models that actually answered up to the approval, when the provider reports them.
- A request run without the chat records none of this.
- The LLM behind the chat stays separate from the **model under test**, including when a planner under test uses the same backend.

### Examples and guides

- **An examples folder,** which isn't loaded by default, holds one of each: a brightness-flicker fault, a grid-world simulator and an LLM backend that gives fixed replies.
- **The grid world** is a separate program with two joints that move in fixed steps. The bundled control policy can run on it.
- **The brightness flicker** changes camera images. It comes with a vulnerability record to copy into a model type that reads them.
- **One short guide for each kind** starts by copying the example into place. The tests use the same files, so the guides can't go out of date unnoticed.

## Testing Decisions

A good test drives the testbed from outside and checks only what comes out. No new seam is added. Every test that adds a plugin uses a temporary folder, never the repo's own.

**Seam 1, test request in, report out.** Prior art: the stand-in plugin, request-seam, environment-process and remote-run tests.

*Loading:*

- each example, copied into place, runs in a request, and the report lists it with its hash;
- a broken manifest, code that fails, a class of the wrong kind, a manifest that doesn't match its code, and a file outside the folder each give an error that names the folder, while the other plugins still work;
- a plugin with a built-in's name is refused, and two added ones with the same name both fail to load;
- a run is refused when a plugin it uses changed after loading, and running a plugin doesn't change its hash.

*Simulators:*

- a request without a simulator name gives the same report as before, even when an added simulator also fits;
- a request that names the grid world runs a baseline and one fault on it;
- a small test-only simulator class runs a baseline and a scene fault;
- `target-shift` runs on the mock and is skipped, with its reason, on a simulator that can't move its target;
- a program that provides less than its manifest says stops the run;
- the same request gives the same report on the fake remote machine, and only the plugins it uses were sent.

**Seam 2, the chat UI's HTTP API,** with scripted LLMs and a stand-in provider on this computer. Prior art: the chat agent, chat UI and OpenAI-compatible backend tests.

- a proposal that names a simulator shows its full recipe, and marks a replaced one;
- a switch is saved outside the repo, leaves the open conversation alone and applies to the next one;
- a request that tries to change the address, key name, program path or model folder is refused, and nothing is sent anywhere;
- a missing key blocks the switch and names the key, and a failed test only warns;
- no response, saved file or report contains a key's value;
- a connection test sends only the fixed sentence;
- when the provider fails, no other backend is called;
- the report names the backend, the chosen model and a different model that answered.

**The terminal chat** gets one test through its existing seam: it uses the saved choice, and the start-up option wins over it.

**The existing suite** passes with no change in the results it expects. Tests that reach into today's fixed lists may switch to the registration function.

**By hand:** the look of the Agent model page.

## Out of Scope

- **The "Add plugin" page and API** from ticket 49, including plugins drafted by the chat agent. [Task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) covers adding plugins through the website. They would let a web page put code into the testbed, so they wait until [#2](https://github.com/shay7210/robot-ml-testbed/issues/2) settles who may do that.
- **Sandboxing** plugin code.
- **Loading plugins from outside the repo,** and installing them as packages.
- **Moving the built-in plugins' files.**
- **Picking up edits without a restart.**
- **A model choice per user or team.** That belongs to #2.
- **Entering a key on the page.**
- **Checking that a simulator is installed** on a machine before a run.
- **Drop-in runtimes and schedulers.**

## Further Notes

### What was checked

On 2026-12-24, against `main`, by running the plugin loader and the scenario picker on copies of the plugin folders:

| Check | Result |
| --- | --- |
| Add a folder with a damaged manifest | No model type loads |
| Edit the VLA plugin's code and load again in the same process | Fails: the adapter "is already registered" |
| Give the picker two simulators that fit | It takes whichever is listed first |

Found by reading the code, not by running it:

- The chat loads model types once at start-up, so edits already need a restart there.
- A remote run sends the testbed's code, its Docker files and the request's own model type.
- A simulator's Docker settings are used only for its probe.
- The OpenAI-compatible backend sends the key to whatever address its settings give, and the Claude CLI backend runs whatever program its settings name.
- `target-shift` changes the simulator's target directly, and its record requires no capability for that.

### Order of work

1. **The shared loader, simulators, and sending added plugins to remote machines,** including the [#62](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/62) MuJoCo arm as the first real simulator folder.
2. **Test plugins.**
3. **LLM backends and the Agent model page.** They share only the loader with the rest and can be built separately. The "next conversation" rule depends on spec #34.

Steps 1 and 2 are local tickets [73](../.scratch/robot-ml-testbed/issues/73-built-ins-register-through-one-function.md) to [81](../.scratch/robot-ml-testbed/issues/81-a-test-plugin-from-a-folder.md). After [ticket 78](../.scratch/robot-ml-testbed/issues/78-a-remote-run-sends-the-named-simulator.md), [ticket 83](../.scratch/robot-ml-testbed/issues/83-mujoco-simulator-folder.md) adds the MuJoCo arm folder. Step 3 is covered by [tickets 84–86](README.md#plugin-work-after-1) under [#68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68).

Ticket 49 lists tickets 40–46 as blocking it. Their GitHub issues (#50–#56) are closed.

The specs for #40 and #60 change the same parts of the testbed. The stop-sign scene of #60 fits a simulator folder too, but doesn't have to wait for this.

### Other notes

- **A known limit of the local API:** it has no login. On a shared computer, other people logged in there could reach it. They could switch the chat to another listed configuration, but not redirect a key. #2 covers sign-in.
- [ADR 0008](../docs/adr/0008-plugins-are-trusted-code-loaded-only-from-the-repos-folders.md) records the trust decision. The [glossary](../GLOSSARY.md) defines the plugin terms.
