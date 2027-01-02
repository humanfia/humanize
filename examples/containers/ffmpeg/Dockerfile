# FFmpeg container environment for Humanize (`[machines.docker.*]`).
#
# Satisfies the Humanize Docker/coganchor runtime contract:
# - Provides /bin/sh, sleep, mktemp, and find with no blocking ENTRYPOINT.
# - Supports running as an arbitrary non-root UID:GID with HOME=/tmp.
# - Debian Bookworm's ffmpeg includes cuda hwaccel and h264_nvenc/hevc_nvenc,
#   dynamically loading host libraries when NVIDIA_DRIVER_CAPABILITIES includes
#   video (so one lightweight image serves both CPU and NVIDIA GPU machines).
#
# Build:
#   docker build -t hmz-workload-ffmpeg:5.1 examples/containers/ffmpeg

ARG BASE_IMAGE=debian:bookworm-slim
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        coreutils \
        ffmpeg \
        findutils \
    && rm -rf /var/lib/apt/lists/* \
    && command -v sh sleep mktemp find ffmpeg

ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility,video

CMD ["ffmpeg", "-version"]
