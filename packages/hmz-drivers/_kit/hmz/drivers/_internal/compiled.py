"""What Python keeps of what it compiled, held to what Humanize is installed as.

A daemon starts a process for every driver there is, and each compiles again all that it imports
and no earlier one kept: Humanize, what it stands on, and the standard library where its installer
compiled none. A driver is imported into such a process too, with what it depends on, out of
directories that nothing here writes to.
"""

from __future__ import annotations

import os
import site
import sys
from importlib.machinery import (
    BYTECODE_SUFFIXES,
    EXTENSION_SUFFIXES,
    SOURCE_SUFFIXES,
    ExtensionFileLoader,
    FileFinder,
    SourceFileLoader,
    SourcelessFileLoader,
)
from typing import TYPE_CHECKING

import hmz

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from _typeshed import ReadableBuffer

__all__ = ["keeps_none_of", "keeps_own"]

#: The directories of the drivers that this process imports.
_elsewhere: list[str] = []


def keeps_own() -> None:
    """Has whatever this process imports from here on kept only where it is of the installation.

    Which is Humanize, the packages of the Python this runs on, and its standard library.

    Where it cannot be written it is not. No variable of the user's has a say in it, neither one
    that has Python keep nothing nor one that has it keep all elsewhere: what drivers run in is
    started to heed none.
    """
    # As they are now: a driver's directory is on the module path later, and may hold an `hmz`.
    own = tuple(
        os.path.join(one, "")  # noqa: PTH118
        for one in (*hmz.__path__, _library(), *_packages())
    )

    class Loader(SourceFileLoader):
        def set_data(
            self, path: str, data: ReadableBuffer, *, _mode: int = 0o666
        ) -> None:
            # Whichever is within the other is what it is of.
            if _above(path, own) > _above(path, _elsewhere):
                super().set_data(path, data, _mode=_mode)

    finds = FileFinder.path_hook(
        (ExtensionFileLoader, EXTENSION_SUFFIXES),
        (Loader, SOURCE_SUFFIXES),
        (SourcelessFileLoader, BYTECODE_SUFFIXES),
    )
    # Before Python's own, which it refuses the same paths as: an archive goes to the next.
    sys.path_hooks.insert(0, finds)
    sys.path_importer_cache.clear()


def keeps_none_of(driver: Path) -> None:
    """Has nothing kept of a driver, were it among the packages of this Python.

    One of Humanize's own is a driver like any other. What is of the installation is kept where
    that is within the driver's directory. To be called before the driver is imported.
    """
    _elsewhere.append(os.path.join(driver.absolute(), ""))  # noqa: PTH118


def _above(path: str, those: Iterable[str]) -> int:
    """How long the longest of some directories is that a path is under, or 0 for none."""
    return max((len(one) for one in those if path.startswith(one)), default=0)


def _library() -> str:
    """Where the standard library is."""
    return os.path.dirname(os.__file__)  # noqa: PTH120


def _packages() -> list[str]:
    """Where the packages of this Python are installed."""
    its_own = [site.getusersitepackages()] if site.ENABLE_USER_SITE else []
    return [*site.getsitepackages(), *its_own]
