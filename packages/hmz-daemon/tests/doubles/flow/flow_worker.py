"""The worker of a format 1 flow that declares what the files beside it say, and does its task.

- `spec.json`: its `flow.describe`.
- `params.json`: its `flow.params`, or `{"refused": [...]}`, the errors of a `ParamsError`.

A task is what to do: `return`, `raise`, `fail`, `print`, which writes to its standard error
too, or `wait` until it is given up, once `waiting` is there; `catch` waits so too, and returns
as it is given up. Its agent `worker` is told `echo <task>` first: its answer is the value.
At `works` it is told `wait` instead, which leaves its turn open, and at `do ...` that itself,
whose answer it returns. At `dies` its process ends with
status 3 once that is over. It fails with what its agent cannot be opened or asked for.

Every call it takes is kept in `heard.jsonl`, and each time it starts its pid in `workers`: beside
it, or in the directory `FLOW_NOTES` names where nothing may be written beside it.
Where these are there, as when its flow is imported or once it is told to stop:

- `starts`: it starts a program that stays, whose pid is kept in `children`.
- `crowds`: it starts a program, in a process group of its own, that starts others in the worker's
  one after another for as long as the worker is there: there is always somebody new.
- `hangs`: it goes no further.
- `lingers`: it does not go.
- `efforts`: it keeps its agent as it is told of it in `agent.json`, asks for a turn at an effort
  first, and keeps what is answered in `effort.json`.
- `places`: it keeps in `placed.json` what its call is given: `envs` by role, and `default_env`.
- `calls.json`: it calls each flow there first, and keeps what each is answered with in
  `called.json`: its `flow`, and the roles of its own whose environments that is given as its
  `flow_env` and, by role, as its `envs`.
- `keeps`: it keeps its session in `kept.json`, which the next epic carries on.
- `calls`: it calls the flow this names first, and fails where that is not to be had.
- `deaf`: it does not say that its flow was given up, for as long as this is there.

Started with `ANSWERS` it is watched as it says what it declares: that names a file, which gets a
line of `<OF>-<method> <pid>` for each call once its answer was taken, and beside which it says
nothing of its params for as long as `held/<OF>-params` is there.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
NOTES = Path(os.environ.get("FLOW_NOTES") or HERE)

CROWDS = """
import os, time

worker, group = os.getppid(), os.getpgid(0)
os.setpgid(0, 0)
while os.getppid() == worker:
    if os.fork() == 0:
        os.setpgid(0, group)
        time.sleep(0.3)
        os._exit(0)
    time.sleep(0.005)
    try:
        while os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG):
            pass
    except ChildProcessError:
        # All of them had ended by the time it was run again.
        pass
"""


def answered(method: str, params: dict) -> dict:
    match method:
        case "flow.describe":
            return {"result": json.loads((HERE / "spec.json").read_text())}
        case "flow.params":
            said = json.loads((HERE / "params.json").read_text())
            if "refused" not in said:
                return {"result": {"params": {**said, **params["params"]}}}
            data = {"kind": "ParamsError", "errors": said["refused"]}
            why = "The params are refused."
            return {"error": {"code": 400, "message": why, "data": data}}
    return {
        "error": {"code": -32601, "message": method, "data": {"kind": "MethodNotFound"}}
    }


def said_of(task: str) -> str:
    """What the agent is told of a task."""
    if task == "works":
        return "wait"
    return task if task.startswith("do ") else f"echo {task}"


def holds(method: str) -> None:
    """Waits for as long as the answer to a call is held."""
    if "ANSWERS" in os.environ:
        held = Path(os.environ["ANSWERS"]).parent / "held"
        while (held / f"{os.environ['OF']}-{method}").exists():
            time.sleep(0.02)


def was_taken(method: str) -> None:
    """Tells that the answer to a call was."""
    if "ANSWERS" in os.environ:
        with Path(os.environ["ANSWERS"]).open("a") as told:
            told.write(f"{os.environ['OF']}-{method} {os.getpid()}\n")


def keeps(name: str, pid: int) -> None:
    with (NOTES / name).open("a") as kept:
        kept.write(f"{pid}\n")


def main() -> None:
    if (HERE / "starts").exists():
        keeps("children", subprocess.Popen(["sleep", "600"]).pid)
    if (HERE / "crowds").exists():
        subprocess.Popen([sys.executable, "-c", CROWDS])
    # Looked for before it is counted: a test may have the next one hang as soon as this one is.
    hangs = (HERE / "hangs").exists()
    keeps("workers", os.getpid())
    if hangs:
        time.sleep(600)

    token, _, at = os.environ["HMZ_FLOW_CALLBACK"].partition(":")
    link = socket.socket(socket.AF_UNIX)
    link.connect(at)
    lines = link.makefile("rb")

    def says(method: str, params: dict, number: int | None = None) -> None:
        said = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            said["id"] = str(number)
        link.sendall(json.dumps(said).encode() + b"\n")

    says("callback.hello", {"token": token})
    number = 0

    def answer(method: str, params: dict) -> dict:
        nonlocal number
        number += 1
        says(method, params, number)
        return json.loads(lines.readline())

    def asks(method: str, params: dict) -> dict:
        return answer(method, params)["result"]

    def calls(within: dict) -> None:
        """Begins a call of each flow it is to call, and ends those that began."""
        heard = []
        for one in json.loads((HERE / "calls.json").read_text()):
            given = {
                name: within["envs"][own]["env"]
                for name, own in one.get("envs", {}).items()
            }
            put = (
                {"flow_env": within["envs"][one["flow_env"]]["env"]}
                if "flow_env" in one
                else {}
            )
            said = answer(
                "call.begin",
                {
                    "parent": within["call"],
                    "flow": one["flow"],
                    "task": "called",
                    "digest": f"called {len(heard)}",
                    "agents": {},
                    "envs": given,
                    "pools": {},
                    "default_env": within["default_env"]["env"],
                    **put,
                },
            )
            heard.append(said)
            if "result" in said:
                asks("call.end", {"call": said["result"]["call"], "ok": True})
        (HERE / "called.json").write_text(json.dumps(heard))

    def works(run: dict) -> dict:
        """Does the task of a `flow.run`, and gives what it is answered with, if it is yet."""
        spec = json.loads((HERE / "spec.json").read_text())
        given = {name: run[name] for name in ("agents", "envs", "pools", "default_env")}
        # Where the flow is put, where that was said, is where its own roles are.
        given |= {name: run[name] for name in ("flow_env",) if name in run}
        begun = answer(
            "call.begin",
            {
                "parent": run["call"],
                "flow": spec,
                "task": run["task"],
                "digest": "top",
                **given,
            },
        )
        # What the call was refused for is what the flow fails with.
        if "error" in begun:
            return {"error": begun["error"]}
        call = begun["result"]
        if (HERE / "places").exists():
            said = {name: call[name] for name in ("envs", "default_env")}
            (HERE / "placed.json").write_text(json.dumps(said))
        if (HERE / "calls.json").exists():
            calls(call)
        agent = call["agents"]["worker"]["agent"]
        kept = HERE / "kept.json"
        opens = {"kept": json.loads(kept.read_text())} if kept.exists() else {}
        opened = answer("session.open", {"agent": agent, **opens})
        if "error" in opened:
            return {"error": opened["error"]}
        session = opened["result"]["session"]
        turn = {
            "agent": agent,
            "session": session,
            "prompt": said_of(run["task"]),
            "default_env": call["default_env"]["env"],
        }
        if (HERE / "efforts").exists():
            (HERE / "agent.json").write_text(json.dumps(call["agents"]["worker"]))
            tried = answer("agent.run", {**turn, "effort": "high"})
            (HERE / "effort.json").write_text(json.dumps(tried))
        said = answer("agent.run", turn)
        if "error" in said:
            return {"error": said["error"]}
        said = said["result"]["text"]
        if (HERE / "keeps").exists():
            asked = {"call": call["call"], "session": session}
            kept.write_text(json.dumps(asks("session.keep", asked)))
        if run["task"] in ("wait", "catch"):
            (HERE / "waiting").write_text(run["task"])
            return {}
        if run["task"] == "print":
            sys.stdout.buffer.write(b"  said \t\n\n" + b"x" * 70_000 + b"\n")
            sys.stdout.buffer.flush()
            os.write(2, b"written\n")
            subprocess.run(["/bin/sh", "-c", "echo by another >&2"], check=True)
        if run["task"] == "dies":
            os._exit(3)
        if (HERE / "calls").exists():
            ref = (HERE / "calls").read_text()
            # A path is read here; an id is fetched by the daemon.
            if ref.startswith(("./", "../", "/", "~")):
                at = str((HERE / Path(ref).expanduser()).resolve())
                if not Path(at, "hmz.toml").is_file():
                    asks("call.end", {"call": call["call"], "ok": False})
                    why = f"there is no flow at {ref}"
                    return {
                        "error": {
                            "code": 404,
                            "message": why,
                            "data": {"kind": "FlowNotFound"},
                        }
                    }
            else:
                found = answer("flow.fetch", {"id": ref})
                if "error" in found:
                    asks("call.end", {"call": call["call"], "ok": False})
                    return {"error": found["error"]}
                at = found["result"]["at"]
            other = {**spec, "ref": ref, "name": "other", "agents": []}
            other["at"] = at
            begun = {"parent": call["call"], "flow": other, "task": "x"}
            begun |= {"agents": {}, "envs": {}, "pools": {}}
            begun["default_env"] = call["default_env"]["env"]
            called = asks("call.begin", {**begun, "digest": "other"})
            asks("call.end", {"call": called["call"], "ok": True})
        returns = run["task"] in ("return", "print") or run["task"].startswith("do ")
        asks("call.end", {"call": call["call"], "ok": returns})
        match run["task"]:
            case _ if returns:
                return {"result": {"value": said}}
            case "raise":
                kind, code, why = "Raised", -32603, "no such thing"
            case _:
                kind, code, why = "FlowNotFound", 404, "it could not"
        return {"error": {"code": code, "message": why, "data": {"kind": kind}}}

    running = None
    while not (took := asks("worker.take", {"protocol": "1"}))["stop"]:
        for one in took["calls"]:
            with (NOTES / "heard.jsonl").open("a") as heard:
                heard.write(json.dumps(one) + "\n")
            if one["method"] == "flow.run":
                whose = running = one["id"]
                said = works(one["params"])
            elif one["method"] == "rpc.cancel" and one["params"]["id"] == running:
                while (HERE / "deaf").exists():
                    time.sleep(0.02)
                data = {"kind": "Cancelled"}
                said = {
                    "error": {
                        "code": -32800,
                        "message": "It was stopped.",
                        "data": data,
                    }
                }
                if (HERE / "waiting").read_text() == "catch":
                    said = {"result": {"value": "caught"}}
                whose = running
            elif one["method"] == "call.expire" and running:
                data = {"kind": "DurationExceeded"}
                why = one["params"]["message"]
                said = {"error": {"code": 409, "message": why, "data": data}}
                whose, running = running, None
            elif "id" in one:
                whose = one["id"]
                holds(one["method"].removeprefix("flow."))
                said = answered(one["method"], one["params"])
            else:
                continue
            if said:
                asks("worker.done", {"id": whose, **said})
                was_taken(one["method"].removeprefix("flow."))
    if (HERE / "lingers").exists():
        time.sleep(600)


if __name__ == "__main__":
    main()
