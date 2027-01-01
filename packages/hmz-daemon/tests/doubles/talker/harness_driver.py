"""The double beside this one, put here as `base.py`, with conversations that last.

Every prompt of a conversation is kept in a file of the run's own, which carrying it on reads back.
What its prompts say beside what the double's do:

- `recall` answers every prompt of the conversation so far.
- `where` answers the directory it works in.
- `tool <name> <argument>...` calls a tool of its PATH, and answers what it printed.
- `told <name>` answers a variable of its environment.
- `starts` has its owner start a program for it, and answers what puts up its fence, or why it was
  not started.
- `die <name>` ends its process in the middle of the turn, and leaves a file `~/.talker/<name>`.
- `leave` takes no word, is answered once there is no file `~/.talker/busy`, and then its process
  ends, whose pid is in `~/.talker/pid`.
- `fails <kind> <why>` waits to be told a word, and fails before its conversation is named, as one
  that no agent was given.
- `lost <why>` fails as a conversation that cannot go on, before it is named, where it is the first
  turn of one carried on.
- `title ...` or a prompt for a title is answered with a title, or with what a file
  `~/.talker/title` holds, once there is no file `~/.talker/titling`.

It takes `/model` and `/effort` itself, unless its model is `fixed`, waiting to be told a word or
stopped before it is moved to the model `slow`; refuses to be opened at the
model `none`, or while there is a file `~/.talker/shut`; at the model `loose` holds nothing to
`read-only`; and at the model `gone` takes no turn, as one that was retired. While there is a file
`~/.talker/slow` it opens no conversation, and while there is one `~/.talker/mute` it lists no
commands, until that is gone. While there is one `~/.talker/sole` it makes no copy of a
conversation, and so carries none on, as a harness of Humanize's own that cannot is refused; nor is
one of a process that is gone at its place. While there is one `~/.talker/once` it says of itself
that it goes on with none of such a process. While there is one `~/.talker/cli` it is a CLI, whose
program is `talker`, or whose package is, where there is one `~/.talker/packaged`; and one
`~/.talker/missing` has something it needs be missing. While there is one `~/.talker/plain` it lists
neither `/model` nor `/effort`, and while there is one `~/.talker/unread` it cannot say what
sessions it had. While there is one `~/.talker/down` every turn fails before its conversation is
named, and while there is one `~/.talker/deaf` no turn that begins takes a word. While there is one
`~/.talker/early` it puts no word into a turn, and refuses each with what that file holds. While
there is one `~/.talker/unsure` it does not say whether it can hold an agent to its permission, and
while there is one `~/.talker/native` it says that its own sandbox does.
While there is one `~/.talker/holds` every turn waits to be told a word or stopped, whatever it is
given: before its conversation is named, where that file says `early`.

A copy of it under another id keeps its home and what it is told by that id.

While there is one `~/.talker/stale` a conversation carried on takes no first turn. What
`~/.talker/named` says is a skill of its own as well. While there is one `~/.talker/calls` it runs a
`!` command itself, and a `!!` one, whose output it says nothing of to its model.
"""

import json
import os
import shlex
import sys
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

import base

#: What its manifest calls it.
NAME = tomllib.loads(Path(__file__).with_name("hmz.toml").read_text())["id"]
HOME = Path.home() / f".{NAME}"


#: The sessions whose process ends once their commands were listed, the last its owner asks.
leaving: set[str] = set()


def waits(name: str) -> None:
    """Waits for as long as a file is there."""
    while (HOME / name).exists():
        time.sleep(0.02)


def early() -> str:
    """What each word is refused with, or "", though the file may go as it is looked for."""
    try:
        return (HOME / "early").read_text()
    except FileNotFoundError:
        return ""


def keeps(session: dict[str, Any], prompts: list[str]) -> None:
    """Writes prompts down, where the session is one to be kept."""
    if session["sessions"] is None:
        return
    log = Path(session["sessions"], NAME, "logs", f"{session['conversation']}.jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as kept:
        kept.writelines(f"{json.dumps({'prompt': one})}\n" for one in prompts)


def natives() -> dict[str, Any]:
    def entry(sigil: str, name: str, how: str) -> dict[str, str]:
        return {"sigil": sigil, "name": name, "about": f"It is to {how}.", "how": how}

    named = HOME / "named"
    both = [entry("$", named.read_text(), "pass")] if named.exists() else []
    sets = [] if (HOME / "plain").exists() else ["model", "effort"]
    shell = [entry("!", "", "emulate")]
    if (HOME / "calls").exists():
        shell = [entry("!", name, "call") for name in ("", "!")]
    return {
        "commands": [
            *both,
            entry("/", "echo", "pass"),
            *(entry("/", name, "call") for name in sets),
            entry("/", "login", "refuse"),
            entry("$", "skill", "pass"),
            *shell,
        ]
    }


INSTALL = {"requirement": "", "programless": True}


def info() -> dict[str, Any]:
    profile = {
        "name": NAME,
        "aliases": [NAME, "tlk"],
        "home_var": f"{NAME.upper()}_HOME",
        "home_dir": f".{NAME}",
        "logs": ["logs/*.jsonl"],
        "sessions": ["logs/*"],
        # A Mac supervises none, and its sessions are then where it is told to write them. Elsewhere
        # it is supervised, as most harnesses are.
        "told": sys.platform == "darwin",
        "efforts": ["high", "low"],
        "forks": not (HOME / "sole").exists(),
        "resumes": not (HOME / "once").exists(),
    }
    package = NAME if (HOME / "packaged").exists() else ""
    return {
        "profile": profile,
        "models": None,
        "accounts": None,
        "mirror": None,
        "adoption": {"carried": True, "package": package},
        "tally": None,
        "install": None if (HOME / "cli").exists() else INSTALL,
        "traces": True,
        "skills": False,
    }


def adoptable(home: Path, workspace: str) -> list[dict[str, Any]]:
    found = []
    for log in sorted(home.glob("logs/*.jsonl")):
        first = json.loads(log.read_text().splitlines()[0])
        if first.get("cwd") != workspace:
            continue
        said = {"title": "", "model": "", "ident": log.stem, "log": str(log), **first}
        found.append({"began": 1.5, "updated": log.stat().st_mtime, **said})
    return found


def collected(home: Path, named: list[str]) -> list[dict[str, Any]]:
    """The sessions asked for: a turn of half a second for each prompt, a second apart."""
    found = []
    for log in sorted(home.glob("logs/*.jsonl")):
        key = f"{NAME}:{log.stem}"
        if key not in named:
            continue
        lines = [json.loads(one) for one in log.read_text().splitlines()]
        turns = [
            {
                "category": "turn", "name": f"turn {n}", "start": n + 0.0, "end": n + 0.5,
                "args": {"prompt": one["prompt"]},
            }
            for n, one in enumerate((one for one in lines if "prompt" in one), start=1)
        ]  # fmt: skip
        found.append({
            "key": key, "backend": NAME, "ident": log.stem, "label": "main", "title": "",
            "args": {"model": "m"}, "actions": turns,
        })  # fmt: skip
    return found


def unheld(params: dict[str, Any]) -> str:
    """Why nothing holds an agent to its permission, or ""."""
    held = params["permission"]["preset"] != "read-only"
    loose = params["agent"]["model"] == "loose"
    return "Nothing holds it to read-only." if loose and not held else ""


def carried_on(params: dict[str, Any]) -> None:
    """Refuses to go on with a conversation of a process that is gone where none is."""
    if params.get("regain") and (HOME / "sole").exists():
        raise base.RefusedError("SessionError", "nothing of it is kept")
    if params.get("regain") and (HOME / "once").exists():
        raise base.unsupported("talker cannot go on with a session")


def opened(params: dict[str, Any]) -> dict[str, Any]:
    agent = params["agent"]
    if agent["model"] == "none":
        raise base.RefusedError("HarnessUnrecoverable", "There is no such model.")
    if (HOME / "shut").exists():
        raise base.RefusedError("HarnessUnrecoverable", "It is shut.")
    if why := unheld(params):
        raise base.RefusedError("HarnessUnrecoverable", why)
    session = {
        "agent": dict(agent),
        "turns": 0,
        "sessions": params["sessions"],
        "placement": params["placement"],
        "runs": params["runs"],
        "conversation": f"conversation-{params['session_id'][:8]}",
        "said": [],
        "carries": params.get("carry_on") is not None,
    }
    if (kept := params.get("carry_on")) is not None:
        log = Path(kept["at"], "logs", f"{kept['id']}.jsonl")
        if not log.is_file():
            raise base.RefusedError("SessionError", "nothing of it is kept")
        lines = [json.loads(one) for one in log.read_text().splitlines()]
        session["said"] = [one["prompt"] for one in lines if "prompt" in one]
        if params.get("regain"):
            session["conversation"] = kept["id"]
    base.sessions[params["session_id"]] = session
    return {}


def serve(number: object, method: str, params: dict[str, Any]) -> dict[str, Any]:
    match method:
        case "driver.info":
            return info()
        case "install.check":
            missing = "a part" if (HOME / "missing").exists() else ""
            return {"installed": not missing, "missing": missing, "ready": True}
        case "sessions.adopt.list":
            if (HOME / "unread").exists():
                raise base.RefusedError("HarnessUnrecoverable", "It cannot be read.")
            return {"sessions": adoptable(Path(params["home"]), params["workspace"])}
        case "traces.collect":
            return {"sessions": collected(Path(params["home"]), params["sessions"])}
        case "agent.check":
            waits("unsure")
            counted = {"counting": "exact", "uncounted": "", "unheld": unheld(params)}
            holds = (
                {"holder": "native", "why": ""} if (HOME / "native").exists() else None
            )
            return {**counted, "prediction": holds}
        case "session.open":
            carried_on(params)
            waits("slow")
            return opened(params)
        case "session.move":
            session = base.sessions[params["session_id"]]
            if params["placement"]["workdir"].endswith("refused"):
                raise base.RefusedError("UnsupportedOperation", "It works not there.")
            session["placement"], renamed = (
                params["placement"],
                base.host.renames(params),
            )
            if renamed:
                # Its next turn is the first of a copy, which what was said comes along in.
                session |= {"conversation": f"{session['conversation']}-on", "turns": 0}
            session["runs"] = params["runs"]
            return {"renamed": renamed}
        case "session.natives":
            if params["session_id"] in leaving:
                threading.Timer(0.2, os._exit, (3,)).start()
            waits("mute")
            return natives()
        case "turn.steer":
            waits("landing")
            if why := early():
                raise base.RefusedError("SessionError", "Not yet.", refusal=why)
    return served(number, method, params)


def turned(session: dict[str, Any], whose: tuple[str, str], prompt: str) -> object:
    if session["agent"]["model"] == "gone":
        raise base.RefusedError("ModelUnavailable", "It was retired.")
    does, _, rest = prompt.partition(" ")
    if does in ("/model", "/effort") and not rest:
        return f"runs {session['agent'][does[1:]]}"
    if does in ("/model", "/effort"):
        if session["agent"]["model"] == "fixed":
            raise base.RefusedError("HarnessRefused", "It keeps its model.")
        if rest == "slow":
            base.turned(*whose, "wait", base.going[whose])
        if rest:
            session["agent"][does[1:]] = rest
        return f"now {session['agent'][does[1:]]}"
    if does == "recall":
        return "\n".join(session["said"])
    if does == "die" and rest:
        HOME.mkdir(exist_ok=True)
        (HOME / rest).touch()
        os._exit(3)
    if does == "leave":
        base.deaf.add(whose)
        HOME.mkdir(exist_ok=True)
        (HOME / "pid").write_text(str(os.getpid()))
        waits("busy")
        leaving.add(whose[0])
        return "gone"
    if does == "starts":
        said = base.owned(whose[0], "process.start", {"argv": ["true"]})
        return said["why"] if "refused" in said else (said["holder"] or {})["backend"]
    if does == "where":
        return session["placement"]["workdir"]
    if does == "told":
        return os.environ.get(rest, "unset")
    if does == "tool":
        name, *argv = shlex.split(rest)
        call = {"mode": "cli", "tool": name, "argv": argv}
        ids = {"session_id": whose[0], "turn_id": whose[1]}
        said = base.ask("tool.invoke", **ids, call=call)
        return f"{said['code']} {said['out']}{said['err']}"
    if prompt.startswith("Title this conversation"):
        waits("titling")
        title = HOME / "title"
        said = title.read_text() if title.exists() else 'Title: "A Generated Title."'
        if said == "fail":
            raise base.RefusedError("HarnessUnrecoverable", "It has no title.")
        return said
    return base.turned(*whose, prompt, base.going[whose])


def begins(whose: tuple[str, str]) -> None:
    if (HOME / "deaf").exists():
        base.deaf.add(whose)


def start(number: object, params: dict[str, Any]) -> dict[str, Any]:
    session = base.sessions[params["session_id"]]
    whose = (params["session_id"], params["turn_id"])
    try:
        if session["carries"] and (HOME / "elsewhere").exists():
            raise base.RefusedError("SessionError", "It is already in use.")
        if session["carries"] and (HOME / "missing").exists():
            why = "nothing of it is kept"
            raise base.RefusedError("SessionError", why, lost=True)
        if session["carries"] and not session["turns"] and (HOME / "stale").exists():
            raise base.RefusedError("SessionError", "It is stale.")
        if (HOME / "down").exists():
            raise base.RefusedError("HarnessRefused", "It is down.")
        holds = (HOME / "holds").read_text() if (HOME / "holds").exists() else None
        if holds == "early" and base.going[whose].get() is None:
            raise base.RefusedError("Cancelled", "The turn was interrupted.")
        does, _, rest = params["prompt"].partition(" ")
        if does == "lost" and not session["turns"] and session["said"]:
            raise base.RefusedError("SessionError", rest)
        if does == "fails":
            if base.going[whose].get() is None:
                raise base.RefusedError("Cancelled", "The turn was interrupted.")
            kind, _, why = rest.partition(" ")
            raise base.RefusedError(kind, why)
        session["turns"] += 1
        if session["turns"] == 1:
            keeps(session, session["said"])
            named = session["conversation"]
            base.ask("session.record", session_id=whose[0], conversation=named)
        text = turned(session, whose, "wait" if holds == "" else params["prompt"])
        session["said"].append(params["prompt"])
        keeps(session, [params["prompt"]])
        model, effort = session["agent"]["model"], session["agent"]["effort"]
        spent = {"kinds": {"input": 10, "output": 3}}
        charge = {"models": {model: spent}, "counting": "exact", "billing": "metered"}
        ids = {"session_id": whose[0], "turn_id": whose[1]}
        base.tell({"method": "turn.usage", "params": {**ids, **charge}})
        return {"text": text, "model": model, "effort": effort}
    finally:
        base.going.pop(whose, None)
        base.turns.pop(number, None)


served, base.serve, base.start = base.serve, serve, start
base.begins = begins
base.host.forks = lambda: not (HOME / "sole").exists()
base.host.counting = "exact"

if __name__ == "__main__":
    base.main()
