"""What an epic is, as every layer reads one back: its record, and how a list of them is found.

A run writes its epic down (:mod:`hmz.runtime.epic`), the daemon reads it back and says it
over JSON-RPC, and every frontend draws what it says -- the terminal interface's `/epics`, the
page by way of the daemon, an exported bundle. Written here, at the bottom, so that a client
holds an epic as the runtime does, and finds one in a list the way the daemon does, without
reaching up into the runtime that writes it: types, words and pure functions, touching no file.
"""

from __future__ import annotations

import enum
import json
import re
from typing import TYPE_CHECKING, Any, NamedTuple, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

__all__ = [
    "AN_ATTEMPT",
    "ATTEMPT",
    "BUNDLE",
    "CHAT",
    "CHATTED",
    "ENDINGS",
    "FLOW",
    "JOURNAL",
    "MIGRATED",
    "RUNNING",
    "UNFINISHED",
    "Called",
    "Drove",
    "Liveness",
    "Ran",
    "Session",
    "began_record",
    "chat_began",
    "found",
    "kind_of",
]

#: How an epic is said that has not ended and is still going, before its record says how.
RUNNING = "running"

#: How one is said that has not ended and is not going: killed where it stood, which no record
#: says the end of.
UNFINISHED = "unfinished"

#: Every way an epic can have gone, in the order a list of them is found by.
ENDINGS = (RUNNING, "done", "failed", "stopped", UNFINISHED)

#: The kind of an epic a flow runs, and of every epic whose record says no kind.
FLOW = "flow"

#: What one start of an epic may be called by its starter: made to be told apart from any other.
ATTEMPT = re.compile(r"[A-Za-z0-9_-]{8,128}")

#: What a start called otherwise is refused with.
AN_ATTEMPT = "attempt is 8 to 128 letters, digits, '-' or '_'."


class Liveness(enum.StrEnum):
    """Whether an epic's run is going, as its lock says it, and where nothing can say.

    `unknown` is never read as ended: a lock that cannot be asked, or a run that could hold
    none, may be a run going on.
    """

    RUNNING = "running"
    STOPPED = "stopped"
    UNKNOWN = "unknown"


#: The kind of every chat's record, and of the epic an earlier Humanize wrote for a chat, which
#: `hmz migrate` copies among the chats.
CHAT = "chat"

#: The file an epic's own record is written to, inside the epic's directory.
JOURNAL = "epic.jsonl"

#: The file a chat's record is written to, inside the chat's directory.
CHATTED = "chat.jsonl"

#: The event `hmz migrate` writes at the end of a run it copied as history, which is never
#: picked up again.
MIGRATED = "migrated"

#: What a bundle is called, which says which run it is of rather than when it was written: a
#: run has a name already and that name holds the moment it started, so a second moment in
#: the filename would only say when somebody pressed the key. Exporting one run twice is the
#: same run twice, and the later archive is the earlier one plus whatever has happened since
#: -- so it replaces it rather than leaving two nobody can tell apart.
#: A gzipped tar all the same, under an extension of its own so that an import knows one when
#: it is handed one.
BUNDLE = "{epic}.hmzepic"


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
        wherever its CLI keeps them. "" for a line that never said, which
        :func:`hmz.runtime.epic.where` reads as the directory of links an epic written before
        sessions were kept holds.
      harness: Where its harness ran, for a session whose work was on another machine:
        `local` here, `env` natively on that machine, and `<driver>[@<provider>]` on the
        machine it was carried to. "" for a session that worked here, where there was nowhere
        else for it to be.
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
        wrong one. Empty unless it was read as one -- :func:`hmz.runtime.epic.tree`.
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
      prefer: A chat's own preference, as it was last set, or
        "" where it goes by the person's.
      permission: A chat's permission, as it was last set, or ""
        where its record gives none: `workspace-write`, for a chat that has one.
      title: A chat's title, as it was last set, else the one generated for it, else the first
        line of its first message (Section 17.11.1 of [DAEMON-AGENTS]).
      archived: Whether a chat was last set archived.
      workdir: Where a chat's assistant works, where that is not its workspace, or "".
      env: The env a chat was last moved to, as `-e` spells one after `<role>=`, or "" for a chat
      that works where it began.
      forked: The chat a chat was forked from, by its name, or "".
      adopted: The session of a harness's own a chat was made from, as `<harness>:<id>`, or
        "".
      updated: When its record was last written.
      ai: Whether the first event marks this as an Ai-chan conversation.
      error: The exception class of the flow API it ended with, by name -- the limit a
        budget ran out of, a harness that was throttled -- or "" for none.
      spent_before: What the epics of its line before it had spent as it began, in US
        dollars: nothing for one that picked none up, and None where that could not be
        counted, or an epic written before epics said it picked one up.
      unread: Why not every session it opened can be read -- a record of it, its own or a
        called flow's, that cannot be read whole, or a line of one saying a session was
        opened, or a flow called, that is not one -- or "": `sessions` are then those that
        could be read, which may be fewer than it opened.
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
    ai: bool = False
    error: str = ""
    spent_before: float | None = 0.0
    unread: str = ""

    @property
    def chat(self) -> bool:
        """Whether this is a chat's record, as it is written now or as an earlier Humanize did."""
        return self.kind == CHAT

    @property
    def name(self) -> str:
        """What this epic is called, which is the directory it is written in."""
        return self.at.name


def found(
    ran: Ran, went: str, *, how: str = "", flow: str = "", text: str = ""
) -> bool:
    """Whether one epic is one a search of a list of them finds, every frontend's alike.

    Args:
      ran: The epic.
      went: How it went: one of :data:`ENDINGS`.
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


def began_record(lines: Iterable[str]) -> dict[str, Any] | None:
    """Read the first beginning in a run journal."""
    for line in lines:
        try:
            said: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict):
            began = cast("dict[str, Any]", said)
            if began.get("event") == "began":
                return began
    return None


def kind_of(began: Mapping[str, Any]) -> str:
    """The kind of an epic, off its `began`: as it says, or as one that says none is read.

    One that says none was written before an epic had a kind, when a chat was the flow `chat`.
    """
    kind = began.get("kind")
    if kind in (FLOW, CHAT):
        return str(kind)
    return CHAT if kind is None and began.get("flow") == CHAT else FLOW


def chat_began(began: Mapping[str, Any]) -> bool:
    """Whether a run journal began with a chat."""
    return kind_of(began) == CHAT
