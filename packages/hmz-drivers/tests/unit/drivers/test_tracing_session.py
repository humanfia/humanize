"""What a collector keeps of a log: its records, cut to size, and what a slice is called."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers.tracing.session import (
    Action,
    label,
    mapping,
    records,
    summarize,
    text_of,
    title_of,
    truncate,
    wanted,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_a_byte_that_is_no_text_is_replaced_and_its_row_kept(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    log.write_bytes(b'{"a": "\xff"}\n[1, 2]\n\n{"b": 2}\n{"torn": ')

    assert list(records(log)) == [{"a": "\ufffd"}, {"b": 2}]


def test_what_follows_a_torn_row_is_read(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    log.write_text('{"a": 1}\n"[1, 2]"\n\n{"torn":\n{"c": 3}\n')

    assert list(records(log)) == [{"a": 1}, {"c": 3}]


@pytest.mark.parametrize("said", [[1], None, "x", 1])
def test_what_is_no_mapping_is_read_as_an_empty_one(said: Any) -> None:
    assert mapping({"a": 1}) == {"a": 1}
    assert mapping(said) == {}


@pytest.mark.parametrize(
    ("sessions", "extra", "is_wanted"),
    [
        (None, (), True),
        ((), (), False),
        (("claude:abc",), (), True),
        (("abc",), (), True),
        (("zz",), (), False),
        (("short",), ("shortened",), True),
    ],
)
def test_a_log_is_wanted_by_any_of_its_names(
    sessions: tuple[str, ...] | None, extra: tuple[str, ...], is_wanted: bool
) -> None:
    assert wanted(sessions, "claude:abcdef", *extra) is is_wanted


def test_a_session_is_titled_by_the_first_turn_that_was_told_something() -> None:
    actions = [
        Action("t", "tool", 0, 1, {"prompt": "not a turn"}),
        Action("t", "turn", 0, 1, {"prompt": "  "}),
        Action("t", "turn", 0, 1, {"prompt": "fix the\nbug"}),
    ]
    assert title_of("abc", actions) == "abc · fix the bug"
    assert title_of("abc", actions[:2]) == "abc"


def test_no_log_is_read_through_a_link(tmp_path: Path) -> None:
    """One an agent left where a CLI keeps its logs, at a log's name or on the way to it."""
    home, elsewhere = tmp_path / "home", tmp_path / "elsewhere"
    (home / "projects").mkdir(parents=True)
    elsewhere.mkdir()
    (home / "projects" / "own.jsonl").write_text('{"own": 1}\n')
    (elsewhere / "log.jsonl").write_text('{"secret": 1}\n')
    (home / "projects" / "left.jsonl").symlink_to(elsewhere / "log.jsonl")
    (home / "linked").symlink_to(elsewhere)

    assert list(records(home / "projects" / "own.jsonl")) == [{"own": 1}]
    assert list(records(home / "projects" / "left.jsonl")) == []
    assert list(records(home / "linked" / "log.jsonl")) == []


def test_a_text_and_a_list_are_cut_and_say_how_much_is_gone() -> None:
    assert truncate("x" * 4096) == "x" * 4096
    assert truncate("x" * 4100) == "x" * 4096 + "… (+4 chars)"
    assert truncate(list(range(32))) == list(range(32))
    assert truncate(list(range(40))) == [*range(32), "… (+8 items)"]
    assert truncate({1: ["abcd", 7]}, 2) == {"1": ["ab… (+2 chars)", 7]}


def test_a_name_is_one_line_and_cut() -> None:
    assert summarize("  a\n  b\tc ") == "a b c"
    assert summarize("x" * 96) == "x" * 96
    assert summarize("x" * 97) == "x" * 95 + "…"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, ""),
        ("plain", "plain"),
        (
            ["a", 3, {"text": "b"}, {"thinking": "c"}, {"output": ""}, {"x": 1}],
            "a\nb\nc",
        ),
        ([{"think": "t", "text": "x"}], "x"),
        ({"content": [{"text": "deep"}]}, "deep"),
        (12, "12"),
        (True, "true"),
    ],
)
def test_text_is_found_wherever_it_lies(content: Any, expected: str) -> None:
    assert text_of(content) == expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("ls  -la", "Bash: ls -la"),
        ("   ", "Bash"),
        ({"command": "make", "description": "build it"}, "Bash: build it"),
        ({"command": "make", "description": " "}, "Bash: make"),
        ({"other": "x"}, "Bash"),
        (None, "Bash"),
    ],
)
def test_a_tool_is_named_by_its_description_before_its_command(
    given: Any, expected: str
) -> None:
    assert label("Bash", given) == expected
