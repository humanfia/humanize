"""Refs, as `load` takes them."""

from __future__ import annotations

import re
from typing import NamedTuple
from urllib.parse import urlsplit

from hmz.flows.errors import FlowRefError

from .manifests import NAME

__all__ = ["PATH", "VERSE", "Ref", "parse"]

#: The schemes a VCS ref may be fetched over.
_SCHEMES = frozenset({"https", "http", "ssh", "file", "git"})

#: The `@` that ends a repository's path and starts its rev: one that does not start a part.
_AT = re.compile(r"(?<!/)@")

#: What starts a path rather than a name.
PATH = (".", "/", "~")
#: What starts the name of a flowverse, `@theirs/review` say.
VERSE = "@"


class Ref(NamedTuple):
    """A ref, read.

    Attributes:
      url: The repository of a VCS ref, as git fetches it; None otherwise.
      rev: The ref after its `@`, or None for the repository's default branch.
      where: The flow part: a flow's name, `[@<flowverse>/]<id>`, a path, or "" for `:<key>`
        -- and for a VCS ref, the directory of the repository the flow is in, "" for its
        root.
      sub: The entry point's key after the colon, or "" for the bare form.
    """

    url: str | None
    rev: str | None
    where: str
    sub: str


def parse(ref: str) -> Ref:
    """Reads a ref.

    Raises:
      FlowRefError: For anything that is not one -- a name with a part too many among them,
        which is what a path written without the `./` before it is.
    """
    if not isinstance(ref, str) or not ref.strip():  # pyright: ignore[reportUnnecessaryIsInstance]
        raise FlowRefError(f"{ref!r} is not a flow ref")
    said = ref.strip()
    # In a path a `#` is a letter like any other.
    if said.startswith("git+") or ("#" in said and not said.startswith(PATH)):
        return _vcs(said)
    if said.startswith(":"):
        sub = said[1:]
        if not NAME.match(sub):
            raise FlowRefError(f"{ref!r}: {sub!r} is not an entry point's key")
        return Ref(None, None, "", sub)
    where, colon, sub = said.rpartition(":")
    if not colon or "/" in sub:
        where, sub = said, ""
    elif not where or not NAME.match(sub):
        raise FlowRefError(f"{ref!r} is not <flow>:<key>")
    if not where.startswith(PATH):
        _checked(where)
    return Ref(None, None, where, sub)


def _checked(name: str) -> None:
    """Refuses what is no flow's name: a part empty or hidden, or one too many.

    Raises:
      FlowRefError: For one, a path written without the `./` before it among them.
    """
    verse, flow = "official", name
    if name.startswith(VERSE):
        verse, _, flow = name.removeprefix(VERSE).partition("/")
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", verse)
        or not flow
        or flow.startswith(".")
        or "/" in flow
    ):
        raise FlowRefError(
            f"{name!r} is not a flow's name, [@<flowverse>/]<flow>; a path starts with "
            "./, / or ~"
        )


def _vcs(said: str) -> Ref:
    """Reads a pip-style VCS ref: `git+<url>[@<rev>][#<subdir>][:<key>]`.

    The directory after the `#` is where the flow is in the repository, and is the
    repository's root where there is none. A `:<key>` with no `#` is told from a port by what
    follows the colon: a name, where a port is followed by a path.
    """
    url, hashed, fragment = said.partition("#")
    if not url.startswith("git+"):
        raise FlowRefError(
            f"{said!r}: a ref naming a repository is git+<url>[@<rev>][#<subdir>][:<key>]"
        )
    url = url.removeprefix("git+")
    if hashed:
        where, colon, sub = fragment.partition(":")
    else:
        head, colon, sub = url.rpartition(":")
        if colon and NAME.match(sub) and "/" in head.partition("://")[2]:
            url, where = head, ""
        else:
            colon, sub, where = "", "", ""
    split_ = urlsplit(url)
    if split_.scheme not in _SCHEMES or not (split_.netloc or split_.scheme == "file"):
        raise FlowRefError(f"{said!r}: {url!r} is not a URL git can fetch")
    # The first `@` inside a part of the path ends the repository, so a rev after it may hold
    # a `/`, as a branch `feat/x` does; an `@` that starts a part, as `@scope` does, is the
    # path's.
    found = _AT.search(split_.path)
    path, rev = (
        (split_.path[: found.start()], split_.path[found.end() :])
        if found
        else (split_.path, "")
    )
    if not path.strip("/"):
        raise FlowRefError(f"{said!r}: {url!r} names no repository")
    where = where.strip("/")
    parts = where.split("/") if where else []
    if any(not NAME.match(one) or one.startswith(".") for one in parts) or (
        colon and not NAME.match(sub)
    ):
        raise FlowRefError(f"{said!r}: #{fragment} is not <subdir>[:<key>]")
    fetched = split_._replace(path=path, fragment="", query="").geturl()
    return Ref(fetched, rev or None, "/".join(parts), sub)
