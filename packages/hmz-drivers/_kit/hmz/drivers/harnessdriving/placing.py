"""Where a session works, as its placement says, and where that has its CLI run."""

from __future__ import annotations

import dataclasses
import os
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from .faults import invalid, session_error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.machines import AnchoredConfig, MachineConfig

    from . import params

__all__ = ["Placement", "apart", "native", "placed", "runs_at", "spelled", "unmirrored"]


@dataclasses.dataclass(frozen=True, slots=True)
class Runtime:
    """Where the harness of a session was asked to run.

    Attributes:
      kind: `auto`, or `env` for on a machine that was named.
      on: That machine, or None for the one the work is on.
      env_vars: What is set in the CLI's environment, None unsetting.
    """

    kind: str = "auto"
    on: Placement | None = None
    env_vars: Mapping[str, str | None] = dataclasses.field(
        default_factory=dict[str, "str | None"]
    )


@dataclasses.dataclass(frozen=True, slots=True)
class Placement:
    """Where a session works.

    Attributes:
      driver: The env driver.
      provider: Which of its machines, "" for this one.
      workdir: The directory there.
      machine: What reaches that machine, or None for this one.
      harness: Where the harness was asked to run.
      unfenced: Whether the machine is said to be unable to fence, None for nothing said.
      machine_id: With `uid`, which machine it is whatever the way there.
      uid: Who the work there is done as.
    """

    driver: str
    provider: str
    workdir: PurePosixPath
    machine: AnchoredConfig | None = None
    harness: Runtime = dataclasses.field(default_factory=Runtime)
    unfenced: bool | None = None
    machine_id: str | None = None
    uid: int | None = None

    @property
    def where(self) -> str:
        """The machine, as `-e` spells it."""
        return spelled(self.driver, self.provider)

    def same(self, other: Placement) -> bool:
        """Whether another placement is on the same machine."""
        return self._key() == other._key()

    def _key(self) -> tuple[Any, ...] | None:
        if self.machine_id is not None and self.uid is not None:
            return "id", self.machine_id, self.uid
        if self.machine is None:
            return None
        return self.driver, self.provider, self.machine.anchor.target

    def opened_at(self) -> str | None:
        """The directory a conversation there is opened at, as coganchor takes it.

        Raises:
          Fault: SessionError, where it is on this machine and is no directory.
        """
        workdir = str(self.workdir)
        if self.machine is not None:
            # One under the login's home is the anchor's own workspace, which is where a
            # conversation opened at no directory works.
            return workdir if self.workdir.is_absolute() else None
        where = os.path.expanduser(workdir)  # noqa: PTH111 -- a string path, as coganchor takes
        if not os.path.isdir(where):  # noqa: PTH112
            raise session_error(f"{where} is not a directory to open a session in")
        return where


def placed(said: params.Placement) -> Placement:
    """A placement as it was sent.

    Raises:
      Fault: InvalidParams, for an anchor coganchor takes nothing of.
    """
    from hmz.coganchor import AnchorConfig
    from hmz.coganchor.machines import AnchoredConfig

    machine = None
    if (to := said.anchor) is not None:
        try:
            anchor = AnchorConfig(
                target=to.target,
                workspace=to.workspace,
                remote_path=to.remote_path,
                shadow=to.shadow,
                target_paths=tuple(to.target_paths),
            )
        except ValueError as why:
            raise invalid(f"placement.anchor: {why}") from why
        machine = AnchoredConfig(anchor=anchor)
    asked = said.harness
    return Placement(
        driver=said.driver,
        provider=said.provider,
        workdir=PurePosixPath(said.workdir),
        machine=machine,
        harness=Runtime()
        if asked is None
        else Runtime(
            asked.kind,
            None if asked.on is None else placed(asked.on),
            dict(asked.env_vars),
        ),
        unfenced=said.unfenced,
        machine_id=said.machine_id,
        uid=said.uid,
    )


def spelled(driver: str, provider: str) -> str:
    """A machine as `-e` spells it, which turns on what is saved here."""
    from hmz.coganchor.machines.store import respelled
    from hmz.drivers._internal.model.kinds import where

    return respelled(where(driver, provider))


def runs_at(machine: MachineConfig | None) -> tuple[bool, str]:
    """Where a CLI whose turns land on a machine runs: natively there, and the harness's target.

    For anything but a machine an anchor reaches, the CLI here: `(False, "")`.
    """
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig):
        return False, ""
    return machine.anchor.native, machine.anchor.harness


def unmirrored(machine: MachineConfig | None) -> MachineConfig | None:
    """A machine without where the work on it is mirrored here."""
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig):
        return machine
    anchor = dataclasses.replace(machine.anchor, shadow=None)
    return dataclasses.replace(machine, anchor=anchor)


def native(machine: AnchoredConfig) -> AnchoredConfig:
    """The machine an anchor reaches, with the CLI there driven natively: no mirror here."""
    anchor = dataclasses.replace(machine.anchor, native=True, shadow=None)
    return dataclasses.replace(machine, anchor=anchor)


def apart(machine: MachineConfig | None) -> bool:
    """Whether a CLI whose turns land on a machine runs here in a mirror apart from the work.

    A mirror kept at a path of its own rather than at the work's own path. A CLI there finds a
    conversation by the mirror's path, which a later run's environment names anew.
    """
    from hmz.coganchor.agents.base import afar
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig) or afar(machine):
        return False
    anchor = machine.anchor
    if anchor.shadow is None:
        return False
    workspace = os.path.abspath(anchor.workspace or os.getcwd())  # noqa: PTH100, PTH109
    return os.path.abspath(anchor.shadow) != workspace  # noqa: PTH100
