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

import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path

__all__ = [
    "AT",
    "FLOWS",
    "INDEX",
    "INSTALLED",
    "KEPT",
    "LOCAL",
    "MINE",
    "NAMED",
    "OFFICIAL",
    "USER",
    "called",
    "downloaded",
    "kept_at",
    "plain",
    "renamed",
    "split",
    "tilded",
]

#: What Humanize's own flows are listed under: always listed, whether or not it has been
#: fetched, and the one flowverse whose flows are said bare.
OFFICIAL = "official"

#: What the flows of your own are listed under: this project's, and the ones in Humanize's
#: data directory. Flowverses like any other, except that nothing fetches them.
LOCAL = "local"
USER = "user"

#: And the two, nearest first.
MINE = (LOCAL, USER)

#: The directory of Humanize's data directory the flows of your own are kept in.
FLOWS = "flows"

#: The directory of Humanize's data directory every flowverse is kept in, each in one of its
#: own, named for it.
KEPT = "flowverses"

#: The two directories a flowverse's own directory holds: what was fetched of it, and the flows
#: installed out of it. Beside each other rather than one inside the other, so that a fetch,
#: which resets the clone to what its repository says now, never reaches what was installed.
INDEX = "index"
INSTALLED = "installed"

#: What a flowverse may be called: one directory name, and one that cannot climb out of the
#: directory they are kept in.
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

#: What a flow's name starts with where it is of a flowverse other than `official`, whose own
#: are said bare: `@theirs/review`, `@local/scheduler`.
AT = "@"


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
    from urllib.parse import unquote, urlsplit

    return PurePosixPath(unquote(urlsplit(url).path)).name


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
    """One URL with whatever was signed into it taken out.

    A flowverse is cloned from wherever somebody said, and a private one in CI is normally
    said as `https://x-access-token:$TOKEN@github.com/org/flows` -- which git writes into the
    clone's config verbatim and is read back out of it. Where a flowverse came from is shown
    every time they are listed, at a prompt and on a command line both, so a token printed
    once is a token in a scrollback and in the log of every job that ran it.

    Here rather than beside any of the things that print it: one place a thing is scrubbed is
    one place it is scrubbed, whichever way somebody reached it.

    Args:
      url: Where it was fetched from, as its clone records it.

    Returns:
      The same URL with any user and password between `//` and `@` replaced, and the URL
      untouched where there is none -- which is nearly always.
    """
    return re.sub(r"(?<=//)[^/@]+@", "***@", url, count=1)
