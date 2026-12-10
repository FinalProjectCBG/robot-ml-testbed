"""Run mutations over 4 worktrees in parallel; stop starting new ones after BUDGET seconds; never record a run cut by the budget.
Usage: drive.py mutations.py budget_seconds [ids...]   (ids default: all not yet in results_final.jsonl or the earlier results)"""
import json, subprocess, sys, time, runpy, threading, glob, os
from pathlib import Path
W = Path("/private/tmp/claude-501/-Users-shshalom-Library-Application-Support-Claude-scratch-workspaces-186acc51-baf9-4150-a5c6-2b1607ba2965-ae6cdefa-a29d-44f9-af49-72d85aede8c8-scratch-2026-11-24-abe7ac/61f5b1fe-c5b0-4af1-a6bc-48a0e6ad7888/scratchpad/impl_work/remote-machines/round2")
PY = "/Users/shshalom/Library/Application Support/Claude/scratch-workspaces/186acc51-baf9-4150-a5c6-2b1607ba2965/ae6cdefa-a29d-44f9-af49-72d85aede8c8/scratch-2026-11-24-abe7ac/.venv/bin/python"
OUT = Path(os.environ.get("OUT", W / "results_final.jsonl"))
muts = runpy.run_path(sys.argv[1])["MUTATIONS"]
budget = float(sys.argv[2]); start = time.time()
done = set()
for f in [OUT, *map(Path, glob.glob(str(W / "results[0-3].jsonl"))), *map(Path, glob.glob(str(W / "tools/x/res*.jsonl")))]:
    if f.exists():
        done |= {json.loads(l)["id"] for l in f.read_text().splitlines() if l.strip()}
want = sys.argv[3:]
queue = [m for m in muts if (m["id"] in want if want else m["id"] not in done)]
lock = threading.Lock()
print(f"queue {len(queue)}", flush=True)
def worker(repo):
    while True:
        with lock:
            if not queue or time.time() - start > max(budget * 0.55, budget - 430): return
            m = queue.pop(0)
        subprocess.run(["git", "-C", str(repo), "checkout", "--", "."], check=True)
        subprocess.run(["git", "-C", str(repo), "clean", "-fdq"], check=True)
        path = repo / "testbed" / m["file"]
        original = path.read_text()
        n = original.count(m["old"])
        if n != 1:
            rec = dict(id=m["id"], file=m["file"], status=f"BAD-PATTERN (found {n})")
        else:
            line = original[:original.index(m["old"])].count("\n") + 1
            path.write_text(original.replace(m["old"], m["new"]))
            t = time.time()
            cmd = [PY, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider",
                   "--deselect", "tests/test_ssh_runtime.py::test_with_docker_on_the_remote_machine_the_report_matches_a_local_run",
                   "--deselect", "tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit",
                   *["tests/" + f for f in m["tests"]]]
            left = budget - (time.time() - start)
            lim = m.get("timeout", 420)
            try:
                done_ = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=min(lim, left))
                tail = done_.stdout.strip().splitlines()
                failed = [l for l in tail if l.startswith("FAILED") or l.startswith("ERROR")]
                status = "CAUGHT" if done_.returncode != 0 else "MISSED"
                summary = tail[-1] if tail else ""
            except subprocess.TimeoutExpired:
                if left < lim:
                    path.write_text(original); print(json.dumps(dict(id=m["id"], status="CUT-BY-BUDGET (not recorded)")), flush=True); return
                status, failed, summary = "CAUGHT-BY-HANG", [], "timeout"
            finally:
                path.write_text(original)
            rec = dict(id=m["id"], file=m["file"], line=line, desc=m["desc"], status=status, summary=summary,
                       failed=failed[:3], secs=round(time.time() - t), old=m["old"], new=m["new"])
        with lock:
            print(json.dumps({k: rec.get(k) for k in ("id", "status", "summary", "failed")}), flush=True)
            OUT.open("a").write(json.dumps(rec) + "\n")
ts = [threading.Thread(target=worker, args=(W / "scratch" / r,)) for r in ("repo", "repoB", "repoC", "repoD", "repoE", "repoF", "repoG")]
[t.start() for t in ts]; [t.join() for t in ts]
print("left in queue", len(queue), [m["id"] for m in queue])
