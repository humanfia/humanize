"""The loops the integration tests run: stand-ins for the ones the official flowverse lists.

Humanize keeps no flow in the package, so a home nothing was installed into has no flow to
run. The loops in `flows/` beside this file are written by this repository in the shape of
the ones `official` lists, and `loops` puts them where an install out of it would,
so `-f goal` names one in a test as it does on a machine that installed it.

And every `coganchor controller` a test leaves behind is ended with it.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import signal
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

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
def _backend_hosts_end_with_their_test() -> Iterator[None]:
    """Ends the host every env backend a test opened an environment of runs in.

    A host lives as long as the process that started it, which is the whole run of tests: one
    left running would answer the next test with what the environment of this one was -- a
    stand-in `docker` on a `PATH` that test is done with -- rather than start afresh in its.
    """
    yield
    from hmz.runtime.backending.finding import backends
    from hmz.runtime.backending.hosting import hosted

    with contextlib.suppress(OSError):
        for one in backends().backends:
            hosted(one).stop()


@pytest.fixture(autouse=True)
def _controllers_end_with_their_test(_machine_temp: None) -> Iterator[None]:
    """Ends every `coganchor controller` a test left running under its own `TMPDIR`.

    The daemon side starts one on demand and it outlives whatever started it, as it must
    outlive a daemon; one a test started would otherwise wait out its idle time long after the
    test is over, holding what it spawned.
    """
    under = Path(os.environ["TMPDIR"])
    yield
    for record in under.rglob(CONTROLLER_RECORD):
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
