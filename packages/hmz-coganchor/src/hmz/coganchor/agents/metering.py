"""What each attempt at a turn spent, model by model, and whom that is told.

An attempt is one try of a turn at one agent: a try, every try again, every try of a stand-in
the turn falls back to, a goal. What it spent is what its backend reported of it -- each request
as it came back, at the model that served it where the backend says, and the whole of it as the
attempt ends -- and those two are the same spending told twice: the end repeats what was told as
it went, and goes beyond it where the backend reports some of its spending only there. So each
attempt is reconciled on its own, kind by kind, and its charge is told what it now comes to
whenever the reconciliation changes it: a turn is minutes long, and a cap is to stop what it
spends while it is spending.

Each attempt rather than each turn, because a turn may be taken at several models -- one try
failing at one and a stand-in answering at another -- and what one of them reports is no
measure of what another spent.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from hmz.coganchor._internal.model.budget import Billing, Counting

from .event import Usage

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from .base import AgentBase
    from .event import Event

__all__ = ["Attempt", "Bill", "Charge", "statement", "states_cost"]

#: Where one attempt's charges go: what the attempt has been charged in all, by each model,
#: kind by kind with the one-hour writes and the long-context tiers beside them, how well
#: that is known (:class:`~hmz.model.budget.Counting`) and how it is paid for
#: (:class:`~hmz.model.budget.Billing`) -- told whole each time any of them changes, so that
#: each telling replaces the one before. What one model is charged may fall, where tokens
#: charged at the attempt's own model for want of a report naming another turn out to be
#: another's, or where an end that states the answer whole supersedes what was reported of
#: it. Exact until its driver says otherwise: accounted once the driver says it counts the
#: attempt from its backend's own per-response records (:meth:`Attempt.accounted`), and not
#: known once it can no longer say what it spent (:meth:`Attempt.inexact`), each for good: the
#: charge is then what could be said, which a strict cap holds only as far as its strictness
#: takes it. Metered until its driver says it runs under a subscription sign-in it verified
#: (:meth:`Attempt.subscribed`), for good: all it is charged is then API-equivalent. Told in
#: the order the changes were made, from whichever thread read the backend's report, while the
#: attempt is held: a charge may take locks of its own, and must wait on nothing that waits on
#: the attempt.
type Charge = Callable[[Mapping[str, Usage], Counting, Billing], None]

#: Who answers where an attempt's charges go, asked as the attempt opens and told the agent it
#: is taken at -- the conversation's own, or a stand-in's it fell back to: the owner of the
#: conversation, which binds them to whatever it is counting then -- a turn of its own, say,
#: which a report arriving after that turn ended is still charged to.
type Bill = Callable[[AgentBase], Charge]

#: Where the one-hour cache writes of a reckoning are counted beside its kinds and tiers: under a
#: name no kind and no tier has, so that what rose of them is reconciled as each kind is.
_HOUR = "1h"


def statement(end: Event) -> tuple[dict[str, Usage], Usage]:
    """What an attempt's end says, as :meth:`Attempt.states` takes it.

    Args:
      end: The `result` or `failed` event it ends on.

    Returns:
      What it says each model spent -- its `models`, or all of its `spent` where its `tokens`
      name one model -- and what it says of models it does not tell apart, which is all of
      its `spent` otherwise.
    """
    if end.models:
        return dict(end.models), Usage()
    if len(end.tokens) == 1:
        return {next(iter(end.tokens)): end.spent}, Usage()
    return {}, end.spent


def states_cost(end: Event) -> bool:
    """Whether an end says anything of what its answer cost: a kind, a model, a token.

    A `failed` event naming none says only that the answer failed -- no statement of what it
    spent, which is not that it spent nothing.
    """
    spent = end.spent
    return bool(spent or spent.hour or spent.tiered or end.tokens or end.models)


def _flat(usage: Usage) -> dict[str, float]:
    """A reckoning as one count per kind, its one-hour writes and its tiers counted beside."""
    flat = dict(usage)
    if usage.hour:
        flat[_HOUR] = usage.hour
    flat.update(usage.tiered)
    return flat


def _usage(flat: Mapping[str, float]) -> Usage:
    """The other way round: one count per kind, as the reckoning it came from."""
    return Usage(
        {
            kind: tokens
            for kind, tokens in flat.items()
            if kind != _HOUR and ">" not in kind
        },
        hour=flat.get(_HOUR, 0.0),
        tiered={kind: tokens for kind, tokens in flat.items() if ">" in kind},
    )


def _settle(
    live: Mapping[str, Mapping[str, float]],
    told: Mapping[str, Mapping[str, float]],
    unnamed: Mapping[str, float],
    own: str,
) -> dict[str, dict[str, float]]:
    """What one answer is charged, by model and kind, from its reports and what its end said.

    Args:
      live: What was reported of it, by the model each report named ("" for none).
      told: What its end said each model it tells apart spent.
      unnamed: What its end said of every model together beyond that.
      own: The attempt's own model, which what no report or end names is charged at.

    Returns:
      What each model is charged.
    """
    charged: dict[str, dict[str, float]] = {}
    kinds = {*unnamed}.union(*live.values(), *told.values())
    for kind in kinds:
        target: dict[str, float] = {}
        # What the end said models spent beyond the reports of them, which is where what was
        # reported naming no model is taken to have gone.
        gap = 0.0
        pooled = live.get("", {}).get(kind, 0.0)
        for model in {**live, **told}:
            if not model:
                continue
            said = live.get(model, {}).get(kind, 0.0)
            stated = told.get(model, {}).get(kind, 0.0)
            target[model] = max(said, stated)
            gap += max(stated - said, 0.0)
        named = sum(target.values())
        said = sum(one.get(kind, 0.0) for one in told.values())
        whole = max(named + max(pooled - gap, 0.0), said + unnamed.get(kind, 0.0))
        target[own] = target.get(own, 0.0) + whole - named
        for model, tokens in target.items():
            if tokens:
                charged.setdefault(model, {})[kind] = tokens
    return charged


class Attempt:
    """One try of a turn at one agent, and what it has been charged so far.

    What its backend reports goes in, from whichever thread reads it; what the attempt then
    comes to goes out to its charge at once, where it changed. An attempt is one answer or
    several -- each answer to a word put in mid-turn is one -- and each end says what its answer
    cost: of the reports since the end before it. Kind by kind, an answer spent the larger of
    what was reported of it and what its end said. Each model is charged the larger of what was
    reported of it and what the end said it spent; what was reported naming no model is taken
    to be what the end said a model spent beyond the reports of it, as far as it goes; and
    whatever the reports leave unexplained is charged at the attempt's own model -- unless the
    end states the answer whole, as a backend's own exact totals do, which then supersedes what
    was reported of it. A report is of new spending: each request is reported once, and one
    reported after an end is a later answer's, charged as it came until an end says it. What its
    charge comes to is exact until its driver says it is accounted (:meth:`accounted`) or that it
    cannot say what was spent (:meth:`inexact`), and metered until its driver says it runs under
    a subscription sign-in (:meth:`subscribed`).
    """

    __slots__ = (
        "_billed",
        "_billing",
        "_charge",
        "_charged",
        "_counting",
        "_live",
        "_lock",
        "_model",
        "_settled",
        "_told",
        "goal_result",
        "stated",
    )

    def __init__(self, model: str, charge: Charge | None) -> None:
        """Initializes an attempt that has reported nothing.

        Args:
          model: The model it was taken at, which what no report names is charged at.
          charge: Where its charges go, or None for nowhere.
        """
        self._model = model
        self._charge = charge
        self._lock = threading.Lock()
        #: What was reported of the answer under way, by the model each report named ("" for
        #: none): since the last end, with what that end said was still going on.
        self._live: dict[str, dict[str, float]] = {}
        #: What the answers already ended were charged, by model: settled.
        self._settled: dict[str, dict[str, float]] = {}
        #: What each model has been charged, which is what its charge was last told, and how
        #: well that was said to be known.
        self._charged: dict[str, dict[str, float]] = {}
        self._told = Counting.EXACT
        #: How well what it comes to is known, as its driver says: only ever lower.
        self._counting = Counting.EXACT
        #: How it is paid for, as its driver says, and as its charge was last told it.
        self._billing = self._billed = Billing.METERED
        #: Whether an end has said what an answer of it cost: a backend's own reader may say
        #: it as each answer arrives, and what the try then ends on says nothing more.
        self.stated = False
        self.goal_result: Event | None = None

    @property
    def unsettled(self) -> bool:
        """Whether some of what was reported of it no end has settled yet.

        What was reported since the last end, and what that end said was still going on: a
        try left with any of it has spent what nothing will say.
        """
        with self._lock:
            return any(n for kinds in self._live.values() for n in kinds.values())

    def spends(self, usage: Usage, model: str = "") -> None:
        """Takes what one request of this attempt cost, as its backend reported it landing.

        Args:
          usage: What it cost, by kind.
          model: The model that served it, or "" where the backend does not say.
        """
        with self._lock:
            into = self._live.setdefault(model, {})
            for kind, tokens in _flat(usage).items():
                into[kind] = into.get(kind, 0.0) + tokens
            self._tell()

    def states(
        self,
        by_model: Mapping[str, Usage],
        unnamed: Usage,
        going: Mapping[str, Usage] | None = None,
        *,
        whole: bool = False,
    ) -> None:
        """Takes what an end says the answer it ends cost (:func:`statement`), and settles it.

        Args:
          by_model: What it says each model it tells apart spent, by kind.
          unnamed: What it says of every model together beyond that, telling none apart.
          going: What was reported of work still going on, which it does not count, by the
            model each report named ("" for none): the next answer's, until an end counts it.
          whole: Whether it states exactly what the answer cost, model by model, as a
            backend's own cumulative totals do: what was reported of the answer, but for what
            is still going on, is then superseded by it rather than reconciled with it.
        """
        with self._lock:
            self.stated = True
            left = {model: _flat(usage) for model, usage in (going or {}).items()}
            ended = {
                model: {
                    kind: max(count - left.get(model, {}).get(kind, 0.0), 0.0)
                    for kind, count in kinds.items()
                }
                for model, kinds in self._live.items()
            }
            told = {model: _flat(spent) for model, spent in by_model.items()}
            settled = (
                {model: dict(kinds) for model, kinds in told.items()}
                if whole
                else _settle(ended, told, _flat(unnamed), self._model)
            )
            if whole and any(_flat(unnamed).values()):
                into = settled.setdefault(self._model, {})
                for kind, tokens in _flat(unnamed).items():
                    into[kind] = into.get(kind, 0.0) + tokens
            for model, kinds in settled.items():
                into = self._settled.setdefault(model, {})
                for kind, tokens in kinds.items():
                    into[kind] = into.get(kind, 0.0) + tokens
            self._live = {
                model: {
                    kind: count - ended.get(model, {}).get(kind, 0.0)
                    for kind, count in kinds.items()
                }
                for model, kinds in self._live.items()
            }
            self._tell()

    @property
    def counting(self) -> Counting:
        """How well what its charge was last told is known (:meth:`accounted`, :meth:`inexact`)."""
        return self._counting

    def accounted(self) -> None:
        """Says that what this attempt spent is accounted rather than exact, for good.

        Called by a driver that counts the attempt from its backend's own per-response records,
        each response priced at the model its record names, under controls it verified for the
        session -- not from every token reported at the model that served it. What the records
        cannot see is a residual the driver states, never a bound. An attempt already not known
        stays not known.
        """
        with self._lock:
            self._counting = min(self._counting, Counting.ACCOUNTED)
            self._tell()

    def subscribed(self) -> None:
        """Says that this attempt runs under a subscription sign-in, for good.

        Called by a driver that verified, for the session the attempt is taken in, that its
        backend serves it under a subscription whose plan includes its use -- a ChatGPT
        plan, or a claude.ai plan that includes Claude Code's use -- rather than billing it
        per use: what it is charged is then
        API-equivalent, its use priced at list rates
        (:attr:`~hmz.model.budget.Billing.SUBSCRIBED`), and is no less exact or accounted for
        that. Never said from the way an account was made alone.
        """
        with self._lock:
            self._billing = Billing.SUBSCRIBED
            self._tell()

    def inexact(self) -> None:
        """Says that what this attempt spent can no longer be said exactly, for good.

        Called by a driver whose reports of each request and whose backend's totals do not
        reconcile, or that cannot tell which model a request was, what a request came to in the
        end or past which long-context line, whether work was still going on, or whether a
        counter it reads still counts from where it was settled: what the attempt is charged
        is then what could be said, not known to be what it spent, and its charge is told so.
        """
        with self._lock:
            self._counting = Counting.UNKNOWN
            self._tell()

    def _reckoned(self) -> dict[str, dict[str, float]]:
        """What the reports so far say this attempt is to be charged, by model and kind.

        The answers ended as their ends settled them, and the one under way as reported.
        """
        reckoned = {model: dict(kinds) for model, kinds in self._settled.items()}
        for model, kinds in self._live.items():
            into = reckoned.setdefault(model or self._model, {})
            for kind, tokens in kinds.items():
                into[kind] = into.get(kind, 0.0) + tokens
        return {
            model: {kind: n for kind, n in kinds.items() if n}
            for model, kinds in reckoned.items()
            if any(kinds.values())
        }

    def _tell(self) -> None:
        """Tells the charge what the attempt now comes to, where that changed; held locked.

        Under the attempt's lock, so that what is told arrives in the order it was reckoned,
        however many threads report: a later telling never reaches the charge first.
        """
        reckoned = self._reckoned()
        if (reckoned, self._counting, self._billing) == (
            self._charged,
            self._told,
            self._billed,
        ):
            return
        self._charged, self._told = reckoned, self._counting
        self._billed = self._billing
        if self._charge is not None:
            self._charge(
                {model: _usage(kinds) for model, kinds in reckoned.items()},
                self._counting,
                self._billing,
            )
