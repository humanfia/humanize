"""Codex's ledger: when a turn's live completions and its rollout's records settle it.

What each test hands the ledger is what codex-cli 0.177.4 was seen to say of a turn against a
scripted Responses server: a `rawResponse/completed` per response announced live, and a
`token_usage_record` per response recorded, with the turn's `task_complete` once it is over.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz.harnessdrivers.builtin.codex.codex_driver.ledger import Ledger

if TYPE_CHECKING:
    from pathlib import Path

_TURN = "t1"
_MODEL = "gpt-x"


def _record(
    response: str,
    tokens: tuple[int, int] = (100, 10),
    model: str = _MODEL,
    turn: str = _TURN,
    total: int | None = None,
) -> dict[str, Any]:
    usage = {
        "input_tokens": tokens[0],
        "output_tokens": tokens[1],
        "total_tokens": sum(tokens) if total is None else total,
    }
    return {
        "type": "token_usage_record",
        "payload": {
            "response_id": response,
            "turn_id": turn,
            "model": model,
            "usage": usage,
        },
    }


def _event(kind: str, **said: Any) -> dict[str, Any]:
    return {"type": "event_msg", "payload": {"type": kind, **said}}


_DONE = _event("task_complete", turn_id=_TURN)


def _live(tokens: tuple[int, int] | None = (100, 10)) -> dict[str, int] | None:
    if tokens is None:
        return None
    return {
        "inputTokens": tokens[0],
        "outputTokens": tokens[1],
        "totalTokens": sum(tokens),
    }


def _ledger(tmp_path: Path, rows: list[dict[str, Any]]) -> tuple[Ledger, Path]:
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text("".join(json.dumps(row) + "\n" for row in rows))
    ledger = Ledger()
    ledger.opened("th", str(rollout))
    return ledger, rollout


@pytest.mark.parametrize(
    ("live", "rows", "status", "why", "owed"),
    [
        pytest.param(
            [("r1", _live())], [_record("r1"), _DONE], "completed", "", [], id="settled"
        ),
        pytest.param(
            [("r1", _live())],
            [
                {
                    "envelope": {"payload": _record("r1")["payload"]},
                    "type": _record("r1")["type"],
                },
                {"envelope": {"payload": _DONE["payload"]}, "type": "event_msg"},
            ],
            "completed",
            "",
            [],
            id="written in envelopes",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1", model="gpt-y"), _DONE],
            "completed",
            "",
            [(_TURN, "gpt-y", {"input": 100.0, "output": 10.0}, "")],
            id="recorded at another model, owed at it",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1"), _record("r2", (50, 0)), _DONE],
            "completed",
            "r2 recorded but never announced",
            [(_TURN, _MODEL, {"input": 50.0}, "")],
            id="a response no completion announced",
        ),
        pytest.param(
            [("r1", _live()), ("r2", _live())],
            [_record("r1"), _DONE],
            "completed",
            "no record of r2",
            [],
            id="a completion without its record",
        ),
        pytest.param(
            [("r1", _live(None))],
            [_DONE],
            "completed",
            "without saying its usage",
            [],
            id="a completion without usage",
        ),
        pytest.param(
            [("r1", _live()), ("r1", _live())],
            [_record("r1"), _record("r1"), _record("r1"), _DONE],
            "completed",
            "named twice",
            [(_TURN, _MODEL, {"input": 100.0, "output": 10.0}, "")],
            id="an id named twice, each row beyond the completions owed",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1"), _record("r2", (40, 0))],
            "interrupted",
            "ended interrupted",
            [(_TURN, _MODEL, {"input": 40.0}, "")],
            id="interrupted, its records owed all the same",
        ),
        pytest.param(
            [("r1", _live())],
            [
                _record("r1"),
                _event(
                    "raw_response_completed", guardian={"model": "codex-auto-review"}
                ),
                _DONE,
            ],
            "completed",
            "Guardian",
            [],
            id="a Guardian review on the thread",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1")],
            "completed",
            "does not say it is over",
            [],
            id="no terminal row",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1", total=1100), _DONE],
            "completed",
            "another usage",
            [(_TURN, _MODEL, {"input": 100.0, "output": 10.0}, "")],
            id="recorded at another total, priced alike",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1", turn="t0"), _record("r1"), _DONE],
            "completed",
            "named twice",
            [("t0", _MODEL, {"input": 100.0, "output": 10.0}, None)],
            id="an id another turn of the thread recorded",
        ),
        pytest.param(
            [("r1", _live())],
            [_record("r1", model=""), _DONE],
            "completed",
            "names no response",
            [(_TURN, "", {"input": 100.0, "output": 10.0}, "")],
            id="a record naming no model",
        ),
        pytest.param(
            [("r1", _live())],
            [
                {
                    "type": "token_usage_record",
                    "payload": {
                        "response_id": "r1",
                        "turn_id": _TURN,
                        "model": _MODEL,
                        "usage": {"input_tokens": "a hundred"},
                    },
                },
                _DONE,
            ],
            "completed",
            "names no response",
            [],
            id="a record whose count is no whole number",
        ),
        pytest.param(
            [("r1", _live((100, 10)))],
            [_record("r1", (100, 11)), _DONE],
            "completed",
            "another usage",
            [(_TURN, _MODEL, {"input": 100.0, "output": 11.0}, "")],
            id="recorded at another usage",
        ),
    ],
)
def test_a_turn_settles_only_where_its_completions_and_records_match_both_ways(
    tmp_path: Path,
    live: list[tuple[str, dict[str, int] | None]],
    rows: list[dict[str, Any]],
    status: str,
    why: str,
    owed: list[tuple[str, str, dict[str, float]]],
) -> None:
    ledger, _ = _ledger(tmp_path, rows)
    for response, usage in live:
        ledger.completed("th", _TURN, response, usage, (_MODEL, ""))
    said = ledger.settle("th", _TURN, status, deadline=0.0)
    assert (why in said) if why else said == ""
    assert ledger.owed("th") == owed


def test_what_the_records_owe_is_owed_once_however_often_they_are_read(
    tmp_path: Path,
) -> None:
    ledger, rollout = _ledger(tmp_path, [_record("r1")])
    ledger.completed("th", _TURN, "r1", _live(), (_MODEL, ""))
    assert ledger.settle("th", _TURN, "completed", deadline=0.0)
    assert ledger.owed("th") == []
    # A late row, a record no completion announced among them: owed as it is read, once.
    with rollout.open("a") as more:
        more.write(json.dumps(_record("r2", (7, 0))) + "\n" + json.dumps(_DONE) + "\n")
    assert "r2 recorded but never announced" in ledger.settle(
        "th", _TURN, "completed", deadline=0.0
    )
    assert ledger.owed("th") == [(_TURN, _MODEL, {"input": 7.0}, "")]
    assert ledger.owed("th") == []
