"""Start the lab account website on loopback."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.account_ui import make_account_server  # noqa: E402
from testbed.conversations import ACCOUNT_LIMIT_BYTES, INSTALLATION_LIMIT_BYTES  # noqa: E402
from testbed.plugin_uploads import record  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state-dir", type=Path, required=True, help="Private directory for account data")
    parser.add_argument("--named-models", type=Path, help="JSON object mapping display names to public model links")
    parser.add_argument("--llm-config", type=Path, help="Optional OpenAI-compatible provider for Workspace chat")
    parser.add_argument("--offline-model-metadata", type=Path, help="Recorded provider responses for --offline-demo")
    parser.add_argument("--pool-profiles", type=Path, help="Trusted simulator requirements and public reference pairings")
    parser.add_argument("--account-limit-bytes", type=int, default=ACCOUNT_LIMIT_BYTES,
                        help="Saved history limit per account in bytes (default 2 GiB)")
    parser.add_argument("--installation-limit-bytes", type=int, default=INSTALLATION_LIMIT_BYTES,
                        help="Total saved history limit in bytes (default 20 GiB)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline-demo", action="store_true", help="Use fictitious accounts in a local database")
    mode.add_argument("--cognito", type=Path, help="User pool settings for the lab HTTPS site")
    args = parser.parse_args()
    try:
        pool = json.loads(args.cognito.read_text()) if args.cognito else None
        names = record(args.named_models.read_text()) if args.named_models else None
        metadata = record(args.offline_model_metadata.read_text()).__getitem__ if args.offline_model_metadata else None
        profiles = record(args.pool_profiles.read_text()) if args.pool_profiles else None
        server = make_account_server(args.state_dir, args.port, offline_demo=args.offline_demo, cognito=pool,
                                     named_models=names, model_metadata=metadata, pool_profiles=profiles,
                                     llm_config=args.llm_config, account_limit_bytes=args.account_limit_bytes,
                                     installation_limit_bytes=args.installation_limit_bytes)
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
