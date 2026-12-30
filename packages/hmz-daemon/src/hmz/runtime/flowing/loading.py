"""What a ref names, and bringing the flow that holds it in.

A ref is one of::

    :review                                   another entry point of the flow asking
    humanize1  humanize1:gen-plan             a flow, and one entry point of it
    git+https://github.com/humanfia/flows@humanize1-v0.3.0#humanize1:rlcr
                                              a flow of a repository, at a ref

and, where no flow is asking -- a command line naming what to run -- `@local/scheduler` and a
path, which starts with `.`, `/` or `~`, looked up as :mod:`finding` does. A flow installed out
of a flowverse finds `humanize1` among the flows of that flowverse first.

A flow is a directory -- or an archive of one -- whose `hmz.toml` declares its entry points,
`[entries.<key>]`, each a `function = "<module>:<attr>"` (:mod:`manifest`). Nothing is guessed:
`<id>:<key>` is the entry point of that key, and a bare `<id>` is the one entry point of a flow
that has one, and nothing for a flow that has several. What an entry point names must be a
function decorated with `@flow`.

A flow's directory is imported as a package of its own -- named after its `id` where that name
is free -- so that its modules import one another relatively, `__init__` being the directory's
own `__init__.py`. The directory is on `sys.path` during package import. The finder serves
its sibling modules by plain name afterwards too, so `_humanize1` and `._humanize1` are one
module either way rather than two copies of it. Those names are the flow's while a run uses
it: nothing a run imported is taken out of `sys.modules` while that run goes, two flows
claiming one name in one run is a :class:`~hmz.flows.FlowLoadConflict`, and a flow whose files
changed is imported afresh by the next run that nobody else is running it in. A run asks for a
flow once; every later `load` of the same ref is a dictionary lookup.

A repository named by URL is cloned once per commit into Humanize's home, the ref resolved to
the commit it stands at, and loaded from there -- fetched on a thread the first time it is
called rather than when `load` is, so that naming one costs a flow nothing until it is used.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import keyword
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import unquote, urlsplit

from hmz.flows import (
    FlowDefinitionError,
    FlowException,
    FlowLoadConflict,
    FlowNotFound,
    FlowRefError,
)
from hmz.model.verses import AT, plain, split

from .engine import FlowImpl, current
from .finding import ENTRY, placed
from .manifest import FILE, NAME, Flow, ManifestError, archived, opened, read
from .signing import failed, told
from .verses import pathed, ref_of

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from hmz.flows import (
        AgentCollection,
        Budget,
        EnvCollection,
        EnvPoolCollection,
        FlowParams,
    )

    from .engine import Run
    from .manifest import Entry

__all__ = [
    "FlowModule",
    "Ref",
    "Remote",
    "cached",
    "forget",
    "load",
    "located",
    "module_of",
    "of_module",
    "parse",
    "pick",
]

#: How long one git command is given.
_PATIENCE = 120.0

#: The schemes a VCS ref may be fetched over.
_SCHEMES = frozenset({"https", "http", "ssh", "file", "git"})

#: A commit, written out in full.
_SHA = re.compile(r"[0-9a-f]{40}\Z")

#: What git takes for a commit's id written short: four digits and up, in either case.
_SHORT = re.compile(r"[0-9a-fA-F]{4,64}\Z")

#: The `@` that ends a repository's path and starts its rev: one that does not start a part.
_AT = re.compile(r"(?<!/)@")

#: The module an entry point names for the flow's own `__init__.py`.
_OWN = "__init__"

#: How a module keeps its namespace, read past whatever its class computes in its stead.
_NAMESPACE = vars(ModuleType)["__dict__"]


class Ref:
    """A ref, read.

    Attributes:
      url: The repository of a VCS ref, as git fetches it; None otherwise.
      rev: The ref after its `@`, or None for the repository's default branch.
      where: The flow part: a flow's name, `[@<flowverse>/]<id>`, a path, or "" for `:<key>`
        -- and for a VCS ref, the directory of the repository the flow is in, "" for its
        root.
      sub: The entry point's key after the colon, or "" for the bare form.
    """

    __slots__ = ("rev", "sub", "url", "where")

    def __init__(self, url: str | None, rev: str | None, where: str, sub: str) -> None:
        self.url = url
        self.rev = rev
        self.where = where
        self.sub = sub

    def __repr__(self) -> str:
        return f"Ref(url={self.url!r}, rev={self.rev!r}, where={self.where!r}, sub={self.sub!r})"


def parse(ref: str) -> Ref:
    """Reads a ref.

    Raises:
      FlowRefError: For anything that is not one -- a name with a part too many among them,
        which is what a path written without the `./` before it is.
    """
    if not isinstance(ref, str) or not ref.strip():  # pyright: ignore[reportUnnecessaryIsInstance]
        raise FlowRefError(f"{ref!r} is not a flow ref")
    said = ref.strip()
    if "#" in said or said.startswith("git+"):
        return _vcs(said)
    if said.startswith(":"):
        sub = said[1:]
        if not NAME.match(sub):
            raise FlowRefError(f"{ref!r}: {sub!r} is not an entry point's key")
        return Ref(None, None, "", sub)
    where, colon, sub = said.rpartition(":")
    if not colon or "/" in sub or os.sep in sub:
        where, sub = said, ""
    elif not where or not NAME.match(sub):
        raise FlowRefError(f"{ref!r} is not <flow>:<key>")
    if not pathed(where):
        try:
            split(where)
        except ValueError as why:
            raise FlowRefError(f"{why}; a path starts with ./, / or ~") from None
    return Ref(None, None, where, sub)


def _vcs(said: str) -> Ref:
    """Reads a pip-style VCS ref: `git+<url>[@<rev>][#<subdir>][:<key>]`.

    The directory after the `#` is where the flow is in the repository, and is the
    repository's root where there is none. A `:<key>` with no `#` is told from a port by what
    follows the colon: a name, where a port is followed by a path.
    """
    url, hashed, fragment = said.partition("#")
    if not url.startswith("git+"):
        raise FlowRefError(
            f"{plain(said)!r}: a ref naming a repository is git+<url>[@<rev>][#<subdir>][:<key>]"
        )
    url = url.removeprefix("git+")
    if hashed:
        where, colon, sub = fragment.partition(":")
    else:
        head, colon, sub = url.rpartition(":")
        if colon and NAME.match(sub) and "/" in head.partition("://")[2]:
            url, where = head, ""
        else:
            colon, sub, where = "", "", ""
    split_ = urlsplit(url)
    if split_.scheme not in _SCHEMES or not (split_.netloc or split_.scheme == "file"):
        raise FlowRefError(
            f"{plain(said)!r}: {plain(url)!r} is not a URL git can fetch"
        )
    # The first `@` inside a part of the path ends the repository, so a rev after it may hold
    # a `/`, as a branch `feat/x` does; an `@` that starts a part, as `@scope` does, is the
    # path's.
    found = _AT.search(split_.path)
    path, rev = (
        (split_.path[: found.start()], split_.path[found.end() :])
        if found
        else (split_.path, "")
    )
    if not path.strip("/"):
        raise FlowRefError(f"{plain(said)!r}: {plain(url)!r} names no repository")
    where = where.strip("/")
    parts = where.split("/") if where else []
    if any(not NAME.match(one) or one.startswith(".") for one in parts) or (
        colon and not NAME.match(sub)
    ):
        raise FlowRefError(f"{plain(said)!r}: #{fragment} is not <subdir>[:<key>]")
    fetched = split_._replace(path=path, fragment="", query="").geturl()
    return Ref(fetched, rev or None, "/".join(parts), sub)


# ------------------------------------------------------------------------ flow modules


class FlowModule:
    """One flow, imported as a package, and what it claims of `sys.modules` while it is.

    Attributes:
      at: The flow's directory, which holds its `hmz.toml`: for a flow that came as an
        archive, the directory it was unpacked into.
      manifest: What its `hmz.toml` says.
      name: What its package is imported as.
      module: The package.
      claims: The top-level names it holds: its package's, and whatever its directory keeps
        beside its entry points.
      pins: How many runs going now use it.
    """

    __slots__ = (
        "_flows",
        "at",
        "claims",
        "manifest",
        "module",
        "name",
        "pins",
        "stamp",
    )

    def __init__(
        self,
        at: Path,
        manifest: Flow,
        name: str,
        module: ModuleType,
        claims: tuple[str, ...],
        stamp: tuple[tuple[str, int, int], ...],
    ) -> None:
        self.at = at
        self.manifest = manifest
        self.name = name
        self.module = module
        self.claims = claims
        self.stamp = stamp
        self.pins = 0
        self._flows: dict[str, FlowImpl] = {}

    def __repr__(self) -> str:
        return f"<flow {self.stem} at {self.at}>"

    @property
    def verse(self) -> Path:
        """The directory the flow's directory is in."""
        return self.at.parent

    @property
    def stem(self) -> str:
        """What the flow is called: its `id`."""
        return self.manifest.id

    def keys(self) -> list[str]:
        """The keys of its entry points, alphabetically."""
        return sorted(self.manifest.entries)

    def flow(self, key: str) -> FlowImpl:
        """The flow one entry point names, its module imported if it is not.

        Raises:
          KeyError: For a key it declares no entry point of.
          FlowDefinitionError: If the module will not import, or what the entry point names
            is not there or is no flow.
        """
        with _LOCK:
            held = self._flows.get(key)
            if held is not None:
                return held
            entry = self.manifest.entries[key]
            module = (
                self.module if entry.module == _OWN else _submodule(self, entry.module)
            )
            value = getattr(module, entry.attr, None)
            if type(value) is not FlowImpl:
                raise FlowDefinitionError(
                    f"{self.at}: [entries.{key}] names {entry.function}, which "
                    + (
                        "is not there"
                        if value is None
                        else "is not a flow: decorate it with @flow"
                    )
                )
            if value.home is not self:
                value.home = self
                value.ref = f"{self.stem}:{key}"
            if not _initializing(module):
                self._flows[key] = value
            return value

    def flows(self) -> dict[str, FlowImpl]:
        """The flow of every entry point, by key.

        Raises:
          FlowDefinitionError: If any of them is no flow.
        """
        return {key: self.flow(key) for key in self.keys()}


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


def pick(module: FlowModule, sub: str, ref: str) -> FlowImpl:
    """The flow a ref names in a flow: its entry point by key, or the one there is.

    Raises:
      FlowNotFound: For a key the flow declares no entry point of, and for no key where it
        declares several -- saying which there are.
      FlowDefinitionError: If the entry point names no flow.
    """
    keys = module.keys()
    if sub:
        if sub not in module.manifest.entries:
            raise FlowNotFound(
                f"{ref}: {module.stem} has no entry point {sub!r}; "
                f"it has {', '.join(keys)}"
            )
        return module.flow(sub)
    if len(keys) == 1:
        return module.flow(keys[0])
    raise FlowNotFound(
        f"{ref}: {module.stem} has {len(keys)} entry points, {', '.join(keys)}; "
        f"name one as {module.stem}:<key>"
    )


def _bare(flows: Mapping[str, FlowImpl], stem: str, at: str, ref: str) -> FlowImpl:
    """The flow of a module no `hmz.toml` describes: named after it, else its one visible one.

    Raises:
      FlowNotFound: If there is neither.
    """
    named = flows.get(stem)
    if named is not None:
        return named
    visible = [one for one in flows.values() if not one.hidden]
    if len(visible) == 1:
        return visible[0]
    if not flows:
        raise FlowNotFound(f"{ref}: {at} defines no flow")
    raise FlowNotFound(
        f"{ref}: {at} holds {', '.join(sorted(flows))} and none is called {stem!r}"
    )


def of_module(module: ModuleType) -> FlowImpl:
    """The flow a module already imported stands for, taken out of that module.

    The module is not imported again. A flow's own package gives the one entry point its
    `hmz.toml` declares; a package somebody imported themselves out of a flow's directory
    likewise; and any other module the flow named after it, else the one visible flow
    defined in it.

    Raises:
      FlowNotFound: If it stands for no one flow.
      FlowDefinitionError: If its `hmz.toml` cannot be read, or names no flow.
    """
    said = getattr(module, "__file__", None)
    held = _within(placed(said)) if isinstance(said, str) else None
    if held is not None and held.module is module:
        return pick(held, "", module.__name__)
    scope = _Scope(vars(module), None)
    if scope.root is not None and (scope.root / FILE).is_file():
        return _declared(scope.root, module)
    stem = (
        scope.root.name
        if scope.root is not None
        else module.__name__.rpartition(".")[2]
    )
    return _bare(scope.flows(), stem, said or module.__name__, module.__name__)


def _declared(root: Path, module: ModuleType) -> FlowImpl:
    """The one entry point of a flow whose package somebody imported themselves."""
    said = _manifest(root)
    keys = sorted(said.entries)
    if len(keys) != 1:
        raise FlowNotFound(
            f"{module.__name__}: {said.id} has {len(keys)} entry points, "
            f"{', '.join(keys)}; name one as {said.id}:<key>"
        )
    entry = said.entries[keys[0]]
    held = (
        module
        if entry.module == _OWN
        else importlib.import_module(f"{module.__name__}.{entry.module}")
    )
    value = getattr(held, entry.attr, None)
    if type(value) is not FlowImpl:
        raise FlowDefinitionError(
            f"{root}: [entries.{keys[0]}] names {entry.function}, which is no flow"
        )
    return value


def _manifest(at: Path) -> Flow:
    """What the `hmz.toml` of a flow's directory says.

    Raises:
      FlowDefinitionError: If it has none, it cannot be read, or it is no flow's.
    """
    try:
        said = read(at)
    except ManifestError as why:
        raise FlowDefinitionError(str(why)) from None
    if not isinstance(said, Flow):
        raise FlowDefinitionError(f"{at}: its {FILE} is a {said.type}, not a flow")
    return said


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


def module_of(at: Path, run: Run | None) -> FlowModule:
    """The flow at `at`, imported if it is not, and pinned for `run`.

    Args:
      at: The flow's directory, or an archive of it.
      run: The run asking, which keeps what it imports until it ends; None outside one.

    Raises:
      FlowLoadConflict: If another run uses a module under a name this one needs.
      FlowDefinitionError: If its `hmz.toml` cannot be read, or its package will not import.
    """
    if not at.is_dir():
        try:
            at = opened(at)
        except ManifestError as why:
            raise FlowDefinitionError(str(why)) from None
    at = Path(os.path.realpath(at))
    with _LOCK:
        held = _MODULES.get(str(at))
        if held is not None and run is not None and held in run.pinned:
            return held
        if held is not None and held.pins == 0 and held.stamp != _stamp(at):
            _evict(held)
            held = None
        if held is None:
            held = _imported(at)
        if run is not None and held not in run.pinned:
            run.pinned.add(held)
            held.pins += 1
        return held


def pin(held: FlowModule, run: Run) -> None:
    """Keeps a flow a run is about to use, as it is, until the run ends.

    Asked of the flow a flow already came from, which is the one to keep: one imported again
    since would be another copy of it.
    """
    with _LOCK:
        if _MODULES.get(str(held.at)) is held and held not in run.pinned:
            run.pinned.add(held)
            held.pins += 1


def unpin(run: Run) -> None:
    """Lets go of what a run imported, as it ends."""
    with _LOCK:
        for held in run.pinned:
            held.pins -= 1
        run.pinned.clear()


def _stamp(at: Path) -> tuple[tuple[str, int, int], ...]:
    """What a flow looks like on disk, cheaply: its `hmz.toml` and Python, time and size."""
    files: list[tuple[str, int, int]] = []
    for root, directories, names in os.walk(at):
        directories[:] = sorted(
            one
            for one in directories
            if one != "__pycache__" and not one.startswith(".")
        )
        for name in sorted(names):
            if name.endswith(".py") or (name == FILE and root == str(at)):
                path = Path(root) / name
                with contextlib.suppress(OSError):
                    said = path.stat()
                    files.append((str(path), said.st_mtime_ns, said.st_size))
    return tuple(files)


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
      FlowLoadConflict: If a run going now holds one of those names from elsewhere, or
        something that is not a flow does.
      FlowDefinitionError: If its `hmz.toml` cannot be read, or running its `__init__.py`
        failed.
    """
    said = _manifest(at)
    stem = said.id
    owner = _CLAIMS.get(stem)
    if owner is not None and owner.at != at and not owner.pins:
        # Somebody else's flow of the same id, that nobody is running: this one takes the
        # name, rather than the one no run needs keeping it.
        _evict(owner)
    name = _named(at, stem)
    claims = (name, *(one for one in _beside(at) if one != name))
    for claimed in claims:
        owner = _CLAIMS.get(claimed)
        if owner is not None and owner.at != at:
            if owner.pins:
                raise FlowLoadConflict(
                    f"{at} and {owner.at} both import {claimed!r}, and a run going now "
                    "uses the second"
                )
            _evict(owner)
        there = sys.modules.get(claimed)
        if there is not None and not _from(there, at):
            raise FlowLoadConflict(
                f"importing {at} would replace the module {claimed!r} "
                f"({getattr(there, '__file__', None) or 'built in'})"
            )
    stamp = _stamp(at)
    if _PLAIN not in sys.meta_path:
        sys.meta_path.insert(0, _PLAIN)
    there = sys.modules.get(name)
    if there is not None:
        # Imported already, by whoever put the flow's directory on `sys.path` themselves.
        held = FlowModule(at, said, name, there, claims, stamp)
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
    held = FlowModule(at, said, name, module, claims, stamp)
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
    """Releases the modules and names of a flow nobody is running."""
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


def forget(under: str | os.PathLike[str] | None = None) -> None:
    """Forgets every flow nobody is running, which a test does between tests.

    Args:
      under: Forget only the flows kept in this directory or below it -- the copy a test
        made of a flowverse, say -- and leave every other flow imported as it was, so that
        what another test imported of one is still the module the next run uses. None
        for every flow.
    """
    root = None if under is None else Path(os.path.realpath(under))
    with _LOCK:
        for held in list(_MODULES.values()):
            if held.pins:
                continue
            if root is None or held.at == root or root in held.at.parents:
                _evict(held)


# ---------------------------------------------------------------------------- resolving


def load(
    ref: str, caller_globals: Mapping[str, Any], *, theirs: bool = True
) -> FlowImpl | Remote:
    """The flow a ref names, from where it was asked for.

    Args:
      ref: The ref.
      caller_globals: The globals of whoever asks.
      theirs: Whether a flow names it, whoever wrote that flow, rather than the user, which
        says what git is told where it is a repository's.

    Raises:
      FlowRefError: If `ref` is not a ref, or is relative with nothing to be relative to.
      FlowNotFound: If it names no flow.
      FlowLoadConflict: If loading it would replace a module a run going now uses.
      FlowDefinitionError: If what it names is written wrong.
    """
    said = parse(ref)
    node = current()
    run = None if node is None else node.run
    if said.url is not None:
        remote = Remote(said, ref, theirs=theirs)
        if run is not None:
            fetched = run.fetched.get((said.url, said.rev, theirs))
            if (
                fetched is not None
                and fetched.done()
                and not fetched.cancelled()
                and fetched.exception() is None
            ):
                return remote.settle(fetched.result(), run)
        return remote
    asking = _asking(caller_globals, node)
    if not said.where:
        if asking is None:
            raise FlowRefError(
                f"{ref!r} is relative to the flow asking, and no flow is asking"
            )
        return _sub(asking, said.sub, ref)
    place = (
        asking.at
        if isinstance(asking, FlowModule)
        else None
        if asking is None
        else asking.root
    )
    if place is not None and not pathed(said.where) and not said.where.startswith(AT):
        from .finding import beside

        near = beside(place, said.where)
        if near is not None:
            return pick(module_of(near, run), said.sub, ref)
    return pick(module_of(_found(said.where, ref), run), said.sub, ref)


def _found(where: str, ref: str) -> Path:
    """Find a flow by qualified name, bare name in protected storage, or path.

    Raises:
      FlowNotFound: For a name nothing answers to.
    """
    from .finding import find, missing

    found = find(where)
    if found:
        return Path(found)
    if pathed(where):
        raise FlowNotFound(f"{ref}: there is no flow at {where}")
    why = missing(ref.strip())
    hint = f" -- {why}" if why else ""
    raise FlowNotFound(f"{ref}: no flow is called {where!r}{hint}")


class _Scope:
    """The flows of a module this did not import as a flow: a test's, say.

    Those defined in the module, or -- for a package, such as a flow a test imported
    itself -- anywhere inside its directory; and, for a flow defined inside a function,
    those defined beside it.
    """

    __slots__ = ("globals", "locals", "root")

    def __init__(
        self, globals_: Mapping[str, Any], locals_: Mapping[str, Any] | None
    ) -> None:
        self.globals = globals_
        self.locals = locals_
        said = globals_.get("__file__")
        at = placed(said) if isinstance(said, str) else None
        self.root = at.parent if at is not None and at.name == ENTRY else None

    def flows(self) -> dict[str, FlowImpl]:
        found: dict[str, FlowImpl] = {}
        root = None if self.root is None else str(self.root)
        for namespace in (self.locals, self.globals):
            if namespace is None:
                continue
            for value in list(namespace.values()):
                if type(value) is not FlowImpl:
                    continue
                if value.globals is self.globals or (
                    root is not None
                    and str(placed(value.fn.__code__.co_filename)).startswith(
                        root + os.sep
                    )
                ):
                    found.setdefault(value.name, value)
        return found


def _asking(caller_globals: Mapping[str, Any], node: Any) -> FlowModule | _Scope | None:
    """Which flow a relative ref is relative to.

    The flow directory the asking code is in, whichever of its files it is in; else the
    flow being run, where it was defined outside any flow directory; else the module
    asking, if it defines flows at all.
    """
    said = caller_globals.get("__file__")
    if isinstance(said, str):
        held = _within(placed(said))
        if held is not None:
            return held
    if node is not None and node.impl is not None:
        running: FlowImpl = node.impl
        if running.globals is caller_globals:
            home = running.home
            if home is not None:
                return home
            return _Scope(
                running.globals,
                None if running.locals is running.globals else running.locals,
            )
    scope = _Scope(caller_globals, None)
    return scope if scope.flows() else None


def _within(path: Path) -> FlowModule | None:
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


def _sub(asking: FlowModule | _Scope, sub: str, ref: str) -> FlowImpl:
    """Another entry point of the flow asking, by its key.

    Or, for a module no `hmz.toml` describes, another flow defined beside it, by name.
    """
    if isinstance(asking, FlowModule):
        return pick(asking, sub, ref)
    flows = asking.flows()
    found = flows.get(sub)
    if found is None:
        raise FlowNotFound(
            f"{ref}: no flow called {sub!r} beside the flow asking"
            + (f"; there are {', '.join(sorted(flows))}" if flows else "")
        )
    return found


def home_of(flow: FlowImpl) -> FlowModule | None:
    """The flow a flow function was defined in, if it was imported as one."""
    return _within(placed(flow.fn.__code__.co_filename))


def located(flow: object) -> str | None:
    """The ref a daemon loads a flow made in this process by: its directory and entry key.

    Its directory is that of the flow it was loaded as part of, or else the nearest directory
    above its module's file holding an `hmz.toml`; its key, the entry point that `hmz.toml`
    declares it as -- by its function's name where it was not loaded as one.

    Args:
      flow: What a program handed over as a flow.

    Returns:
      `<where>:<key>`; None for an object that is no flow the engine made.

    Raises:
      Refused: For a flow a daemon cannot load from a flow's directory -- one made inside a
        function, one of `__main__`, with no file or in no flow's directory -- one whose
        `hmz.toml` cannot be read or is no flow's, and one it declares no entry point of.
    """
    from hmz.model import Refused
    from hmz.places import imported_from

    if type(flow) is not FlowImpl:
        return None
    # Wherever it was found since: one made inside a function is none of its module's flows,
    # though one of them may be a function of the same name; and one of `__main__`, or of no
    # file, is in none a daemon can import.
    if (
        flow.locals is not flow.globals
        or flow.globals.get("__name__") == "__main__"
        or not isinstance(flow.globals.get("__file__"), str)
    ):
        raise Refused(f"{flow.ref} is not imported from a file a daemon can load")
    home = flow.home or home_of(flow)
    if home is not None:
        where, said = str(home.at), home.manifest
    else:
        where = imported_from(flow.globals)
        if where is None:
            raise Refused(f"{flow.ref} is not imported from a file a daemon can load")
        try:
            written = read(Path(where))
        except ManifestError as why:
            raise Refused(f"{flow.ref}: {why}") from None
        if not isinstance(written, Flow):
            raise Refused(f"{flow.ref}: {where} holds a {written.type}, not a flow")
        said = written
    key = _entry_key(flow, Path(where), said)
    if key is None:
        raise Refused(f"{flow.ref}: {where}'s hmz.toml declares no entry point of it")
    return f"{where}:{key}"


def _entry_key(flow: FlowImpl, root: Path, said: Flow) -> str | None:
    """The key of the entry point a flow's `hmz.toml` declares it as, or None for none.

    The key it was loaded by, where it was loaded as one; else the entry whose module hands
    it out by the entry's name: a module already imported whose attribute it is -- one that
    imports it from another of its modules, too -- or else the module it was defined in, told
    by its file, which no other module's flow of the same name is.
    """
    key = flow.ref.rpartition(":")[2]
    if flow.home is not None and key in said.entries:
        return key
    return next(
        (one for one, entry in said.entries.items() if _hands_out(entry, root, flow)),
        None,
    )


def _hands_out(entry: Entry, root: Path, flow: FlowImpl) -> bool:
    """Whether the module an entry names hands a flow out by the entry's name.

    That module is the one file importing it finds, binding the entry's name to the flow
    itself: the module the flow was defined in, under whatever name a program imported it,
    or a module already imported that hands it on from another. Each module is read as it
    already is: nothing is imported, and nothing lazy is made to load.
    """
    file = _file(root, entry.module)
    if file is None:
        return False
    if (
        flow.globals.get(entry.attr) is flow
        and placed(flow.fn.__code__.co_filename) == file
    ):
        return True
    for module in list(sys.modules.values()):
        names = _names(module)
        if (
            names.get(entry.attr) is flow
            and isinstance(said := names.get("__file__"), str)
            and placed(said) == file
        ):
            return True
    return False


def _names(module: object) -> Mapping[str, object]:
    """A module's own names as they are, asked of nothing it could compute; none for another.

    A lazily loaded module loads at the first attribute asked of it, and a module of a class
    of its own may compute even its namespace, neither of which a scan of every module there
    is may set off: the namespace is read as a module keeps it.
    """
    if not issubclass(type(module), ModuleType):
        return {}
    return cast("Mapping[str, object]", _NAMESPACE.__get__(module))


def _file(root: Path, module: str) -> Path | None:
    """The file a module of a flow's directory is, as importing it finds it, or None for none.

    A package before a module of the same name, as Python takes it.
    """
    if module == _OWN:
        return placed(root / ENTRY)
    at = root.joinpath(*module.split("."))
    for one in (at / ENTRY, at.with_suffix(".py")):
        if one.is_file():
            return placed(one)
    return None


# ------------------------------------------------------------------------- flowverses


class Remote:
    """A flow of a repository, fetched the first time it is called or asked about.

    Answers to :class:`hmz.flows.Flow`; once fetched, it is that flow.
    """

    __slots__ = ("_ref", "_said", "_theirs", "flow")

    def __init__(self, said: Ref, ref: str, *, theirs: bool) -> None:
        self._said = said
        #: As it is shown, which is without what signs its URL in.
        self._ref = plain(ref)
        self._theirs = theirs
        self.flow: FlowImpl | None = None

    def __repr__(self) -> str:
        return f"<flow {self._ref}{'' if self.flow else ' (not fetched)'}>"

    def settle(self, checkout: Path, run: Run | None) -> FlowImpl:
        """The flow, out of a fetched checkout: the directory the ref names, or its root.

        Or the archive it names, for a flow kept in the repository as one.

        Raises:
          FlowNotFound: If there is no flow there: no `hmz.toml`, and no archive.
        """
        said = self._said
        at = checkout / said.where if said.where else checkout
        if not (at / FILE).is_file() and not (at.is_file() and archived(at)):
            url, where = plain(said.url or ""), said.where or "its root"
            raise FlowNotFound(
                f"{self._ref}: {url} has no flow in {where}, which holds no {FILE}"
            )
        flow = pick(module_of(at, run), said.sub, self._ref)
        self.flow = flow
        return flow

    def _now(self) -> FlowImpl:
        """The flow, fetched on this thread if it has not been."""
        flow = self.flow
        if flow is None:
            node = current()
            run = None if node is None else node.run
            said = self._said
            assert said.url is not None  # noqa: S101 -- only a VCS ref is remote
            flow = self.settle(pinned(said.url, said.rev, theirs=self._theirs), run)
        return flow

    async def fetched(self) -> FlowImpl:
        """The flow, fetched on a thread if it has not been: once per run per URL and ref."""
        flow = self.flow
        if flow is not None:
            return flow
        said = self._said
        assert said.url is not None  # noqa: S101 -- only a VCS ref is remote
        node = current()
        run = None if node is None else node.run
        key = (said.url, said.rev, self._theirs)
        fetching = None if run is None else run.fetched.get(key)
        if fetching is None:
            fetching = asyncio.ensure_future(
                asyncio.to_thread(pinned, said.url, said.rev, theirs=self._theirs)
            )
            if run is not None:
                run.fetched[key] = fetching
        return self.settle(await asyncio.shield(fetching), run)

    @property
    def name(self) -> str:
        return self._now().name

    @property
    def description(self) -> str | None:
        return self._now().description

    @property
    def expected_agents(self) -> type[AgentCollection]:
        return self._now().expected_agents

    @property
    def expected_envs(self) -> type[EnvCollection]:
        return self._now().expected_envs

    @property
    def expected_params(self) -> type[FlowParams]:
        return self._now().expected_params

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        return self._now().expected_pools

    @property
    def resumable(self) -> bool:
        return self._now().resumable

    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Any],
        envs: Mapping[str, Any],
        params: Any,
        budget: Budget | None = None,
        pools: Mapping[str, Any] | None = None,
    ) -> Any:
        flow = self.flow
        if flow is None:
            # The flow's from here on, while the repository is fetched -- and refused where
            # its run is over. The fetch itself is nobody's to cancel: other calls wait on it.
            caller = current()
            if caller is not None:
                caller.check()
            flow = await self.fetched()
        return await flow(
            task, agents=agents, envs=envs, params=params, budget=budget, pools=pools
        )


#: One lock per repository, so that two runs of this process fetching one never clone it twice
#: at once. Two processes may each clone it, as `pinned` says.
_FETCHING: dict[str, threading.Lock] = {}
_FETCHING_LOCK = threading.Lock()


def _pins(url: str) -> Path:
    """Where the checkouts of one repository, one per commit, are kept."""
    from hmz.places import machine

    return (
        machine() / "pinned" / hashlib.blake2b(url.encode(), digest_size=8).hexdigest()
    )


def cached(url: str, commit: str) -> Path | None:
    """The checkout of a repository at a commit :func:`pinned` made already, or None.

    Nothing is fetched: what is not on this machine yet is None.
    """
    if not _SHA.match(commit):
        return None
    try:
        at = _pins(url) / commit
    except OSError:
        return None
    return at if (at / ".git").exists() else None


def pinned(url: str, rev: str | None, *, theirs: bool = False) -> Path:
    """A checkout of a repository at the commit a ref stands at now, cloned if need be.

    Kept in this machine's own directory by the URL and the commit, so a commit is cloned once
    and a branch costs one `git ls-remote` a run -- and a checkout, which can be fetched again
    whenever it is missing, is nothing a home directory has to keep. Two processes fetching one
    commit at once may each clone it, and whichever comes second to rename its clone into place
    uses the checkout already there.

    Args:
      url: Where the repository is, as git takes it.
      rev: The branch, tag or commit, or None for the default branch.
      theirs: Whether somebody else than the user named it, which says what git is told.

    Raises:
      FlowNotFound: If it cannot be fetched, or has no such ref.
    """
    by = url if theirs else ""
    try:
        kept = _pins(url)
    except OSError as error:
        # Somebody else's directory under this user's name in a temporary directory everybody
        # shares, which is a checkout there is nowhere to keep rather than a crash.
        raise FlowNotFound(f"{plain(url)} could not be fetched: {error}") from error
    if rev is not None and rev.startswith("-"):
        # Given to git beside its options, and no branch or tag starts so.
        raise FlowNotFound(
            f"{plain(url)}@{rev} could not be fetched: there is no such ref"
        )
    with _FETCHING_LOCK:
        lock = _FETCHING.setdefault(str(kept), threading.Lock())
    with lock:
        sha = rev if rev is not None and _SHA.match(rev) else _remote_sha(url, rev, by)
        if sha is None and not _SHORT.match(rev or ""):
            # Not left to the clone, where names are not the repository's: `origin/main` is its
            # `main` there.
            raise FlowNotFound(
                f"{plain(url)}@{rev or 'HEAD'} could not be fetched: there is no such ref"
            )
        if sha is not None and (kept / sha / ".git").exists():
            return kept / sha
        kept.mkdir(parents=True, exist_ok=True)
        beside = kept / f".{uuid.uuid4().hex}"
        try:
            _git("clone", "--quiet", "--no-checkout", url, str(beside), theirs=by)
            _git(
                "-C",
                str(beside),
                "checkout",
                "--quiet",
                "--detach",
                sha or rev or "HEAD",
                theirs=by,
            )
            sha = _asked("-C", str(beside), "rev-parse", "HEAD", theirs=by)
            at = kept / sha
            if not (at / ".git").exists():
                try:
                    beside.rename(at)
                except OSError as late:
                    # Another process renamed its clone of the commit into place since the
                    # look above, and that checkout is this one's to use.
                    landed = late.errno in (errno.ENOTEMPTY, errno.EEXIST)
                    if not landed or not (at / ".git").exists():
                        raise
        except OSError as error:
            raise FlowNotFound(
                f"{plain(url)}{'@' + rev if rev else ''} could not be fetched: {error}"
            ) from error
        finally:
            shutil.rmtree(beside, ignore_errors=True)
        return at


def _remote_sha(url: str, rev: str | None, theirs: str) -> str | None:
    """The commit a ref stands at in a remote repository, or None where it names none."""
    try:
        found = ref_of(partial(_asked, theirs=theirs), url, rev or "HEAD")
    except OSError as error:
        raise FlowNotFound(f"{plain(url)} could not be reached: {error}") from error
    return found[1] if found else None


def _git(*said: str, theirs: str = "") -> None:
    _asked(*said, theirs=theirs)


def _asked(*said: str, theirs: str = "") -> str:
    """Runs git, answering with what it printed.

    Args:
      *said: The command.
      theirs: The URL somebody else than the user named the repository by, or "" for one the
        user named, whose git is started as this process was.

    Raises:
      OSError: If git is not there, or failed.
    """
    git, around = told(theirs) if theirs else (["git"], None)
    try:
        done = subprocess.run(
            [*git, *said],
            stdin=subprocess.DEVNULL if theirs else None,
            env=around,
            capture_output=True,
            text=True,
            # A repository may name a ref in bytes that are no text.
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=_PATIENCE,
        )
    except FileNotFoundError as gone:
        raise OSError("git is not installed here") from gone
    except subprocess.TimeoutExpired:
        # Raised from nothing: what ran out of time says its whole command, the URL with it.
        raise OSError(f"git {said[0]} took longer than {_PATIENCE:.0f}s") from None
    if done.returncode != 0:
        why = _signed_out(done.stderr.strip(), said)
        raise failed(why or f"git {said[0]} failed", theirs)
    # Only the line's end: a ref's name may end in what Python takes for space.
    return done.stdout.strip("\n")


def _signed_out(why: str, said: Sequence[str]) -> str:
    """What git said, without what signs in to the repositories its command names.

    Neither in a URL nor before a host alone, as ssh says where it was going: `<user>@<host>`,
    the user as git reads it out of the URL.
    """
    for word in said:
        signs = urlsplit(word).netloc.rpartition("@")[0] if "://" in word else ""
        for one in filter(None, (signs, unquote(signs))):
            why = why.replace(f"{one}@", "***@")
    return plain(why)


def modules() -> Iterator[FlowModule]:
    """Every flow module imported now, for a test to look at."""
    with _LOCK:
        yield from list(_MODULES.values())
