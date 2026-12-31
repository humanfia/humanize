"""`hmz web`, which hands its line to `hmz-web`."""

from __future__ import annotations

import sys
import types
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from hmz.cli import programs
from hmz.cli.web import web

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """What reads the line in `hmz-web`, stood in for, as `hmz` may be here without it."""
    page = types.ModuleType("hmz.web")
    stood = mock.Mock(return_value=3)
    monkeypatch.setattr(page, "run", stood, raising=False)
    monkeypatch.setitem(sys.modules, "hmz.web", page)
    return stood


def test_the_line_is_read_by_hmz_web_under_the_name_of_hmz(
    run: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert web(["--port", "0", "--unknown"]) == 3

    assert run.call_args.args == (["--port", "0", "--unknown"],)
    assert run.call_args.kwargs["prog"] == "hmz web"
    assert capsys.readouterr() == ("", "")


def test_the_programs_of_this_release_are_there_before_it_serves(
    run: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    brings = mock.Mock(side_effect=programs.Unfetched("no way to GitHub"))
    monkeypatch.setattr(programs, "brings", brings)

    def reads(_argv: list[str], *, prog: str, brings: Callable[[bool], object]) -> int:
        assert prog == "hmz web"
        with pytest.raises(ConnectionError, match=r"^no way to GitHub$"):
            brings(True)
        return 3

    run.side_effect = reads

    assert web(["--no-open", "--quiet"]) == 3

    brings.assert_called_once_with(quiet=True)
