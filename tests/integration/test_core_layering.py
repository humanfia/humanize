"""The layers of `hmz/src/hmz`, as `docs/maintainer/architecture.md` draws them.

Read off the source with `ast`, and then checked again against what an interpreter actually
loads: a module imports only what its layer may, no two layers name each other, a layer's
front door costs no other layer, and what a package's import imports is imported through the
package from outside it.

`ALLOWED` is the table `docs/maintainer/architecture.md` lists; change both at
once. Under every layer is `BOTTOM`: the modules at the top of `hmz/src/hmz/`, which any layer may
import and which import nothing of Humanize's but one another, as their rows say. Nothing imports
`hmz` itself, which hands `hmz.places` through for flows.

`SPLIT` is the distributions `hmz` is to be split into, each the layers it ships: a
layer may import its own distribution and `core`, and no other, however it spells the import --
by name too, which a layer is otherwise free to do where something registers itself with it --
but by a hand-off `HANDOFFS` lists.
`EDGES` names, each exactly, the modules a layer still imports outside its row of `ALLOWED`,
those crossing the split among them: each is an edge still to be taken away, so the list only
shrinks. `HANDOFFS` names, each exactly, the hand-offs to a distribution above that may not be
installed: one module's `import_module` of another's name, written out, on first use. They are
the design rather than edges, and excuse nothing else.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import subprocess
import sys
import tomllib
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypeGuard, cast

import pytest

from hmz.flows.engine import DEFAULT

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

#: The repository root, and every Python package's `src/` tree under `packages/`: of
#: `hmz-drivers`, `_kit/`, and the directory of each driver, which is a package of its own.
ROOT = Path(__file__).resolve().parents[2]
DRIVERS = ROOT / "packages" / "hmz-drivers"
MANIFESTS = {
    f"{at.parent.name}_driver": tomllib.loads(at.read_text())["type"]
    for at in sorted(DRIVERS.glob("*/hmz.toml"))
}
SRCS = (
    *sorted((ROOT / "packages").glob("hmz*/src")),
    DRIVERS / "_kit",
    *(at.parent for at in sorted(DRIVERS.glob("*/hmz.toml"))),
)

#: Every package's private `_internal` subtree: may be imported ONLY by modules in its own
#: distribution (never across packages).
BOTTOM: tuple[str, ...] = ()

#: What each layer may import besides its own subtree. The longest layer a module is under is
#: its layer, and naming a layer covers every module inside it.
ALLOWED: dict[str, set[str]] = {
    # What is true of one coding agent CLI.
    "hmz.harnessdrivers.profile": {"hmz.drivers._internal"},
    # The engine: what a harness driver drives its CLI with, on the helpers under every driver.
    "hmz.harnessdrivers._engine": {
        "hmz.drivers._internal",
        "hmz.harnessdrivers.profile",
    },
    # The harness driver interface, handed out here with the engine a driver is written with,
    # and the session readers a trace is made of.
    "hmz.harnessdrivers": {"hmz.drivers._internal", "hmz.drivers.tracing"},
    # Humanize's own harness drivers, each found and loaded as any other is: the interface
    # and the engine, and what several of them share there.
    **{
        one: {"hmz.harnessdrivers"}
        for one, kind in MANIFESTS.items()
        if kind == "harness-driver"
    },
    # What an env driver imports: the interface with its errors, and the drivers' internal
    # helpers.
    "hmz.envdrivers": {"hmz.drivers._internal"},
    # Humanize's own env drivers, each a package found and run as any other is: the interface
    # and nothing of the engine, reaching the machine being the daemon's.
    **{
        one: {"hmz.envdrivers"}
        for one, kind in MANIFESTS.items()
        if kind == "env-driver"
    },
    # The process drivers run in: finding, loading and calling them.
    "hmz.drivers": {
        "hmz.envdrivers",
        "hmz.harnessdrivers._engine",
        "hmz.harnessdrivers.profile",
    },
    # What a trace is made of: the readers of the logs of a CLI.
    "hmz.drivers.tracing": {"hmz.drivers._internal"},
    "hmz.drivers._internal": set(),
    # What a flow imports (`hmz-flowrt`): nothing outside `hmz.flows`.
    "hmz.flows": set(),
    # The terminal interface: a client of the daemon through the public `hmz.sdk` API, plus its
    # own private `_internal` helpers.
    "hmz.tui": {"hmz.sdk"},
    # The command line: a client of the daemon through the public `hmz.sdk` API, plus its own
    # private `_internal` helpers, and the terminal interface, which `hmz tui` opens.
    "hmz.cli": {"hmz.sdk", "hmz.tui"},
    # Standalone SDK (`hmz-sdk`): zero dependency on `hmz-flowrt` or any other `hmz-*` package.
    "hmz.sdk": set(),
    # The web bridge (`hmz-web`): a client of the daemon through the public `hmz.sdk` API, plus
    # the page it serves.
    "hmz.web": {"hmz.sdk"},
}

#: The independent distributions `hmz` is split into, each owning disjoint layers.
#: Each imports ONLY its own layers and any public distribution in `DEPENDS` (never another
#: package's `_internal` subtree).
SPLIT: dict[str, tuple[str, ...]] = {
    "flowrt": ("hmz.flows",),
    "drivers": (
        "hmz.drivers",
        "hmz.envdrivers",
        "hmz.harnessdrivers",
        "hmz.harnessdrivers.profile",
        *MANIFESTS,
    ),
    "sdk": ("hmz.sdk",),
    "hmz": ("hmz.cli", "hmz.tui"),
    "web": ("hmz.web",),
}

#: Direct distribution dependencies permitted between packages in `SPLIT`.
DEPENDS: dict[str, frozenset[str]] = {
    "hmz": frozenset({"sdk"}),
    "web": frozenset({"sdk"}),
}

#: The hand-offs across the split: each the module that makes it and the module it reaches, by
#: `import_module` of a name written out, the first time what it reaches is needed. None is made.
HANDOFFS: frozenset[tuple[str, str]] = frozenset()

#: The modules each layer names outside its row of `ALLOWED`: empty now that every edge is gone.
EDGES: dict[str, set[str]] = {}


#: The top-level names that are Humanize's.
OURS = frozenset({"hmz", *MANIFESTS})


def _src_of(source: Path) -> Path:
    for src in SRCS:
        if source.is_relative_to(src):
            return src
    raise ValueError(f"{source} is not under any package src tree")


def _module(source: Path) -> str:
    parts = source.relative_to(_src_of(source)).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _package(source: Path) -> str:
    """The package a relative import in `source` is resolved against."""
    name = _module(source)
    return name if source.name == "__init__.py" else name.rpartition(".")[0]


def _source_of(dotted: str) -> Path | None:
    rel = Path(*dotted.split("."))
    for src in SRCS:
        path = src / rel
        if (init := path / "__init__.py").is_file():
            return init
        if (mod := path.with_suffix(".py")).is_file():
            return mod
    return None


def _is_module(dotted: str) -> bool:
    return _source_of(dotted) is not None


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

    `from hmz.runtime import settings` names `hmz.runtime.settings` and not the package it
    was taken out of; `from hmz.runtime import Hmz, settings` names both.
    """
    if isinstance(node, ast.Import):
        named = set(_spelled(node, package))
    else:
        (module,) = _spelled(node, package)
        inside = {f"{module}.{alias.name}" for alias in node.names}
        named = {one for one in inside if _is_module(one)}
        if len(named) < len(inside):
            named.add(module)
    return {one for one in named if one.split(".")[0] in OURS and _is_module(one)}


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
    #: Every `hmz` module a module imports by a name written in it, but by a hand-off.
    by_name: dict[str, frozenset[str]]
    #: Every one it hands off to: imports by `import_module` of a name written out.
    handed: dict[str, frozenset[str]]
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

    A parameter, an import, a definition, a caught exception, a pattern's capture, or any
    target not assigned a value of its own -- a loop's, a `with`'s, an unpacking's, an
    augmented assignment's.
    """
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return node.id
    if isinstance(node, ast.MatchAs | ast.MatchStar):
        return node.name or ""
    if isinstance(node, ast.MatchMapping):
        return node.rest or ""
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, ast.alias):
        return node.asname or node.name.partition(".")[0]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name
    return node.name or "" if isinstance(node, ast.ExceptHandler) else ""


def _by_name(tree: ast.Module, package: str) -> tuple[set[str], set[str], set[str]]:
    """The `hmz` modules a module imports by a name written in it, and what it refuses.

    A name is read where it is written out: a string, a name every binding of which in the
    module is that one string (as `DEFAULT`'s is), or an f-string of those; relative to the
    package given; with each of a `fromlist`. A key looked up -- `[key]`, or a dict's
    `.get(key)` -- in a table of whole names written out is read as each of them, where the
    call gives the name alone, directly or through a name every binding of which is that
    lookup: a table being a name given a dict, list or tuple of strings by one plain
    assignment to it alone, and otherwise only looked up, asked whether it holds a key, or
    handed to a loader (as a lazy front door's `_WRITTEN` is). A
    name computed from anything else is a run's to know, and is let be -- but where it may
    begin with something of Humanize's (`hmz` or `.`) as written, through any binding, default,
    branch, concatenation or format, it is refused; so is any other lookup in a name (`[key]`,
    `.get`, `.pop` or `.setdefault`), a relative import it cannot read, a call whose arguments
    are unpacked or whose depth it cannot read, a `fromlist` of Humanize's it cannot read, and
    `import_module` or `__import__` taken anywhere but into a call, as renamed or handed on.

    The first answer leaves out what it hands off to, the third: an import by `import_module`
    of a name written out (`HANDOFFS`). A module reached both ways is in both.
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
                elif isinstance(target, ast.Tuple | ast.List) and node.value:
                    # Each name unpacked is one of what the value holds: unknown, but
                    # begun as that is (see `doubted`).
                    for one in ast.walk(target):
                        if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store):
                            bound.setdefault(one.id, []).append(node.value)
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
    # What `__package__` is where the module does not bind it: the package it is in.
    bound.setdefault("__package__", [ast.Constant(package)])
    parents = {
        id(child): node for node in nodes for child in ast.iter_child_nodes(node)
    }

    def kept(name: str) -> bool:
        """Whether a name is bound once and nothing could change what it holds after.

        Every other use of it reads it: looked up by a key, asked whether it holds one, or
        handed to a loader.
        """
        stores = 0
        for node in nodes:
            if not isinstance(node, ast.Name) or node.id != name:
                continue
            up = parents.get(id(node))
            if isinstance(node.ctx, ast.Store):
                stores += 1
                if not isinstance(up, ast.Assign) or up.targets != [node]:
                    return False
            elif isinstance(up, ast.Subscript) and up.value is node:
                if not isinstance(up.ctx, ast.Load) or isinstance(up.slice, ast.Slice):
                    return False
            elif (
                isinstance(up, ast.Attribute) and up.value is node and up.attr == "get"
            ):
                call = parents.get(id(up))
                if not isinstance(call, ast.Call) or call.func is not up:
                    return False
            elif isinstance(up, ast.Compare):
                # Asked whether it holds a key, and handed to nothing else's comparison.
                if node is not up.comparators[-1] or not isinstance(
                    up.ops[-1], ast.In | ast.NotIn
                ):
                    return False
            elif isinstance(up, ast.keyword):
                call = parents.get(id(up))
                if not isinstance(call, ast.Call) or not _loader(call.func):
                    return False
            elif not (
                isinstance(up, ast.Call) and _loader(up.func) and node in up.args
            ):
                return False
        return stores == 1

    def said(node: ast.expr | None) -> object:
        if isinstance(node, ast.Name):
            values = bound.get(node.id, [])
            read = {repr(said(one)) for one in values if _literal(one)}
            literal = values and all(map(_literal, values)) and len(read) == 1
            if literal and isinstance(values[0], ast.Tuple | ast.List):
                # A list or a tuple is what it is written as only where nothing changes it.
                literal = kept(node.id)
            return said(values[0]) if literal else None
        if isinstance(node, ast.NamedExpr):
            return said(node.value)
        if isinstance(node, ast.Tuple | ast.List):
            return tuple(said(one) for one in node.elts)
        if isinstance(node, ast.FormattedValue):
            return said(node.value)
        if isinstance(node, ast.JoinedStr):
            parts = [said(one) for one in node.values]
            text = [one for one in parts if isinstance(one, str)]
            return "".join(text) if len(text) == len(parts) else None
        return node.value if isinstance(node, ast.Constant) else None

    def picked(
        node: ast.expr | None, seen: frozenset[str] = frozenset()
    ) -> set[str] | None:
        """Every name a key looked up in a table of whole names may be: None for no such lookup."""
        table: ast.expr | None = None
        if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            table = node.value
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and len(node.args) == 1
            and not isinstance(node.args[0], ast.Starred)
            and not node.keywords
        ):
            table = node.func.value
        elif isinstance(node, ast.NamedExpr):
            return picked(node.value, seen)
        elif isinstance(node, ast.Name) and node.id not in seen and bound.get(node.id):
            names: set[str] = set()
            for one in bound[node.id]:
                got = picked(one, seen | {node.id})
                if got is None:
                    return None
                names |= got
            return names
        if (
            not isinstance(table, ast.Name)
            or len(bound.get(table.id, [])) != 1
            or not kept(table.id)
        ):
            return None
        (written_as,) = bound[table.id]
        if isinstance(written_as, ast.Dict) and None not in written_as.keys:
            items = written_as.values
        elif isinstance(written_as, ast.List | ast.Tuple) and isinstance(
            node, ast.Subscript
        ):
            items = written_as.elts
        else:
            return None
        whole: set[str] = set()
        for one in items:
            if not isinstance(one, ast.Constant) or not isinstance(one.value, str):
                return None
            whole.add(one.value)
        return whole

    def doubted(node: ast.expr | None, seen: frozenset[str] = frozenset()) -> bool:
        """Whether a name may begin with something of Humanize's, as far as it is written.

        `hmz` or `.`, or a key looked up in a name, through any binding, branch, walrus,
        concatenation, format or a lookup's default.
        """
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and node.value.startswith(("hmz", "."))
        if isinstance(node, ast.Name):
            return node.id not in seen and any(
                doubted(one, seen | {node.id}) for one in bound.get(node.id, [])
            )
        if isinstance(node, ast.Subscript):
            return isinstance(node.value, ast.Name) or doubted(node.value, seen)
        if isinstance(node, ast.JoinedStr):
            return bool(node.values) and doubted(node.values[0], seen)
        if isinstance(node, ast.FormattedValue | ast.NamedExpr):
            return doubted(node.value, seen)
        if isinstance(node, ast.BinOp):
            return doubted(node.left, seen)
        if isinstance(node, ast.IfExp):
            return doubted(node.body, seen) or doubted(node.orelse, seen)
        if isinstance(node, ast.BoolOp):
            return any(doubted(one, seen) for one in node.values)
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            return False
        if node.func.attr == "format":
            return doubted(node.func.value, seen)
        if node.func.attr not in {"get", "pop", "setdefault"}:
            return False
        # A lookup in a name or in what is doubted, or a lookup's default as written.
        default = [
            *node.args[1:2],
            *(one.value for one in node.keywords if one.arg == "default"),
        ]
        receiver = node.func.value
        return (
            isinstance(receiver, ast.Name)
            or doubted(receiver, seen)
            or any(doubted(one, seen) for one in default)
        )

    named: set[str] = set()
    handed: set[str] = set()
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
        name = said(given.get("name"))
        level = said(given["level"]) if "level" in given else 0
        base = package if builtin else said(given.get("package"))
        if (
            any(isinstance(one, ast.Starred) for one in node.args)
            or any(one.arg is None for one in node.keywords)
            or not isinstance(level, int)
        ):
            # Unpacked, or of a depth it cannot read: where it goes is a run's to know.
            unread.add(ast.unparse(node))
            continue
        if isinstance(name, str):
            name = "." * level + name
            if name.startswith("."):
                name = (
                    importlib.util.resolve_name(name, base)
                    if isinstance(base, str)
                    else None
                )
        if not isinstance(name, str):
            looked_up = picked(given.get("name"))
            if (
                looked_up is not None
                and set(given) == {"name"}
                and not any(one.startswith(".") for one in looked_up)
            ):
                # A key looked up in a table of whole names, as a lazy front door's
                # `_WRITTEN` is: each of them.
                named |= {
                    one for one in looked_up if _covers("hmz", one) and _is_module(one)
                }
            elif level or doubted(given.get("name")):
                # Relative, and so Humanize's; or begun with Humanize's as written.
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
        reached = {
            one
            for one in (*whole, *under)
            if (one == "hmz" or one.startswith("hmz.")) and _is_module(one)
        }
        # A hand-off is `import_module` of a name written out; anything else by name is an
        # import by name, even of the same module.
        if builtin:
            named |= reached
        else:
            handed |= reached
    return named, unread, handed


def _all_sources(pattern: str = "*.py") -> list[Path]:
    return sorted(
        source
        for src in SRCS
        for top in OURS
        if (inside := src / top).is_dir()
        for source in inside.rglob(pattern)
    )


@cache
def _read() -> Read:
    """What every module of the tree imports: each file read once, and that alone kept."""
    read = Read({}, {}, {}, {})
    for source in _all_sources():
        tree, module, package = (
            ast.parse(source.read_text()),
            _module(source),
            _package(source),
        )
        read.named[module] = frozenset(
            one for node, _ in _within(tree) for one in _named(node, package)
        )
        by_name, unread, handed = _by_name(tree, package)
        read.by_name[module], read.unread[module], read.handed[module] = (
            frozenset(by_name),
            frozenset(unread),
            frozenset(handed),
        )
    return read


def _imports() -> dict[str, frozenset[str]]:
    """Every `hmz` module each module of the tree names, however it is spelled."""
    return _read().named


def test_the_tree_is_read_at_all() -> None:
    """A moved test reading an empty tree would pass every rule below."""
    assert "hmz.flows.engine" in _imports()
    assert len(MANIFESTS) == 22
    assert all("hmz." in " ".join(_imports()[one]) for one in ("claude_driver",))
    assert not (ROOT / "packages" / "hmz-core").exists()
    assert (ROOT / "packages" / "hmz-daemon" / "Cargo.toml").is_file()
    assert (ROOT / "packages" / "coganchor" / "Cargo.toml").is_file()
    for marker in (
        "packages/hmz-flowrt/src/hmz/flows/py.typed",
        "packages/hmz-sdk-python/src/hmz/sdk/py.typed",
        "packages/hmz-drivers/_kit/hmz/harnessdrivers/py.typed",
        "packages/hmz-drivers/_kit/hmz/drivers/py.typed",
        "packages/hmz/src/hmz/cli/py.typed",
        "packages/hmz/src/hmz/tui/py.typed",
        "packages/hmz-web/src/hmz/web/py.typed",
    ):
        assert (ROOT / marker).is_file(), marker


def _may_ship(distribution: str) -> set[str]:
    """Distributions a module in `distribution` may import directly (zero shared core)."""
    return {distribution, *DEPENDS.get(distribution, frozenset())}


def test_no_package_imports_another_packages_internal_modules() -> None:
    """Every `hmz.<pkg>._internal` tree is strictly private to its owning distribution."""
    violations: list[str] = [
        f"{module} ({owner}) -> {target} ({_ships_in(target)})"
        for module, named in _imports().items()
        if _layer(module)
        for owner in (_ships_in(module),)
        for target in named
        if "._internal" in target and _ships_in(target) != owner
    ]
    assert not violations, f"cross-package _internal imports forbidden: {violations}"


def _beyond(
    module: str,
    named: frozenset[str],
    by_name: frozenset[str],
    handed: frozenset[str],
) -> set[str]:
    """What one module of a layer imports beyond its layer's row, `BOTTOM` and subtree.

    Every module it names in an import statement, and every one it imports by name across
    the split -- but a hand-off `HANDOFFS` lists for it, which excuses only itself.
    """
    layer = _layer(module)

    def crosses(one: str) -> bool:
        return one == "hmz" or _ships_in(one) not in _may_ship(_ships_in(module))

    crossing = {one for one in by_name if crosses(one)} | {
        one for one in handed if crosses(one) and (module, one) not in HANDOFFS
    }
    return {
        one
        for one in named | crossing
        if not any(_covers(may, one) for may in _may(layer))
    }


def test_every_module_imports_only_what_its_layer_may() -> None:
    """Beyond its row, `BOTTOM` and its own subtree, a layer imports what `EDGES` names.

    By name too, where that leaves its own distribution. And only that: an edge its layer no
    longer imports, or that its row allows, comes off `EDGES`.
    """
    beyond: dict[tuple[str, str], set[str]] = {}
    read = _read()
    for module, named in _imports().items():
        if not (layer := _layer(module)):
            continue
        for one in _beyond(module, named, read.by_name[module], read.handed[module]):
            beyond.setdefault((layer, one), set()).add(module)
    edges = {(layer, one) for layer, named in EDGES.items() for one in named}
    outside = {edge: modules for edge, modules in beyond.items() if edge not in edges}
    assert not outside, f"these import outside their layer: {outside}"
    owed = edges - set(beyond)
    assert not owed, f"taken away, or allowed by ALLOWED, so off EDGES: {owed}"


def test_every_module_but_hmz_itself_and_its_main_is_in_a_layer() -> None:
    """And what `__main__` imports, however spelled: the command line."""
    outside = {
        module: _imports()[module] | _read().by_name[module] | _read().handed[module]
        for module in _imports()
        if not _layer(module)
    }
    assert outside == {
        "hmz.__main__": frozenset({"hmz.cli"}),
    }


def test_every_import_by_name_is_read() -> None:
    """None the reader refuses: a name of Humanize's it cannot read, or a renamed loader."""
    unread = {module: one for module, one in _read().unread.items() if one}
    # The `__import__` a loaded flow's modules are given hands on what their own code imports,
    # as their code wrote it: none of it is Humanize's to name.
    forwarded = frozenset(
        {"builtins.__import__(name, globals, locals, fromlist, level)"}
    )
    if unread.get("hmz.flows._internal.modules") == forwarded:
        del unread["hmz.flows._internal.modules"]
    assert not unread, (
        f"write these imports by name out, or import the module: {unread}"
    )


@pytest.mark.parametrize(
    ("table", "read"),
    [
        # A lazy front door: a key looked up in its table is each name in it.
        (
            '_WRITTEN = {"a": "hmz.sdk._internal.rpc", "b": "hmz.sdk.lines"}',
            {"hmz.sdk._internal.rpc", "hmz.sdk.lines"},
        ),
        # A table changed after it is written: refused, whatever it held at first.
        ('_WRITTEN = {"a": "json"}\n_WRITTEN["b"] = "hmz.sdk.lines"', None),
    ],
)
def test_a_name_looked_up_in_a_table_is_read_as_each_name_in_it(
    table: str, read: set[str] | None
) -> None:
    """Every name the table holds, or the import refused where the table may change."""
    module = (
        f"from importlib import import_module\n{table}\n"
        "def __getattr__(name):\n"
        "    where_ = _WRITTEN.get(name)\n"
        "    return import_module(where_)\n"
    )
    named, unread, _ = _by_name(ast.parse(module), "hmz.sdk")
    assert (named, bool(unread)) == (
        (read, False) if read is not None else (set(), True)
    )


def test_every_hand_off_across_the_split_is_one_handoffs_lists() -> None:
    """A module reaches a distribution above it by name where `HANDOFFS` says, and only there.

    And every hand-off `HANDOFFS` lists is still made: one that is not comes off.
    """
    made = {
        (module, one)
        for module, handed in _read().handed.items()
        for one in handed
        if _ships_in(one) not in _may_ship(_ships_in(module))
    }
    assert made == HANDOFFS


_HANDOFF_TARGET = "hmz.web.site"


@pytest.mark.parametrize(
    ("module", "source", "beyond"),
    [
        # The hand-off `HANDOFFS` is given here, which is all it excuses.
        (
            "hmz.cli.programs",
            f"import importlib\nimportlib.import_module('{_HANDOFF_TARGET}')",
            set[str](),
        ),
        # An import statement of the same module beside it.
        (
            "hmz.cli.programs",
            (
                f"import importlib\nimport {_HANDOFF_TARGET}\n"
                f"importlib.import_module('{_HANDOFF_TARGET}')"
            ),
            {_HANDOFF_TARGET},
        ),
        # `__import__`, which is no hand-off, alone and beside one.
        (
            "hmz.cli.programs",
            f"__import__('{_HANDOFF_TARGET}')",
            {_HANDOFF_TARGET},
        ),
        (
            "hmz.cli.programs",
            (
                f"import importlib\nimportlib.import_module('{_HANDOFF_TARGET}')\n"
                f"__import__('{_HANDOFF_TARGET}')"
            ),
            {_HANDOFF_TARGET},
        ),
        # Another module of the same layer.
        (
            "hmz.cli.commands",
            f"import importlib\nimportlib.import_module('{_HANDOFF_TARGET}')",
            {_HANDOFF_TARGET},
        ),
    ],
)
def test_a_hand_off_excuses_only_itself(
    monkeypatch: pytest.MonkeyPatch, module: str, source: str, beyond: set[str]
) -> None:
    listed = frozenset({("hmz.cli.programs", _HANDOFF_TARGET)})
    monkeypatch.setattr(sys.modules[__name__], "HANDOFFS", listed)
    tree = ast.parse(source)
    package = module.rpartition(".")[0]
    named = frozenset(one for node, _ in _within(tree) for one in _named(node, package))
    by_name, _, handed = _by_name(tree, package)
    assert _beyond(module, named, frozenset(by_name), frozenset(handed)) == beyond


def test_every_layer_ships_in_one_distribution() -> None:
    """`SPLIT` names layers, each once, and every layer is under one it names."""
    shipped = [layer for layers in SPLIT.values() for layer in layers]
    assert len(shipped) == len(set(shipped)), shipped
    assert set(shipped) <= set(ALLOWED), set(shipped) - set(ALLOWED)
    assert all(any(_covers(one, layer) for one in shipped) for layer in ALLOWED)


def test_every_layer_keeps_to_the_split() -> None:
    """A layer may import its own distribution and `CORE` alone, whatever it names covers.

    So an import across the split passes only where `EDGES` names it, or as a hand-off
    `HANDOFFS` lists.
    """
    crossing = {
        (layer, module)
        for layer in ALLOWED
        for may in _may(layer)
        for module in _imports()
        if _covers(may, module) and _ships_in(module) not in _may_ship(_ships_in(layer))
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


def test_nothing_the_drivers_ship_with_imports_what_a_flow_does() -> None:
    """The process of a driver runs on a Python that need not have `hmz-flowrt`.

    Under `TYPE_CHECKING` and by name as well: what the two both speak, `hmz-drivers` has of
    its own.
    """
    read = _read()
    imports = {
        (module, one)
        for held in (read.named, read.by_name, read.handed)
        for module, found in held.items()
        if module != "hmz" and _layer(module) and _ships_in(module) != "flowrt"
        for one in found
        if _covers("hmz.flows", one)
    }
    assert not imports, imports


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


def _typing(test: ast.expr) -> bool:
    """Whether an `if` asks `TYPE_CHECKING`, under which nothing ever runs."""
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


class _Runnable(ast.NodeTransformer):
    """A module as it runs, to be read for what it imports by name, by the lock each takes first.

    Nothing under `TYPE_CHECKING`, which never runs; and `__import__` of a name with a `fromlist`
    as of that name alone, whose `fromlist` is imported once it has been, under no lock of theirs.
    """

    def visit_If(self, node: ast.If) -> ast.AST | list[ast.stmt]:
        if _typing(node.test):
            return [cast("ast.stmt", self.visit(one)) for one in node.orelse]
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if _loader(node.func) == "__import__":
            nothing = ast.Tuple([], ast.Load())
            # Its fourth argument, or a keyword.
            if len(node.args) > 3:
                node.args[3] = nothing
            for one in node.keywords:
                if one.arg == "fromlist":
                    one.value = nothing
        return node


def _run(
    nodes: Iterable[ast.AST], *, called: bool
) -> Iterator[ast.Import | ast.ImportFrom]:
    """Every import statement among `nodes` that runs: none under `TYPE_CHECKING`.

    Args:
      nodes: The statements, as written.
      called: Whether those inside a function count, which run once it is called; or only
        those written to run as their module is imported, outside every function.
    """
    for node in nodes:
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node
        elif isinstance(node, ast.If) and _typing(node.test):
            yield from _run(node.orelse, called=called)
        elif called or not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _run(ast.iter_child_nodes(node), called=called)


@cache
def _at_import(module: str) -> frozenset[str]:
    """The `hmz` modules a module imports as it is imported itself."""
    source = _source_of(module)
    if source is None:
        return frozenset()
    package = _package(source)
    return frozenset(
        one
        for node in _run(ast.parse(source.read_text()).body, called=False)
        for one in {*_spelled(node, package), *_named(node, package)}
        if _covers("hmz", one) and _is_module(one)
    )


@cache
def _beneath(package: str) -> frozenset[str]:
    """Every module beneath a package that the package's own import imports, however deep.

    Each module reached imports the packages above it first, and what they import too: but
    for the packages above this one, which are imported before it is.
    """
    above = set(_ancestors(package))
    seen: set[str] = set()
    reached = [package]
    while reached:
        one = reached.pop()
        if one in seen:
            continue
        seen.add(one)
        reached.extend(set(_ancestors(one)) - above)
        reached.extend(_at_import(one))
    return frozenset(one for one in seen if _covers(package, one) and one != package)


def _ancestors(module: str) -> list[str]:
    """The packages above a module, outermost first."""
    parts = module.split(".")
    return [".".join(parts[:end]) for end in range(1, len(parts))]


def test_what_a_package_imports_beneath_it_is_imported_through_it() -> None:
    """Outside a package, a module its import imports is imported through the package.

    `from hmz.runtime.epic.lines import synced` takes the import lock of `lines` first, and
    imports `hmz.runtime.epic` holding it, waiting with it held for a package another thread is
    importing -- on CPython 3.13 for as long as the package's `__init__` runs -- whose own import
    of `lines` then waits for that lock in turn: CPython fails one of the two imports as a
    deadlock. `from hmz.runtime.epic import synced` takes the package's lock first, as the
    package's own imports do. So such a module, however deep, or a package between it and the
    package that the package's import also imports, is imported by its own name -- in an import
    statement, or by name, as a lazy front door's table hands its names out -- only inside the
    package, whose modules run on the thread importing it or once it has been imported, or under
    `TYPE_CHECKING`, which never runs. What a package's import imports is read off the import
    statements it runs, as written: one made inside a function called as it is imported, by
    `import_module` or by a statement, is not followed.
    """
    imports = {
        package: beneath
        for source in _all_sources("__init__.py")
        if (beneath := _beneath(package := _module(source)))
    }
    assert imports, "expected at least one package with internal re-exports"
    bypassed: dict[str, set[str]] = {}
    for source in _all_sources():
        module, package = _module(source), _package(source)
        nodes = _run(ast.parse(source.read_text()).body, called=True)
        by_name, _, handed = _by_name(
            cast("ast.Module", _Runnable().visit(ast.parse(source.read_text()))),
            package,
        )
        # Each import, by the module whose lock it takes first.
        firsts = [
            *(
                (one, ast.unparse(node))
                for node in nodes
                for one in _spelled(node, package)
            ),
            *((one, f"by name {one}") for one in by_name | handed),
        ]
        for first, written in firsts:
            # Held as it waits for whatever above it is being imported.
            held = {first, *_ancestors(first)}
            for outer, beneath in imports.items():
                if held & beneath and not _covers(outer, module):
                    bypassed.setdefault(outer, set()).add(f"{module}: {written}")
    assert not bypassed, f"import these through their package: {bypassed}"


def test_the_flow_api_names_nothing_outside_it() -> None:
    """Not even lazily, inside a function: the engine is registered with it, not imported.

    `hmz-flowrt` has zero internal `hmz-*` dependencies, so `hmz.flows` names nothing
    outside `hmz.flows` at all.
    """
    reached: dict[str, set[str]] = {}
    flows_dir = ROOT / "packages" / "hmz-flowrt" / "src" / "hmz" / "flows"
    for source in sorted(flows_dir.rglob("*.py")):
        for node, _ in _within(ast.parse(source.read_text())):
            for name in _spelled(node, _package(source)):
                if name.split(".")[0] != "hmz" or _covers("hmz.flows", name):
                    continue
                reached.setdefault(source.name, set()).add(ast.unparse(node))
    assert not reached, f"the flow API reaches past itself: {reached}"


def test_the_flow_api_imports_by_name_only_its_default_engine() -> None:
    """Its own engine, for a program that defines a flow, and the modules of flows it loads."""
    dynamic: dict[str, set[str]] = {}
    flows_dir = ROOT / "packages" / "hmz-flowrt" / "src" / "hmz" / "flows"
    for source in sorted(flows_dir.rglob("*.py")):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Call) and _loader(node.func):
                dynamic.setdefault(source.name, set()).add(ast.unparse(node))
    assert dynamic == {
        "engine.py": {"importlib.import_module(DEFAULT)"},
        # Each named by what a flow's package is imported as, which is never `hmz`.
        "modules.py": {
            "importlib.import_module(f'{self.name}.{dotted}')",
            # What a loaded flow's own code imports: at the top of its package, of that package.
            "builtins.__import__(name, globals, locals, fromlist, level)",
            "builtins.__import__(whole, globals, locals, fromlist, 0)",
            "builtins.__import__(whole, globals, locals, (), 0)",
        },
    }, dynamic
    assert DEFAULT == "hmz.flows._internal.engine"


def _sources_in(*roots: str) -> Iterator[tuple[Path, str]]:
    """Each source beneath these directories of `packages/` that is no test, with its text."""
    for root in roots:
        at = ROOT / "packages" / root
        found = [
            one
            for one in sorted(at.rglob("*"))
            if one.suffix in {".py", ".rs", ".sh"}
            and not {"tests", "__pycache__"} & {*one.relative_to(at).parts[:-1]}
            and one.name != "tests.rs"
        ]
        assert found, f"{at} has no source"
        yield from ((one, one.read_text()) for one in found)


#: What of a Rust source may hold a `//` or a `"`, by what it is: a literal, whose `//` is its
#: own -- a URL's, or of the other language it holds -- or a comment, each to its own end.
RUST = re.compile(
    r"""
    (?P<literal>
        (?<![A-Za-z0-9_]) [bc]? r (?P<hashes>\#*) " .*? " (?P=hashes)
        | " (?: \\. | [^"\\] )* "
        | ' (?: \\[^\n] [^'\n]* | [^'\\\n] ) '
    )
    | // [^\n]*
    | /\* .*? \*/
    """,
    re.VERBOSE | re.DOTALL,
)


def _code(source: Path, text: str) -> str:
    """What a source has beside what it says of itself: no comment and no docstring."""
    if source.suffix == ".rs":
        return RUST.sub(lambda one: one["literal"] or " ", text)
    if source.suffix == ".sh":
        return re.sub(r"^[ \t]*#.*", "", text, flags=re.MULTILINE)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (
            isinstance(
                node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
            )
            and ast.get_docstring(node, clean=False) is not None
        ):
            node.body[0] = ast.Pass()
    # `from hmz import sdk` has it as `hmz.sdk` too.
    taken = [
        f"{one}.{alias.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for one in _spelled(node, _package(source))
        for alias in node.names
    ]
    return "\n".join([ast.unparse(tree), *taken])


#: The sources under the daemon, and what of Humanize's none of them is to know of: a client's
#: SDK, and, for a driver, what a flow is written with and the anchor it is run by.
UNKNOWN: dict[tuple[str, ...], tuple[str, ...]] = {
    ("hmz-daemon/src", "coganchor/src", "hmz-flowrt/src"): ("sdk",),
    ("hmz-drivers",): ("sdk", "flows", "coganchor"),
}

#: The sources that name one all the same, each by the one line that does: a flow may refuse its
#: run by an `hmz.sdk.Refused`, where it depends on the SDK, and its worker says so, as
#: `protocol/flow/openrpc.json` has it. It looks for that where the flow has imported it, and
#: imports nothing.
TELLS = {
    "hmz-flowrt/src/hmz/flows/_internal/faults.py": "sdk = sys.modules.get('hmz.sdk')",
}


def test_nothing_under_the_daemon_knows_of_what_is_above_it() -> None:
    """By name at all: a module that is gone, or is run by another program, counts as well."""
    told: dict[str, list[str]] = {}
    for roots, names in UNKNOWN.items():
        spelled = re.compile(rf"\bhmz(?:\.|/|::)(?:{'|'.join(names)})\b")
        for source, text in _sources_in(*roots):
            lines = [
                line.strip()
                for line in _code(source, text).splitlines()
                if spelled.search(line)
            ]
            if lines:
                at = source.relative_to(ROOT / "packages").as_posix()
                told[at] = lines
    assert told == {at: [line] for at, line in TELLS.items()}


@pytest.mark.parametrize(
    ("name", "text", "named"),
    [
        ("a.py", '"""Of `hmz.sdk`."""\n# hmz.sdk\n', False),
        ("a.py", "def a():\n    from hmz.sdk import Client\n", True),
        ("a.py", "from hmz import sdk\n", True),
        ("a.py", "import_module('hmz.sdk')\n", True),
        ("a.rs", "    /// Of `hmz.sdk`.\n    let a = 1; // hmz.sdk\n", False),
        ("a.rs", 'const A: &str = "import hmz.sdk";\n', True),
        ("a.rs", 'include_str!("../src/hmz/sdk/programs.sh")\n', True),
        # A comment ends with its line, whatever is on the next ones.
        ("a.rs", 'let a = 1; // note\nuse hmz::sdk::x;\nlet b = "s";\n', True),
        ("a.rs", 'let a = 1; // a "note" of hmz.sdk\nlet b = "s";\n', False),
        ("a.rs", "let a = 1; /* of\n hmz.sdk */ let b = 2;\n", False),
        # And a literal holds none, but what is another language's there.
        (
            "a.rs",
            'const A: &str = r#"\nhalf = len(sys.argv) // 2\nfrom hmz.sdk import Refused\n"#;\n',
            True,
        ),
        ("a.rs", 'const A: &str = "\n a // b\n import hmz.sdk\n";\n', True),
        ("a.rs", "let a = ['\"', '\\'']; // hmz.sdk\nlet b = '\"';\n", False),
        ("a.rs", "fn a<'a>(a: &'a str) {} // hmz.sdk\n", False),
        ("a.sh", "# hmz.sdk\n\n  # hmz.sdk\necho\n", False),
        ("a.sh", "# A note.\npython -m hmz.sdk\n", True),
    ],
)
def test_what_a_source_says_of_itself_is_told_from_what_it_does(
    name: str, text: str, named: bool
) -> None:
    source = ROOT / "packages/hmz-flowrt/src/hmz/flows" / name
    assert bool(re.search(r"\bhmz(?:\.|/|::)sdk\b", _code(source, text))) is named


def _stated(module: str) -> set[str]:
    """The names that the stub of a public module of the SDK states."""
    at = ROOT / "protocol/sdk/sdk" / Path(*module.split("."))
    stub = next(
        one for one in (at / "__init__.pyi", at.with_suffix(".pyi")) if one.is_file()
    )
    stated: set[str] = set()
    for node in ast.parse(stub.read_text()).body:
        if isinstance(node, ast.ImportFrom):
            stated |= {one.asname for one in node.names if one.asname}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            stated.add(node.target.id)
        elif isinstance(node, ast.TypeAlias):
            stated.add(node.name.id)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            stated.add(node.name)
    return {one for one in stated if not one.startswith("_")}


#: The modules of the SDK its clients import: what anybody may, and what it keeps for them.
PUBLIC = ("hmz.sdk", "hmz.sdk.frontend")


@pytest.mark.parametrize("client", ["hmz.cli", "hmz.tui", "hmz.web"])
def test_a_client_takes_public_names_of_the_sdk_alone(client: str) -> None:
    """`hmz.sdk`, what it keeps for these clients, and the classes its families answer with."""
    stated = {module: _stated(module) for module in PUBLIC}
    read, reached, seen = _read(), dict[str, set[str]](), False
    for source in _all_sources():
        module = _module(source)
        if not _covers(client, module):
            continue
        past = {
            one
            for held in (read.named, read.by_name, read.handed)
            for one in held[module]
            if _covers("hmz.sdk", one)
            and one not in PUBLIC
            and not _covers("hmz.sdk.families", one)
        }
        for node, _ in _within(ast.parse(source.read_text())):
            (first, *_) = _spelled(node, _package(source))
            if isinstance(node, ast.ImportFrom) and first in PUBLIC:
                seen = True
                past |= {
                    f"{first}.{one.name}"
                    for one in node.names
                    if one.name not in stated[first]
                    and f"{first}.{one.name}" not in PUBLIC
                }
        if past:
            reached[module] = past
    assert seen, f"{client} takes nothing of the SDK, so this checks nothing"
    assert not reached, f"these reach past the SDK's public names: {reached}"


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
    [
        "hmz.flows",
        "hmz.envdrivers",
        "hmz.harnessdrivers",
        "hmz.sdk",
        "hmz.cli",
        "hmz.web",
    ],
)
def test_importing_a_layer_loads_no_other_layer(front: str) -> None:
    """Every cross-layer import is made inside the call that needs it, not at import."""
    loaded = _loaded(f"import {front}")
    assert front in loaded, "the probe imported nothing, so this checks nothing"
    assert loaded <= {"hmz"} | {one for one in loaded if _covers(front, one)}, loaded


def test_reading_a_run_line_loads_neither_the_interface_nor_the_daemon() -> None:
    loaded = _loaded(
        "import contextlib, io",
        "from hmz.cli import main",
        "said = io.StringIO()",
        "with contextlib.redirect_stdout(said), contextlib.suppress(SystemExit):",
        "    main(['run', '--help'])",
        "assert said.getvalue().startswith('usage: hmz run'), said.getvalue()",
    )
    assert "hmz.cli" in loaded
    assert not {one for one in loaded if _covers("hmz.tui", one)}, loaded
    assert not {one for one in loaded if _covers("hmz.daemon", one)}, loaded


def test_what_every_test_shares_takes_of_the_engine_what_a_driver_does() -> None:
    """What needs the inside of the engine is beside the tests of that."""
    support = Path(__file__).resolve().parents[1] / "support"
    held = {
        source.relative_to(support).as_posix(): name
        for source in support.rglob("*.py")
        for node in ast.walk(ast.parse(source.read_text()))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in _named(node, "tests.support")
        if _covers("hmz.harnessdrivers._engine", name)
    }
    assert not held
