"""Runs a program that can change nothing but beneath one directory, and reach no other machine.

What it is asked is random, and may be to remove `/`: neither it nor what it starts can write a file
elsewhere, or connect to anything by TCP. Without Landlock it is not run at all; one too old to
hold connections leaves those to what the requests are drawn from, which names nobody.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys

_CREATE, _ADD, _RESTRICT = 444, 445, 446
_NO_NEW_PRIVS = 38
#: The rights to change files, by the version of Landlock each came with: writing, removing,
#: making and moving.
_CHANGES = {1: 0b1_1111_1111_0010, 2: 1 << 13, 3: 1 << 14}
_CONNECTS = 1 << 1


def can() -> bool:
    """Whether this system can hold a program so."""
    if sys.platform != "linux":
        return False
    libc = ctypes.CDLL(None)
    return libc.syscall(_CREATE, None, ctypes.c_size_t(0), 1) > 0


def shut(within: str) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    version = libc.syscall(_CREATE, None, ctypes.c_size_t(0), 1)
    if version < 1:
        raise OSError(ctypes.get_errno(), "this system has no Landlock")
    # A right not asked for is one all have, but moving between directories, which is refused
    # wherever nothing says of it.
    changes = sum(right for since, right in _CHANGES.items() if since <= version)
    handled = struct.pack("=QQ", changes, _CONNECTS if version >= 4 else 0)
    if version < 4:
        handled = handled[:8]
    rules = libc.syscall(_CREATE, handled, ctypes.c_size_t(len(handled)), 0)
    if rules < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    for at in (within, "/dev"):
        with_ = os.open(at, os.O_PATH | os.O_CLOEXEC)
        rule = struct.pack("=Qi", changes, with_)
        if libc.syscall(_ADD, rules, 1, rule, 0):
            raise OSError(ctypes.get_errno(), "landlock_add_rule")
    if libc.prctl(_NO_NEW_PRIVS, 1, 0, 0, 0) or libc.syscall(_RESTRICT, rules, 0):
        raise OSError(ctypes.get_errno(), "landlock_restrict_self")


if __name__ == "__main__":
    shut(sys.argv[1])
    os.execv(sys.argv[2], sys.argv[2:])  # noqa: S606 -- the daemon a side is, in its place
