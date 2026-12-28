#!/usr/bin/env bash
# Runs a command on a clean machine: a container of its own, which is gone with all it left once the
# command has ended.
#
#   in-container.sh [--root] [--unfenced] COMMAND [ARGUMENT...]
#
# With `--root` the command is root there, with every capability, and otherwise whoever runs this.
# With `--unfenced` it needs no `coganchor`, and none is asked what it can hold here.
#
# It is cargo's runner for the test executables, by `--config 'target."cfg(unix)".runner = "…"'`,
# and what pytest is run by. The checkout is where it is outside, as its path is compiled into them.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo="$(cd "$here/../../.." && pwd -P)"

as=() home=/home/tests checks=()
while [[ "${1:-}" == --* ]]; do
  case "$1" in
    --root) as=(--user 0 --cap-add ALL) home=/root ;;
    --unfenced) checks+=(--unfenced) ;;
    *) echo "in-container.sh: no option $1" >&2; exit 2 ;;
  esac
  shift
done

# Built once for each Dockerfile, user and C library that executables are built with here.
built_for=(--build-arg UID="$(id -u)" --build-arg GLIBC="$(getconf GNU_LIBC_VERSION | cut -d' ' -f2)")
image="hmz-coganchor-tests:$({ cat "$here/Dockerfile"; echo "${built_for[@]}"; } | sha256sum | cut -c1-16)"
if ! docker image inspect "$image" >/dev/null 2>&1; then
  docker build --quiet --tag "$image" "${built_for[@]}" - <"$here/Dockerfile" >&2
fi

# The checkout's virtualenv, and the uv and the Python it is of.
uv="$(readlink -f "$(command -v uv)")"
pythons="$(uv python dir --color never)"
python="$(readlink -f "$repo/.venv/bin/python" || true)"
if [[ "$python" != "$(readlink -f "$pythons")"/* ]]; then
  echo "in-container.sh: .venv is of '$python', which is not in a container: uv sync --managed-python" >&2
  exit 1
fi

# rustdoc makes the executable of the doc tests in the temporary directory of out here.
made=()
if [[ "${1:-}" == */rustdoctest*/* ]]; then
  made=(--volume "$(dirname "$1"):$(dirname "$1"):ro")
fi

# The homes that pytest's tests make are in a place of their own: Landlock refuses a fence that writes
# /tmp where one of them is in it.
env=(--env UV_NO_SYNC=1 --env UV_OFFLINE=1 --env HMZ_TEST_HOMES=/homes)
for name in CI GITHUB_ACTIONS FORCE_COLOR RUST_BACKTRACE PYTHONFAULTHANDLER PYTEST_ADDOPTS \
  PYTEST_XDIST_AUTO_NUM_WORKERS RUSTDOC_DOCTEST_BIN_PATH HMZ_LANDLOCK_TERMINALS \
  HMZ_BUBBLEWRAP_REQUIRED; do
  env+=(--env "$name")
done

# Of the kernel's fences docker takes away its own, which hold back what ours are made of: its
# seccomp and AppArmor profiles refuse namespaces and mounts, and what it masks in /proc has the kernel
# refuse a new one. /tmp and the home are on a disk, as on any machine, and not in the image.
#
# Its input is a pipe that this end holds both ends of, so it ends with this process alone, however
# that ends: by it clean-machine.sh knows that nobody waits any more. Killed, a docker client leaves its
# container running.
exec docker run --rm --init --interactive \
  --security-opt seccomp=unconfined \
  --security-opt apparmor=unconfined \
  --security-opt systempaths=unconfined \
  --shm-size 1g --ulimit "nofile=$(ulimit -Sn):$(ulimit -Hn)" \
  --volume "$repo:$repo" --workdir "$(pwd -P)" \
  --volume /tmp --volume /homes --volume "$home" \
  --volume "$uv:/usr/local/bin/uv:ro" --volume "$pythons:$pythons:ro" ${made[@]+"${made[@]}"} \
  "${env[@]}" ${as[@]+"${as[@]}"} \
  "$image" "$here/clean-machine.sh" ${checks[@]+"${checks[@]}"} -- "$@" <> <(:)
