"""Daemon artifact RPCs (`runs.artifacts`, `runs.artifact`), SDK helpers, and resume isolation."""

from __future__ import annotations

import hashlib
import shutil
from typing import TYPE_CHECKING

import pytest

from hmz.model import Refused
from hmz.runtime import artifacts
from hmz.runtime.epic import Epic, under
from hmz.sdk import Hmz
from tests.integration.doubles_daemon import project, written

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(90),
    pytest.mark.usefixtures("daemon"),
]

#: A resumable flow that registers one artifact on its first run and a different one on resume.
_RESUMABLE_ARTIFACTS = """\
from hmz.flows import FlowContext, flow

@flow(resumable=True)
async def step(task: str, *, ctx: FlowContext) -> int:
    n = int(ctx.state.get("runs", 0)) + 1
    ctx.state["runs"] = n
    ctx.artifacts.add(f"step-{n}.txt", f"run-{n}".encode("utf-8"))
    return n
"""


def _make_epic(workspace: Path) -> Path:
    epic = Epic("focus", "produce artifacts", workspace)
    kept = artifacts.stored(epic.path, "plots/report.txt", b"hello artifact")
    epic.write("artifact", name=kept.name, size=kept.size, digest=kept.digest)
    epic.write("ended", how="done")
    return epic.path


def test_daemon_runs_artifacts_and_artifact_read_handle_and_errors(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    epic_path = _make_epic(ws)
    digest = hashlib.sha256(b"hello artifact").hexdigest()

    hmz = Hmz()
    listed = hmz.epics.artifacts(epic_path.name)
    assert len(listed) == 1
    assert listed[0]["name"] == "plots/report.txt"
    assert listed[0]["size"] == len(b"hello artifact")
    assert listed[0]["digest"] == digest
    assert listed[0]["available"] is True
    assert listed[0]["status"] == "present"
    assert listed[0]["type"] == "text/plain; charset=utf-8"

    data = hmz.epics.artifact(epic_path.name, digest)
    assert data == b"hello artifact"
    # Reading via owned=False handle must NOT delete the epic's artifacts directory
    assert (epic_path / "artifacts" / digest).is_file()

    # Malformed digest -> 400
    with pytest.raises(Refused) as bad:
        hmz.epics.artifact(epic_path.name, "not-a-digest")
    assert bad.value.code == 400

    # Unregistered digest -> 404
    with pytest.raises(Refused) as missing:
        hmz.epics.artifact(epic_path.name, "0" * 64)
    assert missing.value.code == 404

    # Export without artifacts, delete epic, re-import -> status is omitted, read is 404
    archive_plain = tmp_path / "plain.hmzepic"
    _, manifest = hmz.epics.bundled(epic_path.name, output=archive_plain)
    assert manifest["artifacts"]["carried"] == []
    assert len(manifest["artifacts"]["records"]) == 1

    # Export WITH artifacts
    archive_full = tmp_path / "full.hmzepic"
    _, manifest_full = hmz.epics.bundled(
        epic_path.name, output=archive_full, artifacts=True
    )
    assert len(manifest_full["artifacts"]["carried"]) == 1

    shutil.rmtree(epic_path)
    hmz.epics.imported(archive_plain)
    omitted_list = hmz.epics.artifacts(epic_path.name)
    assert omitted_list[0]["available"] is False
    assert omitted_list[0]["status"] == "omitted"
    with pytest.raises(Refused) as omitted_err:
        hmz.epics.artifact(epic_path.name, digest)
    assert omitted_err.value.code == 404

    # Tampered blob on disk -> 409 Conflict
    (epic_path / "artifacts").mkdir(parents=True, exist_ok=True)
    (epic_path / "artifacts" / digest).write_bytes(b"corrupted-data")
    assert hmz.epics.artifacts(epic_path.name)[0]["status"] == "damaged"
    with pytest.raises(Refused) as damaged:
        hmz.epics.artifact(epic_path.name, digest)
    assert damaged.value.code == 409


def test_resumed_run_starts_a_new_epic_with_no_artifacts_carried_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = project(tmp_path, monkeypatch)
    written(ws, "step", _RESUMABLE_ARTIFACTS)
    hmz = Hmz(ws)

    first = hmz.run("./step", "first attempt", budget={"cost": 1})
    assert first.run() == 1
    assert first.epic is not None
    first_artifacts = hmz.epics.artifacts(first.epic)
    assert [one["name"] for one in first_artifacts] == ["step-1.txt"]
    assert hmz.epics.artifact(first.epic, first_artifacts[0]["digest"]) == b"run-1"

    resumed = hmz.run("./step", "second attempt", budget={"cost": 1}, resume=first.epic)
    assert resumed.run() == 2
    assert resumed.epic is not None
    assert resumed.epic != first.epic

    # Resumed epic has ONLY its own artifact; first epic keeps its own separately
    resumed_artifacts = hmz.epics.artifacts(resumed.epic)
    assert [one["name"] for one in resumed_artifacts] == ["step-2.txt"]
    assert hmz.epics.artifact(resumed.epic, resumed_artifacts[0]["digest"]) == b"run-2"
    assert [one["name"] for one in hmz.epics.artifacts(first.epic)] == ["step-1.txt"]
    assert (
        under(ws) / resumed.epic / "artifacts" / first_artifacts[0]["digest"]
    ).exists() is False
