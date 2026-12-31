#!/usr/bin/env bash
# Shared atomic CI task runner for both `pr-check.yml` and `full-check.yml`.
#
# Usage:
#   .github/scripts/ci-run-task.sh run <task>
#   .github/scripts/ci-run-task.sh report --runtime <id> --os <os> --out <json> [--at-once <1-9>]
#     [--alone <number>] [--within <seconds>] <task>...
#
# In `run` mode, executes one atomic task and exits with its exit code.
# In `report` mode, executes every task WITHOUT stopping on failure (`set +e`),
# emits a structured JSON report at `--out`, and exits non-zero only after every task finishes
# if at least one task failed. With `--at-once` above 1 so many run at a time, but for the first
# `--alone` of them, which run before the rest, one after another. With `--within` whatever runs once that is over is ended, with what it
# had said in the report: the job's own limit would keep nothing of it.

set -euo pipefail

export FORCE_COLOR="${FORCE_COLOR:-1}"
export PYTHONFAULTHANDLER="${PYTHONFAULTHANDLER:-1}"

REDOCLY_VERSION="${REDOCLY:-2.82.0}"
ASYNCAPI_VERSION="${ASYNCAPI:-6.3.1}"

pytest_workers() {
  local cpus
  cpus="$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null || echo 2)"
  # Beside other tasks, whose processes fill the machine too, no more than keep it busy.
  if ((${CI_AT_ONCE:-1} > 1)); then
    echo $((cpus + 1))
  else
    echo $((2 * cpus))
  fi
}

# Restores stashed static musl debug binaries on Linux after any native cargo test overwrites them.
# Replaces via a sibling temp file + `mv -f` so an executing test child (e.g. an idle shared_cog
# controller) never causes in-place `cp` to fail with ETXTBSY ("Text file busy").
restore_musl_debug_bins() {
  local stash="${RUNNER_TEMP:-/tmp}/musl-debug-bins"
  if [[ "$(uname -s)" == Linux && -x "$stash/coganchor" && -x "$stash/hmz-connector" && -x "$stash/hmz-daemon" ]]; then
    mkdir -p target/debug
    local bin tmp
    for bin in coganchor hmz-connector hmz-daemon; do
      tmp="$(mktemp "target/debug/.${bin}.XXXXXX")"
      install -m 0755 "$stash/$bin" "$tmp"
      mv -f "$tmp" "target/debug/$bin"
    done
  fi
}

# Runs a command for so many seconds at most, and says which test it hung in.
limited() {
  python3 "$PWD/.github/scripts/limited.py" "$@"
}

ensure_linux_userns_open() {
  if [[ "$(uname -s)" == Linux ]]; then
    sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 >/dev/null 2>&1 || true
  fi
}

task_static() {
  _STATIC_DIST_DIR="$(mktemp -d "${RUNNER_TEMP:-/tmp}/hmz-dist.XXXXXX")"
  cleanup_static() {
    trap - EXIT
    rm -rf "${_STATIC_DIST_DIR:-}"
  }
  trap cleanup_static EXIT

  uv run --frozen --all-extras pre-commit run --all-files --show-diff-on-failure

  if ! command -v scdoc >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y -qq --no-install-recommends scdoc
  fi
  for page in protocol/*/*.1.scd; do
    scdoc < "$page" > /dev/null
  done
  for unit in protocol/*/; do
    python3 .agents/skills/protocol-coding/scripts/protocol_validate.py "$unit" --strict-warnings
  done
  npx --yes "@redocly/cli@${REDOCLY_VERSION}" lint protocol/web/openapi.yaml
  for doc in protocol/*/asyncapi.yaml; do
    npx --yes "@asyncapi/cli@${ASYNCAPI_VERSION}" validate "$doc"
  done

  for pkg in hmz hmz-flowrt hmz-drivers hmz-sdk hmz-web; do
    uv build --package "$pkg" --no-sources --out-dir "$_STATIC_DIST_DIR"
  done

  local listed
  listed="$(unzip -Z1 "$_STATIC_DIST_DIR"/hmz_web-*.whl)"
  for file in index.html vendor/codemirror.js i18n/en.json; do
    grep -qx "hmz/web/static/$file" <<< "$listed"
  done

  grep -qx "hmz/harnessdrivers/builtin/claude/hmz.toml" < <(unzip -Z1 "$_STATIC_DIST_DIR"/hmz_drivers-*.whl)

  uvx twine@7.0.0 check --strict "$_STATIC_DIST_DIR"/*

  # Last: an advisory may fail this for nights, and is to hide nothing of what is above.
  .github/scripts/dependencies.sh
}

task_docs() {
  (
    cd docs
    pnpm install --frozen-lockfile
    pnpm check:pictures
    pnpm check:words
    pnpm build
    pnpm check:anchors
    pnpm exec playwright install --with-deps chromium
    pnpm check:phone
  )
}

task_pkg_python() {
  local pkg="$1"
  local run_unit="${RUN_UNIT:-true}"
  local run_int="${RUN_INT:-true}"
  export PYTEST_XDIST_AUTO_NUM_WORKERS
  PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"

  if [[ "$run_unit" == true && -d "packages/$pkg/tests/unit" ]]; then
    uv run --frozen --all-extras pytest "packages/$pkg/tests/unit" --durations=10
  fi
  if [[ "$run_int" == true && -d "packages/$pkg/tests/integration" ]]; then
    uv run --frozen --all-extras pytest "packages/$pkg/tests/integration" \
      --durations=25 --timeout-method=thread -o faulthandler_timeout=240
  fi
}

task_pkg_web() {
  local run_unit="${RUN_UNIT:-true}"
  local run_js="${RUN_JS:-true}"
  local run_vendor="${RUN_VENDOR:-true}"

  if [[ "$run_unit" == true ]]; then
    export PYTEST_XDIST_AUTO_NUM_WORKERS
    PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"
    uv run --frozen --all-extras pytest packages/hmz-web/tests/unit --durations=10
  fi

  if [[ "$run_js" == true ]]; then
    node --test 'packages/hmz-web/tests/*.test.mjs'
  fi

  if [[ "$run_vendor" == true ]]; then
    (
      cd packages/hmz-web
      pnpm install --frozen-lockfile
      pnpm build
      git add --intent-to-add src/hmz/web/static/vendor src/hmz/web/static/hmz-sdk
      git diff --exit-code --stat src/hmz/web/static/vendor src/hmz/web/static/hmz-sdk \
        || { echo "::error::vendor/ or hmz-sdk/ of packages/hmz-web/src/hmz/web/static is not what packages/hmz-web/vendor builds: run pnpm install --frozen-lockfile && pnpm build in packages/hmz-web/, and commit what it wrote."; exit 1; }
    )
  fi
}

task_pkg_sdk_javascript() {
  node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'
}

task_pkg_connector() {
  _CONNECTOR_ORIG_USERNS="$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || true)"

  restore_connector_env() {
    trap - EXIT
    if [[ -n "${_CONNECTOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_CONNECTOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    restore_musl_debug_bins
  }
  trap restore_connector_env EXIT

  cargo fmt --check -p hmz-connector
  cargo clippy --locked -p hmz-connector --all-targets -- -D warnings
  # Its tests give it a machine with users of its own, in a user namespace.
  ensure_linux_userns_open
  cargo test --locked -p hmz-connector
}

task_pkg_coganchor() {
  local run_rust="${RUN_RUST:-true}"
  local run_unit="${RUN_UNIT:-true}"
  local run_int="${RUN_INT:-true}"
  local run_musl_release="${RUN_MUSL_RELEASE:-false}"
  # Every test runs in a container of its executable's own, or of its run of pytest's. What AppArmor
  # allows there is the runner's to say: it is one kernel.
  local clean=packages/coganchor/ci/in-container.sh
  local -a contained=(--config "target.\"cfg(unix)\".runner = \"$clean\"")
  local -a contained_as_root=(--config "target.\"cfg(unix)\".runner = \"$clean --root\"")
  _COGANCHOR_ORIG_USERNS="$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || true)"

  restore_coganchor_env() {
    trap - EXIT
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    restore_musl_debug_bins
  }
  trap restore_coganchor_env EXIT

  # Ubuntu's AppArmor profile for bubblewrap, by which it works in every container while user
  # namespaces are held back.
  local profile=/etc/apparmor.d/bwrap-userns-restrict
  if [[ ! -f "$profile" && -f /usr/share/apparmor/extra-profiles/bwrap-userns-restrict ]]; then
    sudo install -m 644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict "$profile"
  fi
  if [[ -f "$profile" ]]; then
    sudo apparmor_parser -r "$profile"
  fi

  if [[ "$run_rust" == true ]]; then
    cargo fmt --check -p coganchor
    cargo clippy --locked -p coganchor --all-targets -- -D warnings

    # Everything while AppArmor holds user namespaces back: Landlock's fences have no devpts of
    # their own, and bubblewrap's go up under Ubuntu's profile for it.
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    HMZ_LANDLOCK_TERMINALS=withheld HMZ_BUBBLEWRAP_REQUIRED=1 \
      cargo test --locked -p coganchor "${contained[@]}"

    # What puts up a fence again where an ordinary user may make namespaces (devpts of its own).
    ensure_linux_userns_open
    HMZ_LANDLOCK_TERMINALS=own HMZ_BUBBLEWRAP_REQUIRED=1 \
      cargo test --locked -p coganchor "${contained[@]}" --test unit04_fence \
      --test fence_landlock --test fence_bubblewrap --test fence_paths --test native_turns \
      --test controller_door --test exec_targets --test plain_cog
    cargo test --locked -p coganchor "${contained[@]}" --test flow_worker -- --include-ignored --skip of_root
    cargo test --locked -p coganchor "${contained_as_root[@]}" --test flow_worker of_root -- --include-ignored
    HMZ_LANDLOCK_TERMINALS=own cargo test --locked -p coganchor "${contained[@]}" --test shared_cog -- --exact a_fenced_turn_is_answered_nothing_from_beyond_its_fence

    if [[ "$run_musl_release" == true ]]; then
      if ! command -v musl-gcc >/dev/null 2>&1; then
        sudo apt-get update -qq
        sudo apt-get install -y -qq --no-install-recommends musl-tools
      fi
      rustup target add x86_64-unknown-linux-musl
      cargo build --locked --release -p coganchor --target x86_64-unknown-linux-musl
      grep -Eq 'static(ally|-pie) linked' < <(file target/x86_64-unknown-linux-musl/release/coganchor)
    fi

    # Put static musl debug binaries back before Python integration tests run.
    restore_musl_debug_bins
  fi

  export PYTEST_XDIST_AUTO_NUM_WORKERS
  PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"

  if [[ "$run_unit" == true ]]; then
    "$clean" --unfenced uv run --frozen --all-extras pytest packages/hmz-drivers/tests/unit/coganchor --durations=10
  fi

  if [[ "$run_int" == true ]]; then
    test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon

    # Landlock fences once while AppArmor still holds unprivileged user namespaces back.
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    "$clean" uv run --frozen --all-extras pytest packages/hmz-drivers/tests/integration/coganchor/test_fence_landlock.py

    # Bubblewrap fences under Ubuntu's AppArmor profile for bubblewrap.
    HMZ_BUBBLEWRAP_REQUIRED=1 "$clean" uv run --frozen --all-extras pytest \
      packages/hmz-drivers/tests/integration/coganchor/test_fence_bubblewrap.py \
      --timeout-method=thread

    ensure_linux_userns_open
    "$clean" uv run --frozen --all-extras pytest packages/hmz-drivers/tests/integration/coganchor \
      --durations=25 --timeout-method=thread -o faulthandler_timeout=240
  fi
}

# How many test executables of the daemon run at once, and which of them take the longest.
SIDE_BY_SIDE=4
LONGEST=(hmz-daemon/lib hmz-daemon/epic_backups hmz-daemon/epic_runs)
# The seconds each has, well over what the longest takes and under what the job has.
EACH_WITHIN=900
# Those that are run with nothing beside them: `envs` keeps every core busy for as long as all the others
# take, and `many_hands` floods a client until 64 MiB wait for it, in a minute.
ALONE=(envs many_hands)

# The daemon's tests run the `coganchor` beside it, whichever build of it is there.
readies_daemon_tests() {
  [[ -x target/debug/coganchor ]] || cargo build --locked -p coganchor
  ensure_linux_userns_open
}

# The lint, which is soon done, and after it what is to have the machine for itself.
task_daemon_alone() {
  local status=0
  trap restore_musl_debug_bins EXIT
  readies_daemon_tests
  cargo fmt --check -p hmz-daemon || status=1
  cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings || status=1
  leaving_nothing limited "$EACH_WITHIN" \
    cargo test --locked --no-fail-fast -p hmz-daemon "${ALONE[@]/#/--test=}" || status=1
  # Some records want the machine changed for them, which is done to none but a runner.
  if [[ "${GITHUB_ACTIONS:-}" == true && "$(uname -s)" == Linux ]]; then
    export PYTHONDONTWRITEBYTECODE=1 HMZ_DAEMON="$PWD/target/debug/hmz-daemon"
    [[ ! -x /usr/bin/rg ]] || searches_without_rg || status=1
    goes_on_with_a_full_disk || status=1
  fi
  return "$status"
}

# Every test but those of `hmz-daemon/alone`, and those that are scripts of `tests/differential`, which
# `hmz-daemon/differential` runs.
task_pkg_daemon() {
  trap restore_musl_debug_bins EXIT
  readies_daemon_tests
  # What a CLI is held to is seen under bubblewrap too, which the job installs.
  [[ "$(uname -s)" != Linux ]] || export HMZ_BUBBLEWRAP_REQUIRED=1
  # They mostly wait for processes, so several executables run beside each other.
  leaving_nothing python3 .github/scripts/side_by_side.py --jobs "$SIDE_BY_SIDE" \
    --limit "$EACH_WITHIN" \
    "${LONGEST[@]/#/--first=}" "${ALONE[@]/#/--without=hmz-daemon/}" \
    --without hmz-daemon/golden --without hmz-daemon/chance hmz-daemon
}

# What `cargo test --test golden --test chance` does, of the daemon that is there: nothing is compiled.
task_daemon_differential() {
  local scripts=packages/hmz-daemon/tests/differential status=0 said
  export PYTHONDONTWRITEBYTECODE=1 HMZ_DAEMON="$PWD/target/debug/hmz-daemon"
  [[ -x target/debug/coganchor && -x target/debug/hmz-daemon ]]
  # Whether the records hold all of the contract that they can, which needs no daemon.
  python3 "$scripts/covered.py" || status=1
  # The records were made where bubblewrap works: without it a permission that Landlock alone cannot
  # hold is refused, as Python's daemon refuses it too.
  ensure_linux_userns_open
  leaving_nothing python3 "$scripts" --left golden --jobs 4 || status=1
  said="$(leaving_nothing .venv/bin/python3 "$scripts/chance" | tee >(cat >&2))" || status=1
  # As `chance.rs` has it: on a runner it is asked.
  [[ -z "${CI:-}" || "$said" != skipped* ]] || status=1
  if ((status != 0)); then
    return 1
  fi
}

# Runs a command whose every home, and nobody else's, is in one directory, of a path short enough for
# the sockets in it, and fails where a process of it is left. On a runner the homes of the golden
# records are nobody else's either.
leaving_nothing() {
  local status=0 homes left
  homes="$(mktemp -d /tmp/hmz.XXXXXX)"
  TMPDIR="$homes" "$@" || status=$?
  left="$(strays "$homes" ${GITHUB_ACTIONS:+"$HOME/.cache/hd"})"
  rm -rf "$homes" || true
  if [[ -n "$left" ]]; then
    printf '%s\n' "$left" >&2
    echo "::error::a test ends what it started, and these were left" >&2
    return 1
  fi
  return "$status"
}

# Every process started with one of these directories in its arguments or its environment that still
# runs once those that end by themselves have had ten seconds to.
strays() {
  local all left turn homes
  homes="$(printf '%s\n' "$@")"
  for turn in {1..10}; do
    left=
    if [[ -d /proc/self ]]; then
      # Asked of all at once: there may be hundreds.
      all="$(grep -lsF -- "$homes" /proc/[0-9]*/{cmdline,environ} | cut -d/ -f3 | sort -un || true)"
      [[ -z "$all" ]] || left="$(ps -ww -o pid=,ppid=,args= -p "$(paste -sd, <<<"$all")" || true)"
    else
      all="$(ps -AEww -o pid=,ppid=,command=)"
      left="$(grep -F -- "$homes" <<<"$all" || true)"
    fi
    left="$(sed '/^$/d' <<<"$left")"
    [[ -n "$left" ]] || return 0
    sleep 1
  done
  printf '%s\n' "$left"
}

# Tests above need ripgrep, and the searches recorded without it are skipped where there is one: on
# a runner it is put aside for as long as they take, and neither of them may be skipped.
searches_without_rg() {
  local said status=0
  sudo mv /usr/bin/rg /usr/bin/rg.aside
  said="$(python3 packages/hmz-daemon/tests/differential --left golden \
    desk-searched-in-a-repository desk-searched-in-no-repository)" || status=$?
  sudo mv /usr/bin/rg.aside /usr/bin/rg
  echo "$said"
  if ((status != 0)) || [[ "$(grep -c '^same ' <<<"$said")" != 2 ]]; then
    echo "::error::the searches without ripgrep are not both the same as Python's" >&2
    return 1
  fi
}

# What is done on a disk that fills is recorded too, and skipped where the homes are on no small tmpfs
# of their own: on a runner one is mounted where they are, which keeps their paths as long.
goes_on_with_a_full_disk() {
  local homes="$HOME/.cache/hd" said status=0 one
  local -a cases=(broken-full room-{kept,chat,first,artifacts,state,turns,carried}-full
    room-carried-crowded)
  mkdir -p "$homes"
  sudo mount -t tmpfs \
    -o "size=200m,nr_inodes=60000,mode=700,uid=$(id -u),gid=$(id -g)" tmpfs "$homes"
  # One at a time: each fills the disk of them all.
  said="$(python3 packages/hmz-daemon/tests/differential --left golden --jobs 1 "${cases[@]}")" ||
    status=$?
  sudo umount "$homes" || sudo umount --lazy "$homes"
  echo "$said"
  for one in "${cases[@]}"; do
    grep -q "^same  *$one\$" <<<"$said" || status=1
  done
  if ((status != 0)); then
    echo "::error::what is done on a full disk is not the same as Python's" >&2
    return 1
  fi
}

# Every test but those of `hmz.coganchor`, which `coganchor` runs, on clean machines.
task_pkg_drivers() {
  local run_unit="${RUN_UNIT:-true}"
  local run_int="${RUN_INT:-true}"
  export PYTEST_XDIST_AUTO_NUM_WORKERS
  PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"

  if [[ "$run_unit" == true ]]; then
    uv run --frozen --all-extras pytest packages/hmz-drivers/tests/unit \
      --ignore=packages/hmz-drivers/tests/unit/coganchor --durations=10
  fi
  if [[ "$run_int" == true ]]; then
    test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
    ensure_linux_userns_open
    uv run --frozen --all-extras pytest packages/hmz-drivers/tests/integration \
      --ignore=packages/hmz-drivers/tests/integration/coganchor \
      --durations=25 --timeout-method=thread -o faulthandler_timeout=240
  fi
}

task_topic() {
  local suite="$1"
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  ensure_linux_userns_open
  if ! compgen -G "tests/integration/test_${suite}_*.py" >/dev/null; then
    echo "::notice::topic $suite has no tests yet"
    return 0
  fi
  export PYTEST_XDIST_AUTO_NUM_WORKERS
  PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"
  # Ai-chan is held by bubblewrap alone, which the job installs: her tests fail without it.
  [[ "$(uname -s)" != Linux ]] || export HMZ_BUBBLEWRAP_REQUIRED=1
  uv run --frozen --all-extras pytest tests/integration/test_"$suite"_*.py \
    --durations=25 --timeout-method=thread -o faulthandler_timeout=240
}

# The end-to-end tests that a stand-in agent runs, on machines that are real: a container, a swarm
# task and a host over ssh.
task_e2e_machines() {
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    machines_at_hand
  fi
  whole tests/e2e/machines tests/e2e/test_env_drivers.py --timeout-method=thread
}

# The image is pulled as its Dockerfile has it, by digest, which Dependabot raises there, and goes by
# its tag alone from then on: that is what a driver told of no image asks for. A swarm asks the registry
# what that tag is all the same, so once it has moved on, the swarm's task is of the newer image.
machines_at_hand() {
  local image
  image="$(sed -n 's/^FROM //p' tests/e2e/machines/Dockerfile)"
  docker pull -q "$image"
  docker tag "$image" "${image%@*}"
  docker info --format '{{.Swarm.LocalNodeState}}' | grep -qx active \
    || docker swarm init --advertise-addr 127.0.0.1 >/dev/null
}

# Runs end-to-end tests, none of which may be skipped: a machine that is not at hand is no pass.
# A caller with a reason that is no such lack names it, in full, in a local `may_skip`.
whole() {
  local said skipped excused
  said="$(mktemp "${RUNNER_TEMP:-/tmp}/whole.XXXXXX")"
  uv run --frozen --all-extras pytest -rs --durations=10 "$@" 2>&1 | tee "$said" || return
  # A runner has it print in colors, which would stand before the words counted here.
  sed -E $'s/\x1b\\[[0-9;]*m//g' "$said" >"$said.plain"
  said="$said.plain"
  skipped="$(sed -nE 's/^.*[^0-9]([0-9]+) skipped.*$/\1/p' "$said" | tail -n 1)"
  excused="$(awk -v why=": ${may_skip:-}" '
    /^SKIPPED \[[0-9]+\] / && length(why) > 2 && substr($0, length($0) - length(why) + 1) == why {
      count += substr($2, 2)
    }
    END { print count + 0 }' "$said")"
  if ((${skipped:-0} != excused)); then
    echo "::error::skipped above, and none may be" >&2
    return 1
  fi
}

# The scenes of the documentation, tests/e2e/docs, on the built daemon: one part of so many, `1-of-3`,
# which takes every third of its files. --durations says where the time goes, to keep the parts even.
# The pictures are drawn and held to the page they are of, and thrown away: those the site shows are
# of a Mac.
task_e2e_docs() {
  local part="${1%-of-*}" of="${1#*-of-}" files=(tests/e2e/docs/test_docs_*.py) mine=() at
  for ((at = part - 1; at < ${#files[@]}; at += of)); do
    [[ ! -f "${files[at]}" ]] || mine+=("${files[at]}")
  done
  if ((part < 1 || part > of || ${#mine[@]} == 0)); then
    echo "::error::no scene of the documentation is in part $1" >&2
    return 1
  fi
  runs_scenes "${mine[@]}"
}

runs_scenes() {
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  ensure_linux_userns_open
  # The folder that a Mac lets every user write, where a scene shows the fence refusing to.
  if [[ "${GITHUB_ACTIONS:-}" == true && "$(uname -s)" == Linux ]]; then
    sudo install -d -m 1777 /Users/Shared
  fi
  browsers chromium
  _SHOTS_DIR="$(mktemp -d "${RUNNER_TEMP:-/tmp}/hmz-shots.XXXXXX")"
  trap 'trap - RETURN; rm -rf "${_SHOTS_DIR:-}"' RETURN
  # A worker a processor and no more: each has a browser and a daemon, and drawing takes both.
  HMZ_SHOTS_TO="$_SHOTS_DIR" whole "$@" --daemon=rust -n "$(getconf _NPROCESSORS_ONLN)" \
    -rfEs --timeout 300 --durations=25
}

# The web page, tests/e2e/web, over the built daemon, in the one browser named: whole, or one part of
# so many, `webkit-1-of-2`, which takes every second of its files.
task_e2e_web() {
  local browser="${1%%-*}" part=1 of=1 files=(tests/e2e/web/test_web_*.py) mine=() at
  local which="not webkit" may_skip=""
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  if [[ "$1" == *-*-of-* ]]; then
    part="${1#*-}" of="${1##*-}"
    part="${part%%-*}"
  fi
  for ((at = part - 1; at < ${#files[@]}; at += of)); do mine+=("${files[at]}"); done
  if ((part < 1 || part > of)); then
    echo "::error::no test of the web page is in part $1" >&2
    return 1
  fi
  if [[ "$browser" == webkit ]]; then
    which=webkit
    # Nothing that a runner could be given: what the browser itself does not do.
    may_skip="WebKit raises no contextmenu for the menu key"
  fi
  ensure_linux_userns_open
  browsers "$browser"
  # A worker a processor and no more: each has a browser and a daemon.
  whole "${mine[@]}" -k "$which" --daemon=rust -n "$(getconf _NPROCESSORS_ONLN)" \
    -rfEs --timeout 200 --timeout-method=thread --durations=25
}

# The browsers that Playwright drives, by name, with what they need of the system.
browsers() {
  uv run --frozen --all-extras playwright install --with-deps "$@"
  # The type the page is set in where it is there, by which its tests measure it.
  if [[ "$(uname -s)" == Linux ]]; then
    sudo apt-get install -y -qq --no-install-recommends fonts-inter
  fi
}

task_runtime_linux_landlock() {
  local status=0 pair kernel abi
  rustup target add x86_64-unknown-linux-musl
  for pair in "5.15 1" "6.8 4" "6.10 5" "6.12 6" "7.1 9"; do
    read -r kernel abi <<< "$pair"
    echo "--- Landlock ABI $abi on Linux $kernel ---"
    HMZ_LANDLOCK_KERNEL_CACHE="$HOME/.cache/landlock-kernels" \
      packages/coganchor/ci/landlock-kernel-matrix.sh "$kernel" "$abi" \
      || { status=1; echo "::error::Landlock ABI $abi on Linux $kernel failed"; }
  done
  return "$status"
}

# What each of them has cargo build with, which is one thing or each builds all of it again. A backtrace
# names its functions and no lines: those are a seventh of the work, and a panic says its own line.
builds_for_this_mac() {
  export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
  export CARGO_PROFILE_DEV_DEBUG=0
}

# The programs that the end-to-end tests run, and the tests that a Mac alone has.
task_runtime_macos_build() {
  builds_for_this_mac
  cargo build --locked -p coganchor -p hmz-connector -p hmz-daemon
  python3 .github/scripts/mac_tests.py --build
}

# What a Mac alone has: nothing that Linux runs too.
task_runtime_macos_tests() {
  builds_for_this_mac
  python3 .github/scripts/mac_tests.py
}

# Of a Mac's code, on a machine that is none: a check links nothing, and so needs nothing of Apple's.
task_runtime_macos_lint() {
  rustup target add aarch64-apple-darwin
  cargo fmt --check --all
  python3 .github/scripts/for_a_mac.py cargo clippy --locked --target aarch64-apple-darwin \
    --workspace --all-targets -- -D warnings
}

task_runtime_macos_desktop() {
  builds_for_this_mac
  (
    cd packages/hmz-desktop
    pnpm install --frozen-lockfile
    pnpm tauri build --debug --bundles app
    local named dmg_out mount_dir
    named="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' ../../target/debug/bundle/macos/*.app/Contents/Info.plist)"
    test "$named" = Humanize || { echo "::error::The menu bar names the app $named, not Humanize."; exit 1; }
    dmg_out="${RUNNER_TEMP:-/tmp}/Humanize Desktop.dmg"
    mount_dir="${RUNNER_TEMP:-/tmp}/dmg"
    uv run --locked scripts/build-dmg.py \
      --app "../../target/debug/bundle/macos/Humanize Desktop.app" \
      --output "$dmg_out"
    trap 'hdiutil detach "$mount_dir" -force >/dev/null 2>&1 || true' EXIT
    hdiutil attach -nobrowse -readonly -mountpoint "$mount_dir" "$dmg_out"
    test -f "$mount_dir/.DS_Store" || { echo "::error::The disk image was not laid out."; exit 1; }
    test -f "$mount_dir/.background.tiff" || { echo "::error::The disk image has no background."; exit 1; }
    test -d "$mount_dir/Humanize Desktop.app" || { echo "::error::The disk image is missing the app."; exit 1; }
    # dmgbuild goes on where `ditto` has left something of the app out.
    codesign --verify --deep --strict "$mount_dir/Humanize Desktop.app" || { echo "::error::The app on the disk image is not the one that was signed."; exit 1; }
    test -L "$mount_dir/Applications" || { echo "::error::The disk image is missing the Applications symlink."; exit 1; }
    hdiutil detach "$mount_dir"
  )
}

task_runtime_windows_lint() {
  cargo clippy --locked -p hmz-desktop --all-targets -- -D warnings
}

# The app's installer, and that what it installs starts.
task_runtime_windows_desktop() {
  (
    cd packages/hmz-desktop
    pnpm install --frozen-lockfile
    pnpm tauri build --debug --bundles nsis
  )
  pwsh -NoProfile -File .github/scripts/windows-installs.ps1
}

# A stand-in agent's work from end to end on a Mac: flows run, are stopped, are put back and share a repository,
# through the built daemon and in a browser.
MAC_SCENES=(home_run user_stopping user_snapshots user_environment_panels tutorials_parallel_worktrees)
task_e2e_macos() {
  local scenes=("${MAC_SCENES[@]/#/tests/e2e/docs/test_docs_}")
  runs_scenes "${scenes[@]/%/.py}"
}

# Each is run in a shell of its own. What one puts back it puts back as that shell ends (`EXIT`): the
# first command that fails ends it, and nothing returns.
dispatch_task() {
  local task="${1%$'\r'}"
  case "$task" in
    static) task_static ;;
    docs) task_docs ;;
    hmz | hmz-flowrt | hmz-sdk-python)
      task_pkg_python "$task"
      ;;
    hmz-web) task_pkg_web ;;
    hmz-web-py) RUN_UNIT=true RUN_JS=false RUN_VENDOR=false task_pkg_web ;;
    hmz-sdk-javascript) task_pkg_sdk_javascript ;;
    hmz-connector) task_pkg_connector ;;
    coganchor) task_pkg_coganchor ;;
    coganchor-py) RUN_RUST=false RUN_UNIT=true RUN_INT=true task_pkg_coganchor ;;
    hmz-daemon) task_pkg_daemon ;;
    hmz-daemon/alone) task_daemon_alone ;;
    hmz-daemon/differential) task_daemon_differential ;;
    hmz-drivers) task_pkg_drivers ;;
    integration/*) task_topic "${task#integration/}" ;;
    e2e/machines) task_e2e_machines ;;
    e2e/web-chromium | e2e/web-webkit | e2e/web-webkit-[1-9]-of-[1-9]) task_e2e_web "${task#e2e/web-}" ;;
    e2e/macos) task_e2e_macos ;;
    e2e/docs-[1-9]-of-[1-9]) task_e2e_docs "${task#e2e/docs-}" ;;
    runtime/linux-landlock) task_runtime_linux_landlock ;;
    runtime/macos-build) task_runtime_macos_build ;;
    runtime/macos-lint) task_runtime_macos_lint ;;
    runtime/macos-tests) task_runtime_macos_tests ;;
    runtime/macos-desktop) task_runtime_macos_desktop ;;
    runtime/windows-lint) task_runtime_windows_lint ;;
    runtime/windows-desktop) task_runtime_windows_desktop ;;
    # Test hooks for unit-testing report mode locally.
    __test/pass) echo "test task passed" ;;
    __test/fail) echo "simulated failure output"; return 42 ;;
    __test/garbled) printf 'no text: \377\n'; return 1 ;;
    __test/runtime) stat -c '%a %n' "$XDG_RUNTIME_DIR" ;;
    __test/alone) sleep 1; ! compgen -G "$CI_TEST_MEETS/is.*" ;;
    __test/meets/*) meets "${task#__test/meets/}" ;;
    __test/shared) mkdir "$CI_SHARED_DIRECTORY" ;;
    *)
      echo "::error::Unknown CI task: $task" >&2
      return 2
      ;;
  esac
}

# Two test tasks that end only where they run at once: each is there, and waits for the other.
meets() {
  local one="${1%/*}" other="${1#*/}" turn
  echo "$one is here"
  touch "$CI_TEST_MEETS/is.$one"
  for turn in {1..200}; do
    [[ ! -e "$CI_TEST_MEETS/is.$other" ]] || { echo "$one met $other"; return 0; }
    sleep 0.1
  done
  return 1
}

# Runs a task with a runtime directory of its own, and has it fail where it leaves the machine
# directory of a Humanize that has none, `/tmp/hmz-<uid>`: while that is there Landlock refuses each
# fence that writes `/tmp`, so that whichever test made it, others fail by chance.
watched_task() {
  local shared="${CI_SHARED_DIRECTORY:-/tmp/hmz-$(id -u)}" was=0 rc=0 log watcher
  case "$(uname -s)" in
    Linux | Darwin) ;;
    *) dispatch_task "$1"; return ;;
  esac
  log="$(mktemp "${RUNNER_TEMP:-/tmp}/shared-directory.XXXXXX")"
  # Short, for the sockets in it, and not in /tmp, which a fence that keeps a machine directory out
  # could not write then. It is left there where it was used: what a test left running would make the
  # shared one as soon as its own is gone.
  mkdir -p "$HOME/.cache"
  XDG_RUNTIME_DIR="$(mktemp -d "$HOME/.cache/r.XXXXXX")"
  export XDG_RUNTIME_DIR
  [[ ! -e "$shared" ]] || was=1
  python3 "$PWD/.github/scripts/shared_directory.py" "$log" "$shared" &
  watcher=$!
  set +e
  (
    set -euo pipefail
    dispatch_task "$1"
  )
  rc=$?
  set -e
  kill "$watcher" 2>/dev/null || true
  wait "$watcher" 2>/dev/null || true
  rmdir "$XDG_RUNTIME_DIR" 2>/dev/null || true
  if [[ -s "$log" ]]; then
    echo "$shared was made while $1 ran, by one of these:"
    cat "$log"
  fi
  rm -f "$log"
  if ((was == 0)) && [[ -e "$shared" ]]; then
    echo "::error::$1 left $shared, which holds:$(printf ' %s' "$(ls -A "$shared")"). End what a test started before its home is taken away, and start it with an XDG_RUNTIME_DIR of its own." >&2
    [[ "${GITHUB_ACTIONS:-}" != true ]] || rm -rf "$shared"
    ((rc != 0)) || rc=1
  fi
  return "$rc"
}

cmd_report() {
  local runtime_id="" os_name="" out_path="" at_once=1 alone=0 within=""
  while (($# > 0)); do
    case "$1" in
      --runtime) runtime_id="$2"; shift 2 ;;
      --os) os_name="$2"; shift 2 ;;
      --out) out_path="$2"; shift 2 ;;
      --at-once) at_once="$2"; shift 2 ;;
      --alone) alone="$2"; shift 2 ;;
      --within) within="$2"; shift 2 ;;
      --) shift; break ;;
      -*) echo "Unknown option: $1" >&2; exit 2 ;;
      *) break ;;
    esac
  done
  if [[ -z "$runtime_id" || -z "$os_name" || -z "$out_path" || ! "$at_once" =~ ^[1-9]$ || ! "$alone" =~ ^[0-9]+$ || ! "$within" =~ ^[0-9]*$ || $# -eq 0 ]]; then
    echo "Usage: $0 report --runtime <id> --os <os> --out <json> [--at-once <1-9>] [--alone <number>] [--within <seconds>] <task>..." >&2
    exit 2
  fi

  mkdir -p "$(dirname "$out_path")"
  local log_dir total_start
  log_dir="$(mktemp -d "${RUNNER_TEMP:-/tmp}/ci-task-logs.XXXXXX")"
  # Expand log_dir now so `set -u` never fails on EXIT after `local` goes out of scope.
  # shellcheck disable=SC2064
  trap "rm -rf '$log_dir'" EXIT
  total_start="$(date +%s)"
  # Not from outside: a task that itself runs a report has a time of its own.
  unset CI_OVER_AT
  [[ -z "$within" ]] || export CI_OVER_AT="$((total_start + within))"

  local -a tasks=("${@%$'\r'}")
  local at started rc lane lanes=() is_going=1
  # What takes no other beside it is printed as it goes.
  ((at_once > 1)) || alone="${#tasks[@]}"
  for ((at = 0; at < alone && at < ${#tasks[@]}; at++)); do
    echo "::group::${tasks[at]}"
    : >"$log_dir/$at.taken"
    started="$(date +%s)"
    set +e
    runs_task "${tasks[at]}" 2>&1 | tee "$log_dir/$at.log"
    rc="${PIPESTATUS[0]}"
    set -e
    tells_task "$at" "$rc" "$(($(date +%s) - started))"
  done
  if ((alone < ${#tasks[@]})); then
    export CI_AT_ONCE="$at_once"
    for ((at = 0; at < at_once; at++)); do
      takes_tasks "${!tasks[@]}" </dev/null &
      lanes+=("$!")
    done
    # They are told of from here alone, so that a lane that is killed holds up no other.
    while ((is_going)); do
      is_going=0
      for lane in "${lanes[@]}"; do
        ! kill -0 "$lane" 2>/dev/null || is_going=1
      done
      tells_ended
      ((is_going == 0)) || sleep 1
    done
    for at in "${!tasks[@]}"; do
      if [[ ! -e "$log_dir/$at.told" ]]; then
        echo "nobody was left to say how it ended" >>"$log_dir/$at.log"
        echo "::group::${tasks[at]}"
        cat "$log_dir/$at.log"
        tells_task "$at" 1 0
      fi
    done
  fi
  [[ ! -e "$log_dir/failed" ]]
}

# Runs those of these tasks that nobody else has taken, one after another, and leaves how each ended.
takes_tasks() {
  local at started rc
  for at in "$@"; do
    # By the shell itself: a `mkdir` that is not GNU's may tell two at once that each was the one.
    (set -C && : >"$log_dir/$at.taken") 2>/dev/null || continue
    echo "Running ${tasks[at]}"
    started="$(date +%s)"
    rc=0
    # In a shell that has its own output alone: whoever reads this one's waits for nothing left behind.
    runs_task "${tasks[at]}" >"$log_dir/$at.log" 2>&1 &
    wait "$!" || rc=$?
    echo "$rc $(($(date +%s) - started))" >"$log_dir/$at.ending"
    mv "$log_dir/$at.ending" "$log_dir/$at.ended"
  done
}

# Prints each task that has ended since, whole, and tells the report of it.
tells_ended() {
  local at rc seconds
  for at in "${!tasks[@]}"; do
    if [[ -e "$log_dir/$at.ended" && ! -e "$log_dir/$at.told" ]]; then
      read -r rc seconds <"$log_dir/$at.ended"
      echo "::group::${tasks[at]}"
      cat "$log_dir/$at.log"
      tells_task "$at" "$rc" "$seconds"
    fi
  done
}

# Ends what is printed of a task, and writes the report with it.
tells_task() {
  local at="$1" rc="$2" seconds="$3" status=passed log_tail=""
  echo "::endgroup::"
  if ((rc != 0)); then
    status=failed
    touch "$log_dir/failed"
    echo "::error::Task ${tasks[at]} failed on $runtime_id with exit code $rc"
    log_tail="$(tail -n 60 "$log_dir/$at.log" 2>/dev/null | tail -c 4000 || true)"
  fi
  tells_report "$at" "${tasks[at]}" "$status" "$rc" "$seconds" "$log_tail" \
    "$runtime_id" "$os_name" "$(($(date +%s) - total_start))" "$log_dir" "$out_path"
  touch "$log_dir/$at.told"
}

# Writes the report anew after each task, and at once whole: a job whose time is over sends what is
# there then.
tells_report() {
  "$(command -v python3 || command -v python)" - "$@" <<'PY'
import json, os, sys
at, task, status, code, seconds, tail, runtime, system, total, kept, out = sys.argv[1:]
# A log may hold any bytes, and the end of it begins at any of them.
tail = tail.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
one = {"id": task, "status": status, "exit_code": int(code), "duration_s": int(seconds), "log_tail": tail}
kept += "/ended.json"
told = json.load(open(kept)) if os.path.exists(kept) else {}
told[at] = one
json.dump(told, open(kept, "w"))
tasks = [told[key] for key in sorted(told, key=int)]
status = "passed" if all(one["status"] == "passed" for one in tasks) else "failed"
said = {"runtime": runtime, "os": system, "status": status, "duration_s": int(total), "tasks": tasks}
with open(out + ".part", "w") as file:
    json.dump(said, file, indent=2)
os.replace(out + ".part", out)
PY
}

runs_task() (
  set -euo pipefail
  local left
  if [[ -n "${CI_OVER_AT:-}" ]]; then
    left="$((CI_OVER_AT - $(date +%s)))"
    if ((left < 1)); then
      echo "::error::$1 never ran: no time was left"
      return 124
    fi
    limited "$left" "$0" run "$1"
  else
    watched_task "$1"
  fi
)

main() {
  local mode="${1:-}"
  shift || true
  case "$mode" in
    run)
      if (($# != 1)); then
        echo "Usage: $0 run <task>" >&2
        exit 2
      fi
      watched_task "$1"
      ;;
    report)
      cmd_report "$@"
      ;;
    *)
      echo "Usage: $0 <run|report> ..." >&2
      exit 2
      ;;
  esac
}

main "$@"
