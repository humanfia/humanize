"""The layers of `hmz/src/hmz`, as `docs/maintainer/architecture.md` draws them.

Read off the source with `ast`, and then checked again against what an interpreter actually
loads: a module imports only what its layer may, no two layers name each other, and a layer's
front door costs no other layer.

`ALLOWED` is the table `docs/maintainer/architecture.md` lists; change both at
once. Under every layer is `BOTTOM`: the modules at the top of `hmz/src/hmz/`, which any layer may
import and which import nothing of Humanize's but `hmz` itself.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.flows.engine import DEFAULT

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The tree being read: `src/` beside `tests/`.
SRC = Path(__file__).resolve().parents[2] / "src"

#: The modules at the top of `hmz/src/hmz/`, beside `hmz` itself: what every layer reads and none
#: of them owns -- a file written whole, where this machine's daemon is, the types and pure
#: functions every layer names, where the page's files are -- each under every layer, and
#: naming no layer.
BOTTOM = ("hmz.atomic", "hmz.model", "hmz.page", "hmz.where")

#: What each layer may import besides its own subtree, `hmz` itself and `BOTTOM`. The longest
#: layer a module is under is its layer, and naming a layer covers every module inside it.
ALLOWED: dict[str, set[str]] = {
    **{one: set() for one in BOTTOM},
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
    # What a flow imports: nothing above it -- the engine registers itself with the flow API
    # -- and the reflective tools it hands an agent, which are coganchor's own (see FAKING).
    "hmz.flows": {"hmz.coganchor.faking"},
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
    "hmz.daemon": {
        "hmz.coganchor",
        "hmz.p2p",
        "hmz.reach",
        "hmz.rpc",
        "hmz.runtime",
        "hmz.trust",
    },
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
    # The carriers to a daemon: ssh as the anchor reaches it, the socket of this machine's
    # daemon where `hmz.where` says it is, and the one pipe each of them is.
    "hmz.reach": {"hmz.coganchor", "hmz.rpc.pipe"},
    # The daemons a frontend may switch between, each reached over the carriers above: TLS
    # keyed by its secret, a p2p route, and `session.hello`.
    "hmz.reach.daemons": {
        "hmz.coganchor",
        "hmz.p2p",
        "hmz.reach",
        "hmz.rpc",
        "hmz.trust",
    },
    # A frontend's end of a workspace's runs, through this machine's daemon over its socket or
    # another machine's over the session it is reached by: `session.hello`, `epic.attach`.
    "hmz.reach.link": {"hmz.coganchor", "hmz.rpc"},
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
        "hmz.coganchor",
        "hmz.flows",
        "hmz.runtime.flowing",
        # What a line typed in a chat is, read as its harness reads it.
        "hmz.runtime.chatting",
        "hmz.runtime.epic",
        "hmz.runtime.exporting",
        "hmz.runtime.telemetry",
        "hmz.runtime.watching",
        "hmz.daemon",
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
    # The command line: a client of the daemon, through the SDK, which opens the terminal
    # interface and serves the page, and says what `hmz.words` says. The modules it names
    # beyond those are `CLI_EDGES`, each named exactly.
    "hmz.cli": {"hmz.runtime.migration", "hmz.sdk", "hmz.tui", "hmz.web", "hmz.words"},
    # What the command line and the terminal interface say: texts, and nothing that runs.
    "hmz.words": set(),
    # A client of a daemon: its socket and JSON-RPC, the flow API's budget, the settings.
    "hmz.sdk": {"hmz.daemon", "hmz.flows", "hmz.reach", "hmz.rpc", "hmz.runtime"},
    # The page's server: its files, and bridges to daemons over `daemon`'s socket and routes.
    "hmz.web": {"hmz.daemon", "hmz.reach", "hmz.rpc"},
}

#: The modules of lower layers the command line names, each exactly and not its subtree, with
#: what for: every line but the daemon's entry is an edge still to be taken away.
CLI_EDGES: set[str] = {
    # `hmz daemon serve`: the daemon process, assembled by the daemon itself.
    "hmz.daemon.serving",
    # Nothing any longer: what the command line reached it for is `hmz.reach.local`'s.
    "hmz.daemon",
    # `hmz` opening the interface and `hmz web` serving the page: `attach`, `Older`; and
    # `hmz daemon connect --stdio` starting this machine's daemon: `start`.
    "hmz.reach.local",
    # `hmz`, `hmz daemon connect --stdio` and `hmz daemons`: `dial`, `Route`, `SYNC`,
    # `splice`, `stdio`, the carriers to a daemon.
    "hmz.reach",
    # `hmz daemon connect --route` and `hmz daemons`: `secured`, `Daemons`, `secret`.
    "hmz.reach.daemons",
    # Nothing any longer: `hmz daemons` reads a secret through `hmz.reach.daemons.secret`.
    "hmz.trust.secrets",
    # Named by nothing any more: closing the interface waited on `Hmz().backups`, which the
    # daemon fills and waits on, not the command line.
    "hmz.runtime",
    # `hmz epic` and `hmz flows`: `parse_budget`, `parse_params`, `SpecError`.
    "hmz.runtime.flowing.specs",
    # A flow's own command line: `BudgetExceeded`, what a run that spent its budget raises.
    "hmz.flows",
    # Named by nothing any more: `hmz skills` and `hmz update` read their version off the
    # installed metadata, as `__version__` did.
    "hmz.coganchor",
    # No longer named: `hmz skills` asks the daemon's `harnesses.skills`.
    "hmz.coganchor.backends",
    # No longer named: a run's `result` events carry the daemon's `cost` and `money`.
    "hmz.coganchor.prices",
    # No longer named: `hmz update` reads `newer` off `session.hello`.
    "hmz.coganchor.releases",
}
ALLOWED["hmz.cli"] |= CLI_EDGES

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


@cache
def _imports() -> dict[str, frozenset[str]]:
    """Every `hmz` module each module of the tree names, however it is spelled."""
    return {
        _module(source): frozenset(
            one
            for node, _ in _within(ast.parse(source.read_text()))
            for one in _named(node, _package(source))
        )
        for source in sorted(SRC.rglob("*.py"))
    }


def test_the_tree_is_read_at_all() -> None:
    """A moved test reading an empty tree would pass every rule below."""
    assert "hmz.runtime.flowing.engine" in _imports()
    assert (SRC / "hmz" / "py.typed").is_file()


def test_every_module_imports_only_what_its_layer_may() -> None:
    offenders: dict[str, set[str]] = {}
    for module, named in _imports().items():
        if not (layer := _layer(module)):
            continue
        may = (layer, *ALLOWED[layer], *(() if layer in BOTTOM else BOTTOM))
        bad = {
            one
            for one in named
            if one != "hmz"
            and not any(
                one == allowed
                if layer == "hmz.cli" and allowed in CLI_EDGES
                else _covers(allowed, one)
                for allowed in may
            )
        }
        if bad:
            offenders[module] = bad
    assert not offenders, f"these import outside their layer: {offenders}"


def test_every_top_level_package_is_a_layer() -> None:
    tops = {
        f"hmz.{path.stem}"
        for path in (SRC / "hmz").iterdir()
        if not path.name.startswith("__")
        and (path.suffix == ".py" or (path / "__init__.py").is_file())
    }
    assert tops <= set(ALLOWED)


def _may_name(layer: str, other: str) -> bool:
    """Whether the table lets `layer` name `other`, or any module of `other`'s own layer."""
    return any(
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
            if isinstance(node, ast.Call) and (
                ast.unparse(node.func).endswith(("import_module", "__import__"))
            ):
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
