"""A program that writes `settings.toml` while another does: `protocol/cli` and `protocol/sdk`.

What the terminal interface does is in `test_tui_daemons.py`, and the daemon in its own suite.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.core.machine import Machine
from tests.support.kept_lock import PATIENCE, Writer

#: What keeps the daemon `box`, by the unit it is of.
KEEPS = {
    "cli": ["-m", "hmz", "remote", "add", "box", "ssh://box"],
    "sdk": [
        "-c",
        "from hmz.sdk import Hmz; Hmz().daemons.write('box', {'routes': ['ssh://box']})",
    ],
}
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
