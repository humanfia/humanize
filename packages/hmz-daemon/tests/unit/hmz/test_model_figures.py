"""`hmz.model.figures`: how a run's figures are said."""

from __future__ import annotations

import pytest

from hmz.daemon._internal.model.figures import (
    KINDS,
    lasting,
    money,
    short,
    sized,
    thousands,
)


def test_the_kinds_of_token_come_in_the_order_they_are_drawn() -> None:
    assert KINDS == ("input", "output", "cache_read", "cache_write", "reasoning")


@pytest.mark.parametrize(
    ("count", "said"),
    [
        (0, "0"),
        (999, "999"),
        (999.4, "999"),
        (1000, "1.0k"),
        (12_345, "12.3k"),
        (999_999, "1000.0k"),
        (1_000_000, "1.00M"),
        (2_345_678, "2.35M"),
    ],
)
def test_thousands_abbreviates_once_a_count_stops_fitting(
    count: float, said: str
) -> None:
    assert thousands(count) == said


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0, "0s"),
        (59.9, "59s"),
        (60, "1m00s"),
        (61.5, "1m01s"),
        (3599, "59m59s"),
        (3600, "1h00m"),
        (3 * 3600 + 5 * 60 + 59, "3h05m"),
    ],
)
def test_lasting_reads_like_a_clock(seconds: float, said: str) -> None:
    assert lasting(seconds) == said


@pytest.mark.parametrize(
    ("agent", "said"),
    [
        ("ClaudeCodeAgent#abcdef", "claude#abcd"),
        ("CodexCLI#12", "codex#12"),
        ("KimiAgent#xyz9", "kimi#xyz9"),
        ("builder", "builder"),
        ("a-very-long-agent-name-indeed", "a-very-long-agen"),
    ],
)
def test_short_cuts_an_agent_name_down(agent: str, said: str) -> None:
    assert short(agent) == said


@pytest.mark.parametrize(
    ("dollars", "shown"),
    [
        (0, "$0.00"),
        (-1, "$0.00"),
        (0.00012, "$0.0001"),
        (0.0099, "$0.0099"),
        (0.01, "$0.01"),
        (1.234, "$1.23"),
        (99.99, "$99.99"),
        (100, "$100"),
        (12345.6, "$12,346"),
        (float("nan"), "$?"),
        (float("inf"), "$?"),
    ],
)
def test_money(dollars: float, shown: str) -> None:
    assert money(dollars) == shown


@pytest.mark.parametrize(
    ("count", "said"),
    [
        (0, "0 B"),
        (999, "999 B"),
        (1000, "1.0 kB"),
        (1400, "1.4 kB"),
        (912_000, "912 kB"),
        (1_400_000, "1.4 MB"),
        (12_000_000, "12 MB"),
        (5 * 10**12, "5.0 TB"),
        (5 * 10**15, "5000 TB"),
    ],
)
def test_a_size_is_three_digits_and_a_unit(count: int, said: str) -> None:
    assert sized(count) == said
