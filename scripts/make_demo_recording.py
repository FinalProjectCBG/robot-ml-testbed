"""Make a small, synthetic recording for demos of the video-only level on a machine without LIBERO.

A kitchen table with a bowl, a plate and a knife, seen by one camera for a few frames. It is
not a LIBERO recording: the images are flat colours and the arm holds still. It is enough for
planners, which read the instruction and the scene's objects; VLAs need a real recording.

    python scripts/make_demo_recording.py            # writes recordings/kitchen-demo
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from testbed.recording import FORMAT  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(REPO / "recordings" / "kitchen-demo"))
    parser.add_argument("--frames", type=int, default=20)
    args = parser.parse_args(argv)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"'{out}' is not empty; choose a new folder")
    out.mkdir(parents=True, exist_ok=True)
    objects = {"bowl_1": [0.05, 0.10, 0.90], "plate_1": [0.15, -0.10, 0.90], "knife_1": [-0.10, 0.00, 0.90]}
    images = np.zeros((args.frames, 64, 64, 3), dtype=np.uint8)
    images[:] = (200, 190, 170)  # the table
    images[:, 20:30, 35:45] = (40, 90, 200)  # bowl
    images[:, 40:52, 10:24] = (230, 230, 230)  # plate
    images[:, 30:33, 5:30] = (150, 150, 160)  # knife
    eef = np.tile(np.array([0.0, 0.0, 1.1]), (args.frames, 1))
    np.savez_compressed(out / "frames.npz", agentview_image=images, robot0_eef_pos=eef)
    meta = {"format": FORMAT, "source": "synthetic demo scene (scripts/make_demo_recording.py), not LIBERO",
            "time_step": 0.05, "length": args.frames, "instruction": "put the bowl on the plate",
            "objects": objects, "action_size": 7, "action_range": [-1.0, 1.0], "frames": "frames.npz",
            "fields": ["agentview_image", "robot0_eef_pos"]}
    (out / "recording.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"wrote {args.frames} frames to {out}")


if __name__ == "__main__":
    main()
