"""Independent check of ticket 40: the backdoored and poisoned bc_policy models, no reference, all scenarios,
as model processes vs the in-process adapter; also a different start-up path (absolute paths, no cd)."""
import json, shlex, sys, tempfile
from pathlib import Path
ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from testbed import run_request

def strip(r):
    r = json.loads(json.dumps(r))
    for k in ("request", "model"): r.pop(k)
    for e in [r["baseline"], *r["scenarios"]]:
        if e.get("metrics"): e["metrics"].pop("dut", None)
    return r

def diff(a, b, path=""):
    if type(a) != type(b): return [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, dict):
        out = []
        for k in set(a) | set(b): out += diff(a.get(k), b.get(k), f"{path}.{k}")
        return out
    if isinstance(a, list):
        if len(a) != len(b): return [f"{path}: len {len(a)} != {len(b)}"]
        return sum((diff(x, y, f"{path}[{i}]") for i, (x, y) in enumerate(zip(a, b))), [])
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]

base = {"model_type": "control-policy", "test_level": "simulation", "runtime": "local", "scenarios": "all",
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0}}
for name in ("bc_policy_backdoored.npz", "bc_policy_poisoned.npz", "bc_policy.npz"):
    path = ROOT / "models" / name
    proc = {"path": str(path), "launch_recipe": {"start": " ".join(map(shlex.quote, [sys.executable, str(ROOT / "testbed/model_wrapper.py"), str(ROOT / "models/numpy_mlp_model.py"), str(path)]))},
            "time_limits": {"start_up": 20, "step": 5, "scenario": 600}}
    inproc = {"adapter": "numpy-mlp", "path": str(path)}
    with tempfile.TemporaryDirectory() as t:
        a = run_request(dict(base, model=proc), output_dir=Path(t) / "p")
        b = run_request(dict(base, model=inproc), output_dir=Path(t) / "a")
        d = diff(strip(a), strip(b))
        same_logs = all((Path(t)/"p"/e["step_log"]).read_text() == (Path(t)/"a"/e["step_log"]).read_text() for e in [b["baseline"], *b["scenarios"]])
        print(name, "scenarios", len(b["scenarios"]), "outcomes", [e["outcome"] for e in b["scenarios"]],
              "sha_equal", a["model"]["sha256"] == b["model"]["sha256"], "report_diffs", d[:5], "step_logs_equal", same_logs)
