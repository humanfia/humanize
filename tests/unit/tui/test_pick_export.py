"""`hmz.tui.pick`: an epic as a daemon says it, brought here as an archive and sent back in."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import hmz.daemon
from hmz.tui import pick
from tests.unit.tui import doubles_u14 as doubles

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> Iterator[doubles.Daemon]:
    """Another machine's daemon, `lab`, reached as the interface reaches one."""
    held = doubles.Hmz()
    monkeypatch.setattr(hmz.daemon, "Hmz", held)
    pick.let_go()
    yield held.daemons.reach.daemon
    pick.let_go()


def test_a_row_is_a_run_at_its_name_that_opened_nothing_said() -> None:
    ran = pick.ran_of(
        {
            "name": "e1",
            "workspace": "/w",
            "kind": "flow",
            "flow": "@local/own",
            "task": "fix it",
            "how": "running",
            "agents": [{"name": "Ada", "role": "coder", "runs": "claude/opus:high"}],
            "sessions": 3,
            "resumable": True,
            "spent": {"cost": 1.5},
            "backed": {"lab": {"ok": True}},
            "unknown": "kept to itself",
        }
    )

    assert (ran.at, ran.name, ran.workspace, ran.how) == (
        Path("e1"),
        "e1",
        "/w",
        "running",
    )
    assert (ran.flow, ran.task, ran.resumable, ran.chat) == (
        "@local/own",
        "fix it",
        True,
        False,
    )
    assert [(one.agent, one.name) for one in ran.agents] == [("coder", "Ada")]
    assert ran.sessions == ()
    assert ran.spent == {"cost": 1.5}
    assert ran.backed == {"lab": {"ok": True}}


def test_a_whole_epic_is_a_run_with_its_sessions_and_its_calls() -> None:
    ran = pick.ran_of(
        {
            "name": "e1",
            "at": "/epics/e1",
            "agents": [
                {
                    "name": "Ada",
                    "role": "coder",
                    "backend": "claude",
                    "model": "opus",
                    "effort": "high",
                    "provider": "",
                }
            ],
            "sessions": [
                {
                    "agent": "Ada",
                    "backend": "claude",
                    "ident": "s1",
                    "name": "Ada-claude",
                }
            ],
            "calls": [
                {
                    "flow": "@local/sub",
                    "how": "done",
                    "calls": [{"flow": "@local/leaf"}],
                }
            ],
        }
    )

    assert ran.at == Path("/epics/e1")
    assert ran.agents[0].spec == "claude/opus:high"
    assert [(one.agent, one.backend, one.ident) for one in ran.sessions] == [
        ("Ada", "claude", "s1")
    ]
    assert [one.flow for one in ran.called] == ["@local/sub"]
    assert [one.flow for one in ran.called[0].calls] == ["@local/leaf"]


def test_exported_brings_the_archive_a_chunk_at_a_time_and_lets_go_of_it(
    daemon: doubles.Daemon, tmp_path: Path
) -> None:
    landed, size = pick.exported("lab", "e1", f"{tmp_path}/")

    assert landed == tmp_path / "e1.hmzepic"
    assert landed.read_bytes() == daemon.archive
    assert size == len(daemon.archive)
    assert daemon.methods() == [
        "runs.bundle",
        "files.read",
        "files.read",
        "files.read",
        "files.close",
    ]
    assert not list(tmp_path.glob(".*.new"))


def test_imported_sends_the_file_and_reads_it_in_by_its_handle(
    daemon: doubles.Daemon, tmp_path: Path
) -> None:
    archive = tmp_path / "e1.hmzepic"
    archive.write_bytes(b"0123456789")

    got = pick.imported("lab", str(archive))

    assert got == daemon.imported
    assert daemon.taken == b"0123456789"
    method, params, idem = daemon.calls[-1]
    assert (method, params) == ("runs.import", {"handle": "w1"})
    # A write, and so done once whatever crosses twice.
    assert idem
    (create,) = [
        params for method, params, _ in daemon.calls if method == "files.create"
    ]
    assert create == {"name": "e1.hmzepic", "size": 10}
    written = [params for method, params, _ in daemon.calls if method == "files.write"]
    assert [one["offset"] for one in written] == [0]
    assert base64.b64decode(written[0]["data"]) == b"0123456789"


def test_imported_refuses_what_is_no_archive_before_sending_any_of_it(
    daemon: doubles.Daemon, tmp_path: Path
) -> None:
    (tmp_path / "c.txt").write_text("not an epic")

    with pytest.raises(ValueError, match=r"c\.txt is not a \.hmzepic file"):
        pick.imported("lab", str(tmp_path / "c.txt"))
    assert daemon.calls == []
