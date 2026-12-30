"""Whether an epic's run is going, how epics follow one another, and picking one up.

A run picked up goes on in an epic of its own, made beside the epic it picks up and naming it
in its `began` (`picked_up`): so the epics of one run, stopped and picked up again and again,
are a line, each picked up from the one before. An epic is picked up once. A second pick-up
would fork the line into two runs going on from one state, each acting on whatever the run acts
on outside; so the newest epic of a line is the one to pick up, and picking one up is exclusive
-- checked and made under a lock of the directory the epics are kept in (`.picking`), held
until the new epic is in place, which then claims the one it picks up in that one's own
directory (`.taken`) -- and strict: what cannot be told refuses it rather than reading as
nothing there.

Whether an epic's run is going is what its lock says (`.held`, held by the process running it
for as long as it runs) -- of the lock it began with, which its `began` says (`held`): a copy of
an epic taken while it ran, put where it was, holds a lock of its own that nothing holds -- and
where that cannot be said, it is not known: never ended. Between machines, the lock says so only
where the file system carries `flock` between them.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import math
import os
import secrets
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.atomic import synced
from hmz.model.budget import Counting
from hmz.model.epics import Liveness
from hmz.model.verses import plain

from .replay import LOST, framed
from .spend import Spent, dollars, owed

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator, Sequence

__all__ = [
    "ACCOUNTING",
    "HELD",
    "PICKING",
    "SPENT_BEFORE_ACCOUNTED",
    "TAKEN",
    "Taking",
    "Uncarried",
    "Unreadable",
    "Unsaved",
    "alone",
    "attempted",
    "before",
    "certified",
    "checked",
    "claims",
    "foreign",
    "going",
    "guard",
    "hold",
    "line",
    "liveness",
    "newest",
    "outlay",
    "picking",
    "picks_up",
    "predecessor",
    "recorded",
    "resumed",
    "staged",
    "synced",
    "taking",
    "unclaimed",
]

#: The rule what an epic spent is written under, as its `began` says it (`cost_accounting`): a
#: figure says its cost where that is all the epic had spent -- with no turn of it under way,
#: every token of it priced as itself at the service tier that served it, no web search among
#: it, a sum of dollars -- exactly, or apart as accounted where some of it was counted from a
#: backend's own per-response records; and what its line spent before it was counted under
#: the same rule, marked the same way. Raised whenever the rule comes to count more than it
#: did: 4 since a Claude Code turn is exact only on a subscription that includes its use and
#: US-only inference and the clouds' premiums are priced, 3 since accounted costs were kept,
#: 2 since service tiers and web searches were, 1 before. A record that does not say this
#: rule was written before it, and a cost it says may leave out what it could not price,
#: price it short, or be accounted unmarked.
ACCOUNTING = 4

#: Where a `began` says what its line spent before it where some of that was accounted rather
#: than exact, its `spent_before` then null: what a reader that knows nothing of it takes for a
#: line it cannot count, an earlier Humanize among them.
SPENT_BEFORE_ACCOUNTED = "spent_before_accounted"

#: What claims an epic for the one that picked it up, in its own directory, naming that one:
#: made once that one is in place, so that it outlives it -- an epic is picked up once, whatever
#: became of the one that picked it up.
TAKEN = ".taken"

#: What a pick-up holds locked in the directory the epics of a workspace are kept in, from
#: checking that nothing picked its epic up to the new epic in place and claiming it; and what
#: an import going on from an epic there holds as it is put in place. Of two pick-ups of one
#: epic, the second checks once the first is in place, and is refused by it; and a process that
#: goes before then leaves no epic in place, nor any claim. Held by the process, as `.held` is.
PICKING = ".picking"

#: Held with :data:`PICKING` by the thread of this process holding it: a lock a file system
#: carries between machines may be one per process rather than one per descriptor.
_PICKING_HERE = threading.Lock()

#: What a run holds locked for as long as it is going, which is what says it is going: the
#: journal of a run under way reads exactly as the journal of one somebody stopped, and a
#: run picked up while the run it is picked up from goes on is two loops on one directory.
#: Held by the process, so a run killed outright lets go of it with its process.
HELD = ".held"


class Uncarried(Exception):  # noqa: N818 -- named for what happened, as Refused is
    """An epic a run is to pick up cannot be picked up, the message saying why.

    Nothing is left of the run that asked, and the epic is as it was.
    """


class Unreadable(Uncarried):
    """An epic whose record is there and cannot be read now: whatever it is, it is not known."""


class Unsaved(Uncarried):
    """An epic that saved no progress: its journal holds no flow call, or its flow keeps none.

    The one refusal a caller may start the run afresh after: no work of it was saved. A
    resumable flow's epic keeps its journal from the moment it is made, so one whose journal is
    not there is not this: what it saved is not known.
    """


# ---------------------------------------------------------------------------- the record


def hold(at: Path, *, made: bool = False) -> int | None:
    """Holds what says a run is going, for as long as the descriptor is open.

    Args:
      at: The file.
      made: Whether it was made just now, for an epic of its own: one that cannot be held is
        then taken away again, so that the epic says no lock rather than a free one -- which
        would read as a run whose process went, while it goes on.

    Returns:
      The descriptor, not inherited by anything the run starts -- an agent's process left
      behind would otherwise keep the run going after it ended -- or None where it cannot be
      held, which is a run that cannot say it is going rather than one that cannot run: what
      reads it says it does not know (:func:`liveness`).

    Raises:
      BlockingIOError: Where another process holds it: a chat going on there already.
      OSError: Where it was made just now, cannot be held, and cannot be taken away again:
        then nothing is to be made of the epic.
    """
    try:
        held = os.open(at, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(held)
        raise
    except OSError:
        os.close(held)
        if made:
            at.unlink()
        return None
    return held


def guard(held: int) -> dict[str, Any]:
    """Which file a run's lock is, as its epic's `began` says it: what a copy of it is not.

    Its inode number, which copying the epic -- whole, while its run goes on elsewhere --
    gives its copy another of; and where the platform gives one, the handle the file system
    gives the file, which a copy is not given either, even one a snapshot keeps the inode
    numbers of, and which every machine mounting the file system over NFS is given alike.
    Nothing that changes the lock's permissions or times moves either.

    Args:
      held: A descriptor of the lock, as :func:`hold` answers one.
    """
    said: dict[str, Any] = {"ino": os.fstat(held).st_ino}
    if handle := _handle(held):
        said["handle"] = handle
    return said


def _identified(said: dict[str, Any]) -> bool:
    """Whether what a record says of its lock says which file it is (:func:`guard`)."""
    ino, handle = said.get("ino"), said.get("handle", "-")
    # A handle written is one: an empty one says none, as a record that says none does not.
    return (
        isinstance(ino, int)
        and not isinstance(ino, bool)
        and isinstance(handle, str)
        and bool(handle)
    )


def _same(said: dict[str, Any], held: int) -> bool:
    """Whether an open lock is the file a record says its lock is (:func:`guard`).

    By its handle too where the record says one, which a platform that gives none cannot be
    told to be.
    """
    if os.fstat(held).st_ino != said["ino"]:
        return False
    return "handle" not in said or _handle(held) == said["handle"]


#: The most bytes a file handle holds, and what asks Linux for the handle of a descriptor.
_HANDLE = 128
_EMPTY_PATH = 0x1000

#: The C library's `name_to_handle_at`, once :func:`_handle` has looked for it, or None
#: where there is none.
_NAMING: list[Any] = []


#: Why Linux gives no handle where a file system cannot give one: what every other failure is not.
_UNHANDLED = frozenset({errno.EOPNOTSUPP, errno.ENOTSUP, errno.ENOSYS})


def _handle(held: int) -> str:
    """The handle Linux's file system gives an open file, `<type>:<hex>`; "" where it gives none.

    None given on another platform, nor by a file system that cannot give one: there a lock is
    told by its inode alone, which a copy that keeps inode numbers is not told apart by.

    Raises:
      OSError: Where it could be given and was not, which tells nothing of which file it is.
    """
    import ctypes
    import sys

    if not sys.platform.startswith("linux"):
        return ""
    if not _NAMING:
        try:
            _NAMING.append(ctypes.CDLL(None, use_errno=True).name_to_handle_at)
        except (OSError, AttributeError):
            _NAMING.append(None)
    named = _NAMING[0]
    if named is None:
        return ""

    class Handle(ctypes.Structure):
        _fields_ = (
            ("handle_bytes", ctypes.c_uint),
            ("handle_type", ctypes.c_int),
            ("f_handle", ctypes.c_ubyte * _HANDLE),
        )

    handle = Handle()
    handle.handle_bytes = _HANDLE
    mount = ctypes.c_int()
    if named(held, b"", ctypes.byref(handle), ctypes.byref(mount), _EMPTY_PATH) != 0:
        failed = ctypes.get_errno()
        if failed in _UNHANDLED:
            return ""
        raise OSError(failed, os.strerror(failed))
    said = bytes(handle.f_handle[: handle.handle_bytes]).hex()
    return f"{handle.handle_type}:{said}"


def _lines(at: Path) -> tuple[list[dict[str, Any]], bool]:
    """Every complete line of a record, read whole, and whether each of them could be read.

    As every file of JSON lines is read (:func:`hmz.runtime.epic.replay.framed`): what is not
    whole -- a figure of what the run spent among the rest -- cannot be told.

    Raises:
      OSError: Where the record cannot be read.
    """
    return framed(at.read_bytes())


def recorded(data: bytes) -> list[dict[str, Any]]:
    """A record's lines, read strictly, as everything that must read it whole reads it.

    Whole (:func:`hmz.runtime.epic.replay.framed`), and beginning with its `began`; or no
    line at all -- nothing, or empty lines alone -- for a record nothing was written to,
    which is no epic.

    Args:
      data: The record's bytes.

    Raises:
      ValueError: Where it cannot be read: a line that is not a JSON object, or lines whose
        first is not a `began` or of which another is, a last one cut short alone among
        them.
    """
    if not data.strip(b"\n"):
        return []
    events, whole = framed(data)
    if not whole:
        raise ValueError("it is not whole")
    if not events or events[0].get("event") != "began":
        raise ValueError("it does not say it began")
    if any(one.get("event") == "began" for one in events[1:]):
        raise ValueError("it says it began more than once")
    return events


def _first(epic: Path) -> dict[str, Any] | None:
    """An epic's first line, as a `began` reads; None for no epic: no record, or no line.

    As :func:`recorded` reads it, the first line alone.

    Raises:
      OSError: Where the record is there and cannot be read.
      ValueError: Where its first line is not a whole `began`: what an epic written whole --
        every epic is put in place with its `began` written -- never is.
    """
    from . import JOURNAL

    try:
        with (epic / JOURNAL).open("rb") as reading:
            first = reading.readline()
            # An empty line is no line (:func:`recorded`).
            while first == b"\n":
                first = reading.readline()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not first:
        return None
    try:
        said: object = json.loads(first) if first.endswith(b"\n") else None
    except ValueError:
        said = None
    if (
        not isinstance(said, dict)
        or cast("dict[str, Any]", said).get("event") != "began"
    ):
        raise ValueError("its record does not begin as an epic's does")
    return cast("dict[str, Any]", said)


def _opening(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The events of an epic's last opening: since its last `reopened`, or all of them."""
    last = max(
        (at for at, one in enumerate(events) if one.get("event") == "reopened"),
        default=-1,
    )
    return events[last + 1 :]


def _named(said: object) -> str:
    """An epic's name as a record says one, or "" for anything that is not a plain name.

    One directory's name: no separator, no control character, not hidden.
    """
    if not isinstance(said, str) or not said or said in (".", ".."):
        return ""
    if any(one in "/\\" or not one.isprintable() for one in said):
        return ""
    return "" if said.startswith(".") else said


# ------------------------------------------------------------------------ whether it goes


def liveness(epic: Path) -> Liveness:
    """Whether the run one epic is of is going, here or in any other process.

    Its lock first: held by a process, the run is going -- one closing, a chat being carried
    on; free, its process went, where it is the lock the epic began with. Where the lock cannot
    be asked, nothing can hold it either -- a chat is carried on only by a process that holds
    it -- and one that ended is stopped; where there is no lock, or not the one it began with,
    one that ended, and one imported from elsewhere, is. Any other is not known: never ended.

    Args:
      epic: The epic's directory.
    """
    try:
        held = os.open(epic / HELD, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return _unheld(epic, imported=True)
    except OSError:
        return _unheld(epic, imported=False)
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
        free = _began_with(epic, held)
    except BlockingIOError:
        return Liveness.RUNNING
    except OSError:
        return _unheld(epic, imported=False)
    finally:
        os.close(held)
    return Liveness.STOPPED if free else _unheld(epic, imported=True)


def _began_with(epic: Path, held: int) -> bool:
    """Whether a lock is the one its epic began with, as its `began` says; True where none is said.

    An epic begun before epics said so, a chat, and a record that is not there -- no epic --
    say none.

    Raises:
      OSError: Where the record is there and cannot be read: which lock it began with is not
        known.
    """
    try:
        began = _first(epic)
    except ValueError as why:
        raise OSError(errno.EIO, str(why)) from why
    if began is None or "held" not in began:
        return True
    said = began["held"]
    if not isinstance(said, dict) or not _identified(cast("dict[str, Any]", said)):
        raise OSError(errno.EIO, f"{epic.name} says not which file its lock is")
    return _same(cast("dict[str, Any]", said), held)


def _unheld(epic: Path, *, imported: bool) -> Liveness:
    """Whether a run is going that no lock can say of: as its record says, or not known.

    Args:
      epic: The epic's directory.
      imported: Whether it has no lock at all, which nothing here ever held: then one
        imported from elsewhere is stopped here too.
    """
    from . import journal

    try:
        events, _ = _lines(journal(epic))
    except FileNotFoundError:
        # No record: no epic there, and nothing of one going.
        return Liveness.STOPPED
    except OSError:
        return Liveness.UNKNOWN
    last = {one.get("event") for one in _opening(events)}
    if "ended" in last or (imported and "imported" in last):
        return Liveness.STOPPED
    return Liveness.UNKNOWN


def going(epic: Path) -> bool:
    """Whether the run one epic is of may still be going: it is, or nothing can say it is not.

    Args:
      epic: The epic's directory.
    """
    return liveness(epic) is not Liveness.STOPPED


@contextlib.contextmanager
def alone(epic: Path) -> Generator[bool]:
    """Holds an epic for a while where no run holds it, one writer at a time: whether it does.

    Its lock shared, taken without waiting -- refused where its run, or a chat being carried
    on, holds it, or it cannot be taken -- so that the epic reads as stopped meanwhile, as it
    is; and its record's own lock exclusive, waited for, so that of those writing to it from
    outside, one at a time does, and may cut off what a process left half-written.

    Args:
      epic: The epic's directory.
    """
    from . import journal

    try:
        held = os.open(epic / HELD, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        yield False
        return
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
            # Open for writing, as an exclusive lock over NFS wants: it is appended to.
            record = os.open(journal(epic), os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        except OSError:
            yield False
            return
        try:
            try:
                fcntl.flock(record, fcntl.LOCK_EX)
            except OSError:
                yield False
            else:
                yield True
        finally:
            os.close(record)
    finally:
        os.close(held)


# --------------------------------------------------------------------------- the line


def line(epic: Path) -> list[Path]:
    """The epics of the line one epic is of, oldest first.

    Those it goes on from, each picked up by the next, then it, then the one that picked it
    up, and so on while exactly one did: at an epic two picked up -- as an older Humanize let
    happen, and as an import going on from an epic another claimed does -- the line is not one
    any more, and stops. Each is one of the epics kept beside it of the workspace it ran in.

    Args:
      epic: The epic's directory.

    Returns:
      Its line, or nothing for a directory holding no epic that can be read.
    """
    known = _beside(epic)
    if epic.name not in known:
        return []
    chain = [epic.name]
    while (before := _named(known[chain[0]].get("picked_up"))) in known and (
        before not in chain
    ):
        chain.insert(0, before)
    after: dict[str, list[str]] = {}
    for name, began in known.items():
        if before := _named(began.get("picked_up")):
            after.setdefault(before, []).append(name)
    while len(nexts := after.get(chain[-1], [])) == 1 and nexts[0] not in chain:
        chain.append(nexts[0])
    return [epic.parent / name for name in chain]


def _beside(epic: Path) -> dict[str, dict[str, Any]]:
    """The `began` of every epic kept beside one, of the workspace it ran in, by name.

    Those that cannot be read are left out: a line is said as far as it can be read.
    """
    try:
        own = _first(epic)
    except (OSError, ValueError):
        return {}
    if own is None:
        return {}
    workspace = own.get("workspace")
    known: dict[str, dict[str, Any]] = {}
    with contextlib.suppress(OSError):
        for one in epic.parent.iterdir():
            if one.name.startswith("."):
                continue
            try:
                began = _first(one)
            except (OSError, ValueError):
                continue
            if began is not None and began.get("workspace") == workspace:
                known[one.name] = began
    return known


# ----------------------------------------------------------------------- picking one up


def foreign(epic: Path, events: Sequence[dict[str, Any]] | None = None) -> str:
    """Why a recorded run cannot be picked up on this machine.

    A run picked up goes on in the workspace it ran in, from where it got to there. So the
    workspace it says has to be here, at that very path, and -- where it is a repository and
    the bundle said which commit it was on -- has to hold that commit.

    Args:
      epic: The epic's directory.
      events: Its record, as read already, or None to read it.

    Returns:
      Why not, in words, or "" for a run that was not imported or can be picked up here.
    """
    from . import MIGRATED, journal

    if events is None:
        try:
            events, _ = _lines(journal(epic))
        except OSError:
            events = []
    if any(one.get("event") == MIGRATED for one in events):
        return "the run was copied as history by hmz migrate"
    # The last: a run imported, exported again and imported here is on the commit it was
    # exported from the second time.
    imported = next(
        (one for one in reversed(events) if one.get("event") == "imported"), None
    )
    if imported is None:
        return ""
    ran_in = next(
        (
            str(one.get("workspace") or "")
            for one in events
            if one.get("event") == "began"
        ),
        "",
    )
    at = Path(ran_in)
    if not ran_in or not at.is_dir():
        return f"the workspace it ran in, {ran_in or 'unsaid'}, is not on this machine"
    if at.resolve() != at:
        return f"the workspace it ran in, {ran_in}, is {at.resolve()} here"
    head = str(imported.get("head") or "")
    if head and not _holds(at, head):
        return f"the workspace it ran in, {ran_in}, has no commit {head[:12]}"
    return ""


def _holds(at: Path, head: str) -> bool:
    """Whether a workspace holds one commit, or is no repository to hold one in.

    Args:
      at: The workspace.
      head: The commit.

    Returns:
      False for a repository without it, and True otherwise -- a directory that is not one,
      or a machine with no git to ask, being a workspace with nothing to check.
    """
    return (
        _git_here(at, "cat-file", "-e", f"{head}^{{commit}}") == 0
        or _git_here(at, "rev-parse", "--git-dir") != 0
    )


#: What git is run with where it only looks at a repository on this machine: no transport
#: allowed, an empty list that outranks whatever the repository configures, and no lazy fetch
#: of what a partial clone left out -- either of which would send git to another machine for
#: a look.
_NOWHERE = {"GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"}


def _git_here(at: Path, *said: str) -> int:
    """How `git -C at said...` ends, reaching no other machine (:data:`_NOWHERE`).

    Args:
      at: The repository, or a directory that may be one.
      said: What git is told.

    Returns:
      Its status, or 0 where git could not be run.
    """
    try:
        return subprocess.run(
            ["git", "-C", str(at), *said],
            capture_output=True,
            timeout=20.0,
            check=False,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **_NOWHERE},
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return 0


def checked(
    epic: Path,
    workspace: Path | None = None,
    flows: tuple[str, ...] = (),
    *,
    named: bool = True,
    live: Liveness | None = None,
) -> bytes:
    """Refuses an epic a run cannot pick up now, saying why; answers its journal otherwise.

    What is checked, in order: that all it saved was written down and its journal is one
    the engine goes on from; that it was not copied as history nor imported from what is not
    here; that it is one of the workspace's epics and of the flow being run; that its line is
    one; that its run is not going and can be said not to be; that nothing picked it up: no
    epic claimed it, and none beside it says it picked it up, as an older Humanize's, or an
    import forking the line there, does; and last, that it saved progress -- one that saved
    none is the one refusal a run started afresh is not stood in the way of, which nothing
    else standing in the way may read as. Its record must be read for that, and so must every
    epic's first line beside it: one that cannot be may be the one that picked it up. Whether
    its run goes is looked at before its journal is read, so that what is read of one seen
    stopped is all it saved.

    Args:
      epic: The epic's directory.
      workspace: Where the run picking it up runs, or None for the workspace it ran in.
      flows: The flow being run, as its canonical ref and as it was named, or nothing for
        whichever it was of.
      named: Whether what picked it up already is said by name, which a session that may not
        be told of it is not.
      live: Whether its run is going, as looked at already, or None to look now.

    Returns:
      Its journal, as read: the lines a run going on from it replays, and no line a process
      left half-written.

    Raises:
      Unsaved: Where its run saved no progress.
      Unreadable: Where its record is there and cannot be read now.
      Uncarried: Where anything else stands in the way.
    """
    from . import journal, under

    name = epic.name
    live = liveness(epic) if live is None else live
    try:
        events = recorded(journal(epic).read_bytes())
    except FileNotFoundError as why:
        raise Uncarried(f"{name} cannot be resumed: no epic is kept at {epic}") from why
    except OSError as why:
        raise Unreadable(
            f"The record of epic {name} cannot be read: {why.strerror or why}."
        ) from why
    except ValueError as why:
        raise Unreadable(f"The record of epic {name} cannot be read: {why}.") from why
    if not events:
        raise Uncarried(f"{name} cannot be resumed: no epic is kept at {epic}")
    began = events[0]
    resumable = began.get("resumable", False)
    if not isinstance(resumable, bool):
        raise Unreadable(
            f"The record of epic {name} cannot be read: it says not whether its flow "
            "can be picked up."
        )
    # Read once its run is seen stopped, so that it is all it saved; that it saved nothing
    # is told last, since a run started afresh is not stood in the way of by it, and nothing
    # else that stands in the way may read as that.
    try:
        kept, unsaved = _saved(epic, resumable=resumable), None
    except Unsaved as why:
        kept, unsaved = b"", why
    if why := foreign(epic, events):
        raise Uncarried(f"{name} cannot be resumed here: {why}")
    if workspace is not None:
        here = workspace.resolve()
        if epic.parent.resolve() != under(here).resolve() or began.get(
            "workspace"
        ) != str(here):
            raise Uncarried(
                f"{name} cannot be resumed here: it is not an epic of {here}"
            )
    if flows:
        ref, flow = str(began.get("ref") or ""), str(began.get("flow") or "")
        if (ref or flow) not in flows:
            raise Uncarried(
                f"{name} cannot be resumed by {plain(flows[0])}: "
                f"it is an epic of {plain(ref or flow)}"
            )
    if why := _unlined(epic):
        raise Uncarried(f"{name} cannot be resumed: its line is not one: {why}")
    if live is Liveness.RUNNING:
        raise Uncarried(f"{name} cannot be resumed: it is still going")
    if live is Liveness.UNKNOWN:
        raise Uncarried(
            f"{name} cannot be resumed: nothing can tell whether it is still going"
        )
    if taken := _taken(epic, began.get("workspace"), named=named):
        raise Uncarried(f"{name} cannot be resumed: {taken}")
    if unsaved is not None:
        raise unsaved
    return kept


def _saved(epic: Path, *, resumable: bool) -> bytes:
    """An epic's journal as a run going on from it replays it: whole, holding a flow call.

    Args:
      epic: The epic's directory.
      resumable: Whether its flow is one that can be picked up, which keeps its journal from
        the moment its epic is made.

    Raises:
      Unsaved: Where its run saved no progress.
      Uncarried: Where what it saved could not all be written down, cannot be read whole, or
        is not there.
    """
    from . import RESUME
    from .replay import replayable

    name = epic.name
    if (epic / LOST).exists():
        raise Uncarried(
            f"{name} cannot be resumed: what it saved of its progress could not all be "
            "written down"
        )
    try:
        kept = (epic / RESUME).read_bytes()
    except FileNotFoundError as why:
        if resumable:
            raise Uncarried(
                f"{name} cannot be resumed: its saved progress cannot be read: {RESUME} is "
                "not there"
            ) from why
        kept = b""
    except OSError as why:
        raise Uncarried(
            f"{name} cannot be resumed: its saved progress cannot be read "
            f"({why.strerror or why})"
        ) from why
    try:
        saved = replayable(kept)
    except ValueError as why:
        raise Uncarried(
            f"{name} cannot be resumed: its saved progress cannot be read whole ({why})"
        ) from why
    if resumable and not framed(kept)[0]:
        # Kept from the first with its header: one with no line has lost what it held.
        raise Uncarried(
            f"{name} cannot be resumed: its saved progress cannot be read: {RESUME} holds "
            "no line"
        )
    if saved.root is None:
        raise Unsaved(f"{name} has no saved progress to resume from")
    return kept[: kept.rfind(b"\n") + 1]


def _taken(epic: Path, workspace: object, *, named: bool = True) -> str:
    """Why an epic was picked up already, or cannot be said not to have been; "" for neither.

    Its claim says, and so does each epic beside it of its workspace that says in its first
    line that it picked it up: what an older Humanize, which made no claim, picked it up as,
    and an import that went on from it after another claimed it, forking its line there.

    Args:
      epic: The epic's directory.
      workspace: Its workspace, as its record says it.
      named: Whether what picked it up is said by name.

    Raises:
      Uncarried: Where the epics beside it cannot be listed.
    """
    try:
        claim = (epic / TAKEN).read_text(encoding="utf-8")
    except FileNotFoundError:
        claim = None
    except (OSError, ValueError) as why:
        return (
            f"whether it was picked up cannot be told: its claim, {epic / TAKEN}, cannot "
            f"be read ({why})"
        )
    claimed = _claimant(claim) if claim is not None else ""
    try:
        beside = sorted(one for one in epic.parent.iterdir() if one.name != epic.name)
    except OSError as why:
        raise Uncarried(
            f"{epic.name} cannot be resumed: the epics beside it cannot be listed "
            f"({why.strerror or why})"
        ) from why
    after = [claimed] if claimed else []
    for one in beside:
        # A directory named with a dot is no epic: the one an epic is made in, before it is
        # put in place whole, among them.
        if one.name.startswith("."):
            continue
        try:
            began = _first(one)
        except (OSError, ValueError):
            return "whether another epic picked it up cannot be told: " + (
                f"{one} cannot be read; repair it, or remove it where it is no epic"
                if named
                else "an epic beside it cannot be read"
            )
        if (
            began is not None
            and began.get("workspace") == workspace
            and began.get("picked_up") == epic.name
            and one.name not in after
        ):
            after.append(one.name)
    if claim is None and not after:
        return ""
    if not named or not after:
        return "it was picked up already"
    if len(after) > 1:
        return f"it was picked up already by {', '.join(after)}: its line forks there"
    (successor,) = after
    if not (epic.parent / successor).is_dir():
        return (
            f"it was picked up already by {successor}, which is not here: take away "
            f"{epic / TAKEN} to pick it up again"
        )
    newest = line(epic.parent / successor)
    return (
        f"it was picked up already by {successor}; the newest epic of its line is "
        f"{newest[-1].name if newest else successor}"
    )


def picks_up(epic: Path) -> bool:
    """Whether a run can pick one epic up now: nothing stands in the way (:func:`checked`).

    Args:
      epic: The epic's directory.
    """
    try:
        checked(epic)
    except Uncarried:
        return False
    return True


def newest(flow: str, workspace: Path | str | None = None) -> Iterator[Path]:
    """The newest epic of each line of a resumable flow here, newest first.

    An epic picks up one older than itself: walked newest first, every epic that could have
    picked one up has been read by the time it is reached. One whose first line cannot be
    read is passed over, and so is what it would have said; a claim still stands in the way
    of picking up the epic it names (:func:`checked`).

    Args:
      flow: The flow, by its canonical ref or as it was named when it was run.
      workspace: Where it runs, defaulting to this directory.
    """
    from . import epics

    here = Path(workspace).resolve() if workspace is not None else Path.cwd().resolve()
    taken: set[str] = set()
    for epic in reversed(epics(here)):
        try:
            began = _first(epic)
        except (OSError, ValueError):
            continue
        if began is None or began.get("workspace") != str(here):
            continue
        taken.add(_named(began.get("picked_up")))
        # One that says not plainly whether its flow can be picked up is a candidate too,
        # refused as it is picked up: never passed over for an older one.
        resumable = began.get("resumable", False)
        if (
            (resumable is True or not isinstance(resumable, bool))
            and flow in (began.get("ref"), began.get("flow"))
            and epic.name not in taken
        ):
            yield epic


def attempted(
    attempt: str, workspace: Path
) -> tuple[list[tuple[Path, dict[str, Any]]], list[str]]:
    """The epics of a workspace a start of one name made, and what could not be read of them.

    Every epic kept for the workspace is read for it, by its first line: so that a start found
    in none of them is one that made none -- where every one of them could be read.

    Args:
      attempt: What the start is called, as the `began` of the epic it made says it.
      workspace: The workspace, resolved.

    Returns:
      Each epic its `began` says that start made, with that `began`, oldest first; and why
      any one kept there, or the directory they are kept in, could not be read, in words.
    """
    from . import JOURNAL, under

    kept = under(workspace)
    try:
        listed = sorted(kept.iterdir())
    except FileNotFoundError:
        return [], []
    except OSError as why:
        return [], [f"{kept} cannot be listed ({why.strerror or why})"]
    made: list[tuple[Path, dict[str, Any]]] = []
    unread: list[str] = []
    for one in listed:
        # A name with a dot is none: the directory an epic is made in, before it is put in place.
        if one.name.startswith("."):
            continue
        try:
            began = _first(one)
        except (OSError, ValueError) as why:
            unread.append(f"{one.name} cannot be read ({why})")
            continue
        if began is None:
            # Every epic is put in place with its `began` written: one without is damaged.
            if one.is_dir():
                unread.append(f"{one.name} says nothing of an epic in {JOURNAL}")
            continue
        if began.get("attempt") == attempt and began.get("workspace") == str(workspace):
            made.append((one, began))
    return made, unread


def resumed(flow: str, workspace: Path | str | None = None) -> Path | None:
    """The epic a resumable flow's next run picks up from, as `--resume` chooses it.

    The newest of its line (:func:`newest`), passing over one that is going and one that
    saved no progress. What else stands in the way of picking that one up is said as it is
    picked up: never an older epic in its place.

    Args:
      flow: The flow, by its canonical ref or as it was named when it was run.
      workspace: Where it runs, defaulting to this directory.

    Returns:
      The epic, or None where there is none.
    """
    for epic in newest(flow, workspace):
        if liveness(epic) is Liveness.RUNNING:
            continue
        try:
            began = _first(epic)
        except (OSError, ValueError):
            began = None
        if began is None or not isinstance(began.get("resumable", False), bool):
            # Said as it is picked up: never passed over for an older one.
            return epic
        try:
            _saved(epic, resumable=True)
        except Unsaved:
            continue
        except Uncarried:
            # Said as it is picked up, rather than passed over for an older one.
            pass
        return epic
    return None


# --------------------------------------------------------------------------- the takeover


@dataclass(frozen=True, slots=True)
class Taking:
    """An epic being picked up, as it was found once it was checked.

    Attributes:
      source: The epic's directory.
      journal: Its journal, as read and checked: what the new epic goes on from.
      spent: What its line spent, it included, in US dollars, and how well that is known;
        or None where that cannot be counted.
      certified: Whether that is counted under the rule in force (:func:`certified`).
    """

    source: Path
    journal: bytes
    spent: Spent | None
    certified: bool

    def claim(self, name: str) -> None:
        """Claims the epic for the one named that picks it up, once that one is in place.

        As :func:`claims` does, while :func:`taking` holds the epics beside it still.

        Args:
          name: The new epic's name.

        Raises:
          Uncarried: Where it was claimed already, which only what holds no lock -- an older
            Humanize -- could have done since it was checked.
          OSError: Where the claim cannot be made.
        """
        if not claims(self.source, name):
            raise Uncarried(
                f"{self.source.name} cannot be resumed: it was picked up already, as "
                "this was"
            )

    def unclaimed(self, name: str) -> bool:
        """Whether the epic is known not to be claimed by the one named: no claim, or another's.

        What a claim cut short leaves can be the claim made -- over NFS a link that failed may
        have been made -- so one that cannot be read is no proof it was not.
        """
        return unclaimed(self.source, name)


@contextlib.contextmanager
def picking(kept: Path) -> Generator[None]:
    """Holds the epics kept in one directory still while one of them is picked up.

    Its lock (:data:`PICKING`) taken exclusively, waited for: a pick-up takes moments.

    Args:
      kept: The directory the epics of a workspace are kept in.

    Raises:
      OSError: Where it cannot be held, which nothing could then make sure of, saying why.
    """
    lock = kept / PICKING
    with _PICKING_HERE:
        try:
            held = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as why:
            raise OSError(
                why.errno, f"{lock} cannot be opened ({why.strerror or why})"
            ) from why
        try:
            try:
                fcntl.flock(held, fcntl.LOCK_EX)
            except OSError as why:
                raise OSError(
                    why.errno, f"{lock} cannot be locked ({why.strerror or why})"
                ) from why
            yield
        finally:
            os.close(held)


def unclaimed(epic: Path, name: str) -> bool:
    """Whether an epic is known not to be claimed by the one named: no claim, or another's.

    Args:
      epic: The epic's directory.
      name: The one that may have claimed it.
    """
    try:
        claim = (epic / TAKEN).read_text(encoding="utf-8")
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    claimed = _claimant(claim)
    return bool(claimed) and claimed != name


def _claimant(claim: str) -> str:
    """The epic a claim names: its name and a newline, made whole; "" for what is not one."""
    return _named(claim[:-1]) if claim.endswith("\n") else ""


def claims(epic: Path, name: str) -> bool:
    """Claims an epic for the one named that goes on from it, where none has: whether this did.

    The claim (`.taken`) is made whole or not at all, only where none is there yet, and lasts
    a crash before this returns. What makes an epic that goes on from another claims it, once
    it is in place and while it holds :data:`PICKING`: one picking it up, and one imported
    beside it.

    Args:
      epic: The epic's directory.
      name: The one going on from it.

    Raises:
      OSError: Where the claim cannot be made.
    """
    from hmz import atomic

    try:
        atomic.creates(epic / TAKEN, f"{name}\n", mode=0o600)
    except FileExistsError:
        return False
    synced(epic)
    return True


def predecessor(epic: Path, beside: Path) -> Path | None:
    """The epic one goes on from, kept in `beside`, of its workspace; None for none.

    None only where it says it goes on from none, where none of that name is kept there,
    and where the one kept there is of another workspace: one there that cannot be read may
    be the one, and is never taken for none.

    Args:
      epic: The epic's directory, wherever it is, its record read whole already.
      beside: Where the epics of its workspace are kept.

    Raises:
      ValueError: Where the epic, or one of the name it goes on from kept there, cannot be
        read.
    """
    try:
        began = _first(epic)
    except OSError as why:
        raise ValueError(f"{epic.name} cannot be read ({why.strerror or why})") from why
    named = _named(began.get("picked_up")) if began is not None else ""
    if began is None or not named:
        return None
    try:
        before = _first(beside / named)
    except (OSError, ValueError) as why:
        raise ValueError(
            f"{epic.name} cannot be imported: whether it goes on from {named} here cannot "
            f"be told, as that epic cannot be read ({why})"
        ) from why
    if before is None or before.get("workspace") != began.get("workspace"):
        return None
    return beside / named


@contextlib.contextmanager
def taking(
    source: Path, workspace: Path, flows: tuple[str, ...] = ()
) -> Generator[Taking]:
    """Checks one epic to pick up, and holds the epics beside it still meanwhile.

    Holds them (:func:`picking`) from the checks to the end of the block, which makes the new
    epic -- :class:`hmz.runtime.epic.Epic`, handed what this yields -- puts it in place and
    claims the epic it picks up (:meth:`Taking.claim`): so that a pick-up of it checking after
    this one finds the new epic there, and a process that goes before then leaves no epic in
    place and no claim.

    Args:
      source: The epic to pick up.
      workspace: Where the run picking it up runs.
      flows: The flow being run, as its canonical ref and as it was named.

    Yields:
      It, as found: what a new epic goes on from.

    Raises:
      Unsaved: Where its run saved no progress.
      Uncarried: Where anything else stands in the way (:func:`checked`), or the epics beside
        it cannot be held still.
    """
    with contextlib.ExitStack() as holding:
        try:
            holding.enter_context(picking(source.parent))
        except OSError as why:
            raise Uncarried(f"{source.name} cannot be resumed: {why.strerror}") from why
        journal = checked(source, workspace, flows)
        # What its line spent, read once its run is known to have stopped: the last it wrote.
        yield Taking(source, journal, outlay(source), certified(source))


def staged(under: Path, name: str) -> Path:
    """A directory to make one epic in before it is put in place, invisible meanwhile.

    The epic is made one level down, as `<staging>/<name>`: a directory named with a dot, with
    no record at its top, is no epic to anything listing them.

    Args:
      under: The directory the epic is to be kept in.
      name: The epic's name.
    """
    at = under / f".{name}.{secrets.token_hex(4)}"
    at.mkdir(parents=True)
    return at


# ---------------------------------------------------------------------------- the spend


def outlay(epic: Path) -> Spent | None:
    """What a line of epics spent up to one, it included, in US dollars, and how well.

    Off the epic's own record: what it spent, by its openings' figures, and what its line had
    spent before it, which its `began` says (:func:`before`). A record written before epics
    said that, which picked one up, is read further back (:func:`_back`).

    Args:
      epic: The epic's directory.

    Returns:
      The sum, accounted where any of it is; or None where it cannot be counted: a line that
      is not one, a record that cannot be read whole, an opening that says no figure of what
      it spent, or a figure that is not one, a `null` its `began` carried on, or an epic
      before it that is not there.
    """
    from . import journal

    chain, counted, why = _back(epic)
    if why or not counted:
        return None
    whole = 0.0
    counting = Counting.EXACT
    began: dict[str, Any] = {}
    for at in chain:
        try:
            events = recorded(journal(at).read_bytes())
        except (OSError, ValueError):
            return None
        own = owed(events)
        if own is None:
            return None
        whole += own.cost
        counting = min(counting, own.counting)
        began = events[0]
    if _says_before(began):
        said = before(began)
        if said is None:
            return None
        whole += said.cost
        counting = min(counting, said.counting)
    return Spent(whole, counting) if math.isfinite(whole) else None


def _says_before(began: dict[str, Any]) -> bool:
    """Whether a `began` says anything of what its line spent before it, as either key."""
    return "spent_before" in began or SPENT_BEFORE_ACCOUNTED in began


def before(began: dict[str, Any]) -> Spent | None:
    """What a `began` says its line spent before it, and how well, by one rule.

    Exact where `spent_before` is a sum of dollars and :data:`SPENT_BEFORE_ACCOUNTED` is not
    there; accounted where `spent_before` is there and null and that is a sum of dollars; not
    known otherwise -- a null alone, both as sums, the accounted one without a null beside it,
    or one that is no sum.

    Args:
      began: The `began` of an epic that picked another up.
    """
    if SPENT_BEFORE_ACCOUNTED not in began:
        cost = dollars(began.get("spent_before"))
        return None if cost is None else Spent(cost, Counting.EXACT)
    if "spent_before" not in began or began["spent_before"] is not None:
        return None
    cost = dollars(began[SPENT_BEFORE_ACCOUNTED])
    return None if cost is None else Spent(cost, Counting.ACCOUNTED)


def certified(epic: Path) -> bool:
    """Whether what a line of epics spent up to one is counted under the rule in force.

    The rule (:data:`ACCOUNTING`) that every epic it is counted over (:func:`outlay`) says in
    its `began`: a line one of which does not say it was counted, in part, before a cost an
    epic said was all it spent, and that cost may leave out what could not be priced.

    Args:
      epic: The epic's directory.

    Returns:
      Whether it is; never for a line whose spend cannot be counted over its epics at all.
    """
    chain, counted, why = _back(epic)
    if why or not counted:
        return False
    for at in chain:
        try:
            began = _first(at)
        except (OSError, ValueError):
            return False
        said: object = None if began is None else began.get("cost_accounting")
        if type(said) is not int or said != ACCOUNTING:
            return False
    return True


def _back(epic: Path) -> tuple[list[Path], bool, str]:
    """The epics an epic's spend is counted over: whether they end its count, and if not, why.

    Its line is walked back, epic by epic, as far as each can be read: each beside it, of its
    workspace, named plainly, and once -- a line that goes back to itself, or out of its
    workspace, or to no epic named plainly, is not one, however far back. Its spend is
    counted over it and each epic before it, to the first that says what its line spent
    before it (`spent_before`) or that began its line: one before that, not there or not
    readable, leaves it uncounted.

    Args:
      epic: The epic's directory.

    Returns:
      The epics its spend is counted over, newest first; whether they end the count; and why
      its line is not one, or "".
    """
    counting: list[Path] = []
    counted = False
    seen: set[str] = set()
    workspace: object = None
    at = epic
    while True:
        try:
            began = _first(at)
        except (OSError, ValueError):
            began = None
        if began is None:
            return counting, counted, ""
        if seen and began.get("workspace") != workspace:
            return counting, counted, "it goes on from an epic of another workspace"
        workspace = began.get("workspace")
        seen.add(at.name)
        if not counted:
            counting.append(at)
        said = began.get("picked_up")
        before = _named(said)
        if said and not before:
            return counting, counted, "it says it goes on from no epic it could"
        if before in seen:
            return counting, counted, "it goes on from itself"
        counted = counted or _says_before(began) or not said
        if not said:
            return counting, counted, ""
        at = at.parent / before


def _unlined(epic: Path) -> str:
    """Why the line an epic is of is not one -- back as far as its spend is counted -- or ""."""
    return _back(epic)[2]
