"""The suite's own places: what a test's home and temporary directory are undone to.

A thread that outlives its test reads the environment after the test's own home and `TMPDIR`
were given back. What is under them is the suite's, never the home or the daemon of whoever
runs it (`_suite_places` in `hmz/tests/homes.py`).
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import hmz.sdk._internal.places as _hmz_places
from tests.support import daemons
from tests.support.homes import QUIET, home_of

if TYPE_CHECKING:
    import pytest


def test_a_tests_home_and_temporary_directory_are_undone_to_the_suites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    homes = (
        _hmz_places.config,
        _hmz_places.data,
        _hmz_places.state,
        _hmz_places.cache,
    )
    assert [one() for one in homes] == [
        home_of(tmp_path) / kind / "hmz"
        for kind in ("config", "data", "state", "cache")
    ]
    mine = _hmz_places.machine()

    # As the end of the test does it, for whatever of it is still going.
    monkeypatch.undo()

    suite = _hmz_places.data()
    assert suite.parent.parent.name == "home"
    assert not suite.is_relative_to(tmp_path)
    between = Path(os.environ["TMPDIR"])
    assert (between.name, between.parent) == ("between", suite.parent.parent.parent)
    assert tempfile.gettempdir() == str(between)
    # The suite's runtime directory beside its home and `TMPDIR`, apart from both.
    run = Path(os.environ["XDG_RUNTIME_DIR"])
    assert (run.name, run.parent) == ("run", between.parent)
    assert _hmz_places.machine() == run / mine.name
    kept = (suite.parent.parent / "config" / "hmz" / "settings.toml").read_text()
    assert kept == QUIET


def test_a_tests_home_directory_and_path_are_undone_to_the_suites(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.support.homes import APART_IN, ON_CI, THEIRS, guards_the_home

    mine = Path.home()

    monkeypatch.undo()

    # `~` is never the home of whoever runs the suite, nor in it but where the suite keeps its
    # directories on a CI runner, which has no other place for them, nor is what they installed
    # found.
    nobody = Path.home()
    assert nobody not in (mine, Path(THEIRS["HOME"]))
    assert (nobody.name, nobody.parent) == (
        "nobody",
        _hmz_places.data().parents[2],
    )
    legacy = Path("~/.hmz").expanduser().resolve()
    theirs = Path(THEIRS["HOME"]).resolve()
    assert (
        not guards_the_home()
        or not legacy.is_relative_to(theirs)
        or (ON_CI and APART_IN is not None and legacy.is_relative_to(APART_IN))
    )
    searched = os.environ["PATH"].split(os.pathsep)
    assert set(searched) <= {
        *daemons.path().split(os.pathsep),
        str(Path(sys.executable).parent),
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    }


def test_what_names_a_test_directory_in_their_home_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support import homes

    theirs = tmp_path / "theirs"
    (theirs / "envdrivers").mkdir(parents=True)
    history = theirs / "history.jsonl"
    history.write_text('{"workspace": "/their/own/project"}\n')
    (theirs / "settings.toml").write_text(QUIET + "listen = []\n")
    monkeypatch.setattr(homes, "_THEIR_HOMES", (theirs,))
    marks = frozenset({str(tmp_path / "mine")})
    before = homes.kept_there()

    # Whoever runs the suite goes on using it: nothing of that is a test's.
    with history.open("a") as held:
        held.write('{"workspace": "/their/own/other"}\n')
    (theirs / "identity").write_text("theirs")
    assert homes.written_there(before, marks) == []

    with history.open("a") as held:
        held.write(f'{{"workspace": "{tmp_path / "mine"}"}}\n')
    kept = theirs / "envdrivers" / "scratch"
    kept.mkdir()
    (kept / "hmz.toml").write_text(f"url = '{tmp_path / 'mine'}'\n")
    (theirs / "web-port").write_text(f"{tmp_path / 'mine'}")
    assert homes.written_there(before, marks) == [
        str(kept),
        str(history),
        str(theirs / "web-port"),
    ]
    # Looked at again, what has not changed since is not found twice.
    assert homes.written_there(homes.kept_there(), marks) == []
    # Before the suite's own look at their home, which is the real one again.
    monkeypatch.undo()
