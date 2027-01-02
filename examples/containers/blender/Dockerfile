# Headless Blender container environment for Humanize (`[machines.docker.*]`).
#
# Satisfies the Humanize Docker/coganchor runtime contract:
# - Provides /bin/sh, sleep, mktemp, and find with no blocking ENTRYPOINT.
# - Supports running as an arbitrary non-root UID:GID with HOME=/tmp.
# - Bundles Cycles CPU and CUDA/OptiX kernels in the official Linux build; pass
#   GPU access via Humanize `gpus = ["0"]` (and `runtime = "nvidia"` on Linux
#   when needed).
#
# Build:
#   docker build -t hmz-workload-blender:4.3.2 examples/containers/blender

FROM debian:bookworm-slim

ARG BLENDER_VERSION=4.3.2
ARG BLENDER_SHA256=4da1c956673c0485e63054e563ee69198cc8f80d8157dd7592dffc8a6a5592e6
ARG BLENDER_BASE_URL=https://download.blender.org/release

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/tmp \
    BLENDER_USER_CONFIG=/tmp/blender/config \
    BLENDER_USER_SCRIPTS=/tmp/blender/scripts \
    BLENDER_USER_EXTENSIONS=/tmp/blender/extensions \
    PATH="/opt/blender:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        coreutils \
        curl \
        findutils \
        libegl1 \
        libfontconfig1 \
        libfreetype6 \
        libgl1 \
        libgomp1 \
        libice6 \
        libsm6 \
        libx11-6 \
        libxfixes3 \
        libxi6 \
        libxkbcommon0 \
        libxrender1 \
        libxxf86vm1 \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

RUN BLENDER_MINOR="${BLENDER_VERSION%.*}" \
    && ARCHIVE="blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
    && curl -fsSL "${BLENDER_BASE_URL}/Blender${BLENDER_MINOR}/${ARCHIVE}" -o "/tmp/${ARCHIVE}" \
    && echo "${BLENDER_SHA256}  /tmp/${ARCHIVE}" | sha256sum -c - \
    && mkdir -p /opt/blender \
    && tar -xJf "/tmp/${ARCHIVE}" -C /opt/blender --strip-components=1 \
    && rm -f "/tmp/${ARCHIVE}" \
    && ln -s /opt/blender/blender /usr/local/bin/blender \
    && chmod -R a+rX /opt/blender \
    && command -v sh sleep mktemp find blender

ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics

CMD ["blender", "--background", "--version"]
