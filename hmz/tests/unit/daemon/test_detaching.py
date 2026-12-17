"""`hmz.daemon.detaching`: the environment this machine's daemon runs in."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hmz.daemon.detaching import path_kept_absolute


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (":/usr/bin:bin:./x::/opt/a b:../y:/bin:", "/usr/bin:/opt/a b:/bin"),
        ("/usr/bin:/bin", "/usr/bin:/bin"),
    ],
)
def test_the_path_keeps_only_its_absolute_entries_in_their_order(
    monkeypatch: pytest.MonkeyPatch, given: str, kept: str
) -> None:
    monkeypatch.setenv("PATH", given)

    path_kept_absolute()

    assert os.environ["PATH"] == kept


@pytest.mark.parametrize("given", [None, "", ".:bin:"])
def test_a_path_unset_or_left_with_no_entry_is_the_standard_one_never_empty(
    monkeypatch: pytest.MonkeyPatch, given: str | None
) -> None:
    if given is None:
        monkeypatch.delenv("PATH", raising=False)
    else:
        monkeypatch.setenv("PATH", given)

    path_kept_absolute()

    entries = os.environ["PATH"].split(os.pathsep)
    assert entries
    assert all(Path(one).is_absolute() for one in entries)
