"""A format 1 harness driver whose agent does what the first word of its prompt says.

- `echo <text>` answers the text.
- `ask <question>|<option>...` puts a question to the person, and answers what they said.
- `wait` answers the first word put into the turn, and nothing before.
- `big <n>` answers n letters, by reference where they would not fit a line.
- `fail <kind> <why>` fails the turn.
- `die` ends the process.
- `do <json>` takes the steps of a list, one after the other. A list of lists has one for each time
  the prompt is heard, in whatever process, the last again after that; an object has either for
  each harness, by its id. Whatever goes with it in the prompt is passed over. A step is an object
  of:
  - `say`, `text` as it is said, or `event`, any kind of it, with its `text` and `whose`;
  - `charge`, what the attempt has spent in all: `{model: kinds}` or the members of a charge;
  - `late`, the same of the attempt before this one, wherever it was taken in this process;
  - `hook`, a moment put to the owner, or `tool`, a call of a tool: what it answers is said as text;
  - `after`, a moment put to the owner once the turn is over, or `closing`, one put to it while the
    session is being closed;
  - `wait`, for a word put into the turn, which it `took`, with the `notices` it gives where it is
    cut off instead, or `deaf`, for as long, the turn taking
    none from its beginning;
  - `hosted`, a process its CLI is said to run in, `of` this turn or another;
  - `printed`, a line its CLI wrote to its standard error, `of` this turn, another or none, and
    `in` this session or another;
  - `stuck`, for ever, whatever cuts the turn off;
  - `fail`, a kind, with its `why` and the `data` it is said with;
  - `owner`, a method of the owner's that starts something, with its `params`: what it answers, or
    the kind and the words it is refused with, is said as text. The session is this one where none
    is said, and `$home`, `$at` and what `runs` says, as `$given`, stand for what was answered.
    What holds the last program so started is said to hold what is named next;
  - `exits`, for the program that was started last to end, and what it wrote to be said;
  - `die`; and `answer`, with `cut`, `model` and `effort`.

No session is opened while there is a file `held` beside this one, none is kept while there is one
`keeping`, and it says nothing of what it is while there is one `dumb`. Once its input has ended it
reads a file `lingers` there, adds a line to a file `ended` that says how many sessions it still
had, and goes on until no `lingers` is there: then it prints what it read.

Where its manifest names no mixin that forks, no conversation is forked or carried on in a copy. One
is regained where it was had, which a line of `had.jsonl` beside this file says of each. While there
is a file `afar` there, one had on another machine is carried on in no copy, and while there is one
`sole`, none is carried on at all. While there is one `missing`, a session that carries one on finds
that it is not there only as it is to take a turn, and so does a fork of one; where that file names
another, it is left beside this one as that is said. While there is one `elsewhere`, another process
has any that a session carries on. While there is one `uncounted`, each turn says as it opens that
what it spends is not known, as most harnesses' do. One `readies` holds the turn that finds it, and
takes it away, until that is cut off, which its CLI is then asked nothing of; any other that is cut
off before it said what it spent says that it spent nothing. Where its manifest says that it works
in no environment, it runs nowhere it is asked to; where that is left to it, on another machine, it
says what a file `ran` there does of where that was.

Its efforts are those a file `efforts.json` beside this one lists, or four of its own. Its CLI
reports the kinds of token `counts.json` lists, or those it says nothing of.

An agent at the model `refused` cannot be configured, and one at the effort `odd` neither, nor one
at `wild`, which is refused by the name it was given, as the drivers of format 0 refuse one. One at
the model `absent` can be, but its CLI is not installed, as opening a session finds. One at
the model `unfenced` can be, but not held to its permission as a session is opened, nor any where a
session is moved to a directory `unfenced`.

Where a file `starts` is beside this one, it says that its owner starts its CLIs. One `loopback`
has it refuse a session whose CLI its owner put on the machine of its work. What its owner told it
of a session's CLI is kept in `runs.jsonl`, a line each time. While there is one `lists`, the
models it runs are the words that its CLI writes as it is started with what that file says, by its
owner, under the account it is asked for.

Any other prompt is answered with itself. Every message heard is kept in `heard.jsonl` beside this
file. A call the host of the real drivers refuses is refused alike, which is `host.py`'s to say. A
conversation it has named is a file of its own where the run keeps its sessions, and only there can
a copy of it be made.
"""

import base64
import contextlib
import hashlib
import itertools
import json
import os
import queue
import shutil
import sys
import threading
import time
import tomllib
import traceback
import uuid
from pathlib import Path

from host import Host, RefusedError, Session, unsupported

LONGEST = 16_777_216
CHUNK = 1 << 20

out = sys.stdout.buffer
writing = threading.Lock()
numbers = itertools.count(1)
asked: dict[str, queue.Queue] = {}
sessions: dict[str, dict] = {}
going: dict[tuple[str, str], queue.Queue] = {}
#: The sessions closed, some before they were open.
given_up: set[str] = set()
#: The turns that take no word.
deaf: set[tuple[str, str]] = set()
#: The turns its CLI has that nothing was said yet of what they spend, by their id.
silent: dict[str, dict] = {}
#: The question each turn waits for the answer of, by the id of its call.
questions: dict[tuple[str, str], str] = {}
#: Which turn each turn.start still unanswered is of, by the id of the call.
turns: dict[object, tuple[str, str]] = {}


#: What the programs its owner started have written, and how each ended.
wrote: dict[str, dict] = {}
ending = threading.Condition()


def told(method: str, params: dict) -> None:
    """Takes in what its owner says of a program."""
    with ending:
        its = wrote.setdefault(params["process"], {"stdout": b"", "stderr": b""})
        if method == "process.output":
            its[params["stream"]] += base64.b64decode(params["data"])
        else:
            its["ended"] = {"code": params["code"], "signal": params["signal"]}
        ending.notify_all()


def exits(process: str) -> dict:
    with ending:
        ending.wait_for(lambda: "ended" in wrote.get(process, {}))
        its = wrote[process]
    said = {name: its[name].decode(errors="replace") for name in ("stdout", "stderr")}
    return {**its["ended"], **said}


def tell(message: dict) -> None:
    line = json.dumps(
        {"jsonrpc": "2.0", **message}, separators=(",", ":"), ensure_ascii=False
    )
    with writing:
        out.write(line.encode() + b"\n")
        out.flush()


def ask(method: str, stops: tuple[str, str] | None = None, **params: object) -> dict:
    """Calls the owner, and waits for what it answers, or for the turn that it `stops` with."""
    if method == "session.record":
        host.named(str(params["session_id"]))
    number = f"d{next(numbers)}"
    asked[number] = queue.Queue()
    if stops:
        questions[stops] = number
    tell({"id": number, "method": method, "params": params})
    answer = asked[number].get()
    del asked[number]
    if stops:
        del questions[stops]
    if "error" in answer:
        kind = answer["error"].get("data", {}).get("kind")
        if stops and kind == "Cancelled":
            raise RefusedError("Cancelled", "The turn was interrupted.")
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


def charged(whose: dict, spent: dict) -> None:
    if "models" not in spent:
        spent = {"models": spent}
    models = {
        model: said if "kinds" in said else {"kinds": said}
        for model, said in spent["models"].items()
    }
    usual = {"counting": "exact", "billing": "metered"}
    silent.pop(whose["turn_id"], None)
    tell(
        {
            "method": "turn.usage",
            "params": {**whose, **usual, **spent, "models": models},
        }
    )


def steps(script: str, harness: str) -> list[dict]:
    """What a `do` comes to this time it is heard."""
    read, _ = json.JSONDecoder().raw_decode(script)
    if isinstance(read, dict):
        read = read[harness]
    if not read or isinstance(read[0], dict):
        return read
    heard = Path(__file__).with_name("heard.jsonl").read_bytes().splitlines()
    said = [one["params"]["prompt"] for one in map(json.loads, heard) if starts(one)]
    times = sum(1 for one in said if one.partition(" ")[2] == script)
    return read[min(times, len(read)) - 1]


def starts(message: dict) -> bool:
    return message.get("method") == "turn.start"


def filled(said: object, known: dict) -> object:
    """What a call is made with, each `$name` in it what is known by that name."""
    if isinstance(said, dict):
        return {name: filled(one, known) for name, one in said.items()}
    if isinstance(said, list):
        return [filled(one, known) for one in said]
    if isinstance(said, str):
        for name, one in known.items():
            said = said.replace(f"${name}", str(one))
    return said


def owned(session_id: str, method: str, params: dict) -> dict:
    """Has the owner start something for a session, and answers what came of it."""
    session = sessions[session_id]
    known = session.setdefault("known", {})
    runs = {name: one for name, one in (session.get("runs") or {}).items() if one}
    if method in {"process.start", "process.run", "home.open", "work.read"}:
        params = {"session_id": session_id, **params}
    number = f"d{next(numbers)}"
    asked[number] = queue.Queue()
    given = filled(params, {**runs, **known})
    tell({"id": number, "method": method, "params": given})
    answer = asked[number].get()
    del asked[number]
    if why := answer.get("error"):
        return {"refused": why["data"]["kind"], "why": why["message"]}
    known |= {
        name: one for name, one in answer["result"].items() if isinstance(one, str)
    }
    session["holder"] = answer["result"].get("holder") or session.get("holder")
    return answer["result"]


def later(session_id: str, turn_id: str, moment: dict) -> None:
    """Puts a moment to the owner once a turn is over, whatever it answers."""
    while (session_id, turn_id) in going:
        time.sleep(0.001)
    with contextlib.suppress(RefusedError):
        ask("hook.invoke", session_id=session_id, turn_id=turn_id, moment=moment)


def does(session_id: str, turn_id: str, script: str, words: queue.Queue) -> dict:
    """Takes a turn step by step, and answers how it landed."""
    session = sessions[session_id]
    whose = {"session_id": session_id, "turn_id": turn_id}
    before, session["last"] = session.get("last"), turn_id
    said: list[str] = []

    def says(kind: str, text: str, **more: object) -> None:
        if kind == "text":
            said.append(text)
        event = {**whose, "kind": kind, "text": text, **more}
        tell({"method": "turn.event", "params": event})

    listed = steps(script, session["agent"]["harness"])
    if any("deaf" in step for step in listed):
        deaf.add((session_id, turn_id))
    for step in listed:
        match step:
            case {"say": text}:
                says("text", text)
            case {"event": kind, "text": text, **more}:
                says(kind, text, **more)
            case {"charge": spent}:
                charged(whose, spent)
            case {"late": spent}:
                charged({**whose, "turn_id": before}, spent)
            case {"hook": moment}:
                verdict = ask("hook.invoke", **whose, moment=moment)
                says("text", json.dumps(verdict, sort_keys=True))
            case {"after": moment}:
                given = (session_id, turn_id, moment)
                threading.Thread(target=later, args=given, daemon=True).start()
            case {"closing": moment}:
                session.setdefault("closing", []).append((turn_id, moment))
            case {"tool": call}:
                answer = ask("tool.invoke", **whose, call=call)
                says("text", json.dumps(answer, sort_keys=True))
            case {"owner": method, **more}:
                answer = owned(session_id, method, more.get("params", {}))
                says("text", json.dumps(answer, sort_keys=True))
            case {"exits": _}:
                known = session["known"]
                ended = exits(known["process"])
                says("text", json.dumps(ended, sort_keys=True))
            case {"wait": _, **more} | {"deaf": _, **more}:
                word = words.get()
                if word is None:
                    for one in more.get("notices", []):
                        says("notice", one)
                    text = "\n".join(said)
                    raise RefusedError(
                        "Cancelled", "The turn was interrupted.", said=text
                    )
                says("took", word)
            case {"hosted": pid, **of}:
                said_of = {**whose, "turn_id": of.get("of", turn_id), "pid": pid}
                tell({"method": "turn.process", "params": said_of})
            case {"printed": text, **where}:
                printed = {
                    "session_id": where.get("in", session_id),
                    "turn_id": where.get("of", turn_id),
                    "text": text,
                }
                tell({"method": "turn.printed", "params": printed})
            case {"forgets": _}:
                session["unnamed"] = True
            case {"stuck": _}:
                threading.Event().wait()
            case {"fail": kind, "why": why, **data}:
                raise RefusedError(kind, why, **data.get("data", {}))
            case {"die": _}:
                os._exit(3)
            case {"answer": text, **landed}:
                return {"text": text, **landed}
            case _:
                raise RefusedError("InternalError", f"There is no step {step}.")
    return {"text": "\n".join(said)}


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
        given = ask("hook.invoke", (session_id, turn_id), **whose, moment=moment)
        answer = given["answer"]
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


def checked(agent: dict) -> None:
    if agent["model"] == "refused" or agent["effort"] == "odd":
        why = f"no such {'model' if agent['model'] == 'refused' else 'effort'}"
        raise RefusedError("HarnessUnrecoverable", why)
    if agent["effort"] == "wild":
        named = f"{agent['name']}={agent['harness']}/{agent['model']}:{agent['effort']}"
        raise RefusedError("HarnessUnrecoverable", f"{named}: no such effort")


def said_besides() -> dict:
    """What `profile.json` beside this file has it say of its harness."""
    other = Path(__file__).with_name("profile.json")
    return json.loads(other.read_text()) if other.exists() else {}


def described() -> dict:
    """What the driver is, read off its manifest: two copies of it are two harnesses."""
    manifest = tomllib.loads(Path(__file__).with_name("hmz.toml").read_text())
    rungs = Path(__file__).with_name("efforts.json")
    efforts = (
        json.loads(rungs.read_text())
        if rungs.exists()
        else ["max", "high", "medium", "low"]
    )
    profile = {
        "name": manifest["id"],
        "aliases": [manifest["id"], *manifest["driver"].get("aliases", [])],
        "home_var": "DOUBLE_HOME",
        "home_dir": ".double",
        "logs": [],
        "efforts": efforts,
        "sessions": ["sessions"],
        # A Mac supervises none, and its sessions are then where it is told to write them. Elsewhere
        # it is supervised, as most harnesses are.
        "told": sys.platform == "darwin",
        "forks": host.forks(),
    }
    profile |= said_besides()
    none = ("models", "accounts", "mirror", "adoption", "tally", "install")
    said = {"profile": profile, "traces": False, "skills": False}
    if Path(__file__).with_name("lists").exists():
        said["models"] = {"advisory": []}
    if (counts := Path(__file__).with_name("counts.json")).exists():
        said["counts"] = json.loads(counts.read_text())
    return {**dict.fromkeys(none), **said}


def asked_of(params: dict) -> str:
    """Where its harness is asked to run."""
    return (params["placement"].get("harness") or {"kind": "auto"})["kind"]


def place(params: dict) -> list:
    placement = params["placement"]
    return [placement[one] for one in ("driver", "provider", "workdir", "anchor")]


def regained(params: dict) -> str:
    """The conversation a session goes on with in its place, where it is there."""
    kept = params["carry_on"]
    if said_besides().get("resumes") is False:
        raise unsupported(f"{kept['harness']} cannot go on with a session")
    had = Path(__file__).with_name("had.jsonl")
    lines = had.read_text().splitlines() if had.exists() else []
    places = dict(json.loads(one) for one in lines)
    sole = Path(__file__).with_name("sole").exists()
    if sole or places.get(kept["id"]) != place(params):
        raise RefusedError("SessionError", f"{kept['id']} is not at its place")
    if any(one.get("conversation") == kept["id"] for one in [*sessions.values()]):
        raise RefusedError("SessionError", f"{kept['id']} is open")
    return kept["id"]


def unfenced(agent: dict) -> RefusedError:
    route = f"{agent['harness']}/{agent['model']}:{agent['effort'] or 'auto'}"
    why = f"{agent['name']}={route}: cannot put the fence up here"
    return RefusedError("HarnessSandboxed", why)


def ran() -> str | None:
    """Where it ran where that was left to it, on another machine."""
    said = Path(__file__).with_name("ran")
    return said.read_text() if said.exists() else None


host = Host(tomllib.loads(Path(__file__).with_name("hmz.toml").read_text()), ran)


def keeps(session: dict, into: Path) -> dict:
    """Copies a conversation as it stands, for another session to carry on."""
    harness, named = session["agent"]["harness"], session["conversation"]
    at = into / harness / ".kept" / uuid.uuid4().hex
    copy = log(at, named)
    copy.parent.mkdir(parents=True)
    if (its := own(session)) is not None:
        shutil.copyfile(its, copy)
    else:
        copy.touch()
    return {"harness": harness, "id": named, "at": str(at)}


def log(at: str | Path, conversation: str) -> Path:
    """The file of a conversation, in a directory laid out as its harness lays out its home."""
    return Path(at, "logs", f"{conversation}.jsonl")


def own(session: dict) -> Path | None:
    """The file of a session's own conversation, where it has a name and it is kept.

    That is with its run, or in the home of a harness that says where it is and of no sessions.
    """
    if session["sessions"] is None or session.get("conversation") is None:
        return None
    at = Path(session["sessions"], session["agent"]["harness"])
    said = said_besides()
    if said.get("sessions") == [] and "home_dir" in said:
        at = Path.home() / said["home_dir"]
    return log(at, session["conversation"])


def starts_there(params: dict) -> bool:
    return (params.get("runs") or {}).get("where") == "there"


def runs_at(session: dict, params: dict) -> None:
    """Notes where its owner starts the CLI of a session."""
    if (runs := params.get("runs")) is not None:
        session["runs"] = runs
        with Path(__file__).with_name("runs.jsonl").open("a") as said:
            said.write(json.dumps(runs) + "\n")


def opened(params: dict) -> None:
    while Path(__file__).with_name("held").exists():
        time.sleep(0.001)
    agent = params["agent"]
    checked(agent)
    if agent["model"] == "unfenced":
        raise unfenced(agent)
    if agent["model"] == "absent":
        why = f"{agent['harness']} is not installed here"
        raise RefusedError("HarnessNotInstalled", why)
    kept, session = params.get("carry_on"), {"agent": agent, "turns": 0}
    if params.get("regain"):
        session["conversation"] = regained(params)
    elif kept is not None:
        away = params["placement"]["anchor"] is not None
        bars = ["sole", "afar"] if away else ["sole"]
        if any(Path(__file__).with_name(one).exists() for one in bars):
            raise unsupported(f"{agent['harness']} cannot fork a session")
        its = log(kept["at"], kept["id"])
        # As they are now: others are opened and closed meanwhile.
        if any(its == own(one) for one in [*sessions.values()]):
            raise RefusedError("SessionError", f"{kept['id']} is open")
        if not its.is_file():
            why = f"the session cannot be forked: {kept['id']} is not at its place"
            raise RefusedError("SessionError", why)
    if params["session_id"] in given_up:
        raise RefusedError("Cancelled", "It was closed as it was opened.")
    if starts_there(params) and Path(__file__).with_name("loopback").exists():
        raise unsupported(f"{agent['harness']} is reached on this machine alone")
    runs_at(session, params)
    session |= {"at": params["placement"]["workdir"], "place": place(params)}
    session |= {"sessions": params["sessions"], "carries": (kept or {}).get("id")}
    # A fork is cut from the conversation another carries on, where that has had no turn yet.
    of = sessions.get(params.get("fork_of"), {})
    session["cut_from"] = of.get("carries") or of.get("cut_from")
    is_left = place(params)[-1] is not None and asked_of(params) == "auto"
    if is_left and "runs" not in session:
        session["ran"] = ran()
    sessions[params["session_id"]] = session


def serve(number: object, method: str, params: dict) -> dict:
    match method:
        case "driver.info":
            while Path(__file__).with_name("dumb").exists():
                time.sleep(0.001)
            return described()
        case "session.keep":
            while Path(__file__).with_name("keeping").exists():
                time.sleep(0.001)
            return keeps(sessions[params["session_id"]], Path(params["sessions"]))
        case "session.move":
            session, at = sessions[params["session_id"]], params["placement"]["workdir"]
            if at.endswith("/nowhere"):
                raise unsupported("It cannot be moved there.")
            if at.endswith("/unfenced"):
                raise unfenced(session["agent"])
            if starts_there(params) and Path(__file__).with_name("loopback").exists():
                raise unsupported("It is reached on this machine alone.")
            runs_at(session, params)
            renamed = place(params) != session["place"]
            session["place"], session["at"] = place(params), at
            session["unnamed"] = renamed
            return {"renamed": renamed}
        case "driver.hello":
            Path(__file__).with_name("pid").write_text(str(os.getpid()))
            says = Path(__file__).with_name("starts").exists()
            return {"protocol": "1"} | ({"starts": "owner"} if says else {})
        case "models.list":
            does = Path(__file__).with_name("lists").read_text()
            asks = {"account": params["account"], "argv": ["double", does]}
            wrote = base64.b64decode(ask("process.run", **asks)["out"]).decode()
            return {"models": [{"name": one, "efforts": []} for one in wrote.split()]}
        case "mirror.programs":
            return {"programs": []}
        case "driver.prepare":
            return {}
        case "agent.check":
            checked(params["agent"])
            if params["agent"]["model"] == "gone":
                raise RefusedError("HarnessUnrecoverable", "There is no model gone.")
            preset = params["permission"]["preset"]
            starts = Path(__file__).with_name("starts").exists()
            asks = preset == "read-only" and not params["probe"] and not starts
            unheld = "It was not asked." if asks else ""
            refuses = preset == "read-only"
            held = {"holder": "refused" if refuses else "native"}
            held["why"] = preset if refuses else ""
            counted = {
                "counting": host.counting,
                "uncounted": params["agent"]["strictness"],
            }
            if Path(__file__).with_name("refuses").exists():
                # As one says it that starts none of its CLIs itself.
                unheld, held = "It never does that.", None
            return {**counted, "unheld": unheld, "prediction": held}
        case "session.open":
            opened(params)
            return {}
        case "session.natives":
            about = {"about": "Says what it is told.", "how": "pass"}
            return {"commands": [{"sigil": "/", "name": "echo", **about}]}
        case "session.close":
            given_up.add(params["session_id"])
            session = sessions.pop(params["session_id"], {})
            for turn_id, moment in session.get("closing", []):
                later(params["session_id"], turn_id, moment)
            return {}
        case "turn.steer":
            words = going.get((params["session_id"], params["turn_id"]))
            if words is None:
                raise RefusedError(
                    "SessionError", "That turn is over.", refusal="no-turn"
                )
            if (params["session_id"], params["turn_id"]) in deaf:
                raise RefusedError(
                    "SessionError", "It has none open.", refusal="between-turns"
                )
            words.put(params["text"])
            return {}
        case "turn.start":
            return start(number, params)
    raise RefusedError("MethodNotFound", f"There is no method {method}.")


def names(session_id: str, conversation: str) -> None:
    """Says what the conversation of a session is called, and keeps it."""
    session = sessions[session_id]
    holder = session.get("holder") or {"kind": "none", "limitations": []}
    # Whoever starts it knows, and is told nothing.
    starts = Path(__file__).with_name("starts").exists()
    named = {"conversation": conversation, "holder": None if starts else holder}
    if session.get("ran"):
        named["harness"] = session["ran"]
    session |= {"conversation": conversation, "told": True}
    with Path(__file__).with_name("had.jsonl").open("a") as had:
        had.write(json.dumps([conversation, session["place"]]) + "\n")
    if (its := own(session)) is not None:
        its.parent.mkdir(parents=True, exist_ok=True)
        its.touch()
    ask("session.record", session_id=session_id, **named)


def lands(session_id: str) -> None:
    """Names one gone on with in its place once a turn has landed in it, and none before."""
    session = sessions.get(session_id, {})
    if session.get("conversation") and not session.get("told"):
        names(session_id, session["conversation"])
    session["carries"] = session["cut_from"] = None


def start(number: object, params: dict) -> dict:
    session = sessions[params["session_id"]]
    whose = (params["session_id"], params["turn_id"])
    ids = {"session_id": params["session_id"], "turn_id": params["turn_id"]}
    words = going[whose]
    try:
        readies = Path(__file__).with_name("readies")
        if readies.exists():
            readies.unlink()
            while words.get() is not None:
                pass
            raise RefusedError("Cancelled", "The turn was interrupted.")
        if Path(__file__).with_name("uncounted").exists():
            charged(ids, {"models": {}, "counting": "unknown"})
        if session["carries"] and Path(__file__).with_name("elsewhere").exists():
            why = f"{session['carries']} is already in use"
            raise RefusedError("SessionError", why)
        missing = Path(__file__).with_name("missing")
        if (gone := session["carries"] or session["cut_from"]) and missing.exists():
            if leaves := missing.read_text():
                missing.with_name(leaves).touch()
            why = f"{gone} is not at its place"
            # Which is said only of a session opened with the conversation itself.
            lost = {"lost": True} if session["carries"] else {}
            raise RefusedError("SessionError", why, **lost)
        silent[whose[1]] = ids
        session["turns"] += 1
        # In a new one where it moved.
        if session.pop("unnamed", False) or session.get("conversation") is None:
            moved = f"-{session['turns']}" if session["turns"] > 1 else ""
            names(
                params["session_id"], f"conversation-{params['session_id'][:8]}{moved}"
            )
        model, effort = session["agent"]["model"], session["agent"]["effort"]
        first, _, script = params["prompt"].partition(" ")
        if first == "do":
            landed = does(*whose, script, words)
            lands(params["session_id"])
            return {"model": model, "effort": effort, **landed}
        text = turned(*whose, params["prompt"], words)
        spent = {"kinds": {"input": 10, "output": 3}}
        charge = {"models": {model: spent}, "counting": "exact", "billing": "metered"}
        tell({"method": "turn.usage", "params": {**ids, **charge}})
        lands(params["session_id"])
        return {"text": text, "model": model, "effort": effort}
    finally:
        going.pop(whose, None)
        turns.pop(number, None)


CODES = {
    "MethodNotFound": -32601,
    "InternalError": -32603,
    "Cancelled": -32800,
    "InvalidParams": -32602,
    "NotFound": 404,
    "Conflict": 409,
    "HarnessContended": 409,
    "HarnessSandboxed": 409,
    "ModelUnavailable": 404,
    "UnsupportedOperation": 409,
    "HarnessThrottled": 503,
    "HarnessRefused": 403,
    "HarnessUnrecoverable": 502,
    "SessionError": 409,
}


def answers(number: object, method: str, params: dict, held: Session | None) -> None:
    """Answers a call, once its session is let go of: its owner may ask the next at once."""
    try:
        with host.serving(method, params, held):
            result = serve(number, method, params)
        tell({"id": number, "result": result})
    except RefusedError as why:
        turn = silent.pop(params.get("turn_id", ""), None)
        if turn and why.data["kind"] == "Cancelled":
            charged(turn, {"models": {}})
        refuses(number, why)
    except Exception as why:  # noqa: BLE001 -- whatever it is, the call is answered
        traceback.print_exc()
        refuses(number, RefusedError("InternalError", f"{type(why).__name__}: {why}"))


def refuses(number: object, why: RefusedError) -> None:
    code = CODES.get(why.data["kind"], 502)
    error = {"code": code, "message": str(why), "data": why.data}
    tell({"id": number, "error": error})


def begins(whose: tuple[str, str]) -> None:
    """Told of a turn before it takes any word, by which a copy of this may have it take none."""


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
                    if question := questions.get(whose):
                        tell({"method": "rpc.cancel", "params": {"id": question}})
                continue
            number = message["id"]
            if message["method"] in {"process.output", "process.exited"}:
                # In the order they come.
                told(message["method"], params)
                tell({"id": number, "result": {}})
                continue
            try:
                held = host.claims(message["method"], params)
            except RefusedError as why:
                refuses(number, why)
                continue
            if message["method"] == "turn.start":
                # Known before the next line is read, which may be about it.
                turns[number] = whose = (params["session_id"], params["turn_id"])
                begins(whose)
                going[whose] = queue.Queue()
            given = (number, message["method"], params, held)
            threading.Thread(target=answers, args=given, daemon=True).start()
    with contextlib.suppress(OSError):
        lingers, last = Path(__file__).with_name("lingers"), ""
        with contextlib.suppress(FileNotFoundError):
            last = lingers.read_text()
        # Said once that is read: whoever waits for it may take the file away then.
        with Path(__file__).with_name("ended").open("a") as ended:
            ended.write(f"{len(sessions)}\n")
        while lingers.exists():
            time.sleep(0.005)
        sys.stderr.write(last)


if __name__ == "__main__":
    main()
