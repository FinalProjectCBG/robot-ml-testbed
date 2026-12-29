# Offline packaging on a trusted Linux worker from its approved, preloaded base.
# The base provides GNU coreutils, python3, numpy and any additional offline adapters.
ARG LOCAL_BASE
FROM ${LOCAL_BASE}
WORKDIR /opt/testbed
COPY testbed/*.py testbed/
COPY model_types/control-policy/manifest.json model_types/control-policy/
COPY model_types/llm-planner/manifest.json model_types/llm-planner/adapters.py model_types/llm-planner/Dockerfile* model_types/llm-planner/
COPY model_types/vla/manifest.json model_types/vla/adapters.py model_types/vla/judgments.py model_types/vla/Dockerfile model_types/vla/
COPY simulators/mujoco/manifest.json simulators/mujoco/mujoco_arm.py simulators/mujoco/*.xml simulators/mujoco/start.sh simulators/mujoco/
COPY models/bc_policy.npz models/
COPY examples/plugin-website/vision.py examples/plugin-website/planner.py examples/plugin-website/
COPY examples/plugin-website/demo-table/*.py examples/plugin-website/demo-table/manifest.json examples/plugin-website/demo-table/
RUN mkdir -p .venv-mujoco/bin && ln -s "$(command -v python3)" .venv-mujoco/bin/python
USER 65534:65534
