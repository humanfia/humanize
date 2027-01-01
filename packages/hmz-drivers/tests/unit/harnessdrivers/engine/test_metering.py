"""`hmz.harnessdrivers._engine.metering`: what each attempt at a turn is charged, model by model."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

import pytest

from hmz.drivers._internal.model.budget import Billing, Counting
from hmz.harnessdrivers._engine.event import Event, Usage
from hmz.harnessdrivers._engine.metering import Attempt, statement

if TYPE_CHECKING:
    from collections.abc import Mapping


def _billed() -> tuple[Attempt, list[dict[str, dict[str, float]]]]:
    """An attempt at the model `own`, and each whole charge its bill is told, kinds and marks."""
    told: list[dict[str, dict[str, float]]] = []

    def bill(
        charged: Mapping[str, Usage], _counting: Counting, _billing: Billing
    ) -> None:
        told.append(
            {
                model: {
                    **usage,
                    **usage.tiered,
                    **({"1h": usage.hour} if usage.hour else {}),
                }
                for model, usage in charged.items()
            }
        )

    return Attempt("own", bill), told


def test_an_end_repeating_what_was_reported_adds_nothing_and_one_beyond_adds_the_rest() -> (
    None
):
    attempt, told = _billed()

    attempt.spends(Usage(output=4), "dear")
    attempt.states({}, Usage(output=6, input=2))

    # Charged once at the model that served it; what only the end said, at the attempt's own.
    assert told == [
        {"dear": {"output": 4}},
        {"dear": {"output": 4}, "own": {"output": 2, "input": 2}},
    ]


def test_what_an_end_says_of_no_model_is_the_reports_naming_one_before_it() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(output=10), "dear")
    attempt.states({}, Usage(output=10))
    attempt.spends(Usage(output=5), "dear")

    # The ten once, at the model the reports named; and what came after, after.
    assert told == [{"dear": {"output": 10}}, {"dear": {"output": 15}}]


def test_an_end_naming_one_model_is_that_models_and_explains_what_named_none() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(output=4))
    attempt.states(
        *statement(
            Event(kind="result", text="", tokens={"dear": 4}, spent=Usage(output=4))
        )
    )

    assert told == [{"own": {"output": 4}}, {"dear": {"output": 4}}]


def test_an_end_stating_an_answer_whole_supersedes_what_was_reported_of_it() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(output=5), "guess")
    attempt.spends(Usage(output=3), "dear")
    attempt.states({"named": Usage(output=6)}, Usage(), whole=True)

    # Exactly what the end said, whatever the reports named: never more, nor any at "guess".
    assert told[-1] == {"named": {"output": 6}}


def test_an_attempt_said_to_be_accounted_or_inexact_is_told_so_for_good() -> None:
    told: list[Counting] = []
    attempt = Attempt("own", lambda _charged, counting, _billing: told.append(counting))

    attempt.spends(Usage(output=1), "dear")
    attempt.accounted()
    attempt.inexact()
    attempt.accounted()
    attempt.spends(Usage(output=1), "dear")
    attempt.states({"dear": Usage(output=2)}, Usage(), whole=True)

    # Told at once, though nothing it was charged changed, and never known better again:
    # accounted after not known is still not known.
    assert told == [
        Counting.EXACT,
        Counting.ACCOUNTED,
        Counting.UNKNOWN,
        Counting.UNKNOWN,
    ]
    assert attempt.counting is Counting.UNKNOWN


def test_each_end_settles_its_own_answer_and_none_after_it() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(output=1), "cheap")
    attempt.states({"cheap": Usage(output=5)}, Usage())
    attempt.spends(Usage(output=4), "cheap")
    attempt.spends(Usage(output=3))
    attempt.spends(Usage(output=2), "dear")
    # The next answer's end, which says less of a kind than was reported: it fails, say.
    attempt.states({"cheap": Usage(input=1)}, Usage())

    # Each answer's tokens once, the second's never taken into what the first's end said.
    assert told[-1] == {
        "cheap": {"output": 9, "input": 1},
        "dear": {"output": 2},
        "own": {"output": 3},
    }


def test_what_an_end_says_is_still_going_on_stays_as_it_was_reported() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(output=4), "child")
    attempt.states(
        {"parent": Usage(output=3)},
        Usage(),
        {"child": Usage(output=4)},
        whole=True,
    )
    attempt.spends(Usage(output=4), "child")
    attempt.states({"child-later": Usage(output=8)}, Usage(), whole=True)

    # The child at its own name while it went on, and at the name its end gave it after.
    assert told[1] == {"child": {"output": 4}, "parent": {"output": 3}}
    assert told[-1] == {"child-later": {"output": 8}, "parent": {"output": 3}}


def test_one_hour_writes_said_after_their_writes_add_only_the_one_hour_part() -> None:
    attempt, told = _billed()

    attempt.spends(Usage(cache_write=100), "dear")
    attempt.states(
        {}, Usage({"cache_write": 100}, hour=40, tiered={"cache_write>200": 100})
    )

    assert told == [
        {"dear": {"cache_write": 100}},
        {"dear": {"cache_write": 100}, "own": {"1h": 40, "cache_write>200": 100}},
    ]


#: Reports of one attempt as it went, naming a model or none.
_REPORTS: list[tuple[Usage, str]] = [
    (Usage(output=2), "cheap"),
    (Usage(output=10), "cheap"),
    (Usage(output=3), ""),
    (Usage(output=1), "dear"),
]


@pytest.mark.parametrize("order", list(itertools.permutations(range(len(_REPORTS)))))
def test_what_an_attempt_is_charged_is_the_same_whatever_order_it_was_reported_in(
    order: tuple[int, ...],
) -> None:
    attempt, told = _billed()

    for at in order:
        usage, model = _REPORTS[at]
        attempt.spends(usage, model)
    # And its end: nine at `cheap`, and seven more at models it does not tell apart.
    attempt.states({"cheap": Usage(output=9)}, Usage(output=7))

    assert told[-1] == {
        "cheap": {"output": 12.0},
        "dear": {"output": 1.0},
        "own": {"output": 3.0},
    }
