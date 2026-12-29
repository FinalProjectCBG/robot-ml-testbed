"""Start the lab account website on loopback."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.account_ui import make_account_server  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state-dir", type=Path, required=True, help="Private directory for account data")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline-demo", action="store_true", help="Use fictitious accounts in a local database")
    mode.add_argument("--cognito", type=Path, help="User pool settings for the lab HTTPS site")
    args = parser.parse_args()
    try:
        pool = json.loads(args.cognito.read_text()) if args.cognito else None
        server = make_account_server(args.state_dir, args.port, offline_demo=args.offline_demo, cognito=pool)
    except (OSError, ValueError, sqlite3.Error):
        parser.error("Cannot start the account website. Check the lab configuration and private state directory.")
    with server:
        where = f"Open {server.cognito.origin}/ via the lab HTTPS proxy." if server.cognito else "Offline demo."
        print(f"Account website at http://127.0.0.1:{server.server_port}  {where}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
