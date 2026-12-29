"""Chat with the testbed's agent in a browser; approve its test requests with a button.

    python scripts/chat_ui.py [--port 8765] [--out runs/ui] [--requester NAME] [--llm-config FILE] [--open]

Then open http://127.0.0.1:8765. The page serves only this computer (127.0.0.1).

The browser's Agent model dialog saves a choice for both chats. An explicit --llm-config
takes precedence. Without either, the default is config/agent-llm.json. The key is never in the repository, and the page
never shows it: set your own with `python scripts/manage_secrets.py set ANTHROPIC_API_KEY`
(or the name the config gives). The agent can only propose a request; the run starts when you
press Approve under the exact request shown, as in the terminal chat (scripts/chat.py).

Remote machines (the header's Machines panel, and the agent's read-only tools) come from
~/.config/robot-testbed/remote-machines.json or --machines; see config/remote-machines.example.json.
The run interview's answers are saved per model in ~/.config/robot-testbed/model-records.json (or
--model-records), so the next run on a model asks only what is missing.
"""
import argparse
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from testbed.chat_ui import ChatApp, make_server  # noqa: E402
from testbed.machines import DEFAULT_CONFIG as DEFAULT_MACHINES, load_machines  # noqa: E402
from testbed.plugin_ui import PLUGIN_ROLES, make_plugin_server  # noqa: E402
from testbed.run_interview import DEFAULT_RECORDS  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Chat with the testbed's agent in a browser.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", default=str(ROOT / "runs" / "ui"), help="folder for each approved run's report")
    parser.add_argument("--requester", default=None, help="your name, recorded in the request's metadata")
    parser.add_argument("--llm-config", default=None, help="override the saved Agent model choice for this session")
    parser.add_argument("--open", action="store_true", help="open the page in your browser")
    parser.add_argument("--machines", default=None,
                        help=f"machine registry (default: {DEFAULT_MACHINES} for chat, none with --plugin-role)")
    parser.add_argument("--model-records", default=str(DEFAULT_RECORDS),
                        help="where the run interview's answers are saved, per model (default: %(default)s)")
    parser.add_argument("--plugin-role", choices=PLUGIN_ROLES,
                        help="start the private plugin website with this role for every local visitor")
    parser.add_argument("--model-catalog", help="trusted model registrations file for the private plugin website")
    args = parser.parse_args(argv)
    if args.model_catalog and not args.plugin_role:
        parser.error("--model-catalog requires --plugin-role")
    try:
        machines = {} if args.plugin_role and not args.machines else load_machines(args.machines)
    except (ValueError, OSError) as error:
        print(f"Cannot read the remote machines config: {error}")
        return 1
    if args.plugin_role:
        try:
            server = make_plugin_server(args.plugin_role, Path(args.out) / "sessions", port=args.port,
                                        machines=machines, model_catalog=args.model_catalog,
                                        llm_config=args.llm_config)
        except (OSError, ValueError) as error:
            print(f"Cannot start the private website: {error}", file=sys.stderr)
            return 1
        if args.plugin_role != "user":
            print(f"Keep this server private. Every local visitor has {args.plugin_role} privileges.", file=sys.stderr)
        return serve(server, args.open)
    try:
        app = ChatApp(None, out_dir=args.out, requester=args.requester, llm_config=args.llm_config,
                      machines=machines, model_records=args.model_records)
    except (ValueError, OSError, ImportError) as error:
        print(f"Cannot start the agent's LLM: {error}")
        return 1
    for plugin in app.session.gate.skipped_plugins:
        print(f"Skipped a broken plugin: {plugin.problem}")
    return serve(make_server(app, port=args.port), args.open)


def serve(server, open_browser):
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"Chat UI at {url}  (Ctrl-C to stop)")
    if open_browser:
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
