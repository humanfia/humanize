"""Paths Humanize acts on for an agent outside its fence, reached through no link.

What Humanize reads or writes for an agent outside its fence -- the copies a virtual home is
built with and what is written back from it (:mod:`hmz.coganchor.homes`), a file a client
reads or writes for the agent (:mod:`hmz.coganchor.agents.acp`) -- is judged where its links
lead, as the agent's fence reaches it. Then it is reached only through directories held open
from `/` one name at a time, none of them a link (:func:`unlinked`), and a file is used only
while its name there still holds the one judged (:meth:`Resolved.reopened`). So a link put in
its way after the judgement -- by a program in a directory it may write -- fails the walk
rather than leading it elsewhere. Nothing on procfs is acted on: its entries are those of the
process that reads them, never the agent's.

The counterpart of coganchor's own walk (`beneath.rs`: `unlinked` and `Resolved`).
"""

from __future__ import annotations

import contextlib
import errno
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Self

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

__all__ = ["Resolved", "unlinked"]

#: How a directory on the way is opened: to search it, never through a link. Where Python has
#: neither `O_PATH` (Linux) nor `O_SEARCH`, it is opened to read, so a directory that may be
#: searched but not read stops a path through it.
_PASSING: Final = (
    getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY))
    | os.O_DIRECTORY
    | os.O_NOFOLLOW
    | os.O_CLOEXEC
)

#: Where procfs is.
_PROC: Final = "/proc"


def unlinked(path: str, *, make: Callable[[str], bool] = lambda _at: False) -> int:
    """The directory at `path`, reached from `/` one name at a time, none of them a link.

    Args:
      path: The directory: absolute, its links already followed, and with no `..`.
      make: Whether a directory missing on the way may be made, asked with its path: it is
        made in the one before it, as held.

    Returns:
      A descriptor holding it, the caller's to close.

    Raises:
      OSError: `ELOOP` or `ENOTDIR` where a name on the way is a link or not a directory,
        `ENOENT` where one is missing and not to be made, `EINVAL` for a path that is not
        absolute or steps back, and whatever else the system said -- `EACCES` among that for
        a directory on the way that may be searched but not read, where Python opens a
        directory to read it (:data:`_PASSING`).
    """
    names = [one for one in path.split("/") if one not in ("", ".")]
    if not path.startswith("/") or ".." in names:
        raise OSError(errno.EINVAL, "not an absolute path without '..'", path)
    fd = os.open("/", _PASSING)
    at = ""
    try:
        for name in names:
            at = f"{at}/{name}"
            try:
                inner = os.open(name, _PASSING, dir_fd=fd)
            except FileNotFoundError:
                if not make(at):
                    raise
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, 0o777, dir_fd=fd)
                inner = os.open(name, _PASSING, dir_fd=fd)
            os.close(fd)
            fd = inner
    except BaseException:
        os.close(fd)
        raise
    return fd


@dataclass(frozen=True, slots=True)
class Resolved:
    """A path Humanize acts on outside a fence: where its links lead, its directory held open.

    Made by :meth:`of` and closed as a context manager. What is judged is :attr:`at`, and what
    is acted on is :attr:`name` in :attr:`dir`, never followed.

    Attributes:
      at: Where it is: its directory with every link followed, and its last name.
      dir: That directory, reached through no link and held open.
      name: Its last name, never followed.
    """

    at: str
    dir: int
    name: str

    @classmethod
    def of(
        cls,
        path: str | os.PathLike[str],
        *,
        make: Callable[[str], bool] = lambda _at: False,
    ) -> Resolved:
        """The path, every link in its directory followed, and that directory reached through none.

        Its last name is not followed: a link there is acted on as a link. To act where a link
        the user keeps leads -- a settings file a dotfiles manager links elsewhere, a home on
        another disk -- give the path with its links followed (`os.path.realpath`). A link
        put in the way after that is met by the walk, which fails.

        Args:
          path: The path, absolute.
          make: Whether a directory missing on the way to it may be made, as :func:`unlinked`
            asks it.

        Raises:
          OSError: Where its directory cannot be reached through no link, as :func:`unlinked`
            says; `EINVAL` for a path naming no file in a directory.
        """
        said: str = os.fspath(path)
        head, name = os.path.split(said)
        if name in ("", ".", ".."):
            raise OSError(errno.EINVAL, "no file to reach", said)
        real = os.path.realpath(head)
        return cls(os.path.join(real, name), unlinked(real, make=make), name)  # noqa: PTH118

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self.dir)

    def entry(self) -> os.stat_result | None:
        """What its last name is now, never followed: None where nothing is there."""
        try:
            return os.stat(self.name, dir_fd=self.dir, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def allowed(
        self, may: Callable[[str], bool], entry: os.stat_result | None = None
    ) -> bool:
        """Whether Humanize may act here for the agent: as `may` judges :attr:`at`, never on procfs.

        Args:
          may: What the agent's fence lets be reached, judging a path where its links lead.
          entry: What :meth:`entry` found here, where that is to be read or replaced.
        """
        held = [os.fstat(self.dir), *(() if entry is None else (entry,))]
        return not _procfs(self.at, held) and may(self.at)

    def reopened(self, entry: os.stat_result) -> int:
        """Its last name opened to be read, never followed, while it holds the file `entry` is.

        Args:
          entry: What :meth:`entry` found here as it was judged.

        Returns:
          A descriptor reading it, the caller's to close.

        Raises:
          OSError: `ELOOP` where the name holds another file since, and whatever else the
            system said.
        """
        fd = os.open(
            self.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=self.dir,
        )
        found = os.fstat(fd)
        if (found.st_dev, found.st_ino) != (entry.st_dev, entry.st_ino):
            os.close(fd)
            raise OSError(errno.ELOOP, "it was replaced since it was judged", self.at)
        return fd


def _procfs(at: str, held: Iterable[os.stat_result]) -> bool:
    """Whether a path is on procfs: by its name, or by the device of what holds it.

    Python reads no file system's type (`statfs`), so procfs is told by the device `/proc`
    itself is on, where that is a file system of its own rather than a directory of `/`.
    """
    if at == _PROC or at.startswith(f"{_PROC}/"):
        return True
    try:
        proc, root = Path(_PROC).stat().st_dev, Path("/").stat().st_dev
    except OSError:
        return False  # no procfs at all, as on a Mac
    return proc != root and any(one.st_dev == proc for one in held)
