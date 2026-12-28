#!/bin/sh
# Preserve the launch recipe used by existing requests.
exec sh "$(dirname "$0")/mujoco/start.sh" "$@"
