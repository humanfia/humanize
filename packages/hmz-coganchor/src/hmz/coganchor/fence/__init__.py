"""fence -- holding an agent CLI to the paths and network a flow's `Permission` grants it.

A :class:`Fence` is the whole of what one agent's process tree may still reach: the paths it
may read, the paths it may change, the paths beneath those it may only read or not reach at
all, and whether it may go online -- and, where it may not, the few hosts it still has to
reach to run at all. It is said in coganchor's own words rather than
in the flow API's, so that coganchor stays a layer that knows nothing of flows: a flow's
`Permission` is read into one by :func:`hmz.runtime.flowing.harnessing.fenced`, and anything
else that drives a CLI through coganchor may build one by hand.

A CLI that can be told what it may reach is told natively, and the part it was told is taken
off the fence by its driver (:meth:`hmz.coganchor.agents.AgentBase.natively`). Whatever is
left is put around it from outside, by the controller that starts the CLI (:func:`inside`).
On Linux that is one of two backends, which `sandbox.backend` in this machine's settings chooses
between (:func:`chosen`), or else the machine: Landlock for the filesystem and for TCP, a seccomp
filter for every other kind of socket, and a supervisor that lets a socket listen on loopback and
nowhere else; or bubblewrap where Landlock cannot hold it or give it pseudo-terminals of its own,
the paths mounted into a root of their own and the network cut by a namespace of its own. On a
Mac it is a Seatbelt profile for all of it. On all three, the network has exactly one gate -- a
proxy that passes a connection only to the hosts the backend cannot run without.

What cannot be fenced is refused rather than run wider. A Linux host with no backend that
starts -- a kernel older than 6.2 or booted without Landlock, or older than 6.7 where the
network is to be cut, and no bubblewrap -- or a Mac already inside a sandbox of its own
enforces nothing, and :func:`enforceable` is what says so before a session is opened, having
asked the controller (`fence.able`).

The person at the machine may instead name a CLI in `sandbox.native`, whose own sandbox then
holds what it can say of the fence around the commands the CLI runs, and nothing around the
CLI itself (:func:`natives`).

Holes are left by the kernel rather than by this module, and are said here so that nobody
reads the fence as closing them. Neither Landlock nor this profile governs connecting to a Unix
socket, so a socket some other process listens on -- a container daemon's, a session bus -- is
a way to ask that process to act for the agent, whatever the fence says; on a Mac, a Mach
service is the same. Where the network is cut on Linux, TCP is cut by port rather than by
address: the proxy's port is reachable on any address, which is reachable by number only,
there being no name resolution left inside the fence to find one. And where it is cut on a
Mac, Seatbelt cannot tell loopback from every address when a socket is bound: a program
inside may listen on every address, though it still connects to nothing but the proxy. Nor
does Landlock govern a path's metadata: what may only be read, or not be reached at all, can
still have its mode, owner, times and extended attributes changed, and what may not be
reached its metadata read, as far as the user may.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import functools
import json
import os
import stat
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Self, cast

from hmz.coganchor.fence.judged import Judged, Levels

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from hmz.coganchor.launch import Launch

__all__ = [
    "AUTO",
    "BWRAP",
    "DARWIN_DEVICES",
    "DARWIN_SYSTEM",
    "DEVICES",
    "LANDLOCK",
    "LEVELS",
    "LINUX_DEVICES",
    "LINUX_SYSTEM",
    "NONE",
    "READ",
    "SYSTEM",
    "TEMPORARY",
    "WRITE",
    "Able",
    "Fence",
    "Holder",
    "Judged",
    "able",
    "bubblewrap_needs",
    "chosen",
    "confined",
    "enforceable",
    "forecast",
    "inside",
    "landlocked",
    "natives",
    "needs",
    "stores",
    "unconfined",
    "unheld",
]

#: Relative to the directory of each kind on the machine drawing the fence.
#: Shared with the standalone coganchor. A whole directory covers atomic replacements;
#: its named stores are also protected if they are links leading outside it.
_PRIVATE: Final[dict[str, list[str]]] = json.loads(
    Path(__file__).with_name("private.json").read_text(encoding="utf-8")
)

#: What `sandbox.backend` may say: the machine's own choice, or one of the two alone. What
#: `coganchor` is passed as `--sandbox`.
AUTO: Final = "auto"
LANDLOCK: Final = "landlock"
BWRAP: Final = "bwrap"


class Holder(StrEnum):
    """What held a session to its fence: the one holder an agent held to a fence has.

    Each said in the words a session's record says it in.
    """

    #: Nothing: the fence holds nothing, and nothing is put up.
    NONE = "none"
    #: The CLI itself: what is left once its own sandbox holds its part is open
    #: (:meth:`hmz.coganchor.agents.AgentBase.natively`).
    NATIVE = "native"
    #: A fence put up around the CLI where it runs: here, or on the machine it runs on.
    FENCE = "fence"
    #: A CLI here walled in by this machine, the commands it runs on another machine held by
    #: that machine's fence.
    SUPERVISED = "supervised"


#: How much of a path a fence grants, ordered narrowest first: nothing, to read it, to change
#: it. The same three words the flow API's `Access` is spelled with, so that a rule's access
#: is one of these as it stands.
NONE: Final = "none"
READ: Final = "read"
WRITE: Final = "write"
LEVELS: Final = (NONE, READ, WRITE)

#: How a rule's path is anchored: at the root, at the home of the user the agent runs as, or
#: at the workdir.
_ROOT: Final = os.sep
_HOME: Final = "~"
_WORKDIR: Final = "."

#: What any program needs to read to run at all, granted however little the system scope is:
#: the programs and the libraries they load, and the handful of files under `/etc` that the C
#: library, a TLS stack and a resolver read before they do anything -- the certificates, who
#: the user is, the time zone, where a host is. `/sys` is how a process learns about the
#: machine, and is read-only; `/proc`, how it learns about itself, is written as well, and is
#: among :data:`LINUX_DEVICES`. `/opt` is not among them: a CLI installed there is granted its
#: own install tree, and nothing else under it is anybody's minimum.
LINUX_SYSTEM: Final = (
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib32",
    "/lib64",
    "/libx32",
    "/etc/ssl",
    "/etc/ca-certificates",
    "/etc/pki",
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/host.conf",
    "/etc/gai.conf",
    "/etc/nsswitch.conf",
    "/etc/passwd",
    "/etc/group",
    "/etc/localtime",
    "/etc/timezone",
    "/etc/os-release",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d",
    "/etc/alternatives",
    "/sys",
)

#: The same on a Mac, where the libraries and frameworks are under `/System` as well as
#: `/usr`, `/bin/sh` reads which shell it is from `/private/var/select`, and `/etc/localtime`
#: leads into `/private/var/db/timezone`. `/Library` and `/opt` are not among them, for the
#: reason `/opt` is not on Linux -- except the developer tools. `/usr/bin/git`, `make`, `clang`
#: and `python3` on a Mac are Apple's `xcrun` shims, which follow
#: `/private/var/db/xcode_select_link` to the developer directory `xcode-select` chose and load
#: `libxcrun.dylib` and the real program from there; a fence that kept them out would have
#: `git log` fail with `xcrun: error: unable to load libxcrun` before it read anything. So the
#: link is read, and the two places it leads on any Mac that has the tools: the Command Line
#: Tools, and Xcode where it is installed -- the whole of `Xcode.app`, whose tools load its
#: `SharedFrameworks` and `Frameworks` beside `Contents/Developer`, with the plist its license
#: is checked against. A directory chosen anywhere else is added where the fence is drawn
#: (:func:`_developer`).
_XCODE_SELECT: Final = "/private/var/db/xcode_select_link"
DARWIN_SYSTEM: Final = (
    "/usr",
    "/bin",
    "/sbin",
    "/System",
    "/private/var/select",
    "/private/var/db/timezone",
    _XCODE_SELECT,
    "/Library/Developer/CommandLineTools",
    "/Library/Preferences/com.apple.dt.Xcode.plist",
    "/Applications/Xcode.app",
    "/etc/ssl",
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/services",
    "/etc/protocols",
    "/etc/passwd",
    "/etc/group",
    "/etc/shells",
    "/etc/localtime",
)

#: What any program needs to write to run at all, granted however little is: the devices a
#: program writes to without meaning to change anything -- the bit bucket, the randomness, the
#: terminal it was started on and the pseudo-terminals it opens, which are a `devpts` of the
#: fence's own, or none -- `/dev/shm`, which is where POSIX shared memory lives and
#: where a supervisor keeps the credentials it answers reads with, and `/proc`. A runtime that
#: cannot read `/proc/self` cannot start, and a thread named by another is named by writing
#: `/proc/self/task/<tid>/comm` -- which glibc's `pthread_setname_np` does, and libcuda's
#: `cuInit` with it, giving up (304, `CUDA_ERROR_OPERATING_SYSTEM`) where it cannot. Landlock
#: cannot grant `/proc/self` to a whole process tree, it being one pid when the rules are
#: made, so it is `/proc`. The kernel's own checks still hold beneath it: another process is
#: reached only past the ptrace check, which Landlock confines to the fenced tree, and
#: `/proc/sys` only by root -- whom no fence holds anyway, there being calls besides opening
#: a file that change the machine.
LINUX_DEVICES: Final = (
    "/dev/null",
    "/dev/zero",
    "/dev/full",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/pts",
    "/dev/ptmx",
    "/dev/shm",  # noqa: S108 -- the device, not a temporary file
    "/proc",
)

#: The same on a Mac, which has no `/dev/shm` and numbers its terminals in `/dev` itself
#: (the Seatbelt profile grants those), and where every Node program opens
#: `/dev/dtracehelper` as it starts.
DARWIN_DEVICES: Final = (
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/fd",
    "/dev/dtracehelper",
)

#: Where every user may write scratch, granted with the workdir -- and the directory
#: `TMPDIR` names where the fence is drawn, which on a Mac is the user's own -- as Codex's
#: `workspace-write` grants them beside its workspace. What a program finds through `TMPDIR`
#: is the fence's own scratch; these are for one that writes to `/tmp` by name.
TEMPORARY: Final = ("/tmp", "/var/tmp")  # noqa: S108 -- granted, not written to

#: This machine's minimum to read.
SYSTEM: Final = DARWIN_SYSTEM if sys.platform == "darwin" else LINUX_SYSTEM

#: This machine's minimum to write.
DEVICES: Final = DARWIN_DEVICES if sys.platform == "darwin" else LINUX_DEVICES


def _developer() -> tuple[str, ...]:
    """The developer directory `xcode-select` chose, on a Mac, where it is not already read.

    Read off the link itself rather than by running `xcode-select -p`, which is one more
    program started for every fence drawn. The whole app where it is inside one, as
    `Xcode.app` is in :data:`DARWIN_SYSTEM`. Nothing on Linux, nothing where no directory was
    chosen, and nothing where the one chosen is among :data:`DARWIN_SYSTEM` already.
    """
    if sys.platform != "darwin":
        return ()
    try:
        chosen = os.path.realpath(_XCODE_SELECT, strict=True)
    except OSError:
        return ()
    if any(_under(chosen, one) for one in DARWIN_SYSTEM):
        return ()
    app, inside, _ = chosen.partition(".app/")
    return (f"{app}.app" if inside else chosen,)


def _accelerators() -> tuple[str, ...]:
    """The GPUs' device nodes on this machine, to write however little else is.

    A device rather than a file, as :data:`DEVICES` are: using a GPU is opening its node to
    read and write, which a program given one -- a command in a container started with GPUs,
    say -- does without changing anything anybody keeps. Looked for rather than listed, since
    NVIDIA numbers one node per GPU; `/dev/dri` and AMD's `/dev/kfd` are the rest, and
    `/dev/infiniband` is how NCCL reaches the GPUs of another machine over RDMA.
    """
    return (
        *sorted(str(one) for one in Path("/dev").glob("nvidia*")),
        "/dev/dri",
        "/dev/kfd",
        "/dev/infiniband",
    )


def _written() -> tuple[str, ...]:
    """What every fence writes however little its rules do: :data:`DEVICES` and the GPUs'."""
    return (*DEVICES, *_accelerators())


def _temporary() -> tuple[str, ...]:
    """:data:`TEMPORARY`, and the directory `TMPDIR` names where it is absolute.

    Each as it is spelled and with its links followed, which is how the kernel holds it and
    how a path found beneath it is spelled -- a Mac's `/tmp` is `/private/tmp` -- so that a
    rule spelled either way is beneath the grant and carves out of it.
    """
    named = os.environ.get("TMPDIR", "")
    spelled = (*TEMPORARY, *((named,) if named.startswith(os.sep) else ()))
    return tuple(
        dict.fromkeys(one for path in spelled for one in (path, os.path.realpath(path)))
    )


def _users() -> tuple[str, ...]:
    """Everything the user the fence is drawn as may change, to write where `~` is written.

    The whole filesystem, which the files' own permissions then hold to what this user may
    change: the home, the scratch, a disk of the user's own mounted anywhere, the devices of
    the groups the user is in. Not for root, whom those permissions do not hold: root is given
    what every user has of their own besides the home -- the scratch, and its runtime
    directory -- and the system stays at its own level.
    """
    if (uid := os.geteuid()) != 0:
        return (os.sep,)
    return (*_temporary(), f"/run/user/{uid}")


#: How a directory on the way to a path a fence writes is opened: to search it, never to read
#: it, where this machine can tell the two apart.
_SEARCH: Final = (
    getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY)) | os.O_CLOEXEC
)

#: How many links one path may lead through, as Linux counts them (`MAXSYMLINKS`).
_LINKS: Final = 40


def _identity(held: os.stat_result) -> tuple[int, int]:
    return held.st_dev, held.st_ino


def _names(path: str) -> list[str]:
    """The names a path is looked up by, in order, `..` kept as the kernel keeps it."""
    return [one for one in Path(path).parts if one != os.sep]


def _swapped(was: int, now: int) -> int:
    os.close(was)
    return now


def _held(name: str, directory: int, seen: os.stat_result) -> int | None:
    """A descriptor holding what was looked at, where this machine opens one to grant.

    Opened without following a link: one swapped in since it was looked at is not what was
    looked at, and is refused.
    """
    if not hasattr(os, "O_PATH"):
        return None
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    if _identity(os.fstat(fd)) != _identity(seen):
        os.close(fd)
        raise OSError(errno.ELOOP, "it was replaced while it was reached", name)
    return fd


def _rank(level: str) -> int:
    try:
        return LEVELS.index(str(level))
    except ValueError:
        raise ValueError(
            f"a rule's access is one of {', '.join(LEVELS)}, not {level!r}"
        ) from None


def _anchored(path: str) -> str:
    """A rule's path as a fence holds it, tidied; or a refusal of one that is not anchored.

    Anchored at `/`, at `~` or at `.` -- `/abs`, `~` or `~/...`, `.` or `./...` -- and naming
    no `..`, which would climb out of what it is anchored at. Nothing else is a rule's path:
    a bare name would be anchored nowhere, and `~user` at somebody else's home.
    """
    said = str(path)
    head, _, rest = said.partition("/")
    if not said or head not in ("", _HOME, _WORKDIR) or ".." in said.split("/"):
        raise ValueError(
            f"a rule's path is /..., ~, ~/..., . or ./..., with no '..'; not {said!r}"
        )
    tidy = os.path.normpath(rest).strip("/") if rest.strip("/") else ""
    tidy = "" if tidy == "." else tidy
    if not head:
        return _ROOT + tidy
    return f"{head}/{tidy}" if tidy else head


def _resolved(path: str, *, dots: Iterable[str], home: str) -> list[str]:
    """Where an anchored path lies on this machine: one path, or one per workdir for `.`."""
    head, _, rest = path.partition("/")
    if not head:
        return [os.path.normpath(path)]
    roots = list(dots) if head == _WORKDIR else [home] if home else []
    return [os.path.normpath(os.path.join(root, rest)) for root in roots]  # noqa: PTH118


#: A path a rule lands on, as the system judges it, and the rule's access.
_Laid = tuple[Judged, str]


def _compiled(
    rules: Iterable[tuple[str, str]], *, dots: Iterable[str], home: str
) -> list[_Laid]:
    """Last-wins rules come to: each path a rule lands on, with its access.

    A rule decides its path and everything beneath it, so a later one takes away every earlier
    one at or beneath where it lands; but none that gives no more, where the two are not surely
    of one path. What is left is read by longest prefix: the access of a path is that of the
    deepest path here it is at or beneath, and none beneath none. Each path as the system
    judges it (:class:`~hmz.coganchor.fence.judged.Judged`).
    """
    held: list[_Laid] = []
    workdirs = list(dots)
    for path, access in rules:
        gives = _rank(access)
        for root in _resolved(path, dots=workdirs, home=home):
            is_ = Judged.of(root)
            held = [
                (one, to)
                for one, to in held
                if not one.is_under(is_)
                or (not one.is_granted_by(is_) and _rank(to) <= gives)
            ]
            held.append((is_, str(access)))
    return held


def _ways_to(is_: Judged) -> list[Judged]:
    """A path, and where its links lead, which may be beneath another than it is itself."""
    led = Judged.of(os.path.realpath(is_.at))
    return [is_] if led == is_ else [is_, led]


def _deepest(held: list[_Laid], path: Judged) -> str:
    """The access compiled rules give a path: the deepest one it is at or beneath.

    One that it is not surely beneath gives it no more.
    """
    over = sorted(
        ((one, access) for one, access in held if path.is_under(one)),
        key=lambda one: one[0].depth(),
    )
    level = NONE
    for one, access in over:
        if path.is_granted_by(one) or _rank(access) < _rank(level):
            level = access
    return level


def _untold(path: str) -> str:
    """Why a fence with a rule of `path` is refused."""
    return f"{path}: this machine does not say where that is, so nothing could hold it"


def _normal(paths: Iterable[str | os.PathLike[str]]) -> tuple[str, ...]:
    """Paths as a fence holds them: absolute, with no `..`, each once, in the order given."""
    return tuple(
        dict.fromkeys(
            os.path.normpath(os.path.abspath(os.fspath(one)))  # noqa: PTH100
            for one in paths
        )
    )


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _private_paths() -> Iterable[str]:
    """Existing stores of a caller whose locations may differ from its controller's.

    Raises:
      OSError: Where one of a private daemon's could not be looked at
        (:func:`hmz.places.private_roots`): the stores a fence keeps out are not guessed at.
    """
    from hmz.places import private_roots

    private: list[tuple[str, Path]] = []
    for kind, root, error in private_roots():
        if error is not None:
            raise error
        private.append((kind, root))
    return (one for one in _listed(_roots(private)) if Path(one).exists())


def stores() -> tuple[str, ...]:
    """Where Humanize's stores on this machine are, as this process names them, there or not.

    Every store :data:`_PRIVATE` names in each directory of its kind this process names: the
    settings, data, state and cache directories, this machine directory, an earlier release's
    home and what one kept beneath the home, a Mac's desktop stores, and a private daemon's
    own with the machine directory its process had before (:func:`hmz.places.private_roots`).
    Each as named, its links not followed. What Humanize keeps clear of by what each is,
    however a path names it, as it acts for an agent outside its fence
    (:meth:`hmz.coganchor.beneath.Resolved.allowed`); the controller finds its own to keep
    out of a fence's grants, and is told :func:`_private_paths` besides.

    Nothing is made, and nothing there is judged: whether a store is there, and what it is, or
    that it cannot be told, is for whoever looks at it as it judges.

    Returns:
      Their paths, each once.
    """
    from hmz.places import machine_path, private_roots

    # One of a private daemon's that could not be looked at as well: whoever judges tells.
    private = [(kind, root) for kind, root, _ in private_roots()]
    return tuple(
        dict.fromkeys(_listed([*_roots(private), ("machine", machine_path())]))
    )


def _roots(private: Iterable[tuple[str, Path]]) -> list[tuple[str, Path]]:
    """Each directory of a kind :data:`_PRIVATE` names stores in, as this process names it.

    Args:
      private: Those a private daemon of this process keeps (:func:`hmz.places.private_roots`).
    """
    from hmz.places import cache, config, data, former_homes, state

    roots = [
        ("config", config()),
        ("data", data()),
        ("state", state()),
        ("cache", cache()),
        ("home", Path.home()),
        *(("former", path) for path in former_homes()),
        *private,
    ]
    if sys.platform == "darwin":
        roots.append(("macos", Path.home()))
    return roots


def _listed(roots: Iterable[tuple[str, Path]]) -> Iterable[str]:
    """Each store :data:`_PRIVATE` lists in each directory of its kind, as named."""
    return (str(root / name) for kind, root in roots for name in _PRIVATE.get(kind, ()))


@functools.cache
def _ours() -> tuple[str, ...]:
    """Where the Python running Humanize is, and Humanize itself.

    Read inside every fence, because Humanize's own supervisors run inside it: a turn under a
    provider is a plain cog supervising the CLI. An interpreter uv installed lives
    under the user's home, and a checkout installed in place is wherever it was checked out.
    The interpreter is named as it is run as well as where it leads: a venv's `python` can
    lead through links outside every prefix -- uv's, through the link it keeps for each minor
    version -- and bubblewrap makes again only the links on the way to a path a fence names.
    Resolved once, for the first fence this process draws, which is before any agent of it
    has run: a link an agent changes later, in a directory it may write, leads nowhere new.
    """
    executable = Path(sys.executable).resolve()
    return (
        sys.executable,
        sys.prefix,
        sys.base_prefix,
        sys.exec_prefix,
        sys.base_exec_prefix,
        str(executable.parent.parent),
        # The directory `hmz` is imported from, not `hmz` alone: Python has to list it
        # to find the package, and a checkout installed in place is on `sys.path` as
        # its `src`.
        str(Path(__file__).resolve().parents[3]),
    )


@dataclass(frozen=True, slots=True)
class Fence:
    """What one agent's process tree may reach, and nothing else.

    A path grants everything beneath it. What is in neither grant cannot be opened, listed or
    run; what is in `read` alone can be opened, listed and run and not changed; what is in
    `write` can be changed in every way -- a path in both is in `write`, which is the wider.
    Grants only add to each other: a path beneath a grant is granted at least as much.

    Beneath them, two carve-outs take back what the grants above gave: `keep` holds a path
    to reading, and `deny` keeps it out of reach. A path's level is read from the paths in
    all four that it is at or beneath, the shallowest first: a grant raises it, `keep` holds
    it at most to `read`, `deny` takes it to `none` -- and at one path a carve-out is read
    before a grant, so that a path granted is granted, carved out above it or at it. So the
    deepest says the most, and what is granted beneath a carve-out is granted again: the CLI's
    own state, the minimum every program needs, which no rule a flow says can take away.

    `/` in `write` with nothing carved out is the whole filesystem, and a fence that grants
    that and the network too fences nothing: :attr:`open`, which needs nothing put around the
    CLI at all.

    Drawn from a flow's rules by :meth:`of`, which adds the minimum every program needs to
    run; made wider by :meth:`granting`, and narrower only by :meth:`reading`, which keeps
    that minimum -- a fence that cannot otherwise be narrowed once built is one nobody can
    quietly tighten into a CLI that cannot start.

    Attributes:
      read: Absolute paths that may be read, listed and executed.
      write: Absolute paths that may be read and changed.
      keep: Absolute paths beneath a grant that may be read and not changed, with
        everything beneath them that is not granted again.
      deny: Absolute paths beneath a grant that may not be reached at all, with everything
        beneath them that is not granted again.
      online: Whether the network is unrestricted. False cuts it off below the CLI and leaves
        one way out, a proxy that passes only `hosts`.
      hosts: What that proxy lets through while `online` is False, as an allow-list: an
        exact host, a `*.suffix`, or a `host:port`. Meaningless while `online` is True.
      tmp: A directory of this fence's own for everything the CLI writes as scratch --
        exported as `TMPDIR`, `TMP` and `TEMP`, and where caches the fence would not let it
        write at home are pointed -- or "" for the wrapper to make one for the one run and
        remove it after.
      drawn: The rules it was drawn from, as `(path, access)` with the path anchored at `/`,
        `~` or `.` and the last that holds a path deciding it; or `()` for a fence drawn path
        by path. What another machine draws the same fence again from, around its own
        workdir and home: the paths are this machine's, and the rules are what they mean
        anywhere.
      requested: The writes the rules asked for, including a writable workdir.
      temporary: The temporary directories where the fence is drawn -- :data:`TEMPORARY` and
        the `TMPDIR` there, each as spelled and with its links followed -- whether a writable
        workdir writes them or a rule does: a write of one that Landlock would take back refuses
        the fence, unless a build Humanize shipped to a machine it reaches holds it, which
        reports it like any other withdrawal. A link in one is taken as one a fenced program
        could have made, whatever the fence writes.
      private: Private paths on this machine in addition to the controller's own stores.
      stage: Where a supervisor keeps copies of the program's credentials that it answers
        reads with, on this machine alone: a directory of the agent's own that no other
        agent's fence reaches, granted to write as the scratch is -- or "" for the scratch.
      listen: TCP ports the program may bind while `online` is False: the one exact port a
        CLI that serves itself to its driver over loopback was told to listen on, never 0 and
        never a range. Binding is not a way out -- what is inside still connects to nothing
        but the proxy -- and a port the CLI itself holds before anything it runs has started
        is not one a command inside can take to be reached from outside instead. Bound on
        loopback, like every port while `online` is False. Meaningless while `online` is
        True, when every port may be bound on every address.
    """

    read: tuple[str, ...] = ()
    write: tuple[str, ...] = ()
    keep: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    online: bool = True
    hosts: tuple[str, ...] = ()
    tmp: str = ""
    drawn: tuple[tuple[str, str], ...] = ()
    listen: tuple[int, ...] = ()
    requested: tuple[str, ...] = ()
    temporary: tuple[str, ...] = ()
    private: tuple[str, ...] = ()
    stage: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "requested", _normal(self.requested))
        object.__setattr__(self, "temporary", _normal(self.temporary))
        object.__setattr__(self, "private", _normal(self.private))
        write = _normal(self.write)
        object.__setattr__(self, "write", write)
        object.__setattr__(
            self, "read", tuple(one for one in _normal(self.read) if one not in write)
        )
        deny = _normal(self.deny)
        object.__setattr__(self, "deny", deny)
        object.__setattr__(
            self, "keep", tuple(one for one in _normal(self.keep) if one not in deny)
        )
        object.__setattr__(self, "hosts", tuple(dict.fromkeys(self.hosts)))
        drawn: list[tuple[str, str]] = []
        for rule in self.drawn:
            if len(rule) != 2:  # noqa: PLR2004 -- a path and an access
                raise ValueError(
                    f"a fence's rule is a path and an access, not {rule!r}"
                )
            path, access = rule
            _rank(access)
            drawn.append((_anchored(path), str(access)))
        object.__setattr__(self, "drawn", tuple(drawn))
        object.__setattr__(self, "listen", tuple(dict.fromkeys(self.listen)))
        if self.stage and not Path(self.stage).is_absolute():
            raise ValueError("a fence's stage is an absolute path, or empty")

    @classmethod
    def of(
        cls,
        *,
        rules: Iterable[tuple[str, str]],
        online: bool,
        workdir: str | os.PathLike[str],
        home: str | os.PathLike[str],
        cwd: str | os.PathLike[str] = "",
        hosts: Iterable[str] = (),
        read: Iterable[str | os.PathLike[str]] = (),
        write: Iterable[str | os.PathLike[str]] = (),
    ) -> Fence:
        """The fence a flow's rules come to, with the minimum every program needs to run.

        Each rule is a path and an access, one of :data:`LEVELS`. The path is anchored: `/...`
        is where it says, `~` and `~/...` are under `home`, and `.` and `./...` under the
        workdir -- and under the directory the session works in as well, where that is
        somewhere else. A rule decides its path and everything beneath it, and the last rule
        that holds a path decides it: a later rule takes away every earlier one at or beneath
        where it lands. What is left is put in the fence by longest prefix -- a path written
        in :attr:`write`; one read in :attr:`read`, or in :attr:`keep` beneath one written;
        one kept from in :attr:`deny` beneath one granted, and left out otherwise.

        Then the minimum is added, whatever the rules were: :data:`SYSTEM`, the developer
        directory a Mac's `xcode-select` chose, and the Python Humanize runs on to read,
        :data:`DEVICES` and the GPUs' nodes to write -- each a grant, which a rule carving out
        a path above it does not take back. A workdir that may be
        written writes :data:`TEMPORARY` as well, as a workspace Codex may write does; a home
        that may be written -- by a rule at it or above it, and not only as part of a workdir
        it is inside -- writes whatever the user may change, which for anyone but root is the
        whole filesystem held by its own permissions. Those are granted as the minimum is,
        not as rules: where one of them and a rule's path nest, the deeper decides, and at
        one depth the wider -- so `("/tmp", "none")` leaves `/tmp` written, and
        `("/tmp/x", "none")` keeps `/tmp/x` out of reach.

        Args:
          rules: The rules, as `(path, access)`, in the order they are said.
          online: Whether the network is unrestricted.
          workdir: The workdir, which `.` is.
          home: The home directory of the user the agent runs as, which `~` is; "" for none,
            which leaves out every rule said under it.
          cwd: Where the session works, where that is not the workdir; `.` as well.
          hosts: What the proxy passes while `online` is False.
          read: More paths to read, over the minimum: a CLI's own programs.
          write: More paths to write: a CLI's own state.

        Returns:
          The fence.

        Raises:
          ValueError: If an access is not one of :data:`LEVELS`, or a path is not anchored.
        """
        drawn = tuple((_anchored(path), str(access)) for path, access in rules)
        dots = _normal((workdir, *((cwd,) if cwd else ())))
        homed = _normal((home,))[0] if home else ""
        held = _compiled(drawn, dots=dots, home=homed)
        if untold := next((one for one, _ in held if not one.is_told), None):
            raise ValueError(_untold(untold.said))
        # Preserve the workdir's own grant if Landlock must drop a wider
        # write, for example when the workdir is below the system temp.
        written = {dot: _deepest(held, Judged.of(dot)) == WRITE for dot in dots}
        writing = [dot for dot in dots if written[dot]]
        requested = tuple(writing)
        temporary = _temporary()
        if written[dots[0]]:
            writing.extend(temporary)
        # The home written as the home, and not as a workdir it happens to be inside.
        users = [one for one in drawn if one[0].partition("/")[0] != _WORKDIR]
        homed_is = Judged.of(homed) if homed else None
        if (
            homed_is is not None
            and _deepest(held, homed_is) == WRITE
            and _deepest(_compiled(users, dots=dots, home=homed), homed_is) == WRITE
        ):
            writing.extend(_users())
        # Granted before the rules are set against them, so that a rule carves out what it
        # holds beneath them and loses to them at their own path: the deeper decides, and at
        # one depth the wider.
        fence = cls(
            online=online,
            hosts=tuple(hosts),
            drawn=drawn,
            requested=requested,
            temporary=temporary,
        ).granting(write=writing)
        reading = (*SYSTEM, *_developer(), *_ours(), *read)
        writing = (*_written(), *write)
        besides = [
            way
            for one in (*reading, *writing)
            for way in _ways_to(Judged.of(_normal((one,))[0]))
        ]
        return fence._at(held, besides).granting(  # noqa: SLF001 -- its own class's
            read=reading, write=writing
        )

    def _at(self, held: list[_Laid], besides: Sequence[Judged]) -> Fence:
        """This fence with each path compiled rules land on held at their access.

        Shallowest first, so that each is set against what those above it already gave: a
        level wider than that is granted and one narrower carved out. Keep explicit
        writes even under another write that Landlock may have to withdraw. What a rule keeps
        out of reach beneath one of `besides`, granted whatever the rules, is carved out of
        that too.
        """

        def is_shut(is_: Judged, want: int) -> bool:
            # Whether what comes by way of a volume, as this does, is held to less there.
            way = is_.way()
            return any(_rank(access) < want for one, access in held if one in way)

        def is_opened(is_: Judged) -> bool:
            # Beneath, and not there itself: at one path the grant decides.
            return any(
                way != one and way.is_under(one)
                for way in _ways_to(is_)
                for one in besides
            )

        read, write = list(self.read), list(self.write)
        keep, deny, requested = list(self.keep), list(self.deny), list(self.requested)
        levels = self.levels()
        for is_, access in sorted(held, key=lambda one: one[0].depth()):
            want = _rank(access)
            now, most = levels.rank(is_), levels.most(is_)
            path = is_.said
            if not is_.is_told:
                # Nothing tells what it holds: carved out, so that the fence is refused.
                deny.append(path)
                levels.carve(is_, 0)
            elif LEVELS[want] == WRITE:
                requested.append(path)
                write.append(path)
                levels.grant(is_, 2)
            elif levels.writes(is_):
                # Written at that very path, which a carve-out there could not take back.
                continue
            elif LEVELS[want] == READ:
                if want > now or is_shut(is_, want):
                    read.append(path)
                    levels.grant(is_, 1)
                if want < most:
                    keep.append(path)
                    levels.carve(is_, 1)
            elif want < most or is_opened(is_):
                deny.append(path)
                levels.carve(is_, 0)
        return dataclasses.replace(
            self,
            read=tuple(read),
            write=tuple(write),
            keep=tuple(keep),
            deny=tuple(deny),
            requested=tuple(requested),
        )

    def beside(self, path: str | os.PathLike[str], *, home: str) -> Fence:
        """This fence with another directory drawn as its workdir is, too.

        The rules :attr:`drawn` says, read with `.` at `path`: the access `.` has, at `path`,
        and every rule beneath `.`, beneath it -- each granted or carved out against what this
        fence already gives there. What another directory that is the workdir to the agent is
        drawn with: a second directory a target exports, a mirror of the workspace.

        Args:
          path: The directory.
          home: The home `~` is, for a rule under it that holds `path`; "" for none.

        Returns:
          The fence, which is this one for a fence drawn path by path.
        """
        if not self.drawn:
            return self
        (at,) = _normal((path,))
        homed = _normal((home,))[0] if home else ""
        held = _compiled(self.drawn, dots=(at,), home=homed)
        is_ = Judged.of(at)
        beneath = [
            (one, access)
            for one, access in held
            if one.is_under(is_) or not one.is_told
        ]
        level = _deepest(held, is_)
        for index, (one, _) in enumerate(beneath):
            if one.is_surely(is_):
                beneath[index] = (one, level)
                break
        else:
            beneath.append((is_, level))
        # Drawn over what is granted whatever the rules.
        return self._at(beneath, ())

    @property
    def standing(self) -> tuple[tuple[str, str], ...]:
        """The rules it was drawn from that no later one takes away, wherever it is drawn.

        A later rule takes an earlier one away where it is at it or above it from the same
        anchor, or is `/`, which is above everything. `~` and `.` are not weighed against
        each other: the workdir is inside the home on one machine and not on another.
        """
        return tuple(
            (path, access)
            for index, (path, access) in enumerate(self.drawn)
            if not any(
                later == _ROOT
                or (
                    later.partition("/")[0] == path.partition("/")[0]
                    and _under(path, later)
                )
                for later, _ in self.drawn[index + 1 :]
            )
        )

    @property
    def outward(self) -> bool:
        """Whether a rule it was drawn from lets anything but the workdir be written."""
        return any(
            access == WRITE and path.partition("/")[0] != _WORKDIR
            for path, access in self.standing
        )

    @property
    def writes(self) -> bool:
        """Whether this fence lets anything be written that a flow's rules said may be.

        What a driver reads off the fence to tell its CLI what it may do: a fence that writes
        nothing is one whose CLI's file-writing tools are withheld, its shell kept -- the fence
        refuses any write the shell attempts -- and one that writes somewhere is one whose CLI
        is given every tool, the fence holding where the writes land. Read off the paths it
        writes beyond the minimum every program needs, which are devices and not anybody's
        files -- the rules as they land on the machine it was drawn on, where a later rule
        under `~` or at an absolute path takes back a write under `.` it is above -- and, for
        a fence drawn from rules, off the rules that stand (:attr:`standing`) as well, so that
        what is written besides a write a later rule takes back is not the grant writing.
        """
        minimum = _normal(_written())
        return any(path not in minimum for path in self.write) and (
            not self.drawn or any(access == WRITE for _, access in self.standing)
        )

    def protection(self, *, supervised: bool = False) -> tuple[Fence, dict[str, str]]:
        """The effective grants, and each write withdrawn with the store behind it.

        Helpers acting outside the wall must use the same policy as the
        program inside it. A locally supervised mirror always uses Landlock.
        Only the rules cross to a target, which resolves its own stores.
        """
        held, withdrawn, *_ = forecast(self, supervised=supervised)
        return held, withdrawn

    def reading(self) -> Fence:
        """This fence with nothing written but the minimum every program needs to run.

        Every path it writes is read instead, and every rule it was drawn from that writes
        reads: the read-only twin of it, which reaches what it reaches and changes nothing --
        what a side conversation about an agent is held to, whatever that agent may write.
        The devices of :data:`DEVICES` and the GPUs' nodes stay written, as :meth:`of` writes
        them whatever the rules say, and the carve-outs, the network, the hosts, the ports and
        the scratch directory stay as they are; nothing is asked to be written. What the CLI
        itself writes -- its state, its account -- coganchor grants where it spawns it, as it
        does for every fence, and never its own program.

        Returns:
          The twin, for which :attr:`writes` is False.
        """
        minimum = _normal(_written())
        return dataclasses.replace(
            self,
            read=(*self.read, *(one for one in self.write if one not in minimum)),
            write=tuple(one for one in self.write if one in minimum),
            requested=(),
            drawn=tuple(
                (path, READ if access == WRITE else access)
                for path, access in self.drawn
            ),
        )

    @property
    def open(self) -> bool:
        """Whether this fences nothing at all: the whole filesystem to write, and the network."""
        return self.online and os.sep in self.write and not (self.keep or self.deny)

    @property
    def everything(self) -> bool:
        """The same as :attr:`open`, under the name a reader of "grants everything" looks for."""
        return self.open

    def granting(
        self,
        *,
        read: Iterable[str | os.PathLike[str]] = (),
        write: Iterable[str | os.PathLike[str]] = (),
        hosts: Iterable[str] = (),
        listen: Iterable[int] = (),
    ) -> Fence:
        """This fence with more let through.

        A path granted here is granted whatever is carved out above it, being the deeper.

        Args:
          read: Paths to read as well.
          write: Paths to write as well.
          hosts: Hosts the proxy passes as well.
          listen: TCP ports that may be bound as well.

        Returns:
          The wider fence, which is this one where nothing was named.
        """
        return dataclasses.replace(
            self,
            read=(*self.read, *_normal(read)),
            write=(*self.write, *_normal(write)),
            hosts=(*self.hosts, *hosts),
            listen=(*self.listen, *listen),
        )

    def without(self, *, filesystem: bool = False, network: bool = False) -> Fence:
        """What is left to fence from outside once part of it is fenced some other way.

        What a driver whose CLI enforces part of this fence itself returns from
        :meth:`hmz.coganchor.agents.AgentBase.natively`: the filesystem taken off leaves the
        whole of it writable here, carve-outs and all, and the network taken off leaves it
        online here. Both taken off leaves a fence that is :attr:`open`, which puts nothing
        around the CLI.

        Args:
          filesystem: Whether the paths are enforced elsewhere.
          network: Whether the network is.

        Returns:
          The remainder.
        """
        if not filesystem:
            return dataclasses.replace(self, online=self.online or network)
        return dataclasses.replace(
            self,
            read=(),
            write=(os.sep,),
            keep=(),
            deny=(),
            online=self.online or network,
            drawn=((_ROOT, WRITE),) if self.drawn else (),
        )

    def level(self, path: str | os.PathLike[str]) -> str:
        """How much of a path this fence grants, carve-outs and all.

        Read off the paths in all four it is at or beneath, each as the system judges it
        (:class:`~hmz.coganchor.fence.judged.Levels`).

        Args:
          path: The path, which is taken as it is written: a link in it is not followed.

        Returns:
          One of :data:`LEVELS`.
        """
        (held,) = _normal((path,))
        return LEVELS[self.levels().asked(Judged.of(held))]

    def levels(self) -> Levels:
        """What the levels of this fence are read off, each of its paths judged once.

        Kept by whoever asks of many paths, as the paths are judged as the disk is now.
        """
        return _levels_of(self.deny, self.keep, self.read, self.write)

    def judged(self) -> Fence:
        """This fence with each path as the system judges it, and each carve-out as said too.

        Which can only deny more: what is carved out on the way a grant was said by gives way
        to it by that alone. The same fence as it was on every system but a Mac.

        Raises:
          ValueError: Where the system does not say by what it judges one that is carved out:
            nothing could hold what is there.
        """

        def is_(one: str) -> Judged:
            return Judged.of(_normal((one,))[0])

        cuts = [is_(one) for one in (*self.keep, *self.deny)]

        def granted(paths: tuple[str, ...]) -> tuple[str, ...]:
            judged: list[str] = []
            for one in map(is_, paths):
                judged.append(one.at)
                if any(way in cuts for way in one.way()):
                    judged.append(one.said)
            return tuple(judged)

        def carved(paths: tuple[str, ...]) -> tuple[str, ...]:
            judged: list[str] = []
            for one in map(is_, paths):
                if not one.is_told:
                    raise ValueError(_untold(one.said))
                judged.extend((one.at, one.said))
            return tuple(judged)

        return dataclasses.replace(
            self,
            read=granted(self.read),
            write=granted(self.write),
            keep=carved(self.keep),
            deny=carved(self.deny),
            requested=granted(self.requested),
            temporary=granted(self.temporary),
            private=granted(self.private),
            tmp=is_(self.tmp).at if self.tmp else "",
        )

    def allows(self, path: str | os.PathLike[str], *, write: bool = False) -> bool:
        """Whether a path is inside what this fence grants, and not carved out of it.

        Args:
          path: The path, which is taken as it is written: a link in it is not followed.
          write: Whether it is to be written as well as read.

        Returns:
          Whether its :meth:`level` is at least that.
        """
        (held,) = _normal((path,))
        return self.levels().asked(Judged.of(held)) >= (2 if write else 1)

    def outside(self, *, write: bool) -> Callable[[str], bool]:
        """Whether a path, every link in it followed, is inside what this fence grants.

        What Humanize asks before it reads or writes for an agent outside its fence
        (:func:`hmz.coganchor.agents.base._within`): each root also where this fence reaches
        it, its scratch among what it writes, and each carve-out also where it resolves, which
        can only keep out more. Each path as the system judges it, once for the whole fence;
        where the system does not say where a carve-out is, nothing is reached.

        Args:
          write: Whether the path is to be written, rather than read.

        Returns:
          The test, which takes an absolute path.
        """
        try:
            fence = self.judged()
        except ValueError:
            return lambda _path: False

        def reached(roots: tuple[str, ...]) -> list[str]:
            held = list(roots)
            for root in roots:
                # And as the fence reaches it: a root kept elsewhere through a link holds where
                # it leads, unless that is a link the agent could have made, which leads nowhere.
                with contextlib.suppress(ValueError, OSError):
                    fd, at = fence.reach(root)
                    if fd is not None:
                        os.close(fd)
                    held.append(at)
            return held

        writes = (*fence.write, fence.tmp) if fence.tmp else fence.write
        seen = dataclasses.replace(
            fence,
            read=tuple(reached(fence.read)),
            write=tuple(reached(writes)),
            keep=(*fence.keep, *(os.path.realpath(one) for one in fence.keep)),
            deny=(*fence.deny, *(os.path.realpath(one) for one in fence.deny)),
        )
        levels = seen.levels()
        least = 2 if write else 1
        return lambda path: levels.asked(Judged.of(os.path.realpath(path))) >= least

    def reach(self, path: str, *, make: bool = False) -> tuple[int | None, str]:
        """Reaches a path this fence writes from `/`, one name at a time, as checked.

        A symbolic link is followed only where no fenced program could have made it: in a
        directory that neither this fence writes, nor holds one it writes, nor is one of its
        temporary directories -- those it names and this process's -- or the scratch, told by
        device and inode, however it is spelled. So `~/.claude` kept elsewhere through a link in
        a home the fence does not write is followed, while a scratch or a state directory an
        earlier turn replaced with a link out of the wall is refused. A fence that writes `/`
        follows every link -- but where it carves something out, a link made anywhere could lead
        into that, so what it leads to has to be what this fence writes, as it is spelled once
        reached.

        Args:
          path: The absolute path.
          make: Whether to make what is missing on the way, `0700`.

        Returns:
          A descriptor holding what was reached (`O_PATH`, on Linux only), or None where this
          machine has no `O_PATH` or the last name is not there; and the path it was reached
          at, links followed -- or would be, where it is not there yet and this machine
          grants a name (a Mac).

        Raises:
          ValueError: If it leads through a link a fenced program could have made, or for a
            fence that writes `/` and carves something out of it, to what it does not write.
          OSError: If it cannot be reached: missing short of the last name, not made, where
            this machine grants only what is there (Linux); past a file; or not searchable.
        """
        fd, at = self._reach(path, make=make)
        if (
            os.sep in self.write
            and (self.keep or self.deny)
            and not self.levels().allows(Judged.of(at), write=True)
        ):
            if fd is not None:
                os.close(fd)
            raise ValueError(
                f"{path}: it leads to {at}, which is carved out of this fence"
            )
        return fd, at

    def _reach(self, path: str, *, make: bool) -> tuple[int | None, str]:
        """:meth:`reach`, less what it asks of where it led."""
        todo = _names(path)
        at: list[str] = []
        fd = os.open(os.sep, _SEARCH)
        chain = [_identity(os.fstat(fd))]
        links = 0
        try:
            while todo:
                name = todo.pop(0)
                if name == "..":
                    if at:
                        fd = _swapped(fd, os.open("..", _SEARCH, dir_fd=fd))
                        at.pop()
                        chain.pop()
                    continue
                try:
                    held = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    if not make:
                        # Landlock grants only what is there; Seatbelt, a name to be made.
                        if todo and hasattr(os, "O_PATH"):
                            raise
                        return None, os.path.normpath(Path(os.sep, *at, name, *todo))
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(name, 0o700, dir_fd=fd)
                    todo.insert(0, name)
                    continue
                if stat.S_ISLNK(held.st_mode):
                    if os.sep not in self.write and self._written(chain):
                        through = (
                            "it is a link"
                            if not todo and not links
                            else f"it leads through {Path(os.sep, *at, name)}, a link"
                        )
                        raise ValueError(
                            f"{path}: {through} where a fenced program could have made "
                            "one, which no fence follows to write"
                        )
                    links += 1
                    if links > _LINKS:
                        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
                    led = os.readlink(name, dir_fd=fd)
                    if led.startswith(os.sep):
                        fd = _swapped(fd, os.open(os.sep, _SEARCH))
                        at, chain = [], chain[:1]
                    todo[:0] = _names(led)
                    continue
                if not todo:
                    return _held(name, fd, held), str(Path(os.sep, *at, name))
                # Not following a link swapped in since it was looked at: that fails here.
                fd = _swapped(
                    fd,
                    os.open(name, _SEARCH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd),
                )
                at.append(name)
                chain.append(_identity(os.fstat(fd)))
            return _held(".", fd, os.fstat(fd)), str(Path(os.sep, *at))
        finally:
            os.close(fd)

    def _written(self, chain: Iterable[tuple[int, int]]) -> bool:
        """Whether a fenced program could change a directory, given it and those above it.

        The directories it writes, its temporary directories whatever it writes -- those it
        names and this process's -- and its scratch, looked up as they stand now, a root made
        since included.
        """
        written: set[tuple[int, int]] = set()
        for root in (
            *self.write,
            *self.temporary,
            *_temporary(),
            *((self.tmp,) if self.tmp else ()),
        ):
            with contextlib.suppress(OSError):
                written.add(_identity(Path(root).stat()))
        return any(one in written for one in chain)

    def dumps(self) -> str:
        """This fence as JSON, which is the fence object a turn is held to."""
        fields = dataclasses.asdict(self)
        for name in ("requested", "temporary", "private", "stage"):
            if not fields[name]:
                del fields[name]
        return json.dumps(fields, separators=(",", ":"))

    @classmethod
    def loads(cls, said: str) -> Self:
        """A fence out of what :meth:`dumps` wrote.

        Args:
          said: The JSON.

        Returns:
          The fence.

        Raises:
          ValueError: If it is not a fence: not JSON, not an object, or with a field that is
            not a fence's or of the wrong kind.
        """
        loaded: object = json.loads(said)
        if not isinstance(loaded, dict):
            raise ValueError("a fence is a JSON object")  # noqa: TRY004 -- a bad policy
        held = cast("dict[str, Any]", loaded)
        names = {one.name for one in dataclasses.fields(cls)}
        if unknown := set(held) - names:
            raise ValueError(f"not a fence's: {', '.join(sorted(unknown))}")
        for name in (
            "read",
            "write",
            "keep",
            "deny",
            "hosts",
            "requested",
            "temporary",
            "private",
        ):
            listed: object = held.get(name, [])
            if not isinstance(listed, list) or not all(
                isinstance(one, str) for one in cast("list[object]", listed)
            ):
                raise ValueError(f"a fence's {name} is a list of strings")
            held[name] = tuple(cast("list[str]", listed))
        ports: object = held.get("listen", [])
        if not isinstance(ports, list) or not all(
            type(one) is int for one in cast("list[object]", ports)
        ):
            raise ValueError("a fence's listen is a list of ports")
        held["listen"] = tuple(cast("list[int]", ports))
        rules: object = held.get("drawn", [])
        if not isinstance(rules, list) or not all(
            isinstance(one, list)
            and len(cast("list[object]", one)) == 2  # noqa: PLR2004 -- a path and an access
            and all(isinstance(part, str) for part in cast("list[object]", one))
            for one in cast("list[object]", rules)
        ):
            raise ValueError("a fence's drawn is a list of [path, access]")
        held["drawn"] = tuple(
            (str(path), str(access)) for path, access in cast("list[list[str]]", rules)
        )
        if not isinstance(held.get("online", True), bool):
            raise ValueError("a fence's online is true or false")  # noqa: TRY004
        for name in ("tmp", "stage"):
            if not isinstance(held.get(name, ""), str):
                raise ValueError(f"a fence's {name} is a path")  # noqa: TRY004
        return cls(**held)


def _levels_of(
    deny: tuple[str, ...],
    keep: tuple[str, ...],
    read: tuple[str, ...],
    write: tuple[str, ...],
) -> Levels:
    """The levels these paths come to, each judged once."""

    def judged(paths: tuple[str, ...]) -> list[Judged]:
        return [Judged.of(one) for one in paths]

    return Levels.of(judged(deny), judged(keep), judged(read), judged(write))


def confined(
    rules: Iterable[tuple[str, str]], *, online: bool, home: str | os.PathLike[str]
) -> bool:
    """Whether a fence drawn from these rules holds something wherever it is drawn but at `/`.

    A fence holds nothing (:attr:`Fence.open`) only where the network is on, nothing is carved
    out, and `/` is written. :meth:`Fence.of` writes `/` where a rule that is not of `.` writes
    it; where such a rule writes the home, which writes whatever the user may change
    (:func:`_users`); where the workdir is written, which writes the temporary directories
    (:func:`_temporary`), `TMPDIR` among them; and where a rule of `.` is drawn at `/` itself. A
    rule of `.` lands at or beneath its workdir, and takes away what it lands on. So where the
    network is cut, or no temporary directory is `/` and the rules that are not of `.` write
    neither `/` nor a home that writes it, no workdir but `/` gets a fence that holds nothing.

    Args:
      rules: The rules, as :meth:`Fence.of` takes them.
      online: Whether the network is unrestricted.
      home: The home directory of the user the agent runs as; "" for none.

    Returns:
      True where every fence drawn from them at a workdir other than `/` holds something.

    Raises:
      ValueError: If an access is not one of :data:`LEVELS`, or a path is not anchored.
    """
    if not online:
        return True
    if _ROOT in _temporary():
        return False
    drawn = [(_anchored(path), str(access)) for path, access in rules]
    users = [one for one in drawn if one[0].partition("/")[0] != _WORKDIR]
    homed = _normal((home,))[0] if home else ""
    held = _compiled(users, dots=(), home=homed)
    if _deepest(held, Judged.of(_ROOT)) == WRITE:
        return False
    return not (
        homed and _deepest(held, Judged.of(homed)) == WRITE and _ROOT in _users()
    )


def unconfined(
    rules: Iterable[tuple[str, str]], *, online: bool, home: str | os.PathLike[str]
) -> bool:
    """Whether a fence drawn from these rules holds nothing wherever it is drawn.

    Where the network is on, `/` is written by a rule that is not of `.`, and every rule
    writes: :meth:`Fence.of` then writes `/` at every workdir and carves nothing out, so the
    fence is :attr:`Fence.open` wherever it is drawn. Some grants open everywhere are not
    said so -- one whose home written writes `/` -- which is never one said so wrongly.

    Args:
      rules: The rules, as :meth:`Fence.of` takes them.
      online: Whether the network is unrestricted.
      home: The home directory of the user the agent runs as; "" for none.

    Raises:
      ValueError: If an access is not one of :data:`LEVELS`, or a path is not anchored.
    """
    drawn = [(_anchored(path), str(access)) for path, access in rules]
    for _, access in drawn:
        _rank(access)
    if not online or any(access != WRITE for _, access in drawn):
        return False
    users = [one for one in drawn if one[0].partition("/")[0] != _WORKDIR]
    homed = _normal((home,))[0] if home else ""
    return _deepest(_compiled(users, dots=(), home=homed), Judged.of(_ROOT)) == WRITE


def enforceable(*, net: bool) -> bool:
    """Whether this host can put a fence around a process at all.

    Args:
      net: Whether the fence cuts the network as well as the filesystem.

    Returns:
      What the controller says this machine can fence, with the backend this machine's
      settings choose (:func:`chosen`): on a Mac, whether Seatbelt can be applied here, which
      holds the network as well as the filesystem; on Linux, whether Landlock is here -- at an
      ABI that governs TCP where `net` is asked for, with the socket filter that shuts every
      other protocol loadable beside it, and a supervisor able to keep a listener on loopback
      -- or bubblewrap can create a PID namespace and mount a fresh `/proc` in it, plus
      a network namespace where `net` is asked for. False where there is no `coganchor`
      for this machine, or it could not say.
    """
    try:
        held = able(chosen())
    except OSError:
        return False
    return held.net if net else held.fs


def landlocked(*, net: bool) -> bool:
    """Whether this host can put a fence around a process with Landlock.

    What a supervised agent is walled in with wherever it runs, being traced on Linux and
    nowhere else -- whatever `sandbox.backend` says.

    Args:
      net: Whether the fence cuts the network as well as the filesystem.

    Returns:
      Whether this is Linux and the controller says Landlock can.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        held = able(LANDLOCK)
    except OSError:
        return False
    return held.net if net else held.fs


class Able(NamedTuple):
    """What this machine can fence with a backend, as the controller says it (`fence.able`).

    Indexed as whether it can fence the filesystem, then the network as well.

    Attributes:
      fs: Whether it can fence the filesystem.
      net: Whether it can cut the network as well.
      fs_missing: Why it cannot fence the filesystem, as the controller says it (`missing`):
        what each backend it tries needs and what this machine lacks of it; "" where it can,
        or the controller does not say, as one from before it said so does not.
      net_missing: The same, for cutting the network as well.
    """

    fs: bool
    net: bool
    fs_missing: str = ""
    net_missing: str = ""


@functools.cache
def able(sandbox: str = AUTO) -> Able:
    """What this machine can fence, as the controller (`fence.able`) says it of no policy.

    Asked once per process and backend where it was answered: a kernel's Landlock does not
    come or go while a process runs, and what a refusal says this machine lacks is read off
    the same answer as whether it refuses (:func:`needs`). Where it could not be asked, it is
    asked again the next time, since a build made since or a machine less loaded may answer.

    Args:
      sandbox: The backend asked about, as :func:`chosen` says one.

    Returns:
      Whether it can fence the filesystem, and the network as well, and why not where not.

    Raises:
      OSError: If there is no `coganchor` for this machine, or it could not say.
    """
    said = _asked(sandbox=sandbox)
    missing = said.get("missing")
    told = cast("dict[str, Any]", missing) if isinstance(missing, dict) else {}
    fs_missing, net_missing = told.get("fs"), told.get("net")
    return Able(
        fs=said.get("fs") is True,
        net=said.get("net") is True,
        fs_missing=fs_missing if isinstance(fs_missing, str) else "",
        net_missing=net_missing if isinstance(net_missing, str) else "",
    )


def chosen() -> str:
    """The backend this machine's settings ask for: `sandbox.backend`, read as :data:`AUTO`.

    Read where Humanize runs and passed to the fence it puts up here: a machine a turn lands
    on is passed nothing, and chooses for itself.

    Returns:
      :data:`LANDLOCK` or :data:`BWRAP` where it names one, and :data:`AUTO` otherwise.
    """
    said = _sandbox().get("backend")
    return said if said in (LANDLOCK, BWRAP) else AUTO


def natives() -> frozenset[str]:
    """The CLIs this machine's settings hand their own fence to: `sandbox.native`.

    Each is held by its own sandbox rather than from outside, where its driver can say the
    fence to that sandbox (:meth:`hmz.coganchor.agents.AgentBase.natively`) -- which holds
    the commands the CLI runs and nothing else, so that this is the person at the machine
    trading what the fence holds for something they asked for, never a default.

    Returns:
      The harness kinds named, each a string; anything else in the list is left out.
    """
    said = _sandbox().get("native")
    if not isinstance(said, list):
        return frozenset()
    return frozenset(one for one in cast("list[object]", said) if isinstance(one, str))


def _sandbox() -> dict[str, Any]:
    """`sandbox` out of this machine's settings, or nothing where it is not a mapping."""
    from hmz import settings

    said = settings.read().get("sandbox")
    return cast("dict[str, Any]", said) if isinstance(said, dict) else {}


def bubblewrap_needs(*, net: bool) -> str:
    """What bubblewrap needs on either machine, including network isolation if requested."""
    return "bubblewrap (bwrap) with a private PID namespace and a fresh /proc mount" + (
        ", plus a private network namespace" if net else ""
    )


def needs(*, net: bool, sandbox: str = "") -> str:
    """What a host that cannot put a fence up needs, as a refusal says it.

    Each backend `sandbox` tries, what it needs and what this machine lacks of it, as the
    controller says it (`missing`) in the answer that says whether it can (:func:`able`). A
    controller from before it said so is answered with what each backend needs alone.

    Args:
      net: Whether the fence cuts the network as well as the filesystem.
      sandbox: The backend it is put up with, :data:`LANDLOCK` or :data:`BWRAP`; "" for the
        one this machine's settings choose (:func:`chosen`).

    Returns:
      The facility this machine lacks: `coganchor` itself where there is none here, which is
      what every fence is put up by; a controller that answers, where it did not, and what
      failed; and on a Mac, Seatbelt.
    """
    from hmz.coganchor import binary

    if binary.found() is None:
        return (
            "a coganchor built for this machine: build coganchor/, or name a "
            f"build in the setting {binary.VARIABLE}"
        )
    if sys.platform == "darwin":
        return "Seatbelt, which a process already inside a sandbox cannot apply"
    asked = sandbox or chosen()
    try:
        held = able(asked)
    except OSError as why:
        return f"a coganchor controller that answers ({why})"
    missing = held.net_missing if net else held.fs_missing
    if missing:
        return missing
    landlock = (
        "Landlock ABI 4 (Linux 6.7 or later) and seccomp to cut the network"
        if net
        else (
            "Landlock ABI 3 (Linux 6.2 or later, with landlock in its lsm= list) "
            "and seccomp"
        )
    )
    bwrap = bubblewrap_needs(net=net)
    return {LANDLOCK: landlock, BWRAP: bwrap}.get(asked, f"{landlock}, or {bwrap}")


def unheld(fence: Fence) -> str | None:
    """Why this machine cannot hold what a fence carves out of its grants, if it cannot.

    Landlock only allows, so a carve-out is held by granting what is around it instead, which
    needs every directory above it listed; asked of the controller (`fence.able`) with the fence,
    before a turn is spawned rather than as it is. Seatbelt carves out of a grant itself, and
    a Mac is never asked.

    Args:
      fence: The fence.

    Returns:
      What stops it, as `coganchor` says it; or None where it holds every carve-out, or the
      fence carves nothing out.
    """
    if not (fence.keep or fence.deny) or sys.platform == "darwin":
        return None
    try:
        said = _asked(policy=fence, sandbox=chosen())
    except OSError as why:
        return str(why)
    why = said.get("unheld")
    return why if isinstance(why, str) else None


def _asked(
    *, policy: Fence | None = None, sandbox: str, supervised: bool = False
) -> dict[str, Any]:
    """What the controller says this machine can fence (`fence.able`).

    `supervised` says the policy walls a supervised agent in, which Landlock alone holds: a
    refusal then names no other backend.

    Raises:
      OSError: If there is no `coganchor` for this machine, or it could not say.
    """
    from hmz.coganchor import binary, controller

    if binary.found() is None:
        raise FileNotFoundError(errno.ENOENT, "no coganchor is built for this machine")
    if policy is not None:
        # Every store of this caller's, judged by `coganchor` where the policy's links lead:
        # a grant through a link reaches a store that its name does not.
        policy = dataclasses.replace(
            policy, private=(*policy.private, *_private_paths())
        )
    return controller.shared().fence_able(
        policy=json.loads(policy.dumps()) if policy is not None else None,
        sandbox=sandbox,
        supervised=supervised,
    )


def forecast(
    fence: Fence, *, supervised: bool = False, sandbox: str = ""
) -> tuple[Fence, dict[str, str], bool, dict[str, str]]:
    """:meth:`Fence.protection`, with what else Landlock costs the fence where it holds it.

    Whether it withholds the fence's pseudo-terminals: a fence that writes `/dev/pts` and that
    Landlock, holding it, can give no pseudo-terminals of its own, as the controller says
    (`fence.able`'s `terminals`). A fence put up inside a Landlock fence keeps that fence's,
    none where it has none, and is never said to be withheld them. And the writes it takes
    apart to keep a program to reading beneath them, which then take no new entries
    (`fence.able`'s `apart`). The fence is put up with `sandbox`, or "" for the backend this
    machine's settings choose (:func:`chosen`); a locally supervised mirror always with
    Landlock.

    Returns:
      The effective grants, the writes lost to them with the store behind each, whether
      Landlock withholds the fence's pseudo-terminals, and the writes it takes apart with
      the first path kept beneath each.

    Raises:
      OSError: If the fence cannot be held here, or the controller returned no fence.
    """
    if fence.open:
        return fence, {}, False, {}
    answer = _asked(
        policy=fence,
        sandbox=LANDLOCK if supervised else sandbox or chosen(),
        supervised=supervised,
    )
    if why := answer.get("unheld"):
        raise OSError(str(why))
    if "policy" not in answer:
        raise OSError("the controller did not return a protected fence")
    return (
        Fence.loads(json.dumps(answer["policy"])),
        answer.get("readonly", {}),
        answer.get("terminals") is False,
        answer.get("apart", {}),
    )


def inside(argv: Sequence[str], fence: Fence, *, sandbox: str = "") -> Launch:
    """A program, put inside a fence by the controller that starts it.

    Args:
      argv: The program and its arguments, or a launch already holding it under more.
      fence: The fence.
      sandbox: The backend it is put up with, :data:`LANDLOCK` or :data:`BWRAP`; "" for the one
        this machine's settings choose (:func:`chosen`).

    Returns:
      The launch, with the fence.
    """
    from hmz.coganchor.launch import Launch

    return Launch.of(argv).fenced(fence, sandbox=sandbox)
