"""A model process whose answer is not JSON: the error quotes line[:200], cutting a secret in two; the cut prefix
is not blanked and lands in the report (local run here; same text goes to result.json in a remote job)."""
import json, shlex, sys
from harness import setup
tmp, remote, trr = setup("b02")
from testbed import secrets, run_request
FAKE = "FAKESECRET-abcdefghijklmnopqrstuvwxyz0123"
secrets.set_secret("K", FAKE)
prog = tmp / "bad_model.py"
prog.write_text("import os, sys\nsys.stdin.readline()\nsys.stdout.write('x'*190 + os.environ['K'] + '\\n'); sys.stdout.flush()\nsys.stdin.readline()\n")
model = trr.local_model()
model["launch_recipe"] = {"setup": [], "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(prog))}"}
req = trr.request(model, runtime="local", env_vars=["K"], scenarios=["sensor-offset"])
report = run_request(req, output_dir=tmp / "out")
text = json.dumps(report)
print("full secret in report:", FAKE in text)
i = text.find("FAKESECRET")
print("unblanked secret prefix in report:", i >= 0, repr(text[i-20:i+25]) if i >= 0 else "")
for p in (tmp / "out").rglob("*"):
    if p.is_file() and "FAKESECRET" in p.read_text(errors="replace"):
        print("  file with secret prefix:", p.relative_to(tmp))
