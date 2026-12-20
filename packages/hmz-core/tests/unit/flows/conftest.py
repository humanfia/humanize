"""The runtime `hmz.flows` hands its calls to, stood in for by a mock in every test here."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support.core import doubles_flows as doubles

if TYPE_CHECKING:
    from collections.abc import Iterator
    from unittest import mock


@pytest.fixture
def engine() -> Iterator[mock.Mock]:
    """The engine `hmz.flows` hands its calls to: a mock whose `define_flow` answers `Defined`."""
    yield from doubles.engine()
