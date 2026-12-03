# Runtime image for the VLA type: SmolVLA through Hugging Face LeRobot, in LIBERO.
# LeRobot needs Python 3.12 and brings LIBERO itself (its "libero" extra installs hf-libero,
# Linux only), so this image does not build on docker/libero (Python 3.8).
# Linux with an NVIDIA GPU only: the runtime runs it with --gpus all, and MuJoCo renders
# headless through EGL. Runs have no network, so the SmolVLM2 backbone SmolVLA loads at
# start-up is downloaded here, at build time. The model checkpoint itself is mounted read-only
# from the request's model path; the repository is mounted at /testbed.
# Unverified until built on a lab machine: the LeRobot version pin, and that hf-libero imports
# as libero.libero (as the original LIBERO does).
FROM python:3.12-slim-bookworm
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential cmake libegl1 libgl1 libglib2.0-0 ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ARG LEROBOT_VERSION=0.7.1
RUN python -m pip install --no-cache-dir "lerobot[smolvla,libero]==${LEROBOT_VERSION}" "numpy>=1.24"
ENV HF_HOME=/opt/hf
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('HuggingFaceTB/SmolVLM2-500M-Instruct')"
ENV MUJOCO_GL=egl PYOPENGL_PLATFORM=egl HF_HUB_OFFLINE=1 PYTHONPATH=/testbed PYTHONDONTWRITEBYTECODE=1
# LIBERO may ask where its files live on first import; answer once here, so runs never wait on input.
RUN echo N | python -c "import libero.libero" || true
WORKDIR /testbed
