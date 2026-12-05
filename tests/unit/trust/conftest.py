"""Every trust test: files written plainly, without `hmz.coganchor.atomic`."""

from __future__ import annotations

import pytest

from tests.unit.trust.doubles_trust import plain_writes


@pytest.fixture(autouse=True)
def _writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No `hmz.coganchor` written through."""
    plain_writes(monkeypatch)
