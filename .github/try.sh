set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
f() { grep "FAILED\|panicked\|^test result\|left:\|right:\|^error" -A3 | cut -c1-240 | tail -40; }
cargo test --locked -p hmz-daemon --lib --test drivers --test lifecycle --test workspaces --no-run 2>&1 | tail -5
echo "== mutant were"; HMZ_MUTANT=1 cargo test -q --locked -p hmz-daemon --lib -- run::asked 2>&1 | f
git checkout HEAD -- 2>/dev/null; sed -i "s/async { if std::env::var(\"HMZ_MUTANT\").is_err() { self.were.ended().await } }/self.were.ended()/" packages/hmz-daemon/src/run/asked.rs; ! grep -rn HMZ_MUTANT packages || exit 1
cargo fmt --all --check || exit 1
cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings 2>&1 | tail -20 || exit 1
echo "== whole"; cargo test --locked --no-fail-fast -p hmz-daemon --lib --test drivers --test lifecycle --test workspaces > out.txt 2>&1; R=$?; f < out.txt; exit $R
