"""Doubles the `hmz.tui.pick` unit tests stand in for other packages with."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.flows import HarnessKind
    from hmz.runtime.flowing import AgentRole, EnvRole


@dataclass(frozen=True)
class _Role:
    name: str
    harness: HarnessKind | None = None
    capabilities: frozenset[type] = frozenset()
    auto: bool = False

    def unserved(self, harness: object) -> str | None:
        """Takes every harness: no role here declares a reflective tool."""
        del harness
        return None


def role(
    name: str,
    harness: HarnessKind | None = None,
    capabilities: frozenset[type] = frozenset(),
    *,
    auto: bool = False,
) -> AgentRole:
    """An agent role as a flow declares one, holding only what the menu reads of it."""
    return cast("AgentRole", _Role(name, harness, capabilities, auto))


def env(name: str, *, auto: bool = False) -> EnvRole:
    """An environment role as a flow declares one, holding only what the menu reads of it."""
    return cast("EnvRole", _Role(name, auto=auto))


@dataclass
class Settings:
    """The settings store: a budget per flow."""

    budgets: dict[str, Any] = field(default_factory=dict[str, Any])

    def budget(self, flow: str) -> Any:
        return self.budgets.get(flow)


@dataclass
class Flows:
    """The flows store, whose `declared` raises what it was given to."""

    raises: BaseException | None = None

    def declared(self, flow: str) -> str:
        if self.raises is not None:
            raise self.raises
        return flow


@dataclass
class Daemon:
    """Another machine's daemon, reached: packs an epic, takes a file, reads one in.

    Called as a session's client is, a chunk of `chunk` bytes at a time, and keeping each call.
    """

    archive: bytes = b"archive"
    chunk: int = 3
    imported: dict[str, Any] = field(
        default_factory=lambda: {"name": "one", "workspace": "/w", "resumable": True}
    )
    calls: list[tuple[str, dict[str, Any], str | None]] = field(
        default_factory=list[tuple[str, dict[str, Any], "str | None"]]
    )
    #: What was written to the handle the daemon gave, as it was sent.
    taken: bytes = b""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> dict[str, Any]:
        del seconds
        said = dict(params or {})
        self.calls.append((method, said, idem))
        if method == "runs.bundle":
            return {"handle": "r1"}
        if method == "files.read":
            at = int(said["offset"])
            data = self.archive[at : at + self.chunk]
            return {
                "data": base64.b64encode(data).decode("ascii"),
                "eof": at + len(data) >= len(self.archive),
            }
        if method == "files.create":
            return {"handle": "w1"}
        if method == "files.write":
            self.taken += base64.b64decode(said["data"])
            return {"size": len(self.taken)}
        if method == "runs.import":
            return self.imported
        return {}

    def methods(self) -> list[str]:
        return [method for method, _, _ in self.calls]


@dataclass
class Remotes:
    """Every daemon of another machine, as the interface reaches each: here, one."""

    daemon: Daemon = field(default_factory=Daemon)

    def client(self, name: str) -> Daemon:
        del name
        return self.daemon

    def close(self) -> None:
        return None


@dataclass
class Daemons:
    """The daemons written down, whose reach is the one double."""

    reach: Remotes = field(default_factory=Remotes)

    def remotes(self, **_: object) -> Remotes:
        return self.reach


@dataclass
class Hmz:
    """`hmz.daemon.Hmz`, holding only the stores the menu reaches; calling it is making it."""

    settings: Settings = field(default_factory=Settings)
    flows: Flows = field(default_factory=Flows)
    daemons: Daemons = field(default_factory=Daemons)
    accounts: Any = None
    #: The backends that open here without further setup, and each one asked about.
    opens: set[str] = field(default_factory=set[str])
    asked: list[str] = field(default_factory=list[str])

    def __call__(self) -> Hmz:
        return self

    def ready_to_open(self, backend: str) -> bool:
        self.asked.append(backend)
        return backend in self.opens


@dataclass
class Described:
    """What a flow says of itself when it is described."""

    agents: tuple[AgentRole, ...] = ()
    envs: tuple[EnvRole, ...] = ()
    params: type = object
    resumable: bool = False


@dataclass
class Impl:
    """A loaded flow, which describes itself."""

    said: Described

    def describe(self) -> Described:
        return self.said


def resolving(flows: dict[str, Described]) -> Callable[[str], Impl]:
    """A `resolved` loading the flows given and raising for any other."""
    loaded = {name: Impl(said) for name, said in flows.items()}

    def resolved(flow: str) -> Impl:
        try:
            return loaded[flow]
        except KeyError:
            raise ImportError(f"no flow {flow}") from None

    return resolved
