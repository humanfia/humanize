"""How a flow is worded on `/flow` and on the Flows page.

What the catalogue could not read, the entries of a flow's package, why a flow would not load,
and what a run of a flow may spend.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.markup import escape

from hmz.tui.pick.flowsetup import spent, why_not
from hmz.tui.pick.marks import bad, iffy
from hmz.tui.words import t

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.sdk.frontend import Budget
    from hmz.tui.model.flows import Declaration

    from .shelf import Skipped

__all__ = ["_spending", "_wont_load", "entries_of", "passed_over"]


def passed_over(skipped: Sequence[Skipped]) -> list[str]:
    """What the catalogue could not read, a line each, as markup worth knowing."""
    return [
        iffy(escape(t("Skipped {where}: {why}", where=one.at, why=one.why)))
        for one in skipped
    ]


def entries_of(told: Declaration) -> list[str]:
    """What a flow's hmz.toml says of it, a line each, as markup.

    Its name and description, its ref, and each entry where its package has more than one.
    """
    lines = [escape(told.name or told.ref)]
    if told.description:
        lines.append(escape(told.description))
    if told.ref:
        lines.append(t("ref {ref}", ref=escape(told.ref)))
    if len(told.entries) > 1:
        lines.extend(
            "  "
            + escape(f"{key}: {name}" + (f" -- {description}" if description else ""))
            for key, name, description in told.entries
        )
    return lines


def _wont_load(flow: str, also: str = "") -> str:
    """What to say about a flow that will not load: which flow, why, and what follows.

    In red, that being what it is: a flow that will not load is the one thing on this menu
    that is wrong rather than merely unset, and a line about it in the same grey as the rest
    is a line that reads as description.

    Args:
      flow: The flow, by its path or its id.
      also: What follows from it here, where anything does, as a sentence.

    Returns:
      The line, ready to draw.
    """
    why = why_not(flow)
    said = (
        t("The flow {name} failed to load: {why}", name=escape(flow), why=escape(why))
        if why
        else t("The flow {name} failed to load.", name=escape(flow))
    )
    if also:
        # Its own sentence, after whatever the reason ended in.
        said = f"{said.rstrip('.')}. {also}"
    return bad(said)


def _spending(held: Budget | None) -> str:
    """What a run of this flow may spend, said the way a row about it says it.

    Said on the row rather than only inside the sheet it opens, because a budget nobody can
    see without opening something is one nobody checks: the row is where a person finds out
    what the run they are about to start is held to -- or that it is held to nothing yet,
    which is a run that will not start.

    Args:
      held: What was set here, or None for none.

    Returns:
      The caps, or what having none comes to.
    """
    if held is None:
        return t("none set; an epic needs one")
    return t("stops at {limits}", limits=spent(held))
