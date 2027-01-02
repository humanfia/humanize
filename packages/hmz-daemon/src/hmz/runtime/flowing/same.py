"""Whether a directory of another machine may be the one at its path on this machine.

In a home both machines have from a server, or on this very machine reached as another, it is:
a mirror kept at that path would then be made over the user's own files.

It is told by looking alone. A directory has one number on every machine that has it, as far as
its file system hands on the numbers of what it serves; where that is not known, it may be.
"""

from __future__ import annotations

import ctypes
import dataclasses
import enum
import os
import posixpath
import sys
from pathlib import Path

__all__ = ["LOOK", "Another", "Seen", "Unknown", "holds", "is_another", "looks"]

#: Says the number of a directory there, and what file system it is on: on Linux by its magic
#: number, and elsewhere whether it is a disk of the machine's own. Run as `sh -c LOOK sh <path>`.
LOOK = r"""
set -- "$1/."
number=$(ls -di "$1") || exit 1
if [ "$(uname -s)" = Linux ]; then on=$(stat -f -c %t "$1")
else on=$(find "$1" -prune -fstype local); on=${on:+local}
fi
printf '%s %s\n' "${number%%/*}" "$on"
"""


class _On(enum.Enum):
    """What a file system says of the directories it holds."""

    #: A disk of the machine, or its memory: what is there is there at once.
    DISK = enum.auto()
    #: A server's, which numbers them alike on each machine, where they may be seen late.
    SERVED = enum.auto()
    #: One that may number them as it likes, or that is not known.
    UNKNOWN = enum.auto()


#: ext4, xfs, btrfs, zfs, tmpfs, ramfs, overlayfs, f2fs, jfs, reiserfs, bcachefs.
_DISKS = frozenset(
    {
        0xEF53,
        0x5846_5342,
        0x9123_683E,
        0x2FC1_2FC1,
        0x0102_1994,
        0x8584_58F6,
        0x794C_7630,
        0xF2F5_2010,
        0x3153_464A,
        0x5265_4973,
        0xCA45_1A4E,
    }
)

#: nfs, ceph, lustre, gpfs, beegfs.
_SERVED = frozenset({0x6969, 0x00C3_6400, 0x0BD0_0BD0, 0x4750_4653, 0x1983_0326})


def _of(magic: int) -> _On:
    """By the magic number `statfs(2)` gives."""
    if magic in _DISKS:
        return _On.DISK
    if magic in _SERVED:
        return _On.SERVED
    return _On.UNKNOWN


def _said(on: str) -> _On:
    if on == "local":
        return _On.DISK
    try:
        return _of(int(on, 16))
    except ValueError:
        return _On.UNKNOWN


@dataclasses.dataclass(frozen=True, slots=True)
class Another:
    """Nothing the other machine could have, whatever it has there."""


@dataclasses.dataclass(frozen=True, slots=True)
class Unknown:
    """What cannot be told from what the other machine has."""


@dataclasses.dataclass(frozen=True, slots=True)
class Seen:
    """A directory, which is another only if the other machine has another number at `at`.

    `at` is the path itself, or the last on the way to it that is here, where a server's may be
    seen late.
    """

    at: str
    number: int


def _parent(path: str) -> str:
    return posixpath.dirname(path.rstrip("/")) or "/"


def looks(path: str) -> Another | Unknown | Seen:
    """Looks at a path on this machine, which may take as long as a server does to answer."""
    # No mirror is made on any other system.
    if sys.platform != "linux":
        return Another()
    at = posixpath.normpath(path)
    while True:
        try:
            number, on = _held(at)
        except FileNotFoundError:
            if at == "/":
                return Unknown()
            at = _parent(at)
            continue
        except NotADirectoryError:
            # A file is in the way, or on it: there is no directory of anybody's.
            return Another()
        except OSError:
            return Unknown()
        if on is _On.UNKNOWN:
            return Unknown()
        if on is _On.DISK and at != posixpath.normpath(path):
            return Another()
        return Seen(at, number)


def holds(root: str, path: str) -> bool:
    """Whether what is kept at `path`, which need not be there yet, is in the directory `root`.

    Both are of this machine, and each may be spelled any way: through a link, say.
    """
    if _is_under(path, root):
        return True
    try:
        real_root = Path(root).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    for one in (Path(path), *Path(path).parents):
        try:
            real = one.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        return real.is_relative_to(real_root)
    return False


def _is_under(path: str, root: str) -> bool:
    """Whether `path` is `root` or below it, as they are written."""
    path, root = posixpath.normpath(path), posixpath.normpath(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def _held(at: str) -> tuple[int, _On]:
    """The number of a directory and what it is on.

    It is opened, by which what a server last said of it is asked again, wherever this user
    may.
    """
    try:
        fd = os.open(at, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except PermissionError:
        number = Path(at).stat().st_ino
        return number, _of(_magic(at, None))
    try:
        return os.fstat(fd).st_ino, _of(_magic(None, fd))
    finally:
        os.close(fd)


class _Statfs(ctypes.Structure):
    # Linux's `struct statfs` begins with its magic number, a word wide; the rest is room.
    _fields_ = (("f_type", ctypes.c_long), ("rest", ctypes.c_byte * 256))


def _magic(path: str | None, fd: int | None) -> int:
    """The magic number of the file system a path, or an open descriptor, is on."""
    # The C library this process has loaded already: finding it by name would run programs.
    libc = ctypes.CDLL(None, use_errno=True)
    held = _Statfs()
    if fd is not None:
        failed = libc.fstatfs(fd, ctypes.byref(held))
    else:
        failed = libc.statfs(os.fsencode(path or "/"), ctypes.byref(held))
    if failed:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code) if code else "statfs failed", path)
    # Of 32 bits, wherever it is held in more.
    return held.f_type & 0xFFFF_FFFF


def is_another(number: int, said: str) -> bool:
    """Whether what :data:`LOOK` said of the directory seen here is another on that machine."""
    words = said.split()
    try:
        there = int(words[0]) if words else None
    except ValueError:
        there = None
    on = _said(words[1]) if len(words) > 1 else _On.UNKNOWN
    return there is not None and there != number and on is not _On.UNKNOWN
