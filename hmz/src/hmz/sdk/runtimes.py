"""The runtimes environments are put on, asked of this machine's daemon, as the SDK asks.

:class:`Runtimes` is what `Hmz().runtimes` is: every member a call of `runtimes.*` or
`flows.backends`, or what can be worked out from what they answered. A runtime is the same
record whatever its env backend -- its config, which that backend's `Config` checks, and its
workdir and fallback list -- and what a backend's runtime may hold is that backend's schema,
`runtimes.backends`. What a backend finds, the hosts reached and the machines asked are the
daemon's machine's, by the daemon, never the calling process's own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.model import Refused

from .families.runtimes import Backend, Discovered, Runtime

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .client import Client
    from .families.runtimes import Listed

__all__ = ["Checked", "Runtimes"]

#: The code a daemon says a runtime it has not got with.
_MISSING = 404

#: The code a daemon says a backend that could not look with.
_UNREACHABLE = 503


def _local() -> Client:
    """A session with this machine's daemon, started where none runs."""
    from .client import Client

    return Client.local(kind="sdk")


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when the daemon reached it and asked what it has.

    Attributes:
      reached: Whether it answered at all.
      said: What its check said -- why it is not usable, or what it found.
      home: Where the login's home is, where the backend says.
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id.
      usable: Those of `gpus` that answer, where that could be asked; else None.
      gpu_memory: The bytes the smallest of those GPUs has, or 0.
      runtimes: What a machine may be run under -- a docker daemon's OCI runtimes.
      version: The version of what answered, as its backend says it.
      short: What it was written down as handing out and has not got.
      nodes: The hosts that may take a machine: a swarm's or a Slurm partition's nodes.
    """

    reached: bool
    said: str = ""
    home: str = ""
    cpus: float = 0.0
    memory: int = 0
    gpus: tuple[str, ...] = ()
    usable: tuple[str, ...] | None = None
    gpu_memory: int = 0
    runtimes: tuple[str, ...] = ()
    version: str = ""
    short: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()


class Runtimes:
    """Every runtime this machine's daemon has written down, and asking one what it has."""

    def _listed(self) -> Listed:
        with _local() as client:
            return client.runtimes.list()

    def kinds(self) -> list[str]:
        """Every backend an environment can be put on, as `-e` spells each, `local` first."""
        with _local() as client:
            return list(client.flows.backends().envs)

    def backends(self) -> list[Backend]:
        """Every env backend a runtime may be written down for, and its `Config`'s schema."""
        with _local() as client:
            return list(client.runtimes.backends())

    def all(self, backend: str = "") -> list[Runtime]:
        """Every runtime, or one backend's, by backend and then by name."""
        return sorted(
            (
                one
                for one in self._listed().runtimes
                if not backend or one.backend == backend
            ),
            key=lambda one: (one.backend, one.name),
        )

    def find(self, backend: str, name: str) -> Runtime | None:
        """The runtime of that backend under that name, or None."""
        return _found(self._listed(), backend, name)

    def new(
        self,
        backend: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
    ) -> Runtime:
        """One runtime, written nowhere.

        Args:
          backend: The env backend it is of, by id.
          name: What it is to be called.
          config: Its settings as its backend's `Config` reads them; one left out is as the
            `Config` defaults it.
          workdir: Where an environment naming it with no workdir works.
          fallback: The runtimes it falls back to, each `<backend>:<name>`.

        Raises:
          ValueError: For a backend no runtime may be written down for, or a field its
            `Config`'s schema has not got. A value is checked by the daemon, when it is
            saved or checked.
        """
        described = {one.id: one for one in self.backends()}
        if (one := described.get(backend)) is None:
            raise ValueError(
                f"{backend!r} is not a runtime backend: {', '.join(described)}"
            )
        given = dict(config or {})
        known: object = (one.schema or {}).get("properties")
        if isinstance(known, dict) and (
            unknown := sorted(
                set(given)
                - {str(key) for key in cast("dict[Any, Any]", known)}
                - {"name"}
            )
        ):
            raise ValueError(f"A {backend} runtime has no {', '.join(unknown)}.")
        return Runtime(backend, name, given, workdir, tuple(fallback))

    def add(self, runtime: Runtime) -> Runtime:
        """Has the daemon write a new runtime down.

        Raises:
          hmz.sdk.Refused: For a name taken, or a runtime that is not one.
        """
        return self._set(runtime, replace=False)

    def write(self, runtime: Runtime) -> Runtime:
        """Has the daemon write a runtime down, whole, over any of its name.

        Raises:
          hmz.sdk.Refused: For a runtime that is not one.
        """
        return self._set(runtime, replace=True)

    def _set(self, runtime: Runtime, *, replace: bool) -> Runtime:
        with _local() as client:
            listed = client.runtimes.set(
                runtime.backend,
                runtime.name,
                runtime.config,
                workdir=runtime.workdir,
                fallback=runtime.fallback,
                replace=replace,
            )
        found = _found(listed, runtime.backend, runtime.name)
        if found is None:
            raise Refused(
                f"The daemon lists no {runtime.backend} runtime called {runtime.name} "
                "after writing it."
            )
        return found

    def remove(self, backend: str, name: str) -> bool:
        """Has the daemon take a runtime away; whether there was one."""
        try:
            with _local() as client:
                client.runtimes.remove(backend, name)
        except Refused as why:
            if why.code == _MISSING:
                return False
            raise
        return True

    def discover(self, backend: str, source: str | None = None) -> list[Discovered]:
        """The runtimes a backend finds set up on the daemon's machine, as it would save them.

        Saving one is :meth:`add` of :meth:`new` with its name and config.

        Args:
          backend: The backend, by id.
          source: Where it is to look, as it reads it -- for ssh, an ssh config file on the
            daemon's machine -- or None for where it looks by default.

        Raises:
          OSError: If the backend cannot be found or started, or failed looking.
        """
        try:
            with _local() as client:
                return list(client.runtimes.discover(backend, source))
        except Refused as why:
            if why.code == _UNREACHABLE:
                raise OSError(str(why)) from why
            raise

    def check(self, runtime: Runtime, seconds: float = 30.0) -> Checked:
        """Has the daemon reach a runtime, by the route an epic takes, and say what it has.

        The runtime is checked as it is given, saved or not, with nobody to type a password.

        Args:
          runtime: The runtime.
          seconds: How long its answer is waited for.

        Returns:
          What it said; a runtime that does not answer, or is not one, is reported
          unreached, with why, rather than raised.

        Raises:
          OSError: If the daemon cannot be reached.
        """
        try:
            with _local() as client:
                said = client.runtimes.check(
                    runtime.backend,
                    runtime.name,
                    runtime.config,
                    workdir=runtime.workdir,
                    fallback=runtime.fallback,
                    wait=seconds,
                ).said
        except TimeoutError:
            return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
        except Refused as why:
            return Checked(reached=False, said=str(why))
        usable = said.get("usable")
        return Checked(
            reached=bool(said.get("reached")),
            said=str(said.get("said") or ""),
            home=str(said.get("home") or ""),
            cpus=float(said.get("cpus") or 0),
            memory=int(said.get("memory") or 0),
            gpus=tuple(said.get("gpus") or ()),
            usable=None if usable is None else tuple(usable),
            gpu_memory=int(said.get("gpu_memory") or 0),
            runtimes=tuple(said.get("runtimes") or ()),
            version=str(said.get("version") or ""),
            short=tuple(said.get("short") or ()),
            nodes=tuple(said.get("nodes") or ()),
        )


def _found(listed: Listed, backend: str, name: str) -> Runtime | None:
    return next(
        (one for one in listed.runtimes if (one.backend, one.name) == (backend, name)),
        None,
    )
