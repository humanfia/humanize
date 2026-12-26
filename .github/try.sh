set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
# Into a file, not a pipe: a process a test leaves would hold that open.
O=$(mktemp)
runs() { timeout -k 10 "$1" "${@:2}" > "$O" 2>&1 < /dev/null; echo "ended $?"; grep -E '^error|FAILED|panicked|running for|test result|left:|right:' -A3 "$O" | head -${N:-60}; }
D="cargo test --locked --no-fail-fast -p hmz-daemon"
echo "=== CLIPPY"; runs 1200 cargo clippy --locked -p hmz-daemon --all-targets -- -D warnings
echo "=== LIB"; runs 900 $D --lib
echo "=== SUITES"; runs 900 $D --test harness --test runs --test drivers --test epic_start --test accounts --test chats --test backups --test epic_backups
cd packages/hmz-daemon/src
git add -A .
undone() { git checkout -q .; }
U="$D --lib -- plugins::drivers"
echo "=== WITHOUT 4"
sed -i 's/if !usable \&\& let Some(kept)/if false \&\& !usable \&\& let Some(kept)/' store/backends.rs; git diff --stat | tail -1
runs 300 $U; runs 300 $D --test runs a_driver; undone
echo "=== WITHOUT 5"
sed -i 's/if let Err(Unusable::Uninstalled(why)) = said/if false \&\& let Err(Unusable::Uninstalled(why)) = said/' harness/mod.rs; git diff --stat | tail -1
runs 300 $D --test harness install; undone
echo "=== CLOSED"
sed -i 's/                    () = self.0.over.cancelled() => {/                    () = std::future::pending::<()>() => {/' plugins/drivers/mod.rs; git diff --stat | tail -1
runs 300 $U; undone
echo "=== A"
sed -i 's/        if said.is_err() {/        if said.is_err() \&\& false {/' plugins/drivers/files.rs
sed -i 's/drop(turn.take());/let _ = \&turn;/' plugins/drivers/telling.rs
sed -i 's/if wanted == Wanted::Driven \&\& is_unprepared/if false \&\& wanted == Wanted::Driven \&\& is_unprepared/' plugins/driven.rs; git diff --stat | tail -1
runs 300 $U; undone
echo "=== B"
sed -i 's/let mut turn = Some(turn);/drop(turn); let mut turn = None;/' plugins/drivers/telling.rs
sed -i 's/Some(Ok(now.unwrap_or(said)))/Some(now.map_err(|why| why.message))/' store/backends.rs; git diff --stat | tail -1
runs 300 $U; undone
