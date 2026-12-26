"""A path somebody types into the interface that nobody may look for is one there is none at."""

from __future__ import annotations

import errno
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hmz.tui.interface.state import _by_path
from hmz.tui.pick.calls import LOCAL_DAEMON
from hmz.tui.pick.envdrivers import _FROM, Installing
from hmz.tui.pick.runs import _dropped, _lands_at
from hmz.tui.pick.runtimes import _SOURCE, Discovering


@pytest.fixture(autouse=True)
def shut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A path in a directory nobody may look in, of which the oldest Python taken says so.

    Python 3.13's `Path` raises there, where later ones say that nothing is.
    """
    held = tmp_path / "shut"
    for name in ("exists", "is_dir", "is_file"):
        looks = getattr(Path, name)

        def refuses(at: Path, *args: Any, looks: Any = looks, **kwargs: Any) -> bool:
            if held in at.parents:
                raise PermissionError(errno.EACCES, "Permission denied", str(at))
            return looks(at, *args, **kwargs)

        monkeypatch.setattr(Path, name, refuses)
    return str(held / "of mine")


def test_a_flow(shut: str) -> None:
    assert not _by_path(shut)


def test_a_file_dropped_on_a_terminal(shut: str) -> None:
    # As typed, which is two words to a shell; quoted, it is the one it names.
    assert _dropped(shut) == shut
    assert _dropped(f"'{shut}'") == shut


def test_where_an_archive_goes(shut: str) -> None:
    assert _lands_at("e1", shut) == Path(shut)


def test_where_runtimes_are_read_from(shut: str) -> None:
    page: Any = SimpleNamespace(_typed_in={_SOURCE: shut}, _daemon=LOCAL_DAEMON)
    assert Discovering._source(page) == shut  # noqa: SLF001


def test_where_an_env_driver_is_installed_from(shut: str) -> None:
    asked: list[tuple[str, str]] = []
    page: Any = SimpleNamespace(
        _busy=False,
        _typed_in={_FROM: shut},
        _daemon=LOCAL_DAEMON,
        _installs=lambda source, version: asked.append((source, version)),
    )
    Installing.action_done(page)
    assert asked == [(shut, "")]
