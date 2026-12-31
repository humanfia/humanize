"""Local macOS MiniMax Code startup, observed at the fence and the CLI boundary."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor.agents import ReflectiveTool
from hmz.harnessdrivers.builtin.mcode.mcode_driver.mcode_agent import MiniMaxCodeAgent
from hmz.harnessdrivers.engine import Failed, Fence, Unrecoverable
from tests.support.daemon.agents_helpers import MCODE, MCODE_CONFIG
from tests.support.doubles_agents import standins

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.support.doubles_agents import Standins


#: What each process put up under a fence may write.
FENCED: list[tuple[str, ...]] = []


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    """Observe the rules passed to the OS without requiring Seatbelt on the test host."""
    FENCED.clear()
    held = standins(tmp_path, monkeypatch, "MINIMAX_DATA_DIR")
    monkeypatch.delenv("MINIMAX_DATA_DIR", raising=False)
    monkeypatch.setattr("sys.platform", "darwin")

    def enforceable(*, net: bool) -> bool:
        del net
        return True

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del sandbox
        FENCED.append(tuple(fence.write))
        prefix = Path.home() / ".minimax-code"
        if prefix.exists():
            for path in ("bin/mcode", "lib/node_modules", "install.json"):
                assert not any(
                    (prefix / path).is_relative_to(root) for root in fence.write
                )
            assert str(prefix / ".mcode-active") in fence.write
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    held.install("mcode", MCODE)
    return held


@pytest.fixture
def agent(
    tmp_path: Path, cli: Standins, request: pytest.FixtureRequest
) -> Iterator[MiniMaxCodeAgent]:
    del cli
    work = tmp_path / "work"
    work.mkdir()
    # Keep the host's /tmp out of the write roots: it contains the fake installation.
    full = getattr(request, "param", "workspace-write") == "danger-full-access"
    fence = Fence(read=("/",), write=("/" if full else str(work),))
    held = MiniMaxCodeAgent(replace(MCODE_CONFIG, fence=fence, memory=False))
    try:
        yield held
    finally:
        held.stop()


@pytest.fixture
def managed(cli: Standins, monkeypatch: pytest.MonkeyPatch) -> Path:
    prefix = Path.home() / ".minimax-code"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "install.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "updateOwner": "npm-prefix",
                "product": "minimax-code",
                "packageName": "@minimax-ai/code",
                "prefix": str(prefix),
            }
        )
    )
    cli.bin = prefix / "bin"
    monkeypatch.setenv("PATH", f"{cli.bin}{os.pathsep}{os.environ['PATH']}")
    cli.install(
        "mcode",
        """
record = pathlib.Path.home() / ".minimax-code" / ".mcode-active" / f"{os.getpid()}.json"
record.write_text("{}")
record.unlink()
"""
        + MCODE,
    )
    return prefix / ".mcode-active"


def test_managed_registration(
    agent: MiniMaxCodeAgent, cli: Standins, managed: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-003: the first fenced process can register and clean up."""
    assert not managed.exists()
    assert agent.new(tmp_path / "work")("hello") == "hello"
    # Every process there was is one that was put up under a fence.
    assert len(FENCED) == len(cli.calls()) == 1
    assert {str(managed), str(tmp_path / "work")} <= set(FENCED[0])
    assert not list(managed.iterdir())
    assert managed.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("source", ["missing", "unrelated", "other prefix"])
def test_no_registration_for_other_installs(
    agent: MiniMaxCodeAgent, managed: Path, source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-003: neither a marker nor the executable alone earns a grant."""
    marker = managed.parent / "install.json"
    if source == "missing":
        marker.unlink()
    elif source == "unrelated":
        monkeypatch.setenv("PATH", os.environ["PATH"].split(os.pathsep, 1)[1])
    else:
        marker.write_text(json.dumps({**json.loads(marker.read_text()), "prefix": "/"}))
    held = agent.fenced()
    assert held is not None
    assert str(managed) not in held.write
    assert not managed.exists()


def test_linked_registration(
    agent: MiniMaxCodeAgent, cli: Standins, managed: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-003: no launch and no grant through a registration link."""
    outside = tmp_path / "outside"
    outside.mkdir()
    managed.symlink_to(outside)
    with pytest.raises(Unrecoverable, match="mcode-active"):
        agent.new(tmp_path / "work")("not sent")
    assert not cli.calls()
    assert not list(outside.iterdir())


@pytest.mark.parametrize(
    "agent", ["workspace-write", "danger-full-access"], indirect=True
)
def test_private_account(
    agent: MiniMaxCodeAgent, cli: Standins, tmp_path: Path
) -> None:
    """REQ-HRNDRV-004: first and resumed turns share the original account and refresh lock."""
    data = Path.home() / ".minimax"
    auth = data / "auth"
    auth.mkdir(parents=True, mode=0o700)
    lock = auth / "auth.lock"
    lock.touch()
    config = data / "config.yaml"
    config.write_text("memory:\n  enabled: true\n")
    other = data / "v2" / "sessions" / "unrelated"
    other.mkdir(parents=True)
    (other / "messages.jsonl").write_text("untouched")
    cli.install(
        "mcode",
        """
data = pathlib.Path(os.environ.get("MINIMAX_DATA_DIR") or pathlib.Path.home() / ".minimax")
auth = data / "auth"
assert not auth.is_symlink()
assert auth == pathlib.Path.home() / ".minimax" / "auth"
assert (auth / "auth.lock").is_file()
settings = pathlib.Path(flags["--config"])
assert settings != data / "config.yaml"
assert "enabled: false" in settings.read_text()
"""
        + MCODE,
    )
    session = agent.new(tmp_path / "work")
    assert session("one") == "one"
    assert session("two") == "two"
    first, second = cli.calls()
    assert second.flag("--session") == session.id
    assert first.flag("--config") != second.flag("--config")
    assert config.read_text() == "memory:\n  enabled: true\n"
    assert (other / "messages.jsonl").read_text() == "untouched"
    assert first.env["MINIMAX_DATA_DIR"] == str(data)
    assert not Path(first.flag("--config") or "").exists()


def test_empty_selected_account(
    agent: MiniMaxCodeAgent,
    cli: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REQ-HRNDRV-004: no fallback to another account and no privacy error."""
    data = tmp_path / "selected"
    (data / "auth").mkdir(parents=True, mode=0o700)
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(data))
    cli.install(
        "mcode",
        """
note(sys.stdin.read())
auth = pathlib.Path(os.environ["MINIMAX_DATA_DIR"]) / "auth"
if auth.is_symlink():
    sys.exit("The OAuth credential file permissions are not private")
sys.exit("Sign in to MiniMax")
""",
    )
    with pytest.raises(Failed, match="Sign in to MiniMax"):
        agent.new(tmp_path / "work")("hello")
    assert cli.calls()[0].env["MINIMAX_DATA_DIR"] == str(data)
    assert not list((data / "auth").iterdir())


def test_linked_account(agent: MiniMaxCodeAgent, cli: Standins, tmp_path: Path) -> None:
    """REQ-HRNDRV-004: never send the prompt through a linked auth directory."""
    data = Path.home() / ".minimax"
    data.mkdir()
    target = tmp_path / "private"
    target.mkdir(mode=0o700)
    (data / "auth").symlink_to(target)
    with pytest.raises(Unrecoverable, match="auth"):
        agent.new(tmp_path / "work")("not sent")
    assert not cli.calls()
    assert (data / "auth").is_symlink()
    assert not list(target.iterdir())


def test_private_account_does_not_install_flow_tools(
    agent: MiniMaxCodeAgent, cli: Standins, tmp_path: Path
) -> None:
    """REQ-HRNDRV-004: don't change a signed-in user's MCP config or drop tools."""
    data = Path.home() / ".minimax"
    (data / "auth").mkdir(parents=True, mode=0o700)
    session = agent.new(tmp_path / "work")

    def check() -> str:
        return "ok"

    session.offers([ReflectiveTool("check", "Check.", check)])
    with pytest.raises(Unrecoverable, match="flow tools"):
        session("not sent")
    assert not cli.calls()
    assert not (data / "mcp.json").exists()
