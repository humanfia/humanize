"""`hmz.model`: the refusals every layer names, a flag's items, and a duration as written."""

from __future__ import annotations

import datetime

import pytest

from hmz.daemon._internal.model import (
    BUDGET,
    KEY,
    AgentSpecError,
    BudgetSpecError,
    EnvSpecError,
    ParamSpecError,
    Refused,
    SpecError,
    flag_items,
    parse_duration,
)


def test_a_refusal_is_a_value_error_with_a_code_and_data() -> None:
    refused = Refused("no such flow", code=404, data={"flow": "ghost"})
    assert isinstance(refused, ValueError)
    assert str(refused) == "no such flow"
    assert (refused.code, refused.data) == (404, {"flow": "ghost"})


def test_a_refusal_made_here_has_code_zero_and_no_data() -> None:
    refused = Refused("bad line")
    assert (refused.code, refused.data) == (0, {})


def test_spec_errors_are_value_errors() -> None:
    for kind in (AgentSpecError, EnvSpecError, ParamSpecError, BudgetSpecError):
        assert issubclass(kind, SpecError)
    assert issubclass(SpecError, ValueError)
    assert issubclass(BudgetSpecError, ParamSpecError)


# ---------------------------------------------------------------------------- flags


@pytest.mark.parametrize(
    ("values", "items"),
    [
        ([], []),
        (["a=1"], ["a=1"]),
        (["a=1,b=2", "c=3"], ["a=1", "b=2", "c=3"]),
        (["a=1, b=2"], ["a=1", "b=2"]),
        (["tags=a,b,c"], ["tags=a,b,c"]),
        (["a=1,budget.cost=5"], ["a=1", "budget.cost=5"]),
        (["a=1,budget.graceful.cost=no"], ["a=1", "budget.graceful.cost=no"]),
        (["m=x/g[context=1m,effort=high]"], ["m=x/g[context=1m,effort=high]"]),
    ],
)
def test_a_flags_items_split_only_before_a_key(
    values: list[str], items: list[str]
) -> None:
    assert list(flag_items(values, "-p", ParamSpecError)) == items


def test_an_empty_item_is_refused_as_the_flag_says() -> None:
    with pytest.raises(EnvSpecError, match="-e '': an item is empty"):
        list(flag_items(["a=1", ""], "-e", EnvSpecError))


def test_a_key_is_a_word_or_a_limit_of_the_budget() -> None:
    assert BUDGET == "budget"
    for key in ("rounds", "my-key", "budget.cost", "budget.graceful.cost"):
        assert KEY.fullmatch(key)
    for key in ("1x", "", "a.b"):
        assert not KEY.fullmatch(key)


# ------------------------------------------------------------------------ durations


@pytest.mark.parametrize(
    ("text", "seconds"),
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
def test_parse_duration_reads(text: str, seconds: float) -> None:
    assert parse_duration(text) == datetime.timedelta(seconds=seconds)


@pytest.mark.parametrize(
    ("text", "says"),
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
def test_parse_duration_refuses(text: str, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        parse_duration(text)
