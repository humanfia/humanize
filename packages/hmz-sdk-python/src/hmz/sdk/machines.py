"""The execution machines environments are put on, asked of this machine's daemon (`machines.*`)."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.sdk._internal.model import Refused

from .families.machines import (
    Discovered,
    Driver,
    Listed,
    MachineDriver,
    MachineRecord,
)
from .families.machines import Machines as MachinesFamily

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from .client import Client

__all__ = ["Checked", "MachineDriver", "MachineRecord", "Machines"]

#: The code a daemon says a machine it has not got with.
_MISSING = 404

#: The code a daemon says a driver that could not look with.
_UNREACHABLE = 503


def _local() -> Client:
    """A session with this machine's daemon, started where none runs."""
    from .client import Client

    return Client.local(kind="sdk")


@contextmanager
def _session() -> Generator[Any]:
    """Yields a daemon client or raw RPC session for one call."""
    with _local() as client:
        yield client


def _family(client: Any) -> Any:
    """Returns the `Machines` RPC family for a `Client` or a raw RPC session."""
    if hasattr(client, "machines"):
        return client.machines
    return MachinesFamily(client)


@dataclass(frozen=True, slots=True)
class Checked:
    """What a machine said when the daemon reached it and asked what it has."""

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


class Machines:
    """Every saved execution machine this machine's daemon has written down (`machines.*`)."""

    def _listed(self) -> Listed:
        with _session() as client:
            return _family(client).list()

    def kinds(self) -> list[str]:
        """Every driver an environment can be put on, as `-e` spells each, `local` first."""
        with _session() as client:
            return list(client.flows.backends().envs)

    def drivers(self) -> list[Driver]:
        """Every env driver a machine may be written down for, and its `Config`'s schema."""
        with _session() as client:
            return list(_family(client).drivers())

    def list(self, driver: str = "") -> list[MachineRecord]:
        """Every saved machine, or one driver's, by driver and then by name."""
        return sorted(
            (
                one
                for one in self._listed().machines
                if not driver or one.driver == driver
            ),
            key=lambda one: (one.driver, one.name),
        )

    def all(self, driver: str = "") -> list[MachineRecord]:
        """Alias of `list(driver)`."""
        return self.list(driver)

    def find(self, driver: str, name: str) -> MachineRecord | None:
        """The machine of that driver under that name, or None."""
        return _found(self._listed(), driver, name)

    def new(
        self,
        driver: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        auto: bool = False,
    ) -> MachineRecord:
        """Build a machine record without saving it."""
        described = {one.id: one for one in self.drivers()}
        if (one := described.get(driver)) is None:
            raise ValueError(
                f"{driver!r} is not a runtime driver: {', '.join(described)}"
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
            raise ValueError(f"A {driver} runtime has no {', '.join(unknown)}.")
        return MachineRecord(driver, name, given, workdir, tuple(fallback), bool(auto))

    def set(self, machine: MachineRecord, *, replace: bool = True) -> MachineRecord:
        """Have the daemon save the machine (`machines.set`); return it as saved."""
        with _session() as client:
            listed = _family(client).set(
                machine.driver,
                machine.name,
                machine.config,
                workdir=machine.workdir,
                fallback=machine.fallback,
                auto=machine.auto or None,
                replace=replace,
            )
        found = _found(listed, machine.driver, machine.name)
        if found is None:
            raise Refused(
                f"The daemon lists no {machine.driver} machine called {machine.name} "
                "after writing it."
            )
        return found

    def add(self, machine: MachineRecord) -> MachineRecord:
        """Have the daemon save a new machine (`replace=False`); return it as saved."""
        return self.set(machine, replace=False)

    def write(self, machine: MachineRecord) -> MachineRecord:
        """Have the daemon save the machine, replacing any of its name; return it as saved."""
        return self.set(machine, replace=True)

    def remove(self, driver: str, name: str) -> bool:
        """Have the daemon delete the machine; return whether it existed."""
        try:
            with _session() as client:
                _family(client).remove(driver, name)
        except Refused as why:
            if why.code == _MISSING:
                return False
            raise
        return True

    def discover(self, driver: str, source: str | None = None) -> list[Discovered]:
        """The machines a driver finds set up on the daemon's machine, as it would save them."""
        try:
            with _session() as client:
                return list(_family(client).discover(driver, source))
        except Refused as why:
            if why.code == _UNREACHABLE:
                raise OSError(str(why)) from why
            raise

    def check(self, machine: MachineRecord, seconds: float = 30.0) -> Checked:
        """Have the daemon reach a machine and say what it has."""
        try:
            with _session() as client:
                said = (
                    _family(client)
                    .check(
                        machine.driver,
                        machine.name,
                        machine.config,
                        workdir=machine.workdir,
                        fallback=machine.fallback,
                        wait=seconds,
                    )
                    .said
                )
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


def _found(listed: Listed, driver: str, name: str) -> MachineRecord | None:
    return next(
        (one for one in listed.machines if (one.driver, one.name) == (driver, name)),
        None,
    )
