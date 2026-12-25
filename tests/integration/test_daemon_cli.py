"""`hmz` with no command: the interface opened as one more frontend of the runs held here.

The line reaches the workspace's host through the machine's daemon -- started where none is --
and hands the interface a link to it, whatever the terminal: nothing holds the runs in the
process. The interface is stood in for by one that says what it was opened on; the daemon and
the host are real.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

import pytest

import hmz.cli as cli  # noqa: PLR0402
from hmz.cli._internal.reach.link import Link
from hmz.daemon._internal import where
from hmz.daemon._internal.reach import local
from tests.support.doubles_daemon import hosting, project, standing, until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(90),
]


class Stands:
    """The interface: what it was opened with, and who was reading the runs while it ran."""

    opened: ClassVar[list[dict[str, Any]]] = []
    status: ClassVar[dict[str, Any]] = {}
    return_code = 0

    def __init__(self, **said: Any) -> None:
        self.link = said.get("link")
        Stands.opened.append(said)

    def run(self) -> None:
        if isinstance(self.link, Link):
            found = local.running()
            Stands.status.update(found.status() if found is not None else {})
            self.link.close()


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    Stands.opened.clear()
    Stands.status.clear()
    with hosting():
        yield at


@pytest.mark.usefixtures("workspace")
def test_a_host_is_started_and_read_as_one_more_frontend() -> None:
    assert cli.opens(Stands) == 0

    (said,) = Stands.opened
    assert isinstance(said["link"], Link)
    assert [one["kind"] for one in Stands.status["clients"]] == ["tui"]
    # The interface was its last frontend, and nothing runs: the host goes with it.
    assert until(lambda: local.running() is None)


@pytest.mark.usefixtures("workspace")
def test_a_host_already_holding_the_runs_here_is_the_one_read() -> None:
    held = local.host()
    with held.link(name="keeping"):
        assert cli.opens(Stands) == 0

        assert Stands.status["pid"] == held.pid
        assert sorted(one["kind"] for one in Stands.status["clients"]) == ["sdk", "tui"]


@pytest.mark.usefixtures("workspace")
def test_runs_held_by_an_older_humanize_are_said_to_be_and_left_alone(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with standing(where.at(), {}):
        assert cli.opens(Stands) == 1

    assert "older Humanize" in capsys.readouterr().err
    assert Stands.opened == []


@pytest.mark.usefixtures("workspace", "daemon")
def test_update_says_of_a_daemon_holding_no_host_that_it_runs_the_old_release(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import os
    import sys

    from hmz.cli import update
    from hmz.coganchor import __version__, releases

    monkeypatch.setattr(update, "_how", lambda: [sys.executable, "-c", "pass"])
    monkeypatch.setattr(update, "_installed", lambda: "999.0.0")
    # What the daemon, of this process, learned and says as each client says hello.
    monkeypatch.setattr(releases, "latest", lambda: "999.0.0")
    monkeypatch.setattr(releases, "newer", lambda: "999.0.0")

    assert local.daemons() == []
    assert cli.main(["update"]) == 0

    assert (
        f"Runs active on this machine keep hmz {__version__} until they end; "
        f"the controller (pid {os.getpid()}) moves to hmz 999.0.0 once it restarts"
    ) in capsys.readouterr().out


@pytest.mark.usefixtures("workspace", "daemon")
def test_a_daemon_asked_for_the_newest_release_learns_it_before_it_says_hello(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor import releases
    from hmz.sdk.client import Client

    learned: list[str] = []

    def refresh(*, wait: bool = False) -> None:
        assert wait
        learned.append("999.0.0")

    monkeypatch.setattr(releases, "latest", lambda: (learned or [None])[-1])
    monkeypatch.setattr(releases, "refresh", refresh)
    monkeypatch.setattr(releases, "newer", lambda: (learned or [None])[-1])
    monkeypatch.setattr("hmz.daemon.methods._learning", None)

    # Every other client is answered at once, with what was kept.
    with Client.local(kind="tui") as client:
        assert client.newer == ""
    assert learned == []
    with Client.local(kind="cli", newest=True) as client:
        assert client.newer == "999.0.0"
    # Asked once for the daemon's life: the next hello reads what was kept.
    with Client.local(kind="cli", newest=True) as client:
        assert client.newer == "999.0.0"
    assert learned == ["999.0.0"]
