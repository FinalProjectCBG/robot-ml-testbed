# The chat agent runs read-only tools freely and other shell commands only with a command approval

Extends ADR 0004. On a remote machine the chat agent has two kinds of power:
- **Read-only tools** (list, find, inspect a model, the machine survey). These run without asking, but only inside the model locations and output folders the user has chosen.
- **Shell commands.** Any other command runs only after the user approves its exact text in a command approval, for that one remote machine. One approval runs it once.

A command approval never starts a run; only the approval gate does.

We considered two alternatives:
- **Read-only tools alone** were too weak. Real clusters differ (modules, conda, container tools, odd paths), and the user wanted the agent to work like Claude Code over SSH.
- **An open shell** was too risky. The agent reads text from the cluster that can carry prompt injection, and the cluster is shared with other people.

The cost is more approval cards for the user, and a command they approve can still do anything their account can (for example submit a job the testbed doesn't track). The card states the machine, the exact command and the agent's reason, warns when the command touches anything outside the user's folders, and keeps command output marked as untrusted data with secrets blanked.

An approved command runs inside the same remote time limit as the read-only looks, and the approval covers that exact wrapped line. The card always shows the agent's exact command and the time limit, and shows the wrapped line behind "Show exactly what runs", before and after the command runs. We first kept the wrapped line always visible, and dropped that because it made every card long while adding only the testbed's own text; the cost is that a user can approve without having opened it.
