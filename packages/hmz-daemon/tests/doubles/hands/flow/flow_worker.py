"""The worker of a format 1 flow whose agents and questions go on until it is stopped or over.

Its task, JSON, holds:

- `desks`: a list of `{"agent", "turns"}`, each a conversation had beside the others, and gone on
  with from the first of its turns after the last. A turn is `{"gap", "anew", "script"}`: the
  milliseconds before it, whether it is had in a new session, and what the double `hands` is told,
  after the id it is given here. One may have a `first` turn too, which is had once, ahead of them.
- `asks`: a list of `{"role", "asks"}`, each asking one after the other likewise. A question is
  `{"gap", "form", "checks"}`: whether it takes a number, which is to be even, and the milliseconds
  each answer is looked at for.
- `ends`: none, or `{"after", "ok"}`, when it returns or fails by itself.

While there is a file `still` beside this one, no turn and no question begins, and it does not end
by itself. `answered.jsonl` says what was answered to each question, as
`{"asked", "text"|"value"|"away"}`.
"""

import itertools
import json
import os
import socket
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent


def role(name: str, *, outworlder: bool) -> dict:
    held = {"preset": "workspace-write", "network": False, "granular": []}
    return {
        "name": name, "required": not outworlder, "multiple": False, "outworlder": outworlder,
        "capabilities": [], "skills": [], "tools": [], "permission": held,
    }  # fmt: skip


SPEC = {
    "ref": "hands:main", "name": "main", "description": "", "hidden": False, "resumable": True,
    "at": str(HERE), "params": {"type": "object"}, "envs": [], "pools": [],
    "agents": [
        role("ada", outworlder=False), role("bob", outworlder=False),
        role("boss", outworlder=True), role("critic", outworlder=True),
    ],
}  # fmt: skip

FORM = {
    "type": "object",
    "properties": {"n": {"type": "integer"}},
    "required": ["n"],
}

numbers = itertools.count(1)
over = threading.Event()
writing = threading.Lock()
#: How long the answers to each question are looked at for, by the id of its call.
checks: dict[str, int] = {}


class RefusedError(Exception):
    def __init__(self, error: dict) -> None:
        super().__init__(error["message"])
        self.error = error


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

    def sends(self, method: str, **params: object) -> str:
        number = str(next(numbers))
        self.says({"id": number, "method": method, "params": params})
        return number

    def hears(self) -> dict:
        said = json.loads(self.lines.readline())
        if "error" in said:
            raise RefusedError(said["error"])
        return said["result"]

    def asks(self, method: str, **params: object) -> dict:
        self.sends(method, **params)
        return self.hears()


def rests(gap: int) -> bool:
    """Waits before something begins, and says whether it is to."""
    until = time.monotonic() + gap / 1000
    while time.monotonic() < until or (HERE / "still").exists():
        if over.wait(0.005):
            return False
    return not over.is_set()


def works(desk: dict, name: str, agent: str, where: str) -> None:
    line, session = Line(), None
    first = [desk["first"]] if "first" in desk else []
    for count, turn in enumerate(
        itertools.chain(first, itertools.cycle(desk["turns"]))
    ):
        if not rests(turn["gap"]):
            return
        try:
            if session is None or turn["anew"]:
                if session is not None:
                    line.asks("session.close", session=session)
                session = line.asks("session.open", agent=agent)["session"]
            prompt = f"#{name}.{count} {json.dumps(turn['script'])}"
            line.asks(
                "agent.run",
                agent=agent,
                session=session,
                prompt=prompt,
                default_env=where,
            )
        except RefusedError:
            # Whatever it was, it goes on in another.
            session = None
            over.wait(0.01)


def wonders(ask: dict, name: str, outworlder: str) -> None:
    line = Line()
    session = line.asks("outworlder.open", outworlder=outworlder)["session"]
    given = {"outworlder": outworlder, "session": session, "context": []}
    for count, one in enumerate(itertools.cycle(ask["asks"])):
        if not rests(one["gap"]):
            return
        form = {"output_schema": FORM} if one["form"] else {}
        asked = f"{name}.{count}"
        try:
            number = str(next(numbers))
            checks[number] = one["checks"]
            params = {**given, "prompt": asked, **form}
            line.says({"id": number, "method": "outworlder.run", "params": params})
            said = line.hears()
        except RefusedError:
            continue
        with writing, (HERE / "answered.jsonl").open("a") as answered:
            answered.write(json.dumps({"asked": asked, **said}) + "\n")
        if "away" in said:
            over.wait(0.02)


def runs(run: dict) -> dict:
    line = Line()
    given = {name: run[name] for name in ("agents", "envs", "pools", "default_env")}
    call = line.asks(
        "call.begin", parent=run["call"], flow=SPEC, task=run["task"], **given
    )
    line.asks("state.set", call=call["call"], key="kept", value="true")
    task, where = json.loads(run["task"]), call["default_env"]["env"]
    going = []
    for at, desk in enumerate(task["desks"]):
        agent = call["agents"][desk["agent"]]["agent"]
        going.append((works, (desk, f"{task['name']}-d{at}", agent, where)))
    for at, ask in enumerate(task["asks"]):
        who = call["agents"][ask["role"]]["outworlder"]
        going.append((wonders, (ask, f"{task['name']}-q{at}", who)))
    going = [threading.Thread(target=does, args=args) for does, args in going]
    for one in going:
        one.start()
    ends = task["ends"]
    stopped = not rests(ends["after"]) if ends else over.wait()
    if not stopped:
        # As a flow that returns gives up what is still going.
        line.asks("call.end", call=call["call"], ok=ends["ok"])
        if ends["ok"]:
            return {"result": {"value": None}}
        why = {"code": -32603, "message": "It fell over.", "data": {"kind": "Raised"}}
        return {"error": why}
    for one in going:
        one.join()
    line.asks("call.end", call=call["call"], ok=False, cause="cancelled")
    why = {"code": -32800, "message": "Stopped.", "data": {"kind": "Cancelled"}}
    return {"error": why}


def looked_at(ask: str, value: object) -> dict:
    time.sleep(checks.get(ask, 0) / 1000)
    odd = not isinstance(value, dict) or value.get("n") % 2
    return {"errors": [{"path": ["n"], "message": "it is odd"}] if odd else []}


def answers(call: dict) -> None:
    params = call["params"]
    match call["method"]:
        case "flow.describe":
            said = {"result": SPEC}
        case "flow.params":
            said = {"result": {"params": {}}}
        case "flow.run":
            said = runs(params)
        case "answer.check":
            said = {"result": looked_at(params["ask"], params["value"])}
        case method:
            why = {"code": -32601, "message": method, "data": {"kind": "InternalError"}}
            said = {"error": why}
    Line().asks("worker.done", id=call["id"], **said)


def main() -> None:
    taking, running = Line(), None
    while True:
        took = taking.asks("worker.take", protocol="1", wait=25)
        for call in took["calls"]:
            if call["method"] == "rpc.cancel":
                if call["params"]["id"] == running:
                    over.set()
            elif "id" in call:
                if call["method"] == "flow.run":
                    running = call["id"]
                threading.Thread(target=answers, args=(call,), daemon=True).start()
        if took["stop"]:
            return


if __name__ == "__main__":
    main()
