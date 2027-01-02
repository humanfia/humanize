"""A flow reference read as hmz-run(1) GRAMMAR writes it, by the table the daemon reads too.

`packages/hmz-daemon/tests/tables/flow_refs.json` holds examples of every rule of the grammar,
`flow_refs_corpus.json` beside it random texts with what this parser answered: the daemon's
parser reads both and must answer the same.

Run as a script with `--write` to write the corpus anew from random texts.
"""

from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path
from typing import Any

import pytest

from hmz.flows import FlowRefError
from hmz.flows._internal.flowrefs import GITHUB, FlowId, FlowRef, parse

#: Where the tables both parsers read are.
TABLES = Path(__file__).resolve().parents[3] / "hmz-daemon/tests/tables"

#: Examples of every rule, each with what it is read as, or null.
TABLE = TABLES / "flow_refs.json"

#: Random texts, each with what it is read as, or null.
CORPUS = TABLES / "flow_refs_corpus.json"

#: Characters of the category Cf that every Unicode since 6.3 has.
CF = "\u00ad\u061c\u200b\u200c\u200d\u200e\u200f\u202a\u202e\u2060\u2066\u2069\ufeff"

#: Characters of the category Cc.
CC = "\x00\x01\t\n\r\x1b\x7f\x80\x85\x9f"

#: What the random texts are made of: every character some rule treats apart, and others.
ALPHABET = (
    "abcxyzABZ0129._-~/:@{}^?*[\\ +#$%é字ا\u2028" + CF + CC + "............//////:::@@@"
)


def answer(text: str) -> dict[str, Any] | None:
    """What `text` is read as, as the tables write it."""
    try:
        ref = parse(text)
    except FlowRefError:
        return None
    flow = ref.id
    return {
        "kind": ref.kind,
        "path": ref.path,
        "host": flow and flow.host,
        "repository": flow and flow.repository,
        "directory": flow and flow.directory,
        "version": flow and flow.version,
        "entry": ref.entry,
    }


@pytest.mark.parametrize(
    "row",
    json.loads(TABLE.read_text(encoding="utf-8")),
    ids=lambda row: ascii(row["text"]),
)
def test_a_text_of_the_table_is_read_as_the_table_says(row: dict[str, Any]) -> None:
    """One reading of a reference, here and in the daemon, from one table."""
    assert answer(row["text"]) == row["ref"], row.get("note")


def test_the_table_holds_every_kind_and_every_refusal() -> None:
    rows = json.loads(TABLE.read_text(encoding="utf-8"))
    kinds = {row["ref"]["kind"] if row["ref"] else None for row in rows}
    assert kinds == {"own", "path", "id", None}
    assert len({row["text"] for row in rows}) == len(rows)


def test_a_random_text_is_read_as_the_daemon_reads_it() -> None:
    """The corpus the daemon's parser is held to, read here the same."""
    rows = json.loads(CORPUS.read_text(encoding="utf-8"))
    assert len(rows) >= 1000
    differ = [row for row in rows if answer(row["text"]) != row["ref"]]
    assert not differ, differ[:5]


def test_a_refusal_names_the_text_with_its_controls_escaped() -> None:
    with pytest.raises(FlowRefError) as refused:
        parse("./x\x1b[2J")
    assert "\x1b" not in str(refused.value)
    assert "\\x1b" in str(refused.value)


def test_a_refused_entry_of_a_path_says_a_trailing_slash_keeps_the_colon() -> None:
    with pytest.raises(FlowRefError, match=r"\./a:b c/"):
        parse("./a:b c")


def test_a_text_no_utf_8_can_hold_is_refused() -> None:
    with pytest.raises(FlowRefError):
        parse("./a\udc80")


@pytest.mark.parametrize("text", [None, 1, b"./x"])
def test_what_is_no_text_is_refused(text: object) -> None:
    with pytest.raises(FlowRefError):
        parse(text)  # pyright: ignore[reportArgumentType]


# What the grammar writes, drawn at random.

LOWER = "abcdefghijklmnopqrstuvwxyz"
ALNUM = LOWER + "0123456789"
SEGMENT = LOWER + LOWER.upper() + "0123456789._-~"
ENTRY = LOWER + LOWER.upper() + "0123456789_"


def _word(
    chance: random.Random, first: str, rest: str, last: str, most: int = 6
) -> str:
    size = chance.randint(0, most)
    if size == 0:
        return chance.choice(first)
    middle = "".join(chance.choice(rest) for _ in range(size - 1))
    return chance.choice(first) + middle + chance.choice(last)


def _segment(chance: random.Random, github: bool) -> str:
    while True:
        one = "".join(chance.choice(SEGMENT) for _ in range(chance.randint(1, 8)))
        if (
            one in {".", "..", ".git"}
            or one.startswith("-")
            or (github and one.startswith("~"))
        ):
            continue
        return one


def _host(chance: random.Random) -> str:
    while True:
        labels = [
            _word(chance, ALNUM, ALNUM + "-", ALNUM)
            for _ in range(chance.randint(0, 3))
        ]
        port = ":" + "".join(
            chance.choice("0123456789") for _ in range(chance.randint(1, 5))
        )
        if chance.random() < 0.5 or not labels:
            labels.append(_word(chance, LOWER, ALNUM + "-", ALNUM))
            host = ".".join(labels) + (port if chance.random() < 0.3 else "")
        else:
            host = ".".join(labels) + port
        if host.partition(":")[0] != GITHUB and host.count(".") + host.count(":") > 0:
            return host


def _version(chance: random.Random) -> str:
    while True:
        parts = [
            "".join(
                chance.choice(SEGMENT + "@{}!é字") for _ in range(chance.randint(1, 6))
            )
            for _ in range(chance.randint(1, 3))
        ]
        one = "/".join(parts)
        try:
            parse(f"{GITHUB}/o/r@{one}")
        except FlowRefError:
            continue
        return one


def flow_ref(chance: random.Random) -> FlowRef:
    """A reference the grammar writes, at random."""
    entry = (
        _word(chance, ENTRY, ENTRY + ".-", ENTRY + ".-")
        if chance.random() < 0.5
        else None
    )
    kind = chance.choice(["own", "path", "id", "id"])
    if kind == "own":
        return FlowRef("own", entry or "main")
    if kind == "path":
        start = chance.choice([".", "..", "./", "../", "/", "~/"])
        text = "" if start in {".", ".."} else _path_text(chance)
        return FlowRef("path", entry, path=start + text)
    if chance.random() < 0.4:
        segments = [_segment(chance, True) for _ in range(chance.randint(2, 5))]
        if segments[1].endswith(".git"):
            segments[1] += "x"
        host, repository = GITHUB, "/".join(segments[:2])
        directory = "/".join(segments[2:]) or None
    else:
        host = _host(chance)
        repository = "/".join(
            _segment(chance, False) for _ in range(chance.randint(1, 3))
        )
        directory = (
            "/".join(_segment(chance, False) for _ in range(chance.randint(1, 3)))
            if chance.random() < 0.5
            else None
        )
    version = _version(chance) if chance.random() < 0.5 else None
    return FlowRef("id", entry, id=FlowId(host, repository, directory, version))


def _path_text(chance: random.Random) -> str:
    text = "".join(
        chance.choice("abc/ :.@é字" + CF) for _ in range(chance.randint(0, 10))
    )
    # A `:` after the last `/` would be read as an entry.
    if ":" in text.rpartition("/")[2]:
        text += "/"
    return text


def _mutated(chance: random.Random, text: str) -> str:
    chars = list(text)
    for _ in range(chance.randint(1, 3)):
        at = chance.randint(0, len(chars))
        how = chance.random()
        if how < 0.4 or not chars:
            chars.insert(at, chance.choice(ALPHABET))
        elif how < 0.7:
            del chars[min(at, len(chars) - 1)]
        else:
            chars[min(at, len(chars) - 1)] = chance.choice(ALPHABET)
    return "".join(chars)


def texts(chance: random.Random, count: int) -> list[str]:
    """Random texts: references, references changed a little, and noise."""
    out: list[str] = []
    while len(out) < count:
        how = chance.random()
        if how < 0.4:
            out.append(str(flow_ref(chance)))
        elif how < 0.8:
            out.append(_mutated(chance, str(flow_ref(chance))))
        else:
            size = chance.randint(0, 20)
            out.append("".join(chance.choice(ALPHABET) for _ in range(size)))
    return out


def _seeded() -> tuple[random.Random, int]:
    seed = int.from_bytes(os.urandom(8))
    return random.Random(seed), seed  # noqa: S311 -- texts to read, no secret


def test_a_reference_the_grammar_writes_is_read_back_as_itself() -> None:
    """What the grammar writes is read back as itself."""
    chance, seed = _seeded()
    for _ in range(2000):
        ref = flow_ref(chance)
        assert parse(str(ref)) == ref, (seed, ref)


def test_a_text_that_is_read_is_written_back_as_it_was() -> None:
    """Nothing is lost or changed in reading."""
    chance, seed = _seeded()
    read = 0
    for text in texts(chance, 4000):
        try:
            ref = parse(text)
        except FlowRefError:
            continue
        read += 1
        assert str(ref) == text, (seed, text)
        assert parse(str(ref)) == ref, (seed, text)
    assert read >= 100, seed


def test_no_text_raises_but_a_refusal() -> None:
    chance, seed = _seeded()
    for text in texts(chance, 4000):
        try:
            parse(text)
        except FlowRefError:
            pass
        except Exception as error:  # noqa: BLE001
            pytest.fail(f"{seed}: {text!r} raised {error!r}")


def write_corpus(count: int = 1600) -> None:
    """Writes the corpus anew: random texts and what this parser reads them as."""
    chance = random.Random()  # noqa: S311 -- texts to read, no secret
    rows = [
        {"text": text, "ref": answer(text)}
        for text in dict.fromkeys(texts(chance, count))
    ]
    CORPUS.write_text(
        "[\n"
        + ",\n".join(json.dumps(row, ensure_ascii=True) for row in rows)
        + "\n]\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        sys.exit("usage: test_flow_refs.py --write")
    write_corpus()
