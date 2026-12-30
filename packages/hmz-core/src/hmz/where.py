"""Where this machine's daemon keeps its socket, and what is written down beside it.

One daemon per machine and user, holding the runs of every workspace there: one directory,
with the socket frontends reach it through and a note of what is running there. The note is
what tells a daemon that is running from one whose machine went down without it -- a socket
file outlives the process that bound it, and a stale one is a frontend that hangs.

In the machine's temporary directory rather than under Humanize's home, because a daemon is a
process and a process is one machine's: a home directory many machines mount would have each
of them read the others' notes, and check another kernel's pid against its own.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import socket
import stat
import struct
import time
import traceback
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.places import machine, machine_found, state

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

__all__ = [
    "HOSTS",
    "INGRESS",
    "LOCK",
    "LOG",
    "RECORD",
    "SOCKET",
    "UNIT",
    "NotOurs",
    "alive",
    "at",
    "chat",
    "configured",
    "connects",
    "earlier_folderless",
    "folderless",
    "found",
    "held",
    "holds",
    "hosted",
    "hosts",
    "legacy_folderless",
    "mine",
    "nofolder",
    "now",
    "owned_folderless",
    "peer",
    "reached",
    "recorded",
    "running",
    "slot",
    "unit_path",
    "workspace",
    "wrote",
]

#: Where each host's flow runner keeps its record and that record's lock, inside the daemon's
#: directory: there, rather than with the daemon, so that a daemon started after one that went
#: finds what every runner left; a runner still running dials `daemon.sock` itself.
HOSTS = "hosts"

#: The socket a frontend reaches the runs through, inside the daemon's directory.
SOCKET = "daemon.sock"

#: The socket beside it that the network connector carries each client of an untrusted carrier
#: to: the connector's handshake first, then the client's TLS, which the daemon completes itself.
#: Nothing that comes over it is trusted.
INGRESS = "ingress.sock"

#: What is written down about the daemon there: which process, since when, of which protocol.
RECORD = "daemon.json"

#: Where whatever belongs to no run goes: what the daemon could not say to a frontend -- a
#: crash before any run was started, a round of messages it could not carry -- and a
#: directory that went away under whoever was reaching for the socket. What belongs to a run
#: is written into that run's epic instead.
LOG = "daemon.log"

#: What the one daemon of this machine holds for as long as it is running. A lock rather than
#: a file that is looked at: the kernel drops it when the process goes, however it goes, so
#: there is no such thing as one left behind by a machine that was turned off.
LOCK = "daemon.lock"

#: The systemd user unit that keeps the daemon running at login, as `hmz service install`
#: writes it.
UNIT = "hmz-daemon.service"

#: What the daemon's directory is called, inside it: made at random by whichever process asks
#: first, and the same from then on, until the directory goes -- one in the machine's runtime
#: directory goes as the machine restarts. Each machine's directory names itself, however many
#: machines mount one home and keep the directory at the same path.
NAME = "name"

#: The longest a socket may be reached by its whole path. What a Unix socket address holds is
#: about a hundred bytes -- 108 on Linux, 104 on macOS -- and the shorter of the two is what
#: is measured against, so that a Humanize which works here works there. A path longer than
#: this is reached by standing in its directory and naming the socket alone.
_LONGEST = 100


#: How many hexadecimal digits name a daemon (`daemon_id`).
DAEMON_DIGITS = 12

#: A start's name that names the daemon it was made for: `<daemon>_<the rest>`.
NAMED_FOR = re.compile(rf"([0-9a-f]{{{DAEMON_DIGITS}}})_[A-Za-z0-9_-]+")


def _named(where: Path) -> str:
    """What the daemon's directory `where` is called (:data:`NAME`), made where it is not yet.

    Made whole beside it and linked into place, which refuses where another process made one
    meanwhile: every process then reads the one that was first.
    """
    import secrets

    named = where / NAME
    with contextlib.suppress(FileNotFoundError):
        if said := named.read_text(encoding="ascii").strip():
            return said
    beside = where / f".{NAME}.{secrets.token_hex(8)}.new"
    handle = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="ascii") as writing:
            writing.write(secrets.token_hex(16) + "\n")
        with contextlib.suppress(FileExistsError):
            os.link(beside, named)
    finally:
        beside.unlink(missing_ok=True)
    return named.read_text(encoding="ascii").strip()


def daemon_id() -> str:
    """Which daemon this is: its directory, as that directory names itself, and its store.

    The same across its restarts. Another daemon -- on another store, in another directory, or
    on another machine that mounts the same home and keeps its directory at the same path,
    since each machine's directory names itself -- cannot have seen what this one took.
    """
    from hmz.places import data

    said = f"{_named(at())}\0{data().resolve()}".encode()
    return hashlib.sha256(said).hexdigest()[:DAEMON_DIGITS]


def named_for(attempt: str) -> str:
    """The daemon a start's name says it was made for, or "" for a name that says none."""
    found = NAMED_FOR.fullmatch(attempt)
    return found.group(1) if found else ""


def at() -> Path:
    """The directory this machine's daemon keeps its socket in, made private where it is not yet.

    This user's own directory in the machine's temporary directory, which nothing but Humanize
    names: one fixed place per machine and user, so that every frontend on the machine finds
    the one daemon, and short, so that its socket is an address whole.

    Raises:
      PermissionError: If it is one somebody else could write, and so could have planted a
        socket in.
    """
    return machine()


def found() -> Path:
    """The directory :func:`at` answers with, where it is there already: nothing is made.

    For a process that looks for its daemon, or for what is kept beside it, and goes on
    without: a flow runner outlives the daemon and the directory, which goes with the user's
    runtime directory as they log out.

    Raises:
      FileNotFoundError: If it is not there.
      PermissionError: As :func:`at` does.
    """
    return machine_found()


#: The directory, in the state directory, that holds every folderless workspace.
_NOFOLDER = "nofolder"

#: The directory 0.2 made for an epic or a chat of no folder, straight in the system's
#: temporary directory.
_WAS_NOFOLDER = re.compile(r"hmz-(?![0-9]{8}\Z)[a-z0-9_]{8}")


def nofolder() -> str:
    """Makes a folderless workspace: a new directory of its own, for one epic or chat alone."""
    import tempfile

    holding = _folderless_root()
    if holding.is_symlink() or holding == _legacy_folderless_root():
        raise PermissionError(
            f"{holding} is not a current folderless workspace directory"
        )
    holding.mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(Path(tempfile.mkdtemp(dir=holding)))


def _folderless_root() -> Path:
    return state().resolve() / _NOFOLDER


def _temporary() -> Path:
    import tempfile

    return Path(tempfile.gettempdir()).resolve()


def _legacy_folderless_root() -> Path:
    return _temporary() / f"humanize-{os.getuid()}" / _NOFOLDER


def owned_folderless(where: str | os.PathLike[str]) -> bool:
    """Whether this release owns the folderless workspace and can recreate or remove it."""
    root = _folderless_root()
    return (
        Path(where).parent == root
        and not root.is_symlink()
        and root != _legacy_folderless_root()
    )


def earlier_folderless(where: str | os.PathLike[str]) -> bool:
    """Whether a recorded path names an earlier release's folderless workspace."""
    one = Path(where)
    return one.parent == _legacy_folderless_root() or (
        one.parent == _temporary() and bool(_WAS_NOFOLDER.fullmatch(one.name))
    )


def folderless(where: str | os.PathLike[str]) -> bool:
    """Whether a path is a folderless workspace, including ones from earlier releases."""
    return owned_folderless(where) or earlier_folderless(where)


def legacy_folderless() -> Iterator[Path]:
    """The earlier release's dedicated workspace root, when it belongs to this user."""
    root = _legacy_folderless_root()
    if (
        not root.parent.is_symlink()
        and not root.is_symlink()
        and root.is_dir()
        and root.stat().st_uid == os.getuid()
    ):
        yield root


def workspace(where: str | os.PathLike[str] | None = None) -> str:
    """A workspace as the daemon knows it by: the whole path, with every link followed.

    Args:
      where: The project directory, or None for wherever Humanize is being run.

    Returns:
      The path, which two spellings of one directory are one of.
    """
    return str(Path(where or Path.cwd()).resolve())


#: What names a host beside a workspace's own: a chat's, `chat:` and a few hex digits, an
#: Ai-chan conversation's, `ai:` and a few, or one `hmz run`'s, `exec:` and a few. A
#: workspace's own host -- the one its flows run in, one at a time -- is the slot "".
_SLOT = re.compile(r"(?:(?:chat|ai|exec):[0-9a-f]{1,32})?")


def slot(said: object) -> str:
    """A host's slot as it was asked for, checked.

    A workspace's runs are held by a host apiece: its own, slot "", which runs one flow at a
    time, and one per chat, beside it and outside that one flow -- a conversation is no reason
    a flow cannot be started, nor the other way round.

    Args:
      said: What was asked for: "" or None for the workspace's own host, `chat:<hex>` for a
        chat's, `ai:<hex>` for an Ai-chan conversation's, `exec:<hex>` for an `hmz run`'s.

    Returns:
      The slot.

    Raises:
      ValueError: If it is neither.
    """
    if said is None:
        return ""
    if not isinstance(said, str) or not _SLOT.fullmatch(said):
        raise ValueError(f"{said} is not a slot")
    return said


def chat(kind: str = "chat") -> str:
    """The slot of a new host of a kind, `chat`, `ai` or `exec`, never one handed out before."""
    return f"{kind}:{uuid.uuid4().hex[:12]}"


#: `struct ucred` as Linux's `SO_PEERCRED` answers it: the pid, then the user and group ids,
#: which are unsigned -- a user id of 2**31 or more is no negative one.
_UCRED = struct.Struct("=iII")

#: `LOCAL_PEERCRED` at level `SOL_LOCAL` on a Mac, where `socket` may not name them, and the
#: `struct xucred` it answers, whole: its version, the user id, and the groups after them.
_LOCAL_PEERCRED = (
    getattr(socket, "SOL_LOCAL", 0),
    getattr(socket, "LOCAL_PEERCRED", 1),
)
_XUCRED = struct.Struct("=II")
_XUCRED_SIZE = 76
#: The only `xucred` version there is (`XUCRED_VERSION`): one of another is read as nothing.
_XUCRED_VERSION = 0


def peer(one: socket.socket) -> int | None:
    """The user id of the process at the other end of the connected Unix socket `one`.

    Args:
      one: The socket.

    Returns:
      What the system says: `SO_PEERCRED` where it has that (Linux), else `LOCAL_PEERCRED`
      (a Mac) -- asked of the system, never of `sys.platform`, which says what the
      interpreter was built for and can be told otherwise; None where it says nothing, or
      says it in a shape this does not know.
    """
    try:
        if hasattr(socket, "SO_PEERCRED"):
            said = one.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _UCRED.size)
            return int(_UCRED.unpack(said)[1])
        said = one.getsockopt(*_LOCAL_PEERCRED, _XUCRED_SIZE)
        if len(said) != _XUCRED_SIZE:
            return None
        version, uid = _XUCRED.unpack_from(said)
        return int(uid) if version == _XUCRED_VERSION else None
    except (OSError, struct.error):
        return None


class NotOurs(PermissionError):  # noqa: N818 -- what was found, as `FileNotFoundError` says
    """Another user's listener where this user's own was looked for.

    Or one whose user the system will not name. Refused at once: never taken for one that is
    absent, never waited out, and never a reason to start one of this user's.
    """


def mine(one: socket.socket, named: object) -> socket.socket:
    """`one`, just connected to `named`, where what listens there is this user's.

    Args:
      one: The socket.
      named: What it was connected to, as a refusal says it.

    Returns:
      `one`.

    Raises:
      NotOurs: Where the listener is another user's, or the system names none. `one` is
        closed, nothing written to it.
    """
    if peer(one) == os.getuid():
        return one
    with contextlib.suppress(OSError):
        one.close()
    raise NotOurs(errno.EPERM, f"{named} is another user's")


@contextlib.contextmanager
def reached(where: Path, name: str = SOCKET) -> Generator[str]:
    """A socket in one daemon's directory, spelled short enough to be a socket address.

    A Unix socket is reached by a path of about a hundred bytes, whole, and a project under a
    deep home directory is longer than that. Standing in the directory and naming the socket
    alone is what makes the name short enough, and is what every program that meets this does.

    Args:
      where: The daemon's own directory.
      name: Which of its sockets: :data:`SOCKET`, or :data:`INGRESS`.

    Yields:
      The socket, as it is to be bound or connected -- the whole path where that fits, and
      the name alone where it does not.

    Note:
      Where it does not fit, this changes the directory of the whole process for as long as
      the socket is being reached. It is done where a process has one thread -- opening the
      interface, and answering a line about a run -- and never while a flow is running, which
      is a flow that may be standing somewhere of its own.

      Where the directory it set out from has gone by the time it is over, that is written
      down beside the socket rather than raised. This is a `finally`: raising here would put
      a directory that went away in place of whatever the socket itself had to say, and every
      caller reads an `OSError` from this as the socket being unreachable -- which would turn
      a daemon that bound perfectly well into one that never came up. What must not happen is
      the quiet version, a run left standing somewhere it was never asked to run and no line
      anywhere saying so.
    """
    whole = where / name
    if len(str(whole).encode()) <= _LONGEST:
        yield str(whole)
        return
    was = Path.cwd()
    try:
        # The move is under the same `try` as what undoes it, so that a signal arriving in
        # the breath between the two cannot be the thing that leaves the process here. The
        # cost is putting a process back where it already is when the move itself failed,
        # which is one syscall and never wrong.
        os.chdir(where)
        yield name
    finally:
        try:
            os.chdir(was)
        except OSError:
            _logged(where, f"a run reaching for its socket could not go back to {was}")


def connects(where: Path, seconds: float | None = None) -> socket.socket:
    """Connects to the socket in one daemon's directory.

    Args:
      where: The daemon's own directory.
      seconds: How long connecting is given, or None for as long as it takes -- which the
        socket keeps, for whatever is asked of it next.

    Returns:
      The socket, connected.

    Raises:
      NotOurs: If what listens there is another user's, or the system names nobody.
      OSError: If nothing is listening there.
    """
    one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        one.settimeout(seconds)
        with reached(where) as reaching:
            one.connect(reaching)
    except OSError:
        one.close()
        raise
    return mine(one, where / SOCKET)


def _logged(where: Path, about: str) -> None:
    """Writes down beside the socket what there was no terminal to say.

    The daemon's own log, written here rather than through :func:`hmz.daemon.carrying.logged`:
    every other module of this package reaches for this one, so this one reaches for none of
    them.

    Args:
      where: The daemon's own directory.
      about: What was being done, since whatever is being handled is what raised.
    """
    with (
        contextlib.suppress(OSError),
        (where / LOG).open("a", encoding="utf-8") as writing,
    ):
        writing.write(f"{about}\n{traceback.format_exc()}\n")


def holds(where: Path) -> int:
    """Takes the one daemon of this machine, for as long as this process lives.

    One daemon per machine: two would be two answers to which workspace is held where, and two
    hosts of one project are two flows writing over each other's epic. A lock rather than a
    file somebody looks at, because looking is what leaves a window between the look and the
    socket -- two `hmz` started in the same second would both find nothing and both bind.

    Args:
      where: The daemon's own directory, which must already be there.

    Returns:
      The descriptor holding it, which is to be kept open for as long as the daemon runs and
      is dropped by the kernel however the process ends.

    Raises:
      OSError: If another process is already holding it, or the file cannot be made.
    """
    import fcntl

    taking = os.open(str(where / LOCK), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(taking, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(taking)
        raise
    return taking


def wrote(where: Path, said: dict[str, Any]) -> None:
    """Writes down what is running here, whole and then moved into place.

    Beside it under a name nothing else will pick rather than a fixed `.new`, as every file
    Humanize writes is, and on disk before it is moved: a frontend reading it finds the old
    note or the new one. `0600`, as everything else in the daemon's directory is.

    Args:
      where: The daemon's own directory.
      said: What to write.
    """
    import secrets

    while True:
        beside = where / f".{RECORD}.{secrets.token_hex(8)}.new"
        try:
            handle = os.open(
                beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600
            )
            break
        except FileExistsError:
            continue
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as writing:
            writing.write(json.dumps(said, indent=2) + "\n")
            writing.flush()
            os.fsync(handle)
        beside.replace(where / RECORD)
    except BaseException:
        beside.unlink(missing_ok=True)
        raise


def now() -> str:
    """This moment, to the second, which is how long a note of when a process started has to be.

    Returns:
      It, in UTC, as `%Y-%m-%dT%H:%M:%SZ`.
    """
    import datetime

    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def held(where: Path) -> dict[str, Any]:
    """What is written down about the daemon there, and nothing at all where nothing is.

    Args:
      where: The daemon's own directory.

    Returns:
      What it says about itself, or an empty mapping for a directory holding no daemon, one
      whose note cannot be read, and one whose process is no longer there.
    """
    try:
        said: object = json.loads((where / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(said, dict):
        return {}
    held = cast("dict[str, Any]", said)
    pid = held.get("pid")
    if not isinstance(pid, int) or not alive(pid):
        return {}
    return held


def alive(pid: int) -> bool:
    """Whether a process of that number is still there.

    Args:
      pid: The process.

    Returns:
      Whether it exists. A process somebody else owns still counts as running: this asks
      whether the daemon is there, not whether it could be signalled.
    """
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError as why:
        return why.errno == errno.EPERM
    return True


def hosts(where: Path) -> Path:
    """The directory of every flow runner's record, made private where it is missing.

    Args:
      where: The daemon's own directory.

    Returns:
      It.

    Raises:
      OSError: Where it is not a directory of this user that nobody else can write.
    """
    at = where / HOSTS
    with contextlib.suppress(FileExistsError):
        at.mkdir(mode=0o700)
    seen = at.lstat()
    if (
        not stat.S_ISDIR(seen.st_mode)
        or seen.st_uid != os.getuid()
        or seen.st_mode & 0o022
    ):
        raise OSError(f"{at} is not a directory of yours that nobody else can write")
    return at


def hosted(where: Path, workspace: str, slot: str) -> Path:
    """The record of the flow runner of one workspace and slot; its lock is `<record>.lock`.

    Args:
      where: The daemon's own directory.
      workspace: The workspace, as :func:`workspace` says it.
      slot: The host's slot.

    Returns:
      `<where>/hosts/<key>.json`, `<key>` 16 hex digits of a digest of the two.
    """
    import hashlib

    key = hashlib.sha256(f"{workspace}\0{slot}".encode()).hexdigest()[:16]
    return where / HOSTS / f"{key}.json"


def running(record: Path) -> bool:
    """Whether the flow runner a record is of still runs: whether it holds the lock.

    Args:
      record: The host's record.

    Returns:
      True while a shared lock on `<record>.lock` cannot be had.
    """
    import fcntl

    try:
        held = os.open(f"{record}.lock", os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    finally:
        os.close(held)
    return False


#: How long, in seconds, a flow runner coming up tries for its record's lock: a look at whether
#: a runner runs (`running`) holds it shared for a moment, which is no runner holding it.
LOOKED_AT = 0.5

#: How long, in seconds, a runner coming up waits between two tries for its record's lock.
_TRYING = 0.005


def holding(record: Path) -> int | None:
    """Takes the lock of a flow runner's record, for as long as that runner runs.

    One coming up while its lock is looked at (:func:`running`) tries again for a while
    (`LOOKED_AT`) rather than take the look for another runner holding it.

    Args:
      record: The runner's record.

    Returns:
      The descriptor holding it, which no program the runner starts is handed; None where
      another runner holds it.

    Raises:
      OSError: Where the lock cannot be opened, made or taken.
    """
    import fcntl

    lock = os.open(f"{record}.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    deadline = time.monotonic() + LOOKED_AT
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() < deadline:
                time.sleep(_TRYING)
                continue
            os.close(lock)
            return None
        except OSError:
            os.close(lock)
            raise
        return lock


def recorded(record: Path) -> dict[str, Any]:
    """What a flow runner's record says, or nothing where it cannot be read.

    Args:
      record: The runner's record.
    """
    try:
        said: object = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return cast("dict[str, Any]", said) if isinstance(said, dict) else {}


def unit_path(config: Path) -> Path:
    """The daemon's unit in a systemd user configuration directory.

    Args:
      config: The configuration directory, as :func:`configured` finds it.
    """
    return config / "systemd" / "user" / UNIT


def configured() -> Path:
    """Where the user's systemd manager looks for its configuration.

    Its own `XDG_CONFIG_HOME`, not this shell's, which a shell's startup files may set and the
    manager never see; `~/.config` where the manager cannot be asked, names none, or names a
    relative one, which the XDG Base Directory Specification says to ignore.
    """
    import subprocess

    try:
        ran = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        ran = None
    if ran is not None and not ran.returncode:
        for line in ran.stdout.splitlines():
            name, _, value = line.partition("=")
            if name == "XDG_CONFIG_HOME" and Path(value).is_absolute():
                return Path(value)
    return Path.home() / ".config"
