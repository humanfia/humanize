"""The double `harness`, put here as `base.py`, whose agent does what the scripts put to it say.

A text holds one as `#<id> {...}`, whose members are, of the one a turn begins with:

- `lasts`, how many milliseconds the turn takes its words for, and `deaf` where it takes none.
- `how` it ends: `end`; `fail`, refused by its CLI; `lost`, its conversation gone; `die`, its
  process with it; or `mute`, refused before anything is heard of it, where it is no first turn of
  a conversation.
- `flood`, how many texts of 250 000 letters are said first, and `asks`, what the person is asked.
  No more than `AHEAD` of them are said before whoever is to keep up has taken them, each of which
  is a byte of the file `taken` beside this one.

And of one put into a turn, `word`: `take`; `silent`, never said to be taken; `early`, refused once
as said between turns; `refuse`, refused once as one the harness will not have; `nowhere`, as one it
has nowhere to put; or `slow`, taken after `late` milliseconds.

`told.jsonl` beside this file says what the agent was given, as it is: `{"how": "prompt"|"word",
"pid", "session", "turn", "ids", "text"}`, and `{"how": "died"}` as its process ends, after which
that one notes nothing. While there is a file `still` there, no turn ends by itself. A text that
holds no script is answered with itself.
"""

import json
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any

import base

HERE = Path(__file__).parent
SCRIPT = re.compile(r"#([\w.-]+) (\{[^{}]*\})")

Whose = tuple[str, str]

#: How many texts of a flood may wait to be taken: far less than a host keeps.
AHEAD = 16

#: Held as the agent is given anything, a turn is over, or its process ends.
deciding = threading.Lock()
#: Whether each turn that has begun takes a word.
hearing: dict[Whose, bool] = {}
#: The scripts refused once already.
refused: set[str] = set()


def notes(how: str, whose: Whose, text: str) -> None:
    ids = [one for one, _ in SCRIPT.findall(text)]
    of = {"pid": os.getpid(), "session": whose[0], "turn": whose[1]}
    said = {"how": how, **of, "ids": ids, "text": text}
    with (HERE / "told.jsonl").open("ab", buffering=0) as told:
        told.write(json.dumps(said).encode() + b"\n")


def script(text: str) -> tuple[str, dict[str, Any]] | None:
    found = SCRIPT.search(text)
    return (found[1], json.loads(found[2])) if found else None


def says(whose: Whose, kind: str, text: str) -> None:
    ids = {"session_id": whose[0], "turn_id": whose[1]}
    base.tell({"method": "turn.event", "params": {**ids, "kind": kind, "text": text}})


def once(ident: str, kind: str, why: str, **fields: object) -> None:
    """Refuses a script the first time it is heard."""
    if ident not in refused:
        refused.add(ident)
        raise base.RefusedError(kind, why, **fields)


def steered(whose: Whose, text: str) -> dict[str, Any]:
    ident, does = script(text) or ("", {})
    match does.get("word"):
        case "slow":
            time.sleep(does["late"] / 1000)
        case "early":
            once(ident, "SessionError", "It has none open.", refusal="between-turns")
        case "refuse":
            once(ident, "HarnessRefused", "Not that.")
        case "nowhere":
            once(ident, "UnsupportedOperation", "It has nowhere to put it.")
    with deciding:
        words = base.going.get(whose)
        if words is None:
            raise base.RefusedError("SessionError", "It is over.", refusal="no-turn")
        if not hearing.get(whose):
            raise base.RefusedError("SessionError", "Not now.", refusal="between-turns")
        notes("word", whose, text)
        words.put(text)
    return {}


def serve(number: object, method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "turn.steer":
        return steered((params["session_id"], params["turn_id"]), params["text"])
    return served(number, method, params)


def hears(whose: Whose, words: queue.Queue, lasts: float) -> None:
    """Takes the words of a turn until it is over, or cut off."""
    until = time.monotonic() + lasts / 1000
    while time.monotonic() < until or (HERE / "still").exists():
        try:
            word = words.get(timeout=0.005)
        except queue.Empty:
            continue
        if word is None:
            raise base.RefusedError("Cancelled", "It was interrupted.", said="on it")
        if (script(word) or ("", {}))[1].get("word") != "silent":
            says(whose, "took", word)


def is_given(session: str, does: dict[str, Any]) -> bool:
    """Whether the agent has a turn from its beginning, as it does the first of a conversation."""
    return does["how"] != "mute" or base.sessions[session].get("turns", 0) <= 1


def start(number: object, params: dict[str, Any]) -> dict[str, Any]:
    whose, prompt = (params["session_id"], params["turn_id"]), params["prompt"]
    found = None if "<user_question>" in prompt else script(prompt)
    base.sessions[whose[0]]["turns"] += 1
    if found and is_given(whose[0], found[1]):
        with deciding:
            notes("prompt", whose, prompt)
    base.sessions[whose[0]]["turns"] -= 1
    return started(number, params)


def turned(session: str, turn: str, prompt: str, words: queue.Queue) -> object:
    whose = (session, turn)
    if "<user_question>" in prompt or (found := script(prompt)) is None:
        return was(session, turn, prompt, words)
    ident, does = found
    if does["how"] == "mute" and not is_given(session, does):
        raise base.RefusedError("SessionError", "It will not begin.")
    hearing[whose] = not does.get("deaf")
    try:
        says(whose, "text", f"on {ident}")
        for count in range(does.get("flood", 0)):
            while (HERE / "taken").stat().st_size + AHEAD <= count:
                time.sleep(0.005)
            says(whose, "text", "x" * 250_000)
        if question := does.get("asks"):
            says(whose, "asks", question)
            moment = {
                "hook": "ask_user",
                "question": question,
                "options": ["yes", "no"],
            }
            ids = {"session_id": session, "turn_id": turn}
            answer = base.ask("hook.invoke", **ids, moment=moment)["answer"]
            says(whose, "text", f"answered {answer}")
        hears(whose, words, does["lasts"])
    finally:
        with deciding:
            del hearing[whose]
    match does["how"]:
        case "die":
            with deciding:
                notes("died", whose, "")
                os._exit(3)
        case "fail":
            raise base.RefusedError("HarnessRefused", "It would not.")
        case "lost":
            raise base.RefusedError("SessionError", "It is gone.")
    return f"done {ident}"


served, base.serve = base.serve, serve
was, base.turned = base.turned, turned
started, base.start = base.start, start

if __name__ == "__main__":
    base.main()
