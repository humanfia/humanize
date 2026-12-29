"""Keeping a copy here of what a CLI on another machine logs its sessions to.

A turn whose CLI runs on this machine keeps its sessions in the run's own directory, answered
there by the supervisor. A turn whose CLI runs on another machine cannot: the target's own CLI
(`native`), and a CLI under a harness put on a machine of its own, both write their sessions
under their home on *that* machine, which nothing of this one's reaches. So the files each such
session is logged to are copied here as they grow, laid out as the run's directory lays out a
kept one, and the run reads its sessions where it always does.

Down the road a command already takes to that machine -- `ssh`, `docker exec`, `srun` -- one
short command at a time: one lists what the session has logged and how long each file is, and
one reads what has been appended since the last copy. Nothing is held open between the two and
nothing new is put on the machine.

The CLI there may change its home as it likes, and these commands run outside its fence: so a
file is listed and read only where neither it nor a directory on the way to it from the home is
a link -- its directory entered and held, as the kernel says where it is, and the file opened
there told by its device and inode from what its name is then -- and a home a turn moved into its
own directory is entered only where it is no link. Here, a copy is written only through no link:
the run's directory of sessions is one an agent's fence may write. And only what the session's
globs name is copied, whatever else a listing holds.
"""

from __future__ import annotations

import contextlib
import errno
import fnmatch
import logging
import os
import re
import stat
import subprocess
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.backends import Profile
    from hmz.coganchor.transport import Road

__all__ = [
    "EVERY",
    "HOST_SPECIFIC_ENV",
    "HOST_SPECIFIC_PREFIXES",
    "Tail",
    "road",
    "roots",
]

log = logging.getLogger(__name__)

#: Environment variables that describe the machine a turn is started from and do not cross to
#: the machine its commands run on, which `coganchor anchor` composes their environment
#: without: everything else the agent set (API keys, GIT_*, project variables) passes through,
#: layered on top of that machine's own. And so a CLI's home named by one of them is not one
#: the target's own CLI is told.
HOST_SPECIFIC_ENV = frozenset(
    {
        "DISPLAY",
        "HOME",
        "HOSTNAME",
        "HOSTTYPE",
        "LOGNAME",
        "MACHTYPE",
        "MAIL",
        "OLDPWD",
        "OSTYPE",
        "PATH",
        "PWD",
        # The login session a macOS client opened, which names a session of that machine's
        # security server and does not exist on another.
        "SECURITYSESSIONID",
        "SHELL",
        "SHLVL",
        "TEMP",
        "TMP",
        "TMPDIR",
        "USER",
        "WAYLAND_DISPLAY",
        "_",
    }
)

#: Prefixes of variables that are host-specific or belong to coganchor itself.  ``DYLD_`` is
#: macOS's ``LD_``: ``DYLD_INSERT_LIBRARIES`` is its ``LD_PRELOAD`` and ``DYLD_LIBRARY_PATH``
#: its ``LD_LIBRARY_PATH``, so a client's copy would name libraries of the client's on a
#: target that has its own.  ``Apple``, ``XPC_`` and ``__CF`` are what a macOS client's
#: launchd session puts in the environment -- sockets under its own per-session temporary
#: directory, and the encoding and uid its login was opened with -- each of which names that
#: machine and not the target.
HOST_SPECIFIC_PREFIXES = (
    "Apple",
    "DYLD_",
    "HUMANIZE_",
    "LD_",
    "SSH_",
    "XDG_",
    "XPC_",
    "__CF",
)

#: How often a session's logs are copied while it is open, in seconds: often enough to read a
#: run as it goes, seldom enough that the commands doing it are nothing beside the turn.
EVERY = 2.0

#: How long one of those commands may take before the copy is left for the next one.
_ASKING = 30.0

#: The most of one log one read takes, so that a long one is read in pieces each in time.
_MOST = 8 << 20

#: How many reads the last copy of a session may take before leaving the rest.
_ROUNDS = 64

#: What a log of lines is named, which is copied as it grows; any other is written in place.
_LINES = ".jsonl"

#: Into the CLI's home on that machine, as the turn found it: the value the turn was given
#: (`$4`), else the one that machine's variable (`$1`) holds -- under `$3` -- else the default
#: under that machine's own home (`$2`). A home that is not there is a session with no logs; a
#: home a turn moved into a directory of its own (`$5` says :data:`_MOVED`), which its CLI may
#: write, is entered only where neither it nor what is under it on the way is a link. Where
#: each directory is comes from the kernel, through the `pwd` utility: a shell's own `pwd -P`
#: may only resolve again the name it entered by. Then `into`, run in a subshell as it changes
#: directory: into the directory of the file `$1` names under the home, held where no name on
#: the way from the home is a link, with that file's name in `n`, a regular file and no link.
#: And `same`, on standard input open to it: whether that is the very file `n` names, by device
#: and inode, with its length in `s` -- not one a link leads to, nor one swapped in at the name
#: since it was opened. Standard input, since a shell may keep a descriptor above 2 from what it
#: starts: GNU's and BusyBox's `stat` read it as `/dev/fd/0`, BSD's with no operand. And a PATH
#: where the command was given none, as Slurm's road gives none: a program started with no PATH
#: is looked for where the C library says, which in older ones begins at the current directory,
#: here one the CLI may write.
_HOME = r"""
: "${PATH:=/usr/bin:/bin}"; export PATH
v=$1 d=$2 i=$3 h=$4 m=${5:+$4}; shift 5
if [ -z "$h" ] && [ -n "$v" ]; then eval "h=\${$v:-}"; fi
if [ -n "$h" ]; then h="$h${i:+/$i}"; else h="$HOME/$d"; fi
cd -P "$h" 2>/dev/null && top=$(env pwd -P) || exit 0
if [ -n "$m" ]; then
  p=$(cd -P -- "$(dirname -- "$m")" 2>/dev/null && env pwd -P) || exit 0
  [ "$top" = "$p/${m##*/}${i:+/$i}" ] || exit 0
fi
into() {
  case $1 in */*) w=${1%/*} ;; *) w=. ;; esac
  w=${w#./}
  case $w in .) e=$top ;; *) e=$top/$w ;; esac
  cd -P -- "./$w" 2>/dev/null && [ "$(env pwd -P)" = "$e" ] || return 1
  n=./${1##*/}
  [ -f "$n" ] && [ ! -h "$n" ]
}
same() {
  a=$(stat -L -c %d:%i:%s /dev/fd/0 2>/dev/null || stat -f %d:%i:%z 2>/dev/null) &&
    b=$(stat -c %d:%i "$n" 2>/dev/null || stat -f %d:%i "$n" 2>/dev/null) &&
    [ -n "$b" ] && [ "${a%:*}" = "$b" ] && s=${a##*:}
}
"""

#: What `$5` says of a home a turn moved into a directory of its own (:data:`_HOME`).
_MOVED = "moved"

#: Every regular file the arguments find, a line apiece: its length, a space, its path.
_LIST = (
    _HOME
    + r"""
find "$@" 2>/dev/null | while IFS= read -r f; do
  ( into "$f" && { same && printf '%s %s\n' "$s" "$f"; } < "$n" ) 2>/dev/null
done
exit 0
"""
)

#: Each regular file named, from the first offset to the second, one after the other: nothing
#: of one that is no longer the file its name held, which leaves the reads short.
_READ = (
    _HOME
    + r"""
while [ $# -ge 3 ]; do
  ( into "$1" && { same && tail -c +$(($2 + 1)) | head -c $(($3 - $2)); } < "$n" ) 2>/dev/null
  shift 3
done
exit 0
"""
)

#: What says a name on the way to a copy here is a link, or no directory, or that the copy's
#: own name is: where something other than a file of the copy's own is in the way. `EMLINK` is
#: what a BSD says opening a link with `O_NOFOLLOW`.
_IN_THE_WAY = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR, errno.EISDIR})

#: What a variable's name may be, since the script reads one by name.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: What makes a part of a glob a pattern rather than a name.
_WILD = re.compile(r"[*?\[]")


def road(anchor: AnchorConfig) -> Road | None:
    """The road to the machine a turn under this anchor keeps its sessions on.

    Args:
      anchor: Where the turns land.

    Returns:
      The road to the target, for a CLI that is the target's own -- which is this machine's
      own road for a `local` target standing in for one; to the harness's machine, for a
      harness put on another one; and None for a CLI supervised here, or on a machine no
      command is started on -- a `tcp://` target, whose anchor somebody
      else started.
    """
    from hmz.coganchor.anchor import elsewhere, harnessed
    from hmz.coganchor.transport import Road, Target

    try:
        if anchor.native:
            return Road.to(Target.parse(anchor.target))
        if elsewhere(anchor):
            return Road.to(harnessed(anchor.harness, anchor.target))
    except ValueError:
        return None
    return None


class Tail:
    """A copy here of the sessions one agent's CLI logs on another machine, kept up to date.

    One thread for every session it follows, which copies what each has logged since the
    last time every :data:`EVERY` seconds, and ends once it follows none. A log of lines is
    copied a whole line at a time as it grows; any other log -- a database, written in place
    -- is copied whole once, as its session closes. A copy that fails is said once and tried
    again next time: it is never the turn's business.
    """

    def __init__(
        self,
        way: Road,
        profile: Profile,
        into: Path,
        home: str = "",
        told: Path | None = None,
    ) -> None:
        """Copies nothing yet.

        Args:
          way: The road to the machine the CLI runs on.
          profile: The CLI, for where it keeps its home and what it logs a session to.
          into: Where the copies go, laid out as that home is.
          home: The CLI's home as the turn was told it, or "" for wherever that machine says.
          told: A directory on this machine in place of `home`, in which each turn moving the
            CLI's home keeps a file of `VARIABLE=where it went` lines while it runs -- every
            home they name being followed, and none while there are none.
        """
        self._way, self._profile, self._into, self._told = way, profile, into, told
        variable = profile.home_var if _NAME.fullmatch(profile.home_var) else ""
        self._home = (variable, profile.home_dir, profile.home_in, home)
        self._following: set[str] = set()
        self._held = threading.Lock()
        self._copying = threading.Lock()
        self._thread: threading.Thread | None = None
        self._said = False

    def follow(self, ident: str) -> None:
        """Keeps one session's copy up to date from now until :meth:`forget`.

        Args:
          ident: The session, by the id the CLI gave it.
        """
        with self._held:
            self._following.add(ident)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name=f"hmz-tail-{self._profile.name}", daemon=True
                )
                self._thread.start()

    def forget(self, ident: str, *, wait: bool = True) -> None:
        """Stops following one session, copying the whole of what it logged. Never raises.

        Args:
          ident: The session, by the id the CLI gave it. One not followed is left alone.
          wait: Whether to wait for that last copy, rather than leave it to a thread.
        """
        with self._held:
            if ident not in self._following:
                return
            self._following.discard(ident)
        if wait:
            self.copy((ident,), whole=True)
            return
        # Not at all where the interpreter is already going away.
        with contextlib.suppress(RuntimeError):
            threading.Thread(
                target=self.copy,
                args=((ident,),),
                kwargs={"whole": True},
                name=f"hmz-tail-{self._profile.name}-last",
                daemon=True,
            ).start()

    def copy(self, idents: Iterable[str], *, whole: bool = False) -> None:
        """Copies what these sessions have logged since the last copy. Never raises.

        Args:
          idents: The sessions, by the ids the CLI gave them.
          whole: Whether this is the last copy, which takes a line still being written and
            every log that is not lines too, and goes on until nothing is left behind.
        """
        with self._copying:
            try:
                # Bounded, for a log growing as fast as it is read.
                for _ in range(_ROUNDS if whole else 1):
                    if not self._copied(tuple(idents), whole=whole):
                        break
            except (OSError, ValueError, subprocess.SubprocessError) as why:
                (log.debug if self._said else log.warning)(
                    "could not copy %s's sessions from %s: %s",
                    self._profile.name,
                    self._way.target.describe(),
                    why,
                )
                self._said = True

    def _run(self) -> None:
        """Copies every session followed, every :data:`EVERY` seconds, until there are none."""
        while True:
            time.sleep(EVERY)
            with self._held:
                following = tuple(self._following)
                if not following:
                    self._thread = None
                    return
            self.copy(following)

    def _homes(self) -> list[tuple[str, str, str, str, str]]:
        """Each home to copy from, as the scripts above take one."""
        if self._told is None:
            return [(*self._home, "")]
        variable, directory, inside, _ = self._home
        said: list[str] = []
        with contextlib.suppress(OSError):
            for one in sorted(self._told.iterdir()):
                with contextlib.suppress(OSError):
                    said += one.read_text(encoding="utf-8").splitlines()
        went = dict.fromkeys(
            where
            for name, _, where in (one.partition("=") for one in said)
            if name == variable and where
        )
        return [(variable, directory, inside, where, _MOVED) for where in went]

    def _copied(self, idents: tuple[str, ...], *, whole: bool) -> bool:
        """:meth:`copy` once, raising what went wrong.

        Returns:
          Whether a log was left only partly read, being longer than one read takes.
        """
        behind = False
        for home in self._homes():
            behind |= self._copied_from(home, idents, whole=whole)
        return behind

    def _copied_from(
        self,
        home: tuple[str, str, str, str, str],
        idents: tuple[str, ...],
        *,
        whole: bool,
    ) -> bool:
        """:meth:`_copied`, from one home."""
        patterns = [
            # `find -path` lets a `*` cross a `/`, so a `**/` is a `*` that may be nothing.
            glob.replace("**/", "*")
            for ident in idents
            for glob in self._profile.logged(ident)
        ]
        # And names what it finds under `.` as `./` and the rest.
        patterns = [one if _root(one) != "." else f"./{one}" for one in patterns]
        if not patterns:
            return False
        roots = sorted({_root(one) for one in patterns})
        found: list[str] = ["("]
        for one in patterns:
            found += [*([] if len(found) == 1 else ["-o"]), "-path", one]
        listed = self._ran(_LIST, home, [*roots, "-type", "f", *found, ")"])
        grown: list[tuple[str, int, int, int]] = []
        for line in listed.decode("utf-8", "surrogateescape").split("\n"):
            size, _, path = line.partition(" ")
            if not size.isdigit() or path.startswith("/") or ".." in path.split("/"):
                continue
            if not any(fnmatch.fnmatchcase(path, one) for one in patterns):
                continue  # a name made to read as more than one line
            lines = path.endswith(_LINES)
            if not (lines or whole):
                continue  # written in place: copied whole, once, as the session closes
            was = self._kept(path)
            if was is None:
                continue  # something other than a copy of its own is in the way here
            # Shorter than the copy is a file written again from the start.
            have = 0 if not lines or int(size) < was else was
            if int(size) > have or not lines:
                end = min(int(size), have + _MOST) if lines else int(size)
                grown.append((path, was, have, end))
        if not grown:
            return False
        said = self._ran(
            _READ,
            home,
            [str(one) for path, _, have, end in grown for one in (path, have, end)],
        )
        if len(said) != sum(end - have for _, _, have, end in grown):
            # Changed between the two commands: read again, now for a last copy, and next
            # time otherwise.
            return whole
        at, behind = 0, False
        for path, was, have, end in grown:
            chunk, at = said[at : at + end - have], at + end - have
            capped = path.endswith(_LINES) and end - have == _MOST
            behind |= capped
            if not (whole or capped):
                chunk = chunk[: chunk.rfind(b"\n") + 1]  # whole lines, until the last
            if not chunk:
                continue
            here = self._opened(path)
            if here is None:
                continue  # something other than a copy of its own is in the way here
            with os.fdopen(here, "r+b") as copy:
                if copy.seek(0, os.SEEK_END) != was:
                    continue  # written meanwhile by something else, whose it is now
                copy.seek(have)
                copy.write(chunk)
                copy.truncate()
        return behind

    def _reached(self, path: str, *, make: bool) -> tuple[int, str]:
        """The directory here a copy of `path` goes in, reached through no link, and its name.

        The run's directory of sessions is one an agent's fence may write, so nothing in it is
        followed, nor its own name: a link on the way is something in the way, and so is a name
        that is no directory. Above it, its parent's name is taken as its links lead.

        Args:
          path: The copy, as the listing named it under that directory.
          make: Whether a directory missing on the way is made.

        Returns:
          A descriptor of the directory, the caller's to close, and the copy's name in it.

        Raises:
          FileNotFoundError: Where the directory is not there and is not to be made.
          OSError: `ELOOP` or `ENOTDIR` (:data:`_IN_THE_WAY`) where something is in the way,
            and what else the system said.
        """
        from hmz.coganchor.beneath import unlinked

        directory, _, name = path.rpartition("/")
        root = f"{os.path.realpath(self._into.parent)}/{self._into.name}"
        held = unlinked(
            f"{root}/{directory}" if directory else root, make=lambda _at: make
        )
        return held, name

    def _kept(self, path: str) -> int | None:
        """How long the copy here of `path` is, reached through no link: 0 for none yet.

        Returns:
          Its length; None where something other than a file of its own is in the way.

        Raises:
          OSError: What else the system said.
        """
        try:
            directory, name = self._reached(path, make=False)
        except FileNotFoundError:
            return 0
        except OSError as why:
            if why.errno in _IN_THE_WAY:
                return None
            raise
        try:
            seen = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return 0
        finally:
            os.close(directory)
        return seen.st_size if stat.S_ISREG(seen.st_mode) else None

    def _opened(self, path: str) -> int | None:
        """The copy here of `path`, made where missing, reached and opened through no link.

        One made is its user's alone: the CLI may keep its own so there, which is not looked at.

        Returns:
          A descriptor open to read and write it, the caller's; None where something other
          than a file of its own is in the way.

        Raises:
          OSError: What else the system said.
        """
        try:
            directory, name = self._reached(path, make=True)
        except OSError as why:
            if why.errno in _IN_THE_WAY:
                return None
            raise
        try:
            opened = os.open(
                name,
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=directory,
            )
        except OSError as why:
            if why.errno in _IN_THE_WAY:
                return None
            raise
        finally:
            os.close(directory)
        if not stat.S_ISREG(os.fstat(opened).st_mode):
            os.close(opened)
            return None
        return opened

    def _ran(
        self, script: str, home: tuple[str, str, str, str, str], args: list[str]
    ) -> bytes:
        """What one of the scripts above wrote, run on that machine.

        Raises:
          OSError: If it did not succeed.
          subprocess.TimeoutExpired: If it took longer than :data:`_ASKING`.
        """
        done = self._way.run(
            ["/bin/sh", "-c", script, "humanize", *home, *args], timeout=_ASKING
        )
        if done.returncode != 0:
            said = done.stderr.decode("utf-8", "replace").strip()
            raise OSError(f"exited {done.returncode}: {said}")
        return done.stdout


def roots(profile: Profile) -> tuple[str, ...]:
    """The directories under a CLI's home that it logs its sessions under, a file apiece.

    Args:
      profile: The CLI.

    Returns:
      Each, as the part of a log's glob before its first pattern; none is `.`.
    """
    return tuple(sorted({one for glob in profile.logs if (one := _root(glob)) != "."}))


def _root(glob: str) -> str:
    """The directory a glob is under, up to its first part that is a pattern."""
    parts = glob.split("/")[:-1]
    fixed: list[str] = []
    for part in parts:
        if _WILD.search(part):
            break
        fixed.append(part)
    return "/".join(fixed) or "."
