"""Inspect and verify migration trees through directory descriptors."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hmz.sdk.frontend import write_whole

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

__all__ = [
    "Tree",
    "children",
    "closed",
    "directory",
    "inspect_tree",
    "lines",
    "names",
    "remove",
]

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_CHUNK = 1024 * 1024


class Tree(NamedTuple):
    """A tree's size and, when verified, its fingerprint."""

    size: int
    files: int
    omitted: int
    fingerprint: str


@contextlib.contextmanager
def directory(at: Path | str, *, parent: int | None = None) -> Generator[int]:
    """Open a directory without following links in an absolute path or a child name."""
    if parent is not None:
        fd = os.open(at, _DIRECTORY, dir_fd=parent)
    else:
        path = Path(at)
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError(f"expected an absolute migration directory: {path}")
        fd = os.open(path.anchor, _DIRECTORY)
    try:
        if parent is None:
            for part in Path(at).parts[1:]:
                opened = os.open(part, _DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = opened
        yield fd
    finally:
        os.close(fd)


def names(fd: int) -> list[str]:
    """List entries in order without resolving the directory by path again."""
    return sorted(os.listdir(fd))


def children(at: Path) -> list[str]:
    """List a real directory when it exists."""
    with (
        contextlib.suppress(FileNotFoundError, NotADirectoryError),
        directory(at) as fd,
    ):
        return names(fd)
    return []


@contextlib.contextmanager
def lines(
    at: Path | str, *, parent: int | None = None, errors: str = "strict"
) -> Generator[Iterator[str]]:
    """Read a regular text file without following links or waiting on special files."""
    path = Path(at)
    with (
        (
            contextlib.nullcontext(parent)
            if parent is not None
            else directory(path.parent)
        ) as fd,
        os.fdopen(
            os.open(path.name, _FILE, dir_fd=fd), encoding="utf-8", errors=errors
        ) as file,
    ):
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError(f"{at} is not a regular file")
        yield file


def inspect_tree(at: Path, *, verify: bool = False, copy: Path | None = None) -> Tree:
    """Inspect a tree and optionally stage its regular files and directories."""
    size = files = omitted = 0
    digest = hashlib.sha256()
    verify = verify or copy is not None
    with contextlib.ExitStack() as opened:
        source = opened.enter_context(directory(at.parent))
        destination = (
            (copy, opened.enter_context(directory(copy.parent)))
            if copy is not None
            else None
        )
        for name, mode, length, content in _walk(
            source, at.name, Path(), destination, verify=verify
        ):
            if stat.S_ISREG(mode):
                size += length
                files += 1
            elif not stat.S_ISDIR(mode):
                omitted += 1
            if verify:
                digest.update(
                    json.dumps((str(name), mode, length, content)).encode("ascii")
                )
    return Tree(size, files, omitted, digest.hexdigest() if verify else "")


def _walk(
    parent: int,
    name: str,
    relative: Path,
    copy: tuple[Path, int] | None,
    *,
    verify: bool,
) -> Iterator[tuple[Path, int, int, str]]:
    found = os.stat(name, dir_fd=parent, follow_symlinks=False)
    mode = found.st_mode
    if stat.S_ISDIR(mode):
        with contextlib.ExitStack() as opened:
            fd = opened.enter_context(directory(name, parent=parent))
            before = os.fstat(fd)
            _unchanged(found, before, relative)
            names_here = names(fd)
            staged = None
            if copy is not None:
                path, dest = copy
                saved = _at(dest, path.name)
                if saved is not None and not stat.S_ISDIR(saved.st_mode):
                    _discard(dest, path.name)
                    saved = None
                if saved is None:
                    os.mkdir(path.name, 0o700, dir_fd=dest)
                stage = opened.enter_context(directory(path.name, parent=dest))
                staged = (path, stage)
                os.fchmod(stage, 0o700)
                for extra in set(names(stage)) - set(names_here):
                    _discard(stage, extra)
            for child in names_here:
                yield from _walk(
                    fd,
                    child,
                    relative / child,
                    (staged[0] / child, staged[1]) if staged is not None else None,
                    verify=verify,
                )
            if staged is not None:
                os.fchmod(staged[1], stat.S_IMODE(mode))
                os.fsync(staged[1])
            if verify:
                _unchanged(before, os.fstat(fd), relative)
        yield relative, mode, 0, ""
    elif stat.S_ISREG(mode):
        digest = _regular(parent, name, found, copy) if verify else ""
        yield relative, mode, found.st_size, digest
    else:
        if copy is not None:
            _discard(copy[1], copy[0].name)
        link = os.readlink(name, dir_fd=parent) if verify and stat.S_ISLNK(mode) else ""
        yield relative, mode, 0, link


def _at(parent: int, name: str) -> os.stat_result | None:
    with contextlib.suppress(FileNotFoundError):
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    return None


def _discard(parent: int, name: str) -> None:
    found = _at(parent, name)
    if found is not None:
        if stat.S_ISDIR(found.st_mode):
            shutil.rmtree(name, dir_fd=parent)
        else:
            os.unlink(name, dir_fd=parent)


def _unchanged(before: os.stat_result, after: os.stat_result, at: str | Path) -> None:
    def stamp(info: os.stat_result) -> tuple[int, ...]:
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    if stamp(before) != stamp(after):
        raise OSError(f"{at} changed while it was being read")


def _staged(
    parent: int, name: str, mode: int, size: int
) -> tuple[os.stat_result | None, str]:
    before = _at(parent, name)
    if before is None or (before.st_mode, before.st_size) != (mode, size):
        return before, ""
    with os.fdopen(os.open(name, _FILE, dir_fd=parent), "rb") as file:
        _unchanged(before, os.fstat(file.fileno()), name)
        return before, hashlib.file_digest(file, "sha256").hexdigest()


def _regular(
    parent: int, name: str, found: os.stat_result, copy: tuple[Path, int] | None
) -> str:
    with os.fdopen(os.open(name, _FILE, dir_fd=parent), "rb") as reading:
        _unchanged(found, os.fstat(reading.fileno()), name)
        if copy is None:
            digest = hashlib.file_digest(reading, "sha256").hexdigest()
        else:
            path, at = copy
            mode, size = found.st_mode, found.st_size
            saved, previous = _staged(at, path.name, mode, size)
            digest = (
                hashlib.file_digest(reading, "sha256").hexdigest() if previous else ""
            )
            if not previous or previous != digest:
                reading.seek(0)
                if saved is not None and stat.S_ISDIR(saved.st_mode):
                    _discard(at, path.name)
                hashing = hashlib.sha256()

                def blocks() -> Iterator[bytes]:
                    while block := reading.read(_CHUNK):
                        hashing.update(block)
                        yield block

                write_whole(path, blocks(), mode=stat.S_IMODE(mode))
                digest = hashing.hexdigest()
                _, verified = _staged(at, path.name, mode, size)
                if verified != digest:
                    raise OSError(f"could not verify the copy of {name}")
        _unchanged(found, os.fstat(reading.fileno()), name)
    return digest


def closed(at: Path) -> Path | None:
    """The first directory that keeps a source from being deleted, as nobody may write in it."""
    may = os.W_OK | os.X_OK
    with contextlib.suppress(OSError), directory(at.parent) as parent:
        if not os.access(".", may, dir_fd=parent):
            return at.parent
        if at.is_symlink() or not at.is_dir():
            return None
        for within, directories, files, fd in os.fwalk(at.name, dir_fd=parent):
            if (directories or files) and not os.access(".", may, dir_fd=fd):
                return at.parent / within
    return None


def remove(at: Path, fingerprint: str, *, before_delete: Callable[[], None]) -> bool:
    """Verify a source, checkpoint the removal, then delete it."""
    try:
        with directory(at.parent) as parent:
            found = _at(parent, at.name)
            if found is None:
                return True
            if inspect_tree(at, verify=True).fingerprint != fingerprint:
                return False
            _unchanged(
                found, os.stat(at.name, dir_fd=parent, follow_symlinks=False), at
            )
            before_delete()
            _unchanged(
                found, os.stat(at.name, dir_fd=parent, follow_symlinks=False), at
            )
            _discard(parent, at.name)
            os.fsync(parent)
    except FileNotFoundError:
        return not os.path.lexists(at)
    return True
