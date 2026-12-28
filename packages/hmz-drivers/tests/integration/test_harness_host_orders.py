"""What holds of a harness driver's process whatever is asked of it and in whatever order."""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING, Any

import pytest

from tests.support.harness_owner import SCRIPTED, Owner, Pending
from tests.support.harness_talk import Talk, homed

if TYPE_CHECKING:
    from pathlib import Path

#: How many turns each run of the host takes, over the seeds below.
TURNS = 60
SEEDS = range(4)

_BEST_FIRST = ("exact", "accounted", "unknown")


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return homed(tmp_path, monkeypatch, "scripted")


def _steps(rng: random.Random, n: int) -> list[list[Any]]:
    """Some steps, every one it says numbered."""
    model = rng.choice(("a", "b"))
    kinds = {"input": rng.randrange(9), "output": rng.randrange(9)}

    def step(at: int) -> list[Any]:
        return rng.choice(
            (
                ["say", f"{n}.{at}"],
                ["think", f"{n}.{at}"],
                ["tool", f"{n}.{at}"],
                ["spend", model, kinds],
                ["state", {model: kinds}],
                ["late", rng.random() / 20, model, kinds],
                ["accounted"],
                ["inexact"],
                ["subscribed"],
                ["gate", "Bash", {"at": at}],
                ["call", "count", {}],
                ["sleep", rng.random() / 200],
            )
        )

    steps = [step(at) for at in range(rng.randrange(7))]
    last = (["fail", 1, "connection lost"], ["fail", 9, "odd"], ["wait"], ["end", "ok"])
    return [*steps, rng.choice(last)]


@pytest.mark.parametrize("seed", SEEDS)
def test_whatever_is_asked_in_whatever_order(work: Path, seed: int) -> None:
    """INV-HRNDRV-002, INV-HRNDRV-003, INV-HRNDRV-004."""
    rng = random.Random(seed)  # noqa: S311 -- the same orders every run
    said: dict[str, list[str]] = {}
    calls: dict[str, Pending] = {}
    others: list[Pending] = []
    tool = {"name": "count", "about": "", "takes": {"type": "object"}}
    with Owner(SCRIPTED) as owner:
        owner.on["tool.invoke"] = lambda _params: {"text": "1", "failed": False}
        talks = [Talk(owner, work, f"s{n}", tools=[tool]) for n in range(3)]
        for n in range(TURNS):
            talk = rng.choice(talks)
            going = calls.get(talk.turn_id)
            if going is not None:
                _settled(owner, rng, going)
            steps = _steps(rng, n)
            hooks = ["pre_tool_use"] if rng.random() < 0.5 else []
            started = talk.start(*steps, hooks=hooks)
            calls[talk.turn_id] = started
            said[talk.turn_id] = [
                one[1] for one in steps if one[0] in ("say", "think", "tool")
            ]
            if rng.random() < 0.4:
                started.cancel()
            if rng.random() < 0.3:
                steer = {"session_id": talk.id, "turn_id": talk.turn_id, "text": "x"}
                others.append(owner.start("turn.steer", **steer))
            if rng.random() < 0.3:
                others.append(owner.start("session.natives", session_id=talk.id))
                if rng.random() < 0.5:
                    others[-1].cancel()
        for going in calls.values():
            _settled(owner, rng, going)
        for one in others:
            owner.waits(lambda one=one: one.done)
    # Every line was read to the end of its output, and `Owner` notes a second answer.
    answers = [one["id"] for name, one in owner.heard if name == "answer"]
    assert len(answers) == len(set(answers))
    assert {one.id for one in (*calls.values(), *others)} <= set(answers)
    for turn_id, call in calls.items():
        _ordered(owner, turn_id, call, said[turn_id])


def _settled(owner: Owner, rng: random.Random, going: Pending) -> None:
    """Waits a turn out, giving up on it once or more."""
    if rng.random() < 0.5:
        going.cancel()
    going.cancel()
    owner.waits(lambda: going.done)


def _ordered(owner: Owner, turn_id: str, call: Pending, wanted: list[str]) -> None:
    heard = owner.heard
    answered = next(
        at
        for at, (name, one) in enumerate(heard)
        if name == "answer" and one["id"] == call.id
    )
    events = [
        (at, one["text"])
        for at, (name, one) in enumerate(heard)
        if name == "turn.event" and one["turn_id"] == turn_id
    ]
    assert all(at < answered for at, _ in events)
    # In the order said, and nothing of them left out before the last one told of.
    told = [text for _, text in events if text.partition(".")[0].isdigit()]
    assert told == wanted[: len(told)]
    counted = [
        _BEST_FIRST.index(one["counting"])
        for one in owner.of("turn.usage", turn_id=turn_id)
    ]
    assert counted == sorted(counted), json.dumps(counted)
