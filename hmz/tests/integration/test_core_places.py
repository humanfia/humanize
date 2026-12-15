"""Where Humanize keeps its files: the user's base directories, and what a release left behind."""

from __future__ import annotations

from pathlib import Path

import pytest

import hmz.places

#: Each of Humanize's directories, by the variable naming its base and the base otherwise.
BASES = {
    "XDG_CONFIG_HOME": (hmz.places.config, ".config"),
    "XDG_DATA_HOME": (hmz.places.data, ".local/share"),
    "XDG_STATE_HOME": (hmz.places.state, ".local/state"),
    "XDG_CACHE_HOME": (hmz.places.cache, ".cache"),
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home directory of the test's own, no base directory moved out of it."""
    mine = tmp_path / "me"
    mine.mkdir()
    monkeypatch.setenv("HOME", str(mine))
    monkeypatch.delenv("HUMANIZE_HOME", raising=False)
    for variable in BASES:
        monkeypatch.delenv(variable, raising=False)
    return mine


def test_each_directory_is_hmz_in_its_base_under_the_home(home: Path) -> None:
    for kept, otherwise in BASES.values():
        assert kept() == home / otherwise / "hmz"
    # Nothing to move, nothing made.
    assert list(home.iterdir()) == []


def test_a_base_named_by_its_variable_is_used_and_a_relative_one_ignored(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for variable, (kept, _) in BASES.items():
        monkeypatch.setenv(variable, str(tmp_path / variable))
        assert kept() == tmp_path / variable / "hmz"
    for variable, (kept, otherwise) in BASES.items():
        monkeypatch.setenv(variable, "relative/base")
        assert kept() == home / otherwise / "hmz"
        monkeypatch.setenv(variable, "")
        assert kept() == home / otherwise / "hmz"


def test_looking_up_current_places_never_migrates_an_earlier_home(home: Path) -> None:
    old = home / ".hmz"
    old.mkdir()
    (old / "settings.yaml").write_text("a: 1\n")

    for kept, _ in BASES.values():
        assert not kept().exists()

    assert list(old.iterdir()) == [old / "settings.yaml"]


def test_the_machine_directory_is_hmz_in_the_runtime_directory_or_the_temporary_one(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import tempfile

    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    assert hmz.places.machine() == run / "hmz"
    assert (run / "hmz").stat().st_mode & 0o777 == 0o700

    for unusable in ("relative", str(tmp_path / "missing"), ""):
        monkeypatch.setenv("XDG_RUNTIME_DIR", unusable)
        assert (
            hmz.places.machine() == Path(tempfile.gettempdir()) / f"hmz-{os.getuid()}"
        )


def test_a_scratch_directory_is_hmz_dot_something_and_private(tmp_path: Path) -> None:
    made = hmz.places.scratch(tmp_path)

    assert made.parent == tmp_path
    assert made.name.startswith("hmz.")
    assert made.stat().st_mode & 0o777 == 0o700
