"""A machine that can put no fence around a process, as the daemon started on it finds.

Landlock and the namespaces bubblewrap needs are the kernel's, so they are refused by it: the
daemon is started under a system-call filter that answers as a kernel without them does, which
all it starts inherits.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal.reach import daemon
from tests.support.daemons import of_this_test
from tests.support.doubles_daemon import hosting

if TYPE_CHECKING:
    from pathlib import Path

#: Runs the daemon named under the filter. The numbers of the calls refused are the same on
#: every architecture (`clone3`, `landlock_*`), but for `clone` and `unshare`, given for x86-64
#: and arm64.
_FILTERED = """\
#!{python}
import ctypes, os, struct, sys

LOAD_NR, LOAD_ARG0, EQUAL, HAS, ANSWER = 0x20, 0x20, 0x15, 0x45, 0x06
ALLOW, ERRNO, ENOSYS, EPERM = 0x7FFF0000, 0x00050000, 38, 1
NEWUSER = 0x10000000
clone, unshare = (220, 97) if os.uname().machine == "aarch64" else (56, 272)
gone = (435, 444, 445, 446)
program = [(LOAD_NR, 0, 0, 0)]
for nr in gone:
    program += [(EQUAL, 0, 1, nr), (ANSWER, 0, 0, ERRNO | ENOSYS)]
program += [
    (EQUAL, 2, 0, clone), (EQUAL, 1, 0, unshare), (ANSWER, 0, 0, ALLOW),
    (LOAD_ARG0, 0, 0, 16), (HAS, 0, 1, NEWUSER), (ANSWER, 0, 0, ERRNO | EPERM),
    (ANSWER, 0, 0, ALLOW),
]
held = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *one) for one in program))


class Program(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


libc = ctypes.CDLL(None, use_errno=True)
NO_NEW_PRIVS, SECCOMP, FILTER = 38, 22, 2
given = Program(len(program), ctypes.addressof(held))
if libc.prctl(NO_NEW_PRIVS, 1, 0, 0, 0) or libc.prctl(SECCOMP, FILTER, ctypes.byref(given), 0, 0):
    raise OSError(ctypes.get_errno(), "no filter")
os.execv({daemon!r}, [{daemon!r}, *sys.argv[1:]])
"""


def cannot_fence(at: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Has this machine unable to fence from here on.

    Its daemon is ended, and the controllers it left; any started after finds neither Landlock
    nor user namespaces.

    Args:
      at: Where the program that starts it so is written.
      monkeypatch: What sets `PATH`, on which that program is the first `hmz-daemon`.
    """
    if sys.platform != "linux":
        pytest.skip("only Linux can be told to refuse a process its fences")
    program = at / "unfenced" / daemon.BINARY
    program.parent.mkdir()
    program.write_text(
        _FILTERED.replace("{python}", sys.executable).replace(
            "{daemon!r}", repr(str(daemon.here()))
        )
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    # Else the test goes on over a machine that can fence.
    assert daemon.here() == program
    with hosting():
        pass
    for pid, name in of_this_test(os.environ["XDG_RUNTIME_DIR"]):
        if name.startswith("coganchor"):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
