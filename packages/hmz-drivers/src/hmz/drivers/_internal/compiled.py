"""What Python keeps of what it compiled, held to Humanize's own modules.

A daemon starts a process for every driver there is, and each compiles all of Humanize it
imports again where no earlier one kept it. A driver from elsewhere is imported into such a
process too, out of a directory that nothing here writes to.
"""

from __future__ import annotations

import contextlib
import os
import struct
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
from importlib.util import MAGIC_NUMBER, cache_from_source
from typing import TYPE_CHECKING

import hmz
import hmz.flows

if TYPE_CHECKING:
    from _typeshed import ReadableBuffer

__all__ = ["keeps_own", "keeps_workers"]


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


def keeps_workers() -> None:
    """Keeps what is not kept yet of what the worker of every flow imports of Humanize.

    A worker writes nothing into what was installed, and would compile all of it each time.
    To be called once :func:`keeps_own` was.
    """
    # Whoever ends this process waits for it: nothing is compiled that is then let go of.
    # Nor is anything where it cannot be kept, which looking for the modules would do already.
    if (
        sys.dont_write_bytecode
        or sys.pycache_prefix is not None
        or not _may_keep(hmz.flows.__path__[0])
    ):
        return
    import pkgutil

    for one in pkgutil.walk_packages(hmz.flows.__path__, "hmz.flows."):
        found = one.module_finder.find_spec(one.name, None)
        loader = None if found is None else found.loader
        if isinstance(loader, SourceFileLoader) and not _is_kept(loader.path):
            # Which writes it, as an import does.
            with contextlib.suppress(OSError):
                loader.get_code(one.name)


def _is_kept(source: str) -> bool:
    """Whether what is kept of a module is of its source as it is now, as Python tells it."""
    try:
        with open(cache_from_source(source), "rb") as kept:  # noqa: PTH123
            head = kept.read(16)
        said = os.stat(source)  # noqa: PTH116
    except OSError:
        return False
    is_of = struct.pack(
        "<II", int(said.st_mtime) & 0xFFFFFFFF, said.st_size & 0xFFFFFFFF
    )
    # One that is not told by when its source was written says so in between.
    return head[:4] == MAGIC_NUMBER and (any(head[4:8]) or head[8:] == is_of)


def _may_keep(package: str) -> bool:
    """Whether this process may write where what is compiled of a package is kept."""
    at = os.path.dirname(cache_from_source(os.path.join(package, "one.py")))  # noqa: PTH118, PTH120
    return os.access(at if os.path.exists(at) else package, os.W_OK | os.X_OK)  # noqa: PTH110
