"""What the owner is told a turn says and spends, and how what goes wrong is told it."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import models as catalogue
from hmz.coganchor.agents import Event, Failed, Unrecoverable, Usage
from hmz.coganchor.types import Billing, Counting
from hmz.drivers._internal.peer import Cancelled, LostError
from hmz.drivers.harnessdriving import accounts, faults, params
from hmz.drivers.harnessdriving.channel import Channel
from tests.support.harness_here import Host, Peer, refusal, scripted, serving

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    with serving(scripted(tmp_path, monkeypatch)) as one:
        yield one


@pytest.fixture
def peer() -> Peer:
    return Peer()


@pytest.fixture
def channel(peer: Any) -> Channel:
    return Channel(peer, "s1", "t1")


# ------------------------------------------------------------------------- what is said


def test_what_a_child_of_the_agent_says_is_said_to_be_the_child_s(
    peer: Peer, channel: Channel
) -> None:
    """REQ-HRNDRV-008."""
    channel.tells(Event(kind="subagent", text="look", whose="child-1"))
    channel.tells(Event(kind="text", text="mine"))
    channel.tells(Event(kind="result", text="no part of it"))
    assert [said.get("whose") for _, said in peer.told] == ["child-1", None]


def test_nothing_is_said_of_a_turn_that_is_over(peer: Peer, channel: Channel) -> None:
    """INV-HRNDRV-003."""
    channel.tells(Event(kind="text", text="in time"))
    assert channel.ends() == "in time"
    channel.tells(Event(kind="text", text="late"))
    assert [said["text"] for _, said in peer.told] == ["in time"]


def test_a_question_to_an_owner_that_is_gone_is_cut(
    peer: Peer, channel: Channel, monkeypatch: pytest.MonkeyPatch
) -> None:
    def call(*_: Any, **__: Any) -> Any:
        raise LostError("the pipe is closed")

    monkeypatch.setattr(peer, "call", call)
    assert channel.asks("hook.invoke", moment={}) == "cut"


# ------------------------------------------------------------------------ what is spent


def test_a_charge_is_the_sum_of_its_attempts_and_never_less_than_nothing(
    peer: Peer, channel: Channel
) -> None:
    """REQ-HRNDRV-012."""
    first, second = (channel.attempts(Counting.EXACT) for _ in range(2))
    metered = Billing.METERED
    first(
        {"m": Usage({"input": 3.0, "output": 1.0}, hour=2.0, tiered={"priority": 1.0})},
        Counting.EXACT,
        metered,
    )
    second(
        {
            "m": Usage(
                {"input": 4.0, "output": -5.0}, hour=1.0, tiered={"priority": 2.0}
            ),
            "n": Usage({"input": 1.0}, hour=-1.0),
        },
        Counting.EXACT,
        metered,
    )
    assert peer.told[-1][1]["models"] == {
        "m": {
            "kinds": {"input": 7.0, "output": 1.0},
            "hour": 3.0,
            "tiered": {"priority": 3.0},
        },
        "n": {"kinds": {"input": 1.0}},
    }


def test_a_charge_is_told_again_only_as_it_changes_and_never_gets_better(
    peer: Peer, channel: Channel
) -> None:
    """INV-HRNDRV-002."""
    charge = channel.attempts(Counting.EXACT)
    spent = {"m": Usage({"input": 1.0})}
    charge(spent, Counting.EXACT, Billing.SUBSCRIBED)
    charge(spent, Counting.EXACT, Billing.SUBSCRIBED)
    assert len(peer.told) == 1
    charge(spent, Counting.ACCOUNTED, Billing.METERED)
    charge(spent, Counting.EXACT, Billing.METERED)
    assert [(said["counting"], said["billing"]) for _, said in peer.told] == [
        ("exact", "subscribed"),
        ("accounted", "subscribed"),
    ]


# ----------------------------------------------------------------------- what went wrong


def test_a_model_an_account_does_not_list_is_the_owner_s_to_say_the_fix_of() -> None:
    def said(fault: str) -> Any:
        why = Failed(1, ["scripted"], stderr="no", fault=fault, fix="pick\n another")
        return faults.raised(why, "scripted")

    unlisted, refused = said("unlisted"), said("refused")
    assert unlisted.kind == "ModelUnavailable"
    assert "fix" not in unlisted.data
    assert "another" not in str(unlisted)
    assert refused.data["fix"] == "pick another"


@pytest.mark.parametrize(("kind", "final"), [(Unrecoverable, True), (Failed, None)])
def test_a_failure_no_other_try_could_change_says_so(
    kind: type[Failed], final: bool | None
) -> None:
    why = faults.raised(kind(1, ["scripted"], stderr="too long"), "scripted")
    assert (why.kind, why.data.get("final")) == ("HarnessUnrecoverable", final)


# --------------------------------------------------------------------------- an account


def test_an_account_of_another_harness_is_refused() -> None:
    said = {"name": "work", "cli": "claude", "way": "key", "env": {"KEY": "secret"}}
    account = params.Account.model_validate(said)
    names = ("scripted", "scrip")
    why = refusal(
        lambda: accounts.lend(account, names, "scripted"), "HarnessUnrecoverable"
    )
    assert why == "scripted cannot run as work, an account of claude"


@pytest.mark.parametrize(
    ("raises", "kind", "said"),
    [
        (FileNotFoundError("no scripted"), "HarnessNotInstalled", "scripted: "),
        (
            subprocess.TimeoutExpired(["scripted"], 30),
            "HarnessUnrecoverable",
            "scripted did not say what it runs within 30s",
        ),
        (ValueError("it says nothing"), "HarnessUnrecoverable", "it says nothing"),
    ],
)
def test_a_harness_that_does_not_say_what_it_runs_says_why(
    host: Host,
    monkeypatch: pytest.MonkeyPatch,
    raises: Exception,
    kind: str,
    said: str,
) -> None:
    """REQ-HRNDRV-026."""

    def listed(*_: Any, **__: Any) -> Any:
        raise raises

    monkeypatch.setattr(catalogue, "listed", listed)
    profile = host.served.profile()
    why = refusal(
        lambda: accounts.models(profile, "", kept=False, cancelled=Cancelled()), kind
    )
    assert why.startswith(said)


def test_a_list_that_stands_is_told_from_an_empty_one(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-026."""
    found: list[Any] = [None, []]

    def listed(*_: Any, **__: Any) -> Any:
        return found.pop(0)

    monkeypatch.setattr(catalogue, "listed", listed)
    profile = host.served.profile()
    said = [
        accounts.models(profile, "", kept=True, cancelled=Cancelled()) for _ in range(2)
    ]
    assert said == [None, []]
