#!/usr/bin/env bash
# Shared atomic CI task runner for both `pr-check.yml` and `full-check.yml`.
#
# Usage:
#   .github/scripts/ci-run-task.sh run <task>
#   .github/scripts/ci-run-task.sh report --runtime <id> --os <os> --out <json> <task>...
#
# In `run` mode, executes one atomic task and exits with its exit code.
# In `report` mode, executes every task in order WITHOUT stopping on failure (`set +e`),
# emits a structured JSON report at `--out`, and exits non-zero only after every task finishes
# if at least one task failed.

set -euo pipefail

export FORCE_COLOR="${FORCE_COLOR:-1}"
export PYTHONFAULTHANDLER="${PYTHONFAULTHANDLER:-1}"

REDOCLY_VERSION="${REDOCLY:-2.82.0}"
ASYNCAPI_VERSION="${ASYNCAPI:-6.3.1}"

pytest_workers() {
  local cpus
  cpus="$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null || echo 2)"
  echo $((2 * cpus))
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

ensure_linux_userns_open() {
  if [[ "$(uname -s)" == Linux ]]; then
    sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 >/dev/null 2>&1 || true
  fi
}

task_static() {
  _STATIC_DIST_DIR="$(mktemp -d "${RUNNER_TEMP:-/tmp}/hmz-dist.XXXXXX")"
  cleanup_static() {
    trap - RETURN
    rm -rf "${_STATIC_DIST_DIR:-}"
  }
  trap cleanup_static RETURN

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

  for pkg in hmz hmz-flowrt hmz-coganchor hmz-drivers hmz-cli hmz-tui hmz-sdk hmz-web; do
    uv build --package "$pkg" --no-sources --out-dir "$_STATIC_DIST_DIR"
  done

  local listed
  listed="$(unzip -Z1 "$_STATIC_DIST_DIR"/hmz_web-*.whl)"
  for file in index.html vendor/codemirror.js i18n/en.json; do
    grep -qx "hmz/web/static/$file" <<< "$listed"
  done

  grep -qx "hmz/harnessdrivers/builtin/claude/hmz.toml" < <(unzip -Z1 "$_STATIC_DIST_DIR"/hmz_drivers-*.whl)

  uvx twine@7.0.0 check --strict "$_STATIC_DIST_DIR"/*
}

task_docs() {
  (
    cd docs
    pnpm install --frozen-lockfile --filter @humanfia/hmz-docs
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
      pnpm install --frozen-lockfile --filter @humanfia/hmz-web...
      pnpm build
      git add --intent-to-add src/hmz/web/static/vendor
      git diff --exit-code --stat src/hmz/web/static/vendor \
        || { echo "::error::packages/hmz-web/src/hmz/web/static/vendor is not what packages/hmz-web/vendor builds: run pnpm install --frozen-lockfile && pnpm build in packages/hmz-web/, and commit what it wrote."; exit 1; }
    )
  fi
}

task_pkg_sdk_javascript() {
  node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'
}

task_pkg_connector() {
  trap restore_musl_debug_bins RETURN
  cargo fmt --check -p hmz-connector
  cargo clippy --locked -p hmz-connector --all-targets -- -D warnings
  cargo test --locked -p hmz-connector
}

task_pkg_coganchor() {
  local run_rust="${RUN_RUST:-true}"
  local run_unit="${RUN_UNIT:-true}"
  local run_int="${RUN_INT:-true}"
  local run_musl_release="${RUN_MUSL_RELEASE:-false}"
  _COGANCHOR_ORIG_USERNS="$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || true)"

  restore_coganchor_env() {
    trap - RETURN
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    restore_musl_debug_bins
  }
  trap restore_coganchor_env RETURN

  if [[ "$run_rust" == true ]]; then
    cargo fmt --check -p coganchor
    cargo clippy --locked -p coganchor --all-targets -- -D warnings

    # Landlock fence tests while AppArmor holds user namespaces back (no devpts of its own).
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    HMZ_LANDLOCK_TERMINALS=withheld cargo test --locked -p coganchor

    # Landlock fence tests again where an ordinary user may make namespaces (devpts of its own).
    ensure_linux_userns_open
    HMZ_LANDLOCK_TERMINALS=own cargo test --locked -p coganchor --test unit04_fence
    HMZ_LANDLOCK_TERMINALS=own cargo test --locked -p coganchor --test shared_cog -- --exact a_fenced_turn_is_answered_nothing_from_beyond_its_fence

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
    uv run --frozen --all-extras pytest packages/hmz-coganchor/tests/unit --durations=10
  fi

  if [[ "$run_int" == true ]]; then
    test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon

    # Landlock fences once while AppArmor still holds unprivileged user namespaces back.
    if [[ -n "${_COGANCHOR_ORIG_USERNS:-}" ]]; then
      sudo sysctl -w "kernel.apparmor_restrict_unprivileged_userns=$_COGANCHOR_ORIG_USERNS" >/dev/null 2>&1 || true
    fi
    uv run --frozen --all-extras pytest packages/hmz-coganchor/tests/integration/test_fence_landlock.py

    # Bubblewrap fences under Ubuntu's AppArmor profile for bubblewrap.
    local profile=/etc/apparmor.d/bwrap-userns-restrict
    if [[ ! -f "$profile" && -f /usr/share/apparmor/extra-profiles/bwrap-userns-restrict ]]; then
      sudo install -m 644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict "$profile"
    fi
    if [[ -f "$profile" ]]; then
      sudo apparmor_parser -r "$profile"
    fi
    HMZ_BUBBLEWRAP_REQUIRED=1 uv run --frozen --all-extras pytest \
      packages/hmz-coganchor/tests/integration/test_fence_bubblewrap.py \
      --timeout-method=thread

    ensure_linux_userns_open
    uv run --frozen --all-extras pytest packages/hmz-coganchor/tests/integration \
      --durations=25 --timeout-method=thread -o faulthandler_timeout=240
  fi
}

task_pkg_coganchor_py() {
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  task_pkg_python hmz-coganchor
}

task_pkg_daemon() {
  trap restore_musl_debug_bins RETURN
  cargo fmt --check -p hmz-wire -p hmz-daemon
  cargo clippy --locked -p hmz-wire -p hmz-daemon --all-targets -- -D warnings
  # The golden records were made where bubblewrap works: without it a permission that Landlock
  # alone cannot hold is refused, as Python's daemon refuses it too.
  ensure_linux_userns_open
  cargo test --locked --no-fail-fast -p hmz-wire -p hmz-daemon
  if [[ "${GITHUB_ACTIONS:-}" == true && -x /usr/bin/rg ]]; then
    searches_without_rg
  fi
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

task_pkg_drivers() {
  local run_unit="${RUN_UNIT:-true}"
  local run_int="${RUN_INT:-true}"
  export PYTEST_XDIST_AUTO_NUM_WORKERS
  PYTEST_XDIST_AUTO_NUM_WORKERS="$(pytest_workers)"

  if [[ "$run_unit" == true ]]; then
    uv run --frozen --all-extras pytest packages/hmz-drivers/tests/unit --durations=10
  fi
  if [[ "$run_int" == true ]]; then
    test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
    ensure_linux_userns_open
    uv run --frozen --all-extras pytest packages/hmz-drivers/tests/integration \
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
# task and this runner over ssh, each set up here.
task_e2e_machines() {
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    machines_at_hand
  fi
  whole tests/e2e/machines tests/e2e/test_env_drivers.py --timeout-method=thread
}

machines_at_hand() {
  docker pull -q python:3.12-slim
  docker info --format '{{.Swarm.LocalNodeState}}' | grep -qx active \
    || docker swarm init --advertise-addr 127.0.0.1 >/dev/null
  if ! command -v sshd >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y -qq --no-install-recommends openssh-server
  fi
  sudo systemctl start ssh
  mkdir -p -m 700 ~/.ssh
  [[ -f ~/.ssh/id_ed25519 ]] || ssh-keygen -q -t ed25519 -N "" -f ~/.ssh/id_ed25519
  cat ~/.ssh/id_ed25519.pub >> ~/.ssh/authorized_keys
  chmod 600 ~/.ssh/authorized_keys
  # sshd takes no key out of a home that others may write in.
  chmod go-w ~
  ssh-keyscan -T 20 localhost >> ~/.ssh/known_hosts 2>/dev/null
  ssh -o BatchMode=yes localhost true
}

# Runs end-to-end tests, none of which may be skipped: a machine that is not at hand is no pass.
whole() {
  local said
  said="$(mktemp "${RUNNER_TEMP:-/tmp}/whole.XXXXXX")"
  uv run --frozen --all-extras pytest -rs --durations=10 "$@" 2>&1 | tee "$said" || return
  if grep -Eq '[0-9] skipped' "$said"; then
    echo "::error::skipped above, and none may be" >&2
    return 1
  fi
}

# The scenes of the documentation, tests/e2e/docs, on the built daemon: half 0 or 1 of its pages, every
# second file. --durations says where the time goes, to keep the halves even. The pictures are drawn
# and held to the page they are of, and thrown away: those the site shows are of a Mac.
task_e2e_docs() {
  local half="$1" files=(tests/e2e/docs/test_docs_*.py) mine=() at
  test -x target/debug/coganchor && test -x target/debug/hmz-connector && test -x target/debug/hmz-daemon
  for ((at = half; at < ${#files[@]}; at += 2)); do
    [[ ! -f "${files[at]}" ]] || mine+=("${files[at]}")
  done
  if ((${#mine[@]} == 0)); then
    echo "::error::half $half of the documentation's scenes has no files" >&2
    return 1
  fi
  ensure_linux_userns_open
  # The folder that a Mac lets every user write, where a scene shows the fence refusing to.
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    sudo install -d -m 1777 /Users/Shared
  fi
  browsers chromium
  _SHOTS_DIR="$(mktemp -d "${RUNNER_TEMP:-/tmp}/hmz-shots.XXXXXX")"
  trap 'trap - RETURN; rm -rf "${_SHOTS_DIR:-}"' RETURN
  # A worker a processor and no more: each has a browser and a daemon, and drawing takes both.
  HMZ_SHOTS_TO="$_SHOTS_DIR" whole "${mine[@]}" --daemon=rust -n "$(getconf _NPROCESSORS_ONLN)" \
    -rfEs --timeout 300 --durations=25
}

# The browsers that Playwright drives, by name, with what they need of the system.
browsers() {
  uv run --frozen --all-extras playwright install --with-deps "$@"
}

task_runtime_linux_landlock() {
  local status=0 pair kernel abi
  rustup target add x86_64-unknown-linux-musl
  for pair in "5.15 1" "6.8 4" "6.10 5" "6.12 6" "7.1 9"; do
    read -r kernel abi <<< "$pair"
    echo "--- Landlock ABI $abi on Linux $kernel ---"
    HMZ_LANDLOCK_KERNEL_CACHE="$HOME/.cache/landlock-kernels" \
      packages/hmz-coganchor/ci/landlock-kernel-matrix.sh "$kernel" "$abi" \
      || { status=1; echo "::error::Landlock ABI $abi on Linux $kernel failed"; }
  done
  return "$status"
}

task_runtime_macos_rust() {
  export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
  cargo build --locked -p coganchor -p hmz-connector -p hmz-daemon
  cargo fmt --check -p coganchor -p hmz-connector -p hmz-wire -p hmz-daemon
  cargo clippy --locked -p coganchor -p hmz-connector -p hmz-wire -p hmz-daemon --all-targets -- -D warnings
  (
    # The runner is a machine somebody uses: no test finds their home, their keychain or a daemon
    # of theirs. In /private/tmp, for the length of a socket's path and as no link leads there.
    export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"
    home="$(mktemp -d /private/tmp/hmz.XXXXXX)"
    trap 'rm -rf "$home"' EXIT
    mkdir -m 700 "$home/run" "$home/tmp"
    export HOME="$home" XDG_RUNTIME_DIR="$home/run" TMPDIR="$home/tmp"
    # The doubles are written for the project's Python, which that of macOS is too old for.
    export PATH="$PWD/.venv/bin:$PATH"
    unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME CLAUDE_CONFIG_DIR
    cargo test --locked --no-fail-fast -p coganchor -p hmz-connector -p hmz-wire -p hmz-daemon
  )
}

task_runtime_macos_desktop() {
  export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
  cargo fmt --check -p hmz-desktop
  cargo clippy --locked -p hmz-desktop --all-targets -- -D warnings
  cargo test --locked -p hmz-desktop

  (
    cd packages/hmz-desktop
    pnpm install --frozen-lockfile --filter @humanfia/hmz-desktop...
    pnpm tauri build --debug --bundles app
    local named dmg_out mount_dir
    named="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' ../../target/debug/bundle/macos/*.app/Contents/Info.plist)"
    test "$named" = Humanize || { echo "::error::The menu bar names the app $named, not Humanize."; exit 1; }
    dmg_out="${RUNNER_TEMP:-/tmp}/Humanize Desktop.dmg"
    mount_dir="${RUNNER_TEMP:-/tmp}/dmg"
    uv run scripts/build-dmg.py \
      --app "../../target/debug/bundle/macos/Humanize Desktop.app" \
      --output "$dmg_out"
    trap 'hdiutil detach "$mount_dir" -force >/dev/null 2>&1 || true' EXIT
    hdiutil attach -nobrowse -readonly -mountpoint "$mount_dir" "$dmg_out"
    test -f "$mount_dir/.DS_Store" || { echo "::error::The disk image was not laid out."; exit 1; }
    test -f "$mount_dir/.background.tiff" || { echo "::error::The disk image has no background."; exit 1; }
    test -d "$mount_dir/Humanize Desktop.app" || { echo "::error::The disk image is missing the app."; exit 1; }
    test -L "$mount_dir/Applications" || { echo "::error::The disk image is missing the Applications symlink."; exit 1; }
    hdiutil detach "$mount_dir"
  )
}

task_runtime_windows_desktop() {
  cargo fmt --check -p hmz-desktop
  cargo clippy --locked -p hmz-desktop --all-targets -- -D warnings
  cargo test --locked -p hmz-desktop

  (
    cd packages/hmz-desktop
    pnpm install --frozen-lockfile --filter @humanfia/hmz-desktop...
    pnpm tauri build --debug --bundles nsis
  )
}

dispatch_task() {
  local task="${1%$'\r'}"
  case "$task" in
    static) task_static ;;
    docs) task_docs ;;
    hmz-flowrt | hmz-sdk-python | hmz-cli | hmz-tui)
      task_pkg_python "$task"
      ;;
    hmz-web) task_pkg_web ;;
    hmz-web-py) RUN_UNIT=true RUN_JS=false RUN_VENDOR=false task_pkg_web ;;
    hmz-sdk-javascript) task_pkg_sdk_javascript ;;
    hmz-connector) task_pkg_connector ;;
    hmz-coganchor) task_pkg_coganchor ;;
    hmz-coganchor-py) task_pkg_coganchor_py ;;
    hmz-daemon) task_pkg_daemon ;;
    hmz-drivers) task_pkg_drivers ;;
    integration/*) task_topic "${task#integration/}" ;;
    e2e/machines) task_e2e_machines ;;
    e2e/docs-[01]) task_e2e_docs "${task##*-}" ;;
    runtime/linux-landlock) task_runtime_linux_landlock ;;
    runtime/macos-rust) task_runtime_macos_rust ;;
    runtime/macos-desktop) task_runtime_macos_desktop ;;
    runtime/windows-desktop) task_runtime_windows_desktop ;;
    # Test hooks for unit-testing report mode locally.
    __test/pass) echo "test task passed" ;;
    __test/fail) echo "simulated failure output"; return 42 ;;
    *)
      echo "::error::Unknown CI task: $task" >&2
      return 2
      ;;
  esac
}

cmd_report() {
  local runtime_id="" os_name="" out_path=""
  while (($# > 0)); do
    case "$1" in
      --runtime) runtime_id="$2"; shift 2 ;;
      --os) os_name="$2"; shift 2 ;;
      --out) out_path="$2"; shift 2 ;;
      --) shift; break ;;
      -*) echo "Unknown option: $1" >&2; exit 2 ;;
      *) break ;;
    esac
  done
  if [[ -z "$runtime_id" || -z "$os_name" || -z "$out_path" || $# -eq 0 ]]; then
    echo "Usage: $0 report --runtime <id> --os <os> --out <json> <task>..." >&2
    exit 2
  fi

  mkdir -p "$(dirname "$out_path")"
  local log_dir
  log_dir="$(mktemp -d "${RUNNER_TEMP:-/tmp}/ci-task-logs.XXXXXX")"
  # Expand log_dir now so `set -u` never fails on EXIT after `local` goes out of scope.
  # shellcheck disable=SC2064
  trap "rm -rf '$log_dir'" EXIT

  local total_start overall_status="passed" overall_rc=0
  total_start="$(date +%s)"
  local tasks_json="[]"

  local task task_start task_end duration rc status log_file log_tail
  for task in "$@"; do
    task="${task%$'\r'}"
    log_file="$log_dir/$(printf '%s' "$task" | tr '/ ' '__').log"
    task_start="$(date +%s)"
    echo "::group::$task"
    set +e
    (
      set -euo pipefail
      dispatch_task "$task"
    ) 2>&1 | tee "$log_file"
    rc="${PIPESTATUS[0]}"
    set -e
    echo "::endgroup::"
    task_end="$(date +%s)"
    duration=$((task_end - task_start))

    if ((rc == 0)); then
      status="passed"
      log_tail=""
    else
      status="failed"
      overall_status="failed"
      overall_rc=1
      echo "::error::Task $task failed on $runtime_id with exit code $rc"
      log_tail="$(tail -n 60 "$log_file" 2>/dev/null | tail -c 4000 || true)"
    fi

    if command -v jq >/dev/null 2>&1; then
      tasks_json="$(jq -n \
        --argjson prev "$tasks_json" \
        --arg id "$task" \
        --arg status "$status" \
        --argjson exit_code "$rc" \
        --argjson duration_s "$duration" \
        --arg log_tail "$log_tail" \
        '$prev + [{id: $id, status: $status, exit_code: $exit_code, duration_s: $duration_s, log_tail: $log_tail}]')"
    else
      tasks_json="$(PREV="$tasks_json" TASK_ID="$task" TASK_STATUS="$status" \
        TASK_RC="$rc" TASK_DUR="$duration" TASK_TAIL="$log_tail" python3 - <<'PY'
import json, os
prev = json.loads(os.environ["PREV"])
prev.append({
    "id": os.environ["TASK_ID"],
    "status": os.environ["TASK_STATUS"],
    "exit_code": int(os.environ["TASK_RC"]),
    "duration_s": int(os.environ["TASK_DUR"]),
    "log_tail": os.environ["TASK_TAIL"],
})
print(json.dumps(prev))
PY
)"
    fi
  done

  local total_duration=$(( $(date +%s) - total_start ))
  if command -v jq >/dev/null 2>&1; then
    jq -n \
      --arg runtime "$runtime_id" \
      --arg os "$os_name" \
      --arg status "$overall_status" \
      --argjson duration_s "$total_duration" \
      --argjson tasks "$tasks_json" \
      '{runtime: $runtime, os: $os, status: $status, duration_s: $duration_s, tasks: $tasks}' \
      > "$out_path"
  else
    RUNTIME="$runtime_id" OS_NAME="$os_name" OVERALL_STATUS="$overall_status" \
      TOTAL_DUR="$total_duration" TASKS_JSON="$tasks_json" python3 - <<'PY' > "$out_path"
import json, os
print(json.dumps({
    "runtime": os.environ["RUNTIME"],
    "os": os.environ["OS_NAME"],
    "status": os.environ["OVERALL_STATUS"],
    "duration_s": int(os.environ["TOTAL_DUR"]),
    "tasks": json.loads(os.environ["TASKS_JSON"]),
}, indent=2))
PY
  fi

  return "$overall_rc"
}

main() {
  local mode="${1:-}"
  shift || true
  case "$mode" in
    run)
      if (($# != 1)); then
        echo "Usage: $0 run <task>" >&2
        exit 2
      fi
      dispatch_task "$1"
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
