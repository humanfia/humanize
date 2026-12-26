"""Conversations of a CLI whose files only a supervisor can have it keep with those of its run."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case
from .chat import ended, listens
from .drivers import OWN
from .flowverses import put

if TYPE_CHECKING:
    from sides import Side

MANIFEST = """\
format = "0"
type = "harness-driver"
id = "nested"
name = "Nested"
description = "A CLI whose conversations are deep in its home."

[driver]
object = "nested_driver:Driver"
agent-mixins = ["fork"]
reflective = ["cli", "mcp"]
environment = true
"""

DRIVER = """\
import json

from hmz.harnessdrivers import Profile
from hmz.harnessdrivers.engine import (
    AgentBase, AgentConfig, CommandSessionBase, Event,
)


class Session(CommandSessionBase):
    protocol = True

    def _turn(self, prompt):
        argv = ["nested"]
        if self._id is not None:
            argv += ["--resume", self._id]
        elif self._forked_from is not None:
            argv += ["--fork", self._forked_from]
        return argv, prompt

    def _reads(self, line, *, error):
        return ()

    def _result(self, transcript):
        said = json.loads(transcript.strip().splitlines()[-1])
        return Event(kind="result", text=said["answer"])

    def _read_session_id(self, transcript):
        return json.loads(transcript.strip().splitlines()[-1])["session"]


class Agent(AgentBase):
    def new(self, cwd=None):
        return Session(self, cwd)


class Driver:
    profile = Profile(
        name="nested", aliases=("nested",), home_var="NESTED_HOME", home_dir=".nested",
        logs=("own/sessions/*.jsonl",), efforts=("high", "low"), forks=True,
        sessions=("own/sessions",),
    )
    agent = Agent
    config = AgentConfig
"""

#: Answers with all it was told, which it reads where it keeps it.
CLI = """\
import json, os, pathlib, sys
at = pathlib.Path(os.environ.get("NESTED_HOME") or pathlib.Path.home() / ".nested")
at /= "own/sessions"
at.mkdir(parents=True, exist_ok=True)
how, had = sys.argv[1:] or ("", "")
told = json.loads((at / f"{had}.jsonl").read_text()) if had else []
mine = had if how == "--resume" else f"nested-{len(list(at.iterdir())) + 1}"
told.append(sys.stdin.read().strip().splitlines()[-1])
(at / f"{mine}.jsonl").write_text(json.dumps(told) + "\\n")
print(json.dumps({"session": mine, "answer": " | ".join(told)}))
"""

AGENT = "nested/any"


@case(drives=True, differs=OWN)
def nested(on: Side) -> None:
    """A chat with it is had, gone on with once it has ended, and asked of while it is not going."""
    source = on.root / "srv/nested"
    put(source / "hmz.toml", MANIFEST)
    put(source / "nested_driver.py", DRIVER)
    on.program("nested", CLI)
    client = on.start()
    client.call("harnessdrivers.install", source=str(source))
    where = str(on.project)
    chat = ""
    for task in ("one", "two"):
        given = {"workspace": where, "agent": AGENT, "task": task}
        if chat:
            given["resume"] = chat
        started = client.call("chat.start", **given)
        chat = chat or started["chat"]
        at = {"workspace": where, "slot": started["slot"]}
        client.call("epic.attach", **at)
        client.until(listens)
        client.call("chat.say", **at, text="more")
        client.until(listens)
        client.call("chat.say", **at, text="")
        client.until(ended)
        client.call("chat.get", chat=chat)
