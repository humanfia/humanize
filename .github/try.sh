set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo build --locked -q -p hmz-daemon -p coganchor -p hmz-connector; uv sync --frozen --all-extras -q; export HMZ_TEST_HOMES=$HOME/hd; mkdir -p $HMZ_TEST_HOMES; for n in 1 2; do uv run --frozen --all-extras python packages/hmz-daemon/tests/differential --left golden --right rust --jobs 2 tries- routes- 2>&1 | grep -v "meant to differ"; r=${PIPESTATUS[0]}; [ $r = 0 ] || exit $r; done
