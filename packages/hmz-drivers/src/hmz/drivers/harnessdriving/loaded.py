"""A harness driver, loaded into this process: its object imported, checked and kept.

A harness runs in the process that drives its CLI -- an agent's sessions are threads of it --
so its driver is imported here, as an env driver is into whichever process opens its
environments (:mod:`hmz.drivers.envdriving.hosting`). Being imported into a process hmz
itself runs in, it comes after hmz on the module path rather than before
(:mod:`hmz.drivers.envdriving.importing`): the driver's directory, and the site what it
depends on is installed into (:func:`hmz.drivers.envdriving.prepared`, under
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
anything on the way. Humanize's own are installed for as any other is, but where this Python
has all that one names already, as an extra of hmz (`hmz[dsh]`) leaves it (:func:`site_of`). And
one of them says what it is without them: it imports them as it needs them, and says what is
missing through its :class:`~hmz.harnessdrivers.CanInstall`.

A driver that loaded is kept for as long as the process runs. Its classes are what every
agent and config made of it are instances of, and what another driver importing its modules
holds -- so its modules are never imported afresh beneath them, and a driver edited or
installed again is driven as it was until Humanize is restarted (said once in the log).
Humanize's own ship with it and are never looked at again. One that would not load is kept
refused per content of its `hmz.toml`: it is not tried again until that is edited, and then
its modules -- which nothing holds -- are imported afresh.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import TYPE_CHECKING, cast

from hmz.coganchor.harnessed import HarnessDriver
from hmz.drivers.envdriving.importing import (
    forget_modules,
    imported,
    put_first,
)
from hmz.drivers.envdriving.sites import prepared
from hmz.drivers.envdriving.sites import site as where_installed
from hmz.drivers.manifest import FILE, shown

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .finding import Package

__all__ = ["forget", "loaded", "refused", "site_of"]

log = logging.getLogger(__name__)

_lock = threading.RLock()

#: The drivers said to need a restart, by their root and the stamp they were said at.
_told: set[tuple[Path, int]] = set()

#: Every driver loaded or refused, by its root: the stamp of the `hmz.toml` it was loaded
#: from, and the driver or why it would not load.
_held: dict[Path, tuple[int, HarnessDriver | Exception]] = {}


def site_of(package: Package) -> Path | None:
    """Where what a driver depends on is installed, or None for one with no site of its own.

    None for a driver that depends on nothing, and for one of Humanize's own whose dependencies
    are all of this Python already, as the extra of hmz of its id has them.
    """
    at = where_installed(package.manifest)
    if at is None or package.origin != "builtin":
        return at
    here = [one for one in sys.path if one != str(at)]
    return None if _are_met(package.manifest.dependencies, here) else at


def _are_met(requirements: Sequence[str], path: list[str]) -> bool:
    """Whether what is installed on a module path is all that some requirements name."""
    import importlib.metadata

    from packaging.requirements import Requirement

    def is_met(one: Requirement) -> bool:
        if one.marker is not None and not one.marker.evaluate():
            return True
        if one.url is not None or one.extras:
            return False  # Which what is installed does not say it is.
        found = next(
            iter(importlib.metadata.distributions(name=one.name, path=path)), None
        )
        return found is not None and one.specifier.contains(
            found.version, prereleases=True
        )

    return all(is_met(Requirement(one)) for one in requirements)


def loaded(package: Package, *, prepare: bool = False) -> HarnessDriver:
    """The driver a package's `hmz.toml` names, imported, made and checked; kept once loaded.

    Args:
      package: The driver found.
      prepare: Whether to install what it depends on where that is not installed yet, rather
        than refuse it; one of Humanize's own is loaded without them.

    Raises:
      ValueError: If what it names is no harness driver, says of itself what its `hmz.toml`
        does not -- another id, or fewer names -- or cannot be imported or made, saying why.
      OSError: If what it depends on is not installed, and `prepare` is False; or cannot be.
    """
    root = package.root.absolute()
    stamp = _stamp(package, root)
    own = package.origin == "builtin"
    with _lock:
        if own:
            # Loaded already or not: what it imports it looks for when it needs it.
            _reaches(package, prepare=prepare)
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
        site_at = None if own else site_of(package)
        if site_at is not None and not site_at.is_dir():
            if not prepare:
                # Not kept: the next ask with `prepare` installs it.
                wanted = ", ".join(map(shown, said.dependencies))
                raise OSError(
                    f"{said.id} depends on {wanted}, which are not installed: "
                    "install it with hmz driver harness install, or drive it once"
                )
            prepared(said)
        if held is not None:
            forget_modules(root)
        try:
            found = _made(package, root, site_at)
        except (Exception, SystemExit) as why:
            # A module that exits as it is imported ends no process of ours.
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


def _reaches(package: Package, *, prepare: bool) -> None:
    """Puts what one of Humanize's own drivers depends on on the module path, where it is there.

    Ahead of what this Python has, some of which may be of a version that will not do. One it
    cannot be installed for goes without, as with a CLI that is not installed.
    """
    site_at = site_of(package)
    if site_at is None:
        return
    if prepare:
        try:
            prepared(package.manifest)
        except OSError as why:
            log.warning("the harness driver %s goes without: %s", package.id, why)
    if site_at.is_dir():
        put_first(str(site_at))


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
