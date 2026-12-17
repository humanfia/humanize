"""Every command has its man page in prot/cli/, and every page names the options its parser takes.

A command's page is its inbound contract, so a command with none is one the protocol says
nothing of, and a page with no command is about something that is not there. Each page is an
scdoc page of section 1 with the sections every page has, in order; it is named by the summary
`hmz --help` lists its command by, and its OPTIONS section names exactly the options the
command's parser takes: an option the parser takes that no page names is one nobody was told
of, and one a page names that the parser refuses is a line the page says works and does not.

The command line of #1235 is specified ahead of its code. Until a page's command is written, the
page is held instead to each command of the code it takes over (`AHEAD`): its options, and its
summary where the page keeps it, but for exactly the differences recorded beside it. Every test
fails on any other difference, and on an entry left once its command is written.
"""

from __future__ import annotations

import argparse
import contextlib
import io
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
from hmz.cli.commands.secrets import DAEMON
from hmz.runtime.runner import read_line
from hmz.words import t

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.cli.tree import Command

ROOT = Path(__file__).resolve().parents[3]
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

#: The pages ahead of their code, each with what it takes over of the code: today's commands,
#: by their lines, which it is held to until its own command is written. A page that takes over
#: more than one command parts its OPTIONS into a `##` part for each, titled as the key says; one
#: that takes over one has a single part, `""`. A part takes over a whole command, or some of the
#: commands of one group that two pages share. A page whose command the code has already takes it
#: over too.
AHEAD: dict[str, dict[str, tuple[str, ...]]] = {
    "account": {"": ("accounts",)},
    "aside": {"": ("btw",)},
    "daemon": {"": ("daemon",)},
    "driver": {"env": ("env-drivers",), "harness": ("harness-drivers",)},
    "epic": {"On a host": ("epic",), "Kept by the daemon": ("runs",)},
    "flow": {
        "list, show, backends, check, setup, fork": ("flows",),
        "install": ("flowverses install",),
        "rm": ("flowverses uninstall",),
    },
    "flowverse": {
        "": (
            "flowverses list",
            "flowverses show",
            "flowverses add",
            "flowverses fetch",
            "flowverses remove",
        )
    },
    "notice": {"": ("notices",)},
    "remote": {"": ("daemons",)},
    "run": {"": ("exec",)},
    "runtime": {"": ("runtimes",)},
    "secret": {"": ("daemon secrets",)},
    "skill": {"": ("skills",)},
    "workspace": {"": ("workspaces",)},
}

#: The new summary of each page of `AHEAD` that keeps none of the summaries it takes over.
#: Those it takes over are held as they are, in `TAKEN_NAMES`.
AHEAD_NAMES = {
    "daemon": "run, reach and install this machine's daemon",
    "driver": "list, install and remove env drivers and harness drivers",
    "epic": "start, follow and steer epics, and list, read back, export and import them",
    "flow": "list flows, show what one declares, check and set up an epic, and install flows",
    "flowverse": "list, add, fetch and remove the flowverses flows are installed from",
    "secret": "list, create, rotate and revoke the secrets that admit clients",
}

#: The summaries the pages of `AHEAD_NAMES` take over, as the code lists them until then.
TAKEN_NAMES = {
    "daemon": "run, reach and install this machine's daemon, and keep its secrets",
    "daemon secrets": "list, generate, rotate and revoke the secrets that admit clients",
    "env-drivers": "list, install and remove env drivers",
    "epic": "start, follow and steer an epic held by this daemon",
    "flows": "list flows, show what one declares, check and set up an epic",
    "flowverses": "add flowverses and install, update and uninstall their flows",
    "harness-drivers": "list, install and remove harness drivers",
    "runs": "list, read back, export and import epics, and total their spend",
}

#: The commands that read their own line and have declared commands under them, as the tree
#: knows them: where a line under one is found.
_VIEWS = {"daemon": DAEMON}


#: An option at the start of a term line of OPTIONS, as scdoc sets it in bold.
_OPTION = re.compile(r"\*(-{1,2}[A-Za-z0-9][\w-]*)\*")


def _commands() -> list[str]:
    return sorted(set(cli.summaries()) - UNPAGED)


def _lines() -> list[str]:
    """Every line `AHEAD` takes over, in order."""
    return [
        line for parts in AHEAD.values() for lines in parts.values() for line in lines
    ]


def _found(line: str) -> tuple[tuple[str, ...], Command]:
    """A command under another, found as its line is: down the groups from the top."""
    words = line.split()
    top = _VIEWS if words[0] in _VIEWS else tree.commands()
    path, command, _ = tree.named(words, top)
    assert list(path) == words, f"no command {line} any more"
    return path, command


def _head(line: str) -> str:
    """The command at the top of a line."""
    return line.split(maxsplit=1)[0]


def _owner(line: str) -> str:
    """Whose summary a line taken over is listed under: its command, or a group under a view."""
    return line if _head(line) in _VIEWS else _head(line)


def _summary(name: str) -> str:
    """The summary a command of the code is listed by."""
    if " " in name:
        return t(_found(name)[1].summary)
    return cli.summaries()[name]


def _taken_over() -> set[str]:
    """The commands at the top of the code that the pages of `AHEAD` take over from others."""
    return {
        _head(line)
        for page, parts in AHEAD.items()
        for lines in parts.values()
        for line in lines
        if _head(line) not in (page, *_VIEWS)
    }


def _parts(name: str) -> dict[str, set[str]]:
    """The options each `##` part of a page's OPTIONS names; one part, `""`, where it has none."""
    options = _section(_page(name).read_text("utf-8"), "OPTIONS")
    chunks = re.split(r"^## (.*)$", options, flags=re.MULTILINE)
    titles = chunks[1::2]

    def named(text: str) -> set[str]:
        return {
            option
            for term in re.findall(r"^\*-.*$", text, re.MULTILINE)
            for option in _OPTION.findall(term)
        }

    if not titles:
        return {"": named(chunks[0])}
    assert not named(chunks[0]), "an option before the first part"
    assert len(set(titles)) == len(titles), "two parts of one title"
    return {
        title: named(text) for title, text in zip(titles, chunks[2::2], strict=True)
    }


def _held() -> list[str]:
    """The pages held to their own command: every page but `hmz` and those of `AHEAD`."""
    return sorted(set(_paged()) - {"hmz"} - set(AHEAD))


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


def _named(name: str) -> set[str]:
    """Every option a term line of the OPTIONS section of a page names."""
    options = _section(_page(name).read_text("utf-8"), "OPTIONS")
    return {
        option
        for term in re.findall(r"^\*-.*$", options, re.MULTILINE)
        for option in _OPTION.findall(term)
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
    if " " in name:
        return set(_declared(*_found(name)))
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


def _written(line: tuple[str, ...]) -> bool:
    """Whether the code has a command line: its help is there to read."""
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        try:
            status = cli.main([*line, "--help"])
        except SystemExit as done:
            status = done.code
    return status == 0


def test_every_command_has_its_page_and_every_page_a_command() -> None:
    paged, commands = set(_paged()) - {"hmz"}, set(_commands())

    assert paged - commands == set(AHEAD) - commands
    assert commands - paged == _taken_over()


def test_the_code_takes_the_old_spellings_hmz_lists_once_their_new_ones_are_written() -> (
    None
):
    listed = _old_spellings()
    leaves = {
        old: new
        for old, new in listed.items()
        if not any(len(one) > len(old) and one[: len(old)] == old for one in listed)
    }
    written = {old for old, new in leaves.items() if _written(new)}
    written |= {
        old
        for old in set(listed) - set(leaves)
        if all(one in written for one in leaves if one[: len(old)] == old)
    }

    assert spellings.OLD.items() <= listed.items(), (
        "an old spelling hmz(1) does not list"
    )
    assert written <= set(spellings.OLD), (
        "an old spelling not taken, its new one written"
    )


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


def test_a_page_ahead_of_its_code_is_so_until_its_command_is_written() -> None:
    commands, lines = set(_commands()), _lines()
    owners = {
        page: [_owner(line) for lines in parts.values() for line in lines]
        for page, parts in AHEAD.items()
    }

    assert _taken_over() <= commands, "a command taken over that the code no longer has"
    assert all(parts and all(parts.values()) for parts in AHEAD.values())
    assert all(" ".join(line.split()) == line for line in lines)
    assert len(set(lines)) == len(lines), "a line taken over twice"
    assert all(_found(line) for line in lines if " " in line)
    assert all(page not in commands or page in owners[page] for page in AHEAD)
    assert {_head(line) for line in lines if " " in line} & set(_VIEWS) == set(_VIEWS)
    assert set(AHEAD_NAMES) <= set(AHEAD)
    assert set(TAKEN_NAMES) == {owner for page in AHEAD_NAMES for owner in owners[page]}
    assert all(set(owners[page]) != {page} or page in AHEAD_NAMES for page in AHEAD), (
        "an entry that holds a page to its own command alone"
    )


def _split() -> list[str]:
    """The groups at the top of the code that pages of `AHEAD` take over command by command."""
    return sorted(
        {_head(line) for line in _lines() if " " in line and _head(line) not in _VIEWS}
    )


@pytest.mark.parametrize("name", _split())
def test_a_group_split_between_pages_is_taken_over_whole(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = {line.split()[1] for line in _lines() if _head(line) == name}
    named = set[str]().union(
        *(
            _parts(page)[part]
            for page, parts in AHEAD.items()
            for part, lines in parts.items()
            if any(_head(line) == name for line in lines)
        )
    )

    assert name not in cli.COMMANDS, "a group read by a line of its own"
    assert taken == {one.name for one in tree.commands()[name].commands}
    assert named == _accepted(name, monkeypatch)


@pytest.mark.parametrize(
    "line", sorted(line for line in _lines() if " " in line and _head(line) in _VIEWS)
)
def test_a_command_taken_over_under_another_is_reached_by_its_line(
    line: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as done:
        cli.main([*line.split(), "--help"])

    assert done.value.code == 0
    assert capsys.readouterr().out.startswith(f"Usage: hmz {line} COMMAND")


@pytest.mark.parametrize(
    "line", sorted(line for line in _lines() if " " in line and _head(line) in _VIEWS)
)
def test_a_command_taken_over_under_another_is_listed_by_its_summary(
    line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    head, under = line.split()
    reads = cli.COMMANDS[head][0]
    parser = _built(monkeypatch, lambda: reads([]))
    listed = {
        one.dest: one.help
        for action in parser._actions  # noqa: SLF001 -- argparse keeps its actions nowhere else
        for one in getattr(action, "_choices_actions", ())
    }

    assert listed[under] == TAKEN_NAMES[line]


@pytest.mark.parametrize("name", _paged())
def test_a_page_has_the_sections_of_every_page_in_order(name: str) -> None:
    text = _page(name).read_text("utf-8")

    assert re.findall(r"^# (.*)$", text, re.MULTILINE) == list(SECTIONS)
    assert text.startswith(f"{'hmz' if name == 'hmz' else f'hmz-{name}'}(1)\n")


@pytest.mark.parametrize("name", _held())
def test_a_page_is_named_with_the_summary_its_command_is_listed_by(name: str) -> None:
    named = _section(_page(name).read_text("utf-8"), "NAME").strip()

    assert named == f"hmz-{name} - {cli.summaries()[name]}"


@pytest.mark.parametrize("name", sorted(AHEAD))
def test_a_page_ahead_is_named_with_the_summary_it_takes_over(name: str) -> None:
    named = _section(_page(name).read_text("utf-8"), "NAME").strip()
    owners = list(
        dict.fromkeys(_owner(line) for lines in AHEAD[name].values() for line in lines)
    )
    taken = [_summary(owner) for owner in owners]

    if name in AHEAD_NAMES:
        assert named == f"hmz-{name} - {AHEAD_NAMES[name]}"
        assert taken == [TAKEN_NAMES[owner] for owner in owners]
        assert AHEAD_NAMES[name] not in taken, "a summary that is no longer new"
    else:
        assert [named] == [f"hmz-{name} - {one}" for one in taken]


@pytest.mark.parametrize("name", ["hmz", *_held()])
def test_a_page_names_exactly_the_options_its_parser_takes(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = _accepted(name, monkeypatch)
    named = _named(name)

    assert not taken - named, "options the parser takes that the page does not name"
    assert not named - taken, "options the page names that the parser does not take"


@pytest.mark.parametrize("name", sorted(AHEAD))
def test_a_page_ahead_parts_its_options_by_the_commands_it_takes_over(
    name: str,
) -> None:
    assert set(_parts(name)) == set(AHEAD[name])


@pytest.mark.parametrize(
    ("name", "part"),
    [(name, part) for name, parts in sorted(AHEAD.items()) for part in parts],
)
def test_a_part_of_a_page_ahead_names_exactly_the_options_of_what_it_takes_over(
    name: str, part: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = set[str]().union(
        *(_accepted(line, monkeypatch) for line in AHEAD[name][part])
    )

    assert _parts(name).get(part) == taken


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
