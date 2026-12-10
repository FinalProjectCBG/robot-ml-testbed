# User decisions during round 2

## 2026-12-10 — B04 for approved commands (run_command / Fetch)
User: "Yes, wrap them".
Approved remote commands get a remote time limit using the same `_limited` wrapper as read-only looks (testbed/machines.py): `timeout -s KILL <n>` where available, else the Python watchdog.
Condition: the approval card must show the exact wrapped line that will run, so what the user approves is exactly what runs (ADR 0005 stays true). The approval digest covers the wrapped line.
The existing assertion `ran(remote) == ["sh -c 'module avail cuda 2>&1'"]` may be changed to the wrapped form; nothing else about it may be weakened.
Goes to the round-2 fixer as a must-fix.
