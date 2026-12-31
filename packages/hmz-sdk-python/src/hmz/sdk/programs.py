"""The programs of a release on one machine: `hmz-daemon`, `hmz-connector` and `coganchor`.

They are in no Python package. Each release holds one archive of them for every machine there is
a build for, and :class:`Programs` has the one of its own release in `programs/<version>/` of a
machine's data directory. What each archive hashes to is said by `programs.json`, which a release
is given as it is built: from PyPI, that is, and not from where the archive is. A checkout has
none, builds its own, and fetches nothing.

An archive is hashed whole before any of it is unpacked, in a directory of its own beside the
place it is for, and is moved there whole: whoever looks finds all of it or none.

This does so on this machine, `local`. On another, `programs.sh` beside it does, by the same
rules, and :mod:`hmz.sdk._internal.reach.elsewhere` runs it.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final, Literal, NamedTuple, Protocol, cast

from hmz.sdk._internal import places, where
from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin

if TYPE_CHECKING:
    import http.client
    import urllib.request
    from collections.abc import Callable, Generator, Iterator, Mapping, Sequence

    from hmz.sdk._internal.reach.elsewhere import Machine
    from hmz.sdk._internal.reach.routes import Route

__all__ = [
    "MANIFEST",
    "Channel",
    "Programs",
    "ProvisionError",
    "Unfetched",
    "Unreachable",
    "Unsupported",
    "Untrusted",
]

#: What a release is given: its version, and the SHA-256 of its archive for each machine.
MANIFEST = Path(__file__).with_name("programs.json")

_RELEASES: Final = "https://github.com/humanfia/humanize/releases/download"

#: What a checkout's packages say they are of.
_CHECKOUT: Final = "0.0.0"

#: The spellings `platform.machine()` gives for the two architectures there are builds for.
MACHINES: Final = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}

#: The programs a user may call by name, which `~/.local/bin` is given links to.
_NAMED: Final = (daemon_bin.BINARY, connector_bin.BINARY)

#: Everything taken from an archive, and all of it has to be there.
_MEMBERS: Final = (
    *_NAMED,
    *(
        f"bin/{system}-{machine}/coganchor"
        for system in ("linux", "darwin")
        for machine in ("x86_64", "aarch64")
    ),
)

#: How long, in seconds, a server may say nothing.
_SILENCE: Final = 30.0

#: How long, in seconds, all of an archive may take to come.
PATIENCE: Final = 900.0

#: How long, in seconds, a program here is given to say its version, which it does at once.
_SAYING: Final = 10.0

#: Where systemd makes the directory that a login has its `XDG_RUNTIME_DIR` name, by its uid.
_LOGINS: Final = Path("/run/user")

#: How large an archive may be: several times what one is.
_LARGEST: Final = 512 << 20

_PIECE: Final = 1 << 16

#: What the directory a fetch works in is called, before what tells it from any other's.
_WORKING: Final = ".new-"

#: How long, in seconds, nothing was written in such a directory that nobody works in any more.
_ABANDONED: Final = 24 * 60 * 60.0

#: How often what is in the place an archive is for is moved away, for the archive to go there.
_TRIES: Final = 5


class ProvisionError(OSError):
    """A machine could not be given the programs; its message is one sentence why."""


class Unfetched(ProvisionError):  # noqa: N818 -- what the archive is, as `FileNotFoundError` says
    """The archive could not be downloaded; the message names it, never a proxy's address."""


class Untrusted(ProvisionError):  # noqa: N818 -- the same
    """The archive's SHA-256 is not the one this SDK states."""


class Unsupported(ProvisionError):  # noqa: N818 -- the same, of the machine
    """No build is for the machine, or it lacks a program that this needs.

    Or its directory of this release holds the programs of another platform.
    """


class Unreachable(ProvisionError):  # noqa: N818 -- the same
    """The machine could not be reached, or did not answer in time."""


@dataclass(frozen=True, slots=True)
class Probed:
    """What `Programs.probe` found.

    `versions` are the releases whose programs are there, the one put there last first; `ready`
    is whether this SDK's is among them, and `earlier` the version of an `hmz` on `PATH`, or "".
    """

    system: str
    arch: str
    versions: tuple[str, ...]
    ready: bool
    earlier: str
    daemon: Literal["none", "running", "unknown"]


@dataclass(frozen=True, slots=True)
class Provisioned:
    """`version` of the programs, their directory `at` on that machine, and `how` they came."""

    version: str
    at: str
    how: Literal["there", "fetched", "pushed"]


@dataclass(frozen=True, slots=True)
class Progress:
    """One step of `Programs.provision`; `done` of `size` bytes, `size` 0 where not known."""

    step: Literal["probing", "fetching", "sending", "unpacking"]
    done: int
    size: int


class Channel(Protocol):
    """A way to run commands on one machine, as a caller of `Programs` has it."""

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        """Runs `argv` there, read by no shell on the way.

        Args:
          argv: The command.
          stdin: What it reads, or None for nothing.
          heard: Given each line it writes to standard output and standard error, without its
            line end.

        Returns:
          Its exit status.

        Raises:
          OSError: If the machine cannot be reached.
        """
        ...


class Programs:
    """The programs of Humanize on one machine. Constructing it reaches nothing."""

    def __init__(self, at: str | Channel = "local") -> None:
        """Takes the machine.

        Args:
          at: `local`, this one; the `ssh://` or `wsl` route that leads to it; or a channel of
            the caller's, through which everything on it is done.

        Raises:
          ValueError: If it is none of these.
        """
        self._at = at
        if isinstance(at, str):
            if at != "local":
                _route(at)
        elif not callable(getattr(at, "run", None)):
            msg = f"{at!r} is no machine to put programs on"
            raise ValueError(msg)  # noqa: TRY004 -- as every other that is none

    def _elsewhere(self) -> Machine | None:
        """The machine, where it is not this one."""
        if self._at == "local":
            return None
        from hmz.sdk._internal.reach import elsewhere

        if isinstance(self._at, str):
            return elsewhere.Machine(elsewhere.Commanded(_route(self._at)), self._at)
        return elsewhere.Machine(self._at, "the machine")

    def probe(self) -> Probed:
        """What is on the machine; nothing there is changed.

        Raises:
          Unreachable: If it cannot be reached, or did not answer in 60 seconds.
        """
        if (there := self._elsewhere()) is not None:
            found = there.probe()
            return Probed(
                system=found.system,
                arch=found.arch,
                versions=found.versions,
                ready=daemon_bin.version() in found.versions,
                earlier=found.hmz or "",
                daemon=found.daemon,
            )
        system, arch = _platform()
        versions = tuple(
            one.name for one in _there() if _runnable(one / daemon_bin.BINARY)
        )
        return Probed(
            system=system,
            arch=arch,
            versions=versions,
            ready=daemon_bin.version() in versions,
            earlier=_earlier(),
            daemon=_running(),
        )

    def provision(
        self,
        *,
        source: Literal["auto", "fetch", "push"] = "auto",
        heard: Callable[[Progress], None] | None = None,
    ) -> Provisioned:
        """Has the programs of this SDK's release there.

        Args:
          source: Who downloads the archive: `fetch`, the machine; `push`, this one, which
            sends it; or `auto`, the first that can. All are the same for `local`.
          heard: Called on the calling thread with each step.

        Returns:
          Where they are, and whether they were there.

        Raises:
          Unfetched: If the archive could not be downloaded, or this SDK is of no release.
          Untrusted: If the archive is not the one of this release.
          Unsupported: If no build is for the machine, it lacks a program this takes, or its
            directory of this release holds the programs of another platform.
          Unreachable: If the machine cannot be reached, or 900 seconds passed.
          ProvisionError: If the programs could not be written there.
          ValueError: If `source` is none of the three.
        """
        if source not in ("auto", "fetch", "push"):
            raise ValueError(f"{source!r} is no source: auto, fetch or push")
        tells = heard or _unheard
        if (there := self._elsewhere()) is not None:
            return there.provision(source, tells)
        tells(Progress("probing", 0, 0))
        of = release()
        build = "-".join(_platform())
        if build not in of.sha256:
            raise Unsupported(
                f"no release has {daemon_bin.BINARY} {of.version} for this machine, {build}"
            )
        at = daemon_bin.programs()
        if _whole(at):
            # Of a fetch that was killed before it made them, or since led to another release.
            _links(at)
            return Provisioned(of.version, str(at), "there")
        _is_free(at)
        _fetches(of.url(build), of.sha256[build], at, tells)
        # Looked for before the links move: a login service may name one of them.
        with contextlib.suppress(ProvisionError):
            used = _used(_started, _serviced)
            others = [one for one in _there() if one != at]
            _removes([one for one in others[1:] if one.name not in used])
        _clears()
        _links(at)
        return Provisioned(of.version, str(at), "fetched")

    def remove(self, *, keep: int = 2) -> list[str]:
        """Removes the programs of all but `keep` releases.

        This SDK's own is kept first, then those put there last. Those that a running daemon or
        flow runner was started from, or that the login service names, are kept too, and are
        not counted; so are, on a machine other than this one, those that
        `~/.local/bin/hmz-daemon` or `~/.local/bin/hmz-connector` there leads to.

        Returns:
          The versions removed.

        Raises:
          ValueError: If `keep` is under 1.
          Unreachable: As of `probe`.
          ProvisionError: If some could not be removed, or what is in use cannot be told.
        """
        if keep < 1:
            raise ValueError(f"keep is at least 1, not {keep}")
        if (there := self._elsewhere()) is not None:
            return there.remove(keep)
        used = _used(_started, _serviced)
        ours = daemon_bin.version()
        # By when each was put there, and a stable sort leaves it so.
        every = sorted(_there(), key=lambda one: one.name != ours)
        counted = [one for one in every if one.name == ours or one.name not in used]
        try:
            return _removes(counted[keep:])
        finally:
            # One that led to what is gone leads to what was kept.
            if left := sorted(_there(), key=lambda one: one.name != ours):
                _links(left[0], lost=True)


def _route(at: str) -> Route:
    """The route to a machine that programs are put on.

    Raises:
      ValueError: If it is none, or one that leads to a daemon and not to its machine.
    """
    from hmz.sdk._internal.reach import dialing, routes

    route = routes.Route.parse(at)
    if route.kind not in ("ssh", "wsl"):
        raise ValueError(f"{at} leads to a daemon, and not to a machine to put it on")
    if route.kind == "ssh":
        dialing.reachable(route)
    return route


def _unheard(_: Progress) -> None:
    """Lets go of a step nobody asked to be told of."""


# What this SDK is of, and what is here


class Release(NamedTuple):
    """The release this SDK is of."""

    version: str
    """As its tag says it: `0.6.0-beta.1`."""
    sha256: Mapping[str, str]
    """What its archive for each machine hashes to, by `<os>-<arch>`."""

    def url(self, build: str) -> str:
        """Where the archive for a machine is."""
        name = f"{daemon_bin.BINARY}-{self.version}-{build}.tar.gz"
        return f"{_RELEASES}/v{self.version}/{name}"


def release() -> Release:
    """The release this SDK is of.

    Raises:
      Unfetched: If it is of none: a checkout, which builds its own programs.
    """
    ours = daemon_bin.version()
    try:
        said = json.loads(MANIFEST.read_bytes())
    except FileNotFoundError:
        said = None
    if said is None or ours == _CHECKOUT:
        raise Unfetched(
            "hmz-sdk is run from its source, which no release has programs for; build them in "
            f"the checkout: cargo build --locked -p {daemon_bin.BINARY} "
            f"-p {connector_bin.BINARY} -p coganchor"
        )
    if said["version"] != ours:
        raise Unfetched(
            f"hmz-sdk {ours} states the programs of {said['version']}, and not its own: "
            "install it again"
        )
    return Release(ours, said["sha256"])


def _platform() -> tuple[str, str]:
    """This machine's system and architecture, as the archives are named where one is for it."""
    machine = platform.machine()
    return platform.system().lower(), MACHINES.get(machine.lower(), machine)


def _root() -> Path:
    """Where the programs of every release here are."""
    return places.data() / "programs"


def _there() -> list[Path]:
    """The directory of each release whose programs are here, the one put there last first."""
    from semver import Version

    found: list[tuple[float, Path]] = []
    with contextlib.suppress(OSError):
        for one in _root().iterdir():
            if (
                Version.is_valid(one.name)
                and not one.is_symlink()
                and (one / daemon_bin.BINARY).is_file()
            ):
                with contextlib.suppress(FileNotFoundError):
                    found.append((one.stat().st_mtime, one))
    return [one for _, one in sorted(found, reverse=True)]


def _runnable(at: Path) -> bool:
    return at.is_file() and os.access(at, os.X_OK)


def _whole(at: Path) -> bool:
    """Whether all the programs of a release are in its directory.

    Raises:
      Unsupported: If its `hmz-daemon` is there and does not run here.
    """
    daemon = at / daemon_bin.BINARY
    if not _runnable(daemon):
        return False
    try:
        ends = subprocess.run(
            [daemon, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_SAYING,
            check=False,
        ).returncode
    except subprocess.TimeoutExpired:
        # Slow, on a machine with much to do: it runs.
        ends = 0
    except FileNotFoundError:
        # Moved away meanwhile.
        return False
    except OSError:
        ends = 1
    if ends:
        raise Unsupported(
            f"{at} holds the programs of another platform: its {daemon_bin.BINARY} does not "
            f"run on this machine, {'-'.join(_platform())}"
        )
    return all(_runnable(at / one) for one in _MEMBERS)


def _earlier() -> str:
    """The version an `hmz` on `PATH` says it is of, or "" where none says one."""
    if (hmz := shutil.which("hmz")) is None:
        return ""
    try:
        ran = subprocess.run(
            [hmz, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_SAYING,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    said = re.findall(r"(?m)^hmz (\S+)$", ran.stdout.decode(errors="replace"))
    return daemon_bin.tagged(said[-1]) if said and ran.returncode == 0 else ""


def _running() -> Literal["none", "running", "unknown"]:
    """Whether a daemon listens on this machine; nothing is started or made to find out."""
    at = places.machine_path()
    try:
        if not places.private_directory(at):
            return "unknown"
        where.connects(at, _SAYING).close()
    except (FileNotFoundError, ConnectionRefusedError):
        return "none"
    except OSError:
        return "unknown"
    return "running"


# What is in use


def _used(*told: Callable[[], Iterator[Path]]) -> set[str]:
    """The releases whose programs something here uses.

    Args:
      told: What says which programs are used: `_started` and `_serviced`.

    Raises:
      ProvisionError: If it cannot be told, saying what could not be read.
    """
    used: set[str] = set()
    root = _root().resolve()
    try:
        for one in (path for each in told for path in each()):
            there = one.resolve()
            if root in there.parents:
                used.add(there.relative_to(root).parts[0])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as why:
        raise ProvisionError(
            f"which programs are in use cannot be told, and none are removed: {why}"
        ) from why
    return used


def _started() -> Iterator[Path]:
    """The program of each process that this user's daemons and runners wrote down.

    Raises:
      OSError: If a record or a process cannot be looked at.
      ValueError: If a record is none.
    """
    # The daemon of a shell without XDG_RUNTIME_DIR keeps its own in the temporary directory.
    temporary = Path(tempfile.gettempdir()) / f"hmz-{os.getuid()}"
    machines = [places.machine_path(), temporary]
    if sys.platform == "linux" and places.machine_path() == temporary:
        # As of cron, or of `su`: a login's daemon keeps its own where the login has its files.
        login = _LOGINS / str(os.getuid())
        if os.environ.get("XDG_RUNTIME_DIR") or not _is_own(login):
            raise OSError(
                "XDG_RUNTIME_DIR names no directory of this user's, and a daemon started where "
                "it does would not be seen"
            )
        machines.append(login / "hmz")
    for machine in dict.fromkeys(machines):
        try:
            if not places.private_directory(machine):
                # Another user's, or one another user can write: it says nothing of this one's.
                continue
        except FileNotFoundError:
            continue
        for record in (
            machine / where.RECORD,
            *sorted((machine / where.HOSTS).glob("*.json")),
        ):
            try:
                said: Any = json.loads(record.read_bytes())
            except FileNotFoundError:
                continue
            except ValueError as why:
                raise ValueError(f"{record} is no record") from why
            pid = (
                cast("dict[str, Any]", said).get("pid") if type(said) is dict else None
            )
            if type(pid) is not int or pid <= 0:
                raise ValueError(f"{record} names no process")
            if (one := _started_from(pid)) is not None:
                yield one


def _is_own(at: Path) -> bool:
    """Whether there is a directory of this user's."""
    try:
        found = at.stat()
    except OSError:
        return False
    return stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid()


def _started_from(pid: int) -> Path | None:
    """The program a process of this user's was started from, or None where there is none.

    Raises:
      OSError: If it cannot be told.
    """
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        # Gone; or another user's by now, which was started from nothing of this user's.
        return None
    if Path("/proc/self/exe").exists():
        try:
            said = str(Path(f"/proc/{pid}/exe").readlink())
        except (FileNotFoundError, ProcessLookupError):
            return None
        return Path(said.removesuffix(" (deleted)"))
    ran = subprocess.run(
        ["ps", "-ww", "-o", "comm=", "-p", str(pid)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=_SAYING,
        check=False,
    )
    said = os.fsdecode(ran.stdout).strip()
    if not said or Path(said).name != daemon_bin.BINARY:
        # Gone, or another program by now.
        return None
    if not Path(said).is_absolute():
        raise OSError(f"what process {pid} was started from is not known")
    if Path(said).is_symlink():
        # As it was typed: the link may have led elsewhere then.
        raise OSError(f"where {said} led as process {pid} was started is not known")
    return Path(said)


def _serviced() -> Iterator[Path]:
    """Every whole path among the words the user's login service runs.

    Raises:
      OSError: If it cannot be read.
      ValueError: If what it runs cannot be made out.
    """
    if sys.platform == "darwin":
        import plistlib
        from xml.parsers.expat import ExpatError

        from hmz.sdk import frontend

        if (at := frontend.service_unit()) is None:
            return
        try:
            job = plistlib.loads(at.read_bytes())
            words = [str(one) for one in job["ProgramArguments"]]
        except FileNotFoundError:
            return
        except (ExpatError, LookupError, TypeError, ValueError) as why:
            raise ValueError(f"{at} is no job of launchd") from why
        yield from (Path(one) for one in words if one.startswith("/"))
        return
    said = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    home = Path.home() / ".config"
    # The manager may have been started without what this shell sets.
    for config in dict.fromkeys((said if said.is_absolute() else home, home)):
        at = where.unit_path(config)
        try:
            unit = at.read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        except UnicodeDecodeError as why:
            raise ValueError(f"{at} is no unit of systemd") from why
        for line in unit.replace("\\\n", " ").splitlines():
            name, _, words = line.partition("=")
            if name.strip().startswith("Exec"):
                for word in _words(words, at):
                    if word.startswith("/"):
                        yield Path(word)


def _words(said: str, at: Path) -> Iterator[str]:
    """The words of a command as systemd reads them, its prefixes and quotes gone."""
    word = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|[^\s"\'\\]+'
    if not re.fullmatch(rf"\s*(?:(?:{word})(?:\s+|$))*", said):
        raise ValueError(f"what {at} runs cannot be made out")
    for one in re.findall(word, said):
        if one.startswith('"'):
            try:
                # As `hmz service install` of 0.5 quotes one.
                one = json.loads(one)  # noqa: PLW2901
            except ValueError as why:
                raise ValueError(f"what {at} runs cannot be made out") from why
        elif one.startswith("'"):
            if "\\" in one:
                raise ValueError(f"what {at} runs cannot be made out")
            one = one[1:-1]  # noqa: PLW2901
        yield one.lstrip("-@:+!").replace("$$", "$").replace("%%", "%")


def _is_free(at: Path) -> None:
    """Passes where nothing uses what is there in the place of this release's programs.

    Raises:
      ProvisionError: If something does, or it cannot be told.
    """
    with contextlib.suppress(OSError):
        if not at.exists() or not any(at.iterdir()):
            return
    try:
        used = _used(_started)
    except ProvisionError as why:
        raise ProvisionError(
            f"some of the programs in {at} are missing, and whether a daemon or a flow runner "
            f"runs from the others cannot be told: {why.__cause__}; remove {at} if no daemon "
            "and no flow runner runs from it, and try again"
        ) from why
    if at.name in used:
        raise ProvisionError(
            f"some of the programs in {at} are missing, and a daemon or a flow runner that runs "
            "was started from the others: stop it, and try again"
        )


# Taking one from its release


def _fetches(
    url: str, sha256: str, at: Path, tells: Callable[[Progress], None]
) -> None:
    """Fetches an archive, checks it, and puts what it holds in the directory of its release.

    Raises:
      ProvisionError: If any of it fails, with nothing of the attempt left.
    """

    def puts(archive: IO[bytes], working: Path) -> None:
        tells(Progress("unpacking", 0, 0))
        with _writing(at):
            archive.seek(0)
            _unpacks(archive, url, working / at.name)

    def places(working: Path) -> None:
        with _writing(at):
            _places(working / at.name, at)

    until = time.monotonic() + PATIENCE
    _brings(url, sha256, at, until, tells, puts, places)


def sends(
    url: str,
    sha256: str,
    until: float,
    tells: Callable[[Progress], None],
    does: Callable[[IO[bytes]], None],
) -> None:
    """Fetches an archive for another machine, checks it, and has it sent there.

    It is beside the programs of this machine meanwhile.

    Args:
      url: Where it is.
      sha256: What it hashes to.
      until: When, on the monotonic clock, it is given up.
      tells: Told how much of it came.
      does: Given it, a file of the system's at its beginning, once it was checked.

    Raises:
      ProvisionError: If any of it fails, with nothing of the attempt left.
    """

    def gives(archive: IO[bytes], _: Path) -> None:
        with _writing(_root()):
            # Of what this holds back too, for another process to read.
            archive.flush()
            archive.seek(0)
        does(archive)

    _brings(url, sha256, _root(), until, tells, gives)


def _brings(
    url: str,
    sha256: str,
    at: Path,
    until: float,
    tells: Callable[[Progress], None],
    does: Callable[[IO[bytes], Path], None],
    then: Callable[[Path], None] = lambda _: None,
) -> None:
    """Fetches an archive and checks it, in a directory gone as this ends.

    Args:
      url: Where it is.
      sha256: What it hashes to.
      at: Where what it holds is to go, for whoever is told that it could not be.
      until: When, on the monotonic clock, it is given up.
      tells: Told how much of it came.
      does: Given it, and that directory, once it was checked.
      then: Given that directory, once the archive is written and closed without fail.

    Raises:
      ProvisionError: If any of it fails.
    """
    tells(Progress("fetching", 0, 0))
    with _coming(url, until):
        answer = _opened(url)
    with answer:
        size = answer.headers.get("Content-Length") or ""
        expected = int(size) if size.isascii() and size.isdecimal() else 0
        if expected > _LARGEST:
            raise Unfetched(_unfetched(url, f"it is too large: {expected} bytes"))

        def takes(working: Path) -> None:
            came, hashed = 0, hashlib.sha256()
            with _kept(working / "archive", at) as archive:
                while piece := _next(answer, url, until):
                    came += len(piece)
                    if came > _LARGEST:
                        why = f"it is too large: over {_LARGEST} bytes"
                        raise Unfetched(_unfetched(url, why))
                    hashed.update(piece)
                    with _writing(at):
                        archive.write(piece)
                    tells(Progress("fetching", came, expected))
                if came < expected:
                    why = f"it ended after {came} of {expected} bytes"
                    raise Unfetched(_unfetched(url, why))
                if hashed.hexdigest() != sha256:
                    raise Untrusted(
                        f"{url} is not the archive this hmz-sdk was released with: its "
                        f"SHA-256 is {hashed.hexdigest()}, and not {sha256}"
                    )
                does(archive, working)
            then(working)

        _beside(at, takes)


@contextlib.contextmanager
def _kept(name: Path, at: Path) -> Generator[IO[bytes]]:
    """A file to write and read again, whose closing fails as writing it does.

    What it holds back is written as it is closed: again where that failed before, of which the
    first is what is said.
    """
    with _writing(at):
        file = name.open("w+b")
    try:
        yield file
    except BaseException:
        with contextlib.suppress(OSError):
            file.close()
        raise
    with _writing(at):
        file.close()


def _next(answer: http.client.HTTPResponse, url: str, until: float) -> bytes:
    with _coming(url, until):
        # What there is, and not a whole piece: one that comes a byte at a time is given up too.
        return answer.read1(_PIECE)


def _unfetched(url: str, why: str) -> str:
    return f"{url} could not be fetched: {why}"


@contextlib.contextmanager
def _coming(url: str, until: float) -> Generator[None]:
    """Says of whatever the network fails with that the archive could not be fetched.

    Raises:
      Unreachable: If the time all of it has is over.
      Unfetched: If the network failed otherwise.
    """
    import http.client

    try:
        yield
    except (OSError, ValueError, http.client.HTTPException) as why:
        failed: Exception | None = why
    else:
        failed = None
    if time.monotonic() > until:
        raise Unreachable(f"{url} did not come in {PATIENCE:.0f} seconds") from failed
    if failed is not None:
        raise Unfetched(_unfetched(url, _told(failed))) from failed


@contextlib.contextmanager
def _writing(at: Path) -> Generator[None]:
    """Says of whatever this machine fails with that the programs could not be written."""
    try:
        yield
    except ProvisionError:
        raise
    except OSError as why:
        raise ProvisionError(
            f"the programs could not be put in {at}: {' '.join(str(why).split())}"
        ) from why


def _beside(at: Path, does: Callable[[Path], None]) -> None:
    """Does something with a directory beside the programs, gone with whatever is left in it.

    A signal may raise at any moment, and end the process before what it interrupted is let go of.
    So what is to be taken away is known before it is made, and by this function alone: no context
    manager says so soon enough.

    Args:
      at: Where what is made in it is to go, for whoever is told that it could not be.
      does: Given the directory.
    """
    working = _root() / f"{_WORKING}{secrets.token_hex(8)}"
    try:
        with _writing(at):
            # As the daemon would make it, which this may come before: its user's alone.
            places.data().mkdir(mode=0o700, parents=True, exist_ok=True)
            working.parent.mkdir(mode=0o755, exist_ok=True)
            working.mkdir(mode=0o700)
        does(working)
    finally:
        try:
            shutil.rmtree(working, ignore_errors=True)
        except BaseException:
            # A signal, as it was going: it goes all the same.
            shutil.rmtree(working, ignore_errors=True)
            raise


def _told(why: Exception) -> str:
    """Why a fetch failed, in one line, and without what a proxy's address may hold."""
    import http.client
    import urllib.error

    if isinstance(why, urllib.error.URLError) and isinstance(why.reason, Exception):
        why = why.reason
    if isinstance(why, (ValueError, http.client.InvalidURL)) and not isinstance(
        why, OSError
    ):
        # It quotes the address, where a password may be.
        return "the address of the proxy, or of where it leads, cannot be read"
    return " ".join(str(why).split()) or type(why).__name__


def _trusted() -> str:
    """The one file of the authorities trusted: the same that sentry-sdk takes for a report."""
    import certifi

    return (
        os.environ.get("SSL_CERT_FILE")
        or os.environ.get("REQUESTS_CA_BUNDLE")
        or certifi.where()
    )


def _opened(url: str) -> http.client.HTTPResponse:
    """Asks for a URL over TLS, by the proxy the environment names, wherever it leads.

    Nothing here speaks anything but `https`: neither the address nor what it leads to is ever
    asked for in the clear.
    """
    import ssl
    import urllib.error
    import urllib.request

    class Secure(urllib.request.HTTPRedirectHandler):
        def redirect_request(
            self,
            req: urllib.request.Request,
            fp: IO[bytes],
            code: int,
            msg: str,
            headers: http.client.HTTPMessage,
            newurl: str,
        ) -> urllib.request.Request | None:
            scheme = newurl.partition(":")[0].lower()
            if scheme != "https":
                raise urllib.error.URLError(f"it leads to {scheme}, and not to https")
            leads = super().redirect_request(req, fp, code, msg, headers, newurl)
            if leads is not None:
                # The proxy of the next one is told its password anew; its host never is.
                for one in ("Proxy-authorization", "Authorization"):
                    leads.remove_header(one)
            # All there is of it is read next, however much that is: nothing, once it is closed.
            fp.close()
            return leads

    # Not `create_default_context`, which trusts the system's as well, and writes TLS secrets to
    # the file `SSLKEYLOGFILE` names. This one checks the certificate and whose it is all the same.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    trusted = _trusted()
    try:
        context.load_verify_locations(cafile=trusted)
    except OSError as why:
        raise OSError(
            f"the certificates to trust cannot be read from {trusted}: {why.strerror or why}"
        ) from why
    opener = urllib.request.OpenerDirector()
    for one in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPSHandler(context=context),
        urllib.request.UnknownHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        Secure(),
    ):
        opener.add_handler(one)
    return opener.open(url, timeout=_SILENCE)


def _unpacks(archive: IO[bytes], url: str, into: Path) -> None:
    """Writes the programs an archive holds, and nothing else it does, into a new directory.

    Each is read as a file and written as one of this user's that anybody may run: no link,
    owner, mode or path of the archive's is taken.

    Raises:
      ProvisionError: If it is no archive, or one of them is not in it, or is there twice.
      OSError: If one cannot be written.
    """
    import tarfile
    import zlib

    for one in (into, into / "bin"):
        one.mkdir(mode=0o755)
    left = set(_MEMBERS)
    try:
        with tarfile.open(fileobj=archive, mode="r:gz") as tar:
            for member in tar:
                name = member.name.removeprefix("./")
                if name not in _MEMBERS or not member.isreg():
                    continue
                if name not in left:
                    raise ProvisionError(f"{url} holds {name} twice")
                if (reading := tar.extractfile(member)) is None:
                    continue
                path = into / name
                path.parent.mkdir(mode=0o755, exist_ok=True)
                with reading, path.open("xb") as writing:
                    shutil.copyfileobj(reading, writing)
                    os.fchmod(writing.fileno(), 0o755)
                    writing.flush()
                    # Before it is moved into place: one there is taken for whole ever after.
                    os.fsync(writing.fileno())
                left.discard(name)
    except (tarfile.TarError, EOFError, zlib.error) as why:
        raise ProvisionError(
            f"{url} is no archive: {' '.join(str(why).split())}"
        ) from why
    if left:
        raise ProvisionError(f"{url} does not hold {', '.join(sorted(left))}")


def _places(made: Path, at: Path) -> None:
    """Moves the programs unpacked to where they belong, unless another has put them there."""
    for tried in range(_TRIES):
        try:
            made.rename(at)
        except OSError:
            if _whole(at):
                return
            if not at.exists(follow_symlinks=False) or tried == _TRIES - 1:
                raise
            _is_free(at)
            # Something that is not them: taken away with the directory this works in.
            with contextlib.suppress(FileNotFoundError):
                at.rename(made.with_name(f"was-{tried}"))
        else:
            return


# What is there besides


def _removes(every: Sequence[Path]) -> list[str]:
    """Removes the programs of releases, and says which.

    Raises:
      ProvisionError: If some could not be.
    """
    removed: list[str] = []
    failed: list[str] = []
    for one in every:
        # By another name first: one half removed is not to be taken for whole.
        gone = one.with_name(f"{_WORKING}{one.name}-{os.getpid()}")
        try:
            one.rename(gone)
            removed.append(one.name)
            shutil.rmtree(gone)
        except FileNotFoundError:
            # Another removed it first.
            continue
        except OSError as why:
            failed.append(f"{one}: {why.strerror or why}")
    if failed:
        raise ProvisionError(f"some programs could not be removed: {'; '.join(failed)}")
    return removed


def _clears() -> None:
    """Removes what fetches and removals that were killed left.

    It is told from what one going on has by how long ago anything was written there.
    """
    with contextlib.suppress(OSError):
        for one in _root().iterdir():
            if (
                one.name.startswith(_WORKING)
                and one.is_dir()
                and not one.is_symlink()
                and time.time() - _written(one) > _ABANDONED
            ):
                shutil.rmtree(one, ignore_errors=True)


def _written(at: Path) -> float:
    """When anything was last written in a directory, or in a file straight in it."""
    latest = 0.0
    for one in (at, *at.iterdir()):
        with contextlib.suppress(FileNotFoundError):
            latest = max(latest, one.stat(follow_symlinks=False).st_mtime)
    return latest


def _links(at: Path, *, lost: bool = False) -> None:
    """Has the names in `~/.local/bin` lead to the programs in a directory.

    One that is there and is no link into the programs directory is the user's own, and stays;
    and what cannot be made is gone without: every client finds the programs where they are.

    Args:
      at: The directory.
      lost: Whether only the names that lead to programs no longer there are to.
    """
    for name in _NAMED:
        with contextlib.suppress(OSError, RuntimeError):
            link = Path.home() / ".local" / "bin" / name
            try:
                leads = Path(os.path.normpath(link.parent / link.readlink()))
            except FileNotFoundError:
                if lost:
                    continue
                link.parent.mkdir(parents=True, exist_ok=True)
            else:
                roots = (_root(), _root().resolve())
                if leads == at / name or not any(map(leads.is_relative_to, roots)):
                    continue
                if lost and leads.exists():
                    continue
                _replaces(link, at / name)
                continue
            # Which fails where somebody has made one since.
            link.symlink_to(at / name)


def _replaces(link: Path, leads: Path) -> None:
    """Has a link lead elsewhere, without its being away meanwhile.

    The other is made in the programs directory, where a killed one is cleared away: on another
    file system than the link's, the link is away for a moment after all.
    """

    def makes(working: Path) -> None:
        made = working / link.name
        made.symlink_to(leads)
        try:
            os.replace(made, link)  # noqa: PTH105 -- as what a link is moved by
        except OSError as why:
            if why.errno != errno.EXDEV:
                raise
            link.unlink()
            link.symlink_to(leads)

    _beside(leads.parent, makes)
