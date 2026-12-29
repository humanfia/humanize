"""What every test shares: a run that stays on the machine it was started on.

A plugin, which `suite.py` beside it loads for every tree below.

Three trees, one rule each:

- `hmz/tests/unit/<package>/` -- one directory per `hmz` top-level package, and
  `hmz/tests/unit/hmz/` for the modules at the top of `hmz/src/hmz/`. Only the public names of
  what is tested; every other `hmz` package mocked. No subprocess, socket or network.
- `hmz/tests/integration/test_<topic>_*.py` -- packages wired together against fakes this repo
  writes. CI runs each topic alone.
- `e2e/` -- real agents on real tasks, and the web page in real browsers. Never in CI; see
  `AGENTS.md`.

The autouse fixtures below keep a test out of the home, the daemon, the network and the
sign-ins of whoever runs it. They reach into a few private names because resetting process
state is what they are for; tests themselves may not.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import stat
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

import hmz.coganchor.backends
import hmz.coganchor.models
from tests.support import daemons

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator

    from hmz.coganchor._internal.model.accounts import Model

#: Asking a backend what it runs, kept so that `asking` can give it back.
_ASKS = hmz.coganchor.models.ask

#: Each base directory Humanize keeps one of its own in, by the variable that moves it and
#: where it is otherwise, under `HOME`.
BASES = {
    "XDG_CONFIG_HOME": ".config",
    "XDG_DATA_HOME": ".local/share",
    "XDG_STATE_HOME": ".local/state",
    "XDG_CACHE_HOME": ".cache",
}


def _theirs(variable: str, otherwise: str) -> Path:
    """One of Humanize's directories of whoever runs the suite, as `hmz` finds it."""
    said = Path(os.environ.get(variable, ""))
    return (said if said.is_absolute() else Path.home() / otherwise) / "hmz"


#: The home of whoever runs the suite, read before any fixture names another -- each of its
#: directories, and `~/.hmz` where every release before kept it: what no test may write into.
_THEIR_HOMES = (*(_theirs(*one) for one in BASES.items()), Path.home() / ".hmz")

#: Their `HOME` and `PATH`, read as early: what `e2e`, which signs in as them and runs
#: what they installed, is given back for a test (`as_them`), the suite's own being neither.
THEIRS = {"HOME": str(Path.home()), "PATH": os.environ.get("PATH", os.defpath)}


#: How much room a place must have left to hold a session's directories: the integration tests
#: alone write gigabytes there, a copy of `coganchor` for each machine a test reaches.
_ROOM = 4 << 30

#: Whether this is a GitHub Actions run, which sets the variable itself: a runner whose disk
#: has no place but its home's `.cache` besides the temporary directories.
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"

#: A directory somebody names to keep the suite's directories in, apart from every temporary
#: directory, where theirs holds no place that does not write into their home: set to one on a
#: disk with room (`_ROOM`), it is used as `THEIR_CACHE` is on CI.
HOMES = os.environ.get("HMZ_TEST_HOMES")

#: The `.cache` of whoever runs the suite, which the suite keeps its directories in on a CI
#: runner alone (`ON_CI`, `_apart`): anywhere else the suite never writes into the real home,
#: and what it writes there would count against a quota.
THEIR_CACHE = Path(THEIRS["HOME"]) / ".cache"

#: Where the suite keeps its directories apart from every temporary directory, where it does:
#: the directory `HMZ_TEST_HOMES` names, else `THEIR_CACHE` on a CI runner, else none.
APART_IN = (
    Path(HOMES).resolve() if HOMES else (THEIR_CACHE.resolve() if ON_CI else None)
)


def _temporary_choice() -> tuple[str, Path]:
    """The temporary directory `tempfile` would use, and what names it.

    The same candidates in the same order (`TMPDIR`, `TEMP`, `TMP`, `/tmp`, `/var/tmp`,
    `/usr/tmp`, the working directory) and the same need of one -- a directory that can be
    made entries in -- but not its way of trying one, `tempfile.gettempdir`, which writes a
    file into it: one in the real home would be written to before the suite had looked at
    where it is. Resolved, links and `..` followed, so that the place looked at is the place
    used.

    Returns:
      The variable, or the place, that named it, and the directory.
    """
    named = [(name, os.environ.get(name)) for name in ("TMPDIR", "TEMP", "TMP")]
    named += [(path, path) for path in ("/tmp", "/var/tmp", "/usr/tmp")]
    named.append(("the working directory", str(Path.cwd())))
    for name, value in named:
        if not value:
            continue
        # As `tempfile` reads it: the name made absolute and normalised, then looked at.
        where = os.path.abspath(value)  # noqa: PTH100 -- `..` read lexically, as `tempfile`
        with contextlib.suppress(OSError):
            if Path(where).is_dir() and os.access(where, os.W_OK | os.X_OK):
                return name, Path(where).resolve()
    return "/tmp", Path("/tmp").resolve()


def _tmpdir() -> Path:
    """The temporary directory (:func:`_temporary_choice`)."""
    return _temporary_choice()[1]


#: The temporary directories a fence writes, as this run began: `/tmp`, `/var/tmp` and `TMPDIR`.
_TEMPORARIES = (Path("/tmp"), Path("/var/tmp"), _tmpdir())

#: The home of whoever runs the suite, with every link and `..` followed: what no directory of
#: the suite's may be within, but on a CI runner (`ON_CI`).
_REAL_HOME = Path(THEIRS["HOME"]).resolve()


def guards_the_home() -> bool:
    """Whether the real home is one the suite keeps out of.

    Not `/`, which a container with no passwd entry has, nor a place within the system's
    temporary directories (`/tmp`, `/var/tmp`), which every run writes to; but where the
    temporary directory chosen is the home, or has it within, it is the home's own, and a
    directory a variable names that has the home within is nobody's but theirs: guarded.
    """
    if len(_REAL_HOME.parts) <= 1:
        return False
    if _in_real_home(_tmpdir()):
        return True
    return not any(
        one.resolve() != _REAL_HOME and _REAL_HOME.is_relative_to(one.resolve())
        for one in _TEMPORARIES[:2]
    )


def _holds_the_real_home(place: Path) -> bool:
    """Whether `place` is the real home or a directory that has it within, as it is on disk."""
    resolved = place.resolve()
    for one in (_REAL_HOME, *_REAL_HOME.parents):
        with contextlib.suppress(OSError):
            if resolved.samefile(one):
                return True
    return False


def _in_real_home(place: Path) -> bool:
    """Whether `place`, relative to the working directory where it is, is within their home.

    By what it is on disk: a name that differs only in case, on a file system that does not
    tell them apart, is the home too.
    """
    resolved = place.resolve()
    for one in (resolved, *resolved.parents):
        with contextlib.suppress(OSError):
            if one.samefile(_REAL_HOME):
                return True
    return False


#: A directory a session made, by the process that made it and the host and process namespace
#: it ran in: pytest's base (`hmzp`), or one process's session directory (`hmzs`). Short, as a
#: socket's path under one must be.
_SESSION = re.compile(r"hmz[psq](\d+)x([0-9a-f]{6})-")


def _here() -> str:
    """This host and process namespace, as a session's directories are named after them.

    A process id means nothing on another host, nor in another namespace sharing a home; a host
    is told by its machine id as well as its name, which two clones may share.
    """
    machine = space = ""
    with contextlib.suppress(OSError):
        machine = Path("/etc/machine-id").read_text().strip()
    with contextlib.suppress(OSError):
        space = str(Path("/proc/self/ns/pid").stat().st_ino)
    said = f"{os.uname().nodename}:{machine}:{space}".encode()
    return hashlib.sha256(said).hexdigest()[:6]


def _usable(base: Path) -> bool:
    """Whether `base` is a directory of this user's it may make entries in, with room."""
    try:
        held = base.stat()
        free = shutil.disk_usage(base).free
    except OSError:
        return False
    return (
        stat.S_ISDIR(held.st_mode)
        and held.st_uid == os.getuid()
        and os.access(base, os.W_OK | os.X_OK)
        and free >= _ROOM
    )


def _places() -> tuple[Path, ...]:
    """Where a session may keep its directories, in the order they are preferred.

    On Linux the directory `HMZ_TEST_HOMES` names where it is set, and on a CI runner
    `THEIR_CACHE`, apart from every temporary directory a fence writes, and then the temporary
    directory; anywhere else that alone -- on a Mac, which has no Landlock, and on a machine of
    somebody's, whose home the suite does not write into. Never the login's runtime directory,
    which is in memory and smaller than what the suite writes.
    """
    temporary = _tmpdir()
    if sys.platform == "darwin":
        return (temporary,)
    return (APART_IN, temporary) if APART_IN is not None else (temporary,)


def _apart() -> Path:
    """Where a session keeps its directories: apart from every temporary directory a fence writes.

    A fence that writes its workdir writes `/tmp`, `/var/tmp` and `TMPDIR` too, and every fence
    on Linux writes `/dev/shm`; Landlock refuses a fence whose temporary directory holds a store
    of Humanize's -- a home's directories, `~/.hmz`, the machine directory -- rather than take
    that directory's write, and withdraws `/dev/shm` from one. So the session's test
    directories, homes and machine directories are kept under none of them where there is a
    place for it, as on a CI runner: in `THEIR_CACHE` where it has room, the one place on its
    disk beside the temporary directories, and in the temporary directory where it has not --
    as on every other machine, where the suite keeps out of the real home.
    """
    *preferred, last = _places()
    if preferred and not HOMES:
        with contextlib.suppress(OSError):
            THEIR_CACHE.mkdir(mode=0o700, exist_ok=True)
    return next((one for one in preferred if _usable(one)), last)


def _swept(places: Iterable[Path]) -> None:
    """Takes away what sessions that are gone left of this user's where sessions keep theirs.

    A run that was killed takes nothing away: each directory names the process that made it,
    with the host and namespace it ran in, and one of this host and namespace whose process is
    no longer there is no session's any more. Another host's are left alone.
    """
    here = _here()
    # And `/tmp`, where a session keeps its socket directories if its own are too long (`_sockets`).
    for place in (*places, Path("/tmp")):
        with contextlib.suppress(OSError):
            for one in place.iterdir():
                made = _SESSION.match(one.name)
                if made is None or made.group(2) != here:
                    continue
                held = one.lstat()
                if not stat.S_ISDIR(held.st_mode) or held.st_uid != os.getuid():
                    continue
                try:
                    os.kill(int(made.group(1)), 0)
                except ProcessLookupError:
                    shutil.rmtree(one, ignore_errors=True)
                except OSError:
                    continue


def _keeps_out_of_the_real_home(config: pytest.Config) -> None:
    """Refuses, before anything is written or swept, a run that would keep its files in the home.

    What the suite makes in the home of whoever runs it counts against a quota, and it never
    writes there, but on a CI runner, which has no other place (`ON_CI`). The places a run is
    told of are looked at as they resolve, so that a link or a `..` does not hide one.

    Raises:
      pytest.UsageError: Naming the variable or option that put the run there.
    """
    if (base := config.option.basetemp) and _holds_the_real_home(Path(base)):
        # Anywhere, whatever else is not guarded: pytest empties a base before it uses it.
        raise pytest.UsageError(
            f"--basetemp={base} is your home, {_REAL_HOME}, or has it within: pytest would "
            "empty it"
        )
    if ON_CI or len(_REAL_HOME.parts) <= 1:
        return
    # What a run is told of, whatever else the home is exempt from: a base or a place for the
    # homes within it is the home's own to lose.
    named = [("--basetemp", config.option.basetemp)]
    if HOMES:
        named.append(("HMZ_TEST_HOMES", HOMES))
    if guards_the_home():
        what, tmpdir = _temporary_choice()
        named.append((what, tmpdir))
    for what, place in named:
        if place and _in_real_home(Path(place)):
            raise pytest.UsageError(
                f"{what}={place} is in your home, {_REAL_HOME}, which the suite never writes "
                "into and which has a quota: name a directory outside it"
            )


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Puts pytest's own base, every test's `tmp_path` under it, apart (:func:`_apart`).

    Set before pytest reads it, by the process that hands each worker its own beneath it; one
    named on the command line is kept, and the session's directories go beside it then. Made
    fresh, after what killed runs left is taken away.
    """
    if hasattr(config, "workerinput"):
        return
    _keeps_out_of_the_real_home(config)
    if config.option.basetemp:
        # As it was looked at: resolved, so that what is swept and made is what was checked. A
        # link itself is no base: pytest would empty what it leads to.
        given = Path(config.option.basetemp).absolute()
        # Nor one that is a link read the other way: a `..` after a link names, lexically,
        # the link itself or what it is beside, and followed on disk, what it leads to.
        named = Path(os.path.normpath(given))
        if (
            given.is_symlink()
            or named.is_symlink()
            or named.resolve() != given.resolve()
        ):
            raise pytest.UsageError(
                f"--basetemp={config.option.basetemp} goes through a link"
            )
        config.option.basetemp = str(given.resolve())
        _swept([Path(config.option.basetemp).parent])
        return
    _swept(_places())
    made = tempfile.mkdtemp(prefix=f"hmzp{os.getpid()}x{_here()}-", dir=_apart())
    config.option.basetemp = made
    config.stash[_MADE] = Path(made)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Takes away the base :func:`pytest_configure` made, once every test passed.

    After a failure it is kept for its files, and taken away when the next run starts.
    """
    made = session.config.stash.get(_MADE, None)
    if made is not None and exitstatus == pytest.ExitCode.OK:
        shutil.rmtree(made, ignore_errors=True)


#: The base :func:`pytest_configure` made for pytest, where it made one.
_MADE = pytest.StashKey[Path]()


def _in_temporary(place: Path) -> bool:
    """Whether `place` is within a temporary directory a fence writes (:data:`_TEMPORARIES`)."""
    return any(place.resolve().is_relative_to(one.resolve()) for one in _TEMPORARIES)


@pytest.fixture
def apart(_temporary: Path, _sockets: Path) -> None:
    """Skips a test of a fence that writes a temporary directory, where the suite's are in one.

    Landlock refuses such a fence while a store of Humanize's -- the machine directory, a home
    -- is in that directory, and the suite keeps them apart from every temporary directory on
    a CI runner alone (:data:`ON_CI`): a test that needs the fence held is for there.
    """
    if _in_temporary(_temporary) or _in_temporary(_sockets):
        pytest.skip(
            "the suite's homes and machine directories are in a temporary directory here, "
            "which Landlock refuses a fence that writes it: set HMZ_TEST_HOMES to a directory "
            "outside them, on a disk with 4 GB free"
        )


def pytest_report_header(config: pytest.Config) -> list[str]:
    """Says, over the run, what will make tests fail that no test can help.

    That no `coganchor` is built for this checkout, where none is: a new worktree has none,
    the Cargo `target/` not being in the repository, and every test that runs a turn then fails
    after waiting its patience out. And, on Linux, a store in a temporary directory every fence
    that writes its workdir writes -- a machine directory of this user's left there, or the
    homes of a run whose pytest base was named there -- which Landlock can keep out only by
    refusing the fence.
    """
    from hmz.coganchor import binary

    said: list[str] = []
    if binary.found() is None:
        said.append(
            "hmz: NO coganchor IS BUILT FOR THIS CHECKOUT, and every test that runs a turn "
            "will fail: run `cargo build -p coganchor`, or name a "
            f"build with {binary.VARIABLE}"
        )
    if sys.platform != "linux":
        return said
    for shared in _TEMPORARIES[:2]:
        left = shared / f"hmz-{os.getuid()}"
        if left.is_dir() and not left.is_symlink():
            said.append(
                f"hmz: {left} is there: under Landlock, a test fence that writes {shared} is "
                "refused while it is; remove it once no Humanize process uses it"
            )
    base = config.option.basetemp
    if not base:
        return said
    beside = Path(base).parent
    if _in_temporary(Path(base)):
        said.append(
            f"hmz: the homes and machine directories of the tests are in {beside}, a temporary "
            "directory, beside pytest's base: under Landlock, a test fence that writes it is "
            "refused"
        )
    else:
        said.append(
            f"hmz: the homes and machine directories of the tests are in {beside}, beside "
            "pytest's base and apart from every temporary directory"
        )
    return said


@pytest.fixture(autouse=True)
def _humanize_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A home of the test's own; no crash reports, no price, release or flowverse fetch.

    A daemon a test starts fetches every flowverse's index as it starts, in a process this
    one cannot patch: `git` there is told that GitHub is a directory that is not there, so
    that its clone fails at once, as `_clones_nothing_elsewhere` fails one here. By variables
    as well as by the home (:func:`quieted`), for one whose settings are not the home's.
    """
    _home_at(monkeypatch, home_of(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{tmp_path / 'no-github'}/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/")
    for mod_name in ("hmz.sdk._internal.telemetry", "hmz.tui._internal.telemetry"):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "again"):
            mod.again()


@pytest.fixture(autouse=True)
def _keeps_git_on_this_machine(_humanize_home: None) -> None:
    """Fails a test whose home would let a daemon it starts fetch from another machine.

    Read as that daemon's `git` reads it, from the settings of the home
    (:func:`off_github`): variables that say the same are not handed on to it.
    """
    at = Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "config"
    said = at.read_text().splitlines() if at.is_file() else []
    if left := [one for one in _ELSEWHERE if f"\tinsteadOf = {one}" not in said]:
        pytest.fail(
            f"{at} lets git reach {left}: begin the home with "
            "`tests.support.homes.off_github`",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _no_real_agents(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hides every coding agent installed here. `e2e` overrides this."""
    hide_agents(_temporary, monkeypatch)


#: The system's own directories and this Python's: a `PATH` no coding agent is found on.
_SEARCHED = (str(Path(sys.executable).parent), "/usr/bin", "/bin", "/usr/sbin", "/sbin")


#: What every test's settings file starts with: no crash reports, and no price, release or
#: harness scan fetched. A test writing a settings file of its own starts it with this.
QUIET = (
    "enable_sentry = false\nprices = false\nreleases = false\nscan_harnesses = false\n"
    # A chat titled by its first line: a title asked of a stand-in would say what it did.
    "chat.titles = false\n"
)


def setting(*key: str, value: object) -> None:
    """Sets one setting in the settings file of the home a test is in, leaving the rest.

    Args:
      key: Its key, after the keys of the tables it is in, outermost first.
      value: What it is set to.
    """
    import tomlkit

    at = Path(os.environ["XDG_CONFIG_HOME"]) / "hmz" / "settings.toml"
    held = tomlkit.parse(at.read_text()) if at.is_file() else tomlkit.document()
    table: Any = held
    for one in key[:-1]:
        table = table.setdefault(one, tomlkit.table())
    table[key[-1]] = value
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(tomlkit.dumps(held))


def places(under: Path) -> dict[str, str]:
    """A home under one directory, as the variables naming it: each base a directory of its own.

    `<under>/config`, `<under>/data`, `<under>/state` and `<under>/cache`, Humanize's own
    directory `hmz` in each. Its clients start the daemon of this run (`daemons.begins`).
    """
    said = {
        one: str(under / one.removeprefix("XDG_").removesuffix("_HOME").lower())
        for one in BASES
    }
    daemons.begins(said["XDG_DATA_HOME"])
    return said


def own(home: Path) -> dict[str, str]:
    """A home where a person's own is, under their home directory, as the variables naming it.

    Its clients start the daemon of this run (`daemons.begins`).
    """
    said = {one: str(home / otherwise) for one, otherwise in BASES.items()}
    daemons.begins(said["XDG_DATA_HOME"])
    return said


def home_of(tmp_path: Path) -> Path:
    """Where a test's home is: beside its temporary directory, which it leaves empty."""
    return tmp_path.with_name(f"{tmp_path.name}.home")


def quieted(under: Path) -> None:
    """Starts the settings files of a home under one directory, Humanize's with :data:`QUIET`.

    Where it has none yet: the home is as :func:`places` lays it out. And has its `git` fetch
    nothing (:func:`off_github`).
    """
    at = under / "config" / "hmz" / "settings.toml"
    if not at.exists():
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(QUIET)
    off_github(under / "config")


#: How `git` begins the address of each repository on another machine.
_ELSEWHERE = ("https://", "http://", "git://", "ssh://", "git@")

#: And of one this machine serves, as a test may: the longer beginning is the one git goes by.
_SERVED_HERE = ("http://127.0.0.1", "http://localhost", "http://[::1]")


def off_github(config: Path) -> None:
    """Tells `git` that GitHub, and every other machine, is a directory that is not there.

    In what `XDG_CONFIG_HOME` names: `no-github` there for GitHub, `no-network` for the rest. A
    daemon fetches every flowverse as it starts. By git's own settings, as it hands `git` few of
    the variables it was started with.
    """
    at = config / "git" / "config"
    if at.exists():
        return
    said = [
        f'[url "{to}"]\n\tinsteadOf = {one}\n'
        for to, one in [
            (f"{config / 'no-github'}/", "https://github.com/"),
            *((f"{config / 'no-network'}/", one) for one in _ELSEWHERE),
            *((one, one) for one in _SERVED_HERE),
        ]
    ]
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("".join(said))


def rehome(monkeypatch: pytest.MonkeyPatch, under: Path) -> None:
    """Moves a test to another machine, its home under one directory (:func:`places`).

    Until the test ends. Its runtime directory is another too, beside the test's own and named
    after it, so that the daemon of the machine it was on is not found.
    """
    monkeypatch.setenv("XDG_RUNTIME_DIR", _beside())
    _home_at(monkeypatch, under)


def _beside() -> str:
    """Another runtime directory, beside this one and named after it."""
    was = Path(os.environ["XDG_RUNTIME_DIR"])
    return tempfile.mkdtemp(prefix=f"{was.name}.", dir=was.parent)


def _home_at(monkeypatch: pytest.MonkeyPatch, under: Path) -> None:
    quieted(under)
    for name, value in places(under).items():
        monkeypatch.setenv(name, value)


@contextlib.contextmanager
def homed(under: Path) -> Generator[Path]:
    """This process's home under one directory (:func:`places`) for a block, and then not.

    Yields:
      Its data directory, which holds epics and chats.
    """
    was = {one: os.environ.get(one) for one in (*BASES, "XDG_RUNTIME_DIR")}
    quieted(under)
    os.environ |= {**places(under), "XDG_RUNTIME_DIR": _beside()}
    try:
        yield under / "data" / "hmz"
    finally:
        for one, value in was.items():
            if value is None:
                os.environ.pop(one, None)
            else:
                os.environ[one] = value


def as_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give an end-to-end test the caller's home and executable search path."""
    monkeypatch.setenv("HOME", THEIRS["HOME"])
    monkeypatch.setenv("PATH", daemons.path(*THEIRS["PATH"].split(os.pathsep)))


def hide_agents(temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hides every coding agent installed here, so a test that forgot its stand-in fails.

    Humanize looks for a CLI on `PATH`, then where an installer puts one: `PATH` is narrowed
    to the system's own directories and this Python's, and where an installer puts one to
    those under the home, which is the test's own.
    """
    monkeypatch.setenv("HOME", tempfile.mkdtemp(prefix="home-", dir=temporary))
    monkeypatch.setenv("PATH", daemons.path(*_SEARCHED))
    installed = hmz.coganchor.backends._INSTALLED_AT  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(
        hmz.coganchor.backends,
        "_INSTALLED_AT",
        tuple(one for one in installed if one.startswith("~")),
    )


@pytest.fixture(scope="session")
def _temporary(
    tmp_path_factory: pytest.TempPathFactory, pytestconfig: pytest.Config
) -> Iterator[Path]:
    """A short directory for the session beside pytest's base, and so apart as that is.

    Socket paths under it stay short, and a file moves between it and a test's `tmp_path` on
    one filesystem. Each test's `TMPDIR` and runtime directory are in it, and the homes, none
    within another. A Mac, which has no Landlock, allows a socket's path 104 bytes, and its
    temporary directory takes half of them: there it is in the temporary directory, under a
    shorter name.
    """
    if sys.platform == "darwin":
        beside, prefix = _tmpdir(), "hmz-"
    else:
        base = tmp_path_factory.getbasetemp()
        # A worker's base is its own within the run's.
        worker = hasattr(pytestconfig, "workerinput")
        beside = base.parent.parent if worker else base.parent
        prefix = f"hmzs{os.getpid()}x{_here()}-"
    if not ON_CI and guards_the_home() and _in_real_home(beside):
        # What a worker was told of, as the controller was (`_keeps_out_of_the_real_home`): not
        # an exit, which leaves the controller to crash without a word of why.
        pytest.fail(
            f"{beside} is in your home, which the suite never writes into",
            pytrace=False,
        )
    held = Path(tempfile.mkdtemp(prefix=prefix, dir=beside))
    (held / "run").mkdir()
    try:
        yield held
    finally:
        shutil.rmtree(held, ignore_errors=True)


#: The longest the suite's own sockets begin below its session directory:
#: `run/<test>/hmz/edge-<digits>.sock`, the longest a machine directory holds.
_SOCKET_TAIL = len("/run/99999/hmz/") + len("edge-0123456789abcdef.sock")


@pytest.fixture(scope="session")
def _sockets(_temporary: Path) -> Iterator[Path]:
    """Where each test's `TMPDIR` and runtime directory are made, short enough for sockets.

    The session's own, where a socket's path fits below it (`hmz.reach.unix.LONGEST`, which
    the daemon holds a path to); else a short one in `/tmp` of this session's alone, as the
    daemon makes its own there: a long `--basetemp` would otherwise leave the daemon, the
    relay and the controller no path to bind, which fails as a refusal and never as a skip.
    A fence that writes `/tmp` is then refused by Landlock while a machine directory is in it,
    which `apart` reads as it does of the homes: `HMZ_TEST_HOMES` names a short place apart.
    """
    from hmz.sdk._internal.reach.unix import LONGEST

    if len(os.fsencode(_temporary)) + _SOCKET_TAIL <= LONGEST:
        yield _temporary
        return
    held = Path(tempfile.mkdtemp(prefix=f"hmzq{os.getpid()}x{_here()}-", dir="/tmp"))
    try:
        (held / "run").mkdir()
        yield held
    finally:
        shutil.rmtree(held, ignore_errors=True)


@pytest.fixture(autouse=True, scope="session")
def _suite_places(_temporary: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """A home and a `TMPDIR` of the suite's own under every test's, never given back.

    `hmz.places` reads the environment at each call, and a test's own
    (`_humanize_home`, `_machine_temp`) are undone as it ends: a thread that outlives its test
    -- a host letting go of a chat, a flowverse fetch -- would write into the home, and reach
    the daemon, of whoever runs the suite. What a test's are undone to is the suite's, which
    stay named after the last test for the same reason. So are `HOME` and `PATH`, which
    `_no_real_agents` sets for a test and undoes as well: `~` there would be their home --
    `~/.hmz/flows`, a workspace `~` -- and their `PATH` holds the agents they installed.
    `e2e`, which signs in as them, takes theirs back for each test (`as_them`).
    """
    # Pytest's own base is worked out of the temporary directory once: before that moves.
    tmp_path_factory.getbasetemp()
    between = _temporary / "between"
    between.mkdir()
    nobody = _temporary / "nobody"
    nobody.mkdir()
    # The machine directory is the suite's own, never the login session's, and apart from every
    # temporary directory, as the homes are.
    os.environ["XDG_RUNTIME_DIR"] = str(_temporary / "run")
    os.environ |= places(_temporary / "home") | {
        "HOME": str(nobody),
        "PATH": daemons.path(*_SEARCHED),
        "TMPDIR": str(between),
    }
    quieted(_temporary / "home")
    tempfile.tempdir = str(between)


#: A file of that home is read for a test directory's name only this far back from its end.
_TAIL = 1 << 20


def kept_there() -> dict[str, tuple[int, int]]:
    """What the home of whoever runs the suite holds, each as it was last written.

    By path: a directory's entries by name alone (an epic, a chat, a flowverse, a provider), a
    file by when it was written and how long it is (`settings.toml`, `history.jsonl`).
    """
    held: dict[str, tuple[int, int]] = {}
    for home in _THEIR_HOMES:
        try:
            top = list(os.scandir(home))
        except OSError:
            continue
        for one in top:
            try:
                if one.is_dir(follow_symlinks=False):
                    held.update(
                        {
                            str(Path(one.path, under.name)): (0, 0)
                            for under in os.scandir(one)
                        }
                    )
                else:
                    found = one.stat(follow_symlinks=False)
                    held[one.path] = (found.st_mtime_ns, found.st_size)
            except OSError:
                continue
    return held


def _slug(path: str) -> str:
    """A path as a directory kept for it is named: every other character a dash."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def _names(path: Path, since: int, marks: frozenset[bytes]) -> bool:
    """Whether a file names one of the suite's directories in what was added past `since`."""
    try:
        with path.open("rb") as held:
            held.seek(0, os.SEEK_END)
            # A little before, so that a name written across the old end is still whole.
            held.seek(max(0, since - 4096, held.tell() - _TAIL))
            said = held.read()
    except OSError:
        return False
    return any(mark in said for mark in marks)


def written_there(
    before: dict[str, tuple[int, int]], marks: frozenset[str]
) -> list[str]:
    """What changed in that home since `before` that names one of the suite's directories.

    Whoever runs the suite may be using Humanize meanwhile: only what names a directory of
    the suite's (`marks`) is a test's doing. Read, never written.
    """
    encoded = frozenset(mark.encode() for mark in marks)
    found: list[str] = []
    for name, (written, size) in sorted(kept_there().items()):
        was = before.get(name)
        if was == (written, size):
            continue
        at = Path(name)
        if at.parent in _THEIR_HOMES:
            # Read from where it ended if it only grew, as a history does; whole otherwise.
            grown = was is not None and size >= was[1]
            named = _names(at, was[1] if was and grown else 0, encoded)
        else:
            named = any(_slug(mark) in name for mark in marks) or bool(
                _holding(at, encoded)
            )
        if named:
            found.append(name)
    return found


class _TheirHome:
    """That home as it was last looked at, and what names one of the suite's directories."""

    def __init__(self, marks: frozenset[str]) -> None:
        self._marks = marks
        self._before = kept_there()

    def check(self) -> None:
        """Fails whatever is running if a test's directory was written there since last asked."""
        before, self._before = self._before, kept_there()
        if written := written_there(before, self._marks):
            pytest.fail(
                f"wrote into the home of whoever runs the suite: {', '.join(written)} -- "
                "a test writes only under the home `_humanize_home` gives it",
                pytrace=False,
            )


@pytest.fixture(scope="session")
def _their_home(
    _suite_places: None,
    _temporary: Path,
    _sockets: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[_TheirHome]:
    """The home of whoever runs the suite, looked at once more after the last test."""
    places = (_temporary, _sockets, tmp_path_factory.getbasetemp())
    held = _TheirHome(
        frozenset(str(one) for place in places for one in (place, place.resolve()))
    )
    yield held
    held.check()


@pytest.fixture(autouse=True)
def _writes_no_real_home(_their_home: _TheirHome) -> Iterator[None]:
    """Fails the test after which the home of whoever runs the suite names a test directory."""
    yield
    _their_home.check()


_tests = itertools.count(1)


@pytest.fixture(autouse=True)
def _machine_temp(_sockets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A `TMPDIR` per test, and a runtime directory beside it, so each finds its own daemon."""
    test = f"{next(_tests)}"
    held = _sockets / test
    held.mkdir()
    monkeypatch.setenv("TMPDIR", str(held))
    monkeypatch.setattr(tempfile, "tempdir", str(held))
    run = _sockets / "run" / test
    run.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))


@pytest.fixture(autouse=True, scope="session")
def _makes_no_machine_directory_everybody_shares() -> Iterator[None]:
    """Fails a suite that leaves `/tmp/hmz-<uid>`, which holds up every other Humanize here.

    While it is there Landlock refuses each fence that writes `/tmp`. What made it was started
    with neither `XDG_RUNTIME_DIR` nor `TMPDIR` naming a directory that is there, as a stand-in
    for another machine may start it, or one that begins as its home is taken away. Looked at
    once every test is over: another suite of this user's may make it for a moment.
    """
    if sys.platform == "win32":
        yield
        return
    shared = Path("/tmp") / f"hmz-{os.getuid()}"
    before = os.path.lexists(shared)
    yield
    if not before and os.path.lexists(shared):
        held = sorted(one.name for one in shared.glob("*"))
        pytest.fail(
            f"{shared} was made while the suite ran, and holds {held}: start what it starts "
            "with a TMPDIR and an XDG_RUNTIME_DIR of its own",
            pytrace=False,
        )


def _handlers() -> dict[int, Any]:
    """Every signal's handler but `SIGALRM`, which pytest-timeout owns."""
    held: dict[int, Any] = {}
    for one in signal.valid_signals():
        if one == signal.SIGALRM:
            continue
        try:
            held[int(one)] = signal.getsignal(one)
        except (OSError, ValueError):
            continue
    return held


@pytest.fixture(autouse=True, scope="session")
def _hears_interrupts() -> Iterator[None]:
    """Hears `SIGINT` even in a suite started with it ignored, which children would inherit."""
    if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
        yield
        return
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)


@pytest.fixture(autouse=True)
def _leaves_the_signals_as_it_found_them() -> Iterator[None]:
    """Fails a test that changed a signal handler, and puts it back for the next one."""
    before = _handlers()
    yield
    after = _handlers()
    changed = [one for one in before if after.get(one) != before[one]]
    for one in changed:
        was = before[one]
        signal.signal(one, signal.SIG_DFL if was is None else was)
    if changed:
        names = sorted(signal.strsignal(one) or str(one) for one in changed)
        pytest.fail(f"left these signals handled otherwise than it found them: {names}")


#: Sign-ins that refresh themselves: the variable moving the CLI's home, its default, the file.
#: A copy that refreshes apart from the original gets the original revoked.
_SIGN_INS = (
    ("CODEX_HOME", ".codex", "auth.json"),
    ("CLAUDE_CONFIG_DIR", ".claude", ".credentials.json"),
)
_REFRESH_KEYS = frozenset({"refresh_token", "refreshtoken", "refresh"})


def _refresh_tokens() -> frozenset[bytes]:
    found: set[bytes] = set()

    def walk(said: object) -> None:
        if isinstance(said, dict):
            for key, value in cast("dict[str, object]", said).items():
                if (
                    key.lower() in _REFRESH_KEYS
                    and isinstance(value, str)
                    and len(value) > 15
                ):
                    found.add(value.encode())
                walk(value)
        elif isinstance(said, list):
            for value in cast("list[object]", said):
                walk(value)

    for variable, default, name in _SIGN_INS:
        home = Path(os.environ.get(variable) or Path(THEIRS["HOME"]) / default)
        try:
            walk(json.loads((home / name).read_bytes()))
        except (OSError, ValueError):
            continue
    return frozenset(found)


def _holding(root: Path, tokens: frozenset[bytes]) -> list[str]:
    held: list[str] = []
    for path in root.rglob("*"):
        try:
            found = path.lstat()
            if not stat.S_ISREG(found.st_mode) or found.st_size > 1 << 20:
                continue
            said = path.read_bytes()
        except OSError:
            continue
        if any(token in said for token in tokens):
            held.append(str(path))
    return held


@pytest.fixture(autouse=True, scope="session")
def _copies_no_sign_in(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Fails the run if any test left a copy of this machine's own sign-in in its temp dirs."""
    before = _refresh_tokens()
    yield
    tokens = before | _refresh_tokens()
    if tokens and (copied := _holding(tmp_path_factory.getbasetemp(), tokens)):
        pytest.fail(
            "a test copied this machine's own sign-in to "
            + ", ".join(copied)
            + " -- use the CLI's own home in place instead",
            pytrace=False,
        )


def _elsewhere(url: str) -> bool:
    """Whether git cloning `url` would leave this machine (`file://` does not)."""
    scheme, found, _ = url.partition("://")
    if found:
        return scheme.lower() != "file"
    before, found, _ = url.partition(":")
    return bool(found) and "/" not in before


@pytest.fixture(autouse=True)
def _asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never starts a real coding agent to ask what models it runs."""

    def refuse(cli: str, provider: str = "", seconds: float = 0.0) -> tuple[Model, ...]:
        raise AssertionError(f"the suite does not start {cli} to ask what it runs")

    monkeypatch.setattr(hmz.coganchor.models, "ask", refuse)


@pytest.fixture
def asking(_asks_nothing: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gives a test about the asking the real `hmz.coganchor.models.ask` back."""
    monkeypatch.setattr(hmz.coganchor.models, "ask", _ASKS)
