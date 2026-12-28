"""`hmz flow source`: the flowverses listed, one shown, and flows installed and removed."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace as Said
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree

ANSWER: dict[str, list[Any]] = {"verses": [], "installed": [], "updates": []}

#: What an install says of what a package may do.
RUNS = (
    "A package may run a command of its own as it is installed or updated, with all your "
    "rights and outside the sandbox. Install only what you trust."
)


@pytest.fixture
def verses(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The flowverses family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    return client.flowverses


def _typed(
    monkeypatch: pytest.MonkeyPatch, line: str, *, terminal: bool = True
) -> None:
    """Puts somebody at the terminal who types one line, or nobody."""
    typed = io.StringIO(line)
    typed.isatty = lambda: terminal  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", typed)


def _kept(**said: Any) -> Said:
    held: dict[str, Any] = {
        "verses": (),
        "installed": (),
        "updates": (),
        "said": "",
        "answer": ANSWER,
        "skipped": (),
    }
    return Said(**(held | said))


def test_the_flowverses_and_what_is_installed_are_listed_under_headings(
    verses: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    verses.list.return_value = _kept(
        verses=(
            Said(
                name="official",
                origin="builtin",
                url="https://x/official",
                installed=2,
                fetched=True,
                error="",
            ),
            Said(
                name="team",
                origin="workspace",
                url="",
                installed=0,
                fetched=False,
                error="",
            ),
            Said(
                name="odd",
                origin="user",
                url="/srv/odd",
                installed=0,
                fetched=True,
                error="/srv/odd has no hmz.toml",
            ),
        ),
        installed=(
            Said(flow="ralph", version="1.0.0", verse="official"),
            Said(flow="@team/review", version="0.2.0", verse="team"),
        ),
        updates=(Said(flow="ralph", to="1.1.0"),),
        skipped=(
            Said(at="/w/.hmz/flows/odd", why="/u/odd names a flowverse odd already"),
        ),
    )

    assert main(["flow", "source", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Flowverses",
        "  official  builtin    https://x/official  2",
        "  team      workspace  local               0  Not fetched yet.",
        "  odd       user       /srv/odd            0  /srv/odd has no hmz.toml",
        "Installed",
        "  ralph         1.0.0  official  1.1.0 out",
        "  @team/review  0.2.0  team",
        "1 skipped",
        "  /w/.hmz/flows/odd  /u/odd names a flowverse odd already",
    ]

    assert main(["flow", "source", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == ANSWER


def test_nothing_installed_is_said_where_it_would_be_listed(
    verses: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    verses.list.return_value = _kept()

    assert main(["flow", "source", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Flowverses",
        "Installed",
        "  No flows installed yet.",
    ]


def _index(**said: Any) -> Said:
    held: dict[str, Any] = {
        "name": "team",
        "url": "https://x/team",
        "origin": "user",
        "fetched": True,
        "edited": False,
        "error": "",
        "flows": (),
        "skipped": (),
        "answer": {"name": "team"},
    }
    return Said(**(held | said))


def test_a_flowverse_is_shown_a_version_a_line(
    verses: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    verses.get.return_value = _index(
        edited=True,
        flows=(
            Said(
                flow="@team/review",
                installed="v1.0.0",
                description="Reviews",
                versions=(
                    Said(version="v1.1.0-rc.1", prerelease=True, semver=True),
                    Said(version="v1.0.0", prerelease=False, semver=True),
                    Said(version="main", prerelease=False, semver=False),
                ),
                entries=(),
            ),
            Said(
                flow="@team/held",
                installed="",
                description="",
                versions=(Said(version="current", prerelease=False, semver=False),),
                entries=(
                    Said(key="x", name="Ex", description="Does x"),
                    Said(key="y", name="", description=""),
                ),
            ),
        ),
        skipped=(Said(at="flows/x", why="unreadable"),),
    )

    assert main(["flow", "source", "show", "team"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "team  https://x/team  user",
        "Something is written into it: fetching resets it to what its repository says.",
        "@team/review  v1.1.0-rc.1 (pre)  -          Reviews",
        "@team/review  v1.0.0             Installed  Reviews",
        "@team/review  main *             -          Reviews",
        "@team/held    current            -",
        "Entry points",
        "  @team/held:x  Ex  Does x",
        "  @team/held:y",
        "1 skipped",
        "  flows/x  unreadable",
    ]
    verses.get.assert_called_once_with("team", str(Path.cwd()))

    assert main(["flow", "source", "show", "team", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": "team"}


@pytest.mark.parametrize(
    ("fetched", "says"),
    [(True, "This flowverse lists no flow."), (False, "Not fetched yet.")],
)
def test_a_flowverse_listing_nothing_says_why(
    verses: mock.Mock, capsys: pytest.CaptureFixture[str], fetched: bool, says: str
) -> None:
    verses.get.return_value = _index(url="", fetched=fetched)

    assert main(["flow", "source", "show", "team"]) == 0

    assert capsys.readouterr().out.splitlines() == ["team  local  user", says]


def test_a_flowverse_that_is_none_says_why(
    verses: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    verses.get.return_value = _index(error="/srv/x has no hmz.toml")

    assert main(["flow", "source", "show", "team"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "team  https://x/team  user",
        "/srv/x has no hmz.toml",
    ]


@pytest.mark.parametrize(
    ("line", "change", "given"),
    [
        (
            ["flow", "source", "add", "git+https://x/f"],
            "add",
            ("git+https://x/f", None),
        ),
        (
            ["flow", "source", "add", "/srv/f.zip", "--name", "team"],
            "add",
            ("/srv/f.zip", "team"),
        ),
        (["flow", "source", "sync", "team"], "fetch", ("team",)),
        (["flow", "install", "@team/review"], "install", ("@team/review", None)),
        (
            ["flow", "install", "@team/review", "--version", "v1.1.0"],
            "install",
            ("@team/review", "v1.1.0"),
        ),
        (["flow", "source", "rm", "team", "-y"], "remove", ("team",)),
        (["flow", "rm", "@team/review", "--yes"], "uninstall", ("@team/review",)),
    ],
)
def test_a_change_says_what_the_daemon_said_it_did(
    verses: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    line: list[str],
    change: str,
    given: tuple[str | None, ...],
) -> None:
    getattr(verses, change).return_value = _kept(
        said="done it", answer={"said": "done it"} | ANSWER
    )

    assert main(line) == 0
    assert capsys.readouterr().out == "done it\n"
    getattr(verses, change).assert_called_once_with(*given, workspace=str(Path.cwd()))

    assert main([*line, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"said": "done it"} | ANSWER


@pytest.mark.parametrize(
    ("line", "change", "asks"),
    [
        (
            ["flow", "source", "rm", "team"],
            "remove",
            "Remove team and every flow installed out of it? [y/N] ",
        ),
        (["flow", "rm", "ralph"], "uninstall", "Uninstall ralph? [y/N] "),
    ],
)
def test_removing_asks_first_and_takes_only_a_yes(
    verses: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    line: list[str],
    change: str,
    asks: str,
) -> None:
    getattr(verses, change).return_value = _kept(said="gone")

    _typed(monkeypatch, "n\n")
    assert main(line) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == f"{asks}hmz {' '.join(line[:-1])}: Nothing was changed.\n"
    getattr(verses, change).assert_not_called()

    _typed(monkeypatch, "Yes\n")
    assert main(line) == 0
    said = capsys.readouterr()
    assert said.out == "gone\n"
    assert said.err == asks
    getattr(verses, change).assert_called_once_with(line[-1], workspace=str(Path.cwd()))


def test_nobody_at_a_terminal_is_not_asked_and_nothing_is_removed(
    verses: mock.Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _typed(monkeypatch, "y\n", terminal=False)

    assert main(["flow", "source", "rm", "team"]) == 1

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (
        "hmz flow source rm: Nobody is at a terminal to ask; run it again with `-y`.\n"
    )

    _typed(monkeypatch, "y\n")
    assert main(["flow", "rm", "ralph", "--json"]) == 1

    said = capsys.readouterr()
    assert json.loads(said.out) == {
        "error": {
            "code": 0,
            "message": "Nobody is at a terminal to ask; run it again with `-y`.",
        }
    }
    assert said.err == ""
    verses.remove.assert_not_called()
    verses.uninstall.assert_not_called()


def test_the_help_of_install_says_what_a_package_may_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-001: the help, on standard output, says what installing one gives it."""
    with pytest.raises(SystemExit) as ended:
        main(["flow", "install", "--help"])
    assert ended.value.code == 0
    said = capsys.readouterr()
    assert RUNS in " ".join(said.out.split())
    assert said.err == ""
