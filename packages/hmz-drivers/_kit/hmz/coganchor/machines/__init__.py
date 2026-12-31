"""Where an agent's turns land: a machine that is already up, or one started for it.

And the workspace on it, as the flow's own code reaches it: an agent under an anchor is
answered for without being told, and the flow driving it is this process, so what it wants of
that machine it asks for.

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor.machines.anchored import Anchored, AnchoredConfig
    from hmz.coganchor.machines.apple_container import (
        AppleContainer,
        AppleContainerConfig,
    )
    from hmz.coganchor.machines.base import MachineBase, MachineConfig
    from hmz.coganchor.machines.docker import (
        Allocation,
        Docker,
        DockerConfig,
        allocations,
        gpus_listed,
        gpus_usable,
        info,
    )
    from hmz.coganchor.machines.mapped import Mapped, Ran
    from hmz.coganchor.machines.slurm import Slurm, SlurmConfig
    from hmz.coganchor.machines.swarm import Swarm, SwarmConfig

__all__ = [
    "Allocation",
    "Anchored",
    "AnchoredConfig",
    "AppleContainer",
    "AppleContainerConfig",
    "Docker",
    "DockerConfig",
    "MachineBase",
    "MachineConfig",
    "Mapped",
    "Ran",
    "Slurm",
    "SlurmConfig",
    "Swarm",
    "SwarmConfig",
    "allocations",
    "gpus_listed",
    "gpus_usable",
    "info",
]

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "Allocation": "hmz.coganchor.machines.docker",
    "Anchored": "hmz.coganchor.machines.anchored",
    "AnchoredConfig": "hmz.coganchor.machines.anchored",
    "AppleContainer": "hmz.coganchor.machines.apple_container",
    "AppleContainerConfig": "hmz.coganchor.machines.apple_container",
    "Docker": "hmz.coganchor.machines.docker",
    "DockerConfig": "hmz.coganchor.machines.docker",
    "MachineBase": "hmz.coganchor.machines.base",
    "MachineConfig": "hmz.coganchor.machines.base",
    "Mapped": "hmz.coganchor.machines.mapped",
    "Ran": "hmz.coganchor.machines.mapped",
    "Slurm": "hmz.coganchor.machines.slurm",
    "SlurmConfig": "hmz.coganchor.machines.slurm",
    "Swarm": "hmz.coganchor.machines.swarm",
    "SwarmConfig": "hmz.coganchor.machines.swarm",
    "allocations": "hmz.coganchor.machines.docker",
    "gpus_listed": "hmz.coganchor.machines.docker",
    "gpus_usable": "hmz.coganchor.machines.docker",
    "info": "hmz.coganchor.machines.docker",
}


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the module it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module. It is also
        what sends Python looking for a module of that name beside this one.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), name)
