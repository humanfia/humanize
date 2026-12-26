"""The sessions Devin CLI keeps, listed for a chat to carry one on.

Devin CLI stores conversations in `cli/sessions.db` under its data home (`~/.local/share/devin`)
by default, or under `cli/sessions/<id>/meta.json` when `DEVIN_SESSION_STORE=files` is enabled.
Opened strictly read-only without mutating the source directory (even for WAL-mode SQLite
databases whose `-wal`/`-shm` sidecars are absent).
"""

from __future__ import annotations

import datetime
import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any, cast

from hmz.drivers._internal.model.agents import Found

__all__ = ["DATABASE", "FILE_GLOB", "has", "listed", "open_readonly"]

#: Relative path of Devin CLI's SQLite session store under its data home.
DATABASE = "cli/sessions.db"

#: Relative glob for Devin CLI's file-backed session metadata under its data home.
FILE_GLOB = "cli/sessions/*/meta.json"

#: Maximum title length shown for a listed session.
_TITLE = 240


def _moment(seconds: float) -> str:
    if not math.isfinite(seconds):
        raise ValueError("non-finite timestamp")
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat()


def open_readonly(store: Path) -> sqlite3.Connection:
    """Opens `store` read-only without creating missing WAL sidecar files."""
    resolved = store.resolve()
    has_wal = resolved.with_name(f"{resolved.name}-wal").exists()
    uri = f"{resolved.as_uri()}?mode=ro"
    if not has_wal:
        # WAL-mode SQLite files without a `-wal` sidecar would otherwise create `-wal`/`-shm`
        # files in a writable parent directory even under `mode=ro`.
        uri += "&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _queried(store: Path, query: str) -> list[sqlite3.Row]:
    """Runs one read-only SQLite query against Devin's session database."""
    connection = open_readonly(store)
    try:
        return list(connection.execute(query))
    finally:
        connection.close()


def _from_sqlite(harness: str, store: Path) -> list[Found]:
    """Reads non-hidden sessions from Devin's `sessions.db`."""
    if not store.is_file():
        return []
    found: list[Found] = []
    try:
        rows = _queried(store, "select * from sessions")
    except sqlite3.Error:
        return []
    for row in rows:
        held = {name: row[name] for name in row.keys()}  # noqa: SIM118 -- Row is no mapping
        if held.get("hidden"):
            continue
        cwd = held.get("working_directory")
        ident = held.get("id")
        if not isinstance(cwd, str) or not isinstance(ident, str) or not ident:
            continue
        try:
            began = _moment(float(held["created_at"]))
            updated = _moment(float(held["last_activity_at"]))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        title = str(held.get("title") or "").strip().partition("\n")[0][:_TITLE]
        model = str(held.get("model") or "")
        found.append(
            Found(
                harness=harness,
                ident=ident,
                title=title,
                began=began,
                updated=updated,
                cwd=cwd,
                model=model,
                log=store,
            )
        )
    return found


def _from_files(harness: str, sessions_dir: Path) -> list[Found]:
    """Reads non-hidden sessions from `cli/sessions/<id>/meta.json`."""
    if not sessions_dir.is_dir():
        return []
    found: list[Found] = []
    for meta_path in sorted(sessions_dir.glob("*/meta.json")):
        try:
            raw: object = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        held = cast("dict[str, Any]", raw)
        if held.get("hidden"):
            continue
        cwd = held.get("working_directory")
        ident = held.get("id")
        if not isinstance(cwd, str) or not isinstance(ident, str) or not ident:
            continue
        try:
            began = _moment(float(held["created_at"]))
            updated = _moment(float(held["last_activity_at"]))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        title = str(held.get("title") or "").strip().partition("\n")[0][:_TITLE]
        model = str(held.get("model") or "")
        found.append(
            Found(
                harness=harness,
                ident=ident,
                title=title,
                began=began,
                updated=updated,
                cwd=cwd,
                model=model,
                log=meta_path,
            )
        )
    return found


def _extra_sessions_roots(store: Path) -> list[tuple[Path, Path]]:
    """Returns `(sqlite_path, files_dir)` pairs to inspect, honoring `DEVIN_SESSIONS_DIR`."""
    roots: list[tuple[Path, Path]] = [(store, store.parent / "sessions")]
    override = os.environ.get("DEVIN_SESSIONS_DIR", "").strip()
    if override:
        custom = Path(override).expanduser()
        extra_db = custom / "sessions.db"
        extra_files = custom / "sessions"
        if extra_db != store:
            roots.append((extra_db, extra_files))
    return roots


def has(store: Path, ident: str) -> bool:
    """Whether any of Devin's stores holds a session.

    Args:
      store: Path to `cli/sessions.db` under Devin's data home.
      ident: The session's id.
    """
    for db_path, files_dir in _extra_sessions_roots(store):
        if (files_dir / ident).is_dir():
            return True
        if not db_path.is_file():
            continue
        try:
            rows = _queried(db_path, "select id from sessions")
        except sqlite3.Error:
            continue
        if any(row["id"] == ident for row in rows):
            return True
    return False


def listed(harness: str, store: Path) -> list[Found]:
    """Lists every non-hidden Devin CLI session in SQLite and file-backed stores.

    When a session id appears in both stores, keeps whichever entry was updated most recently.

    Args:
      harness: Harness id (`devin`).
      store: Path to `cli/sessions.db` under Devin's data home.

    Returns:
      Deduplicated sessions found across SQLite and file-backed stores.
    """
    by_id: dict[str, Found] = {}
    for db_path, files_dir in _extra_sessions_roots(store):
        for one in (*_from_sqlite(harness, db_path), *_from_files(harness, files_dir)):
            prior = by_id.get(one.ident)
            if prior is None or one.updated > prior.updated:
                by_id[one.ident] = one
    return list(by_id.values())
