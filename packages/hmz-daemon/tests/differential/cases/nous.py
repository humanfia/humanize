"""`nous.*`: the nous book in `settings.toml`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side

HOST = "the Python host of the built-in drivers"

HAND = """\
# Written by hand.
language = "en"   # and kept

[nous."claude/opus:max"]
tries = 2
then = "codex/gpt"

[nous.cheap]
graph = ["claude/haiku", "kimi-code/k2"]

[nous.round]
graph = "round"

[[fallbacks]]
spec = "codex/gpt"
tries = 1
to = ["claude/haiku"]
"""


@case(drives=True, due=HOST)
def none(on: Side) -> None:
    on.start().call("nous.list")


@case(drives=True, due=f"{HOST}, and settings kept in their order")
def kept(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    client.call("nous.list")
    graph = {
        "start": "pick",
        "nodes": [
            {
                "id": "pick",
                "balance": "round-robin",
                "among": [{"nous": "claude/opus", "weight": 3}, "codex/gpt"],
                "spread": 1,
                "on": {"throttled": "last"},
                "next": "last",
            },
            {"id": "last", "use": "cheap"},
        ],
    }
    smart = {"name": "smart", "tries": 2, "policy": "linear", "timeout": 90}
    client.call("nous.check", **smart, graph=graph)
    client.call("nous.set", **smart, graph=graph, then=["cheap"])
    client.call("nous.clear", name="cheap")
    client.call("nous.rename", name="cheap", to="frugal")
    client.call("nous.clear", name="claude/opus:max")
    client.call("nous.clear", name="claude/opus:max")
    client.call("nous.list")


@case(drives=True, due=HOST)
def refused(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    for said in (
        {"name": "claude"},
        {"name": "a"},
        {"name": "a", "graph": "b"},
        {"name": "a", "graph": "a"},
        {"name": "cheap", "graph": "claude/haiku", "then": "cheap"},
        {"name": "claude/haiku", "graph": "codex/gpt"},
        {"name": "a", "graph": "codex/gpt", "tries": -1},
        {"name": "a", "graph": "codex/gpt", "policy": "never"},
        {"name": "a", "graph": "codex/gpt", "timeout": -1},
        {"name": "a", "graph": {"nodes": 1}},
        {"name": "a", "graph": {"start": "x", "nodes": {"y": {"use": "codex/gpt"}}}},
    ):
        client.call("nous.check", **said)
        client.call("nous.set", **said)
    client.call("nous.rename", name="nobody", to="a")
    client.call("nous.rename", name="cheap", to="codex")
    client.call("nous.clear", name="nobody")
