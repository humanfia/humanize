"""A start cut short: the daemon, the host or the client goes while a flow is loaded or begins."""

from __future__ import annotations

import json
import os
import signal
import socket
import time
from typing import TYPE_CHECKING, Any

from . import case
from .broken import quietly, until
from .chat import AGENT, standin
from .epic import WORKS, attached, flows, going, rests

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Session, Side

#: What the module of the flows does first: it goes no further while it is held, whoever loads it,
#: or while its host is held, where that is who does.
HOLDS = """
import os
import time
from pathlib import Path

_at = Path(__file__).parent.parent
_host = (_at / "host").read_text() if (_at / "host").exists() else ""
_by = ["any"]
# Of a host whose flows the controller starts, it is the node on this machine that did.
_is_nodes = _host and "coganchor node " in os.popen(f"ps -o command= -p {os.getppid()}").read()
if _is_nodes or _host in (str(os.getpid()), str(os.getppid())):
    _by.append("host")
while any((_at / f"held-{one}").exists() for one in _by):
    (_at / "asked").touch()
    time.sleep(0.02)
"""


def ready(on: Side, held: str) -> tuple[Session, str, dict[str, Any]]:
    """A client attached, and what a start is given, whose flow is held as `held` loads it."""
    on.program("claude", standin())
    flow = flows(on)
    (on.project / "works/__init__.py").write_text(HOLDS + WORKS)
    client = on.start()
    sub = attached(client, str(on.project), attempt="attempt-cut")
    (on.project / "host").write_text(
        str(quietly(on, client, "hosts.list")["held"][0]["pid"])
    )
    if held:
        (on.project / f"held-{held}").touch()
    given = {
        "flow": flow, "task": "hi", "agents": {"worker": AGENT}, "budget": {"cost": 5},
        "params": {"how": "returns" if held else "waits"},
    }  # fmt: skip
    return client, sub, given


def cut(on: Side, held: str, cuts: Callable[[Side, Session], Session]) -> None:
    """Has a start held, cuts it short, and tells what became of it and of the one after it."""
    client, sub, given = ready(on, held)
    asked = {"sub": sub, "idem": "once", **given}
    client.says({"jsonrpc": "2.0", "id": "x", "method": "epic.start", "params": asked})
    at = on.project / ("asked" if held else "going")
    until(at.exists, "nothing was held")
    time.sleep(1)
    other = cuts(on, client)
    (on.project / f"held-{held}").unlink(missing_ok=True)
    where = str(on.project)

    def rows() -> list[dict[str, Any]]:
        return quietly(on, other, "runs.list", workspace=where)["runs"]

    # It is over, or goes on with nobody there.
    time.sleep(3)
    if held == "host":
        # Nothing is told of it before its flow is loaded, for however long that takes.
        until(rows, "it did not begin")
        until(lambda: all(one["how"] != "running" for one in rows()), "it goes on")
    elif held:
        # Its host stays while it loads the flow, and would be the next start's too.
        until(lambda: not quietly(on, other, "hosts.list")["held"], "its host stays")
    on.says("came to", [one["how"] for one in rows()])
    other.call("epic.start", **asked)
    if not held:
        other.call("hosts.stop", workspace=where)
        until(lambda: all(one["how"] != "running" for one in rows()), "it goes on")
        on.says("ended", [one["how"] for one in rows()])
        until(lambda: not quietly(on, other, "hosts.list")["held"], "its host stays")
    sub = attached(other, where)
    given["params"] = {"how": "waits"}
    run = other.call("epic.start", sub=sub, **given)["run"]
    going(on, other, sub, run)
    other.call("epic.stop", sub=sub)
    other.until(lambda one: one["type"] == "ended")
    rests(other, sub)
    on.says("then", [one["how"] for one in rows()])
    for one in sorted(on.data.glob("hmz/epics/*/*/epic.jsonl")):
        began = json.loads(one.read_text().splitlines()[0])
        names = [agent["name"] for agent in began["agents"]]
        on.named += names
        # The host of the one cut short drew its names with nobody left to be told them.
        on.drawn.append((began["attempt"], names))


def daemon(on: Side, client: Session) -> Session:
    """Kills the daemon alone, and starts it again."""
    one = on._daemon  # noqa: SLF001
    assert one is not None
    one.kill()
    one.wait()
    client.close()
    on._sessions.clear()  # noqa: SLF001
    on._daemon = None  # noqa: SLF001
    return on.start()


def host(on: Side, client: Session) -> Session:
    os.kill(int((on.project / "host").read_text()), signal.SIGKILL)
    (on.project / "held-any").unlink(missing_ok=True)
    said = client.hears()
    while said is not None and said.get("id") != "x":
        said = client.hears()
    assert said is not None
    on.says("answered", {key: said.get(key) for key in ("result", "error")})
    return client


def leaves(on: Side, client: Session) -> Session:
    # Closing it alone would leave it open for as long as something reads it.
    client._socket.shutdown(socket.SHUT_RDWR)  # noqa: SLF001
    client.close()
    return on.session("other")


@case(drives=True)
def daemon_as_the_host_asks_its_flow(on: Side) -> None:
    # Held before, the daemon of Python has asked its host for nothing yet.
    cut(on, "host", daemon)


@case(drives=True)
def daemon_as_it_goes(on: Side) -> None:
    cut(on, "", daemon)


@case(
    drives=True,
    differs={
        "/calls/(2/found|4)/error/data": (
            "its host was asked to start it already, which may have been done",
            r'\{"lost": true\}',
        )
    },
)
def host_as_its_flow_is_asked(on: Side) -> None:
    cut(on, "any", host)


@case(
    drives=True,
    differs={
        "/calls/4/error/message": (
            "refused all the same: its host asks the flow, and is still there",
            "this frontend is not attached",
        )
    },
)
def client_as_its_flow_is_asked(on: Side) -> None:
    cut(on, "any", leaves)


@case(drives=True)
def client_as_it_goes(on: Side) -> None:
    cut(on, "", leaves)
