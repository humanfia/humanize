"""The flows a program of the SDK names, and the catalogue it may look them up in.

A flow is named by a path or an id, as `hmz run -f` takes it (hmz-run(1), GRAMMAR). What it
declares is asked of this machine's daemon, which reads its code where an epic of it would run;
a catalogue is asked for what it lists, which fetches nothing it lists. Each call is one session
with the daemon, opened for it and closed after: nothing is read from or written into
Humanize's own directories by this process, which is the daemon's to do.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from hmz.sdk._internal.model import Refused

if TYPE_CHECKING:
    import os

    from hmz.sdk.client import Client
    from hmz.sdk.families.flows import Declared

__all__ = ["Catalog", "CatalogFlow", "Flows", "LiveCall"]

#: The code of a flow_env where nothing is read before an epic of it has started.
_UNKNOWN = 409


def _session() -> Client:
    """One session with this machine's daemon, started where none runs: closed by its holder."""
    from hmz.sdk.client import Client

    return Client.local(kind="sdk")


def _whole(workspace: str | os.PathLike[str] | None) -> str:
    """A workspace as the daemon takes one: its whole path, the current directory for none."""
    from pathlib import Path

    return str(
        (Path.cwd() if workspace is None else Path(workspace)).expanduser().absolute()
    )


@dataclass(frozen=True, slots=True)
class LiveCall:
    """One flow call going in the daemon, as its running tree shows it.

    Attributes:
      ref: The flow's ref: its place, `:` and its entry.
      name: Its name in its module.
      depth: How many flows deep: 1 for the flow its epic was started with.
      since: When it started, on the daemon's monotonic clock.
      id: Its id in its epic's journal, or 0 for an epic that keeps none.
      parent: The call that made it, or None for the one its epic was started with.
      task: What it was called to do.
      resumable: Whether its flow says it can be picked up again.
    """

    ref: str
    name: str
    depth: int
    since: float
    id: int
    parent: LiveCall | None
    task: str
    resumable: bool


@dataclass(frozen=True, slots=True)
class CatalogFlow:
    """A flow a catalogue lists.

    Attributes:
      id: Its whole id, as `hmz run -f` takes it.
      description: The line the catalogue gives of it.
      versions: The tags of its repository, newest first.
    """

    id: str
    description: str
    versions: tuple[str, ...]


class Flows:
    """The flows of a workspace, asked of this machine's daemon.

    Args:
      workspace: The workspace a relative path is taken from, or None for the directory being
        run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    def declared(self, flow: str, flow_env: str | None = None) -> Declared:
        """What the flow declares now, and what the workspace last set it up with.

        The flow's code is read where an epic of it would run, on the machine of `flow_env`:
        an id is fetched there, and its code runs there as the user, outside the sandbox.

        Raises:
          Refused: 400, `flow` is no flow reference, or the flow will not load; 404, no
            package is where it says, or no entry of that name; 409, `flow_env` is one whose
            driver makes what it opens, where nothing is read before an epic starts.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            said = client.flows.get(
                flow, _whole(self._workspace), flow_env=flow_env, load=True
            )
        if said.unknown:
            raise Refused(
                f"What {flow} declares is told once an epic of it has started on that "
                "flow_env.",
                code=_UNKNOWN,
            )
        return said

    def resumes(self, flow: str, flow_env: str | None = None) -> bool:
        """Whether an epic of the flow can be picked up: `declared(flow, flow_env).resumable`.

        Raises:
          Refused: As `declared`.
          OSError: If the daemon cannot be reached.
        """
        return bool(self.declared(flow, flow_env).resumable)

    def running(self) -> tuple[LiveCall, ...]:
        """Every flow call in progress in the daemon, oldest first."""
        with _session() as client:
            hosts = client.hosts.running()
        made: list[LiveCall] = []
        for host in hosts:
            going = host.calls
            here: dict[int, LiveCall] = {}
            # Each made after the call that made it, which is fewer flows deep.
            for n in sorted(range(len(going)), key=lambda n: going[n].depth):
                one = going[n]
                here[n] = LiveCall(
                    ref=one.ref,
                    name=one.name,
                    depth=one.depth,
                    since=float(one.since),
                    id=one.id,
                    parent=None if one.parent is None else here.get(one.parent),
                    task=one.task,
                    resumable=one.resumable,
                )
            made.extend(here[n] for n in range(len(going)))
        return tuple(sorted(made, key=lambda one: one.since))


class Catalog:
    """The flows a catalogue lists, to look at (`catalog.list`): nothing it lists is fetched."""

    def __init__(self) -> None:
        pass

    def flows(self, catalog: str = "") -> list[CatalogFlow]:
        """Every flow the catalogue lists, in its order.

        Args:
          catalog: The id of the catalogue, or "" for the public one.

        Raises:
          Refused: 400, `catalog` is no id; 404, it cannot be fetched or holds no catalogue.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            listed = client.catalog.list(catalog or None)
        return [
            CatalogFlow(one.id, one.description, one.versions) for one in listed.flows
        ]
