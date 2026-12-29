"""The programs of this release: `hmz-daemon`, and the builds of `coganchor` it uses.

They are in no Python package. Each release holds one archive of them for every machine there is
a build for, and an `hmz` of that release fetches its own into `programs/<version>/` of the data
directory: as it first needs the daemon, after `hmz update`, and for `hmz update --programs`.
What each archive hashes to is said by `programs.json`, which a release is given as it is built:
from PyPI, that is, and not from where the archive is. A checkout has none, builds its own, and
fetches nothing.

An archive is hashed whole before any of it is unpacked, in a directory of its own beside the
place it is for, and is moved there whole: whoever looks finds all of it or none.

`hmz update` of an earlier release asks the one it installed for :func:`release`,
:func:`fetches` and :class:`Unfetched`, which therefore stay as they are.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import shutil
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final, NamedTuple

from hmz.cli._internal import places
from hmz.cli._internal.reach import daemon as daemon_bin

if TYPE_CHECKING:
    import http.client
    import urllib.request
    from collections.abc import Generator, Mapping

__all__ = [
    "MANIFEST",
    "Release",
    "Unfetched",
    "brings",
    "daemon",
    "fetches",
    "release",
]

#: What a release is given: its version, and the SHA-256 of its archive for each machine.
MANIFEST = Path(__file__).with_name("programs.json")

_RELEASES: Final = "https://github.com/humanfia/humanize/releases/download"

#: The spellings `platform.machine()` gives for the two architectures there are builds for.
_MACHINES: Final = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}

#: Everything taken from an archive, and all of it has to be there.
_MEMBERS: Final = (
    daemon_bin.BINARY,
    *(
        f"bin/{system}-{machine}/coganchor"
        for system in ("linux", "darwin")
        for machine in ("x86_64", "aarch64")
    ),
)

#: How long, in seconds, a server may say nothing.
_SILENCE: Final = 30.0

#: How large an archive may be: several times what one is.
_LARGEST: Final = 512 << 20

_PIECE: Final = 1 << 16
_MEGA: Final = 1 << 20

#: What the directory a fetch works in is called, before what tells it from any other's.
_WORKING: Final = ".new-"

#: How long, in seconds, nothing was written in such a directory that nobody works in any more.
_ABANDONED: Final = 24 * 60 * 60.0

#: How often what is in the place an archive is for is moved away, for the archive to go there.
_TRIES: Final = 5


class Unfetched(OSError):  # noqa: N818 -- what the programs are, as `FileNotFoundError` says
    """The programs of this release are not here, and could not be fetched."""


class Release(NamedTuple):
    """The release this `hmz` is of."""

    version: str
    """As its tag says it: `0.6.0-beta.1`."""
    sha256: Mapping[str, str]
    """What its archive for each machine hashes to, by `<os>-<arch>`."""


def release() -> Release | None:
    """The release this `hmz` is of, or None where it is run from a checkout."""
    try:
        said = json.loads(MANIFEST.read_bytes())
    except FileNotFoundError:
        return None
    return Release(said["version"], said["sha256"])


def daemon(*, quiet: bool = False) -> Path | None:
    """The `hmz-daemon` this machine runs, fetched where a release finds none.

    Args:
      quiet: Whether nothing is said of a fetch while it goes on.

    Returns:
      The program; or None where there is none, which is a checkout that has not built it.

    Raises:
      Unfetched: If there is none, and it could not be fetched.
    """
    if (path := daemon_bin.found()) is not None or release() is None:
        return path
    fetches(quiet=quiet)
    return daemon_bin.found()


def brings(*, quiet: bool = False) -> bool:
    """Has an `hmz-daemon` there for what starts this machine's daemon next, where none runs.

    Called before a client of this machine's daemon is made: a client starts what it finds, and
    fetches nothing. In a checkout this does nothing at all.

    Args:
      quiet: Whether nothing is said of a fetch while it goes on.

    Returns:
      Whether one was fetched.

    Raises:
      Unfetched: If it is wanted, is not there, and could not be fetched.
    """
    if release() is None or daemon_bin.found() is not None or _runs():
        return False
    return fetches(quiet=quiet)


def _there() -> bool:
    """Whether the programs directory of this release has its `hmz-daemon`, whoever put it there."""
    return shutil.which(daemon_bin.programs() / daemon_bin.BINARY) is not None


def _runs() -> bool:
    """Whether a daemon listens on this machine, or something is wrong with where it would.

    What is wrong is said by whatever starts one, which no program fetched would help.
    """
    from hmz.cli._internal import where

    try:
        where.connects(where.at(), 1.0).close()
    except (FileNotFoundError, ConnectionError):
        return False
    except OSError:
        return True
    return True


def fetches(*, quiet: bool = False) -> bool:
    """Has the programs of this release in their directory.

    Args:
      quiet: Whether nothing is said of it while it goes on. How far it is goes to standard
        error: a clock on a terminal, and elsewhere a line for each tenth of it.

    Returns:
      Whether they were fetched, rather than there already.

    Raises:
      Unfetched: If they could not be, or there are none: of a checkout, or for this machine.
        Nothing of the attempt is left, as nothing is where a signal ends this process.
    """
    of = release()
    if of is None:
        raise Unfetched(
            "this hmz is run from its source, which no release has programs for; "
            + daemon_bin.hint()
        )
    if _there():
        return False
    machine = _MACHINES.get(platform.machine().lower(), platform.machine().lower())
    here = f"{platform.system().lower()}-{machine}"
    if here not in of.sha256:
        raise Unfetched(
            f"hmz {of.version} has no {daemon_bin.BINARY} for this machine, {here}"
        )
    name = f"{daemon_bin.BINARY}-{of.version}-{here}.tar.gz"
    url = f"{_RELEASES}/v{of.version}/{name}"
    try:
        _downloads(of, url, of.sha256[here], quiet=quiet)
    except _failures() as why:
        raise Unfetched(
            f"{daemon_bin.BINARY} {of.version} is not here, and {url} could not be fetched: "
            f"{_told(why)}; try again with `hmz update --programs`, or unpack that archive "
            f"into {daemon_bin.programs()}"
        ) from why
    _clears(of)
    return True


def _failures() -> tuple[type[Exception], ...]:
    """What a fetch fails with: of the network, the disk, or an archive that is none."""
    import http.client
    import tarfile
    import zlib

    return (
        OSError,
        ValueError,
        EOFError,
        http.client.HTTPException,
        tarfile.TarError,
        zlib.error,
    )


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


def _downloads(of: Release, url: str, sha256: str, *, quiet: bool) -> None:
    """Fetches an archive, checks it, and puts what it holds in the directory of its release.

    Raises:
      Exception: Any of :func:`_failures`, with nothing of the attempt left.
    """
    from .output import Out

    came, size, tenths = 0, 0, 0

    def says() -> str:
        far = f" · {came // _MEGA} of {size // _MEGA} MB" if size else ""
        return f"fetching {daemon_bin.BINARY} {of.version}{far}"

    with Out() as out:
        if not quiet:
            out.spins(says)
        lines = not quiet and not out.clocked and sys.stderr is not None
        if lines:
            out.line((says(), ""))
        with _opened(url) as answer:
            size = int(answer.headers.get("Content-Length") or 0)
            if size > _LARGEST:
                raise OSError(f"it is too large: {size} bytes")
            # As the daemon would make it, which this may come before: its user's alone.
            places.data().mkdir(mode=0o700, parents=True, exist_ok=True)
            programs = _programs()
            programs.mkdir(mode=0o755, exist_ok=True)
            with (
                _ended_cleanly(),
                tempfile.TemporaryDirectory(
                    prefix=_WORKING, dir=programs, ignore_cleanup_errors=True
                ) as working,
            ):
                with (Path(working) / "archive").open("w+b") as archive:
                    hashed = hashlib.sha256()
                    while piece := answer.read(_PIECE):
                        came += len(piece)
                        if came > _LARGEST:
                            raise OSError(f"it is too large: over {_LARGEST} bytes")
                        hashed.update(piece)
                        archive.write(piece)
                        if lines and size and came * 10 // size > tenths:
                            tenths = came * 10 // size
                            out.line((says(), ""))
                    if came < size:
                        raise OSError(f"it ended after {came} of {size} bytes")
                    if hashed.hexdigest() != sha256:
                        raise OSError(
                            "it is not the one this hmz was released with: its SHA-256 is "
                            f"{hashed.hexdigest()}, and not {sha256}"
                        )
                    archive.seek(0)
                    _unpacks(archive, Path(working) / of.version)
                _places(Path(working) / of.version, daemon_bin.programs())


class _Ended(BaseException):
    """A signal is to end this process."""


@contextlib.contextmanager
def _ended_cleanly() -> Generator[None]:
    """Lets what is within clean up after itself before a hangup or a termination ends this.

    Whatever else handles or ignores either of them goes on doing so.
    """
    from .output import unclocking

    if threading.current_thread() is not threading.main_thread():
        yield
        return
    came: list[int] = []

    def ends(signum: int, _frame: object) -> None:
        # Once: the next one is not to cut short the cleaning up after the first.
        if not came:
            came.append(signum)
            raise _Ended

    taken = [
        one
        for one in (signal.SIGHUP, signal.SIGTERM)
        if signal.getsignal(one) is signal.SIG_DFL
    ]
    unclocks = unclocking()
    try:
        for one in taken:
            signal.signal(one, ends)
        yield
    finally:
        for one in taken:
            signal.signal(one, signal.SIG_DFL)
        if came:
            unclocks()
            signal.raise_signal(came[0])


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
            return super().redirect_request(req, fp, code, msg, headers, newurl)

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


def _unpacks(archive: IO[bytes], into: Path) -> None:
    """Writes the programs an archive holds, and nothing else it does, into a new directory.

    Each is read as a file and written as one of this user's that anybody may run: no link,
    owner, mode or path of the archive's is taken.

    Raises:
      OSError: If one of them is not there, is there twice, or cannot be written.
      tarfile.TarError: If it is no archive.
    """
    import tarfile

    for one in (into, into / "bin"):
        one.mkdir(mode=0o755)
    left = set(_MEMBERS)
    with tarfile.open(fileobj=archive, mode="r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if name not in _MEMBERS or not member.isreg():
                continue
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
    if left:
        raise OSError(f"it does not hold {', '.join(sorted(left))}")


def _places(made: Path, at: Path) -> None:
    """Moves the programs unpacked to where they belong, unless another has put them there."""
    for tried in range(_TRIES):
        try:
            made.rename(at)
        except OSError:
            if _there():
                return
            if not at.exists(follow_symlinks=False) or tried == _TRIES - 1:
                raise
            # Something that is not them: taken away with the directory this works in.
            with contextlib.suppress(FileNotFoundError):
                at.rename(made.with_name(f"was-{tried}"))
        else:
            return


def _clears(of: Release) -> None:
    """Removes the programs of every other release but the one fetched last before this one.

    And what fetches that were killed left, which is told from what one going on has by how long
    ago anything was written there. Whatever else is in the directory is nobody's to remove.
    """
    from semver import Version

    earlier: list[tuple[float, Path]] = []
    with contextlib.suppress(OSError):
        for one in _programs().iterdir():
            if one.is_symlink() or not one.is_dir() or one.name == of.version:
                continue
            if one.name.startswith(_WORKING):
                if time.time() - _written(one) > _ABANDONED:
                    shutil.rmtree(one, ignore_errors=True)
            elif Version.is_valid(one.name):
                earlier.append((one.stat().st_mtime, one))
    for _, one in sorted(earlier)[:-1]:
        # By another name first: one half removed is not to be taken for whole.
        gone = one.with_name(f"{_WORKING}{one.name}-{os.getpid()}")
        with contextlib.suppress(OSError):
            one.rename(gone)
            shutil.rmtree(gone, ignore_errors=True)


def _written(at: Path) -> float:
    """When anything was last written in a directory, or in a file straight in it."""
    latest = 0.0
    for one in (at, *at.iterdir()):
        with contextlib.suppress(FileNotFoundError):
            latest = max(latest, one.stat(follow_symlinks=False).st_mtime)
    return latest


def _programs() -> Path:
    return places.data() / "programs"
