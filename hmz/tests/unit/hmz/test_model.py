"""`hmz.model`: the refusals every layer names, and a duration as a person writes one."""

from __future__ import annotations

import datetime

import pytest

from hmz.model import (
    AgentSpecError,
    BudgetSpecError,
    EnvSpecError,
    ParamSpecError,
    Refused,
    SpecError,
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
