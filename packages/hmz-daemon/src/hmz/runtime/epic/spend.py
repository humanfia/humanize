"""What epics spent, as their records say it: each epic's own figures, and runs' summed.

An epic says what it has spent as it goes: as it begins, as a turn of it begins with no other
under way, and as each turn of it ends (`spending`), and once more as its run closes (`usage`);
one opened again -- a chat carried on -- says it for each opening. A figure says its cost only
where it is all the epic had spent, every token of it priced: none while a turn of it is under
way, which a run that goes then leaves not known, and none once it has spent anything the
price list could not price. A cost some of which is accounted rather than exact
(:class:`~hmz.model.budget.Counting`) is said apart (`accounted_cost`) and never as `cost`, so
that a reader that knows nothing of it -- an earlier Humanize among them -- takes it for no
cost: it is counted along a line for a run whose strict cost caps take it, and shown as no
cost. A cost not known is never counted as nought, here or in anything summed over it. What a
line of epics spent is counted along the line (:func:`hmz.runtime.epic.lines.outlay`), off
these figures.
"""

from __future__ import annotations

import datetime
import math
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.daemon._internal.model.budget import Counting

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.daemon._internal.model.epics import Ran

__all__ = [
    "ACCOUNTED_COST",
    "Spent",
    "charged",
    "dollars",
    "figures",
    "owed",
    "spending",
    "tallied",
]

#: Where a figure says a cost that is accounted rather than exact, in place of `cost`.
ACCOUNTED_COST = "accounted_cost"


class Spent(NamedTuple):
    """What epics spent, in US dollars, and how well that is known: exact, or accounted.

    Attributes:
      cost: The sum.
      counting: Exact where every figure of it is; accounted where one is accounted.
    """

    cost: float
    counting: Counting


def figures(events: Sequence[dict[str, Any]]) -> list[dict[str, Any] | None]:
    """What each opening of a record spent, as its budget counted it, oldest first.

    An opening's final `usage`, else its last `spending` -- what its budget had counted as a
    turn of it began or ended, or as it began -- else None: an opening that says nothing of
    what it spent, which is not an opening that spent nothing.

    Args:
      events: The record's lines.
    """
    openings: list[dict[str, Any] | None] = [None]
    final = [False]
    for one in events:
        kind = one.get("event")
        if kind == "reopened":
            openings.append(None)
            final.append(False)
        elif kind == "usage":
            openings[-1], final[-1] = one, True
        elif kind == "spending" and not final[-1]:
            openings[-1] = one
    return openings


def charged(figure: Mapping[str, Any] | None) -> Spent | None:
    """What one figure says its opening cost, and how well: the one rule every reader reads.

    Exact where it says `cost` and not :data:`ACCOUNTED_COST`, accounted where it says that and
    not `cost`, each a sum of dollars (:func:`dollars`); not known otherwise -- neither, both,
    or one that is no sum -- which is never a cost of nought.

    Args:
      figure: The figure, or None for an opening that said none.
    """
    if figure is None:
        return None
    exact, accounted = "cost" in figure, ACCOUNTED_COST in figure
    if exact == accounted:
        return None
    cost = dollars(figure["cost" if exact else ACCOUNTED_COST])
    if cost is None:
        return None
    return Spent(cost, Counting.EXACT if exact else Counting.ACCOUNTED)


def owed(events: Sequence[dict[str, Any]]) -> Spent | None:
    """What a record's openings spent, in US dollars, as their own figures say, and how well.

    Args:
      events: The record's lines.

    Returns:
      The sum, accounted where a figure of it is (:func:`charged`); or None where an opening
      says no figure of what it spent, or one that is not a sum of dollars -- a cost no price
      could count, which a figure leaves out.
    """
    whole = 0.0
    counting = Counting.EXACT
    for one in figures(events):
        spent = charged(one)
        if spent is None:
            return None
        whole += spent.cost
        counting = min(counting, spent.counting)
    return Spent(whole, counting) if math.isfinite(whole) else None


def dollars(said: object) -> float | None:
    """A sum of US dollars as a record writes one: a finite number not below zero, or None."""
    if isinstance(said, bool) or not isinstance(said, (int, float)):
        return None
    try:
        value = float(said)
    except OverflowError:
        return None  # an integer past what a float holds, which is no sum of dollars
    return value if math.isfinite(value) and value >= 0 else None


def tallied(figures: Sequence[Mapping[str, Any] | None]) -> dict[str, Any]:
    """What figures of spend come to, key by key.

    Output tokens and seconds, each summed over the figures that say it: a count of tokens,
    and a sum of seconds as a sum of dollars is (:func:`dollars`). A cost only where every
    figure says one exactly: one that does not -- a figure written while a turn was under way,
    or after something was spent that could not be priced, or an accounted cost, or an
    opening that said no figure at all (None) -- leaves what they came to not known, which no
    sum of the rest is (:func:`charged`).
    """
    held: dict[str, Any] = {}
    costs = [
        spent.cost
        if (spent := charged(one)) is not None and spent.counting is Counting.EXACT
        else None
        for one in figures
    ]
    if costs and None not in costs:
        whole = sum(cost for cost in costs if cost is not None)
        if math.isfinite(whole):
            held["cost"] = whole
    said_so = [one for one in figures if one is not None]
    for key in ("output_tokens", "seconds"):
        said = [one[key] for one in said_so if key in one]
        if key == "output_tokens":
            counts = [
                one
                for one in said
                if isinstance(one, int) and not isinstance(one, bool) and one >= 0
            ]
            if counts:
                held[key] = sum(counts)
        elif sums := [one for one in map(dollars, said) if one is not None]:
            held[key] = sum(sums)
    return held


def spending(
    runs: Sequence[Ran], days: int, now: datetime.datetime | None = None
) -> dict[str, Any]:
    """What the runs of the last few days spent, by day and by flow, as their epics say.

    What every frontend reads of what Humanize has cost: one reckoning, said however each
    says it.

    Args:
      runs: The runs, of one workspace or of every one.
      days: How many days back, counting today.
      now: When today is, in UTC; None for now.

    Returns:
      `days`, oldest first, each with what its runs spent; `flows`, the costliest first;
      `ended`, how many runs ended each way; and `whole`, the sum. Each figure is `runs`,
      `cost`, `cost_complete`, `output_tokens` and `seconds`, each run counted to what its
      record last says it spent (:attr:`Ran.spent`): `cost` is what the runs whose cost is
      known cost, and `cost_complete` whether that is every run -- one with a turn under way,
      one killed then, and one that spent what could not be priced, have none, and the sum is
      then not exact.
    """
    from . import ending, going

    now = now or datetime.datetime.now(datetime.UTC)
    first = (now - datetime.timedelta(days=days - 1)).date()
    by_day = {
        (first + datetime.timedelta(days=step)).isoformat(): _spent()
        for step in range(days)
    }
    by_flow: dict[str, dict[str, Any]] = {}
    ended: dict[str, int] = {}
    whole = _spent()
    for ran in runs:
        try:
            when = datetime.datetime.fromisoformat(ran.began)
        except ValueError:
            continue
        if when.date() < first:
            continue
        for into in (
            by_day.setdefault(when.date().isoformat(), _spent()),
            # A chat, which has no flow, as what it is.
            by_flow.setdefault(ran.flow or ran.kind, _spent()),
            whole,
        ):
            spent = ran.spent or {}
            into["runs"] += 1
            cost = dollars(spent.get("cost"))
            summed = into["cost"] + (cost or 0.0)
            if cost is None or not math.isfinite(summed):
                # Not known, or past counting: what was counted before it is not exact.
                into["cost_complete"] = False
            else:
                into["cost"] = summed
            into["output_tokens"] += int(spent.get("output_tokens") or 0)
            into["seconds"] += float(spent.get("seconds") or 0.0)
        how = ending(ran, going=going(ran.at))
        ended[how] = ended.get(how, 0) + 1
    return {
        "days": [{"day": day} | one for day, one in sorted(by_day.items())],
        "flows": [
            {"flow": flow} | one
            for flow, one in sorted(
                by_flow.items(), key=lambda item: (-item[1]["cost"], item[0])
            )
        ],
        "ended": ended,
        "whole": whole,
    }


def _spent() -> dict[str, Any]:
    """Nothing spent, by nothing."""
    return {
        "runs": 0,
        "cost": 0.0,
        "cost_complete": True,
        "output_tokens": 0,
        "seconds": 0.0,
    }
