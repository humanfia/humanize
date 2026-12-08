"""Every nous a daemon has written down, as a program of the SDK reads and writes them.

A nous is what an agent thinks with: a concrete one, `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`, or a
virtual one, a name that stands for a graph of other nous. What is written down is the
daemon's, read and written through its `nous.*` methods and never out of the settings file:
:class:`NousBook` is those methods with the records a program holds a nous as, which are
:mod:`hmz.model.nous`'s: the ones the daemon and the terminal interface hold one as too.

What needs nothing written down -- spelling a nous, reading a graph out of the shapes one is
written in, showing it as the daemon's methods carry it -- is worked out here, and what checks
a nous against the others asks the daemon only for them and for the words it knows. What a
balance node picks by is the daemon's: a strategy is a function, which no wire carries, so
none is added from here.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

from hmz.model import Refused
from hmz.model.nous import (
    ANY,
    Graph,
    Node,
    Nous,
    Policy,
    Strategy,
    bare,
    chain,
    graph_of,
    loops,
    shown,
    spec,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from hmz.sdk.client import Client
    from hmz.sdk.families import nous as family

__all__ = ["NousBook"]

#: How a virtual nous and a node may be called.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")

#: The code a daemon answers `nous.clear` with for a nous with nothing written.
_NONE = 404


class NousBook:
    """Every nous the daemon has written down, and the things that can happen to one."""

    def __init__(self, connect: Callable[[], Client] | None = None) -> None:
        """Holds how the daemon is reached, and reaches it for nothing yet.

        Args:
          connect: What opens a session with the daemon, once a call is made and closed
            after it; None for this machine's, started where none runs.
        """
        self._connect = connect

    def _book(self, ask: Callable[[family.Nous], family.Book]) -> family.Book:
        """What one call of `nous.*` answers, over a session of its own."""
        if self._connect is None:
            from hmz.sdk.client import Client

            client = Client.local(kind="sdk")
        else:
            client = self._connect()
        with client:
            return ask(client.nous)

    def _listed(self) -> family.Book:
        return self._book(lambda nous: nous.list())

    @property
    def default(self) -> str:
        """How a failed turn waits unless somebody said otherwise."""
        return self._listed().default

    def all(self) -> list[Nous]:
        """Every nous, in the order written down."""
        return [_nous(one) for one in self._listed().nous]

    def policies(self) -> tuple[Policy, ...]:
        """How long a failed turn waits before it is taken again, plainest first."""
        return tuple(Policy(one.name, one.about) for one in self._listed().policies)

    def named(self, policy: str) -> Policy | None:
        """The wait one name means, or None for a name none of them goes by."""
        return next((one for one in self.policies() if one.name == policy), None)

    def strategies(self) -> tuple[Strategy, ...]:
        """How a balance node may pick, as the daemon knows them."""
        return tuple(Strategy(one.name, one.about) for one in self._listed().strategies)

    def faults(self) -> tuple[str, ...]:
        """What a node's edges may be named after: every fault class, and `*` for any."""
        return self._listed().faults

    def reads(self, said: str) -> str:
        """One nous as it is written down, and "" for a text that is no nous.

        Worked out of its words alone: a concrete nous is spelled `HARNESS[@ACCOUNT]/MODEL`
        with its effort, `auto` being none; a harness's other names are not told apart from
        it here, and the daemon refuses a harness it has none of where the nous is written.
        """
        return _reads(said)

    def spec(
        self, backend: str, model: str, provider: str = "", effort: str = ""
    ) -> str:
        """One concrete nous, out of the four things it is."""
        return spec(backend, model, provider, effort)

    def rule(self, said: str) -> Nous:
        """What is written down about one nous, which says nothing where nothing is.

        A concrete nous with an effort that nothing is written against has whatever is written
        against it without its effort.
        """
        return _rule(self.all(), said)

    def graph(self, said: object) -> Graph | None:
        """A graph out of a nous, a list of nous tried in turn, or `start` and `nodes`.

        Raises:
          TypeError: For a shape that is none of those.
        """
        return _graph_of(said)

    def shown(self, graph: Graph | None) -> dict[str, Any] | None:
        """A graph as the daemon's methods carry it: whole, its nodes a list, or None."""
        return shown(graph)

    def check(self, nous: Nous, among: Sequence[Nous] | None = None) -> Nous:
        """One nous as :meth:`put` would write it beside `among`, without writing it.

        Args:
          nous: The nous, whole.
          among: Every other nous it is to be written beside, or None for those the daemon
            has written down.

        Raises:
          ValueError: For a nous that cannot be.
        """
        book = self._listed()
        return _check(
            nous,
            [_nous(one) for one in book.nous] if among is None else among,
            _Words.of(book),
        )

    def checked(self, name: str, graph: Graph) -> Graph:
        """One graph of the nous `name` as it would be written, without writing it.

        Raises:
          ValueError: For a graph that does not hold together.
        """
        return cast("Graph", _checked(name, graph, _Words.of(self._listed())))

    def put(self, nous: Nous) -> Nous:
        """Writes one nous down, whole, in place of whatever was under its name.

        Raises:
          ValueError: For a nous the daemon refuses, or a graph of it.
        """
        name = nous.name
        book = self._book(
            lambda family: family.set(
                name,
                tries=nous.tries,
                policy=nous.policy or None,
                timeout=nous.timeout,
                graph=shown(nous.graph),
                then=shown(nous.then),
            )
        )
        return _written(book, nous)

    def write(
        self,
        name: str,
        *,
        tries: int = 0,
        policy: str = "",
        timeout: float = 0.0,
        graph: object = None,
        then: object = None,
    ) -> Nous:
        """Writes one nous down, whole, in place of whatever was under its name.

        Args:
          name: A concrete nous, or what agents name a virtual one by.
          tries: How many times over its body is taken again before `then`.
          policy: How long to wait between those tries, or "" for the default.
          timeout: The longest the trying again may go on for, 0 for no limit.
          graph: A virtual nous's graph, in any shape :meth:`graph` reads, or None for a
            concrete one.
          then: Where a turn goes once those tries are spent, likewise, or None for nowhere.

        Returns:
          The nous as written.

        Raises:
          ValueError: For a nous the daemon refuses.
          TypeError: For a graph of no shape there is.
        """
        return self.put(
            Nous(name, tries, policy, timeout, _graph_of(graph), _graph_of(then))
        )

    def retrying(self, said: str, tries: int, policy: str, timeout: float) -> Nous:
        """Says how a failed turn at one nous is taken again before its `then`.

        Raises:
          ValueError: If it is not a nous, or the numbers are not ones to try again by.
        """
        was = self.rule(said)
        return self.put(replace(was, tries=tries, policy=policy, timeout=timeout))

    def then(self, said: str, to: Graph | Sequence[str] | None) -> Nous:
        """Says where one nous's turns go once its tries are spent.

        Args:
          said: The nous.
          to: A graph, the nous tried one after another, or None or nothing for nowhere. A
            single string is one nous rather than a list of its letters.

        Raises:
          ValueError: For a graph the daemon refuses.
        """
        if isinstance(to, str):
            to = [to] if to.strip() else []
        graph = to if isinstance(to, Graph) or to is None else chain(to)
        return self.put(replace(self.rule(said), then=graph))

    def renamed(self, said: str, name: str) -> Nous:
        """Gives a virtual nous another name, every graph naming it following.

        Raises:
          ValueError: For a name that is no virtual nous, or one already taken.
        """
        to = name.strip()
        book = self._book(lambda family: family.rename(said.strip(), to))
        found = next((one for one in book.nous if one.name == to), None)
        if found is None:
            raise ValueError(f"{said!r} is no virtual nous written down")
        return _nous(found)

    def entry(self, said: str) -> str:
        """The concrete nous a walk of this nous starts at.

        Raises:
          ValueError: For a name that is no nous, or one with no concrete nous in it.
        """
        every = self.all()
        seen: set[str] = set()
        at = _reads(said) or said
        while "/" not in at:
            graph = _rule(every, at).graph
            if at in seen or graph is None:
                raise ValueError(f"{said!r} is no nous written down")
            seen.add(at)
            first = graph.node(graph.start)
            names = first.names() if first is not None else ()
            if not names:
                raise ValueError(f"{said!r} names no nous to start at")
            at = names[0]
        return at

    def clear(self, said: str) -> bool:
        """Takes one nous away; whether there was one.

        Raises:
          ValueError: For a virtual nous another nous still names.
        """
        name = _reads(said) or said.strip()
        try:
            self._book(lambda family: family.clear(name))
        except Refused as why:
            if why.code == _NONE:
                return False
            raise
        return True


@dataclass(frozen=True, slots=True)
class _Words:
    """What a graph's nodes may say, as the daemon knows it."""

    faults: frozenset[str]
    strategies: tuple[str, ...]
    policies: tuple[str, ...]

    @classmethod
    def of(cls, book: family.Book) -> _Words:
        return cls(
            frozenset(book.faults) | {ANY},
            tuple(one.name for one in book.strategies),
            tuple(one.name for one in book.policies),
        )


def _nous(one: family.Entry) -> Nous:
    """One entry the daemon answered, as a program holds it."""
    return Nous(
        one.name,
        one.tries,
        one.policy,
        one.timeout,
        _from(one.graph),
        _from(one.then),
    )


def _from(graph: family.Graph | None) -> Graph | None:
    if graph is None:
        return None
    return Graph(
        graph.start,
        tuple(
            Node(
                one.id,
                use=one.use,
                balance=one.balance,
                among=tuple((each.nous, each.weight) for each in one.among),
                spread=one.spread,
                on=tuple(one.on.items()),
            )
            for one in graph.nodes
        ),
    )


def _written(book: family.Book, nous: Nous) -> Nous:
    """The nous as the daemon wrote it, or as given where it says nothing to keep."""
    name = _reads(nous.name) or nous.name.strip()
    found = next((one for one in book.nous if one.name == name), None)
    if found is not None:
        return _nous(found)
    return replace(nous, name=name, policy=nous.policy or book.default)


def _reads(said: str) -> str:
    """A concrete nous in its canonical spelling, a virtual one's name as it is, or ""."""
    from hmz.model.agents import parted

    said = said.strip()
    if "/" not in said:
        return said if _WORD.fullmatch(said) else ""
    backend, _, rest = said.partition("/")
    model, effort = parted(rest)
    backend, at, provider = backend.partition("@")
    backend, model, provider = backend.strip(), model.strip(), provider.strip()
    if not _WORD.fullmatch(backend) or not model or (at and not provider):
        return ""
    rung = effort.strip()  # `auto` is no effort, which `spec` spells as none
    return spec(backend, model, provider, rung)


def _rule(every: Iterable[Nous], said: str) -> Nous:
    name = _reads(said) or said.strip()
    held = {one.name: one for one in every}
    found = held.get(name) or held.get(bare(name))
    return replace(found, name=name) if found is not None else Nous(name)


def _graph_of(said: object) -> Graph | None:
    """A graph as a program gives it: a :class:`Graph`, or any shape `graph_of` reads.

    Raises:
      TypeError: For a shape that is none of those.
    """
    if isinstance(said, Graph):
        return said
    if isinstance(said, tuple):
        said = list(cast("tuple[object, ...]", said))
    return graph_of(said)


def _check(nous: Nous, among: Iterable[Nous], words: _Words) -> Nous:
    """One nous as the daemon would write it beside `among`, refused where it cannot be."""
    name = _reads(nous.name)
    if not name:
        raise ValueError(
            f"{nous.name!r} is not a nous: expected HARNESS[@ACCOUNT]/MODEL[:EFFORT] or a name"
        )
    if "/" in name and nous.graph is not None:
        raise ValueError(f"{name} is a concrete nous, and has no graph")
    if "/" not in name and nous.graph is None:
        raise ValueError(f"{name} is a virtual nous, and needs a graph")
    if nous.policy not in words.policies:
        raise ValueError(
            f"{nous.policy!r} is not a retry policy: {', '.join(words.policies)}"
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
        graph=_checked(name, nous.graph, words),
        then=_checked(name, nous.then, words),
    )
    others = {one.name: one for one in among}
    others.pop(name, None)
    loops(others | ({name: made} if made.says() else {}))
    return made


def _checked(name: str, graph: Graph | None, words: _Words) -> Graph | None:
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
    nodes: list[Node] = []
    for one in graph.nodes:
        if not _WORD.fullmatch(one.id):
            raise ValueError(f"{name}: {one.id!r} cannot name a node")
        if bool(one.use) == bool(one.balance):
            raise ValueError(f"{name}: node {one.id} is a use node or a balance node")
        for fault, to in one.on:
            if fault not in words.faults:
                raise ValueError(f"{name}: node {one.id}: {fault!r} is no fault class")
            if to not in ids:
                raise ValueError(
                    f"{name}: node {one.id} goes to {to!r}, which is no node"
                )
        if one.use:
            use = _reads(one.use)
            if not use:
                raise ValueError(f"{name}: node {one.id}: {one.use!r} is not a nous")
            nodes.append(replace(one, use=use))
            continue
        if one.balance not in words.strategies:
            raise ValueError(
                f"{name}: node {one.id}: {one.balance!r} is no strategy: "
                f"{', '.join(words.strategies)}"
            )
        nodes.append(replace(one, among=_among(name, one)))
    made = Graph(graph.start, tuple(nodes))
    reached: set[str] = set()
    _acyclic(name, made, graph.start, (), reached)
    if unreached := [one for one in ids if one not in reached]:
        raise ValueError(
            f"{name}: {', '.join(unreached)} cannot be reached from the start"
        )
    return made


def _among(name: str, node: Node) -> tuple[tuple[str, int], ...]:
    """What a balance node picks out of, each nous canonical, refused where it cannot be."""
    among: list[tuple[str, int]] = []
    for member, weight in node.among:
        said = _reads(member)
        if not said:
            raise ValueError(f"{name}: node {node.id}: {member!r} is not a nous")
        if said in dict(among):
            raise ValueError(f"{name}: node {node.id} names {said} twice")
        if weight < 1:
            raise ValueError(f"{name}: node {node.id}: a weight is 1 or more")
        among.append((said, weight))
    if not among:
        raise ValueError(f"{name}: node {node.id} balances nothing")
    if node.spread < 0:
        raise ValueError(f"{name}: node {node.id}: spread is 0 or more")
    return tuple(among)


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
