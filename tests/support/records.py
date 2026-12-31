"""Epics and chats as files: what a run left, read back, and one written as a run writes it.

Read and written here off `protocol/daemon/schemas/epic-record.schema.json` and
`chat-record.schema.json`, by no code of the daemon's, so that a test looks at what a daemon
left on disk whichever daemon it was, and stages a record no daemon had to run.
"""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import socket
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from hmz.sdk._internal.model.epics import (
    FLOW,
    Called,
    Drove,
    Ran,
    Session,
)
from hmz.sdk._internal.model.machines import SPELLING
from hmz.sdk._internal.places import data
from hmz.sdk.client import Client
from tests.support.doubles_daemon import until

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

__all__ = [
    "ACCOUNTING",
    "CHATTED",
    "HELD",
    "JOURNAL",
    "RESUME",
    "SESSIONS",
    "Epic",
    "called",
    "chats",
    "epics",
    "every",
    "lines",
    "logs",
    "note",
    "read",
    "sessions",
    "under",
    "where",
]

#: The record of a run, and that of a chat, each in the directory of its own.
JOURNAL = "epic.jsonl"
CHATTED = "chat.jsonl"

#: The kind of a chat's record.
CHAT = "chat"

#: Where the sessions of a run are kept, a directory per CLI, laid out as its home is.
SESSIONS = "sessions"

#: The engine's journal of a resumable run.
RESUME = "resume.jsonl"

#: The file whose lock says that a run is going.
HELD = ".held"

#: The rule a run says it counts what it spends by.
ACCOUNTING = 4

_PLAIN = re.compile(r"[^A-Za-z0-9]")
_LEGIBLE = re.compile(r"[^A-Za-z0-9._@-]+")


def _now() -> str:
    now = datetime.datetime.now(datetime.UTC)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _slug(workspace: Path | str | None) -> str:
    return _PLAIN.sub("-", str(Path(workspace or Path.cwd()).resolve()))


def under(workspace: Path | str | None = None) -> Path:
    """Where the epics of one workspace are kept."""
    return data() / "epics" / _slug(workspace)


def _holding(kept: Iterable[Path], record: str) -> list[Path]:
    found = [
        at.parent for one in kept if one.is_dir() for at in one.glob(f"[!.]*/{record}")
    ]
    return sorted(found, key=lambda one: one.name)


def _all(kind: str) -> list[Path]:
    kept = data() / kind
    return list(kept.iterdir()) if kept.is_dir() else []


def epics(workspace: Path | str | None = None) -> list[Path]:
    """The epics run in one workspace, oldest first."""
    return _holding([under(workspace)], JOURNAL)


def every() -> list[Path]:
    """Every epic of this machine's, oldest first."""
    return _holding(_all("epics"), JOURNAL)


def going(at: Path) -> bool:
    """Whether whatever holds an epic or a chat open still does."""
    try:
        held = os.open(at / HELD, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(held)
    return False


def chats(workspace: Path | str | None = None) -> list[Path]:
    """The chats of one workspace, or of every one, oldest first."""
    if workspace is None:
        return _holding(_all("chats"), CHATTED)
    return _holding([data() / "chats" / _slug(workspace)], CHATTED)


def pushed_as(at: Path) -> str:
    """Where in a backup's repository one goes: `<machine>/<workspace>/<its name>`."""
    here = re.sub(r"[^A-Za-z0-9_-]", "-", socket.gethostname().split(".")[0])
    return f"{here or 'machine'}/{at.parent.name}/{at.name}"


def journal(at: Path) -> Path:
    """The record of one directory: an epic's, or a chat's."""
    own = at / JOURNAL
    return own if own.is_file() else at / CHATTED


def lines(at: Path) -> list[dict[str, Any]]:
    """Every whole line of one record, or of the epic's or chat's directory holding one."""
    record = journal(at) if at.is_dir() else at
    try:
        text = record.read_text()
    except OSError:
        return []
    said: list[dict[str, Any]] = []
    for line in text.splitlines():
        with contextlib.suppress(ValueError):
            said.append(json.loads(line))
    return said


def _here(events: Sequence[Mapping[str, Any]]) -> int:
    """Where this machine's own lines begin: after the last import, if there is one."""
    came = [at for at, one in enumerate(events) if one["event"] == "imported"]
    return came[-1] + 1 if came else 0


def sessions(epic: Path) -> list[Session]:
    """Every session a run opened, in its own record and in those of the flows it called."""
    held: list[Session] = []
    for record in (journal(epic), *sorted(epic.glob("epic.*.jsonl"))):
        events = lines(record)
        flow = str(events[0].get("flow") or "") if events else ""
        held += [
            Session(
                agent=one["agent"],
                backend=one["backend"],
                provider=one["provider"],
                ident=one["session"],
                name=one["name"],
                at=one["at"],
                flow=flow,
                parent=one.get("parent", ""),
                record=record.name,
                where=one.get("where", ""),
                harness=one.get("harness", ""),
            )
            for one in events
            if one["event"] == "opened"
        ]
    return sorted(held, key=lambda one: one.at)


def where(epic: Path, session: Session) -> Path:
    """Where a session is kept, laid out as its CLI lays out its home."""
    return epic / (session.where or f"{SESSIONS}/{session.name}")


def logs(epic: Path, session: Session) -> dict[str, Path]:
    """The files a session was logged to, each by where it is under :func:`where`."""
    home = where(epic, session)
    return {
        str(one.relative_to(home)): one
        for one in sorted(home.rglob("*"))
        if session.ident in one.name and one.is_file()
    }


def _calls(events: Sequence[Mapping[str, Any]]) -> tuple[Called, ...]:
    ends = {one["epic"]: one["at"] for one in events if one["event"] == "returned"}
    return tuple(
        Called(
            flow=one["flow"],
            task=one["task"],
            record=one["epic"],
            began=one["at"],
            ended=ends.get(one["epic"], ""),
        )
        for one in events
        if one["event"] == "called"
    )


def _spent(events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """What a record spent, over every opening of it: a cost only where each says one.

    An opening says it in its final `usage`, else in its last `spending`.
    """
    openings: list[Mapping[str, Any]] = [{}]
    for one in events:
        if one["event"] == "reopened":
            openings.append({})
        elif one["event"] == "usage" or (
            one["event"] == "spending" and openings[-1].get("event") != "usage"
        ):
            openings[-1] = one
    if not any(openings):
        return None
    held: dict[str, Any] = {}
    for one in openings:
        for key, value in one.items():
            if key not in ("event", "at"):
                held[key] = held[key] + value if key in held else value
    if not all("cost" in one for one in openings):
        held.pop("cost", None)
    return held


def _kind_of(began: Mapping[str, Any]) -> str:
    """The kind of an epic: as its `began` says, a chat once having been the flow `chat`."""
    kind = began.get("kind")
    if kind is None:
        return CHAT if began.get("flow") == CHAT else FLOW
    return CHAT if kind == CHAT else FLOW


def read(at: Path) -> Ran | None:
    """What one run or chat was, off its record; None where there is no record there."""
    events = lines(at)
    if not events or events[0].get("event") != "began":
        return None
    began = events[0]
    said = [began, *(one for one in events if one["event"] == "set")]

    def last(key: str, otherwise: Any) -> Any:
        return next((one[key] for one in reversed(said) if key in one), otherwise)

    kind = CHAT if journal(at).name == CHATTED else _kind_of(began)
    opened = [one for one in events if one["event"] == "reopened"]
    since = events.index(opened[-1]) + 1 if opened else 0
    ended = [one for one in events[since:] if one["event"] == "ended"]
    task = str(began.get("task") or "")
    envs = tuple(began.get("envs") or ())
    first = (task.strip().splitlines() or [""])[0].rstrip()
    return Ran(
        at=at,
        flow="" if kind == CHAT else str(began.get("flow") or ""),
        task=task,
        workspace=str(began.get("workspace") or ""),
        began=began.get("at", ""),
        ended=ended[-1]["at"] if ended else "",
        how=ended[-1].get("how", "") if ended else "",
        error=ended[-1].get("error", "") if ended else "",
        agents=tuple(
            Drove(**{key: one.get(key, "") for key in Drove._fields})
            for one in last("agents", ())
        ),
        sessions=tuple(sessions(at)),
        called=_calls(events),
        resumable=bool(began.get("resumable")),
        ref=began.get("ref", ""),
        envs=envs,
        used=tuple(began.get("used", envs)),
        params=began.get("params") or {},
        budget=began.get("budget"),
        picked_up=began.get("picked_up", ""),
        profile_flow=bool(began.get("profile_flow")),
        profile_environment=bool(began.get("profile_environment")),
        spent=_spent(events),
        reopened=opened[-1]["at"] if opened else "",
        backup=() if _here(events) else tuple(began.get("backup") or ()),
        backed={
            one["to"]: {
                "at": one["at"],
                "ok": one["ok"],
                "error": one.get("error", ""),
                "why": one.get("why", ""),
            }
            for one in events[_here(events) :]
            if one["event"] == "backed"
        },
        kind=kind,
        prefer=last("prefer", "") if kind == CHAT else "",
        permission=last("permission", "") if kind == CHAT else "",
        title=last("title", "") or last("auto_title", "") or first,
        archived=last("archived", otherwise=False) is True,
        workdir=began.get("workdir", ""),
        env=last("env", "") if kind == CHAT else "",
        forked=began.get("forked", ""),
        adopted=began.get("adopted", ""),
        updated=events[-1].get("at", ""),
        ai=began.get("ai") is True,
    )


def called(agent: str, backend: str, provider: str, ident: str) -> str:
    """What a run calls one session: which agent, CLI, account and session it is."""
    who, cli, account, said = (
        _LEGIBLE.sub("-", one).strip("-")
        for one in (agent, backend, provider or "local", ident)
    )
    return f"{who}-{cli}@{account}-{said}"


def note(at: Path, event: str, **said: Any) -> None:
    """Appends one line to a record, as what happens to a run beside it is written."""
    with journal(at).open("a") as kept:
        kept.write(json.dumps({"event": event, "at": _now(), **said}) + "\n")


class Epic:
    """One epic or chat staged: its record, and the lock that says it is going till it ends.

    As a block it ends as it is left: `done`, or `failed` where something was raised.
    """

    def __init__(
        self,
        flow: str,
        task: str,
        workspace: Path | None = None,
        *,
        kind: Literal["flow", "chat"] = "flow",
        ref: str = "",
        agents: Sequence[Drove] = (),
        envs: Sequence[str] = (),
        params: Mapping[str, Any] | None = None,
        budget: Mapping[str, Any] | None = None,
        resumable: bool = False,
        backup: Sequence[str] = (),
        ai: bool = False,
        profile_flow: bool = False,
        **also: Any,
    ) -> None:
        here = (workspace or Path.cwd()).resolve()
        chat = kind == CHAT
        # Never the same moment twice: a name is what the order of them is read from.
        time.sleep(0.002)
        now = datetime.datetime.now(datetime.UTC)
        stamp = f"{now:%Y%m%dT%H%M%S}.{now.microsecond // 1000:03d}Z"
        at = data() / ("chats" if chat else "epics") / _slug(here)
        self.path = at / f"{stamp}-{uuid.uuid4().hex[:6]}"
        self.path.mkdir(parents=True)
        self.record = CHATTED if chat else JOURNAL
        self._lock = os.open(self.path / HELD, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        if resumable:
            (self.path / RESUME).write_text('{"t":"journal","v":1}\n')
        began: dict[str, Any] = {
            "task": task,
            "workspace": str(here),
            "pid": os.getpid(),
            "agents": [one._asdict() for one in agents],
        }
        if not chat:
            began |= {
                "kind": kind,
                "flow": flow,
                "resumable": resumable,
                "cost_accounting": ACCOUNTING,
                "envs": list(envs),
                "params": dict(params or {}),
                "spelling": SPELLING,
                "held": {"ino": os.fstat(self._lock).st_ino},
            }
        given = {
            "ref": ref,
            "budget": budget and dict(budget),
            "backup": list(backup),
            "ai": ai,
            "profile_flow": profile_flow,
            **also,
        }
        self.write("began", **began, **{key: one for key, one in given.items() if one})
        if not chat:
            self.write("spending", cost=0.0, output_tokens=0, seconds=0.0)

    @property
    def journal(self) -> Path:
        """The file its record is in."""
        return self.path / self.record

    @property
    def resume(self) -> Path:
        """Where the state it is picked up from is kept."""
        return self.path / RESUME

    def write(self, event: str, **said: Any) -> None:
        """Appends one line."""
        with (self.path / self.record).open("a") as kept:
            kept.write(json.dumps({"event": event, "at": _now(), **said}) + "\n")

    def session(
        self,
        agent: str,
        backend: str,
        provider: str,
        ident: str,
        parent: str = "",
        where: Path | None = None,
    ) -> None:
        """Writes down a session one of the agents opened, kept in the epic or `where`."""
        self.write(
            "opened",
            agent=agent,
            backend=backend,
            provider=provider or "local",
            session=ident,
            name=called(agent, backend, provider, ident),
            where=str(where) if where else f"{SESSIONS}/{backend}",
            **({"parent": parent} if parent else {}),
        )

    def called(self, flow: str, task: str = "", *, resumable: bool = False) -> Call:
        """Writes down a flow this one called, in a record of its own beside this one."""
        named = _LEGIBLE.sub("-", flow).strip("-")
        record = f"epic.{named}_{uuid.uuid4().hex[:6]}.jsonl"
        self.write("called", flow=flow, task=task, epic=record)
        return Call(self, record, flow, task, resumable=resumable)

    def artifact(self, name: str, data: bytes) -> str:
        """Registers one file the run kept, and answers its digest."""
        digest = hashlib.sha256(data).hexdigest()
        (self.path / "artifacts").mkdir(exist_ok=True)
        (self.path / "artifacts" / digest).write_bytes(data)
        self.write("artifact", name=name, size=len(data), digest=digest)
        return digest

    def stopped(self) -> None:
        """Ends it as one stopped by hand, or by what it was allowed to spend."""
        self.ends("stopped")

    def ends(self, how: str) -> None:
        """Ends it, once: whatever ends it afterwards is not written."""
        if self._lock >= 0:
            self.write("ended", how=how)
            os.close(self._lock)
            self._lock = -1

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        self.ends("done" if kind is None else "failed")


class Call:
    """The record of one flow another called."""

    def __init__(
        self, caller: Epic | Call, record: str, flow: str, task: str, *, resumable: bool
    ) -> None:
        self._caller = caller
        self._flow = flow
        self.path: Path = caller.path
        self.record = record
        self.write(
            "began",
            flow=flow,
            task=task,
            workspace=lines(self.path)[0]["workspace"],
            resumable=resumable,
            under=caller.record,
        )

    @property
    def journal(self) -> Path:
        """The file its record is in."""
        return self.path / self.record

    write = Epic.write
    session = Epic.session
    called = Epic.called

    def ended(self, how: str = "done") -> None:
        """Ends this call, and says in its caller's record that it returned."""
        self.write("ended", how=how)
        self._caller.write("returned", flow=self._flow, epic=self.record)


def backs_up(at: Path, target: str) -> None:
    """Backs an epic or a chat up to one target now, the daemon doing it, and waits for it."""
    before = _backed(at, target)
    with Client.local() as hmz:
        if journal(at).name == CHATTED:
            hmz.call("chat.backup", {"chat": at.name, "to": [target]})
        else:
            hmz.call("runs.backup", {"name": at.name, "to": [target]})
    assert until(lambda: _backed(at, target) != before, 60)
    assert _backed(at, target)["ok"], _backed(at, target)


def _backed(at: Path, target: str) -> dict[str, Any]:
    """How an epic's last backup to one target went, or nothing where there is none yet."""
    ran = read(at)
    return {} if ran is None else ran.backed.get(target, {})
