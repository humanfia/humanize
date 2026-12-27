"""A format 1 env driver whose machines are directories of this one, as their settings say.

- `does` is what opening one comes to: nothing said opens it; `wait` waits until it is cancelled;
  `late` waits so too, and then answers the sandbox all the same; `die` ends the process; `refuse`
  answers `why` as an error of the kind `kind`.
- `sandbox` is laid over the sandbox it answers.

Beside this file, `can.json` is what the driver says it is capable of, `refuses` why it refuses
hello, while there is a `mute` it answers no hello, while there is a `silent` it does not say what
it is, while there is an `unopened` no sandbox is opened, and while there is a `held` none is
closed. While there is a `closing`, it is closing what it opened after its input ended, which it
says by a `began`, and it then makes `closed` as the last it does. Where there is a `leaves`, it
starts a program as it is said hello to that holds its output open for a while, whatever becomes
of it.

Every message heard is kept in `heard.jsonl` beside this file, with the process's own pid.
"""

import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

CODES = {
    "Cancelled": -32800,
    "MethodNotFound": -32601,
    "InternalError": -32603,
    "EnvError": 500,
    "EnvUnavailable": 503,
    "EnvConnectionError": 503,
    "ResourceUnmet": 409,
}

writing = threading.Lock()
cancelled: dict[object, threading.Event] = {}


class RefusedError(Exception):
    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


def tell(message: dict) -> None:
    line = json.dumps({"jsonrpc": "2.0", **message}, separators=(",", ":"))
    with writing:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def opens(number: object, config: dict, request: dict) -> dict:
    says = {"request_id": number, "line": f"bringing up {request['machine'] or 'one'}"}
    tell({"method": "env.progress", "params": says})
    while Path(__file__).with_name("unopened").exists():
        time.sleep(0.01)
    does = config.get("does")
    if does in {"wait", "late"}:
        cancelled[number].wait()
        if does == "wait":
            raise RefusedError("Cancelled", "It was given up.")
    if does == "die":
        os._exit(3)
    if does == "refuse":
        raise RefusedError(config["kind"], config["why"])
    workdir = request["workdir"].replace("~", os.environ["HOME"], 1)
    return {
        "handle": request["name"],
        "target": "local",
        "workdir": workdir,
        "managed": True,
        **config.get("sandbox", {}),
    }


def serve(number: object, method: str, params: dict) -> dict:
    match method:
        case "driver.hello":
            while Path(__file__).with_name("mute").exists():
                time.sleep(0.01)
            refuses = Path(__file__).with_name("refuses")
            if refuses.exists():
                raise RefusedError("EnvUnavailable", refuses.read_text())
            leaves = Path(__file__).with_name("leaves")
            if leaves.exists():
                leaves.unlink()
                subprocess.Popen(["sleep", "5"], stdin=subprocess.DEVNULL)
            return {"protocol": "1"}
        case "driver.info":
            while Path(__file__).with_name("silent").exists():
                time.sleep(0.01)
            can = Path(__file__).with_name("can.json")
            can = (
                json.loads(can.read_text())
                if can.exists()
                else ["sweep", "address", "unfenced"]
            )
            schema = {"type": "object", "properties": {}}
            return {"id": "double", "config_schema": schema, "capabilities": can}
        case "env.open":
            return opens(number, params["config"], params["request"])
        case "env.close":
            while Path(__file__).with_name("held").exists():
                time.sleep(0.01)
            return {}
        case "env.sweep":
            return {}
        case "env.address":
            return {"name": "", "zone": params["address"]}
        case "env.unfenced":
            return {"unfenced": params["config"].get("unfenced")}
    raise RefusedError("MethodNotFound", f"There is no method {method}.")


def answers(number: object, method: str, params: dict) -> None:
    try:
        tell({"id": number, "result": serve(number, method, params)})
    except RefusedError as why:
        refuses(number, why)
    except Exception as why:  # noqa: BLE001 -- whatever it is, the call is answered
        traceback.print_exc()
        refuses(number, RefusedError("InternalError", f"{type(why).__name__}: {why}"))


def refuses(number: object, why: RefusedError) -> None:
    data = {"kind": why.kind}
    error = {"code": CODES[why.kind], "message": str(why), "data": data}
    tell({"id": number, "error": error})


def main() -> None:
    with Path(__file__).with_name("heard.jsonl").open("a") as heard:
        for line in sys.stdin:
            message = json.loads(line)
            heard.write(json.dumps({"pid": os.getpid(), **message}) + "\n")
            heard.flush()
            params = message.get("params", {})
            if message["method"] == "rpc.cancel":
                if given_up := cancelled.get(params["id"]):
                    given_up.set()
                continue
            number = message["id"]
            cancelled[number] = threading.Event()
            given = (number, message["method"], params)
            threading.Thread(target=answers, args=given, daemon=True).start()
    closing = Path(__file__).with_name("closing")
    if closing.exists():
        closing.with_name("began").touch()
        while closing.exists():
            time.sleep(0.01)
        closing.with_name("closed").touch()


if __name__ == "__main__":
    main()
