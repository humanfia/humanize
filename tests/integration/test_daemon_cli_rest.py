"""Three forms of `hmz`, asked of a real daemon: two of `--target`, and an epic without a task."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from tests.support.doubles_daemon import ASKS, hosting, project, until, written

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [pytest.mark.timeout(120)]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "asks", ASKS)
    with hosting():
        yield at


def _json(capsys: pytest.CaptureFixture[str], *line: str) -> Any:
    """What a command that must succeed answers under `--json`."""
    capsys.readouterr()
    assert cli.main([*line, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


@pytest.mark.usefixtures("workspace")
def test_a_target_given_to_a_command_on_the_registry_changes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-014: `hmz remote list -t` writes this machine's registry, whatever it names."""
    assert cli.main(["remote", "add", "box", "ssh://box"]) == 0
    listed = _json(capsys, "remote", "list")
    assert "box" in json.dumps(listed)
    assert _json(capsys, "remote", "list", "-t", "nosuch") == listed


@pytest.mark.usefixtures("workspace")
def test_another_controller_named_to_the_web_interface_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-014: `hmz web -t` serves this machine's controller alone."""
    served: list[object] = []
    monkeypatch.setattr("hmz.web.serve", lambda **_: served.append(None))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    assert cli.main(["web", "--no-open", "-t", "nosuch"]) == 1
    assert "nosuch" in capsys.readouterr().err
    assert not served


@pytest.mark.usefixtures("workspace")
def test_an_epic_is_started_without_a_task(capsys: pytest.CaptureFixture[str]) -> None:
    """REQ-CLI-014: the epic of `hmz run start FLOW` has an empty task."""
    started = _json(capsys, "run", "start", "./asks", "-p", "budget.cost=1")
    assert started["run"] == 1
    assert until(lambda: _json(capsys, "run", "status").get("pending"))
    now = _json(capsys, "run", "status")
    assert (now["state"], now["flow"], now["task"]) == ("running", "./asks", "")
