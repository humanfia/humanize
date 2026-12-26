#!/usr/bin/env bash
# Checks a program built for Linux as it is to be shipped, and strips it:
#   CARGO_PROFILE_RELEASE_STRIP=none cargo zigbuild --release -p <crate> --target <target>
#   .github/scripts/static-program.sh target/<target>/release/<crate>
# It is to be static, and to take its memory from musl's own allocator, which only its symbols
# tell. From 0.16 on, Zig puts one of its own in the place of musl's, which gives no memory back:
# a daemon or a runner grows with every epic it has run.
set -euo pipefail

program=$1
if ! file "$program" | grep -E 'static(ally|-pie) linked' >/dev/null; then
  echo "$program is not linked statically" >&2
  exit 1
fi
symbols=$(nm "$program")
if ! grep -E ' __malloc_alloc_meta$' >/dev/null <<<"$symbols"; then
  echo "$program does not have musl's own allocator: which ziglang linked it?" >&2
  exit 1
fi
# Rust's own objcopy strips a program of any architecture, and finds its library beside rustc's.
host=$(rustc -vV | sed -n 's/^host: //p')
rust=$(rustc --print sysroot)
LD_LIBRARY_PATH=$rust/lib "$rust/lib/rustlib/$host/bin/rust-objcopy" --strip-all "$program"
