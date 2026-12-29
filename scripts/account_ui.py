"""Start the lab account website on loopback."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.account_ui import make_account_server  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state-dir", type=Path, required=True, help="Private directory for account data")
    parser.add_argument("--offline-demo", action="store_true", required=True,
                        help="Use fictitious accounts in a separate, local database")
    args = parser.parse_args()
    with make_account_server(args.state_dir, args.port, offline_demo=args.offline_demo) as server:
        print(f"Account website at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
