"""What every unit test of `hmz.coganchor` runs under, besides what every unit test does.

And what one of them may ask for: one of Humanize's stores with something in it, and a
directory on a volume that folds case.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor._internal.places import data
from hmz.coganchor._internal.reach import ssh

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


@pytest.fixture
def data_store() -> Path:
    """The test's data directory, one of Humanize's stores, with the daemon's secrets in it.

    Returns:
      It, its links followed: `secrets.json` in it says `the daemon's secrets`.
    """
    held = Path(os.path.realpath(data()))
    held.mkdir(parents=True, exist_ok=True)
    (held / "secrets.json").write_text("the daemon's secrets\n")
    return held


@pytest.fixture
def folding(tmp_path: Path, record_property: Callable[[str, object], None]) -> Path:
    """`tmp_path`, on a Mac's volume shown to fold case -- as the test's home beside it is.

    A Mac's own volume folds case; no volume of a Linux runner does, so a test asking for this
    is skipped there. On a Mac, a file is made here and opened again under another case. Where
    that opens no file, or another, the volume tells case apart, and a test of what a volume
    folding case lets through would pass on it for want of the very case it is about: so it
    fails, loudly. That the volume folds is recorded with the test (`folds_case`, as a JUnit
    report has it).
    """
    if sys.platform != "darwin":
        pytest.skip(
            "only a Mac's volume folds case here; test_beneath checks the same judgement by "
            "device and inode, giving a store's own walk another name"
        )
    made = tmp_path / "Folded.txt"
    made.write_text("")
    other = tmp_path / "fOLDED.TXT"
    try:
        with other.open() as opened:
            same = os.path.samestat(os.fstat(opened.fileno()), made.stat())
    except FileNotFoundError:
        same = False
    if not same:
        pytest.fail(
            f"{tmp_path} tells case apart: {other.name} opens no {made.name}. This test is "
            "about a volume that folds case, as a Mac's own does, and proves nothing here."
        )
    record_property("folds_case", str(tmp_path))
    return tmp_path


def _prefix(
    host: str, port: int = 0, options: Sequence[tuple[str, str]] = ()
) -> tuple[str, ...]:
    """`ssh <host>`, whatever else the host is told."""
    del port, options
    return ("ssh", host)


@pytest.fixture(autouse=True)
def _ssh_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ssh line, which is `hmz.reach`'s: as the setting has it by default, and bare."""
    monkeypatch.setattr(ssh, "reused", lambda: True)
    monkeypatch.setattr(ssh, "prefix", _prefix)
