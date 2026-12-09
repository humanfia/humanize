"""What Antigravity CLI runs, as `agy models` says it: what its driver's `Listing` reads.

Moved here whole from :mod:`hmz.coganchor.models`, where it was the reading of `agy` in
`_READING`; what asks it and keeps what it says is still that module's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["UNLADDERED", "listed"]

#: Whether its way of being pointed at a gateway takes no effort for any model: agy refuses
#: `--effort` for every model of `AGY_LLM_GATEWAY_MODELS`, which is the whole of what it may
#: name there (1.3.3) -- so a model offered at a rung would be every turn refused.
UNLADDERED = True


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
      at three efforts. A model whose name carries none is offered at the whole ladder, that
      being the name the CLI takes `--effort` beside: its driver sends the flag exactly where
      the name has not already answered, and the CLI refuses it by name for a model that
      turns out to take none. Except a model an enterprise gateway was told it serves, which
      takes no effort at all and is offered at none.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        columns = line.split()
        # A line with nothing on it, and the line that says to sign in, are not models.
        if not columns or len(columns) < 2:  # noqa: PLR2004
            continue
        name = columns[0]
        # A model of `AGY_LLM_GATEWAY_MODELS` -- which, set, is the whole of what agy lists --
        # has no name for a person to read but its id, so it is listed as that id twice. agy
        # refuses `--effort` for every one of them (1.2.16), and a model offered at a rung is
        # one a picker gives the hardest of: every turn of the account would be refused.
        if " ".join(columns[1:]) == name:
            found.append(Model(name, (), profile.swarms))
            continue
        # The end of the name rather than a word of it, unlike Cursor's: these ids are the
        # model and then the rung, `gemini-3.7-flash-high`, with nothing written after it.
        carried = next(
            (rung for rung in profile.efforts if name.endswith(f"-{rung}")), ""
        )
        found.append(
            Model(name, (carried,) if carried else profile.efforts, profile.swarms)
        )
    return found
