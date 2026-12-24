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

Open the `http://127.0.0.1:…` address the script prints. The `--port 0` option picks a free port. Expand **The exact request that will run**, review it and click **Approve and run**. When the run ends, open **Full report (Markdown)**. The report and step logs are under `runs/ui/`. Press Ctrl+C in the terminal to stop the server.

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

## How it works

1. The chat agent turns your description into a [test request](docs/adr/0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md) and explains each scenario.
2. You review the exact JSON. The [approval gate](docs/adr/0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md) starts one run only after you approve that proposal.
3. The testbed runs the baseline and selected scenarios through an [environment adapter](docs/adr/0002-simulators-are-swappable-environment-adapters.md). For [LLM planners](docs/adr/0001-llm-planners-propose-the-testbed-executes.md), the testbed checks each plan and executes allowed skills.
4. The [JSON report](spec/spec.md#reports) records outcomes, skipped vulnerabilities, step log links and the resilience index. Both chat interfaces read that report.

## Choose a chat agent

The agent writes the test request. The model under test is a separate choice. To switch agents, pass another [configuration file](config/) from `config/agent-llm.*.json` to `--llm-config` in either command above.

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

Choose **Actions → Tests → Run workflow** to include the Docker checks. The Docker job builds the fake server image, compares container reports with local reports and runs a Slurm job over SSH. All of this stays on the GitHub runner.

### Pull request descriptions

Every change reaches `main` through a pull request, and the `pr-docs` check reads its description. Fill in [the template](.github/pull_request_template.md): what changed, evidence from before and after, whether it can be undone, and the ticket, terms, decision and docs that go with it. Name every new test file, and every changed file in the code folders, by its full path. The code folders are `testbed/`, `model_types/`, `scripts/`, `.github/`, `docker/`, `simulators/` and `examples/`.

A red check lists everything that is missing. Edit the description and it runs again; no new commit is needed. For a change outside the code folders, such as docs, tickets or tests, add the `no-docs-needed` label and write `No docs needed: <reason>` instead. [The spec](spec/spec-27-pr-documentation.md) has all the rules.

## Extend the testbed

- **Model type** — Copy [the stand-in plugin](model_types/stand-in/) into a new folder under `model_types/`. Adapt its manifest, model code and vulnerabilities.
- **Test plugin** — Implement the fault in [plugins.py](testbed/plugins.py) and register it there with `register_test_plugin`. Reference it in the model type's manifest.
- **Simulator** — Copy [the grid-world example](examples/simulators/grid-world/) into a new folder under `simulators/` and name it in the `environment` field of a test request. [The guide](examples/simulators/README.md) explains its manifest. The chat can't offer added simulators yet. To use a simulator without adding it, describe it in the request's `environment_process`, as [this example](simulators/mock_sim_process.py) does.

A broken plugin folder is skipped and the others still work. Both chats print what is wrong with it when they start. If a model type names a test plugin that isn't there, only the vulnerabilities that use it are left out, and the report gives the reason.

The report lists the added plugins that a run used, each with a hash of its folder. After you change a plugin, restart the testbed: a run on a plugin that changed since it was loaded is refused.

**Plugin code is trusted and not sandboxed.** It can change how a model is judged, and read the secrets that a run is given. Review a plugin as carefully as any other code before you copy it in. [The decision](docs/adr/0008-plugins-are-trusted-code-loaded-only-from-the-repos-folders.md) explains why.

[Drop-in test plugins](https://github.com/shay7210/robot-ml-testbed/issues/1) are planned.

## Repository map

| Folder | Contents |
| --- | --- |
| [testbed/](testbed/) | Chat, scenario picker, runner, judging and reports |
| [config/](config/) | Chat agent and remote machine configuration examples |
| [model_types/](model_types/) | Model-type plugins and the vulnerability database |
| [models/](models/) | Bundled models and an example model process |
| [simulators/](simulators/) | Simulators added as folders, and an example environment process |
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
