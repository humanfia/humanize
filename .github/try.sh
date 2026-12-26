set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
cargo clippy --locked -p hmz-daemon --lib --tests -- -D warnings && F=packages/hmz-daemon/src/host/questions/fits/tests.rs && T="cargo test --locked -p hmz-daemon --lib host::questions::fits" && cp $F kept.rs && sed -i "/sort_all_objects();/d; s/let (mut value, mut schema)/let (value, schema)/" $F && { $T members_are; echo "RED exit $?"; mv kept.rs $F; touch $F; true; } && $T && for i in $(seq 20); do $T a_value_fits | grep "test result" || exit 9; done
