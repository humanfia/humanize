"""`settings.*`, `workspaces.*` and `machines.*`: what is kept in `settings.toml`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side

HAND = """\
# Written by hand.
language = "en"   # and kept

[machines.ssh.lab]
host = "lab.example"
"""


@case(due="settings.get")
def read(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    client.call("settings.get")


@case(drives=True, due="machines.* over the env drivers' own Config")
def machines(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    client.call("machines.list")
    client.call(
        "machines.set", driver="ssh", name="two", config={"host": "two.example"}
    )
    client.call("machines.set", driver="ssh", name="two", config={"host": "x"})
    client.call("machines.set", driver="none", name="x", config={})
    client.call("machines.remove", driver="ssh", name="missing")
    client.call("machines.remove", driver="ssh", name="lab")
    client.call("machines.list")
