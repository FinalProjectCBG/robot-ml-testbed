"""Chat with the testbed's agent in a browser; approve its test requests with a button.

    python scripts/chat_ui.py [--port 8765] [--out runs/ui] [--requester NAME] [--llm-config FILE] [--open]

Then open http://127.0.0.1:8765. The page serves only this computer (127.0.0.1).

Which LLM the agent uses, and which secret holds its API key, is set in
config/agent-llm.json (or --llm-config). The key is never in the repository, and the page
never shows it: set your own with `python scripts/manage_secrets.py set ANTHROPIC_API_KEY`
(or the name the config gives). The agent can only propose a request; the run starts when you
press Approve under the exact request shown, as in the terminal chat (scripts/chat.py).

Remote machines (the header's Machines panel, and the agent's read-only tools) come from
~/.config/robot-testbed/remote-machines.json or --machines; see config/remote-machines.example.json.
The run interview's answers are saved per model in ~/.config/robot-testbed/model-records.json (or
--model-records), so the next run on a model asks only what is missing.
"""
import argparse
import json
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from testbed.agent import DEFAULT_LLM_CONFIG, load_llm  # noqa: E402
from testbed.chat_ui import ChatApp, make_server  # noqa: E402
from testbed.machines import DEFAULT_CONFIG as DEFAULT_MACHINES, load_machines  # noqa: E402
from testbed.run_interview import DEFAULT_RECORDS  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Chat with the testbed's agent in a browser.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", default=str(ROOT / "runs" / "ui"), help="folder for each approved run's report")
    parser.add_argument("--requester", default=None, help="your name, recorded in the request's metadata")
    parser.add_argument("--llm-config", default=None, help="LLM config file (default: config/agent-llm.json)")
    parser.add_argument("--open", action="store_true", help="open the page in your browser")
    parser.add_argument("--machines", default=None,
                        help=f"remote machines config file (default: {DEFAULT_MACHINES}, if it exists)")
    parser.add_argument("--model-records", default=str(DEFAULT_RECORDS),
                        help="where the run interview's answers are saved, per model (default: %(default)s)")
    args = parser.parse_args(argv)
    config_path = Path(args.llm_config) if args.llm_config else DEFAULT_LLM_CONFIG
    try:
        secret_name = json.loads(config_path.read_text()).get("api_key_secret")
        llm = load_llm(args.llm_config)
    except (ValueError, OSError, ImportError) as error:
        print(f"Cannot start the agent's LLM: {error}")
        return 1
    try:
        machines = load_machines(args.machines)
    except (ValueError, OSError) as error:
        print(f"Cannot read the remote machines config: {error}")
        return 1
    app = ChatApp(llm, out_dir=args.out, requester=args.requester, secret_names=[secret_name] if secret_name else [],
                  machines=machines, model_records=args.model_records)
    for plugin in app.session.gate.skipped_plugins:
        print(f"Skipped a broken plugin: {plugin.problem}")
    server = make_server(app, port=args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"Chat UI at {url}  (Ctrl-C to stop)")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
