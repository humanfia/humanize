"""What every view of the terminal interface is drawn with: the harnesses as the daemon names them.

A view names a harness by the product its harness driver's `hmz.toml` names, which the daemon
says in `harnessdrivers.list` and the view learns (`chips.learn`). Each test starts from a
daemon that has said it of hmz's own drivers, read off their `hmz.toml` files as it would, and
from a person who has kept nothing of how the interface looks or what it speaks.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from hmz.tui import own
from hmz.tui._internal import words
from hmz.tui.views import chips

#: hmz's own harness drivers, a directory apiece.
_BUILTIN = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "hmz-drivers"
    / "src"
    / "hmz"
    / "harnessdrivers"
    / "builtin"
)

#: What `harnessdrivers.list` says of each of them: its id, the product and its aliases.
LISTED = tuple(
    {
        "id": said["id"],
        "name": said["name"],
        "aliases": list(said.get("driver", {}).get("aliases", ())),
    }
    for said in (
        tomllib.loads(one.read_text(encoding="utf-8"))
        for one in sorted(_BUILTIN.glob("*/hmz.toml"))
    )
)


@pytest.fixture(autouse=True)
def _named(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon has named every harness of hmz's own."""
    monkeypatch.setattr(chips, "_LEARNED", {})
    chips.learn(LISTED)


@pytest.fixture(autouse=True)
def _nothing_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is kept of how the interface looks, and it speaks English.

    Both are held for the process, and what one test kept is what the next interface made in
    it would speak.
    """
    monkeypatch.setattr(own, "_known", own.Kept())
    monkeypatch.setattr(own, "_unwritten", None)
    monkeypatch.setattr(words, "_spoken", "en")
