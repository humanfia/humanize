#!/bin/sh
# Cargo's runner for coganchor's test executables (see ../../.cargo/config.toml): runs each
# under a runtime directory and a temporary directory of its own, so that no test reaches
# the user's `XDG_RUNTIME_DIR`, where the machine's controller and shared cog live, or the
# `hmz-<uid>` that stands in for it in the shared temporary directory. One of hmz-daemon's has a
# runtime directory of its own too, where it would have none. Anything else cargo runs, other
# crates' tests and `cargo run` included, starts as it is.
#
# A short name, in `/tmp` whatever the caller's `TMPDIR` is: a Unix socket's path is limited to
# 103 bytes (macOS), the tests make longer paths under these directories, and a long `TMPDIR`
# (a scratch area, a build farm's) would push them over it and change what they test. The
# price: a test no longer runs under a `TMPDIR` the caller chose, so what depends on its
# filesystem (NFS, say) is not covered by `cargo test` -- run the executable by hand for that.
case ${CARGO_PKG_NAME:-} in
coganchor) ;;
hmz-daemon) [ -z "${XDG_RUNTIME_DIR:-}" ] || exec "$@" ;;
*) exec "$@" ;;
esac
# A test executable's file name ends in the hash cargo gives it; `cargo run`'s binary has none.
case ${1##*/} in
*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
*) exec "$@" ;;
esac
if [ "$CARGO_PKG_NAME" = coganchor ]; then
    private=$(mktemp -d /tmp/h.XXXXXXXX) || exit 1
    TMPDIR=$private TMP=$private TEMP=$private
    export TMPDIR TMP TEMP
else
    # Not in `/tmp`: a fence that keeps the machine directory out could not have it written.
    mkdir -p "$HOME/.cache" && private=$(mktemp -d "$HOME/.cache/h.XXXXXX") || exit 1
fi
XDG_RUNTIME_DIR=$private
export XDG_RUNTIME_DIR
# What a test left running is ended first: one just starting as its directories go would make the
# `/tmp/hmz-<uid>` that every Humanize without them shares, and refuses its fences for.
leaves() {
    for one in $(grep -lsF -- "$private" /proc/[0-9]*/environ | cut -d/ -f3); do
        kill -KILL "$one" 2>/dev/null
    done
    rm -rf "$private"
}
trap leaves EXIT
# The executable runs as a foreground child, so that it keeps the terminal, its stdin and its
# signals as anywhere else (a shell starts a background command with SIGINT ignored, and
# dash cannot undo it), and this script is the one waiting. A signal for the group reaches
# both; one sent to this script alone is acted on once the executable has ended, with the
# status a shell gives it (129 for HUP): a portable `sh` cannot pass it on in the meantime.
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
"$@"
