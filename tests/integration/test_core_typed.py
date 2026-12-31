"""A line typed after `-p` and a duration, read alike by each package that reads one."""

from __future__ import annotations

import datetime
import importlib
import math
from typing import Any

import pytest

from tests.support.core.copies import copies


@pytest.fixture(params=copies("model/budget", "cli", "sdk", "tui"))
def model(request: pytest.FixtureRequest) -> Any:
    return importlib.import_module(f"hmz.{request.param}._internal.model")


@pytest.fixture
def budget(model: Any) -> Any:
    return importlib.import_module(f"{model.__name__}.budget")


@pytest.mark.parametrize(
    ("values", "read"),
    [
        ([], {}),
        (["rounds=3", "name=x"], {"rounds": "3", "name": "x"}),
        (["rounds=3,name=x"], {"rounds": "3", "name": "x"}),
        (["rounds=3, name=x"], {"rounds": "3", "name": "x"}),
        (["tags=a,b,c"], {"tags": "a,b,c"}),
        (["empty="], {"empty": ""}),
        (["eq=a=b"], {"eq": "a=b"}),
        (["rounds=3,budget.cost=5"], {"rounds": "3"}),
        (["my-key=1"], {"my-key": "1"}),
        (["a.b=1"], None),
        (["rounds"], None),
        (["=3"], None),
        (["1x=3"], None),
        ([""], None),
        (["budget=5"], None),
        (["a=1", "a=2"], None),
    ],
)
def test_params_are_read_by_their_keys(
    model: Any, budget: Any, values: list[str], read: dict[str, str] | None
) -> None:
    if read is None:
        with pytest.raises(model.ParamSpecError):
            budget.parse_params(values)
    else:
        assert budget.parse_params(values) == read


HOUR = datetime.timedelta(hours=1)


@pytest.mark.parametrize(
    ("values", "limits", "ungraceful"),
    [
        (["budget.cost=5"], {"cost": 5}, ""),
        (["budget.cost=$2.5"], {"cost": 2.5}, ""),
        (["budget.cost=inf"], {"cost": math.inf}, ""),
        (["budget.duration=1h"], {"duration": HOUR}, ""),
        (["budget.output_tokens=200k"], {"output_tokens": 200_000}, ""),
        (["budget.output_tokens=1.5m"], {"output_tokens": 1_500_000}, ""),
        (["budget.output_tokens=1_000"], {"output_tokens": 1000}, ""),
        (["rounds=3,budget.cost=1"], {"cost": 1}, ""),
        (["budget.cost=1", "budget.graceful=ON"], {"cost": 1}, ""),
        (
            ["budget.cost=1,budget.graceful=no"],
            {"cost": 1},
            "duration cost output_tokens",
        ),
        (["budget.cost=1,budget.graceful.cost=false"], {"cost": 1}, "cost"),
        (["budget.cost=1,budget.graceful.cost=yes"], {"cost": 1}, ""),
        (
            ["budget.cost=1,budget.graceful=no", "budget.graceful.duration=yes"],
            {"cost": 1},
            "cost output_tokens",
        ),
    ],
)
def test_a_budget_is_read_a_limit_at_a_time(
    budget: Any, values: list[str], limits: dict[str, Any], ungraceful: str
) -> None:
    said = budget.parse_budget(values)
    named = ("duration", "cost", "output_tokens")
    assert {one: getattr(said, one) for one in named} == dict.fromkeys(named) | limits
    hard = [one for one in named if not getattr(said.graces, one)]
    assert hard == ungraceful.split()


def test_params_alone_are_no_budget(budget: Any) -> None:
    assert budget.parse_budget(["rounds=3"]) is None
    assert budget.parse_budget([]) is None


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        ("budget.speed=1", "not a limit"),
        ("budget.cost=free", "not a valid USD cost"),
        ("budget.cost=-1", "not a valid USD cost"),
        ("budget.cost=nan", "not a valid USD cost"),
        ("budget.output_tokens=lots", "not a valid token count"),
        ("budget.output_tokens=1.0001k", "whole number of tokens"),
        ("budget.graceful=maybe", "true or false"),
        ("budget.duration=soon", r"budget\.duration"),
        ("budget.graceful=yes", "at least one of"),
        ("budget.graceful.speed=no", "not a limit"),
        ("budget.graceful.cost=maybe", "true or false"),
    ],
)
def test_a_budget_that_is_none_is_refused(
    model: Any, budget: Any, typed: str, why: str
) -> None:
    with pytest.raises(model.BudgetSpecError, match=why):
        budget.parse_budget([typed])


@pytest.mark.parametrize(
    ("typed", "seconds"),
    [
        ("90", 90),
        ("1.5", 1.5),
        (" 0 ", 0),
        ("1h30m", 5400),
        ("2d", 172800),
        ("1w", 604800),
        ("90s", 90),
        ("1.5h", 5400),
        ("1H", 3600),
        ("PT1H30M", 5400),
        ("01:00:00", 3600),
    ],
)
def test_a_duration_is_read_however_it_is_written(
    model: Any, typed: str, seconds: float
) -> None:
    assert model.parse_duration(typed) == datetime.timedelta(seconds=seconds)


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        ("-5", "not a valid duration"),
        ("nan", "not a valid duration"),
        ("inf", "not a valid duration"),
        ("1h1h", "names a unit twice"),
        ("soon", "is not a duration"),
        ("-PT1H", "negative"),
        ("1e300", "too long"),
    ],
)
def test_a_duration_that_is_none_is_refused(model: Any, typed: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        model.parse_duration(typed)
