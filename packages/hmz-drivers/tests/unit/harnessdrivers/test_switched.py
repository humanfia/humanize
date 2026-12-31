"""What a driver that has its owner start its CLI asks nothing of any more.

Its programs, their homes and the files of the machine of the work are the owner's
(`_agent.runs`, `work_file`, `_edits`, `_starts`): what the engine kept of them for the drivers that
do it themselves goes with the last of those, so none that went over may take it up again.
"""

from __future__ import annotations

import ast
import tomllib
from typing import TYPE_CHECKING

import pytest

from hmz.drivers.harnessdriving import switch
from hmz.harnessdrivers import engine

from ...support.harness_owner import BUILTIN, OWNED

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: What the engine offers a driver that starts its CLI itself, and one that does not may not name.
OLD = frozenset(
    {
        "AnchorConfig",
        "AnchoredConfig",
        "Fence",
        "Home",
        "Virtual",
        "anchored",
        "copied",
        "elsewhere",
        "fetched",
        "inside",
        "merged",
        "merger",
        "natives",
        "open_everywhere",
        "providers",
        "runs_elsewhere",
        "spawnable",
        "supervises",
        "unlinked",
    }
)
#: What starts, looks for or ends a program without the owner, by the module it is of.
OWN = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output"},
    "os": {"kill", "killpg", "fork", "posix_spawn", "execv", "execve", "system"},
    "tempfile": {"mkdtemp", "TemporaryDirectory"},
}


def _says(package: Path) -> bool:
    said = tomllib.loads((package / "hmz.toml").read_text(encoding="utf-8"))
    return switch.says(package, said["driver"]["object"])


def _taken(tree: ast.Module) -> Iterator[tuple[str, str]]:
    """Each `(module, name)` a module takes of another, by import or as an attribute."""
    known: dict[str, str] = {}
    for one in ast.walk(tree):
        if isinstance(one, ast.ImportFrom):
            for name in one.names:
                yield one.module or "", name.name
                known[name.asname or name.name] = f"{one.module}.{name.name}"
        elif isinstance(one, ast.Import):
            for name in one.names:
                yield name.name, ""
                known[name.asname or name.name] = name.name
    # A type of a process is no process: of those modules, what is called.
    called = {id(one.func) for one in ast.walk(tree) if isinstance(one, ast.Call)}
    for one in ast.walk(tree):
        if isinstance(one, ast.Attribute) and isinstance(one.value, ast.Name):
            module = known.get(one.value.id, "")
            if module not in OWN or id(one) in called:
                yield module, one.attr


def _sources(package: str) -> list[Path]:
    return sorted((BUILTIN / package).rglob("*.py"))


def test_those_that_went_over_are_those_that_say_so() -> None:
    packages = (one.parent for one in BUILTIN.glob("*/hmz.toml"))
    assert {one.name for one in packages if _says(one)} == OWNED


@pytest.mark.parametrize("package", sorted(OWNED))
def test_a_driver_that_went_over_names_nothing_of_the_old_way(package: str) -> None:
    offered = engine.__name__
    wrong = [
        f"{source.name}: {module} {name}"
        for source in _sources(package)
        for module, name in _taken(ast.parse(source.read_text(encoding="utf-8")))
        if module.startswith(("hmz.coganchor", "psutil"))
        or (module == "hmz" and name == "coganchor")
        or (module == offered and name in OLD)
        or name in OWN.get(module, ())
    ]
    assert not wrong
    named = [
        source.name
        for source in _sources(package)
        if "hmz.coganchor" in source.read_text(encoding="utf-8")
    ]
    assert not named, "said of in a comment or a docstring"
