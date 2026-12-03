"""What one run of one flow was, written down as it runs.

A flow drives several agents through many sessions, and every one of those sessions is written
down by the backend that ran it -- under an id of its own, in a directory of its own, saying
nothing about whose it was or what it was part of. The run itself is written nowhere. This is
that: which flow was run, on what, by which agents, and which sessions each of them opened as
it went -- each under the account it ran as. Enough to gather a trace of the run afterwards
out of the ids alone, and enough to find the sessions a run left behind.

Not what the sessions said. A backend's own log is the turn-by-turn record and this is not a
second copy of it: what is kept here is the shape of the run, one line per thing that happened
to it, and beside the lines the sessions themselves. Each agent of the run keeps them here --
its CLI's own session paths are answered from `sessions/<cli>/` for every turn it takes, laid
out exactly as that CLI lays out its home -- so the backend writes its log into the epic and
nowhere else, resumes and forks it from there, and the one copy of a run's sessions is the
run's.

One epic is one run, and one directory::

    ~/.local/share/hmz/epics/<workspace>/<when>-<which>/
        epic.jsonl                      what happened, a line at a time
        epic.<flow>_<which>.jsonl       the same, for one flow the run called
        resume.jsonl                    the engine's journal, for a flow that can be picked up
        profile.jsonl                   the programs it ran, for a run that profiled them
        flow-profile.jsonl              where the flow's own Python was, for one that profiled it
        sessions/<cli>/…                its sessions, where that CLI keeps them under its home
        traces/<when>.trace.json        what was gathered of it afterwards, to be read

A session a turn could not keep here -- one the target's own CLI took, one on a machine that
cannot supervise a turn, one in a machine set to `sessions_in_epic = false` -- stays where its CLI
keeps it, and the line that says it was opened says where that is. An epic written before
sessions were kept holds a directory of links per session instead, and still reads back.

A flow may call another, and a called flow opens sessions exactly as the flow that called it
does. So each call gets a record of its own beside the run's own, and the record of whatever
called it says what it called and which file to read it in. Still one run
and still one directory: a called flow is part of the run that called it, not another run.

One directory and one tree. A call made from inside a called flow is written under *that*
flow's record rather than under the run's, and says which one it was under, so a run five
flows deep with two of every level going at once reads back as the shape it ran in rather
than as thirty-one things one run did -- which is what :func:`tree` reads it as.

It opens when the flow starts and closes when the flow stops, however it stops -- finished,
failed, or interrupted. A closed epic of a flow is never reopened: running the flow again is
another run, with sessions of its own, and so another epic -- which is what a flow that says it
can be picked up again is picked up as.

A chat (:mod:`hmz.runtime.chatting`) is no epic, and is written down the same way, in a
directory of its own -- `~/.local/share/hmz/chats/<workspace>/<when>-<which>/`, its record
`chat.jsonl` and its sessions beside it -- by the same code: one assistant and one
conversation, and so no flow, params, envs or budget written down. It is the one record that
is opened again: a chat carried on is the same conversation, and so the same directory, which
says it was `reopened` rather than beginning twice, and says it was `set` each time something
of it is. A chat an
earlier Humanize wrote as an epic of kind `chat` is moved among the chats, as it stands, by
:func:`migrated`. What a
resumable flow keeps is the engine's journal
(:mod:`hmz.runtime.flowing.journaling`), written into the epic of the run keeping it; a run
picking it up is handed a copy of it in an epic of its own, which the engine compacts and goes
on appending to.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Self, cast

from hmz import data
from hmz.coganchor import backends

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from hmz.coganchor.agents import AgentBase
    from hmz.coganchor.machines import MachineConfig

    from .tracing.profile import Profiler, Sampler

__all__ = [
    "AUTO_TITLE",
    "BACKED",
    "CHAT",
    "CHATTED",
    "ENDINGS",
    "FLOW",
    "JOURNAL",
    "LOCAL",
    "RECORD",
    "RECORDS",
    "RESUME",
    "RUNNING",
    "SESSIONS",
    "TRACES",
    "UNFINISHED",
    "Called",
    "Drove",
    "Epic",
    "Ran",
    "Session",
    "Sub",
    "Uncarried",
    "adopted",
    "called",
    "chats",
    "chatted",
    "ending",
    "epics",
    "foreign",
    "forked",
    "found",
    "going",
    "harbor",
    "harnessed",
    "journal",
    "logs",
    "migrated",
    "note",
    "opened",
    "picks_up",
    "read",
    "records",
    "resumed",
    "sessions",
    "spending",
    "state",
    "tree",
    "under",
    "where",
]

#: What a directory may be called after: everything else in a path is flattened, the way the
#: agents themselves flatten a workspace into the folder they log it under.
_PLAIN = re.compile(r"[^A-Za-z0-9]")

#: What a session may be named with. Wider than the above, because this name is read as well
#: as written -- the backend, the account and the id are meant to be legible in it -- and
#: narrower than a path, because it is one directory name on somebody's filesystem.
_LEGIBLE = re.compile(r"[^A-Za-z0-9._@-]+")

#: The file an epic's own record is written to, inside the epic's directory.
JOURNAL = "epic.jsonl"

#: What a line saying how one backup of the epic went is, in its own record.
BACKED = "backed"

#: What the record of a flow another flow called is called, beside the run's own: which
#: flow it is of, and an id of that call rather than of the flow -- a flow called twice is
#: two records, since it is two runs of it and each opened its own sessions.
RECORD = "epic.{flow}_{ident}.jsonl"

#: Every such record of one epic, as a glob over its directory. It does not match the
#: run's own, which is the record of the flow nothing called.
RECORDS = "epic.*.jsonl"

#: Where the sessions the run opened are kept, a directory per CLI laid out as its home is.
SESSIONS = "sessions"

#: The engine's journal of a resumable run: what each flow call kept, and which calls ended.
#: What `--resume` and `/resume` pick a run up from, kept beside the run it was written by.
RESUME = "resume.jsonl"

#: What a run holds locked for as long as it is going, which is what says it is going: the
#: journal of a run under way reads exactly as the journal of one somebody stopped, and a
#: run picked up while the run it is picked up from goes on is two loops on one directory.
#: Held by the process, so a run killed outright lets go of it with its process.
_HELD = ".held"

#: Where the traces gathered of one run go, inside that run's own directory. A trace of a run
#: belongs with the run: the sessions it points at and the state it left are already there.
TRACES = "traces"

#: How an epic is said that has not ended and is still going, before its record says how.
RUNNING = "running"

#: How one is said that has not ended and is not going: killed where it stood, which no record
#: says the end of.
UNFINISHED = "unfinished"

#: Every way an epic can have gone, in the order a list of them is found by.
ENDINGS = (RUNNING, "done", "failed", "stopped", UNFINISHED)

#: The kind of an epic a flow runs, and of every epic whose record says no kind.
FLOW = "flow"

#: The kind of every chat's record, and of the epic an earlier Humanize wrote for a chat, which
#: :func:`migrated` moves among the chats.
CHAT = "chat"

#: The file a chat's record is written to, inside the chat's directory (Section 17 of
#: [DAEMON-AGENTS]).
CHATTED = "chat.jsonl"

#: The key of a chat record's `set` that gives the title generated for the chat, which any
#: `title` set outranks (Section 6.12.6 of [DAEMON-FILES]).
AUTO_TITLE = "auto_title"

#: What a session opened as the account this machine is already signed into is written under.
#: A word rather than the empty string it is configured as: this goes in a directory name and
#: in a listing, and both of those read better saying which account than saying nothing.
LOCAL = "local"


def _now() -> str:
    """This moment, as every file Humanize writes spells one."""
    return (
        datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    )


_stamped = datetime.datetime.min.replace(tzinfo=datetime.UTC)
_stamping = threading.Lock()


def _stamp() -> str:
    """This moment, as a name that sorts the way the moments do: to the millisecond.

    Never the same twice in one process, nor earlier than the last: two epics begun in one
    millisecond are named a millisecond apart, so that they sort in the order they began.
    """
    global _stamped  # noqa: PLW0603 -- the last stamp this process gave, under the lock
    with _stamping:
        _stamped = max(
            datetime.datetime.now(datetime.UTC),
            _stamped + datetime.timedelta(milliseconds=1),
        )
        return _stamped.strftime("%Y%m%dT%H%M%S.%f")[:-3] + "Z"


class Session(NamedTuple):
    """One session a run opened, as the run wrote it down.

    Attributes:
      agent: Whose it was, by the name the flow calls that agent.
      backend: The coding agent CLI that took its turns, which is what logged it.
      provider: The account those turns ran as, or `local` for the one this machine is
        already signed into.
      ident: The id the backend gave it, which is what a trace of the run is gathered by.
      name: What the run calls it -- which agent, which CLI, which account and which session,
        in one name.
      at: When it was opened.
      flow: The flow it was opened inside, as that flow was asked for: the run's own, or one
        the run called. "" for a session written down before a run said.
      parent: The id of the conversation this one was forked from, for a session a flow
        branched, and "" for one that started from nothing -- which is most of them. Written
        down because the backend does not: its log shows a session that began knowing things,
        and only the run can say which conversation it got them from. Which is what makes two
        branches of one conversation readable afterwards as the branches they were.
      record: The record of this epic it was written into, which is which *call* of that flow
        opened it. A flow called five times in one run is five records, and the name alone
        would make one flow of the five.
      where: Where it is kept, laid out as its CLI lays out its home: said from the epic --
        `sessions/<cli>` -- for one a turn kept in the run, and whole for one that stayed
        wherever its CLI keeps them. "" for a line that never said, which :func:`where` reads
        as the directory of links an epic written before sessions were kept holds.
      harness: Where its harness ran, for a session whose work was on another machine:
        `local` here, `env` natively on that machine, and `<backend>:<name>` on the runtime
        of that name -- one a harness setting named. "" for a session that worked here, where
        there was nowhere else for it to be.
    """

    agent: str
    backend: str
    provider: str
    ident: str
    name: str
    at: str = ""
    flow: str = ""
    parent: str = ""
    record: str = ""
    where: str = ""
    harness: str = ""


class Drove(NamedTuple):
    """One agent a run was given, as the run wrote it down.

    Attributes:
      agent: The role the flow calls it by.
      backend: The CLI it drives.
      model: What that CLI was asked to run.
      effort: How hard it was asked to think, "" for the CLI's own default.
      provider: The account it was configured to run as, or "" for this machine's own.
      name: What the agent is called, which its sessions are written down under; "" for
        one written before an agent had a name of its own.
    """

    agent: str
    backend: str
    model: str
    effort: str
    provider: str = ""
    name: str = ""

    @property
    def spec(self) -> str:
        """What it runs, spelled the way `-a` spells one after the role."""
        cli = f"{self.backend}@{self.provider}" if self.provider else self.backend
        return f"{cli}/{self.model}:{self.effort or 'auto'}"


class Called(NamedTuple):
    """One flow a run called, as the run that called it wrote it down.

    Attributes:
      flow: The flow, as it was asked for.
      task: What it was called with.
      record: The file inside the epic it was written to, which is where its own sessions
        are and where whatever it called in turn is written down.
      began: When it was called.
      ended: When it returned, or "" for a call that never did -- a run killed under it.
      how: How the call ended -- done, failed or stopped -- read out of its own record, and
        "" for one that has not ended or was not read as a tree. A call that raised inside a
        run that carried on is a call that failed and a run that did not, so it is the
        call's own record that says it rather than the run's.
      calls: What that call called in turn, read out of its own record: a run of flows
        calling flows is a tree, and reading it as a list would say a flow ran under the
        wrong one. Empty unless it was read as one -- :func:`tree`.
    """

    flow: str
    task: str
    record: str
    began: str = ""
    ended: str = ""
    how: str = ""
    calls: tuple[Called, ...] = ()


class Ran(NamedTuple):
    """What one epic was, read back off its own record.

    Attributes:
      at: The epic's directory, which is what everything about it is under.
      flow: The flow that was run, as it was named; "" for a chat.
      task: What its agents were asked to do.
      workspace: Where it ran.
      began: When it started.
      ended: When it stopped, or "" for one still running or abandoned where it stood.
      how: How it stopped -- done, failed or stopped -- and "" while it has not.
      agents: What it was given for each agent role, in the order the flow declares them.
      sessions: Every session it opened, oldest first, the ones opened inside a flow it
        called among them -- one run is one run, however many flows it took to run it.
      called: Every flow this run called, in the order it called them. What each of those
        called in turn is written in its own record rather than here.
      resumable: Whether the flow said it could be picked up again when this run happened.
        Whether it says so now is asked of the flow: this is what the run recorded, which is
        what it was rather than what can be done with it today.
      ref: The flow's canonical ref, which is what a run is picked up by whatever it was
        named as; "" for a run written before there was one.
      envs: What it was given for each environment role, each as `-e` spells one -- now,
        for a run written down before an `@` was a provider's alone, which is what picking
        it up hands `-e` again.
      used: Where each environment role was put, as `-e` spells it: what `envs` says, but
        for a role moved down the fallback list of the runtime its `-e` named, which is the
        runtime that held it.
      params: What the flow was set up with, as JSON.
      budget: What the run was allowed to spend, as JSON, or None where it said nothing.
      picked_up: The epic this run was picked up from, by name, or "".
      reopened: When it was last opened again to go on in -- a chat carried on -- or "" for
        one never opened again; the sessions opened before then are its earlier ones.
      profile_flow: Whether the run was asked to sample the flow's own Python; False for a
        run written before a run could be asked.
      profile_environment: Whether it was asked to profile the programs its agents started
        as well as trace them, the same way.
      spent: What the run spent as its budget counted it, as JSON -- `cost` in dollars,
        `output_tokens` and `seconds` -- written as it ended, or None for a run still going
        or one killed before it could say.
      backup: The git repositories it was to be backed up to, by the name each is kept
        under in settings.
      backed: How its last backup to each target went, by target: `at`, `ok`, `error` --
        "" where it went -- and `why` it was backed up.
      kind: :data:`FLOW`, or :data:`CHAT` for a chat's record, and for the record of an epic
        an earlier Humanize wrote for a chat -- one that says so, or one of the flow `chat` --
        wherever it is.
      prefer: A chat's own preference (Section 17.10.8 of [DAEMON-AGENTS]), as it was last set, or
        "" where it goes by the person's.
      permission: A chat's permission (Section 17.2.1 of [DAEMON-AGENTS]), as it was last set, or ""
        where its record gives none: `workspace-write`, for a chat that has one.
      title: A chat's title, as it was last set, else the one generated for it, else the first
        line of its first message (Section 17.11.1 of [DAEMON-AGENTS]).
      archived: Whether a chat was last set archived.
      workdir: Where a chat's assistant works, where that is not its workspace, or "".
      env: The env a chat was last moved to, as `-e` spells one after `<role>=` (Section
        17.3.2 of [DAEMON-AGENTS]), or "" for a chat that works where it began.
      forked: The chat a chat was forked from, by its name, or "".
      adopted: The session of a harness's own a chat was made from, as `<harness>:<id>`, or
        "".
      updated: When its record was last written.
    """

    at: Path
    flow: str = ""
    task: str = ""
    workspace: str = ""
    began: str = ""
    ended: str = ""
    how: str = ""
    agents: tuple[Drove, ...] = ()
    sessions: tuple[Session, ...] = ()
    called: tuple[Called, ...] = ()
    resumable: bool = False
    ref: str = ""
    envs: tuple[str, ...] = ()
    used: tuple[str, ...] = ()
    params: dict[str, Any] = {}  # noqa: RUF012 -- a NamedTuple's default, never written to
    budget: dict[str, Any] | None = None
    picked_up: str = ""
    reopened: str = ""
    profile_flow: bool = False
    profile_environment: bool = False
    spent: dict[str, Any] | None = None
    backup: tuple[str, ...] = ()
    backed: dict[str, dict[str, Any]] = {}  # noqa: RUF012 -- a NamedTuple's default
    kind: str = FLOW
    prefer: str = ""
    permission: str = ""
    title: str = ""
    archived: bool = False
    workdir: str = ""
    env: str = ""
    forked: str = ""
    adopted: str = ""
    updated: str = ""

    @property
    def chat(self) -> bool:
        """Whether this is a chat's record, as it is written now or as an earlier Humanize did."""
        return self.kind == CHAT

    @property
    def name(self) -> str:
        """What this epic is called, which is the directory it is written in."""
        return self.at.name


def called(agent: str, backend: str, provider: str, ident: str) -> str:
    """What a run calls one session, which is a name rather than an id.

    A backend names a session with a UUID and nothing else, which says nothing about whose it
    was, what took its turns or which account they were taken as -- and a directory of forty
    of those is a directory nobody can read. So a session is named here for the four things
    somebody looking at a run wants to tell one from another by, the id among them: the id
    alone is what a trace is gathered by, and a name without it would name two.

    Args:
      agent: Whose session it is, by the agent's own name.
      backend: The CLI that took its turns.
      provider: The account they ran as, or "" for this machine's own.
      ident: The backend's own id for it.

    Returns:
      The name, as one directory name: `<agent>-<cli>@<account>-<id>`.
    """
    parts = (
        agent or "agent",
        backend or "cli",
        provider or LOCAL,
        ident or uuid.uuid4().hex[:8],
    )
    agent_at, cli, account, said = (
        _LEGIBLE.sub("-", part).strip("-") for part in parts
    )
    return f"{agent_at}-{cli}@{account}-{said}"


def _record(flow: str, ident: str) -> str:
    """What the record of one called flow is called, inside the epic that called it.

    Args:
      flow: The flow, as it was asked for -- which may be a path, and is flattened the way
        everything else Humanize writes a name into a filename is.
      ident: What tells this call of it from the next one.

    Returns:
      The filename, beside the run's own record.
    """
    return RECORD.format(flow=_LEGIBLE.sub("-", flow).strip("-") or "flow", ident=ident)


def _provider(agent: AgentBase) -> str:
    """Which account an agent's turns are running as, as a name to write down.

    Asked of the agent rather than read off its config, so that a turn that fell over onto
    the account the first one falls back to is written down under the account it actually ran
    as. An agent configured with an account that is not there says so the first time a turn
    needs one, and this is not that moment: what it was configured with is what is written.

    Args:
      agent: The agent.

    Returns:
      The account's name, or "" for the one this machine is already signed into.
    """
    try:
        at = agent.provider
    except ValueError:
        return agent.config.provider
    return at.name if at is not None else ""


#: The runtime each machine a harness was put on in this process is, by the target reaching
#: it: what a session's harness is written down as, rather than the road to it.
_HARBORS: dict[str, str] = {}


def harbor(target: str, runtime: str) -> None:
    """Says which runtime a machine opened to hold harnesses is, for its sessions to say.

    Args:
      target: The target reaching it, as a session's anchor names where its harness is.
      runtime: The runtime, as a harness setting names one: `<backend>:<name>`.
    """
    _HARBORS[target] = runtime


def harnessed(machine: MachineConfig | None) -> str:
    """Where a session's harness runs, as it was settled, in a harness setting's words.

    Args:
      machine: The machine its agent's turns land on, or None for this one.

    Returns:
      `local` for a harness on this machine, `env` for the CLI the environment's machine
      has, and `<backend>:<name>` for a harness on a runtime of its own -- or the target
      reaching it, for one :func:`harbor` was told nothing of.
    """
    from hmz.coganchor.elsewhere import HERE
    from hmz.coganchor.machines import AnchoredConfig, store

    if not isinstance(machine, AnchoredConfig):
        return store.HERE
    if machine.anchor.native:
        return store.ENV
    if machine.anchor.harness != HERE:
        return _HARBORS.get(machine.anchor.harness, machine.anchor.harness)
    return store.HERE


def _journal(epic: Path) -> Iterator[dict[str, Any]]:
    """Every record of one epic's resume journal, skipping what a killed run left half-written.

    Args:
      epic: The epic's directory.

    Yields:
      One record apiece, and nothing at all for an epic that keeps no journal.
    """
    try:
        lines = (epic / RESUME).read_bytes().splitlines()
    except OSError:
        return
    for line in lines:
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict):
            yield cast("dict[str, Any]", said)


def picks_up(epic: Path) -> bool:
    """Whether a run can be picked up from one epic: whether its journal holds a flow call.

    Args:
      epic: The epic's directory.

    Returns:
      True where the run was of a resumable flow and got as far as writing its first call
      down; False for any other run, for one killed before it wrote anything, for one
      still going -- a run picked up from one that goes on is two loops on one directory --
      and for one imported from a workspace this machine has not got (:func:`foreign`).
    """
    return (
        not going(epic)
        and any(one.get("t") == "call" for one in _journal(epic))
        and not foreign(epic)
    )


def foreign(epic: Path) -> str:
    """Why a run imported from another machine cannot be picked up on this one.

    A run picked up goes on in the workspace it ran in, from where it got to there. So the
    workspace it says has to be here, at that very path, and -- where it is a repository and
    the bundle said which commit it was on -- has to hold that commit.

    Args:
      epic: The epic's directory.

    Returns:
      Why not, in words, or "" for a run that was not imported or can be picked up here.
    """
    events = _events(epic)
    # The last: a run imported, exported again and imported here is on the commit it was
    # exported from the second time.
    imported = next(
        (one for one in reversed(events) if one.get("event") == "imported"), None
    )
    if imported is None:
        return ""
    ran_in = next(
        (
            str(one.get("workspace") or "")
            for one in events
            if one.get("event") == "began"
        ),
        "",
    )
    at = Path(ran_in)
    if not ran_in or not at.is_dir():
        return f"the workspace it ran in, {ran_in or 'unsaid'}, is not on this machine"
    if at.resolve() != at:
        return f"the workspace it ran in, {ran_in}, is {at.resolve()} here"
    head = str(imported.get("head") or "")
    if head and not _holds(at, head):
        return f"the workspace it ran in, {ran_in}, has no commit {head[:12]}"
    return ""


def _holds(at: Path, head: str) -> bool:
    """Whether a workspace holds one commit, or is no repository to hold one in.

    Args:
      at: The workspace.
      head: The commit.

    Returns:
      False for a repository without it, and True otherwise -- a directory that is not one,
      or a machine with no git to ask, being a workspace with nothing to check.
    """

    def git(*said: str) -> int:
        try:
            return subprocess.run(
                ["git", "-C", str(at), *said],
                capture_output=True,
                timeout=20.0,
                check=False,
                stdin=subprocess.DEVNULL,
            ).returncode
        except (OSError, subprocess.SubprocessError):
            return 0

    return (
        git("cat-file", "-e", f"{head}^{{commit}}") == 0
        or git("rev-parse", "--git-dir") != 0
    )


def _hold(at: Path) -> int | None:
    """Holds what says a run is going, for as long as the descriptor is open.

    Args:
      at: The file.

    Returns:
      The descriptor, not inherited by anything the run starts -- an agent's process left
      behind would otherwise keep the run going after it ended -- or None where it cannot be
      held, which is a run that cannot say it is going rather than one that cannot run.
    """
    try:
        held = os.open(at, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(held)
        return None
    return held


def going(epic: Path) -> bool:
    """Whether the run one epic is of is still going, here or in any other process.

    Args:
      epic: The epic's directory.

    Returns:
      True while the process running it holds it, and False for a run that ended, one whose
      process went, and one written before runs held anything.
    """
    try:
        held = os.open(epic / _HELD, os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    finally:
        os.close(held)
    return False


def ending(ran: Ran, *, going: bool) -> str:
    """How one epic went, as a list of them is found by: one of :data:`ENDINGS`.

    Args:
      ran: The epic.
      going: Whether a process holds it now, which only one with no end written down asks.
    """
    return ran.how or (RUNNING if going else UNFINISHED)


def found(
    ran: Ran, went: str, *, how: str = "", flow: str = "", text: str = ""
) -> bool:
    """Whether one epic is one a search of a list of them finds, every frontend's alike.

    Args:
      ran: The epic.
      went: How it went, as :func:`ending` says it.
      how: Only one that went so, or "" for any.
      flow: Only one of this flow, as it was named -- `chat` for a chat -- or "" for any.
      text: Only one whose task, flow or name holds this, in any case, or "" for any.
    """
    wanted = text.casefold()
    # A chat is of no flow, and is found as what it is.
    named = CHAT if ran.chat else ran.flow
    return (
        (not how or went == how)
        and (not flow or named == flow)
        and (
            not wanted
            or any(wanted in one.casefold() for one in (ran.task, named, ran.name))
        )
    )


def state(epic: Path, flow: str = "") -> dict[str, Any]:
    """What a resumable flow kept in one run, as the run left it.

    Args:
      epic: The epic's directory.
      flow: Which flow's, by its canonical ref -- the last call of it the run made -- or ""
        for the flow the run was of.

    Returns:
      What it kept, key by key, and nothing at all where that flow kept nothing or the run
      kept no journal.
    """
    calls: dict[int, str] = {}
    held: dict[int, dict[str, Any]] = {}
    which: int | None = None
    for said in _journal(epic):
        kind = said.get("t")
        try:
            ident = int(said["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if kind == "call":
            calls[ident] = str(said.get("ref") or "")
            held[ident] = {}
            if (not flow and said.get("parent") == 0 and which is None) or (
                flow and calls[ident] == flow
            ):
                which = ident
        elif kind == "set" and ident in held:
            held[ident][str(said.get("key"))] = said.get("value")
        elif kind == "del" and ident in held:
            held[ident].pop(str(said.get("key")), None)
    return held.get(which, {}) if which is not None else {}


def resumed(flow: str, workspace: Path | str | None = None) -> Path | None:
    """The epic a resumable flow's next run picks up from: the newest one it can be.

    Args:
      flow: The flow, by its canonical ref or as it was named when it was run.
      workspace: Where it runs, defaulting to this directory.

    Returns:
      The newest epic of that flow here whose run was resumable and wrote its journal, or
      None where there is none -- a flow that never ran here, ran as something that could
      not be picked up, or was killed before it wrote anything down.
    """
    for epic in reversed(epics(workspace)):
        began = next(
            (one for one in _events(epic) if one.get("event") == "began"), None
        )
        if began is None or not began.get("resumable"):
            continue
        if flow not in (began.get("ref"), began.get("flow")):
            continue
        if picks_up(epic):
            return epic
    return None


class Uncarried(Exception):  # noqa: N818 -- named for what happened, as Refused is
    """The journal of the epic a run picks up could not be copied into the run's own.

    Nothing is left of the run that asked: its directory is gone again, and the epic it
    would have picked up is as it was, to be picked up again.
    """


class Epic:
    """One run of one flow, or one chat: the directory it is written to, and what happened to it.

    A chat is written under `chats/` of Humanize's data directory, into :data:`CHATTED`; a run under
    `epics/`, into :data:`JOURNAL`.
    """

    def __init__(
        self,
        flow: str,
        task: str,
        workspace: Path | None = None,
        *,
        ref: str = "",
        agents: Sequence[Drove] = (),
        envs: Sequence[str] = (),
        used: Sequence[str] | None = None,
        params: Mapping[str, Any] | None = None,
        budget: Mapping[str, Any] | None = None,
        resumable: bool = False,
        picked_up: Path | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        backup: Sequence[str] = (),
        reopened: bool = False,
        kind: Literal["flow", "chat"] = "flow",
        prefer: str | None = None,
        permission: str | None = None,
        workdir: str = "",
        env: str = "",
    ) -> None:
        """Opens an epic, or a chat's record, and writes down what it is a run of.

        Args:
          flow: The flow being run, as it was named; "" for a chat, which has none.
          task: What its agents were asked to do.
          workspace: Where the run happens, defaulting to this directory. Epics are kept
            under the workspace they ran in, since that is what anyone looking for one has.
          ref: The flow's canonical ref, which is what a run is picked up by.
          agents: What each agent role was given, in the order the flow declares them.
          envs: What each environment role was given, as `-e` spells one.
          used: Where each was put, as `-e` spells it, or None for where it was given --
            which is all that is written down where the two are one.
          params: What the flow was set up with, as JSON.
          budget: What the run may spend, as JSON, or None.
          resumable: Whether the flow says it can be picked up again, which is what makes
            the journal it keeps something to run it on rather than something to read.
          picked_up: The epic this run is picked up from, whose journal is copied into this
            one for the run to go on from, or None for a run starting from nothing.
          profile_flow: Whether to sample the flow's own Python while the run goes, from the
            thread and the task this is opened on -- which is the flow's -- so that what it
            did between and around the turns is in the run's trace beside them.
          profile_environment: Whether to sample the programs the agents start while the run
            goes, so that what a turn spent its minutes on is in the run's trace beside the
            turn. Both are asked of the run as its budget is, by whoever starts it, and
            written down with the rest so that a run picked up again is profiled as the run
            it goes on from was.
          backup: The git repositories it is backed up to, by name.
          reopened: Whether it goes on in the directory it is picked up from rather than a
            new one -- a chat carried on, which is one conversation and so one record --
            saying it was opened again where it said it began.
          kind: `flow`, or `chat` for a chat, whose record says nothing of a flow, its envs,
            params or budget, nor of profiling (Section 6.12 of [DAEMON-FILES]).
          prefer: A chat's own preference, where it has one, or None.
          permission: A chat's permission, where it is not `workspace-write`, or None.
          workdir: Where a chat's assistant works, where that is not its workspace, or "".
          env: The env a chat begins in, as `-e` spells one, where that is not a directory
            of this machine `workdir` names, or "".

        Raises:
          Uncarried: Where the journal of the epic picked up is there and cannot be copied.
        """
        reopened = reopened and picked_up is not None
        self._begin(
            picked_up
            if picked_up is not None and reopened
            else data()
            / ("chats" if kind == CHAT else "epics")
            / _PLAIN.sub("-", str((workspace or Path.cwd()).resolve()))
            # The moment names it and six hex say which, since two processes may start flows
            # in one millisecond and neither is the other's run. To the millisecond, and never
            # the same one twice in a process, because these are read back in the order they
            # sort in: which run a flow is picked up from is the last of them, and two named
            # alike would otherwise be ordered by the hex, which is to say at random.
            / f"{_stamp()}-{uuid.uuid4().hex[:6]}",
            CHATTED if kind == CHAT else JOURNAL,
            (workspace or Path.cwd()).resolve(),
            flow,
        )
        self._at.mkdir(parents=True, exist_ok=True)
        self._held = _hold(self._at / _HELD)
        if picked_up is not None and not reopened:
            # A copy rather than the file itself: the run it came from is closed, and the
            # engine compacts what it picks up before it appends to it. Copied before this
            # epic says it picked that one up: a run with less than that one kept would go
            # on from less, as the run it says it goes on from.
            try:
                shutil.copyfile(picked_up / RESUME, self._at / RESUME)
            except FileNotFoundError:
                pass
            except OSError as why:
                if self._held is not None:
                    os.close(self._held)
                    self._held = None
                shutil.rmtree(self._at, ignore_errors=True)
                raise Uncarried(
                    f"{picked_up.name} cannot be resumed: its saved progress could not be "
                    f"copied ({why.strerror or why})"
                ) from why
        #: The programs this run starts, sampled while it runs, or None for a run nobody
        #: asked to profile them -- which is every run not started with
        #: `--profile-environment`.
        self._profiler = self._profiling() if profile_environment else None
        #: The flow's own Python, sampled while it runs, or None likewise -- started as
        #: the epic is entered, so that a run refused before then leaves nothing sampling.
        self._sampler = self._sampling() if profile_flow else None
        if reopened:
            # What it began as is said already; what carries it on is the line it goes on with.
            self.write("reopened", task=task)
            return
        if kind == CHAT:
            self.write(
                "began",
                task=task,
                workspace=str(self._where),
                agents=[one._asdict() for one in agents],
                **({"backup": list(backup)} if backup else {}),
                **({"prefer": prefer} if prefer else {}),
                **({"permission": permission} if permission else {}),
                **({"workdir": workdir} if workdir else {}),
                **({"env": env} if env else {}),
            )
            return
        from hmz.coganchor.machines.store import SPELLING

        self.write(
            "began",
            kind=FLOW,
            flow=flow,
            task=task,
            workspace=str(self._where),
            resumable=resumable,
            **({"ref": ref} if ref else {}),
            **({"picked_up": picked_up.name} if picked_up is not None else {}),
            agents=[one._asdict() for one in agents],
            envs=list(envs),
            **(
                {"used": list(used)}
                if used is not None and list(used) != list(envs)
                else {}
            ),
            params=dict(params or {}),
            **({"budget": dict(budget)} if budget is not None else {}),
            **({"profile_flow": True} if profile_flow else {}),
            **({"profile_environment": True} if profile_environment else {}),
            **({"backup": list(backup)} if backup else {}),
            spelling=SPELLING,
        )

    def _begin(self, at: Path, journal: str, workspace: Path, flow: str) -> None:
        """Settles what is written down, and where.

        Shared with the record of a flow this one called, which is the same thing written
        into a file of its own beside this one: a called flow opens sessions exactly as the
        flow that called it does, and neither writes the other's.

        Args:
          at: The epic's directory.
          journal: The file inside it these lines go to.
          workspace: Where the run is happening.
          flow: The flow this is a record of, as it was named.
        """
        self._at = at
        self._journal = journal
        self._writing = (
            threading.Lock()
        )  # sessions open on whichever thread a turn runs on
        self._flow = flow
        self._where = workspace
        self._profiler: Profiler | None = None
        self._sampler: Sampler | None = None
        #: How it ended, where whoever is running it has said: "stopped" for a run stopped
        #: by hand or by what it was allowed to spend, rather than one that failed.
        self._how = ""
        #: What says the run is going, held by a run and never by a call inside one.
        self._held: int | None = None

    @property
    def path(self) -> Path:
        """The directory this epic is written in."""
        return self._at

    @property
    def journal(self) -> Path:
        """The file this record is written to, a line per thing that happened to it."""
        return self._at / self._journal

    @property
    def record(self) -> str:
        """What that file is called inside the epic, which is what a call refers to."""
        return self._journal

    @property
    def workspace(self) -> Path:
        """Where this run is happening, which is what its epics are kept under."""
        return self._where

    @property
    def resume(self) -> Path:
        """Where the engine keeps this run's journal, for a flow that can be picked up."""
        return self._at / RESUME

    @property
    def keeps(self) -> Path:
        """Where this run's agents keep the sessions they open, a directory per CLI inside."""
        return self._at / SESSIONS

    def stopped(self) -> None:
        """Says the run was stopped rather than failed, for the line it ends with.

        A run stopped by hand, or by the budget it was given, is the ordinary end of a run
        nothing else ends; what raised out of it is still what stopped it, and is not a
        failure to report.
        """
        self._how = "stopped"

    def _profiling(self) -> Profiler | None:
        """The sampler this run is profiled by, started, or None where there is none.

        Nothing here MUST be able to stop a run: a machine whose processes cannot be read is
        a run with no profile rather than a run that will not start.

        Returns:
          The profiler, already running.
        """
        try:
            from .tracing.profile import PROFILE, Profiler
        except (
            ImportError
        ):  # pragma: no cover -- an install missing what it was built with
            return None
        one = Profiler(self._at / PROFILE)
        try:
            one.start()
        except (OSError, RuntimeError):
            return None
        return one

    def _sampling(self) -> Sampler | None:
        """The sampler of the flow's own Python, not yet started, or None where there is none.

        Returns:
          The sampler, for :meth:`__enter__` to start.
        """
        try:
            from .tracing.profile import FLOW_PROFILE, Sampler
        except (
            ImportError
        ):  # pragma: no cover -- an install missing what it was built with
            return None
        return Sampler(self._at / FLOW_PROFILE)

    def __enter__(self) -> Self:
        """Hands the epic to whatever is running the flow inside it.

        Which is where the flow's Python starts being sampled: on the thread and in the task
        that enters it, which are the flow's. As unable to stop a run as :meth:`_profiling`:
        a thread something else is already profiling is a run with no profile of its flow
        rather than a run that will not start.
        """
        if (one := self._sampler) is not None:
            try:
                one.start()
            except Exception:  # noqa: BLE001 -- whatever pyinstrument raises, no run fails on it
                self._sampler = None
        return self

    def __exit__(
        self, kind: type[BaseException] | None, why: object, traceback: object
    ) -> None:
        """Closes the epic, saying how the run ended: an epic closes once and for all.

        Args:
          kind: What was raised out of the run, if anything.
          why: The exception itself, unread.
          traceback: Where it was raised, unread.
        """
        self._close(kind)

    def _close(self, kind: type[BaseException] | None) -> None:
        """Writes down that what this is a record of has ended, and how it ended.

        Shared with the record of a flow this one called, which ends when the call returns
        rather than when the run does: a record closes once and for all either way.

        Args:
          kind: What was raised out of it, if anything.
        """
        # The sampler first, so that what it saw is written down before anything reads it,
        # and so that a run which is over stops costing anything.
        if self._profiler is not None:
            self._profiler.stop()
        if self._sampler is not None:
            self._sampler.stop()
        # A run interrupted from outside is a run that was stopped, however the turn under
        # way made of it: the process goes out from under that turn, and from inside one
        # that reads as a turn that could not finish.
        stopped = kind is not None and issubclass(
            kind, KeyboardInterrupt | asyncio.CancelledError
        )
        self.write(
            "ended",
            how=self._how
            or ("stopped" if stopped else "failed" if kind is not None else "done"),
        )
        # Let go of once it says how it ended, never before: a run read as over while its
        # end is still being written is a run picked up from the line before its last.
        if (held := self._held) is not None:
            self._held = None
            with contextlib.suppress(OSError):
                os.close(held)

    def called(self, flow: str, task: str = "", *, resumable: bool = False) -> Sub:
        """Opens the record of a flow this one called, beside this one's own.

        A flow that called another is two flows, and each of them opened sessions and may
        have called a third. So each gets a record of its own -- one file per call, in the
        directory of the run that started it -- and this one is left saying what it called,
        when, and which file to read it in. One run, written down as the shape it actually
        ran in rather than as one flat list nothing can be attributed to.

        Args:
          flow: The flow being called, by its canonical ref.
          task: What it was called with, where that is known.
          resumable: Whether it says it can be picked up again.

        Returns:
          The record, to be written to while the call runs and ended when it returns.
        """
        # Named for the flow and for this call of it: a flow called twice in one run is two
        # runs of it, each with its own sessions, and one file for both would say neither.
        record = _record(flow, uuid.uuid4().hex[:6])
        self.write("called", flow=flow, task=task, epic=record)
        return Sub(self, record, flow, task, resumable=resumable)

    def opened(self, agent: AgentBase, session: str, parent: str = "") -> None:
        """Writes down a session one of the agents has just opened.

        Which agent it was, which CLI took its turns and which account they were taken as:
        the backend's own log says none of those, and two agents at one configuration are one
        agent to anything reading the logs alone. And which conversation it was cut from,
        where it was cut from one: a fork's log opens on an agent that already knows things,
        and nothing but the run can say where it knew them from.

        Args:
          agent: Whose session it is.
          session: The backend's id for it, which is what a trace of the run is gathered by.
          parent: The id of the conversation it was forked from, or "" for one that
            started from nothing.
        """
        machine = agent.config.machine
        self.session(
            agent.id,
            agent.backend,
            _provider(agent),
            session,
            parent,
            agent.kept(),
            harness=harnessed(machine) if machine is not None else "",
        )

    def session(
        self,
        agent: str,
        backend: str,
        provider: str,
        ident: str,
        parent: str = "",
        where: Path | None = None,
        *,
        harness: str = "",
    ) -> None:
        """Writes down a session, as :meth:`opened` does, for one no coganchor agent opened.

        Args:
          agent: Whose it is, by the agent's own name -- not the role it fills.
          backend: What took its turns.
          provider: The account they ran as, or "" for this machine's own.
          ident: Its id.
          parent: The id of the conversation it was forked from, or "".
          where: The directory it is kept under, laid out as its CLI lays out its home, or
            None for this run's own directory for that CLI.
          harness: Where its harness ran, for a session whose work was on another machine,
            or "" for one whose work was here.
        """
        at = where if where is not None else self.keeps / backend
        self.write(
            "opened",
            agent=agent,
            backend=backend,
            provider=provider or LOCAL,
            session=ident,
            name=called(agent, backend, provider, ident),
            # Where it is kept: said from the epic for a session a turn kept in it, and as the
            # whole path for one that stayed wherever its CLI keeps it.
            where=str(at.relative_to(self._at))
            if at.is_relative_to(self._at)
            else str(at),
            # Said only where there is one, so that the ordinary line stays the line it was.
            **({"parent": parent} if parent else {}),
            **({"harness": harness} if harness else {}),
        )

    def write(self, event: str, **said: Any) -> None:
        """Appends one line to the epic.

        Appended and flushed apiece rather than held: a flow runs for hours and is watched
        while it does, and a run that died is a run whose epic has to say what it got to.

        Args:
          event: What happened.
          said: What is worth saying about it.
        """
        with self._writing:
            self._at.mkdir(parents=True, exist_ok=True)
            with (self._at / self._journal).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"event": event, "at": _now(), **said}) + "\n")


class Sub(Epic):
    """One flow another flow called, written down in a record of its own.

    Everything a run writes down, a flow the run called writes down too: the sessions it
    opened, and whatever it called in turn. What it does not have is a
    directory: it is part of the run that called it, so its record sits beside that run's own
    in the same epic, and its sessions are kept in the same `sessions/`.

    It ends when the call returns rather than when the run does, and says so at both ends --
    here, and in the record of whatever called it. Closed by :meth:`ended` rather than as a
    block, since what ends a call is the flow returning and the agents are the run's own
    afterwards.
    """

    def __init__(
        self,
        under: Epic,
        record: str,
        flow: str,
        task: str = "",
        *,
        resumable: bool = False,
    ) -> None:
        """Opens the record, and writes down what it is a record of.

        Args:
          under: What called it, which is where the call itself is written down.
          record: What this record is called, inside the epic they share.
          flow: The flow being called, by its canonical ref.
          task: What it was called with, where that is known.
          resumable: Whether it says it can be picked up again.
        """
        self._under = under
        self._begin(under.path, record, under.workspace, flow)
        self.write(
            "began",
            flow=flow,
            task=task,
            workspace=str(under.workspace),
            resumable=resumable,
            # Which record called this one, so that a flow that called a flow that called a
            # flow reads back as what it was rather than as three things one run did.
            under=under.record,
        )

    def ended(self, kind: type[BaseException] | None = None, how: str = "") -> None:
        """Closes this record, and writes the call's other end where the call was written.

        Args:
          kind: What was raised out of the called flow, if anything.
          how: How it ended where the caller knows better than `kind` says -- "stopped"
            for a call stopped rather than failed -- or "" to read it off `kind`.
        """
        if how:
            self._how = how
        self._close(kind)
        self._under.write("returned", flow=self._flow, epic=self._journal)


def under(workspace: Path | str | None = None) -> Path:
    """Where the runs of one workspace are kept.

    Args:
      workspace: Which workspace, defaulting to this directory.

    Returns:
      The directory. It may not exist: a workspace nothing has been run in has none, and
      whatever writes there is what makes it.
    """
    return (
        data() / "epics" / _PLAIN.sub("-", str(Path(workspace or Path.cwd()).resolve()))
    )


def journal(at: Path) -> Path:
    """The file one directory's own record is written to: an epic's, or a chat's.

    Args:
      at: An epic's directory, or a chat's.
    """
    own = at / JOURNAL
    return own if own.is_file() else at / CHATTED


def chats(workspace: Path | str | None = None) -> list[Path]:
    """The chats had on this machine, oldest first: of one workspace, or of every one.

    Args:
      workspace: Whose, or None for every workspace's.

    Returns:
      One directory per chat, ordered by the moment it began, which is what each is named.
    """
    kept = data() / "chats"
    found: list[Path] = []
    with contextlib.suppress(OSError):
        for under in (
            [kept / _PLAIN.sub("-", str(Path(workspace).resolve()))]
            if workspace is not None
            else kept.iterdir()
        ):
            with contextlib.suppress(OSError):
                found += (one for one in under.iterdir() if (one / CHATTED).is_file())
    return sorted(found, key=lambda one: one.name)


def chatted(at: Path) -> bool:
    """Whether the record one directory holds is a chat's, wherever the directory is.

    Args:
      at: A chat's directory, or an epic's.

    Returns:
      True for one whose record is :data:`CHATTED`, and for one whose record is an epic's
      that an earlier Humanize began for a chat (Section 6.5.19 of [DAEMON-FILES]).
    """
    record = journal(at)
    if record.name == CHATTED:
        return record.is_file()
    try:
        with record.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(said, dict):
                    continue
                began = cast("dict[str, Any]", said)
                if began.get("event") == "began":
                    return _kind(began) == CHAT
    except OSError:
        pass
    return False


def migrated() -> tuple[list[str], dict[str, str]]:
    """Moves every chat an earlier Humanize wrote as an epic to the chats ([DAEMON-FILES] 6.12.14).

    Each is the directory it was, under `chats/` of the same workspace and by the same name,
    and its record the file it was, named :data:`CHATTED`: nothing in it is rewritten. One a
    process holds is left for the next time, as is one whose name a chat already has. A move
    cut short -- the record renamed and the directory not yet moved -- is finished by the
    next, and a second one finds nothing to move.

    Returns:
      The names of the chats moved, in the order their directories sort, and why each one
      left was, by its name.
    """
    moved: list[str] = []
    left: dict[str, str] = {}
    kept = data() / "epics"
    try:
        workspaces = sorted(kept.iterdir())
    except OSError:
        return moved, left
    for workspace in workspaces:
        try:
            # Not what is staged there (Section 6.11.4 of [DAEMON-FILES]), which is dotted.
            found = sorted(
                one
                for one in workspace.iterdir()
                if not one.name.startswith(".") and one.is_dir()
            )
        except OSError:
            continue
        for at in found:
            if at.is_symlink() or not chatted(at):
                continue
            into = data() / "chats" / workspace.name / at.name
            if into.exists():
                left[at.name] = f"a chat is already at {into}"
                continue
            # Held for the move, as a run holds it: one going is never moved under its host.
            held = _hold(at / _HELD)
            if held is None:
                left[at.name] = "it is going"
                continue
            own = at / JOURNAL
            renamed = False
            try:
                if own.is_file():
                    if (at / CHATTED).exists():
                        left[at.name] = f"it holds both {JOURNAL} and {CHATTED}"
                        continue
                    own.rename(at / CHATTED)
                    renamed = True
                into.parent.mkdir(parents=True, exist_ok=True)
                at.rename(into)
            except OSError as why:
                left[at.name] = why.strerror or str(why)
                if renamed:
                    # As it was, and so an epic to move the next time.
                    with contextlib.suppress(OSError):
                        (at / CHATTED).rename(own)
                continue
            finally:
                os.close(held)
            moved.append(at.name)
    return moved, left


def forked(chat: Path) -> Path:
    """A new chat that goes on from a copy of the conversation one chat has kept so far.

    The sessions the chat keeps are copied whole, and the new chat's record says it began
    as that one stands, opened those sessions, and rests: carried on, it goes on from the
    copy, and the chat it was forked from is as it was.

    Args:
      chat: The chat's directory.

    Returns:
      The new chat's directory.

    Raises:
      ValueError: For a directory that is no chat's, and for a chat whose conversation is
        not kept in it -- one its harness kept elsewhere, or none yet -- which leaves
        nothing to copy.
    """
    ran = read(chat) if (chat / CHATTED).is_file() else None
    if ran is None:
        raise ValueError(f"{chat.name} is not a chat")
    last = ran.sessions[-1] if ran.sessions else None
    if last is None or not where(chat, last).is_relative_to(chat):
        raise ValueError(
            f"{chat.name} cannot be forked: its conversation is not kept in the chat"
        )
    at = chat.parent / f"{_stamp()}-{uuid.uuid4().hex[:6]}"
    at.mkdir(parents=True)
    try:
        shutil.copytree(chat / SESSIONS, at / SESSIONS, symlinks=True)
    except OSError as why:
        shutil.rmtree(at, ignore_errors=True)
        raise ValueError(f"{chat.name} cannot be forked: {why}") from why
    lines: list[dict[str, Any]] = [
        {
            "event": "began",
            "at": _now(),
            "task": ran.task,
            "workspace": ran.workspace,
            "agents": [one._asdict() for one in ran.agents],
            "title": ran.title,
            "forked": chat.name,
            **({"backup": list(ran.backup)} if ran.backup else {}),
            **({"prefer": ran.prefer} if ran.prefer else {}),
            **({"permission": ran.permission} if ran.permission else {}),
            **({"workdir": ran.workdir} if ran.workdir else {}),
            **({"env": ran.env} if ran.env else {}),
        },
        # Each session it kept, as it was opened: what carrying the copy on goes on from.
        *(
            one
            for one in _events(chat)
            if one.get("event") == "opened"
            and not Path(str(one.get("where") or "")).is_absolute()
        ),
        {"event": "ended", "at": _now(), "how": "stopped"},
    ]
    (at / CHATTED).write_text(
        "".join(json.dumps(one) + "\n" for one in lines), encoding="utf-8"
    )
    return at


def adopted(
    workspace: Path,
    agent: Drove,
    session: str,
    files: Mapping[str, Path],
    *,
    title: str = "",
) -> Path:
    """A new chat that goes on from a copy of a session a harness had of its own.

    The session's files are copied into the chat's directory, laid out as its CLI lays out
    its home, and the chat's record says it began as that session stands, opened it, and
    rests: carried on, it goes on from the copy, and the files copied are as they were.

    Args:
      workspace: The workspace the chat is of.
      agent: The chat's assistant, of the harness whose session it is.
      session: The session, by the id its harness gave it.
      files: Every file of the session, by where it is under its CLI's home.
      title: What the chat is titled by: the first line the session was told.

    Returns:
      The new chat's directory.

    Raises:
      ValueError: Where a file of the session cannot be copied.
    """
    at = (
        data()
        / "chats"
        / _PLAIN.sub("-", str(workspace.resolve()))
        / f"{_stamp()}-{uuid.uuid4().hex[:6]}"
    )
    kept = at / SESSIONS / agent.backend
    try:
        for under, source in files.items():
            (kept / under).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, kept / under)
    except OSError as why:
        shutil.rmtree(at, ignore_errors=True)
        raise ValueError(f"{session} cannot be continued: {why}") from why
    lines: list[dict[str, Any]] = [
        {
            "event": "began",
            "at": _now(),
            "task": title,
            "workspace": str(workspace.resolve()),
            "agents": [agent._asdict()],
            "title": title,
            "adopted": f"{agent.backend}:{session}",
        },
        {
            "event": "opened",
            "at": _now(),
            "agent": agent.name,
            "backend": agent.backend,
            "provider": agent.provider or LOCAL,
            "session": session,
            "name": called(agent.name, agent.backend, agent.provider, session),
            "where": f"{SESSIONS}/{agent.backend}",
        },
        {"event": "ended", "at": _now(), "how": "stopped"},
    ]
    (at / CHATTED).write_text(
        "".join(json.dumps(one) + "\n" for one in lines), encoding="utf-8"
    )
    return at


def epics(workspace: Path | str | None = None) -> list[Path]:
    """The epics run in one workspace, oldest first.

    Args:
      workspace: Where they ran, defaulting to this directory.

    Returns:
      One directory per epic, which is empty where nothing has been run.
    """
    try:
        return sorted(
            one for one in under(workspace).iterdir() if (one / JOURNAL).is_file()
        )
    except OSError:
        return []


def every() -> list[Path]:
    """The epics run on this machine, in every workspace, oldest first.

    Returns:
      One directory per epic, ordered by the moment it began, which is what each is named.
    """
    found: list[Path] = []
    with contextlib.suppress(OSError):
        for workspace in (data() / "epics").iterdir():
            with contextlib.suppress(OSError):
                found += (
                    one for one in workspace.iterdir() if (one / JOURNAL).is_file()
                )
    return sorted(found, key=lambda one: one.name)


def spending(
    runs: Sequence[Ran], days: int, now: datetime.datetime | None = None
) -> dict[str, Any]:
    """What the runs of the last few days spent, by day and by flow, as their epics say.

    What every frontend reads of what Humanize has cost: one reckoning, said however each
    says it.

    Args:
      runs: The runs, of one workspace or of every one.
      days: How many days back, counting today.
      now: When today is, in UTC; None for now.

    Returns:
      `days`, oldest first, each with what its runs spent; `flows`, the costliest first;
      `ended`, how many runs ended each way; and `whole`, the sum. Each figure is `runs`,
      `cost`, `output_tokens` and `seconds`. A run that has not said what it spent -- still
      going, or killed before it could -- is counted as a run and nothing else.
    """
    now = now or datetime.datetime.now(datetime.UTC)
    first = (now - datetime.timedelta(days=days - 1)).date()
    by_day = {
        (first + datetime.timedelta(days=step)).isoformat(): _spent()
        for step in range(days)
    }
    by_flow: dict[str, dict[str, Any]] = {}
    ended: dict[str, int] = {}
    whole = _spent()
    for ran in runs:
        try:
            when = datetime.datetime.fromisoformat(ran.began)
        except ValueError:
            continue
        if when.date() < first:
            continue
        for into in (
            by_day.setdefault(when.date().isoformat(), _spent()),
            # A chat, which has no flow, as what it is.
            by_flow.setdefault(ran.flow or ran.kind, _spent()),
            whole,
        ):
            spent = ran.spent or {}
            into["runs"] += 1
            into["cost"] += float(spent.get("cost") or 0.0)
            into["output_tokens"] += int(spent.get("output_tokens") or 0)
            into["seconds"] += float(spent.get("seconds") or 0.0)
        how = ending(ran, going=False)
        ended[how] = ended.get(how, 0) + 1
    return {
        "days": [{"day": day} | one for day, one in sorted(by_day.items())],
        "flows": [
            {"flow": flow} | one
            for flow, one in sorted(
                by_flow.items(), key=lambda item: (-item[1]["cost"], item[0])
            )
        ],
        "ended": ended,
        "whole": whole,
    }


def _spent() -> dict[str, Any]:
    """Nothing spent, by nothing."""
    return {"runs": 0, "cost": 0.0, "output_tokens": 0, "seconds": 0.0}


def _events(epic: Path) -> list[dict[str, Any]]:
    """Every line one epic holds, in the order they were written.

    Args:
      epic: The epic's directory, or the record inside it.

    Returns:
      One record apiece, less whatever could not be read as one: a run that died mid-line
      left a line rather than an epic, and the rest of it is still what happened.
    """
    at = journal(epic) if epic.is_dir() else epic
    try:
        lines = at.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    held: list[dict[str, Any]] = []
    for line in lines:
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict):
            held.append(cast("dict[str, Any]", said))
    return held


def records(epic: Path) -> list[Path]:
    """Every record one epic holds: the run's own, and one per flow the run called.

    Args:
      epic: The epic's directory.

    Returns:
      The files, the run's own first and the rest by name. Not the order they were opened
      in: a name says which flow before it says which call of it, and what happened in what
      order is what the lines themselves say.
    """
    at = journal(epic)
    held = [at] if at.is_file() else []
    # A directory that went while it was being read is the records that were read, the way
    # a record that cannot be read at all is an epic with nothing in it.
    with contextlib.suppress(OSError):
        held += sorted(one for one in epic.glob(RECORDS) if one.is_file())
    return held


def opened(epic: Path) -> dict[str, list[str]]:
    """What each agent of one epic opened, as the ids the backends gave those sessions.

    Which is what a trace is gathered by: the backends log a session under an id and never
    say whose it was, so the run has to say it instead. Every record of the epic, since a
    session opened inside a flow the run called is one of the run's own -- what a trace of it
    is is what the whole run did.

    Args:
      epic: The epic to read.

    Returns:
      One entry per agent that opened anything, oldest session first.
    """
    held: dict[str, list[str]] = {}
    for one in sessions(epic):
        held.setdefault(one.agent, []).append(one.ident)
    return held


def sessions(epic: Path) -> list[Session]:
    """Every session one epic opened, oldest first.

    Read across every record it holds, and each session says which flow opened it: one run
    is one run, however many flows it took to run it, and which of them a session was opened
    inside is what a record of its own is for.

    Args:
      epic: The epic to read.

    Returns:
      One apiece, saying whose it was, what took its turns, which account they ran as, what
      the run calls it, which flow it was opened in, and which conversation it was cut from
      where it was cut from one.
    """
    held: list[Session] = []
    for at in records(epic):
        events = _events(at)
        flow = next(
            (
                str(one.get("flow") or "")
                for one in events
                if one.get("event") == "began"
            ),
            "",
        )
        for said in events:
            if said.get("event") != "opened" or not said.get("session"):
                continue
            agent, backend = (
                str(said.get("agent") or ""),
                str(said.get("backend") or ""),
            )
            ident = str(said["session"])
            provider = str(said.get("provider") or LOCAL)
            held.append(
                Session(
                    agent=agent,
                    backend=backend,
                    provider=provider,
                    ident=ident,
                    name=str(said.get("name") or ""),
                    at=str(said.get("at") or ""),
                    flow=flow,
                    parent=str(said.get("parent") or ""),
                    record=at.name,
                    where=str(said.get("where") or ""),
                    harness=str(said.get("harness") or ""),
                )
            )
    # By when each was opened rather than by which record it is in: the records are one run,
    # and a run happened in one order.
    return sorted(held, key=lambda one: one.at)


def read(epic: Path) -> Ran | None:
    """What one epic was, read back off its own record.

    Args:
      epic: The epic's directory.

    Returns:
      The run, or None for a directory holding nothing this wrote -- which is a directory
      somebody put there rather than a run to report.
    """
    events = _events(epic)
    began = next((one for one in events if one.get("event") == "began"), None)
    if began is None:
        return None
    # An epic opened again -- a chat carried on -- has ended only once it has since.
    last = max(
        (at for at, one in enumerate(events) if one.get("event") == "reopened"),
        default=-1,
    )
    ended = next(
        (one for one in reversed(events[last + 1 :]) if one.get("event") == "ended"),
        None,
    )
    usages = [one for one in events if one.get("event") == "usage"]
    # A chat's agent, its own preference and its permission are what the last line to say
    # each says, its `began` among them: any is `set` again as the chat goes (Section 6.12.6
    # of [DAEMON-FILES]).
    kind = CHAT if journal(epic).name == CHATTED else _kind(began)
    said_so = [began, *(one for one in events if one.get("event") == "set")]
    driven = next((one["agents"] for one in reversed(said_so) if "agents" in one), None)
    preferred = next(
        (one["prefer"] for one in reversed(said_so) if "prefer" in one), ""
    )
    permitted = next(
        (one["permission"] for one in reversed(said_so) if "permission" in one), ""
    )
    task = str(began.get("task") or "")
    titled = next((one["title"] for one in reversed(said_so) if "title" in one), "")
    # Beneath any title set, whenever either was written: a rename is never undone by it.
    generated = next(
        (one[AUTO_TITLE] for one in reversed(said_so) if AUTO_TITLE in one), ""
    )
    agents: list[Drove] = []
    for one in cast("list[Any]", driven if isinstance(driven, list) else []):
        if not isinstance(one, dict):
            continue
        said = cast("dict[str, Any]", one)
        agents.append(
            Drove(
                agent=str(said.get("agent") or ""),
                backend=str(said.get("backend") or ""),
                model=str(said.get("model") or ""),
                effort=str(said.get("effort") or ""),
                provider=str(said.get("provider") or ""),
                name=str(said.get("name") or ""),
            )
        )
    envs = began.get("envs")
    envs = cast("list[Any]", envs if isinstance(envs, list) else [])
    used = began.get("used")
    # As it was written, where it says how; one written before an `@` was a provider's alone
    # as `-e` spells it now, which is what picking it up hands `-e` again.
    from hmz.coganchor.machines.store import SPELLING

    spelled = str if began.get("spelling") == SPELLING else _respelled
    params = began.get("params")
    budget = began.get("budget")
    # One imported was given another machine's targets, which are nothing to back up to here.
    backup = None if _here(events) else began.get("backup")
    return Ran(
        at=epic,
        # A chat is of no flow, whatever an earlier Humanize wrote one as.
        flow="" if kind == CHAT else str(began.get("flow") or ""),
        task=task,
        workspace=str(began.get("workspace") or ""),
        began=str(began.get("at") or ""),
        ended=str(ended.get("at") or "") if ended else "",
        how=str(ended.get("how") or "") if ended else "",
        agents=tuple(agents),
        sessions=tuple(sessions(epic)),
        called=tuple(_calls(events)),
        resumable=bool(began.get("resumable")),
        ref=str(began.get("ref") or ""),
        envs=tuple(spelled(one) for one in envs),
        used=tuple(
            spelled(one)
            for one in cast("list[Any]", used if isinstance(used, list) else envs)
        ),
        params=cast("dict[str, Any]", params) if isinstance(params, dict) else {},
        budget=cast("dict[str, Any]", budget) if isinstance(budget, dict) else None,
        picked_up=str(began.get("picked_up") or ""),
        profile_flow=bool(began.get("profile_flow")),
        profile_environment=bool(began.get("profile_environment")),
        # What each time it was opened spent, together.
        spent=(
            {
                key: sum(one[key] for one in usages if key in one)
                for key in ("cost", "output_tokens", "seconds")
                if any(key in one for one in usages)
            }
            if usages
            else None
        ),
        reopened=str(events[last].get("at") or "") if last >= 0 else "",
        backup=tuple(
            str(one)
            for one in cast("list[Any]", backup if isinstance(backup, list) else [])
        ),
        backed={
            str(one.get("to")): {
                "at": str(one.get("at") or ""),
                "ok": one.get("ok") is True,
                "error": str(one.get("error") or ""),
                "why": str(one.get("why") or ""),
            }
            # Only since it came here: one imported was backed up on another machine, to
            # targets of that machine's.
            for one in events[_here(events) :]
            if one.get("event") == BACKED
        },
        kind=kind,
        prefer=str(preferred or "") if kind == CHAT else "",
        permission=str(permitted or "") if kind == CHAT else "",
        title=str(titled or "")
        or str(generated or "")
        or (task.strip().splitlines() or [""])[0].rstrip(),
        archived=next(
            (one["archived"] is True for one in reversed(said_so) if "archived" in one),
            False,
        ),
        workdir=str(began.get("workdir") or ""),
        env=str(
            next((one["env"] for one in reversed(said_so) if "env" in one), "") or ""
        )
        if kind == CHAT
        else "",
        forked=str(began.get("forked") or ""),
        adopted=str(began.get("adopted") or ""),
        updated=str(events[-1].get("at") or ""),
    )


def _kind(began: Mapping[str, Any]) -> str:
    """The kind of an epic, off its `began`: as it says, or as one that says none is read.

    One that says none was written before an epic had a kind, when a chat was the flow `chat`
    (Section 6.5.20 of [DAEMON-FILES]).
    """
    kind = began.get("kind")
    if kind in (FLOW, CHAT):
        return str(kind)
    return CHAT if kind is None and began.get("flow") == CHAT else FLOW


def _here(events: list[dict[str, Any]]) -> int:
    """Where in one epic's events this machine's own begin: after the last import, if any."""
    return next(
        (
            len(events) - at
            for at, one in enumerate(reversed(events))
            if one.get("event") == "imported"
        ),
        0,
    )


def note(epic: Path, event: str, **said: Any) -> None:
    """Appends one line to an epic's own record from outside the run writing it.

    What happens to a run once it has ended, or beside it -- a backup of it -- is still
    written where the run is read, as every line of it is: appended whole and flushed.

    Args:
      epic: The epic's directory.
      event: What happened.
      said: What is worth saying about it.
    """
    with journal(epic).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"event": event, "at": _now(), **said}) + "\n")


def _respelled(one: object) -> str:
    """One `<role>=<env>` a run wrote down, as `-e` spells it now."""
    from hmz.coganchor.machines.store import respelled

    role, written, spec = str(one).partition("=")
    return f"{role}={respelled(spec)}" if written else role


def _calls(events: Sequence[dict[str, Any]]) -> list[Called]:
    """Every flow one record says it called, in the order it called them.

    Paired by the record each call was written to rather than by the order the lines are in:
    a flow written as a coroutine may have two calls going at once, and their two ends
    interleave.

    Args:
      events: The lines of one record.

    Returns:
      One apiece. A call with no end is a call that never returned -- a run killed under it
      -- and is one of them all the same.
    """
    held: list[Called] = []
    where: dict[str, int] = {}
    for said in events:
        record, flow = str(said.get("epic") or ""), str(said.get("flow") or "")
        if said.get("event") == "called":
            # Kept by the record and not by the flow: one flow called twice is two calls,
            # and each wrote to a file of its own.
            where[record] = len(held)
            held.append(
                Called(
                    flow=flow,
                    task=str(said.get("task") or ""),
                    record=record,
                    began=str(said.get("at") or ""),
                )
            )
        elif said.get("event") == "returned":
            at = where.get(record)
            if at is not None:
                held[at] = held[at]._replace(ended=str(said.get("at") or ""))
    return held


def tree(epic: Path) -> tuple[Called, ...]:
    """Every flow one run called, as the tree of calls it actually was.

    A run is one directory of records and each record says which one called it, so what a run
    was is a tree however deep it went: a flow that called a flow that called a flow, five
    of them gathered at once, the same flow called again from inside itself. Read as a list
    it would be five things one run did, and nothing would say which of them ran under which.

    Args:
      epic: The epic's directory.

    Returns:
      The calls the run itself made, in the order it made them, each carrying what it called
      in turn under `calls`. Two calls going at once are two of these, with times that
      overlap and a record apiece -- which is what tells them from one another.
    """
    return _tree(epic, _events(epic / JOURNAL), JOURNAL, frozenset())


def _tree(
    epic: Path,
    events: Sequence[dict[str, Any]],
    record: str,
    walked: frozenset[str],
) -> tuple[Called, ...]:
    """What one record of an epic called, and what each of those called in turn.

    Each record is read the once and both answers taken off that reading: what it called, and
    how it ended. A run five flows deep is that many files, and reading each of them twice
    over is the whole of the walk paid for twice.

    Args:
      epic: The epic's directory.
      events: What that record holds, already read.
      record: The record, by its name inside that directory.
      walked: The records already read on the way here, so that an epic somebody wrote by
        hand into a ring is read once rather than forever.

    Returns:
      One apiece, in the order that record called them.
    """
    walked = walked | {record}
    held: list[Called] = []
    for one in _calls(events):
        if not one.record:
            held.append(one)
            continue
        said = _events(epic / one.record)
        held.append(
            one._replace(
                calls=()
                if one.record in walked
                else _tree(epic, said, one.record, walked),
                how=_how(said),
            )
        )
    return tuple(held)


def _how(events: Sequence[dict[str, Any]]) -> str:
    """How the call written in one record ended, off the record's own closing line.

    The callee's rather than the caller's: what the caller writes is that the call returned,
    and a call that raised inside a run which carried on is a call that failed and a run that
    did not.

    Args:
      events: What that record holds, already read.

    Returns:
      What it says it ended as, and "" for a call that never ended -- a run killed under it.
    """
    return next(
        (
            str(one.get("how") or "")
            for one in reversed(events)
            if one.get("event") == "ended"
        ),
        "",
    )


def where(epic: Path, session: Session) -> Path:
    """Where one session is kept, laid out as the CLI that ran it lays out its home.

    Args:
      epic: The epic's directory.
      session: The session.

    Returns:
      This epic's own directory for that CLI for a session a turn kept in the run, which is
      every one it could, and wherever its CLI keeps them for one that stayed there. For an
      epic written before sessions were kept, the directory of links to that one's logs.
    """
    return epic / (session.where or f"{SESSIONS}/{session.name}")


def logs(epic: Path, session: Session) -> dict[str, Path]:
    """Every file one session was logged to, as the files themselves.

    Args:
      epic: The epic's directory.
      session: The session.

    Returns:
      Each by where it is under :func:`where` -- the CLI's own layout, such as
      `projects/<dir>/<id>.jsonl` -- and nothing at all for a backend that logs none or a
      session whose logs have gone. For an epic written before sessions were kept, each link
      that still leads somewhere, by the name the link is under.
    """
    at = where(epic, session)
    held: dict[str, Path] = {}
    if at == epic / SESSIONS / session.name:
        # An epic written before sessions were kept: a link per log, read through.
        try:
            found = sorted(at.iterdir())
        except OSError:
            return held
        for link in found:
            # `is_file` follows the link, and answers no for one that leads nowhere now.
            with contextlib.suppress(OSError):
                if link.is_file():
                    held[link.name] = link.resolve()
        return held
    profile = backends.named(session.backend)
    if profile is None:
        return held
    for pattern in profile.logged(session.ident):
        try:
            found = sorted(at.glob(pattern))
        except (OSError, ValueError):
            continue  # a directory that cannot be read is a session with no logs
        for one in found:
            if one.is_file():
                held[one.relative_to(at).as_posix()] = one
    return held
