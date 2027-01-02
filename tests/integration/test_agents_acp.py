"""How a run line names a CLI of somebody's own, added to Humanize, and every other agent.

How such a CLI is driven is held beside its driver, in `packages/hmz-drivers`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Hmz
from tests.support import daemons
from tests.support.doubles_agents import standins
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def acp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Has `my-agent` added to Humanize."""
    held = standins(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", daemons.path(held.bin, "/usr/bin", "/bin"))
    held.install("my-agent", "")
    setting("clis", "my-agent", value=["my-agent", "--acp"])


@pytest.mark.usefixtures("daemon", "acp")
def test_the_public_agent_reader_accepts_aliases_and_added_acp_clis(
    tmp_path: Path,
) -> None:
    line = Hmz(tmp_path).read(
        [
            "-f",
            "./flows/chat",
            "-a",
            "alias=claude-code/opus:high,added=my-agent/model",
            "task",
        ]
    )

    assert [(one.role, one.cli, one.model, one.effort) for one in line.agents] == [
        ("alias", "claude", "opus", "high"),
        ("added", "my-agent", "model", ""),
    ]


@pytest.mark.usefixtures("daemon")
@pytest.mark.parametrize(
    ("spec", "diagnostic"),
    [
        (
            "assistant=codxe/gpt-6.1-sol",
            "unknown CLI 'codxe'; see the CLI reference for supported names",
        ),
        (
            "assistant=codex/",
            "missing model; expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]",
        ),
        (
            "agent=cod'xe/m",
            """unknown CLI "cod'xe"; see the CLI reference for supported names""",
        ),
        (
            "agent=litellm/",
            "missing model; expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]",
        ),
    ],
)
def test_the_public_agent_reader_reports_invalid_specs(
    spec: str, diagnostic: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(["-f", "./flows/chat", "-a", spec, "task"])

    assert exited.value.code == 2
    assert (
        capsys.readouterr().err.splitlines()[-1]
        == f"hmz run: error: -a {spec!r}: {diagnostic}"
    )
