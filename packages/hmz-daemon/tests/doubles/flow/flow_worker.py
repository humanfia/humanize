"""The worker of a format 1 flow that declares what the files beside it say, and runs nothing.

- `spec.json`: its `flow.describe`.
- `params.json`: its `flow.params`, or `{"refused": [...]}`, the errors of a `ParamsError`.

Every call it takes is kept in `heard.jsonl`, and each time it starts its pid in `workers`.
Where these are there, as when its flow is imported or once it is told to stop:

- `starts`: it starts a program that stays, whose pid is kept in `children`.
- `hangs`: it goes no further.
- `lingers`: it does not go.
"""

import json
import os
import socket
import subprocess
import time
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


def keeps(name: str, pid: int) -> None:
    with (HERE / name).open("a") as kept:
        kept.write(f"{pid}\n")


def main() -> None:
    if (HERE / "starts").exists():
        keeps("children", subprocess.Popen(["sleep", "600"]).pid)
    keeps("workers", os.getpid())
    if (HERE / "hangs").exists():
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

    def asks(method: str, params: dict) -> dict:
        nonlocal number
        number += 1
        says(method, params, number)
        return json.loads(lines.readline())["result"]

    while not (took := asks("worker.take", {"protocol": "1"}))["stop"]:
        for one in took["calls"]:
            with (HERE / "heard.jsonl").open("a") as heard:
                heard.write(json.dumps(one) + "\n")
            if "id" in one:
                said = answered(one["method"], one["params"])
                asks("worker.done", {"id": one["id"], **said})
    if (HERE / "lingers").exists():
        time.sleep(600)


if __name__ == "__main__":
    main()
