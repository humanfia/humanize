"""The web interface's server told to stop before it has started anything."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest import mock

from hmz.sdk import Client
from hmz.web import serve

if TYPE_CHECKING:
    import pytest


def test_told_to_stop_before_it_starts_it_starts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = mock.Mock()
    monkeypatch.setattr(Client, "local", started)
    stopping = threading.Event()
    stopping.set()
    told = mock.Mock()

    serve(stopping=stopping, shown=told, opened=told)

    started.assert_not_called()
    told.assert_not_called()
