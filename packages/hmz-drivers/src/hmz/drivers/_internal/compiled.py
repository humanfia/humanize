"""What Python keeps of what it compiled, held to what Humanize is installed as.

A daemon starts a process for every driver there is, and each compiles again all that it imports
and no earlier one kept: Humanize, what it stands on, and the standard library where its installer
compiled none. A driver from elsewhere is imported into such a process too, with what it depends
on, out of directories that nothing here writes to.
"""

from __future__ import annotations

import contextlib
import os
import site
import struct
import sys
from importlib.machinery import (
    BYTECODE_SUFFIXES,
    EXTENSION_SUFFIXES,
    SOURCE_SUFFIXES,
    ExtensionFileLoader,
    FileFinder,
    PathFinder,
    SourceFileLoader,
    SourcelessFileLoader,
)
from importlib.util import MAGIC_NUMBER, cache_from_source
from typing import TYPE_CHECKING

import hmz
import hmz.flows

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from importlib.machinery import ModuleSpec
    from pathlib import Path

    from _typeshed import ReadableBuffer

__all__ = ["keeps_none_of", "keeps_own", "keeps_workers"]

#: The directories of drivers from elsewhere that this process imports.
_elsewhere: list[str] = []

#: What the worker of a flow imports of the standard library and the process of a driver may not:
#: a package is every module in it.
_OF_WORKERS = (
    "argparse",
    "asyncio",
    "decimal",
    "email",
    "fractions",
    "gettext",
    "heapq",
    "html",
    "importlib.abc",
    "importlib.metadata",
    "importlib.readers",
    "importlib.resources",
    "locale",
    "numbers",
    "selectors",
    "signal",
    "socket",
    "ssl",
    "subprocess",
    "sysconfig",
    "zoneinfo",
    # What `sysconfig` reads of the Python this is, which it names as this does.
    (
        f"_sysconfigdata_{sys.abiflags}_{sys.platform}"
        f"_{getattr(sys.implementation, '_multiarch', '')}"
    ),
)

#: The same of the packages Humanize stands on: pydantic, with what that stands on.
_OF_WORKERS_INSTALLED = (
    "annotated_types",
    "pydantic",
    "pydantic._internal",
    "pydantic.plugin",
    "pydantic_core",
    "typing_extensions",
    "typing_inspection",
)


def keeps_own() -> None:
    """Has whatever this process imports from here on kept only where it is of the installation.

    Which is Humanize, the packages of the Python this runs on, and its standard library.

    Where it cannot be written it is not, and where Python was told to keep nothing it keeps
    nothing.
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
    """Has nothing kept of a driver from elsewhere, were it among the packages of this Python.

    One of Humanize's own is of the installation like the rest of it, and so is an installation
    that is within the driver's directory. To be called before the driver is imported.
    """
    if not any(driver.is_relative_to(one) for one in hmz.__path__):
        _elsewhere.append(os.path.join(driver.absolute(), ""))  # noqa: PTH118


def keeps_workers() -> None:
    """Keeps what is not kept yet of what the worker of every flow imports.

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
    for found in _of_workers():
        loader = None if found is None else found.loader
        if (
            isinstance(loader, SourceFileLoader)
            and not _is_kept(loader.path)
            and _may_keep(os.path.dirname(loader.path))  # noqa: PTH120
        ):
            # Which writes it, as an import does.
            with contextlib.suppress(OSError):
                loader.get_code(loader.name)


def _of_workers() -> Iterator[ModuleSpec | None]:
    """Every module of Humanize a worker may import, and of the rest what no driver may."""
    import pkgutil

    for one in pkgutil.walk_packages(hmz.flows.__path__, "hmz.flows."):
        yield one.module_finder.find_spec(one.name, None)
    # Of the installation itself: a driver's directory is on the module path by now.
    library, packages = [_library()], _packages()
    for names, places in (
        (_OF_WORKERS, library),
        (_OF_WORKERS_INSTALLED, packages),
    ):
        for name in names:
            within = name.split(".")[:-1]
            above = [os.path.join(one, *within) for one in places]  # noqa: PTH118
            found = PathFinder.find_spec(name, above)
            yield found
            holds = None if found is None else found.submodule_search_locations
            for one in pkgutil.iter_modules(holds or (), f"{name}."):
                yield one.module_finder.find_spec(one.name, None)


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
