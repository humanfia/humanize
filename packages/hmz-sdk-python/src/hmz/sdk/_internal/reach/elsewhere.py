"""The programs of Humanize on another machine: what :class:`hmz.sdk.Programs` does there.

All of it is done by the one script (:mod:`.script`) and through a :class:`hmz.sdk.Channel`: the
caller's own, or :class:`Commanded`, which runs `ssh` or `wsl.exe`. The archive is downloaded by
that machine, or by this one and sent. Either way it is checked there again before any of it is
unpacked, against the SHA-256 this SDK was released with, by a second command: that never comes
from a caller that is gone, and so nothing half done is ever put in place.
"""

from __future__ import annotations

import os
import queue
import secrets
import subprocess
import threading
import time
from typing import IO, TYPE_CHECKING, Final, Literal, NamedTuple, cast

from hmz.sdk import programs
from hmz.sdk._internal.reach import script

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hmz.sdk._internal.reach.routes import Route

__all__ = ["Commanded", "Found", "Machine"]


def _token() -> str:
    """What a command begins its lines with, and names what it makes: when, and by whom."""
    return f"{int(time.time())}x{secrets.token_hex(8)}"


#: How long, in seconds, asking a machine what it has may take, and removing some of it.
_ASKING: Final = 60.0

#: How long, in seconds, `ssh` may take to connect: nobody is at a terminal to wait longer.
_CONNECTING: Final = 20.0

#: How often, in seconds, how much of an archive was sent is told.
_TELLING: Final = 0.25

#: How long, in seconds, a command that was told to end is given before it is killed.
_STOPPING: Final = 3.0

#: What a shell ends with where there is no such program, or none it may run.
_NO_PROGRAM: Final = (126, 127)

#: The last thing the script says, whatever it did, but for a failure.
_LAST: Final = ("end", "came")

#: How long, in seconds, a command may take to end after that.
_GRACE: Final = 1.0

#: How many characters all that a command prints may have, and how many bytes are read as one line.
_MOST: Final = 1 << 20
_LINE: Final = 1 << 16

#: What the script calls a failure, by which it is.
_FAILURES: Final = {
    "lacks": programs.Unsupported,
    "platform": programs.Unsupported,
    "unfetched": programs.Unfetched,
    "untrusted": programs.Untrusted,
}


class Found(NamedTuple):
    """What the script found on a machine."""

    system: str
    arch: str
    at: str
    """Its programs directory."""
    versions: tuple[str, ...]
    whole: Literal["", "yes", "broken"]
    """Whether all the programs of this release are there; `broken` where they do not run."""
    connector: Literal["", "own", "other", "earlier"]
    """What carries a session there: an `hmz-connector` of this version, one of another, the
    `hmz` of an earlier release, or nothing."""
    carrier: str
    """The version of that `hmz-connector`."""
    hmz: str | None
    """The version of the `hmz` there; "" where it says none, and None where there is none."""
    daemon: Literal["none", "running", "unknown"]
    tools: frozenset[str]
    """Those of the programs that fetching, checking and unpacking an archive takes."""


class Commanded:
    """The channel of an `ssh` or `wsl` route: each command run by a process of its own."""

    def __init__(
        self,
        route: Route,
        starts: Callable[[list[str], IO[bytes] | None], subprocess.Popen[bytes]]
        | None = None,
    ) -> None:
        """Holds the route.

        Args:
          route: It.
          starts: What starts the process, for whoever ends it.
        """
        self._route = route
        self._starts = starts or _starts
        self._lock = threading.Lock()
        self._child: subprocess.Popen[bytes] | None = None
        self._over = False

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        """Runs `argv` there, as a :class:`hmz.sdk.Channel` does."""
        line = script.over(self._route, argv, _CONNECTING)
        with self._lock:
            if self._over:
                raise OSError("it was let go of")
            child = self._child = self._starts(line, stdin)
        assert child.stdout is not None  # noqa: S101 -- it is started with one
        with child.stdout:
            # A line of any length is one of several then.
            while one := child.stdout.readline(_LINE):
                if heard is not None:
                    heard(_said(one, wsl=self._route.kind == "wsl"))
        return child.wait()

    def gone(self) -> int | None:
        """What the process that runs ended with, though its output may be held open still."""
        with self._lock:
            child = self._child
        return None if child is None else child.poll()

    def ends(self) -> None:
        """Ends what runs, or is about to, and has nothing run after it."""
        with self._lock:
            self._over = True
        self.stops()

    def stops(self) -> None:
        """Ends what runs."""
        with self._lock:
            child = self._child
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(_STOPPING)
        except subprocess.TimeoutExpired:
            child.kill()


def _said(line: bytes, *, wsl: bool) -> str:
    """A line as it was meant: `wsl.exe` says its own in UTF-16, of which a line end is half."""
    if wsl and b"\0" in line:
        line = line.removeprefix(b"\0").removesuffix(b"\n")
        return line.decode("utf-16-le", errors="replace").strip("\0\r\n")
    return line.decode(errors="replace").rstrip("\r\n")


def _starts(line: list[str], stdin: IO[bytes] | None) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        line,
        stdin=subprocess.DEVNULL if stdin is None else stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


class Machine:
    """Another machine, and what is done with the programs on it."""

    def __init__(self, channel: programs.Channel, name: str) -> None:
        """Holds what reaches it, reaching nothing yet.

        Args:
          channel: What runs a command there.
          name: What it is called where something fails.
        """
        self._channel = channel
        self._name = name

    def probe(self) -> Found:
        """What is there; nothing is changed.

        Raises:
          Unreachable: If it did not say so in time.
          Unsupported: If it has no `sh`.
        """
        from hmz.sdk._internal.reach import daemon

        said = self._asks("probe", until=time.monotonic() + _ASKING)
        held: dict[str, list[str]] = {}
        for one in said:
            key, _, value = one.partition(" ")
            held.setdefault(key, []).append(value)
        if "end" not in held:
            raise self._unreached("it did not say what it has")

        def last(key: str) -> str:
            return held.get(key, [""])[-1]

        kind, _, carrier = last("connector").partition(" ")
        machine = last("machine")
        return Found(
            system=last("system").lower(),
            arch=programs.MACHINES.get(machine.lower(), machine),
            at=last("programs"),
            versions=tuple(held.get("has", ())),
            whole=cast('Literal["", "yes", "broken"]', last("whole")),
            connector=cast('Literal["", "own", "other", "earlier"]', kind),
            carrier=(carrier.split() or ["", ""])[-1] if kind != "earlier" else "",
            hmz=daemon.tagged(last("hmz")) if "hmz" in held else None,
            daemon=cast('Literal["none", "running", "unknown"]', last("daemon")),
            tools=frozenset(held.get("tool", ())),
        )

    def provision(
        self,
        source: Literal["auto", "fetch", "push"],
        tells: Callable[[programs.Progress], None],
        found: Found | None = None,
    ) -> programs.Provisioned:
        """Has the programs of this SDK's release there, as `Programs.provision` says.

        Args:
          source: Who downloads the archive.
          tells: Told each step.
          found: What was found there a moment ago, where it was asked.

        Raises:
          ProvisionError: As that says.
        """
        until = time.monotonic() + programs.PATIENCE
        tells(programs.Progress("probing", 0, 0))
        of = programs.release()
        found = found or self.probe()
        build = f"{found.system}-{found.arch}"
        if build not in of.sha256:
            raise programs.Unsupported(
                f"no release has hmz-daemon {of.version} for {self._name}, {build}"
            )
        at = f"{found.at}/{of.version}"
        if found.whole == "yes":
            return programs.Provisioned(of.version, at, "there")
        if found.whole == "broken":
            raise programs.Unsupported(
                f"{at} on {self._name} holds the programs of another platform: its hmz-daemon "
                f"does not run on that machine, {build}"
            )
        if "tar" not in found.tools:
            raise self._lacks("tar")
        url, sha256 = of.url(build), of.sha256[build]
        fetches = not found.tools.isdisjoint(("curl", "wget"))
        hashes = not found.tools.isdisjoint(("sha256sum", "shasum"))
        if source == "fetch" and not fetches:
            raise self._lacks("curl or wget")
        if source == "fetch" and not hashes:
            raise self._lacks("sha256sum or shasum")
        token = _token()
        how: Literal["fetched", "pushed"] = "pushed"
        if source == "fetch" or (source == "auto" and fetches and hashes):
            tells(programs.Progress("fetching", 0, 0))
            try:
                self._phase("fetch", token, of.version, url, until=until)
            except programs.Unfetched:
                if source == "fetch":
                    raise
            else:
                how = "fetched"
        if how == "pushed":
            token = _token()
            version, sent = of.version, token
            programs.sends(
                url,
                sha256,
                until,
                tells,
                lambda one: self._sends(one, sent, version, until, tells),
            )

        def unpacks(said: str) -> None:
            if said == "unpacking":
                tells(programs.Progress("unpacking", 0, 0))

        placed = self._asks(
            "place", of.version, sha256, token=token, until=until, hears=unpacks, of=url
        )
        where = [one.partition(" ")[2] for one in placed if one.startswith("placed ")]
        if not where:
            raise self._unreached("it did not say that the programs are there")
        return programs.Provisioned(of.version, where[-1], how)

    def remove(self, keep: int) -> list[str]:
        """Removes the programs of all but `keep` releases, as `Programs.remove` says.

        Raises:
          ProvisionError: As that says.
        """
        said = self._asks("remove", str(keep), until=time.monotonic() + _ASKING)
        if "end" not in said:
            raise self._unreached("it did not say what was removed")
        left = [one.partition(" ")[2] for one in said if one.startswith("left ")]
        if left:
            raise programs.ProvisionError(
                f"some programs could not be removed on {self._name}: {'; '.join(left)}"
            )
        return [one.partition(" ")[2] for one in said if one.startswith("removed ")]

    def _sends(
        self,
        archive: IO[bytes],
        token: str,
        version: str,
        until: float,
        tells: Callable[[programs.Progress], None],
    ) -> None:
        """Sends an archive that was checked, telling how much of it the channel has taken."""
        size = os.fstat(archive.fileno()).st_size
        sent = -1

        def told() -> None:
            nonlocal sent
            # However the channel reads it: a process given it moves the same offset on.
            if (now := os.lseek(archive.fileno(), 0, os.SEEK_CUR)) != sent:
                sent = now
                tells(programs.Progress("sending", now, size))

        told()
        self._phase("send", token, version, until=until, stdin=archive, idle=told)
        told()

    def _phase(
        self,
        mode: str,
        token: str,
        *arguments: str,
        until: float,
        stdin: IO[bytes] | None = None,
        idle: Callable[[], None] | None = None,
    ) -> None:
        said = self._asks(
            mode, *arguments, token=token, until=until, stdin=stdin, idle=idle
        )
        if "came" not in said:
            raise self._unreached("it did not say that the archive came")

    def _asks(
        self,
        mode: str,
        *arguments: str,
        until: float,
        token: str = "",
        stdin: IO[bytes] | None = None,
        hears: Callable[[str], None] | None = None,
        idle: Callable[[], None] | None = None,
        of: str = "",
    ) -> list[str]:
        """Runs the script there, and returns what it answers.

        The channel is a caller's, which may never come back: it is run on a thread of its own,
        and everybody who is told something is told on this one.

        Args:
          mode: What it is to do.
          arguments: What that takes, after the token, and after the version where `token` is "".
          until: When, on the monotonic clock, it is given up.
          token: What tells its lines from any other's; a new one where it is "".
          stdin: What it reads there.
          hears: Given each answer as it comes.
          idle: Called every now and then.
          of: Which archive it is of, for whoever is told that it is not the release's.

        Raises:
          ProvisionError: If it failed there, or did not answer in time.
        """
        from hmz.sdk._internal.reach import daemon

        if not token:
            token, arguments = _token(), (daemon.version(), *arguments)
        argv = script.asks(mode, token, *arguments)
        came: queue.SimpleQueue[str | int | BaseException] = queue.SimpleQueue()
        channel = self._channel
        over = threading.Event()

        def heard(line: str) -> None:
            if not over.is_set():
                came.put(line)

        def runs() -> None:
            try:
                came.put(channel.run(argv, stdin=stdin, heard=heard))
            except BaseException as why:  # noqa: BLE001 -- raised where it is waited for
                came.put(why)

        threading.Thread(target=runs, daemon=True, name="hmz-programs").start()
        answers: list[str] = []
        otherwise = ""
        size = 0
        status: int | None = None
        # What a login profile started may hold the output open for as long as it runs: once the
        # last answer is there, or the process is gone, its end is waited for no longer than this.
        lasts: float | None = None
        done = False
        try:
            while status is None:
                now = time.monotonic()
                # Whoever is told something may take long over it: what came meanwhile is heard
                # first, where the last answer is not there yet.
                late = lasts is not None and now >= lasts
                if late and (done or came.empty()):
                    if isinstance(channel, Commanded):
                        status = channel.gone()
                        channel.stops()
                    # Of one that is stopped, after all it had to say.
                    status = 0 if done or status is None else status
                    break
                if now >= until:
                    raise programs.Unreachable(
                        f"{self._name} did not answer in time, and is let go of"
                    )
                try:
                    one = came.get(timeout=0 if late else min(until - now, _TELLING))
                except queue.Empty:
                    if idle:
                        idle()
                    if (
                        lasts is None
                        and isinstance(channel, Commanded)
                        and channel.gone() is not None
                    ):
                        lasts = time.monotonic() + _GRACE
                    continue
                if isinstance(one, OSError):
                    raise self._unreached(" ".join(str(one).split())) from one
                if isinstance(one, BaseException):
                    raise one
                if not isinstance(one, str):
                    status = one
                    break
                size += len(one) + 1
                if size > _MOST:
                    raise self._unreached("it printed too much")
                mark, _, said = one.partition(" ")
                if mark == token:
                    answers.append(said)
                    if hears is not None:
                        hears(said)
                    if said in _LAST or said.startswith("failed "):
                        done, lasts = True, time.monotonic() + _GRACE
                elif one.strip():
                    otherwise = one.strip()
            return self._answered(answers, status, otherwise, of)
        finally:
            over.set()
            if status is None and isinstance(channel, Commanded):
                channel.ends()

    def _answered(
        self, answers: list[str], status: int, otherwise: str, of: str
    ) -> list[str]:
        """What the script answered, where it did what it was to.

        Raises:
          ProvisionError: If it did not, saying why.
        """
        for one in answers:
            if not one.startswith("failed "):
                continue
            _, kind, why = (*one.split(" ", 2), "")[:3]
            if kind == "lacks":
                raise self._lacks(why)
            if kind == "untrusted":
                why = (
                    f"{of} is not the archive this hmz-sdk was released with: its SHA-256 is "
                    f"{why} on {self._name}"
                )
            raise _FAILURES.get(kind, programs.ProvisionError)(f"{self._name}: {why}")
        if status in _NO_PROGRAM and not answers:
            raise self._lacks("sh")
        if status:
            raise self._unreached(otherwise or f"what ran there ended with {status}")
        return answers

    def _lacks(self, what: str) -> programs.Unsupported:
        return programs.Unsupported(
            f"{self._name} has no {what}, which putting the programs there takes"
        )

    def _unreached(self, why: str) -> programs.Unreachable:
        return programs.Unreachable(f"{self._name} could not be reached: {why}")
