# Headless ComfyUI container environment for Humanize (`[machines.docker.*]`).
#
# Satisfies the Humanize Docker/coganchor runtime contract:
# - Provides /bin/sh, sleep, mktemp, and find with no blocking ENTRYPOINT.
# - Installs ComfyUI and its virtual environment world-readable under /opt so
#   any non-root UID:GID with HOME=/tmp can import and execute it.
# - Keeps model weights out of the image; bind-mount them with `run_args` and
#   pass `--base-directory /tmp/comfyui --models-directory /opt/comfyui/models`.
#
# Build (CPU default):
#   docker build -t hmz-workload-comfyui:cpu examples/containers/comfyui
#
# Build (NVIDIA CUDA; driver >= 580 uses cu130, older CUDA 12 drivers use cu126):
#   docker build --build-arg PYTORCH_VARIANT=cu130 \
#     -t hmz-workload-comfyui:cu130 examples/containers/comfyui

FROM python:3.12-slim

ARG COMFYUI_COMMIT=908b255d84823bcd8449ce149bdd1ef3706a6490
ARG PYTORCH_VARIANT=cpu

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    TORCH_HOME=/tmp/.cache/torch \
    HF_HOME=/tmp/.cache/huggingface \
    PIP_CACHE_DIR=/tmp/.cache/pip \
    COMFYUI_DIR=/opt/comfyui \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        coreutils \
        curl \
        findutils \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv \
    && pip install --upgrade pip \
    && pip install --index-url "https://download.pytorch.org/whl/${PYTORCH_VARIANT}" \
        torch torchvision \
    && python -c "import torch, torchvision; open('/tmp/torch-constraints.txt', 'w').write(f'torch=={torch.__version__}\ntorchvision=={torchvision.__version__}\n')" \
    && mkdir -p /opt/comfyui \
    && curl -fsSL "https://github.com/Comfy-Org/ComfyUI/archive/${COMFYUI_COMMIT}.tar.gz" \
        -o /tmp/comfyui.tar.gz \
    && tar -xzf /tmp/comfyui.tar.gz -C /opt/comfyui --strip-components=1 \
    && rm -f /tmp/comfyui.tar.gz \
    && pip install -c /tmp/torch-constraints.txt \
        --extra-index-url "https://download.pytorch.org/whl/${PYTORCH_VARIANT}" \
        -r /opt/comfyui/requirements.txt \
    && rm -f /tmp/torch-constraints.txt \
    && chmod -R a+rX /opt/venv /opt/comfyui \
    && command -v sh sleep mktemp find python

ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility

CMD ["python", "/opt/comfyui/main.py", "--help"]
