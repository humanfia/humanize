"""`session.*`: what a session is refused, and how."""

from __future__ import annotations

import json

from sides import Session, Side

from . import case

#: Secrets as a hand may have left them: two that admit, and entries that are none.
SECRETS = {
    "tablet": {
        "secret": "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567",
        "created": "2026-01-02T03:04:05Z",
        "used": "2026-01-02T03:04:05Z",
    },
    "Upper": {"secret": "of no name", "created": "2026-01-02T03:04:05Z", "used": None},
    "odd": {
        "secret": "zzzz-efgh-ijkl-mnop-qrst-uvwx-yz23-4567",
        "created": "2026-02-30T03:04:05Z",
        "used": None,
        "more": [1, 2.5, "text"],
    },
    "none": None,
    "phone": {
        "secret": "bbbb-efgh-ijkl-mnop-qrst-uvwx-yz23-4567",
        "created": "2026-01-02T03:04:05Z",
        "used": None,
    },
}


def untrusted(on: Side, device: str) -> Session:
    """A client an untrusted connector carries, as the device of a secret."""
    at = on.runtime / "hmz/ingress.sock"
    said = json.dumps({"trusted": False, "device": device}, separators=(",", ":"))
    return Session(at, device, on.kept, said)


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


@case()
def hello(on: Side) -> None:
    on.start()
    for number, version in enumerate(("4.0.0", "4.16.9", "3.99.0", "four", "4.16", "")):
        one = on.session(f"v{number}", hello=False)
        one.call("session.hello", protocol=version, client={"name": "x", "kind": "cli"})
    odd = on.session("odd", hello=False)
    odd.call("session.hello", protocol="4.16.0")
    odd.call("session.hello", protocol="4.16.0", client="x")
    odd.call("session.hello", protocol="4.16.0", client={"name": 1, "kind": "cli"})
    # Refused by the method itself, that was its hello. What else it may call then is not
    # compared: Python carries it out, which asyncapi.yaml forbids.
    odd.call("session.hello", protocol="4.16.0", client={"name": "x", "kind": "cli"})
    ai = on.session("ai", hello=False)
    ai.call("session.hello", protocol="4.16.0", client={"name": "x", "kind": "ai-chan"})
    twice = on.session("twice")
    twice.call("session.hello", protocol="4.16.0", client={"name": "y", "kind": "cli"})


@case()
def lines(on: Side) -> None:
    on.start()
    client = on.session("lines")
    for line in (
        "null",
        "[]",
        "{}",
        '{"jsonrpc": "1.0", "id": 1, "method": "hosts.list"}',
        '{"jsonrpc": "2.0", "id": 1.5, "method": "hosts.list"}',
        '{"jsonrpc": "2.0", "id": null, "method": "hosts.list"}',
        '{"jsonrpc": "2.0", "id": "a", "method": 5}',
        '{"jsonrpc": "2.0", "id": "a", "method": "hosts.list", "params": []}',
        '{"jsonrpc": "2.0", "id": "a", "method": "session.cancel", "params": {"id": 1}}',
        '{"jsonrpc": "2.0", "id": "a", "method": "epic.event", "params": {}}',
        '{"jsonrpc": "2.0", "id": "a", "method": "hosts.list"}',
    ):
        client.raw(line)
    client.says('{"jsonrpc": "2.0", "method": "session.cancel", "params": {"id": "a"}}')
    client.says('{"jsonrpc": "2.0", "method": "no.such", "params": {}}')
    client.call("hosts.list")


@case()
def ingress(on: Side) -> None:
    (on.data / "hmz/secrets.json").write_text(json.dumps(SECRETS))
    client = on.start()
    client.call("secrets.list")
    for device in ("Upper", "odd", "none", "local", "nobody"):
        on.says(device, untrusted(on, device).hears())
    phone = untrusted(on, "phone")
    phone.call(
        "session.hello", protocol="4.16.0", client={"name": "x", "kind": "runner"}
    )
    phone = untrusted(on, "phone")
    phone.call("session.hello", protocol="4.16.0", client={"name": "x", "kind": "web"})
    for method in ("generate", "rotate", "revoke"):
        phone.call(f"secrets.{method}", name="phone")
    phone.call("secrets.list")
    phone.call("hosts.list")
    client.call("secrets.revoke", name="odd")
    client.call("secrets.rotate", name="phone")
    on.says("a session of a secret rotated", phone.hears())
    client.call("secrets.revoke", name="none")
    client.call("secrets.list")


@case()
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
