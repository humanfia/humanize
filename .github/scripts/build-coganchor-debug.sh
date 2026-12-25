#!/usr/bin/env bash
# Build target/debug/coganchor and target/debug/hmz-connector for integration tests (static musl on Linux).
set -euo pipefail

if [[ "${RUNNER_OS:-}" != Linux ]]; then
  if [[ "$(uname -s)" == Darwin ]]; then
    export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
  fi
  cargo build --locked -p coganchor -p hmz-connector
  exit 0
fi

sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends musl-tools
rustup target add x86_64-unknown-linux-musl
cargo build --locked -p coganchor -p hmz-connector --target x86_64-unknown-linux-musl
mkdir -p target/debug
cp target/x86_64-unknown-linux-musl/debug/coganchor target/debug/coganchor
cp target/x86_64-unknown-linux-musl/debug/hmz-connector target/debug/hmz-connector
file target/debug/coganchor | grep -Eq 'static(ally|-pie) linked'
file target/debug/hmz-connector | grep -Eq 'static(ally|-pie) linked'
