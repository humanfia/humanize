"""The worker of a format 1 flow that declares what the files beside it say, and does its task.

- `spec.json`: its `flow.describe`.
- `params.json`: its `flow.params`, or `{"refused": [...]}`, the errors of a `ParamsError`.

A task is what to do: `return`, `raise`, `fail`, or `wait` until it is given up, once
`waiting` is there. Its agent `worker` is told `echo <task>` first: its answer is the value.

Every call it takes is kept in `heard.jsonl`.
"""

import json
import os
import socket
from pathlib import Path

HERE = Path(__file__).parent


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


def main() -> None:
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

    def asks(method: str, params: dict) -> dict:
        nonlocal number
        number += 1
        says(method, params, number)
        return json.loads(lines.readline())["result"]

    def works(run: dict) -> dict:
        """Does the task of a `flow.run`, and gives what it is answered with, if it is yet."""
        spec = json.loads((HERE / "spec.json").read_text())
        given = {name: run[name] for name in ("agents", "envs", "pools", "default_env")}
        call = asks(
            "call.begin",
            {
                "parent": run["call"],
                "flow": spec,
                "task": run["task"],
                "digest": "top",
                **given,
            },
        )
        agent = call["agents"]["worker"]["agent"]
        turn = {
            "agent": agent,
            "session": asks("session.open", {"agent": agent})["session"],
            "prompt": f"echo {run['task']}",
            "default_env": call["default_env"]["env"],
        }
        said = asks("agent.run", turn)["text"]
        if run["task"] == "wait":
            (HERE / "waiting").touch()
            return {}
        asks("call.end", {"call": call["call"], "ok": run["task"] == "return"})
        match run["task"]:
            case "return":
                return {"result": {"value": said}}
            case "raise":
                kind, code, why = "Raised", -32603, "no such thing"
            case _:
                kind, code, why = "FlowNotFound", 404, "it could not"
        return {"error": {"code": code, "message": why, "data": {"kind": kind}}}

    running = None
    while not (took := asks("worker.take", {"protocol": "1"}))["stop"]:
        for one in took["calls"]:
            with (HERE / "heard.jsonl").open("a") as heard:
                heard.write(json.dumps(one) + "\n")
            if one["method"] == "flow.run":
                whose = running = one["id"]
                said = works(one["params"])
            elif one["method"] == "rpc.cancel" and one["params"]["id"] == running:
                data = {"kind": "Cancelled"}
                said = {
                    "error": {
                        "code": -32800,
                        "message": "It was stopped.",
                        "data": data,
                    }
                }
                whose = running
            elif "id" in one:
                whose = one["id"]
                said = answered(one["method"], one["params"])
            else:
                continue
            if said:
                asks("worker.done", {"id": whose, **said})


if __name__ == "__main__":
    main()
