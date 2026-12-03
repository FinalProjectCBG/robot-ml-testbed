# Runtime image for LIBERO (testbed/libero_env.py). LIBERO's pinned dependencies live here,
# apart from the testbed's core environment: Python 3.8, its requirements.txt (numpy 1.22.4,
# robosuite 1.4.0, ...) and torch 1.11 with CUDA 11.3, as its README installs them.
# Linux with an NVIDIA GPU only: MuJoCo renders headless through EGL, so containers run with
# --gpus all (the libero runtime settings ask for it). Built on the lab machine by the Docker
# runtime, or by the SSH runtime with "docker": true. The repository is mounted at /testbed.
FROM nvidia/cuda:11.3.1-cudnn8-runtime-ubuntu20.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3.8 python3.8-dev python3-pip git libegl1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3.8 /usr/bin/python
# Open item: pin LIBERO_REF to the commit verified on the lab machine.
ARG LIBERO_REF=master
RUN git clone https://github.com/Lifelong-Robot-Learning/LIBERO.git /opt/LIBERO \
    && cd /opt/LIBERO && git checkout "$LIBERO_REF" \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip install --no-cache-dir torch==1.11.0+cu113 torchvision==0.12.0+cu113 torchaudio==0.11.0 \
        --extra-index-url https://download.pytorch.org/whl/cu113 \
    && python -m pip install --no-cache-dir -e .
ENV MUJOCO_GL=egl PYOPENGL_PLATFORM=egl PYTHONPATH=/testbed PYTHONDONTWRITEBYTECODE=1
# LIBERO asks where its files live on first import; answer once here, so runs never wait on input.
RUN echo N | python -c "import libero.libero" || true
WORKDIR /testbed
