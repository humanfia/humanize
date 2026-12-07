"""The double the `hmz.flows` unit tests stand in for the runtime.

`hmz.flows` hands `flow`, `load`, `current_env` and `Outworlder.new` to the engine registered
with `hmz.flows.engine`, which the runtime's is when it is imported. `engine` registers a mock
in its place.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from unittest import mock

from hmz.flows.engine import register

if TYPE_CHECKING:
    from collections.abc import Iterator


@dataclass
class Defined:
    """What the stand-in `define_flow` answers: the function, and what it was declared with."""

    fn: Any
    declared: dict[str, Any]


def engine() -> Iterator[mock.Mock]:
    """Registers a mock engine while the test runs; its `define_flow` answers a `Defined`."""
    double = mock.Mock(
        spec=["current_env", "define_flow", "load_flow", "new_outworlder"]
    )

    def define_flow(fn: Any, **declared: Any) -> Defined:
        return Defined(fn, declared)

    double.define_flow.side_effect = define_flow
    before = register(double)
    try:
        yield double
    finally:
        register(before)
