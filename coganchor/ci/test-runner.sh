#!/bin/sh
# Cargo's runner for coganchor's test executables (see ../../.cargo/config.toml): runs each
# under a runtime directory and a temporary directory of its own, so that no test reaches
# the user's `XDG_RUNTIME_DIR`, where the machine's controller and shared cog live, or the
# `hmz-<uid>` that stands in for it in the shared temporary directory. Anything else cargo
# runs, other crates' tests and `cargo run` included, starts as it is.
#
# A short name, in `/tmp` whatever the caller's `TMPDIR` is: a Unix socket's path is limited to
# 103 bytes (macOS), the tests make longer paths under these directories, and a long `TMPDIR`
# (a scratch area, a build farm's) would push them over it and change what they test.
case ${CARGO_PKG_NAME:-} in
coganchor) ;;
*) exec "$@" ;;
esac
# A test executable's file name ends in the hash cargo gives it; `cargo run`'s binary has none.
case ${1##*/} in
*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
*) exec "$@" ;;
esac
private=$(mktemp -d /tmp/h.XXXXXXXX) || exit 1
trap 'rm -rf "$private"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
XDG_RUNTIME_DIR=$private TMPDIR=$private TMP=$private TEMP=$private
export XDG_RUNTIME_DIR TMPDIR TMP TEMP
"$@"
