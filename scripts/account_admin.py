"""Manage access for an identity already verified on this installation."""
import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.accounts import Accounts  # noqa: E402
from testbed.plugin_ui import RequestError  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["bootstrap", "recover", "lock-authenticator", "restore-authenticator"])
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--offline-demo", action="store_true", help="Only change the local demo")
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--verified-offline", action="store_true",
                        help="Confirm the operator checked the person's identity offline")
    parser.add_argument("--reason", required=True, help="Private audit note. Leave out credentials.")
    args = parser.parse_args()
    try:
        accounts = Accounts(args.state_dir, args.offline_demo)
        accounts.operate(args.command, args.issuer, args.subject, args.reason, args.verified_offline)
    except RequestError as error:
        parser.error(str(error))
    except (OSError, sqlite3.Error):
        parser.error("Account information is unavailable.")
    print("Recorded the account action. No identity provider settings were changed.")


if __name__ == "__main__":
    main()
