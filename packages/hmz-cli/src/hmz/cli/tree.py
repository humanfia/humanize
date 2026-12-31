"""The commands of `hmz`, each said once: what it takes, what it does, what it answers.

A command is a :class:`Command` in a module of `hmz.cli.commands`, found there by name. What
is written in it is everything anybody is told about it: the line it parses, its `--help`, the
fields of its `--json`, the entry `hmz help --json` gives an agent, and the skill `hmz skill
add` installs are all read off the one declaration, so that none of them can say something the
others do not.

Every command here is a client of a daemon (:class:`hmz.sdk.client.Client`) and takes the
same three options: `--json` for one JSON document instead of text, `--target` for a daemon
other than this machine's, and `--no-color`. It answers with the same exit statuses: 0 done,
1 refused by the daemon, 2 a line that cannot be read, 3 a daemon that cannot be reached,
130 interrupted.

A command that is `several` writes the same to every daemon `--target` names, where it names
more than one: each in turn, each answering for itself, the command ending with the highest
status any of them ended with. Named once or not at all, it is as any other command.

What more than one command does the same way is here too, so that it is done one way: a line
that parsed and still cannot be read (:class:`Unread`), the workspace a line names
(:data:`WORKSPACE`, :func:`workspace`), and asking before something is removed (:data:`YES`,
:func:`sure`).

But for a command that is `local`, which asks no daemon to do anything: what it does is done
on this machine, to this user's own files, so it takes no `--target`, and it is refused here or
not at all. This machine's daemon is asked at most what it reads, and one not reached is a
refusal too.
"""

from __future__ import annotations

import io
import json
import sys
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NoReturn, TextIO, cast

from hmz.cli._internal.words import t

from .parsing import Parser, leading, parted
from .parsing import targets as named_in

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from hmz.sdk.client import Client

__all__ = [
    "DONE",
    "INTERRUPTED",
    "LOCALLY",
    "MISSING",
    "REFUSED",
    "UNREACHED",
    "UNREAD",
    "WORKSPACE",
    "YES",
    "Arg",
    "Call",
    "Command",
    "Example",
    "Exit",
    "Field",
    "Page",
    "Unread",
    "asks",
    "commands",
    "described",
    "helps",
    "missing_plugin",
    "named",
    "parser",
    "reach",
    "runs",
    "sure",
    "table",
    "taken",
    "whole",
    "workspace",
]

DONE: Final = 0
REFUSED: Final = 1
UNREAD: Final = 2
UNREACHED: Final = 3
MISSING: Final = 4
INTERRUPTED: Final = 130

#: The code a line that cannot be read is answered with under `--json`: a bad request.
_BAD: Final = 400

#: The code a missing plugin or extra is answered with under `--json`.
_NOT_INSTALLED: Final = 501

#: The code a daemon that cannot be reached is answered with, and a call whose session ended.
_WENT: Final = 503


def missing_plugin(
    command: str,
    package: str,
    extra: str | None = None,
    *,
    as_json: bool = False,
) -> int:
    """Reports a missing optional plugin/extra and returns exit code 4."""
    install = (
        f"uv tool install 'hmz[{extra}]'" if extra else f"uv tool install '{package}'"
    )
    hint = f"{package} is not installed; install with: {install}"
    if as_json:
        print(
            json.dumps(
                {"error": {"code": _NOT_INSTALLED, "message": hint}},
                ensure_ascii=False,
            )
        )
    else:
        prefix = f"hmz {command}" if command else "hmz"
        print(f"{prefix}: {hint}", file=sys.stderr)
    return MISSING


class Unread(Exception):  # noqa: N818 -- named for what happened
    """A line that parsed and still cannot be read, with what is wrong with it.

    Raised by a command for what only it can tell of its line -- a value that is not JSON, two
    options that cannot both be given -- and said as the parser says a usage error.
    """


@dataclass(frozen=True)
class Arg:
    """One thing a command takes: a positional where `flags` is one bare name, else an option."""

    flags: tuple[str, ...]
    """`("name",)` for a positional; `("-a", "--agent")` for an option."""
    says: str
    """What it is, in one text of :mod:`hmz.words`."""
    metavar: str | None = None
    """What its value is shown as; None for a switch, and for a positional its own name."""
    many: bool = False
    """Whether an option may be given more than once, or a positional takes every word left."""
    required: bool = False
    """Whether an option must be given; a positional must unless it has a default."""
    default: Any = None
    """What it is where it is not given."""
    choices: tuple[str, ...] = ()
    """The only values it takes, where there are only some."""
    kind: Callable[[str], Any] = str
    """What reads its value."""

    @property
    def positional(self) -> bool:
        """Whether it is given by place rather than by name."""
        return not self.flags[0].startswith("-")

    @property
    def name(self) -> str:
        """What it is read back as: the long flag, or the positional, with `_` for `-`."""
        return self.flags[-1].lstrip("-").replace("-", "_")

    @property
    def switch(self) -> bool:
        """Whether it is an option that takes no value."""
        return not self.positional and self.metavar is None and not self.choices


@dataclass(frozen=True)
class Example:
    """One line somebody might type, and what it does."""

    line: str
    """The line, beginning `hmz`."""
    says: str
    """What it does, in one text of :mod:`hmz.words`."""


@dataclass(frozen=True)
class Field:
    """One field of what a command answers under `--json`."""

    name: str
    """Where it is, dotted from the top of the document; `[]` after a list (`chats[].id`)."""
    kind: str
    """What it is: `string`, `integer`, `number`, `boolean`, `object`, `list`."""
    says: str
    """What it holds, in one text of :mod:`hmz.words`."""


@dataclass(frozen=True)
class Exit:
    """One exit status a command ends with beyond those every command has.

    One whose `code` is a common one says what that status means of this command instead.
    """

    code: int
    says: str


@dataclass(frozen=True)
class Command:
    """One command, or a group of them.

    A group has `commands` and no `run`; a command has `run` and no `commands`. A command of
    the older kind, which reads its own line, has `passes` instead: it is given every word
    after its name, `--help` among them, and is in the tree to be listed.
    """

    name: str
    summary: str
    """What it does, in a line: one text of :mod:`hmz.words`, lower case, no full stop."""
    says: str = ""
    """What it does, in a paragraph; the summary where there is no more to say."""
    args: tuple[Arg, ...] = ()
    examples: tuple[Example, ...] = ()
    output: tuple[Field, ...] = ()
    """The fields of its `--json` document."""
    prints: str = ""
    """What it prints without `--json`, in one text of :mod:`hmz.words`."""
    exits: tuple[Exit, ...] = ()
    methods: tuple[str, ...] = ()
    """The daemon methods it calls, as `protocol/daemon/openrpc.json` names them."""
    see: tuple[str, ...] = ()
    """Other commands worth reading beside it, each as its path (`chat list`)."""
    run: Callable[[Call], int | None] | None = None
    passes: Callable[[list[str]], int] | None = None
    commands: tuple[Command, ...] = ()
    local: bool = False
    """Whether it asks no daemon to do anything: it then takes no `--target`, never ends
    unreached, and asks this machine's daemon at most what it reads."""
    several: bool = False
    """Whether it writes the same to every daemon `--target` names, given more than once."""

    def texts(self) -> Iterable[str]:
        """Every text this command and the ones under it say."""
        yield self.summary
        if self.says:
            yield self.says
        if self.prints:
            yield self.prints
        for arg in self.args:
            yield arg.says
        for example in self.examples:
            yield example.says
        for one in self.output:
            yield one.says
        for status in self.exits:
            yield status.says
        if self.local:
            yield LOCALLY.says
        elif YES in self.args:
            yield _ASKED.says
        if self.several:
            yield _TARGETS.says
            yield from (one.says for one in (*_SEVERAL, *_SEVERALLY))
        for under in self.commands:
            yield from under.texts()


#: What every command of the tree takes, after its own.
COMMON: Final = (
    Arg(("--json",), "print JSON instead of text"),
    Arg(
        ("-t", "--target"),
        "the controller target to reach, as `hmz remote` names it; `local` by default",
        metavar="NAME",
    ),
    Arg(("--no-color",), "print without terminal colours"),
    Arg(
        ("-q", "--quiet"),
        "suppress non-essential diagnostic messages on standard error",
    ),
    Arg(
        ("-v", "--verbose"),
        "write additional diagnostic messages to standard error",
    ),
)

#: The statuses every command of the tree ends with.
EXITS: Final = (
    Exit(DONE, "did what was asked"),
    Exit(REFUSED, "the controller refused the request and its reason was printed"),
    Exit(UNREAD, "the command line could not be read"),
    Exit(UNREACHED, "the target controller could not be reached"),
    Exit(INTERRUPTED, "interrupted with ctrl+c"),
)

#: The workspace a command is about, where it is about one: the folder it is typed in, unnamed.
WORKSPACE: Final = Arg(
    ("-w", "--workspace"),
    "the workspace, a folder on the target's machine; the "
    "current directory when not given",
    metavar="DIR",
)

#: What a command that asks before it removes something takes to be told not to ask.
YES: Final = Arg(("-y", "--yes"), "do it without asking first")

#: What a command that asks ends with where it was refused: by the controller, or by the answer.
_ASKED: Final = Exit(
    REFUSED,
    "the controller refused it, or you did not answer yes",
)

#: What a command that asks no controller ends with where it will not do what was asked.
LOCALLY: Final = Exit(REFUSED, "the request was refused and the reason was printed")

#: What a command that writes to several targets takes in place of `-t`/`--target` once.
_TARGETS: Final = Arg(
    ("-t", "--target"),
    "write to the controller target named in `hmz remote`, or `local`; "
    "given more than once, to each in turn, ending with the highest status any ended with",
    metavar="NAME",
    many=True,
)

#: The fields of its `--json` document where `-t`/`--target` is given more than once.
_SEVERAL: Final = (
    Field(
        "targets",
        "list",
        "with `-t`/`--target` given more than once, one entry per target in the order named, "
        "in place of the fields above",
    ),
    Field("targets[].target", "string", "the target, as `-t`/`--target` named it"),
    Field(
        "targets[].ok",
        "boolean",
        "whether it did what was asked; where it did, the fields above follow",
    ),
    Field(
        "targets[].error",
        "object",
        "where it did not, why: its `code` and `message`, as a refusal says them",
    ),
)

#: What it ends with, said of one target among several.
_SEVERALLY: Final = (
    Exit(REFUSED, "a target controller refused the request and its reason was printed"),
    Exit(UNREACHED, "a target controller could not be reached"),
)

#: What a command that is not `several` says of `-t`/`--target` given more than once.
_ONCE: Final = "this command takes `-t`/`--target` once"


def _common(command: Command) -> tuple[Arg, ...]:
    """What a command takes after its own: every common option a controller is not asked by."""
    if command.local:
        return tuple(arg for arg in COMMON if arg.name != "target")
    if command.several:
        return tuple(_TARGETS if arg.name == "target" else arg for arg in COMMON)
    return COMMON


def _fields(command: Command) -> tuple[Field, ...]:
    """The fields of a command's `--json` document: its own, and those of several daemons."""
    return (*command.output, *_SEVERAL) if command.several else command.output


def _statuses(command: Command) -> list[Exit]:
    """The statuses a command ends with, in order: the common ones, and its own.

    A common one is said as the command says it, where the command has more to say of it.
    """
    common = {one.code: one for one in EXITS}
    if command.local:
        # Nobody is asked, so nobody is unreached, and whatever refuses is this machine.
        del common[UNREACHED]
        common[REFUSED] = LOCALLY
    elif YES in command.args:
        common[REFUSED] = _ASKED
    if command.several:
        common |= {one.code: one for one in _SEVERALLY}
    own = {one.code: one for one in command.exits}
    return sorted((common | own).values(), key=lambda one: one.code)


def taken(command: Command) -> tuple[Arg, ...]:
    """Everything a command takes: its own, then what every command does."""
    return (*command.args, *_common(command))


@dataclass
class Call:
    """One command being run: what it was given, and how it asks and answers."""

    path: tuple[str, ...]
    """The command, as the words after `hmz`."""
    given: argparse.Namespace
    """What the line gave it, each :class:`Arg` under its `name`."""
    json: bool = False
    target: str = ""
    quiet: bool = False
    verbose: bool = False
    _client: Client | None = field(default=None, repr=False)
    _kept: list[tuple[Mapping[str, Any], list[str]]] | None = field(
        default=None, repr=False
    )
    """What it answered, kept rather than printed: one target's answer among several."""

    def __getattr__(self, name: str) -> Any:
        """What the line gave for one of the command's own arguments."""
        return getattr(self.given, name)

    @property
    def client(self) -> Client:
        """A session with the controller target asked for, opened lazily and closed after.

        Raises:
          OSError: If it cannot be reached.
        """
        if self._client is None:
            self._client = self.reaches(self.target)
        return self._client

    def reaches(self, daemon: str) -> Client:
        """As :func:`reach` does, the program that takes fetched where it is wanted.

        Raises:
          OSError: If it cannot be reached.
          hmz.sdk.Refused: If nothing is kept under that name.
        """
        from . import programs

        quiet = self.quiet or self.json
        if daemon in ("", "local"):
            programs.brings(quiet=quiet)
        else:
            programs.dials(daemon, quiet=quiet)
        return reach(daemon)

    def answers(self, document: Mapping[str, Any], lines: Iterable[str] = ()) -> None:
        """Says what the command found: the document under `--json`, the lines without.

        Args:
          document: What `--json` prints, whose fields the command's `output` names.
          lines: What is printed otherwise, a line apiece.
        """
        if self._kept is not None:
            self._kept.append((document, list(lines)))
        elif self.json:
            print(json.dumps(document, ensure_ascii=False))
        else:
            for line in lines:
                print(line)

    def went(self) -> bool:
        """Whether a session was opened and has ended: the daemon went away under the command."""
        return self._client is not None and self._client.wait(0) is True

    def close(self) -> None:
        """Lets go of the session, where one was opened."""
        if self._client is not None:
            self._client.close()
            self._client = None


def reach(daemon: str) -> Client:
    """A session with a daemon: this machine's for `""` or `local`, else the one of that name.

    A name is one of the registry of other machines' daemons (`hmz remote list`), and its
    daemon is reached over the routes written there.

    Raises:
      OSError: If it cannot be reached.
      hmz.sdk.Refused: If nothing is kept under that name.
    """
    from hmz.sdk import Refused
    from hmz.sdk.client import Client

    if daemon in ("", "local"):
        return Client.local(kind="cli")
    try:
        return Client.named(daemon, kind="cli")
    except LookupError:
        raise Refused(
            t("No daemon is kept under the name {name}.", name=daemon), code=404
        ) from None


def whole(path: str) -> str:
    """A path of the daemon's machine as a daemon is told it: whole.

    One written from here is taken from the directory the line was typed in, and nothing more
    is made of it: no link is followed and no `..` taken out, since which directory it names
    once its links are followed is the daemon's to say. One beginning `~` is left as it is,
    for the daemon to expand on its own machine.
    """
    return path if path.startswith("~") else str(Path(path).absolute())


def workspace(call: Call) -> str:
    """The workspace a line names with `--workspace`: where it was typed, where it names none."""
    given: str | None = call.given.workspace
    return str(Path.cwd()) if given is None else whole(given)


def asks(call: Call, question: str | Callable[[], str]) -> bool:
    """Whether somebody said yes: on the line with `--yes`, or to the question at a terminal.

    Never asked of anything but somebody at a terminal, nor under `--json`, whose standard
    error stays empty: a line read off a pipe is not a yes, and a program reading one document
    is not somebody to ask.

    Args:
      call: The command being run, which takes :data:`YES`.
      question: What is asked, as the page asks it; or what makes it, called only where
        somebody is asked, for a question that costs a call to word.

    Raises:
      hmz.sdk.Refused: If nobody can be asked.
    """
    from hmz.sdk import Refused

    if call.given.yes:
        return True
    if call.json or not sys.stdin.isatty():
        raise Refused(t("Nobody is at a terminal to ask; run it again with `-y`."))
    asked = question if isinstance(question, str) else question()
    print(f"{asked} [y/N] ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def sure(call: Call, question: str | Callable[[], str]) -> None:
    """Asks before something is removed, and returns only where the answer is yes.

    Args:
      call: The command being run, which takes :data:`YES`.
      question: What is asked, as :func:`asks` takes it.

    Raises:
      hmz.sdk.Refused: If the answer is not yes, or nobody can be asked: nothing was changed.
    """
    from hmz.sdk import Refused

    if not asks(call, question):
        raise Refused(t("Nothing was changed."))


def table(rows: Sequence[Sequence[str]]) -> list[str]:
    """Rows as lines, each column as wide as its widest cell, two spaces between."""
    if not rows:
        return []
    widths = [max(len(row[at]) for row in rows) for at in range(len(rows[0]))]
    return [
        "  ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in rows
    ]


@cache
def commands() -> dict[str, Command]:
    """Every command of `hmz.cli.commands`, by name, in the order of their modules' names."""
    import pkgutil
    from importlib import import_module

    from . import commands as package

    found: dict[str, Command] = {}
    for module in sorted(
        pkgutil.iter_modules(package.__path__), key=lambda one: one.name
    ):
        if module.name.startswith("_"):
            continue
        held: tuple[Command, ...] = import_module(
            f"{package.__name__}.{module.name}"
        ).COMMANDS
        for command in held:
            if command.name in found:
                raise RuntimeError(f"two commands are called {command.name!r}")
            found[command.name] = command
    return found


def _usage(path: Sequence[str], command: Command) -> str:
    """The line a command takes, as its help opens with it."""
    words = ["hmz", *path]
    if command.commands:
        return " ".join([*words, "COMMAND", "..."])
    for arg in command.args:
        if arg.positional:
            shown = (arg.metavar or arg.name).upper()
            shown = f"{shown}..." if arg.many else shown
            words.append(
                shown if arg.default is None and not arg.many else f"[{shown}]"
            )
        elif arg.required:
            words.append(f"{arg.flags[-1]} {arg.metavar}")
    if any(not arg.positional and not arg.required for arg in command.args):
        words.append(f"[{t('options')}]")
    return " ".join(words)


def _flags(arg: Arg) -> str:
    if arg.positional:
        return (arg.metavar or arg.name).upper()
    value = arg.metavar or ("{" + ",".join(arg.choices) + "}" if arg.choices else "")
    return ", ".join(arg.flags) + (f" {value}" if value else "")


def _said(arg: Arg) -> str:
    """What an argument is, with what it takes and what it is left as put after."""
    said = t(arg.says)
    if arg.choices and arg.metavar:
        said += " (" + ", ".join(arg.choices) + ")"
    if arg.default not in (None, False, "", ()):
        said += " [" + t("default: {value}", value=arg.default) + "]"
    if arg.many and not arg.positional:
        said += " [" + t("may be given more than once") + "]"
    return said


#: The width a help is written to where nobody says: no terminal is reading it.
WIDTH: Final = 80

#: The widest a help is written however wide the terminal: a line longer is hard to read.
_WIDEST: Final = 100

#: The narrowest, under which wrapping leaves a word a line.
_NARROWEST: Final = 40

#: The narrowest the right of two columns is left; a name on the left that would leave it
#: less has what it is on the next line.
_RIGHT: Final = 30


class Page:
    """A help being written: paragraphs wrapped, columns aligned, headings marked.

    Every help of `hmz` is set by one of these, so that they read as one: text is wrapped to
    the terminal, or to eighty columns where none is reading; the right of two columns wraps
    under itself; and a heading is bold where escapes may be written
    and `--no-color` was not given. A line to type is never wrapped: it is there to be copied.
    """

    def __init__(self, *, width: int | None = None, colour: bool | None = None) -> None:
        """Starts one.

        Args:
          width: How many columns to write to; None for the terminal's, or eighty.
          colour: Whether to write escapes; None for what standard output allows.
        """
        from .output import colours, terminal

        if width is None:
            import shutil

            width = shutil.get_terminal_size().columns if terminal() else WIDTH
            width = min(width, _WIDEST)
        self.width = max(width, _NARROWEST)
        self.colour = colours() if colour is None else colour
        self._lines: list[str] = []

    def line(self, text: str = "") -> None:
        """Adds one line as it is."""
        self._lines.append(text)

    def says(self, text: str, indent: int = 0) -> None:
        """Adds a paragraph, wrapped, each line so far in."""
        self._lines.extend(self.wrapped(text, indent))

    def heading(self, title: str) -> None:
        """Adds an empty line and the heading of what follows."""
        marked = f"\x1b[1m{title}\x1b[0m" if self.colour else title
        self._lines.extend(["", f"{marked}:"])

    def section(self, title: str, lines: Sequence[str]) -> None:
        """Adds lines under a heading, or nothing where there are none."""
        if lines:
            self.heading(title)
            self._lines.extend(lines)

    def wrapped(self, text: str, indent: int = 0) -> list[str]:
        """A paragraph as lines no wider than the page, each so far in."""
        import textwrap

        pad = " " * indent
        return textwrap.wrap(
            text,
            self.width,
            initial_indent=pad,
            subsequent_indent=pad,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]

    def listed(self, pairs: Sequence[tuple[str, str]], indent: int = 2) -> list[str]:
        """Two columns: names as wide as the widest, and what each is wrapped beside it."""
        pad = " " * indent
        widest = self.width - indent - 2 - _RIGHT
        column = max((len(left) for left, _ in pairs if len(left) <= widest), default=0)
        lines: list[str] = []
        for left, right in pairs:
            said = self.wrapped(right, indent + column + 2) if right else []
            if len(left) > column:
                lines.append(f"{pad}{left}".rstrip())
            elif said:
                said[0] = f"{pad}{left.ljust(column)}  {said[0].lstrip()}"
            else:
                lines.append(f"{pad}{left}".rstrip())
            lines.extend(said)
        return lines

    def text(self) -> str:
        """Everything added, as it is printed."""
        return "\n".join(self._lines) + "\n"


def helps(
    path: Sequence[str],
    command: Command,
    *,
    width: int | None = None,
    colour: bool | None = None,
) -> str:
    """Everything `--help` says of a command: enough to use it without reading anything else.

    The same sections in the same order for every command, the empty ones left out: the line
    it takes, what it does, the commands under it, what it takes by place and by name, lines
    to type, what it prints and the fields of its `--json`, the statuses it ends with, and
    what to read beside it.

    Args:
      path: The command, as the words after `hmz`.
      command: Its declaration.
      width: How many columns to write to; None for the terminal's, or eighty.
      colour: Whether to mark headings with escapes; None for what standard output allows.
    """
    page = Page(width=width, colour=colour)
    page.line(f"{t('Usage')}: {_usage(path, command)}")
    page.line()
    page.says(t(command.says or command.summary))
    page.section(
        t("Commands"),
        page.listed([(one.name, t(one.summary)) for one in command.commands]),
    )
    if command.commands:
        run = " ".join(["hmz", *path, "COMMAND", "--help"])
        page.line()
        page.says(t("Run `{line}` to read everything about one command.", line=run))
        return page.text()
    if command.passes is not None:
        return page.text()
    every = taken(command)
    placed = [arg for arg in every if arg.positional]
    by_name = [arg for arg in every if not arg.positional]
    page.section(
        t("Arguments"), page.listed([(_flags(arg), _said(arg)) for arg in placed])
    )
    page.section(
        t("Options"),
        page.listed(
            [
                *((_flags(arg), _said(arg)) for arg in by_name),
                ("-h, --help", t("show this help and exit")),
            ]
        ),
    )
    examples: list[str] = []
    for example in command.examples:
        examples.extend([f"  {example.line}", *page.wrapped(t(example.says), 6)])
    page.section(t("Examples"), examples)
    output = page.wrapped(t(command.prints), 2) if command.prints else []
    fields = _fields(command)
    if fields:
        output.extend(page.wrapped(t("The fields of what it prints with `--json`:"), 2))
        names = max(len(one.name) for one in fields)
        kinds = max(len(one.kind) for one in fields)
        output.extend(
            page.listed(
                [
                    (f"{one.name.ljust(names)}  {one.kind.ljust(kinds)}", t(one.says))
                    for one in fields
                ],
                4,
            )
        )
    page.section(t("Output"), output)
    page.section(
        t("Exit codes"),
        page.listed([(str(one.code), t(one.says)) for one in _statuses(command)]),
    )
    page.section(t("See also"), [f"  hmz {one} --help" for one in command.see])
    return page.text()


def described(path: Sequence[str], command: Command) -> dict[str, Any]:
    """A command as one JSON object: what `hmz help --json` and the skill are written from."""
    said: dict[str, Any] = {
        "command": " ".join(["hmz", *path]),
        "summary": t(command.summary),
        "description": t(command.says or command.summary),
        "usage": _usage(path, command),
    }
    if command.commands:
        said["commands"] = [
            described([*path, one.name], one) for one in command.commands
        ]
        return said
    if command.passes is not None:
        return said
    said["arguments"] = [
        {
            "name": _flags(arg),
            "flags": list(arg.flags),
            "description": t(arg.says),
            "positional": arg.positional,
            "required": arg.required
            or (arg.positional and arg.default is None and not arg.many),
            "repeatable": arg.many,
            "takes_value": not arg.switch,
            "choices": list(arg.choices),
            "default": arg.default,
        }
        for arg in taken(command)
    ]
    said["examples"] = [
        {"line": one.line, "does": t(one.says)} for one in command.examples
    ]
    said["prints"] = t(command.prints) if command.prints else ""
    said["json"] = [
        {"field": one.name, "type": one.kind, "description": t(one.says)}
        for one in _fields(command)
    ]
    said["exit_status"] = {str(one.code): t(one.says) for one in _statuses(command)}
    said["see_also"] = [f"hmz {one}" for one in command.see]
    return said


class _Parser(Parser):
    """A parser that says a command's whole declaration for `--help`, and refuses in one voice."""

    said: Callable[[], str] | None = None

    def format_help(self) -> str:
        return self.said() if self.said is not None else super().format_help()

    def error(self, message: str) -> NoReturn:
        self.exit(
            UNREAD,
            f"{self.prog}: {message}\n{t('Run `{line}` for help.', line=self.prog + ' --help')}\n",
        )


def _adds(parser: argparse.ArgumentParser, arg: Arg) -> None:
    if arg.switch:
        parser.add_argument(*arg.flags, action="store_true", dest=arg.name)
        return
    taken: dict[str, Any] = {"type": arg.kind, "default": arg.default}
    if arg.choices:
        taken["choices"] = arg.choices
    if arg.positional:
        if arg.many:
            taken["nargs"] = "*"
        elif arg.default is not None:
            taken["nargs"] = "?"
        parser.add_argument(
            arg.name, metavar=(arg.metavar or arg.name).upper(), **taken
        )
        return
    if arg.many:
        taken.update(action="append", default=None)
    parser.add_argument(
        *arg.flags, dest=arg.name, metavar=arg.metavar, required=arg.required, **taken
    )


def parser(
    path: Sequence[str], command: Command, *, plain: bool = False
) -> argparse.ArgumentParser:
    """What reads the line of one command, and answers `--help` with :func:`helps`.

    Args:
      path: The command, as the words after `hmz`.
      command: Its declaration.
      plain: Whether its help is written without escapes whatever is reading it.
    """
    return _parser(tuple(path), command, plain=plain)


def _parser(path: tuple[str, ...], command: Command, *, plain: bool = False) -> _Parser:
    reads = _Parser(prog=" ".join(["hmz", *path]), add_help=False, allow_abbrev=False)
    reads.said = lambda: helps(path, command, colour=False if plain else None)
    reads.add_argument("-h", "--help", action="help")
    if command.commands:
        # Nothing but `--help`: `runs` walks the groups itself.
        reads.add_argument("_rest", nargs="*")
        return reads
    for arg in taken(command):
        # `-t`/`--target` given twice to a command that takes it once is refused once it is read.
        _adds(reads, replace(arg, many=True) if arg.name == "target" else arg)
    return reads


def _unreached(why: OSError) -> str:
    """What is said of a daemon that could not be reached, as every command says it."""
    from .output import unreached

    return unreached(why)


def _failed(call: Call | None, path: Sequence[str], code: int, message: str) -> None:
    """Says why a command was not done: a document under `--json`, a line without."""
    if call is not None and call.json:
        print(
            json.dumps(
                {"error": {"code": code, "message": message}}, ensure_ascii=False
            )
        )
    else:
        print(f"{' '.join(['hmz', *path])}: {message}", file=sys.stderr)


def named(words: Sequence[str]) -> tuple[tuple[str, ...], Command, list[str]]:
    """The command a line names, and the words left for it.

    Down the groups by name, so that a group's help is its own and a command's is its own. It
    stops at a group where the next word names nothing under it, which is then the first of
    the words left.

    Args:
      words: The words after `hmz`, the first naming one of :func:`commands`.

    Returns:
      The words that named it, its declaration, and the rest of the line.

    Raises:
      KeyError: If the first word names no command.
    """
    command = commands()[words[0]]
    path: tuple[str, ...] = (words[0],)
    rest = list(words[1:])
    while command.commands and rest and not rest[0].startswith("-"):
        under = {one.name: one for one in command.commands}
        if rest[0] not in under:
            break
        command, path, rest = under[rest[0]], (*path, rest[0]), rest[1:]
    return path, command, rest


def runs(argv: Sequence[str], before: Sequence[str] = ()) -> int:
    """Runs the command a line names, which begins with the name of one of :func:`commands`.

    Args:
      argv: The words after `hmz`, from that name on.
      before: The options given before it, which mean what they mean after it.

    Returns:
      Its exit status.
    """
    passes = commands()[argv[0]].passes
    if passes is not None:
        return passes([*before, *argv[1:]])
    try:
        return _runs(argv, before)
    except KeyboardInterrupt:
        # Whatever it was waiting on, letting go of its session included: nothing more is
        # said, and what a daemon holds goes on.
        return INTERRUPTED


def _only_common(words: Sequence[str]) -> bool:
    """Whether a line says nothing but options every command takes."""
    try:
        return not leading(words)[1]
    except ValueError:
        return False


def _runs(argv: Sequence[str], before: Sequence[str]) -> int:
    """Runs a declared command, and says why where it was not done."""
    path, command, rest = named(argv)
    rest = parted(rest)
    plain = "--no-color" in (*before, *rest)
    reads = _parser(path, command, plain=plain)
    if command.commands:
        # A group named with nothing under it is asking what there is.
        if _only_common(rest):
            print(helps(path, command, colour=False if plain else None), end="")
            return DONE
        if not rest[0].startswith("-"):
            reads.error(t("no command named {name}", name=rest[0]))
        reads.parse_args(rest)
        reads.error(t("needs a command name"))
    given = reads.parse_args([*before, *rest])
    if command.run is None:
        raise RuntimeError(f"{' '.join(path)} does nothing")
    targets: list[str] = getattr(given, "target", None) or []
    if not command.several:
        # One named after the command is in place of any before it.
        targets = targets[named_in(before) :] or targets
    if command.several and len(targets) > 1:
        return _several(path, command, given, targets)
    call = Call(
        path,
        given,
        json=given.json,
        target=targets[-1] if targets else "",
        quiet=getattr(given, "quiet", False),
        verbose=getattr(given, "verbose", False),
    )
    if len(targets) > 1:
        status, why = UNREAD, (_BAD, t(_ONCE))
    else:
        status, why = _attempt(call, command)
    if why is not None:
        code, message = why
        if status == UNREAD and not call.json:
            helped = t("Run `{line}` for help.", line=f"{reads.prog} --help")
            message = f"{message}\n{helped}"
        _failed(call, path, code, message)
    return status


def _attempt(call: Call, command: Command) -> tuple[int, tuple[int, str] | None]:
    """Runs a declared command for one daemon.

    Returns:
      Its exit status, and where it was not done the code and the message said of why.
    """
    from hmz.sdk import Refused

    run = command.run
    if run is None:
        raise RuntimeError(f"{' '.join(call.path)} does nothing")
    try:
        return run(call) or DONE, None
    except Unread as why:
        return UNREAD, (_BAD, str(why))
    except Refused as why:
        code: int = getattr(why, "code", 0) or 0
        if code != _WENT or not call.went():
            return REFUSED, (code, str(why))
        # A session that ended under a call is a daemon not reached, whatever was asked.
        return UNREACHED, (_WENT, _unreached(ConnectionError(str(why))))
    except TimeoutError as why:
        return UNREACHED, (504, str(why))
    except OSError as why:
        if command.local:
            # A file of this machine's that would not be read or written: nobody was asked.
            return REFUSED, (0, str(why))
        return UNREACHED, (_WENT, _unreached(why))
    finally:
        call.close()


class _Once(io.TextIOBase):
    """Standard input as one daemon among several reads it: read once, and given again whole.

    The first that reads anything reads all of it, into `text`; each after is given what was
    read from its start. A terminal is not read ahead of what is asked of it, and is read as
    it is.
    """

    def __init__(self, held: TextIO, text: list[str]) -> None:
        super().__init__()
        self._held = held
        self._text = text
        self._at: TextIO | None = None

    def _here(self) -> TextIO:
        if self._held.isatty():
            return self._held
        if self._at is None:
            if not self._text:
                self._text.append(self._held.read())
            self._at = io.StringIO(self._text[0])
        return self._at

    def readable(self) -> bool:
        return True

    def read(self, size: int | None = -1, /) -> str:
        return self._here().read(-1 if size is None else size)

    def readline(self, size: int | None = -1, /) -> str:
        return self._here().readline(-1 if size is None else size)

    def isatty(self) -> bool:
        return self._held.isatty()


def _several(
    path: tuple[str, ...],
    command: Command,
    given: argparse.Namespace,
    targets: list[str],
) -> int:
    """Runs a command that writes for each target named, and says what each answered.

    Each is asked in turn, the same as one would be, whatever the ones before answered.

    Returns:
      The highest status any of them ended with.
    """
    worst = DONE
    entries: list[dict[str, Any]] = []
    prog = " ".join(["hmz", *path])
    held = sys.stdin
    text: list[str] = []
    try:
        for name in targets:
            sys.stdin = cast("TextIO", _Once(held, text))
            kept: list[tuple[Mapping[str, Any], list[str]]] = []
            call = Call(
                path,
                given,
                json=given.json,
                target=name,
                quiet=getattr(given, "quiet", False),
                verbose=getattr(given, "verbose", False),
                _kept=kept,
            )
            status, why = _attempt(call, command)
            worst = max(worst, status)
            if why is None:
                said: dict[str, Any] = {}
                for document, _ in kept:
                    said.update(document)
                said.pop("target", None)
                said.pop("ok", None)
                entries.append({"target": name, "ok": True, **said})
                if not given.json:
                    lines = [line for _, each in kept for line in each]
                    print(f"{name}: {' '.join(lines)}".rstrip())
            else:
                code, message = why
                entries.append(
                    {
                        "target": name,
                        "ok": False,
                        "error": {"code": code, "message": message},
                    }
                )
                if not given.json:
                    print(f"{prog}: {name}: {message}", file=sys.stderr)
    finally:
        sys.stdin = held
    if given.json:
        print(json.dumps({"targets": entries}, ensure_ascii=False))
    return worst
