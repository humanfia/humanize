"""Doubles the `hmz.tui.pick` unit tests stand in for other packages with."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any, Self


@dataclass
class Settings:
    """The settings store: a budget per flow."""

    budgets: dict[str, Any] = field(default_factory=dict[str, Any])

    def budget(self, flow: str) -> Any:
        return self.budgets.get(flow)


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
    """`hmz.reach.daemons.Daemons`, whose reach is the one double."""

    reach: Remotes = field(default_factory=Remotes)

    def remotes(self, **_: object) -> Remotes:
        return self.reach


@dataclass
class Hmz:
    """`hmz.daemon.Hmz`, holding only the stores the menu reaches; calling it is making it."""

    settings: Settings = field(default_factory=Settings)
    accounts: Any = None

    def __call__(self) -> Hmz:
        return self
