"""Where `hmz service` finds the systemd unit: under the configuration of the user's manager."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from hmz.cli._internal import where


def test_the_unit_is_in_the_user_directory_of_a_systemd_configuration(
    tmp_path: Path,
) -> None:
    assert where.unit_path(tmp_path) == tmp_path / "systemd/user/hmz-daemon.service"
    assert where.unit_path(tmp_path).name == where.UNIT


def _manager(monkeypatch: pytest.MonkeyPatch, shows: str | None) -> list[list[str]]:
    """`systemctl --user show-environment` answering `shows`, or failing where it is None."""
    asked: list[list[str]] = []

    def run(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        asked.append(step)
        if shows is None:
            return subprocess.CompletedProcess(step, 1, "", "Failed to connect\n")
        return subprocess.CompletedProcess(step, 0, shows, "")

    monkeypatch.setattr(subprocess, "run", run)
    return asked


def test_configured_is_the_xdg_config_home_the_user_s_manager_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The shell's own is not where systemd looks.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    asked = _manager(
        monkeypatch, f"HOME={tmp_path}\nXDG_CONFIG_HOME={tmp_path / 'cfg'}\n"
    )

    assert where.configured() == tmp_path / "cfg"
    assert asked == [["systemctl", "--user", "show-environment"]]


@pytest.mark.parametrize(
    "shows",
    [None, "LANG=C.UTF-8\n", "XDG_CONFIG_HOME=cfg\n"],
    ids=["unasked", "unset", "relative"],
)
def test_configured_is_dot_config_where_the_manager_has_no_absolute_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shows: str | None
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    _manager(monkeypatch, shows)

    assert where.configured() == tmp_path / ".config"


def test_configured_is_dot_config_where_there_is_no_systemctl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(step[0])

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "run", missing)

    assert where.configured() == tmp_path / ".config"
