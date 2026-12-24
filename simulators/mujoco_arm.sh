#!/bin/sh
# Locate the private Python environment even when a remote job starts in its run folder.
cd "$(dirname "$0")/.." || exit 1
if [ ! -x .venv-mujoco/bin/python ]; then
    echo 'MuJoCo is missing. Run python3.12 -m venv .venv-mujoco && .venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt' >&2
    exit 1
fi
exec .venv-mujoco/bin/python simulators/mujoco_arm.py "$@"
