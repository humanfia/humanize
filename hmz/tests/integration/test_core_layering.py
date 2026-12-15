"""The layers of `hmz/src/hmz`, as `docs/maintainer/architecture.md` draws them.

Read off the source with `ast`, and then checked again against what an interpreter actually
loads: a module imports only what its layer may, no two layers name each other, and a layer's
front door costs no other layer.

`ALLOWED` is the table `docs/maintainer/architecture.md` lists; change both at
once. Under every layer is `BOTTOM`: the modules at the top of `hmz/src/hmz/`, which any layer may
import and which import nothing of Humanize's but one another, as their rows say. Nothing imports
`hmz` itself, which hands `hmz.places` through for flows.

`SPLIT` is the distributions `hmz` is to be split into, each the layers it ships: a
layer may import its own distribution and `core`, and no other, however it spells the import --
by name too, which a layer is otherwise free to do where something registers itself with it.
`EDGES` names, each exactly, the modules a layer still imports outside its row of `ALLOWED`,
those crossing the split among them: each is an edge still to be taken away, so the list only
shrinks.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypeGuard, cast

import pytest

from hmz.flows.engine import DEFAULT

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The tree being read: `src/` beside `tests/`.
SRC = Path(__file__).resolve().parents[2] / "src"

#: The modules at the top of `hmz/src/hmz/`, beside `hmz` itself: what every layer reads and none
#: of them owns -- a file written whole, where Humanize keeps its files, where this machine's
#: daemon is, the types and pure functions every layer names, where the page's files are -- each
#: under every layer, and naming no layer.
BOTTOM = ("hmz.atomic", "hmz.model", "hmz.page", "hmz.places", "hmz.where")

#: What each layer may import besides its own subtree and `BOTTOM`. The longest
#: layer a module is under is its layer, and naming a layer covers every module inside it.
ALLOWED: dict[str, set[str]] = {
    **{one: set() for one in BOTTOM},
    # The machine directory the daemon's is in, and the state directory beside it.
    "hmz.where": {"hmz.places"},
    # The controller is a JSON-RPC peer over a socket, which `rpc` is and names nothing; and
    # what a harness is, which a harness driver says as Humanize's own harnesses do.
    "hmz.coganchor": {"hmz.harnessdrivers.profile", "hmz.rpc", "hmz.runtime.telemetry"},
    # What is true of one coding agent CLI: facts, under every layer that reads one.
    "hmz.harnessdrivers.profile": set(),
    # The harness driver interface, declared in coganchor and handed out here with the engine
    # a driver is written with, and the session readers a trace is made of.
    "hmz.harnessdrivers": {"hmz.coganchor", "hmz.runtime.tracing"},
    # Humanize's own harness drivers, each found and loaded as any other is: the interface
    # and the engine, and nothing else.
    "hmz.harnessdrivers.builtin": {"hmz.harnessdrivers"},
    # Which harness drivers there are, read off their `hmz.toml`, and loading one: registered
    # with coganchor's seam, its dependencies installed as an env driver's are.
    "hmz.runtime.harnessdriving": {
        "hmz.coganchor",
        "hmz.runtime.envdriving",
        "hmz.runtime.flowing.manifest",
    },
    # An env driver, imported and called here: the driver API's models, and the flow API's
    # errors a driver raises, raised again here.
    "hmz.runtime": {"hmz.envdrivers", "hmz.flows", "hmz.rpc"},
    "hmz.runtime.kept": {"hmz.coganchor.backends"},
    "hmz.runtime.settings": {
        "hmz.runtime.kept",
        "hmz.coganchor.machines.store",
        "hmz.coganchor.settings",
    },
    "hmz.runtime.telemetry": {"hmz.runtime.settings"},
    "hmz.runtime.epic": {"hmz.coganchor", "hmz.runtime.tracing"},
    "hmz.runtime.migration": {"hmz.coganchor.settings", "hmz.runtime.epic"},
    "hmz.runtime.tracing": {"hmz.coganchor"},
    # A run read as it happens, which every frontend draws: the same figures in each of them.
    "hmz.runtime.watching": {"hmz.coganchor"},
    "hmz.runtime.exporting": {
        "hmz.coganchor",
        "hmz.runtime.epic",
        "hmz.runtime.telemetry",
        "hmz.runtime.tracing",
    },
    # An epic backed up to git repositories as a bundle lays it out, behind everything else.
    "hmz.runtime.backing": {
        "hmz.runtime.epic",
        "hmz.runtime.exporting",
        "hmz.runtime.settings",
    },
    "hmz.runtime.runner": {
        "hmz.coganchor",
        "hmz.flows",
        "hmz.runtime.backing",
        "hmz.runtime.epic",
        "hmz.runtime.flowing",
        "hmz.runtime.kept",
        "hmz.runtime.settings",
        "hmz.runtime.telemetry",
    },
    "hmz.runtime.flowing": {
        "hmz.coganchor",
        # The env driver API's models, which a driver is called with.
        "hmz.envdrivers",
        "hmz.flows",
        # Which env drivers there are, and what each serves: their packages' `hmz.toml`;
        # and each imported into this process, which opens an `-e`'s environment.
        "hmz.runtime.envdriving",
        "hmz.runtime.epic",
        "hmz.runtime.migration",
        "hmz.runtime.telemetry",
    },
    # A chat: one agent and one conversation, run on the same plumbing an epic is.
    "hmz.runtime.chatting": {
        "hmz.coganchor",
        "hmz.flows",
        "hmz.runtime.backing",
        "hmz.runtime.epic",
        "hmz.runtime.flowing",
        "hmz.runtime.kept",
        "hmz.runtime.runner",
        "hmz.runtime.settings",
        "hmz.runtime.telemetry",
    },
    # What a flow imports: nothing above it -- the engine registers itself with the flow API.
    "hmz.flows": set(),
    # What an env driver imports: the interface, and the flow API's errors it raises as its own.
    "hmz.envdrivers": {"hmz.flows"},
    # Humanize's own env drivers, each a package found and run as any other is: the
    # interface, and coganchor's machines, targets and roads each reaches its machines through.
    "hmz.envdrivers.builtin": {
        "hmz.coganchor",
        "hmz.envdrivers",
        "hmz.flows",
        "hmz.rpc",
    },
    "hmz.runtime.doing": {
        "hmz.coganchor",
        # A runtime of an env driver that is a package, checked and discovered through the
        # host that driver runs in.
        "hmz.envdrivers",
        "hmz.runtime.envdriving",
        # The daemons a frontend may switch between, which `Hmz.daemons` and ai-chan hold.
        "hmz.reach.daemons",
        "hmz.rpc",
        "hmz.flows",
        "hmz.runtime.backing",
        "hmz.runtime.chatting",
        "hmz.runtime.epic",
        "hmz.runtime.exporting",
        "hmz.runtime.flowing",
        "hmz.runtime.kept",
        "hmz.runtime.runner",
        "hmz.runtime.settings",
        "hmz.runtime.telemetry",
        "hmz.runtime.tracing",
    },
    # One endpoint per machine: NDJSON and JSON-RPC, the secrets it accepts, the carriers it
    # listens on, and the settings that name them; the runs themselves are the runtime's.
    "hmz.daemon": {"hmz.coganchor", "hmz.reach", "hmz.rpc", "hmz.runtime", "hmz.trust"},
    # The methods a daemon serves beyond epics and sessions, each family through what keeps it.
    "hmz.daemon.api": {
        "hmz.coganchor",
        # The hosts the daemon holds, as `workspaces.list` says how each stands.
        "hmz.daemon",
        # The hosts of a daemon in another process, asked over its socket as a client asks.
        "hmz.reach.local",
        "hmz.reach.routes",
        "hmz.rpc",
        "hmz.runtime",
        # The languages `settings.set` takes the terminal interface's to be said in.
        "hmz.words",
    },
    # The carriers to a daemon: the socket of this machine's daemon where `hmz.where` says it
    # is, and the one pipe each of them is.
    "hmz.reach": {"hmz.rpc.pipe"},
    # The daemons a frontend may switch between, each reached over the carriers above: TLS
    # keyed by its secret, and `session.hello`.
    "hmz.reach.daemons": {"hmz.reach", "hmz.rpc", "hmz.trust"},
    # A frontend's end of a workspace's runs, through this machine's daemon over its socket or
    # another machine's over the session it is reached by: `session.hello`, `epic.attach`.
    "hmz.reach.link": {"hmz.rpc"},
    # This machine's daemon as a client reaches it: started where none runs, and the hosts it
    # holds asked about and attached to, each through a link.
    "hmz.reach.local": {"hmz.reach.link", "hmz.rpc"},
    # NDJSON and JSON-RPC over any pipe, which every end of a session speaks: it names nothing.
    "hmz.rpc": set(),
    # The p2p carrier: a WebRTC data channel signalled over public media, in rooms a named
    # secret derives; the pipe it hands back is the one every carrier is.
    "hmz.p2p": {"hmz.rpc", "hmz.trust"},
    # Who is at the other end of a carrier: the named secrets a daemon accepts, and TLS 1.3
    # with a PSK one of them derives, over the one pipe a carrier is.
    "hmz.trust": {"hmz.rpc.pipe"},
    "hmz.tui": {
        "hmz.flows",
        # A client of every daemon alike: the routes a daemon is written down by, the session
        # this machine's is called over, this machine's started and attached to, and a link.
        "hmz.reach.link",
        "hmz.reach.local",
        "hmz.reach.routes",
        # The daemons of other machines written down here, which this interface reaches, and
        # the calls a batch apply carries to them.
        "hmz.reach.daemons",
        "hmz.rpc",
        # Every text it says, which is the page's.
        "hmz.words",
    },
    # The command line: a client of the daemon, through the SDK, which says what `hmz.words`
    # says.
    "hmz.cli": {"hmz.sdk", "hmz.words"},
    # What the command line and the terminal interface say: texts, and nothing that runs.
    "hmz.words": set(),
    # A client of a daemon: its socket and JSON-RPC, and the flow API's budget and kinds.
    "hmz.sdk": {"hmz.flows", "hmz.reach", "hmz.rpc"},
    # The page's server: its files, and bridges to daemons over their routes.
    "hmz.web": {"hmz.reach", "hmz.rpc"},
}

#: The distribution every other one stands on.
CORE = "core"

#: The distributions `hmz` is to be split into by dependency weight (#1235), each the layers it
#: ships; a layer not named ships with the longest layer named above it. Each imports only its
#: own layers and `CORE`'s.
SPLIT: dict[str, tuple[str, ...]] = {
    # The modules under every layer, the wire, the carriers between a client and a daemon, the
    # texts every interface says, and the flow API, which the SDK's own signatures name.
    CORE: (*BOTTOM, "hmz.flows", "hmz.reach", "hmz.rpc", "hmz.trust", "hmz.words"),
    # The daemon, with the binaries it starts: how a flow runs (`runtime`); the coding agents,
    # machines and controller every run reaches (`coganchor`); and the driver APIs, whose
    # drivers are found and loaded on this side -- its own are inside them, and the harness
    # driver API is coganchor's engine.
    "daemon": (
        "hmz.coganchor",
        "hmz.daemon",
        "hmz.envdrivers",
        "hmz.harnessdrivers",
        "hmz.runtime",
    ),
    "client": ("hmz.cli", "hmz.sdk"),
    "tui": ("hmz.tui",),
    "web": ("hmz.web",),
    # The network connectors: p2p, both ends of its carrier in one -- the rooms, the sealing and
    # the media are the same at each -- with aiortc and the media's clients behind its extra
    # `p2p`, imported only once a channel is dialled or served.
    "network": ("hmz.p2p",),
}

#: The modules each layer names outside its row of `ALLOWED`, each exactly and not its subtree,
#: with what for: every one an edge still to be taken away, and every import across `SPLIT`
#: among them. One its layer no longer imports fails the run until it is taken off; and none
#: is added: an import a layer may not make is taken out where it is written, not listed here.
EDGES: dict[str, set[str]] = {
    "hmz.cli": {
        # `hmz daemon serve` and the `--listen` it reads: the daemon process, assembled by the
        # daemon itself.
        "hmz.daemon.serving",
        # `hmz`, `hmz daemon connect --stdio` and `hmz daemons`: `dial`, `Route`, `SYNC`,
        # `splice`, `stdio`, the carriers to a daemon.
        "hmz.reach",
        # `hmz daemon connect --stdio --route` and `hmz daemons`: `secured`, `Daemons`, `secret`.
        "hmz.reach.daemons",
        # `hmz` opening the interface and `hmz web` serving the page: `attach`, `Older`; and
        # `hmz daemon connect --stdio` starting this machine's daemon: `start`.
        "hmz.reach.local",
        # `hmz migrate`, and the notice before a command: an earlier release's storage.
        "hmz.runtime.migration",
        # `hmz daemon install` and `uninstall` on Linux: the systemd unit, and where it is.
        "hmz.runtime.migration.systemd",
        # `hmz` opening the interface: `Humanize`.
        "hmz.tui",
        # `hmz web`: the page's server, and the origins it answers.
        "hmz.web",
    },
    # The p2p listener, which its connector takes over.
    "hmz.daemon": {"hmz.p2p"},
    "hmz.flows": {
        # The reflective tools a flow hands an agent, which are coganchor's own (see FAKING).
        "hmz.coganchor.faking",
        # The engine a flow defined before any registered itself is handed to, imported by
        # name (`DEFAULT`): the daemon's.
        "hmz.runtime.flowing.engine",
    },
    # The ssh line a route is reached by, as the anchor's is: `Road`, `Target`.
    "hmz.reach": {"hmz.coganchor.transport"},
    "hmz.reach.daemons": {
        # The hosts of the ssh config, offered and brought in as daemons.
        "hmz.coganchor.machines.sshconfig",
        # The daemons written down in the settings, and the ICE servers a p2p route meets by.
        "hmz.coganchor.settings",
        # The ssh line the `hmz` on a route's host is probed and installed over: `Road`,
        # `Target`.
        "hmz.coganchor.transport",
        # The p2p carrier a route is dialled over, which ships with the network connectors.
        "hmz.p2p",
    },
    # The name a frontend is called by where it is given none: the setting `name`.
    "hmz.reach.link": {"hmz.coganchor.settings"},
    "hmz.sdk": {
        # `Hmz`, the runtime's workspace with its epics run by a daemon; and the stores, the
        # runner and the daemon a program's private daemon is made of, for a role given as a
        # driver object.
        "hmz.daemon.private",
        "hmz.runtime",
        "hmz.runtime.runner",
        # A role given as a driver object or as a spec: the drivers, `AgentSpec`, `EnvSpec`;
        # and `fakes`, the drivers a flow is tested on, and the pools they are handed in.
        "hmz.runtime.flowing",
        "hmz.runtime.flowing.fakes",
        "hmz.runtime.flowing.pooling",
        "hmz.runtime.flowing.specs",
        # A flow handed over as an object or a module: loaded, checked, and its `hmz.toml`
        # found beside it.
        "hmz.runtime.flowing.engine",
        "hmz.runtime.flowing.finding",
        "hmz.runtime.flowing.loading",
        "hmz.runtime.flowing.manifest",
        # What a role asks the program: `Ask`.
        "hmz.runtime.flowing.spi",
        # `Client.local(kind="ai-chan")`: Ai-chan's scoped link.
        "hmz.runtime.doing.aichan",
    },
    "hmz.tui": {
        # The CLIs and how each is driven, for the pickers of agents and accounts: `backends`,
        # `AgentBase`, `driver`, how its accounts are made, which other CLIs an account could
        # be written down for, whether an account's models are due to be asked again.
        "hmz.coganchor.agents",
        "hmz.coganchor.backends",
        "hmz.coganchor.harnessed",
        "hmz.coganchor.models",
        "hmz.coganchor.providers",
        # The hosts of the ssh config, offered as daemons.
        "hmz.coganchor.machines.sshconfig",
        # `Hmz`, the one object every sheet reaches a store through, in this process.
        "hmz.daemon",
        # An `-e` read and spelled as the runtime does it, and where a flowverse is kept and
        # when it was fetched.
        "hmz.runtime.flowing",
        "hmz.runtime.flowing.specs",
        "hmz.runtime.flowing.verses",
        # Crash reports, as this process makes them.
        "hmz.runtime.telemetry",
    },
}

#: The one module of another layer the flow API imports at import: the values of a reflective
#: tool, one type each for a flow and for the drivers that offer them.
FAKING = "hmz.coganchor.faking"


def _module(source: Path) -> str:
    parts = source.relative_to(SRC).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _package(source: Path) -> str:
    """The package a relative import in `source` is resolved against."""
    name = _module(source)
    return name if source.name == "__init__.py" else name.rpartition(".")[0]


def _is_module(dotted: str) -> bool:
    path = SRC.joinpath(*dotted.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def _covers(layer: str, name: str) -> bool:
    return name == layer or name.startswith(f"{layer}.")


def _layer(module: str) -> str:
    return max((one for one in ALLOWED if _covers(one, module)), key=len, default="")


def _may(layer: str) -> tuple[str, ...]:
    """What a layer may import, each with its subtree: itself, its row, and `BOTTOM`."""
    return (layer, *ALLOWED[layer], *(() if layer in BOTTOM else BOTTOM))


def _ships_in(module: str) -> str:
    """The distribution a module ships in: that of the longest layer `SPLIT` names above it."""
    shipped = {layer: one for one, layers in SPLIT.items() for layer in layers}
    return shipped[max((one for one in shipped if _covers(one, module)), key=len)]


def _spelled(node: ast.Import | ast.ImportFrom, package: str) -> list[str]:
    """The modules an import statement is written as importing, relative spellings resolved."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not node.level:
        return [node.module or ""]
    return [
        importlib.util.resolve_name("." * node.level + (node.module or ""), package)
    ]


def _named(node: ast.Import | ast.ImportFrom, package: str) -> set[str]:
    """The `hmz` modules one import statement names.

    `from hmz.runtime import telemetry` names `hmz.runtime.telemetry` and not the package it
    was taken out of; `from hmz.runtime import Hmz, telemetry` names both.
    """
    if isinstance(node, ast.Import):
        named = set(_spelled(node, package))
    else:
        (module,) = _spelled(node, package)
        inside = {f"{module}.{alias.name}" for alias in node.names}
        named = {one for one in inside if _is_module(one)}
        if len(named) < len(inside):
            named.add(module)
    return {one for one in named if one.split(".")[0] == "hmz" and _is_module(one)}


def _within(
    tree: ast.AST, calls: tuple[str, ...] = ()
) -> Iterator[tuple[ast.Import | ast.ImportFrom, tuple[str, ...]]]:
    """Every import under a node, with the functions it is written inside."""
    for child in ast.iter_child_nodes(tree):
        if isinstance(child, ast.Import | ast.ImportFrom):
            yield child, calls
        inside = calls
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            inside = (*calls, child.name)
        yield from _within(child, inside)


#: The two ways to import a module by its name, which the readers below know by these names.
LOADERS = frozenset({"__import__", "import_module"})


class Read(NamedTuple):
    """What the modules of the tree import, each by its module."""

    #: Every `hmz` module a module names in an import statement, however it is spelled.
    named: dict[str, frozenset[str]]
    #: Every `hmz` module a module imports by a name written in it.
    by_name: dict[str, frozenset[str]]
    #: The imports by name a module makes that the reader refuses, as written.
    unread: dict[str, frozenset[str]]


def _loader(node: ast.AST) -> str:
    """Which of `LOADERS` a node names, bare or as a module's; "" for anything else."""
    if isinstance(node, ast.Name):
        return node.id if node.id in LOADERS else ""
    return node.attr if isinstance(node, ast.Attribute) and node.attr in LOADERS else ""


def _literal(node: ast.expr | None) -> TypeGuard[ast.Constant | ast.Tuple | ast.List]:
    """Whether a value is written out whole: a constant, or a tuple or list of them."""
    return isinstance(node, ast.Constant) or (
        isinstance(node, ast.Tuple | ast.List)
        and all(isinstance(one, ast.Constant) for one in node.elts)
    )


def _binds(node: ast.AST) -> str:
    """The name a node binds other than by assigning a value: "" where it binds none.

    A parameter, an import, a definition, a caught exception, or any target not assigned a
    value of its own -- a loop's, a `with`'s, an unpacking's, an augmented assignment's.
    """
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return node.id
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, ast.alias):
        return node.asname or node.name.partition(".")[0]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name
    return node.name or "" if isinstance(node, ast.ExceptHandler) else ""


def _by_name(tree: ast.Module, package: str) -> tuple[set[str], set[str]]:
    """The `hmz` modules a module imports by a name written in it, and what it refuses.

    A name is read where it is written out: a string, a name every binding of which in the
    module is that one string (as `DEFAULT`'s is), or an f-string of those; relative to the
    package given; with each of a `fromlist`. A name computed from anything else is a run's to
    know, and is let be -- but where it may begin with something of Humanize's (`hmz` or `.`)
    as written, through any binding, default, branch, concatenation or format, it is refused;
    so is a `fromlist` of Humanize's it cannot read, and `import_module` or `__import__` taken
    anywhere but into a call, as renamed or handed on.
    """
    nodes = list(ast.walk(tree))
    called = {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    bound: dict[str, list[ast.expr | None]] = {}
    assigned: set[int] = set()
    for node in nodes:
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.NamedExpr):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    bound.setdefault(target.id, []).append(node.value)
                    assigned.add(id(target))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            given = node.args
            ordered = [*given.posonlyargs, *given.args]
            for arg, default in (
                *zip(
                    ordered[len(ordered) - len(given.defaults) :],
                    given.defaults,
                    strict=True,
                ),
                *zip(given.kwonlyargs, given.kw_defaults, strict=True),
            ):
                # What a parameter is when nobody says: one of its values, as written.
                bound.setdefault(arg.arg, []).append(default)
    for node in nodes:
        if id(node) not in assigned and (name := _binds(node)):
            bound.setdefault(name, []).append(None)

    def said(node: ast.expr | None) -> object:
        if isinstance(node, ast.Name):
            if node.id == "__package__":
                return package
            values = bound.get(node.id, [])
            read = {repr(said(one)) for one in values if _literal(one)}
            literal = values and all(map(_literal, values)) and len(read) == 1
            return said(values[0]) if literal else None
        if isinstance(node, ast.Tuple | ast.List):
            return tuple(said(one) for one in node.elts)
        if isinstance(node, ast.FormattedValue):
            return said(node.value)
        if isinstance(node, ast.JoinedStr):
            parts = [said(one) for one in node.values]
            text = [one for one in parts if isinstance(one, str)]
            return "".join(text) if len(text) == len(parts) else None
        return node.value if isinstance(node, ast.Constant) else None

    def written(node: ast.expr | None, seen: frozenset[str] = frozenset()) -> set[str]:
        """What a name may begin with, as far as it is written in the module."""
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else set()
        if isinstance(node, ast.Name) and node.id not in seen:
            begins: set[str] = set()
            for one in bound.get(node.id, []):
                begins |= written(one, seen | {node.id})
            return begins
        if isinstance(node, ast.JoinedStr):
            return written(node.values[0], seen) if node.values else set()
        if isinstance(node, ast.FormattedValue):
            return written(node.value, seen)
        if isinstance(node, ast.BinOp):
            return written(node.left, seen)
        if isinstance(node, ast.IfExp):
            return written(node.body, seen) | written(node.orelse, seen)
        if isinstance(node, ast.BoolOp):
            begins = set[str]()
            for one in node.values:
                begins |= written(one, seen)
            return begins
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            return (
                written(node.func.value, seen) if node.func.attr == "format" else set()
            )
        return set()

    named: set[str] = set()
    unread: set[str] = set()
    for node in nodes:
        if (
            isinstance(node, ast.ImportFrom)
            and any(
                one.name in LOADERS and one.asname not in {None, one.name}
                for one in node.names
            )
        ) or (_loader(node) and id(node) not in called):
            unread.add(ast.unparse(node))
        if not (isinstance(node, ast.Call) and (kind := _loader(node.func))):
            continue
        builtin = kind == "__import__"
        spots = ("name", "globals", "locals", "fromlist", "level")
        given = dict(
            zip(spots if builtin else ("name", "package"), node.args, strict=False)
        )
        given |= {one.arg: one.value for one in node.keywords if one.arg}
        name, level = said(given.get("name")), said(given.get("level")) or 0
        base = package if builtin else said(given.get("package"))
        if isinstance(name, str) and isinstance(level, int):
            name = "." * level + name
            if name.startswith("."):
                name = (
                    importlib.util.resolve_name(name, base)
                    if isinstance(base, str)
                    else None
                )
        if not isinstance(name, str):
            if any(one.startswith(("hmz", ".")) for one in written(given.get("name"))):
                unread.add(ast.unparse(node))
            continue
        froms = said(given["fromlist"]) if "fromlist" in given else ()
        each = cast("tuple[object, ...]", froms) if isinstance(froms, tuple) else None
        if each is None or not all(isinstance(one, str) for one in each):
            if name.startswith("hmz"):
                unread.add(ast.unparse(node))
            each = ()
        under = [f"{name}.{one}" for one in each]
        # `hmz` itself is what is imported, but where every `fromlist` entry is a module of it.
        whole = (
            () if name == "hmz" and under and all(map(_is_module, under)) else (name,)
        )
        named |= {
            one
            for one in (*whole, *under)
            if (one == "hmz" or one.startswith("hmz.")) and _is_module(one)
        }
    return named, unread


@cache
def _read() -> Read:
    """What every module of the tree imports: each file read once, and that alone kept."""
    read = Read({}, {}, {})
    for source in sorted(SRC.rglob("*.py")):
        tree, module, package = (
            ast.parse(source.read_text()),
            _module(source),
            _package(source),
        )
        read.named[module] = frozenset(
            one for node, _ in _within(tree) for one in _named(node, package)
        )
        by_name, unread = _by_name(tree, package)
        read.by_name[module], read.unread[module] = (
            frozenset(by_name),
            frozenset(unread),
        )
    return read


def _imports() -> dict[str, frozenset[str]]:
    """Every `hmz` module each module of the tree names, however it is spelled."""
    return _read().named


def test_the_tree_is_read_at_all() -> None:
    """A moved test reading an empty tree would pass every rule below."""
    assert "hmz.runtime.flowing.engine" in _imports()
    assert (SRC / "hmz" / "py.typed").is_file()


def test_every_module_imports_only_what_its_layer_may() -> None:
    """Beyond its row, `BOTTOM` and its own subtree, a layer imports what `EDGES` names.

    By name too, where that leaves its own distribution. And only that: an edge its layer no
    longer imports, or that its row allows, comes off `EDGES`.
    """
    beyond: dict[tuple[str, str], set[str]] = {}
    for module, named in _imports().items():
        if not (layer := _layer(module)):
            continue
        crossing = {
            one
            for one in _read().by_name[module]
            if one == "hmz" or _ships_in(one) != _ships_in(module)
        }
        for one in named | crossing:
            if not any(_covers(may, one) for may in _may(layer)):
                beyond.setdefault((layer, one), set()).add(module)
    edges = {(layer, one) for layer, named in EDGES.items() for one in named}
    outside = {edge: modules for edge, modules in beyond.items() if edge not in edges}
    assert not outside, f"these import outside their layer: {outside}"
    owed = edges - set(beyond)
    assert not owed, f"taken away, or allowed by ALLOWED, so off EDGES: {owed}"


def test_every_module_but_hmz_itself_and_its_main_is_in_a_layer() -> None:
    """And what the two import, however spelled: `hmz.places`, and the command line."""
    outside = {
        module: _imports()[module] | _read().by_name[module]
        for module in _imports()
        if not _layer(module)
    }
    assert outside == {
        "hmz": frozenset({"hmz.places"}),
        "hmz.__main__": frozenset({"hmz.cli"}),
    }


def test_every_import_by_name_is_read() -> None:
    """None the reader refuses: a name of Humanize's it cannot read, or a renamed loader."""
    unread = {module: one for module, one in _read().unread.items() if one}
    assert not unread, (
        f"write these imports by name out, or import the module: {unread}"
    )


def test_every_layer_ships_in_one_distribution() -> None:
    """`SPLIT` names layers, each once, and every layer is under one it names."""
    shipped = [layer for layers in SPLIT.values() for layer in layers]
    assert len(shipped) == len(set(shipped)), shipped
    assert set(shipped) <= set(ALLOWED), set(shipped) - set(ALLOWED)
    assert all(any(_covers(one, layer) for one in shipped) for layer in ALLOWED)


def test_every_layer_keeps_to_the_split() -> None:
    """A layer may import its own distribution and `CORE` alone, whatever it names covers.

    So an import across the split passes only where `EDGES` names it.
    """
    crossing = {
        (layer, module)
        for layer in ALLOWED
        for may in _may(layer)
        for module in _imports()
        if _covers(may, module) and _ships_in(module) not in {CORE, _ships_in(layer)}
    }
    assert not crossing, f"these may import across the split: {crossing}"


@cache
def _layers_named() -> frozenset[tuple[str, str]]:
    """Each layer, and every other whose modules it does import: `EDGES` among them."""
    return frozenset(
        (_layer(module), _layer(one))
        for module, named in _imports().items()
        for one in named
    )


def _may_name(layer: str, other: str) -> bool:
    """Whether `layer` names `other`, or any module of `other`'s own layer, or may."""
    return (layer, other) in _layers_named() or any(
        _covers(one, other) or (_covers(other, one) and _layer(one) == other)
        for one in ALLOWED[layer]
    )


def test_no_two_layers_name_each_other() -> None:
    both = {
        (one, other)
        for one in ALLOWED
        for other in ALLOWED
        if one < other
        and not _covers(one, other)
        and not _covers(other, one)
        and _may_name(one, other)
        and _may_name(other, one)
    }
    assert not both, both


def test_no_import_cycle_crosses_a_layer() -> None:
    """No module imported from another layer reaches back to the module importing it."""
    edges = {
        module: {one for one in named if one in _imports()}
        for module, named in _imports().items()
    }
    cycles: list[tuple[str, str]] = []
    for module, named in edges.items():
        for one in named:
            if _layer(one) == _layer(module):
                continue
            seen, stack = {one}, [one]
            while stack:
                for nxt in edges[stack.pop()] - seen:
                    seen.add(nxt)
                    stack.append(nxt)
            if module in seen:
                cycles.append((module, one))
    assert not cycles, f"these cross-layer imports are part of a cycle: {cycles}"


def test_the_flow_api_names_nothing_outside_it_but_the_reflective_tools() -> None:
    """Not even lazily, inside a function: the engine is registered with it, not imported.

    Nothing but those and `BOTTOM`, which is under every layer: the budget, the errors a run
    that spent one raises and the kinds of harness and environment are `hmz.model`'s, and the
    flow API hands a flow those same classes.
    """
    reached: dict[str, set[str]] = {}
    for source in sorted((SRC / "hmz" / "flows").rglob("*.py")):
        for node, _ in _within(ast.parse(source.read_text())):
            for name in _spelled(node, _package(source)):
                if name.split(".")[0] != "hmz" or _covers("hmz.flows", name):
                    continue
                if name != FAKING and not any(_covers(one, name) for one in BOTTOM):
                    reached.setdefault(source.name, set()).add(ast.unparse(node))
    assert not reached, f"the flow API reaches past itself: {reached}"


def test_the_flow_api_imports_by_name_only_its_default_engine() -> None:
    """The one reach above it: Humanize's engine, for a program that never imported it."""
    dynamic: dict[str, set[str]] = {}
    for source in sorted((SRC / "hmz" / "flows").rglob("*.py")):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Call) and _loader(node.func):
                dynamic.setdefault(source.name, set()).add(ast.unparse(node))
    assert dynamic == {"engine.py": {"importlib.import_module(DEFAULT)"}}, dynamic
    assert DEFAULT == "hmz.runtime.flowing.engine"


def test_the_engine_registers_itself_with_the_flow_api() -> None:
    """What `flow`, `load`, `current_env` and `Outworlder.new` hand to, once it is imported."""
    loaded = _loaded(
        "import hmz.runtime.flowing.engine",
        "from hmz.flows.engine import register",
        "assert register(None) is not None",
    )
    assert "hmz.runtime.flowing.engine" in loaded


def test_a_flow_defined_before_the_engine_is_imported_imports_it() -> None:
    """A script handing `hmz.sdk` a flow of its own defines it with no engine imported yet."""
    loaded = _loaded(
        "from hmz.flows import flow",
        "assert 'hmz.runtime.flowing.engine' not in sys.modules",
        "async def fn(task): ...",
        "flow(fn)",
    )
    assert "hmz.runtime.flowing.engine" in loaded


def _loaded(*statements: str) -> set[str]:
    """Every `hmz` module a fresh interpreter has loaded after running `statements`."""
    probe = "\n".join(
        [
            "import sys",
            *statements,
            "print(' '.join(m for m in sys.modules if m.split('.')[0] == 'hmz'))",
        ]
    )
    ran = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return set(ran.stdout.split())


@pytest.mark.parametrize(
    "front",
    ["hmz.flows", "hmz.runtime", "hmz.coganchor", "hmz.daemon", "hmz.sdk", "hmz.cli"],
)
def test_importing_a_layer_loads_no_other_layer(front: str) -> None:
    """Every cross-layer import is made inside the call that needs it, not at import."""
    loaded = _loaded(f"import {front}")
    assert front in loaded, "the probe imported nothing, so this checks nothing"
    # The flow API's one module of coganchor, and the front door it is reached through.
    faking: set[str] = {"hmz.coganchor", FAKING} if front == "hmz.flows" else set()
    assert loaded <= {"hmz", *BOTTOM, *faking} | {
        one
        for one in loaded
        if _covers(front, one) or any(_covers(bottom, one) for bottom in BOTTOM)
    }, loaded


def test_reading_an_exec_line_loads_neither_the_interface_nor_the_daemon() -> None:
    loaded = _loaded(
        "import contextlib, io",
        "from hmz.cli import main",
        "with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):",
        "    main(['exec', '--help'])",
    )
    assert "hmz.cli" in loaded
    assert not {one for one in loaded if _covers("hmz.tui", one)}, loaded
    assert not {one for one in loaded if _covers("hmz.daemon", one)}, loaded
