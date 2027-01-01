"""A format 1 harness driver that takes no turn, and reads logs.

A log is `logs/<id>.json` under the CLI's home: one session, as `traces.collect` answers it. What a
row of `rows/<id>.jsonl` spent is the entry it is. Every message heard is kept in `heard.jsonl`
beside this file.
"""

import json
import sys
from pathlib import Path

PROFILE = {
    "name": "logged",
    "aliases": ["logged"],
    "home_var": "LOGGED_HOME",
    "home_dir": ".logged",
    "logs": ["rows/{ident}.jsonl"],
    "efforts": [],
}
INFO = {
    "profile": PROFILE,
    "tally": {"kinds": [["input", "in"], ["output", "out"]], "everywhere": False},
    "traces": True,
    "skills": False,
    **dict.fromkeys(("models", "accounts", "mirror", "adoption", "install")),
}


def collected(params: dict) -> list[dict]:
    """The sessions asked for, and every one started under one of them."""
    named, (since, until) = params["sessions"], params["window"]
    logs = (Path(params["home"]) / "logs").glob("*.json")
    held = {one["key"]: one for one in (json.loads(at.read_text()) for at in logs)}

    def wanted(one: dict) -> bool:
        over = held.get(one.get("parent"))
        return one["key"].startswith(tuple(named)) or (
            over is not None and wanted(over)
        )

    found = [held[key] for key in sorted(held) if named is None or wanted(held[key])]
    for one in found:
        one["actions"] = [
            action for action in one["actions"] if since <= action["start"] <= until
        ]
    return found


def serve(method: str, params: dict) -> dict | None:
    match method:
        case "driver.hello":
            return {"protocol": "1", "starts": "owner"}
        case "driver.info":
            return INFO
        case "traces.collect":
            return {"sessions": collected(params)}
        case "tally.parse":
            return {"entries": params["rows"]}
    return None


def main() -> None:
    with Path(__file__).with_name("heard.jsonl").open("ab", buffering=0) as heard:
        for line in sys.stdin.buffer:
            heard.write(line)
            message = json.loads(line)
            if "id" not in message or "method" not in message:
                continue
            said = serve(message["method"], message.get("params", {}))
            answer = {"jsonrpc": "2.0", "id": message["id"], "result": said}
            if said is None:
                del answer["result"]
                why = f"There is no method {message['method']}."
                data = {"kind": "MethodNotFound"}
                answer["error"] = {"code": -32601, "message": why, "data": data}
            sys.stdout.write(json.dumps(answer) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
