"""The settings Claude Code reads on this machine, as a session of it would read them.

Its managed sources -- the copy of the server's it keeps in its own home, an MDM profile's
managed preferences, `managed-settings.json` and its `managed-settings.d/` drop-ins
(:func:`sources`) -- and what they forbid a fenced agent (:func:`managed`); and the settings
layers a session runs under, highest first (:func:`layered`). Read off Claude Code 2.1.316 and
2.1.346; nothing here is ever written.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import platform
import plistlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

__all__ = [
    "MANAGED",
    "MANAGED_MCP",
    "POLICED",
    "PROJECT",
    "Unreadable",
    "layered",
    "managed",
    "parsed",
    "project_layers",
    "ranked_managed",
    "said",
    "sources",
]

#: Where Claude Code reads what an organisation manages on this machine, besides the copy of
#: the server's it keeps in its own home: the managed preferences an MDM profile installs, the
#: user's before the device's, and the folder of `managed-settings.json`, its
#: `managed-settings.d/` drop-ins and `managed-mcp.json`. Read off 2.1.316. A test points this
#: elsewhere; nothing here is ever written.
MANAGED: tuple[Path, ...] = (
    (
        *(
            (
                Path(f"/Library/Managed Preferences/{user}")
                / "com.anthropic.claudecode.plist",
            )
            if (user := os.environ.get("USER") or os.environ.get("LOGNAME"))
            else ()
        ),
        Path("/Library/Managed Preferences/com.anthropic.claudecode.plist"),
        Path("/Library/Application Support/ClaudeCode"),
    )
    if platform.system() == "Darwin"
    else (Path("/etc/claude-code"),)
)

#: The managed settings that change how a fenced agent is launched, each with what holds it.
#: Every one is what Claude calls restrictive: set in any managed source, it holds whichever
#: source wins, so a source is never read as shadowing another for these.
#:
#: - `permissions.disableBypassPermissionsMode`: no `bypassPermissions`, so :data:`_DECLINED`.
#: - `allowManagedHooksOnly`, `disableAllHooks` and `strictPluginOnlyCustomization` naming
#:   hooks: a hook table on the command line is dropped, so `PreToolUse` is served as a hook
#:   of the SDK's instead, which each of them leaves running.
#: - `allowManagedPermissionRulesOnly`: `--allowedTools` is dropped (`--disallowedTools`
#:   still holds).
#: - `disableSideloadFlags`: an `--mcp-config` serving anything but the SDK's is dropped.
POLICED: dict[str, Callable[[Any], bool]] = {
    "permissions.disableBypassPermissionsMode": lambda said: said == "disable",
    "allowManagedHooksOnly": lambda said: said is True,
    "disableAllHooks": lambda said: said is True,
    "strictPluginOnlyCustomization": lambda said: (
        said is True or (isinstance(said, list) and "hooks" in said)
    ),
    "allowManagedPermissionRulesOnly": lambda said: said is True,
    "disableSideloadFlags": lambda said: said is True,
}

#: What a managed folder holding it says: that its servers alone are Claude's, every one an
#: `--mcp-config` names dropped.
MANAGED_MCP = "managed-mcp.json"


@functools.lru_cache(maxsize=64)
def _settled(where: str, stamp: tuple[int, int]) -> dict[str, Any]:
    """One managed source as the settings it holds, read once per version of the file.

    Decoded as every settings file here is (:func:`parsed`); one that cannot be read or
    decoded holds nothing a policy is read off.

    Args:
      where: The file, a plist or JSON.
      stamp: Its modification time and size, so that a file rewritten is read again.

    Returns:
      Its settings, or nothing for a file that is not one mapping.
    """
    del stamp
    try:
        with open(where, "rb") as held:  # noqa: PTH123
            return parsed(held.read(), where)
    except (OSError, Unreadable):
        return {}


def _places(home: Path) -> list[Path]:
    """Every file a managed source of the account is read from, present or not.

    Args:
      home: Claude's own home for the account, where its copy of the server's is kept.

    Returns:
      The files, each drop-in among them after its folder's `managed-settings.json`.
    """
    places = [home / "remote-settings.json"]
    for place in MANAGED:
        if place.suffix == ".plist":
            places.append(place)
            continue
        places += [place / "managed-settings.json", *_drop_ins(place)]
    return places


def _drop_ins(folder: Path) -> list[Path]:
    """A managed folder's `managed-settings.d/` drop-ins, in alphabetical order."""
    with contextlib.suppress(OSError):
        return sorted(
            one
            for one in (folder / "managed-settings.d").glob("*.json")
            if not one.name.startswith(".")
        )
    return []


def sources(home: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Every managed source Claude reads on this machine, for the account whose home is given.

    Args:
      home: Claude's own home for the account, where its copy of the server's is kept.

    Yields:
      Each file that holds settings, with them.
    """
    for place in _places(home):
        if settings := said(place):
            yield place, settings


def said(place: Path) -> dict[str, Any]:
    """The settings one file holds, as :func:`_settled` reads them: nothing for no file."""
    try:
        stat = place.stat()
    except OSError:
        return {}
    return _settled(str(place), (stat.st_mtime_ns, stat.st_size))


def managed(home: Path) -> dict[str, str]:
    """What this machine's managed settings forbid a Claude of the account, read without one.

    Args:
      home: Claude's own home for the account.

    Returns:
      Each of :data:`POLICED` set, and :data:`MANAGED_MCP` where it is present, against the
      file that says so.
    """
    found: dict[str, str] = {}
    for where, settings in sources(home):
        for key, holds in POLICED.items():
            said: Any = settings
            for part in key.split("."):
                said = (
                    cast("dict[str, Any]", said).get(part)
                    if isinstance(said, dict)
                    else None
                )
            if key not in found and holds(said):
                found[key] = str(where)
    for place in MANAGED:
        if place.suffix != ".plist" and (place / MANAGED_MCP).is_file():
            found.setdefault(MANAGED_MCP, str(place / MANAGED_MCP))
    return found


def layered(
    home: Path,
    project: Sequence[Mapping[str, Any]],
    flag: Mapping[str, Any],
    *,
    cache: Path | None = None,
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """Each settings layer a session runs under, as Claude Code ranks them, highest first.

    The managed sources first, as section "Deploy managed settings" and "Configure
    server-managed settings" of Claude Code's documentation rank them: the copy of the
    server's settings Claude keeps, then an MDM profile's (the user's before the device's),
    then the managed settings files, the `managed-settings.d/` drop-ins in reverse
    alphabetical order -- a later one overriding -- over `managed-settings.json`. Then the
    `--settings` the session is started with, the project's local and shared settings in the
    directory it runs in (Claude Code reads no parent's, nor a repository root's), and the
    account's own. For `env`, the environment the process starts with comes last. Each file is
    read once, whole, here: what is ranked is what was read, never a copy kept from before.

    Args:
      home: Claude's own home for the account.
      project: The project's local and shared settings, as the directory the session runs in
        holds them (:data:`PROJECT`), read where that directory is (:func:`parsed`).
      flag: The settings the session is started with (`--settings`).
      cache: Where the copy of the server's settings is, for a process that keeps its own;
        None for the account's, in `home`.

    Returns:
      The managed sources' settings, and the other layers', each list highest first. A file
      that is not there is an empty layer.

    Raises:
      Unreadable: For a file that is there and cannot be read or decoded.
    """
    ranked = [flag, *project, _read(home / "settings.json")]
    return ranked_managed(home, cache), ranked


#: The project's settings files Claude Code reads, local before shared, in the `.claude`
#: folder of the directory a session runs in.
PROJECT = ("settings.local.json", "settings.json")


def project_layers(cwd: Path) -> list[Mapping[str, Any]]:
    """The project's settings layers of a directory on this machine (:data:`PROJECT`).

    Raises:
      Unreadable: For a file that is there and cannot be read or decoded.
    """
    return [_read(cwd / ".claude" / name) for name in PROJECT]


class Unreadable(Exception):  # noqa: N818 -- what a layer is, not a failure of ours
    """A settings file, or a folder of drop-ins, that is there and cannot be read.

    Never read as an empty layer: what it would have said is not known.
    """


def ranked_managed(home: Path, cache: Path | None = None) -> list[Mapping[str, Any]]:
    """The managed sources' settings, highest first, each read now (:func:`layered`).

    Args:
      home: Claude's own home for the account.
      cache: Where the copy of the server's settings is, for a process that keeps its own;
        None for the account's, in `home`.

    Returns:
      The settings of each, an empty layer for one that is not there.
    """
    ranked: list[Mapping[str, Any]] = [_read(cache or home / "remote-settings.json")]
    for place in MANAGED:
        if place.suffix == ".plist":
            ranked.append(_read(place))
            continue
        ranked += [_read(one) for one in reversed(_listed(place))]
        ranked.append(_read(place / "managed-settings.json"))
    return ranked


def _listed(folder: Path) -> list[Path]:
    """A managed folder's drop-ins, as :func:`_drop_ins` lists them, or :class:`Unreadable`.

    Raises:
      Unreadable: For a folder of drop-ins that is there and cannot be listed.
    """
    drops = folder / "managed-settings.d"
    try:
        found = list(drops.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as failed:
        raise Unreadable(str(drops)) from failed
    return sorted(
        one
        for one in found
        if one.name.endswith(".json") and not one.name.startswith(".")
    )


def _read(place: Path) -> dict[str, Any]:
    """The settings one file holds, read now: nothing for no file (:func:`parsed`).

    Raises:
      Unreadable: For a file that is there and cannot be read or decoded.
    """
    try:
        held = place.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except OSError as failed:
        raise Unreadable(str(place)) from failed
    return parsed(held, str(place))


def parsed(held: bytes, where: str) -> dict[str, Any]:
    """The settings a file's bytes hold: nothing for an empty file, or one holding no mapping.

    Args:
      held: What the file holds, read whole.
      where: The file, as its machine names it: a plist by its suffix, JSON otherwise.

    Raises:
      Unreadable: For bytes that do not decode -- a file caught half written among them:
        never read as a layer saying nothing.
    """
    if not held.strip():
        return {}
    try:
        said: object = (
            plistlib.loads(held) if where.endswith(".plist") else json.loads(held)
        )
    except Exception as failed:
        # A plist decoder fails on malformed input in more ways than it names -- an expat
        # error, a date that is no date, a structure it does not expect, an encoding it does
        # not know -- and each is a file that does not decode.
        raise Unreadable(where) from failed
    return cast("dict[str, Any]", said) if isinstance(said, dict) else {}
