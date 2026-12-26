"""What Python keeps of what it compiled, held to Humanize's own modules.

A daemon starts a process for every driver there is, and each compiles all of Humanize it
imports again where no earlier one kept it. A driver from elsewhere is imported into such a
process too, out of a directory that nothing here writes to.
"""

from __future__ import annotations

import os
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
    from _typeshed import ReadableBuffer

__all__ = ["keeps_own"]


def keeps_own() -> None:
    """Has whatever this process imports from here on kept only where it is Humanize's own.

    Where it cannot be written it is not, and where Python was told to keep nothing it keeps
    nothing.
    """
    # As they are now: a driver's directory is on the module path later, and may hold an `hmz`.
    own = tuple(os.path.join(one, "") for one in hmz.__path__)  # noqa: PTH118

    class Loader(SourceFileLoader):
        def set_data(
            self, path: str, data: ReadableBuffer, *, _mode: int = 0o666
        ) -> None:
            if path.startswith(own):
                super().set_data(path, data, _mode=_mode)

    finds = FileFinder.path_hook(
        (ExtensionFileLoader, EXTENSION_SUFFIXES),
        (Loader, SOURCE_SUFFIXES),
        (SourcelessFileLoader, BYTECODE_SUFFIXES),
    )
    # Before Python's own, which it refuses the same paths as: an archive goes to the next.
    sys.path_hooks.insert(0, finds)
    sys.path_importer_cache.clear()
