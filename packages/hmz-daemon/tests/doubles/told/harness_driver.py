"""A format 1 harness driver that answers what the files beside it say, and takes no turn.

- `info.json`: its `driver.info`. An `info.wait` beside it holds the answer back until it is gone.
- `models.json`: the models of each account by its name, "" for the machine's own: a list, null
  for an endpoint that did not answer, or text for a CLI that would not say. An account it does not
  name is asked in vain. A `<name>.wait` beside it holds the answer back until it is gone.
- `sessions.json`: the sessions people had of it that a chat can be made of.
- `unusable.json`: the names of the accounts no turn runs under.
- `missing`: there while what the driver needs is not installed.
- `fails.json`: what each `install.check` to come does in place of answering, the first of them
  taken off by it: `die`, `hang` until its input ends, or `refuse`.

Every message heard is kept in `heard.jsonl`.
"""

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent


def said(name: str, otherwise: object) -> object:
    at = HERE / name
    return json.loads(at.read_text()) if at.exists() else otherwise


class RefusedError(Exception):
    def __init__(self, code: int, kind: str, why: str) -> None:
        super().__init__(why)
        self.error = {"code": code, "message": why, "data": {"kind": kind}}


def fails() -> None:
    left = said("fails.json", [])
    if not left:
        return
    how, *left = left
    (HERE / "fails.json").write_text(json.dumps(left))
    if how == "refuse":
        raise RefusedError(502, "HarnessUnrecoverable", "It cannot be told.")
    if how == "hang":
        sys.stdin.buffer.read()
    os._exit(3)


def serve(method: str, params: dict) -> object:
    match method:
        case "driver.hello":
            return {"protocol": "1", "starts": "owner"}
        case "driver.info":
            while (HERE / "info.wait").exists():
                time.sleep(0.01)
            info = said("info.json", None)
            if info is None:
                raise RefusedError(502, "HarnessUnrecoverable", "It cannot be loaded.")
            return info
        case "account.check":
            return {
                "usable": params["account"]["name"] not in said("unusable.json", [])
            }
        case "install.check":
            fails()
            here = not (HERE / "missing").exists()
            return {"installed": here, "missing": "" if here else "it", "ready": here}
        case "agent.check":
            held = {"holder": "native", "why": ""}
            answer = {"counting": "exact", "uncounted": "", "unheld": ""}
            return {**answer, "prediction": held}
        case "models.list":
            name = params["account"]["name"] if params["account"] else ""
            while (HERE / f"{name}.wait").exists():
                time.sleep(0.01)
            found = said("models.json", {}).get(name, "It is not signed in.")
            if isinstance(found, str):
                raise RefusedError(403, "HarnessRefused", found)
            return {"models": found}
        case "sessions.adopt.list":
            return {"sessions": said("sessions.json", [])}
    raise RefusedError(-32601, "MethodNotFound", f"There is no method {method}.")


def main() -> None:
    with (HERE / "heard.jsonl").open("ab", buffering=0) as heard:
        for line in sys.stdin.buffer:
            heard.write(line)
            message = json.loads(line)
            if "id" not in message:
                continue
            answer = {"jsonrpc": "2.0", "id": message["id"]}
            try:
                answer["result"] = serve(message["method"], message.get("params", {}))
            except RefusedError as why:
                answer["error"] = why.error
            sys.stdout.write(json.dumps(answer) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
