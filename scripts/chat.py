"""Chat with the testbed's agent in the terminal; it proposes a test request, you approve it.

    python scripts/chat.py [--out runs/chat] [--requester NAME]

The agent (Claude, through `pip install anthropic`) can only propose. When it does, the
exact request is printed with an approval code; type `approve <code>` to run it. The code
is the start of the digest of the text shown, so an approval always means that text.
Type `quit` to leave.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.agent import AnthropicLLM, ChatSession, NotApproved  # noqa: E402

CODE_LENGTH = 8


def main(argv=None, llm=None, read=input, write=print):
    parser = argparse.ArgumentParser(description="Chat with the testbed's agent; approve its test requests.")
    parser.add_argument("--out", default="runs/chat", help="folder for each approved run's report")
    parser.add_argument("--requester", default=None, help="your name, recorded in the request's metadata")
    args = parser.parse_args(argv)
    session = ChatSession(llm or AnthropicLLM(), requester=args.requester)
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
            session.gate.approve(pending.id, pending.digest)
            folder = Path(args.out) / f"{pending.id}-{pending.digest[:CODE_LENGTH]}"  # unique across sessions
            try:
                session.gate.run(pending.id, output_dir=folder)
            except NotApproved as error:
                write(f"Not run: {error}")
            except ValueError as error:
                write(f"The run could not start: {error}")
            else:
                write(f"Done. Report: {folder / 'report.json'} (render it with scripts/render_report.py {folder})")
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
