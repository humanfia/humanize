"""The web interface's server told to stop before it has started anything."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest import mock

import hmz.reach.local
from hmz.web import serve

if TYPE_CHECKING:
    import pytest


def test_told_to_stop_before_it_starts_it_starts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = mock.Mock()
    monkeypatch.setattr(hmz.reach.local, "start", started)
    stopping = threading.Event()
    stopping.set()
    told = mock.Mock()

    serve(stopping=stopping, shown=told, opened=told)

    started.assert_not_called()
    told.assert_not_called()
