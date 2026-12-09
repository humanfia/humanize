"""A harness driver, loaded into this process: its object imported, checked and kept.

A harness runs in the process that drives its CLI -- an agent's sessions are threads of it --
so its driver is imported here, as an env driver is into whichever process opens its
environments (:mod:`hmz.runtime.envdriving.hosting`). Being imported into a process hmz
itself runs in, it comes after hmz on the module path rather than before
(:mod:`hmz.runtime.envdriving.importing`): the driver's directory, and the site what it
depends on is installed into (:func:`hmz.runtime.envdriving.prepared`, under
`harnessdrivers/`), are added at the end of `sys.path`, so that nothing a driver ships hides
a module hmz or its dependencies import. The object its `hmz.toml` names under
`[driver] object` is then imported, made where it is a class, and checked: it is a
:class:`hmz.harnessdrivers.HarnessDriver`, its profile is called by the driver's id,
and it answers to every name the driver does.

A driver's modules share this process's module namespace with every other's, so a driver
names its own top-level modules after itself -- `claude_driver`, not `driver` -- and one whose
module is already imported from somewhere else is refused rather than handed that other module.
Humanize's own are modules of `hmz.harnessdrivers.builtin`.

What a driver depends on is installed only where it is asked to be (`prepare`): by an install,
and by the first turn of it. Asking what a driver is -- its profile, its capabilities -- loads
one whose dependencies are installed already, and refuses one whose are not, never installing
anything on the way. Humanize's own drivers have no site of their own: their `dependencies`
are the extra of hmz named after the driver (`hmz[dsh]`), installed with hmz into its own
environment, and what is missing of them is said by the driver's own
:class:`~hmz.harnessdrivers.CanInstall` (:func:`site_of`).

A driver that loaded is kept for as long as the process runs. Its classes are what every
agent and config made of it are instances of, and what another driver importing its modules
holds -- so its modules are never imported afresh beneath them, and a driver edited or
installed again is driven as it was until Humanize is restarted (said once in the log).
Humanize's own ship with it and are never looked at again. One that would not load is kept
refused per content of its `hmz.toml`: it is not tried again until that is edited, and then
its modules -- which nothing holds -- are imported afresh.
"""

from __future__ import annotations

import importlib
import logging
import threading
from typing import TYPE_CHECKING, cast

from hmz.coganchor.harnessed import HarnessDriver
from hmz.runtime.envdriving.importing import forget_modules, imported, put_last
from hmz.runtime.envdriving.sites import prepared
from hmz.runtime.envdriving.sites import site as where_installed
from hmz.runtime.flowing.manifest import FILE

if TYPE_CHECKING:
    from pathlib import Path

    from .finding import Package

__all__ = ["forget", "loaded", "put_last", "refused", "site_of"]

log = logging.getLogger(__name__)

_lock = threading.RLock()

#: The drivers said to need a restart, by their root and the stamp they were said at.
_told: set[tuple[Path, int]] = set()

#: Every driver loaded or refused, by its root: the stamp of the `hmz.toml` it was loaded
#: from, and the driver or why it would not load.
_held: dict[Path, tuple[int, HarnessDriver | Exception]] = {}


def site_of(package: Package) -> Path | None:
    """Where what a driver depends on is installed, or None for one with no site of its own.

    None for a driver that depends on nothing, and for each of Humanize's own: what one of
    those depends on is hmz's extra of its id, installed with hmz into hmz's own environment.
    """
    if package.origin == "builtin":
        return None
    return where_installed(package.manifest, "harnessdrivers")


def loaded(package: Package, *, prepare: bool = False) -> HarnessDriver:
    """The driver a package's `hmz.toml` names, imported, made and checked; kept once loaded.

    Args:
      package: The driver found.
      prepare: Whether to install what it depends on where that is not installed yet, rather
        than refuse it.

    Raises:
      ValueError: If what it names is no harness driver, says of itself what its `hmz.toml`
        does not -- another id, or fewer names -- or cannot be imported or made, saying why.
      OSError: If what it depends on is not installed, and `prepare` is False; or cannot be.
    """
    # The engine's agents first, before the lock and before any of a driver's modules is
    # begun: importing them reads every harness there is, which loads every driver -- this one
    # among them, then, whole -- and a driver asked for again while its own module was half
    # run would be refused as one with no driver in it. Outside the lock, which a thread
    # importing them would otherwise wait on while holding the import another thread waits on.
    importlib.import_module("hmz.coganchor.agents")
    root = package.root.absolute()
    stamp = _stamp(package, root)
    with _lock:
        held = _held.get(root)
        if held is not None and isinstance(held[1], Exception):
            if held[0] == stamp:
                raise held[1]
        elif held is not None:
            kept = cast("HarnessDriver", held[1])
            if held[0] != stamp and (root, stamp) not in _told:
                _told.add((root, stamp))
                log.warning(
                    "the harness driver %s (%s) changed after it was loaded: it is driven "
                    "as it was until Humanize is restarted",
                    package.id,
                    root,
                )
            return kept
        said = package.manifest
        site_at = site_of(package)
        if site_at is not None and not site_at.is_dir():
            if not prepare:
                # Not kept: the next ask with `prepare` installs it.
                raise OSError(
                    f"{said.id} depends on {', '.join(said.dependencies)}, which are not "
                    "installed: install it with hmz harness-drivers install, or drive it once"
                )
            prepared(said, "harnessdrivers")
        if held is not None:
            forget_modules(root)
        try:
            found = _made(package, root, site_at)
        except Exception as why:
            refused = (
                why
                if isinstance(why, ValueError | OSError)
                else ValueError(
                    f"{said.driver.object} will not load: {type(why).__name__}: {why}"
                )
            )
            _held[root] = (stamp, refused)
            raise refused from why
        _held[root] = (stamp, found)
        return found


def _stamp(package: Package, root: Path) -> int:
    """What changes as the `hmz.toml` a driver is loaded from does; nothing, for Humanize's own."""
    if package.origin == "builtin":
        return 0
    try:
        return (root / FILE).stat().st_mtime_ns
    except OSError:
        return 0


def refused(package: Package) -> Exception | None:
    """Why a driver would not load when it was last tried, as it is now; None for any other.

    Asks nothing of the driver: one not tried yet, or edited since it was refused, is None.
    """
    root = package.root.absolute()
    with _lock:
        held = _held.get(root)
    if held is None or not isinstance(held[1], Exception):
        return None
    return held[1] if held[0] == _stamp(package, root) else None


def _made(package: Package, root: Path, site_at: Path | None) -> HarnessDriver:
    """Imports and makes a driver's object, and checks it against its `hmz.toml`."""
    said = package.manifest
    found = imported(said.driver, root, site_at, builtin=package.origin == "builtin")
    if isinstance(found, type):
        found = found()
    if not isinstance(found, HarnessDriver):
        raise ValueError(  # noqa: TRY004 -- what a package says, not a type
            f"{said.driver.object} is no harness driver: it needs profile, agent "
            "and config"
        )
    profile = found.profile
    if profile.name != said.id:
        raise ValueError(
            f"{said.driver.object}: its profile is called {profile.name}, and the "
            f"driver {said.id}"
        )
    if missing := [one for one in said.names if one not in profile.aliases]:
        raise ValueError(
            f"{said.driver.object}: its profile's aliases leave out "
            f"{', '.join(missing)}, which the driver is called"
        )
    return found


def forget() -> None:
    """Lets go of every driver loaded, so that each is loaded again when next asked."""
    with _lock:
        _held.clear()
        _told.clear()
