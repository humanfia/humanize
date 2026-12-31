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
fault classes of :data:`hmz.coganchor.backends.FAULTS` -- or else its `*` edge, and a node with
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

from hmz.coganchor import backends
from hmz.coganchor._internal import settings
from hmz.coganchor._internal.model.accounts import AUTO, SWARM
from hmz.coganchor._internal.model.agents import parted
from hmz.coganchor._internal.model.nous import (
    ANY,
    DEFAULT,
    POLICIES,
    STRATEGIES,
    Graph,
    Member,
    Node,
    Nous,
    Strategy,
    bare,
    chain,
    comes_round,
    counted,
    graph_of,
    loops,
    named,
    names_of,
    ruled,
    spec,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping, Sequence

    from hmz.coganchor.backends import Profile
    from hmz.coganchor.prices import Listing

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
    "candidates",
    "check",
    "checked",
    "clear",
    "entry",
    "every",
    "finished",
    "put",
    "reachable",
    "reads",
    "renamed",
    "retrying",
    "routed",
    "rule",
    "rung",
    "started",
    "strategies",
    "strategy",
    "then",
    "virtual",
    "waits",
    "walk",
]

#: Where in Humanize's settings every nous is written down, by name.
_HELD = "nous"

#: Where versions before nous wrote the chains a failed turn fell back along, read once and
#: carried over as `then` at the next write.
_WAS = "fallbacks"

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
      fault: The kind, as `hmz.coganchor.backends.FAULTS` names them, and "" for one nobody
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
      fault: The kind, as `hmz.coganchor.backends.FAULTS` names them.

    Returns:
      Its row, or the one a failure nobody classified gets: the goes the nous asked for and
      its own wait.
    """
    return next((one for one in ANSWERS if one.fault == fault), Answer(fault, "failed"))


#: Strategies a program added, by name: `(members) -> the name of the one to pick`.
_ADDED: dict[str, tuple[Strategy, Callable[[Sequence[Member]], str]]] = {}


def strategy(
    name: str, about: str, picks: Callable[[Sequence[Member]], str]
) -> Strategy:
    """Adds a strategy of one's own, for every balance node in this process that names it.

    Args:
      name: What a balance node names it by; not one of :data:`STRATEGIES`.
      about: One line saying what it picks.
      picks: Given the members still to try, the name of the one to try next. A name that is
        none of them is the first of them.

    Returns:
      The strategy.

    Raises:
      ValueError: For a name already built in, or one that is not a word.
    """
    if not _WORD.fullmatch(name) or any(one.name == name for one in STRATEGIES):
        raise ValueError(f"{name!r} cannot name a strategy of your own")
    made = Strategy(name, about)
    _ADDED[name] = (made, picks)
    return made


def strategies() -> tuple[Strategy, ...]:
    """Every strategy, built in and added, built in first."""
    return STRATEGIES + tuple(made for made, _ in _ADDED.values())


#: How a virtual nous, a node and an added strategy may be called.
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


def check(nous: Nous, among: Iterable[Nous] | None = None) -> Nous:
    """One nous as :func:`put` would write it, without writing it.

    Args:
      nous: The nous, whole.
      among: Every other nous it is to be written beside, or None for those written down.

    Returns:
      It, as it would be written: its name and the nous of its graphs canonical.

    Raises:
      ValueError: As :func:`put` does.
    """
    name = reads(nous.name)
    if not name:
        raise ValueError(
            f"{nous.name!r} is not a nous: expected HARNESS[@ACCOUNT]/MODEL[:EFFORT] or a name"
        )
    if "/" in name and nous.graph is not None:
        raise ValueError(f"{name} is a concrete nous, and has no graph")
    if "/" not in name and nous.graph is None:
        raise ValueError(f"{name} is a virtual nous, and needs a graph")
    if named(nous.policy) is None:
        raise ValueError(
            f"{nous.policy!r} is not a retry policy: "
            f"{', '.join(one.name for one in POLICIES)}"
        )
    if (
        nous.tries < 0
        or not math.isfinite(nous.tries)
        or not math.isfinite(nous.timeout)
        or nous.timeout < 0
    ):
        raise ValueError("tries and seconds are counts, not debts or infinities")
    made = replace(
        nous,
        name=name,
        timeout=float(nous.timeout),
        graph=_checked(name, nous.graph),
        then=_checked(name, nous.then),
    )

    others = {one.name: one for one in (every() if among is None else among)}
    others.pop(name, None)
    loops(others | ({name: made} if made.says() else {}))
    return made


def checked(name: str, graph: Graph) -> Graph:
    """One graph of a nous as it would be written, without writing it.

    Raises:
      ValueError: For a graph that does not hold together, naming `name` in why.
    """
    return cast("Graph", _checked(name, graph))


def put(nous: Nous) -> Nous:
    """Writes one nous down in place of whatever was written under its name.

    Args:
      nous: The nous, whole.

    Returns:
      It, as written: its name canonical.

    Raises:
      ValueError: For a nous that cannot be: a name that is no nous, a concrete one with a
        graph or a virtual one without one, a policy or a number nothing waits by, a graph
        that does not hold together, or one that comes round to a nous on its way.
      OSError: If the settings cannot be read, or written.
    """
    made = check(nous)
    name = made.name

    def change(held: dict[str, Any]) -> None:
        kept = {one.name: one for one in _read(held)}
        kept.pop(name, None)
        if made.says():
            kept[name] = made
        loops(kept)
        _write(held, kept.values())

    settings.changes(change)
    return made


def retrying(said: str, tries: int, policy: str, timeout: float) -> Nous:
    """Says how many times over a failed turn at one nous is taken again, and how.

    Raises:
      ValueError: As :func:`put` does.
      OSError: If the settings cannot be read, or written.
    """
    was = rule(said)
    return put(replace(was, tries=tries, policy=policy, timeout=timeout))


def then(said: str, to: Graph | Sequence[str] | None) -> Nous:
    """Says where one nous's turns go once its tries are spent.

    Args:
      said: The nous.
      to: A graph, the nous tried one after another, or None or nothing for nowhere. A
        single string is one nous rather than a list of its letters.

    Raises:
      ValueError: As :func:`put` does.
      OSError: If the settings cannot be read, or written.
    """
    if isinstance(to, str):
        to = [to] if to.strip() else []
    graph = to if isinstance(to, Graph) or to is None else chain(to)
    return put(replace(rule(said), then=graph))


def clear(said: str) -> bool:
    """Takes one nous away, envelope, graph and `then` alike.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: For a nous another nous's graph still names.
      OSError: If the settings cannot be read, or written.
    """
    name = reads(said) or said.strip()
    if all(one.name != name for one in every()):
        return False

    def change(held: dict[str, Any]) -> None:
        kept = {one.name: one for one in _read(held)}
        kept.pop(name, None)
        if "/" not in name:
            for one in kept.values():
                if name in names_of(one):
                    raise ValueError(f"{one.name} still names {name}")
        _write(held, kept.values())

    settings.changes(change)
    return True


def renamed(said: str, name: str) -> Nous:
    """Gives a virtual nous another name, every graph that names it following.

    Returns:
      The nous under its new name.

    Raises:
      ValueError: For a name that is no virtual nous written down, a new name that cannot
        name one, or one already taken.
      OSError: If the settings cannot be read, or written.
    """
    was, name = said.strip(), name.strip()
    if not virtual(name):
        raise ValueError(f"{name!r} cannot name a virtual nous")
    found: list[Nous] = []

    def change(held: dict[str, Any]) -> None:
        kept = {one.name: one for one in _read(held)}
        if was not in kept or "/" in was:
            raise ValueError(f"{was!r} is no virtual nous written down")
        if name in kept and name != was:
            raise ValueError(f"{name} is already a nous")

        def moved(graph: Graph | None) -> Graph | None:
            if graph is None:
                return None
            return replace(
                graph,
                nodes=tuple(
                    replace(
                        one,
                        use=name if one.use == was else one.use,
                        among=tuple(
                            (name if member == was else member, weight)
                            for member, weight in one.among
                        ),
                    )
                    for one in graph.nodes
                ),
            )

        made = {
            (name if one.name == was else one.name): replace(
                one,
                name=name if one.name == was else one.name,
                graph=moved(one.graph),
                then=moved(one.then),
            )
            for one in kept.values()
        }
        found.append(made[name])
        _write(held, made.values())

    settings.changes(change)
    return found[0]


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


def _members(among: Sequence[tuple[str, int]], listing: Listing | None) -> list[Member]:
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


def _price(name: str, listing: Listing | None) -> float | None:
    """What a concrete nous's model costs per million tokens in and out, or None.

    Off `listing`, the list the turn's run read as it started, or the list as it is kept for
    None. None for a model it does not price both in and out: what it costs is not known.
    """
    if "/" not in name:
        return None
    from hmz.coganchor import prices

    model, _ = parted(name.partition("/")[2])
    try:
        found = prices.price(model) if listing is None else listing.price(model)
    except Exception:  # noqa: BLE001 -- a list that cannot be read prices nothing
        return None
    if found is None:
        return None
    per = found.per_million
    if "input" not in per or "output" not in per:
        return None
    return per["input"] + per["output"]


def _pick(how: str, key: str, members: list[Member]) -> str:
    """The member a strategy picks, out of those still to try."""
    if how in _ADDED:
        said = _ADDED[how][1](tuple(members))
        return said if any(one.name == said for one in members) else members[0].name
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
        prices: Listing | None = None,
        checking: bool = False,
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
          prices: The price list a balance picking the cheapest member reads, as the run the
            turn is of read it as it started; None for the list as it is kept.
          checking: Visit possible candidates without retrying or making balance picks.
        """
        self._memo = memo if memo is not None else {}
        self._clock = clock
        self._prices = prices
        self._checking = checking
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
                    if self._checking or answer.held or attempt - 1 > own.tries:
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
        if self._checking:
            for name in node.names():
                yield from self._nous(name, above, deadline, before)
            return "missing", False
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


def candidates(root: str, rules: Mapping[str, Nous] | None) -> Iterable[str]:
    """Follow missing edges without spending retries, deadlines or balance picks."""
    checking = Walk(root, rules=rules, checking=True, clock=lambda: 0.0)
    while (step := checking.next("missing", skipped=True)) is not None:
        if isinstance(step, Run):
            yield step.nous


def walk(
    root: str,
    *,
    memo: dict[str, str] | None = None,
    rules: Mapping[str, Nous] | None = None,
    prices: Listing | None = None,
) -> Walk:
    """A walk of one nous, for one turn; see :class:`Walk`."""
    return Walk(root, memo=memo, rules=rules, prices=prices)


#: Every fault a turn may fail with, as the edges of a node name them: each class there is, and
#: "" for one nobody classified.
_FAILINGS = frozenset({*backends.FAULTS, ""})

#: What a walk fails with where it takes no turn at all.
_NOWHERE = frozenset({"missing"})


def reachable(root: str, rules: Mapping[str, Nous]) -> tuple[str, ...]:
    """Every concrete nous a turn of an agent configured at `root` can be taken at.

    Read off one reading of the nous book as a :class:`Walk` reads it, whatever has been
    seen so far: every nous a `use` names, every member of a balance node whatever its
    strategy, weights, spread, cooling or remembered pick, and every `then`, through virtual
    nous as deep as a walk goes. A node is left by every edge its failures can take. A turn
    may fail with whatever its CLI says; a nous under which a walk takes no turn at all -- on
    its own way round, deeper than a walk goes, or virtual and written down nowhere -- fails
    `missing`; and a nous with a `then` fails as its `then` does. A virtual nous with a timeout
    of its own is taken to fail with any fault where anything in it looks at the clock -- a
    concrete nous, a balance node -- since its deadline may fall first, and that hands on the
    fault before it. Past a deadline a walk takes no turn, so no edge a deadline alone leads
    down comes to a route.

    Each is named as the agent taking the turn there is configured
    (`hmz.coganchor.agents.base.AgentBase.stand_in`): the agent itself at its own nous and
    at that nous without its effort; elsewhere one at the harness, account and model the nous
    names. Only a concrete root carries its effort down the ladder. A virtual root's
    entry pin belongs to that node alone. An unknown harness or an unsupported
    effort is no route; a turn is carried past it with the
    fault of the try that failed last, which is taken here to be any fault, so every edge out
    of it is followed. Two routes alike in harness, account, model and effort are one.

    Args:
      root: What the agent was configured at: a virtual nous's name, or its concrete nous.
      rules: One reading of the nous book (:func:`book`).

    Returns:
      Each route once, in its canonical spelling, in the order a walk first comes to it:
      depth first, a graph from its start along each node's edges as they are written, a
      node's own nous as they are written, and a nous's own graph before its `then`.

    Raises:
      ValueError: For a root that is no nous, or a virtual one with no concrete nous in it to
        start at, which no agent is configured at (:func:`entry`).
    """
    own = entry(root, rules)
    if "/" not in root:
        own = bare(own) or own
    routes: dict[str, None] = {}
    # What a walk of a nous may fail with, and whether it looks at the clock anywhere, by how
    # deep it is walked: worked out once so, unless a nous on its own way round was cut short
    # under it, where the way it was come to has a say.
    known: dict[tuple[str, int], tuple[frozenset[str], bool]] = {}
    cut = 0

    def fails(name: str, above: tuple[str, ...]) -> tuple[frozenset[str], bool]:
        nonlocal cut
        if name in above:
            cut += 1
            return _NOWHERE, False
        key = (name, len(above))
        if key in known:
            return known[key]
        was = cut
        held = ruled(rules, name)
        if len(above) >= _DEEPEST or ("/" not in name and held.graph is None):
            found, clocked = _NOWHERE, False
        else:
            inside = (*above, name)
            if held.graph is None:
                if route := _stood(name, own):
                    routes.setdefault(route)
                found, clocked = _FAILINGS, True
            else:
                found, clocked = ends(held.graph, inside)
                if clocked and held.timeout:
                    found = _FAILINGS
            if held.then is not None:
                found, later = ends(held.then, inside)
                clocked = clocked or later
        if cut == was:
            known[key] = found, clocked
        return found, clocked

    def ends(graph: Graph, above: tuple[str, ...]) -> tuple[frozenset[str], bool]:
        ended: set[str] = set()
        been: set[str] = set()
        clocked = False
        # Depth first, the first edge as written taken first.
        stack = [graph.start]
        while stack:
            at = stack.pop()
            node = graph.node(at)
            if node is None or at in been:
                continue
            been.add(at)
            clocked = clocked or bool(node.balance)
            faults: set[str] = set()
            for one in node.names():
                failed, looks = fails(one, above)
                faults |= failed
                clocked = clocked or looks
            onward = {node.after(fault) for fault in faults}
            ended.update(fault for fault in faults if not node.after(fault))
            stack.extend(to for _, to in reversed(node.on) if to in onward)
        # A graph whose walk comes to no end of its own fails as what came before it did.
        return frozenset(ended) or _FAILINGS, clocked

    fails(reads(root) or root, ())
    return tuple(routes)


def _stood(place: str, own: str) -> str:
    """The concrete nous an agent configured at `own` takes a turn at `place` as, or "".

    Args:
      place: Where the turn goes, a concrete nous.
      own: The concrete nous the agent is configured at, in its canonical spelling.

    Returns:
      What :func:`reachable` names the route, or "" for a place no agent can be configured at.
    """
    backend, _, rest = (reads(place) or place).partition("/")
    model, effort = parted(rest)
    backend, _, account = backend.partition("@")
    now = backends.named(backend)
    if now is None:
        return ""
    was, _, held = own.partition("/")
    level = routed(backends.named(was.partition("@")[0]), now, effort, parted(held)[1])
    return spec(now.name, model, account, level) if now.takes(level) else ""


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
        if one.balance not in {made.name for made in strategies()}:
            raise ValueError(
                f"{name}: node {one.id}: {one.balance!r} is no strategy: "
                f"{', '.join(made.name for made in strategies())}"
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
    """Every nous one reading of the settings holds, and the old chains carried over."""
    found: dict[str, Nous] = {}
    said = held.get(_HELD)
    for name, row in cast(
        "dict[object, object]", said if isinstance(said, dict) else {}
    ).items():
        _holds(found, _readone(str(name), row))
    was = held.get(_WAS)
    for row in cast("list[object]", was if isinstance(was, list) else []):
        if not isinstance(row, dict):
            continue
        row = cast("dict[str, Any]", row)
        to: object = row.get("to")
        old: dict[str, object] = {
            "tries": row.get("tries"),
            "policy": row.get("policy"),
            "timeout": row.get("timeout"),
            "then": cast("list[object]", to) if isinstance(to, list) else [],
        }
        _holds(found, _readone(str(row.get("spec") or ""), old))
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


def _write(held: dict[str, Any], every: Iterable[Nous]) -> None:
    """Every nous into one reading of the settings, the old chains gone."""
    rows: dict[str, Any] = {}
    for one in every:
        row: dict[str, Any] = {
            "tries": one.tries,
            "policy": one.policy,
            "timeout": one.timeout,
        }
        if one.graph is not None:
            row["graph"] = written(one.graph)
        if one.then is not None:
            row["then"] = written(one.then)
        rows[one.name] = row
    held[_HELD] = rows
    held.pop(_WAS, None)


def _seconds(said: object) -> float:
    """One length of time as it was written down, and none for anything that is not."""
    try:
        held = float(cast("float", said))
    except (OverflowError, TypeError, ValueError):
        return 0.0
    return max(held, 0.0) if math.isfinite(held) else 0.0
