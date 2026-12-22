#!/usr/bin/env bash
# Build target/debug/coganchor for integration tests (static musl on Linux).
set -euo pipefail

if [[ "${RUNNER_OS:-}" != Linux ]]; then
  cargo build --locked -p coganchor
  exit 0
fi

sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends musl-tools
rustup target add x86_64-unknown-linux-musl
cargo build --locked -p coganchor --target x86_64-unknown-linux-musl
mkdir -p target/debug
cp target/x86_64-unknown-linux-musl/debug/coganchor target/debug/coganchor
file target/debug/coganchor | grep -Eq 'static(ally|-pie) linked'
