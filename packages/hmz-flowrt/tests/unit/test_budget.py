"""`hmz.flows.Usage` and `Budget`, as a flow that makes or keeps one itself has them."""

from __future__ import annotations

import datetime
import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pydantic
import pytest

from hmz.flows import Budget, Usage

if TYPE_CHECKING:
    from collections.abc import Mapping


def test_a_usage_is_nothing_until_said_otherwise() -> None:
    usage = Usage()

    assert usage.duration == datetime.timedelta(0)
    assert (usage.cost, usage.output_tokens, usage.api_equivalent) == (0.0, 0, 0.0)
    assert usage.cost_complete
    assert usage.cost_accounted


def test_neither_can_be_changed_nor_takes_what_it_does_not_know() -> None:
    usage, budget = Usage(cost=1.0), Budget(cost=1)

    with pytest.raises(pydantic.ValidationError, match="frozen"):
        usage.cost = 2.0
    with pytest.raises(pydantic.ValidationError, match="frozen"):
        budget.cost = 2
    for kind in (Usage, Budget):
        with pytest.raises(pydantic.ValidationError, match="Extra inputs"):
            kind.model_validate({"cost": 1, "turns": 1})
    assert (usage.cost, budget.cost) == (1.0, 1)


@pytest.mark.parametrize(
    ("given", "flags"),
    [
        ({}, (True, True)),
        ({"cost_complete": False}, (False, False)),
        (MappingProxyType({"cost_complete": False}), (False, False)),
        ({"cost_accounted": False}, (False, False)),
        ({"cost_complete": False, "cost_accounted": True}, (False, True)),
    ],
)
def test_a_usage_claims_no_more_than_was_said_of_how_well_its_cost_is_known(
    given: Mapping[str, Any], flags: tuple[bool, bool]
) -> None:
    usage = Usage.model_validate(given)

    assert (usage.cost_complete, usage.cost_accounted) == flags


def test_a_cost_that_is_complete_is_accounted_too() -> None:
    with pytest.raises(pydantic.ValidationError, match="implies"):
        Usage(cost_complete=True, cost_accounted=False)


def test_a_usage_survives_json() -> None:
    usage = Usage(
        duration=datetime.timedelta(seconds=3),
        cost=math.inf,
        output_tokens=9,
        cost_complete=False,
        cost_accounted=True,
        api_equivalent=2.5,
    )

    assert Usage.model_validate_json(usage.model_dump_json()) == usage
