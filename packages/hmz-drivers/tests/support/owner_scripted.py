"""An owner whose programs are the scripted ones a test has in place of `subprocess.Popen`.

What a driver's owner starts is asked of :class:`~tests.support.harness.doubles_u4.Spawner`, so
a test of a driver whose class says `starts = "owner"` reads the command, the environment and the
directory of each as it does of one the driver starts itself.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import os
import shutil
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

import psutil

from hmz.drivers.harnessdriving.faults import told
from hmz.harnessdrivers._engine.owned import (
    Look,
    Missing,
    Owned,
    Owner,
    Permit,
    Refused,
    Running,
    Runs,
)

from .harness_programs import (
    KEPT,
    TOOLS,
    Kept,
    Program,
    closes,
    edits,
    gone,
    houses,
    links,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

    from hmz.harnessdrivers._engine.base import AgentBase
    from hmz.harnessdrivers._engine.owned import Start

#: Whether a home, a program or a file was asked for of a session that is no longer open.
_NOTHING: dict[str, Any] = {}


def _text(file: Path) -> str:
    """What a file says, as an owner answers it: one that it cannot read as text is refused."""
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        said = f"{file} is no text in UTF-8: correct it."
        raise Refused(errno.EIO, said) from told("HarnessUnrecoverable", said)


def fenced[Agent: AgentBase](
    agent: Agent,
    *rules: tuple[str, str],
    online: bool = True,
    whole: bool = False,
    **over: Any,
) -> Agent:
    """That agent, whose owner holds its next session to those rules.

    Args:
      agent: One that an owner of a test's has given a session.
      *rules: What it is held to, or nothing for one that reads everything and writes where it
        works.
      online: Whether it may reach the network.
      whole: Whether it writes whatever its user may.
      **over: What `runs` says besides.
    """
    held = agent.owned
    cwd = held.runs.cwd
    permit = Permit(
        rules=rules or (("/", "read"), (cwd, "write")),
        cwd=cwd,
        online=online,
        fenced=True,
        whole=whole,
    )
    agent.owned = replace(
        held, runs=replace(held.runs, **{"fenced": True, **over}), permit=permit
    )
    if isinstance(held.owner, Scripted):
        held.owner.permit = permit
    return agent


def serving[Agent: AgentBase](agent: Agent, tool: str, program: str = TOOLS) -> Agent:
    """That agent, whose owner has a flow's tool of that name served as its CLI starts that.

    Which answers with what it was called with, as JSON, or as another `program` does.
    """
    held, serves = agent.owned, (sys.executable, "-c", program, tool)
    agent.owned = replace(held, runs=replace(held.runs, tools=serves))
    return agent


#: A hook that refuses whatever it is asked of, saying what that was.
_REFUSES = """
import json, sys
asked = json.loads(sys.stdin.read())
said = f"never {asked['tool_name']} {json.dumps(asked['tool_input'])}"
print(json.dumps({"hookSpecificOutput": {
    "hookEventName": asked["hook_event_name"],
    "permissionDecision": "deny", "permissionDecisionReason": said}}))
"""


def refusing[Agent: AgentBase](agent: Agent) -> Agent:
    """That agent, whose owner has each hook of its CLI's own table refuse what it is asked of.

    The reason it gives is `never`, the tool and what the tool was to take, as JSON.
    """
    held, hook = agent.owned, (sys.executable, "-c", _REFUSES)
    agent.owned = replace(held, runs=replace(held.runs, hook=hook))
    return agent


@dataclass(frozen=True, slots=True)
class Held:
    """What a test has an agent held to: to read everything and write nothing, but for these.

    Attributes:
      write: What it writes.
      deny: What it does not even read.
      read: What it reads, where that is not everything.
      online: Whether it reaches the network.
    """

    write: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    read: tuple[str, ...] = ("/",)
    online: bool = True

    def on[Agent: AgentBase](self, agent: Agent) -> Agent:
        """That agent, held to it."""
        rules = [
            *((one, "read") for one in self.read),
            *((one, "write") for one in self.write),
            *((one, "none") for one in self.deny),
        ]
        whole = "/" in self.write
        return fenced(agent, *rules, online=self.online, whole=whole)


#: What a test's program is started by, where the test has put nothing in its place.
_POPEN = subprocess.Popen


class Ran(subprocess.Popen[Any]):
    """A program that is really run, which its owner looks at and ends with all it started."""

    def __init__(self, argv: Sequence[str], **over: Any) -> None:
        self.pid_here: int | None = None
        self.kin: frozenset[Any] = frozenset()
        self._stopped = False
        super().__init__(argv, start_new_session=True, **over)
        self.pid_here = self.pid
        self._all = Program("p1", {}, self, 0)

    @property
    def over(self) -> bool:
        """Whether all its output has come: it is read off it directly."""
        return self.poll() is not None

    def stops(self, grace: float) -> int:
        """Ends it and all it started."""
        self._stopped = True
        for sig, within in ((signal.SIGTERM, grace), (signal.SIGKILL, 10)):
            all_ = self._all.tree()
            for one in all_:
                with contextlib.suppress(psutil.Error):
                    one.send_signal(sig)
            gone(all_, within)
        return self.wait(30)

    def cleans(self, grace: float) -> None:
        """Ends what it left running, where nobody has yet."""
        if not self._stopped:
            self.stops(grace)

    def signals(self, sig: int, pids: Iterable[int] | None = None) -> None:
        """Signals it and all it started, or some of those alone."""
        for one in self._all.tree():
            if pids is None or one.pid in pids:
                with contextlib.suppress(psutil.Error):
                    one.send_signal(sig)

    def looks(self) -> Look:
        """Looks at it and at all it started."""
        tree: list[Running] = []
        for one in self._all.tree():
            with contextlib.suppress(psutil.Error):
                spent = int(sum(one.cpu_times()[:2]) * 1000)
                tree.append(Running(one.pid, one.ppid(), one.create_time(), spent))
        return Look(self.poll() is None, 0, tuple(tree))

    def forgets(self) -> None:
        """Has it ended, whoever says so."""
        threading.Thread(target=self.stops, args=(0,), daemon=True).start()


class Scripted:
    """One, of this machine.

    Attributes:
      asked: What each program was asked for with, as `process.start` and `process.run` have it.
      files: What `work.read` answers, by the path it is asked: the bytes, or why it is refused,
        in words or as what is raised.
      permit: What the session it last said of is held to, or None before it has.
      homes: Each home open, by what the owner calls it.
      opened: What each home was asked for with, as `home.open` has it.
      written: The text of each file written into a home, by its path in there, the last one's.
      user: The user's own home of the CLI, whose files a home is given a copy of as the first
        program is started in it: it is empty till then, and refused where it is not.
      keeps: Where the CLI of the harness named keeps what is its user's. A home of one is laid
        out as its owner does, links and all, and its variable names it to what starts in it.
    """

    def __init__(self, at: Path, user: Path | None = None, harness: str = "") -> None:
        self.at, self.user = at, user
        self.keeps: Kept | None = KEPT.get(harness)
        self.asked: list[dict[str, Any]] = []
        self.files: dict[str, bytes | str | Refused] = {}
        self.homes: dict[str, Path] = {}
        self.opened: list[Mapping[str, Any]] = []
        self.written: dict[str, str] = {}
        self._made = 0
        self._held: dict[str, dict[str, Any]] = {}
        self._ending: dict[str, Callable[[], None]] = {}
        self.permit: Permit | None = None

    def session(
        self,
        cwd: str | os.PathLike[str],
        rules: Sequence[tuple[str, str]] | None = None,
        *,
        online: bool = True,
        afar: bool = False,
        whole: bool = False,
        **over: Any,
    ) -> Owned:
        """A session of this owner's.

        Args:
          cwd: Where its CLI works.
          rules: What it is held to, or None for nothing.
          online: Whether it may reach the network.
          afar: Whether its work is on another machine.
          whole: Whether it writes whatever its user may, as one that writes their home does.
          **over: What `runs` says besides, `where` first of all.
        """
        fenced = rules is not None or not online
        said: dict[str, Any] = {
            "where": "here",
            "cwd": str(cwd),
            "home": None if self.user is None else str(self.user),
            "kept": None if self.user is None else str(self.user),
            "given": None,
            "unpacked": None,
            "skills": None,
            "answers": False,
            "fenced": fenced,
            "native": False,
            "tools": ("tools", "--stdio"),
            "hook": ("hook", "--stdio"),
            **over,
        }
        permit = Permit(
            rules=tuple(rules or ()),
            cwd=str(cwd),
            online=online,
            fenced=fenced,
            whole=whole,
        )
        self.permit = permit
        return Owned(
            owner=cast("Owner", self),
            session="s1",
            runs=Runs(**said),
            permit=permit,
            afar=afar,
        )

    def asks(
        self, method: str, given_up: Any = None, /, **params: Any
    ) -> dict[str, Any]:
        """Answers what the engine asks besides programs."""
        del given_up
        if method == "home.open":
            return self._opens(params)
        if method == "home.write":
            self._held[params["home"]]["writes"].append(params)
            files = params.get("files", ())
            self.written = {one["path"]: one["text"] for one in files}
        if method == "work.read":
            said = self.files.get(params["path"])
            if isinstance(said, Refused):
                raise said
            if isinstance(said, str):
                raise Refused(errno.EACCES, said)
            data = None if said is None else base64.b64encode(said).decode()
            return {"data": data}
        return _NOTHING

    def _opens(self, asked: Mapping[str, Any]) -> dict[str, Any]:
        self.opened.append(asked)
        self._made += 1
        id_ = f"h{self._made}"
        at = self.homes[id_] = self.at / "homes" / id_
        at.mkdir(parents=True)
        self._held[id_] = houses(at, asked)
        reads = asked.get("reads", ())
        texts = {
            one.name: _text(one)
            for one in self._users()
            if one.name in reads and self._reads(one)
        }
        files = {name: texts.get(name) for name in reads}
        return {"home": id_, "at": str(at), "files": files}

    def _reads(self, file: Path) -> bool:
        """Whether the permission of its session lets a file be read."""
        permit = self.permit
        return permit is None or not permit.fenced or permit.reads(str(file))

    def _users(self) -> list[Path]:
        """The files of the user's own home."""
        if self.user is None or not self.user.is_dir():
            return []
        return [one for one in self.user.iterdir() if one.is_file()]

    def _lays(self, home: str) -> None:
        """Lays a home out as the first program is started in it."""
        if not home or self._held[home]["laid"]:
            return
        held = self._held[home]
        if any(held["at"].iterdir()):
            raise Refused(errno.ENOTEMPTY, f"{held['at']} is not empty")
        held["laid"] = True
        if self.keeps is None or self.user is None:
            for one in self._users():
                shutil.copy(one, held["at"])
            return
        if self.keeps.sessions and not held["asked"].get("bare"):
            # Where its conversations are, which another program of the session reads again.
            (self.user / self.keeps.sessions).mkdir(parents=True, exist_ok=True)
        links(held, self.user, self.keeps.copied)
        edits(held, self.user, self.permit)

    def _named(
        self, home: str, argv: list[str], env: Mapping[str, str] | None
    ) -> tuple[list[str], Mapping[str, str] | None]:
        """A command and its environment, which name the home that it is started in."""
        if not home or self.keeps is None or self.user is None:
            return argv, env
        if self.keeps.flag:
            beside = os.path.relpath(self.homes[home], self.user.parent)
            return [argv[0], f"{self.keeps.flag}={beside}", *argv[1:]], env
        if not self.keeps.variable or self._held[home]["asked"].get("bare"):
            return argv, env
        has = dict(os.environ if env is None else env)
        return argv, has | {self.keeps.variable: str(self.homes[home])}

    # ------------------------------------------------------------------- programs

    def starts(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        lines: bool = False,
        **streams: Any,
    ) -> Any:
        """Has one started, held open."""
        del lines
        self._lays(start.home)
        self.asked.append(start.said(argv, env, cwd))
        runs: Any = Ran if subprocess.Popen is _POPEN else subprocess.Popen
        named, has = self._named(start.home, list(argv), env)
        try:
            made: Any = runs(
                named,
                env=has,
                cwd=cwd or start.cwd,
                **streams,
            )
        except FileNotFoundError as why:
            missing = Missing(errno.ENOENT, f"{argv[0]} is not installed")
            missing.kind, missing.filename = "HarnessNotInstalled", argv[0]
            raise missing from why
        return made

    def runs(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        input: bytes | None = None,  # noqa: A002 -- as `Owner.runs` names it
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        timeout: float | None = None,
        given_up: Any = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """Has one run to its end."""
        del given_up
        made = self.starts(
            start,
            argv,
            env=env,
            cwd=cwd,
            stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if isinstance(made, Ran):
            try:
                out, err = made.communicate(input, timeout=timeout)
            except subprocess.TimeoutExpired:
                made.stops(0)
                raise
        else:
            out, err = (one.encode() for one in made.communicate(timeout=timeout))
        return subprocess.CompletedProcess(list(argv), made.returncode, out, err)

    def running(self, session: str) -> list[Any]:
        """None that the engine is to look for: a test's have no processes of their own."""
        del session
        return []

    def ending(self, home: str, does: Callable[[], None]) -> None:
        """Has something done as a home is closed."""
        self._ending[home] = does

    def closes(self, home: str) -> None:
        """Forgets a home and removes it, once what is the user's of it is the user's."""
        held = self._held.pop(home)
        at = self.homes.pop(home)
        if (does := self._ending.pop(home, None)) is not None:
            does()
        if self.keeps is None or self.user is None:
            shutil.rmtree(at)
        else:
            closes(held, self.user)

    def later(self, what: Any) -> None:
        """Nothing: a test keeps no home past its own directory."""

    def leaves(self, session: str) -> None:
        """Nothing: a session of a test ends with it."""

    def with_session(self, session: str, closes: Callable[[], None]) -> None:
        """Nothing is told that a session ended."""
