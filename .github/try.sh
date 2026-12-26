set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings; a=$?; cargo test --locked --no-fail-fast -p hmz-daemon; b=$?; cargo build --locked -p hmz-daemon -p coganchor -p hmz-connector && uv run --frozen --all-extras pytest tests/integration/test_core_runtime_coverage.py tests/integration/test_core_ci_filters.py packages/hmz-sdk-python -q; c=$?; echo "clippy $a tests $b pytest $c"; [ $a$b$c = 000 ]
