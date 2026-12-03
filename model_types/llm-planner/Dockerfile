# Runtime image for the LLM planner type: LIBERO (for the skill executor's scenes), the
# Anthropic SDK (for API planners), and PyTorch with transformers (for local open-weights
# planners such as Qwen2.5-7B-Instruct, whose folder sits under models/ in the mounted repository). Linux with an NVIDIA GPU only: MuJoCo renders headless
# through EGL, and the runtime runs it with --gpus all. Unlike other types, its runs need the
# network, to reach the planner's API; the key arrives as an environment variable from the
# testbed's secrets file, never through this image. The repository is mounted at /testbed.
# Unverified until built on a lab machine: that hf-libero (the LIBERO packaging LeRobot uses)
# installs on its own and imports as libero.libero.
FROM python:3.12-slim-bookworm
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential cmake libegl1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir "hf-libero>=0.1.5,<0.2.0" "anthropic" "numpy>=1.24" \
        torch transformers accelerate bitsandbytes
ENV MUJOCO_GL=egl PYOPENGL_PLATFORM=egl PYTHONPATH=/testbed PYTHONDONTWRITEBYTECODE=1
# LIBERO may ask where its files live on first import; answer once here, so runs never wait on input.
RUN echo N | python -c "import libero.libero" || true
WORKDIR /testbed
