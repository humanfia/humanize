"""What no driver of Humanize's own may do: start, look for or end a program by itself.

Its programs, their homes and the files of the machine of the work are its owner's (`_agent.runs`,
`work_file`, `_edits`, `_starts`), which the engine asks. So a driver, and a module it shares with
others, takes up nothing of Python's that starts one, and the engine only by what
:mod:`hmz.harnessdrivers.engine` offers of it: not the fence of an agent nor the judge of a
path, which are the engine's to use.
"""

from __future__ import annotations

import ast
import textwrap
import tomllib
from typing import TYPE_CHECKING

import pytest

from ...support.harness_owner import BUILTIN

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: What starts, looks for or ends a program without the owner, by the module it is of: each name,
#: or what each begins with.
OWN = {
    "asyncio": ("create_subprocess_",),
    "asyncio.subprocess": ("create_subprocess_",),
    "os": ("exec", "fork", "kill", "popen", "posix_spawn", "spawn", "system"),
    "pty": ("fork", "spawn"),
    "subprocess": (
        "Popen",
        "call",
        "check_call",
        "check_output",
        "getoutput",
        "getstatusoutput",
        "run",
    ),
    "tempfile": ("TemporaryDirectory", "mkdtemp"),
}
#: The engine, and the modules that drivers share: some of them are of the engine, which those use.
ENGINE = "hmz.harnessdrivers._engine"
SHARED = "hmz.harnessdrivers._shared"
OF_ENGINE = frozenset({"placed", "ways", "hooks", "host"})
#: What is under the engine, of which a shared module takes only what an account or a model is.
UNDER = "hmz.drivers._internal"
MODEL = f"{UNDER}.model"
#: What of that the modules of `OF_ENGINE` take, and hand nobody on.
KEPT = frozenset({"Fence", "copied", "natives", "unlinked"})
_SHARED = BUILTIN / "_kit" / "hmz" / "harnessdrivers" / "_shared"


def _harnesses() -> list[str]:
    """The packages of Humanize's own harness drivers, which the env drivers are beside."""
    manifests = {
        one.parent.name: tomllib.loads(one.read_text(encoding="utf-8"))
        for one in BUILTIN.glob("*/hmz.toml")
    }
    return sorted(
        name for name, one in manifests.items() if one["type"] == "harness-driver"
    )


def _within(module: str | None, level: int, package: str) -> str:
    """The module that an import names, the relative ones of a module in `package`."""
    if not level:
        return module or ""
    parts = package.split(".")
    return ".".join([*parts[: len(parts) - level + 1], *([module] if module else [])])


def _taken(tree: ast.Module, package: str = "") -> Iterator[tuple[str, str]]:
    """Each `(module, name)` a module takes of another, by import or as an attribute."""
    known: dict[str, str] = {}
    for one in ast.walk(tree):
        if isinstance(one, ast.ImportFrom):
            module = _within(one.module, one.level, package)
            for name in one.names:
                yield module, name.name
                known[name.asname or name.name] = f"{module}.{name.name}"
        elif isinstance(one, ast.Import):
            for name in one.names:
                yield name.name, ""
                first = name.name.partition(".")[0]
                known[name.asname or first] = name.name if name.asname else first

    def named(one: ast.expr) -> str:
        if isinstance(one, ast.Name):
            return known.get(one.id, "")
        if isinstance(one, ast.Attribute) and (of := named(one.value)):
            return f"{of}.{one.attr}"
        return ""

    typed = _typed(tree)
    for one in ast.walk(tree):
        # A type of a process is no process.
        if not isinstance(one, ast.Attribute) or id(one) in typed:
            continue
        if module := named(one.value):
            yield module, one.attr


def _typed(tree: ast.Module) -> set[int]:
    """What a module says only of the types of its values, by the identity of each node."""
    said: list[ast.expr | None] = []
    for one in ast.walk(tree):
        if isinstance(one, ast.AnnAssign | ast.arg):
            said.append(one.annotation)
        elif isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            said.append(one.returns)
        elif isinstance(one, ast.TypeAlias):
            said.append(one.value)
    return {id(one) for each in said if each is not None for one in ast.walk(each)}


def _wrong(said: str, package: str = "") -> list[str]:
    """What a module of a driver, or for `package` one of that shared package, may not take."""

    def is_inside(module: str, name: str) -> bool:
        path = f"{module}.{name}."
        if path.startswith(f"{UNDER}."):
            return not path.startswith(f"{MODEL}.")
        if name in KEPT and module.startswith(("hmz.harnessdrivers.engine", SHARED)):
            return True
        return path.startswith((f"{ENGINE}.", "psutil."))

    return [
        f"{module} {name}"
        for module, name in _taken(ast.parse(said), package)
        if is_inside(module, name)
        or (module in OWN and (name == "*" or name.startswith(OWN[module])))
    ]


def _package(source: Path) -> str:
    """The package that a shared module is in, by its dotted name."""
    return ".".join([SHARED, *source.relative_to(_SHARED).parent.parts])


def _shares(package: str) -> set[str]:
    """What a driver's package takes of the modules drivers share, by itself or through those."""
    found: set[str] = set()
    ahead = [(source, "") for source in _sources(package)]
    while ahead:
        source, of = ahead.pop()
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for module, name in _taken(tree, of):
            path = f"{module}.{name}"
            if not path.startswith(f"{SHARED}."):
                continue
            one = path.removeprefix(f"{SHARED}.").partition(".")[0]
            if one and one not in OF_ENGINE | found:
                found.add(one)
                ahead += [(each, _package(each)) for each in _shared(one)]
    return found


def _shared(one: str) -> list[Path]:
    """The sources of one shared module, or of all of a shared package."""
    at = _SHARED / one
    return sorted(at.rglob("*.py")) if at.is_dir() else [at.with_suffix(".py")]


def _sources(package: str) -> list[Path]:
    return sorted((BUILTIN / package).rglob("*.py"))


@pytest.mark.parametrize("package", _harnesses())
def test_a_driver_names_nothing_that_starts_its_cli_itself(package: str) -> None:
    sources = [(one, "") for one in _sources(package)]
    for shared in sorted(_shares(package)):
        sources += [(one, _package(one)) for one in _shared(shared)]
    wrong = [
        f"{source.name}: {one}"
        for source, of in sources
        for one in _wrong(source.read_text(encoding="utf-8"), of)
    ]
    assert not wrong
    named = [
        source.name
        for source in _sources(package)
        if ENGINE in source.read_text(encoding="utf-8")
    ]
    assert not named, "said of in a comment or a docstring"


@pytest.mark.parametrize(
    "said",
    [
        "import os\nos.execvpe('claude', [], {})",
        "import os\nos.spawnlp(os.P_WAIT, 'claude')",
        "import os\nos.posix_spawnp('claude', [], {})",
        "import os as system\nsystem.popen('claude')",
        "from os import forkpty",
        "from os import *",
        "import pty\npty.spawn('claude')",
        "import asyncio\nasyncio.create_subprocess_exec('claude')",
        "import asyncio.subprocess\nasyncio.subprocess.create_subprocess_shell('claude')",
        "from asyncio import create_subprocess_shell",
        "from asyncio import subprocess\nsubprocess.create_subprocess_exec('claude')",
        "import subprocess\nsubprocess.getoutput('claude')",
        "import subprocess\nsubprocess.getstatusoutput('claude')",
        "import subprocess\nhanded(subprocess.Popen)",
        "import subprocess\nstarts = subprocess.Popen",
        "import psutil",
        "from hmz.harnessdrivers import _engine",
        "from hmz.harnessdrivers._engine import providers",
        "import hmz.harnessdrivers._engine.providers",
        "from hmz.drivers._internal import fence",
        "from hmz.drivers._internal.fence import Fence",
        "from hmz.drivers._internal.beneath import unlinked",
        "from hmz.harnessdrivers._shared.placed import unlinked",
        "from hmz.harnessdrivers.engine import natives",
    ],
)
def test_each_way_around_the_owner_is_seen(said: str) -> None:
    assert _wrong(said)
    assert _wrong(said, f"{SHARED}.pi")


def test_the_type_of_a_process_is_none() -> None:
    assert not _wrong(
        textwrap.dedent(
            """
            import subprocess
            type Started = subprocess.Popen[bytes]
            proc: subprocess.Popen[str] | None = None
            def ends(one: subprocess.Popen[str]) -> subprocess.Popen[str]:
                raise subprocess.TimeoutExpired("claude", 1)
            """
        )
    )


@pytest.mark.parametrize(
    ("package", "shares"),
    [
        ("claude", {"clouds", "apart"}),
        ("mimo", {"clouds", "opencode"}),
        ("omp", {"clouds", "pi", "apart"}),
        ("opencode", {"clouds", "opencode"}),
        ("pi", {"clouds", "pi"}),
        ("qwen", {"apart"}),
        ("grok", {"grokbuild", "apart"}),
    ],
)
def test_what_a_driver_shares_with_others_is_looked_at_with_it(
    package: str, shares: set[str]
) -> None:
    assert _shares(package) == shares
