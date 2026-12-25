"""Lines: NDJSON, one compact JSON object in UTF-8 and a line feed."""

import json
from pathlib import Path

import pytest

from hmz.daemon._internal.rpc import LONGEST, LineError, Lines, encode


def test_a_line_is_compact_json_then_a_line_feed() -> None:
    assert encode({"a": 1, "b": [1, 2]}) == b'{"a":1,"b":[1,2]}\n'


def test_a_line_feed_inside_a_string_is_escaped() -> None:
    line = encode({"text": "one\ntwo"})
    assert line.count(b"\n") == 1
    assert json.loads(line) == {"text": "one\ntwo"}


def test_non_ascii_is_written_as_itself_and_other_values_as_text() -> None:
    line = encode({"name": "日本", "path": Path("/tmp/x")})
    assert "日本".encode() in line
    assert json.loads(line) == {"name": "日本", "path": "/tmp/x"}


def test_a_float_that_is_not_finite_is_written_as_its_text() -> None:
    line = encode(
        {"at": Path("/x"), "n": [float("nan"), float("inf")], "d": {"m": -float("inf")}}
    )
    assert json.loads(line, parse_constant=pytest.fail) == {
        "at": "/x",
        "n": ["NaN", "Infinity"],
        "d": {"m": "-Infinity"},
    }


def test_a_cycle_is_still_not_encoded() -> None:
    cycle: dict[str, object] = {"n": float("nan")}
    cycle["self"] = cycle
    with pytest.raises(ValueError, match="Circular"):
        encode(cycle)


def test_every_line_comes_out_once_and_in_order_however_it_is_split() -> None:
    stream = b"".join(encode({"n": n}) for n in range(5))
    for size in (1, 3, 7, len(stream)):
        lines = Lines()
        out: list[bytes] = []
        for at in range(0, len(stream), size):
            out.extend(lines.feed(stream[at : at + size]))
        assert [json.loads(p)["n"] for p in out] == list(range(5))


def test_a_partial_line_waits_for_the_rest() -> None:
    line = encode({"a": 1})
    lines = Lines()
    assert lines.feed(line[:-1]) == []
    assert lines.feed(line[-1:]) == [line[:-1]]


def test_an_empty_line_is_handed_out_as_it_is() -> None:
    assert Lines().feed(b"\n{}\n") == [b"", b"{}"]


def test_the_longest_line_is_accepted() -> None:
    lines = Lines()
    assert lines.feed(b" " * LONGEST) == []
    assert lines.feed(b"\n") == [b" " * LONGEST]


def test_a_longer_line_is_refused_after_the_lines_ahead_of_it() -> None:
    with pytest.raises(LineError) as refused:
        Lines().feed(b"{}\n" + b" " * (LONGEST + 1) + b"\n")
    assert refused.value.whole == [b"{}"]


def test_a_longer_line_is_refused_before_its_line_feed_arrives() -> None:
    lines = Lines()
    assert lines.feed(b" " * LONGEST) == []
    with pytest.raises(LineError):
        lines.feed(b" ")


def test_a_line_longer_than_a_reader_accepts_is_not_encoded() -> None:
    with pytest.raises(LineError):
        encode({"a": "x" * LONGEST})
