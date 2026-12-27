"""What a flow to be played is: its files, how `hmz run` names it, and what it is given."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, replace

#: Where the flows of a project are.
SHELF = ".hmz/flows"

#: The seconds the budget of a flow gives it where nothing else is asked for.
DURATION = 60


@dataclass(frozen=True)
class Written:
    """One flow, or a package of several, and the entry point of it that is run.

    Attributes:
      name: What it is told of by.
      files: What the project holds, by path.
      flow: What `-f` names.
      task: What it is to do.
      given: Everything else its line says; None where the roles it declares decide.
      holds: Whether it comes to a moment where it waits to be killed, and is resumed after.
      duration: How many seconds its budget gives it.
    """

    name: str
    files: dict[str, str]
    flow: str
    task: str = "Add a discount code"
    given: tuple[str, ...] | None = None
    holds: bool = False
    duration: int = DURATION

    def lasting(self, duration: int) -> Written:
        """The same with a budget of so many seconds, on a machine that may be busy."""
        old, new = f"budget.duration={DURATION}", f"budget.duration={duration}"
        given = self.given and tuple(one.replace(old, new, 1) for one in self.given)
        return replace(self, given=given, duration=duration)

    @property
    def digest(self) -> str:
        said = json.dumps([self.flow, sorted(self.files.items())])
        return hashlib.sha256(said.encode()).hexdigest()[:12]


def flows_in(source: str) -> list[tuple[str, str, str, bool]]:
    """Each flow a module defines: its name, its function, its first line, whether it is hidden."""
    found = []
    for node in ast.parse(source).body:
        if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            called = decorator.func if isinstance(decorator, ast.Call) else decorator
            if ast.unparse(called).rpartition(".")[2] != "flow":
                continue
            said = {
                one.arg: one.value.value
                for one in getattr(decorator, "keywords", [])
                if isinstance(one.value, ast.Constant)
            }
            line = (ast.get_docstring(node) or "").strip().partition("\n")[0]
            found.append(
                (
                    str(said.get("name") or node.name),
                    node.name,
                    line,
                    bool(said.get("hidden")),
                )
            )
    return found


def manifest(id_: str, source: str) -> str:
    """The `hmz.toml` of a flow of one module, an entry point for each flow of it."""
    said = f'format = "0"\ntype = "flow"\nid = "{id_}"\nname = "{id_}"\n'
    for key, function, line, _ in flows_in(source):
        said += f'\n[entries."{key}"]\nfunction = "__init__:{function}"\n'
        said += f"description = {json.dumps(line)}\n" if line else ""
    return said


def package(id_: str, source: str, toml: str = "") -> dict[str, str]:
    """The files of a flow of one module, in a project."""
    at = f"{SHELF}/{id_}"
    return {
        f"{at}/__init__.py": source,
        f"{at}/hmz.toml": toml or manifest(id_, source),
    }
