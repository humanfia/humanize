"""The programs of a release as `hmz-web` has them fetched: REQ-WEB-010."""

from __future__ import annotations

import signal
import socket
import threading
from typing import TYPE_CHECKING
from unittest import mock

import pytest

import hmz.web
from hmz.sdk import frontend
from hmz.web.command import run
from tests.support import releases
from tests.support.releases import VERSION, GitHub, Released

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@pytest.fixture(scope="module")
def certified(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return releases.certified(tmp_path_factory.mktemp("certificates"))


@pytest.fixture
def github(certified: tuple[Path, Path]) -> Generator[GitHub]:
    with releases.serving(certified) as held:
        yield held


@pytest.fixture
def released(
    tmp_path: Path, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> Released:
    releases.nowhere(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(tmp_path))
    return Released(tmp_path, github, monkeypatch)


@pytest.fixture
def served(released: Released, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What was among the programs as each page was served."""
    there: list[list[str]] = []

    def serve(**_: object) -> None:
        there.append(released.left())

    monkeypatch.setattr(hmz.web, "serve", serve)
    return there


def test_the_programs_are_there_before_it_serves(
    released: Released,
    github: GitHub,
    served: list[list[str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-WEB-010 (Installed without hmz): what starts the daemon finds one."""
    assert run(["--no-open"]) == 0
    assert served == [[VERSION]]
    assert (released.at / "hmz-daemon").is_file()
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith(f"hmz-web: fetching hmz-daemon {VERSION}\n")
    asked = list(github.asked)
    assert run(["--no-open"]) == 0
    assert github.asked == asked
    assert capsys.readouterr() == ("", "")


@pytest.mark.usefixtures("released", "served")
def test_nothing_is_said_of_it_where_it_is_to_be_quiet(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["--no-open", "-q"]) == 0
    assert capsys.readouterr() == ("", "")


def test_one_that_cannot_be_fetched_is_a_controller_not_reached(
    released: Released,
    github: GitHub,
    served: list[list[str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-WEB-010 (It cannot be fetched)."""
    github.status = 404
    assert run(["--no-open", "-q"]) == 3
    assert served == []
    assert released.left() == []
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.startswith("hmz-web: the controller cannot be reached: ")
    assert released.url in said.err


@pytest.mark.parametrize("by", [signal.SIGTERM, signal.SIGHUP])
def test_what_stops_it_as_it_fetches_leaves_nothing_behind(
    by: signal.Signals,
    released: Released,
    github: GitHub,
    served: list[list[str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz-web(1): it stops on either, as cleanly as while it serves."""
    github.halts.clear()

    def ends() -> None:
        assert github.halfway.wait(30)
        signal.pthread_kill(main, by)

    main = threading.get_ident()
    threading.Thread(target=ends, daemon=True).start()
    before = signal.getsignal(by)
    assert run(["--no-open", "-q"]) == 0
    assert (released.left(), served) == ([], [])
    assert signal.getsignal(by) == before
    assert capsys.readouterr() == ("", "")


@pytest.mark.usefixtures("served")
def test_a_line_that_serves_nothing_fetches_nothing(github: GitHub) -> None:
    for line in (["--host", "nowhere"], ["--help"]):
        with pytest.raises(SystemExit):
            run(line)
    assert run(["-t", "nosuch"]) == 1
    assert github.asked == []


@pytest.mark.usefixtures("released")
def test_nothing_is_fetched_where_a_daemon_runs(
    github: GitHub, served: list[list[str]]
) -> None:
    from hmz.sdk._internal import where

    with (
        socket.socket(socket.AF_UNIX) as listens,
        where.reached(where.at()) as reaching,
    ):
        listens.bind(reaching)
        listens.listen()
        assert run(["--no-open"]) == 0
    assert (github.asked, served) == ([], [[]])


def test_a_checkout_fetches_nothing(
    released: Released, github: GitHub, served: list[list[str]]
) -> None:
    released.becomes("0.0.0")
    with mock.patch.object(frontend, "release", return_value=""):
        assert run(["--no-open"]) == 0
    assert (github.asked, len(served)) == ([], 1)
