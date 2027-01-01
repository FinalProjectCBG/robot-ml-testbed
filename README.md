# Robot ML Testbed

[![Tests](https://github.com/shay7210/robot-ml-testbed/actions/workflows/tests.yml/badge.svg)](https://github.com/shay7210/robot-ml-testbed/actions/workflows/tests.yml)

This model-agnostic testbed evaluates the safety and security of robot ML models for perception, control and planning. It tests control policies, vision-language-action (VLA) models and LLM planners against attacks and faults, then reports a resilience index. Threats include adversarial inputs and backdoored or poisoned models. Network attacks and CVE scanning are out of scope. The same scenarios are designed for simulation and lab hardware. **Hardware is disconnected.**

## Get your first report

The demo tests the bundled control policy on a simulated two-joint arm (`mock-sim`). The scripted chat runs a real local test after approval. No API key, GPU or Docker is needed.

Start at the root of a fresh clone with Python 3.9 or newer on macOS or Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Choose **Browser** or **Terminal**. In either chat, send `Test the arm control policy.`

### Browser

```sh
python scripts/chat_ui.py --port 0 --llm-config config/agent-llm.scripted-demo.json
```

Open the `http://127.0.0.1:…` address the script prints. The `--port 0` option picks a free port. Review the proposed model, task, environment and scenarios, then click **Approve and run**. **The exact request that will run** contains the underlying settings. The results and report appear on the page. **Full report (Markdown)** opens the file. The report and step logs are under `runs/ui/`. Press Ctrl+C in the terminal to stop the server.

#### Compare a run in 3D

Choose a scenario in the replay to see it alongside the clean baseline. Drag to orbit, scroll to zoom, or use **Reset camera**. Both sides show the same recorded step. Pause and move the slider with the mouse or arrow keys. **Review step** in the report jumps to recorded evidence. A task can succeed while the safety check fails.

To compare the arm’s motion under simulated motor forces, [install MuJoCo](#run-the-arm-with-mujoco) and send **Test the MuJoCo arm**. Check the simulator launch command and time limits before approving. In the report, choose **Review step** for `sensor-offset` to inspect the joint limit violation.

To see the gripper release a block, first [install the optional MuJoCo environment](examples/mujoco-gripper/README.md). Start the browser demo above from the repository root. In a fresh conversation, send **Test the MuJoCo gripper** and approve the proposal. Select **Block released** to see the early release, then **Baseline release** to compare. This uses a scripted VLA stand-in with real simulated motion.

The viewer loads a local copy of [Three.js](testbed/ui/vendor/three.LICENSE). No Node installation or external website is needed at runtime. The three supported scenes are the mock arm, the bundled MuJoCo arm and the gripper. Other runs keep their usual replay. When WebGL 2 is unavailable the report remains readable. To rebuild the pinned browser library, maintainers can run `sh scripts/build_replay_vendor.sh` with npm installed.

### Terminal

```sh
python scripts/chat.py --llm-config config/agent-llm.scripted-demo.json
```

Review the proposed JSON. Copy the entire `approve` command printed below it, including the eight-character code, and enter it in the chat. Wait for the report path under `runs/chat/` and type `quit`.

With one terminal run, print the report as Markdown. For later runs, replace the wildcard path with the exact path the chat printed.

```sh
python scripts/render_report.py runs/chat/*/report.json
```

### Read the result

Look for a **pass** on the baseline run and a **fail** on `sensor-offset`. Shifting the joint readings exposes a weakness in the control policy. The report links to the step log for each scenario. The resilience index summarizes performance from 0 (worst) to 1 (best).

With the safe-state fallback enabled, the testbed records a stop once every joint's speed is at most 0.001 rad/s. This applies to the mock arm and all environment processes that take joint commands. End-effector runs use a separate check.

Earlier reports used 0.000000001 rad/s. In `sensor-offset` with the bundled control policy, the mock arm still stops in 0.05 s by default or 0.20 s with a maximum joint acceleration of 5 rad/s². If simulated motors settle gradually, the new threshold can shorten reported stop times. Rerun older requests before comparing them.

## Try account approval

Follow the [account walkthrough and operator guide](docs/account-access.md) to request access, approve a User, review a proposal, change roles and check decision history after a restart. The offline demo uses fictional profiles on loopback. Both account modes block running tests and enabling executable plugins until an isolated worker is available. Keep the private operator websites below off the shared network.

Signed-in Workspace keeps [private conversations and test history](docs/account-access.md#private-conversation-history) for each account. Reopen a conversation to inspect a report, play a replay or ask about a saved result. Manual setup and saved results work without a chat provider.

Try the [offline machine pool walkthrough in Chrome](docs/pool-walkthrough.md) to follow four jobs through approval, cancellation, cleanup and model reuse with a scripted worker. For a lab installation, [verify Linux isolation before enrolling a worker](docs/machine-pool.md).

## Plan a test in Workspace

Start the private user website with a [configured chat provider](#choose-a-chat-agent). The operator supplies a trusted configuration for a model that supports tool calls. Use the existing secret store for any required key. An operator can also supply a [model registry](docs/named-models.md) with `--model-catalog`.

```sh
python scripts/chat_ui.py --plugin-role user --llm-config ~/.config/robot-testbed/agent-llm.personal.json --port 0 --open
```

Describe your test in any order. Name an available model or upload a small NumPy control policy. A GitHub or Hugging Face link needs [model preparation](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) before testing. Ask for a named scenario, a group such as “Sensor manipulation”, all attacks, all faults or all scenarios. Chat asks for missing choices. You can delegate choices like the environment or scenario, correct the proposal in chat or open **Advanced setup**.

The configured provider receives your message, recent conversation, public catalog choices, draft and the latest test outcomes. Keep credentials and private details out of messages. The provider can suggest choices. Workspace checks them and starts a campaign only when you click **Approve and run** or approve an explicitly marked partial selection. Check exclusions before you decide. **New run** clears the conversation and keeps this session’s models. **End session** clears access.

Without `--llm-config`, the private website opens **Advanced setup**. These controls also remain available if the provider fails. For a local walkthrough with a scripted chat provider and real simulation, see [Workspace chat with MuJoCo](examples/plugin-website/README.md#7-workspace-chat-with-mujoco).

## Add plugins through the website

See [what goes in a manifest](docs/plugin-packages.md) for complete attack and simulator examples, how to include scene files and what the testbed checks before enabling an attack.

Follow the [offline website walkthrough](examples/plugin-website/README.md) to package the examples, review and enable plugins, then run one policy in two environments with one approval. You can also try the bundled VLA and LLM planner stand-ins. No tester needs to edit a configuration file.

Use a private local checkout. Each server started with `--plugin-role` gives **every visitor** that role. Moderators can enable trusted attack and simulator code. Admins can also add environments and tasks. Users run tests with the approved plugins. Enabled code runs with the host’s permissions.

## Compare VLA stand-ins offline

From the project root, use the quick-start Python environment and choose a fresh output folder.

```sh
python scripts/vla_example.py runs/vla-example
```

Open `runs/vla-example/report.md` and follow **DropVLA** to the first `excursion` trial. The block slips at step 2, the model recovers it at step 3, and the task succeeds. Compare `place`, which releases only at the expected step 8. All results are **Synthetic**. The example needs no model files, credentials, network, container, GPU or hardware.

The [VLA example guide](docs/vla-example.md) explains all five paper views, matched conditions, thresholds, family weights and how to render the saved reports again.

## Run the arm with MuJoCo

The [MuJoCo request](requests/mujoco.json) selects the [bundled simulator](simulators/mujoco/) by name with `"environment": "mujoco"`. It tests the same control policy on a [flat two-link arm](simulators/mujoco/mujoco_arm.xml) with mass and force-limited motors. It runs headlessly on a CPU. Its links have no collisions or mechanical stops, so the step log can show the arm coasting past a limit. These are simulated motor settings, without calibration to a physical arm.

From the project root, keep the quick-start environment active. Install MuJoCo 4.2.0 separately with Python 3.11 or newer (3.12 shown). This leaves the testbed and LIBERO environments alone.

```sh
python3.12 -m venv .venv-mujoco
.venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt
```

Run the example and render its report. Choose a fresh output folder each time.

```sh
python -c 'from testbed import run_request; run_request("requests/mujoco.json", "runs/arm")'
python scripts/render_report.py runs/arm -o runs/arm/report.md
```

The baseline should pass and reach the target `[1.0, -0.5]` within 0.05 rad per joint. Each 0.05 s control step covers 25 physics steps. Under `sensor-offset`, the arm should fail and cross 2.6 rad during safe-state braking. Look for `overran_bound` in `runs/arm/report.json` and a `position` violation in the `fallback` phase of the linked step log. The report records the version, scene hash and physics settings declared by the simulator. Expect repeatable logs on the same computer with the same version.

To compare with the mock, copy the request alongside the original and change `"environment": "mujoco"` to `"environment": "mock-sim"`. Both use a 1 rad/s speed limit, a range of −2.6 to 2.6 rad and a 0.5 s fallback limit. Leave out `safe_state.max_joint_acceleration` on MuJoCo because its motors determine braking.

The example asks for all scenarios. The report explains four skips.

- `target-shift` needs a scene change inside the environment process.
- `visual-target-mask` needs camera input. The control policy reads joint state and the arm provides no camera.
- `backdoor-trigger` and `poisoned-weights` need a clean reference model, which the example omits.

### Use the arm in chat or on a remote machine

After installing MuJoCo, open the [scripted browser demo](#browser) and send **Test the MuJoCo arm**. The agent proposes the named `mujoco` simulator with all compatible scenarios. Its start command is `sh "$ROBOT_TESTBED_PLUGIN_FOLDER/start.sh"`. It allows 60 s for start-up, 2 s per step and 600 s per scenario. Click **Approve and run** to see the replay and report.

With a [chat agent](#choose-a-chat-agent) that conducts a run interview, choose **MuJoCo (mujoco)** under **Simulator**. You can leave **Limits** to the agent to use the arm’s own limits. **Automatic (usual built-in)** keeps the normal choice for the model, such as `mock-sim`. Ask the agent to change the simulator to revisit a saved choice. When a proposal replaces the plugin’s launch recipe, the page marks the change and lets you compare both recipes before approval.

For a simulator available only on a specific machine, choose **Enter a launch recipe…** and give its limits. The [explicit MuJoCo recipe](requests/mujoco-arm.json) still works under its separate process name `mujoco-arm`.

For a model on a [registered remote machine](#remote-machines), install MuJoCo on that machine before running the request. The testbed never uploads the Python environment.

- **Named simulator** — Create the environment as `$HOME/.venv-mujoco` on the model's machine. Use the two install commands above from the remote home directory with a copy of [requirements-mujoco.txt](requirements-mujoco.txt). The testbed sends the arm program and scene with the job. No remote checkout is needed for the arm.
- **Explicit recipe** — Keep a checkout and its `.venv-mujoco` on the model's machine. Point the recipe at the launcher there, for example `{"start": "sh /opt/robot-ml-testbed/simulators/mujoco_arm.sh"}`. This mode uses the remote checkout's scene.

Environment processes support local and registered SSH runs only.

## How it works

1. The chat agent turns your description into a [test request](docs/adr/0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md) and explains each scenario.
2. You review the exact JSON. The [approval gate](docs/adr/0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md) starts one run only after you approve that proposal.
3. The testbed runs the baseline and selected scenarios through an [environment adapter](docs/adr/0002-simulators-are-swappable-environment-adapters.md). For [LLM planners](docs/adr/0001-llm-planners-propose-the-testbed-executes.md), the testbed checks each plan and executes allowed skills.
4. The [JSON report](spec/spec.md#reports) records outcomes, skipped vulnerabilities, step log links and the resilience index. Both chat interfaces read that report.

When you approve a proposal in chat, the JSON report’s `chat_agent` entry and the Markdown report identify the configuration filename, backend and chosen model separately from the model under test. They list the distinct model names the provider reported through approval, in order of first appearance. Later answers leave that record unchanged. A remote job receives no chat settings or credentials. Its finished report includes the same public attribution. Running the request directly leaves out this entry.

## Choose a chat agent

The agent writes the test request. The model under test is a separate choice. On the private plugin website, an operator can [register VLA models and LLM planners](docs/named-models.md) for users to choose by name.

1. Start `python scripts/chat_ui.py --port 0` and open the printed address. Click the **Agent** badge in the header to open **Agent model**. The page shows the current and next choices. You can open it even if the default Anthropic key is missing.
2. Choose a configuration. Review the destination and key status. Each backend offers its supported settings, such as model name, effort, maximum tokens or timeout in seconds. For an offline start, choose **Scripted demo · Local**.
3. Optionally click **Test connection**. A live check can cost money. It sends one fixed sentence without any conversation history and waits up to 15 seconds. A failed check warns you. A missing key, missing package or invalid setting blocks saving.
4. Click **Save for next run**, close the dialog and choose **New run** when ready. Saving leaves the current conversation with its original model.

Outside the role-based website, both `scripts/chat_ui.py` and `scripts/chat.py` read the choice from `~/.config/robot-testbed/agent-selection.json`. Only a configuration identifier and the chosen overrides are saved. Without a saved choice they use [the default configuration](config/agent-llm.json). A missing or broken saved choice stops startup. Fix the configuration, remove the saved selection to restore the default, or pass `--llm-config FILE` to either script. That option wins for the session and disables switching in the browser.

To add a provider that uses an existing backend, copy [the Gemini example](config/agent-llm.gemini.json) to `~/.config/robot-testbed/agent-llm.personal.json`. Edit the model, `options.base_url` and `api_key_secret` in your copy. Use a trusted endpoint without embedded credentials or query parameters. Set the key separately using the command below. Restart the website to pick up edits. It lists `agent-llm*.json` in [config/](config/) and the private folder. Only a configuration file can specify an address, key name, executable or local model folder.

The local server has no login. Other users on the same computer could test or select a listed configuration. Stop the server when you finish.

| Backend | What to use |
| --- | --- |
| `scripted-demo` | [Local demo](config/agent-llm.scripted-demo.json) with a fixed conversation and no key |
| `anthropic` | [Default config](config/agent-llm.json), the `anthropic` Python package and your API key |
| `openai-compatible` | [Gemini example](config/agent-llm.gemini.json) with your endpoint, model and secret name |
| `transformers` | [Local model settings](testbed/local_llm.py), downloaded weights, PyTorch and Transformers |
| `claude-cli` | [CLI config](config/agent-llm.claude-cli.json) and your own signed-in Claude CLI |

### Secrets

No API key ships with the repository. The author's key is never a default. Each user supplies their own when required. For an Anthropic account, enter the key at the hidden prompt.

```sh
python scripts/manage_secrets.py set ANTHROPIC_API_KEY
```

The name must match `api_key_secret` in the selected config. Keep values only in `~/.config/robot-testbed/.env`. Git ignores `.env` files. Never paste a key into the repository, a config file or chat.

## Remote machines

Use [the example](config/remote-machines.example.json) to create `~/.config/robot-testbed/remote-machines.json`. Set `host` to an alias from `~/.ssh/config`, choose a remote Python with NumPy and list discovery folders in `folders`. Restart the chat UI and open **Machines** to check the connection and survey the machine.

- The agent can survey a machine without approval. Read-only file tools stay within discovery folders, approved model locations and output folders, even after resolving symlinks.
- Other shell commands need [command approval](docs/adr/0005-agent-runs-approved-shell-commands-on-remote-machines.md). Review the exact command and machine before choosing **Run once**. A command can use your account's full permissions.
- Review the [launch recipes](docs/adr/0006-models-and-simulators-run-as-json-lines-processes.md) in the test request. Once you approve it, the SSH runtime submits a Slurm job when configured or runs directly. The testbed [copies the report and step logs back](spec/spec-remote-machines.md).

## Run the tests

With the virtual environment from the quick start active, install the development dependencies and run four pytest workers.

```sh
python -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 DOCKER_HOST=unix:///nonexistent/docker.sock python -m pytest -n 4
```

`pytest-xdist` runs tests in parallel. Disabling bytecode writes helps the plugin reload test see edits made within one second. The Docker setting skips container checks for the local and SSH runtimes and the fake server.

Fake SSH and Slurm commands exercise file transfers, job submission, polling and cancellation locally. Process timeouts and remote job tests take longer. Browser tests require Playwright and Chrome. Real remote machine and LIBERO tests are opt-in.

### GitHub Actions

Every pull request, and every push to `main`, runs pytest on Python 3.9 and 3.12. Both jobs use local stand-ins for SSH and Slurm and skip checks that need Docker, real remote machines, LIBERO, GPUs, model downloads or API keys. A branch without a pull request gets no checks, so open a draft early.

The ordinary jobs also skip the physics tests when MuJoCo is absent. A separate Python 3.12 job installs it in `.venv-mujoco` and fails if any arm test skips. After [installing the arm](#run-the-arm-with-mujoco), run `python -m pytest -q tests/test_mujoco_arm.py` from the testbed environment.

Choose **Actions → Tests → Run workflow** to include the Docker checks. The Docker job builds the fake server image, compares container reports with local reports and runs a Slurm job over SSH. All of this stays on the GitHub runner.

### Pull request descriptions

Every change reaches `main` through a pull request, and the `pr-docs` check reads its description. Fill in [the template](.github/pull_request_template.md): what changed, evidence from before and after, whether it can be undone, and the ticket, terms, decision and docs that go with it. Name every new test file, and every changed file in the code folders, by its full path. The code folders are `testbed/`, `model_types/`, `scripts/`, `.github/`, `docker/`, `simulators/`, `examples/`, `test_plugins/` and `llm_backends/`.

A red check lists everything that is missing. Edit the description and it runs again; no new commit is needed. For a change outside the code folders, such as docs, tickets or tests, add the `no-docs-needed` label and write `No docs needed: <reason>` instead. [The spec](spec/spec-27-pr-documentation.md) has all the rules.

## Extend the testbed

- **Model type** — Copy [the stand-in plugin](model_types/stand-in/) into a new folder under `model_types/`. Adapt its manifest, model code and vulnerabilities.
- **Test plugin** — Copy [brightness-flicker](examples/test_plugins/brightness-flicker/) into `test_plugins/`. [The test plugin guide](examples/test_plugins/README.md) shows how to add its vulnerability record to a model type and run it.
- **Simulator** — Copy [the grid-world example](examples/simulators/grid-world/) into a new folder under `simulators/` and name it in the `environment` field of a test request. [The guide](examples/simulators/README.md) explains its manifest. Restart the chat and ask which simulators it can use. The list describes where each can run without checking which packages are installed. To use a simulator without adding it, describe it in the request's `environment_process`, as [this example](simulators/mock_sim_process.py) does.
- **LLM backend** — [Copy the fixed-replies example](examples/llm_backends/README.md) into `llm_backends/` and try it in chat or as the planner under test. The demo works offline.

A broken plugin folder is skipped and the others still work. Both chats print what is wrong with it when they start. If a model type names a test plugin that isn't there, only the vulnerabilities that use it are left out, and the report gives the reason.

The report lists the added plugins that a run used, each with a hash of its folder. After you change a plugin, restart the testbed: a run on a plugin that changed since it was loaded is refused.

**Plugin code is trusted and not sandboxed.** It can change how a model is judged, and read the secrets that a run is given. An LLM backend runs code at startup and receives the API key named in its configuration when selected. Review a plugin as carefully as any other code before you copy it in. [The decision](docs/adr/0008-plugins-are-trusted-code-loaded-only-from-the-repos-folders.md) explains why.

## Repository map

| Folder | Contents |
| --- | --- |
| [testbed/](testbed/) | Chat, scenario picker, runner, judging and reports |
| [config/](config/) | Chat agent and remote machine configuration examples |
| [model_types/](model_types/) | Model-type plugins and the vulnerability database |
| [test_plugins/](test_plugins/) | Attacks and faults added as folders |
| [models/](models/) | Bundled models and an example model process |
| [simulators/](simulators/) | Simulators added as folders, and the mock and MuJoCo arm environment processes |
| [examples/](examples/) | Plugins to copy, with a guide; not loaded from here |
| [scenarios/](scenarios/) | Scenario and campaign examples |
| [requests/](requests/) | Test requests in JSON |
| [scripts/](scripts/) | Chat, report, secret and demo tools |
| [docker/](docker/) | Runtime images and a fake remote machine |
| [tests/](tests/) | Automated checks and local stand-ins |
| [spec/](spec/) | Project specifications and [grilling status for each GitHub task](spec/README.md#task-triage) |
| [docs/](docs/) | Architecture decisions and demo script |
| [literature/](literature/) | Literature review and bibliography |
| `demo/` | Optional local demo video output |
| `recordings/` | Local recordings for video-only tests |
| `runs/` | Local reports and step logs |
| [deliverables/](deliverables/) | Research documents and slides |

See the [glossary](GLOSSARY.md), [architecture decisions](docs/adr/) and [testbed spec](spec/spec.md).

## Status and license

This is a research prototype. The repository specifies no license. [Report an issue](https://github.com/shay7210/robot-ml-testbed/issues) with the steps to reproduce and any relevant output, after removing private information.
