"""`hmz.harnessdrivers.builtin.devin`: profile, model listing, traces, and session adoption."""

from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING

from hmz.harnessdrivers import (
    CanAdopt,
    CanListModels,
    CanMirror,
    CanReadTraces,
    HarnessDriver,
)
from hmz.harnessdrivers.builtin.devin.devin_driver import PROFILE, DevinDriver
from hmz.harnessdrivers.builtin.devin.devin_driver.devin_agent import (
    DevinAgent,
    DevinAgentConfig,
)
from hmz.harnessdrivers.builtin.devin.devin_driver.devin_listed import (
    DATABASE,
    FILE_GLOB,
    listed,
)
from hmz.harnessdrivers.builtin.devin.devin_driver.devin_traces import collect

if TYPE_CHECKING:
    from pathlib import Path


def _make_sqlite_store(home: Path, cwd: Path, *, wal_mode: bool = False) -> Path:
    store = home / DATABASE
    store.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(store)
    if wal_mode:
        con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            working_directory TEXT NOT NULL,
            backend_type TEXT NOT NULL,
            model TEXT NOT NULL,
            agent_mode TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            last_activity_at INTEGER NOT NULL,
            title TEXT,
            main_chain_id INTEGER,
            hidden INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE message_nodes (
            row_id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            node_id INTEGER NOT NULL,
            parent_node_id INTEGER,
            chat_message TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            metadata TEXT
        );
        CREATE TABLE tool_call_state (
            session_id TEXT NOT NULL,
            tool_call_id TEXT NOT NULL,
            tool_call_json TEXT,
            tool_call_update_json TEXT,
            PRIMARY KEY (session_id, tool_call_id)
        );
        CREATE TABLE subagent_heads (
            session_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            chain_node_id INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (session_id, agent_id)
        );
        """
    )
    con.execute(
        "INSERT INTO sessions VALUES (?, ?, 'windsurf', 'swe-2-1-low', 'bypass', "
        "1700000000, 1700000020, 'Fix tests', 4, 0)",
        ("mango-fox", str(cwd)),
    )
    con.execute(
        "INSERT INTO sessions VALUES (?, ?, 'windsurf', 'swe-2-1-low', 'bypass', "
        "1700000000, 1700000010, 'Hidden', 1, 1)",
        ("hidden-one", str(cwd)),
    )
    # A row with an out-of-range timestamp must be skipped without aborting other rows.
    con.execute(
        "INSERT INTO sessions VALUES (?, ?, 'windsurf', 'swe-2-1-low', 'bypass', "
        "1e300, 1e300, 'Corrupt', 1, 0)",
        ("corrupt-ts", str(cwd)),
    )
    user_msg = json.dumps(
        {"role": "user", "content": "fix it", "metadata": {"is_user_input": True}}
    )
    asst_tool = json.dumps(
        {
            "role": "assistant",
            "content": "",
            "thinking": {"thinking": "checking files"},
            "tool_calls": [
                {"id": "tc-1", "name": "read", "arguments": {"file_path": "a.py"}}
            ],
            "metadata": {
                "request_id": "req-1",
                "generation_model": "swe-2-1-low",
                "metrics": {
                    "total_time_ms": 1500,
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cache_read_tokens": 500,
                    "cache_creation_tokens": 10,
                },
            },
        }
    )
    tool_msg = json.dumps(
        {"role": "tool", "tool_call_id": "tc-1", "content": "file contents"}
    )
    asst_final = json.dumps(
        {
            "role": "assistant",
            "content": "All fixed.",
            "metadata": {
                "request_id": "req-2",
                "generation_model": "swe-2-1-low",
                "metrics": {
                    "total_time_ms": 500,
                    "input_tokens": 50,
                    "output_tokens": 10,
                    "cache_read_tokens": 600,
                    "cache_creation_tokens": 5,
                },
            },
        }
    )
    subagent_msg = json.dumps(
        {
            "role": "assistant",
            "content": "Subagent findings.",
            "metadata": {
                "request_id": "req-sub-1",
                "generation_model": "swe-2-1-low",
                "metrics": {
                    "total_time_ms": 400,
                    "input_tokens": 30,
                    "output_tokens": 12,
                },
            },
        }
    )
    # Node 99 is an off-chain duplicate sharing req-2; walking from main_chain_id=4 skips it.
    # Node 200 branches from node 2 as a subagent head; main-chain ancestors (1, 2) are excluded.
    con.executemany(
        "INSERT INTO message_nodes (session_id, node_id, parent_node_id, chat_message, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            ("mango-fox", 1, None, user_msg, 1700000001),
            ("mango-fox", 2, 1, asst_tool, 1700000005),
            ("mango-fox", 3, 2, tool_msg, 1700000020),
            ("mango-fox", 4, 3, asst_final, 1700000025),
            ("mango-fox", 99, 3, asst_final, 1700000025),
            ("mango-fox", 200, 2, subagent_msg, 1700000015),
        ],
    )
    con.execute(
        "INSERT INTO subagent_heads VALUES ('mango-fox', 'sub-1', 200, 1700000015)"
    )
    con.commit()
    con.close()
    if wal_mode:
        for suffix in ("-wal", "-shm"):
            sidecar = store.with_name(f"{store.name}{suffix}")
            if sidecar.exists():
                sidecar.unlink()
    return store


def test_it_is_a_harness_driver_with_devin_capabilities() -> None:
    driver = DevinDriver()
    assert isinstance(driver, HarnessDriver)
    assert (driver.profile, driver.agent, driver.config) == (
        PROFILE,
        DevinAgent,
        DevinAgentConfig,
    )
    assert PROFILE.name == "devin"
    assert PROFILE.aliases == ("devin", "devin-cli")
    assert PROFILE.home_var == "XDG_DATA_HOME"
    assert PROFILE.home_in == "devin"
    assert PROFILE.home_dir == ".local/share/devin"
    for capability in (CanListModels, CanReadTraces, CanAdopt, CanMirror):
        assert isinstance(driver, capability), capability.__name__
    assert driver.mirroring().state_paths == (
        "~/.config/devin",
        "~/.local/share/devin",
        "~/.cache/devin",
    )
    assert driver.adoption().logs == (FILE_GLOB,)
    launcher_paths = {one.path for one in PROFILE.launchers}
    assert {
        ".devin/mcp_config.json",
        ".devin/hooks.v1.json",
        ".cursor/mcp.json",
        ".mcp.json",
        ".claude/settings.json",
        "opencode.json",
        ".zed/settings.json",
    } <= launcher_paths


def test_catalogue_groups_effort_variants_uses_dotted_slug_and_keeps_fusion() -> None:
    asked: list[object] = []

    def run(*argv: object) -> str:
        asked.append(argv)
        return json.dumps(
            {
                "families": [
                    {
                        "family_uid": "claude-opus-4.7",
                        "slug": "claude-opus-4.7",
                        "variants": [
                            {"model_uid": "claude-opus-4-7-low"},
                            {"model_uid": "claude-opus-4-7-high"},
                            {"model_uid": "claude-opus-4-7-max"},
                        ],
                    },
                    {
                        "family_uid": "swe-2-1",
                        "slug": "swe-2.1",
                        "variants": [
                            {"model_uid": "swe-2-1"},
                            {"model_uid": "swe-2-1-low"},
                            {"model_uid": "swe-2-1-medium"},
                            {"model_uid": "swe-2-1-high-lightning"},
                        ],
                    },
                    {
                        "family_uid": "kimi-k2.6",
                        "slug": "kimi-k2.6",
                        "variants": [{"model_uid": "kimi-k2-6"}],
                    },
                    {
                        "family_uid": "fusion",
                        "slug": "fusion",
                        "variants": [
                            {
                                "model_uid": "fusion-claude-opus-5-high-sidekick-swe-2-medium"
                            }
                        ],
                    },
                ]
            }
        )

    found = DevinDriver().listing().read(PROFILE, run)
    assert asked == [(["models", "list", "--format", "json"],)]
    assert [(one.name, one.efforts) for one in found] == [
        ("claude-opus-4.7", ("max", "high", "low")),
        ("swe-2-1", ("medium", "low")),
        ("swe-2-1-high-lightning", ()),
        ("kimi-k2-6", ()),
        ("fusion-claude-opus-5-high-sidekick-swe-2-medium", ()),
    ]


def test_traces_and_listing_read_sqlite_subagents_and_respect_window_and_wal(
    tmp_path: Path,
) -> None:
    home = tmp_path / "data" / "devin"
    cwd = tmp_path / "repo"
    cwd.mkdir()
    store = _make_sqlite_store(home, cwd, wal_mode=True)

    adopted = listed("devin", store)
    assert [one.ident for one in adopted] == ["mango-fox"]
    # Reading a WAL-mode DB with missing sidecars must not create -wal/-shm files.
    assert not store.with_name(f"{store.name}-wal").exists()
    assert not store.with_name(f"{store.name}-shm").exists()

    # Full window collects main session + subagent child without duplicating main ancestors.
    sessions = collect(home, cwd, ("devin:mango-fox",), (1699999999.0, 1700000100.0))
    by_key = {s.key: s for s in sessions}
    assert set(by_key) == {"devin:mango-fox", "devin:mango-fox:sub-1"}
    main = by_key["devin:mango-fox"]
    sub = by_key["devin:mango-fox:sub-1"]
    assert sub.label == "subagent"
    assert sub.parent == "devin:mango-fox"
    assert [a.category for a in sub.actions] == ["llm", "message"]
    assert sub.actions[0].args["usage"] == {"input": 30, "output": 12}

    assert [a.category for a in main.actions] == [
        "turn",
        "llm",
        "tool",
        "llm",
        "message",
    ]
    llm_actions = [a for a in main.actions if a.category == "llm"]
    assert llm_actions[0].args["usage"] == {
        "input": 100,
        "output": 20,
        "cache_read": 500,
        "cache_write": 10,
    }
    assert llm_actions[1].args["usage"] == {
        "input": 50,
        "output": 10,
        "cache_read": 600,
        "cache_write": 5,
    }

    # Narrow window cutting off at t=1700000012 must not leak the t=1700000020 tool output.
    clipped = collect(home, cwd, ("devin:mango-fox",), (1699999999.0, 1700000012.0))
    clipped_main = next(s for s in clipped if s.key == "devin:mango-fox")
    clipped_tool = next(a for a in clipped_main.actions if a.category == "tool")
    assert "output" not in clipped_tool.args
    assert clipped_tool.args.get("unfinished") is True
    assert clipped_tool.end <= 1700000012.0


def test_traces_and_listing_read_file_backed_store_and_tool_state(
    tmp_path: Path,
) -> None:
    home = tmp_path / "data" / "devin"
    cwd = tmp_path / "repo"
    cwd.mkdir()
    sdir = home / "cli" / "sessions" / "holy-partner"
    sdir.mkdir(parents=True)
    (sdir / "meta.json").write_text(
        json.dumps(
            {
                "v": 1,
                "id": "holy-partner",
                "working_directory": str(cwd),
                "model": "swe-2-1-low",
                "created_at": 1700000000,
                "last_activity_at": 1700000010,
                "title": "File store session",
                "hidden": False,
                "main_chain_id": 2,
            }
        ),
        encoding="utf-8",
    )
    entries = [
        {
            "kind": "node",
            "at": 1700000001,
            "node": {
                "id": 1,
                "parent_id": None,
                "message": {
                    "role": "user",
                    "content": "hello",
                    "metadata": {"is_user_input": True},
                },
            },
        },
        {
            "kind": "node",
            "at": 1700000005,
            "node": {
                "id": 2,
                "parent_id": 1,
                "message": {
                    "role": "assistant",
                    "content": "world",
                    "tool_calls": [
                        {"id": "fc-1", "name": "exec", "arguments": {"command": "ls"}}
                    ],
                    "metadata": {
                        "request_id": "r-1",
                        "generation_model": "swe-2-1-low",
                        "metrics": {
                            "total_time_ms": 200,
                            "input_tokens": 42,
                            "output_tokens": 7,
                        },
                    },
                },
            },
        },
        {
            "kind": "tool_call_update",
            "at": 1700000007,
            "tool_call_id": "fc-1",
            "update": {"toolCallId": "fc-1", "status": "completed"},
        },
    ]
    (sdir / "log.jsonl").write_text(
        "\n".join(json.dumps(one) for one in entries) + "\n", encoding="utf-8"
    )

    adopted = listed("devin", home / DATABASE)
    assert [one.ident for one in adopted] == ["holy-partner"]

    sessions = collect(home, cwd, None, (1699999999.0, 1700000100.0))
    assert [s.ident for s in sessions] == ["holy-partner"]
    tool_action = next(a for a in sessions[0].actions if a.category == "tool")
    assert tool_action.args.get("status") == "completed"
    assert "unfinished" not in tool_action.args
