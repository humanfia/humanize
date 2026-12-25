"""A run that reaches nothing outside its own process: what every unit test starts from.

Each of these replaces what would reach out of the process -- a build of `coganchor`, asking it
whether this machine can fence, a controller holding a turn, an env driver imported and made
-- with a stand-in. `hmz/tests/unit/conftest.py` applies every one to every unit test; an
integration test of a harness driver's agent run against stand-in processes applies them itself
(:func:`offline`), so that it reads the same command lines and drives the same fakes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.cli._internal.reach import ssh
from tests.support.homes import setting

_COGANCHOR_ENV = "HUMANIZE_COGANCHOR"

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

__all__ = [
    "coganchor",
    "coganchor_stand_in",
    "drivers_are_not_loaded",
    "fences_hold",
    "offline",
    "turns_are_processes",
]


def coganchor_stand_in(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty file standing in for a build of `coganchor`."""
    stand_in = tmp_path_factory.mktemp("coganchor") / "coganchor"
    stand_in.write_text("")
    return stand_in


def coganchor(stand_in: Path) -> None:
    """`HUMANIZE_COGANCHOR` naming the stand-in, whatever is built or not."""
    setting(_COGANCHOR_ENV, value=str(stand_in))


def fences_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op stand-in (fencing is owned by the standalone Rust coganchor binary)."""
    del monkeypatch


def turns_are_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op stand-in (turns are owned by the standalone Rust daemon and coganchor binary)."""
    del monkeypatch


def drivers_are_not_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Env drivers run as external format-1 protocol processes, so unit tests load none."""
    del monkeypatch


def offline(stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stand-in above at once, as every unit test runs under them."""

    def ssh_config(argv: list[str], **_: object) -> bytes:
        return f"hostname {argv[-1]}\ncontrolmaster false\n".encode()

    monkeypatch.setattr(ssh, "check_output", ssh_config)
    coganchor(stand_in)
    fences_hold(monkeypatch)
    turns_are_processes(monkeypatch)
    drivers_are_not_loaded(monkeypatch)
