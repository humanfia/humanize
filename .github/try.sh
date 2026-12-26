set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
uv sync --frozen --all-extras -q
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 >/dev/null
cargo build --locked -p hmz-daemon -p coganchor
cargo test --locked -p hmz-daemon --test golden 2>&1 | grep -E "^(DIFFERS|broke|test )|^same +(older|runs|backups)"; echo "== golden ${PIPESTATUS[0]}"
