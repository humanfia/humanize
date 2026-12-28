"""What Grok Build's requirements say: whether always-approve is locked, and memory pinned on.

A requirement is what an administrator pins over whatever a session is started with. The lock
on always-approve is asked of `grok inspect --json`, which reports it; where one pins Grok
Build's memory on, `GROK_MEMORY=0` turns nothing off, and a turn that keeps the CLI's memory out
is refused (:mod:`hmz.harnessdrivers.builtin.grok.agent`) -- that inspection lists which files
contributed but says nothing of memory, so for that the files are read here, as 1.0.112 ranks
them.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import threading
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

__all__ = ["LOCK", "REQUIRED", "asked", "inspection", "locked", "pinned"]

#: What `grok inspect --json` lists, under `permissions.enforced`, for an administrator's lock on
#: always-approve: `[ui] disable_bypass_permissions_mode = true`, or the legacy `[ui] yolo =
#: false`, in a `requirements.toml` or the macOS MDM domain `ai.x.grok`. 1.0.62 reports it as
#: `{"setting": "alwaysApprove", "enabled": false, "source": <the file>}`, and under it takes
#: `--always-approve` with a warning and runs at its ask mode: over the protocol every tool call
#: comes to the client as `session/request_permission`, and on `grok -p`, which has no client,
#: a call that needs approval is refused -- `permission required: ... was not run` -- in a turn
#: that still exits 0. The same lock in Claude Code's `managed-settings.json` is one Grok Build
#: reads as advisory (`claudeBypassLockAdvisory`) and does not enforce, so it is not looked for.
#: 2.0.13 and 1.0.106 report the lock the same way and leave `enforced` out where nothing is,
#: which is read as no lock rather than as an answer of another shape.
LOCK = "alwaysApprove"

#: How long `grok inspect` is given to say, which takes a fifth of a second.
_INSPECTING = 10.0

#: What `grok inspect --json` said of each `grok` this process has run, under each
#: `GROK_HOME`, or None where it said nothing readable. A machine's lock is not a flow's to
#: move, so one probe is the whole cost of finding out.
_PROBED: dict[tuple[str, str], dict[str, Any] | None] = {}
_PROBING = threading.Lock()


def inspection(command: str) -> dict[str, Any] | None:
    """What `grok inspect --json` says of the `grok` this machine runs, asked once.

    `grok inspect --json` rather than the files where it can say: it reads every layer a lock
    can come from -- the signed `$GROK_HOME/requirements.toml`, `/etc/grok/requirements.toml`
    and the MDM domain -- as the CLI that enforces it reads them, runs no model and writes
    nothing of the user's, and takes a fifth of a second.

    Args:
      command: What `grok` is called on `PATH`.

    Returns:
      What it printed, as read, or None for a `grok` that cannot say: missing, or its answer
      unreadable.
    """
    found = shutil.which(command) or ""
    key = (found, os.environ.get("GROK_HOME", ""))
    with _PROBING:
        if key not in _PROBED:
            _PROBED[key] = asked(command)
        return _PROBED[key]


def asked(command: str) -> dict[str, Any] | None:
    """What `grok inspect --json` says now, asked afresh: :func:`inspection` not kept.

    Args:
      command: What `grok` is called on `PATH`.

    Returns:
      What it printed, as read, or None for a `grok` that cannot say.
    """
    found = shutil.which(command)
    return _inspected(found) if found else None


def _inspected(found: str) -> dict[str, Any] | None:
    """What one `grok inspect --json` prints, as read, or None for nothing readable.

    Args:
      found: The `grok` to ask.
    """
    try:
        ran = subprocess.run(
            [found, "inspect", "--json"],
            capture_output=True,
            text=True,
            timeout=_INSPECTING,
            check=False,
        )
        said: object = json.loads(ran.stdout) if ran.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return cast("dict[str, Any]", said) if isinstance(said, dict) else None


def locked(command: str) -> str:
    """Where always-approve is locked off for the `grok` this machine runs, asked of `grok` itself.

    Off its `grok inspect --json` (:func:`inspection`). A `grok` that cannot say -- missing,
    older than the field, its answer unreadable -- is taken as unlocked, the turn's own stderr
    being the backstop.

    Args:
      command: What `grok` is called on `PATH`.

    Returns:
      The source of the lock, or "" where there is none.
    """
    try:
        # Left out altogether where nothing is enforced, as 2.0.13 and 1.0.106 do: an absent
        # list is a machine with no lock, which is what it says.
        enforced = (inspection(command) or {})["permissions"].get("enforced") or ()
        return next(
            (
                str(one.get("source") or "requirements.toml")
                for one in enforced
                if one.get("setting") == LOCK and one.get("enabled") is False
            ),
            "",
        )
    # An answer of another shape is one that names no lock this can read.
    except (LookupError, TypeError, AttributeError):
        return ""


#: Where Grok Build reads the requirements that outrank whatever a turn is started with,
#: highest first, as 1.0.112 ranks them: the managed preferences of its MDM domain `ai.x.grok`,
#: the user's before the device's, each holding the file as `requirements_toml_base64`; then
#: the machine's own file. The copy of the team's it keeps in its home is read after these
#: (:func:`pinned`). A test points this elsewhere; nothing here is ever written.
REQUIRED: tuple[Path, ...] = (
    (
        *(
            (Path(f"/Library/Managed Preferences/{user}/ai.x.grok.plist"),)
            if (user := os.environ.get("USER") or os.environ.get("LOGNAME"))
            else ()
        ),
        Path("/Library/Managed Preferences/ai.x.grok.plist"),
    )
    if platform.system() == "Darwin"
    else ()
) + (Path("/etc/grok/requirements.toml"),)

#: The tables a requirement pins Grok Build's memory in, the newer first: their `enabled`,
#: where one says it, holds over `GROK_MEMORY` and `--no-memory` alike, and with no word said.
_PINS = ("memory_v2", "memory")


def pinned(home: Path, ask: Callable[[], dict[str, Any] | None]) -> str:
    """What pins Grok Build's memory on over `GROK_MEMORY=0`, or "" where nothing does.

    Read off the requirements themselves, `grok inspect --json` saying nothing of memory: the
    sources :data:`REQUIRED` names, which always count, and the copy of the team's in its home,
    which 1.0.112 counts only while it is signed -- so, where counting it changes the answer,
    only where `grok inspect --json` names it among the files that contributed, or cannot say.
    Of `[memory_v2] enabled`, then `[memory] enabled`, the first a source says decides, the
    sources in that order.

    Args:
      home: Grok Build's own home, where the copy of the team's requirements is kept.
      ask: What asks `grok inspect --json` afresh, answering None where it cannot say: asked
        only where counting that copy changes the answer.

    Returns:
      The setting and where it is, or "" where memory is not pinned on.
    """
    copy = home / "requirements.toml"
    said = [(at, read) for at in REQUIRED if (read := _required(at)) is not None]
    without = _decided(said)
    theirs = _required(copy)
    if theirs is None:
        return without
    counting = _decided([*said, (copy, theirs)])
    if counting == without:
        return without
    # Whether it counts settles it, and is asked afresh: its signature may be new since.
    counted = _counted(copy, ask())
    if counted is None:
        # Either way it may be: a pin that holds in one is a pin the turn is refused over,
        # the one of the sources that always count named first.
        return without or counting
    return counting if counted else without


def _decided(said: list[tuple[Path, dict[str, Any]]]) -> str:
    """What the first of `[memory_v2]`, then `[memory]`, that these sources say, decides.

    Args:
      said: Each source and what it says, in Grok Build's order.

    Returns:
      The setting and where it is, where it pins memory on; "" where it does not.
    """
    for table in _PINS:
        for at, read in said:
            held = read.get(table)
            enabled: object = (
                cast("dict[str, Any]", held).get("enabled")
                if isinstance(held, dict)
                else None
            )
            if isinstance(enabled, bool):
                return f"[{table}] enabled = true in {at}" if enabled else ""
    return ""


def _counted(copy: Path, inspected: dict[str, Any] | None) -> bool | None:
    """Whether Grok Build counts the requirements copy in its home, as far as it can be told.

    Where `grok inspect --json` lists it among the files that contributed, by its path whole
    or under `~`, as any string of that list.

    Args:
      copy: The copy's path.
      inspected: What `grok inspect --json` said, or None for nothing.

    Returns:
      Whether it does, or None where `grok inspect` cannot say: no answer, or none listing
      what contributed.
    """
    sources = None if inspected is None else inspected.get("configSources")
    if not isinstance(sources, list):
        return None
    named = {str(copy)}
    with contextlib.suppress(ValueError):
        named.add(f"~/{copy.relative_to(Path.home())}")
    return not named.isdisjoint(_strings(cast("list[object]", sources)))


def _strings(said: object) -> Iterator[str]:
    """Every string in a value read off JSON, however deep in its lists and objects."""
    if isinstance(said, str):
        yield said
    elif isinstance(said, list):
        for one in cast("list[object]", said):
            yield from _strings(one)
    elif isinstance(said, dict):
        for one in cast("dict[str, object]", said).values():
            yield from _strings(one)


def _required(at: Path) -> dict[str, Any] | None:
    """One source of Grok Build's requirements, read, or None for one that is not there.

    Args:
      at: A `requirements.toml`, or a managed preferences plist holding one as
        `requirements_toml_base64`.

    Returns:
      What it says, or None for one that is not there or is not what Grok Build reads.
    """
    try:
        if at.suffix == ".plist":
            with at.open("rb") as held:
                text = base64.b64decode(
                    plistlib.load(held).get("requirements_toml_base64", "")
                ).decode()
        else:
            text = at.read_text(encoding="utf-8")
        return tomllib.loads(text)
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
        return None
