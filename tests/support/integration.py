"""Shared fixtures and teardown hooks for integration tests (package-local and cross-package).

The stand-in loops live in `tests/support/flows/` beside this file, written by this repository
in the shape of the ones `official` lists, and `loops` puts them where an install out of it
would, so `-f goal` names one in a test as it does on a machine that installed it.

Every `coganchor controller` and shared anchor an integration test leaves behind is ended with
it, every env driver it made let go of, and the watcher of notices it started stopped. A failed
integration test shows the end of every `daemon.log` it left.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

#: The stand-in loops, one directory apiece.
FLOWS = Path(__file__).parent / "flows"


def _is_integration_test(path: Path) -> bool:
    """Whether `path` lives inside a `tests/integration/` tree."""
    parts = path.parts
    return any(
        parts[i] == "tests" and parts[i + 1] == "integration"
        for i in range(len(parts) - 2)
    )


@pytest.fixture
def loops(_humanize_home: None) -> None:
    """Puts the stand-in loops where the flows installed out of `official` are kept."""
    from hmz.daemon._internal.model.verses import OFFICIAL
    from hmz.runtime.flowing.index import kept

    shutil.copytree(FLOWS, kept(OFFICIAL), ignore=shutil.ignore_patterns("__pycache__"))


#: What a daemon, a host's runner and a controller write down when they cannot go on.
DAEMON_LOG = "daemon.log"

#: How much of the end of each of those a failed test shows.
_SHOWN = 1 << 14

#: Where each test's own `TMPDIR` and runtime directory are, as its setup made them: a test may
#: undo its monkeypatching before it fails, which sets back the suite's own.
_TEMP = pytest.StashKey[set[Path]]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """An integration test whose call failed shows the end of every `daemon.log` it left.

    Its failure often only says that a daemon or a runner went, "daemon.log says why": these
    are those logs, each a regular file under the test's own `TMPDIR`, its runtime directory,
    where its machine directory is, or its `tmp_path`.
    """
    report = yield
    if not _is_integration_test(item.path):
        return report
    if call.when == "setup":
        item.stash[_TEMP] = {
            Path(os.environ[name])
            for name in ("TMPDIR", "XDG_RUNTIME_DIR")
            if name in os.environ
        }
    if call.when != "call" or not report.failed:
        return report
    places: set[Path] = set(item.stash[_TEMP]) if _TEMP in item.stash else set()
    tmp_path = getattr(item, "funcargs", {}).get("tmp_path")
    if isinstance(tmp_path, Path):
        places.add(tmp_path)
    for log in sorted({log for place in places for log in place.rglob(DAEMON_LOG)}):
        with contextlib.suppress(OSError):
            if not log.is_file(follow_symlinks=False):
                continue
            with log.open("rb") as file:
                file.seek(0, os.SEEK_END)
                file.seek(max(0, file.tell() - _SHOWN))
                said = file.read(_SHOWN).decode(errors="replace")
            report.sections.append((f"{DAEMON_LOG}: {log}", said or "(empty)"))
    return report


#: The record a `coganchor controller` keeps beside its socket, its pid in it.
CONTROLLER_RECORD = "coganchor.json"

#: The record a machine's shared anchor keeps beside its socket, its pid in it.
ANCHOR_RECORD = "anchor.json"

#: The record a machine's shared cog keeps beside its socket, its pid in it.
COG_RECORD = "cog.json"


def _held(record: Path) -> bool:
    """Whether the controller of `record` still holds its lock, so its pid is still its own."""
    try:
        lock = os.open(f"{record}.lock", os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    else:
        return False
    finally:
        os.close(lock)


@pytest.fixture(autouse=True)
def _controllers_end_with_their_test(
    request: pytest.FixtureRequest, _machine_temp: None
) -> Iterator[None]:
    """Ends every `coganchor controller`, shared anchor and cog a test left in its places.

    Under its `TMPDIR`, and under its runtime directory where it has one of its own.
    """
    if not _is_integration_test(request.path):
        yield
        return
    under = [Path(os.environ["TMPDIR"])]
    if run := os.environ.get("XDG_RUNTIME_DIR"):
        under.append(Path(run))
    yield
    for one in under:
        end_controllers(one)


def end_controllers(under: Path) -> None:
    """Ends every `coganchor controller`, shared anchor and cog recorded anywhere under `under`."""
    records = [
        *under.rglob(CONTROLLER_RECORD),
        *under.rglob(ANCHOR_RECORD),
        *under.rglob(COG_RECORD),
    ]
    for record in records:
        try:
            said: Any = json.loads(record.read_text())
        except (OSError, ValueError):
            continue
        pid: Any = (
            cast("dict[str, Any]", said).get("pid") if isinstance(said, dict) else None
        )
        if (
            not isinstance(pid, int)
            or pid <= 1
            or pid == os.getpid()
            or not _held(record)
        ):
            continue
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, sig)
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except (ProcessLookupError, PermissionError):
                    break
                time.sleep(0.05)
            else:
                continue
            break


@pytest.fixture(autouse=True)
def _notices_watching_ends_with_its_test(
    request: pytest.FixtureRequest,
) -> Iterator[None]:
    """Stops the watcher of notices a test started, in this process, and forgets it."""
    if not _is_integration_test(request.path):
        yield
        return
    yield
    notices = sys.modules.get("hmz.daemon.api.notices")
    if notices is None:
        return
    kept = notices.__dict__
    watching = kept.get("_held")
    if watching is not None:
        watching.close()
        kept["_held"] = None


def _asked_apart[T](ask: Callable[[], T]) -> T:
    """What `ask` answers, asked under a machine directory of its own, whose controller is ended."""
    import tempfile

    asking = Path(tempfile.mkdtemp(prefix="ask-"))
    was = os.environ.get("XDG_RUNTIME_DIR")
    os.environ["XDG_RUNTIME_DIR"] = str(asking)
    try:
        return ask()
    finally:
        if was is None:
            del os.environ["XDG_RUNTIME_DIR"]
        else:
            os.environ["XDG_RUNTIME_DIR"] = was
        end_controllers(asking)


def _supervises() -> bool:
    """Whether a turn can be supervised here: Linux, and a controller that says so."""
    from hmz.coganchor.providers import redirect

    return sys.platform == "linux" and _asked_apart(redirect.supervises)


@pytest.fixture
def supervised(_machine_temp: None) -> None:
    """Skips a test this machine cannot supervise a turn for."""
    if not _supervises():
        pytest.skip("this machine cannot supervise a turn")


@pytest.fixture
def walled_in(supervised: None, apart: None) -> None:
    """Skips a test of an agent supervised here for work elsewhere that Landlock cannot hold."""
    from hmz.coganchor import fence

    if not _asked_apart(lambda: fence.able(fence.LANDLOCK)[0]):
        pytest.skip(
            "this machine has no Landlock (ABI 3 and seccomp) to wall in a supervised agent"
        )


@pytest.fixture
def unsupervised(_machine_temp: None) -> None:
    """Skips a test of a machine that cannot supervise, where this one can: asked as above."""
    if _supervises():
        pytest.skip("this machine can supervise, so the turn would run supervised")


def let_go_of_drivers(under: Path) -> None:
    """Lets go of every env driver this process made, and forgets those a test wrote."""
    hosting = sys.modules.get("hmz.runtime.envdriving.hosting")
    loaded = sys.modules.get("hmz.runtime.envdriving.loaded")
    if hosting is not None:
        hosting.stop_all()
    if loaded is not None:
        loaded.forget()
    base = under.resolve()
    for name, module in list(sys.modules.items()):
        where = getattr(module, "__file__", None)
        if isinstance(where, str) and Path(where).resolve().is_relative_to(base):
            del sys.modules[name]
    sys.path[:] = [
        one
        for one in sys.path
        if not one or not Path(one).resolve().is_relative_to(base)
    ]


@pytest.fixture(autouse=True)
def _drivers_end_with_their_test(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    """Lets go of every env driver this process made during a test."""
    if not _is_integration_test(request.path):
        yield
        return
    yield
    let_go_of_drivers(tmp_path_factory.getbasetemp())
