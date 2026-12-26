set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo build --locked -q -p hmz-daemon -p coganchor -p hmz-connector || exit 1; uv run --frozen --all-extras python packages/hmz-drivers/tests/mut_try.py REST
