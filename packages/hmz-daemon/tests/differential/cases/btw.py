"""`btw.*`, and what an attached frontend asks of lines, questions, the board and asides."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import case
from .chat import AGENT, ended, listens, standin

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

STAMP = "20260101T000000.000Z-a1b2c3"


def _writes(at: Path, *lines: dict[str, Any]) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("".join(f"{json.dumps(one)}\n" for one in lines))


def _began(flow: str = "ralph", **more: Any) -> dict[str, Any]:
    return {
        "event": "began",
        "at": "2026-01-01T00:00:00.000Z",
        "flow": flow,
        "task": "fix it",
        "workspace": "/w",
        "agents": [
            {"agent": "builder", "backend": "claude", "model": "m", "name": "A"}
        ],
        **more,
    }


def _opened(agent: str) -> dict[str, Any]:
    at = "2026-01-01T00:00:01.000Z"
    named = {"agent": agent, "backend": "claude", "session": "one", "name": "n"}
    return {"event": "opened", "at": at, **named, "where": "sessions/claude"}


@case()
def nothing_running(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("epic.attach", workspace=where)
    client.until(lambda one: one["type"] == "live")
    for method, said in (
        ("epic.say", {"text": "hello"}),
        ("epic.unsay", {"id": "l1"}),
        ("epic.answer", {"question": "q1", "text": "yes"}),
        ("epic.face", {"face": "0" * 64}),
        ("epic.board", {"key": "todo", "value": "one"}),
        ("epic.board", {"key": "todo"}),
        ("epic.aside", {}),
        ("epic.aside", {"key": "A/1", "fork": True}),
        ("epic.aside", {"side": "s1", "prompt": "hello"}),
        ("epic.aside", {"runs": "nonsense"}),
        ("epic.unaside", {"side": "s1"}),
        ("epic.unaside", {}),
    ):
        client.call(method, sub="s1", **said)


@case()
def nothing_to_ask(on: Side) -> None:
    epics, chats = on.data / "hmz/epics/-w", on.data / "hmz/chats/-w"
    _writes(epics / "ran/epic.jsonl", _began(kind="flow"), _opened("A"), _opened("B"))
    _writes(epics / "former/epic.jsonl", _began("chat"), _opened("A"))
    moved = {"event": "migrated", "at": "2026-01-01T00:00:02.000Z"}
    _writes(epics / "copied/epic.jsonl", _began(kind="flow"), _opened("A"), moved)
    _writes(chats / f"{STAMP}/chat.jsonl", _began("", kind="chat"))
    client = on.start()
    where = str(on.project)
    asked = {"workspace": where, "aside": "a", "question": " what \n now?"}
    client.call("btw.list", workspace=where)
    client.call("btw.leave", workspace=where)
    client.call("btw.ask", **asked, to="A")
    client.call("btw.ask", **asked, to="A/0")
    client.call("btw.ask", **{**asked, "workspace": "here"}, to="A/1")
    client.call("btw.ask", **{**asked, "workspace": f"{where}/nowhere"}, to="A/1")
    client.call("btw.ask", **asked, to="A/1")
    for epic in ("none", "../ran", ".ran", "former"):
        client.call("btw.ask", **asked, to="A/1", epic=epic)
    client.call("btw.ask", **asked, to="A/2", epic="ran")
    client.call("btw.ask", **asked, to="B/1", epic="ran")
    client.call("btw.ask", **asked, to="A/1", epic="copied")
    client.call("btw.ask", **asked, to="A/1", chat=STAMP)
    client.call("btw.list", workspace=where, epic="ran")
    client.call("btw.leave", workspace=f"{where}/nowhere", aside="a")


@case(drives=True)
def beside_a_chat(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    chat = started["chat"]
    client.call("epic.attach", workspace=where, slot=started["slot"])
    opened = client.until(lambda one: one["type"] == "opened")
    client.until(listens)
    asked = {"workspace": where, "chat": chat, "aside": "a", "to": opened["key"]}
    client.call("btw.ask", **asked, question="what now?")
    client.call("btw.ask", **asked, question="and then?")
    client.call("btw.list", workspace=where, chat=chat)
    client.call("btw.leave", workspace=where)
    client.call("btw.list", workspace=where, chat=chat)
    client.call("chat.say", workspace=where, slot=started["slot"], text="")
    client.until(ended)
