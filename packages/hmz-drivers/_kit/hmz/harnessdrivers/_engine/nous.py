"""Nous: what an agent thinks with, and where a turn goes when it cannot think there.

A nous is either concrete or virtual. A concrete nous is an agent spec without its role:
`<harness>[@<account>]/<model>[:<effort>]`, the harness, the account it runs as, the model and
how hard that model is asked to think. A virtual nous is a name, `smart` or `cheap`, that stands
for a graph of other nous and answers to an agent exactly as a concrete one does: `-a
coder=smart` is an agent like any other.

Every nous has the same envelope. Its body -- one turn of the harness for a concrete nous, a walk
of its graph for a virtual one -- is tried again `tries` times, waiting as `policy` says, for no
longer than `timeout`; and once those tries are spent, the turn is carried to `then`, a graph
of its own that is walked the same way. A nous's envelope and its `then` go with it wherever it
is named: a nous is a black box, and a graph naming one gets it whole.

A graph has two kinds of node. A `use` node takes the turn at one nous, which may be virtual and
so a graph of its own. A `balance` node picks one nous out of several by a strategy, carries the
turn to another of them when it fails, and gives up once `spread` of them have failed. A node
that fails follows the edge named after the fault it failed with -- `throttled`, `retired`, the
fault classes of :data:`.backends.FAULTS` -- or else its `*` edge, and a node with
neither is the graph failing with that fault. The first nous to answer ends the walk.

What is lost when a turn moves from one concrete nous to another is the conversation: no harness
takes another's session id, so the turn is taken in a new session there. Which is why a nous's
own tries come first, and why a balance node keeps, for each conversation, the nous it last
answered with and tries it first next time.
"""

from __future__ import annotations

import math
import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal import settings
from hmz.drivers._internal.model.accounts import AUTO, SWARM
from hmz.drivers._internal.model.agents import parted
from hmz.drivers._internal.model.nous import (
    ANY,
    DEFAULT,
    STRATEGIES,
    Graph,
    Member,
    Node,
    Nous,
    comes_round,
    counted,
    graph_of,
    named,
    ruled,
    spec,
)
from hmz.harnessdrivers._engine import backends
from hmz.harnessdrivers._engine.prices import NOTHING, Listing

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping, Sequence

    from hmz.harnessdrivers._engine.backends import Profile

__all__ = [
    "ANSWERS",
    "BASE",
    "CEILING",
    "THROTTLED",
    "Answer",
    "Run",
    "Wait",
    "Walk",
    "answers",
    "book",
    "entry",
    "every",
    "finished",
    "reads",
    "routed",
    "rule",
    "rung",
    "started",
    "virtual",
    "waits",
    "walk",
]

#: Where in Humanize's settings every nous is written down, by name.
_HELD = "nous"

#: The first wait, which every policy is written in terms of.
BASE = 1.0

#: The longest any single wait may be, however far the backoff has climbed.
CEILING = 60.0

#: How far a backoff is worked out before the answer is the ceiling anyway.
_CLIMBED = 64


#: How deep one nous may name another before the walk stops going in: a graph that names a
#: nous whose graph names the first is refused where it is written, and this is what stops one
#: written by hand.
_DEEPEST = 32


#: The least a turn waits after being told there have been too many requests.
THROTTLED = CEILING / 2

#: How many goes a turn gets at a store another turn had open.
_BUSY = 3


@dataclass(frozen=True, slots=True)
class Answer:
    """What a turn does about one kind of failure.

    Attributes:
      fault: The kind, as `backends.FAULTS` names them, and "" for one nobody
        classified.
      about: What happened, as the clause an event narrating the recovery is built round.
      tries: The fewest goes at a concrete nous, whatever the nous says.
      held: Whether that is also the most, which is none.
      policy: A wait of its own to put under the nous's, or "" to wait only the way it says.
      least: The shortest any of those waits may be.
      reopen: Whether the harness process is let go of before the next go.
      fix: What a person does about it, in a few words.
    """

    fault: str
    about: str
    tries: int = 0
    held: bool = False
    policy: str = ""
    least: float = 0.0
    reopen: bool = False
    fix: str = ""


#: What every kind of failure gets.
ANSWERS: tuple[Answer, ...] = (
    Answer(
        "throttled",
        "is rate-limited",
        tries=1,
        least=THROTTLED,
        fix="the service asks it to slow down, with no quota spent; a wait is what answers it",
    ),
    Answer(
        "spent",
        "has spent its quota",
        tries=1,
        least=THROTTLED,
        fix="this account has spent its quota; another one, or a wait, is what answers it",
    ),
    Answer(
        "refused",
        "was refused the credentials",
        held=True,
        fix="that account needs signing in again",
    ),
    Answer(
        "unlisted",
        "was refused that model",
        held=True,
        fix="that model is not this account's to name; ask it what it runs and name one of those",
    ),
    Answer(
        "retired",
        "has no such model",
        held=True,
        fix="the model is gone or was never this account's; another nous is what answers it",
    ),
    Answer(
        "contended",
        "found its own store busy",
        tries=_BUSY,
        policy="constant",
        fix="two turns of it are sharing one database",
    ),
    Answer("dropped", "lost the connection", tries=1, reopen=True),
    Answer(
        "killed",
        "was killed rather than answered",
        tries=1,
        policy="constant",
        reopen=True,
        fix="the machine it runs on may be out of memory",
    ),
    Answer("missing", "is not installed here", held=True),
    Answer(
        "unmirrored",
        "could not keep its copy of the work here",
        held=True,
        fix="that path cannot be made here; use a workdir whose path you can create here, "
        "or pass the turn's own env as harness_env",
    ),
    Answer(
        "fenced",
        "was kept off a host by this run's fence",
        held=True,
        fix="the run's network fence keeps it off that host, which no sign-in answers; "
        "give the role network=True to let it through",
    ),
    Answer(
        "sandboxed",
        "could not start its sandbox",
        held=True,
        fix="this machine will not let it sandbox itself; run it without one, or somewhere it can",
    ),
)


def answers(fault: str) -> Answer:
    """What to do about one kind of failure.

    Args:
      fault: The kind, as `hmz.harnessdrivers._engine.backends.FAULTS` names them.

    Returns:
      Its row, or the one a failure nobody classified gets: the goes the nous asked for and
      its own wait.
    """
    return next((one for one in ANSWERS if one.fault == fault), Answer(fault, "failed"))


#: How a virtual nous and a node may be called.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")


def reads(said: str) -> str:
    """One nous as it is written down, or "" for a text that is no nous.

    Args:
      said: What was written: a concrete nous or a virtual one's name.

    Returns:
      The concrete nous in its canonical spelling, a virtual one's name as it is, or "".
    """
    said = said.strip()
    if "/" not in said:
        return said if virtual(said) else ""
    try:
        _, profile, model, effort, provider = backends.read(said)
    except ValueError:
        return ""
    return spec(profile.name, model, provider, effort)


def virtual(name: str) -> bool:
    """Whether a text can name a virtual nous: a word that is no harness's name."""
    return bool(_WORD.fullmatch(name)) and backends.named(name) is None


def every() -> list[Nous]:
    """Every nous written down, in the order written."""
    return _read(settings.read())


def book() -> Mapping[str, Nous]:
    """One reading of the nous book: every nous written down, by name, in the order written.

    A value that stays as it was read whatever is written after it, so that whatever reads
    it -- :func:`entry`, :func:`reachable`, a :class:`Walk` and the tries of each concrete
    nous it comes to -- reads the same book. A run reads it once as it starts and walks every
    one of its turns through that reading, so that a nous written while it runs is the next
    run's.
    """
    return MappingProxyType({one.name: one for one in every()})


def rule(said: str) -> Nous:
    """What is written down about one nous, as the nous book now stands.

    A concrete nous with an effort that nothing is written against has whatever is written
    against it without its effort: `claude/opus` is every effort of it.

    Args:
      said: The nous.

    Returns:
      Its entry, or one that says nothing.
    """
    return ruled(book(), reads(said) or said.strip())


def entry(name: str, rules: Mapping[str, Nous] | None = None) -> str:
    """The concrete nous a walk of a nous would try first, as far as it can be told now.

    What an agent configured at a virtual nous is built as: its first `use`, and the first
    member of its first `balance`.

    Args:
      name: The nous.
      rules: The reading of the nous book (:func:`book`) it is looked up in, or None for the
        book as it now stands.

    Raises:
      ValueError: For a name that is no nous, or a virtual one with no concrete nous in it.
    """
    held = book() if rules is None else rules
    seen: set[str] = set()
    at = reads(name) or name
    while "/" not in at:
        graph = ruled(held, at).graph
        if at in seen or graph is None:
            raise ValueError(f"{name!r} is no nous written down")
        seen.add(at)
        first = graph.node(graph.start)
        names = first.names() if first is not None else ()
        if not names:
            raise ValueError(f"{name!r} names no nous to start at")
        at = names[0]
    return at


def waits(policy: str, attempt: int, base: float = BASE) -> float:
    """How long to wait before one try, given how many have already failed.

    Args:
      policy: The policy, as :data:`POLICIES` names them; an unknown one waits as the
        default does.
      attempt: Which try this is going to be, counting the first as 1.
      base: The first wait.

    Returns:
      The seconds to wait, never negative and never longer than :data:`CEILING`.
    """
    over = max(attempt - 1, 0)
    if not over:
        return 0.0
    over = min(over, _CLIMBED)
    if policy == "none":
        return 0.0
    if policy == "constant":
        held = base
    elif policy == "linear":
        held = base * over
    elif policy == "fibonacci":
        held = base * _fibonacci(over)
    elif policy == "exponential":
        held = base * 2 ** (over - 1)
    else:
        held = random.uniform(0.0, base * 2 ** (over - 1))  # noqa: S311 -- a wait, not a key
    return min(held, CEILING)


def _fibonacci(over: int) -> int:
    """The nth Fibonacci number, counting 1, 1, 2, 3, 5 from n = 1."""
    before, held = 0, 1
    for _ in range(over - 1):
        before, held = held, before + held
    return held


@dataclass(frozen=True, slots=True)
class Run:
    """A turn to take at one concrete nous, with that nous's own tries.

    Attributes:
      nous: The concrete nous.
      rule: What is written down about it in the reading the walk reads: how many times over
        it is tried, how long it waits between, and for how long it goes on trying.
      deadline: The `time.monotonic()` past which no try is begun, or None for none.
    """

    nous: str
    rule: Nous
    deadline: float | None = None


@dataclass(frozen=True, slots=True)
class Wait:
    """A wait before a virtual nous is walked again.

    Attributes:
      seconds: How long.
      about: The line that narrates it.
    """

    seconds: float
    about: str


@dataclass
class _Stats:
    """What this process has seen of each nous lately, for the strategies to pick by."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    busy: dict[str, int] = field(default_factory=dict[str, int])
    latency: dict[str, float] = field(default_factory=dict[str, float])
    tokens: dict[str, deque[tuple[float, int]]] = field(
        default_factory=dict[str, "deque[tuple[float, int]]"]
    )
    cooling: dict[str, float] = field(default_factory=dict[str, float])
    turned: dict[str, dict[str, float]] = field(
        default_factory=dict[str, "dict[str, float]"]
    )


_SEEN = _Stats()

#: How far back the tokens and the cooling of a nous are remembered, in seconds.
_LATELY = 60.0


def started(names: Iterable[str]) -> None:
    """Counts a turn begun at each of these nous: the concrete one and every pick above it.

    A nous named twice, as a concrete one a balance node picked is, is counted once.
    """
    with _SEEN.lock:
        for name in dict.fromkeys(names):
            _SEEN.busy[name] = _SEEN.busy.get(name, 0) + 1


def finished(
    names: Iterable[str], seconds: float, tokens: int = 0, fault: str | None = None
) -> None:
    """Counts a turn ended at each of these nous: how long it took, what it spent, and how.

    Args:
      names: As :func:`started` was given them, the concrete one last.
      seconds: How long the turn took.
      tokens: How many tokens it spent.
      fault: The fault it failed with, "" for an unclassified failure, or None for none.
    """
    now = time.monotonic()
    names = tuple(names)
    with _SEEN.lock:
        for name in dict.fromkeys(names):
            _SEEN.busy[name] = max(_SEEN.busy.get(name, 0) - 1, 0)
            if fault is None:
                was = _SEEN.latency.get(name)
                _SEEN.latency[name] = (
                    seconds if was is None else 0.7 * was + 0.3 * seconds
                )
            if tokens:
                _SEEN.tokens.setdefault(name, deque()).append((now, tokens))
        if names and fault in ("throttled", "spent"):
            # Only the concrete one failed so: a pick above it may yet answer elsewhere, and
            # its balance node cools it once it has not.
            _SEEN.cooling[names[-1]] = now + _LATELY


def _members(among: Sequence[tuple[str, int]], listing: Listing) -> list[Member]:
    """The members as a strategy is shown them, each priced off `listing` (:func:`_price`)."""
    now = time.monotonic()
    found: list[Member] = []
    with _SEEN.lock:
        for name, weight in among:
            spent = _SEEN.tokens.get(name, deque[tuple[float, int]]())
            while spent and spent[0][0] < now - _LATELY:
                spent.popleft()
            found.append(
                Member(
                    name,
                    weight,
                    _SEEN.busy.get(name, 0),
                    _SEEN.latency.get(name, 0.0),
                    sum(one for _, one in spent),
                    _price(name, listing),
                    _SEEN.cooling.get(name, 0.0) > now,
                )
            )
    return found


def _price(name: str, listing: Listing) -> float | None:
    """What a concrete nous's model costs per million tokens in and out, or None.

    None for a model `listing` does not price both in and out: what it costs is not known.
    """
    if "/" not in name:
        return None
    model, _ = parted(name.partition("/")[2])
    found = listing.price(model)
    if found is None:
        return None
    per = found.per_million
    if "input" not in per or "output" not in per:
        return None
    return per["input"] + per["output"]


def _pick(how: str, key: str, members: list[Member]) -> str:
    """The member a strategy picks, out of those still to try."""
    weights = [max(one.weight, 1) for one in members]
    if how == "round-robin":
        # Smooth weighted round robin, as nginx does it: every member gains its weight, the
        # one furthest ahead is picked, and it gives the whole of the weights back.
        with _SEEN.lock:
            held = _SEEN.turned.setdefault(key, {})
            total = sum(weights)
            for one, weight in zip(members, weights, strict=True):
                held[one.name] = held.get(one.name, 0.0) + weight
            best = max(members, key=lambda one: held[one.name])
            held[best.name] -= total
        return best.name
    if how == "least-busy":
        return min(members, key=lambda one: (one.busy, -one.weight)).name
    if how == "latency":
        return min(members, key=lambda one: (one.latency, -one.weight)).name
    if how == "usage":
        return min(members, key=lambda one: one.tokens / max(one.weight, 1)).name
    if how == "cost":
        return min(
            members, key=lambda one: math.inf if one.price is None else one.price
        ).name
    return random.choices(members, weights)[0].name  # noqa: S311 -- a pick, not a key


class Walk:
    """One turn's walk of a nous: the concrete nous to try, in order, and the waits between.

    Asked :meth:`next` for the first step, and again after each with the fault that step
    failed with; None once there is nowhere left to go. :meth:`landed` once a step answered.
    """

    def __init__(
        self,
        root: str,
        *,
        memo: dict[str, str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        rules: Mapping[str, Nous] | None = None,
        prices: Listing = NOTHING,
    ) -> None:
        """Begins a walk of one nous.

        Args:
          root: The nous the agent was configured at.
          memo: What each balance node picked the last time a turn of this conversation
            answered, kept between its turns and tried first.
          clock: The clock deadlines are read off.
          rules: The reading of the nous book (:func:`book`) the walk goes by, its graphs and
            the tries of every concrete nous it comes to alike; None to read the book once,
            now.
          prices: The price list a balance picking the cheapest member reads.
        """
        self._memo = memo if memo is not None else {}
        self._clock = clock
        self._prices = prices
        self._attempts = 0
        self._last: Run | Wait | None = None
        self._picks: list[tuple[str, str]] = []
        self._rules = book() if rules is None else rules
        self._steps = self._nous(reads(root) or root, (), None)
        self._begun = False

    def next(self, fault: str = "", *, skipped: bool = False) -> Run | Wait | None:
        """The next step, given the fault the last one failed with.

        Args:
          fault: The fault the last step failed with, or "" for none.
          skipped: Whether the last `Run` step was skipped before taking a turn;
            a skipped step spends no attempt of a balance node's `spread` and does
            not cool the member.

        Returns:
          A turn to take, a wait to sit out, or None where the walk has nowhere left.
        """
        try:
            if not self._begun:
                self._begun = True
                step = next(self._steps)
            else:
                if isinstance(self._last, Run) and not skipped:
                    self._attempts += 1
                step = self._steps.send(fault)
        except StopIteration:
            self._last = None
            return None
        self._last = step
        return step

    def picks(self) -> tuple[str, ...]:
        """The members the balance nodes walked into are now at, outermost first."""
        return tuple(member for _, member in self._picks)

    def landed(self) -> None:
        """Keeps what each balance node picked, for the next turn to try first."""
        self._memo.update(dict(self._picks))

    def _nous(
        self,
        name: str,
        above: tuple[str, ...],
        deadline: float | None,
        before: str = "",
    ) -> Generator[Run | Wait, str, tuple[str, bool]]:
        """Walks one nous: its body under its envelope, then its `then`.

        Answers `(fault, expired)`: the fault it failed with, and whether its terminal
        outcome stopped at a deadline. `before` is the fault of the failure before it,
        which is what a nous the deadline leaves no time to begin fails with.
        """
        if name in above or len(above) >= _DEEPEST:
            return "missing", False
        own = ruled(self._rules, name)
        if "/" not in name and own.graph is None:
            return (
                "missing",
                False,
            )  # a virtual nous nobody wrote down, or one taken away
        inside = (*above, name)
        fault, expired = before, False
        if own.graph is None:
            if deadline is not None and self._clock() >= deadline:
                return fault, True
            fault = yield Run(name, own, deadline)
        else:
            since, attempt = self._clock(), 0
            while True:
                attempt += 1
                if attempt > 1:
                    answer = answers(fault)
                    if answer.held or attempt - 1 > own.tries:
                        break
                    waiting = max(waits(own.policy, attempt), answer.least)
                    ends = self._clock() + waiting
                    if (own.timeout and ends - since > own.timeout) or (
                        deadline is not None and ends > deadline
                    ):
                        break
                    yield Wait(
                        waiting,
                        f"{name} failed; walking it again in {waiting:.0f}s "
                        f"({attempt - 1} of {own.tries})",
                    )
                ends = since + own.timeout if own.timeout else None
                inner = ends if deadline is None else min(deadline, ends or deadline)
                fault, expired = yield from self._graph(own.graph, inside, inner, fault)
        if own.then is not None:
            fault, expired = yield from self._graph(own.then, inside, deadline, fault)
        return fault, expired

    def _graph(
        self, graph: Graph, above: tuple[str, ...], deadline: float | None, before: str
    ) -> Generator[Run | Wait, str, tuple[str, bool]]:
        """Walks one graph from its start; answers its fault and whether a deadline stopped it."""
        fault, expired, at, been = before, False, graph.node(graph.start), 0
        while at is not None and been <= len(graph.nodes):
            been += 1
            if at.use:
                fault, expired = yield from self._nous(at.use, above, deadline, fault)
            else:
                fault, expired = yield from self._balance(at, above, deadline, fault)
            at = graph.node(at.after(fault))
        return fault, expired

    def _balance(
        self, node: Node, above: tuple[str, ...], deadline: float | None, before: str
    ) -> Generator[Run | Wait, str, tuple[str, bool]]:
        """Tries the members of a balance node, picked by its strategy, until one answers."""
        key = ">".join((*above, node.id))
        left: list[tuple[str, int]] = list(node.among)
        fault = before
        if not left:
            if deadline is not None and self._clock() >= deadline:
                return fault, True
            return "missing", False
        limit = node.spread or len(left)
        tried = 0
        expired = False
        while left and tried < limit:
            if deadline is not None and self._clock() >= deadline:
                expired = True
                break  # no member is begun past the deadline, so none is picked or cooled
            members = _members(left, self._prices)
            # Cooling members only once no other is left: a rate limit a minute ago is the
            # likeliest rate limit now.
            warm = [one for one in members if not one.cooling] or members
            kept = self._memo.get(key, "")
            pick = (
                kept
                if any(one.name == kept for one in warm)
                else _pick(node.balance, key, warm)
            )
            left = [one for one in left if one[0] != pick]
            attempts = self._attempts
            self._picks.append((key, pick))
            try:
                got, hit = yield from self._nous(pick, above, deadline, fault)
            finally:
                self._picks.pop()
            if self._attempts == attempts:
                if hit:
                    expired = True
                    if not tried:
                        fault = got
                continue
            fault = got
            tried += 1
            if fault in ("throttled", "spent"):
                with _SEEN.lock:
                    _SEEN.cooling[pick] = time.monotonic() + _LATELY
        if tried:
            return fault, False
        if expired:
            return fault, True
        return "missing", False


def walk(
    root: str,
    *,
    memo: dict[str, str] | None = None,
    rules: Mapping[str, Nous] | None = None,
    prices: Listing = NOTHING,
) -> Walk:
    """A walk of one nous, for one turn; see :class:`Walk`."""
    return Walk(root, memo=memo, rules=rules, prices=prices)


def routed(
    was: Profile | None,
    now: Profile | None,
    pin: str,
    role: str,
    *,
    session: str | None = None,
    requested: str | None = None,
) -> str:
    """Resolve one step without changing its identity or the conversation.

    A node pin is already in the target ladder. A session setting replaces the role
    default. Either can leave the choice to the turn by asking for `auto`.
    """
    if pin and pin != AUTO:
        return pin
    level = session or role
    if requested and (not level or level == AUTO):
        level = requested
    if not level or level == AUTO or now is None:
        return level
    return rung(was, now, level)


#: The words a ladder here has for not thinking at all, always its last rung where it has one.
_UNTHINKING = frozenset({"off", "none"})


def rung(was: Profile | None, now: Profile, effort: str) -> str:
    """How hard the agent taking a turn over thinks, in the words its own backend has.

    A word the backend already has is left alone, which is what happens between the CLIs that
    name their rungs the same way. Where it has not got that word, every ladder here is
    written hardest first, so the rung is how far down from the top it was: an agent thinking
    as hard as its CLI could goes on doing so, and one three rungs down goes three rungs down
    whatever the CLI taking over calls them. A ladder that is shorter stops at its own bottom.
    Not thinking at all is the one rung read by what it means rather than where it is: an
    agent told `off` goes on at `none` -- not at whichever rung of a longer ladder is as far
    down as `off` was -- and one told to think a little never lands on a rung that does not.

    Args:
      was: The backend the agent that could not run was, or None for one nothing here knows.
      now: The backend the turn is moving to.
      effort: The word that agent was thinking at.

    Returns:
      A word `now` has, or the one it was given for a backend that lists none -- one whose
      model carries its own effort is refused a word beside the name anyway.
    """
    # The swarm prefix describes how many agents run, independent of the rung.
    if was is not None and was.swarms and not now.swarms:
        effort = effort.removeprefix(SWARM)
    if now.takes(effort):
        return effort
    ladder = was.efforts if was is not None else ()
    at = ladder.index(effort) if effort in ladder else 0
    bottom = now.efforts[-1]
    if effort in _UNTHINKING and bottom in _UNTHINKING:
        return bottom
    onto = now.efforts[min(at, len(now.efforts) - 1)]
    if onto in _UNTHINKING and effort not in _UNTHINKING and len(now.efforts) > 1:
        return now.efforts[-2]
    return onto


def _checked(name: str, graph: Graph | None) -> Graph | None:
    """A graph as it is written down, refused where it does not hold together."""
    if graph is None:
        return None
    ids = [one.id for one in graph.nodes]
    if not ids:
        raise ValueError(f"{name}: a graph needs a node")
    if len(set(ids)) < len(ids):
        raise ValueError(f"{name}: a node id is used twice")
    if graph.start not in ids:
        raise ValueError(f"{name}: the start {graph.start!r} is no node")
    known = {*backends.FAULTS, ANY}
    nodes: list[Node] = []
    for one in graph.nodes:
        if not _WORD.fullmatch(one.id):
            raise ValueError(f"{name}: {one.id!r} cannot name a node")
        if bool(one.use) == bool(one.balance):
            raise ValueError(f"{name}: node {one.id} is a use node or a balance node")
        for fault, to in one.on:
            if fault not in known:
                raise ValueError(f"{name}: node {one.id}: {fault!r} is no fault class")
            if to not in ids:
                raise ValueError(
                    f"{name}: node {one.id} goes to {to!r}, which is no node"
                )
        if one.use:
            use = reads(one.use)
            if not use:
                raise ValueError(f"{name}: node {one.id}: {one.use!r} is not a nous")
            nodes.append(replace(one, use=use))
            continue
        if one.balance not in {made.name for made in STRATEGIES}:
            raise ValueError(
                f"{name}: node {one.id}: {one.balance!r} is no strategy: "
                f"{', '.join(made.name for made in STRATEGIES)}"
            )
        among: list[tuple[str, int]] = []
        for member, weight in one.among:
            said = reads(member)
            if not said:
                raise ValueError(f"{name}: node {one.id}: {member!r} is not a nous")
            if said in dict(among):
                raise ValueError(f"{name}: node {one.id} names {said} twice")
            if weight < 1:
                raise ValueError(f"{name}: node {one.id}: a weight is 1 or more")
            among.append((said, weight))
        if not among:
            raise ValueError(f"{name}: node {one.id} balances nothing")
        if one.spread < 0:
            raise ValueError(f"{name}: node {one.id}: spread is 0 or more")
        nodes.append(replace(one, among=tuple(among)))
    made = Graph(graph.start, tuple(nodes))
    reached: set[str] = set()
    _acyclic(name, made, graph.start, (), reached)
    if unreached := [one for one in ids if one not in reached]:
        raise ValueError(
            f"{name}: {', '.join(unreached)} cannot be reached from the start"
        )
    return made


def _acyclic(
    name: str, graph: Graph, at: str, path: tuple[str, ...], reached: set[str]
) -> None:
    """Refuses a graph whose edges come round, noting every node reached."""
    if at in path:
        raise ValueError(f"{name}: the edges come round at node {at}")
    reached.add(at)
    node = graph.node(at)
    for to in dict(node.on).values() if node is not None else ():
        _acyclic(name, graph, to, (*path, at), reached)


def _holds(found: dict[str, Nous], one: Nous | None) -> None:
    """Holds one entry read, unless its name is taken or it names those held round."""
    if one is None or one.name in found:
        return
    try:
        comes_round({**found, one.name: one}, one.name)
    except ValueError:
        return
    found[one.name] = one


def _read(held: Mapping[str, Any]) -> list[Nous]:
    """Every nous one reading of the settings holds."""
    found: dict[str, Nous] = {}
    said = held.get(_HELD)
    for name, row in cast(
        "dict[object, object]", said if isinstance(said, dict) else {}
    ).items():
        _holds(found, _readone(str(name), row))
    return list(found.values())


def _readone(name: str, row: object) -> Nous | None:
    """One entry as it was written, or None for one that cannot be read."""
    said = reads(name)
    if not said or not isinstance(row, dict):
        return None
    row = cast("dict[str, Any]", row)
    policy = str(row.get("policy") or DEFAULT)
    try:
        one = Nous(
            said,
            tries=counted(row.get("tries")),
            policy=policy if named(policy) else DEFAULT,
            timeout=_seconds(row.get("timeout")),
            graph=_checked(said, graph_of(row.get("graph"))),
            then=_checked(said, graph_of(row.get("then"))),
        )
    except (TypeError, ValueError):
        return None
    if ("/" in said) == one.virtual or not one.says():
        return None
    return one


def _seconds(said: object) -> float:
    """One length of time as it was written down, and none for anything that is not."""
    try:
        held = float(cast("float", said))
    except (OverflowError, TypeError, ValueError):
        return 0.0
    return max(held, 0.0) if math.isfinite(held) else 0.0
