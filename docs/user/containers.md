---
title: Heavy workload containers
description: Build preset Docker images for Blender, ComfyUI, and FFmpeg, configure GPU and CPU fallback machines, and check host resources before running workloads.
---

# Heavy workload containers

Heavy tools such as 3D renderers, diffusion servers, and video encoders benefit from dedicated
Docker environments with explicit CPU, memory, and GPU limits. This repository provides three
reproducible Dockerfiles and a read-only resource preflight script under
`examples/containers/`:

| Workload | Dockerfile | Default image tag | Image size (CPU) |
| --- | --- | --- | --- |
| Blender | `examples/containers/blender/Dockerfile` | `hmz-workload-blender:4.3.2` | `2.35GB` |
| ComfyUI | `examples/containers/comfyui/Dockerfile` | `hmz-workload-comfyui:cpu` | `4.97GB` |
| FFmpeg | `examples/containers/ffmpeg/Dockerfile` | `hmz-workload-ffmpeg:5.1` | `763MB` |

For general machine management, see [Machines: servers, containers and clusters](runtimes.md).
For selecting an environment on a chat or epic, see [Environments](environments.md).

## Container requirements

Every image that Humanize starts for a `docker` machine follows the same runtime contract:

- Provides `/bin/sh`, `sleep`, `mktemp`, and `find` with no blocking `ENTRYPOINT`.
- Runs commands as the host workspace owner (`UID:GID`) with `HOME=/tmp`. Caches and user
  config directories stay writable under `/tmp` rather than `/root`.
- Mounts the workspace at the same path on the daemon host and inside the container. Large
  assets and model weights stay outside the image and are mounted via `run_args`.
- Declares only `NVIDIA_DRIVER_CAPABILITIES` (never `NVIDIA_VISIBLE_DEVICES=all`), so GPU
  libraries are loaded only when a machine grants a GPU and CPU-only runs remain isolated.

All three preset Dockerfiles satisfy this contract.

## Check host resources

Before starting a GPU or memory-heavy container, run the read-only preflight script
`examples/containers/check-resources.sh`. It requires only POSIX `/bin/sh` and standard system
utilities, and works on Linux, WSL2, macOS, and inside containers.

```sh
./examples/containers/check-resources.sh --min-cpus 4 --min-memory-gib 8
```

Example output on a CPU-only Linux host (`linux/x86_64`):

```text
Host: linux/x86_64 | CPUs: 16 | Memory: 23.1 GiB (24817557504 bytes)
[OK  ] cpu: 16 logical CPUs (min 4)
[OK  ] memory: 23.1 GiB total, 18.5 GiB available (min 8.0 GiB)
[WARN] gpu: no usable NVIDIA GPU found (CPU-only mode)
```

Pass `--json` for machine-readable output (with exact byte counts for memory and VRAM):

```sh
./examples/containers/check-resources.sh --json
```

```json
{"ok":true,"host":{"os":"linux","arch":"x86_64","cpus":16,"memory_total_bytes":24817557504,"memory_available_bytes":19897118720},"gpu":{"status":"absent","cuda_visible_devices":null,"driver_version":null,"count":0,"devices":[]},"checks":[{"name":"cpu","status":"ok","detail":"16 logical CPUs (min 0)"},{"name":"memory","status":"ok","detail":"23.1 GiB total, 18.5 GiB available (min 0.0 GiB)"},{"name":"gpu","status":"warn","detail":"no usable NVIDIA GPU found (CPU-only mode)"}]}
```

Add `--check-docker` to inspect the Docker daemon as well. Docker Desktop registers an
`nvidia` OCI runtime shim even when the host has no NVIDIA GPU, so the script checks both
`nvidia-smi` and `nvidia.com/gpu` CDI devices to avoid false positives.

### Flags and exit codes

| Flag | Purpose |
| --- | --- |
| `--min-cpus N` | Require at least `N` logical CPUs. |
| `--min-memory-gib N`, `--min-memory-bytes N` | Require at least `N` GiB or `N` bytes total memory. |
| `--require-gpu` | Require at least 1 usable NVIDIA GPU (same as `--min-gpus 1`). |
| `--min-gpus N` | Require at least `N` usable NVIDIA GPUs. |
| `--min-gpu-memory-gib N`, `--min-gpu-memory-bytes N` | Require at least 1 GPU (implied when non-zero) and require each counted GPU to have at least `N` GiB or `N` bytes VRAM. |
| `--check-docker` | Inspect Docker daemon version, CPUs, memory, `nvidia` runtime, and `nvidia.com/gpu` CDI devices. |
| `--require-docker` | Same as `--check-docker`, and fail if the Docker daemon is unreachable. |
| `--json` | Emit one JSON object on stdout. |

Exit status is `0` when all required checks pass (missing GPUs are warnings unless GPU flags
require them), `1` when a required check fails, and `2` on invalid options or arguments.

When `CUDA_VISIBLE_DEVICES` is set, the script honors it: an empty value reports status
`masked` (exit `1` when GPUs are required), and comma-separated indices or `GPU-` UUID
prefixes filter the reported devices.

## Build the preset images

Build behind a proxy if needed by passing `--build-arg HTTP_PROXY=...` and
`--build-arg HTTPS_PROXY=...` at build time. Do not bake local proxy addresses into
Dockerfiles.

### Blender

`examples/containers/blender/Dockerfile` installs Blender `4.3.2` (verified by SHA256) on
`debian:bookworm-slim` with minimal headless rendering libraries and sets
`NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics` (for CUDA, OptiX, and headless EGL).
The official Linux tarball bundles both Cycles CPU and CUDA/OptiX kernels, so one image works
on CPU-only and NVIDIA GPU hosts. User config and scripts are redirected to `/tmp/blender`.

```sh
docker build -t hmz-workload-blender:4.3.2 examples/containers/blender
```

Smoke test as a non-root user with `HOME=/tmp`:

```sh
docker run --rm --user 1000:1000 -e HOME=/tmp hmz-workload-blender:4.3.2 \
  /bin/sh -c 'for t in sh sleep mktemp find blender; do command -v "$t" || exit 1; done; \
  blender --background --factory-startup --python-exit-code 1 \
  --engine CYCLES --render-output /tmp/smoke_ --render-format PNG \
  --python-expr "import bpy; s=bpy.context.scene; s.render.resolution_x=64; s.render.resolution_y=64; s.cycles.samples=1; s.cycles.use_denoising=False" \
  --render-frame 1 -- --cycles-device CPU && ls -lh /tmp/smoke_0001.png'
```

Output on CPU:

```text
Saved: '/tmp/smoke_0001.png'
Time: 00:00.25 (Saving: 00:00.15)
-rw-r--r-- 1 1000 1000 3.2K Dec 27 04:43 /tmp/smoke_0001.png
```

On an NVIDIA GPU host, pass `--gpus all` and select `--cycles-device CUDA` (or `OPTIX` for
hardware ray tracing on RTX GPUs).

### ComfyUI

`examples/containers/comfyui/Dockerfile` installs ComfyUI `v0.50.0` (pinned to commit
`908b255d84823bcd8449ce149bdd1ef3706a6490`) into `/opt/comfyui` with a world-readable virtual
environment at `/opt/venv` on `python:3.12-slim` and sets
`NVIDIA_DRIVER_CAPABILITIES=compute,utility`. Model weights are excluded; mount them via
`run_args`.

```sh
# CPU build (default)
docker build -t hmz-workload-comfyui:cpu examples/containers/comfyui

# NVIDIA CUDA build (driver >= 580)
docker build --build-arg PYTORCH_VARIANT=cu130 \
  -t hmz-workload-comfyui:cu130 examples/containers/comfyui
```

If your host runs an older CUDA 12.x driver (`< 580`), pass
`--build-arg PYTORCH_VARIANT=cu126` instead.

The Dockerfile pins installed `torch` and `torchvision` versions through a temporary
constraints file so installing ComfyUI's requirements does not swap a CPU wheel for a CUDA
wheel (or vice versa). Caches (`XDG_CACHE_HOME`, `TORCH_HOME`, `HF_HOME`) point under
`/tmp/.cache`.

Smoke test the CPU image with ComfyUI's built-in quick check as a non-root user:

```sh
docker run --rm --user 1000:1000 -e HOME=/tmp hmz-workload-comfyui:cpu \
  python /opt/comfyui/main.py --cpu \
  --base-directory /tmp/comfyui \
  --models-directory /opt/comfyui/models \
  --quick-test-for-ci
```

::: tip
Passing `--base-directory /tmp/comfyui` keeps user settings, temp files, and outputs writable
for non-root users, but it also moves ComfyUI's default model path to `/tmp/comfyui/models`.
Always pair it with `--models-directory /opt/comfyui/models` when bind-mounting weights at
`/opt/comfyui/models`. On the CPU image, pass `--cpu` so ComfyUI does not attempt to
initialize CUDA.
:::

### FFmpeg

`examples/containers/ffmpeg/Dockerfile` installs `ffmpeg` (`5.1.9-0+deb12u1`) on
`debian:bookworm-slim` and sets `NVIDIA_DRIVER_CAPABILITIES=compute,utility,video`. Because
Debian Bookworm's FFmpeg package already includes `cuda` in `-hwaccels` and the `h264_nvenc`
and `hevc_nvenc` encoders (loading host driver libraries dynamically), the same lightweight
image serves both CPU and NVIDIA GPU machines.

```sh
docker build -t hmz-workload-ffmpeg:5.1 examples/containers/ffmpeg
```

Smoke test as a non-root user:

```sh
docker run --rm --user 1000:1000 -e HOME=/tmp hmz-workload-ffmpeg:5.1 \
  /bin/sh -c 'ffmpeg -hide_banner -loglevel error -f lavfi \
  -i testsrc=duration=1:size=128x72:rate=15 -c:v libx264 -pix_fmt yuv420p -y /tmp/out.mp4 \
  && ls -lh /tmp/out.mp4'
```

Output on CPU:

```text
-rw-r--r-- 1 1000 1000 4.3K Dec 27 04:43 /tmp/out.mp4
```

On an NVIDIA GPU host with `--gpus all`, use `-c:v h264_nvenc` or `-c:v hevc_nvenc` without
adding any extra `NVIDIA_DRIVER_CAPABILITIES` flag.

## Configure Humanize machines

Save GPU machines with CPU fallbacks under `[machines.docker.<name>]` in
`~/.config/hmz/settings.toml`. Memory and GPU memory values are exact integers in bytes.

```toml
[machines.docker.blender-gpu]
endpoint = "local"
image = "hmz-workload-blender:4.3.2"
gpus = ["0"]
cpus = 8
memory = 17179869184             # 16 GiB in bytes
run_args = ["--shm-size=2g"]
workdir = "/srv/blender-work"
fallback = ["docker:blender-cpu"]
auto = false

[machines.docker.blender-cpu]
endpoint = "local"
image = "hmz-workload-blender:4.3.2"
cpus = 4
memory = 8589934592              # 8 GiB in bytes
workdir = "/srv/blender-work"

[machines.docker.comfyui-gpu]
endpoint = "local"
image = "hmz-workload-comfyui:cu130"
gpus = ["0"]
gpu_memory = 12884901888         # 12 GiB in bytes
cpus = 8
memory = 25769803776             # 24 GiB in bytes
run_args = [
  "--shm-size=4g",
  "--mount", "type=bind,source=/data/comfyui-models,target=/opt/comfyui/models,readonly",
]
workdir = "/srv/comfyui-work"
fallback = ["docker:comfyui-cpu"]

[machines.docker.comfyui-cpu]
endpoint = "local"
image = "hmz-workload-comfyui:cpu"
cpus = 4
memory = 17179869184             # 16 GiB in bytes
run_args = ["--shm-size=2g"]
workdir = "/srv/comfyui-work"

[machines.docker.ffmpeg-gpu]
endpoint = "local"
image = "hmz-workload-ffmpeg:5.1"
gpus = ["0"]
cpus = 4
memory = 8589934592              # 8 GiB in bytes
workdir = "/srv/media-work"
fallback = ["docker:ffmpeg-cpu"]

[machines.docker.ffmpeg-cpu]
endpoint = "local"
image = "hmz-workload-ffmpeg:5.1"
cpus = 4
memory = 4294967296              # 4 GiB in bytes
workdir = "/srv/media-work"
```

### Linux vs Windows WSL2 GPU settings

- **Linux with NVIDIA Container Toolkit:** If the daemon exposes `nvidia.com/gpu` CDI devices,
  setting `gpus = ["0"]` injects the device directly. If your daemon uses the legacy OCI
  runtime without CDI, add `runtime = "nvidia"` alongside `gpus = ["0"]`.
- **Windows with Docker Desktop (WSL2):** Do not force `runtime = "nvidia"`; setting
  `gpus = ["0"]` passes the GPU through with `--gpus`.

### Manage and check with `hmz machine`

Use `hmz machine` to register and inspect these entries without editing `settings.toml` by
hand:

```sh
hmz machine add docker blender-cpu \
  image=hmz-workload-blender:4.3.2 cpus=4 memory=8589934592 workdir=/srv/blender-work

hmz machine add docker blender-gpu \
  image=hmz-workload-blender:4.3.2 gpus=0 cpus=8 memory=17179869184 \
  run_args=--shm-size=2g fallback=docker:blender-cpu workdir=/srv/blender-work

hmz machine check docker blender-gpu --json
hmz chat start -e docker@blender-gpu/srv/blender-work "Render frame 1 with Cycles"
```

For multi-word `run_args` flags (such as `--mount type=bind,...`), repeat `run_args=` once
per word, for example `run_args=--mount` followed by
`run_args=type=bind,source=/data/models,target=/opt/comfyui/models,readonly`.

For flows, declare CPU, memory, GPU, and container image requirements on an environment role
(see [Environment roles](../builder/environments.md) and
[Machines and moving sessions](../builder/machines.md)) and pass
`-e ROLE=docker@blender-gpu/srv/blender-work` to `hmz run`. If the GPU machine cannot satisfy
the request, Humanize falls back to `docker:blender-cpu` in order. Fallbacks do not chain.

## Good to know

- When a `docker` machine uses `container` to attach to an already-running container, leave
  `image`, `runtime`, `run_args`, `name_prefix`, `cpus`, `memory`, `gpus`, `gpu_memory`, and
  `max_containers` unset.
- `run_args` entries appear before Humanize's own `--cpus`, `--memory`, `--device`, and
  `--gpus` flags on the `docker run` command line.
- Run `./examples/containers/check-resources.sh --require-gpu --min-gpus 1 --check-docker` on
  an NVIDIA host to verify driver access, VRAM, `CUDA_VISIBLE_DEVICES` filtering, and Docker
  GPU exposure before relying on a GPU machine entry.
