"""How Cursor Agent is asked which models it runs: `cursor-agent --list-models`, read.

What its driver's :class:`~hmz.harnessdrivers.CanListModels` answers with
(:mod:`.cursor_agent_driver`): the ids the account lists, each offered at the rungs that same
list spells for it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from hmz.drivers._internal.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile


def catalogue(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What Cursor Agent runs, which it prints under a heading with a tip under it.

    One model a line -- the id, then the name a person reads behind a dash, and `(current)` or
    `(default)` against the ones it is at now. The catalogue is the account's, so a run that is
    not signed in says so where the list would be.

    Grok Build's `cursor-agent` (:func:`~.agent.grok_backed`) prints it its own way: a line
    about the sign-in, the default model, then `  - auto-smart` and `  * gemini-4-neon
    (default)` -- an id behind a marker, a star against the default -- and no id with a rung
    in it. Each of those is offered at :data:`~.agent.GROK_EFFORTS`, the rungs that CLI is
    asked for with `--effort`; which of them one model takes it says only when asked.

    Args:
      profile: Cursor Agent's own.
      run: What puts the question.

    Returns:
      One per model it offers, at the rungs this account's own list spells for it rather than
      at the ladder the backend has. A model whose own name carries a rung is offered at that
      one alone, its name being what it runs at -- `gpt-5-high` is not a model to ask for
      `low`, and neither is `gpt-5-low-fast`, which says the same thing with the service it
      runs on behind it. One whose name carries none is offered at the rungs its own variants
      are listed under, `gpt-5.2` at the three `gpt-5.2-low`, `gpt-5.2-high` and
      `gpt-5.2-xhigh` are listed for -- and at none at all where the list has no variant of
      it, which is `composer-2.5` and `auto` and every id belonging to an endpoint of
      somebody else's. Offering more than that is what put `gpt-5.2-medium` on a command
      line: a rung Cursor refuses the whole turn for, named by a picker that had read the
      list it was not in.
    """
    raw = [_plain(line) for line in run(["--list-models"]).splitlines()]
    lines = [line.strip() for line in raw]
    # Indented, which is how it lists them, so that a sentence of Cursor's own written as a
    # bullet -- a hint to sign in -- is not read as a list of models.
    marked = [line.strip() for line in raw if _MARKED.match(line)]
    if marked:
        from .agent import GROK_EFFORTS

        # Grok Build's `cursor-agent`: who it is signed in as, the default, and one id a
        # line behind a marker -- a star for the default -- with no rung in any of them,
        # a rung being asked for with `--effort` and not said per model here.
        found = (_unmarked(line) for line in marked)
        return [Model(name, GROK_EFFORTS) for name in found if name]
    listed: list[str] = []
    for said in lines:
        # A model line is the id, and then either nothing, the name a person reads behind a
        # dash, or the brackets that mark the one it is at. The heading above the list and
        # the tip below it are sentences, and a sentence is not a model.
        name, _, rest = said.partition(" ")
        if not name or (rest and not rest.startswith(("- ", "("))):
            continue
        listed.append(name)
    return [Model(name, _variants(profile, name, set(listed))) for name in listed]


def _variants(profile: Profile, model: str, listed: set[str]) -> tuple[str, ...]:
    """Which of Cursor's rungs one listed id runs at, hardest first.

    Args:
      profile: Cursor Agent's own, which is where the ladder is written down.
      model: The id, as the account listed it.
      listed: Every id the account listed, which is what says whether a variant exists.

    Returns:
      The one its own name carries, where it carries one, and otherwise the ones its variants
      are listed under -- nothing at all for an id with neither, which is a model that runs at
      whatever Cursor gives it.
    """
    # A rung is a stretch of the name rather than the end of it: `gpt-5-low-fast` is the `low`
    # model asked for over the faster service, and `-fast` is not a rung. Written as the
    # hyphens either side of it so that `extra-high` is read as the rung it is rather than as
    # the `high` inside it, and read hardest first so that it is reached before that `high`.
    carried = next(
        (rung for rung in profile.efforts if f"-{rung}-" in f"-{model}-"), ""
    )
    if carried:
        return (carried,)
    return tuple(rung for rung in profile.efforts if f"{model}-{rung}" in listed)


#: What Grok Build's `cursor-agent` puts in front of each model it lists: a dash, and a star
#: for its default.
_MARKS = ("- ", "* ")

#: One model line of Grok Build's list: indented, then a marker.
_MARKED = re.compile(r"^\s+[-*] \S")


def _unmarked(said: str) -> str:
    """One model line of Grok Build's list, as the id alone.

    Args:
      said: The line, marker and all.

    Returns:
      The id, without the marker or what is said against the default.
    """
    name = said[len(_MARKS[0]) :].strip()
    for mark in (" (default)", " (current)"):
        name = name.removesuffix(mark)
    return name.strip()


#: What a CLI wraps a word in to colour it, which is not part of what the word says.
_COLOURED = re.compile(r"\x1b\[[0-9;]*m")


def _plain(said: str) -> str:
    """One line with whatever colour a CLI put round it taken off.

    Args:
      said: The line, as it was printed.

    Returns:
      The words alone.
    """
    return _COLOURED.sub("", said)
