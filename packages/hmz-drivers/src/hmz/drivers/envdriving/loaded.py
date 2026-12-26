"""An env driver, loaded into this process: its object imported, checked and kept.

An env driver is imported into the process it is served from (:mod:`.serving`) exactly as a
harness driver is into its own (:mod:`hmz.drivers.harnessdriving.loaded`), and the same way
(:mod:`.importing`): after
Humanize on the module path, its directory and the site what it depends on is installed into
added at the end of `sys.path`, and one whose top-level module is already imported from
somewhere else refused. Humanize's own are modules of `hmz.envdrivers.builtin`, each named
whole.

What it depends on is installed the first time it is loaded (`prepare`), as its environments
are about to be opened. What its `hmz.toml` names is then imported and kept, as a class or an
object: each caller that is to call it makes its own of a class (:func:`made`), and checks it
is an :class:`hmz.envdrivers.EnvDriver`.

A driver that loaded is kept for as long as the process runs: its classes are what every
config and sandbox made of it are instances of, so its modules are never imported afresh
beneath them, and a driver edited or installed again is called as it was until Humanize is
restarted (said once in the log). One that would not load, or of which none could ever be made,
is kept refused per content of its `hmz.toml`: it is not tried again until that is edited, and
then its modules -- which nothing holds -- are imported afresh.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers.manifest import FILE
from hmz.envdrivers import EnvDriver

from .failing import worded
from .importing import forget_modules, imported
from .sites import prepared
from .sites import site as where_installed

if TYPE_CHECKING:
    from pathlib import Path

    from .finding import Driver

__all__ = ["forget", "loaded", "made"]

_log = logging.getLogger(__name__)

_lock = threading.Lock()

#: The lock each driver is loaded under, by its root: installing what one depends on, or
#: importing it, keeps no other driver waiting.
_loading: dict[Path, threading.Lock] = {}

#: The drivers said to need a restart, by their root and the stamp they were said at.
_told: set[tuple[Path, int]] = set()

#: Every driver loaded or refused, by its root: the stamp of the `hmz.toml` it was loaded
#: from, and what it names -- a class or an object -- or why it would not load.
_held: dict[Path, tuple[int, object]] = {}

#: The drivers one was made of, by their root: something holds their classes.
_made: set[Path] = set()


class _Refused:
    """Why a driver would not load, as it is kept."""

    def __init__(self, why: Exception) -> None:
        self.why = why


def loaded(driver: Driver, *, prepare: bool = True) -> object:
    """What a driver's `hmz.toml` names -- a class or an object --, imported; kept once loaded.

    Args:
      driver: The driver found.
      prepare: Whether to install what it depends on where that is not installed yet,
        rather than refuse it.

    Raises:
      ValueError: If what it names cannot be imported, saying why.
      OSError: If what it depends on is not installed and `prepare` is False, or cannot be.
    """
    root = driver.root.absolute()
    stamp = _stamp(driver, root)
    with _lock:
        loading = _loading.setdefault(root, threading.Lock())
    with loading:
        held = _held.get(root)
        if held is not None and isinstance(held[1], _Refused):
            if held[0] == stamp:
                raise held[1].why
        elif held is not None:
            if held[0] != stamp and (root, stamp) not in _told:
                _told.add((root, stamp))
                _log.warning(
                    "the env driver %s (%s) changed after it was loaded: it is called as "
                    "it was until Humanize is restarted",
                    driver.id,
                    root,
                )
            return held[1]
        said = driver.manifest
        site_at = where_installed(driver)
        if site_at is not None and not site_at.is_dir():
            if not prepare:
                # Not kept: the next ask with `prepare` installs it.
                raise OSError(
                    f"{said.id} depends on {', '.join(said.dependencies)}, which are not "
                    "installed"
                )
            prepared(driver)
        if held is not None:
            forget_modules(root)
        try:
            found = imported(
                said.driver, root, site_at, builtin=driver.origin == "builtin"
            )
        except (Exception, SystemExit) as why:
            refused = (
                why
                if isinstance(why, ValueError | OSError)
                else ValueError(f"{said.driver.object} will not load: {worded(why)}")
            )
            _held[root] = (stamp, _Refused(refused))
            raise refused from why
        _held[root] = (stamp, found)
        return found


def made(driver: Driver, *, prepare: bool = True) -> EnvDriver[Any]:
    """An env driver to call: what its `hmz.toml` names, made where it is a class.

    A class is made afresh at each call, so that what one maker held of the driver -- the
    machines it was opening -- is nothing to another; an object is the one there is.

    Args:
      driver: The driver found.
      prepare: Whether to install what it depends on where that is not installed yet.

    Raises:
      ValueError: If it cannot be imported or made, or what it names is no env driver.
      OSError: If what it depends on cannot be installed, or with `prepare` False, is not.
    """
    found = loaded(driver, prepare=prepare)
    named = driver.manifest.driver.object
    if isinstance(found, type):
        try:
            found = cast("object", found())
        except (Exception, SystemExit) as why:
            refused = ValueError(f"{named} cannot be made: {worded(why)}")
            raise _refused(driver, refused) from why
    if not isinstance(found, EnvDriver):
        raise _refused(
            driver,
            ValueError(
                f"{named} is no env driver: it needs config, open, close and check"
            ),
        )
    with _lock:
        _made.add(driver.root.absolute())
    return cast("EnvDriver[Any]", found)


def _refused(driver: Driver, why: ValueError) -> ValueError:
    """Keeps why no driver could be made, unless one was before."""
    root = driver.root.absolute()
    with _lock:
        held = _held.get(root)
        if held is not None and root not in _made:
            _held[root] = (held[0], _Refused(why))
    return why


def _stamp(driver: Driver, root: Path) -> int:
    """What changes as the `hmz.toml` a driver is loaded from does; nothing, for Humanize's own."""
    if driver.origin == "builtin":
        return 0
    try:
        return (root / FILE).stat().st_mtime_ns
    except OSError:
        return 0


def forget() -> None:
    """Lets go of every driver loaded, so that each is loaded again when next asked."""
    with _lock:
        _held.clear()
        _told.clear()
        _made.clear()
        _loading.clear()
