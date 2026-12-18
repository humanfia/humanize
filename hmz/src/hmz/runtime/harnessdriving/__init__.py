"""Harnesses as packages: where they are found, loading one, and installing and removing one.

A harness is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "harness-driver"` (:mod:`hmz.runtime.flowing.manifest`): what drives one coding agent CLI,
the `claude` of `-a coder=claude/...`, through an object implementing
:class:`hmz.harnessdrivers.HarnessDriver`.

:mod:`.finding` says where they are: the user's, those installed out of a
flowverse and Humanize's own, each id answered by the nearest. :mod:`.known` says what each
serves, read off its `hmz.toml`. :mod:`.loaded` imports one into this process, which is where
its CLI is driven. :mod:`.installing` copies one into the user's place and installs what it
depends on.

Importing this registers it with coganchor (:func:`hmz.coganchor.harnessed.register`), which
asks it for every harness there is: each is the package its id is answered by.

A package that will not load hides nothing: where one of a nearer place shadows a driver of
the same id -- Humanize's own, say -- and will not load, the next of that id is driven in its
place, and why is said once in the log; :func:`described` says that one from then on too.
"""

from __future__ import annotations

import logging
from types import MappingProxyType
from typing import TYPE_CHECKING

from hmz.coganchor import harnessed

from .finding import Found, Package, builtin, harnesses, named, user
from .installing import RECORD, Installed, install, remove
from .known import described as _found_described
from .known import forget as _unfound
from .known import found, of
from .loaded import forget as _unloaded
from .loaded import loaded, refused, site_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.harnessed import Described, HarnessDriver

__all__ = [
    "RECORD",
    "Found",
    "Installed",
    "Package",
    "Registry",
    "builtin",
    "described",
    "driven",
    "forget",
    "found",
    "harnesses",
    "install",
    "loaded",
    "named",
    "of",
    "remove",
    "site_of",
    "standing",
    "user",
]

log = logging.getLogger(__name__)

#: Each fall back said, by the package that would not load and why.
_told: set[tuple[str, str]] = set()

#: What :func:`described` last answered where a package stood in for one refused, and of
#: what: the table found, and the root of each package standing in, by id. The same object
#: while neither changes, so that whatever keeps what it made of a table keeps it.
_standing: (
    tuple[object, tuple[tuple[str, str], ...], Mapping[str, Described]] | None
) = None


def forget() -> None:
    """Lets go of every harness driver found and loaded: the next ask looks and loads again."""
    global _standing  # noqa: PLW0603 -- one table a process
    _unfound()
    _unloaded()
    _told.clear()
    _standing = None


def standing(id_: str) -> Package | None:
    """The package an id is driven by: the nearest of it not known to be refused, or None.

    The nearest package of the id, unless it was tried and would not load; then the next of
    that id a nearer place hid, and so on. The last of them is kept however it went.
    """
    held = found()
    package = held.find(id_)
    if package is None:
        return None
    for each in (package, *(one for one in held.shadowed if one.id == package.id)):
        if refused(each) is None:
            return each
        package = each
    return package


def described() -> Mapping[str, Described]:
    """Every harness driver there is, by id: each the package it is driven by."""
    global _standing  # noqa: PLW0603 -- one table a process
    table = _found_described()
    held = found()
    standing_in = {
        one.id: kept
        for one in held.harnesses
        if refused(one) is not None
        and (kept := standing(one.id)) is not None
        and kept is not one
    }
    if not standing_in:
        return table
    key = tuple(sorted((id_, str(one.root)) for id_, one in standing_in.items()))
    kept = _standing
    if kept is not None and kept[0] is table and kept[1] == key:
        return kept[2]
    made = MappingProxyType(
        {
            id_: of(standing_in[id_]) if id_ in standing_in else said
            for id_, said in table.items()
        }
    )
    _standing = (table, key, made)
    return made


def driven(id_: str, *, prepare: bool = False) -> HarnessDriver:
    """The driver of the package an id is answered by, loaded once and kept.

    A package that will not load is passed over for the next of its id a nearer place hid,
    and so on: Humanize's own under a broken user driver is driven in its place, and
    why said once in the log.

    Raises:
      KeyError: For an id no package has.
      ValueError, ImportError, AttributeError, OSError: For one that will not load, nor any
        package of its id behind it; why the nearest will not.
    """
    held = found()
    package = held.find(id_)
    if package is None:
        raise KeyError(id_)
    behind = [one for one in held.shadowed if one.id == package.id]
    try:
        return loaded(package, prepare=prepare)
    except Exception as why:
        # Only one refused, kept so until edited: one whose dependencies are merely not
        # installed yet is the one to drive once they are.
        if refused(package) is None:
            raise
        for one in behind:
            try:
                made = loaded(one, prepare=prepare)
            except Exception:  # noqa: BLE001,S112 -- the next behind it is tried
                continue
            key = (str(package.root), str(why))
            if key not in _told:
                _told.add(key)
                log.warning(
                    "the harness driver %s (%s) will not load, and %s's of it (%s) is "
                    "driven instead: %s",
                    package.id,
                    package.at,
                    one.origin,
                    one.at,
                    why,
                )
            return made
        raise


class Registry:
    """This layer, as coganchor's registry seam asks it."""

    def described(self) -> Mapping[str, Described]:
        """Every harness driver found, by id: each the package it is driven by."""
        return described()

    def uninstalled(self, name: str) -> str | None:
        """How to install a project source answering this name, if present."""
        from hmz.runtime.envdriving.finding import project

        sources = project("harness-driver", name)
        return sources[0].why if sources else None

    def driven(self, id_: str, *, prepare: bool = False) -> HarnessDriver:
        """The driver of the package of an id."""
        return driven(id_, prepare=prepare)


harnessed.register(Registry())
