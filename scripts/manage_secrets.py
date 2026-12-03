"""Manage the testbed's secrets without ever showing a value.

    python scripts/manage_secrets.py set OPENAI_API_KEY     # asks for the value with hidden input
    python scripts/manage_secrets.py list                   # names and set/missing only
    python scripts/manage_secrets.py unset OPENAI_API_KEY

The value is never a command-line argument, so it cannot land in the shell history.
Values are kept in ~/.config/robot-testbed/.env (or $ROBOT_TESTBED_ENV_FILE), readable
only by you, outside the repository.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed import secrets  # noqa: E402


def _ask(name):
    if sys.stdin.isatty():
        return getpass.getpass(f"Value for {name} (input hidden): ")
    return sys.stdin.readline().rstrip("\n")  # piped in, e.g. from a password manager; nothing is echoed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage testbed secrets without showing values.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("set", help="store a value, asked for with hidden input").add_argument("name")
    commands.add_parser("unset", help="remove a value").add_argument("name")
    commands.add_parser("list", help="show names and whether each is set")
    args = parser.parse_args(argv)
    try:
        if args.command == "set":
            secrets.check_name(args.name)
            secrets.set_secret(args.name, _ask(args.name))
            print(f"{args.name}: set (stored in {secrets.env_file()})")
        elif args.command == "unset":
            secrets.unset_secret(args.name)
            print(f"{args.name}: missing")
        else:
            listing = secrets.status()
            if not listing:
                print(f"no secrets set (file: {secrets.env_file()})")
            for name, state in listing.items():
                print(f"{name}: {state}")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
