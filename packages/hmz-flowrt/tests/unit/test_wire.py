"""Values too large for a line, moved out of a message and put back.

INV-FLOW-006 and REQ-FLOW-018, held against shapes of every kind.
"""

from __future__ import annotations

import base64
import copy
import json
import random
import string
from importlib.resources import files
from typing import Any

import pytest

from hmz.flows.wire import Fault, Shape, Shapes, encode, fit, named

FLOW = Shapes(files("hmz.flows").joinpath("shapes.json"))

#: Members of every kind of place, one within another.
SHAPE = Shape(
    {
        "members": {
            "text": "text",
            "data": "bytes",
            "words": {"item": "text"},
            "env": {"rest": "text"},
            "listed": {"item": {"members": {"name": "text"}}},
            "either": {"holds": "text", "members": {"name": "text"}},
        }
    }
)


def there_and_back(value: dict[str, Any], shape: Shape, room: int) -> tuple[Any, int]:
    """What the other end reads of a value made to fit, and how long its line was."""
    said, moved = fit(value, shape, room)
    kept: dict[str, bytes] = {}
    for one in moved:
        blob = f"{len(kept):032x}"
        kept[blob] = one.data
        one.kept(blob)
    line = encode(said)
    read = json.loads(line)
    for one in named(read, shape):
        one.put(kept[one.id])
    return read, len(line)


def rough(chance: random.Random, depth: int = 3) -> Any:
    """Any JSON value, some of it named as a blob is."""
    kind = chance.randrange(8 if depth else 5)
    match kind:
        case 0:
            return chance.choice([None, True, False])
        case 1:
            return chance.randrange(-(10**9), 10**9)
        case 2:
            return chance.random()
        case 3 | 4:
            letters = string.ascii_letters + '"\\\n{}[]é漢🙂'
            return "".join(chance.choices(letters, k=chance.choice([0, 3, 300])))
        case 5:
            return [rough(chance, depth - 1) for _ in range(chance.randrange(4))]
        case 6:
            return {"$blob": rough(chance, depth - 1)}
        case _:
            names = chance.sample(["a", "b", "$blob", "kind"], chance.randrange(4))
            return {name: rough(chance, depth - 1) for name in names}


def test_what_fits_is_said_as_it_is() -> None:
    value = {"text": "one", "free": {"a": [1, None]}}

    assert fit(value, SHAPE, 1000) == (value, [])


def test_what_is_moved_reads_back_the_same() -> None:
    chance = random.Random(7)  # noqa: S311
    for _ in range(300):
        text = "".join(chance.choices('ab\n"é漢', k=chance.choice([1, 200, 4000])))
        value = {
            "text": text,
            "data": base64.b64encode(
                chance.randbytes(chance.choice([0, 9, 3000]))
            ).decode(),
            "words": [
                "w" * chance.choice([1, 900]) for _ in range(chance.randrange(5))
            ],
            "env": {"PATH": "p" * chance.choice([1, 900])},
            "listed": [{"name": text}, {"name": "x"}],
            "either": chance.choice(["e" * 800, {"name": "e" * 800}]),
            "free": rough(chance),
        }
        before = copy.deepcopy(value)

        read, longest = there_and_back(value, SHAPE, 2600)

        assert read == before
        assert value == before
        assert longest <= 2600


def test_a_value_that_looks_like_a_blobs_name_is_none() -> None:
    chance = random.Random(8)  # noqa: S311
    for _ in range(300):
        value = {"free": rough(chance), "other": rough(chance)}

        assert there_and_back(value, SHAPE, 100_000)[0] == value


def test_the_largest_goes_first() -> None:
    value = {"text": "a" * 500, "words": ["b" * 900, "c"]}

    said, moved = fit(value, SHAPE, 1000)

    assert [one.data for one in moved] == [b"b" * 900]
    assert said["text"] == "a" * 500


def test_many_small_parts_go_together_and_none_within_another() -> None:
    long = "é" * 40_000
    small: list[dict[str, Any]] = [{"name": "b" * 600} for _ in range(4000)]
    value = {
        "listed": [{"name": long}, *small, {"free": {"$blob": "mine"}}],
        "text": "t" * 900,
    }
    before = copy.deepcopy(value)

    said, moved = fit(value, SHAPE, 65536)

    assert (len(moved), said["text"]) == (1, "t" * 900)
    assert there_and_back(value, SHAPE, 65536)[0] == before
    assert value == before


def test_what_a_contract_decides_by_is_never_moved() -> None:
    said, moved = fit({"kind": "k" * 900}, FLOW.error(), 100)

    assert said == {"kind": "k" * 900}
    assert moved == []


def test_a_blob_that_is_not_as_named_is_a_conflict() -> None:
    said, moved = fit({"text": "a" * 900}, SHAPE, 400)
    moved[0].kept("b")
    one = named(said, SHAPE)[0]

    with pytest.raises(Fault) as refused:
        one.put(b"b" * 900)

    assert refused.value.kind == "Conflict"


def test_bytes_that_are_no_text_are_refused_where_text_stands() -> None:
    said, moved = fit({"data": base64.b64encode(b"\xff" * 900).decode()}, SHAPE, 400)
    moved[0].kept("b")
    read = {"text": said["data"]}

    with pytest.raises(Fault) as refused:
        named(read, SHAPE)[0].put(b"\xff" * 900)

    assert refused.value.kind == "InvalidParams"


def test_what_json_has_no_word_for_is_said_all_the_same() -> None:
    value = {"a": "x\ud800y", "b": [float("inf"), float("-inf"), float("nan")]}

    assert json.loads(encode(value)) == {
        "a": "x\ufffdy",
        "b": ["Infinity", "-Infinity", "NaN"],
    }


def test_the_contract_says_what_stands_where() -> None:
    assert FLOW.params("agent.run").member("prompt").holds == "text"
    assert FLOW.result("env.read").member("data").holds == "bytes"
    assert FLOW.result("flow.run").member("value").holds == "free"
    assert FLOW.params("call.begin").member("envs").member("any").holds == "text"
    assert FLOW.params("no.such").member("any").holds == "free"
