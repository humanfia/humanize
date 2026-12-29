"""Writing a file whole: beside it under a name of its own, then moved over it.

Every file coganchor keeps is read by whoever opens it next, and two `hmz` at once -- a menu
saving while a script runs, two interfaces on one home -- both write the same ones. So each is
written beside itself and moved into place, which makes a reader find the old one or the new
one and never half of each; and beside it under a name nothing else will pick, because two
writers of one fixed `.new` are one of them finding its own file already moved away. A file
only one writer may make is linked into place rather than moved, which a file already there
refuses.

Either by its path, or by its name in a directory held open (`dir_fd`): then it is written,
moved and linked there, and nothing on its way is looked up again -- how Humanize writes
outside an agent's fence where its directory was reached through no link
(:mod:`hmz.coganchor.beneath`).

A record kept a line at a time, as an epic's is, is appended to instead, each line whole in
one write (:func:`appended`); and what a file holds, or which names a directory holds, is made
to last a crash (:func:`synced`).
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import secrets
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = ["appended", "creates", "synced", "writes"]


def writes(
    at: str | os.PathLike[str],
    said: str | bytes | Iterable[bytes],
    *,
    mode: int | None = None,
    dir_fd: int | None = None,
) -> None:
    """Replaces a file with what is given, whole, and on disk before it is moved into place.

    Args:
      at: The file. The directory it is in must already be there.
      said: What it is to hold: text, written as UTF-8, bytes, or bytes a piece at a time
        for a file too big to be worth holding whole first.
      mode: The permissions it is to have. None keeps the ones it has, and gives one that
        is not there yet what the umask leaves of `0666`, as opening it would have. A mode
        is set on the file before anything is written into it, so that a key kept `0600` is
        never readable by anybody else, not even for a moment.
      dir_fd: A directory held open that `at` is a name in, or None for `at` as a path. A
        file not there yet is made `0600` in it where no `mode` is given.

    Raises:
      OSError: If it cannot be written, with nothing of the attempt left beside it.
    """
    keeps = mode
    if keeps is None:
        with contextlib.suppress(FileNotFoundError):
            keeps = stat.S_IMODE(os.stat(at, dir_fd=dir_fd).st_mode)
    beside = _written(at, said, keeps, dir_fd)
    try:
        os.replace(beside, at, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        _unlinked(beside, dir_fd)
        raise


def creates(
    at: str | os.PathLike[str],
    said: str | bytes | Iterable[bytes],
    *,
    mode: int | None = None,
    dir_fd: int | None = None,
) -> None:
    """Makes a file that is not there yet, whole, and on disk before it is linked into place.

    What :func:`writes` is for a file only one writer may make: of two making it at once, one
    makes it and the other is told so, and a reader finds it whole or not at all.

    Args:
      at: The file. The directory it is in must already be there.
      said: What it is to hold, as for :func:`writes`.
      mode: The permissions it is to have, or None for what the umask leaves of `0666`, and
        for `0600` in a `dir_fd`.
      dir_fd: As for :func:`writes`.

    Raises:
      FileExistsError: If something is at `at` already, which is left as it was.
      OSError: If it cannot be written, with nothing of the attempt left beside it.
    """
    beside = _written(at, said, mode, dir_fd)
    try:
        # The name as it is, never followed: a link put in place of what was written is linked
        # as itself, or refused where the file system links no symbolic link, and never made a
        # second name for what it leads to -- as `os.link` does by default given a directory to
        # resolve the names in, on a Mac, and from Python 3.14.
        os.link(beside, at, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    finally:
        _unlinked(beside, dir_fd)


def appended(
    at: Path, said: Mapping[str, Any], *, cut: bool = False, synced: bool = False
) -> None:
    """Appends one line to a record, whole, in one write, after a line of its own.

    How every line of a record is written, by the run and by anything beside it. A record not
    there yet is made `0600`, its user's alone whatever the umask: it holds what they asked
    for. One that is there keeps its mode.

    Where the record ends partway through a line -- what a process killed while writing it
    left -- that is cut off where `cut`, which only one that holds the epic alone may do;
    else the line written starts a line of its own rather than finishing that one, which
    would leave neither readable.

    Args:
      at: The record.
      said: What the line says.
      cut: Whether a half-written last line may be cut off.
      synced: Whether the line is to last a crash of the machine before this returns.
    """
    line = (json.dumps(said) + "\n").encode()
    held = os.open(at, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        end = os.lseek(held, 0, os.SEEK_END)
        if end and os.pread(held, 1, end - 1) != b"\n":
            if cut:
                os.ftruncate(held, at.read_bytes().rfind(b"\n") + 1)
            else:
                line = b"\n" + line
        while line:
            line = line[os.write(held, line) :]
        if synced:
            os.fsync(held)
    finally:
        os.close(held)


def synced(at: Path) -> None:
    """Makes what a file holds, or which names a directory holds, last a crash.

    A file system that syncs no directory says so, and is taken at its word.

    Raises:
      OSError: Where it cannot be synced.
    """
    held = os.open(at, os.O_RDONLY)
    try:
        os.fsync(held)
    except OSError as why:
        if why.errno not in (errno.EINVAL, errno.ENOTSUP) or not at.is_dir():
            raise
    finally:
        os.close(held)


def _written(
    at: str | os.PathLike[str],
    said: str | bytes | Iterable[bytes],
    mode: int | None,
    dir_fd: int | None,
) -> str:
    """What is given, written whole and on disk beside a file under a name of its own.

    Args:
      at: The file it is to become.
      said: What it is to hold.
      mode: The permissions it is to have, or None as for :func:`creates`.
      dir_fd: As for :func:`writes`.

    Returns:
      Where it was written, as `at` is said.

    Raises:
      OSError: If it cannot be written, with nothing of the attempt left.
    """
    beside, opened = _opened(at, dir_fd, private=mode is not None)
    try:
        with opened as writing:
            if mode is not None:
                # Exactly, which is more than the umask allows.
                os.fchmod(writing.fileno(), mode)
            if isinstance(said, str):
                writing.write(said.encode("utf-8"))
            elif isinstance(said, bytes):
                writing.write(said)
            else:
                writing.writelines(said)
            writing.flush()
            os.fsync(writing.fileno())
    except BaseException:
        _unlinked(beside, dir_fd)
        raise
    return beside


def _opened(
    at: str | os.PathLike[str], dir_fd: int | None, *, private: bool
) -> tuple[str, BinaryIO]:
    """Makes a file beside another under a name nothing else has, and opens it to write.

    Made rather than `mkstemp`'d because `mkstemp` is always `0600`, and a file with no mode
    of its own to keep is to get what the umask says -- which the kernel applies here, and
    which cannot be asked for without setting it for every thread of the process.

    Args:
      at: The file it is to replace.
      dir_fd: As for :func:`writes`.
      private: Whether it is made `0600`, as one in a `dir_fd` always is, rather than with
        what the umask leaves of `0666`.

    Returns:
      Where it is, and it open for writing.
    """
    said: str = os.fspath(at)
    head, name = os.path.split(said)
    while True:
        beside = os.path.join(head, f".{name}.{secrets.token_hex(8)}.new")  # noqa: PTH118
        try:
            if not private and dir_fd is None:
                return beside, Path(beside).open("xb")
            held = os.open(
                beside,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=dir_fd,
            )
            return beside, os.fdopen(held, "wb")
        except FileExistsError:
            continue


def _unlinked(beside: str, dir_fd: int | None) -> None:
    """Takes away what was written beside a file, where it is still there."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(beside, dir_fd=dir_fd)
