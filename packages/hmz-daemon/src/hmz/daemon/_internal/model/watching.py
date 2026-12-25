"""What is drawn of a run as it happens: its graph, what each model cost, and the bill.

Kept where the run is, from the turns going past, and told every frontend as one payload of
figures (`epic.attach` with `figures`): the records a reader draws are the same whether they
were worked out in this process or read off that payload, and a frontend reading them off it
reaches neither the agents' logs nor a price list -- which, on another machine than the run's,
it could not.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from hmz.daemon._internal.model.figures import money, thousands

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "Counted",
    "Figures",
    "Reckons",
    "Shape",
    "Spend",
    "Under",
    "tallied",
]

#: What separates the parts of a line of figures.
_DOT = " · "


@dataclass(frozen=True, slots=True)
class Under:
    """One agent a flow's own agent started of its own, which is what a subagent is.

    Not an agent of the flow. Nobody chose what it runs, nothing can be said to it and it has
    no transcript of its own -- it is a thing the agent above it is doing, and it is drawn as
    one. What is known of it is what its backend said on the way past.

    Attributes:
      whose: The backend's own id for it, which is what pairs the one that started with the
        one that ended.
      about: What it was asked to do, as its backend said it.
      working: Whether it is still going.
    """

    whose: str
    about: str
    working: bool = True


@dataclass(frozen=True, slots=True)
class Shape:
    """The directed graph of a run so far, taken whole so a reader never sees it mid-change.

    Which is the shape of the flow, and the only place it is ever visible: a flow is a Python
    file that may branch any way it likes, so what it did is read off the turns going past
    rather than asked of it.

    Attributes:
      turns: How many turns each agent that has worked has taken.
      working: Which of them have a turn open right now.
      handovers: How often each agent handed on to each other agent, as the flow went from
        one to the next.
      under: The agents each of them has started of its own, oldest first -- the ones still
        going and the ones that have finished, since a fleet that vanished as it landed would
        be a turn nobody could see the shape of afterwards.
      since: How long each of them has been at what it is doing, in seconds: the turn it has
        open, or the wait since its last turn ended for one that has stopped. Worked out
        where the rest of the graph is taken, so that a diagram is one moment of the run
        rather than a clock per box read at a different one.
      latest: The handover the flow took most recently, or None before it has taken one. It
        is what the eye wants first with six boxes on the page -- where the run just went --
        and nothing else on a still picture says it.
      used: How many tokens each of them has spent, as its backend reported them turn by
        turn: what a node of the list says it has cost, where the bill is the run's per model.
    """

    turns: Mapping[str, int]
    working: frozenset[str]
    handovers: Mapping[tuple[str, str], int]
    under: Mapping[str, tuple[Under, ...]] = field(
        default_factory=dict[str, tuple[Under, ...]]
    )
    since: Mapping[str, float] = field(default_factory=dict[str, float])
    latest: tuple[str, str] | None = None
    used: Mapping[str, int] = field(default_factory=dict[str, int])


@dataclass(frozen=True, slots=True)
class Spend:
    """What one model has cost so far, in tokens and in money, and how fast.

    Attributes:
      model: The model the tokens were spent on.
      tokens: Every token spent on it, in and out alike.
      kinds: The same spending, by the kind each token went on, as the fullest source that
        broke it down says. What a reader is shown: an input token, an output token and a
        cached read are three different things bought at three different prices, and a lump
        of them added together answers no question anybody has. The kind called `` is what a
        source counted without saying what kind it was, which is the one part of a total that
        cannot be priced -- and its being there at all is what makes every other figure a
        floor. Empty for a model nobody broke down.
      rate: Output tokens a second over the last five minutes, or over the whole run while the
        run is younger than that. Output alone, because that is the work: the input of a turn
        is the conversation so far, read again at every request and mostly out of a cache, so
        a rate counting it says how long the transcript has got rather than how fast the model
        is writing. Seconds on the clock, not seconds an agent was talking: a flow sleeps
        between rounds, commits, reads what the last turn wrote, and that time is time the
        tokens were spent over.
      dollars: What those tokens came to, or None where nobody prices this model or the
        source that counted them did not say which kind each was. None is not nothing spent:
        a reader MUST show the tokens alone rather than a bill of zero.
    """

    model: str
    tokens: int
    rate: float
    dollars: float | None = None
    kinds: Mapping[str, float] = field(default_factory=dict[str, float])


@dataclass(frozen=True, slots=True)
class Counted:
    """One kind of token a run has spent, over every model of it, as a reader is shown it.

    Attributes:
      kind: Which kind, out of :data:`hmz.model.figures.KINDS`.
      tokens: How many went on it, over every model anything was spent on.
      whole: Whether that figure is the whole of what went on this kind. False where an agent
        of the run drives a CLI that does not report this kind at all, and false where some of
        what was spent was counted without saying which kind it went on -- either way the
        figure is a floor, and one drawn as though it were the total would be a claim about
        the run that nothing here can make.
    """

    kind: str
    tokens: float
    whole: bool


def tallied(monitor: Reckons) -> tuple[str, str] | None:
    """What a run has cost, as the two lines every frontend draws it in.

    Two lines rather than one: five kinds, a bill and a rate on one row come to a row wider
    than a terminal, and the figures are read at a glance.

    Args:
      monitor: The run: as it is kept where it runs, or as its figures were last told.

    Returns:
      What went on each kind of token, then the bill and the rate -- or None before anything
      has been spent. A figure short of what some agent of the run spends without counting is
      marked `+`, and so is a bill missing a model nobody prices.
    """
    spending = monitor.spending()
    spent = sum(spend.tokens for spend in spending)
    if not spent:
        return None
    rate = sum(spend.rate for spend in spending)
    # What went on each kind of token, which is the reading anybody has a use for: an input
    # token, an output token and a cached read are three different things bought at three
    # different prices, and one number over the lot of them answers no question.
    counted = monitor.reckoning()
    # What the run has cost in money, and whether that is the whole of it: a model nobody
    # prices adds tokens to the count and nothing to the bill, so the figure is marked as a
    # floor rather than quietly reported as the total.
    billed = [spend.dollars for spend in spending if spend.dollars is not None]
    floor = "+" if billed and len(billed) < len(spending) else ""
    costing = f"{money(sum(billed))}{floor}{_DOT}" if billed else ""
    kinds = _DOT.join(
        f"{one.kind} {thousands(one.tokens)}{'' if one.whole else '+'}"
        for one in counted
    )
    # Output alone, and said so: the input of a turn is the conversation so far, sent again
    # at every request and mostly served out of a cache, so a rate counting it says how long
    # the transcript has got rather than how fast the model is writing.
    return kinds or f"{thousands(spent)} tokens", f"{costing}{rate:.0f} out/s"


class Reckons(Protocol):
    """A run whose spending can be read: what :func:`tallied` says the bill of."""

    def spending(self) -> Sequence[Spend]:
        """What each model has cost, and how fast."""
        ...

    def reckoning(self) -> Sequence[Counted]:
        """What the run has spent kind by kind, and which of those figures are floors."""
        ...


class Figures:
    """A run as its daemon last told its figures, read on this machine's clock.

    The daemon works them out at most once a second and says each duration as it stood when
    it did: they are put on this machine's monotonic clock as they arrive -- when the run
    began, how long each box has been at what it is doing -- and go on ticking here between
    two of them, so that a clock drawn twice a second moves twice a second. A run that is
    over is read at its own end, as where it runs.

    Read where it is drawn, and replaced whole by each payload taken, so that a reader never
    sees half of one and half of the next.

    Attributes:
      run: The run, as its host numbers runs, or 0 before any.
      began: When it began, on this machine's monotonic clock.
      until: When it ended, on the same clock, or None while it is going.
    """

    def __init__(
        self, run: int = 0, *, now: float | None = None, began: float | None = None
    ) -> None:
        """Takes a run its figures have not yet been told of.

        Args:
          run: The run.
          now: This moment, defaulting to this one.
          began: When it began on this machine's monotonic clock, where that is known
            before its figures are: a run long under way when it is first followed reads
            as long under way. This moment by default.
        """
        self.run = run
        moment = time.monotonic() if now is None else now
        self.began = moment if began is None else began
        self.until: float | None = None
        #: When the last payload was taken, and whether the run had ended by it.
        self._at = moment
        self._ended = False
        self._agents = Shape({}, frozenset(), {})
        self._sessions = Shape({}, frozenset(), {})
        self._spending: tuple[Spend, ...] = ()
        self._reckoning: tuple[Counted, ...] = ()

    def took(self, payload: Mapping[str, Any], *, now: float | None = None) -> None:
        """Takes one payload of figures as how the run stands now.

        Args:
          payload: The `figures` message, as the daemon sent it.
          now: When it arrived, defaulting to this moment.
        """
        moment = time.monotonic() if now is None else now
        elapsed = max(0.0, float(payload.get("elapsed") or 0.0))
        ended = bool(payload.get("ended"))
        began = moment - elapsed
        # Each payload rounds the run's length to a tenth of a second; a start that jumped
        # by one at every payload would be a clock that stutters.
        if abs(began - self.began) < 1.0:
            began = self.began
        if self.until is not None:
            # Stopped here already, as the run said it ended: held where it stopped, by
            # figures that say so and by figures worked out just before it did alike.
            if ended:
                self.began = self.until - elapsed
        else:
            self.began = began
            if ended:
                self.until = began + elapsed
        self._at, self._ended = moment, ended
        handovers = {
            (str(one["from"]), str(one["to"])): int(one.get("count") or 0)
            for one in payload.get("handovers") or ()
        }
        latest = payload.get("latest")
        self._agents = _shaped(
            payload.get("agents") or (),
            handovers,
            (str(latest[0]), str(latest[1])) if latest else None,
        )
        self._sessions = _shaped(payload.get("sessions") or (), {}, None)
        self._spending = tuple(
            Spend(
                model=str(one["model"]),
                tokens=int(one.get("tokens") or 0),
                rate=float(one.get("rate") or 0.0),
                dollars=None if one.get("dollars") is None else float(one["dollars"]),
                kinds=_kinds(one.get("kinds") or {}),
            )
            for one in payload.get("spending") or ()
        )
        self._reckoning = tuple(
            Counted(
                str(one["kind"]), float(one.get("tokens") or 0.0), bool(one["whole"])
            )
            for one in payload.get("reckoning") or ()
        )

    def stops(self, *, now: float | None = None) -> None:
        """Stops the run's clocks, as it is told it ended, before the figures say so.

        Args:
          now: When it ended, defaulting to this moment.
        """
        if self.until is None:
            self.until = time.monotonic() if now is None else now

    def shape(self, *, sessions: bool = False) -> Shape:
        """The run as a graph, its clocks read now.

        Args:
          sessions: Whether a node is a session, keyed `<agent>/<n>`, rather than an agent.

        Returns:
          The graph as last told, each box's clock moved on by the time since.
        """
        held = self._sessions if sessions else self._agents
        if self._ended:
            return held
        moment = time.monotonic() if self.until is None else self.until
        gone = max(0.0, moment - self._at)
        return Shape(
            turns=held.turns,
            working=held.working,
            handovers=held.handovers,
            under=held.under,
            since={who: since + gone for who, since in held.since.items()},
            latest=held.latest,
            used=held.used,
        )

    def spending(self) -> list[Spend]:
        """What each model has cost, and how fast, in the order each was first spent on."""
        return list(self._spending)

    def reckoning(self) -> list[Counted]:
        """What the run has spent kind by kind, and which of those figures are floors."""
        return list(self._reckoning)

    def now_working(self) -> list[str]:
        """Who has a turn open, in a settled order."""
        return sorted(self._agents.working)


def _kinds(told: Mapping[str, Any]) -> dict[str, float]:
    """One model's spending by kind, as a payload of figures told it."""
    return {str(kind): float(tokens) for kind, tokens in told.items()}


def _shaped(
    nodes: Sequence[Mapping[str, Any]],
    handovers: Mapping[tuple[str, str], int],
    latest: tuple[str, str] | None,
) -> Shape:
    """A graph out of the nodes of a payload of figures, as they were told."""
    return Shape(
        turns={str(one["name"]): int(one.get("turns") or 0) for one in nodes},
        working=frozenset(str(one["name"]) for one in nodes if one.get("working")),
        handovers=dict(handovers),
        under={
            str(one["name"]): tuple(
                Under(
                    str(fleet.get("whose") or ""),
                    str(fleet.get("about") or ""),
                    working=bool(fleet.get("working")),
                )
                for fleet in one["under"]
            )
            for one in nodes
            if one.get("under")
        },
        since={str(one["name"]): float(one.get("since") or 0.0) for one in nodes},
        latest=latest,
        used={str(one["name"]): int(one.get("used") or 0) for one in nodes},
    )
