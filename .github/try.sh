set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
r=0; export HMZ_TEST_HOMES=$HOME/hd; mkdir -p $HMZ_TEST_HOMES
U="uv run --frozen --all-extras"
$U true 2>&1 | tail -3
cargo fmt --all --check || r=1
cargo clippy --locked -p hmz-daemon -p hmz-wire --all-targets -- -D warnings 2>&1 | tail -60; [ ${PIPESTATUS[0]} = 0 ] || r=1; echo "clippy r=$r"
cargo build --locked -q -p hmz-daemon -p coganchor -p hmz-connector || exit 1
cargo test --locked --no-fail-fast -p hmz-daemon --lib -- trace:: harness:: runner:: 2>&1 | grep -vE '^test .* ok$' | tail -60; [ ${PIPESTATUS[0]} = 0 ] || r=1; echo "lib r=$r"
P="packages/hmz-coganchor/tests/unit packages/hmz-drivers/tests tests/integration/test_core_profiling.py"
$U pytest $P -q -n 4 -rs 2>&1 | tail -60; [ ${PIPESTATUS[0]} = 0 ] || r=1; echo "py r=$r"
$U pyright 2>&1 | tail -20; [ ${PIPESTATUS[0]} = 0 ] || r=1; echo "pyright r=$r"
exit $r
