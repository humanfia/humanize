"""`runners.hello`, and what the daemon asks a runner: one a case plays itself."""

from __future__ import annotations

import os
import socket
import threading
from typing import TYPE_CHECKING, Any

from . import case
from .chat import waits

if TYPE_CHECKING:
    from sides import Session, Side

PROTOCOL = "4.16.0"

STATUS: dict[str, Any] = {
    "attached": 1, "clients": [], "state": "idle", "run": 0, "epic_kind": "", "flow": "",
    "epic": "", "chat": "", "starting": [], "task": "", "pending": [], "ended": None,
    "budget": None, "usage": None, "flows": [], "calls": [],
}  # fmt: skip


def hangs_up(link: Session) -> None:
    link._socket.shutdown(socket.SHUT_RDWR)  # noqa: SLF001 -- whoever reads it has it too


class Played:
    """A runner of a slot, which answers what it is asked by `answers`, and keeps all of it."""

    def __init__(self, on: Side, link: Session, slot: str) -> None:
        self.asked: list[tuple[str, Any]] = []
        self._status = {
            **STATUS, "workspace": str(on.project), "slot": slot, "pid": os.getpid(),
            "protocol": PROTOCOL,
        }  # fmt: skip
        self.link = link
        threading.Thread(target=self._plays, daemon=True).start()

    def _plays(self) -> None:
        self.link._socket.settimeout(None)  # noqa: SLF001 -- it plays on however long it takes
        try:
            while (said := self.link.hears()) is not None:
                if "method" in said:
                    self.asked.append((said["method"], said.get("params")))
                    self._answers(said)
        except (OSError, ValueError):
            return

    def _answers(self, said: dict[str, Any]) -> None:
        method, params = said["method"], said.get("params") or {}
        if "id" not in said:
            return
        answer = {"jsonrpc": "2.0", "id": said["id"]}
        match method:
            case "attach":
                welcome = {"type": "welcome", "client": "c1", "name": params["name"]}
                self.tells(params["tag"], welcome)
                self.tells(params["tag"], {"type": "live", "seq": 0})
                answer["result"] = {"client": "c1"}
            case "status":
                answer["result"] = self._status
            case "ask" if params["said"]["do"] == "claim":
                answer["result"] = {"ok": True, "claimed": params["said"]["role"]}
            case "ask" if params["said"]["do"] == "status":
                answer["result"] = {"ok": True, **self._status}
            case "detach":
                answer["result"] = {}
            case "detach_all":
                answer["result"] = {"let_go": 1}
            case _:
                answer["error"] = {"code": 409, "message": "It would not."}
        self.link.says(answer)

    def tells(self, tag: Any, message: dict[str, Any]) -> None:
        params = {"tag": tag, "message": message}
        self.link.says({"jsonrpc": "2.0", "method": "told", "params": params})


def asks_itself(asked: Any) -> object:
    """What a runner is asked, with the start of a flow that there is not, refused after it too."""
    if not isinstance(asked, list):
        return None
    does = [said["said"]["do"] if method == "ask" else "" for method, said in asked]
    if "start" in does or does.count("say") != 1:
        return None
    at = does.index("say")
    start = {"do": "start", "flow": "one", "task": "it"}
    return [*asked[:at], ["ask", {"client": "c1", "said": start}], *asked[at:]]


@case(
    differs={
        r"/calls/33/found": (
            "a runner asks the flow of a start itself, and once",
            asks_itself,
        )
    }
)
def played(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    hello = {
        "workspace": where, "slot": "exec:0a", "pid": os.getpid(), "protocol": PROTOCOL,
        "started": "2026-01-02T03:04:05Z", "version": "9999.0.0",
    }  # fmt: skip
    client.call("runners.hello", **hello)
    for more in (
        {"protocol": "3.0.0"},
        {"protocol": "four"},
        {"slot": "odd"},
        {"workspace": "x"},
    ):
        wrong = on.session("wrong", kind="runner")
        wrong.call("runners.hello", **{**hello, **more})
        client.call("hosts.list")
        hangs_up(wrong)
        waits(on, lambda: not client.call("hosts.list")["held"])
    link = on.session("runner", kind="runner")
    link.call("runners.hello", **hello)
    runner = Played(on, link, "exec:0a")
    on.session("second", kind="runner").call("runners.hello", **hello)
    at = {"workspace": where, "slot": "exec:0a"}
    client.call("hosts.list")
    client.call("hosts.running")
    client.call("hosts.status", **at)
    sub = client.call("epic.attach", **at)["sub"]
    client.until(lambda one: one["type"] == "live")
    client.call("epic.claim", sub=sub, role="coder", idem="k")
    client.call("epic.release", sub=sub, role="coder")
    client.call("epic.status", sub=sub)
    client.call("epic.start", sub=sub, flow="one", task="it", idem="s")
    client.call("epic.say", sub=sub, text="hello")
    client.call("env.read", sub=sub, env="1:local", path="a")
    client.call("chat.say", **at, text="hello")
    client.call("hosts.env.list", **at)
    client.call("runs.attempt", workspace=where, attempt="attempt-one")
    client.call("hosts.detach", **at)
    client.call("hosts.stop", **at)
    # Until it hangs up it is asked how it stands every two seconds, and so maybe after that too.
    waits(on, lambda: any(method == "close" for method, _ in runner.asked))
    hangs_up(link)
    waits(on, lambda: not client.call("hosts.list")["held"])
    # Which frontend is meant is told by a tag drawn anew. How often a daemon looks for what waits
    # for an answer, which it does every two seconds, is for how long all this took.
    on.says("asked", [
        [method, {k: "<tag>" if k == "tag" else v for k, v in (said or {}).items()}]
        for method, said in runner.asked if said != {"asked": True}
    ])  # fmt: skip
