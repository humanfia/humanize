"""What a name in Python source may say, where the source says it: the text a key is spelled by.

A name is followed to what it is bound to: a constant of its function or its module, or of the
module of `hmz` it is imported from; and each item of a tuple, a list or a dictionary written out
that a loop goes over. What is handed in, or made as it runs, is not told.
"""

from __future__ import annotations

import ast
import itertools
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

_SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
#: What makes the same items of those it is given, and what those of a dictionary are.
_KEEPS = {"tuple", "list", "set", "frozenset", "sorted", "reversed"}
_VIEWS = {"keys", "values", "items"}


class Untold(Exception):  # noqa: N818 -- what a source does not say, and no error of it
    """The source does not say what this is."""


#: An expression, and the module it is in.
type Bound = tuple[Source, ast.expr]


@cache
def _modules() -> dict[str, Path]:
    """Each module of the repository's packages, by its name."""
    found: dict[str, Path] = {}
    # The drivers', and what they share, are each in a directory of their own.
    drivers = ROOT / "packages/hmz-drivers"
    own = [one.parent for one in drivers.glob("*/hmz.toml")]
    for root in [*ROOT.glob("packages/*/src"), drivers / "_kit", *own]:
        for path in root.rglob("*.py"):
            parts = path.relative_to(root).with_suffix("").parts
            found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return found


@cache
def read(path: Path) -> Source:
    return Source(path.read_text(), path)


class Source:
    """One module, and what its names are bound to."""

    def __init__(self, text: str, path: Path | None = None) -> None:
        self.tree = ast.parse(text)
        self.nodes = [*ast.walk(self.tree)]
        self._path = path
        self._parent = {
            child: node for node in self.nodes for child in ast.iter_child_nodes(node)
        }
        self._stored: dict[ast.AST, set[str]] = {}
        for node in self.nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self._stored.setdefault(self.within(node)[0], set()).add(node.id)

    def says(self, node: ast.expr) -> set[str]:
        """Every text an expression may be.

        Raises:
          Untold: If the source does not say.
        """
        match node:
            case ast.Constant(value=str() as said):
                return {said}
            case ast.IfExp(body=one, orelse=other):
                return self.says(one) | self.says(other)
            case ast.JoinedStr(values=parts):
                told = [
                    self.says(one.value if isinstance(one, ast.FormattedValue) else one)
                    for one in parts
                ]
                return {"".join(one) for one in itertools.product(*told)}
            case ast.Name():
                return {
                    said
                    for source, one in self._bound(node)
                    for said in source.says(one)
                }
            case _:
                raise Untold

    def items(self, node: ast.expr) -> list[Bound]:
        """What a loop over an expression goes over."""
        match node:
            case ast.Tuple(elts=held) | ast.List(elts=held) | ast.Set(elts=held):
                found: list[Bound] = []
                for one in held:
                    if isinstance(one, ast.Starred):
                        found += self.items(one.value)
                    else:
                        found.append((self, one))
                return found
            case ast.Dict(keys=keys, values=values):
                found = []
                for key, value in zip(keys, values, strict=True):
                    found += self.items(value) if key is None else [(self, key)]
                return found
            case ast.BinOp(left=left, op=ast.Add() | ast.BitOr(), right=right):
                return self.items(left) + self.items(right)
            case (
                ast.ListComp(elt=one)
                | ast.SetComp(elt=one)
                | ast.GeneratorExp(elt=one)
                | ast.DictComp(key=one)
            ):
                return [(self, one)]
            case ast.Call(func=ast.Name(id=name), args=[of, *_]) if name in _KEEPS:
                return self.items(of)
            case ast.Call(func=ast.Attribute(value=of, attr=view)) if view in _VIEWS:
                return [
                    (source, one)
                    for source, held in self.dictionaries(of)
                    for one in _viewed(held, view)
                ]
            case ast.Name():
                return [
                    item
                    for source, one in self._bound(node)
                    for item in source.items(one)
                ]
            case ast.Call(func=ast.Name(id=name)):
                return [item for one in self._given(name) for item in self.items(one)]
            case _:
                raise Untold

    def _given(self, name: str) -> list[ast.expr]:
        """What a function of this module gives back, by its name."""
        for node in self.tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return [
                    one.value
                    for one in self._within(node)
                    if isinstance(one, ast.Return) and one.value is not None
                ]
        raise Untold

    def dictionaries(self, node: ast.expr) -> list[tuple[Source, ast.Dict]]:
        if isinstance(node, ast.Dict) and None not in node.keys:
            return [(self, node)]
        if isinstance(node, ast.Name):
            return [
                item
                for source, one in self._bound(node)
                for item in source.dictionaries(one)
            ]
        raise Untold

    def within(self, node: ast.AST) -> list[ast.AST]:
        """The functions, classes and the module a node is in, the innermost first."""
        found: list[ast.AST] = []
        at: ast.AST | None = node
        while (at := self._parent.get(at)) is not None:
            if isinstance(at, _SCOPES):
                found.append(at)
        return found

    def parent(self, node: ast.AST) -> ast.AST | None:
        return self._parent.get(node)

    def stores(self, scope: ast.AST, name: str) -> bool:
        """Whether a function or a module sets a name itself."""
        return name in self._stored.get(scope, ())

    def _bound(self, name: ast.Name) -> list[Bound]:
        """What a name is bound to where it is used, in the innermost place that binds it."""
        at: ast.AST | None = name
        while (at := self._parent.get(at)) is not None:
            if isinstance(at, _COMPREHENSIONS):
                for one in at.generators:
                    if (path := _path(one.target, name.id)) is not None:
                        return self._each(one.iter, path)
            elif isinstance(at, _SCOPES) and (found := self.binds(at, name.id)):
                return found
        raise Untold

    def binds(self, scope: ast.AST, name: str) -> list[Bound]:
        """What a function or a module binds a name to, wherever in it."""
        if name in taken_in(scope):
            raise Untold
        found: list[Bound] = []
        for node in self._within(scope):
            match node:
                case ast.Assign(targets=targets, value=value):
                    for target in targets:
                        if (path := _path(target, name)) is not None:
                            found += _taken(self, value, path)
                case ast.AnnAssign(target=ast.Name(id=one), value=value) if one == name:
                    if value is not None:
                        found.append((self, value))
                case ast.NamedExpr(target=ast.Name(id=one), value=value) if one == name:
                    found.append((self, value))
                case ast.For(target=target, iter=iterated):
                    if (path := _path(target, name)) is not None:
                        found += self._each(iterated, path)
                case ast.ImportFrom(module=module, names=names, level=level):
                    for one in names:
                        if (one.asname or one.name) == name:
                            found += _imported(self._named(module, level), one.name)
                case ast.AugAssign(target=ast.Name(id=one)) if one == name:
                    raise Untold
                case _:
                    pass
        return found

    def _named(self, module: str | None, level: int) -> str:
        """The whole name of a module imported here, by how many packages up it is."""
        if not level:
            return module or ""
        path = self._path
        mine = next((name for name, at in _modules().items() if at == path), None)
        if path is None or mine is None:
            raise Untold
        up = level - 1 if path.name == "__init__.py" else level
        parts = mine.split(".")
        return ".".join([*parts[: len(parts) - up], *([module] if module else [])])

    def _each(self, iterated: ast.expr, path: tuple[int, ...]) -> list[Bound]:
        return [
            taken
            for source, one in self.items(iterated)
            for taken in _taken(source, one, path)
        ]

    def _within(self, scope: ast.AST) -> list[ast.AST]:
        """The nodes of a scope, without those of the scopes in it."""
        found: list[ast.AST] = []
        left = [*ast.iter_child_nodes(scope)]
        while left:
            one = left.pop()
            found.append(one)
            if not isinstance(one, (*_SCOPES, *_COMPREHENSIONS)):
                left += ast.iter_child_nodes(one)
        return found


def taken_in(scope: ast.AST) -> dict[str, ast.arg]:
    """What a function takes, by name; nothing for what is no function."""
    if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return {}
    given = scope.args
    taken = [*given.posonlyargs, *given.args, *given.kwonlyargs]
    return {one.arg: one for one in (*taken, given.vararg, given.kwarg) if one}


def _viewed(held: ast.Dict, view: str) -> list[ast.expr]:
    keys = [one for one in held.keys if one is not None]
    if view == "keys":
        return keys
    if view == "values":
        return held.values
    pairs = zip(keys, held.values, strict=True)
    return [ast.Tuple([key, value], ast.Load()) for key, value in pairs]


def _path(target: ast.expr, name: str) -> tuple[int, ...] | None:
    """Where in what is bound to a target a name of it is: () for all of it."""
    if isinstance(target, ast.Name):
        return () if target.id == name else None
    if isinstance(target, (ast.Tuple, ast.List)):
        for at, one in enumerate(target.elts):
            if isinstance(one, ast.Starred):
                break
            if (path := _path(one, name)) is not None:
                return (at, *path)
        if any(
            isinstance(one, ast.Name) and one.id == name for one in ast.walk(target)
        ):
            raise Untold
    return None


def _taken_from_dictionary(held: ast.Subscript, source: Source) -> list[Bound]:
    """Every value of a dictionary, which of them a key says being told by no source."""
    return [
        (of, value)
        for of, one in source.dictionaries(held.value)
        for value in one.values
    ]


def _taken(source: Source, value: ast.expr, path: tuple[int, ...]) -> list[Bound]:
    """What is at a place in a tuple, and in those within it."""
    if isinstance(value, ast.Subscript):
        return [
            one
            for of, held in _taken_from_dictionary(value, source)
            for one in _taken(of, held, path)
        ]
    for at in path:
        if not isinstance(value, (ast.Tuple, ast.List)) or len(value.elts) <= at:
            raise Untold
        value = value.elts[at]
    return [(source, value)]


def _imported(module: str, name: str) -> list[Bound]:
    if (path := _modules().get(module)) is None:
        raise Untold
    source = read(path)
    if not (found := source.binds(source.tree, name)):
        raise Untold
    return found
