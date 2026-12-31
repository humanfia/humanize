"""The port ledger says of each test of the Python daemon where it is held now, and says it truly.

`packages/hmz-daemon/tests/port-ledger.tsv` has a row for each file of tests there was at commit
3c92922b0, as docs/maintainer/tests.md says. What a row names now is looked for in this tree, and
its counts are those of the names it lists. The files of that commit are not read, which a
shallow checkout has none of: that a row counts and names the tests its file had is not held here.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import cache
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "packages/hmz-daemon/tests/port-ledger.tsv"

HEADER = [
    "file at 3c92922b0", "tests", "state", "now in", "gone", "not ported", "which",
]  # fmt: skip

STATES = {"restored", "ported", "gone"}

#: The parts of `which`, each by the words it begins with.
PART = re.compile(r"; (?=gone, for |not ported: |held: )")

#: A test, and in brackets what of it alone is gone, or not ported.
NAMED = re.compile(r"(test_\w+)( \([^()]*\))?")

DEFINED = re.compile(r"\b(?:def|fn) (\w+)")

#: Where the tests of today are.
PLACES = (
    "packages/*/src/**/*",
    "packages/hmz-drivers/_kit/**/*",
    "packages/hmz-drivers/*/*_driver/**/*",
    "packages/*/tests/**/*",
    "tests/**/*",
)


class Which(NamedTuple):
    """What the last column of a row says."""

    gone: list[str]
    """The tests whose subject is no more."""
    unported: list[str]
    """Those nothing holds."""
    parts: list[str]
    """Those of which only the part in the brackets behind them is gone or not ported."""
    held: dict[str, list[str]]
    """Those of another name now, each with what holds it."""


class Row(NamedTuple):
    """A row of the ledger."""

    file: str
    tests: int
    state: str
    now: list[str]
    gone: int
    unported: int
    which: Which


def _which(said: str) -> Which:
    which = Which([], [], [], {})
    for part in PART.split(said) if said else ():
        if part.startswith("held: "):
            for one in part.removeprefix("held: ").split(", "):
                name, _, by = one.partition(" by ")
                assert re.fullmatch(r"test_\w+", name), one
                assert by, one
                assert name not in which.held, one
                which.held[name] = by.split(" and ")
            continue
        named = re.fullmatch(
            rf"(gone, for .+?|not ported): ({NAMED.pattern}(?: |$))+", part
        )
        assert named, part
        whole = which.unported if named[1] == "not ported" else which.gone
        for name, part_of_it in NAMED.findall(part[len(named[1]) + 2 :]):
            (which.parts if part_of_it else whole).append(name)
    return which


def _rows(text: str) -> list[Row]:
    header, *lines = text.removesuffix("\n").split("\n")
    assert header.split("\t") == HEADER
    rows: list[Row] = []
    for line in lines:
        file, tests, state, now, gone, unported, which = line.split("\t")
        rows.append(
            Row(
                file,
                int(tests),
                state,
                now.split(),
                int(gone),
                int(unported),
                _which(which),
            )
        )
    return rows


@cache
def _ledger() -> list[Row]:
    return _rows(LEDGER.read_text(encoding="utf-8"))


@cache
def _defines(file: Path) -> frozenset[str]:
    """The functions a file of Rust or Python has."""
    return frozenset(DEFINED.findall(file.read_text(encoding="utf-8")))


@cache
def _called() -> dict[str, list[Path]]:
    """The files of today that may hold a test, by their names without a directory."""
    called: dict[str, list[Path]] = {}
    for glob in PLACES:
        for file in ROOT.glob(glob):
            if file.suffix in {".rs", ".py", ".json"}:
                called.setdefault(file.name, []).append(file)
    return called


def _holds(by: str, now: list[str]) -> bool:
    """Whether what a row says holds a test is there: a test of a file, a file, or a test alone.

    A file is named by the end of its path. A test alone is in one of the files the row says its
    tests are in now.
    """
    file, apart, name = by.rpartition("::")
    if apart:
        return any(
            name in _defines(one)
            for one in _called().get(file.rpartition("/")[2], ())
            if one.as_posix().endswith(f"/{file}")
        )
    if "." in name:
        return name in _called()
    places = {one.partition("::")[0] for one in now}
    return any(
        name in _defines(ROOT / one) for one in places if one.endswith((".rs", ".py"))
    )


def test_each_file_has_one_row_of_a_state_there_is() -> None:
    rows = _ledger()

    assert rows
    assert [
        file for file, n in Counter(one.file for one in rows).items() if n > 1
    ] == []
    assert [one.file for one in rows if one.state not in STATES] == []


def test_the_counts_are_of_the_tests_named() -> None:
    wrong = [
        one.file
        for one in _ledger()
        if (one.gone, one.unported) != (len(one.which.gone), len(one.which.unported))
        or one.gone + one.unported > one.tests
    ]

    assert not wrong, "\n".join(wrong)


def test_a_test_is_said_once_to_be_held_gone_or_not_ported() -> None:
    twice = [
        f"{one.file}: {name}"
        for one in _ledger()
        for name, times in Counter(
            [*one.which.gone, *one.which.unported, *one.which.held]
        ).items()
        if times > 1
    ]

    assert not twice, "\n".join(twice)


def test_a_test_that_is_gone_or_not_ported_is_in_no_file_of_its_row() -> None:
    there = [
        f"{row.file}: {name} in {one}"
        for row in _ledger()
        for one in sorted({one.partition("::")[0] for one in row.now})
        if one.endswith((".rs", ".py"))
        for name in [*row.which.gone, *row.which.unported]
        if name in _defines(ROOT / one)
    ]

    assert not there, "\n".join(there)


def test_a_state_is_what_its_row_says() -> None:
    """All of a gone row is gone and is nowhere, and no other row is so.

    What a restored one has left goes by its old names.
    """
    wrong = [
        f"{one.file}: {one.state}"
        for one in _ledger()
        if (one.state == "gone") != (one.gone == one.tests)
        or (one.state == "gone") != (not one.now)
        or (one.state == "restored" and one.which.held)
    ]

    assert not wrong, "\n".join(wrong)


def test_what_holds_a_test_now_is_there() -> None:
    lost = [
        f"{row.file}: {one}"
        for row in _ledger()
        for one in row.now
        if not (ROOT / one.partition("::")[0]).is_file()
        or (
            "::" in one
            and one.partition("::")[2] not in _defines(ROOT / one.partition("::")[0])
        )
    ]
    lost += [
        f"{row.file}: {name} by {by}"
        for row in _ledger()
        for name, held in row.which.held.items()
        for by in held
        if not _holds(by, row.now)
    ]

    assert not lost, "\n".join(lost)


def test_the_columns_are_read_as_they_are_written() -> None:
    said = (
        "gone, for it is no more: of nobody: test_a test_b (the last line alone) test_c; "
        "not ported: test_d; held: test_e by one.rs::two and three, test_f by four.json"
    )

    assert _which(said) == Which(
        ["test_a", "test_c"],
        ["test_d"],
        ["test_b"],
        {"test_e": ["one.rs::two", "three"], "test_f": ["four.json"]},
    )
    assert _which("") == Which([], [], [], {})
    here = Path(__file__)
    now = [here.relative_to(ROOT).as_posix()]
    assert _holds(f"{here.name}::_which", [])
    assert _holds(f"integration/{here.name}::_which", [])
    assert not _holds(f"elsewhere/{here.name}::_which", now)
    assert _holds("_which", now)
    assert _holds(here.name, [])
    assert not _holds(f"{here.name}::nothing_of_the_name", now)
    assert not _holds("nothing_of_the_name", now)
    assert not _holds("no_such_file.json", now)
