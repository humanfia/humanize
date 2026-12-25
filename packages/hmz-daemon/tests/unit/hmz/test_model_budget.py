"""`hmz.model.budget`: a budget, what was spent, what stops a run, and `-p` read."""

from __future__ import annotations

import copy
import datetime
import math
import pickle
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pydantic
import pytest

from hmz.daemon._internal.model import BudgetSpecError, ParamSpecError
from hmz.daemon._internal.model.budget import (
    Budget,
    BudgetExceeded,
    FlowException,
    FlowRuntimeError,
    Graceful,
    Usage,
    parse_budget,
    parse_params,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

# --------------------------------------------------------------------------------- Budget


@pytest.mark.parametrize(
    "limits",
    [
        {"duration": datetime.timedelta(minutes=5)},
        {"cost": 1.5},
        {"output_tokens": 0},
        {"cost": math.inf, "graceful": False},
    ],
)
def test_a_budget_sets_at_least_one_limit(limits: dict[str, Any]) -> None:
    budget = Budget(**limits)
    assert budget.model_dump(exclude_unset=True) == limits


def test_a_budget_finishes_its_turn_unless_told_otherwise() -> None:
    assert Budget(cost=1).graceful is True
    assert Budget(cost=1).graces == Graceful()


def test_a_budget_is_graceful_limit_by_limit() -> None:
    budget = Budget(cost=1, graceful=Graceful(cost=False))

    assert budget.graces == Graceful(duration=True, cost=False, output_tokens=True)
    assert Budget(cost=1, graceful=False).graces == Graceful(
        duration=False, cost=False, output_tokens=False
    )
    assert Budget.model_validate_json(budget.model_dump_json()) == budget
    assert Budget.model_validate({"cost": 1, "graceful": {"cost": False}}) == budget


@pytest.mark.parametrize("flag", [True, False])
def test_a_budget_reads_three_graces_that_agree_as_one(flag: bool) -> None:
    graces = Graceful(duration=flag, cost=flag, output_tokens=flag)

    assert Budget(cost=1, graceful=graces).graceful is flag


def test_graceful_refuses_a_limit_it_does_not_know() -> None:
    with pytest.raises(pydantic.ValidationError):
        Graceful.model_validate({"turns": False})


@pytest.mark.parametrize(
    "limits",
    [
        {},
        {"graceful": False},
        {"cost": -1},
        {"output_tokens": -1},
        {"duration": datetime.timedelta(seconds=-1)},
        {"cost": 1, "turns": 3},
    ],
)
def test_a_budget_refuses_no_limit_or_a_negative_one(limits: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        Budget(**limits)


def test_a_budget_cannot_be_changed() -> None:
    budget = Budget(cost=1)
    with pytest.raises(pydantic.ValidationError):
        budget.cost = 2


def test_an_unlimited_budget_survives_json() -> None:
    written = Budget(cost=math.inf).model_dump_json()
    assert '"Infinity"' in written
    assert Budget.model_validate_json(written).cost == math.inf


# ---------------------------------------------------------------------------------- Usage


def test_usage_starts_at_nothing() -> None:
    assert Usage() == Usage(duration=datetime.timedelta(0), cost=0.0, output_tokens=0)


def test_usage_cannot_be_changed_nor_take_more() -> None:
    usage = Usage(cost=1.0)
    with pytest.raises(pydantic.ValidationError):
        usage.cost = 2.0
    with pytest.raises(pydantic.ValidationError):
        Usage.model_validate({"turns": 1})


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
def test_usage_claims_no_more_than_was_said_of_how_well_it_is_known(
    given: Mapping[str, Any], flags: tuple[bool, bool]
) -> None:
    usage = Usage.model_validate(given)
    assert (usage.cost_complete, usage.cost_accounted) == flags


def test_usage_complete_is_accounted_too() -> None:
    with pytest.raises(pydantic.ValidationError, match="implies"):
        Usage(cost_complete=True, cost_accounted=False)


def test_usage_survives_json() -> None:
    usage = Usage(
        duration=datetime.timedelta(seconds=3), cost=math.inf, output_tokens=9
    )
    assert Usage.model_validate_json(usage.model_dump_json()) == usage


# ----------------------------------------------------------------------------- the errors


def test_a_spent_budget_is_a_flow_runtime_error_and_so_a_flow_exception() -> None:
    assert BudgetExceeded.__bases__ == (FlowRuntimeError,)
    assert FlowRuntimeError.__bases__ == (FlowException,)
    assert FlowException.__bases__ == (Exception,)
    assert BudgetExceeded("spent").own is False


@pytest.mark.parametrize("error", [FlowException, FlowRuntimeError, BudgetExceeded])
def test_each_error_pickles_and_copies_as_itself(error: type[Exception]) -> None:
    raised = error("what went wrong")
    for again in (
        pickle.loads(pickle.dumps(raised)),  # noqa: S301 -- what this test pickled itself
        copy.copy(raised),
        copy.deepcopy(raised),
    ):
        assert type(again) is error
        assert again.args == raised.args


# ------------------------------------------------------------------------------ -p


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], {}),
        (["rounds=3"], {"rounds": "3"}),
        (["rounds=3", "name=x"], {"rounds": "3", "name": "x"}),
        (["rounds=3,name=x"], {"rounds": "3", "name": "x"}),
        (["rounds=3, name=x"], {"rounds": "3", "name": "x"}),
        (["tags=a,b,c"], {"tags": "a,b,c"}),
        (["empty="], {"empty": ""}),
        (["eq=a=b"], {"eq": "a=b"}),
        (["rounds=3,budget.cost=5"], {"rounds": "3"}),
        (["my-key=1"], {"my-key": "1"}),
    ],
)
def test_parse_params_reads_each_key(
    values: list[str], expected: dict[str, str]
) -> None:
    assert parse_params(values) == expected


@pytest.mark.parametrize(
    ("values", "says"),
    [
        (["rounds"], "expected <key>=<value>"),
        (["=3"], "expected <key>=<value>"),
        (["1x=3"], "expected <key>=<value>"),
        ([""], "an item is empty"),
        (["budget=5"], "a limit at a time"),
        (["a=1", "a=2"], "given twice"),
    ],
)
def test_parse_params_refuses(values: list[str], says: str) -> None:
    with pytest.raises(ParamSpecError, match=says):
        parse_params(values)


# --------------------------------------------------------------------------- budget


def test_parse_budget_is_none_without_a_limit() -> None:
    assert parse_budget(["rounds=3"]) is None
    assert parse_budget([]) is None


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["budget.cost=5"], Budget(cost=5)),
        (["budget.cost=$2.5"], Budget(cost=2.5)),
        (["budget.cost=inf"], Budget(cost=math.inf)),
        (["budget.duration=1h"], Budget(duration=datetime.timedelta(hours=1))),
        (["budget.output_tokens=200k"], Budget(output_tokens=200_000)),
        (["budget.output_tokens=1.5m"], Budget(output_tokens=1_500_000)),
        (["budget.output_tokens=1_000"], Budget(output_tokens=1000)),
        (["budget.cost=1,budget.graceful=no"], Budget(cost=1, graceful=False)),
        (["budget.cost=1", "budget.graceful=ON"], Budget(cost=1, graceful=True)),
        (["rounds=3,budget.cost=1"], Budget(cost=1)),
        (
            ["budget.cost=1,budget.graceful.cost=false"],
            Budget(cost=1, graceful=Graceful(cost=False)),
        ),
        (["budget.cost=1,budget.graceful.cost=yes"], Budget(cost=1)),
        (
            ["budget.cost=1,budget.graceful=no", "budget.graceful.duration=yes"],
            Budget(cost=1, graceful=Graceful(cost=False, output_tokens=False)),
        ),
    ],
)
def test_parse_budget_reads(values: list[str], expected: Budget) -> None:
    assert parse_budget(values) == expected


@pytest.mark.parametrize(
    ("values", "says"),
    [
        (["budget.speed=1"], "not a limit"),
        (["budget.cost=free"], "not a valid USD cost"),
        (["budget.cost=-1"], "not a valid USD cost"),
        (["budget.cost=nan"], "not a valid USD cost"),
        (["budget.output_tokens=lots"], "not a valid token count"),
        (["budget.output_tokens=1.0001k"], "whole number of tokens"),
        (["budget.graceful=maybe"], "true or false"),
        (["budget.duration=soon"], "budget.duration"),
        (["budget.graceful=yes"], "at least one of"),
        (["budget.graceful.speed=no"], "not a limit"),
        (["budget.graceful.cost=maybe"], "true or false"),
    ],
)
def test_parse_budget_refuses(values: list[str], says: str) -> None:
    with pytest.raises(BudgetSpecError, match=says):
        parse_budget(values)


def test_parse_budget_refuses_an_unreadable_param_as_a_param() -> None:
    with pytest.raises(ParamSpecError):
        parse_budget(["nothing"])
