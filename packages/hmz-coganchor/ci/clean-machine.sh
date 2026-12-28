#!/bin/sh
# What a container of in-container.sh runs: a command, once the machine is seen to have what the tests
# want of it.
#
#   clean-machine.sh [--unfenced] -- COMMAND [ARGUMENT...]
set -eu

# Ends with whoever waits for it, whose end is that of the input. Not a child of the command, which
# would find one that it never started.
(
  {
    cat
    kill -KILL "$$"
  } <&3 >/dev/null 2>&1 &
) 3<&0 </dev/null
exec </dev/null

# Short, for the sockets in it, and not in /tmp, which a fence that keeps it out could not write then.
export XDG_RUNTIME_DIR="$HOME/.cache/r"
mkdir -p "$HOME/.cache"
mkdir -m 700 "$XDG_RUNTIME_DIR"

checks=
if [ "$1" = --unfenced ]; then
  checks=--unfenced
  shift
fi
shift
/usr/bin/python3 "$(dirname "$0")/preflight.py" $checks
exec "$@"
