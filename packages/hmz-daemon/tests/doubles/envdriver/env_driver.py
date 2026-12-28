"""A format 1 env driver whose machines are as their settings say.

A machine needs a `host`, and may have a `port`, `options` and `since`. Checking one whose host is

- `offline...` finds it out of reach.
- `short...` finds it has less than it is to hand out.
- `broken...` fails.
- `terse...` finds it has less than it is to hand out, and `mute...` unusable, neither saying why.
- `full...` says all a driver may of what it found.
- anything else finds it usable.

Its default source of machines has two; a source of `broken` fails, and one of `none` has none.
Every message heard is kept in `heard.jsonl` beside this file.
"""

import json
import os
import sys
from pathlib import Path

FIELDS = {"name", "host", "port", "options", "since", "made"}
CODES = {"MethodNotFound": -32601, "EnvError": 502, "EnvUnavailable": 503}
SCHEMA = {
    "type": "object",
    "required": ["host"],
    "properties": {
        "host": {"type": "string", "label": "Host", "order": 1},
        "port": {"type": "integer", "default": 22},
    },
}
HAS = {"cpu_count": 8, "memory": 1024, "gpu_count": 2, "gpu_memory": 512}


class RefusedError(Exception):
    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


def read(config: dict) -> dict:
    name = config["name"]
    why = ""
    if not config.get("host"):
        why = "host: Field required"
    elif not isinstance(config.get("port", 22), int):
        why = "port: Input should be a valid integer"
    elif extra := sorted(set(config) - FIELDS):
        why = f"{extra[0]}: Extra inputs are not permitted"
    if why:
        raise RefusedError(
            "EnvUnavailable", f"the runtime {name} cannot be read: {why}"
        )
    return config


def check(host: str) -> dict:
    if host.startswith("offline"):
        return {"ok": False, "message": f"{host} does not answer"}
    if host.startswith("broken"):
        raise RefusedError("EnvError", f"{host} broke")
    if host.startswith("mute"):
        return {"ok": False}
    if host.startswith("small"):
        return {"ok": False, "message": "it has 8 CPUs", "resources": HAS}
    if host.startswith("terse"):
        return {"ok": False, "resources": HAS}
    details = {"home": "/home/lab", "version": "9.9", "runtimes": ["runc"]}
    if host.startswith("curious"):
        # Of a name Humanize does not know, which it reads past.
        details["weather"] = {"rain": [1, None]}
    if host.startswith("full"):
        details |= {"gpus": ["3", "5"], "usable": ["5"], "nodes": ["a", "b"]}
    if host.startswith("short"):
        details["short"] = ["64 CPUs, and it has 8"]
        return {
            "ok": False,
            "message": "too small",
            "resources": HAS,
            "details": details,
        }
    return {"ok": True, "message": "", "resources": HAS, "details": details}


def discover(source: str) -> dict:
    if source == "broken":
        raise RefusedError("EnvError", "no such file")
    if source == "none":
        return {"machines": []}
    return {
        "machines": [
            {"name": "lab", "host": "lab.example", "made": "imported"},
            {"name": "new", "host": "new.example", "workdir": "/x"},
        ]
    }


def serve(method: str, params: dict, own: dict) -> dict:
    match method:
        case "driver.hello":
            own["id"] = params["plugin"]["id"]
            return {"protocol": "1"}
        case "driver.info":
            return {
                "id": own["id"],
                "config_schema": SCHEMA,
                "capabilities": ["discover", "address"],
            }
        case "env.validate":
            read(params["config"])
            return {}
        case "env.check":
            return check(read(params["config"])["host"])
        case "env.discover":
            return discover(params.get("source", ""))
    raise RefusedError("MethodNotFound", f"There is no method {method}.")


def main() -> None:
    own: dict = {}
    with Path(__file__).with_name("heard.jsonl").open("ab", buffering=0) as heard:
        for line in sys.stdin.buffer:
            heard.write(line)
            asked = json.loads(line)
            if "id" not in asked or "method" not in asked:
                continue
            answer = {"jsonrpc": "2.0", "id": asked["id"]}
            try:
                answer["result"] = serve(asked["method"], asked.get("params", {}), own)
            except RefusedError as why:
                answer["error"] = {
                    "code": CODES[why.kind],
                    "message": str(why),
                    "data": {"kind": why.kind},
                }
            os.write(1, json.dumps(answer).encode() + b"\n")


if __name__ == "__main__":
    main()
