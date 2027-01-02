"""What `load` answers: an entry of the caller's package, a package at a path, or one of an id.

One of an id is fetched the first time it is needed.
"""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.flows.errors import FlowDefinitionError, FlowNotFound, FlowRefError

from . import link
from .calling import outside
from .flowrefs import (  # pyright: ignore[reportPrivateUsage]
    _FORMS,
    GITHUB,
    FlowId,
    FlowRef,
    parse,
)
from .link import NoDaemonError
from .manifests import FILE
from .modules import FlowModule, loaded, owner
from .nodes import current

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.flows.agents import AgentCollection, Budget
    from hmz.flows.defining import FlowParams
    from hmz.flows.envs import EnvCollection, EnvPoolCollection

    from .flows import FlowImpl

__all__ = ["Loaded", "Remote", "load", "place_of"]

#: How a reference of before is written now.
_REPOSITORY_NOW = (
    "a repository is named by its id now: HOST/REPO//DIR@VERSION, or "
    f"{GITHUB}/OWNER/REPO/DIR@VERSION on {GITHUB}"
)
_VERSE_NOW = (
    "a flow of a flowverse is named by its id now, and `hmz flow list` shows the ids of "
    "the catalogue"
)
_NAME_NOW = (
    "flows have no short names now, and `hmz flow list` shows the ids of the catalogue"
)


def _read(text: str) -> FlowRef:
    """The reference `text` is.

    Raises:
      FlowRefError: It is none; for a form of before, saying how it is written now.
    """
    try:
        return parse(text)
    except FlowRefError as why:
        said = str(why)
        if _FORMS not in said:
            said = f"{said}; {_FORMS}"
        now = _written_now(text)
        if now is not None:
            said = f"{said}; {now}"
        raise FlowRefError(said) from None


def _written_now(text: object) -> str | None:
    if not isinstance(text, str):
        return None
    if text.startswith("git+"):
        return _REPOSITORY_NOW
    if text.startswith("@"):
        return _VERSE_NOW
    if text and "/" not in text and not text.startswith((":", ".", "~")):
        return _NAME_NOW
    return None


def place_of(id_: FlowId) -> str:
    """What the refs of the flows of an id's package begin with: the id without its version."""
    return str(dataclasses.replace(id_, version=None))


def _asking(caller_globals: Mapping[str, Any]) -> FlowModule | None:
    """The package the calling module was imported with, or that of the flow running."""
    held = owner(caller_globals.get("__name__"))
    if held is not None:
        return held
    node = current()
    if node is not None and node.flow.globals is caller_globals:
        return node.flow.home
    return None


def load(ref: str, caller_globals: Mapping[str, Any]) -> FlowImpl | Remote:
    """The flow a reference names, from where it was asked for.

    Raises:
      FlowRefError: `ref` is no reference, is `:ENTRY` in a module of no loaded package, or is
        a relative path out of the caller's checkout, or to a directory no id can name.
      FlowNotFound: No package is where it says, or it has no such entry.
      FlowDefinitionError: What it names is written wrong, or depends on what is not installed.
    """
    text = ref.strip() if isinstance(ref, str) else ref  # pyright: ignore[reportUnnecessaryIsInstance]
    said = _read(text)
    asking = _asking(caller_globals)
    if said.kind == "own":
        if asking is None:
            raise FlowRefError(
                f"{text!r} names another entry of the package the calling module was loaded "
                "with, and this module is of no loaded package"
            )
        return asking.pick(said.entry, text)
    if said.kind == "id":
        if not link.linked():
            return Loaded(text, said, None)
        return Remote(text, said, asking)
    at = _path(said, asking)
    if not link.linked():
        return Loaded(text, said, at)
    return _path_package(text, said, asking, at).pick(said.entry, text)


def _path(said: FlowRef, asking: FlowModule | None) -> Path:
    """Where a path is on this machine, made absolute.

    A relative one is taken from the directory of the package asking, or from the working
    directory where none is.

    Raises:
      FlowNotFound: It begins with `~/`, and there is no home directory.
    """
    assert said.path is not None  # noqa: S101 -- so by the grammar
    written = said.path
    if written.startswith("~"):
        at = Path(os.path.expanduser(written))  # noqa: PTH111 -- `~/` alone is a path
        if at.is_absolute():
            return at
        raise FlowNotFound(f"{written}: there is no home directory to take `~` from")
    at = Path(written)
    if at.is_absolute():
        return at
    base = asking.at if asking is not None else Path.cwd()
    return base / at


def _path_package(
    text: str, said: FlowRef, asking: FlowModule | None, at: Path
) -> FlowModule:
    """The package at a path, read afresh from this machine's disk.

    Raises:
      FlowRefError: A relative path that leads out of the checkout of the package asking, or to
        a directory whose name no id can have.
      FlowNotFound: No package is there.
      FlowDefinitionError: It is written wrong; or, in a checkout, it is to be set up first.
    """
    real = Path(os.path.realpath(at))
    assert said.path is not None  # noqa: S101 -- so by the grammar
    relative = said.path.startswith(".")
    checkout = asking.root if asking is not None and relative else None
    id_: FlowId | None = None
    if asking is not None and checkout is not None:
        id_ = _sibling(text, asking, checkout, real)
    if not (real / FILE).is_file():
        raise FlowNotFound(_not_there(text, said, at, asking))
    package = loaded(
        real,
        place=None if id_ is None else place_of(id_),
        id_=id_,
        root=checkout if id_ is not None else None,
    )
    if id_ is not None and package.manifest.setup:
        raise FlowDefinitionError(
            f"{text}: the package at {real} is set up by a program of its own before it "
            f"runs, which a path does not do; load it by its id, {id_}"
        )
    _depends(text, package)
    return package


def _sibling(text: str, asking: FlowModule, checkout: Path, real: Path) -> FlowId:
    """The id of a directory a relative path leads to from a package of a checkout.

    Raises:
      FlowRefError: It is out of the checkout, links followed, or a part of it no id can name.
    """
    shown = asking.id or asking.place
    if not real.is_relative_to(checkout):
        raise FlowRefError(
            f"{text!r} leads out of the checkout of {shown}, so it is refused"
        )
    inner = real.relative_to(checkout).as_posix()
    parts = [] if inner == "." else inner.split("/")
    base = asking.id
    if base is None:  # pragma: no cover - a package in a checkout has its id
        raise FlowRefError(f"{text!r}: the package asking has no id")
    for one in parts:
        try:
            parse(f"x.example/r//{one}")
        except FlowRefError:
            raise FlowRefError(
                f"{text!r} leads to the directory {one!r} of {shown}, whose name no id can "
                "have, so it is refused"
            ) from None
    return dataclasses.replace(base, directory="/".join(parts) or None)


def _not_there(text: str, said: FlowRef, at: Path, asking: FlowModule | None) -> str:
    why = f"{text}: there is no flow package at {at}, a directory holding an {FILE}"
    if said.entry is not None:
        whole = f"{said.path}:{said.entry}"
        colon = _path(dataclasses.replace(said, path=whole, entry=None), asking)
        if colon.is_dir():
            why += f"; the directory {whole} is there, which is written {whole}/"
    return why


def _depends(text: str, package: FlowModule) -> None:
    """Refuses a package that lists what nothing installed in this Python meets.

    Raises:
      FlowDefinitionError: Naming that requirement.
    """
    if not link.linked():
        # A script runs in the Python of whoever wrote it, which is theirs to furnish.
        return
    from .requiring import unmet

    missing = unmet(package.manifest.dependencies)
    if missing is not None:
        raise FlowDefinitionError(
            f"{text}: it depends on {missing!r}, which nothing installed in the Python of "
            "this worker meets: list it under dependencies in the hmz.toml of the flow the "
            "epic runs, or install it in the Python the worker runs on"
        )


def _near(text: str, id_: FlowId, asking: FlowModule | None) -> str:
    """What was likely meant by an id that names nothing, or ""."""
    said: list[str] = []
    written = text
    if id_.version is None:
        written = text.partition(":")[0]
    else:
        head, _, after = text.partition("@")
        written = f"{head}@{after.partition(':')[0]}"
    base = asking.at if asking is not None else Path.cwd()
    if (base / written).is_dir():
        said.append(f"the directory ./{written} is there, a path written ./{written}")
    if id_.host != GITHUB and id_.directory is None:
        said.append(
            f"on a host other than {GITHUB}, `//` ends the repository and begins the "
            "directory in it: HOST/REPO//DIR"
        )
    inner = id_.directory or ""
    for kind in ("tree", "blob"):
        if inner.startswith(f"{kind}/"):
            version, _, rest = inner[len(kind) + 1 :].partition("/")
            if version:
                meant = dataclasses.replace(
                    id_, directory=rest or None, version=version
                )
                said.append(f"an address of a browser is written {meant} as an id")
    return "".join(f"; {one}" for one in said)


def _fetched(text: str, said: FlowRef, asking: FlowModule | None) -> FlowModule:
    """The package of an id, fetched once in this worker."""
    assert said.id is not None  # noqa: S101 -- so by the grammar
    key = str(said.id)
    held = link.found.get(key)
    if held is None:
        try:
            got = link.asks("flow.fetch", {"id": key})
        except FlowNotFound as why:
            raise FlowNotFound(f"{why}{_near(text, said.id, asking)}") from None
        held = link.found.setdefault(key, _placed(text, said.id, got))
    return held


async def _fetches(text: str, said: FlowRef, asking: FlowModule | None) -> FlowModule:
    """The same, while the event loop goes on."""
    assert said.id is not None  # noqa: S101 -- so by the grammar
    key = str(said.id)
    held = link.found.get(key)
    if held is None:
        try:
            got = await link.calls("flow.fetch", {"id": key})
        except FlowNotFound as why:
            raise FlowNotFound(f"{why}{_near(text, said.id, asking)}") from None
        held = link.found.setdefault(key, _placed(text, said.id, got))
    return held


def _placed(text: str, id_: FlowId, got: Mapping[str, Any]) -> FlowModule:
    at = Path(os.path.realpath(got["at"]))
    root = Path(os.path.realpath(got["root"]))
    if not (at / FILE).is_file():
        raise FlowNotFound(f"{text}: there is no flow package at {at}")
    package = loaded(at, place=place_of(id_), id_=id_, root=root)
    _depends(text, package)
    return package


class Remote:
    """A flow named by an id, fetched the first time it is called or asked about.

    Answers to :class:`hmz.flows.Flow`; once fetched, it is that flow.
    """

    __slots__ = ("_asking", "_flow", "_ref", "_said")

    def __init__(self, ref: str, said: FlowRef, asking: FlowModule | None) -> None:
        self._ref = ref
        self._said = said
        self._asking = asking
        self._flow: FlowImpl | None = None

    def __repr__(self) -> str:
        return f"<flow {self._ref}{'' if self._flow else ' (not fetched)'}>"

    def _now(self) -> FlowImpl:
        """The flow, fetched on this thread if it has not been."""
        if self._flow is None:
            package = _fetched(self._ref, self._said, self._asking)
            self._flow = package.pick(self._said.entry, self._ref)
        return self._flow

    async def _got(self) -> FlowImpl:
        """The flow, fetched while the event loop goes on if it has not been."""
        if self._flow is None:
            package = await _fetches(self._ref, self._said, self._asking)
            self._flow = package.pick(self._said.entry, self._ref)
        return self._flow

    @property
    def name(self) -> str:
        """What it is called."""
        return self._now().name

    @property
    def description(self) -> str | None:
        """One line saying what it does, or None."""
        return self._now().description

    @property
    def expected_agents(self) -> type[AgentCollection]:
        """The agents it declares."""
        return self._now().expected_agents

    @property
    def expected_envs(self) -> type[EnvCollection]:
        """The environments it declares."""
        return self._now().expected_envs

    @property
    def expected_params(self) -> type[FlowParams]:
        """The params it declares."""
        return self._now().expected_params

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        """The pools it declares, or None for a flow that declares none."""
        return self._now().expected_pools

    @property
    def expected_flow_env(self) -> type[Any] | None:
        """The execution environment type declared via `@flow(env=...)`, or None."""
        return self._now().expected_flow_env

    @property
    def resumable(self) -> bool:
        """Whether a run of it can be picked up where it left off."""
        return self._now().resumable

    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Any],
        envs: Mapping[str, Any],
        params: FlowParams,
        budget: Budget | None = None,
        pools: Mapping[str, Any] | None = None,
        flow_env: Any | None = None,
    ) -> Any:
        """Runs it, from inside another flow, and answers with what it returned."""
        caller = current()
        if caller is None:
            raise outside(self._ref)
        # Refused before anything is fetched for a call that is over.
        caller.check()
        flow = await self._got()
        return await flow(
            task,
            agents=agents,
            envs=envs,
            params=params,
            budget=budget,
            pools=pools,
            flow_env=flow_env,
        )


class Loaded(Remote):
    """A flow loaded where no daemon is to be asked, as a script does.

    A path is read on this machine once what it declares is read, and imported here; an id is
    not read at all, as only the daemon fetches.

    Attributes:
      asked_as: The reference, a path in it made absolute: what `hmz.sdk.Hmz.run` has a
        daemon run.
    """

    __slots__ = ("_at", "asked_as")

    def __init__(self, ref: str, said: FlowRef, at: Path | None) -> None:
        if at is not None:
            # But for the slash, a colon in its last name would be read as an entry's, and
            # space at its end would be stripped.
            slash = "/" if ":" in at.name or at.name != at.name.rstrip() else ""
            ref = f"{at}:{said.entry}" if said.entry is not None else f"{at}{slash}"
        super().__init__(ref, said, None)
        self.asked_as = ref
        self._at = at

    def __repr__(self) -> str:
        return f"<flow {self._ref}>"

    def _now(self) -> FlowImpl:
        if self._flow is None:
            if self._at is None:
                raise NoDaemonError(
                    f"{self._ref}: only the daemon fetches a flow named by an id, so a "
                    "script cannot read what one declares"
                )
            package = _path_package(self._ref, self._said, None, self._at)
            self._flow = package.pick(self._said.entry, self._ref)
        return self._flow

    async def _got(self) -> FlowImpl:
        return self._now()
