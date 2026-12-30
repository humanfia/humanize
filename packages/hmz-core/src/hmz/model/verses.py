"""What a flow is called, and what the places flows come from are called and laid out as.

A flowverse is a directory or an archive described by an `hmz.toml`, listing flows it holds
and flows it points at. Humanize's own are said bare, by the `id` their `hmz.toml` gives
them -- `ralph_loop` -- and every other place's after an `@` and its name: `@theirs/review`,
`@local/scheduler`. A flow with several entry points names one after a colon:
`humanize1:gen-plan`.

Here, at the bottom, because every end spells them: the interface draws a flow's name and
reads one typed back, a command line takes one after `-f`, the daemon answers with them, and
the runtime finds the flow each one names. None of that should need the runtime that keeps
the clones to put a name together or take one apart. Which places there are, and what each
holds, is the runtime's (:mod:`hmz.runtime.flowing.verses`); this is only how they are said.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import unquote, unquote_to_bytes, urlsplit

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

__all__ = [
    "AT",
    "FLOWS",
    "INSTALLED",
    "KEPT",
    "LOCAL",
    "MINE",
    "NAMED",
    "OFFICIAL",
    "USER",
    "called",
    "downloaded",
    "fetched_at",
    "git_parts",
    "inside",
    "kept_at",
    "lookup_order",
    "pathed",
    "placed",
    "plain",
    "renamed",
    "split",
    "tilded",
    "url_key",
]

#: What Humanize's own flows are listed under: always listed, whether or not it has been
#: fetched, and the one flowverse whose flows are said bare.
OFFICIAL = "official"

#: What the flows of your own are listed under: this project's, and the ones in Humanize's
#: data directory. Flowverses like any other, except that nothing fetches them.
LOCAL = "local"
USER = "user"

#: The order in which the two appear in a list of flows.
MINE = (LOCAL, USER)

#: What a path starts with, which is how it is told from a flow's name: nothing else is one.
_PATHED = (".", "/", "~")

#: The directory of Humanize's data directory the flows of your own are kept in.
FLOWS = "flows"

#: The directory of Humanize's data directory every flowverse is kept in, each in one of its
#: own, named for it.
KEPT = "flowverses"

#: The directory of installed flows, separate from every fetched copy of the index.
INSTALLED = "installed"

#: What a flowverse may be called: one directory name, and one that cannot climb out of the
#: directory they are kept in.
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

#: What a flow's name starts with where it is of a flowverse other than `official`, whose own
#: are said bare: `@theirs/review`, `@local/scheduler`.
AT = "@"

#: The schemes a git URL may be fetched over.
_GIT = frozenset({"https", "http", "ssh", "git", "file"})

#: The `@` that ends a repository's path and starts its ref: one that does not start a part.
_AT = re.compile(r"(?<!/)@")


def tilded(at: Path, home: Path) -> str:
    """A path as a person writes it: under the home directory, from `~`.

    Args:
      at: The path, absolute.
      home: The home directory, as `~` expands; a path that is not absolute where there is
        no home behind the `~`.

    Returns:
      It, with a leading home directory written `~`; as it is where there is no home.
    """
    if home.is_absolute() and at.is_relative_to(home) and at != home:
        return f"~/{at.relative_to(home).as_posix()}"
    return str(at)


def kept_at(name: str) -> PurePosixPath:
    """Where one flowverse is kept, in Humanize's data directory.

    What was fetched of it, and what was installed out of it.

    Raises:
      ValueError: If the name is not one a flowverse may have -- a name is a directory, and
        one that climbs out of this one is not a name.
    """
    if not NAMED.match(name):
        raise ValueError(
            f"{name!r} is not a flowverse name: letters, digits, dot, dash and underscore, "
            "starting with a letter or a digit"
        )
    return PurePosixPath(KEPT, name)


def downloaded(url: str) -> str:
    """The name an archive downloaded from a URL is kept under: its own, which says its kind."""
    return PurePosixPath(unquote(urlsplit(url).path)).name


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
        raise ValueError(f"{plain(said)!r}: {plain(url)!r} is not a URL git can fetch")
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
        raise ValueError(f"{plain(said)!r} names no repository")
    if at and not ref:
        raise ValueError(f"{plain(said)!r} has an @ with no ref after it")
    if ref.startswith("-"):
        raise ValueError(f"{plain(said)!r} has an @ with an option of git after it")
    where = inside(fragment.strip("/"), said)
    fetched = split._replace(path=path, fragment="").geturl()
    return fetched, ref or None, "" if where == "." else where


def url_key(url: str, *, resolve: Callable[[Path], Path]) -> str:
    """The source of a download or clone, including any Git ref and subdirectory.

    The caller resolves local repository links on the machine keeping the clone.
    """
    git = git_parts(url.strip()) if url.startswith("git+") else None
    parts = urlsplit(git[0] if git else url)
    parts = parts._replace(netloc=parts.netloc.rpartition("@")[2].lower())
    if git is None:
        return parts.geturl()
    _, ref, directory = git
    repo = parts.path.rstrip("/")
    if parts.scheme == "file":
        local = resolve(Path(os.fsdecode(unquote_to_bytes(repo))))
        repo = urlsplit(local.as_uri()).path
    elif parts.hostname == "github.com":
        # GitHub accepts either spelling. Other servers and local disks can have
        # two separate repositories named "team" and "team.git".
        repo = repo.removesuffix(".git")
    if ref:
        repo += f"@{ref}"
    return "git+" + parts._replace(path=repo, fragment=directory).geturl()


def fetched_at(
    name: str, url: str, *, resolve: Callable[[Path], Path]
) -> PurePosixPath:
    """Where this source's clone or archive is kept under the data directory."""
    kept = kept_at(name)
    key = url_key(url, resolve=resolve)
    digest = hashlib.blake2b(key.encode(), digest_size=16).hexdigest()
    if url.startswith("git+"):
        return kept / "clones" / digest
    return kept / "downloads" / digest / downloaded(url)


def lookup_order[T](verses: Mapping[str, T]) -> list[T]:
    """Flowverses in bare name lookup order, given each by name in offer order.

    Only the user's own flows and installed copies can answer a bare name.
    """
    return [verses[USER], *(one for name, one in verses.items() if name not in MINE)]


def called(verse: str, flow: str) -> str:
    """What a flow is called, given its flowverse and what that flowverse calls it.

    Args:
      verse: The flowverse.
      flow: The flow as it lists it, its id -- `review` -- and `:<key>` after it for one entry
        point of a flow that has several.

    Returns:
      The name as it is for `official`, and after `@<flowverse>/` for every other one.
    """
    return flow if verse == OFFICIAL else f"{AT}{verse}/{flow}"


def pathed(said: str) -> bool:
    """Whether what names a flow is a path to one rather than its name: `./x`, `/x`, `~/x`."""
    return said.startswith(_PATHED)


def placed(flow: str) -> bool:
    """Whether a flow is named by where it is, a path or a repository, rather than as offered.

    Read as a flow ref is read: a repository is `git+...`, or anything with a `#`; a path is
    `./x`, `/x` or `~/x`, with an entry point's `:<key>` after it or not. A name, such as
    `goal` or `@local/review:main`, is neither, whatever is on disk.

    Args:
      flow: The flow, as it is written.
    """
    said = flow.strip()
    return pathed(said) or said.startswith("git+") or "#" in said


def split(name: str) -> tuple[str, str]:
    """A flow's name, as :func:`called` makes one, into its flowverse and what that one calls it.

    Args:
      name: `[@<flowverse>/]<flow>`, without the `:<key>`.

    Returns:
      The two: `@theirs/review` is `theirs` and `review`, and a name with no `@` is
      `official`'s.

    Raises:
      ValueError: For what is no such name: a part empty or hidden, or one too many.
    """
    verse, flow = OFFICIAL, name
    if name.startswith(AT):
        verse, _, flow = name.removeprefix(AT).partition("/")
    parts = flow.split("/")
    if (
        not NAMED.match(verse)
        or any(not one or one.startswith(".") for one in parts)
        or len(parts) > 1
    ):
        raise ValueError(f"{name!r} is not a flow's name, [@<flowverse>/]<flow>")
    return verse, flow


def renamed(name: str, verses: Collection[str]) -> str:
    """What a flow said the way names were said before the `@` is called now.

    `local/x` and `user/x` are `@local/x` and `@user/x`, `<flowverse>/x` is `@<flowverse>/x`
    for a flowverse there is, and `official/x` is `x`. Anything else -- a name said as names
    are now, a path, a ref, a bare name -- is as it was.

    Args:
      name: What the flow was called, `:<inside>` and all.
      verses: The names of the flowverses there are, the three always there among them.

    Returns:
      What it is called now.
    """
    head, colon, inside = name.rpartition(":")
    if not colon or "/" in inside:
        head, inside = name, ""
    whose, _, flow = head.partition("/")
    if not flow or "/" in flow or whose not in verses:
        return name
    now = called(whose, flow)
    return f"{now}:{inside}" if inside else now


def plain(url: str) -> str:
    """A URL, or text with URLs in it, with whatever was signed into each taken out.

    A flowverse is cloned from wherever somebody said, and a private one in CI is normally
    said as `https://x-access-token:$TOKEN@github.com/org/flows` -- which git writes into the
    clone's config verbatim and is read back out of it. Where a flowverse came from is shown
    every time they are listed, at a prompt and on a command line both, so a token printed
    once is a token in a scrollback and in the log of every job that ran it.

    Here rather than beside any of the things that print it: one place a thing is scrubbed is
    one place it is scrubbed, whichever way somebody reached it.

    Args:
      url: Where it was fetched from, as its clone records it, or what git said of it.

    Returns:
      The same with any user and password between `//` and the last `@` before a path replaced
      -- a password may hold an `@` -- and untouched where there is none, which is nearly
      always.
    """
    return re.sub(r"(?<=//)[^/\n]+@", "***@", url)
