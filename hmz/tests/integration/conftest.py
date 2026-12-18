"""The loops the integration tests run: stand-ins for the ones the official flowverse lists.

Humanize keeps no flow in the package, so a home nothing was installed into has no flow to
run. The loops in `flows/` beside this file are written by this repository in the shape of
the ones `official` lists, and `loops` puts them where an install out of it would,
so `-f goal` names one in a test as it does on a machine that installed it.

And every `coganchor controller` and shared anchor a test leaves behind is ended with it, and
every env driver it made let go of.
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
    from collections.abc import Callable, Iterator

#: The stand-in loops, one directory apiece.
FLOWS = Path(__file__).parent / "flows"


@pytest.fixture
def loops(_humanize_home: None) -> None:
    """Puts the stand-in loops where the flows installed out of `official` are kept."""
    from hmz.model.verses import OFFICIAL
    from hmz.runtime.flowing.index import kept

    shutil.copytree(FLOWS, kept(OFFICIAL), ignore=shutil.ignore_patterns("__pycache__"))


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
def _controllers_end_with_their_test(_machine_temp: None) -> Iterator[None]:
    """Ends every `coganchor controller`, shared anchor and cog a test left in its places.

    Under its `TMPDIR`, and under its runtime directory where it has one of its own.

    The daemon side starts a controller on demand, and a controller an anchor and a cog, and
    each outlives whatever started it, as it must outlive a daemon; one a test started would
    otherwise wait out its idle time long after the test is over, holding what it spawned.
    """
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


def _asked_apart[T](ask: Callable[[], T]) -> T:
    """What `ask` answers, asked under a machine directory of its own, whose controller is ended.

    One left in the test's would be the one the test went on to use, with the environment it
    was asked in -- before the test put its stand-ins on `PATH`.
    """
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
    """Skips a test this machine cannot supervise a turn for.

    Asked in the test's own places as it is set up, never as its module is imported: the
    question starts a controller, which at import would be the one of the machine directory
    of whoever runs the suite, left there after the run.
    """
    if not _supervises():
        pytest.skip("this machine cannot supervise a turn")


@pytest.fixture
def walled_in(supervised: None, apart: None) -> None:
    """Skips a test of an agent supervised here for work elsewhere that Landlock cannot hold.

    A supervised agent is held to its permission by Landlock whatever `sandbox.backend` says
    (`Agent.unsupervised`), so a host whose kernel has none of what that needs (ABI 3 and
    seccomp, Linux 6.2 or later) refuses the turn, and the test says why it was skipped. Asked
    as `supervised` is, and of the controller itself: a controller that cannot be asked fails
    the test rather than skipping it.
    """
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
    """Lets go of every env driver this process made, and forgets those a test wrote.

    Every driver made is let go of, and every module imported from under `under` -- where
    the tests write their drivers -- forgotten with its directory on the module path: the
    next test's driver of the same module name, at a path of its own, would be refused as
    one whose module is imported from elsewhere already.
    """
    import sys

    from hmz.runtime.envdriving import hosting, loaded

    hosting.stop_all()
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
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    """Lets go of every env driver this process made during a test.

    A driver made is kept as long as the process, and asked by every later ask of it: one
    holding what it read under a test's own `PATH` and stand-in programs would answer the
    next test with them.
    """
    yield
    let_go_of_drivers(tmp_path_factory.getbasetemp())
