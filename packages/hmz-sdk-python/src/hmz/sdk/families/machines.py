"""The execution machines environments are made on (`machines.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "Checked",
    "Discovered",
    "Driver",
    "Listed",
    "MachineDriver",
    "MachineRecord",
    "Machines",
    "machine_of",
]


@dataclass(frozen=True)
class MachineRecord:
    """One saved machine a daemon has written down: the same record whatever its driver."""

    driver: str
    """The env driver it is of, by id: `ssh`, `docker`, or any driver found as a package."""
    name: str
    """What it is called, which with its driver is what an environment names."""
    config: dict[str, Any]
    """Its settings as its driver's `Config` reads them, but its name: what `set` takes back."""
    workdir: str = ""
    """Where an environment naming it with no workdir works, or ""."""
    fallback: tuple[str, ...] = ()
    """The machines it falls back to, in order, each `<driver>:<name>`."""
    auto: bool = False
    """Whether the scheduler may automatically select this machine."""

    @property
    def made(self) -> str:
        """How it came to be written down, where its config says: `typed` or `imported`."""
        said = self.config.get("made")
        return said if isinstance(said, str) else ""


@dataclass(frozen=True)
class Listed:
    """Every saved machine of a daemon, and its own machine."""

    local: dict[str, Any]
    """The daemon's own machine: `host`, `system`, `machine`, `cpus` and `memory` in bytes."""
    machines: tuple[MachineRecord, ...]
    """The machines written down, in the daemon's order."""

    @property
    def runtimes(self) -> tuple[MachineRecord, ...]:
        """Backward-compatible alias for `machines`."""
        return self.machines


@dataclass(frozen=True)
class Driver:
    """One env driver a machine may be written down for, and what one of it is made of."""

    id: str
    """What `-e` names it by."""
    name: str
    """What it is shown as."""
    description: str
    """One line about it."""
    source: str
    """Where it was found: `builtin`, `user` or `flowverse`."""
    schema: dict[str, Any] | None
    """The JSON Schema of its `Config`, or None where its host could not say."""
    discovers: bool
    """Whether `discover` finds machines of it."""
    said: dict[str, Any]
    """Everything the daemon answered of it, the above included."""


MachineDriver = Driver


@dataclass(frozen=True)
class Discovered:
    """One machine a driver found set up on the daemon's machine, as it says to save it."""

    name: str
    """What it would be saved as."""
    config: dict[str, Any]
    """Its settings, as `set` takes a config."""
    saved: bool
    """Whether a machine of that driver is saved under that name already."""


@dataclass(frozen=True)
class Checked:
    """What a machine said when it was reached and asked what it has."""

    reached: bool
    """Whether it answered at all."""
    why: str
    """What its check said: why it is not usable, or what it found."""
    cpus: float
    """How many CPUs it has."""
    memory: int
    """How many bytes of memory."""
    gpus: tuple[str, ...]
    """Its GPUs, by device id."""
    short: tuple[str, ...]
    """What it was written down as handing out and has not got."""
    said: dict[str, Any]
    """Everything the daemon answered, the above included."""


def machine_of(said: Mapping[str, Any]) -> MachineRecord:
    """One machine record as the daemon answers it."""
    return MachineRecord(
        str(said["driver"]),
        str(said["name"]),
        dict(said.get("config") or {}),
        str(said.get("workdir") or ""),
        tuple(str(one) for one in said.get("fallback") or ()),
        bool(said.get("auto", False)),
    )


def _listed(said: Mapping[str, Any]) -> Listed:
    items = said["machines"] if "machines" in said else said.get("runtimes", ())
    return Listed(dict(said["local"]), tuple(machine_of(one) for one in items))


class Machines(Family):
    """The saved execution machines environments are made on (`machines.*`)."""

    METHODS: ClassVar = (
        "machines.list",
        "machines.drivers",
        "machines.set",
        "machines.remove",
        "machines.check",
        "machines.discover",
    )

    def list(self) -> Listed:
        """Every saved machine, and the daemon's own machine."""
        return _listed(self._call("machines.list"))

    def drivers(self, workspace: str | None = None) -> tuple[Driver, ...]:
        """Every env driver a machine may be written down for, and its `Config`'s schema."""
        return tuple(
            Driver(
                str(one["id"]),
                str(one["name"]),
                str(one["description"]),
                str(one["source"]),
                dict(one["schema"]) if isinstance(one.get("schema"), dict) else None,
                bool(one["discovers"]),
                dict(one),
            )
            for one in self._call("machines.drivers", workspace=workspace)[
                "env_drivers"
            ]
        )

    def set(
        self,
        driver: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        auto: bool | None = None,
        replace: bool = False,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Listed:
        """Writes a machine down (`machines.set`)."""
        return _listed(
            self._call(
                "machines.set",
                driver=driver,
                name=name,
                config=dict(config or {}),
                workdir=workdir or None,
                fallback=list(fallback) or None,
                auto=auto,
                replace=replace or None,
                workspace=workspace,
                idem=idem,
            )
        )

    def remove(self, driver: str, name: str, *, idem: str | None = None) -> Listed:
        """Removes a machine (`machines.remove`)."""
        return _listed(
            self._call("machines.remove", driver=driver, name=name, idem=idem)
        )

    def check(
        self,
        driver: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        workspace: str | None = None,
        wait: float | None = None,
    ) -> Checked:
        """Reaches a machine and says what it has (`machines.check`)."""
        said = self._call(
            "machines.check",
            driver=driver,
            name=name,
            config=None if config is None else dict(config),
            workdir=(workdir or None) if config is not None else None,
            fallback=(list(fallback) or None) if config is not None else None,
            workspace=workspace,
            wait=wait,
        )
        return Checked(
            bool(said["reached"]),
            str(said["said"] or ""),
            float(said["cpus"] or 0),
            int(said["memory"] or 0),
            tuple(said["gpus"] or ()),
            tuple(said["short"] or ()),
            dict(said),
        )

    def discover(
        self, driver: str, source: str | None = None, workspace: str | None = None
    ) -> tuple[Discovered, ...]:
        """The machines a driver finds set up on the daemon's machine (`machines.discover`)."""
        return tuple(
            Discovered(str(one["name"]), dict(one["config"]), bool(one["saved"]))
            for one in self._call(
                "machines.discover",
                driver=driver,
                source=source or None,
                workspace=workspace,
            )["found"]
        )
