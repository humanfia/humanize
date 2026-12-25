"""`hmz.model.accounts`: what an account is, what a way still asks, and how an effort is said."""

from __future__ import annotations

import datetime

import pytest

from hmz.daemon._internal.model.accounts import (
    AUTO,
    Asked,
    Provider,
    Way,
    asks,
    env,
    name_refused,
    overdue,
    written,
)


@pytest.mark.parametrize(("effort", "said"), [("", AUTO), ("high", "high")])
def test_no_rung_is_written_auto(effort: str, said: str) -> None:
    assert written(effort) == said


def test_what_is_still_to_be_asked_leaves_out_answers_and_fixed_values() -> None:
    way = Way(
        "gateway",
        "a gateway",
        asks=(
            Asked("TOKEN", "the token", secret=True),
            Asked("URL", "its URL"),
            Asked("REGION", "where", fixed="us"),
            Asked("PROJECT", "which project"),
        ),
    )

    assert asks(way, {"TOKEN": "t", "URL": ""}) == ["URL", "PROJECT"]


def test_variables_of_your_own_are_read_off_the_lines_they_were_typed_as() -> None:
    said = "\n# a comment\n A = 1 \nB=two=three\n\nEMPTY=\n"

    assert env(said) == {"A": "1", "B": "two=three", "EMPTY": ""}


@pytest.mark.parametrize("said", ["NOEQUALS", "=value", "  = x"])
def test_a_line_that_is_not_a_variable_is_refused(said: str) -> None:
    with pytest.raises(ValueError, match="is not NAME=VALUE"):
        env(said)


def test_an_account_is_variables_of_your_own_unless_it_says_otherwise() -> None:
    one = Provider("claude", "work")

    assert (one.way, dict(one.env), one.args, one.made) == ("env", {}, (), "")


@pytest.mark.parametrize("name", ["work", "a.b-c_1", "9"])
def test_a_name_that_is_one_plain_path_component_is_a_name(name: str) -> None:
    assert name_refused(name) == ""


@pytest.mark.parametrize("name", ["", "..", ".hidden", "team/a", "a b", "-x"])
def test_a_name_that_is_not_says_why(name: str) -> None:
    assert "is not a valid account name" in name_refused(name)


def _stamp(when: datetime.datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize(
    ("ago", "due"),
    [
        (datetime.timedelta(days=6), False),
        (datetime.timedelta(days=8), True),
    ],
)
def test_a_moment_as_asked_is_overdue_after_a_week(
    ago: datetime.timedelta, due: bool
) -> None:
    assert overdue(_stamp(datetime.datetime.now(datetime.UTC) - ago)) is due


@pytest.mark.parametrize("when", ["", "yesterday"])
def test_never_or_an_unreadable_moment_is_overdue(when: str) -> None:
    assert overdue(when)
