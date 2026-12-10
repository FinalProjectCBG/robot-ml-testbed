"""Plant one mutation at a time in the scratch copy, run the named tests, restore. Usage: mutate.py mutations.py out.jsonl [ids...]"""
import json, subprocess, sys, time, runpy
from pathlib import Path
W = Path(__file__).resolve().parents[1]
import os
REPO = Path(os.environ.get("MUT_REPO", W / "scratch" / "repo"))
PY = "/Users/shshalom/Library/Application Support/Claude/scratch-workspaces/186acc51-baf9-4150-a5c6-2b1607ba2965/ae6cdefa-a29d-44f9-af49-72d85aede8c8/scratch-2026-11-24-abe7ac/.venv/bin/python"
muts = runpy.run_path(sys.argv[1])["MUTATIONS"]
out = Path(sys.argv[2])
only = set(sys.argv[3:])
for m in muts:
    if only and m["id"] not in only:
        continue
    path = REPO / "testbed" / m["file"]
    original = path.read_text()
    n = original.count(m["old"])
    if n != 1:
        rec = dict(id=m["id"], file=m["file"], status=f"BAD-PATTERN (found {n})")
        print(rec, flush=True); out.open("a").write(json.dumps(rec) + "\n"); continue
    line = original[:original.index(m["old"])].count("\n") + 1
    path.write_text(original.replace(m["old"], m["new"]))
    t = time.time()
    cmd = [PY, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider",
           "--deselect", "tests/test_ssh_runtime.py::test_with_docker_on_the_remote_machine_the_report_matches_a_local_run", *([] if os.environ.get("KEEP_FLAKY") else ["--deselect", "tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit"]),
           *["tests/" + f for f in m["tests"]]]
    try:
        done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=m.get("timeout", 300))
        tail = done.stdout.strip().splitlines()
        failed = [l for l in tail if l.startswith("FAILED") or l.startswith("ERROR")]
        status = "CAUGHT" if done.returncode != 0 else "MISSED"
        summary = tail[-1] if tail else ""
    except subprocess.TimeoutExpired:
        status, failed, summary = "CAUGHT-BY-HANG", [], "timeout"
    finally:
        path.write_text(original)
    rec = dict(id=m["id"], file=m["file"], line=line, desc=m["desc"], status=status, summary=summary,
               failed=failed[:3], secs=round(time.time() - t))
    print(json.dumps(rec), flush=True)
    out.open("a").write(json.dumps(rec) + "\n")
