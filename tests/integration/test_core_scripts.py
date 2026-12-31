"""What the shell scripts of a unit start is what its `effects.yaml` names, and nothing else.

The scripts are written out in the source of the unit, in Python and in Rust, and run on
whichever machine they are sent to. Every literal of the files that start a shell which reads
as a script is read here as a shell reads it, and every word that stands where a command does
is looked for in the manifest: a program put into a script that no manifest names fails here,
and so does a file that starts a shell and is given to no unit.
"""

from __future__ import annotations

import ast
import itertools
import re
import tomllib
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.support.core.copies import CLIENTS, copies
from tests.support.manifests import taken

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]

#: What a POSIX shell does itself.
BUILTINS = frozenset(
    [
        "[",
        ":",
        ".",
        "alias",
        "bg",
        "break",
        "cd",
        "continue",
        "echo",
        "eval",
        "exit",
        "export",
        "false",
        "fg",
        "getopts",
        "hash",
        "jobs",
        "kill",
        "printf",
        "pwd",
        "read",
        "readonly",
        "return",
        "set",
        "shift",
        "test",
        "times",
        "trap",
        "true",
        "type",
        "ulimit",
        "umask",
        "unalias",
        "unset",
        "wait",
    ]
)

#: The words of its grammar, after which a command stands, or none.
GRAMMAR = frozenset(
    [
        "if",
        "then",
        "elif",
        "else",
        "while",
        "until",
        "do",
        "!",
        "{",
        "fi",
        "done",
        "esac",
        "}",
    ]
)

#: What starts a command it is given, and is read by nothing here.
UNREAD = frozenset(["nice", "nohup", "timeout", "setsid", "sudo"])

#: The names of a shell, which starts what the script after its `-c` does.
SHELLS = frozenset(("sh", "bash", "/bin/sh", "/bin/bash", "${SHELL:-/bin/sh}"))


class _Shell:
    """Reads one script for the words that stand where a command does."""

    def __init__(
        self, text: str, functions: set[str], runs: dict[str, int] | None = None
    ) -> None:
        self.text = text.replace("\\\n", "")
        self.at = 0
        self.functions = functions
        self.runs = runs or {}
        self.found: set[str] = set()

    def _past(self, pattern: str) -> str | None:
        """What a pattern matches here, which is then behind."""
        found = re.compile(pattern).match(self.text, self.at)
        if found is None:
            return None
        self.at = found.end()
        return found[0]

    def _expansion(self) -> str:
        """A variable, or a command, which is read as a script of its own."""
        start = self.at
        self.at += 1
        if self._past(r"\(\("):
            self.at = self.text.index("))", self.at) + 2
        elif self._past(r"\("):
            self.reads(")")
        elif self._past(r"\{"):
            while not self._past(r"\}"):
                if self.text[self.at] in "\"'$\\":
                    self._part()
                else:
                    self.at += 1
        else:
            self._past(r"\w+|[@*#?$!-]")
        return self.text[start : self.at]

    def _part(self) -> str:
        """What is quoted here, or expanded, or escaped, or one letter, without its quotes."""
        one = self.text[self.at]
        assert one != "`", "a command in backquotes is read by nothing here"
        if one == "$":
            return self._expansion()
        self.at += 1
        if one == "\\":
            self.at += 1
            return self.text[self.at - 1 : self.at]
        if one == "'":
            start, self.at = self.at, self.text.index("'", self.at) + 1
            return self.text[start : self.at - 1]
        if one != '"':
            return one
        said = ""
        while not self._past('"'):
            escaped = self._past(r'\\[\\"$`]')
            if escaped:
                said += escaped[1]
            elif self.text[self.at] in "$`":
                said += self._part()
            else:
                said += self.text[self.at]
                self.at += 1
        return said

    def _word(self) -> str:
        said = ""
        while self.at < len(self.text) and self.text[self.at] not in " \t\n;&|()<>":
            said += self._part()
        return said

    def _scripts(self, words: list[str]) -> None:
        """What words that are scripts of their own start."""
        for one in words:
            self.found |= _Shell(one, self.functions, self.runs).reads()

    def _runs(self, words: list[str]) -> None:
        """What one command is, and what it starts where it starts another."""
        while words and (kept := re.match(r"\w+=", words[0])):
            # Functions kept in a variable, or a loop, or what a shell is started with, to be
            # put before another script or to be one.
            if re.search(r"\w\(\) *\{|=\s*(?:for \w+ (?:in|do)|sh -c)\b", words[0]):
                self._scripts([words[0][kept.end() :]])
            words = words[1:]
        name, *rest = words or [":"]
        if name == "command" and rest[:1] == ["-v"]:
            return  # it looks for one
        if name in ("command", "exec"):
            self._runs(rest[1:] if rest[:1] == ["-p"] else rest)
        elif name in ("eval", "trap"):
            self._scripts([one for one in rest[:1] if one != "-"])
        elif name in BUILTINS:
            # What is written into a file for a shell to read.
            self._scripts([one for one in rest if one.startswith("exec ")])
        elif name in self.functions:
            given = rest[self.runs[name] :] if name in self.runs else []
            if given and re.search(r"\s", given[0]):
                self._scripts(given[:1])
            else:
                self._runs(given)
        else:
            assert name not in UNREAD, f"what `{name}` starts is read by nothing here"
            self.found.add(name)
            if name == "find":
                for at, one in enumerate(rest):
                    if one in ("-exec", "-execdir", "-ok", "-okdir"):
                        self._runs(["exec", *rest[at + 1 :]])
            elif name == "tar":
                if rest and re.match("-?[a-z]*z", rest[0]):
                    self.found.add("gzip")
            elif name == "xargs":
                while rest and rest[0].startswith("-"):
                    rest = rest[2 if re.fullmatch("-[InLPsE]", rest[0]) else 1 :]
                self._runs(["exec", *rest])
            elif name == "env":
                while rest and (rest[0].startswith("-") or "=" in rest[0]):
                    rest = rest[2 if rest[0] == "-u" else 1 :]
                if rest[:1] == ["pwd"]:
                    # The program of that name, which reads no `PWD`.
                    self.found.add("env pwd")
                else:
                    self._runs(["exec", *rest])
            elif name in SHELLS:
                self._scripts(
                    [
                        script
                        for option, script in itertools.pairwise(rest)
                        if re.fullmatch(r"-[a-z]*c", option)
                    ][:1]
                )

    def reads(self, end: str = "") -> set[str]:
        """Reads commands up to `end`, or to the end of the script."""
        words: list[str] = []
        cases = 0
        while self.at < len(self.text):
            if end and self._past(re.escape(end)):
                break
            if self._past(r"[ \t]+|#.*"):
                continue
            if redirected := self._past(r"\d*(<<?|>>?|<>)&?[ \t]*"):
                assert "<<" not in redirected, "a here-document is read by nothing here"
                self._word()
                continue
            if words and self._past(r"\(\)"):
                self.functions.add(words.pop())
                continue
            if operator := self._past(r";;\s*|[\n;&|()]"):
                self._runs(words)
                words = []
                if operator.startswith(";;") and cases:
                    self._pattern()
                continue
            if words or self.text[self.at] in "\"'$":
                words.append(self._word())
                continue
            word = self._word()
            if word == "case":
                self._past(r"[ \t]+")
                self._word()
                assert self._past(r"\s+in\s+")
                cases += 1
                self._pattern()
            elif word == "for":
                assert self._past(r"\s+\w+(\s+in\b)?")
                words = [] if self._past(r"\s+do\b") else [":"]
            elif word == "esac":
                cases -= 1
            elif word not in GRAMMAR:
                words.append(word)
        self._runs(words)
        return self.found

    def _pattern(self) -> None:
        """What a `case` is matched with, up to the bracket after it, or its end."""
        self._past(r"(?:\s*#.*\n)*\s*")
        if re.compile(r"esac\b").match(self.text, self.at):
            return
        while not self._past(r"\)"):
            self._part()


@dataclass(frozen=True)
class Literal:
    """A text written out in a source file."""

    at: str
    """The file, from the root, and the line."""
    within: str
    """The function it is in, or nothing."""
    text: str


def _joined(node: ast.JoinedStr) -> str:
    """An f-string, each value put into it as the name it has there in brackets."""
    return "".join(
        str(one.value)
        if isinstance(one, ast.Constant)
        else f"{{{ast.unparse(one.value)}}}"
        for one in node.values
        if isinstance(one, (ast.Constant, ast.FormattedValue))
    )


def _python(path: Path) -> Iterator[Literal]:
    """Every text of a Python file but its docstrings, each with where it is."""

    def walks(node: ast.AST, within: str) -> Iterator[Literal]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            within = node.name
        text = None
        if isinstance(node, ast.JoinedStr):
            text = _joined(node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        if text is not None:
            assert isinstance(node, ast.expr)
            yield Literal(f"{path.relative_to(ROOT)}:{node.lineno}", within, text)
            return
        for under in ast.iter_child_nodes(node):
            if not (
                isinstance(under, ast.Expr) and isinstance(under.value, ast.Constant)
            ):
                yield from walks(under, within)

    yield from walks(ast.parse(path.read_text("utf-8")), "")


#: What a Rust file is read as: comments, letters in quotes, and texts, raw or not.
_RUST = re.compile(
    r"//[^\n]*|/\*.*?\*/|'(?:\\.[^']*|[^'\\])'"
    r'|r(?P<marks>#*)"(?P<raw>.*?)"(?P=marks)|"(?P<text>(?:\\.|[^"\\])*)"',
    re.DOTALL,
)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}


def _shell(path: Path) -> Iterator[Literal]:
    """A script in a file of its own."""
    yield Literal(str(path.relative_to(ROOT)), "", path.read_text("utf-8"))


def _rust(path: Path) -> Iterator[Literal]:
    """Every text of a Rust file but those of its tests, each with where it is."""
    source = path.read_text("utf-8")
    source = re.split(r"#\[cfg\(test\)\]\n(?:pub )?mod \w+ \{", source)[0]
    for found in _RUST.finditer(source):
        text = found["raw"]
        if text is None:
            if found["text"] is None:
                continue
            text = re.sub(r"\\\n\s*", "", found["text"])
            text = re.sub(
                r"\\(.)",
                lambda one: _ESCAPES.get(one[1], one[1]),
                text,
                flags=re.DOTALL,
            )
        # As `format!` writes them, which nothing else has twice.
        text = text.replace("{{", "{").replace("}}", "}")
        line = source.count("\n", 0, found.start()) + 1
        yield Literal(f"{path.relative_to(ROOT)}:{line}", "", text)


@cache
def _literals(path: Path) -> tuple[Literal, ...]:
    reads = {".rs": _rust, ".sh": _shell, ".py": _python}[path.suffix]
    return tuple(reads(path))


#: What a text holds that is a script, or a part of one.
_SCRIPT = re.compile(
    r"\$\(|\"\$|&& |\|\| |; (?:do|then|fi|done|exit|exec|command)\b"
    r"|^exec |^env -|^#!/bin/sh|\bif \["
)


def _starts_a_shell(path: Path) -> bool:
    """Whether a file names a shell and gives it a script, or is or writes one."""
    if path.suffix == ".sh":
        return True
    literals = [one.text for one in _literals(path)]
    return any(
        (one in SHELLS and any(re.fullmatch("-[a-z]*c", next_) for next_ in after))
        or one.startswith(("#!/bin/sh", "exec /bin/sh "))
        or re.search(r"^(set -eu?$|\w+\(\) \{ |\w+=\$\{)", one, re.MULTILINE)
        or re.fullmatch(r"exec \w+ \d+", one)
        for one, after in zip(
            literals,
            (literals[at + 1 : at + 3] for at in range(len(literals))),
            strict=True,
        )
    )


@dataclass(frozen=True)
class Unit:
    """A unit whose scripts are read."""

    invariant: str
    files: tuple[str, ...]
    """Where they are written, as globs from the root."""
    stands: dict[str, str]
    """What a word stands for that only who runs the script knows, or nothing for a script
    that is read by itself."""
    runs: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])
    """Of a file, the functions that run what they are given, a command or a script, and after
    how many words it comes."""
    anothers: tuple[str, ...] = ()
    """The functions of these files whose scripts are another unit's."""


def _reaching(client: str) -> tuple[str, ...]:
    """The sources of a client, and of the SDK those it reaches a machine by with none its own."""
    own = f"packages/{CLIENTS[client]}/src/**/*.py"
    if client in copies("reach/ssh"):
        return (own, _PROGRAMS)
    return (own, _PROGRAMS, "packages/hmz-sdk-python/src/hmz/sdk/_internal/reach/*.py")


#: What finds, puts and removes the programs on a machine reached by a command, for them all.
_PROGRAMS = "packages/hmz-sdk-python/src/hmz/sdk/programs.sh"

#: What that script calls by a name of its own, and what a route's carrier gives it.
_REACH = {
    "$shell": "${SHELL}",
    "$one": "hmz-connector",
    "$carrier": "hmz-connector",
    "$1/hmz-daemon": "hmz-daemon",
    "$new/hmz-daemon": "hmz-daemon",
    # A function of its own, or the script itself, which is read where it is.
    "$1": "",
    # What `ssh` is given to run there, escaped.
    'eval "$(printf %b "$@")"': "",
    '$(printf %b "$0")': "",
}
_COGANCHOR = "packages/hmz-drivers/_kit/hmz/coganchor"
_ENVS = "packages/hmz-daemon/src/envs"
_DESK = "packages/hmz-daemon/src/desk"
_DRIVERS = "packages/hmz-drivers/_kit/hmz"


def _own(kind: str) -> tuple[str, ...]:
    """The files of Humanize's own drivers of a kind, each in a directory beside what they share."""
    manifests = sorted((ROOT / "packages/hmz-drivers").glob("*/hmz.toml"))
    return tuple(
        f"packages/hmz-drivers/{at.parent.name}/*_driver/**/*.py"
        for at in manifests
        if tomllib.loads(at.read_text("utf-8"))["type"] == kind
    )


#: The units whose `effects.yaml` names what their scripts start.
UNITS = {
    "cli": Unit("INV-CLI-005", _reaching("cli"), _REACH),
    "tui": Unit("INV-TUI-002", _reaching("tui"), _REACH),
    "web": Unit("INV-WEB-003", _reaching("web"), _REACH),
    "sdk": Unit("INV-SDK-001", _reaching("sdk"), _REACH),
    "daemon": Unit(
        "INV-DAEMON-001",
        ("packages/hmz-daemon/src/**/*.sh", "packages/hmz-daemon/src/**/*.rs"),
        {
            "$SHELL": "${SHELL}",
            # The login service is `hmz-daemon serve`, whose words follow the script.
            "$0": "hmz-daemon",
            "$git": "git",
            "$sees": "git",
            # What a sign-in, a driver or a search is told to run, which its caller names.
            "$@": "",
            # What `each_of` is told to run, which is read where it is told.
            "$1": "",
            # The Python of a flow's worker, and the one that makes its environment.
            "$1/bin/python": "python3",
            "$makes": "python3",
            "$making/venv/bin/python": "python3",
            # The question a login shell is asked, whose words are read by themselves.
            "{frame}": "",
            # The script of the login service, which is read where it stands by itself.
            "{runs}": "",
            "{script}": "",
            "{program}": "env",
            # What is put before a script, or is one, and is read where it is kept.
            "$closed": "",
            "$entries": "",
            "$is_free": "",
            "$is_home": "",
            "$is_home$is_free": "",
            # The name of a directory by itself.
            "$root/{beside}": "",
        },
        runs={
            f"{_ENVS}/looking.sh": {"keeps": 1},
            f"{_ENVS}/rewind.sh": {"keeps": 1, "each_of": 0},
            f"{_DESK}/search.sh": {"some": 0},
        },
    ),
    "desktop": Unit(
        "INV-DESKTOP-002",
        ("packages/hmz-desktop/src-tauri/src/**/*.rs", _PROGRAMS),
        {
            **_REACH,
            "${SHELL:-/bin/sh}": "${SHELL}",
            # What stops with the app is what runs the script above.
            "$@": "",
            "$0": "",
            "{}": "",
        },
    ),
    "envdriver": Unit(
        "INV-ENVDRV-005",
        (
            *_own("env-driver"),
            f"{_DRIVERS}/envdrivers/**/*.py",
            f"{_DRIVERS}/drivers/envdriving/**/*.py",
            f"{_COGANCHOR}/machines/**/*.py",
            f"{_COGANCHOR}/transport.py",
        ),
        {},
    ),
    "harnessdriver": Unit(
        "INV-HRNDRV-005",
        (
            *_own("harness-driver"),
            f"{_DRIVERS}/harnessdrivers/**/*.py",
            f"{_DRIVERS}/drivers/harnessdriving/**/*.py",
            f"{_COGANCHOR}/agents/acp.py",
            f"{_COGANCHOR}/tailing.py",
            f"{_COGANCHOR}/transport.py",
        ),
        {"env pwd": "env", "{said}": "env"},
        # What a container or a job does, which an env driver starts.
        anothers=("idling",),
    ),
}

#: The files that start a shell in the packages of the drivers, and are of no driver.
OTHERS = {
    # What signs an account in, whose shell pipes a key to the program it was given.
    f"{_COGANCHOR}/providers/login.py",
    # The carrier of a route, which the units above have a copy of each.
    f"{_COGANCHOR}/_internal/reach/dialing.py",
    f"{_COGANCHOR}/_internal/reach/ssh.py",
}


def programs(
    script: str, functions: set[str] | None = None, runs: dict[str, int] | None = None
) -> set[str]:
    """Every program a script may start, each as the script says it.

    Args:
      script: The script, or a part of one.
      functions: What is a function there, to which those it makes are added.
      runs: Those of them that run what they are given, and after how many words it comes.
    """
    return _Shell(script, set() if functions is None else functions, runs).reads()


def _is_only_tested(path: Path) -> bool:
    """Whether a Rust file is a module that `#[cfg(test)]` alone has, as the file above it says."""
    beside = (path.parent / name for name in ("mod.rs", "lib.rs", "main.rs"))
    above = [path.parent.with_suffix(".rs"), *beside]
    said = rf"#\[cfg\(test\)\]\s*mod {re.escape(path.stem)};"
    return path.suffix == ".rs" and any(
        re.search(said, one.read_text("utf-8")) for one in above if one.is_file()
    )


def _started(unit: Unit) -> dict[str, set[str]]:
    """Every program the scripts of a unit may start, each with where it is written."""
    literals = [
        one
        for path in sorted({path for glob in unit.files for path in ROOT.glob(glob)})
        if not re.search(
            r"\btests?\b|_tests\b|testing", f"{path.parent.name}/{path.name}"
        )
        and not _is_only_tested(path)
        and _starts_a_shell(path)
        for one in _literals(path)
        if one.within not in unit.anothers
    ]
    scripts = [
        one for one in literals if one.at.endswith(".sh") or _SCRIPT.search(one.text)
    ]
    functions: set[str] = set()
    for one in scripts:
        # Part of a script is put before another, whose functions the other calls.
        programs(one.text, functions, unit.runs.get(one.at))
    found: dict[str, set[str]] = {}
    for one in scripts:
        for name in programs(one.text, functions, unit.runs.get(one.at)):
            if name := unit.stands.get(name, name):
                found.setdefault(name, set()).add(one.at)
    for one in literals:
        if one.text in SHELLS:
            found.setdefault(one.text, set()).add(one.at)
    return found


def _declared(name: str) -> tuple[set[str], set[str]]:
    """What a unit's manifest lets it start, and which of it is there for its scripts."""
    text = (ROOT / "protocol" / name / "effects.yaml").read_text("utf-8")
    listed = re.search(r"^  exec:\n(.*?)^  \w", text, re.MULTILINE | re.DOTALL)
    assert listed is not None
    every: set[str] = set()
    scripts: set[str] = set()
    of_scripts = False
    for line in listed[1].splitlines():
        if comment := re.fullmatch(r" {4}# (.*)", line):
            of_scripts = re.search(r"\bscripts start\b", comment[1]) is not None
            continue
        entry = re.match(r' {4}- "?([^"\s]+)"?', line)
        assert entry is not None, line
        every.add(entry[1])
        if of_scripts:
            scripts.add(entry[1])
    if (takes := taken(name)) is not None:
        other, but = takes
        without = but.get(("subprocess", "exec"), set())
        beside, of_its = _declared(other)
        every |= beside - without
        scripts |= of_its - without
    return every, scripts


@pytest.mark.parametrize("name", UNITS)
def test_a_script_starts_no_program_that_its_unit_does_not_declare(name: str) -> None:
    """INV-CLI-005, INV-DESKTOP-002, INV-ENVDRV-005, INV-HRNDRV-005, INV-TUI-002, INV-WEB-003.

    And INV-DAEMON-001 and INV-SDK-001, of the scripts of these.
    """
    unit = UNITS[name]
    started = _started(unit)
    declared, _ = _declared(name)
    undeclared = {
        program: places
        for program, places in started.items()
        if program not in declared
    }

    assert started, f"{unit.invariant}: no script of {name} was found"
    assert undeclared == {}, unit.invariant


@pytest.mark.parametrize("name", UNITS)
def test_what_is_declared_for_scripts_is_started_by_one(name: str) -> None:
    """INV-CLI-005, INV-DESKTOP-002, INV-ENVDRV-005, INV-HRNDRV-005, INV-TUI-002, INV-WEB-003.

    And INV-DAEMON-001 and INV-SDK-001. It shows as well that the scripts are found, and read
    to their ends.
    """
    _, scripts = _declared(name)

    assert scripts
    assert scripts - set(_started(UNITS[name])) == set(), UNITS[name].invariant


def test_what_carries_a_route_starts_no_program_the_connector_does_not_declare() -> (
    None
):
    """REQ-CON-011: of the script they share, `hmz-connector` runs what comes before `probe`."""
    script = (ROOT / _PROGRAMS).read_text("utf-8")
    carries, ends, _ = script.partition("\numask 022\n")
    assert ends
    assert '[ "$mode" = connect ]' in carries
    functions: set[str] = set()
    programs(carries, functions)
    started = {_REACH.get(one, one) for one in programs(carries, functions)} - {""}
    declared, _ = _declared("connector")

    assert "hmz-connector" in started
    assert started <= declared


def test_every_file_of_the_drivers_that_starts_a_shell_is_of_a_unit() -> None:
    """INV-ENVDRV-005, INV-HRNDRV-005."""
    for name in ("envdriver", "harnessdriver"):
        # A place that has nothing in it is one that was moved: nothing would say so else.
        empty = [one for one in UNITS[name].files if not any(ROOT.glob(one))]
        assert empty == [], name
    given = {
        str(path.relative_to(ROOT))
        for unit in UNITS.values()
        for glob in unit.files
        for path in ROOT.glob(glob)
    }
    starting = {
        str(path.relative_to(ROOT))
        for package in (_COGANCHOR, _DRIVERS, "packages/hmz-drivers/*/*_driver")
        for path in ROOT.glob(f"{package}/**/*.py")
        if _starts_a_shell(path)
    }

    assert starting >= OTHERS
    assert starting - given == OTHERS


@pytest.mark.parametrize(
    ("script", "started"),
    [
        ("a; b && c || d | e & f\ng", set("abcdefg")),
        ("if a; then b; elif ! c; then d; else e; fi", set("abcde")),
        ("while a; do b; done; until c; do d; done", set("abcd")),
        ('for one in x y; do a "$one"; done; for p; do b; done', {"a", "b"}),
        ("case $x in x|y) a ;; (z) b ;; *) c;; esac; d", set("abcd")),
        ("case \"$(a)\" in 'b)') ;; esac", {"a"}),
        ("case $x in\n  # b)\n  x) a ;;\n  # c\n  # d)\nesac; e", {"a", "e"}),
        ("x=$(a \"$(b 'c; d')\" | e) f", {"a", "b", "e", "f"}),
        ('x=${y#*\\"z\\":}; case $x in *\\"z\\":*) a ;; esac', {"a"}),
        ('x=${y:-$(a)}; echo $((1 + 2)) "${z:-"$(b)"}"', {"a", "b"}),
        ("a 'b; c' \"d; e\" f\\; g # h; i\nj", {"a", "j"}),
        ("a >b 2>&1 <c 3<&-; >d e; 2>/dev/null f", {"a", "e", "f"}),
        ("a() { b; }; a; (c); { d; }", {"b", "c", "d"}),
        ("command -v a; command -p b; command c; exec d 3<&-; exec 2>&1", set("bcd")),
        ("env -u X -i Y=1 a; env -0; env pwd -P", {"a", "env", "env pwd"}),
        (
            "sh -c 'a; b' c; /bin/sh -lc \"exec d 'e'\"",
            {"sh", "/bin/sh", "a", "b", "d"},
        ),
        ("x='\n  for one do\n    a; done'; y='b() { c; }'; d", {"a", "c", "d"}),
        ('x=\'\n  sh -c "$y" sh\n  a || :\'; eval "$x"', {"sh", "a", "$x", "$y"}),
        ("eval \"a \\$x\"; trap 'b; c' 0; trap - 0", {"a", "b", "c"}),
        ("printf %s \"exec sh -c 'a'\" >b", {"sh", "a"}),
        ('exec "${SHELL:-/bin/sh}" -ilc a; "$x" b', {"${SHELL:-/bin/sh}", "a", "$x"}),
        ("a \\\n  b; [ -n c ] && . d", {"a"}),
        (" && { a || { b; }; }", {"a", "b"}),
        ("for one do a; done", {"a"}),
        ("find . -exec a {} + -o -exec b \\;", {"find", "a", "b"}),
        ("a | xargs -0 -n 9 sh -c 'b \"$@\"' sh", {"a", "xargs", "sh", "b"}),
    ],
)
def test_a_script_is_read_as_a_shell_reads_it(script: str, started: set[str]) -> None:
    assert programs(script) == started


@pytest.mark.parametrize(
    "script", ["a `b`", "a <<X\nb\nX", "nohup a", "a | timeout 3 b"]
)
def test_a_script_that_is_not_read_whole_is_no_script_that_passes(script: str) -> None:
    with pytest.raises(AssertionError):
        programs(script)
