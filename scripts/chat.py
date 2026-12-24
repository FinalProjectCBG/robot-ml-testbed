"""Chat with the testbed's agent in the terminal; it proposes a test request, you approve it.

    python scripts/chat.py [--out runs/chat] [--requester NAME] [--llm-config FILE]

Which LLM the agent uses, and which secret holds its API key, is set in
config/agent-llm.json (or --llm-config). The key itself is never in the repository: set
your own with `python scripts/manage_secrets.py set ANTHROPIC_API_KEY` (or the name the
config gives). The agent can only propose. When it does, the
exact request is printed with an approval code; type `approve <code>` to run it. The code
is the start of the digest of the text shown, so an approval always means that text.
If the model is a changed version of the one tested before, it also asks whether that is
a fix; only `yes` runs it.
Type `quit` to leave.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.agent import ChatSession, NotApproved, fix_question, load_llm  # noqa: E402

CODE_LENGTH = 8


def main(argv=None, llm=None, read=input, write=print):
    parser = argparse.ArgumentParser(description="Chat with the testbed's agent; approve its test requests.")
    parser.add_argument("--out", default="runs/chat", help="folder for each approved run's report")
    parser.add_argument("--requester", default=None, help="your name, recorded in the request's metadata")
    parser.add_argument("--llm-config", default=None, help="LLM config file (default: config/agent-llm.json)")
    args = parser.parse_args(argv)
    if llm is None:
        try:
            llm = load_llm(args.llm_config)
        except (ValueError, OSError, ImportError) as error:
            write(f"Cannot start the agent's LLM: {error}")
            return 1
    session = ChatSession(llm, requester=args.requester)
    pending = None
    write("Describe what you want to test. Type 'quit' to leave.")
    while True:
        try:
            line = read("> ").strip()
        except EOFError:
            return 0
        if line in ("quit", "exit"):
            return 0
        if line.startswith("approve"):
            code = line[len("approve"):].strip()
            if pending is None or not code or not pending.digest.startswith(code) or len(code) < CODE_LENGTH:
                write("Nothing approved: type 'approve' followed by the code shown under the request.")
                continue
            fix_of = pending.request["metadata"].get("fix_of")  # a changed model: only the user knows if it is a fix
            if fix_of is not None:
                write(fix_question(pending.id, fix_of))
                try:
                    confirmed = read("yes or no> ").strip().lower() in ("yes", "y")
                except EOFError:
                    return 0
                if not confirmed:
                    write("Nothing approved. Another model needs its own conversation: quit and start the chat again.")
                    continue
            folder = Path(args.out) / f"{pending.id}-{pending.digest[:CODE_LENGTH]}"  # unique across sessions
            try:
                run_id = session.approve(pending.id, pending.digest, lambda _: folder, confirm_fix=fix_of is not None)
                report = session.run(run_id)
            except NotApproved as error:
                write(f"Not run: {error}")
            except ValueError as error:
                write(f"The run could not start: {error}")
            else:
                write(f"Done. Report: {folder / 'report.json'} (render it with scripts/render_report.py {folder})")
                explained = session.explain(report)
                session.explained(run_id)
                write(explained.text)
                if explained.left_out:
                    write("\nAlso in the report:")
                for item in explained.left_out:
                    reason = f" ({item['reason']})" if item.get("reason") else ""
                    error = f"; {item['error']}" if item.get("error") else ""
                    write(f"- {item['vulnerability']}: {item['outcome']}{reason}{error}")
            pending = None
            continue
        if not line:
            continue
        turn = session.send(line)
        write(turn.text)
        if turn.proposal is not None:
            pending = turn.proposal
            write("\nProposed test request (this exact text is what would run):\n" + pending.text)
            write(f"\nTo run it, type: approve {pending.digest[:CODE_LENGTH]}")


if __name__ == "__main__":
    sys.exit(main())
