"""Every nous a daemon has written down, as a program of the SDK reads and writes them.

A nous is what an agent thinks with: a concrete one, `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`, or a
virtual one, a name that stands for a graph of other nous. What is written down is the
daemon's, read and written through its `nous.*` methods and never out of the settings file:
:class:`NousBook` is those methods with the records a program holds a nous as.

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

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from hmz.sdk.client import Client
    from hmz.sdk.families import nous as family

__all__ = ["Graph", "Node", "Nous", "NousBook", "Policy", "Strategy"]

#: The edge a node follows for a fault no edge of its own names.
_ANY = "*"

#: The written form of no effort at all, which a nous is spelled without.
_AUTO = "auto"

#: How a virtual nous and a node may be called.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")

#: The code a daemon answers `nous.clear` with for a nous with nothing written.
_NONE = 404


@dataclass(frozen=True, slots=True)
class Policy:
    """One way of waiting between tries: what it is called, and what it does."""

    name: str
    about: str


@dataclass(frozen=True, slots=True)
class Strategy:
    """One way a balance node picks the nous a turn is taken at."""

    name: str
    about: str


@dataclass(frozen=True, slots=True)
class Node:
    """One node of a graph: a nous to use, or several to balance among.

    Attributes:
      id: What the graph's edges call it.
      use: The nous it takes the turn at, for a use node, or "".
      balance: The strategy it picks by, for a balance node, or "".
      among: The nous it picks out of, each with its weight, in the order written.
      spread: How many of them it tries before it fails, 0 for all of them.
      on: Where a fault goes next, by fault class or `*`.
    """

    id: str
    use: str = ""
    balance: str = ""
    among: tuple[tuple[str, int], ...] = ()
    spread: int = 0
    on: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Graph:
    """Nodes, and the edges a failure follows between them from `start`."""

    start: str
    nodes: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Nous:
    """One nous as it is written down.

    Attributes:
      name: A concrete nous, or a virtual one's name.
      tries: How many times over its body is taken again before `then`.
      policy: How long is waited between those tries, as a policy names it.
      timeout: The longest the trying again may go on for, in seconds, 0.0 for no limit.
      graph: What a virtual nous is, or None for a concrete one.
      then: Where a turn goes once those tries are spent, or None for nowhere.
    """

    name: str
    tries: int = 0
    policy: str = "exponential-jitter"
    timeout: float = 0.0
    graph: Graph | None = None
    then: Graph | None = None

    @property
    def virtual(self) -> bool:
        """Whether it is a graph rather than a harness."""
        return self.graph is not None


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
        return _spec(backend, model, provider, effort)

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
        return _shown(graph)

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
                graph=_shown(nous.graph),
                then=_shown(nous.then),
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
        graph = to if isinstance(to, Graph) or to is None else _chain(to)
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
            first = _node(graph, graph.start)
            names = _names(first) if first is not None else ()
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
            frozenset(book.faults) | {_ANY},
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


def _spec(backend: str, model: str, provider: str = "", effort: str = "") -> str:
    """`<backend>[@<provider>]/<model>[:<effort>]`, `:auto` where a model's own name ends in one."""
    from hmz.model.agents import parted

    account = f"@{provider}" if provider else ""
    if not effort or effort == _AUTO:
        effort = _AUTO if parted(model)[1] else ""
    rung = f":{effort}" if effort else ""
    return f"{backend}{account}/{model}{rung}"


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
    rung = effort.strip()
    return _spec(backend, model, provider, "" if rung == _AUTO else rung)


def _bare(name: str) -> str:
    """A concrete nous without its effort, or "" for one that has none to drop."""
    from hmz.model.agents import parted

    if "/" not in name:
        return ""
    backend, _, rest = name.partition("/")
    model, effort = parted(rest)
    return _spec(backend, model) if effort else ""


def _rule(every: Iterable[Nous], said: str) -> Nous:
    name = _reads(said) or said.strip()
    held = {one.name: one for one in every}
    found = held.get(name) or held.get(_bare(name))
    return replace(found, name=name) if found is not None else Nous(name)


def _node(graph: Graph, id_: str) -> Node | None:
    return next((one for one in graph.nodes if one.id == id_), None)


def _names(node: Node) -> tuple[str, ...]:
    """Every nous one node may take a turn at."""
    return (node.use,) if node.use else tuple(name for name, _ in node.among)


def _chain(names: Iterable[str]) -> Graph | None:
    """The graph of nous tried one after another, or None for none."""
    names = tuple(names)
    if not names:
        return None
    ids = [f"n{at}" for at in range(1, len(names) + 1)]
    return Graph(
        ids[0],
        tuple(
            Node(id_, use=name, on=((_ANY, ids[at + 1]),) if at + 1 < len(ids) else ())
            for at, (id_, name) in enumerate(zip(ids, names, strict=True))
        ),
    )


def _counted(said: object) -> int:
    """One count as it was written, and none for anything that is not one."""
    try:
        held = int(cast("int", said))
    except (OverflowError, TypeError, ValueError):
        return 0
    return max(held, 0)


def _graph_of(said: object) -> Graph | None:
    """A graph as it was written: a nous, a list of them, or `start` and `nodes`.

    `nodes` is a mapping from each node's id to the node, or a list of nodes each with its
    `id`. A node is `use` or `balance` with `among` -- a mapping from nous to weight, a list of
    nous, or a list of `{nous, weight}` -- and `spread`; its edges are `on`, by fault class or
    `*`, and `next` for `*` alone.

    Raises:
      TypeError: For a shape that is none of those.
    """
    if isinstance(said, Graph):
        return said
    if said in (None, "", []):
        return None
    if isinstance(said, str):
        return _chain([said])
    if isinstance(said, (list, tuple)):
        return _chain(str(one) for one in cast("Sequence[object]", said))
    if not isinstance(said, dict):
        raise TypeError("a graph is a nous, a list of them, or start and nodes")
    said = cast("dict[str, Any]", said)
    nodes: object = said.get("nodes")
    if isinstance(nodes, list):
        rows = [
            cast("dict[str, Any]", one)
            for one in cast("list[object]", nodes)
            if isinstance(one, dict)
        ]
        nodes = {str(one.get("id") or ""): one for one in rows}
    if not isinstance(nodes, dict):
        raise TypeError("a graph's nodes are a mapping or a list")
    made: list[Node] = []
    for id_, row in cast("dict[object, object]", nodes).items():
        if not isinstance(row, dict):
            raise TypeError("a node is a mapping")
        row = cast("dict[object, Any]", row)
        # YAML 1.1, which a graph written as YAML is read as, takes a plain `on` for true.
        on: object = row.get("on") or row.get(True) or {}
        edges = (
            [
                (str(fault), str(to))
                for fault, to in cast("dict[object, object]", on).items()
            ]
            if isinstance(on, dict)
            else []
        )
        if row.get("next"):
            edges = [edge for edge in edges if edge[0] != _ANY] + [
                (_ANY, str(row["next"]))
            ]
        among: object = row.get("among") or {}
        if isinstance(among, list):
            among = dict(_member(one) for one in cast("list[object]", among))
        made.append(
            Node(
                str(id_),
                use=str(row.get("use") or ""),
                balance=str(row.get("balance") or ""),
                among=tuple(
                    (str(member), _counted(weight) or 1)
                    for member, weight in cast("dict[object, object]", among).items()
                )
                if isinstance(among, dict)
                else (),
                spread=_counted(row.get("spread")),
                on=tuple(edges),
            )
        )
    return Graph(str(said.get("start") or (made[0].id if made else "")), tuple(made))


def _member(said: object) -> tuple[str, object]:
    """One member of `among` written in a list: a nous, or `{nous, weight}`."""
    if isinstance(said, dict):
        row = cast("dict[str, Any]", said)
        return str(row.get("nous") or ""), row.get("weight", 1)
    return str(said), 1


def _shown(graph: Graph | None) -> dict[str, Any] | None:
    if graph is None:
        return None
    return {
        "start": graph.start,
        "nodes": [
            {
                "id": one.id,
                "use": one.use,
                "balance": one.balance,
                "among": [
                    {"nous": name, "weight": weight} for name, weight in one.among
                ],
                "spread": one.spread,
                "on": dict(one.on),
            }
            for one in graph.nodes
        ],
    }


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
    _loops(others | ({name: made} if _says(made) else {}))
    return made


def _says(one: Nous) -> bool:
    """Whether it says anything at all, which is what keeps it written down."""
    return one.virtual or one.then is not None or one.tries > 0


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
    node = _node(graph, at)
    for to in dict(node.on).values() if node is not None else ():
        _acyclic(name, graph, to, (*path, at), reached)


def _named(one: Nous) -> set[str]:
    """Every nous one nous names, in its graph and its `then`."""
    graphs = [graph for graph in (one.graph, one.then) if graph is not None]
    return {name for graph in graphs for node in graph.nodes for name in _names(node)}


def _loops(held: Mapping[str, Nous]) -> None:
    """Refuses nous that name one another round, and virtual ones nobody wrote down."""
    for one in held.values():
        for name in _named(one):
            if "/" not in name and name not in held:
                raise ValueError(
                    f"{one.name} names {name}, which is no nous written down"
                )
    for one in held.values():
        _round(held, one.name)


def _round(held: Mapping[str, Nous], name: str, path: tuple[str, ...] = ()) -> None:
    """Refuses a nous that comes round to itself through those held."""
    if name in path:
        raise ValueError(f"{' -> '.join((*path, name))} comes round")
    found = held.get(name) or held.get(_bare(name))
    for onward in sorted(_named(found)) if found is not None else ():
        _round(held, onward, (*path, name))
