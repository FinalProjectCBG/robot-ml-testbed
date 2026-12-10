"""Command approval output: a secret straddling the byte cut leaks its first part (multibyte and shrink cases).
The remote file ~/out-*.txt stands for any file on the cluster that holds a token."""
import sys
from harness import setup
tmp, remote, trr = setup("b01")
from testbed import secrets, commands
from testbed.machines import load_machines
FAKE = "FAKESECRET-abcdefghijklmnopqrstuvwxyz0123"  # 41 chars, made up
secrets.set_secret("K", FAKE)
(remote.home / "out-multibyte.txt").write_text("é" * 10010 + FAKE + "\n")
(remote.home / "out-shrink.txt").write_text(FAKE * 475 + "a" * (20030 - 475 * len(FAKE)) + FAKE + "\n")
machines = load_machines({"machines": [{"name": "lab", "host": "lab", "python": sys.executable}]})
appr = commands.CommandApprovals(machines)
for label in ("multibyte", "shrink"):
    p = appr.propose("lab", f"cat ~/out-{label}.txt", "test")
    appr.take(p.id, p.digest)
    res = commands.run(p, machines["lab"])
    out = res["output"]
    print(f"{label}: output chars={len(out)} truncated={res['truncated']} last 25 chars={out[-25:]!r}")
