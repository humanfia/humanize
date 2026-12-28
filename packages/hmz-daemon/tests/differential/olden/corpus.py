"""Every flow there is in a commit of this repository: packages, samples of the docs, tests' own.

A flow is found by what is written, not by what a page or a test does with it: a directory with an
`hmz.toml`, a fenced block of a page that defines a flow, a string of a Python file that does.
"""

from __future__ import annotations

import ast
import builtins
import dataclasses
import io
import re
import subprocess
import sys
import tarfile
import tomllib
import warnings
from typing import TYPE_CHECKING

from sides import REPO

from .written import SHELF, Written, flows_in, package

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The daemon the Rust one stands in for, and the two releases before it.
COMMITS = {
    "oracle": "3c92922b0f442e8bff804993b42b71fca982f82b",
    "0.5.0b1": "v0.5.0-beta.1",
    "0.4.5": "v0.4.5",
}

#: A page's fenced block: its language, the file it says it is, and its text.
_BLOCK = re.compile(
    r"^([ \t]*)```(\w+)(?: +\[(.+?)\])?[^\n]*\n(.*?)^\1```", re.DOTALL | re.MULTILINE
)

#: What a sample that begins in the middle of a file has above it.
_ABOVE = """\
import asyncio
import json
import os
import pathlib
from pathlib import Path
from typing import *

import pydantic
from pydantic import BaseModel

from hmz.flows import *

"""


#: What a flow that ran at all may import, by the first of its name; the tests' own, `pytest`.
_TAKEN = {*sys.stdlib_module_names, "pydantic", "pytest", "typing_extensions"}


def _public() -> set[str]:
    """What `from hmz.flows import *` gives."""
    said = (REPO / "packages/hmz-flowrt/src/hmz/flows/__init__.py").read_text()
    return set(re.findall(r'"(\w+)"', said.partition("__all__")[2]))


_PUBLIC = _public()


def _tree(commit: str) -> dict[str, str]:
    """Every text of a commit a flow may be in, by its path."""
    kinds = [f":(glob)**/*.{one}" for one in ("py", "md", "toml")]
    ran = subprocess.run(
        ["git", "archive", commit, *kinds], cwd=REPO, check=True, capture_output=True
    )
    with tarfile.open(fileobj=io.BytesIO(ran.stdout)) as held:
        return {
            one.name: file.read().decode()
            for one in held
            if one.isfile() and (file := held.extractfile(one)) is not None
        }


def _defines(source: str) -> bool:
    try:
        return bool(flows_in(source))
    except (SyntaxError, ValueError):
        return False


def _whole(source: str) -> str:
    """A sample with what it takes from `hmz.flows` above it, where it does not say so."""
    return (
        source
        if re.search(r"^(from|import) hmz", source, re.MULTILINE)
        else _ABOVE + source
    )


def _keys(toml: str) -> list[str]:
    return list(tomllib.loads(toml).get("entries", {}))


def _runs(name: str, id_: str, files: dict[str, str]) -> Iterator[Written]:
    """The entry points of a flow, each as something to run."""
    for key in _keys(files[f"{SHELF}/{id_}/hmz.toml"]):
        yield Written(f"{name}:{key}", files, f"@local/{id_}:{key}")


def _page(at: str, text: str) -> Iterator[Written]:
    """The flows a page of the docs shows."""
    named: dict[str, str] = {}
    blocks = []
    for indent, language, path, said in _BLOCK.findall(text):
        body = re.sub(rf"^{indent}", "", said, flags=re.MULTILINE) if indent else said
        if path:
            named[path] = body
        else:
            blocks.append((language, body))
    for path in named:
        if (
            met := re.fullmatch(rf"{re.escape(SHELF)}/([^/]+)/hmz\.toml", path)
        ) is None:
            continue
        yield from _runs(f"{at}#{met[1]}", met[1], named)
    for n, (language, body) in enumerate(blocks):
        if language not in {"python", "py"} or not _defines(body):
            continue
        source = _whole(body)
        functions = {one[1] for one in flows_in(source)}
        for beside, toml in blocks[n + 1 : n + 6]:
            if beside != "toml" or 'type = "flow"' not in toml:
                continue
            said = set(re.findall(r'^function = "__init__:(\w+)"', toml, re.MULTILINE))
            if said and said <= functions:
                id_ = tomllib.loads(toml)["id"]
                yield from _runs(f"{at}#{n}", id_, package(id_, source, toml))
                break
        else:
            yield from _runs(f"{at}#{n}", "sample", package("sample", source))


def _only(tree: ast.Module, body: list[ast.stmt]) -> str:
    """What a module of the tests says that a flow may: `body` below what it takes and declares.

    What stands on anything of the test's own goes, and with it what stands on that.
    """
    imports: list[ast.stmt] = []
    held: list[ast.stmt] = []
    for node in _hoisted(tree.body):
        match node:
            case ast.ImportFrom(module=str(module)):
                kept = module.partition(".")[0] in _TAKEN or module == "hmz.flows"
                if kept or module == "__future__":
                    imports.append(node)
            case ast.Import(names=names):
                if all(one.name.partition(".")[0] in _TAKEN for one in names):
                    imports.append(node)
            case ast.ClassDef() | ast.Assign() | ast.AnnAssign():
                held.append(node)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                held.append(node)
            case _:
                continue
    held = [one for one in held if one not in body] + body
    given = {
        (name.asname or name.name).partition(".")[0]
        for one in imports
        if isinstance(one, ast.Import | ast.ImportFrom)
        for name in one.names
    }
    if "*" in given:
        given |= _PUBLIC
    while True:
        there = (
            {name for one in held for name in _bound(one)} | given | {*dir(builtins)}
        )
        stands = [one for one in held if _needs(one) <= there]
        if len(stands) == len(held):
            return ast.unparse(ast.Module([*imports, *held], []))
        held = stands


def _hoisted(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """The statements of a module, what is only for type checkers among them."""
    for node in body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name):
            yield from node.body
        else:
            yield node


def _bound(node: ast.stmt) -> set[str]:
    """The names a statement of a module gives."""
    if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        return {node.name}
    return {one.id for one in _names(node) if isinstance(one.ctx, ast.Store)}


def _needs(node: ast.stmt) -> set[str]:
    """The names a statement takes from its module, whenever it does."""
    given = {one.id for one in _names(node) if isinstance(one.ctx, ast.Store)}
    unread: set[ast.AST] = set()
    for one in ast.walk(node):
        if isinstance(one, ast.arg):
            given.add(one.arg)
        if isinstance(one, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            given.add(one.name)
        if isinstance(one, ast.Import | ast.ImportFrom):
            given |= {
                (name.asname or name.name).partition(".")[0] for name in one.names
            }
        if isinstance(one, ast.ExceptHandler) and one.name:
            given.add(one.name)
        # What a function is annotated with is never read, but for a flow's own.
        if isinstance(one, ast.arg | ast.AnnAssign) and one.annotation is not None:
            unread |= {*ast.walk(one.annotation)}
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef) and one.returns:
            unread |= {*ast.walk(one.returns)}
    return {one.id for one in _names(node) if one not in unread} - given


def _names(node: ast.AST) -> Iterator[ast.Name]:
    return (one for one in ast.walk(node) if isinstance(one, ast.Name))


def _strings(at: str, text: str) -> Iterator[Written]:
    """The flows a Python file holds as text, defines itself, or defines within a function."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and "flow" in node.value
                and _defines(node.value)
            ):
                made = package("held", _whole(node.value))
                yield from _runs(f"{at}@{node.lineno}", "held", made)
    if "/hmz/flows/" in at:
        return
    if _defines(text):
        yield from _runs(at, "module", package("module", _only(tree, [])))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        body = [
            one
            for one in node.body
            if isinstance(one, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            or (isinstance(one, ast.Assign) and _plain(one.value))
        ]
        if _defines(ast.unparse(ast.Module(list(body), []))):
            source = _only(tree, list(body))
            yield from _runs(f"{at}@{node.name}", "module", package("module", source))


def _plain(node: ast.expr) -> bool:
    """Whether a value is made of nothing of the test's own."""
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError):
        return False
    return True


def _packages(held: dict[str, str]) -> Iterator[Written]:
    """The flows that lie there as directories."""
    for path, toml in held.items():
        if not path.endswith("/hmz.toml") or tomllib.loads(toml).get("type") != "flow":
            continue
        above, id_ = path.removesuffix("hmz.toml"), tomllib.loads(toml)["id"]
        files = {
            f"{SHELF}/{id_}/{one.removeprefix(above)}": text
            for one, text in held.items()
            if one.startswith(above)
        }
        yield from _runs(above.rstrip("/"), id_, files)


def gathered(commits: dict[str, str] | None = None) -> list[Written]:
    """Every flow of those commits, each once however often it is written."""
    seen: dict[str, Written] = {}
    for called, commit in (commits or COMMITS).items():
        held = _tree(commit)
        found = list(_packages(held))
        for path, text in held.items():
            if "flow" in text and path.endswith(".md"):
                found += _page(path, text)
            elif "flow" in text and path.endswith(".py"):
                found += _strings(path, text)
        for one in found:
            name = f"{called}/{one.name}"
            seen.setdefault(one.digest, dataclasses.replace(one, name=name))
    return list(seen.values())


__all__ = ["COMMITS", "gathered"]
