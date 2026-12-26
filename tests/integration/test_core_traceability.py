"""Every requirement and invariant of `protocol/` is named by a test, and by one that can hold it.

Read here from the tests' own text, in whichever language they are written: an id counts where a
test names it in its name, its body, or the comment that stands right above it, and not where
only the head of a file does. Held to `protocol/<unit>/behavior.md`:

- each `REQ-*` and `INV-*` stated there is named by a test;
- each id that anything of the repository names is stated there;
- each invariant whose `Verification` is `pbt` is named by a test that draws at random, and has
  a hundred draws or more.

That a test names a requirement does not prove that it fails where the requirement is broken.
"""

from __future__ import annotations

import ast
import re
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]

#: What the contract states and no test names yet. It may only shrink: an id is taken out with
#: the test that names it, and none is put in.
AWAITED: frozenset[str] = frozenset(
    {
        "INV-CLI-001",
        "INV-CLI-002",
        "INV-COGANCHOR-001",
        "INV-COGANCHOR-002",
        "INV-DESKTOP-001",
        "INV-SDK-001",
        "INV-SDKJS-001",
        "INV-TUI-001",
        "REQ-CLI-001",
        "REQ-CLI-002",
        "REQ-CLI-003",
        "REQ-CLI-004",
        "REQ-CLI-012",
        "REQ-COGANCHOR-002",
        "REQ-COGANCHOR-003",
        "REQ-COGANCHOR-004",
        "REQ-COGANCHOR-015",
        "REQ-CON-007",
        "REQ-DAEMON-045",
        "REQ-DAEMON-046",
        "REQ-DAEMON-047",
        "REQ-DAEMON-048",
        "REQ-DAEMON-049",
        "REQ-DESKTOP-001",
        "REQ-DESKTOP-002",
        "REQ-ENVDRV-001",
        "REQ-FLOW-034",
        "REQ-HRNDRV-028",
        "REQ-HRNDRV-029",
        "REQ-SDK-001",
        "REQ-SDK-002",
        "REQ-SDKJS-001",
        "REQ-SDKJS-002",
        "REQ-TUI-001",
        "REQ-TUI-002",
    }
)

#: How few draws a property may be held by.
TRIALS = 100

#: How many proptest draws where it is not told.
PROPTEST = 256

#: What is no source of the repository's own under `packages/` and `tests/`.
SKIPPED = frozenset({"node_modules", "target", "vendor", "__pycache__", ".venv"})

#: An id as prose spells it, and as the name of a test does.
ID = re.compile(
    r"(?<![A-Za-z0-9])(REQ|INV)[-_]([A-Za-z]+)[-_](\d{3})(?!\d)"
    r"|(?<![A-Za-z0-9])(req|inv)_([a-z]+)_(\d{3})(?!\d)"
)

STATED = re.compile(
    r"^### (?:Requirement|Invariant): ((?:REQ|INV)-[A-Z]+-\d{3}) ", re.MULTILINE
)

DRAWS = re.compile(
    r"\b(?:proptest!|TestRunner|StdRng|random\.Random|seeded\(\)|rng\b|dice\b)"
)

#: The turns of a loop, and the cases a property is configured to be tried with.
LOOPS = re.compile(
    r"\bin range\((?:[^(),]+, )?([\w]+)\)|\bin (?:\w+\.\.)=?(\w+)"
    r"|\bparametrize\([^\n]*?\b(?:range\()?(\w+)\)+$"
)
CASES = re.compile(r"\b(?:with_cases\(|cases: )(\w+)")


class Test(NamedTuple):
    """One test: where it is, and all that is said of it and by it."""

    __test__ = False

    at: str
    text: str


def _ids(text: str) -> set[str]:
    found: set[str] = set()
    for one in ID.finditer(text):
        kind, unit, number = (part for part in one.groups() if part)
        found.add(f"{kind}-{unit}-{number}".upper())
    return found


@cache
def _stated() -> dict[str, str]:
    """Each id of the contract, with how it says it is to be verified."""
    stated: dict[str, str] = {}
    for file in sorted(ROOT.glob("protocol/*/behavior.md")):
        whole = file.read_text(encoding="utf-8")
        heads = list(STATED.finditer(whole))
        for head, after in zip(heads, [*heads[1:], None], strict=True):
            assert head[1] not in stated, f"{head[1]} is stated twice"
            said = whole[head.end() : after.start() if after else len(whole)]
            how = re.search(r"\*\*Verification:\*\* `(\w+)`", said)
            stated[head[1]] = how[1] if how else ""
    return stated


@cache
def _sources() -> tuple[Path, ...]:
    return tuple(
        file
        for top in ("packages", "tests")
        for file in sorted((ROOT / top).rglob("*"))
        if file.suffix in {".rs", ".py", ".mjs", ".js", ".ts"}
        and not SKIPPED.intersection(file.relative_to(ROOT).parts)
        and file != Path(__file__)
        and file.is_file()
    )


def _above(lines: list[str], at: int, marks: tuple[str, ...]) -> int:
    """Where the comments and attributes that stand right on line `at` begin."""
    while at > 0 and lines[at - 1].lstrip().startswith(marks):
        at -= 1
    return at


def _python(text: str) -> Iterator[tuple[str, str]]:
    lines = text.split("\n")
    for node in ast.walk(ast.parse(text)):
        if isinstance(
            node, ast.FunctionDef | ast.AsyncFunctionDef
        ) and node.name.startswith("test_"):
            first = min([node.lineno, *(one.lineno for one in node.decorator_list)]) - 1
            yield (
                node.name,
                "\n".join(lines[_above(lines, first, ("#",)) : node.end_lineno]),
            )


def _braced(lines: list[str], at: int) -> int:
    """The line after the one that closes what line `at` opens, as rustfmt and prettier indent."""
    indent = lines[at][: len(lines[at]) - len(lines[at].lstrip())]
    if lines[at].rstrip().endswith(("}", ";")):
        return at + 1
    for end in range(at + 1, len(lines)):
        if re.match(rf"{indent}\}}", lines[end]):
            return end + 1
    return len(lines)


def _rust(text: str) -> Iterator[tuple[str, str]]:
    lines = text.split("\n")
    drawn = [
        (at, _braced(lines, at))
        for at, line in enumerate(lines)
        if re.match(r"\s*(?:proptest::)?proptest! \{", line)
    ]
    for at, line in enumerate(lines):
        named = re.match(r"\s*(?:pub )?(?:async )?fn (\w+)", line)
        if named is None:
            continue
        first = _above(lines, at, ("///", "//", "#["))
        if not any(re.match(r"\s*#\[(?:\w+::)*test\b", one) for one in lines[first:at]):
            continue
        whole = lines[first : _braced(lines, at)]
        for start, end in drawn:
            if start < at < end:
                told = CASES.search("\n".join(lines[start:first]))
                whole.insert(0, f"proptest! cases: {told[1] if told else PROPTEST}")
        yield named[1], "\n".join(whole)


def _script(text: str) -> Iterator[tuple[str, str]]:
    lines = text.split("\n")
    for at, line in enumerate(lines):
        named = re.match(r"\s*(?:await )?(?:t\.)?(?:test|it)\((['\"`])(.*?)\1", line)
        if named is not None:
            first = _above(lines, at, ("//", "*", "/*"))
            yield named[2], "\n".join(lines[first : _braced(lines, at)])


@cache
def _tests() -> tuple[Test, ...]:
    reads = {".py": _python, ".rs": _rust}
    return tuple(
        Test(f"{file.relative_to(ROOT).as_posix()}::{name}", said)
        for file in _sources()
        if file.suffix == ".rs" or "tests" in file.relative_to(ROOT).parts
        for name, said in reads.get(file.suffix, _script)(
            file.read_text(encoding="utf-8")
        )
    )


def _named() -> dict[str, list[Test]]:
    named: dict[str, list[Test]] = {}
    for test in _tests():
        for one in _ids(test.text):
            named.setdefault(one, []).append(test)
    return named


def _whole(test: Test) -> str:
    """What a test says, with the helpers of its own file that it calls and no further."""
    text = (ROOT / test.at.partition("::")[0]).read_text(encoding="utf-8")
    lines = text.split("\n")
    called = set(re.findall(r"\b(\w+)\(", test.text))
    more = [
        "\n".join(lines[at : _braced(lines, at)])
        for at, line in enumerate(lines)
        if (one := re.match(r"(?:pub )?(?:async )?fn (\w+)", line)) and one[1] in called
    ]
    return "\n".join([test.text, *more])


def _trials(test: Test) -> int:
    """How often a test draws: the cases it is run with, or its loops, one inside another."""
    text = (ROOT / test.at.partition("::")[0]).read_text(encoding="utf-8")
    constants = dict(
        re.findall(
            r"^\s*(?:const )?([A-Z_]+)(?:: \w+)? = (?:range\()?([\d_]+)",
            text,
            re.MULTILINE,
        )
    )

    def number(word: str) -> int:
        said = re.sub(r"_?[ui](?:\d+|size)$", "", constants.get(word, word))
        return int(said.replace("_", "")) if re.fullmatch(r"[\d_]+", said) else 1

    whole = _whole(test)
    most = max((number(one) for one in CASES.findall(whole)), default=1)
    params, around = 1, list[tuple[int, int]]()
    for line in whole.split("\n"):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        around = [one for one in around if one[0] < indent]
        for loop in LOOPS.finditer(line):
            turns = number(next(part for part in loop.groups() if part))
            if "parametrize" in loop[0]:
                params *= turns
            else:
                around.append((indent, turns))
        times = params
        for _, turns in around:
            times *= turns
        most = max(most, times)
    return most


def test_every_id_of_the_contract_is_named_by_a_test() -> None:
    missing = sorted(_stated().keys() - _named().keys() - AWAITED)

    assert not missing, f"no test names {missing}"


def test_an_id_awaited_is_one_no_test_names() -> None:
    known = _stated()

    assert sorted(AWAITED - known.keys()) == [], "awaited, and in no contract"
    assert sorted(AWAITED & _named().keys()) == [], (
        "named by a test now: take them out of AWAITED"
    )


def test_every_id_named_is_one_of_the_contract() -> None:
    known = _stated().keys()
    strange = {
        f"{file.relative_to(ROOT).as_posix()}: {one}"
        for file in _sources()
        for one in _ids(file.read_text(encoding="utf-8")) - known
    }

    assert not strange, "\n".join(sorted(strange))


@pytest.mark.parametrize(
    "one", sorted(one for one, how in _stated().items() if how == "pbt")
)
def test_a_property_is_held_by_draws_at_random(one: str) -> None:
    if one in AWAITED:
        pytest.skip("no test names it yet")
    tests = _named().get(one, [])
    drawing = {test.at: _trials(test) for test in tests if DRAWS.search(_whole(test))}

    assert max(drawing.values(), default=0) >= TRIALS, (
        f"{one} is named by {[test.at for test in tests]}, of which "
        f"{drawing or 'none'} draw at random"
    )


def test_the_reading_finds_tests_as_they_are_written() -> None:
    rust = """
/// REQ-A-001: said above.
#[tokio::test(flavor = "multi_thread")]
async fn one() {
    for _ in 0..20 {
        for _ in 0..5u32 {}
    }
}

// REQ-A-002: of a helper, not a test.
fn helper() {
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// INV-A-003
    #[test]
    fn drawn(a in any::<u8>()) {
    }
}
"""
    found = dict(_rust(rust))
    assert {name: _ids(said) for name, said in found.items()} == {
        "one": {"REQ-A-001"},
        "drawn": {"INV-A-003"},
    }
    assert found["drawn"].startswith("proptest! cases: 128\n")
    python = '# REQ-A-001\n@mark\ndef test_a():\n    """REQ-A-002"""\n\n\n# REQ-A-003\n\nx = 1\n'
    assert _ids(dict(_python(python))["test_a"]) == {"REQ-A-001", "REQ-A-002"}
    script = (
        "// REQ-A-001\ntest('inv_a_002', () => {\n  // REQ-A-003\n})\n// REQ-A-004\n"
    )
    assert [(name, sorted(_ids(said))) for name, said in _script(script)] == [
        ("inv_a_002", ["INV-A-002", "REQ-A-001", "REQ-A-003"])
    ]
