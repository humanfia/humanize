"""The runtimes environments are put on, asked of this machine's daemon, as the SDK asks.

:class:`Runtimes` is what `Hmz().runtimes` is: every member a call of `runtimes.*` or
`flows.backends`, or what can be worked out from what they answered. The ssh configuration
read, the hosts reached and the docker daemons, swarms, Apple containers and Slurm clusters
asked are the daemon's machine's, by the daemon, never the calling process's own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hmz.model import Refused

from .families.runtimes import Runtime

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .client import Client
    from .families.runtimes import Host, Listed

__all__ = ["Checked", "Runtimes"]

#: The code a daemon says a runtime it has not got with.
_MISSING = 404

#: The code a daemon says an ssh configuration it cannot read with.
_UNREADABLE = 503

#: How a runtime is said to have come to be written down when it is typed in.
_TYPED = "typed"


def _local() -> Client:
    """A session with this machine's daemon, started where none runs."""
    from .client import Client

    return Client.local(kind="sdk")


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when the daemon reached it and asked what it has.

    Attributes:
      reached: Whether it answered at all.
      said: Why it did not, in its own words, or "" where it did.
      home: Where the login's home is, for an ssh host.
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id.
      usable: Those of `gpus` that answer, where that could be asked; else None.
      gpu_memory: The bytes the smallest of those GPUs has, or 0.
      runtimes: The OCI runtimes a docker daemon offers, its default first.
      version: The version of what answered: a docker daemon, Apple's container system, Slurm.
      short: What it was written down as handing out and has not got.
      nodes: A swarm's or a Slurm partition's nodes that may be given work.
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

    def new(self, backend: str, name: str, **fields: Any) -> Runtime:
        """One runtime, written nowhere: each field not given as the backend's blank holds it.

        Args:
          backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
          name: What it is to be called.
          **fields: The rest of it, by field, as `Runtime.fields` holds them.

        Raises:
          ValueError: For a backend the daemon has no runtimes of, or a field that backend has
            not got. A value is checked by the daemon, when it is saved or checked.
        """
        blanks = self._listed().blanks
        if (blank := blanks.get(backend)) is None:
            raise ValueError(
                f"{backend!r} is not a runtime backend: {', '.join(blanks)}"
            )
        if unknown := sorted(set(fields) - set(blank)):
            raise ValueError(f"A {backend} runtime has no {', '.join(unknown)}.")
        return Runtime(backend, name, _TYPED, {**blank, **fields})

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
                runtime.backend, runtime.name, runtime.fields, replace=replace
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

    def hosts(self) -> list[Host]:
        """Every `Host` of the daemon machine's ssh configuration, as `ssh -G` resolves it.

        Raises:
          OSError: If the daemon cannot read the ssh configuration.
        """
        try:
            with _local() as client:
                return list(client.runtimes.hosts())
        except Refused as why:
            if why.code == _UNREADABLE:
                raise OSError(str(why)) from why
            raise

    def import_ssh(
        self, names: Iterable[str] | None = None, *, update: bool = False
    ) -> list[Runtime]:
        """Has the daemon save an ssh runtime per `Host` of its ssh configuration.

        Args:
          names: The hosts, by their `Host`, or None for every one.
          update: Whether one saved already is written again as the host stands now; else it
            is kept.

        Returns:
          The ssh runtimes of those hosts, in the order they were named.

        Raises:
          hmz.sdk.Refused: For a host the configuration has not got.
          OSError: If the daemon cannot read the ssh configuration.
        """
        # Read first, so that a configuration the daemon cannot read is said as such however
        # the hosts were named, rather than as the import's failure.
        there = [one.alias for one in self.hosts()]
        wanted = there if names is None else list(names)
        if not wanted:
            return []
        with _local() as client:
            listed = client.runtimes.import_(wanted, update=update)
        return [
            found for one in wanted if (found := _found(listed, "ssh", one)) is not None
        ]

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
                    runtime.backend, runtime.name, runtime.fields, wait=seconds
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
