"""Every command has its man page in prot/cli/, and every page names the options its parser takes.

A command's page is its inbound contract, so a command with none is one the protocol says
nothing of, and a page with no command is about something that is not there. Each page is an
scdoc page of section 1 with the sections every page has, in order; it is named by the summary
`hmz --help` lists its command by, and its OPTIONS section names exactly the options the
command's parser takes: an option the parser takes that no page names is one nobody was told
of, and one a page names that the parser refuses is a line the page says works and does not.
`hmz(1)` lists the spellings of the release before that changed, which the code takes as their
new ones, and says nothing of any other.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import pytest
from jsonschema import Draft202012Validator

from hmz import cli
from hmz.cli import spellings, tree
from hmz.sdk import Hmz

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.cli.tree import Command

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "prot" / "cli"
SCHEMAS = PAGES / "schemas"

#: scdoc, found before a test can change `PATH`; the pages are checked with it where it is.
SCDOC = shutil.which("scdoc")

#: The sections of every page, in order.
SECTIONS = (
    "NAME",
    "SYNOPSIS",
    "DESCRIPTION",
    "OPTIONS",
    "EXIT STATUS",
    "ENVIRONMENT",
    "FILES",
    "EXAMPLES",
)

#: `hmz internal` is hmz calling itself, and so no interface of the protocol's.
UNPAGED = frozenset({"internal"})

#: An option at the start of a term line of OPTIONS, as scdoc sets it in bold.
_OPTION = re.compile(r"\*(-{1,2}[A-Za-z0-9][\w-]*)\*")

#: The title of a part of OPTIONS that names commands of its page's group: `install`, `list, show`.
_COMMANDS_TITLE = re.compile(r"[a-z][a-z-]*(?:, [a-z][a-z-]*)*")


def _commands() -> list[str]:
    return sorted(set(cli.summaries()) - UNPAGED)


def _page(name: str) -> Path:
    return PAGES / ("hmz.1.scd" if name == "hmz" else f"hmz-{name}.1.scd")


def _paged() -> list[str]:
    return sorted(
        "hmz"
        if path.name == "hmz.1.scd"
        else path.name.removeprefix("hmz-")[: -len(".1.scd")]
        for path in PAGES.glob("*.1.scd")
    )


def _section(text: str, title: str) -> str:
    """What stands under one `# TITLE` of a page, up to the next."""
    found = re.search(
        rf"^# {re.escape(title)}\n(.*?)(?=^# |\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert found is not None, f"no section {title}"
    return found[1]


def _terms(text: str) -> set[str]:
    """Every option a term line of a text of OPTIONS names."""
    return {
        option
        for term in re.findall(r"^\*-.*$", text, re.MULTILINE)
        for option in _OPTION.findall(term)
    }


def _named(name: str) -> set[str]:
    """Every option a term line of the OPTIONS section of a page names."""
    return _terms(_section(_page(name).read_text("utf-8"), "OPTIONS"))


def _parts(name: str) -> dict[str, set[str]]:
    """The options each `##` part of a page's OPTIONS names, by its title; none without parts."""
    chunks = re.split(
        r"^## (.*)$",
        _section(_page(name).read_text("utf-8"), "OPTIONS"),
        flags=re.MULTILINE,
    )
    titles = chunks[1::2]
    assert not titles or not _terms(chunks[0]), "an option before the first part"
    assert len(set(titles)) == len(titles), "two parts of one title"
    return {
        title: _terms(text) for title, text in zip(titles, chunks[2::2], strict=True)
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
        # `hmz run` asks about error reports before it reads its line; the line alone is wanted.
        reads = Hmz().read if name == "run" else cli.COMMANDS[name][0]
        return set(_options(_built(monkeypatch, lambda: reads([]))))
    return set(_declared((name,), tree.commands()[name]))


def _named_in(text: str) -> list[tuple[str, ...]]:
    """Every command line a text of `hmz(1)` names in bold, as its words after `hmz`."""
    return [tuple(line.split()) for line in re.findall(r"\*hmz ([^*]+)\*", text)]


def _words_in(text: str) -> list[str]:
    """Every word a text of `hmz(1)` names in bold alone, a command under a group."""
    return re.findall(r"\*([\w-]+)\*", text)


def _old_spellings() -> dict[tuple[str, ...], tuple[str, ...]]:
    """The old spellings `hmz(1)` lists, each with its new one, as words after `hmz`.

    Each entry is old spellings and their new ones in order; or an old group with the commands
    it had, its new group "with the same" (but those it says are renamed, `*a* being *b*`) or
    with the commands under the new group in the same order, and those that went elsewhere
    (`; *a* and *b* are *hmz x a* and *hmz y b*`).
    """
    listed = _section(_page("hmz").read_text("utf-8"), "DESCRIPTION")
    listed = listed[listed.index("## Old spellings") :]
    found: dict[tuple[str, ...], tuple[str, ...]] = {}
    for term, lines in re.findall(r"^(\*hmz .*)\n((?:\t.*\n)+)", listed, re.MULTILINE):
        said = " ".join(line.strip() for line in lines.splitlines()).removesuffix(".")
        said, _, went = said.partition("; ")
        news, _, under = said.partition(" with ")
        olds, _, had = term.partition(" with ")
        old, new = _named_in(olds), _named_in(news)
        if not had:
            found.update(zip(old, new, strict=True))
            continue
        moved, _, to = went.partition(" are ")
        away = dict(zip(_words_in(moved), _named_in(to), strict=True))
        kept = [one for one in _words_in(had) if one not in away]
        if under.startswith("the same"):
            renamed = dict(re.findall(r"\*([\w-]+)\* being \*([\w-]+)\*", under))
            names = [renamed.get(one, one) for one in kept]
        else:
            names = _words_in(under)
        ((group,), (into,)) = old, new
        found[group] = into
        found.update(
            {
                (*group, one): (*into, name)
                for one, name in zip(kept, names, strict=True)
            }
        )
        found.update({(*group, one): path for one, path in away.items()})
    return found


def test_every_command_has_its_page_and_every_page_a_command() -> None:
    assert set(_paged()) - {"hmz"} == set(_commands())


def test_the_code_takes_exactly_the_old_spellings_hmz_lists() -> None:
    assert _old_spellings() == spellings.OLD


@pytest.mark.parametrize("old", sorted(spellings.OLD), ids=" ".join)
def test_an_old_spelling_and_its_new_one_write_the_same_help(
    old: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    new = spellings.OLD[old]
    written: list[str] = []
    for line in ([*new, "--help"], [*old, "--help"], ["help", *old]):
        try:
            status = cli.main(line)
        except SystemExit as done:
            status = done.code
        assert status == 0
        written.append(capsys.readouterr().out)

    assert written[1] == written[2] == written[0]


@pytest.mark.parametrize("name", _paged())
def test_a_page_has_the_sections_of_every_page_in_order(name: str) -> None:
    text = _page(name).read_text("utf-8")

    assert re.findall(r"^# (.*)$", text, re.MULTILINE) == list(SECTIONS)
    assert text.startswith(f"{'hmz' if name == 'hmz' else f'hmz-{name}'}(1)\n")


@pytest.mark.parametrize("name", _commands())
def test_a_page_is_named_with_the_summary_its_command_is_listed_by(name: str) -> None:
    named = _section(_page(name).read_text("utf-8"), "NAME").strip()

    assert named == f"hmz-{name} - {cli.summaries()[name]}"


@pytest.mark.parametrize("name", ["hmz", *_commands()])
def test_a_page_names_exactly_the_options_its_parser_takes(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = _accepted(name, monkeypatch)
    named = _named(name)

    assert not taken - named, "options the parser takes that the page does not name"
    assert not named - taken, "options the page names that the parser does not take"


@pytest.mark.parametrize("name", _commands())
def test_a_page_parted_by_its_commands_names_the_options_of_each_in_its_part(
    name: str,
) -> None:
    """Each part of OPTIONS titled by commands of the page's group names their options.

    Titled `install` or `list, show`, each part names exactly the options of the commands its
    title names, and every command of the group is in one part. A page parted by prose, such
    as `epic`'s "On a host", is held by its options as a whole.
    """
    declared = tree.commands()
    under = (
        {one.name: one for one in declared[name].commands} if name in declared else {}
    )
    parts = _parts(name)
    # A title of commands is written as they are typed, lower case; one of prose is not.
    if not any(_COMMANDS_TITLE.fullmatch(title) for title in parts):
        return
    named = [word for title in parts for word in title.split(", ")]

    assert sorted(named) == sorted(under), "a part of no command, or a command in none"
    for title, options in parts.items():
        taken = set[str]().union(
            *(_declared((name, word), under[word]) for word in title.split(", "))
        )

        assert options == taken, f"## {title}"


@pytest.mark.skipif(SCDOC is None, reason="scdoc is not installed")
@pytest.mark.parametrize("name", _paged())
def test_a_page_is_read_by_scdoc(name: str) -> None:
    assert SCDOC is not None
    with _page(name).open("rb") as page:
        done = subprocess.run([SCDOC], stdin=page, capture_output=True, check=False)

    assert done.returncode == 0, done.stderr.decode()


@pytest.mark.parametrize(
    "path", sorted(SCHEMAS.glob("*.schema.json")), ids=lambda p: p.name
)
def test_a_schema_is_json_schema(path: Path) -> None:
    Draft202012Validator.check_schema(json.loads(path.read_text("utf-8")))


@pytest.mark.parametrize("name", _paged())
def test_a_schema_a_page_names_is_there(name: str) -> None:
    named = re.findall(
        r"prot/cli/schemas/([\w.-]+\.schema\.json)", _page(name).read_text("utf-8")
    )

    assert all((SCHEMAS / one).is_file() for one in named), named
