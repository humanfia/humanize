"""Every command has its page of protocol/cli/, and every page says the line its parser takes.

A command's page is where what it does is stated, so a command with none is one the protocol
says nothing of, and a page with no command is about something that is not there. Each page is
cut as Section 3.1 of protocol/cli/hmz.1.md has every page cut, opens with the summary
`hmz --help` lists the command by, and heads exactly the options its parser takes: an option
the parser takes and no page names is one nobody was told of, and one a page names that the
parser refuses is a line that page says works and does not.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import pytest

from hmz import cli
from hmz.cli import tree
from hmz.runtime.runner import read_line

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.cli.tree import Command

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "protocol" / "cli"

#: The sections of every page, in order (Section 3.1.4 of hmz.1.md).
SECTIONS = (
    "NAME",
    "SYNOPSIS",
    "DESCRIPTION",
    "OPTIONS",
    "EXIT STATUS",
    "ENVIRONMENT",
    "FILES",
    "STANDARD STREAMS",
    "EXAMPLES",
    "SEE ALSO",
    "REFERENCES",
)

#: `hmz internal` is hmz calling itself, and so no interface of the protocol's.
UNPAGED = frozenset({"internal"})

#: A code span holding one option, as an OPTIONS heading spells it.
_OPTION = re.compile(r"`(-{1,2}[A-Za-z0-9][\w-]*)`")


def _commands() -> list[str]:
    return sorted(set(cli.summaries()) - UNPAGED)


def _page(name: str) -> Path:
    return PAGES / ("hmz.1.md" if name == "hmz" else f"hmz-{name}.1.md")


def _paged() -> list[str]:
    return sorted(
        "hmz"
        if path.name == "hmz.1.md"
        else path.name.removeprefix("hmz-")[: -len(".1.md")]
        for path in PAGES.glob("*.1.md")
    )


def _section(text: str, title: str) -> str:
    """What stands under one `## N. TITLE` of a page, up to the next."""
    found = re.search(
        rf"^## \d+\. {re.escape(title)}\n(.*?)(?=^## |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert found is not None, f"no section {title}"
    return found[1]


def _headed(name: str) -> set[str]:
    """Every option the OPTIONS section of a page heads."""
    options = _section(_page(name).read_text("utf-8"), "OPTIONS")
    return {
        option
        for heading in re.findall(r"^#{3,4} .*$", options, re.MULTILINE)
        for option in _OPTION.findall(heading)
    }


def _options(parser: argparse.ArgumentParser) -> Iterator[str]:
    """Every option string a parser and the parsers under it take."""
    for action in parser._actions:  # noqa: SLF001 -- argparse keeps its actions nowhere else
        yield from action.option_strings
        # The parsers of the commands under it, where it is the action that holds them.
        held: object = action.choices
        if isinstance(held, dict):
            for under in cast("dict[str, object]", held).values():
                if isinstance(under, argparse.ArgumentParser):
                    yield from _options(under)


class _Built(Exception):  # noqa: N818 -- named for what happened
    """Stops a command at the moment its parser is asked to read its line."""

    def __init__(self, parser: argparse.ArgumentParser) -> None:
        super().__init__()
        self.parser = parser


def _built(
    monkeypatch: pytest.MonkeyPatch, reads: Callable[[], object]
) -> argparse.ArgumentParser:
    """The parser a command builds for its own line, taken before it reads any of it."""

    def caught(self: argparse.ArgumentParser, *_: Any, **__: Any) -> NoReturn:
        raise _Built(self)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", caught)
    try:
        reads()
    except _Built as built:
        return built.parser
    pytest.fail("the command read its line without a parser")


def _declared(path: tuple[str, ...], command: Command) -> Iterator[str]:
    yield from _options(tree.parser(path, command))
    for one in command.commands:
        yield from _declared((*path, one.name), one)


def _accepted(name: str, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """Every option string the line of `hmz` or of one of its commands takes."""
    if name == "hmz":
        # `--version` is read before the parser is built, and taken only as the whole line.
        return {
            *_options(_built(monkeypatch, lambda: cli.main(["--help"]))),
            "--version",
        }
    if name in cli.COMMANDS:
        # `hmz exec` asks about error reports before it reads its line; the line alone is wanted.
        reads = read_line if name == "exec" else cli.COMMANDS[name][0]
        return set(_options(_built(monkeypatch, lambda: reads([]))))
    return set(_declared((name,), tree.commands()[name]))


def test_every_command_has_its_page_and_every_page_a_command() -> None:
    assert set(_paged()) - {"hmz"} == set(_commands())


@pytest.mark.parametrize("name", ["hmz", *_commands()])
def test_a_page_has_the_sections_of_every_page_in_order(name: str) -> None:
    text = _page(name).read_text("utf-8")

    assert re.findall(r"^## .*$", text, re.MULTILINE) == [
        f"## {number}. {title}" for number, title in enumerate(SECTIONS, 1)
    ]
    assert text.startswith(f"# {'hmz' if name == 'hmz' else f'hmz-{name}'}(1)\n")


@pytest.mark.parametrize("name", _commands())
def test_a_page_is_named_with_the_summary_its_command_is_listed_by(name: str) -> None:
    named = _section(_page(name).read_text("utf-8"), "NAME").strip()

    assert named == f"hmz-{name} - {cli.summaries()[name]}"


@pytest.mark.parametrize("name", ["hmz", *_commands()])
def test_a_page_heads_exactly_the_options_its_parser_takes(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = _accepted(name, monkeypatch)
    headed = _headed(name)

    assert not taken - headed, "options the parser takes that the page does not head"
    assert not headed - taken, "options the page heads that the parser does not take"
