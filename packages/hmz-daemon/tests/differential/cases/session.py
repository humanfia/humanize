"""`session.*`: what a session is refused, and how."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side


@case()
def refusals(on: Side) -> None:
    on.start()
    rough = on.session("rough", hello=False)
    rough.raw("no json")
    rough.raw("[]")
    rough.raw('{"jsonrpc": "2.0", "id": 1, "method": "hosts.list", "params": {}}')
    rough.call("session.hello", protocol="1.0.0", client={"name": "x", "kind": "cli"})
    client = on.session()
    client.call("no.such.method")
    client.call("hosts.list", unexpected=1)
    client.call("hosts.open")
    client.call("epic.status", sub="none")
    client.call("hosts.list")


@case(due="the messages and answers of secrets.*")
def secrets(on: Side) -> None:
    client = on.start()
    client.call("secrets.list")
    client.call("secrets.generate", name="Bad Name")
    client.call("secrets.generate", name="local")
    client.call("secrets.generate", name="phone", idem="once-1")
    client.call("secrets.generate", name="phone", idem="once-1")
    client.call("secrets.generate", name="phone")
    client.call("secrets.revoke", name="other")
    client.call("secrets.rotate", name="phone")
    client.call("secrets.list")
    client.call("secrets.revoke", name="phone", idem="once-1")
    client.call("secrets.revoke", name="phone")
    client.call("secrets.list")
