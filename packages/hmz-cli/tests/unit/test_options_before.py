"""The options every command takes, given before its name: hmz(1), SYNOPSIS and OPTIONS."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

import pytest

import hmz.cli
from hmz.cli import main, tree
from hmz.cli.tree import Arg, Call, Command

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

#: What hmz(1) lists, each alone and all together, in every way a line may write them.
GIVEN: tuple[tuple[str, ...], ...] = (
    ("--json",),
    ("--no-color",),
    ("-q",),
    ("--quiet",),
    ("-v",),
    ("--verbose",),
    ("-y",),
    ("--yes",),
    ("-t", "gone"),
    ("-tgone",),
    ("--target", "gone"),
    ("--target=gone",),
    ("-w", "/somewhere"),
    ("--workspace=/somewhere",),
    ("-t", "gone", "-t", "lost"),
    ("-t", "gone", "-w", "/somewhere", "--json", "-y", "--no-color", "-q", "-v"),
)


def _asked(call: Call) -> None:
    call.answers({"to": call.target, "quiet": call.quiet}, [f"asked {call.target}"])


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    """A group of one command that writes to one target, and one that writes to several."""
    group = Command(
        "greet",
        "Open",
        commands=(
            Command("say", "Back", args=(tree.WORKSPACE,), run=_asked),
            Command("tell", "Back", several=True, run=_asked),
            Command("name", "Back", args=(Arg(("name",), "Close"),), run=_asked),
        ),
    )
    monkeypatch.setattr(tree, "commands", lambda: {"greet": group})


@pytest.fixture
def own(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    """The lines that commands reading their own are given, by command."""
    lines: list[tuple[str, list[str]]] = []

    def takes(name: str) -> Callable[[list[str]], int]:
        def read(argv: list[str]) -> int:
            lines.append((name, argv))
            return 0

        return read

    monkeypatch.setattr(
        hmz.cli,
        "COMMANDS",
        {
            name: (reads if name == "run" else takes(name), says)
            for name, (reads, says) in hmz.cli.COMMANDS.items()
        },
    )
    monkeypatch.setattr(hmz.cli, "discovered_commands", dict)
    monkeypatch.setattr(hmz.cli, "_run", takes("run"))
    return lines


def _leaves(
    path: tuple[str, ...], command: Command
) -> Iterator[tuple[tuple[str, ...], Command]]:
    if not command.commands:
        yield path, command
    for one in command.commands:
        yield from _leaves((*path, one.name), one)


def _ends(argv: Sequence[str]) -> int:
    try:
        return main(list(argv))
    except SystemExit as ended:
        return int(ended.code or 0)


def test_each_means_before_a_command_what_it_means_after(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given: list[Any] = []

    def attempts(call: Call, _: Command) -> tuple[int, None]:
        given.append((call.path, vars(call.given), call.target, call.json))
        given.append((call.quiet, call.verbose))
        return 0, None

    monkeypatch.setattr(tree, "_attempt", attempts)
    # Looked for at each line, and none of these is one: it is most of the time this takes.
    monkeypatch.setattr(hmz.cli, "discovered_commands", dict)

    def said(*argv: str) -> Any:
        given.clear()
        return _ends(argv), capsys.readouterr(), list(given)

    taken = refused = 0
    for name, root in tree.commands().items():
        for path, command in _leaves((name,), root):
            needed = [
                word
                for arg in tree.taken(command)
                if arg.required or arg.positional
                for word in (
                    [(arg.choices or ("1",))[0]]
                    if arg.positional
                    else [arg.flags[-1], "1"]
                )
            ]
            for options in GIVEN:
                after = said(*path, *options, *needed)
                assert said(*options, *path, *needed) == after, (options, path)
                assert after[0] in (0, 2)
                taken += after[0] == 0
                refused += after[0] == 2
    assert taken
    assert refused


@pytest.mark.usefixtures("small")
@pytest.mark.parametrize(
    ("line", "targets"),
    [
        (["-t", "a", "greet", "say", "-t", "b"], ["b"]),
        (["-t", "a", "-t", "b", "greet", "say", "-t", "c"], ["c"]),
        (["-t", "a", "greet", "tell", "-t", "b"], ["a", "b"]),
        (["-t", "a", "-t", "b", "greet", "tell"], ["a", "b"]),
    ],
)
def test_a_target_given_in_both_places(
    line: list[str], targets: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """The later wins, but where a command takes several, which has them all, in order."""
    assert main([*line, "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert [one["to"] for one in said.get("targets", [said])] == targets


@pytest.mark.usefixtures("small")
def test_two_targets_in_one_place_are_refused_where_one_is_taken(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for line in (
        ["-t", "a", "-t", "b", "greet", "say"],
        ["greet", "say", "-t", "a", "-t", "b"],
        ["-t", "c", "greet", "say", "-t", "a", "-t", "b"],
    ):
        assert main(["--json", *line]) == 2
        assert json.loads(capsys.readouterr().out)["error"]["code"] == 400


@pytest.mark.usefixtures("small")
def test_a_workspace_given_in_both_places_is_the_later_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    named: list[str | None] = []

    def attempt(call: Call, _: Command) -> tuple[int, None]:
        named.append(call.workspace)
        return 0, None

    monkeypatch.setattr(tree, "_attempt", attempt)
    assert main(["-w", "/a", "greet", "say", "-w", "/b"]) == 0
    assert named == ["/b"]


@pytest.mark.parametrize(
    ("line", "command", "words"),
    [
        (["--json", "ctl", "status"], "ctl", ["status", "--json"]),
        (
            ["-t", "a", "ctl", "runners", "-t", "b"],
            "ctl",
            ["runners", "-t", "a", "-t", "b"],
        ),
        (["--json", "service", "status"], "service", ["status", "--json"]),
        (["-q", "connector", "tcp", "--x"], "connector", ["tcp", "-q", "--x"]),
        (["--json", "doctor", "-t", "a"], "doctor", ["--json", "-t", "a"]),
        (["-w", "/a", "web", "-w", "/b"], "web", ["-w", "/a", "-w", "/b"]),
        (["-qv", "update"], "update", ["-q", "-v"]),
        (["-qta", "doctor"], "doctor", ["-q", "-ta"]),
        (["--json", "run", "-f", "x", "do"], "run", ["--json", "-f", "x", "do"]),
        # Nothing under it is named, so that it says what there is.
        (["--json", "ctl"], "ctl", []),
        (["service", "--json"], "service", []),
        (["-t", "a", "connector", "-q"], "connector", []),
    ],
)
def test_a_command_that_reads_its_own_line_reads_them_there(
    own: list[tuple[str, list[str]]], line: list[str], command: str, words: list[str]
) -> None:
    assert main(line) == 0
    assert own == [(command, words)]


@pytest.mark.usefixtures("own", "small")
def test_a_command_under_run_is_given_them(monkeypatch: pytest.MonkeyPatch) -> None:
    under = Command("run", "Open", commands=(Command("list", "Back", run=_asked),))
    monkeypatch.setattr(tree, "commands", lambda: {"run": under})
    asked: list[str | None] = []

    def attempt(call: Call, _: Command) -> tuple[int, None]:
        asked.append(call.target)
        return 0, None

    monkeypatch.setattr(tree, "_attempt", attempt)
    assert main(["-t", "a", "run", "list", "-t", "b"]) == 0
    assert asked == ["b"]


def test_no_color_may_be_given_on_both_sides_of_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[list[str]] = []

    def reads(argv: list[str], *_: Any, **__: Any) -> None:
        read.append(argv)
        raise SystemExit(2)

    monkeypatch.setattr("hmz.sdk.lines.read", reads)
    line = ["--no-color", "run", "--no-color", "-f", "x", "--", "--no-color"]
    assert _ends(line) == 2
    assert read == [["-f", "x", "--", "--no-color"]]


@pytest.mark.usefixtures("small")
def test_a_group_named_with_nothing_but_them_writes_its_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["greet"]) == 0
    page = capsys.readouterr()
    for line in (["--json", "greet"], ["greet", "--json"], ["-t", "a", "greet", "-q"]):
        assert main(line) == 0
        assert capsys.readouterr() == page
    # What no command takes is refused there as anywhere.
    assert _ends(["greet", "--loud"]) == 2


def test_with_no_command_they_change_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 0
    page = capsys.readouterr()
    for line in (["--json"], ["-q", "--no-color"], ["-t", "a"]):
        assert main(line) == 0
        assert capsys.readouterr() == page
    assert main(["--json", "--help"]) == 0
    assert capsys.readouterr().out.startswith("Usage: hmz")


@pytest.mark.usefixtures("small")
@pytest.mark.parametrize("path", [("nosuch",), ("greet", "nosuch")], ids=" ".join)
def test_an_unknown_command_is_a_line_that_cannot_be_read(
    path: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1) has a document only of what is found wrong once the line is read."""
    for line in (path, ("--json", *path), (*path, "--json"), ("-q", *path)):
        assert _ends(line) == 2
        said = capsys.readouterr()
        assert said.out == ""
        assert "nosuch" in said.err


@pytest.mark.parametrize("group", ["ctl", "connector", "service"])
def test_a_group_asked_for_its_help_writes_it_with_them_on_either_side(
    group: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _ends([group, "--help"]) == 0
    page = capsys.readouterr()
    assert page.out.startswith(f"usage: hmz {group} ")
    for line in (
        ["-q", group, "-h"],
        ["--no-color", group, "--help"],
        [group, "-q", "--help"],
        ["-v", group, "--json", "-q", "-h"],
        [group, "-qh"],
        [group, "-hq"],
        ["-v", group, "-qhv"],
    ):
        assert _ends(line) == 0, line
        assert capsys.readouterr() == page, line


@pytest.mark.parametrize("letters", ["-qh", "-hq", "-hv", "-yh", "-qvh", "-hx"])
@pytest.mark.parametrize(
    "path",
    [(), *((one,) for one in ("remote", "env", "run", "doctor", "version", "tui"))],
    ids=" ".join,
)
def test_help_among_letters_written_as_one_word_is_help(
    path: tuple[str, ...], letters: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _ends([*path, "-h"]) == 0
    page = capsys.readouterr()
    assert page.out.lower().startswith("usage: hmz")
    for line in ([*path, letters], ["-q", *path, letters]):
        assert _ends(line) == 0, line
        assert capsys.readouterr() == page, line


def test_help_among_letters_is_help_of_a_group_within_a_group(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inner = Command("inner", "Open", commands=(Command("say", "Back", run=_asked),))
    outer = Command("outer", "Open", commands=(inner,))
    monkeypatch.setattr(tree, "commands", lambda: {"outer": outer})
    assert _ends(["outer", "inner", "-h"]) == 0
    page = capsys.readouterr()
    assert _ends(["outer", "inner", "-qh"]) == 0
    assert capsys.readouterr() == page


@pytest.mark.parametrize("package", ["hmz-tui", "hmz-web"])
def test_a_command_not_installed_is_said_in_a_document_under_json(
    package: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    name = package.removeprefix("hmz-")
    monkeypatch.setattr(hmz.cli, "discovered_commands", dict)
    monkeypatch.setitem(sys.modules, f"hmz.{name}", None)
    for line in (["--json", name], [name, "--json"], ["-q", name, "--json", "-v"]):
        assert _ends(line) == 4, line
        said = capsys.readouterr()
        assert (json.loads(said.out)["error"]["code"], said.err) == (501, "")
    assert _ends([name]) == 4
    said = capsys.readouterr()
    assert said.out == ""
    assert f"{package} is not installed" in said.err
    # Its help needs none of it.
    for line in (
        ["--json", name, "--help"],
        ["--json", name, "-qh"],
        [name, "--json", "-vh"],
        ["--json", name, "-hq"],
        ["--json", name, "-w", "/somewhere", "-qh"],
    ):
        assert _ends(line) == 0, line
        assert capsys.readouterr().out.startswith(f"usage: hmz {name} "), line


def test_the_version_is_written_as_they_say(capsys: pytest.CaptureFixture[str]) -> None:
    for line, same in (
        (["--no-color", "--version"], ["version"]),
        (["-q", "--version"], ["version", "-q"]),
        (["--json", "--version"], ["version", "--json"]),
    ):
        assert main(same) == 0
        page = capsys.readouterr()
        assert main(line) == 0
        assert capsys.readouterr() == page


@pytest.mark.usefixtures("small")
@pytest.mark.parametrize(
    "line",
    [
        # None of them takes a value it was not given, and no other option is one of them.
        ["-t"],
        ["-t", "--json", "greet", "say"],
        ["--target"],
        ["-w", "-q", "greet", "say"],
        ["--json=1", "greet", "say"],
        ["--js", "greet", "say"],
        ["--loud", "greet", "say"],
        ["-qx", "greet", "say"],
        ["--", "greet", "say"],
        ["-y", "greet", "say"],
        ["-w", "/a", "greet", "tell"],
    ],
    ids=" ".join,
)
def test_what_a_command_does_not_take_is_refused(
    line: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert _ends(line) == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err


@pytest.mark.usefixtures("small")
def test_a_word_of_a_command_is_not_read_as_one_of_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["greet", "name", "--", "--json"]) == 0
    assert capsys.readouterr().out == "asked \n"
