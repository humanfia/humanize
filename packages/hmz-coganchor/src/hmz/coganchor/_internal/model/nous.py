"""What a nous is, written down: its envelope, its graphs, and how both are carried.

A nous is concrete -- `<harness>[@<account>]/<model>[:<effort>]` -- or virtual, a name standing
for a graph of other nous; every nous is tried again `tries` times, waiting as its policy says,
and then carried to `then`, a graph of its own. The runtime walks them, the daemon writes and
answers them, and the terminal interface draws them and holds them on a form until they are
saved. Written here, at the bottom, so that drawing one costs no harness and no settings file:
each is a shape, or a pure function of one. Whether a text is a nous at all, and which harness
it names, is the runtime's to say: :mod:`hmz.coganchor.nous`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor._internal.model.accounts import AUTO
from hmz.coganchor._internal.model.agents import parted

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = [
    "ANY",
    "DEFAULT",
    "POLICIES",
    "STRATEGIES",
    "Graph",
    "Member",
    "Node",
    "Nous",
    "Policy",
    "Strategy",
    "bare",
    "chain",
    "comes_round",
    "counted",
    "graph_of",
    "loops",
    "named",
    "names_of",
    "ruled",
    "shown",
    "spec",
    "written",
]


#: The edge a node follows for a fault no edge of its own names.
ANY = "*"


@dataclass(frozen=True, slots=True)
class Policy:
    """One way of waiting between tries.

    Attributes:
      name: What it is called, which is what a nous is written down with.
      about: One line saying what it is and when to reach for it.
    """

    name: str
    about: str


#: Every way a turn may be waited over, plainest first.
POLICIES = (
    Policy("none", "try again at once, with no wait at all"),
    Policy("constant", "the same wait every time: 1s, 1s, 1s"),
    Policy("linear", "one second longer each time: 1s, 2s, 3s"),
    Policy("exponential", "twice as long each time: 1s, 2s, 4s, 8s"),
    Policy(
        "exponential-jitter",
        "exponential, each wait anywhere up to it -- for agents failing at once",
    ),
    Policy("fibonacci", "the Fibonacci sequence: 1s, 1s, 2s, 3s, 5s"),
)

#: What a nous is retried by where it says nothing.
DEFAULT = "exponential-jitter"


@dataclass(frozen=True, slots=True)
class Strategy:
    """One way a balance node picks the nous a turn is taken at.

    Attributes:
      name: What it is called, which is what a balance node is written down with.
      about: One line saying what it picks.
    """

    name: str
    about: str


#: Every strategy built in, the default first: the routing strategies LiteLLM's router offers,
#: and the round robin of every load balancer there is.
STRATEGIES = (
    Strategy("shuffle", "at random, each as often as its weight says"),
    Strategy("round-robin", "each in turn, each as often as its weight says"),
    Strategy("least-busy", "the one taking the fewest turns right now"),
    Strategy("latency", "the one whose turns have answered fastest lately"),
    Strategy("usage", "the one that has spent the fewest tokens in the last minute"),
    Strategy("cost", "the one whose model is cheapest per token"),
)


@dataclass(frozen=True, slots=True)
class Member:
    """One nous a balance node may pick, as a strategy is shown it.

    Attributes:
      name: The nous.
      weight: How much more often it is picked than a member of weight 1.
      busy: How many turns are being taken at it in this process right now.
      latency: How many seconds its turns have lately taken to answer, 0.0 for none yet.
      tokens: How many tokens its turns spent in the last minute.
      price: US dollars per million tokens in and out, or None for no price known.
      cooling: Whether it was rate-limited or out of quota in the last minute.
    """

    name: str
    weight: int = 1
    busy: int = 0
    latency: float = 0.0
    tokens: int = 0
    price: float | None = None
    cooling: bool = False


@dataclass(frozen=True, slots=True)
class Node:
    """One node of a graph.

    Attributes:
      id: What the graph's edges call it.
      use: The nous it takes the turn at, for a use node, or "".
      balance: The strategy it picks by, for a balance node, or "".
      among: The nous it picks out of, each with its weight, in the order written.
      spread: How many of them it tries before it fails, 0 for all of them.
      on: Where a fault goes next, by fault class or :data:`ANY`.
    """

    id: str
    use: str = ""
    balance: str = ""
    among: tuple[tuple[str, int], ...] = ()
    spread: int = 0
    on: tuple[tuple[str, str], ...] = ()

    def after(self, fault: str) -> str:
        """The node a failure with this fault goes to, or "" for none."""
        edges = dict(self.on)
        return (edges.get(fault, "") if fault else "") or edges.get(ANY, "")

    def names(self) -> tuple[str, ...]:
        """Every nous this node may take a turn at."""
        return (self.use,) if self.use else tuple(name for name, _ in self.among)


@dataclass(frozen=True, slots=True)
class Graph:
    """Nodes and the edges a failure follows between them.

    Attributes:
      start: The node a walk begins at.
      nodes: Every node, in the order written.
    """

    start: str
    nodes: tuple[Node, ...]

    def node(self, id_: str) -> Node | None:
        """The node of that id, or None."""
        return next((one for one in self.nodes if one.id == id_), None)

    def names(self) -> tuple[str, ...]:
        """Every nous any node names, each once, in the order written."""
        return tuple(dict.fromkeys(name for one in self.nodes for name in one.names()))

    def chained(self) -> tuple[str, ...] | None:
        """The nous in order, for a graph that is one chain of use nodes, or None."""
        found: list[str] = []
        at = self.node(self.start)
        while at is not None:
            if not at.use or [fault for fault, _ in at.on] not in ([], [ANY]):
                return None
            found.append(at.use)
            at = self.node(at.after(""))
        return tuple(found) if len(found) == len(self.nodes) else None


@dataclass(frozen=True, slots=True)
class Nous:
    """One nous as it is written down.

    Attributes:
      name: A concrete nous `<harness>[@<account>]/<model>[:<effort>]`, or a virtual one's name.
      tries: How many times over its body is taken again before `then`.
      policy: How long to wait between those tries, as :data:`POLICIES` names them.
      timeout: The longest the trying again may go on for, in seconds, 0.0 for no limit.
      graph: What a virtual nous is, or None for a concrete one.
      then: Where a turn goes once those tries are spent, or None for nowhere.
    """

    name: str
    tries: int = 0
    policy: str = DEFAULT
    timeout: float = 0.0
    graph: Graph | None = None
    then: Graph | None = None

    @property
    def virtual(self) -> bool:
        """Whether it is a graph rather than a harness."""
        return self.graph is not None

    def says(self) -> bool:
        """Whether it says anything at all, which is what keeps it written down."""
        return self.virtual or self.then is not None or self.tries > 0


def spec(backend: str, model: str, provider: str = "", effort: str = "") -> str:
    """One concrete nous, out of the four things it is.

    Args:
      backend: The harness.
      model: The model it runs.
      provider: The account its turns run as, or "" for this machine's own sign-in.
      effort: How hard it thinks, or "" for the harness's default.

    Returns:
      `<backend>[@<provider>]/<model>[:<effort>]`: no effort is left off, but written `:auto`
      after a model whose own name ends in `:` and a word, which would be read as its effort.
    """
    account = f"@{provider}" if provider else ""
    if not effort or effort == AUTO:
        effort = AUTO if parted(model)[1] else ""
    rung = f":{effort}" if effort else ""
    return f"{backend}{account}/{model}{rung}"


def chain(names: Iterable[str]) -> Graph | None:
    """The graph of nous tried one after another, or None for none."""
    names = tuple(names)
    if not names:
        return None
    ids = [f"n{at}" for at in range(1, len(names) + 1)]
    return Graph(
        ids[0],
        tuple(
            Node(id_, use=name, on=((ANY, ids[at + 1]),) if at + 1 < len(ids) else ())
            for at, (id_, name) in enumerate(zip(ids, names, strict=True))
        ),
    )


def named(policy: str) -> Policy | None:
    """The policy of that name, or None for a name none answers to."""
    return next((one for one in POLICIES if one.name == policy), None)


def graph_of(said: object) -> Graph | None:
    """A graph as it was written: a nous, a list of them, or `start` and `nodes`.

    `nodes` is a mapping from each node's id to the node, as the settings file has it, or a
    list of nodes each with its `id`, as the daemon's methods carry it. A node is `use` or
    `balance` with `among` -- a mapping from nous to weight, a list of nous, or a list of
    `{nous, weight}` -- and `spread`; its edges are `on`, by fault class or `*`, and `next`
    for `*` alone.

    Raises:
      TypeError: For a shape that is none of those.
    """
    if said in (None, "", []):
        return None
    if isinstance(said, str):
        return chain([said])
    if isinstance(said, list):
        return chain(str(one) for one in cast("list[object]", said))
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
            edges = [edge for edge in edges if edge[0] != ANY] + [
                (ANY, str(row["next"]))
            ]
        among: object = row.get("among") or {}
        if isinstance(among, list):
            among = {
                str(cast("dict[str, Any]", one).get("nous") or "")
                if isinstance(one, dict)
                else str(one): cast("dict[str, Any]", one).get("weight", 1)
                if isinstance(one, dict)
                else 1
                for one in cast("list[object]", among)
            }
        made.append(
            Node(
                str(id_),
                use=str(row.get("use") or ""),
                balance=str(row.get("balance") or ""),
                among=tuple(
                    (str(member), counted(weight) or 1)
                    for member, weight in cast("dict[object, object]", among).items()
                )
                if isinstance(among, dict)
                else (),
                spread=counted(row.get("spread")),
                on=tuple(edges),
            )
        )
    return Graph(str(said.get("start") or (made[0].id if made else "")), tuple(made))


def shown(graph: Graph | None) -> dict[str, Any] | None:
    """A graph as the daemon's methods carry it: whole, its nodes a list, or None."""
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


def written(graph: Graph) -> object:
    """A graph as the settings hold it: a chain as a list, anything else whole."""
    chained = graph.chained()
    if chained is not None:
        return chained[0] if len(chained) == 1 else list(chained)
    nodes: dict[str, Any] = {}
    for one in graph.nodes:
        row: dict[str, Any] = (
            {"use": one.use}
            if one.use
            else {"balance": one.balance, "among": dict(one.among)}
            | ({"spread": one.spread} if one.spread else {})
        )
        edges = dict(one.on)
        if list(edges) == [ANY]:
            row["next"] = edges[ANY]
        elif edges:
            row["on"] = edges
        nodes[one.id] = row
    return {"start": graph.start, "nodes": nodes}


def bare(name: str) -> str:
    """A concrete nous without its effort, or "" for one that has none to drop."""
    if "/" not in name:
        return ""
    backend, _, rest = name.partition("/")
    model, effort = parted(rest)
    return spec(backend, model) if effort else ""


def names_of(one: Nous) -> set[str]:
    """Every nous one nous names, in its graph and its `then`."""
    graphs = [graph for graph in (one.graph, one.then) if graph is not None]
    return {name for graph in graphs for name in graph.names()}


def loops(held: Mapping[str, Nous]) -> None:
    """Refuses nous that name one another round, and virtual ones nobody wrote down."""
    for one in held.values():
        for name in names_of(one):
            if "/" not in name and name not in held:
                raise ValueError(
                    f"{one.name} names {name}, which is no nous written down"
                )
    for one in held.values():
        comes_round(held, one.name)


def comes_round(
    held: Mapping[str, Nous], name: str, path: tuple[str, ...] = ()
) -> None:
    """Refuses a nous that comes round to itself through those held."""
    if name in path:
        raise ValueError(f"{' -> '.join((*path, name))} comes round")
    for onward in sorted(names_of(ruled(held, name))):
        comes_round(held, onward, (*path, name))


def ruled(held: Mapping[str, Nous], name: str) -> Nous:
    """What is written down about one nous among those held, under its own name.

    A concrete nous with an effort that nothing is written against has whatever is written
    against it without its effort: `claude/opus` is every effort of it.

    Args:
      held: Every nous written down, by name.
      name: The nous, in its canonical spelling.

    Returns:
      Its entry, or one that says nothing.
    """
    found = held.get(name) or held.get(bare(name))
    return replace(found, name=name) if found is not None else Nous(name)


def counted(said: object) -> int:
    """One count as it was written down, and none at all for anything that is not one."""
    try:
        held = int(cast("int", said))
    except (OverflowError, TypeError, ValueError):
        return 0
    return max(held, 0)
