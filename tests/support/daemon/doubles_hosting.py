"""Stand-in doubles shared by runtime doing unit tests (`test_hosting`, `test_desk`)."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from hmz.flows import Budget, Usage
from hmz.runtime.chatting import ChatEnd

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.runtime import Host

#: How long a test waits for something another thread is doing.
PATIENCE = 10.0


@dataclass
class Config:
    model: str = "opus"
    machine: object = None


@dataclass(eq=False)
class Session:
    """One conversation, as far as the host reads one."""

    named: str | None = None
    forks: bool = False
    said: list[str] = field(default_factory=list[str])
    refuses: BaseException | None = None
    given: threading.Event = field(default_factory=threading.Event)
    #: What a word put to it waits for before it is through, where something is.
    lands: threading.Event | None = None
    #: Whether the turn it is taking was cut off.
    cut_off: bool = False

    def interject(self, text: str) -> None:
        self.said.append(text)
        self.given.set()
        if self.lands is not None:
            assert self.lands.wait(PATIENCE)
        if self.refuses is not None:
            raise self.refuses

    def close(self) -> None:
        pass


@dataclass(eq=False)
class Agent:
    """A coganchor agent, as far as the host reads one."""

    counts: frozenset[str] = frozenset({"turns"})

    #: Its own name, not the role it fills.
    id: str = "NeiKos496"
    backend: str = "claude"
    config: Config = field(default_factory=Config)
    sessions: list[Session] = field(default_factory=list[Session])
    waiting: object = None
    #: Where it keeps its sessions, where somebody has said.
    keeps: Path | None = None
    #: The price list its run read as it started: none, which is the list as it is kept.
    prices: object = None
    #: Whether every token it spends is reported at the model that served it.
    attributes: bool = True
    #: Whether it was told to take no further turn.
    stopped: bool = False

    def kept(self) -> Path | None:
        return None


@dataclass
class Event:
    kind: str = "text"
    text: str = ""
    whose: str = "agent"
    tokens: dict[str, int] = field(default_factory=dict[str, int])
    spent: dict[str, float] = field(default_factory=dict[str, float])
    models: dict[str, Any] = field(default_factory=dict[str, Any])


@dataclass(frozen=True)
class Role:
    name: str
    auto: bool = False


@dataclass
class Declaration:
    agents: tuple[Role, ...] = (Role("builder"), Role("outworlder", auto=True))


@dataclass(eq=False)
class FakeRun:
    """A run the host drives, held going until it is let go of or stopped."""

    flow: str = "ralph"
    ref: str = "official/ralph"
    kind: str = "flow"
    #: What its start is called: as asked, or one of its own, as a runner's is.
    attempt: str = "its-own-attempt"
    declaration: Declaration = field(default_factory=Declaration)
    budget: Budget = field(default_factory=lambda: Budget(cost=2.0))
    usage: Usage = field(default_factory=lambda: Usage(cost=0.5))
    profile_flow: bool = False
    profile_environment: bool = False
    backup: tuple[str, ...] = ()
    epic: Path | None = None
    blind: str = ""
    raises: BaseException | None = None
    #: What admitting it raises, as strict cost caps refuse a start.
    refuses: BaseException | None = None
    agents: list[Agent] = field(default_factory=list[Agent])
    names: dict[str, str] = field(default_factory=lambda: {"builder": "NeiKos496"})
    listener: Callable[..., None] | None = None
    opener: Callable[..., None] | None = None
    noticer: Callable[[str], None] | None = None
    going: threading.Event = field(default_factory=threading.Event)
    released: threading.Event = field(default_factory=threading.Event)
    stopped: bool = False
    lingers: bool = False
    #: What the run holds, as its engine lists it: None for nothing yet.
    envs: Any = None
    closed: int = 0

    def watch(self, listener: Callable[..., None]) -> None:
        self.listener = listener

    def opened(self, callback: Callable[..., None]) -> None:
        self.opener = callback

    def noticed(self, callback: Callable[[str], None]) -> None:
        self.noticer = callback

    def unreadable(self) -> str:
        return self.blind

    def admit(self) -> None:
        if self.refuses is not None:
            raise self.refuses

    def run(self) -> None:
        self.going.set()
        assert self.released.wait(PATIENCE), "the test never let the run go"
        if self.stopped:
            raise asyncio.CancelledError
        if self.raises is not None:
            raise self.raises

    def stop(self) -> None:
        self.stopped = True
        if not self.lingers:
            self.released.set()

    def close(self) -> None:
        self.closed += 1
        self.stopped = True
        self.released.set()


@dataclass(frozen=True)
class Native:
    """One entry of a harness's native catalogue, as far as a chat's host reads one."""

    sigil: str
    name: str
    about: str
    how: str


@dataclass(frozen=True)
class Offered:
    """One flow on offer, as far as a chat's host reads one."""

    name: str
    about: str = ""


@dataclass(eq=False)
class FakeChat:
    """The chat a host has, as far as the host reads one: its preference and catalogue."""

    prefer: str | None = None
    permission: str | None = "workspace-write"
    catalog: list[Native] = field(default_factory=list[Native])
    listed: bool = True
    #: Whether it is between turns, where it says so before it asks what to say next.
    between: bool = False

    def prefers(self, prefer: str) -> None:
        self.prefer = prefer

    def permits(self, permission: str) -> None:
        self.permission = permission

    #: What it is carried on with, as `-a` spells it, once it is given another.
    agent: str = "claude/opus:high"

    @property
    def spec(self) -> Any:
        return SimpleNamespace(agent=self.agent)

    def runs(self, agent: str) -> None:
        from hmz.runtime.chatting import KeptAs

        if not agent.startswith("claude/"):
            raise KeptAs("a chat keeps its harness")
        if agent == "claude/":
            raise ValueError("claude/ names no model")
        self.agent = agent

    def natives(self) -> list[Native]:
        return list(self.catalog)


@dataclass(eq=False)
class FakeChatting:
    """A chat held as a run is, talking to its person: each line said answered by an echo."""

    agent: str
    task: str
    person: Any
    resume: Path | None = None
    prefer: str | None = None
    kind: str = "chat"
    flow: str = ""
    ref: str = ""
    budget: None = None
    usage: Usage = field(default_factory=Usage)
    profile_flow: bool = False
    profile_environment: bool = False
    backup: tuple[str, ...] = ()
    agents: list[Agent] = field(default_factory=list[Agent])
    epic: Path | None = None
    names_epic: bool = True
    chat: FakeChat = field(default_factory=FakeChat)
    asks: list[tuple[str, tuple[str, ...]]] = field(
        default_factory=list[tuple[str, tuple[str, ...]]]
    )
    answers: list[str | None] = field(default_factory=list[str | None])
    lines: list[str] = field(default_factory=list[str])
    fails: BaseException | None = None
    going: threading.Event = field(default_factory=threading.Event)
    stopped: bool = False
    #: Whether a turn is going, which `interrupt` stops; and how many it stopped.
    turning: bool = False
    interrupted: int = 0

    def interrupt(self) -> bool:
        if not self.turning:
            return False
        self.turning = False
        self.interrupted += 1
        return True

    def watch(self, listener: Callable[..., None]) -> None:
        del listener

    def opened(self, callback: Callable[..., None]) -> None:
        del callback

    def noticed(self, callback: Callable[[str], None]) -> None:
        del callback

    def unreadable(self) -> str:
        return ""

    def run(self) -> ChatEnd:
        self.going.set()
        if self.fails is not None:
            raise self.fails
        self.epic = self.epic or Path("/chats/20260101-chat")
        return asyncio.run(self._talks())

    async def _talks(self) -> ChatEnd:
        said = self.task or await self.person.next("")
        while said:
            if self.asks:
                question, options = self.asks.pop(0)
                self.answers.append(await self.person.ask(question, options))
            said = await self.person.next(f"you said {said}")
            self.lines.append(said)
        assert self.epic is not None
        return ChatEnd(self.epic, "stopped")

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.stopped = True


@dataclass
class Flows:
    calls: tuple[Any, ...] = ()
    broken: bool = False
    offered: tuple[Offered, ...] = ()

    def all(self) -> tuple[Offered, ...]:
        return self.offered

    def running(self) -> tuple[Any, ...]:
        if self.broken:
            raise RuntimeError("no tree")
        return self.calls


@dataclass
class Epics:
    """What a workspace wrote down, as far as starting a chat reads it: its chats, by name."""

    kept: dict[str, Path] = field(default_factory=dict[str, Path])

    def chat(self, said: str) -> Path | None:
        return self.kept.get(said)

    def read(self, epic: Path, *, strict: bool = False) -> Any:
        del epic, strict
        return SimpleNamespace(
            agents=[SimpleNamespace(spec="claude/opus:high")], permission="read-only"
        )


@dataclass
class Workspace:
    """The `Hmz` a host is made for, as far as the host reads one."""

    workspace: Path
    flows: Flows = field(default_factory=Flows)
    epics: Epics = field(default_factory=Epics)
    runs: list[FakeRun] = field(default_factory=list[FakeRun])
    asked: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    refuses: BaseException | None = None
    next_run: FakeRun | None = None
    chats: list[FakeChatting] = field(default_factory=list[FakeChatting])
    asked_chats: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    failing: BaseException | None = None

    def chat(
        self,
        agent: str,
        task: str,
        *,
        person: Any,
        resume: str | None = None,
        prefer: str | None = None,
        role: Any = None,
        permission: str | None = None,
        worktree: bool = False,
        env: str = "",
    ) -> FakeChatting:
        self.asked_chats.append(
            {"agent": agent, "task": task, "resume": resume, "prefer": prefer}
            | ({} if role is None else {"role": role})
            | ({} if permission is None else {"permission": permission})
            | ({"worktree": True} if worktree else {})
            | ({"env": env} if env else {})
        )
        made = FakeChatting(
            agent,
            task,
            person,
            resume=Path(resume) if resume else None,
            prefer=prefer,
            epic=Path(resume) if resume else None,
            fails=self.failing,
        )
        self.chats.append(made)
        return made

    def run(self, flow: str, task: str, **said: Any) -> FakeRun:
        if self.refuses is not None:
            raise self.refuses
        self.asked.append({"flow": flow, "task": task, **said})
        made = self.next_run or FakeRun(flow=flow)
        made.attempt = said.get("attempt") or made.attempt
        self.next_run = None
        self.runs.append(made)
        return made


@dataclass
class Outworlders:
    """What the host hands a run for whoever is outside it: `ask`, `away`, `show`, `faces`."""

    ask: Callable[[Any], str | None] | None = None
    away: Callable[[str], bool] | None = None
    show: Callable[[str, str, tuple[dict[str, Any], ...]], None] | None = None
    faces: Callable[[Any], None] | None = None

    def __call__(
        self,
        *,
        ask: Callable[[Any], str | None],
        away: Callable[[str], bool],
        show: Callable[[str, str, tuple[dict[str, Any], ...]], None],
        faces: Callable[[Any], None],
    ) -> str:
        self.ask, self.away, self.show, self.faces = ask, away, show, faces
        return "outworlder"


class Told:
    """One frontend's end: everything it has been told, in the order it was told."""

    def __init__(
        self,
        host: Host,
        name: str = "",
        *,
        replay: bool = True,
        since: tuple[str, int] | None = None,
    ) -> None:
        self.seen: list[dict[str, Any]] = []
        self._landed = threading.Condition()
        self.host = host
        self.client = host.attach(name, "sdk", self._told, replay=replay, since=since)

    def _told(self, message: dict[str, Any]) -> None:
        with self._landed:
            self.seen.append(message)
            self._landed.notify_all()

    def waits(self, what: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """The first message it was told that `what` says yes to, waited for."""
        with self._landed:
            found = self._landed.wait_for(
                lambda: next((one for one in self.seen if what(one)), None),
                timeout=PATIENCE,
            )
        assert found is not None, f"never told: {[one['type'] for one in self.seen]}"
        return found

    def told(self, kind: str, /, **fields: Any) -> dict[str, Any]:
        """The first message of a kind saying all of `fields`, waited for."""
        return self.waits(
            lambda one: (
                one["type"] == kind
                and all(one.get(key) == value for key, value in fields.items())
            )
        )

    def snapshot(self) -> list[dict[str, Any]]:
        """What it has been told so far."""
        with self._landed:
            return list(self.seen)

    def asks(self, do: str, **said: Any) -> dict[str, Any]:
        return self.host.asked(self.client, {"do": do, **said})
