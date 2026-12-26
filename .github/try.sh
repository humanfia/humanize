set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
export PATH=$(ls -d /opt/hostedtoolcache/node/24*/x64/bin | tail -1):$PATH
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
cargo fmt --all --check; f=$?
cargo clippy --locked -p hmz-daemon -p hmz-connector -p hmz-wire -p coganchor --all-targets -- -D warnings; a=$?
t() { cargo test --locked --no-fail-fast "$@"; }
t -p hmz-connector --test sessions --test leaving --test protocol_acceptance --test proxied; b=$?
t -p hmz-daemon --lib --test accounts --test backups --test chats --test drivers --test envs --test epic_runs --test harness --test ingress --test no_python --test protocol_acceptance --test runners --test runs --test session --test settings --test setups; c=$?
t -p coganchor --test node_edges --test shared_anchor --test shared_cog --test node_proto --test unit09_controller; d=$?
t -p hmz-wire --test blobs --test env; g=$?
cargo build --locked -q -p hmz-daemon -p hmz-connector -p coganchor
P=".venv/bin/pytest -q -p no:cacheprovider -rfs"
$P -n4 packages/hmz-cli/tests/unit packages/hmz-coganchor/tests/integration/test_records.py packages/hmz-coganchor/tests/unit/test_models.py packages/hmz-drivers/tests/integration/test_agents_{builtin_claude,builtin_codex_accounted,builtin_opencode,mcode_startup}.py packages/hmz-drivers/tests/integration/test_harness_host{,_clis,_driver,_lost}.py packages/hmz-drivers/tests/unit packages/hmz-flowrt/tests/unit packages/hmz-sdk-python/tests/unit packages/hmz-web/tests/unit tests/integration/test_core_{cli_contract,effects,p2p_routes,sdk_contract,serve_killed,stubs,traceability,ci_filters}.py tests/integration/test_web_{openapi,remote}.py; h=$?
(cd packages/hmz-sdk-javascript && npm test); i=$?
echo "RESULT fmt $f clippy $a connector $b daemon $c coganchor $d wire $g python $h node $i"
[ "$f$a$b$c$d$g$h$i" = 00000000 ]
