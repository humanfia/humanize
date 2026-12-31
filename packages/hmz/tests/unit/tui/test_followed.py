"""`hmz.tui.followed`: the run in front of the interface, as records and figures tell it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.tui.followed import Followed, Opened

if TYPE_CHECKING:
    import pytest


def _opened(run: int, key: str, *, person: bool = False) -> dict[str, Any]:
    return {
        "type": "opened",
        "run": run,
        "key": key,
        "agent": key.partition("/")[0],
        "model": "m",
        "role": "coder",
        "person": person,
    }


def _event(run: int, kind: str, text: str = "", session: str = "a/1") -> dict[str, Any]:
    return {
        "type": "event",
        "run": run,
        "agent": "a",
        "kind": kind,
        "text": text,
        "session": session,
    }


def test_a_run_started_is_followed_afresh() -> None:
    followed = Followed()
    followed.started({"run": 1})
    assert followed.opened(_opened(1, "a/1"))
    followed.started({"run": 2})

    assert followed.run == 2
    assert followed.figures.run == 2
    assert followed.seen == {}


def test_a_run_long_under_way_reads_as_long_under_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hmz.tui.followed.time.time", lambda: 1000.0)
    monkeypatch.setattr("hmz.tui.followed.time.monotonic", lambda: 50.0)
    followed = Followed()
    followed.started({"run": 1, "at": 900.0})

    assert followed.figures.began == 50.0 - 100.0


def test_sessions_are_kept_for_the_run_in_front_and_people_are_none() -> None:
    followed = Followed()
    followed.started({"run": 2})

    assert followed.opened(_opened(2, "a/1"))
    assert followed.opened(_opened(1, "a/7"))
    assert not followed.opened(_opened(2, "you/1", person=True))
    assert followed.seen == {"a/1": Opened("a", "m", "coder")}


def test_a_conversation_is_numbered_only_for_the_run_in_front() -> None:
    followed = Followed()
    followed.started({"run": 2})

    assert followed.heard(_event(2, "text", "hi")) == "a/1"
    assert followed.heard(_event(2, "text", "hi", session="")) is None
    assert followed.heard(_event(1, "text", "hi")) is None


def test_figures_of_another_run_are_not_taken() -> None:
    followed = Followed()
    followed.started({"run": 2})
    followed.took({"run": 1, "elapsed": 5.0, "agents": [{"name": "x", "turns": 1}]})
    assert followed.figures.shape().turns == {}

    followed.took({"run": 2, "elapsed": 5.0, "agents": [{"name": "a", "turns": 1}]})
    assert followed.figures.shape().turns == {"a": 1}


def test_a_run_ending_stops_its_clocks() -> None:
    followed = Followed()
    followed.started({"run": 2})
    followed.ended({"run": 1})
    assert followed.figures.until is None
    followed.ended({"run": 2})
    assert followed.figures.until is not None


def test_a_snapshot_says_the_agents_and_what_they_did() -> None:
    followed = Followed()
    followed.started({"run": 2})
    followed.opened(_opened(2, "a/1"))
    followed.opened(_opened(2, "a/2"))
    followed.heard(_event(2, "text", "doing it"))
    followed.heard(_event(2, "reasoning", "hmm"))
    followed.printed("round 2")
    followed.took(
        {"run": 2, "elapsed": 5.0, "agents": [{"name": "a", "turns": 3, "working": 1}]}
    )

    frozen = followed.snapshot(
        flow="f",
        task="t",
        workspace="/w",
        going=True,
        waiting=1,
        waiting_for_input=False,
    )
    assert [(one.agent, one.turns, one.working) for one in frozen.agents] == [
        ("a", 3, True)
    ]
    assert [(one.agent, one.kind, one.text) for one in frozen.observations] == [
        ("a", "text", "doing it"),
        ("", "flow", "round 2"),
    ]
