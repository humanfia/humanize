set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo fmt --check -p hmz-daemon; f=$?; cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings; c=$?; cargo test --locked --no-fail-fast -p hmz-daemon > /tmp/t.log 2>&1; t=$?; grep "^test result\|FAILED\|^DIFFERS\|^broke\|^error" /tmp/t.log | cut -c1-300; grep -A12 panicked /tmp/t.log | cut -c1-600 | grep -v "^same\|meant to" | head -n 200; echo "fmt $f clippy $c test $t"; [ "$f$c$t" = 000 ]
