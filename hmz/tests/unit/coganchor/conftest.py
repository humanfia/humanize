"""What every unit test of `hmz.coganchor` runs under, besides what every unit test does."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.reach import ssh

if TYPE_CHECKING:
    from collections.abc import Sequence


def _prefix(
    host: str, port: int = 0, options: Sequence[tuple[str, str]] = ()
) -> tuple[str, ...]:
    """`ssh <host>`, whatever else the host is told."""
    del port, options
    return ("ssh", host)


@pytest.fixture(autouse=True)
def _ssh_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ssh line, which is `hmz.reach`'s: as the setting has it by default, and bare."""
    monkeypatch.setattr(ssh, "reused", lambda: True)
    monkeypatch.setattr(ssh, "prefix", _prefix)
