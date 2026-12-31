"""What a driver whose owner starts its CLI asks of where that runs and what holds it there."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.agents import Unserved
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.owned import Permit
from hmz.harnessdrivers._shared.placed import (
    is_here,
    is_mirrored,
    is_online,
    refuses_gate,
    writes,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _agent(where: str | None, *, afar: bool = False) -> Any:
    runs = None if where is None else SimpleNamespace(where=where)
    return cast("Any", SimpleNamespace(runs=runs, works_afar=afar))


def _permit(
    *rules: tuple[str, str], online: bool = True, fenced: bool = True
) -> Permit:
    return Permit(rules=rules, cwd="/w", online=online, fenced=fenced)


@pytest.mark.parametrize(
    ("where", "afar", "here", "mirrored"),
    [
        (None, False, True, False),
        ("here", False, True, False),
        ("here", True, True, True),
        ("there", True, False, False),
        ("apart", True, False, False),
        # On another machine than this, for work of this one.
        ("apart", False, False, False),
    ],
)
def test_where_a_cli_runs(
    where: str | None, afar: bool, here: bool, mirrored: bool
) -> None:
    agent = _agent(where, afar=afar)
    assert (is_here(agent), is_mirrored(agent)) == (here, mirrored)


def test_a_turn_in_a_mirror_is_refused_a_gate_and_no_other_is() -> None:
    with pytest.raises(Unserved) as refused:
        refuses_gate(_agent("here", afar=True))
    assert str(refused.value) == UNTABLED
    for agent in (_agent(None), _agent("here"), _agent("there", afar=True)):
        refuses_gate(agent)


def test_no_permission_cuts_no_network() -> None:
    assert is_online(None)
    assert is_online(_permit())
    assert not is_online(_permit(online=False))


@pytest.mark.parametrize(
    ("rules", "somewhere"),
    [
        ((), False),
        ((("/", "read"),), False),
        ((("/", "write"),), True),
        ((("/", "read"), ("/w", "write")), True),
        ((("/w", "write"), ("/w", "read")), False),
        ((("/w", "write"), ("/", "read")), False),
        ((("/w/a", "write"), ("/w", "none")), False),
        # A later rule beneath one leaves the rest of it, and one beside it all of it.
        ((("/w", "write"), ("/w/a", "read")), True),
        ((("/w", "write"), ("/wide", "read")), True),
    ],
)
def test_whether_a_permission_writes_is_read_off_the_rules_that_stand(
    rules: Sequence[tuple[str, str]], somewhere: bool
) -> None:
    assert writes(_permit(*rules)) is somewhere


def test_what_holds_a_cli_to_nothing_writes() -> None:
    assert writes(_permit(fenced=False))
