"""`chat.*`: chats had with a stand-in `claude`."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

from sides import PATIENCE, REPO

from . import case, why_ended

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Session, Side

AGENT = "claude/claude-haiku-4-5"
OTHER = "claude/claude-opus-4-5"


def _constants(at: str) -> dict[str, Any]:
    """The constants of a module of the integration tests' own, and no more of it."""
    said = ast.parse((REPO / at).read_text())
    said.body = [one for one in said.body if isinstance(one, ast.Assign)]
    held: dict[str, Any] = {"sys": sys}
    # The repo's own test source.
    exec(compile(said, at, "exec"), held)  # noqa: S102
    return held


def standin() -> str:
    """The source of a stand-in `claude`."""
    return _constants("tests/support/doubles_core.py")["CLAUDE"]


#: What a stand-in `codex` answers with beside what it was told: which conversation it opened or
#: went on with, and as which model. It may write nowhere that is left once it has gone.
ASKED = """
ASKED = []


def note(said=""):
    name, _, more = said.partition(" ")
    if name.startswith("thread/"):
        more = json.loads(more)
        ASKED.append([name, more.get("threadId"), more.get("model")])
    if name == "thread/fork":
        # No server numbers a copy as what it was cut from, though that one was another's.
        globals()["threads"] = itertools.count(next(threads) + 10 * int(more["threadId"][2:]))
"""


def codex() -> str:
    """The source of a stand-in `codex`, which says how it was asked."""
    held = _constants("tests/support/doubles_agents.py")
    began = held["_PRELUDE"].format(log="", watched=(), name="codex")
    says = 'if asked.get("outputSchema") else said'
    if says not in held["CODEX"]:
        raise AssertionError("the stand-in answers in other words")
    tells = (
        "else json.dumps([ASKED, asked.get('model'), asked.get('effort'), said[-60:]])"
    )
    logs, name = '    if said == "log":\n', '"rollout-" + thread + ".jsonl"'
    kept = held["CODEX"].replace(says, says.replace("else said", tells))
    if logs not in kept or name not in kept:
        raise AssertionError("the stand-in keeps its conversations elsewhere")
    # It keeps every one, under the name the real one gives it: none is forked without.
    kept = kept.replace(logs, "    if True:\n")
    dated = '"rollout-2026-01-01T00-00-00-" + thread + ".jsonl"'
    return began + ASKED + kept.replace(name, dated)


#: What the stand-in does besides: a prompt `wait` is answered with the next one it is told, one of
#: `hold` once there is a file `go` beside it, at `crash` it then dies with no word of why, and to
#: what tells it to `say nothing` it does. That it was told more before `go`, which it takes up only
#: after, is a file `told` beside its logs.
MORE = """
def goes():
    import select
    import time

    while not pathlib.Path("go").exists():
        if select.select([sys.stdin], [], [], 0)[0]:
            (own / "told").touch()
        time.sleep(0.02)


def waited(said):
    # Streamed as every other answer is, where it was asked to be.
    request, streams = str(uuid.uuid4()), "--include-partial-messages" in flags
    if streams:
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
             "id": request, "model": model, "usage": {"input_tokens": 1, "output_tokens": 1}}}})
    out({"type": "assistant", "message": {"id": request, "model": model,
         "content": [{"type": "text", "text": "working"}],
         "usage": {"input_tokens": 1, "output_tokens": 1}}})
    if streams:
        out({"type": "stream_event", "event": {"type": "message_delta",
             "usage": {"output_tokens": 1}}})
    if said == "hold":
        goes()
        return "held"
    line = sys.stdin.readline()
    if not line:
        # Its turn was given up.
        sys.exit(0)
    told = json.loads(line)
    out({"type": "command_lifecycle", "state": "started", "command_uuid": told["uuid"]})
    return "told: " + told["message"]["content"][0]["text"]


def answer(said, answers=answer):
    # Which prompt it has taken up is said of each, once it is of any.
    prompt = globals()["said"].get("uuid")
    out({"type": "command_lifecycle", "state": "started", "command_uuid": prompt})
    if said == "crash":
        goes()
        os._exit(9)
    if "say nothing" in said:
        return ""
    return waited(said) if said in ("wait", "hold") else answers(said)


"""


def talker(*, takes: bool = True) -> str:
    """The stand-in, its turns told what to do by :data:`MORE` too.

    One that `takes` says which prompt it takes up; any other takes what it is told as it goes on
    with a turn in no way a driver hears of.
    """
    turns = "for line in sys.stdin:\n    said = json.loads(line)\n    if said.get"
    before, found, after = standin().partition(turns)
    assert found, "the stand-in reads its turns some other way"
    more = MORE
    if not takes:
        says = [one for one in MORE.splitlines(True) if "command_lifecycle" in one]
        assert says, "the stand-in says of none that it took it up"
        more = "".join(one for one in MORE.splitlines(True) if one not in says)
    return before + more + turns + after


def listens(one: dict[str, Any]) -> bool:
    return one["type"] == "asked" and one["mode"] == "listen"


def works(one: dict[str, Any]) -> bool:
    return one["type"] == "event" and one["text"] == "working"


def ended(one: dict[str, Any]) -> bool:
    return one["type"] == "ended"


def waits(on: Side, until: Callable[[], object]) -> None:
    """Asks until something is so, keeping nothing of how often it asked."""
    kept = len(on.kept)
    over = time.monotonic() + PATIENCE
    while not until():
        assert time.monotonic() < over, "it never came to be"
        time.sleep(0.05)
    del on.kept[kept:]


def reaches(on: Side) -> None:
    """Waits until the stand-in, at `hold`, was told something more.

    A line is said to be given before it is written, and is the next turn's where this one ends
    first.
    """
    waits(on, (on.root / "claude/told").exists)


def holds(
    client: Session, *wanted: Callable[[dict[str, Any]], bool], sub: str = ""
) -> list[Any]:
    """Waits for each of these, and for what the run holds to be told: the first of each.

    A host looks at what a run holds twice a second: one over before it did tells of none.
    """
    found: dict[int, dict[str, Any]] = {}

    def told(one: dict[str, Any]) -> bool:
        for n, is_it in enumerate(
            (lambda one: one["type"] == "envs" and one["envs"], *wanted)
        ):
            if n not in found and is_it(one):
                found[n] = one
        return len(found) == len(wanted) + 1

    client.until(told, sub)
    return [found[n + 1] for n in range(len(wanted))]


def looked(client: Session, at: dict[str, Any]) -> None:
    """Takes in what is told once a host has looked at what it holds, twice a second, again."""
    time.sleep(1.2)
    client.call("hosts.status", **at)
    client.catches_up()


def had(on: Side, client: Session, task: str = "one", **given: Any) -> dict[str, Any]:
    """A chat begun, its first turn over and followed by `client`: what names its host."""
    where = str(on.project)
    given = {"workspace": where, "agent": AGENT, "task": task, **given}
    slot = client.call("chat.start", **given)["slot"]
    at = {"workspace": where, "slot": slot}
    client.call("epic.attach", **at)
    client.until(listens)
    return at


@case(drives=True)
def two_turns(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    client.call("chat.start", workspace=where, agent=AGENT, task="")
    client.call("chat.start", workspace=where, agent="nope/x", task="hi")
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    slot = started["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="fail: no more")
    client.until(listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
    client.call("chat.list", workspace=where)


def written(on: Side, name: str, task: str, *more: dict[str, Any]) -> None:
    """Writes the record of a chat that has ended, as another hmz left it."""
    where = re.sub(r"[^a-zA-Z0-9]", "-", str(on.project))
    at = on.data / "hmz/chats" / where / name
    at.mkdir(parents=True)
    agent = {
        "agent": "assistant", "backend": "claude", "model": "claude-haiku-4-5",
        "effort": "auto", "provider": "", "name": "Otter",
    }  # fmt: skip
    day = "2026-01-02T03:04:0"
    began = {
        "event": "began", "at": f"{day}5.000Z", "task": task, "workspace": str(on.project),
        "pid": 1, "agents": [agent],
    }  # fmt: skip
    ended = {"event": "ended", "at": f"{day}9.000Z", "how": "stopped"}
    lines = [began, *({**one, "at": f"{day}7.000Z"} for one in more), ended]
    said = "".join(json.dumps(one) + "\n" for one in lines)
    (at / "chat.jsonl").write_text(said)


FIRST, SECOND, THIRD = (f"20260102T03040{n}.000Z" for n in (5, 6, 7))


@case()
def kept(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("chat.list", workspace=where)
    written(on, FIRST, "Fix the build,\nplease")
    spent = {
        "event": "usage",
        "cost": 1.25,
        "output_tokens": 1234567,
        "seconds": 3725.5,
    }
    written(on, SECOND, "", {"event": "set", "permission": "read-only"}, spent)
    written(on, THIRD, "t" * 300, {"event": "accounted", "accounted_cost": 0.001})
    client.call("chat.list", workspace=where)
    client.call("chat.list")
    client.call("chat.list", workspace=where, q="BUILD", limit=1)
    client.call("chat.list", workspace=where, offset=1, limit=1)
    client.call("chat.list", workspace=where, limit=-1)
    client.call("chat.get", chat=SECOND)
    client.call("chat.rename", chat=FIRST, title="  The  build ")
    client.call("chat.rename", chat=FIRST, title=" ")
    client.call("chat.rename", chat=FIRST, title="x" * 300)
    client.call("chat.archive", chat=FIRST)
    client.call("chat.archive", chat=FIRST)
    client.call("chat.list", workspace=where, archived=True)
    client.call("chat.list", workspace=where)
    client.call("chat.unarchive", chat=FIRST)
    client.call("chat.agent", chat=FIRST, agent="claude/claude-opus-4-5:high")
    client.call("chat.agent", chat=FIRST, agent="nope/x")
    client.call("chat.agent", chat=FIRST, agent="claude")
    client.call("chat.delete", chat=THIRD)
    client.call("chat.delete", chat=THIRD)
    client.call("chat.list", workspace=where)


#: What a backup nowhere is refused with.
UNTARGETED = (
    "REQ-DAEMON-037: 409 where no target is set, whichever is named, where Python has 400 for "
    "the name"
)


@case(
    differs={
        "/calls/34/error/code": (UNTARGETED, "409"),
        "/calls/34/error/message": (
            UNTARGETED,
            r"There is no backup target: add one in Settings\.",
        ),
    }
)
def refused(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    written(on, FIRST, "one")
    nowhere = str(on.root / "nowhere")
    for name in ("", "nope", "../x", "20260102T030405.000Z-ffffff"):
        client.call("chat.get", chat=name)
        client.call("chat.rename", chat=name, title="x")
        client.call("chat.archive", chat=name)
        client.call("chat.unarchive", chat=name)
        client.call("chat.fork", chat=name)
        client.call("chat.backup", chat=name)
        client.call("chat.delete", chat=name)
        client.call("chat.agent", chat=name, agent="claude/x")
    client.call("chat.backup", chat=FIRST)
    client.call("chat.backup", chat=FIRST, to=["nope"])
    client.call("chat.start", workspace=nowhere, agent=AGENT, task="x")
    client.call("chat.start", workspace=where, agent=AGENT, task="")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", permission="root")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", prefer="both")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", slot="exec:")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", env="nope@x")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", env="ssh@")
    client.call("chat.start", workspace=where, agent=AGENT, task="", resume="nope")
    for slot in ("", "chat:abc", "exec:abc", "nope"):
        client.call("chat.commands", workspace=where, slot=slot)
        client.call("chat.set", workspace=where, slot=slot, prefer="flow")
        client.call("chat.move", workspace=where, slot=slot, env="local/srv")
        client.call("chat.stop", workspace=where, slot=slot)
        client.call("chat.say", workspace=where, slot=slot, text="x")


def outside(on: Side) -> dict[str, Any]:
    """Writes a session of its harness's own that was had outside Humanize: what names it."""
    where = str(on.project)
    ident = "0b6f1f0e-3c55-4a51-9d5e-1c1f1f6a0001"
    at = on.root / "claude/projects" / re.sub(r"[^a-zA-Z0-9]", "-", where)
    at.mkdir(parents=True)
    said = {
        "type": "user", "sessionId": ident, "cwd": where,
        "timestamp": "2026-01-02T03:04:05.000Z",
        "message": {"role": "user", "content": "look at the build"},
    }  # fmt: skip
    text = [{"type": "text", "text": "it is fine"}]
    answered = {
        **said, "type": "assistant", "timestamp": "2026-01-02T03:04:07.000Z",
        "message": {"model": "claude-haiku-4-5", "role": "assistant", "content": text},
    }  # fmt: skip
    kept = "".join(json.dumps(one) + "\n" for one in (said, answered))
    (at / f"{ident}.jsonl").write_text(kept)
    return {"workspace": where, "harness": "claude", "session": ident}


@case(drives=True)
def adopted(on: Side) -> None:
    on.program("claude", standin())
    named, where = outside(on), str(on.project)
    client = on.start()
    client.call("chat.harness.get", **named)
    client.call("chat.harness.get", **named, trace=True)
    client.call("chat.harness.adopt", **{**named, "session": "x"})
    client.call("chat.harness.adopt", **named, agent="nope/x")
    client.call("chat.harness.adopt", **named, agent=AGENT)
    client.call("chat.harness.adopt", **named, agent=AGENT)
    client.call("chat.list", workspace=where)
    client.call("chat.harness.list", workspace=where)


@case(drives=True)
def traced(on: Side) -> None:
    """What a session of a harness's own said and did, before it is a chat and as one."""
    on.program("claude", standin())
    named, where = outside(on), str(on.project)
    written(on, FIRST, "one")
    client = on.start()
    client.call("chat.harness.get", **named, trace=True)
    client.call("chat.harness.get", **{**named, "session": "x"}, trace=True)
    chat = client.call("chat.harness.adopt", **named, agent=AGENT)["chat"]
    for one in (chat, chat, FIRST, "nope"):
        client.call("chat.get", chat=one, trace=True)
    client.call("chat.list", workspace=where)


@case()
def harness(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("chat.harness.list", workspace=where)
    client.call("chat.harness.list", workspace=str(on.root / "nowhere"))
    client.call("chat.harness.get", workspace=where, harness="nope", session="x")
    client.call("chat.harness.get", workspace=where, harness="claude", session="x")
    client.call("chat.harness.adopt", workspace=where, harness="nope", session="x")


@case(drives=True)
def steered(on: Side) -> None:
    on.program("claude", talker())
    client = on.start()
    at = had(on, client)
    client.call("chat.say", **at, text="wait")
    client.until(works)
    client.call("chat.say", **at, text="also this")
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)


@case(drives=True)
def queued(on: Side) -> None:
    """What is said to a turn whose harness never takes it, and lines said one upon another."""
    on.program("claude", talker(takes=False))
    client = on.start()
    at = had(on, client)
    client.call("chat.say", **at, text="hold")
    client.until(works)
    client.call("chat.say", **at, text="first")
    client.call("chat.say", **at, text="second")
    reaches(on)
    (on.project / "go").touch()
    client.until(listens)
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)


@case(drives=True)
def taken_up(on: Side) -> None:
    """What is said to a turn whose harness takes it up, and says so."""
    on.program("claude", talker())
    client = on.start()
    at = had(on, client)
    client.call("chat.say", **at, text="hold")
    client.until(works)
    client.call("chat.say", **at, text="first")
    reaches(on)
    (on.project / "go").touch()
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)


@case(drives=True)
def stopped(on: Side) -> None:
    on.program("claude", talker())
    client = on.start()
    at = had(on, client)
    client.call("chat.stop", **at)
    client.call("chat.say", **at, text="wait")
    client.until(works)
    client.call("chat.move", **at, env="local/srv")
    client.call("chat.stop", **at)
    client.until(listens)
    client.call("chat.say", **at, text="two")
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)


@case(
    drives=True,
    differs=why_ended(
        2,
        "failed: HarnessUnrecoverable: Command 'claude' returned non-zero exit status 9.",
        "chat",
    ),
)
def crashed(on: Side) -> None:
    on.program("claude", talker())
    client = on.start()
    at = had(on, client)
    go = on.project / "go"
    go.touch()
    client.call("chat.say", **at, text="crash")
    client.until(listens)
    client.call("chat.say", **at, text="two")
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    # One whose first turn dies is over, and says why.
    go.unlink()
    at = {"workspace": str(on.project)}
    at["slot"] = client.call("chat.start", **at, agent=AGENT, task="crash")["slot"]
    sub = client.call("epic.attach", **at)["sub"]
    holds(client, sub=sub)
    go.touch()
    client.until(ended, sub)
    looked(client, at)


@case(drives=True)
def commands(on: Side) -> None:
    on.program("claude", talker())
    client = on.start()
    at = had(on, client, permission="danger-full-access")
    client.call("chat.commands", **at)
    for said in ("/nope", "/hmz"):
        client.call("chat.say", **at, text=said)
    for said in ("!echo out; echo err >&2; exit 3", "!  ", "$nope"):
        client.call("chat.say", **at, text=said)
        client.until(listens)
    client.call("chat.say", **at, text="what did it say")
    client.until(listens)
    client.call("chat.set", **at, prefer="flow")
    client.call("chat.set", **at, permission="workspace-write")
    client.call("chat.say", **at, text="!echo held > held; cat held")
    client.until(listens)
    client.call("chat.commands", **at)
    client.call("chat.say", **at, text="")
    client.until(ended)
    on.says("left", sorted(one.name for one in on.project.iterdir()))


@case(drives=True)
def moved(on: Side) -> None:
    on.program("claude", talker())
    there = on.root / "there"
    there.mkdir()
    client = on.start()
    at = had(on, client)
    client.call("chat.move", **at, env=f"local{on.root}/nowhere")
    client.call("chat.move", **at, env="nope")
    client.call("chat.move", **at, env=f"local{there}")
    client.call("chat.say", **at, text='run: [["pwd"]]')
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    client.call("chat.list", workspace=str(on.project))


@case(drives=True)
def forked(on: Side) -> None:
    on.program("claude", talker())
    client = on.start()
    where = str(on.project)
    at = had(on, client)
    chat = client.call("chat.list", workspace=where)["chats"][0]["id"]
    client.call("chat.say", **at, text="wait")
    client.until(works)
    client.call("chat.fork", chat=chat)
    client.call("chat.say", **at, text="on")
    client.until(listens)
    other = client.call("chat.fork", chat=chat)["chat"]
    client.call("chat.say", **at, text="")
    client.until(ended)
    client.call("chat.get", chat=other)
    given = {"workspace": where, "agent": AGENT, "resume": other}
    slot = client.call("chat.start", **given, task="three")["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(ended)
    client.call("chat.get", chat=other)


@case(drives=True)
def at_home(on: Side) -> None:
    """Conversations that every CLI is left to keep in its own home."""
    on.settings("sessions_in_epic = false\n")
    on.program("claude", talker())
    client = on.start()
    where = str(on.project)
    at = had(on, client)
    chat = client.call("chat.list", workspace=where)["chats"][0]["id"]
    client.call("chat.say", **at, text="")
    client.until(ended)
    client.call("chat.get", chat=chat)
    for agent in (AGENT, OTHER):
        given = {"workspace": where, "agent": agent, "resume": chat}
        at = {
            "workspace": where,
            "slot": client.call("chat.start", **given, task="on")["slot"],
        }
        client.call("epic.attach", **at)
        client.until(listens)
        client.call("chat.say", **at, text="")
        client.until(ended)
    client.call("chat.get", chat=chat)


@case(drives=True)
def resumed(on: Side) -> None:
    """A chat carried on by the next daemon, while its host goes on and once it has ended."""
    on.program("claude", talker())
    client = on.start()
    where = str(on.project)
    at = had(on, client)
    chat = client.call("chat.list", workspace=where)["chats"][0]["id"]
    on.stop()
    client = on.start()
    # Its runner dials this daemon by itself, in its own time.
    waits(on, lambda: client.call("hosts.status", **at).get("pending"))
    given = {"workspace": where, "agent": AGENT, "resume": chat}
    client.call("chat.start", **given, task="")
    client.call("epic.attach", **at)
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    on.stop()
    client = on.start()
    client.call("chat.get", chat=chat)
    slot = client.call("chat.start", **given, task="")["slot"]
    at = {"workspace": where, "slot": slot}
    client.call("epic.attach", **at)
    client.until(listens)
    client.call("chat.say", **at, text="two")
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    client.call("chat.get", chat=chat)


@case(drives=True)
def titled(on: Side) -> None:
    settings = on.config / "hmz/settings.toml"
    settings.write_text(settings.read_text().replace("titles = false", "titles = true"))
    said = "def answer(said):\n"
    # Asked beside the chat's own conversation, in no order between them: given once that is open.
    title = """    if said.startswith("Title this conversation"):
        import time

        while not pathlib.Path(__file__).with_name("opened").exists():
            time.sleep(0.02)
        return "A title."
"""
    on.program("claude", talker().replace(said, said + title, 1))
    client = on.start()
    where = str(on.project)
    at = had(on, client)
    (on.bin / "opened").touch()
    listed = {"workspace": where}

    def named() -> bool:
        return client.call("chat.list", **listed)["chats"][0]["title"] != "one"

    waits(on, named)
    client.call("chat.list", **listed)
    client.call("chat.say", **at, text="")
    client.until(ended)
    # Both were started at once: the chat's own is put first.
    heard, started = (on.root / "claude" / one for one in ("heard.log", "standin.log"))
    lines = [json.loads(one) for one in heard.read_text().splitlines()]
    titles = {one["session"] for one in lines if one["said"].startswith("Title this")}
    for log in (heard, started):
        lines = [json.loads(one) for one in log.read_text().splitlines()]
        lines.sort(key=lambda one: one["session"] in titles)
        log.write_text("".join(f"{json.dumps(one)}\n" for one in lines))


@case(drives=True)
def at_a_nous(on: Side) -> None:
    """A virtual nous a chat is had at: what is said of it, written down and remembered."""
    on.program("claude", talker())
    client = on.start()
    where = str(on.project)
    graph = [f"{AGENT}:high", f"{AGENT}:low"]
    client.call("nous.set", name="smart", graph=graph)
    client.call("settings.set", workspace=where, chat="smart", ai_chan="smart")
    client.call("settings.get", workspace=where)
    at = had(on, client, agent="smart", remember=True)
    client.call("settings.get", workspace=where)
    client.call("chat.list", workspace=where)
    client.call("chat.say", **at, text="")
    client.until(ended)
    given = {"workspace": where, "agent": "smart", "resume": None}
    given["resume"] = client.call("chat.list", workspace=where)["chats"][0]["id"]
    slot = client.call("chat.start", **given, task="two")["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(ended)
    client.call("chat.start", workspace=where, agent="nobody", task="x")


@case(drives=True)
def placed(on: Side) -> None:
    """Chats at a slot of their own, in a worktree, in another directory, and as flows."""
    on.program("claude", standin())
    repository(on)
    (on.root / "beside").mkdir()
    # Of a directory in no repository git says another thing where a mount ends its search.
    on.env["GIT_DISCOVERY_ACROSS_FILESYSTEM"] = "1"
    client = on.start()
    where = str(on.project)
    looks = 'run: [["sh", "-c", "pwd; git rev-parse --abbrev-ref HEAD; ls"]]'
    for more in (
        {"slot": "chat:0a1b", "prefer": "native"},
        {"slot": "chat:0a1b"},
        {"worktree": True},
        {"env": f"local{on.root}/beside"},
        {"env": f"local{on.root}/nowhere"},
        {"env": f"local{on.root}/beside", "worktree": True},
        {"prefer": "flow", "permission": "danger-full-access", "remember": True},
        {"env": None, "prefer": None, "permission": None, "resume": None},
    ):
        given = {"workspace": where, "agent": AGENT, "task": looks, **more}
        said = client.call("chat.start", **given)
        if "slot" not in said:
            continue
        at = {"workspace": where, "slot": said["slot"]}
        sub = client.call("epic.attach", **at)["sub"]
        holds(client, listens, sub=sub)
        client.call("chat.commands", **at)
        client.call("hosts.status", **at)
        if more.get("slot"):
            # Held there still as another is started at the same slot.
            continue
        client.call("chat.say", **at, text="")
        client.until(ended, sub)
    client.call("chat.say", workspace=where, slot="chat:0a1b", text="")
    client.until(ended)
    client.call("chat.list", workspace=where)
    client.call("settings.get")


def repository(on: Side) -> None:
    """Makes the project a repository of one commit."""
    (on.project / "kept.txt").write_text("kept\n")
    for args in (
        ["init", "-q", "-b", "main"], ["config", "user.name", "Ada"],
        ["config", "user.email", "ada@example.com"], ["add", "."], ["commit", "-qm", "one"],
    ):  # fmt: skip
        subprocess.run(["git", *args], cwd=on.project, env=on.env, check=True)


@case(drives=True)
def harness_pages(on: Side) -> None:
    """Sessions of a harness's own, a page of them at a time."""
    on.program("claude", standin())
    outside(on)
    at = next((on.root / "claude/projects").glob("*/*.jsonl"))
    for n in range(2, 5):
        ident = at.stem[:-1] + str(n)
        text = at.read_text().replace(at.stem, ident).replace("T03:04", f"T0{n + 2}:04")
        beside = at.parent / f"{ident}.jsonl"
        beside.write_text(text.replace("look at", f"{n} of"))
        # The last written is said first.
        os.utime(beside, (1_800_000_000 + n, 1_800_000_000 + n))
    os.utime(at, (1_800_000_000, 1_800_000_000))
    client = on.start()
    where = str(on.project)
    for page in (
        {}, {"limit": 2}, {"limit": 2, "offset": 1}, {"offset": 3}, {"offset": 9}, {"limit": 0},
        {"limit": 201}, {"limit": -1}, {"offset": -1},
    ):  # fmt: skip
        client.call("chat.harness.list", workspace=where, **page)
