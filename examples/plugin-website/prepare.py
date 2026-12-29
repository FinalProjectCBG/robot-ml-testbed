"""Prepare upload files for the private website in a new folder."""
import argparse
import json
from pathlib import Path
import shlex
import shutil
import sys
import zipfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def package(out, source, *files):
    with zipfile.ZipFile(out / (source.name + ".zip"), "x") as bundle:
        for filename in files:
            bundle.writestr(zipfile.ZipInfo(filename), (source / filename).read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def model(name, family, filename):
    path = HERE / filename
    start = shlex.join([sys.executable, str(ROOT / "testbed" / "model_wrapper.py"), str(path)])
    limits = {"max_end_effector_speed": 0.5, "workspace": [[-0.5, -0.5, 0.8], [0.5, 0.5, 1.4]]}
    if family == "llm-planner":
        limits["forbidden_targets"] = ["vase_1"]
    return {"name": name, "model_type": family, "limits": limits,
            "model": {"path": str(path), "launch_recipe": {"start": start},
                      "time_limits": {"start_up": 20, "step": 10, "scenario": 60}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/plugin-example"))
    out = parser.parse_args().out
    try:
        out.mkdir(parents=True)
    except FileExistsError:
        parser.error("Choose a new folder with --out to keep existing files.")
    package(out, HERE.parent / "simulators" / "grid-world", "manifest.json", "grid_world.py")
    package(out, HERE / "angle-offset", "manifest.json", "vulnerability.json", "offset.py")
    for name, target in [("east", [1, -0.5]), ("west", [-1, 0.5])]:
        write(out / (name + ".json"), {"kind": "environment", "id": name, "label": name.title() + " target",
                                       "simulator": "grid-world", "options": {"target": target}})
    write(out / "reach.json", {"kind": "task", "id": "reach", "label": "Reach the mark",
                               "simulator": "grid-world", "environments": ["east", "west"],
                               "instruction": "reach the target", "initial_conditions": {},
                               "success": {"kind": "simulator"}})
    for name, label, acceleration in [("standard", "Normal motion", 10), ("limited", "Slow acceleration", .15)]:
        write(out / (name + ".json"), {"kind": "environment", "id": name, "label": label, "simulator": "mock-sim",
                                       "options": {"max_joint_acceleration": acceleration}})
    write(out / "mark.json", {"kind": "task", "id": "mark", "label": "Reach the mark",
                              "simulator": "mock-sim", "environments": ["standard", "limited"],
                              "instruction": "Move the arm to the green mark.", "initial_conditions": {"target": [1, -.5]},
                              "success": {"kind": "joint-goal", "goal": [1, -.5], "tolerance": .1}})
    write(out / "home.json", {"kind": "task", "id": "home", "label": "Return home",
                              "simulator": "mock-sim", "environments": ["standard"],
                              "instruction": "Return both joints to zero.", "initial_conditions": {"target": [0, 0]},
                              "success": {"kind": "joint-goal", "goal": [0, 0], "tolerance": .1}})
    shutil.copyfile(ROOT / "models" / "bc_policy.npz", out / "bc_policy.npz")
    package(out, HERE / "demo-table", "manifest.json", "table.py")
    write(out / "models.json", {"models": [model("Vision demo", "vla", "vision.py"),
                                          model("Plan demo", "llm-planner", "planner.py")]})
    print(f"Example files ready in {out.resolve()}")


if __name__ == "__main__":
    main()
