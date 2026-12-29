"""Chat with the testbed's agent in the terminal; it proposes a test request, you approve it.

    python scripts/chat.py [--out runs/chat] [--requester NAME] [--llm-config FILE]

The browser's Agent model dialog saves a choice for both chats. An explicit --llm-config
takes precedence. Without either, the default is config/agent-llm.json. The key itself is never in the repository: set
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

from testbed.chat_models import AgentModels  # noqa: E402
from testbed.agent import ChatSession, NotApproved, fix_question, not_named  # noqa: E402

CODE_LENGTH = 8


def show_proposal(proposal, write):
    write("\nProposed test request (this exact text is what would run):\n" + proposal.text)
    write(f"\nTo run it, type: approve {proposal.digest[:CODE_LENGTH]}")


def explain(session, run_id, report, write):
    """Print the agent's explanation of a finished run and what it leaves out. Returns the proposal the agent made
    with it, if any. If the agent can't be asked, everything in the report is listed."""
    try:
        explained = session.explain(report)
    except Exception as error:  # e.g. the LLM's API is unreachable: the report stands, and the chat goes on
        write(f"The agent could not explain the report: {error}")
        left_out, proposal = not_named(report), None
    else:
        write(explained.text)
        left_out, proposal = explained.left_out, explained.proposal
    session.explained(run_id)
    if left_out:
        write("\nAlso in the report:")
    for item in left_out:
        reason = f" ({item['reason']})" if item.get("reason") else ""
        error = f"; {item['error']}" if item.get("error") else ""
        write(f"- {item['vulnerability']}: {item['outcome']}{reason}{error}")
    return proposal


def main(argv=None, llm=None, read=input, write=print):
    parser = argparse.ArgumentParser(description="Chat with the testbed's agent; approve its test requests.")
    parser.add_argument("--out", default="runs/chat", help="folder for each approved run's report")
    parser.add_argument("--requester", default=None, help="your name, recorded in the request's metadata")
    parser.add_argument("--llm-config", default=None, help="override the saved Agent model choice for this session")
    args = parser.parse_args(argv)
    if llm is None:
        try:
            llm, _ = AgentModels(args.llm_config).start()
        except (ValueError, OSError, ImportError) as error:
            write(f"Cannot start the agent's LLM: {error}")
            return 1
    session = ChatSession(llm, requester=args.requester)
    pending = None
    for plugin in session.gate.skipped_plugins:
        write(f"Skipped a broken plugin: {plugin.problem}")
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
            approved, pending = pending, None
            folder = Path(args.out) / f"{approved.id}-{approved.digest[:CODE_LENGTH]}"  # unique across sessions
            try:
                run_id = session.approve(approved.id, approved.digest, lambda _: folder, confirm_fix=fix_of is not None)
                report = session.run(run_id)
            except NotApproved as error:
                write(f"Not run: {error}")
            except ValueError as error:
                write(f"The run could not start: {error}")
            else:
                write(f"Done. Report: {folder / 'report.json'} (render it with scripts/render_report.py {folder})")
                changed = (report.get("model") or {}).get("changed_since")
                if changed:  # another version than the one approved, or than the run before with no confirmed fix
                    write(f"Warning: {changed['warning']}")
                pending = explain(session, run_id, report, write)  # it may propose a fix
                if pending is not None:
                    show_proposal(pending, write)
            continue
        if not line:
            continue
        try:
            turn = session.send(line)
        except Exception as error:  # e.g. the LLM's API is unreachable: the chat goes on
            write(f"The agent could not answer: {error}")
            continue
        write(turn.text)
        if turn.proposal is not None:
            pending = turn.proposal
            show_proposal(pending, write)


if __name__ == "__main__":
    sys.exit(main())
