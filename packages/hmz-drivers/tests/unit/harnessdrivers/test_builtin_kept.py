"""Whether what a CLI kept holds a conversation, which one that is lost is gone on with only if."""

from __future__ import annotations

import base64
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING, Any

import pytest

from hmz.harnessdrivers.builtin.agy.agy_driver import AgyDriver
from hmz.harnessdrivers.builtin.claude.claude_driver import ClaudeDriver
from hmz.harnessdrivers.builtin.codex.codex_driver import CodexDriver
from hmz.harnessdrivers.builtin.cursor_agent.cursor_agent_driver import (
    CursorAgentDriver,
)
from hmz.harnessdrivers.builtin.devin.devin_driver import DevinDriver
from hmz.harnessdrivers.builtin.dsh.dsh_driver import DshDriver
from hmz.harnessdrivers.builtin.grok.grok_driver import GrokDriver
from hmz.harnessdrivers.builtin.kimi.kimi_driver import KimiDriver
from hmz.harnessdrivers.builtin.litellm.litellm_driver import LiteLLMDriver
from hmz.harnessdrivers.builtin.mcode.mcode_driver import McodeDriver
from hmz.harnessdrivers.builtin.mimo.mimo_driver import MimoDriver
from hmz.harnessdrivers.builtin.omp.omp_driver import OmpDriver
from hmz.harnessdrivers.builtin.opencode.opencode_driver import OpencodeDriver
from hmz.harnessdrivers.builtin.pi.pi_driver import PiDriver
from hmz.harnessdrivers.builtin.qwen.qwen_driver import QwenDriver

if TYPE_CHECKING:
    from pathlib import Path

IDENT = "0b1c-2d3e"
ENCODED = base64.urlsafe_b64encode(IDENT.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    ("driver", "file"),
    [
        (AgyDriver, f"conversations/{IDENT}.db"),
        (ClaudeDriver, f"projects/-w/{IDENT}.jsonl"),
        (CodexDriver, f"sessions/2026/01/02/rollout-2026-01-02T03-{IDENT}.jsonl"),
        (CursorAgentDriver, f"chats/5f4d/{IDENT}/store.db"),
        (DevinDriver, f"cli/sessions/{IDENT}/meta.json"),
        (DshDriver, f"sessions/-w/{IDENT}/session.v1.jsonl"),
        (GrokDriver, f"sessions/-w/{IDENT}/updates.jsonl"),
        (KimiDriver, f"sessions/w/{IDENT}/agents/main/wire.jsonl"),
        (LiteLLMDriver, f"sessions/{IDENT}.jsonl"),
        (McodeDriver, f"v2/sessions/2026/01/02/03-session_{ENCODED}/messages.jsonl"),
        (OmpDriver, f"sessions/-w/2026_{IDENT}.jsonl"),
        (PiDriver, f"sessions/-w/2026_{IDENT}.jsonl"),
        (QwenDriver, f"projects/-w/chats/{IDENT}.jsonl"),
    ],
)
def test_one_whose_files_are_named_for_it_is_there(
    tmp_path: Path, driver: Any, file: str
) -> None:
    """REQ-HRNDRV-028."""
    held = driver().agent
    assert not held.has(tmp_path / "home", IDENT)
    at = tmp_path / "home" / file
    at.parent.mkdir(parents=True)
    at.write_text("{}\n")

    assert held.has(tmp_path / "home", IDENT)
    assert not held.has(tmp_path / "home", "another")


@pytest.mark.parametrize(
    ("driver", "database", "table"),
    [
        (DevinDriver, "cli/sessions.db", "sessions"),
        (OpencodeDriver, "opencode.db", "session"),
        (OpencodeDriver, "opencode-nightly.db", "session_v2"),
        (MimoDriver, "mimocode.db", "session"),
    ],
)
def test_one_that_is_only_a_row_of_a_database_is_there(
    tmp_path: Path, driver: Any, database: str, table: str
) -> None:
    """REQ-HRNDRV-028."""
    held = driver().agent
    at = tmp_path / database
    at.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(at)) as made, made:
        made.execute(f"create table {table} (id text, time_created integer)")
        made.execute(f"insert into {table} values (?, 1)", (IDENT,))  # noqa: S608 -- names of this test

    assert held.has(tmp_path, IDENT)
    assert not held.has(tmp_path, "another")


def test_a_database_that_cannot_be_read_leaves_it_to_its_cli(tmp_path: Path) -> None:
    """REQ-HRNDRV-028."""
    (tmp_path / "opencode.db").write_text("not one at all, by any reading of it\n" * 9)

    assert OpencodeDriver().agent.has(tmp_path, IDENT)
