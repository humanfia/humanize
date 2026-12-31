"""What a driver whose owner starts its CLI asks of where that runs and what holds it there."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.agents import Unserved
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.fence import Fence
from hmz.coganchor.owned import Permit
from hmz.harnessdrivers._shared.placed import (
    is_here,
    is_mirrored,
    is_online,
    refuses_gate,
    users_own,
    writes,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def _agent(where: str | None, *, afar: bool = False) -> Any:
    runs = None if where is None else SimpleNamespace(where=where)
    return cast("Any", SimpleNamespace(runs=runs, works_afar=afar, anchor=None))


def _by_itself(anchor: AnchorConfig) -> Any:
    """An agent of a copy of a driver's package, which starts its CLI itself."""
    return cast("Any", SimpleNamespace(runs=None, works_afar=True, anchor=anchor))


def _held(permit: Permit | None, fence: Fence | None = None) -> Any:
    config = SimpleNamespace(fence=fence)
    return cast("Any", SimpleNamespace(permit=permit, config=config))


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


@pytest.mark.parametrize(
    ("said", "here"),
    [
        ({}, True),
        ({"native": True}, False),
        ({"harness": "ssh://gpu"}, False),
    ],
)
def test_a_cli_its_driver_starts_runs_where_its_anchor_has_it(
    said: dict[str, Any], here: bool
) -> None:
    anchor = AnchorConfig(target="ssh://box", workspace="/w", **said)
    assert is_here(_by_itself(anchor)) is here
    assert is_mirrored(_by_itself(anchor)) is here


def test_what_holds_a_cli_cuts_the_network_or_does_not() -> None:
    assert is_online(_held(None))
    assert is_online(_held(_permit()))
    assert not is_online(_held(_permit(online=False)))
    assert is_online(_held(None, Fence(write=("/w",), online=True)))
    assert not is_online(_held(None, Fence(write=("/w",), online=False)))


def test_what_holds_a_cli_its_driver_starts_is_its_fence() -> None:
    assert writes(_held(None)) is None
    assert writes(_held(None, Fence(write=("/w",)))) is True
    assert writes(_held(None, Fence(read=("/w",)))) is False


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
    assert writes(_held(_permit(*rules))) is somewhere


def test_what_holds_a_cli_to_nothing_writes() -> None:
    assert writes(_held(_permit(fenced=False)))


def test_a_configuration_is_a_user_s_by_a_whole_path_outside_the_work_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work, home = tmp_path / "work", tmp_path / "home"
    for at in (work, home):
        at.mkdir()
        (at / "said.json").write_text(at.name)
    (home / "led.json").symlink_to(work / "said.json")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(home)

    assert users_own(home / "said.json", str(work)) == "home"
    # Wherever that is of the CLI, it is where this process runs of this one.
    assert users_own("said.json") is None
    assert users_own("said.json", str(work)) is None
    assert users_own(work / "said.json", str(work)) is None
    assert users_own(home / "led.json", str(work)) is None
    # A home that is worked in is the user's all the same.
    assert users_own(home / "said.json", str(tmp_path)) == "home"
    assert users_own(home / "none.json", str(work)) is None
