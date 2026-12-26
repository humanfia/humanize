"""Runs a program that can make no user namespace, whether or not its machine allows them.

Bubblewrap needs one, and so do the pseudo-terminals of a Landlock fence. So whether a machine
allows them decides which fence holds an agent and what is told of it; without them every machine
that has Landlock decides alike, as one that allows none does.
"""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import struct
import sys

#: Its name for seccomp, and its numbers of `clone`, `unshare` and `clone3`.
_MACHINES = {
    "x86_64": (0xC000003E, 56, 272, 435),
    "aarch64": (0xC00000B7, 220, 97, 435),
}
_NEW_USER = 0x10000000
_NO_NEW_PRIVS, _SET_SECCOMP, _FILTER = 38, 22, 2
_LOAD, _IS, _HAS, _RETURN = 0x20, 0x15, 0x45, 0x06
_ALLOW, _ERRNO = 0x7FFF0000, 0x00050000


class _Program(ctypes.Structure):
    _fields_ = (("len", ctypes.c_ushort), ("filter", ctypes.c_char_p))


def _confine() -> None:
    arch, clone, unshare, clone3 = _MACHINES[platform.machine()]
    # Each an operation, how many to pass over where it holds and where not, and its operand.
    steps = (
        (_LOAD, 0, 0, 4),
        (_IS, 0, 6, arch),
        (_LOAD, 0, 0, 0),
        # Its flags are in memory, which a filter cannot read; whoever is refused it uses `clone`.
        (_IS, 5, 0, clone3),
        (_IS, 1, 0, clone),
        (_IS, 0, 2, unshare),
        (_LOAD, 0, 0, 16),
        (_HAS, 2, 0, _NEW_USER),
        (_RETURN, 0, 0, _ALLOW),
        (_RETURN, 0, 0, _ERRNO | errno.ENOSYS),
        (_RETURN, 0, 0, _ERRNO | errno.EPERM),
    )
    code = b"".join(struct.pack("=HBBI", *one) for one in steps)
    program = _Program(len(steps), code)
    libc = ctypes.CDLL(None, use_errno=True)
    for args in ((_NO_NEW_PRIVS, 1, 0), (_SET_SECCOMP, _FILTER, ctypes.byref(program))):
        if libc.prctl(*args, 0, 0):
            raise OSError(ctypes.get_errno(), "prctl")


if __name__ == "__main__":
    if sys.platform == "linux":
        _confine()
    os.execv(sys.argv[1], sys.argv[1:])  # noqa: S606 -- the daemon a side is, in its place
