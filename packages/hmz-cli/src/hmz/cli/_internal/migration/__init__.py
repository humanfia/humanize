"""The plan and receipt for copying data from earlier Humanize releases."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import stat
import sys
import time
import tomllib
import uuid
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel, ConfigDict, Field

from hmz.cli._internal import where
from hmz.cli._internal.places import former_homes
from hmz.sdk.frontend import directories, write_whole

from .files import children, closed, directory, inspect_tree, lines, names, remove

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

__all__ = [
    "RETRY",
    "Record",
    "earlier_workspace",
    "migrate",
    "notice",
    "refuse_awaited",
]

RETRY = "Run `hmz migrate` to continue later."
_STILL = "the settings of {!r} are still to be put in place"
_RECORD = "migration.json"
_LOCK = ".migration.lock"
_SETTINGS = "settings.yaml"
#: How long a start that nobody asked to migrate waits for another that looks for earlier homes too.
_PATIENCE = 1.0
_HOME_DATA = frozenset({"providers", "flowverses", "flows", "identity", "ai"})
_HOME_STATE = frozenset({"history.jsonl", "web-port"})
_HOME_RUNS = frozenset({"epics", "chats"})
_HOME_ENVS = "envs"
_HOME_SIGNATURES = (
    (_HOME_DATA - {"flows"})
    | _HOME_STATE
    | _HOME_RUNS
    | {"local", "server.json", _SETTINGS, _HOME_ENVS}
)
_DESKTOP_WAS = "ai.humanfia.humanize"
_DESKTOP_NOW = "ai.humanfia.hmz"


class SettingsAwaitedError(OSError):
    """Earlier settings are still to be put in place, which current ones would prevent for good."""


class SettingsHeldError(SettingsAwaitedError):
    """Another program has held the settings for longer than a writer of them waits."""


class Phase(StrEnum):
    """The migration's durable checkpoints."""

    PENDING = "pending"
    DECLINED = "declined"
    COPYING = "copying"
    COPIED = "copied"
    CLEANED = "cleaned"


class Action(StrEnum):
    """The operation the plan assigns to a source."""

    COPY = "copy"
    SETTINGS = "settings"
    RUN = "run"
    CHAT = "chat"
    CLEAN = "clean"
    KEEP = "keep"


class Cleanup(StrEnum):
    """What is known about removal of an original."""

    REMOVING = "removing"
    REMOVED = "removed"


class Reason(StrEnum):
    """Why a path is retained or eligible for cleanup."""

    LINK = "link"
    OVERLAP = "overlap"
    WORKSPACE = "workspace"
    ENVIRONMENT = "environment"
    UNKNOWN = "unknown"
    DESKTOP = "desktop"
    SHADOWS = "shadows"
    LOCK = "lock"
    SERVICE = "service"
    UNIT_LINK = "unit_link"
    CURRENT_SERVICE = "current_service"
    UNSUPPORTED = "unsupported"
    UNREADABLE = "unreadable"
    BAD_SETTINGS = "bad_settings"
    TARGET = "target"
    EXISTS = "exists"
    COPY_FAILED = "copy_failed"
    SOURCE_CHANGED = "source_changed"
    PARTLY_REMOVED = "partly_removed"
    COPY_MISSING = "copy_missing"
    CLEANUP_FAILED = "cleanup_failed"


_ACTION_TEXT = {
    Action.COPY: "copy",
    Action.SETTINGS: "convert settings",
    Action.RUN: "copy runs",
    Action.CHAT: "copy chats",
    Action.CLEAN: "cleanup only",
    Action.KEEP: "leave in place",
}
_REASON_TEXT = {
    Reason.LINK: "earlier home is a link",
    Reason.OVERLAP: "earlier home overlaps current storage",
    Reason.WORKSPACE: "working files may still be in use",
    Reason.ENVIRONMENT: "worktrees and machine-specific environments",
    Reason.UNKNOWN: "unrecognized entry",
    Reason.DESKTOP: "desktop log or web-view data",
    Reason.SHADOWS: "new turns build their own mirror registry",
    Reason.LOCK: "obsolete migration or settings lock",
    Reason.SERVICE: "stop the earlier systemd service before cleanup",
    Reason.UNIT_LINK: "earlier service activation link",
    Reason.CURRENT_SERVICE: "the systemd user manager now uses this service",
    Reason.UNSUPPORTED: "source is a link, special file, or unsupported record",
    Reason.UNREADABLE: "source could not be read",
    Reason.BAD_SETTINGS: "settings could not be converted",
    Reason.TARGET: "destination could not be used",
    Reason.EXISTS: "destination already exists or is claimed",
    Reason.COPY_FAILED: "copy could not be verified",
    Reason.SOURCE_CHANGED: "source changed since it was verified",
    Reason.PARTLY_REMOVED: "original partly removed. Delete the remainder by hand",
    Reason.COPY_MISSING: "its verified copy is not all there any more, or cannot be read",
    Reason.CLEANUP_FAILED: "source could not be removed",
}


class Item(BaseModel):
    """One source, its destination where relevant, and its copy evidence."""

    model_config = ConfigDict(extra="forbid")
    source: Path
    action: Action
    target: Path | None = None
    reason: Reason | None = None
    prune: Path | None = None
    size: int = 0
    files: int = 0
    omitted: int = 0
    fingerprint: str = ""
    inode: int | None = None
    cleanup: Cleanup | None = None


class Record(BaseModel):
    """One receipt shared by processes using this state directory."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(default=1, ge=1, le=1)
    phase: Phase = Phase.PENDING
    found: bool = False
    checked_homes: tuple[Path, ...] = ()
    transaction: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    items: list[Item] = Field(default_factory=list[Item])


def _record(at: Path) -> Record | None:
    try:
        fd = os.open(at / _RECORD, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as reading:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(f"{at / _RECORD} is not a regular file")
            return Record.model_validate(json.load(reading))
    except FileNotFoundError:
        return None
    except ValueError as why:
        raise OSError(f"cannot read the migration record {at / _RECORD}") from why


def _save(at: Path, record: Record) -> None:
    saved = record.model_dump(exclude_defaults=True)
    saved.update(version=record.version, phase=record.phase)
    text = json.dumps(saved, default=os.fspath)
    write_whole(at / _RECORD, text + "\n", mode=0o600)
    with directory(at) as fd:
        os.fsync(fd)


@contextlib.contextmanager
def _locked(at: Path, *, patience: float = 0) -> Generator[Record | None]:
    _mkdir(at)
    with directory(at) as fd:
        lock = os.open(
            _LOCK,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
            dir_fd=fd,
        )
        try:
            found = os.fstat(lock)
            if (
                not stat.S_ISREG(found.st_mode)
                or found.st_uid != os.getuid()
                or found.st_nlink != 1
            ):
                raise PermissionError(f"unsafe migration lock: {at / _LOCK}")
            _take(lock, patience)
            # Whoever writes the record holds the lock, so that these are of one that was killed.
            for name in names(fd):
                if name.startswith(f".{_RECORD}.") and name.endswith(".new"):
                    os.unlink(name, dir_fd=fd)
            yield _record(at)
        finally:
            os.close(lock)


def _take(lock: int, patience: float) -> None:
    until = time.monotonic() + patience
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() >= until:
                raise
            time.sleep(0.05)
        else:
            return


def _mkdir(at: Path) -> None:
    """Make private parents without stepping through an existing link."""
    try:
        with directory(at):
            return
    except FileNotFoundError:
        _mkdir(at.parent)
    with directory(at.parent) as fd, contextlib.suppress(FileExistsError):
        os.mkdir(at.name, 0o700, dir_fd=fd)
        os.fsync(fd)
    with directory(at):
        pass


def _placed(at: Path) -> Path:
    """A path without the links on the way to it. One it is itself stays, but for `..`."""
    return at.resolve() if at.name == ".." else at.parent.resolve() / at.name


def _homes() -> tuple[Path, ...]:
    return tuple(dict.fromkeys(_placed(one) for one in former_homes()))


def _unit_items() -> Iterator[Item]:
    unit = where.earlier_unit()
    if unit is None:
        return
    if unit.is_symlink() or not unit.is_file():
        yield Item(source=unit, action=Action.KEEP, reason=Reason.UNSUPPORTED)
        return
    enabled = unit.parent / "default.target.wants" / unit.name
    if (
        not enabled.parent.is_symlink()
        and enabled.is_symlink()
        and enabled.resolve() == unit
    ):
        yield Item(source=enabled, action=Action.CLEAN, reason=Reason.UNIT_LINK)
    yield Item(source=unit, action=Action.CLEAN, reason=Reason.SERVICE)


def _desk_items(home: Path) -> Iterator[Item]:
    if sys.platform == "darwin":
        support = home / "Library/Application Support"
        yield Item(
            source=support / _DESKTOP_WAS,
            target=support / _DESKTOP_NOW,
            action=Action.COPY,
        )
        for name in ("Logs", "WebKit", "Caches"):
            yield Item(
                source=home / "Library" / name / _DESKTOP_WAS,
                action=Action.KEEP,
                reason=Reason.DESKTOP,
            )


def _read_run(run: int, *, chats: bool) -> tuple[Action, Path | None]:
    from .records import CHAT, CHATTED, JOURNAL, began_record, kind_of

    primary = CHATTED if chats else JOURNAL
    try:
        with lines(primary, parent=run, errors="replace") as journal:
            began = began_record(journal)
    except FileNotFoundError:
        if chats:
            return Action.KEEP, None
        with lines(CHATTED, parent=run, errors="replace") as journal:
            began = began_record(journal)
            chats = True
    other = JOURNAL if chats else CHATTED
    with contextlib.suppress(FileNotFoundError):
        os.stat(other, dir_fd=run, follow_symlinks=False)
        return Action.KEEP, None
    if began is None:
        return Action.KEEP, None
    working = Path(str(began.get("workspace") or ""))
    return (
        Action.CHAT if chats or kind_of(began) == CHAT else Action.RUN,
        working if working.is_absolute() else None,
    )


def _histories(
    root: Path, stored: Path, *, prune: Path | None = None, current: bool = False
) -> Iterator[Item]:
    with (
        contextlib.suppress(FileNotFoundError, NotADirectoryError),
        directory(root) as source,
    ):
        for workspace in names(source):
            with (
                contextlib.suppress(OSError),
                directory(workspace, parent=source) as group,
            ):
                for name in names(group):
                    if name.startswith("."):
                        continue
                    one = root / workspace / name
                    try:
                        with directory(name, parent=group) as run:
                            action, working = _read_run(run, chats=root.name == "chats")
                    except OSError:
                        if prune is not None:
                            yield Item(
                                source=one, action=Action.KEEP, reason=Reason.UNREADABLE
                            )
                        continue
                    if (
                        working is not None
                        and where.earlier_folderless(working)
                        and working.is_dir()
                    ):
                        yield Item(
                            source=working, action=Action.KEEP, reason=Reason.WORKSPACE
                        )
                    if current and (action is not Action.CHAT or root.name == "chats"):
                        continue
                    if action is Action.KEEP:
                        yield Item(
                            source=one, action=Action.KEEP, reason=Reason.UNSUPPORTED
                        )
                        continue
                    into = stored / ("chats" if action is Action.CHAT else "epics")
                    yield Item(
                        source=one,
                        target=into / workspace / name,
                        action=action,
                        prune=prune,
                    )


def earlier_workspace(at: Path) -> bool:
    """Whether a workspace's project directory is also an earlier Humanize home."""
    *configured, default = former_homes()
    target = at.resolve()
    if any(target == old.resolve() for old in configured):
        return True
    if target != default.resolve():
        return False
    with contextlib.suppress(OSError):
        return default.is_symlink() or bool(
            _HOME_SIGNATURES.intersection(
                children(default.parent.resolve() / default.name)
            )
        )
    return False


def _overlaps(first: Path, second: Path) -> bool:
    return first.is_relative_to(second) or second.is_relative_to(first)


def _home_items(
    old: Path,
    default: Path,
    configured: Path,
    stored: Path,
    kept: Path,
    current: tuple[Path, ...],
) -> Iterator[Item]:
    if old.is_symlink():
        yield Item(source=old, action=Action.KEEP, reason=Reason.LINK)
        return
    if any(_overlaps(old, now) for now in current):
        yield Item(source=old, action=Action.KEEP, reason=Reason.OVERLAP)
        return
    try:
        names_here = children(old)
    except OSError:
        yield Item(source=old, action=Action.KEEP, reason=Reason.UNREADABLE)
        return
    if old == default and not _HOME_SIGNATURES.intersection(names_here):
        return
    for name in names_here:
        source = old / name
        if name in _HOME_RUNS:
            try:
                histories = list(_histories(source, stored, prune=old))
            except OSError:
                histories = []
            if histories:
                yield from histories
            else:
                yield Item(source=source, action=Action.KEEP, reason=Reason.UNSUPPORTED)
        elif name == _SETTINGS:
            yield Item(
                source=source,
                target=configured / "settings.toml",
                action=Action.SETTINGS,
                prune=old,
            )
        elif name == "flows" and ".moved" in names_here and old == default:
            yield Item(source=source, action=Action.KEEP, reason=Reason.WORKSPACE)
        elif name in _HOME_DATA or name in _HOME_STATE:
            into = stored if name in _HOME_DATA else kept
            yield Item(source=source, target=into / name, action=Action.COPY, prune=old)
        elif name in (".settings.yaml.lock", ".moved"):
            yield Item(
                source=source, action=Action.CLEAN, reason=Reason.LOCK, prune=old
            )
        else:
            reason = Reason.ENVIRONMENT if name == _HOME_ENVS else Reason.UNKNOWN
            yield Item(source=source, action=Action.KEEP, reason=reason)


def _legacy_present(path: Path) -> bool:
    """Ignore empty mount points reserved by a fence. Keep links and unreadable sources."""
    if not os.path.lexists(path):
        return False
    with (
        contextlib.suppress(OSError),
        directory(_placed(path)) as fd,
        os.scandir(fd) as entries,
    ):
        return next(entries, None) is not None
    return True


def _candidates() -> Iterator[Item]:
    home = Path.home().resolve()
    current = tuple(one.resolve() for one in directories()[:4])
    configured, stored, kept, _ = current
    yield Item(
        source=configured / _SETTINGS,
        target=configured / "settings.toml",
        action=Action.SETTINGS,
    )
    for old in _homes():
        if _legacy_present(old):
            yield from _home_items(
                old, home / ".hmz", configured, stored, kept, current
            )
    former_cache = (home / ".cache").resolve() / "humanize"
    if former_cache.is_symlink():
        yield Item(source=former_cache, action=Action.KEEP, reason=Reason.LINK)
    elif any(_overlaps(former_cache, now) for now in current):
        yield Item(source=former_cache, action=Action.KEEP, reason=Reason.OVERLAP)
    else:
        if _legacy_present(former_cache / "litellm"):
            yield Item(
                source=former_cache / "litellm",
                target=kept / "litellm",
                action=Action.COPY,
                prune=former_cache,
            )
        if _legacy_present(former_cache / "shadows"):
            yield Item(
                source=former_cache / "shadows",
                action=Action.CLEAN,
                reason=Reason.SHADOWS,
                prune=former_cache,
            )
    yield from _desk_items(home)
    yield from _unit_items()
    for one in where.legacy_folderless():
        yield Item(source=one, action=Action.KEEP, reason=Reason.WORKSPACE)
    for group in ("epics", "chats"):
        with contextlib.suppress(OSError):
            yield from _histories(stored / group, stored, current=True)


def _skip(one: Item, reason: Reason) -> None:
    one.action, one.reason = Action.KEEP, reason


def _settings(source: Path) -> str:
    from hmz.sdk.frontend import settings_from_yaml

    with lines(source) as reading:
        return settings_from_yaml("".join(reading))


def _target_reason(one: Item, claimed: set[Path]) -> Reason | None:
    if (into := one.target) is None:
        return None
    if into in claimed or os.path.lexists(into):
        return Reason.EXISTS
    if into.parent.resolve() != into.parent or _overlaps(one.source.resolve(), into):
        return Reason.OVERLAP
    parent = next(path for path in into.parents if os.path.lexists(path))
    if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        return Reason.TARGET
    return None


def _plan() -> Iterator[Item]:
    seen: set[Path] = set()
    claimed: set[Path] = set()
    for one in _candidates():
        if one.source in seen or not os.path.lexists(one.source):
            continue
        seen.add(one.source)
        if one.action is Action.KEEP:
            yield one
            continue
        try:
            mode = one.source.lstat().st_mode
            if one.target is not None and not (
                stat.S_ISREG(mode) or stat.S_ISDIR(mode)
            ):
                _skip(one, Reason.UNSUPPORTED)
            elif reason := _target_reason(one, claimed):
                _skip(one, reason)
            else:
                if one.action is Action.SETTINGS:
                    _settings(one.source)
                one.size, one.files, one.omitted, _ = inspect_tree(one.source)
                if one.target is not None:
                    claimed.add(one.target)
        except ValueError:
            _skip(one, Reason.BAD_SETTINGS)
        except (OSError, RecursionError):
            _skip(one, Reason.UNREADABLE)
        yield one


def _stage(one: Item, transaction: str) -> Path:
    if one.target is None:
        raise ValueError(f"migration has no destination for {one.source}")
    return one.target.parent / f".hmz-migrate-{transaction}" / one.target.name


def _transform(action: Action, image: Path, retained: tuple[Path, ...]) -> None:
    if action is Action.SETTINGS:
        write_whole(image, _settings(image), mode=0o600)
    elif action in (Action.CHAT, Action.RUN):
        from .records import (
            CHATTED,
            JOURNAL,
            MIGRATED,
            appended,
            began_record,
            synced,
        )

        main = image / JOURNAL
        if action is Action.CHAT:
            if not (image / CHATTED).exists():
                with directory(image) as fd:
                    mode = stat.S_IMODE(os.fstat(fd).st_mode)
                    os.fchmod(fd, mode | stat.S_IRWXU)
                    try:
                        os.rename(JOURNAL, CHATTED, src_dir_fd=fd, dst_dir_fd=fd)
                    finally:
                        os.fchmod(fd, mode)
            main = image / CHATTED
        history = action is Action.RUN
        if action is Action.CHAT:
            with lines(main, errors="replace") as journal:
                began = began_record(journal) or {}
            working = Path(
                os.path.normpath(
                    str(began.get("workdir") or began.get("workspace") or "")
                )
            )
            history = working.is_absolute() and (
                any(working.is_relative_to(root) for root in retained)
                or any(
                    where.earlier_folderless(path)
                    for path in (working, *working.parents)
                )
            )
        if history:
            mode = stat.S_IMODE(main.stat().st_mode)
            if not mode & stat.S_IWUSR:
                main.chmod(mode | stat.S_IWUSR)
            try:
                appended(main, {"event": MIGRATED})
            finally:
                if not mode & stat.S_IWUSR:
                    main.chmod(mode)
            synced(main)
        with directory(image) as fd:
            os.fsync(fd)


def _discard(at: Path) -> None:
    """Deletes what the migration staged, a directory that nobody may write in included."""
    with contextlib.suppress(OSError), directory(at.parent) as holding:
        if at.is_symlink() or not at.is_dir():
            at.unlink(missing_ok=True)
            return
        with contextlib.suppress(OSError):
            for *_, fd in os.fwalk(at.name, dir_fd=holding):
                os.fchmod(fd, 0o700)
        shutil.rmtree(at.name, dir_fd=holding)


def _prepare(at: Path, record: Record, say: Callable[[str], None]) -> None:
    retained = tuple(home / _HOME_ENVS for home in _homes())
    for one in record.items:
        if one.action is Action.KEEP or one.fingerprint:
            continue
        stage = None
        try:
            if one.action is Action.CLEAN:
                one.fingerprint = inspect_tree(one.source, verify=True).fingerprint
                continue
            stage = _stage(one, record.transaction)
            _mkdir(stage.parent)
            proof = inspect_tree(one.source, copy=stage)
            _transform(one.action, stage, retained)
            one.inode = stage.lstat().st_ino
            with directory(stage.parent) as fd:
                os.fsync(fd)
            one.fingerprint = proof.fingerprint
            one.omitted = proof.omitted
        except (OSError, ValueError, RecursionError) as why:
            if stage is not None:
                _discard(stage)
            _skip(one, Reason.COPY_FAILED)
            say(f"Keeping {str(one.source)!r}. {why}")
    _save(at, record)


def _publish_settings(one: Item, stage: Path, into: Path) -> None:
    """Puts converted settings in place under the lock that every writer of them holds.

    One that read "no file" before renames its own over what is there by then. The lock of the
    migration is always the first of the two: no writer of the settings takes that one.

    Raises:
      SettingsHeldError: Where one goes on holding it, which may be about to do that yet: the
        original could be deleted by then, and what was converted would be nowhere.
    """
    from hmz.sdk.frontend import settings_locked as locked

    with locked(into) as had:
        # None where there is no lock to be had here, which stops no other writer either.
        if had is False:
            raise SettingsHeldError(f"another program is still writing {str(into)!r}")
        _publish_one(one, stage, into)


def _mode(one: Item, copied: os.stat_result) -> int:
    """What a directory copied is to have, which its copy may lack where a move was cut short."""
    with contextlib.suppress(OSError):
        original = one.source.lstat().st_mode
        # Something else may stand there by now, a link to where it was moved among it.
        if stat.S_ISDIR(original):
            return stat.S_IMODE(original)
    return stat.S_IMODE(copied.st_mode)


def _publish_one(one: Item, stage: Path, into: Path) -> None:
    with directory(into.parent) as parent:
        try:
            existing = os.stat(into.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            # A crash after publication may have left the verified inode in place.
            if existing.st_ino != one.inode:
                raise FileExistsError(into)
            if stat.S_ISDIR(existing.st_mode):
                with directory(into.name, parent=parent) as moved:
                    os.fchmod(moved, _mode(one, existing))
        else:
            with directory(stage.parent) as holding:
                ready = os.stat(stage.name, dir_fd=holding, follow_symlinks=False)
                if ready.st_ino != one.inode:
                    raise OSError(f"the staged copy at {stage} changed")
                if stat.S_ISDIR(ready.st_mode):
                    # A directory that nobody may write in cannot be moved to another.
                    with directory(stage.name, parent=holding) as moved:
                        os.fchmod(moved, stat.S_IMODE(ready.st_mode) | stat.S_IRWXU)
                        # NFS supports ordinary rename and refuses replacement of a nonempty
                        # directory. The migration lock serializes the check and other
                        # migrations.
                        os.rename(
                            stage.name, into.name, src_dir_fd=holding, dst_dir_fd=parent
                        )
                        os.fchmod(moved, _mode(one, ready))
                else:
                    os.link(
                        stage.name,
                        into.name,
                        src_dir_fd=holding,
                        dst_dir_fd=parent,
                        follow_symlinks=False,
                    )
                os.fsync(holding)
        os.fsync(parent)


def _publish(at: Path, record: Record, say: Callable[[str], None]) -> None:
    for one in record.items:
        into = one.target
        if into is None or one.action is Action.KEEP:
            continue
        stage = _stage(one, record.transaction)
        try:
            if one.action is Action.SETTINGS:
                _publish_settings(one, stage, into)
            else:
                _publish_one(one, stage, into)
        except SettingsHeldError:
            raise
        except FileExistsError:
            _skip(one, Reason.EXISTS)
            say(f"Keeping {str(one.source)!r}. {str(into)!r} already exists.")
        except OSError as why:
            _skip(one, Reason.TARGET)
            say(f"Keeping {str(one.source)!r}. {why}")
        _discard(stage)
        one.inode = None
    # Halves of files too, which a migration that was killed left under names of their own.
    for holding in {
        _stage(one, record.transaction).parent
        for one in record.items
        if one.target is not None
    }:
        _discard(holding)
    record.phase = Phase.COPIED
    _save(at, record)


def _prune(one: Item) -> None:
    parent = one.source.parent
    while one.prune is not None and parent.is_relative_to(one.prune):
        try:
            with directory(parent.parent) as fd:
                os.rmdir(parent.name, dir_fd=fd)
                os.fsync(fd)
        except FileNotFoundError:
            # It went before an earlier cleanup was interrupted.
            pass
        except OSError:
            break
        parent = parent.parent


def _is_copied(one: Item, told: list[str]) -> bool:
    """Whether what was copied is still at its destination.

    It may have changed since. Settings of which nothing is left there are another file's, and
    those that lack more than the user was told of (`told`) were changed while they were asked.
    """
    if one.target is None:
        return True
    if not one.target.exists() or one.target.resolve().is_relative_to(
        one.source.resolve()
    ):
        return False
    if one.action is not Action.SETTINGS:
        return True
    lost = _lost(one)
    return lost is not None and set(lost) <= {*told}


def _lost(one: Item) -> list[str] | None:
    """The converted settings that are at their destination no more, each by its name.

    None where nothing of them is left there, or what is there cannot be read as settings.
    """
    if one.target is None:
        return None
    try:
        held, wanted = (
            tomllib.loads(text)
            for text in (one.target.read_text(encoding="utf-8"), _settings(one.source))
        )
    except (OSError, TypeError, ValueError):
        return None
    for settings in (held, wanted):
        # A write leaves the machines under one name, and marks how the file is spelled.
        _under_machines(settings)
        settings.pop("spelling", None)
    had = [*_paths(wanted)]
    there = {path[:end] for path in _paths(held) for end in range(1, len(path) + 1)}
    lost = [path for path in had if path not in there]
    if had and len(lost) == len(had):
        return None
    names = (
        next(path[:end] for end in range(1, len(path) + 1) if path[:end] not in there)
        for path in lost
    )
    return [*dict.fromkeys(".".join(name) for name in names)]


def _under_machines(settings: dict[str, Any]) -> None:
    """Moves each machine that settings name under `runtimes` to `machines`, unless it is there."""
    legacy = settings.pop("runtimes", None)
    if not isinstance(settings.get("machines"), dict):
        settings["machines"] = {}
    machines = cast("dict[str, Any]", settings["machines"])
    for driver, table in _tables(legacy):
        if not isinstance(machines.get(driver), dict):
            machines[driver] = {}
        for name, entry in _tables(table):
            machines[driver].setdefault(name, entry)


def _tables(value: object) -> list[tuple[str, dict[str, Any]]]:
    """The tables that a table holds, each by its key."""
    held = cast("dict[str, object]", value) if isinstance(value, dict) else {}
    return [
        (key, cast("dict[str, Any]", one))
        for key, one in held.items()
        if isinstance(one, dict)
    ]


def _paths(settings: dict[str, Any]) -> Iterator[tuple[str, ...]]:
    """Each setting by the keys to it, one of a list of tables by its name.

    A table that holds nothing is none.
    """
    for key, value in settings.items():
        if isinstance(value, dict):
            for path in _paths(cast("dict[str, Any]", value)):
                yield key, *path
        elif names := _names(value):
            for name in names:
                yield key, name
        else:
            yield (key,)


def _names(value: object) -> list[str]:
    """The names of a list of tables that have one each, as the saved daemons are kept."""
    if not isinstance(value, list):
        return []
    entries = cast("list[object]", value)
    names = [
        cast("dict[str, object]", one).get("name")
        for one in entries
        if isinstance(one, dict)
    ]
    said = [name for name in names if isinstance(name, str)]
    return said if len(said) == len(entries) else []


def _is_whole(one: Item) -> bool:
    """Whether an original is still what was verified."""
    with contextlib.suppress(OSError, RecursionError):
        return inspect_tree(one.source, verify=True).fingerprint == one.fingerprint
    return False


def _undeleted(one: Item) -> Reason:
    """Why an original stays whose deletion failed: some of it may be gone."""
    if one.cleanup is Cleanup.REMOVING and not _is_whole(one):
        return Reason.PARTLY_REMOVED
    return Reason.CLEANUP_FAILED


def _undeletable(one: Item) -> Reason:
    """Why an original stays that cannot be deleted: it may hold what no copy does."""
    if not _is_copied(one, _lost(one) or []):
        return Reason.COPY_MISSING
    if not _is_whole(one) and one.cleanup is not Cleanup.REMOVING:
        return Reason.SOURCE_CHANGED
    return _undeleted(one)


def _cleanup(
    at: Path, record: Record, ask: Callable[[str], bool], say: Callable[[str], None]
) -> None:
    pending: list[Item] = []
    shut: list[tuple[Item, Path]] = []
    told: dict[Path, list[str]] = {}
    service = {Reason.SERVICE, Reason.UNIT_LINK}
    for one in record.items:
        if (
            one.cleanup is Cleanup.REMOVED
            or one.action is Action.KEEP
            or (one.action is not Action.CLEAN and one.omitted)
        ):
            continue
        if os.path.lexists(one.source):
            within = closed(one.source) if one.reason not in service else None
            if within is None:
                pending.append(one)
            elif (reason := _undeletable(one)) is Reason.CLEANUP_FAILED:
                # It stays as it is recorded: a later cleanup may find that it can be deleted.
                shut.append((one, within))
            else:
                _skip(one, reason)
                one.cleanup = None
                say(f"Kept {str(one.source)!r}. {_REASON_TEXT[reason]}.")
        else:
            if one.cleanup is Cleanup.REMOVING:
                _prune(one)
            one.cleanup = Cleanup.REMOVED
    if pending:
        say("Verified copies are in place. The following earlier paths can be removed:")
        _show(pending, say)
    for one in (*pending, *(one for one, _ in shut)):
        if one.action is Action.SETTINGS and (lost := _lost(one)):
            told[one.source] = lost
            say(
                f"{str(one.target)!r} no longer has some of the settings of "
                f"{str(one.source)!r}, which cleanup deletes for good: {', '.join(lost)}."
            )
    if pending:
        say("Cleanup also removes earlier directories that these deletions empty.")
    if pending or shut:
        say(
            "Stop the earlier release on every machine sharing these paths first. "
            "Cleanup removes its data from those machines and prevents rolling back."
        )
    for one, within in shut:
        again = (
            ""
            if within.is_relative_to(one.source)
            else ", or make that directory writable and run `hmz migrate` again"
        )
        say(
            f"Kept {str(one.source)!r}. It cannot be deleted, as nobody may write in "
            f"{str(within)!r}. Delete it by hand{again}."
        )
    if pending and not ask("Delete these earlier paths? [y/N] "):
        say("Earlier paths kept. Run `hmz migrate` later to clean up.")
        return
    earlier_units: set[Path] = (
        {one.source for one in _unit_items()}
        if any(one.reason in service for one in pending)
        else set()
    )
    for one in pending:

        def removing(one: Item = one) -> None:
            if one.cleanup is not Cleanup.REMOVING:
                one.cleanup = Cleanup.REMOVING
                _save(at, record)

        try:
            if one.reason in service and one.source not in earlier_units:
                _skip(one, Reason.CURRENT_SERVICE)
            elif not _is_copied(one, told.get(one.source, [])):
                _skip(one, Reason.COPY_MISSING)
            elif remove(one.source, one.fingerprint, before_delete=removing):
                one.cleanup = Cleanup.REMOVED
                _prune(one)
            else:
                reason = (
                    Reason.PARTLY_REMOVED
                    if one.cleanup is Cleanup.REMOVING
                    else Reason.SOURCE_CHANGED
                )
                _skip(one, reason)
        except (OSError, RecursionError):
            _skip(one, _undeleted(one))
        if one.reason is not None and one.action is Action.KEEP:
            one.cleanup = None
            say(f"Kept {str(one.source)!r}. {_REASON_TEXT[one.reason]}.")
    if not shut:
        record.phase = Phase.CLEANED
    _save(at, record)
    if pending or not shut:
        done = "" if shut else "Migration complete. "
        say(f"{done}Cleanup finished for the eligible paths.")


def _counts(size: int, files: int) -> str:
    unit = "byte" if size == 1 else "bytes"
    count = "file" if files == 1 else "files"
    return f"{size:,} {unit}, {files:,} {count}"


def _show(items: list[Item], say: Callable[[str], None]) -> None:
    runs: dict[tuple[Path, Path, Action, Cleanup | None], list[Item]] = defaultdict(
        list
    )
    for one in items:
        if one.action in (Action.RUN, Action.CHAT) and one.target is not None:
            runs[
                one.source.parents[1], one.target.parents[1], one.action, one.cleanup
            ].append(one)
            continue
        into = f" -> {str(one.target)!r}" if one.target is not None else ""
        if one.cleanup is Cleanup.REMOVED:
            say(f"  {str(one.source)!r}{into} - original removed")
            continue
        why = f" ({_REASON_TEXT[one.reason]})" if one.reason is not None else ""
        size = (
            f" ({_counts(one.size, one.files)})"
            if one.action is not Action.KEEP
            else ""
        )
        omitted = (
            f". Skips {one.omitted} links or special entries and retains the original."
            if (one.omitted and one.action not in (Action.KEEP, Action.CLEAN))
            else ""
        )
        action_text = (
            "cleanup started"
            if one.cleanup is Cleanup.REMOVING
            else _ACTION_TEXT[one.action]
        )
        say(f"  {str(one.source)!r}{into}{size} - {action_text}{why}{omitted}")
    for (source, target, action, cleanup), group in runs.items():
        count = len(group)
        count_text = f"{count} {'run' if count == 1 else 'runs'}"
        paths = f"  {str(source)!r} -> {str(target)!r}"
        if cleanup is Cleanup.REMOVED:
            say(
                f"{paths} ({count_text}) - {'original' if count == 1 else 'originals'} removed"
            )
            continue
        totals = _counts(
            sum(one.size for one in group), sum(one.files for one in group)
        )
        skipped = sum(bool(one.omitted) for one in group)
        detail = (
            f". Retains {skipped} originals containing skipped entries."
            if skipped
            else ""
        )
        action_text = (
            "cleanup started" if cleanup is Cleanup.REMOVING else _ACTION_TEXT[action]
        )
        say(f"{paths} ({count_text}, {totals}) - {action_text}{detail}")


def _receipt_dir(
    at: Path, say: Callable[[str], None], *, explicit: bool
) -> Path | None:
    at = at.resolve()
    if any(
        os.path.lexists(old) and at.is_relative_to(old.resolve()) for old in _homes()
    ):
        if explicit:
            say(
                "The state directory is inside an earlier home. Those paths stay in place."
            )
        return None
    return at


def _needs_check(record: Record | None, homes: tuple[Path, ...]) -> bool:
    return record is None or (
        record.phase is Phase.PENDING
        and not record.found
        and any(
            home not in record.checked_homes and _legacy_present(home) for home in homes
        )
    )


def _can_offer(record: Record | None, homes: tuple[Path, ...]) -> bool:
    return _needs_check(record, homes) or (
        record is not None and record.phase is Phase.PENDING and record.found
    )


def _offers(record: Record | None, homes: tuple[Path, ...]) -> bool:
    """Whether a start that nobody asked to migrate is to offer it.

    Raises:
      SettingsAwaitedError: Where one the user agreed to has still to put the settings in place.
    """
    if (settings := _awaited(record)) is not None:
        raise SettingsAwaitedError(_STILL.format(str(settings)))
    return _can_offer(record, homes)


def _is_undecided(record: Record | None) -> bool:
    """Whether what becomes of earlier settings is open, as another migration may ask just now."""
    return record is None or record.phase in (Phase.PENDING, Phase.DECLINED)


def _refuse_running() -> None:
    """Look what the one that holds the lock has come to, having been waited for.

    Raises:
      SettingsAwaitedError: Where it may yet put settings in place.
    """
    record = _record(directories().state)
    settings = _awaited(record) or (_convertible() if _is_undecided(record) else None)
    if settings is not None:
        raise SettingsAwaitedError(
            "another Humanize migration, or a check for one, is running, and "
            f"{_STILL.format(str(settings))}"
        )


def refuse_awaited() -> None:
    """Look, without a question, for earlier settings still to be put in place.

    Raises:
      SettingsAwaitedError: Where a migration that is running or was interrupted has some.
      OSError: Where the record or its lock cannot be had.
    """
    record = _record(directories().state)
    if (settings := _awaited(record)) is not None:
        raise SettingsAwaitedError(_STILL.format(str(settings)))
    if not _is_undecided(record) or _convertible() is None:
        return
    at = _receipt_dir(directories().state, lambda _: None, explicit=False)
    if at is None:
        return
    try:
        with _locked(at, patience=_PATIENCE) as existing:
            # One that ended as this waited may have been interrupted.
            if (awaited := _awaited(existing)) is not None:
                raise SettingsAwaitedError(_STILL.format(str(awaited)))
    except BlockingIOError:
        _refuse_running()


def _awaited(record: Record | None) -> Path | None:
    """The earlier settings that a migration the user agreed to has still to put in place."""
    if record is None or record.phase is not Phase.COPYING:
        return None
    for one in record.items:
        if (
            one.action is Action.SETTINGS
            and one.target is not None
            and not os.path.lexists(one.target)
        ):
            return one.source
    return None


def _convertible() -> Path | None:
    """Earlier settings that a migration would put where there are none yet."""
    configured = directories().config.resolve()
    if os.path.lexists(configured / "settings.toml"):
        return None
    for home in (configured, *_homes()):
        with contextlib.suppress(OSError, ValueError, RecursionError):
            _settings(home / _SETTINGS)
            return home / _SETTINGS
    return None


@contextlib.contextmanager
def _keeping(record: Record) -> Generator[None]:
    """Say of what stops a migration agreed to whether settings are still to be put in place.

    By what was agreed to, and not by the record: what was changed of it may not be saved.

    Raises:
      SettingsAwaitedError: Where they are.
    """
    settings = [
        (one.source, one.target)
        for one in record.items
        if one.action is Action.SETTINGS and one.target is not None
    ]
    try:
        yield
    except SettingsAwaitedError:
        raise
    except (OSError, ValueError) as why:
        for source, target in settings:
            if not os.path.lexists(target):
                raise SettingsAwaitedError(
                    f"{why}, and {_STILL.format(str(source))}"
                ) from why
        raise


def migrate(
    *, explicit: bool, ask: Callable[[str], bool], say: Callable[[str], None]
) -> None:
    """Offer a migration in a terminal and run it only after the user's consent.

    Raises:
      BlockingIOError: Where another migration holds the lock.
      SettingsAwaitedError: Where earlier settings are still to be put in place: by this one, as
        another program goes on writing them or it fails, or without `explicit` by one that is
        running or was interrupted.
    """
    homes = former_homes()
    if not explicit:
        kept = _record(directories().state)
        if not _offers(kept, homes) and (
            not _is_undecided(kept) or _convertible() is None
        ):
            return
        # Settings are to be converted, if not by this one: another may be doing so just now.
    at = _receipt_dir(directories().state, say, explicit=explicit)
    if at is None:
        return
    with contextlib.ExitStack() as held:
        try:
            existing = held.enter_context(
                _locked(at, patience=0 if explicit else _PATIENCE)
            )
        except BlockingIOError:
            if not explicit:
                _refuse_running()
            raise
        record = existing or Record()
        if not explicit and not _offers(existing, homes):
            return
        if record.phase in (Phase.PENDING, Phase.DECLINED):
            record.items = list(_plan())
            record.checked_homes = homes
            if not any(one.action is not Action.KEEP for one in record.items):
                record.found = False
                _save(at, record)
                if explicit and record.items:
                    say("Earlier Humanize paths:")
                    _show(record.items, say)
                elif explicit:
                    say("No earlier Humanize paths found.")
                return
            say("Earlier Humanize paths:")
            _show(record.items, say)
            say(
                "Humanize will copy and verify the listed data. "
                "Originals stay until you approve cleanup separately."
            )
            if not ask("Migrate now? [y/N] "):
                record.phase = Phase.DECLINED
                record.items = []
                _save(at, record)
                say(RETRY)
                return
            record.phase = Phase.COPYING
            record.transaction = uuid.uuid4().hex
            with _keeping(record):
                _save(at, record)
        else:
            say(f"Migration record: {record.phase}.")
            _show(record.items, say)
        if record.phase is Phase.COPYING:
            with _keeping(record):
                _prepare(at, record, say)
                _publish(at, record, say)
            say("Migration copy complete for the eligible paths.")
        if record.phase is Phase.COPIED:
            _cleanup(at, record, ask, say)


def notice(say: Callable[[str], None], *, status: bool = False) -> None:
    """Report status and discover earlier homes when the receipt lacks a check.

    Raises:
      BlockingIOError: With `status`, where another migration holds the lock.
      OSError: With `status`, where the lock or the receipt cannot be had, a receipt that
        cannot be read among them, or the check cannot be made.

    Without `status`, a notice says what went wrong, if anything, and nothing of the lock.
    """
    try:
        at = directories().state
        homes = former_homes()
        # A notice nobody asked for leaves the lock alone where there is nothing to check;
        # status is read only under it, which a migration under way holds.
        if not status and not _needs_check(_record(at), homes):
            return
        destination = _receipt_dir(at, say, explicit=status)
        if destination is None:
            return
        with _locked(destination) as existing:
            record = existing or Record()
            if _needs_check(existing, homes):
                record.found = any(one.action is not Action.KEEP for one in _plan())
                record.checked_homes = homes
                _save(destination, record)
                if record.found:
                    say(f"Earlier Humanize paths were found. {RETRY}")
        if status:
            say(f"Migration record: {record.phase}.")
            _show(record.items, say)
    except BlockingIOError:
        if status:
            raise
    except (OSError, ValueError) as why:
        if status:
            raise
        say(f"Could not check for earlier Humanize paths: {why}")
