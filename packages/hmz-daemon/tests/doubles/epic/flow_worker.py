"""The worker of a format 1 flow that takes the steps its task, a list in JSON, holds.

- `"session"` opens a session of its one agent, takes a turn in it and closes it.
- `{"wait": <path>}` waits until there is a file, for two minutes at most.
"""

import itertools
import json
import os
import socket
import threading
import time
from pathlib import Path

SPEC = {
    "ref": "steps:main",
    "name": "steps",
    "description": "",
    "hidden": False,
    "resumable": False,
    "at": str(Path(__file__).parent),
    "params": {"type": "object"},
    "agents": [
        {
            "name": "worker",
            "required": True,
            "multiple": False,
            "outworlder": False,
            "capabilities": [],
            "skills": [],
            "tools": [],
            "permission": {
                "preset": "workspace-write",
                "network": True,
                "granular": [],
            },
        }
    ],
    "envs": [],
    "pools": [],
}

numbers = itertools.count(1)
cancelled = threading.Event()


class RefusedError(Exception):
    """What the daemon refused a call with, or what a call is refused with."""

    def __init__(self, error: dict) -> None:
        super().__init__(error["message"])
        self.error = error


CANCELLED = {"code": -32800, "message": "Cancelled.", "data": {"kind": "Cancelled"}}


class Line:
    """One connection to the daemon, on which one call is made at a time."""

    def __init__(self) -> None:
        token, _, at = os.environ["HMZ_FLOW_CALLBACK"].partition(":")
        self.link = socket.socket(socket.AF_UNIX)
        self.link.connect(at)
        self.lines = self.link.makefile("rb")
        self.says({"method": "callback.hello", "params": {"token": token}})

    def says(self, said: dict) -> None:
        self.link.sendall(json.dumps({"jsonrpc": "2.0", **said}).encode() + b"\n")

    def asks(self, method: str, **params: object) -> dict:
        self.says({"id": str(next(numbers)), "method": method, "params": params})
        said = json.loads(self.lines.readline())
        if "error" in said:
            raise RefusedError(said["error"])
        return said["result"]


def steps(run: dict) -> dict:
    line = Line()
    given = {name: run[name] for name in ("agents", "envs", "pools", "default_env")}
    if "flow_env" in run:
        given["flow_env"] = run["flow_env"]
    call = line.asks(
        "call.begin",
        parent=run["call"],
        flow=SPEC,
        task=run["task"],
        digest="top",
        **given,
    )
    agent = call["agents"]["worker"]["agent"]
    for step in json.loads(run["task"]):
        if step == "session":
            session = line.asks("session.open", agent=agent)["session"]
            where = call["default_env"]["env"]
            turn = {"agent": agent, "session": session, "default_env": where}
            line.asks("agent.run", prompt="echo done", **turn)
            line.asks("session.close", session=session)
            continue
        until = time.monotonic() + 120
        while not Path(step["wait"]).exists() and time.monotonic() < until:
            if cancelled.wait(0.02):
                raise RefusedError(CANCELLED)
    line.asks("call.end", call=call["call"], ok=True)
    return {"value": None}


def answers(call: dict) -> None:
    said: dict[str, object] = {}
    try:
        match call["method"]:
            case "flow.describe":
                said["result"] = SPEC
            case "flow.params":
                said["result"] = {"params": call["params"]["params"]}
            case "flow.run":
                said["result"] = steps(call["params"])
            case method:
                said["error"] = {"code": -32601, "message": method}
    except RefusedError as why:
        said = {"error": why.error}
    Line().asks("worker.done", id=call["id"], **said)


def main() -> None:
    taking, going = Line(), []
    while True:
        took = taking.asks("worker.take", protocol="1", wait=25)
        for call in took["calls"]:
            if call["method"] == "rpc.cancel":
                cancelled.set()
            elif "id" in call:
                going.append(threading.Thread(target=answers, args=(call,)))
                going[-1].start()
        if took["stop"]:
            return


if __name__ == "__main__":
    main()
