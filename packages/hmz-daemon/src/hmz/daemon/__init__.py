"""This machine's daemon: one process per machine and user, holding the runs of every workspace.

Each workspace's runs are held by hosts of their own -- :class:`hmz.runtime.Host`, the runs
and who is outside them, in a process standing in the workspace -- the way `screen` holds a
shell: a process of its own, in a session of its own, that a terminal closing cannot reach. A
workspace has its own host, which runs its flows one at a time, and a host per chat and per
`hmz run` beside it, each named by its slot (see :func:`hmz.where.slot`). Every client speaks
JSON-RPC to the daemon over a session of its own (:mod:`hmz.daemon.routing`), and the daemon
speaks for it to the host.

A client's end of all this is not here but below, in :mod:`hmz.reach.local` and
:mod:`hmz.reach.link`, which reach the daemon only by its socket. What the runs *are* is the
runtime's, and it is reached from here: :class:`Hmz` and :class:`Host` are handed through from
:mod:`hmz.runtime` under this name, and :func:`linked` makes the same
:class:`hmz.reach.link.Link` a client holds over runs held in the process that asked, so that a
frontend is written once whichever way it reaches them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from hmz.daemon._internal.reach.link import Link
    from hmz.runtime import Hmz, Host

__all__ = ["Hmz", "Host", "linked"]


def __getattr__(name: str) -> object:
    """Hands through the runtime this holds runs in, out of the layer it is written in.

    Fetched when it is named rather than imported at the top: a line that only asks which runs
    are being held must not pay for the flows, the drivers and the traces.

    Args:
      name: What was asked for.

    Returns:
      The same object :mod:`hmz.runtime` holds.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    if name not in ("Hmz", "Host"):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import hmz.runtime

    return getattr(hmz.runtime, name)


def linked(
    host: Host, name: str = "", kind: str = "tui", *, replay: bool = True
) -> Link:
    """A frontend of runs held in this process.

    Args:
      host: The runs.
      name: What the frontend is called, or "" for whoever is at this end.
      kind: What it is: `tui`, `cli` or `sdk`.
      replay: Whether to be told the run so far, or only what happens from here.

    Returns:
      The link, attached.
    """
    from hmz.daemon._internal.reach.link import Link

    held: list[str] = []

    def asks(said: dict[str, Any], seconds: float | None) -> dict[str, Any]:
        del seconds  # answered on this thread, however long it takes
        return host.asked(held[0], said)

    link = Link(asks, lambda: host.detach(held[0]))
    link.client = host.attach(name, kind, link.told, replay=replay)
    held.append(link.client)
    return link
