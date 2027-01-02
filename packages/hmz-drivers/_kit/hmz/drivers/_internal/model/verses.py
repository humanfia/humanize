"""Where the drivers of flowverses are, and how the source a manifest names one by is read."""

from __future__ import annotations

import posixpath
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

__all__ = ["KEPT", "git_parts", "inside"]

#: The directory of Humanize's data directory every flowverse is kept in, each in one of its
#: own, named for it.
KEPT = "flowverses"

#: The schemes a git URL may be fetched over.
_GIT = frozenset({"https", "http", "ssh", "git", "file"})

#: The `@` that ends a repository's path and starts its ref: one that does not start a part.
_AT = re.compile(r"(?<!/)@")


def inside(said: str, whole: str) -> str:
    """A relative directory, normalised, once it is known not to climb out of where it starts.

    Raises:
      ValueError: For an absolute one, or one with a `..` in it.
    """
    if "\\" in said:
        raise ValueError(f"{whole!r}: {said!r} is written with /, not \\")
    written = PurePosixPath(said)
    if written.is_absolute() or ".." in written.parts:
        raise ValueError(f"{whole!r}: {said!r} is not a directory inside the root")
    return posixpath.normpath(said) if said else "."


def git_parts(said: str) -> tuple[str, str | None, str]:
    """Reads `git+<scheme>://<repository>[@<ref>][#<directory>]`."""
    url, _, fragment = said.removeprefix("git+").partition("#")
    split = urlsplit(url)
    if split.scheme not in _GIT or not (split.netloc or split.scheme == "file"):
        raise ValueError(f"{said!r}: {url!r} is not a URL git can fetch")
    # The first `@` inside a part of the path ends the repository, so a ref after it may hold
    # a `/`, as a branch `feat/x` does; an `@` that starts a part, as `@scope` does, is the
    # path's.
    found = _AT.search(split.path)
    at = found is not None
    path, ref = (
        (split.path[: found.start()], split.path[found.end() :])
        if found
        else (split.path, "")
    )
    if not path.strip("/"):
        raise ValueError(f"{said!r} names no repository")
    if at and not ref:
        raise ValueError(f"{said!r} has an @ with no ref after it")
    where = inside(fragment.strip("/"), said)
    fetched = split._replace(path=path, fragment="").geturl()
    return fetched, ref or None, "" if where == "." else where
