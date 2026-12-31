"""Which `hmz-connector` the SDK runs: one of its own version, wherever that is (REQ-SDK-011)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from hmz.sdk import frontend
from hmz.sdk._internal.reach import connector, daemon
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

VERSION = "0.6.0-beta.1"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A released SDK, on a machine that has no connector anywhere."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", f"{tmp_path / 'left'}{os.pathsep}{tmp_path / 'path'}")
    monkeypatch.setattr(daemon, "version", lambda: VERSION)
    monkeypatch.setattr(connector, "_target", lambda: tmp_path / "target")
    return tmp_path


def _put(directory: Path, version: str = VERSION, after: str = "") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    at = directory / "hmz-connector"
    at.write_text(
        f"#!/bin/sh\n: > '{directory}/ran'\necho hmz-connector {version}\n{after}\n"
    )
    at.chmod(0o755)
    return at


def _programs(home: Path, version: str = VERSION) -> Path:
    return home / "data" / "hmz" / "programs" / version


def test_the_one_of_its_version_is_before_one_on_path(home: Path) -> None:
    on_path = _put(home / "path", "0.5.0")
    _put(_programs(home, "0.5.0"))
    assert frontend.connector() is None
    on_path = _put(home / "path")
    assert frontend.connector() == on_path
    (home / "path" / "ran").unlink()
    ours = _put(_programs(home))
    assert frontend.connector() == ours
    assert not (home / "path" / "ran").exists()


def test_one_of_another_version_hides_none_further_along_path(home: Path) -> None:
    _put(home / "left", "0.5.0")
    on_path = _put(home / "path")
    assert frontend.connector() == on_path
    _put(home / "path", after="exit 3")
    assert frontend.connector() is None


def test_the_one_the_user_named_is_before_every_other(home: Path) -> None:
    ours = _put(_programs(home))
    named = _put(home / "named", "0.4.0")
    setting("connector", value=str(named))
    assert frontend.connector() == named
    setting("connector", value=str(home / "nothing"))
    assert frontend.connector() == ours


def test_only_a_checkout_runs_the_one_it_built(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _put(home / "target" / "debug")
    assert frontend.connector() is None
    monkeypatch.setattr(daemon, "version", lambda: "0.0.0")
    _put(home / "path", "0.0.0")
    assert frontend.connector() == built
    ours = _put(_programs(home, "0.0.0"))
    assert frontend.connector() == ours


def test_none_at_all_is_said_with_how_to_get_it() -> None:
    with pytest.raises(FileNotFoundError, match="hmz update --programs"):
        connector.here()
