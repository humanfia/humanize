"""A home of 0.3 beside this release: read for nothing, and left as it is.

hmz(1) has no command for it, and hmz-daemon(1) says of `HUMANIZE_HOME` and `~/.hmz` that they
are kept from agents and read for nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hmz.cli import main
from hmz.sdk._internal.places import state
from tests.support.doubles_core import AGENT, hmz_run, install, write_flow

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: A flow of one agent, which answers with what the agent did.
ONE = """
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def one(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn())
"""


def _of_0_3(at: Path) -> None:
    """Writes what 0.3 kept: its settings, a flow, an account with its key, a run and a chat."""
    began = {"event": "began", "at": "2025-01-01T00:00:00.000Z", "task": "of old"}
    record = "epics/-w/20250101T000000.000Z-aaaaaa/epic.jsonl"
    chat = "chats/-w/20250101T000000.000Z-bbbbbb/chat.jsonl"
    for name, said in {
        "settings.yaml": "runtimes: {ssh: {old: {host: h}}}\n",
        "flows/old/hmz.toml": 'format = "0"\nid = "old"\ntype = "flow"\n',
        "flows/old/__init__.py": "",
        "providers/claude/old/provider.json": '{"way": "key"}',
        record: json.dumps({**began, "kind": "flow", "flow": "old"}) + "\n",
        chat: json.dumps(began) + "\n",
        "history.jsonl": '{"task": "of old"}\n',
    }.items():
        (at / name).parent.mkdir(parents=True, exist_ok=True)
        (at / name).write_text(said)


def _tree(at: Path) -> dict[str, tuple[int, int, bytes]]:
    return {
        str(one.relative_to(at)): (
            one.lstat().st_mode,
            one.lstat().st_mtime_ns,
            one.read_bytes() if one.is_file() else b"",
        )
        for one in (at, *at.rglob("*"))
    }


@pytest.mark.parametrize("named", [False, True], ids=["default", "named"])
def test_a_home_of_0_3_is_left_as_it_is_by_a_run(
    named: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(tmp_path, monkeypatch)
    at = tmp_path / "older" if named else Path.home() / ".hmz"
    if named:
        monkeypatch.setenv("HUMANIZE_HOME", str(at))
    _of_0_3(at)
    before = _tree(at)

    flow = write_flow(tmp_path, "one", ONE)
    line = ["-f", flow, "-a", f"worker={AGENT}", "-p", "budget.duration=1m", "hi"]
    ran = hmz_run(*line)

    assert ran.returncode == 0, ran.stderr
    assert "migrate" not in ran.stderr
    assert _tree(at) == before
    assert not (state() / "migration.json").exists()


def test_there_is_no_command_that_copies_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as ended:
        main(["migrate"])

    assert ended.value.code == 2
    assert "migrate" in capsys.readouterr().err
