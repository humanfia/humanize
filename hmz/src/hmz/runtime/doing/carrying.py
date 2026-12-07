"""What a batch apply carries from this machine's daemon to others: its settings, as calls.

The pages it may carry are :data:`hmz.reach.daemons.CARRIED`; this writes what each of them
holds here as the RPC calls that set it there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.model.verses import plain

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["carried"]


def _named_first(every: Sequence[Any]) -> list[Any]:
    """Every nous, each after the virtual nous its graph and its `then` name."""
    held = {one.name: one for one in every}
    done: list[Any] = []
    seen: set[str] = set()

    def names(graph: Any) -> list[str]:
        nodes = graph.nodes if graph is not None else ()
        return [
            name for node in nodes for name in (node.use, *(n for n, _ in node.among))
        ]

    def visit(one: Any) -> None:
        if one.name in seen:
            return
        seen.add(one.name)
        for name in [*names(one.graph), *names(one.then)]:
            if name in held:
                visit(held[name])
        done.append(one)

    for one in every:
        visit(one)
    return done


def carried(hmz: Any, pages: Sequence[str]) -> list[tuple[str, dict[str, Any]]]:
    """The RPC calls that write one daemon's settings to another, of the pages asked for.

    A backup target's URL goes with nothing signed into it, so that a target that signs in is
    refused there rather than its secret carried.

    Args:
      hmz: The daemon's own Humanize, whose settings are carried.
      pages: Which of :data:`hmz.reach.daemons.CARRIED`.

    Returns:
      Each method and its parameters, in the order they are called.
    """
    settings = hmz.settings
    sent: list[tuple[str, dict[str, Any]]] = []
    if "general" in pages:
        general: dict[str, Any] = {"details": settings.details}
        if settings.enable_sentry is not None:
            general["reports"] = settings.enable_sentry
        sent.append(("settings.set", general))
    if "nous" in pages:
        book = hmz.nous
        sent += [
            (
                "nous.set",
                {
                    "name": one.name,
                    "tries": one.tries,
                    "policy": one.policy,
                    "timeout": one.timeout,
                    "graph": book.shown(one.graph),
                    "then": book.shown(one.then),
                },
            )
            # Each nous after every virtual one its graphs name, so that each write names
            # only nous the daemon already has.
            for one in _named_first(book.all())
        ]
    if "runtimes" in pages:
        for one in hmz.runtimes.all():
            fields = dict(one.held())
            backend, name = fields.pop("backend"), fields.pop("name")
            fields.pop("made", None)
            sent.append(
                (
                    "runtimes.set",
                    {
                        "backend": backend,
                        "name": name,
                        "fields": fields,
                        "replace": True,
                    },
                )
            )
    if "backup" in pages:
        targets = [
            {
                "name": one.name,
                "url": plain(one.url),
                "branch": one.branch,
                "policies": list(one.policies),
                "every": one.every,
            }
            for one in hmz.backups.targets()
        ]
        sent.append(
            (
                "settings.set",
                {
                    "backup": {
                        "targets": targets,
                        "defaults": list(hmz.backups.defaults()),
                    }
                },
            )
        )
    return sent
