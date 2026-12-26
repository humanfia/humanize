"""The worker of a format 1 flow that declares what the files beside it say, and runs nothing.

- `spec.json`: its `flow.describe`.
- `params.json`: its `flow.params`, or `{"refused": [...]}`, the errors of a `ParamsError`.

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

    while not (took := asks("worker.take", {"protocol": "1"}))["stop"]:
        for one in took["calls"]:
            with (HERE / "heard.jsonl").open("a") as heard:
                heard.write(json.dumps(one) + "\n")
            if "id" in one:
                said = answered(one["method"], one["params"])
                asks("worker.done", {"id": one["id"], **said})


if __name__ == "__main__":
    main()
