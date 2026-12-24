"""The runtimes environments are made on (`runtimes.*`)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from . import Family
from .machines import Checked, Discovered, Driver, Listed, MachineRecord, machine_of

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = ["Checked", "Discovered", "Driver", "Listed", "Runtime", "Runtimes"]

Runtime = MachineRecord
runtime_of = machine_of


def _listed(said: Mapping[str, Any]) -> Listed:
    items = said["runtimes"] if "runtimes" in said else said.get("machines", ())
    return Listed(dict(said["local"]), tuple(runtime_of(one) for one in items))


class Runtimes(Family):
    """The runtimes environments are made on."""

    METHODS: ClassVar = (
        "runtimes.list",
        "runtimes.drivers",
        "runtimes.set",
        "runtimes.remove",
        "runtimes.check",
        "runtimes.discover",
    )

    def list(self) -> Listed:
        """Every runtime, and the daemon's own machine."""
        return _listed(self._call("runtimes.list"))

    def drivers(self, workspace: str | None = None) -> tuple[Driver, ...]:
        """Every env driver a runtime may be written down for, and its `Config`'s schema.

        Args:
          workspace: The workspace whose own drivers are found beside the machine's, as a
            whole path on the daemon's machine, or None for the machine's alone.
        """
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
            for one in self._call("runtimes.drivers", workspace=workspace)[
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
        replace: bool = False,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Listed:
        """Writes a runtime down.

        Args:
          driver: The env driver it is of, by id.
          name: What it is called.
          config: Its settings as its driver's `Config` reads them; one left out is as the
            `Config` defaults it.
          workdir: Where an environment naming it with no workdir works.
          fallback: The runtimes it falls back to, each `<driver>:<name>`.
          replace: Whether it takes the place of the runtime of that driver and name.
          workspace: The workspace whose own drivers are found beside the machine's.
          idem: The key this is done once under.

        Returns:
          Every runtime afterwards.

        Raises:
          hmz.sdk.Refused: If it is not a runtime -- 400, saying why in its `Config`'s words
            -- or one is called that already and it is not to replace it (409).
        """
        return _listed(
            self._call(
                "runtimes.set",
                driver=driver,
                name=name,
                config=dict(config or {}),
                workdir=workdir or None,
                fallback=list(fallback) or None,
                replace=replace or None,
                workspace=workspace,
                idem=idem,
            )
        )

    def remove(self, driver: str, name: str, *, idem: str | None = None) -> Listed:
        """Removes a runtime.

        Returns:
          Every runtime afterwards.

        Raises:
          hmz.sdk.Refused: If there is no such runtime.
        """
        return _listed(
            self._call("runtimes.remove", driver=driver, name=name, idem=idem)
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
        """Reaches a runtime and says what it has.

        Args:
          driver: What it is.
          name: What it is called.
          config: A runtime not written down, as `set` takes one, to be checked as it is and
            written nowhere; None for the one written down under that name.
          workdir: Its workdir, beside `config`.
          fallback: Its fallback list, beside `config`.
          workspace: The workspace whose own drivers are found beside the machine's.
          wait: How many seconds an answer is waited for, None for as long as it takes.

        Raises:
          hmz.sdk.Refused: If there is no such runtime, or `config` is not one.
          TimeoutError: If no answer came within `wait`.
        """
        said = self._call(
            "runtimes.check",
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
        """The runtimes a driver finds set up on the daemon's machine.

        Args:
          driver: The driver, by id.
          source: Where it is to look, as it reads it -- for ssh, an ssh config file on the
            daemon's machine -- or None for where it looks by default.
          workspace: The workspace whose own drivers are found beside the machine's.

        Raises:
          hmz.sdk.Refused: If the driver cannot be found or started, or failed looking (503).
        """
        return tuple(
            Discovered(str(one["name"]), dict(one["config"]), bool(one["saved"]))
            for one in self._call(
                "runtimes.discover",
                driver=driver,
                source=source or None,
                workspace=workspace,
            )["found"]
        )
