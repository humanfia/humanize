"""The programs of this release, which `hmz` has the SDK put on this machine.

:class:`hmz.sdk.Programs` fetches them, checks them and puts them in their place: here is when a
command has it do so, what is said of it on a terminal, and what is made of a signal meanwhile. A
checkout has none to fetch, and runs what it built.

`hmz update` of an earlier release asks the one it installed for :func:`release`,
:func:`fetches` and :class:`Unfetched`, which therefore stay as they are.
"""

from __future__ import annotations

import contextlib
import signal
import sys
import threading
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from hmz.sdk import frontend

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

__all__ = [
    "Release",
    "Unfetched",
    "brings",
    "connector",
    "daemon",
    "dials",
    "fetches",
    "release",
]

_MEGA: Final = 1 << 20


class Unfetched(OSError):  # noqa: N818 -- what the programs are, as `FileNotFoundError` says
    """The programs of this release are not here, and could not be put here."""


class Release(NamedTuple):
    """The release this `hmz` is of."""

    version: str
    """As its tag says it: `0.6.0-beta.1`."""


def release() -> Release | None:
    """The release this `hmz` is of, or None where it is run from a checkout."""
    version = frontend.release()
    return Release(version) if version else None


def daemon(*, quiet: bool = False) -> Path | None:
    """The `hmz-daemon` this machine runs, fetched where a release finds none.

    Args:
      quiet: Whether nothing is said of a fetch while it goes on.

    Returns:
      The program; or None where there is none, which is a checkout that has not built it.

    Raises:
      Unfetched: If there is none, and it could not be fetched.
    """
    if (path := frontend.daemon()) is not None or release() is None:
        return path
    fetches(quiet=quiet)
    return frontend.daemon()


def connector(*, quiet: bool = False) -> Path | None:
    """The `hmz-connector` this machine runs, fetched where a release finds none.

    As :func:`daemon` is, in every way.
    """
    if (path := frontend.connector()) is not None or release() is None:
        return path
    fetches(quiet=quiet)
    return frontend.connector()


def dials(name: str, *, quiet: bool = False) -> None:
    """Has an `hmz-connector` there for another machine's daemon that is reached by it.

    Called before a client of that daemon is made, as :func:`brings` is before this machine's.

    Args:
      name: The daemon, as `hmz remote` names it; one nothing is kept under needs none.
      quiet: Whether nothing is said of a fetch while it goes on.

    Raises:
      Unfetched: If no other route leads to it, and the program could not be fetched.
    """
    from ._internal.reach.daemons import Daemons

    if release() is None:
        return
    kept = Daemons().find(name)
    routes = [str(one) for one in kept["routes"]] if kept else []
    apart = [one for one in routes if one.partition(":")[0] == "p2p"]
    if not apart:
        return
    try:
        connector(quiet=quiet)
    except Unfetched:
        if apart == routes:
            raise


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
    if release() is None or frontend.daemon() is not None or _runs():
        return False
    return fetches(quiet=quiet)


def _runs() -> bool:
    """Whether a daemon listens on this machine, or something is wrong with where it would.

    What is wrong is said by whatever starts one, which no program fetched would help.
    """
    from hmz import sdk

    # The second takes longer, and tells one that is not there from one that does not answer.
    return frontend.controller().running or sdk.Programs().probe().daemon != "none"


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
    from hmz import sdk

    from .output import Out

    of = release()
    came, size, tenths, begun = 0, 0, 0, False

    def says() -> str:
        far = f" · {came // _MEGA} of {size // _MEGA} MB" if size else ""
        return f"fetching hmz-daemon {of.version if of else ''}{far}"

    with Out() as out:

        def heard(one: Any) -> None:
            nonlocal came, size, tenths, begun
            if quiet or one.step != "fetching":
                return
            came, size = one.done, one.size
            if not begun:
                begun = True
                out.spins(says)
            elif not size or came * 10 // size <= tenths:
                return
            if not out.clocked and sys.stderr is not None:
                out.line((says(), ""))
            tenths = came * 10 // size if size else 0

        try:
            with _ended_cleanly():
                return sdk.Programs().provision(heard=heard).how != "there"
        except sdk.Unfetched as why:
            if of is None:
                raise Unfetched(str(why)) from why
            raise Unfetched(
                f"{why}; try again with `hmz update --programs`, or unpack that archive into "
                f"{frontend.programs()}"
            ) from why
        except sdk.ProvisionError as why:
            raise Unfetched(str(why)) from why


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
