"""Which daemon the black-box tests run, and the parts of the Rust one they still wait for.

`hmz`, the page's server and the SDK each find `hmz-daemon` by themselves: installed beside them,
on `PATH`, else in this checkout's `target/`. A run of the suite is over the Rust one there: the
package `hmz-daemon` a checkout installs holds no program. `--daemon=python` puts first on `PATH`
a program of the same name that starts the Python daemon of `target/oracle`, which says what the
Rust one is to do.

`due.tsv` beside this names each test the Rust daemon does not pass yet and the part it waits
for. Each is run all the same and expected to fail, strictly: one that passes fails the run until
its row is taken out, which a run given `--settle` does by itself.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

RUST = "rust"
PYTHON = "python"

#: Where the program `--daemon=python` runs is, by the name the clients look for.
_PYTHON_AT = Path(__file__).parent / "daemon" / PYTHON
_ORACLE = Path(__file__).parents[2] / "target" / "oracle" / ".venv" / "bin" / "python3"

#: The tests the Rust daemon does not pass yet: a node id, a tab, and what it waits for.
DUE = Path(__file__).parent / "due.tsv"

#: How long a test of :data:`DUE` is given, in seconds: most of them would wait their whole
#: patience for what the daemon cannot say yet.
_DUE_WITHIN = 20

#: What pytest says of a test that passed though it was strictly expected to fail.
_PASSED = "[XPASS(strict)]"

#: How long what puts chats away is given to stop.
_PATIENCE = 30.0

_chosen: str = RUST

#: The tests of :data:`DUE` that passed in this run, where `--settle` was given.
_settled: set[str] = set()


def chosen() -> str:
    """Which daemon this run of the suite is over: :data:`RUST` or :data:`PYTHON`."""
    return _chosen


def path(*directories: Path | str) -> str:
    """A `PATH` of these directories, on which the daemon of this run is the one found.

    A test that names a whole `PATH` makes it with this: one without it finds the Rust daemon
    whatever the suite was told.
    """
    named = os.pathsep.join(map(str, directories))
    if _chosen == PYTHON:
        return f"{_PYTHON_AT}{os.pathsep}{named}"
    if shutil.which("hmz-daemon", path=named) and (built := _built()):
        # One installed on this machine is some release's, and not what is under test.
        return f"{built}{os.pathsep}{named}"
    return named


def _built() -> Path | None:
    """Where this checkout's Rust daemon is built, looked for as its clients do."""
    for profile in ("release", "debug"):
        at = Path(__file__).parents[2] / "target" / profile
        if (at / "hmz-daemon").is_file():
            return at
    return None


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--daemon",
        choices=(RUST, PYTHON),
        default=RUST,
        help="the daemon the black-box tests run: this checkout's Rust one, or the Python "
        "one of target/oracle, which it is held to",
    )
    parser.addoption(
        "--settle",
        action="store_true",
        help="take the rows of the tests that passed out of tests/support/due.tsv",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    global _chosen  # noqa: PLW0603 -- one run is over one daemon
    _chosen = str(config.getoption("--daemon"))
    if _chosen == PYTHON and not _ORACLE.exists():
        raise pytest.UsageError(
            f"--daemon=python needs the Python daemon's checkout, with its environment, at "
            f"{_ORACLE.parents[2]}"
        )


def due() -> dict[str, str]:
    """What each test the Rust daemon does not pass yet waits for, by its node id."""
    said: dict[str, str] = {}
    for line in DUE.read_text().splitlines():
        if line and not line.startswith("#"):
            node, _, why = line.rpartition("\t")
            said[node] = why
    return said


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _chosen != RUST:
        return
    waiting = due()
    for item in items:
        if why := waiting.get(item.nodeid):
            item.add_marker(pytest.mark.xfail(strict=True, reason=why))
            # Ahead of a limit of its own, and raised in the test: `thread`, as CI asks for,
            # would end the process, which is no failure pytest can have expected.
            limit = pytest.mark.timeout(_DUE_WITHIN, method="signal", func_only=True)
            item.add_marker(limit, append=False)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "call" and str(report.longrepr or "").startswith(_PASSED):
        _settled.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    # The workers of `-n` tell the process that started them, which alone writes.
    if session.config.getoption("--settle") and not hasattr(
        session.config, "workerinput"
    ):
        rows = DUE.read_text().splitlines(keepends=True)
        DUE.write_text(
            "".join(one for one in rows if one.rpartition("\t")[0] not in _settled)
        )


def of_this_test(runtime: str) -> list[tuple[int, str]]:
    """Every other process whose runtime directory is this one, and the program each runs.

    Or is that of a machine the test moved to (`homes.rehome`), which is named after this one.
    Read out of `/proc`, and so none but on Linux.
    """
    mine = f"XDG_RUNTIME_DIR={runtime}".encode()
    moved = mine + b"."
    found: list[tuple[int, str]] = []
    for one in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            held = (one / "environ").read_bytes().split(b"\0")
            if any(each == mine or each.startswith(moved) for each in held):
                found.append((int(one.name), (one / "exe").readlink().name))
    return [one for one in found if one[0] != os.getpid()]


@pytest.fixture(autouse=True)
def _daemons_end_with_their_test(
    request: pytest.FixtureRequest, _machine_temp: None
) -> Iterator[None]:
    """Ends every process a test left in its own runtime directory: a daemon, its runners.

    Read out of `/proc`; where there is none, those its machine directory names.
    """
    runtime = os.environ["XDG_RUNTIME_DIR"]
    yield
    if not {"integration", "e2e"} & set(request.path.parts):
        return
    if not Path("/proc/self/environ").exists():
        from tests.support.doubles_daemon import hosting

        with hosting():
            return
    left = of_this_test(runtime)
    for pid, _ in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    if _chosen == PYTHON and any(name.startswith("hmz-daemon") for _, name in left):
        pytest.fail(
            "this test started the Rust daemon, not the Python one the run is over: make "
            "its PATH with tests.support.daemons.path",
            pytrace=False,
        )


@pytest.fixture
def daemon(_machine_temp: None, _humanize_home: None) -> None:
    """This machine's daemon, on the test's own socket, until the test ends.

    Started by the first client that reaches it, as any is, and so with the environment the
    test has set up by then.
    """


def _between_turns(status: dict[str, Any]) -> bool:
    return (
        status.get("epic_kind") == "chat"
        and not status.get("attached")
        and status.get("turn") == "done"
    )


@pytest.fixture
def folds_fast(_machine_temp: None, _humanize_home: None) -> Iterator[None]:
    """Puts a chat nobody reads away within a second of its turn's end, not a minute.

    A daemon folds one after a minute (REQ-DAEMON-032). Closing its host leaves the same
    behind it: a chat at rest, its record ended, which carries on when it is spoken to.
    """
    from hmz.sdk._internal.reach import local

    over = threading.Event()

    def folds() -> None:
        while not over.wait(0.3):
            with contextlib.suppress(OSError):
                for host in local.daemons():
                    if host.slot.startswith("chat:") and _between_turns(host.status()):
                        host.stop()

    thread = threading.Thread(target=folds, daemon=True, name="folds-fast")
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join(_PATIENCE)
