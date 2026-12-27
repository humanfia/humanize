"""A program that writes `settings.toml` while another does: `protocol/cli` and `protocol/sdk`.

What the terminal interface does is in `test_tui_daemons.py`, and the daemon in its own suite.
"""

from __future__ import annotations

import ast
import importlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.core.constants import read
from tests.support.core.machine import Machine
from tests.support.core.variables import ROOT, built, sources
from tests.support.kept_lock import PATIENCE, Writer

#: What keeps the daemon `box`, by the unit it is of.
KEEPS = {
    "cli": ["-m", "hmz", "remote", "add", "box", "ssh://box"],
    "sdk": [
        "-c",
        "from hmz.sdk import Hmz; Hmz().daemons.write('box', {'routes': ['ssh://box']})",
    ],
}
#: The sources that hold the path of `settings.toml`, and what each does with it. What writes it
#: takes `.settings.toml.lock` first; one that is new here is to be tried with a `Writer` too.
HOLD = {
    **{
        f"packages/hmz-{package}/src/hmz/{name}/_internal/settings.py": (
            "writes in `changes`, under the lock"
        )
        for package, name in (
            ("cli", "cli"),
            ("coganchor", "coganchor"),
            ("drivers", "drivers"),
            ("sdk-python", "sdk"),
            ("tui", "tui"),
            ("web", "web"),
        )
    },
    "packages/hmz-cli/src/hmz/cli/_internal/migration/__init__.py": (
        "puts converted settings in place, under the lock: `test_core_migration.py`"
    ),
    "packages/hmz-cli/src/hmz/cli/doctor.py": "names it in what it says",
    **dict.fromkeys(
        (
            "packages/hmz-coganchor/src/hmz/coganchor/agents/acp.py",
            "packages/hmz-coganchor/src/hmz/coganchor/machines/store.py",
        ),
        "names it in what it says",
    ),
    "packages/hmz-coganchor/src/hmz/coganchor/backends.py": "looks whether it changed",
    "packages/hmz-connector/src/paths.rs": "reads it",
    "packages/hmz-daemon/src/places.rs": "writes by `update_settings`, under the lock",
    "packages/hmz-daemon/src/store/migration/plan.rs": "looks for what is to be migrated",
}
#: What puts a file there in Rust, given the path of the settings.
_WRITTEN = re.compile(
    r"\b(?:atomic_write|write|rename|copy|hard_link|create|remove_file)"
    r"\([^;{]*\bsettings_(?:toml|path)\(\)"
)
KEPT = [{"name": "box", "routes": ["ssh://box"]}]


def _kept(machine: Machine, unit: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, *KEEPS[unit]],
        env=machine.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        umask=0o022,
    )


def _ends(process: subprocess.Popen[str]) -> None:
    try:
        _, said = process.communicate(timeout=PATIENCE)
    finally:
        process.kill()
        process.wait()
    assert process.returncode == 0, said


@pytest.mark.parametrize(
    "unit",
    [
        pytest.param("cli", id="REQ-CLI-015"),
        pytest.param("sdk", id="REQ-SDK-009"),
    ],
)
def test_two_programs_that_write_the_settings_at_once_both_do(
    unit: str, tmp_path: Path
) -> None:
    """REQ-CLI-015, REQ-SDK-009: neither writes back what it read before the other wrote."""
    machine = Machine(tmp_path / "home")
    kept = Path(machine.env["XDG_CONFIG_HOME"]) / "hmz"
    with Writer(kept) as writer:
        process = _kept(machine, unit)
        try:
            writer.writes(process.pid, lambda: process.poll() is None)
        finally:
            _ends(process)
    held = tomllib.loads(writer.path.read_text())
    assert (held["details"], held["daemons"]) == (True, KEPT)


@pytest.mark.parametrize(
    "unit",
    [
        pytest.param("cli", id="REQ-CLI-015"),
        pytest.param("sdk", id="REQ-SDK-009"),
    ],
)
def test_the_first_write_of_the_settings_leaves_them_and_their_lock(
    unit: str, tmp_path: Path
) -> None:
    """REQ-CLI-015, REQ-SDK-009: each for this user alone, the lock empty, and nothing else."""
    machine = Machine(tmp_path / "home")
    kept = Path(machine.env["XDG_CONFIG_HOME"]) / "hmz"
    assert not kept.exists()
    _ends(_kept(machine, unit))
    left = {one.name: one.stat() for one in kept.iterdir()}
    assert {name: oct(one.st_mode & 0o7777) for name, one in left.items()} == {
        "settings.toml": "0o600",
        ".settings.toml.lock": "0o600",
    }
    assert left[".settings.toml.lock"].st_size == 0
    assert tomllib.loads((kept / "settings.toml").read_text())["daemons"] == KEPT


@pytest.mark.parametrize("unit", ["cli", "sdk", "tui"])
def test_a_writer_that_has_stopped_is_waited_for_no_longer_than_30_seconds(
    unit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-015, REQ-SDK-009, REQ-TUI-005: by a clock that goes on as it is slept by."""
    settings: Any = importlib.import_module(f"hmz.{unit}._internal.settings")
    slept: list[float] = []
    clock = SimpleNamespace(monotonic=lambda: sum(slept), sleep=slept.append)
    monkeypatch.setattr(settings, "time", clock)
    registry: Any = importlib.import_module(f"hmz.{unit}._internal.reach.daemons")
    with Writer(settings.where().parent):
        registry.Daemons().write("box", {"routes": ["ssh://box"]})
        assert 29 < sum(slept) <= 30.1
    assert registry.Daemons().find("box") == KEPT[0]


def _holds(path: Path) -> bool:
    """Whether a source makes the path of the settings, or asks the module that does for it."""
    if path.suffix == ".rs":
        return '"settings.toml"' in built(path.read_text())[0]
    if path.suffix != ".py":
        return False
    text = path.read_text()
    if "settings.toml" not in text and "settings.where" not in text:
        return False
    return any(
        (isinstance(node, ast.Constant) and node.value == "settings.toml")
        or (isinstance(node, ast.Attribute) and ast.unparse(node) == "settings.where")
        for node in read(path).nodes
    )


def test_each_program_that_holds_the_path_of_the_settings_is_known() -> None:
    packages = [one.parent.name for one in ROOT.glob("packages/*/src")]
    held = {
        path.relative_to(ROOT).as_posix(): path
        for package in packages
        for path in sources(package)
        if _holds(path)
    }
    assert {*held} == {*HOLD}
    for at, does in HOLD.items():
        if at.endswith(".py"):
            takes = any(
                isinstance(node, ast.With)
                and any(
                    ast.unparse(one.context_expr).startswith("locked(")
                    for one in node.items
                )
                for node in read(held[at]).nodes
            )
            assert takes == ("under the lock" in does), at


def test_no_rust_source_writes_the_settings_but_by_the_one_that_takes_their_lock() -> (
    None
):
    assert _WRITTEN.search("std::fs::write(\n    places.settings_toml(), said)")
    assert not _WRITTEN.search("update_settings(&places.settings_toml(), does)")
    for package in ("hmz-coganchor", "hmz-connector", "hmz-daemon"):
        for path in sources(package):
            if path.suffix == ".rs":
                assert not _WRITTEN.search(built(path.read_text())[0]), path
