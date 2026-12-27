"""`hmz` takes the commands and the options that the synopses of its pages name, and no others.

Every form of every synopsis is typed: with nothing it can do without, then with each option,
choice and repetition of it by itself, and with each option that the sentence under the forms
gives it. Each line ends with an option that nothing takes, so that none of them does anything:
a line read whole is refused for that one option, and one that is not is refused for more.

What a command takes is then read off what it says of itself -- `hmz help --json`, or its help
where it reads its own line -- and held to the same forms.
"""

from __future__ import annotations

import io
import itertools
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from functools import cache
from math import inf
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli import main
from hmz.cli._internal.reach import connector as connector_bin
from hmz.cli._internal.reach import daemon as daemon_bin

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

PAGES = Path(__file__).resolve().parents[2] / "protocol" / "cli"

#: An option that nothing takes, which ends every line typed here.
NOTHING = "--taken-by-nothing"

#: What asks for the help, which every command takes.
HELP = {"-h", "--help"}

#: The commands of a page whose lines the program of `hmz-connector` reads.
PASSED_ON = {("connector", kind) for kind in ("stdio", "tcp", "p2p")}

#: What a command takes that its synopsis does not name, and why that is known.
BESIDE: dict[tuple[str, ...], set[str]] = {
    # `local` is where it serves, and any other target is refused in words that say what to do.
    ("web",): {"-t", "--target"},
    # OPTIONS of its page names it; it changes nothing, as the registry is this machine's.
    **{
        ("remote", one): {"-t", "--target"}
        for one in ("list", "add", "rm", "show", "ping")
    },
}

#: What a synopsis names, and the command takes, and its help does not say.
UNSAID: dict[tuple[str, ...], set[str]] = {
    # Its help is that of the line the SDK reads, which writes nothing in colour.
    ("run",): {"--no-color"},
    # The help is that of `hmz-connector`, and `hmz` takes these off the line before it.
    **{
        one: {"--no-color", "-q", "--quiet", "-v", "--verbose"}
        for one in sorted(PASSED_ON)
    },
}

#: The commands whose line is read with a word fewer than their synopsis names: two say
#: themselves what is missing, and an epic starts without a task.
FEWER = {("remote", "add"), ("env", "exec"), ("run", "start")}

#: The two lines of which a bar parts words, and what follows it goes with each: a form a line.
READ_AS = {
    "*hmz config set* *details* | *reports* | *harness_sessions* *on*|*true*|*off*|*false*": (
        "*hmz config set* *details*|*reports*|*harness_sessions* *on*|*true*|*off*|*false*",
    ),
    "*hmz env git* *stage* | *unstage* | *discard* [*-y*] _PATH_... | *-A*": (
        "*hmz env git* *stage*|*unstage* _PATH_...",
        "*hmz env git* *stage*|*unstage* *-A*",
        "*hmz env git discard* [*-y*] _PATH_...",
        "*hmz env git discard* [*-y*] *-A*",
    ),
}


@dataclass(frozen=True)
class Word:
    """One word of a line: written as it is, or standing for what somebody types there."""

    text: str
    kind: str = "word"
    """`word`, `option`, `value` of the option before it, or `place`."""
    name: str = ""
    """What its page calls it, where it stands for something."""


type Line = tuple[Word, ...]


@dataclass(frozen=True)
class Typed:
    """A part of a form, as lines to type."""

    least: Line
    """With nothing it can do without, and the first of each choice."""
    more: tuple[Line, ...] = ()
    """That, with one thing more or another choice each."""


def _follow(parts: Sequence[Typed]) -> Typed:
    """Parts one after another."""
    least = [part.least for part in parts]
    more = [
        tuple(word for one in (*least[:at], line, *least[at + 1 :]) for word in one)
        for at, part in enumerate(parts)
        for line in part.more
    ]
    return Typed(tuple(word for one in least for word in one), tuple(more))


def _either(parts: Sequence[Typed]) -> Typed:
    """One part or another."""
    first, *others = parts
    return Typed(
        first.least,
        (*first.more, *(line for one in others for line in (one.least, *one.more))),
    )


_BOLD = re.compile(r"\*([^*]+)\*")
_ITALIC = re.compile(r"_([^_]+(?:_[^_]+)*?)_(?![A-Za-z])")


class _Form:
    """Reads one form of a synopsis, as scdoc marks it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0

    def _takes(self, mark: str) -> bool:
        if self.text.startswith(mark, self.at):
            self.at += len(mark)
            return True
        return False

    def _atom(self) -> Typed:
        """Words in bold or a name in italics, with the choices and what is joined to them."""
        if bold := _BOLD.match(self.text, self.at):
            self.at = bold.end()
            words = bold[1].split()
            found = Typed(
                tuple(
                    Word(one, "option" if re.match("-{1,2}[A-Za-z]", one) else "word")
                    for one in words
                )
            )
            choices = [found]
            while self.text.startswith("|*", self.at):
                self.at += 1
                choices.append(self._atom())
            return _either(choices)
        name = _ITALIC.match(self.text, self.at)
        assert name is not None, f"cannot be read: {self.text[self.at :]!r}"
        self.at = name.end()
        paired = self._takes("=")
        if paired:
            assert _ITALIC.match(self.text, self.at)
            self._atom()
        # `[=_VAR_]`, joined to the name before it.
        more = self._takes("[=")
        if more:
            self._atom()
            assert self._takes("]")
        given = Typed((Word("a=1" if paired else "1", "place", name[1]),))
        if more:
            given = Typed(given.least, ((Word("a=1", "place", name[1]),),))
        if self._takes("..."):
            given = Typed(given.least, (*given.more, given.least * 2))
        return given

    def _several(self) -> Typed:
        """Parts up to a bracket that closes, a bar or the end."""
        parts: list[Typed] = []
        while True:
            self._takes(" ")
            if self.at == len(self.text) or self.text[self.at] in "]|":
                return _follow(parts)
            if self._takes("["):
                held = self._choices()
                assert self._takes("]"), self.text
                repeats = (held.least * 2,) if self._takes("...") else ()
                parts.append(Typed((), (held.least, *held.more, *repeats)))
                continue
            part = self._atom()
            if parts and parts[-1].least and parts[-1].least[-1].kind == "option":
                part = Typed(
                    tuple(Word(one.text, "value") for one in part.least),
                    tuple(
                        tuple(Word(one.text, "value") for one in line)
                        for line in part.more
                    ),
                )
                # One option takes one value.
                parts[-1] = _follow([parts[-1], part])
                continue
            parts.append(part)

    def _choices(self) -> Typed:
        parts = [self._several()]
        while self._takes("|"):
            parts.append(self._several())
        return _either(parts)

    def read(self) -> Typed:
        """The whole form: the command in bold, then what follows it, or each of several."""
        command = _BOLD.match(self.text)
        assert command is not None, self.text
        self.at = command.end()
        found = _follow(
            [
                Typed(tuple(Word(one) for one in command[1].split()[1:])),
                self._choices(),
            ]
        )
        assert self.at == len(self.text), f"left over: {self.text[self.at :]!r}"
        return found


@dataclass
class Form:
    """One form of a synopsis."""

    text: str
    lines: tuple[Line, ...]
    shared: dict[str, bool] = field(default_factory=dict[str, bool])
    """The options the sentences under the forms give it, and whether each takes a value."""
    several: set[str] = field(default_factory=set[str])
    """Those of them that may be given more than once."""

    def under(self, words: str) -> bool:
        """Whether the words after the name of its page's command begin with these."""
        said = re.sub(r"[*_]", "", self.text).split()[2:]
        return said[: len(words.split())] == words.split()


def _section(page: str, title: str) -> str:
    text = (PAGES / page).read_text("utf-8")
    found = re.search(rf"^# {title}\n(.*?)(?=^# )", text, re.MULTILINE | re.DOTALL)
    assert found is not None
    return found[1]


_ONE_OPTION = r"\*(-[^*\s]+)\*(?:/\*(--[^*\s]+)\*)?( _[A-Z]+_)?"
_GIVES = re.compile(
    r"(?P<to>\S.*?),? (?:also takes?|takes|accepts?) (?:global options )?"
    rf"(?P<options>{_ONE_OPTION}(?:(?:,? and |, ){_ONE_OPTION})*)"
    r"(?P<several> more than once for multi-target writes)?"
    r"(?:[;.] ?|, and |$)"
)


def _given_to(said: str, forms: Sequence[Form]) -> list[Form]:
    """The forms that the subject of a sentence under a synopsis names."""
    whom, _, but = said.partition(" but ")
    excepted = [re.sub(r"^hmz \S+ ", "", one) for one in _BOLD.findall(but)]
    named = _BOLD.findall(whom)
    assert named or re.fullmatch(r"[Ee]very form", whom), said
    if whom.casefold().startswith("every form") and named:
        assert whom.startswith("Every form of "), said
    return [
        form
        for form in forms
        if (not named or any(form.under(one) for one in named))
        and not any(form.under(one) for one in excepted)
    ]


@cache
def _synopsis(page: str) -> tuple[Form, ...]:
    """The forms of a page's synopsis, each with what the sentences under them give it."""
    forms: list[Form] = []
    for paragraph in _section(page, "SYNOPSIS").strip().split("\n\n"):
        said = " ".join(paragraph.replace("\\[", "[").split())
        if said.startswith(("*hmz* [_GLOBAL_OPTIONS_]", "*python -m hmz*")):
            continue  # what every other page is of, and another name of `hmz`
        if said.startswith("*hmz"):
            for one in READ_AS.get(said, (said,)):
                read = _Form(one).read()
                forms.append(Form(one, (read.least, *read.more)))
            continue
        at = 0
        while at < len(said):
            gives = _GIVES.match(said, at)
            assert gives is not None, f"{page} says of its forms: {said[at:]!r}"
            at = gives.end()
            to = _given_to(gives["to"], forms)
            assert to, gives["to"]
            for short, full, value in re.findall(_ONE_OPTION, gives["options"]):
                for form in to:
                    for option in filter(None, (short, full)):
                        # Said without its value where it is said once more.
                        form.shared[option] = bool(value) or form.shared.get(
                            option, False
                        )
                        if gives["several"]:
                            form.several.add(option)
    assert forms, page
    return tuple(forms)


@cache
def _full(page: str) -> dict[str, str]:
    """The long name of each option of one letter, as OPTIONS of it or of `hmz(1)` says."""
    return {
        short: full
        for one in ("hmz.1.scd", page)
        for term in re.findall(r"^\*-.*", _section(one, "OPTIONS"), re.MULTILINE)
        for short, full in re.findall(r"\*(-\w)\*(?:, |/)\*(--[\w-]+)\*", term)
    }


def _pages() -> list[str]:
    return sorted(path.name for path in PAGES.glob("*.1.scd"))


@cache
def _said() -> dict[tuple[str, ...], list[dict[str, Any]] | None]:
    """The commands `hmz help --json` lists, each with its arguments where it says them."""
    done = subprocess.run(
        [sys.executable, "-m", "hmz", "help", "--json"], capture_output=True, check=True
    )
    found: dict[tuple[str, ...], list[dict[str, Any]] | None] = {}

    def finds(command: dict[str, Any]) -> None:
        found[tuple(command["command"].split()[1:])] = command.get("arguments")
        for one in command.get("commands", []):
            finds(one)

    for one in json.loads(done.stdout)["commands"]:
        finds(one)
    return found


def _command(line: Line) -> tuple[str, ...]:
    """The command of a line: the words before what it is given."""
    words: list[str] = []
    for word in line:
        if word.kind != "word":
            break
        words.append(word.text)
    if words[:1] in (["ctl"], ["service"], ["connector"]):
        return tuple(words[:2])
    while words and tuple(words) not in _said():
        words.pop()
    return tuple(words)


def _by_command() -> dict[tuple[str, ...], list[tuple[str, Form, Line]]]:
    """Every line of every synopsis, by the command it is of."""
    found: dict[tuple[str, ...], list[tuple[str, Form, Line]]] = {}
    for page in _pages():
        if page == "hmz.1.scd":
            continue
        for form in _synopsis(page):
            for line in form.lines:
                found.setdefault(_command(line), []).append((page, form, line))
    return found


@dataclass(frozen=True)
class Refused:
    """What was said of a line that could not be read."""

    status: int | str | None
    why: str


type Types = Callable[[Sequence[str]], Refused]


@pytest.fixture
def types(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Types:
    """Types one line on a machine without a controller."""
    monkeypatch.setattr(daemon_bin, "found", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO()))
    monkeypatch.chdir(tmp_path)

    def typed(words: Sequence[str]) -> Refused:
        if tuple(words[:2]) in PASSED_ON:
            done = subprocess.run(
                [sys.executable, "-m", "hmz", *words],
                capture_output=True,
                text=True,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            return Refused(done.returncode, done.stderr)
        capsys.readouterr()
        try:
            status: int | str | None = main(list(words))
        except SystemExit as ended:
            status = ended.code
        return Refused(status, capsys.readouterr().err)

    return typed


def _with(line: Line, more: Sequence[str] = ()) -> list[str]:
    """A line with this at its end, but before a `--`, after which all is its command's."""
    words = [one.text for one in line]
    end = words.index("--") if "--" in words else len(words)
    return [*words[:end], *more, NOTHING, *words[end:]]


def _unread(refused: Refused, options: set[str]) -> str:
    """Why a line was not read but for the option that nothing takes, or nothing where it was."""
    if refused.status != 2:
        return f"ended with {refused.status}: {refused.why.strip()}"
    if found := re.search(r"unrecognized arguments: (.*)", refused.why):
        return "" if found[1].split() == [NOTHING] else found[0]
    if found := re.search(r"unexpected argument '([^']*)'", refused.why):
        return "" if found[1] == NOTHING else found[0]
    # What was put for the value of an option is not one it takes: the option is.
    if found := re.search(r"argument ([^:]*): (.*)", refused.why):
        known = {name for one in found[1].split("/") for name in one.split()}
        if known & options and "not allowed with" not in found[2]:
            return ""
    return refused.why.strip()


def _lines(form: Form, page: str) -> Iterator[tuple[list[str], set[str]]]:
    """Every line to type for a form, each with the options it is given."""
    full = _full(page)

    def named(words: Line) -> set[str]:
        return {one.text for one in words if one.kind == "option"}

    for line in form.lines:
        options = named(line)
        yield _with(line), options | {full[one] for one in options if one in full}
        # As well by the long name its page gives it.
        for one in sorted(options & set(full)):
            renamed = tuple(
                Word(full[one], "option") if word == Word(one, "option") else word
                for word in line
            )
            yield _with(renamed), {one, full[one]}
    least = form.lines[0]
    for option, value in sorted(form.shared.items()):
        given = [option, "1"] if value else [option]
        if option in named(least):
            continue
        yield _with(least, given), {option}
        if option in form.several:
            yield _with(least, given * 2), {option}


@pytest.mark.parametrize("page", _pages())
def test_every_form_of_a_synopsis_is_taken_as_it_is_written(
    page: str, types: Types
) -> None:
    """REQ-CLI-014 -- A command and an option of a synopsis."""
    wrong: list[str] = []
    typed = 0
    for form in _synopsis(page):
        if page == "hmz.1.scd":
            break
        if _command(form.lines[0]) in PASSED_ON and connector_bin.found() is None:
            continue
        for words, options in _lines(form, page):
            typed += 1
            if options & HELP:
                # Whatever else is on its line, it writes the help.
                assert types(words) == Refused(0, "")
                continue
            if why := _unread(types(words), options):
                wrong.append(f"hmz {' '.join(words)}\n    {why}")

    assert not wrong, "\n".join(wrong)
    assert typed or page == "hmz.1.scd"


@pytest.mark.parametrize(
    "words", [["--version"], ["-V"], ["--help"], ["-h"], []], ids=" ".join
)
def test_every_form_of_hmz_itself_is_taken_as_it_is_written(
    words: list[str], types: Types
) -> None:
    """REQ-CLI-014 -- A command and an option of a synopsis."""
    forms = _synopsis("hmz.1.scd")

    assert words in [
        [one.text for one in line] for form in forms for line in form.lines
    ]
    assert types(words) == Refused(0, "")


def test_every_command_is_in_a_synopsis() -> None:
    """REQ-CLI-014 -- A command in no synopsis."""
    named = {words[:at] for words in _by_command() for at in range(1, len(words) + 1)}

    assert set(_said()) - named == set()


@pytest.mark.parametrize("group", ["ctl", "service", "connector"])
def test_every_command_of_a_group_that_reads_its_own_line_is_in_its_synopsis(
    group: str, types: Types
) -> None:
    """REQ-CLI-014 -- A command in no synopsis."""
    listed = re.search(
        r"(?:expected one of: |choose from )([^)]*)\)", types([group, "nothing"]).why
    )
    assert listed is not None

    assert {one.strip("' ") for one in listed[1].split(",")} == {
        words[1] for words in _by_command() if words[0] == group and len(words) > 1
    }


def _helped(command: tuple[str, ...]) -> dict[str, bool]:
    """The options the help of a command that reads its own line names, and which take a value."""
    done = subprocess.run(
        [sys.executable, "-m", "hmz", *command, "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    found: dict[str, bool] = {}
    for term in re.findall(r"^ {2,6}(-.*?)(?: {2,}.*)?$", done.stdout, re.MULTILINE):
        value = re.search(r" [A-Z<]", term) is not None
        found |= dict.fromkeys(
            re.findall(r"(?<!\S)(-{1,2}[A-Za-z][\w-]*)", term), value
        )
    return found


def _of_page(page: str) -> dict[tuple[str, ...], list[tuple[Form, Line]]]:
    """Every line of one synopsis, by the command it is of."""
    return {
        command: [(form, line) for _, form, line in lines]
        for command, lines in _by_command().items()
        if lines[0][0] == page
    }


@pytest.mark.parametrize("page", [one for one in _pages() if one != "hmz.1.scd"])
def test_no_command_takes_an_option_that_its_synopsis_does_not_name(page: str) -> None:
    """REQ-CLI-014."""
    wrong: list[str] = []
    for command, lines in _of_page(page).items():
        if command in PASSED_ON and connector_bin.found() is None:
            continue
        named: dict[str, bool] = {}
        several: set[str] = set()
        for form, line in lines:
            named |= form.shared
            several |= form.several
            for at, word in enumerate(line):
                if word.kind != "option":
                    continue
                value = line[at + 1 : at + 2]
                for option in {word.text, _full(page).get(word.text, word.text)}:
                    named[option] = bool(value) and value[0].kind == "value"
                    if line.count(word) > 1:
                        several.add(option)
        said = _said().get(command)
        if said is None:
            taken = _helped(command)
        else:
            options = [one for one in said if not one["positional"]]
            taken = {
                flag: one["takes_value"] for one in options for flag in one["flags"]
            }
            repeated = {
                flag for one in options if one["repeatable"] for flag in one["flags"]
            }
            wrong += [
                f"{command}: {one} more than once, by one of the two alone"
                for one in several ^ repeated
            ]
        beside = HELP | BESIDE.get(command, set())
        assert BESIDE.get(command, set()) <= set(taken) - set(named)
        wrong += [
            f"{command}: {one} is taken and not named"
            for one in set(taken) - set(named) - beside
        ]
        wrong += [
            f"{command}: {one} is named and not taken"
            for one in set(named) - set(taken) - UNSAID.get(command, set())
        ]
        wrong += [
            f"{command}: {one} takes a value, by one of the two alone"
            for one in set(taken) & set(named)
            if taken[one] != named[one]
        ]

    assert not wrong, "\n".join(sorted(wrong))


def _placed(form: Form, line: Line, command: tuple[str, ...]) -> tuple[int, float]:
    """How many words a line gives its command, and how many its form may."""

    def repeats(words: Line) -> bool:
        return any(
            one.kind == "place" and one == after
            for one, after in itertools.pairwise(words)
        )

    count = sum(one.kind in ("word", "place") and one.text != "--" for one in line)
    count -= len(command)
    return count, inf if any(map(repeats, form.lines)) else count


@pytest.mark.parametrize("page", [one for one in _pages() if one != "hmz.1.scd"])
def test_every_command_takes_as_many_words_as_its_synopsis_names(page: str) -> None:
    """REQ-CLI-014."""
    wrong: list[str] = []
    for command, lines in _of_page(page).items():
        said = _said().get(command)
        if not said:
            continue  # it reads its own line, or is a group
        placed = [one for one in said if one["positional"]]
        named = [_placed(form, line, command) for form, line in lines]
        fewest, most = min(one for one, _ in named), max(one for _, one in named)
        needed = sum(one["required"] for one in placed)
        able = inf if any(one["repeatable"] for one in placed) else len(placed)
        if most != able or (fewest != needed) != (command in FEWER):
            wrong.append(
                f"{command}: the page has {fewest} to {most} words, "
                f"the program {needed} to {able}"
            )

    assert not wrong, "\n".join(wrong)
