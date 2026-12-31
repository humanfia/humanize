"""Paths Humanize acts on for an agent outside its fence, reached through no link.

What Humanize reads or writes for an agent outside its fence -- the copies a virtual home is
built with and what is written back from it (:mod:`hmz.coganchor.homes`), a file a client
reads or writes for the agent (:mod:`hmz.coganchor.agents.acp`), a directory copied for its CLI
to load (:func:`copied`), a file of a conversation copied for it (:func:`brought`) -- is judged
where its links lead, as the agent's fence reaches it.
Then it is reached only through directories held open from `/` one name at a time, none of them
a link (:func:`unlinked`), and a file is used only while its name there still holds the one
judged (:meth:`Resolved.reopened`). So a link put in its way after the judgement -- by a program
in a directory it may write -- fails the walk rather than leading it elsewhere. Nothing on
procfs is acted on: its entries are those of the process that reads them, never the agent's.
Nor is anything under a Mac's `/dev/fd` or `/.vol` (:data:`_OWN`), each told by its device and
inode however a path spells it.

Nor is one of Humanize's own stores reached under a name other than its own: in another case
or another Unicode form on a volume that folds them, as a Mac's does, or through a hard link
to a store that is a file. Each directory held on the way, and the file, is told from
Humanize's stores by its device and inode (:func:`hmz.coganchor.fence.stores`), and a path
that is or lies in one is judged again as that store names it (:meth:`Resolved.allowed`):
what the fence keeps the agent from there, it keeps the agent from however the path is
spelled.

What Humanize reads for itself out of a directory an agent's fence may write -- the files of a
session where its CLI keeps them, read into a trace or a bundle -- is read only as a regular
file reached from `/` through no link at all (:func:`opened`; :func:`reached` says whether a
path is one): a link left there is no file of the session's, wherever it leads.

The counterpart of coganchor's own walk (`beneath.rs`: `unlinked` and `Resolved`), and of the
judge it acts by (`fence::Outside`).
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Self

from hmz.coganchor._internal.atomic import creates, writes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

__all__ = ["Resolved", "brought", "copied", "opened", "reached", "unlinked"]

#: What a file or a directory is, whatever names it: its device and its inode.
type _Identity = tuple[int, int]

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

#: What names this process's own open files, or a file by its inode, rather than a path of the
#: agent's: on a Mac, `/dev/fd` and `/.vol`. Nothing elsewhere, where `/.vol` may be anybody's
#: directory and `/dev/fd` leads to procfs.
_OWN: Final[tuple[str, ...]] = ("/dev/fd", "/.vol") if sys.platform == "darwin" else ()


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
    fd, _ = _walked(path, lambda at, _way: make(at))
    return fd


def _walked(
    path: str, make: Callable[[str, Sequence[_Identity]], bool]
) -> tuple[int, tuple[_Identity, ...]]:
    """:func:`unlinked`, with what each directory it held on the way was.

    Args:
      path: The directory, as :func:`unlinked` takes it.
      make: Whether a directory missing on the way may be made, asked with its path and what
        each directory held on the way to it was, from `/` to the one it would be made in.

    Returns:
      A descriptor holding the directory, the caller's to close; and what each directory held
      on the way was, from `/` to it.
    """
    names = [one for one in path.split("/") if one not in ("", ".")]
    if not path.startswith("/") or ".." in names:
        raise OSError(errno.EINVAL, "not an absolute path without '..'", path)
    fd = os.open("/", _PASSING)
    at = ""
    try:
        way = [_identity(os.fstat(fd))]
        for name in names:
            at = f"{at}/{name}"
            try:
                inner = os.open(name, _PASSING, dir_fd=fd)
            except FileNotFoundError:
                if not make(at, tuple(way)):
                    raise
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, 0o777, dir_fd=fd)
                inner = os.open(name, _PASSING, dir_fd=fd)
            os.close(fd)
            fd = inner
            way.append(_identity(os.fstat(fd)))
    except BaseException:
        os.close(fd)
        raise
    return fd, tuple(way)


@dataclass(frozen=True, slots=True)
class Resolved:
    """A path Humanize acts on outside a fence: where its links lead, its directory held open.

    Made by :meth:`of` and closed as a context manager. What is judged is :attr:`at`, and what
    is acted on is :attr:`name` in :attr:`dir`, never followed.

    Attributes:
      at: Where it is: its directory with every link followed, and its last name.
      dir: That directory, reached through no link and held open.
      name: Its last name, never followed.
      way: What each directory held on the way to :attr:`dir` was, by device and inode: one
        for `/` and one for each name of :attr:`at` before the directory's own.
    """

    at: str
    dir: int
    name: str
    way: tuple[_Identity, ...] = ()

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
          make: Whether a directory missing on the way to it may be made, asked as
            :meth:`allowed` asks what it is given: with the path, and with every name one of
            Humanize's stores gives it, by what the directories held on the way to it are.

        Raises:
          OSError: Where its directory cannot be reached through no link, as :func:`unlinked`
            says; `EINVAL` for a path naming no file in a directory.
        """
        said: str = os.fspath(path)
        head, name = os.path.split(said)
        if name in ("", ".", ".."):
            raise OSError(errno.EINVAL, "no file to reach", said)
        real = os.path.realpath(head)

        def making(at: str, way: Sequence[_Identity]) -> bool:
            return all(make(one) for one in _named(at, _prefixed(at, way)))

        held, way = _walked(real, making)
        return cls(os.path.join(real, name), held, name, way[:-1])  # noqa: PTH118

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
        """Whether Humanize may act here for the agent, never on procfs: as `may` judges it.

        Nor under a Mac's `/dev/fd` or `/.vol` (:data:`_OWN`), told by what each directory held
        on the way, or the file, is.

        `may` judges :attr:`at`, and every other name one of Humanize's stores gives it: where
        the file, :attr:`dir` or a directory on the way to it (:attr:`way`) is a store, told by
        device and inode, `at` again with that store's own name for it. So a path naming a
        store in another case, on a volume that folds case, is judged as the store itself is,
        and a hard link to a store that is a file as that store. Where a store is there but
        cannot be looked at, it could be any of them: `may` judges the store itself too.

        Args:
          may: What the agent's fence lets be reached, judging a path where its links lead.
          entry: What :meth:`entry` found here, where that is to be read or replaced.
        """
        held = [os.fstat(self.dir), *(() if entry is None else (entry,))]
        if _procfs(self.at, held) or _own([*self.way, *map(_identity, held)]):
            return False
        way = [
            *_prefixed(self.at, self.way),
            (os.path.dirname(self.at), _identity(held[0])),  # noqa: PTH120
            *(() if entry is None else ((self.at, _identity(entry)),)),
        ]
        return all(may(one) for one in _named(self.at, way))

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


def copied(source: str, into: Path, may: Callable[[str], bool]) -> None:
    """Copies the directory at `source` to `into`, which is not there yet, for an agent.

    Each directory, file and link in it is reached through no link, judged as
    :meth:`Resolved.allowed` judges it, and copied only where `may` lets the agent read it:
    nothing on procfs, and none of Humanize's stores where `may` keeps the agent from them,
    as the judge of a protected fence does. A file is read while its name still holds what was
    judged; a link is copied as a link, never followed by the copy, where `may` lets the agent
    read what it leads to. So a link put in the way, before or while it is copied, leads the
    copy nowhere the agent could not read itself. A file keeps
    its mode and times; a directory its mode, with its owner's bits added, so that this user
    can read, change and take away the copy. Walked one directory at a time, however deep.

    Args:
      source: The directory: absolute, with no `..`, its links followed where they are the
        user's (`os.path.realpath`).
      into: Where the copy goes, in a directory no fenced program changes.
      may: What the agent's fence lets be read, judging a path where its links lead.

    Raises:
      PermissionError: Where `may` keeps the agent from `source` itself.
      OSError: `ENOTDIR` where `source` is no directory, `EINVAL` where something in it is
        neither a directory, a regular file nor a link, such as a named pipe, and whatever else
        the system said where it cannot be reached through no link or a file in it cannot be
        read or written.
    """

    def held(at: str, kind: int) -> tuple[int, os.stat_result] | None:
        # What is at `at` opened to be read where it is of `kind` and may be read: None else.
        with Resolved.of(at) as found:
            seen = found.entry()
            if seen is None or stat.S_IFMT(seen.st_mode) != kind:
                return None
            if not found.allowed(may, seen):
                return None
            return found.reopened(seen), seen

    def linked(at: str) -> str | None:
        # Where the link at `at` points, where it is still a link and may be read: None else.
        with Resolved.of(at) as found:
            seen = found.entry()
            if seen is None or not stat.S_ISLNK(seen.st_mode):
                return None
            if not found.allowed(may, seen):
                return None
            return os.readlink(found.name, dir_fd=found.dir)

    def file(to: Path, fd: int, seen: os.stat_result) -> None:
        with os.fdopen(fd, "rb") as reading:
            made = os.open(
                to,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
            with os.fdopen(made, "wb") as writing:
                for chunk in iter(lambda: reading.read(1 << 20), b""):
                    writing.write(chunk)
                writing.flush()
                os.fchmod(made, stat.S_IMODE(seen.st_mode))
                os.utime(made, ns=(seen.st_atime_ns, seen.st_mtime_ns))

    with Resolved.of(source) as found:
        seen = found.entry()
        if seen is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), source)
        if not stat.S_ISDIR(seen.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), source)
        if not found.allowed(may, seen):
            raise PermissionError(
                errno.EACCES, "its fence keeps the agent from it", source
            )
        first = found.reopened(seen), seen
    # Each directory still to copy, and where to; held open only while it is listed.
    pending: list[tuple[str, Path, tuple[int, os.stat_result] | None]] = [
        (source, into, first)
    ]
    while pending:
        at, to, opened = pending.pop()
        if opened is None and (opened := held(at, stat.S_IFDIR)) is None:
            continue  # what the agent may not read, or changed since, is left out
        fd, mode = opened[0], stat.S_IMODE(opened[1].st_mode)
        try:
            to.mkdir(mode=0o700)
            to.chmod(mode | stat.S_IRWXU)
            names = sorted(os.listdir(fd))  # noqa: PTH208 -- by descriptor, not by path
            kinds = [
                stat.S_IFMT(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
                for name in names
            ]
        finally:
            os.close(fd)
        for name, kind in zip(names, kinds, strict=True):
            there = f"{at}/{name}"
            if kind == stat.S_IFDIR:
                pending.append((there, to / name, None))
            elif kind == stat.S_IFLNK:
                if (target := linked(there)) is not None:
                    (to / name).symlink_to(target)
            elif kind == stat.S_IFREG:
                if (inner := held(there, kind)) is not None:
                    file(to / name, *inner)
            else:
                raise OSError(
                    errno.EINVAL,
                    "neither a directory, a regular file nor a link",
                    there,
                )


def brought(
    source: str | os.PathLike[str],
    into: str | os.PathLike[str],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
    *,
    replace: bool = False,
) -> None:
    """Copies the file at `source` to `into`, from where an agent may read to where it may write.

    The file is reached through no link -- a link at its name is never followed, and only a
    regular file is copied -- judged where it is by `readable` (:meth:`Resolved.allowed`), and
    read while its name still holds the file judged (:meth:`Resolved.reopened`). Where it goes is
    judged where its links lead by `writable`, which also says whether a directory missing on the
    way may be made, and it is written there through no link, whole, before it is put in place
    (:mod:`hmz.atomic`): where nothing is there yet, or, where `replace`, over what is. It keeps
    its mode, and its times where they can be set once it is in place.

    Args:
      source: The file, absolute: the links in its directory followed, its own name never.
      into: Where the copy goes, absolute.
      readable: What the agent may read, judging a path where its links lead.
      writable: What it may write, judging a path where its links lead.
      replace: Whether to write over what is at `into`, rather than refuse it.

    Raises:
      PermissionError: Where `readable` keeps the agent from `source`, or `writable` from `into`.
      FileNotFoundError: Where `source` is not there, or a directory missing on the way to
        `into` is not one `writable` lets be made.
      FileExistsError: Where something is at `into` already, and it is not to be replaced.
      OSError: `ELOOP` where `source` is a link, `EINVAL` where it is neither that nor a regular
        file, and whatever else the system said.
    """
    with Resolved.of(source) as found:
        seen = _regular(found)
        if not found.allowed(readable, seen):
            raise PermissionError(errno.EACCES, "the agent may not read it", found.at)
        with Resolved.of(into, make=writable) as target:
            if not target.allowed(writable, target.entry()):
                raise PermissionError(
                    errno.EACCES, "the agent may not write it", target.at
                )
            with os.fdopen(found.reopened(seen), "rb") as reading:
                (writes if replace else creates)(
                    target.name,
                    iter(lambda: reading.read(1 << 20), b""),
                    mode=stat.S_IMODE(seen.st_mode),
                    dir_fd=target.dir,
                )
            # The copy is in place, and stays the copy made where its times cannot be set.
            with contextlib.suppress(OSError):
                os.utime(
                    target.name,
                    dir_fd=target.dir,
                    follow_symlinks=False,
                    ns=(seen.st_atime_ns, seen.st_mtime_ns),
                )


def opened(path: str | os.PathLike[str]) -> int:
    """The regular file at `path`, reached from `/` through no link, opened to be read.

    No name on the way to it is a link, nor its own: what lies in a directory an agent's fence
    may write is read as itself, never as what a link there leads to. Its directory is held as
    it is reached (:meth:`Resolved.of`), and the file opened while its name still holds what was
    found there (:meth:`Resolved.reopened`), so a link put in the way meanwhile fails the
    reading rather than leading it.

    Args:
      path: The file, absolute. A directory the user keeps behind a link -- a CLI's home a
        dotfiles manager links elsewhere -- is given with its links followed
        (`os.path.realpath`), and the file as it lies under it.

    Returns:
      A descriptor reading it, the caller's to close.

    Raises:
      OSError: `ELOOP` where a name on the way to it or its own is a link, or `path` is not the
        file's own -- relative, or stepping back --; `EINVAL` where it is no regular file;
        `ENOENT` where it is not there; and whatever else the system said.
    """
    said = os.fspath(path)
    with Resolved.of(said) as found:
        return found.reopened(_reached(found, said))


def reached(path: str | os.PathLike[str]) -> bool:
    """Whether `path` is a regular file reached from `/` through no link, as :func:`opened` reads.

    The file itself is not opened: a database this process holds open through SQLite keeps its
    locks. And it is as it stands when asked: what opens it by its name afterwards -- SQLite,
    a database -- opens whatever stands there then. Where the reading can be done on a
    descriptor, it is done on the one :func:`opened` answers.
    """
    said = os.fspath(path)
    try:
        with Resolved.of(said) as found:
            _reached(found, said)
    except OSError:
        return False
    return True


def _reached(found: Resolved, said: str) -> os.stat_result:
    """What is at `found`'s name, where `said` reaches a regular file there through no link.

    Raises:
      OSError: As :func:`opened` says.
    """
    if found.at != said:
        raise OSError(errno.ELOOP, "reached through a link", said)
    return _regular(found)


def _regular(found: Resolved) -> os.stat_result:
    """What is at `found`'s name, never followed, where that is a regular file.

    Raises:
      FileNotFoundError: Where nothing is there.
      OSError: `ELOOP` where a link is there, and `EINVAL` where something else is that is no
        regular file.
    """
    seen = found.entry()
    if seen is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), found.at)
    if not stat.S_ISREG(seen.st_mode):
        why = errno.ELOOP if stat.S_ISLNK(seen.st_mode) else errno.EINVAL
        raise OSError(why, "not a regular file reached through no link", found.at)
    return seen


def _identity(seen: os.stat_result) -> _Identity:
    return seen.st_dev, seen.st_ino


def _prefixed(path: str, way: Sequence[_Identity]) -> list[tuple[str, _Identity]]:
    """What each directory on the way down `path` was, with `path`'s name for it: `way` from `/`."""
    names = [one for one in path.split("/") if one]
    return [("/" + "/".join(names[:depth]), one) for depth, one in enumerate(way)]


def _named(at: str, held: Iterable[tuple[str, _Identity]]) -> list[str]:
    """`at`, and every other name Humanize's stores give it, by what is held on the way to it.

    Args:
      at: The path, its directory's links followed.
      held: What each directory on the way to it, or the file itself, was, with the name `at`
        gives it there.

    Returns:
      `at` first; then, where one of them is a store, `at` with that store's name, its links
      followed, in place of that part of it; and each store there but not to be looked at.
    """
    known, unknown = _stores()
    names = [at]
    for there, identity in held:
        rest = at[len(there) :].lstrip("/")
        for store in known.get(identity, ()):
            named = os.path.realpath(store)
            if named != there:
                names.append(os.path.join(named, rest) if rest else named)  # noqa: PTH118
    return list(dict.fromkeys([*names, *unknown]))


def _stores() -> tuple[dict[_Identity, list[str]], list[str]]:
    """Humanize's stores here, by what each is where its links lead; and those not to be told.

    One that is not there is neither; one there that cannot be looked at could be anything.
    """
    from hmz.coganchor.fence import stores

    known: dict[_Identity, list[str]] = {}
    unknown: list[str] = []
    for store in stores():
        try:
            seen = Path(store).stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            unknown.append(store)
            continue
        known.setdefault(_identity(seen), []).append(store)
    return known, unknown


def _own(held: Iterable[_Identity]) -> bool:
    """Whether a directory held on the way to a path, or what is there, is one of :data:`_OWN`."""
    own: set[_Identity] = set()
    for one in _OWN:
        try:
            own.add(_identity(Path(one).stat()))
        except (FileNotFoundError, NotADirectoryError):
            continue  # not on this machine; anything else is raised, and nothing acted on
    return any(identity in own for identity in held)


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
