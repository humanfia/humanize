"""What is struck out of a line of a CLI, and what becomes of one its owner is slow to take."""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers.harnessdriving import printing
from hmz.drivers.harnessdriving.striking import REDACTED, Strikes

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.drivers._internal.peer import Peer

#: What the daemon strikes out of the same texts: a text, and it struck.
_EXAMPLES = (
    Path(__file__).parents[4]
    / "hmz-daemon"
    / "src"
    / "store"
    / "bundle"
    / "scrub.jsonl"
)


def test_the_shapes_are_those_the_daemon_strikes() -> None:
    """REQ-HRNDRV-036."""
    examples = [
        json.loads(line) for line in _EXAMPLES.read_text(encoding="utf-8").splitlines()
    ]
    assert len(examples) >= 1000
    others = [said for said, struck in examples if Strikes(()).struck(said) != struck]
    # Those where one shape runs into another, or an export strikes what is left of one again.
    assert len(others) == 12, others


def test_values_that_overlap_leave_nothing_of_either() -> None:
    """REQ-HRNDRV-036."""
    strikes = Strikes(
        ["alpha-bravo-charlie", "charlie-delta-echo", "ghp_begin", "true"]
    )
    for said in ("alpha-bravo-charlie-delta-echo", "ghp_beginAndGoesOnForAWhile"):
        assert strikes.struck(f"a {said} true") == f"a {REDACTED} true"
    assert Strikes(["abcabcabc"]).struck("-abcabcabcabc-") == f"-{REDACTED}-"


def test_a_value_is_struck_as_json_spells_it() -> None:
    """REQ-HRNDRV-036: a CLI logs in JSON, or in JSON written into JSON."""
    value = 'p@ss"word\\1x<\u5bc6&'
    strikes = Strikes([value])
    said = value
    for _ in range(3):
        for ascii_ in (True, False):
            line = json.dumps({"msg": f"bad {said}!"}, ensure_ascii=ascii_)
            struck = strikes.struck(line)
            assert json.loads(struck) == {"msg": f"bad {REDACTED}!"}
        said = json.dumps(said)[1:-1]


@pytest.mark.parametrize(
    "line",
    [
        '"token":"' + "\\" * 100_000,
        "eyJ-" * 25_000,
        "eyJ-" * 25_000 + ".abcdefgh.abcdefgh",
        "eyJ-abcdefgh." * 8_000,
        "[" * 100_000,
        '"' * 100_000,
        "&a-" * 33_000,
        "bearer " * 14_000,
        "//a" * 33_000,
        "\\u0000" * 16_000,
        "key=\\" * 20_000,
        "abcdefghijk." * 8_000 + "eyJ" + "a" * 96_000,
    ],
    ids=range(12),
)
def test_no_line_takes_the_square_of_its_length(line: str) -> None:
    """REQ-HRNDRV-039: its CLI waits for whoever strikes it."""
    strikes = Strikes(["a value of its account"])

    def took(line: str) -> float:
        begun = time.thread_time()
        strikes.struck(line)
        return time.thread_time() - begun

    # A tenth as long takes a tenth of the time, where a square would take a hundredth.
    whole = min(took(line) for _ in range(3))
    part = min(took(line[: len(line) // 10]) for _ in range(3))
    assert whole < 40 * max(part, 0.0005)


class _Peer:
    """An owner whose pipe is taken by hand."""

    def __init__(self) -> None:
        self.told: list[dict[str, Any]] = []
        self.takes = False

    def tells(self, _method: str, says: Callable[[], dict[str, Any] | None]) -> bool:
        if not self.takes or (said := says()) is None:
            return False
        self.told.append(said)
        return True


def test_the_oldest_of_too_many_go_and_the_rest_are_told_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REQ-HRNDRV-038: whatever is written, in whatever turn, and whenever it is read."""
    monkeypatch.setattr(printing, "LINES", 24)
    monkeypatch.setattr(printing, "WAITING", 600)
    drawn = random.Random(38)  # noqa: S311 - no secret
    for _ in range(120):
        peer = _Peer()
        printer = printing.Printer(cast("Peer", peer), "s", {})
        wrote: list[tuple[str | None, str]] = []
        turn = None
        for count in range(drawn.choice([3, 24, 25, 60])):
            if drawn.random() < 0.1:
                turn = drawn.choice([None, "t1", "t2"])
                printer.turns(cast("str", turn))
            text = f"{count} " + "x" * drawn.choice([0, 3, 40, 200])
            wrote.append((turn, text))
            printer.reads(text, 0)
        peer.takes = True
        printer.closes()
        told = [(one["turn_id"], one["text"]) for one in peer.told]
        # What says how many went is one more.
        lost = len(wrote) - len(told) + 1 if told[0] != wrote[0] else 0
        if lost:
            assert told.pop(0) == (wrote[lost - 1][0], f"... ({lost} lines left out)")
        assert told == wrote[lost:]
        held = sum(len(text) for _, text in told)
        assert len(told) <= printing.LINES
        assert held <= printing.WAITING
        # No more went than had to.
        if lost:
            more = held + len(wrote[lost - 1][1])
            assert len(told) == printing.LINES or more > printing.WAITING
