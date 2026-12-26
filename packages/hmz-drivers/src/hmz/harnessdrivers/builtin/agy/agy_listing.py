"""What Antigravity CLI runs, as `agy models` says it: what its driver's `Listing` reads.

What asks it, and keeps what it says, is :mod:`hmz.coganchor.models`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.drivers._internal.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["listed"]

#: The rungs a model whose name carries none is offered at, where no listed id says which of
#: its own it has: the three every model agy has offered variants of has taken since 1.2. Not
#: the whole ladder -- `max`, `xhigh` and `none` (1.5.20) are some models' and not others',
#: and a picker starts a model at the hardest rung it is offered, which a model without that
#: rung refuses on every turn (`--effort=max is not supported for model ...`).
_SHARED = ("high", "medium", "low")


def listed(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What Antigravity CLI runs, which it lists as a slug and the name a person reads.

    Two columns a line, so the slug is the first word: the rest is what its own picker shows.
    It has to be signed in to answer -- the catalogue is the account's -- and says so where the
    list would be.

    Args:
      profile: Antigravity CLI's own.
      run: What puts the question.

    Returns:
      One per model it offers, each at the one effort its own name carries -- it lists
      `gemini-3.7-flash-high`, `-medium` and `-low` as three models rather than as one model
      at three efforts. A model whose name carries none is offered at the rungs its listed
      variants carry, that being the name the CLI takes `--effort` beside: its driver sends
      the flag exactly where the name has not already answered, and the CLI refuses it by
      name for a model that turns out to take none. Where no variant of it is listed, at
      :data:`_SHARED`. Except a model an enterprise gateway was told it serves, which takes
      no effort at all and is offered at none.
    """
    # What each line names, and the rung its name carries: read whole before any is offered,
    # since what a base name takes is said by the variants listed beside it.
    read: list[tuple[str, str, bool]] = []
    for line in run(["models"]).splitlines():
        columns = line.split()
        # A line with nothing on it, and the line that says to sign in, are not models.
        if not columns or len(columns) < 2:  # noqa: PLR2004
            continue
        name = columns[0]
        # A model of `AGY_LLM_GATEWAY_MODELS` -- which, set, is the whole of what agy lists --
        # has no name for a person to read but its id, so it is listed as that id twice. agy
        # refuses `--effort` for every one of them (1.2.16, and still 1.5.27), and a model
        # offered at a rung is one a picker gives the hardest of: every turn of the account
        # would be refused.
        gateway = " ".join(columns[1:]) == name
        # The end of the name rather than a word of it, unlike Cursor's: these ids are the
        # model and then the rung, `gemini-3.7-flash-high`, with nothing written after it.
        carried = next(
            (rung for rung in profile.efforts if name.endswith(f"-{rung}")), ""
        )
        read.append((name, "" if gateway else carried, gateway))
    variants: dict[str, set[str]] = {}
    for name, carried, _ in read:
        if carried:
            variants.setdefault(name.removesuffix(f"-{carried}"), set()).add(carried)
    found: list[Model] = []
    for name, carried, gateway in read:
        if gateway:
            rungs: tuple[str, ...] = ()
        elif carried:
            rungs = (carried,)
        else:
            seen = variants.get(name, set())
            rungs = tuple(one for one in profile.efforts if one in seen) or tuple(
                one for one in _SHARED if one in profile.efforts
            )
        found.append(Model(name, rungs, profile.swarms))
    return found
