#!/bin/sh
cd "$(dirname "$0")" || exit 1
# A named plugin is uploaded to the remote job without the checkout or its virtual environment.
if [ -n "$ROBOT_TESTBED_CODE" ] && [ -n "$ROBOT_TESTBED_PLUGIN_FOLDER" ]; then
    venv="$HOME/.venv-mujoco"
else
    venv=../../.venv-mujoco
fi
if [ ! -x "$venv/bin/python" ]; then
    echo 'MuJoCo is missing. Run python3.12 -m venv .venv-mujoco && .venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt' >&2
    exit 1
fi
exec "$venv/bin/python" mujoco_arm.py "$@"
