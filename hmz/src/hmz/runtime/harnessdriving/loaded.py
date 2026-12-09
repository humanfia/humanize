"""A harness driver, loaded into this process: its object imported, checked and kept.

A harness runs in the process that drives its CLI -- an agent's sessions are threads of it --
so its driver is imported here rather than in a process of its own as an env driver's is.
Being imported into a process hmz itself runs in, it comes after hmz on the module path rather
than before: the driver's directory, and the site what it depends on is installed into
(:func:`hmz.runtime.envdriving.prepared`, under `harnessdrivers/`), are added at the end of
`sys.path`, so that nothing a driver ships hides a module hmz or its dependencies import. The
object its `hmz.toml` names under `[driver] object` is then imported, made where it is a class,
and checked: it is a :class:`hmz.harnessdrivers.HarnessDriver`, its profile is called by the
driver's id, and it answers to every name the driver does.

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
import importlib.machinery
import importlib.util
import logging
import site
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, cast

from hmz.coganchor.harnessed import HarnessDriver
from hmz.runtime.envdriving.sites import prepared
from hmz.runtime.envdriving.sites import site as where_installed
from hmz.runtime.flowing.manifest import FILE

if TYPE_CHECKING:
    from .finding import Package

__all__ = ["forget", "loaded", "put_last", "refused", "site_of"]

log = logging.getLogger(__name__)

_lock = threading.RLock()

#: The drivers said to need a restart, by their root and the stamp they were said at.
_told: set[tuple[Path, int]] = set()

#: Every driver loaded or refused, by its root: the stamp of the `hmz.toml` it was loaded
#: from, and the driver or why it would not load.
_held: dict[Path, tuple[int, HarnessDriver | Exception]] = {}


def put_last(at: str) -> None:
    """Puts a directory last on the module path, with what its `.pth` files add after it."""
    if at not in sys.path:
        site.addsitedir(at)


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
            _forget_modules(root)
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
    if site_at is not None:
        put_last(str(site_at))
    # Humanize's own are modules of `hmz.harnessdrivers.builtin` already, each named whole:
    # their directory on the path would make each of their modules a top-level one besides,
    # under names as plain as `agent`.
    if package.origin != "builtin" and str(root) not in sys.path:
        sys.path.append(str(root))
    named = said.driver.module
    already = sys.modules.get(named.partition(".")[0])
    if already is not None and not _within(already, root):
        raise ValueError(
            f"{said.driver.object}: a module {named.partition('.')[0]} is imported "
            "from elsewhere already; name the driver's modules after it"
        )
    top = named.partition(".")[0]
    if already is None:
        # Found in the driver's own directory whatever else the path holds: another copy of
        # the driver, nearer or farther, names the same module.
        spec = importlib.machinery.PathFinder.find_spec(top, [str(root)])
        if spec is None or spec.loader is None:
            raise ValueError(f"{said.driver.object}: {root} holds no module {top}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[top] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(top, None)
            raise
    found: object = importlib.import_module(named)
    for part in said.driver.attr.split("."):
        found = getattr(found, part)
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


def _within(module: object, root: Path) -> bool:
    """Whether a module imported is one of the driver's own, or of Humanize's."""
    where = getattr(module, "__file__", None) or ""
    held: list[str] = list(getattr(module, "__path__", None) or [])
    paths = [str(where), *held]
    if any(Path(one).is_relative_to(root) for one in paths if one):
        return True
    # Humanize's own drivers are modules of `hmz`, imported long before any is loaded.
    return getattr(module, "__name__", "") == "hmz"


def _forget_modules(root: Path) -> None:
    """Drops every module imported from a refused driver's directory, to be imported afresh.

    Only ever one that never loaded: nothing made of it holds its classes.
    """
    for name, module in list(sys.modules.items()):
        where = getattr(module, "__file__", None)
        if isinstance(where, str) and Path(where).is_relative_to(root):
            del sys.modules[name]


def forget() -> None:
    """Lets go of every driver loaded, so that each is loaded again when next asked."""
    with _lock:
        _held.clear()
        _told.clear()
