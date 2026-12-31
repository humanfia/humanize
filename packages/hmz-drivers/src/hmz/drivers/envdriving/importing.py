"""Importing a driver's object into this process: what env and harness drivers share.

A driver -- an env driver or a harness driver -- is imported into the process that calls it,
which is one Humanize itself runs in, so it comes after Humanize on the module path rather than
before: the driver's directory, and the site what it depends on is installed into
(:func:`.sites.prepared`), are added at the end of `sys.path`, so that nothing a driver ships
hides a module Humanize or its dependencies import.

A driver's modules share this process's module namespace with every other's, so a driver
names its own top-level modules after itself -- `docker_driver`, not `driver` -- and one whose
module is already imported from somewhere else is refused rather than handed that other
module. Humanize's own are modules of `hmz`, each named whole, and nothing is added to the
path for them.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import site
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.drivers.manifest import Driver, HarnessDriverTable

__all__ = ["forget_modules", "imported", "put_first", "put_last"]


def put_last(at: str) -> None:
    """Puts a directory last on the module path, with what its `.pth` files add after it."""
    if at not in sys.path:
        site.addsitedir(at)


def put_first(at: str) -> None:
    """Puts a directory first on the module path, with what its `.pth` files add after it."""
    if at not in sys.path:
        had = len(sys.path)
        site.addsitedir(at)
        sys.path[:] = [*sys.path[had:], *sys.path[:had]]


def imported(
    said: Driver | HarnessDriverTable,
    root: Path,
    site_at: Path | None,
    *,
    builtin: bool,
) -> object:
    """The object a driver's `[driver] object` names, imported: a class is not made here.

    Args:
      said: The driver's `[driver]` table.
      root: The directory holding its `hmz.toml`.
      site_at: Where what it depends on is installed, or None for nowhere.
      builtin: Whether it is one of Humanize's own, a module of `hmz` named whole.

    Raises:
      ValueError: If a module of its top-level name is imported from elsewhere already, or
        its directory holds no such module.
      Exception: Whatever importing it raised.
    """
    if site_at is not None:
        put_last(str(site_at))
    # Humanize's own are modules of `hmz` already, each named whole: their directory on the
    # path would make each of their modules a top-level one besides, under names as plain as
    # `agent`.
    if not builtin and str(root) not in sys.path:
        sys.path.append(str(root))
    named = said.module
    top = named.partition(".")[0]
    already = sys.modules.get(top)
    if already is not None and not _within(already, root):
        raise ValueError(
            f"{said.object}: a module {top} is imported from elsewhere already; name the "
            "driver's modules after it"
        )
    if already is None:
        # Found in the driver's own directory whatever else the path holds: another copy of
        # the driver, nearer or farther, names the same module.
        spec = importlib.machinery.PathFinder.find_spec(top, [str(root)])
        if spec is None or spec.loader is None:
            raise ValueError(f"{said.object}: {root} holds no module {top}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[top] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(top, None)
            raise
    found: object = importlib.import_module(named)
    for part in said.attr.split("."):
        found = getattr(found, part)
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


def forget_modules(root: Path) -> None:
    """Drops every module imported from a refused driver's directory, to be imported afresh.

    Only ever one that never loaded: nothing made of it holds its classes.
    """
    for name, module in list(sys.modules.items()):
        where = getattr(module, "__file__", None)
        if isinstance(where, str) and Path(where).is_relative_to(root):
            del sys.modules[name]
