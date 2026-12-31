"""Humanize's own drivers, each a package as anybody else's is.

What a driver from elsewhere is held to -- a directory of an `hmz.toml` and one package of its
own, written against the public APIs of drivers -- holds for each of these, and one copied out of
Humanize is loaded and driven from where it was copied to. REQ-HRNDRV-002, REQ-HRNDRV-008 and
REQ-ENVDRV-008.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

#: Where Humanize ships its own drivers, and what a driver of each type imports of Humanize's.
#: `_shared` is what several of its own share, which no driver from elsewhere may count on; and
#: `hmz.coganchor` is what the env drivers still bring their machines up with.
PLACES = {
    "harness-driver": (
        "hmz.harnessdrivers",
        "hmz.harnessdrivers.engine",
        "hmz.harnessdrivers.profile",
        "hmz.harnessdrivers._shared",
        "hmz.coganchor.types",
    ),
    "env-driver": (
        "hmz.envdrivers",
        "hmz.envdrivers.sharing",
        "hmz.envdrivers._shared",
        "hmz.coganchor",
        "hmz.coganchor.machines",
        "hmz.coganchor.transport",
        "hmz.coganchor.types",
    ),
}

BUILTIN = {
    one.parent.name: (tomllib.loads(one.read_text())["type"], one.parent)
    for one in sorted(Path(__file__).parents[3].glob("*/hmz.toml"))
}

#: The package of every one of them.
OTHERS = "|".join(f"{one}_driver" for one in BUILTIN)

every_driver = pytest.mark.parametrize("name", BUILTIN)


def _inner(root: Path) -> Path:
    """The one package a driver's directory holds, called after its id."""
    said = tomllib.loads((root / "hmz.toml").read_text())
    return root / f"{said['id'].replace('-', '_')}_driver"


def _may(module: str, allowed: tuple[str, ...]) -> bool:
    """Whether a module of Humanize's is one of those, or within a package shared by its own."""
    return module in allowed or any(
        module.startswith(f"{one}.")
        for one in allowed
        if one.endswith(("._shared", ".machines"))
    )


def test_there_are_drivers_to_hold_to_it() -> None:
    assert len(BUILTIN) == 22


@every_driver
def test_its_directory_holds_its_manifest_and_one_package(name: str) -> None:
    _, root = BUILTIN[name]

    held = {one.name for one in root.iterdir() if one.name != "__pycache__"}

    assert held == {"hmz.toml", _inner(root).name}
    assert (_inner(root) / "__init__.py").is_file()


@every_driver
def test_it_imports_what_a_driver_may_and_no_other_driver(name: str) -> None:
    kind, root = BUILTIN[name]
    inner = _inner(root)
    for source in sorted(inner.rglob("*.py")):
        package = ".".join((inner.name, *source.parent.relative_to(inner).parts))
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                named = [one.name for one in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level:
                # Raises for one leading out of the package.
                importlib.util.resolve_name("." * node.level, package)
                continue
            elif isinstance(node, ast.ImportFrom):
                named = [node.module or ""]
                if node.module in ("hmz", "hmz.envdrivers", "hmz.harnessdrivers"):
                    named = [
                        whole
                        if importlib.util.find_spec(whole := f"{node.module}.{one}")
                        else str(node.module)
                        for one in (alias.name for alias in node.names)
                    ]
            else:
                continue
            for one in named:
                where = f"{source.name}:{node.lineno}: {one}"
                assert not one.startswith(inner.name), where
                if one.partition(".")[0] == "hmz":
                    assert _may(one, PLACES[kind]), where


@every_driver
def test_it_names_no_module_of_humanizes_own_drivers(name: str) -> None:
    _, root = BUILTIN[name]

    for source in _inner(root).rglob("*.py"):
        assert not re.search(r"\b(harness|env)drivers\.builtin\b", source.read_text())
        assert not re.search(
            rf"\b(?!{_inner(root).name})({OTHERS})\b", source.read_text()
        )


def _copied(root: Path, to: Path) -> dict[str, Any]:
    """A driver's directory copied, as one from elsewhere is there.

    Its `dependencies` are left out: the Python here has them.
    """
    shutil.copytree(root, to, ignore=shutil.ignore_patterns("__pycache__"))
    text = (to / "hmz.toml").read_text()
    text = re.sub(r"(?ms)^dependencies = \[.*?\]\n", "", text)
    (to / "hmz.toml").write_text(text)
    return tomllib.loads(text)


#: Loads a copied driver as one the user put there, imports every module of its, and says which
#: modules of other drivers were imported on the way.
_LOADS = """
import importlib, json, pkgutil, sys
from pathlib import Path
from hmz.drivers.manifest import read

kind, at = sys.argv[1], Path(sys.argv[2])
said = read(at)
if kind == "harness-driver":
    from hmz.drivers.harnessdriving.finding import Package
    from hmz.drivers.harnessdriving.loaded import loaded
    found = loaded(Package(said.id, "user", at, at, said))
    made = [found.agent, found.config]
else:
    from hmz.drivers.envdriving.finding import Driver
    from hmz.drivers.envdriving.loaded import loaded
    found = loaded(Driver(said.id, "user", at, at, said))
    made = [found if isinstance(found, type) else type(found)]
top = sys.modules[said.driver.module.partition(".")[0]]
for one in pkgutil.walk_packages(top.__path__, f"{top.__name__}."):
    importlib.import_module(one.name)
print(json.dumps({
    "from": top.__file__,
    "made": [one.__module__ for one in made],
    "others": sorted(
        one
        for one in {name.partition(".")[0] for name in sys.modules}
        if one.endswith("_driver") and one != top.__name__
    ),
}))
"""


@every_driver
def test_a_copy_of_it_is_loaded_as_a_driver_from_elsewhere(
    name: str, tmp_path: Path
) -> None:
    kind, root = BUILTIN[name]
    at = tmp_path / "copied"
    said = _copied(root, at)

    ran = subprocess.run(
        [sys.executable, "-Pc", _LOADS, kind, str(at)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert ran.returncode == 0, ran.stderr
    told = json.loads(ran.stdout)
    assert said["driver"]["object"].startswith(f"{_inner(root).name}:")
    assert Path(told["from"]).is_relative_to(at)
    # But where what drives its CLI is an agent several of Humanize's own drivers share.
    assert all(
        one.startswith((_inner(root).name, "hmz.harnessdrivers._shared."))
        or name == "acp"
        for one in told["made"]
    )
    assert told["others"] == []


@every_driver
def test_a_copy_of_it_answers_what_it_is(name: str, tmp_path: Path) -> None:
    kind, root = BUILTIN[name]
    at = tmp_path / "copied"
    said = _copied(root, at)
    plugin = {
        "id": said["id"],
        "root": str(at),
        "format": "0",
        "object": said["driver"]["object"],
    }
    owner = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
    calls: tuple[tuple[str, dict[str, Any]], ...] = (
        ("driver.hello", {"protocol": "1", "owner": owner, "plugin": plugin}),
        ("driver.info", {}),
    )

    answers: list[dict[str, Any]] = []
    with subprocess.Popen(
        [sys.executable, "-EPm", "hmz.drivers"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as host:
        assert host.stdin is not None
        assert host.stdout is not None
        for n, (method, params) in enumerate(calls):
            line = {"jsonrpc": "2.0", "id": n, "method": method, "params": params}
            host.stdin.write(f"{json.dumps(line)}\n")
            host.stdin.flush()
            answers.append(json.loads(host.stdout.readline()))
        host.stdin.close()

    assert "error" not in answers[1], answers[1]
    if kind == "harness-driver":
        assert answers[1]["result"]["profile"]["name"] == said["id"]
