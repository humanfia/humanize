"""Flows imported as packages, each once, and the names they hold while this process lives."""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import keyword
import os
import re
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.flows.errors import (
    FlowDefinitionError,
    FlowException,
    FlowLoadConflict,
    FlowNotFound,
)

from .flows import FlowImpl
from .manifests import OWN, Entry, Manifest, read

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import ModuleType

__all__ = ["FlowModule", "module_of", "placed", "within"]

#: The file that makes a directory a package.
ENTRY = "__init__.py"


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


class FlowModule:
    """One flow, imported as a package, and what it claims of `sys.modules`.

    Attributes:
      at: The flow's directory, which holds its `hmz.toml`.
      manifest: What its `hmz.toml` says.
      name: What its package is imported as.
      module: The package.
      claims: The top-level names it holds: its package's, and whatever its directory keeps
        beside its entry points.
    """

    __slots__ = ("_flows", "at", "claims", "manifest", "module", "name")

    def __init__(
        self,
        at: Path,
        manifest: Manifest,
        name: str,
        module: ModuleType,
        claims: tuple[str, ...],
    ) -> None:
        self.at = at
        self.manifest = manifest
        self.name = name
        self.module = module
        self.claims = claims
        self._flows: dict[str, FlowImpl] = {}

    def __repr__(self) -> str:
        return f"<flow {self.stem} at {self.at}>"

    @property
    def stem(self) -> str:
        """What the flow is called: its `id`."""
        return self.manifest.id

    def pick(self, key: str, ref: str, *, assumed: bool = False) -> FlowImpl:
        """The flow one entry point names, its module imported if it is not.

        Args:
          key: The entry point's key.
          ref: What it was asked for as, for the refusal.
          assumed: Whether an entry point naming no function names the one its key does, in
            the flow's `__init__.py`.

        Raises:
          FlowNotFound: For a key it declares no entry point of.
          FlowDefinitionError: If the module will not import, or what the entry point names
            is not there or is no flow.
        """
        entry = self.manifest.entries.get(key)
        if entry is None:
            raise FlowNotFound(
                f"{ref}: {self.stem} has no entry point {key!r}; it has "
                f"{', '.join(sorted(self.manifest.entries)) or 'none'}"
            )
        with _LOCK:
            held = self._flows.get(key)
            if held is None:
                module, held = self._named(key, entry, assumed=assumed)
                if held.home is self and held.ref != f"{self.stem}:{key}":
                    # Another entry point's too, which is a flow of its own to whoever asks.
                    held = held.again()
                held.housed(self, key)
                if not _initializing(module):
                    self._flows[key] = held
            return held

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
        held = self.module if module == OWN else _submodule(self, module)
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


def _initializing(module: ModuleType) -> bool:
    spec = getattr(module, "__spec__", None)
    return bool(getattr(spec, "_initializing", False))


def _submodule(held: FlowModule, dotted: str) -> ModuleType:
    """One module of a flow, by its dotted path from the flow's directory, imported.

    Raises:
      FlowDefinitionError: If it is not there or will not import.
    """
    importlib.invalidate_caches()
    try:
        return importlib.import_module(f"{held.name}.{dotted}")
    except BaseException as error:
        if isinstance(error, FlowException) or not isinstance(error, Exception):
            raise
        raise FlowDefinitionError(
            f"importing {dotted} of the flow at {held.at} failed: {error!r}"
        ) from error


#: Every flow imported, by its directory, and every top-level name one claims.
_MODULES: dict[str, FlowModule] = {}

_CLAIMS: dict[str, FlowModule] = {}

#: Held while modules are brought in or let go. Reentrant: a flow's module may load another
#: flow as it is imported.
_LOCK = threading.RLock()


class _Alias(importlib.abc.Loader):
    """Hands over a module already imported under another name, as it is."""

    def __init__(self, module: ModuleType) -> None:
        self._module = module
        self._spec = module.__spec__

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType:  # noqa: ARG002
        return self._module

    def exec_module(self, module: ModuleType) -> None:
        # Importing it under its plain name gave it that name's spec; it keeps its own.
        module.__spec__ = self._spec


class _Plain(importlib.abc.MetaPathFinder):
    """What a flow's directory keeps, imported by its plain name: the module of its package.

    `_humanize1` imported plainly and `._humanize1` imported from inside the flow's package
    are one module, which is the package's -- so that nothing a flow keeps is run twice, and
    a class of it is one class whichever way it was reached.
    """

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,  # noqa: ARG002
        target: ModuleType | None = None,  # noqa: ARG002
    ) -> importlib.machinery.ModuleSpec | None:
        top = fullname.partition(".")[0]
        held = _CLAIMS.get(top)
        if held is None or top == held.name:
            return None
        module = importlib.import_module(f"{held.name}.{fullname}")
        return importlib.util.spec_from_loader(
            fullname, _Alias(module), is_package=hasattr(module, "__path__")
        )


_PLAIN = _Plain()


def module_of(at: Path) -> FlowModule:
    """The flow in a directory, imported if it is not.

    Raises:
      FlowLoadConflict: If something else in this process has a name this one needs.
      FlowDefinitionError: If its `hmz.toml` cannot be read, or its package will not import.
    """
    at = Path(os.path.realpath(at))
    with _LOCK:
        return _MODULES.get(str(at)) or _imported(at)


def within(path: Path) -> FlowModule | None:
    """The imported flow whose directory holds `path`."""
    with _LOCK:
        held = _MODULES.get(str(path))
        if held is not None:
            return held
        for parent in path.parents:
            held = _MODULES.get(str(parent))
            if held is not None:
                return held
    return None


def _beside(at: Path) -> list[str]:
    """What a flow's directory keeps beside its `__init__.py` that imports by a plain name."""
    names: list[str] = []
    with contextlib.suppress(OSError):
        for one in sorted(at.iterdir()):
            if one.name.startswith(".") or one.name == ENTRY:
                continue
            if one.is_dir() and (one / ENTRY).is_file() and one.name.isidentifier():
                names.append(one.name)
            elif one.suffix == ".py" and one.stem.isidentifier():
                names.append(one.stem)
    return names


def _from(module: object, at: Path) -> bool:
    """Whether a module in `sys.modules` was imported from inside `at`."""
    said = getattr(module, "__file__", None)
    if not said:
        return list(getattr(module, "__path__", None) or ()) == [str(at)]
    real = str(placed(said))
    root = str(at)
    return real == root or real.startswith(root + os.sep)


def _named(at: Path, stem: str) -> str:
    """What to import a flow's package as: its own id where that is free."""
    if stem.isidentifier() and not keyword.iskeyword(stem):
        there = sys.modules.get(stem)
        if there is not None:
            if _from(there, at):
                return stem
        else:
            try:
                spec = importlib.util.find_spec(stem)
            except (ImportError, ValueError):
                spec = None
            if spec is None or (
                spec.origin and placed(spec.origin) == placed(at / ENTRY)
            ):
                return stem
    safe = re.sub(r"\W", "_", stem)
    return f"_hmz_flow_{safe}_{hashlib.blake2b(str(at).encode(), digest_size=4).hexdigest()}"


def _imported(at: Path) -> FlowModule:
    """Imports a flow's package, claiming its names.

    Raises:
      FlowLoadConflict: If another flow or anything else holds one of those names.
      FlowDefinitionError: If its `hmz.toml` cannot be read, or running its `__init__.py`
        failed.
    """
    said = read(at)
    name = _named(at, said.id)
    claims = (name, *(one for one in _beside(at) if one != name))
    for claimed in claims:
        owner = _CLAIMS.get(claimed)
        if owner is not None and owner.at != at:
            raise FlowLoadConflict(
                f"{at} and {owner.at} both import {claimed!r}, and a run going now "
                "uses the second"
            )
        there = sys.modules.get(claimed)
        if there is not None and not _from(there, at):
            raise FlowLoadConflict(
                f"importing {at} would replace the module {claimed!r} "
                f"({getattr(there, '__file__', None) or 'built in'})"
            )
    if _PLAIN not in sys.meta_path:
        sys.meta_path.insert(0, _PLAIN)
    there = sys.modules.get(name)
    if there is not None:
        # Imported already, by whoever put the flow's directory on `sys.path` themselves.
        held = FlowModule(at, said, name, there, claims)
        _registered(held)
        return held
    importlib.invalidate_caches()
    own = at / ENTRY
    if own.is_file():
        spec = importlib.util.spec_from_file_location(
            name, own, submodule_search_locations=[str(at)]
        )
    else:
        spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
        spec.submodule_search_locations = [str(at)]
    if spec is None:  # pragma: no cover - a .py file always has one
        raise FlowDefinitionError(f"{own} cannot be imported")
    module = importlib.util.module_from_spec(spec)
    held = FlowModule(at, said, name, module, claims)
    _registered(held)
    sys.modules[name] = module
    if own.is_file() and spec.loader is not None:
        added = str(at) not in sys.path
        if added:
            sys.path.append(str(at))
        try:
            spec.loader.exec_module(module)
        except BaseException as error:
            _evict(held)
            if isinstance(error, FlowException) or not isinstance(error, Exception):
                raise
            raise FlowDefinitionError(
                f"importing the flow at {at} failed: {error!r}"
            ) from error
        finally:
            if added:
                with contextlib.suppress(ValueError):
                    sys.path.remove(str(at))
    return held


def _registered(held: FlowModule) -> None:
    _MODULES[str(held.at)] = held
    for claimed in held.claims:
        _CLAIMS[claimed] = held


def _evict(held: FlowModule) -> None:
    """Releases the modules and names of a flow that would not import."""
    if _MODULES.get(str(held.at)) is held:
        del _MODULES[str(held.at)]
    for claimed in held.claims:
        if _CLAIMS.get(claimed) is held:
            del _CLAIMS[claimed]
    for name, module in list(sys.modules.items()):
        top = name.partition(".")[0]
        if (name == held.name or top in held.claims) and (
            module is held.module or _from(module, held.at)
        ):
            del sys.modules[name]
