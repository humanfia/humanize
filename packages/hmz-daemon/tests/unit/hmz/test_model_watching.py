"""`hmz.model.watching`: a run's graph and bill, as the daemon's figures tell them."""

from __future__ import annotations

from typing import Any

import pytest

from hmz.daemon._internal.model import btw
from hmz.daemon._internal.model.watching import (
    Counted,
    Figures,
    Shape,
    Spend,
    Under,
    tallied,
)


def _payload(**changed: Any) -> dict[str, Any]:
    """Figures as the daemon sends them, of one agent working on one model."""
    node = {
        "name": "builder",
        "turns": 2,
        "working": True,
        "since": 3.0,
        "lasting": "3s",
        "used": 1200,
        "tokens": "1.2k",
        "under": [{"whose": "t1", "about": "look around", "working": False}],
    }
    return {
        "type": "figures",
        "run": 1,
        "elapsed": 10.0,
        "lasting": "10s",
        "ended": False,
        "agents": [node],
        "sessions": [{**node, "name": "builder/1"}],
        "handovers": [{"from": "planner", "to": "builder", "count": 2}],
        "latest": ["planner", "builder"],
        "spending": [
            {
                "model": "m",
                "tokens": 1200,
                "rate": 4.0,
                "dollars": 0.5,
                "money": "$0.50",
                "kinds": {"input": 1000.0, "output": 200.0},
            }
        ],
        "reckoning": [
            {"kind": "input", "tokens": 1000.0, "whole": True},
            {"kind": "output", "tokens": 200.0, "whole": False},
        ],
        "tally": [],
        **changed,
    }


class _Run:
    def __init__(self, spending: list[Spend], counted: list[Counted]) -> None:
        self._spending, self._counted = spending, counted

    def spending(self) -> list[Spend]:
        return self._spending

    def reckoning(self) -> list[Counted]:
        return self._counted


def test_nothing_spent_is_no_tally() -> None:
    assert tallied(_Run([], [])) is None


def test_the_tally_says_the_kinds_then_the_bill_and_the_rate() -> None:
    run = _Run(
        [Spend("a", 1200, 4.0, 0.5), Spend("b", 10, 1.0, None)],
        [Counted("input", 1000.0, True), Counted("output", 210.0, False)],
    )
    assert tallied(run) == ("input 1.0k · output 210+", "$0.50+ · 5 out/s")


def test_a_payload_reads_as_the_graph_and_the_bill_it_told() -> None:
    figures = Figures(1, now=100.0)
    figures.took(_payload(), now=200.0)

    assert figures.began == pytest.approx(190.0)
    assert figures.until is None
    assert figures.now_working() == ["builder"]
    shape = figures.shape()
    assert shape.turns == {"builder": 2}
    assert shape.handovers == {("planner", "builder"): 2}
    assert shape.latest == ("planner", "builder")
    assert shape.used == {"builder": 1200}
    assert shape.under == {"builder": (Under("t1", "look around", working=False),)}
    assert figures.shape(sessions=True).turns == {"builder/1": 2}
    assert figures.spending() == [
        Spend("m", 1200, 4.0, 0.5, {"input": 1000.0, "output": 200.0})
    ]
    assert figures.reckoning() == [
        Counted("input", 1000.0, True),
        Counted("output", 200.0, False),
    ]


def test_clocks_tick_here_between_two_payloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    figures = Figures(1, now=0.0)
    figures.took(_payload(), now=50.0)
    monkeypatch.setattr(
        "hmz.daemon._internal.model.watching.time.monotonic", lambda: 52.5
    )

    assert figures.shape().since == {"builder": pytest.approx(5.5)}


def test_a_start_moved_by_rounding_alone_stays_where_it_was() -> None:
    figures = Figures(1, now=0.0)
    figures.took(_payload(elapsed=10.0), now=50.0)
    figures.took(_payload(elapsed=11.05), now=51.0)

    assert figures.began == pytest.approx(40.0)


def test_a_run_that_ended_is_read_at_its_own_end() -> None:
    figures = Figures(1, now=0.0)
    figures.took(_payload(), now=50.0)
    figures.stops(now=55.0)
    figures.took(_payload(ended=True, elapsed=14.0), now=56.0)

    assert figures.until == pytest.approx(55.0)
    assert figures.began == pytest.approx(41.0)
    assert figures.shape().since == {"builder": 3.0}


def test_figures_worked_out_before_the_end_do_not_start_its_clock_again() -> None:
    figures = Figures(1, now=0.0)
    figures.took(_payload(), now=50.0)
    figures.stops(now=55.0)
    figures.took(_payload(elapsed=14.5), now=56.0)

    assert figures.until == pytest.approx(55.0)
    assert figures.shape().since == {"builder": pytest.approx(3.0)}


def test_a_run_begins_where_it_is_said_to_before_its_figures() -> None:
    assert Figures(1, now=100.0, began=40.0).began == 40.0
    assert Figures(1, now=100.0).began == 100.0


def test_a_snapshot_freezes_the_figures_for_a_side_question() -> None:
    figures = Figures(1, now=0.0)
    figures.took(_payload(ended=True), now=50.0)
    seen = btw.observed(
        {"agent": "builder", "kind": "begins", "text": "plan\n\nthe rest"}
    )
    assert seen is not None
    assert seen.text == "plan"
    assert btw.observed({"agent": "builder", "kind": "thinking", "text": "x"}) is None

    frozen = btw.snapshot(
        figures,
        {"builder": ("m", "coder")},
        (seen,),
        flow="f",
        task="t",
        workspace="/w",
        going=False,
        waiting=0,
        waiting_for_input=False,
    )
    assert frozen.elapsed == pytest.approx(10.0)
    assert frozen.agents == (btw.AgentProgress("builder", "m", 2, True, "coder"),)
    assert frozen.handovers == (("planner", "builder", 2),)
    assert frozen.spent == (("m", 1200, 4.0, 0.5),)
    assert frozen.kinds == (("input", 1000.0, True), ("output", 200.0, False))
    assert frozen.observations == (seen,)


def test_before_any_payload_the_run_is_empty() -> None:
    figures = Figures()
    assert figures.shape() == Shape({}, frozenset(), {})
    assert figures.spending() == []
    assert figures.reckoning() == []
