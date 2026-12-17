# 49: Drop-in test plugins and simulators

**What to build:** (Also covers connecting the app's chat agent to an LLM; see "Connecting the app's chat agent" below.) Make new test plugins (fault kinds) and new simulators (environments) as easy to add as a model type already is: put them in a folder, with no edits to core code. Today both are fixed lists in the code:
- `TEST_PLUGINS` in `testbed/plugins.py` names the 11 built-in faults;
- `ENVIRONMENTS` in `testbed/runner.py` names `mock-sim`, `libero` and `recording`;
- `ENVIRONMENT_RUNTIMES` in `testbed/runtimes.py` holds the Docker settings for `libero`.

Model types, runtimes and adapters already work this way: `request.py` loads a model type's own code and registers its `MODELS` and `ADAPTERS`, and `register_runtime` and `register_adapter` already exist.

**GitHub:** https://github.com/shay7210/robot-ml-testbed/issues/1

**Blocked by:** the current review and fix rounds of tickets 40–46. They are still changing `plugins.py`, `runner.py` and `runtimes.py`.

**Status:** open — **needs grilling first.** This is a draft. Run the grilling and domain-modeling skills on it before it gets built, because the design isn't settled. The open questions include:
- the plugin folder layout and manifest fields;
- whether simulators live in their own folders or inside model types;
- how much to trust plugin code, and whether to sandbox it;
- naming in the glossary ("test plugin" or "fault"; "environment" or "simulator");
- whether remote simulators are listed together with local ones;
- an ADR for the registry design.

Then turn the result into a spec and final tickets.

## Adding through the UI or an API (all three kinds)
The user wants adding a **model type, a test plugin or a simulator** to be easy without hand-editing files. That means two ways in, both resting on the same registry and the same checks:
- [ ] **API:** a local HTTP API on the chat UI's server (127.0.0.1), with endpoints such as:
  - `GET /api/plugins`: list every plugin, by kind;
  - `GET /api/plugin-kinds/<kind>`: a kind's fields, with an example;
  - `POST /api/plugins/validate`: check a manifest and its code without installing it;
  - `POST /api/plugins`: add a plugin;
  - `POST /api/plugins/<name>/smoke-test`: run a quick test;
  - `DELETE /api/plugins/<name>`: remove a plugin.

  Scripts, CI or other tools can use it. Anything that writes files still needs the user's approval.
- [ ] **UI:** an "Add plugin" page that is a front end over the same API. You choose the kind, fill in a form built from that kind's manifest fields, and attach the code and any Dockerfile. Then you see whether the plugin checks out, whether it loads, and whether a smoke run passes. The chat agent can also draft a plugin from a description, and the user approves it through the existing gate (ADR 0004).
- [ ] Both write the same folder layout as a plugin made by hand, so all three ways give the same result.
- [ ] Questions for the grilling:
  - whether the API runs code before approval (no, by default);
  - how the API is authenticated (a local token? only 127.0.0.1?) and how it is protected from cross-site requests by a browser;
  - whether uploaded code goes in the repo or in a separate plugins folder;
  - how plugins are versioned, replaced and removed;
  - whether drafted code is shown in full before approval;
  - whether an MCP server should be added later as a thin wrapper over the API.

## Test plugins
- [ ] Add `register_test_plugin(name, plugin_class)`. It refuses a name that is already taken by a different class, the same way `register_adapter` does, and a class that isn't a `TestPlugin` subclass or has no `name` or `hook`.
- [ ] A model type's code may define `TEST_PLUGINS = {name: class}`. The loader in `request.py` registers them next to `MODELS` and `ADAPTERS`, and handles editing and reloading the same way.
- [ ] A vulnerability record in a manifest can use a fault from its own type. `validate_tests` and the agent's `list_vulnerabilities` see it.
- [ ] The built-in faults register through the same function, so there's one path for all of them.

## Simulators
- [ ] Add an `environments/<name>/` folder: a `manifest.json` (name, description, options, supported model types, and Docker settings that replace the `ENVIRONMENT_RUNTIMES` entry), the adapter code (a class with the environment interface and `check_options`), and an optional Dockerfile.
- [ ] Add `register_environment(name, environment_class, runtime_settings=None)`. `runner.py`, `request.py`, `end_effector.py` and `runtimes.py` all look environments up through it, not through module dictionaries.
- [ ] Move `mock-sim`, `libero` and `recording` onto the same path. Their behaviour must not change.
- [ ] A remote simulator run as an environment process (ADR 0006) is listed the same way, so the agent can't tell where an environment lives.
- [ ] The agent's tools list the environments that are found, with their options.

## Connecting the app's chat agent (its LLM)
The chat agent inside the app should be just as easy to connect to a model: pick or swap the LLM behind it without editing code. Today the backends are code entries in `LLM_BACKENDS` (`testbed/agent.py`: anthropic, transformers, openai-compatible, scripted-demo, plus the planned claude-cli), chosen by a JSON config file such as `config/agent-llm.*.json`.
- [ ] **UI:** an "Agent model" settings page. It shows the backend and model in use, lets you pick another backend and model from a list, and fill in its non-secret fields (base URL, model name, limits). A "Test connection" button sends one short prompt and shows whether it answered.
- [ ] **API:** the same through the local API:
  - `GET /api/agent-llm`: the current backend and model;
  - `GET /api/agent-llm/backends`: the available backends and their fields;
  - `PUT /api/agent-llm`: switch the backend or model;
  - `POST /api/agent-llm/test`: run a connection test.
- [ ] **Keys never pass through the UI, the API or the agent.** A backend that needs a key names the secret it uses (for example `ANTHROPIC_API_KEY`). The page shows only whether that secret is set (as `secret_status` does now), and points to `scripts/manage_secrets.py` to set it in the private secrets file. Backends that need no key (claude-cli, local transformers) say so.
- [ ] A new backend is a drop-in plugin like the other kinds (`register_llm_backend` already exists), so a future product can bring its own model or provider with no core edits. The user's personal key is never the default for anyone else.
- [ ] Switching backends takes effect for new chats only, and the report records which backend and model the agent used.
- [ ] Questions for the grilling:
  - whether the agent's model choice is per user, or one setting for the whole app (this ties into multi-team support, #2);
  - whether a failed connection test blocks the switch;
  - whether to fall back to another backend if the chosen one is down.

## Safety
- [ ] Only folders inside the repo are loaded, using the same folder check as model-type code. Plugin code is trusted local code and isn't sandboxed. Write that down in the README and an ADR note.
- [ ] Loading and errors name the folder and file, and a broken plugin doesn't stop the others from loading.

## Docs
- [ ] A short "Adding a test plugin" and "Adding a simulator" guide, with one tiny worked example of each: a `brightness-flicker` fault, and a stand-in grid world environment.

## Tests (Seam 1: through the request and run entry points)
- [ ] A fault defined only in a test model type folder runs in a scenario, gets judged, and shows `realized()` in the report.
- [ ] A simulator defined only in a test `environments/` folder runs a full baseline plus one fault, both locally and through the environment-process path.
- [ ] A duplicate name, a bad class, a path outside the folder, and broken code each give a clear error.
- [ ] The existing suite passes unchanged, which shows the built-ins behave as before.
