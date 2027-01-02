"""A format 1 harness driver that only says what its harness is: where it writes its logs."""

import json
import sys

PROFILE = {
    "name": "logger",
    "aliases": ["logger", "lgr"],
    "home_var": "LOGGER_HOME",
    "home_dir": ".logger",
    "logs": ["projects/*/{ident}.jsonl", "projects/*/{ident}/inner/**/*.jsonl"],
    "efforts": [],
}
LACKED = ("models", "accounts", "mirror", "adoption", "tally", "install")
INFO = {
    "profile": PROFILE,
    **dict.fromkeys(LACKED),
    "traces": False,
    "skills": False,
}
ANSWERS = {"driver.hello": {"protocol": "1", "starts": "owner"}, "driver.info": INFO}

for line in sys.stdin.buffer:
    message = json.loads(line)
    if "id" not in message:
        continue
    said = {"jsonrpc": "2.0", "id": message["id"]}
    if message["method"] in ANSWERS:
        said["result"] = ANSWERS[message["method"]]
    else:
        why = f"There is no method {message['method']}."
        data = {"kind": "MethodNotFound"}
        said["error"] = {"code": -32601, "message": why, "data": data}
    sys.stdout.write(json.dumps(said) + "\n")
    sys.stdout.flush()
