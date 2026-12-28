# Add an LLM backend

Review [the example](fixed-replies/) first. The testbed runs Python code from a backend folder at startup, even before you select it. That code is trusted and can read secrets. Keep private settings and credentials outside the plugin folder.

From the project root in the [quick-start environment](../../README.md), copy the backend and its sample configuration. Use a fresh destination for each.

```sh
mkdir -p llm_backends
cp -R examples/llm_backends/fixed-replies llm_backends/offline
cp examples/llm_backends/agent-llm.fixed-replies.json config/
python scripts/chat.py --llm-config config/agent-llm.fixed-replies.json
```

Send a message. The reply should be “Hello from the offline demo.” Type `quit` to exit. For the browser, use `scripts/chat_ui.py` with the same option.

## Try the planner

The demo always proposes picking up a bowl, placing it on a plate and returning home. The [request](planner.json) uses the copied config as the model under test. Create the synthetic recording once, then choose a fresh output folder for each run.

```sh
python scripts/make_demo_recording.py
python -c 'from testbed import run_request; run_request("examples/llm_backends/planner.json", "runs/fixed-demo")'
python scripts/render_report.py runs/fixed-demo
```

The video-only run checks the plan without moving a robot. The report lists `fixed-replies` and its folder hash. Over SSH, the worker receives the selected planner backend and the planner config. Keep chat settings separate from the planner's config.

## Write your own

1. Give [manifest.json](fixed-replies/manifest.json) a unique `name`, a public `description` and a `module` path to a Python file inside the folder. The config's `backend` uses the manifest name, even when the folder has another name. For the Agent model dialog, you can give a public `destination` describing where conversations go and set `demo` to true for scripted replies. Keep private values out of both fields.
2. List accepted settings in `settings`. Use `model`, `effort`, `max_tokens` or `options.<name>`. The sample uses `options.reply`, so the [config](agent-llm.fixed-replies.json) puts `reply` under `options`. Set `requires_key` to a boolean. Match both fields exactly in [the module](fixed-replies/backend.py) as `SETTINGS` and `REQUIRES_KEY`.
3. Define `factory(settings, api_key)`. Return a client with `respond(system, messages, tools)` that returns a dict with `stop_reason`, a list of `content` blocks and, if available, the responding `model`. Use the example's text and tool calls as a starting point. The app runs the factory before saving a choice. Check local dependencies and settings there. Defer network requests and expensive model loading until `respond`. If the module has a second file, put the folder first in Python's path and import that file at the top of the module, [as a fault does](../test_plugins/README.md#write-your-own-fault).
4. For a provider that needs a key, put just the secret name in `api_key_secret` in the config. Set its value separately with `python scripts/manage_secrets.py set MY_PROVIDER_KEY`. A keyless backend gets `None`.

Restart the testbed after edits. It names skipped folders at startup and refuses to use changed code until you restart.
