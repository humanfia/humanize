#!/usr/bin/env bash
# Build target/debug/{coganchor,hmz-connector,hmz-daemon,hmz-envdriver-builtin,hmz-harnessdriver-builtin}
# for integration tests (static musl on Linux).
set -euo pipefail

CRATES=(-p coganchor -p hmz-connector -p hmz-daemon -p hmz-envdrivers -p hmz-harnessdrivers)
BINS=(coganchor hmz-connector hmz-daemon hmz-envdriver-builtin hmz-harnessdriver-builtin)

if [[ "${RUNNER_OS:-}" != Linux ]]; then
  if [[ "$(uname -s)" == Darwin ]]; then
    export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
  fi
  cargo build --locked "${CRATES[@]}"
  exit 0
fi

sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends musl-tools
rustup target add x86_64-unknown-linux-musl
cargo build --locked "${CRATES[@]}" --target x86_64-unknown-linux-musl
mkdir -p target/debug
for bin in "${BINS[@]}"; do
  cp "target/x86_64-unknown-linux-musl/debug/$bin" "target/debug/$bin"
  file "target/debug/$bin" | grep -Eq 'static(ally|-pie) linked'
done
