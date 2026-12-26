"""A format 1 harness driver whose agent does what the first word of its prompt says.

- `echo <text>` answers the text.
- `ask <question>|<option>...` puts a question to the person, and answers what they said.
- `wait` answers the first word put into the turn, and nothing before.
- `big <n>` answers n letters, by reference where they would not fit a line.
- `fail <kind> <why>` fails the turn.
- `die` ends the process.

Any other prompt is answered with itself. Every message heard is kept in `heard.jsonl` beside this
file.
"""

import base64
import hashlib
import itertools
import json
import os
import queue
import sys
import threading
from pathlib import Path

LONGEST = 16_777_216
CHUNK = 1 << 20

out = sys.stdout.buffer
writing = threading.Lock()
numbers = itertools.count(1)
asked: dict[str, queue.Queue] = {}
sessions: dict[str, dict] = {}
going: dict[tuple[str, str], queue.Queue] = {}
#: Which turn each turn.start still unanswered is of, by the id of the call.
turns: dict[object, tuple[str, str]] = {}


class RefusedError(Exception):
    def __init__(self, kind: str, why: str, **fields: object) -> None:
        super().__init__(why)
        self.data = {"kind": kind, **fields}


def tell(message: dict) -> None:
    line = json.dumps(
        {"jsonrpc": "2.0", **message}, separators=(",", ":"), ensure_ascii=False
    )
    with writing:
        out.write(line.encode() + b"\n")
        out.flush()


def ask(method: str, **params: object) -> dict:
    """Calls the owner, and waits for what it answers."""
    number = f"d{next(numbers)}"
    asked[number] = queue.Queue()
    tell({"id": number, "method": method, "params": params})
    answer = asked[number].get()
    del asked[number]
    if "error" in answer:
        raise RefusedError("InternalError", answer["error"]["message"])
    return answer["result"]


def kept(text: str) -> object:
    """A string as it is said on a line: itself, or a reference to it."""
    data = text.encode()
    if len(data) < LONGEST // 2:
        return text
    digest = hashlib.sha256(data).hexdigest()
    blob = ask("blob.create", size=len(data), sha256=digest)["id"]
    for at in range(0, len(data), CHUNK):
        some = base64.b64encode(data[at : at + CHUNK]).decode()
        ask("blob.write", blob=blob, offset=at, data=some)
    return {"$blob": {"id": blob, "size": len(data), "sha256": digest}}


def turned(session_id: str, turn_id: str, prompt: str, words: queue.Queue) -> object:
    whose = {"session_id": session_id, "turn_id": turn_id}

    def says(kind: str, text: str) -> None:
        tell({"method": "turn.event", "params": {**whose, "kind": kind, "text": text}})

    does, _, rest = prompt.partition(" ")
    if does == "die":
        os._exit(3)
    if does == "fail":
        kind, _, why = rest.partition(" ")
        raise RefusedError(kind, why)
    if does == "ask":
        question, *options = rest.split("|")
        says("asks", question)
        moment = {"hook": "ask_user", "question": question, "options": options}
        answer = ask("hook.invoke", **whose, moment=moment)["answer"]
        text = f"answered {answer}"
    elif does == "wait":
        says("text", "waiting")
        word = words.get()
        if word is None:
            raise RefusedError("Cancelled", "The turn was interrupted.", said="waiting")
        says("took", word)
        text = f"heard {word}"
    elif does == "big":
        text = "x" * int(rest)
    else:
        text = rest if does == "echo" else prompt
        says("text", text)
    return kept(text)


def serve(number: object, method: str, params: dict) -> dict:
    match method:
        case "driver.hello":
            return {"protocol": "1"}
        case "driver.prepare":
            return {}
        case "agent.check":
            if params["agent"]["model"] == "gone":
                raise RefusedError("HarnessUnrecoverable", "There is no model gone.")
            unheld = "" if params["probe"] else "It was not asked."
            held = {"holder": "native", "why": params["permission"]["preset"]}
            counted = {
                "counting": "accounted",
                "uncounted": params["agent"]["strictness"],
            }
            return {**counted, "unheld": unheld, "prediction": held}
        case "session.open":
            sessions[params["session_id"]] = {"agent": params["agent"], "turns": 0}
            return {}
        case "session.natives":
            about = {"about": "Says what it is told.", "how": "pass"}
            return {"commands": [{"sigil": "/", "name": "echo", **about}]}
        case "session.close":
            sessions.pop(params["session_id"], None)
            return {}
        case "turn.steer":
            words = going.get((params["session_id"], params["turn_id"]))
            if words is None:
                raise RefusedError(
                    "SessionError", "That turn is over.", refusal="no-turn"
                )
            words.put(params["text"])
            return {}
        case "turn.start":
            return start(number, params)
    raise RefusedError("MethodNotFound", f"There is no method {method}.")


def start(number: object, params: dict) -> dict:
    session = sessions[params["session_id"]]
    whose = (params["session_id"], params["turn_id"])
    words = going[whose]
    session["turns"] += 1
    try:
        if session["turns"] == 1:
            conversation = f"conversation-{params['session_id'][:8]}"
            holder = {"kind": "none", "limitations": []}
            named = {"conversation": conversation, "holder": holder}
            ask("session.record", session_id=params["session_id"], **named)
        text = turned(*whose, params["prompt"], words)
        model, effort = session["agent"]["model"], session["agent"]["effort"]
        spent = {"kinds": {"input": 10, "output": 3}}
        charge = {"models": {model: spent}, "counting": "exact", "billing": "metered"}
        ids = {"session_id": params["session_id"], "turn_id": params["turn_id"]}
        tell({"method": "turn.usage", "params": {**ids, **charge}})
        return {"text": text, "model": model, "effort": effort}
    finally:
        going.pop(whose, None)
        turns.pop(number, None)


CODES = {
    "MethodNotFound": -32601,
    "InternalError": -32603,
    "Cancelled": -32800,
    "HarnessThrottled": 503,
    "HarnessRefused": 403,
    "HarnessUnrecoverable": 502,
    "SessionError": 409,
}


def answers(number: object, method: str, params: dict) -> None:
    try:
        tell({"id": number, "result": serve(number, method, params)})
    except RefusedError as why:
        code = CODES[why.data["kind"]]
        tell(
            {
                "id": number,
                "error": {"code": code, "message": str(why), "data": why.data},
            }
        )


def main() -> None:
    with Path(__file__).with_name("heard.jsonl").open("ab", buffering=0) as heard:
        for line in sys.stdin.buffer:
            heard.write(line)
            message = json.loads(line)
            if "method" not in message:
                asked[message["id"]].put(message)
                continue
            params = message.get("params", {})
            if message["method"] == "rpc.cancel":
                if whose := turns.get(params["id"]):
                    going[whose].put(None)
                continue
            number = message["id"]
            if message["method"] == "turn.start":
                # Known before the next line is read, which may be about it.
                turns[number] = whose = (params["session_id"], params["turn_id"])
                going[whose] = queue.Queue()
            given = (number, message["method"], params)
            threading.Thread(target=answers, args=given, daemon=True).start()


if __name__ == "__main__":
    main()
