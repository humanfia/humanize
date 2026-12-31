"""Where the CLI looks for the daemon's unit, with no daemon."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli._internal import where

if TYPE_CHECKING:
    from collections.abc import Callable

# ----------------------------------------------------------- where systemd looks for a unit


@pytest.fixture
def shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str | None], list[list[str]]]:
    """Has the user's systemd manager show an environment, or answer that it cannot."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    # The shell's own is not where systemd looks.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))

    def shows(said: str | None) -> list[list[str]]:
        asked: list[list[str]] = []

        def run(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            asked.append(step)
            if said is None:
                return subprocess.CompletedProcess(step, 1, "", "Failed to connect\n")
            return subprocess.CompletedProcess(step, 0, said, "")

        monkeypatch.setattr(subprocess, "run", run)
        return asked

    return shows


def test_a_unit_is_looked_for_where_the_users_manager_has_its_configuration(
    tmp_path: Path, shown: Callable[[str | None], list[list[str]]]
) -> None:
    asked = shown(f"HOME={tmp_path}\nXDG_CONFIG_HOME={tmp_path / 'cfg'}\n")

    assert where.configured() == tmp_path / "cfg"
    assert asked == [["systemctl", "--user", "show-environment"]]


@pytest.mark.parametrize(
    "said",
    [None, "LANG=C.UTF-8\n", "XDG_CONFIG_HOME=cfg\n"],
    ids=["unasked", "unset", "relative"],
)
def test_a_unit_is_in_dot_config_where_the_manager_names_no_absolute_directory(
    tmp_path: Path,
    shown: Callable[[str | None], list[list[str]]],
    said: str | None,
) -> None:
    shown(said)

    assert where.configured() == tmp_path / ".config"


def test_a_unit_is_in_dot_config_where_there_is_no_systemctl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(step[0])

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    monkeypatch.setattr(subprocess, "run", missing)

    assert where.configured() == tmp_path / ".config"
