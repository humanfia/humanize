set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings; a=$?
cargo test --locked --no-fail-fast -p hmz-daemon; b=$?
uv run --frozen --all-extras pyright packages/hmz-daemon/tests/doubles/repositories; c=$?
echo "== RED"; python3 tools/red4.py
cargo test --locked --no-fail-fast -p hmz-daemon --lib --test repositories --test backups -- catalog:: flow::skills req_daemon_ git_is_told
echo "clippy $a daemon $b pyright $c"; [ "$a$b$c" = 000 ]
