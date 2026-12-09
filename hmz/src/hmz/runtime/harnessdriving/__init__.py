"""Harnesses as packages: where they are found, loading one, and installing and removing one.

A harness is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "harness-driver"` (:mod:`hmz.runtime.flowing.manifest`): what drives one coding agent CLI,
the `claude` of `-a coder=claude/...`, through an object implementing
:class:`hmz.harnessdrivers.HarnessDriver`.

:mod:`.finding` says where they are: this project's, the user's, those installed out of a
flowverse and Humanize's own, each id answered by the nearest. :mod:`.known` says what each
serves, read off its `hmz.toml`. :mod:`.loaded` imports one into this process, which is where
its CLI is driven. :mod:`.installing` copies one into the user's place and installs what it
depends on.

Importing this registers it with coganchor (:func:`hmz.coganchor.harnessed.register`), which
asks it for every harness before reading its own tables: a harness a package answers is that
package's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.coganchor import harnessed

from .finding import ORIGINS, Found, Package, builtin, harnesses, local, named, user
from .installing import RECORD, Installed, install, remove
from .known import described, found, of
from .known import forget as _unfound
from .loaded import forget as _unloaded
from .loaded import loaded, site_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.harnessed import Described, HarnessDriver

__all__ = [
    "ORIGINS",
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
    "local",
    "named",
    "of",
    "remove",
    "site_of",
    "user",
]


def forget() -> None:
    """Lets go of every harness driver found and loaded: the next ask looks and loads again."""
    _unfound()
    _unloaded()


def driven(id_: str, *, prepare: bool = False) -> HarnessDriver:
    """The driver of the harness driver an id is answered by, loaded once and kept.

    Raises:
      KeyError: For an id no package has.
      ValueError, ImportError, AttributeError, OSError: For one that will not load.
    """
    package = found().find(id_)
    if package is None:
        raise KeyError(id_)
    return loaded(package, prepare=prepare)


class Registry:
    """This layer, as coganchor's registry seam asks it."""

    def described(self) -> Mapping[str, Described]:
        """Every harness driver found, by id."""
        return described()

    def driven(self, id_: str, *, prepare: bool = False) -> HarnessDriver:
        """The driver of the package of an id."""
        return driven(id_, prepare=prepare)


harnessed.register(Registry())
