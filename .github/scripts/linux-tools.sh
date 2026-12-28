#!/usr/bin/env bash
# Installs what the tasks of a runtime of `full-check.yml` want of Ubuntu: NEEDS_BWRAP, NEEDS_KERNELS
# and, where the kernels are not cached, BUILD_KERNELS are `true` or not.
set -euo pipefail

packages=()
if [[ "$NEEDS_BWRAP" == true ]]; then
  packages+=(bubblewrap ksh original-awk ripgrep scdoc tcsh zsh)
fi
if [[ "$NEEDS_KERNELS" == true ]]; then
  packages+=(busybox-static cpio file jq musl-tools qemu-system-x86)
  if [[ "$BUILD_KERNELS" == true ]]; then
    packages+=(bc bison build-essential curl flex libelf-dev libssl-dev make xz-utils)
  fi
fi
if ((${#packages[@]} > 0)); then
  sudo apt-get update -qq
  sudo apt-get install -y -qq --no-install-recommends "${packages[@]}"
fi
