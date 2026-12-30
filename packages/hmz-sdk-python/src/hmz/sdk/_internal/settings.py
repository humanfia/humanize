"""Humanize's one settings file: everything `/settings` can set, in `settings.toml`.

One file in Humanize's config directory, keyed by what each part of it is: what each workspace was
set up to run, the handful of settings that are this machine's, the chains a failed turn falls
back along (`fallbacks`), the CLIs somebody added by hand (`clis`) and the machines an
environment may be put on (`runtimes`). One file rather than one per setting, because a person
reading what Humanize was told is reading one thing, and a file per part was a directory of
them to find it in -- and because whoever writes one part has to leave every other part as it
was, which is one lock and one file to keep it on.

Under every layer, because the daemon and its clients share one settings file, which each reads
and writes for itself under the one lock.

TOML has no null, so a part set to None is a part taken out.

What the file has one fix for -- a key of an added CLI one typo away, an environment spelled the
way it was before -- is read fixed, and written fixed by the next write of anything: never by a
read, so that reading the file changes nothing in it (:func:`read`, :func:`changes`).
"""

from __future__ import annotations

import contextlib
import difflib
import logging
import os
import time
import tomllib
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from hmz.sdk._internal import atomic
from hmz.sdk._internal.model.machines import SPELLING, named, respelled
from hmz.sdk._internal.places import config

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, MutableMapping
    from pathlib import Path

__all__ = [
    "CLIS",
    "CLI_KEYS",
    "DEFAULT",
    "MACHINES",
    "RUNTIMES",
    "SETTINGS",
    "SPELLED",
    "Switched",
    "at",
    "changes",
    "from_yaml",
    "locked",
    "machines_in",
    "migrate_machines",
    "number",
    "read",
    "reading",
    "source",
    "switch",
    "switched",
    "text",
    "where",
]

#: How long, in seconds, a write waits for another writer to be done before going ahead
#: without it. A write takes milliseconds, and seconds on a disk busy enough that fsync
#: queues; this is for a writer that has stopped, not for one that is slow.
_PATIENCE = 30.0

#: What a key YAML read as a boolean was written as.
_KEYS = {True: "on", False: "off"}

#: Where the CLIs somebody added themselves are written down. A setting of the machine rather
#: than of one workspace: a CLI is installed on a machine, and a flow run in the next directory
#: along is run against the same one.
#:
#: One entry per CLI, by name: the command that starts it, as a list -- or, for a CLI to be
#: held to a flow's permission, a table of :data:`CLI_KEYS`: its `command`, that list; its
#: `hosts`, what it cannot take a turn without reaching while the flow grants no network; and
#: its `state`, where it keeps what it writes as it runs. The protocol says neither, so they
#: are the person's to write down (:func:`hmz.coganchor.backends.declared`).
CLIS = "clis"

#: The keys the table of an added CLI may have.
CLI_KEYS = ("command", "hosts", "state")

#: Where the machines are kept, by driver and then by name.
MACHINES = "machines"

#: Deprecated compatibility alias for :data:`MACHINES`.
RUNTIMES = "runtimes"

#: Where the file says how it spells an `-e`: :data:`hmz.model.machines.SPELLING`, once it
#: does.
SPELLED = "spelling"

#: The layer that decided a switch the file says `true` or `false` of (:class:`Switched`).
SETTINGS = "settings"

#: The layer that decided a switch the file says neither of: what it is with nothing set.
DEFAULT = "default"

_log = logging.getLogger(__name__)


def where() -> Path:
    """The file, whether or not anything has been written to it."""
    return config() / "settings.toml"


def reading() -> dict[str, Any] | None:
    """Everything the file holds, and None where there is one that cannot be read as one.

    Told apart from a file that is not there, which holds nothing, because a write makes
    its change to what the file holds: one somebody left half-edited is not a reason to
    write it back as nothing but that change.
    """
    try:
        return tomllib.loads(where().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None


def read() -> dict[str, Any]:
    """Everything the file holds, fixed, which is nothing at all when it cannot be read.

    A settings file that is missing, unreadable, or not what this writes is a machine with
    nothing set -- never a reason not to start. What it has one fix for is read fixed
    (:func:`_fixed`), and the file left as it is: the next write writes it fixed.
    """
    held = reading()
    if not held:
        return {}
    _fixed(held)
    return held


def machines_in(
    held: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Saved machines by driver and name, reading `machines` with fallback to `runtimes`.

    An entry under `machines.<driver>.<name>` takes precedence over a legacy entry under
    `runtimes.<driver>.<name>`. Each entry's `auto` field is normalized to `True` only when
    explicitly boolean `True`, and `False` otherwise.
    """
    source_doc = read() if held is None else held
    merged: dict[str, dict[str, dict[str, Any]]] = {}
    for section_key in (RUNTIMES, MACHINES):
        section = source_doc.get(section_key)
        if not isinstance(section, dict):
            continue
        for driver, table in cast("dict[Any, Any]", section).items():
            if not isinstance(table, dict):
                continue
            by_name = merged.setdefault(str(driver), {})
            for name, entry in cast("dict[Any, Any]", table).items():
                if not isinstance(entry, dict):
                    continue
                normalized = {
                    str(k): v for k, v in cast("dict[Any, Any]", entry).items()
                }
                normalized["auto"] = normalized.get("auto") is True
                by_name[str(name)] = normalized
    return merged


def migrate_machines(held: dict[str, Any]) -> dict[str, Any]:
    """Move legacy `runtimes` entries into `machines` in place and remove `runtimes`.

    Existing `machines.<driver>.<name>` entries take precedence over legacy `runtimes` entries.
    """
    legacy = held.pop(RUNTIMES, None)
    if not isinstance(held.get(MACHINES), dict):
        held[MACHINES] = {}
    target = cast("dict[str, Any]", held[MACHINES])
    if isinstance(legacy, dict):
        for driver, table in cast("dict[Any, Any]", legacy).items():
            if not isinstance(table, dict):
                continue
            driver_key = str(driver)
            if not isinstance(target.get(driver_key), dict):
                target[driver_key] = {}
            dest = cast("dict[str, Any]", target[driver_key])
            for name, entry in cast("dict[Any, Any]", table).items():
                name_key = str(name)
                if name_key not in dest and isinstance(entry, dict):
                    dest[name_key] = dict(cast("dict[Any, Any]", entry))
    return target


class Switched(NamedTuple):
    """A setting that is on or off, and which layer of the settings decided it.

    Attributes:
      on: Whether it is on.
      by: :data:`SETTINGS` where the file says `true` or `false`, :data:`DEFAULT` where it
        says neither. Text rather than a closed set: a distribution of Humanize may lay a
        layer of its own over the file and name it here instead.
    """

    on: bool
    by: str


def switched(*key: str, otherwise: bool) -> Switched:
    """A setting that is on or off, with the layer that decided it.

    Args:
      key: The key, and the keys of the tables it is in before it, outermost first.
      otherwise: What it is where the file says neither `true` nor `false`.
    """
    said = at(*key)
    if isinstance(said, bool):
        return Switched(said, SETTINGS)
    return Switched(otherwise, DEFAULT)


def switch(*key: str, otherwise: bool) -> bool:
    """A setting that is on or off: what the file says where it says `true` or `false`.

    Args:
      key: The key, and the keys of the tables it is in before it, outermost first.
      otherwise: What it is where the file says neither.
    """
    return switched(*key, otherwise=otherwise).on


def number(*key: str) -> float | None:
    """A setting that is a number, or None where the file says none."""
    said = at(*key)
    if isinstance(said, bool) or not isinstance(said, int | float):
        return None
    return float(said)


def text(*key: str) -> str:
    """A setting that is text, stripped: "" where the file says none."""
    said = at(*key)
    return said.strip() if isinstance(said, str) else ""


def source(*key: str, otherwise: str) -> str:
    """Where something is fetched from: a URL holding `://`, or a path.

    Args:
      key: As :func:`switch` takes it.
      otherwise: Where it is where the file says nothing.

    Returns:
      What the file says, `otherwise` where it says nothing, and "" -- fetching turned off --
      where it says `false` or "".
    """
    said = at(*key)
    if said is False:
        return ""
    return said.strip() if isinstance(said, str) else otherwise


def at(*key: str) -> object:
    """What the file holds under a key, nested in the tables before it; None for nothing.

    As written, for a setting whose reader gives each value its meaning itself: one that is
    not merely on or off, say, which :func:`switched` would read as unset.

    Args:
      key: The key, and the keys of the tables it is in before it, outermost first.
    """
    held: Any = read()
    for one in key:
        if not isinstance(held, dict):
            return None
        held = cast("dict[str, Any]", held).get(one)
    return cast("object", held)


def changes(
    change: Callable[[dict[str, Any]], None], *, alone: bool = False
) -> dict[str, Any]:
    """Makes one change to the file, and to nothing else in it.

    Two writers are alive at once wherever a menu writes a setting while the interface goes
    on remembering flows, and wherever two `hmz` share a home -- so nothing a writer read
    earlier is written back. The file is read again under a lock, the change is made to what
    it holds now, and that is what goes back: a part some other writer changed since is still
    there afterwards, and so is every comment somebody wrote beside a part left as it was.

    The lock is a `flock` on a file beside it, which the kernel lets go of however the
    process ends. Whole and then moved into place, as every other file Humanize writes is:
    one read while it is being written is the old one or the new one and never half of each.
    A new file is this user's alone, and one already there keeps the mode it has.

    One there that cannot be read is never written over: it is most likely somebody halfway
    through correcting it by hand, and what any writer holds of it is older than what they
    have typed since.

    Args:
      change: What to do to a reading of the file, in place. A part it sets to None is
        taken out, TOML having no null.
      alone: Whether it is not made while another writer still holds the lock once it was
        waited for; else it is made all the same.

    Returns:
      What the file holds now.

    Raises:
      OSError: If it cannot be read, or written; or, `alone`, another writer holds the lock.
      ValueError: If the change left something TOML cannot hold.
    """
    import tomlkit
    from tomlkit.exceptions import TOMLKitError

    at = where()
    with locked(at) as had:
        if alone and not had:
            raise OSError(f"{at} is being written by another program")
        kept = tomlkit.document()
        try:
            kept = tomlkit.parse(at.read_text(encoding="utf-8"))
            held = kept.unwrap()
        except FileNotFoundError:
            held = {}
        except (OSError, ValueError, TOMLKitError):
            held = None
        if held is None:
            raise OSError(f"{at} cannot be read: correct or remove it")
        fixed = _fixed(held)
        # Spelled now, whatever the change writes: an `-e` it writes is spelled as one is now.
        held[SPELLED] = SPELLING
        change(held)
        held = _tomlable(held)
        _onto(kept, held)
        atomic.writes(at, tomlkit.dumps(kept))
    for one in fixed:
        _log.info("%s in %s", one, at)
    return held


def _fixed(held: dict[str, Any]) -> list[str]:
    """Fixes, in place, what one reading of the file has one fix for, as reads and writes do.

    The table of an added CLI with a key one typo away from one of :data:`CLI_KEYS`, such as
    `host`, or a `hosts` or `state` written as one string, which becomes a list; a command is
    never fixed, and an entry whose command is not a non-empty list is left to be refused
    where it is read. And every `-e` a workspace kept before the file said how it spells one,
    with :data:`SPELLED` not :data:`hmz.model.machines.SPELLING`: respelled against the
    runtimes this same reading holds. A write marks what it writes (:func:`changes`).

    Args:
      held: The reading.

    Returns:
      What was fixed of the CLIs added, a line each, said where a write writes it.
    """
    clis = held.get(CLIS)
    fixed = _mended(cast("dict[str, object]", clis)) if isinstance(clis, dict) else []
    if held.get(SPELLED) != SPELLING:
        table_machines = held.get(MACHINES)
        table_runtimes = held.get(RUNTIMES)
        tables = [
            cast("dict[str, object]", one)
            for one in (table_machines, table_runtimes)
            if isinstance(one, dict)
        ]

        def saved(driver: str, name: str) -> bool:
            called = named(name)
            return any(
                isinstance(kept := table.get(driver), dict) and called in kept
                for table in tables
            )

        for place in _mappings(held.get("workspaces")):
            for flow in _mappings(place.get("flows")):
                envs = flow.get("envs")
                kept = cast("dict[str, object]", envs) if isinstance(envs, dict) else {}
                for role, spec in kept.items():
                    if isinstance(spec, str):
                        kept[role] = respelled(spec, saved)
    return fixed


def _mended(entries: dict[str, object]) -> list[str]:
    """Fixes, in place, what a hand-written added CLI has one obvious fix for.

    A key one typo away from one of :data:`CLI_KEYS`, such as `host`, and a `hosts` or `state`
    written as one string rather than a list of them. A command is never mended.

    Args:
      entries: The added CLIs, as the file holds them.

    Returns:
      What was fixed, one line each; nothing where nothing was.
    """
    fixed: list[str] = []
    for name, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        said = cast("dict[object, object]", entry)
        for key in [one for one in said if one not in CLI_KEYS]:
            close = difflib.get_close_matches(str(key), CLI_KEYS, n=1, cutoff=0.6)
            if close and close[0] not in said:
                said[close[0]] = said.pop(key)
                fixed.append(f"{CLIS}.{name}: {key!r} renamed to {close[0]!r}")
        for key in ("hosts", "state"):
            one = said.get(key)
            if isinstance(one, str):
                said[key] = [one]
                fixed.append(f"{CLIS}.{name}.{key}: {one!r} made a list")
    return fixed


def _mappings(said: object) -> list[dict[str, Any]]:
    """The tables among a table's values, as a reading of the file holds them."""
    held = cast("dict[str, object]", said) if isinstance(said, dict) else {}
    return [
        cast("dict[str, Any]", one) for one in held.values() if isinstance(one, dict)
    ]


def from_yaml(said: str) -> str:
    """Convert a legacy settings document to TOML for an explicitly approved migration."""
    import tomlkit
    import yaml
    from tomlkit.exceptions import TOMLKitError

    try:
        held: object = yaml.safe_load(said)
    except (yaml.YAMLError, RecursionError):
        raise ValueError("invalid YAML settings") from None
    if held is None:
        held = {}
    if not isinstance(held, dict):
        raise ValueError("YAML settings must be a mapping")  # noqa: TRY004 -- invalid document
    try:
        written = cast("dict[str, Any]", _tomlable(held))
        # In the format a write writes, fixed as TOML holds it -- every key a string, as the
        # runtimes are named -- and marked.
        _fixed(written)
        written[SPELLED] = SPELLING
        return tomlkit.dumps(written)
    except (TOMLKitError, TypeError, ValueError, RecursionError) as why:
        raise ValueError("YAML settings cannot be represented in TOML") from why


def _tomlable(held: Any) -> Any:
    """`held` with every None taken out and every key a string, as TOML can hold it."""
    if isinstance(held, dict):
        return {
            # YAML 1.1 read a plain `on` key, a graph's among them, as true.
            (_KEYS[key] if isinstance(key, bool) else str(key)): _tomlable(value)
            for key, value in cast("dict[Any, Any]", held).items()
            if value is not None
        }
    if isinstance(held, (list, tuple)):
        return [_tomlable(one) for one in cast("list[Any]", held) if one is not None]
    return held


def _onto(kept: MutableMapping[str, Any], held: dict[str, Any]) -> None:
    """Makes what `kept` holds `held`, leaving every part that is already so as it was.

    A part left as it was keeps the comments and the layout somebody gave it by hand.
    """
    for gone in [key for key in kept if key not in held]:
        del kept[gone]
    for key, value in held.items():
        was = kept.get(key)
        if isinstance(value, dict) and isinstance(was, dict):
            _onto(cast("MutableMapping[str, Any]", was), cast("dict[str, Any]", value))
        elif key not in kept or not _same(cast("object", was), cast("object", value)):
            kept[key] = value
    if list(kept) != list(held):
        # In the order the change left them, as a part renamed in place is.
        moved = [(key, kept[key]) for key in held]
        for key, _ in moved:
            del kept[key]
        for key, one in moved:
            kept[key] = one


def _same(was: object, value: object) -> bool:
    """Whether two values are one, telling `1` from `true` and `1` from `1.0` as TOML does."""
    # What tomlkit holds, as the plain value it is.
    plain = cast("object", getattr(was, "unwrap", lambda: was)())
    if isinstance(plain, dict) and isinstance(value, dict):
        mine, theirs = cast("dict[str, Any]", plain), cast("dict[str, Any]", value)
        return mine.keys() == theirs.keys() and all(
            _same(mine[k], theirs[k]) for k in theirs
        )
    if isinstance(plain, list) and isinstance(value, list):
        mine, theirs = cast("list[Any]", plain), cast("list[Any]", value)
        return len(mine) == len(theirs) and all(map(_same, mine, theirs))
    return type(cast("object", plain)) is type(value) and plain == value


@contextlib.contextmanager
def locked(at: Path) -> Generator[bool]:
    """Holds the lock every writer of the file takes, for as long as the block runs.

    Where it cannot be had the block runs anyway, which is a write that might meet another
    rather than one that never happens: a home that cannot be written, a lock file somebody
    else made that this cannot open, a filesystem that has no `flock`, or a writer that has
    held it for longer than anybody at an interface should wait -- one stopped with ctrl-z
    halfway through a write is holding it for as long as it is stopped.

    Yields:
      False where another writer still holds it, and True otherwise: it is had, or there is
      none to be had here.
    """
    import fcntl

    try:
        at.parent.mkdir(parents=True, exist_ok=True)
        # Read-only, which `flock` needs no more than, so that one another user made is still
        # one this can take.
        fd = os.open(
            at.with_name(f".{at.name}.lock"),
            os.O_CREAT | os.O_RDONLY | os.O_CLOEXEC,
            0o600,
        )
    except OSError:
        yield True
        return
    try:
        waited = time.monotonic() + _PATIENCE
        alone = True
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() < waited:
                    time.sleep(0.01)
                    continue
                alone = False
            except OSError:
                pass
            break
        yield alone
    finally:
        os.close(fd)  # which lets go of the lock too
