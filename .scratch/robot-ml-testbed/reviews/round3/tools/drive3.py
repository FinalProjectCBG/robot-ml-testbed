"""Round 3 mutation driver. Usage: drive3.py WORKTREE OUT.jsonl [ids...]
Plants one mutation at a time in WORKTREE (a scratch git worktree), runs its related test files with -n auto,
restores. A failing test is re-run ALONE (mutation still planted) to confirm; CAUGHT only if it fails alone too."""
import json, os, re, runpy, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
PY = "/Users/shshalom/Library/Application Support/Claude/scratch-workspaces/186acc51-baf9-4150-a5c6-2b1607ba2965/ae6cdefa-a29d-44f9-af49-72d85aede8c8/scratch-2026-11-24-abe7ac/.venv/bin/python"
ENV = dict(os.environ, DOCKER_HOST="unix:///nonexistent/docker.sock")
repo, out = Path(sys.argv[1]), Path(sys.argv[2])
want = set(sys.argv[3:])
done = {json.loads(l)["id"] for l in out.read_text().splitlines() if l.strip()} if out.exists() else set()
muts = runpy.run_path(str(HERE / "mutations3.py"))["MUTATIONS"]
BASE = ["-q", "-p", "no:cacheprovider", "--deselect",
        "tests/test_ssh_runtime.py::test_with_docker_on_the_remote_machine_the_report_matches_a_local_run",
        # flaky on unmutated code under load (fails alone 2 of 5); mutations it alone would catch are checked apart
        "--deselect", "tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit"]

def pytest(args, timeout):
    return subprocess.run([PY, "-m", "pytest", *BASE, *args], cwd=repo, env=ENV, capture_output=True, text=True, timeout=timeout)

for m in muts:
    if (want and m["id"] not in want) or m["id"] in done:
        continue
    subprocess.run(["git", "-C", str(repo), "checkout", "--", "."], check=True)
    path = repo / "testbed" / m["file"]
    original = path.read_text()
    line = original[:original.index(m["old"])].count("\n") + 1
    path.write_text(original.replace(m["old"], m["new"]))
    t = time.time()
    failed, confirmed, status, summary = [], [], None, ""
    try:
        r = pytest(["-n", os.environ.get("XDIST_N", "4"), "-rfE", *(["tests"] if os.environ.get("FULL") else ["tests/" + f for f in m["tests"]])], m.get("timeout", 1500 if os.environ.get("FULL") else 600))
        lines = r.stdout.strip().splitlines()
        summary = lines[-1] if lines else ""
        failed = sorted({re.split(r"\s+-\s+", l.split(" ", 1)[1])[0] for l in lines if l.startswith(("FAILED ", "ERROR "))})
        if r.returncode == 0:
            status = "missed"
        elif not failed:
            status = "caught"; confirmed = ["(collection/exit %d) " % r.returncode + summary]
        else:
            for node in failed[:3]:
                a = pytest([node], 300)
                if a.returncode != 0:
                    confirmed.append(node)
                    break
            status = "caught" if confirmed else "flaky-catch"
    except subprocess.TimeoutExpired:
        status, summary = "caught-by-hang", "timeout"
    finally:
        path.write_text(original)
    rec = dict(id=m["id"], file=f"testbed/{m['file']}:{line}", mutation=f"{m['old'][:160]!r} -> {m['new'][:160]!r}",
               desc=m["desc"], replant=bool(m.get("replant")), status=status, catching_test=confirmed[:1],
               failed_in_run=failed[:8], summary=summary, secs=round(time.time() - t))
    print(json.dumps({k: rec[k] for k in ("id", "status", "catching_test", "summary", "secs")}), flush=True)
    with out.open("a") as f:
        f.write(json.dumps(rec) + "\n")
subprocess.run(["git", "-C", str(repo), "checkout", "--", "."], check=True)
