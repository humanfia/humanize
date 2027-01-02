"""Flow packages, each imported under a module name of its own, from the sources its load read.

A package is read whole as it is loaded: the names and bytes of its files, which a package named
by a path is told by, and the source of each of its modules, which is what runs from then on,
whatever is written to its directory since. Nothing is put on `sys.path`: a module of a package
that imports a module at the top of its package by a plain name gets that one, by an `__import__`
of the package's own.
"""

from __future__ import annotations

import builtins
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import itertools
import os
import re
import sys
import threading
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from hmz.flows.errors import FlowDefinitionError, FlowException, FlowNotFound

from .flowrefs import parse
from .flows import FlowImpl
from .manifests import FILE, OWN, Entry, Manifest, read

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from types import ModuleType

    from .flowrefs import FlowId

__all__ = [
    "ENTRY",
    "FlowModule",
    "Read",
    "module_of",
    "owner",
    "placed",
    "read_package",
    "top",
]

#: The file that makes a directory a package.
ENTRY = "__init__.py"
#: The entry taken where a reference names none.
MAIN = "main"


def placed(file: str | os.PathLike[str]) -> Path:
    """Where a flow's file is, links followed.

    Every link is followed but an `__init__.py`'s own: that is what makes its directory a
    package, and a link standing in for one leads to a file of some other name in some other
    directory. So for one, only the directory it is in is followed.
    """
    file = Path(file)
    if file.name != ENTRY:
        return Path(os.path.realpath(file))
    return Path(os.path.realpath(file.parent)) / ENTRY


class Read:
    """What a package's directory held as its load read it.

    Attributes:
      files: The lowercase hex BLAKE2b of 16 bytes over the name and bytes of every regular file
        of it, but for what is in a `__pycache__` or in a directory whose name begins with `.`.
      sources: The bytes of each Python file of it, by its path from the directory.
    """

    __slots__ = ("files", "sources")

    def __init__(self, files: str, sources: dict[PurePosixPath, bytes]) -> None:
        self.files = files
        self.sources = sources


def read_package(at: Path) -> Read:
    """Reads every file of a package's directory, as it is now.

    Raises:
      FlowDefinitionError: A file of it cannot be read.
    """
    found: list[tuple[str, Path]] = []
    for root, dirs, names in os.walk(at):
        dirs[:] = sorted(
            one for one in dirs if one != "__pycache__" and not one.startswith(".")
        )
        for name in names:
            path = Path(root, name)
            if path.is_file():
                found.append((path.relative_to(at).as_posix(), path))
    found.sort(key=lambda one: one[0].encode("utf-8", "surrogateescape"))
    digest = hashlib.blake2b(digest_size=16)
    sources: dict[PurePosixPath, bytes] = {}
    for name, path in found:
        try:
            data = path.read_bytes()
        except OSError as why:
            raise FlowDefinitionError(
                f"{path} could not be read: {why.strerror or why}"
            ) from None
        digest.update(name.encode("utf-8", "surrogateescape"))
        digest.update(b"\0")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
        if name.endswith(".py"):
            sources[PurePosixPath(name)] = data
    return Read(digest.hexdigest(), sources)


class FlowModule:
    """One package, as one load read and imported it.

    Attributes:
      at: The package's directory, links resolved, which holds its `hmz.toml`.
      manifest: What its `hmz.toml` says.
      place: What its flows' refs begin with: the id without its version, or the absolute path.
      id: Its id, with the version it was fetched at, for a package in a checkout; else None.
      root: The checkout it is in, or the copy of it a setup ran in; None for none.
      files: What its files came to as it was read, for a package in no checkout; else None.
      name: The module name its package is imported as, which no other package has.
      module: The package.
    """

    __slots__ = (
        "_flows",
        "_import",
        "_sources",
        "at",
        "files",
        "id",
        "manifest",
        "module",
        "name",
        "place",
        "root",
    )

    def __init__(
        self,
        at: Path,
        manifest: Manifest,
        read: Read,
        *,
        place: str,
        id_: FlowId | None,
        root: Path | None,
    ) -> None:
        self.at = at
        self.manifest = manifest
        self.place = place
        self.id = id_
        self.root = root
        self.files = None if root is not None else read.files
        self._sources = read.sources
        self.name = f"_hmz_flow_{next(_COUNT)}_{_safe(at.name)}"
        self.module: ModuleType | None = None
        self._flows: dict[str, FlowImpl] = {}
        self._import = _Importing(self)

    def __repr__(self) -> str:
        return f"<flow package {self.place} at {self.at}>"

    def source(self, path: PurePosixPath) -> bytes | None:
        """The source of one of its Python files as its load read it, or None."""
        return self._sources.get(path)

    def has_top(self, name: str) -> bool:
        """Whether a module of that name is at the top of the package."""
        return (
            PurePosixPath(f"{name}.py") in self._sources
            or PurePosixPath(name, ENTRY) in self._sources
        )

    def pick(self, key: str | None, ref: str, *, assumed: bool = False) -> FlowImpl:
        """The flow one entry names, its module imported if it is not.

        Args:
          key: The entry's key; `main` for None.
          ref: What it was asked for as, for the refusal.
          assumed: Whether an entry naming no function names the one its key does, in the
            package's `__init__.py`.

        Raises:
          FlowNotFound: For a key it declares no entry of, listing those it has.
          FlowDefinitionError: If the module will not import, or what the entry names is not
            there or is no flow.
        """
        key = MAIN if key is None else key
        entry = self.manifest.entries.get(key)
        if entry is None:
            raise FlowNotFound(
                f"{ref}: the package at {self.at} has no entry {key!r}; its {FILE} has "
                f"{', '.join(sorted(self.manifest.entries)) or 'none'}"
            )
        with _LOCK:
            held = self._flows.get(key)
            if held is None:
                module, held = self._named(key, entry, assumed=assumed)
                if held.home is not None and (
                    held.home is not self or held.ref != f"{self.place}:{key}"
                ):
                    # Another entry's too, or another package's: a flow of its own to whoever
                    # asks.
                    held = held.again()
                held.housed(self, key)
                if not _initializing(module):
                    self._flows[key] = held
            return held

    def imported(self) -> ModuleType:
        """The package's module, imported if it is not.

        Raises:
          FlowDefinitionError: If running its `__init__.py` failed.
        """
        with _LOCK:
            if self.module is None:
                self._imports()
            assert self.module is not None  # noqa: S101 -- so by construction
            return self.module

    def _imports(self) -> None:
        _FINDER.installed()
        _PACKAGES[self.name] = self
        spec = importlib.util.spec_from_loader(
            self.name, _Loader(self, PurePosixPath()), is_package=True
        )
        assert spec is not None  # noqa: S101 -- a loader always makes one
        own = self.at / ENTRY
        spec.origin = str(own) if PurePosixPath(ENTRY) in self._sources else None
        spec.has_location = spec.origin is not None
        spec.submodule_search_locations = [str(self.at)]
        module = importlib.util.module_from_spec(spec)
        self.module = module
        sys.modules[self.name] = module
        try:
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        except BaseException as error:
            self._evicted()
            if isinstance(error, FlowException) or not isinstance(error, Exception):
                raise
            raise FlowDefinitionError(
                f"importing the flow at {self.at} failed: {error!r}"
            ) from error

    def _evicted(self) -> None:
        """Lets go of the modules of a package that would not import."""
        self.module = None
        _PACKAGES.pop(self.name, None)
        for name in list(sys.modules):
            if name == self.name or name.startswith(f"{self.name}."):
                del sys.modules[name]

    def _named(
        self, key: str, entry: Entry, *, assumed: bool
    ) -> tuple[ModuleType, FlowImpl]:
        if entry.function is None:
            if not assumed:
                raise FlowDefinitionError(
                    f"{self.at}: [entries.{key}] names no function to call"
                )
            module, attr, said = OWN, key, f"{OWN}:{key}"
        else:
            module, attr, said = entry.module, entry.attr, entry.function
        package = self.imported()
        held = package if module == OWN else self._submodule(module)
        value = getattr(held, attr, None)
        if entry.function is None and type(value) is not FlowImpl:
            value = next(
                (
                    one
                    for one in list(vars(held).values())
                    if type(one) is FlowImpl and one.name == key
                ),
                value,
            )
        if type(value) is not FlowImpl:
            raise FlowDefinitionError(
                f"{self.at}: [entries.{key}] names {said}, which "
                + (
                    "is not there"
                    if value is None
                    else "is not a flow: decorate it with @flow"
                )
            )
        return held, value

    def _submodule(self, dotted: str) -> ModuleType:
        """One module of the package, by its dotted path from the package's directory.

        Raises:
          FlowDefinitionError: If it is not there or will not import.
        """
        try:
            return importlib.import_module(f"{self.name}.{dotted}")
        except BaseException as error:
            if isinstance(error, FlowException) or not isinstance(error, Exception):
                raise
            raise FlowDefinitionError(
                f"importing {dotted} of the flow at {self.at} failed: {error!r}"
            ) from error


def _initializing(module: ModuleType) -> bool:
    spec = getattr(module, "__spec__", None)
    return bool(getattr(spec, "_initializing", False))


def _safe(name: str) -> str:
    return re.sub(r"\W", "_", name, flags=re.ASCII)[:40]


_COUNT = itertools.count(1)

#: Every package imported in this process, by its module name.
_PACKAGES: dict[str, FlowModule] = {}

#: Held while modules are brought in. Reentrant: a flow's module may load another as it runs.
_LOCK = threading.RLock()


class _Importing:
    """The `__import__` of one package's modules.

    A plain name at the top of the package is the package's own module of that name; every
    other import is as Python makes it.
    """

    __slots__ = ("_package",)

    def __init__(self, package: FlowModule) -> None:
        self._package = package

    def __call__(
        self,
        name: str,
        globals: Mapping[str, Any] | None = None,  # noqa: A002 -- as __import__ names it
        locals: Mapping[str, Any] | None = None,  # noqa: A002 -- the same
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> ModuleType:
        top = name.partition(".")[0]
        package = self._package
        if level or not name or not package.has_top(top):
            return builtins.__import__(name, globals, locals, fromlist, level)
        whole = f"{package.name}.{name}"
        if fromlist:
            return builtins.__import__(whole, globals, locals, fromlist, 0)
        builtins.__import__(whole, globals, locals, (), 0)
        return sys.modules[f"{package.name}.{top}"]


class _Loader(importlib.abc.SourceLoader):
    """Runs one module of a package from the source its load read."""

    def __init__(self, package: FlowModule, path: PurePosixPath) -> None:
        self._package = package
        self._path = path

    def _file(self) -> PurePosixPath:
        return self._path / ENTRY if self._is_package() else self._path

    def _is_package(self) -> bool:
        return self._path == PurePosixPath() or not self._path.name.endswith(".py")

    def get_filename(self, fullname: str) -> str:  # noqa: ARG002
        return str(self._package.at / self._file())

    def is_package(self, fullname: str) -> bool:  # noqa: ARG002
        return self._is_package()

    def get_data(self, path: str) -> bytes:
        at = Path(path)
        try:
            inner = PurePosixPath(at.relative_to(self._package.at).as_posix())
        except ValueError:
            inner = None
        held = None if inner is None else self._package.source(inner)
        if held is None:
            raise OSError(f"{path} was not read as the flow was loaded")
        return held

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType | None:  # noqa: ARG002
        return None

    def exec_module(self, module: ModuleType) -> None:
        own = dict(vars(builtins))
        own["__import__"] = self._package._import  # noqa: SLF001 -- its own
        vars(module)["__builtins__"] = own
        if self._package.source(self._file()) is None:
            # A directory without an `__init__.py`: a package of nothing but its modules.
            return
        super().exec_module(module)


class _Finder(importlib.abc.MetaPathFinder):
    """Finds the modules below a package, by its module name, in the sources its load read."""

    def installed(self) -> None:
        if self not in sys.meta_path:
            sys.meta_path.insert(0, self)

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,  # noqa: ARG002
        target: ModuleType | None = None,  # noqa: ARG002
    ) -> importlib.machinery.ModuleSpec | None:
        top, dot, rest = fullname.partition(".")
        package = _PACKAGES.get(top)
        if package is None or not dot:
            return None
        inner = PurePosixPath(*rest.split("."))
        file = inner.with_name(f"{inner.name}.py")
        if package.source(file) is not None:
            return importlib.util.spec_from_file_location(
                fullname, package.at / file, loader=_Loader(package, file)
            )
        if package.source(inner / ENTRY) is not None or any(
            inner in one.parents
            for one in package._sources  # noqa: SLF001 -- its own
        ):
            loader = _Loader(package, inner)
            spec = importlib.util.spec_from_loader(fullname, loader, is_package=True)
            assert spec is not None  # noqa: S101 -- a loader always makes one
            has_own = package.source(inner / ENTRY) is not None
            spec.origin = str(package.at / inner / ENTRY) if has_own else None
            spec.has_location = has_own
            spec.submodule_search_locations = [str(package.at / inner)]
            return spec
        # Nothing written there since its load is imported, and nothing else is looked for.
        raise ModuleNotFoundError(
            f"No module named {fullname!r}: the flow at {package.at} had no such module as it "
            "was loaded",
            name=fullname,
        )


_FINDER = _Finder()


def loaded(
    at: Path,
    *,
    place: str | None = None,
    id_: FlowId | None = None,
    root: Path | None = None,
) -> FlowModule:
    """The package at a directory, read and made ready to import afresh.

    Args:
      at: Its directory, links resolved.
      place: What its refs begin with; its directory for None.
      id_: Its id, for one in a checkout.
      root: The checkout it is in.

    Raises:
      FlowDefinitionError: Its `hmz.toml` cannot be read or is no flow's, or a file of it
        cannot be read.
    """
    manifest = read(at)
    return FlowModule(
        at,
        manifest,
        read_package(at),
        place=str(at) if place is None else place,
        id_=id_,
        root=root,
    )


#: The packages the daemon named, by their directory, place and checkout: one reading for all
#: that is asked of a worker about it.
_TOPS: dict[tuple[str, str | None, str | None], FlowModule] = {}


def top(at: str, place: str | None, root: str | None) -> FlowModule:
    """The package of a flow the daemon asks about or runs, read the first time it is named.

    Raises:
      FlowDefinitionError: It cannot be read.
    """
    key = (at, place, root)
    with _LOCK:
        held = _TOPS.get(key)
        if held is None:
            real = Path(os.path.realpath(at))
            checkout = None if root is None else Path(os.path.realpath(root))
            id_ = None if place is None else parse(place).id
            held = _TOPS[key] = loaded(real, place=place, id_=id_, root=checkout)
        return held


def module_of(at: Path) -> FlowModule:
    """The package at a directory named by its path, read once in this process.

    Raises:
      FlowDefinitionError: It cannot be read.
    """
    return top(str(at), None, None)


def owner(name: object) -> FlowModule | None:
    """The package a module of that name is of, or None."""
    if not isinstance(name, str):
        return None
    return _PACKAGES.get(name.partition(".")[0])


def forget() -> None:
    """Forgets the packages the daemon named, as a worker that serves another does."""
    with _LOCK:
        _TOPS.clear()
