"""Devin CLI's session stores (`cli/sessions.db` and `cli/sessions/<id>/`), read as traces.

Devin CLI keeps conversation trees in `cli/sessions.db` (SQLite) by default, or in
`cli/sessions/<id>/{meta.json,log.jsonl}` when `DEVIN_SESSION_STORE=files` is active. Each
session's messages form a parent-linked forest whose main branch ends at `main_chain_id`, with
subagent branches rooted in `subagent_heads`; walking each branch from its head (and excluding
shared main-chain ancestors from subagent children) avoids double-counting compacted or
superseded duplicate nodes.

In stored `message_nodes` / `log.jsonl` records, `metadata.metrics.input_tokens` is the
uncached input count and `cache_read_tokens` / `cache_creation_tokens` sit beside it
(`input_tokens + cache_read_tokens + cache_creation_tokens == context_input_tokens`).
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import sqlite3
from typing import Any, cast

from hmz.harnessdrivers.builtin.devin.devin_listed import open_readonly
from hmz.harnessdrivers.builtin.devin.devin_profile import PROFILE
from hmz.harnessdrivers.engine import (
    Action,
    Session,
    label,
    mapping,
    opened,
    reached,
    summarize,
    title_of,
    truncate,
    wanted,
)

__all__ = ["collect"]

#: Relative path of Devin CLI's SQLite session store under its data home.
_DATABASE = "cli/sessions.db"

#: Relative path of Devin CLI's file-backed session directory under its data home.
_FILES = "cli/sessions"


def _store_roots(home: pathlib.Path) -> list[tuple[pathlib.Path, pathlib.Path]]:
    """Returns `(sqlite_path, files_dir)` pairs for `home`, honoring `DEVIN_SESSIONS_DIR`."""
    roots: list[tuple[pathlib.Path, pathlib.Path]] = [(home / _DATABASE, home / _FILES)]
    override = os.environ.get("DEVIN_SESSIONS_DIR", "").strip()
    if override and _is_live_home(home):
        # As its links lead, as `home` is given: what is under it is read through none.
        custom = pathlib.Path(override).expanduser().resolve()
        extra = (custom / "sessions.db", custom / "sessions")
        if extra[0] != roots[0][0]:
            roots.append(extra)
    return roots


def _is_live_home(home: pathlib.Path) -> bool:
    try:
        return home.resolve() == PROFILE.directory().resolve()
    except OSError:
        return False


def collect(
    home: pathlib.Path,
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
    window: tuple[float, float],
) -> list[Session]:
    """Collects Devin CLI sessions and subagents from SQLite and file-backed stores under `home`.

    Args:
      home: Devin CLI's data home (`~/.local/share/devin` or `$XDG_DATA_HOME/devin`), or an
        archived copy laid out identically.
      workspace: Absolute workspace path to filter by, or None for all workspaces.
      sessions: Session keys (`devin:<id>`) to keep, or None for all.
      window: Inclusive epoch-second bounds for records.

    Returns:
      One :class:`~hmz.harnessdrivers.engine.Session` per matching conversation or subagent.
    """
    collected: dict[str, Session] = {}
    for db_path, files_dir in _store_roots(home):
        for session in _collect_sqlite(db_path, workspace, sessions, window):
            collected[session.key] = session
        for session in _collect_files(files_dir, workspace, sessions, window):
            prior = collected.get(session.key)
            if prior is None or len(session.actions) > len(prior.actions):
                collected[session.key] = session
    return list(collected.values())


def _collect_sqlite(
    path: pathlib.Path,
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
    window: tuple[float, float],
) -> list[Session]:
    if not reached(path):
        return []
    try:
        connection = open_readonly(path)
    except (sqlite3.Error, ValueError, OSError):
        return []
    try:
        rows = list(connection.execute("select * from sessions order by created_at"))
        found: list[Session] = []
        for row in rows:
            held = {name: row[name] for name in row.keys()}  # noqa: SIM118
            if not _kept(held, workspace, sessions):
                continue
            ident = str(held["id"])
            nodes = _sqlite_nodes(connection, ident)
            tool_outputs = _sqlite_tool_outputs(connection, ident)
            subagent_heads = _sqlite_subagent_heads(connection, ident)
            found.extend(
                _build_sessions(
                    held, nodes, tool_outputs, subagent_heads, window, "sessions.db"
                )
            )
    except sqlite3.Error:
        return []
    else:
        return found
    finally:
        connection.close()


def _sqlite_nodes(
    connection: sqlite3.Connection, ident: str
) -> list[tuple[int, int | None, float, dict[str, Any]]]:
    nodes: list[tuple[int, int | None, float, dict[str, Any]]] = []
    for row in connection.execute(
        "select node_id, parent_node_id, created_at, chat_message "
        "from message_nodes where session_id = ? order by node_id",
        (ident,),
    ):
        message = mapping(_json(row["chat_message"]))
        if not message:
            continue
        at = _when(row["created_at"])
        if at is None:
            continue
        parent = row["parent_node_id"]
        nodes.append(
            (
                int(row["node_id"]),
                int(parent) if isinstance(parent, int) else None,
                at,
                message,
            )
        )
    return nodes


def _sqlite_tool_outputs(
    connection: sqlite3.Connection, ident: str
) -> dict[str, tuple[float | None, dict[str, Any]]]:
    outputs: dict[str, tuple[float | None, dict[str, Any]]] = {}
    try:
        rows = connection.execute(
            "select tool_call_id, tool_call_update_json "
            "from tool_call_state where session_id = ?",
            (ident,),
        )
    except sqlite3.Error:
        return outputs
    for row in rows:
        call_id = str(row["tool_call_id"] or "")
        update = mapping(_json(row["tool_call_update_json"]))
        if call_id and update:
            outputs[call_id] = (None, update)
    return outputs


def _sqlite_subagent_heads(
    connection: sqlite3.Connection, ident: str
) -> list[tuple[str, int]]:
    try:
        rows = connection.execute(
            "select agent_id, chain_node_id from subagent_heads "
            "where session_id = ? order by updated_at",
            (ident,),
        )
    except sqlite3.Error:
        return []
    heads: list[tuple[str, int]] = []
    for row in rows:
        agent_id = str(row["agent_id"] or "").strip()
        head = row["chain_node_id"]
        if agent_id and isinstance(head, int):
            heads.append((agent_id, head))
    return heads


def _collect_files(
    root: pathlib.Path,
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
    window: tuple[float, float],
) -> list[Session]:
    if not root.is_dir():
        return []
    found: list[Session] = []
    for meta_path in sorted(root.glob("*/meta.json")):
        held = mapping(_json(_read_text(meta_path)))
        if not held or not _kept(held, workspace, sessions):
            continue
        nodes, tool_outputs, log_subagents = _file_records(
            meta_path.with_name("log.jsonl")
        )
        subagent_heads = _meta_subagent_heads(held) or log_subagents
        found.extend(
            _build_sessions(
                held, nodes, tool_outputs, subagent_heads, window, "sessions"
            )
        )
    return found


def _meta_subagent_heads(held: dict[str, Any]) -> list[tuple[str, int]]:
    raw = held.get("subagent_heads")
    heads: list[tuple[str, int]] = []
    if isinstance(raw, dict):
        for agent_id, value in cast("dict[str, Any]", raw).items():
            if isinstance(value, int):
                heads.append((str(agent_id), value))
            elif isinstance(value, dict):
                head = cast("dict[str, Any]", value).get("chain_node_id")
                if isinstance(head, int):
                    heads.append((str(agent_id), head))
    return heads


def _file_records(
    log_path: pathlib.Path,
) -> tuple[
    list[tuple[int, int | None, float, dict[str, Any]]],
    dict[str, tuple[float | None, dict[str, Any]]],
    list[tuple[str, int]],
]:
    said = _read_text(log_path)
    if said is None:
        return [], {}, []
    nodes: list[tuple[int, int | None, float, dict[str, Any]]] = []
    tool_outputs: dict[str, tuple[float | None, dict[str, Any]]] = {}
    subagents: dict[str, int] = {}
    lines = said.splitlines()
    for line in lines:
        entry = mapping(_json(line))
        kind = entry.get("kind")
        at = _when(entry.get("at"))
        if kind == "node":
            node = mapping(entry.get("node"))
            message = mapping(node.get("message"))
            node_id = node.get("id")
            if not isinstance(node_id, int) or not message or at is None:
                continue
            parent = node.get("parent_id")
            nodes.append(
                (node_id, parent if isinstance(parent, int) else None, at, message)
            )
        elif kind in ("tool_call_update", "tool_call_state"):
            call_id = str(
                entry.get("tool_call_id")
                or mapping(entry.get("update")).get("toolCallId")
                or ""
            )
            update = mapping(entry.get("update") or entry.get("tool_call_update"))
            if call_id and update:
                tool_outputs[call_id] = (at, update)
        elif kind == "subagent_head":
            agent_id = str(entry.get("agent_id") or "").strip()
            head = entry.get("chain_node_id")
            if agent_id and isinstance(head, int):
                subagents[agent_id] = head
    return nodes, tool_outputs, list(subagents.items())


def _kept(
    row: dict[str, Any],
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
) -> bool:
    ident = row.get("id")
    if not isinstance(ident, str) or not ident:
        return False
    if not wanted(sessions, f"devin:{ident}"):
        return False
    if workspace is None:
        return True
    directory = row.get("working_directory")
    if not isinstance(directory, str):
        return False
    stored = pathlib.Path(directory)
    return stored == workspace or stored.resolve() == workspace.resolve()


def _active_chain(
    nodes: list[tuple[int, int | None, float, dict[str, Any]]],
    head: object,
) -> list[tuple[int, float, dict[str, Any]]]:
    """Selects the active message chain ending at `head`, or all nodes if none is set."""
    if not nodes:
        return []
    by_id = {nid: (parent, at, msg) for nid, parent, at, msg in nodes}
    if isinstance(head, int) and head in by_id:
        chain: list[tuple[int, float, dict[str, Any]]] = []
        seen: set[int] = set()
        cursor: int | None = head
        while cursor is not None and cursor not in seen and cursor in by_id:
            seen.add(cursor)
            parent, at, msg = by_id[cursor]
            chain.append((cursor, at, msg))
            cursor = parent
        chain.reverse()
        return chain
    return [(nid, at, msg) for nid, _, at, msg in nodes]


def _build_sessions(
    row: dict[str, Any],
    nodes: list[tuple[int, int | None, float, dict[str, Any]]],
    tool_outputs: dict[str, tuple[float | None, dict[str, Any]]],
    subagent_heads: list[tuple[str, int]],
    window: tuple[float, float],
    source: str,
) -> list[Session]:
    ident = str(row["id"])
    default_model = str(row.get("model") or "")
    main_chain = _active_chain(nodes, row.get("main_chain_id"))
    main_node_ids = {nid for nid, _, _ in main_chain}
    actions = _actions(main_chain, tool_outputs, default_model, window)
    info: dict[str, Any] = {"source": source, "cwd": row.get("working_directory")}
    if default_model:
        info["model"] = default_model
    title = str(row.get("title") or "").strip() or None
    built: list[Session] = [
        Session(
            key=f"devin:{ident}",
            backend="devin",
            ident=ident,
            label="main",
            title=f"{ident[:12]} · {summarize(title, 60)}"
            if title
            else title_of(ident[:12], actions),
            parent=None,
            args=info,
            actions=actions,
        )
    ]

    visited_child_nodes = set(main_node_ids)
    for agent_id, head in subagent_heads:
        raw_chain = _active_chain(nodes, head)
        child_chain = [
            entry for entry in raw_chain if entry[0] not in visited_child_nodes
        ]
        if not child_chain:
            continue
        visited_child_nodes.update(nid for nid, _, _ in child_chain)
        child_actions = _actions(child_chain, tool_outputs, default_model, window)
        if not child_actions:
            continue
        child_ident = f"{ident}:{agent_id}"
        built.append(
            Session(
                key=f"devin:{child_ident}",
                backend="devin",
                ident=child_ident,
                label="subagent",
                title=title_of(agent_id[:12], child_actions),
                parent=f"devin:{ident}",
                args=dict(info),
                actions=child_actions,
            )
        )
    return built


def _actions(
    chain: list[tuple[int, float, dict[str, Any]]],
    tool_outputs: dict[str, tuple[float | None, dict[str, Any]]],
    default_model: str,
    window: tuple[float, float],
) -> list[Action]:
    # Only index tool results that landed inside the requested time window so future outputs
    # after `window[1]` are never pulled back into an earlier slice.
    tool_results: dict[str, tuple[float, str]] = {}
    for _, at, msg in chain:
        if msg.get("role") == "tool" and window[0] <= at <= window[1]:
            call_id = str(msg.get("tool_call_id") or "")
            if call_id:
                tool_results[call_id] = (at, str(msg.get("content") or ""))

    actions: list[Action] = []
    seen_requests: set[str] = set()
    for _, at, msg in chain:
        if not window[0] <= at <= window[1]:
            continue
        role = msg.get("role")
        meta = mapping(msg.get("metadata"))
        if role == "user":
            if meta.get("is_user_input") is False:
                continue
            prompt = str(msg.get("content") or "")
            if prompt:
                actions.append(
                    Action(
                        f"turn: {summarize(prompt)}",
                        "turn",
                        at,
                        at,
                        {"prompt": truncate(prompt)},
                    )
                )
            continue
        if role != "assistant":
            continue
        request_id = str(meta.get("request_id") or "")
        if request_id and request_id in seen_requests:
            continue
        if request_id:
            seen_requests.add(request_id)
        actions.extend(
            _assistant_actions(
                msg, meta, tool_results, tool_outputs, default_model, at, window
            )
        )
    return actions


def _assistant_actions(
    msg: dict[str, Any],
    meta: dict[str, Any],
    tool_results: dict[str, tuple[float, str]],
    tool_outputs: dict[str, tuple[float | None, dict[str, Any]]],
    default_model: str,
    at: float,
    window: tuple[float, float],
) -> list[Action]:
    metrics = mapping(meta.get("metrics"))
    total_ms = _number(metrics.get("total_time_ms"))
    started = max(0.0, at - total_ms / 1000.0) if total_ms and total_ms > 0 else at
    model = str(meta.get("generation_model") or default_model or "")
    usage = _usage(metrics)

    llm_args: dict[str, Any] = {"model": model or None, "usage": usage or None}
    thinking_text = _thinking_text(msg.get("thinking"))
    llm_name = "think"
    if thinking_text:
        llm_args["thinking"] = truncate(thinking_text)
        llm_name = f"think: {summarize(thinking_text)}"

    actions: list[Action] = [Action(llm_name, "llm", started, at, llm_args)]

    content = str(msg.get("content") or "")
    if content:
        actions.append(
            Action(
                f"say: {summarize(content)}",
                "message",
                started,
                at,
                {"text": truncate(content)},
            )
        )

    raw_calls = msg.get("tool_calls")
    if isinstance(raw_calls, list):
        for item in cast("list[Any]", raw_calls):
            if not isinstance(item, dict):
                continue
            call = cast("dict[str, Any]", item)
            call_id = str(call.get("id") or "")
            name = str(call.get("name") or "tool")
            arguments = call.get("arguments")
            result = tool_results.get(call_id)
            state_entry = tool_outputs.get(call_id)
            ended = max(at, result[0]) if result is not None else at
            args: dict[str, Any] = {"tool": name, "input": truncate(arguments)}
            if result is not None:
                args["output"] = truncate(result[1])
            elif state_entry is not None and (
                state_entry[0] is None or window[0] <= state_entry[0] <= window[1]
            ):
                status = state_entry[1].get("status")
                if status is not None:
                    args["status"] = status
                if status not in ("completed", "error"):
                    args["unfinished"] = True
            else:
                args["unfinished"] = True
            actions.append(Action(label(name, arguments), "tool", at, ended, args))
    return actions


def _usage(metrics: dict[str, Any]) -> dict[str, int]:
    """Extracts Humanize's token kinds from Devin's stored metrics dict."""
    kinds = (
        ("input", "input_tokens"),
        ("output", "output_tokens"),
        ("cache_read", "cache_read_tokens"),
        ("cache_write", "cache_creation_tokens"),
    )
    out: dict[str, int] = {}
    for kind, key in kinds:
        value = _number(metrics.get(key))
        if value and value > 0:
            out[kind] = int(value)
    return out


def _thinking_text(raw: object) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        return str(cast("dict[str, Any]", raw).get("thinking") or "")
    return ""


def _read_text(path: pathlib.Path) -> str | None:
    """A file of the store as text, reached through no link, or None where it is none."""
    try:
        with os.fdopen(opened(path), encoding="utf-8", errors="replace") as said:
            return said.read()
    except OSError:
        return None


def _when(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def _json(value: object) -> object:
    if not isinstance(value, (str, bytes)):
        return None
    try:
        return cast("object", json.loads(value))
    except ValueError:
        return None
