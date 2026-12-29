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
of it is. What a
resumable flow keeps is the engine's journal
(:mod:`hmz.runtime.flowing.journaling`), written into the epic of the run keeping it; a run
picking it up is handed a copy of it in an epic of its own, which the engine compacts and goes
on appending to.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import errno
import json
import logging
import os
import re
import reprlib
import shutil
import threading
import uuid
from functools import cache
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal, Self, cast

from hmz.atomic import appended
from hmz.coganchor import backends
from hmz.model.budget import Counting
from hmz.model.epics import (
    CHAT,
    CHATTED,
    FLOW,
    JOURNAL,
    MIGRATED,
    RUNNING,
    UNFINISHED,
    Called,
    Drove,
    Ran,
    Session,
    began_record,
    chat_began,
    kind_of,
)
from hmz.places import data

# What the modules below offer the rest of Humanize, which imports it from here: a module
# imported by its own name while another thread is importing this package waits for this
# package holding that module's import lock, which this package's own import of the module
# then waits for, and CPython fails one of the two imports as a deadlock.
from .lines import (
    ACCOUNTING,
    HELD,
    SPENT_BEFORE_ACCOUNTED,
    Taking,
    Uncarried,
    Unreadable,
    Unsaved,
    alone,
    attempted,
    before,
    certified,
    checked,
    claims,
    foreign,
    going,
    guard,
    hold,
    line,
    liveness,
    newest,
    outlay,
    picking,
    picks_up,
    predecessor,
    recorded,
    resumed,
    synced,
    taking,
    unclaimed,
)
from .replay import HEADER, LOST, VERSION, Past, framed, replayable, replayed
from .spend import ACCOUNTED_COST, figures, spending, tallied

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from hmz.coganchor.agents import AgentBase
    from hmz.coganchor.machines import MachineConfig
    from hmz.runtime.tracing.profile import Profiler, Sampler

__all__ = [
    "ACCOUNTED_COST",
    "AUTO_TITLE",
    "BACKED",
    "CHATTED",
    "JOURNAL",
    "LOCAL",
    "LOST",
    "MANIFEST",
    "MIGRATED",
    "RECORD",
    "RECORDS",
    "RESUME",
    "SESSIONS",
    "TRACES",
    "VERSION",
    "Epic",
    "Past",
    "Sub",
    "Taking",
    "Uncarried",
    "Unreadable",
    "Unsaved",
    "adopted",
    "appended",
    "attempted",
    "began_record",
    "called",
    "carried",
    "certified",
    "chat_began",
    "chats",
    "chatted",
    "checked",
    "checked_event_paths",
    "claims",
    "ending",
    "epics",
    "foreign",
    "forked",
    "going",
    "harnessed",
    "historical",
    "journal",
    "line",
    "liveness",
    "logs",
    "looked_up",
    "newest",
    "note",
    "opened",
    "outlay",
    "picking",
    "picks_up",
    "predecessor",
    "read",
    "recorded",
    "records",
    "replayable",
    "resumed",
    "sessions",
    "settled",
    "spending",
    "state",
    "synced",
    "taking",
    "tree",
    "unclaimed",
    "under",
    "where",
]

log = logging.getLogger(__name__)

#: What a directory may be called after: everything else in a path is flattened, the way the
#: agents themselves flatten a workspace into the folder they log it under.
_PLAIN = re.compile(r"[^A-Za-z0-9]")

#: What a session may be named with. Wider than the above, because this name is read as well
#: as written -- the backend, the account and the id are meant to be legible in it -- and
#: narrower than a path, because it is one directory name on somebody's filesystem.
_LEGIBLE = re.compile(r"[^A-Za-z0-9._@-]+")

#: The manifest an imported epic retains from its bundle or backup.
MANIFEST = "manifest.json"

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


#: Where the traces gathered of one run go, inside that run's own directory. A trace of a run
#: belongs with the run: the sessions it points at and the state it left are already there.
TRACES = "traces"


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


#: What each machine a harness was carried to in this process is called, by the target
#: reaching it: what a session's harness is written down as, rather than the road to it.
_CARRIED: dict[str, str] = {}


def carried(target: str, spelled: str) -> None:
    """Says what a machine a harness was carried to is called, for its sessions to say.

    Args:
      target: The target reaching it, as a session's anchor names where its harness is.
      spelled: The machine, as `<driver>[@<provider>]`.
    """
    _CARRIED[target] = spelled


def harnessed(machine: MachineConfig | None) -> str:
    """Where a session's harness runs, as it was settled.

    Args:
      machine: The machine its agent's turns land on, or None for this one.

    Returns:
      `local` for a harness on this machine, `env` for the CLI the environment's machine
      has, and `<driver>[@<provider>]` for a harness carried to another machine -- or the
      target reaching it, for one :func:`carried` was told nothing of.
    """
    from hmz.coganchor.anchor import HERE
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig):
        return "local"
    if machine.anchor.native:
        return "env"
    if machine.anchor.harness != HERE:
        return _CARRIED.get(machine.anchor.harness, machine.anchor.harness)
    return "local"


def ending(ran: Ran, *, going: bool) -> str:
    """How one epic went, as a list of them is found by: one of :data:`hmz.model.epics.ENDINGS`.

    `running` while it may be going -- one closing, whose end is written already, among them,
    as whether it goes says it -- else how its record says it ended, or `unfinished`.

    Args:
      ran: The epic.
      going: Whether it may be going (:func:`going`).
    """
    return RUNNING if going else ran.how or UNFINISHED


def state(epic: Path, flow: str = "", *, strict: bool = False) -> dict[str, Any]:
    """What a resumable flow kept in one run, as the run left it.

    Args:
      epic: The epic's directory.
      flow: Which flow's, by its canonical ref -- the last call of it the run made -- or ""
        for the flow the run was of.
      strict: Whether a journal that cannot be read whole raises, as one not there of a run
        whose flow keeps one from its start does, rather than being read as far as it can.

    Returns:
      What it kept, key by key, and nothing at all where that flow kept nothing or the run
      kept no journal.

    Raises:
      OSError: Where `strict`, for what it kept that cannot be told.
    """
    try:
        data = (epic / RESUME).read_bytes()
    except FileNotFoundError:
        if strict and _resumable(epic):
            raise OSError(
                errno.ENOENT, f"{epic.name} keeps no {RESUME}, which its flow keeps"
            ) from None
        return {}
    except OSError:
        if strict:
            raise
        return {}
    if strict:
        try:
            past = replayable(data)
        except ValueError as why:
            raise OSError(
                errno.EIO, f"{epic.name}'s {RESUME} cannot be read whole ({why})"
            ) from why
        if not framed(data)[0] and _resumable(epic):
            # Kept from the first with its header: one with no line lost what it held.
            raise OSError(errno.EIO, f"{epic.name}'s {RESUME} holds no line")
    else:
        records, _ = framed(data)
        # Read as the engine reads it, but for what it would refuse: what is there is said.
        past = replayed(records[1:] if records[:1] == [HEADER] else records)
    calls = list(past.calls.values())
    kept = (
        next((one for one in reversed(calls) if one.ref == flow), None)
        if flow
        else past.calls.get(past.root)
        if past.root is not None
        else None
    )
    return dict(kept.state) if kept is not None else {}


def _resumable(epic: Path) -> bool:
    """Whether an epic's record says its flow keeps a journal from its start.

    Raises:
      OSError: Where its record cannot be read: whether it does is not known.
    """
    from .lines import recorded

    try:
        events = recorded(journal(epic).read_bytes())
    except ValueError as why:
        raise OSError(
            errno.EIO, f"{epic.name}'s record cannot be read ({why})"
        ) from why
    return bool(events and events[0].get("resumable"))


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
        attempt: str = "",
        taken: Taking | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        backup: Sequence[str] = (),
        reopens: Path | None = None,
        kind: Literal["flow", "chat"] = "flow",
        ai: bool = False,
        prefer: str | None = None,
        permission: str | None = None,
        workdir: str = "",
        env: str = "",
    ) -> None:
        """Opens an epic, or a chat's record, and writes down what it is a run of.

        A new one is made whole beside the others before it is put among them: in a directory
        of its own that nothing lists, its lock held and what it began as written and synced,
        then moved into place. So an epic is never there half made, and one picking another
        up is either there, saying so and claiming it, or not at all.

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
          attempt: What the start this epic is made by is called, or "" for none named.
          taken: The epic this run picks up, as :func:`taking` found it -- its journal,
            copied into this one for the run to go on from, and what its line spent -- made
            while :func:`taking` holds it, or None for a run starting from nothing.
          profile_flow: Whether to sample the flow's own Python while the run goes, from the
            thread and the task this is opened on -- which is the flow's -- so that what it
            did between and around the turns is in the run's trace beside them.
          profile_environment: Whether to sample the programs the agents start while the run
            goes, so that what a turn spent its minutes on is in the run's trace beside the
            turn. Both are asked of the run as its budget is, by whoever starts it, and
            written down with the rest so that a run picked up again is profiled as the run
            it goes on from was.
          backup: The git repositories it is backed up to, by name.
          reopens: The chat it goes on in, rather than a new directory -- a chat carried on,
            which is one conversation and so one record -- saying it was opened again where
            it said it began; None for a new one.
          kind: `flow`, or `chat` for a chat, whose record says nothing of a flow, its envs,
            params or budget, nor of profiling.
          ai: Whether this epic or chat is an Ai-chan conversation.
          prefer: A chat's own preference, where it has one, or None.
          permission: A chat's permission, where it is not `workspace-write`, or None.
          workdir: Where a chat's assistant works, where that is not its workspace, or "".
          env: The env a chat begins in, as `-e` spells one, where that is not a directory
            of this machine `workdir` names, or "".

        Raises:
          Uncarried: Where the epic picking another up cannot be made, which leaves nothing
            of it and the other as it was.
          OSError: Where a new epic cannot be made.
        """
        here = (workspace or Path.cwd()).resolve()
        record = CHATTED if kind == CHAT else JOURNAL
        if reopens is not None:
            self._begin(reopens, record, here, flow)
            try:
                self._held = hold(self._at / HELD)
            except BlockingIOError as why:
                from hmz.model import Refused

                raise Refused(
                    f"{reopens.name} goes on in another process already", code=409
                ) from why
            if self._held is None:
                from hmz.model import Refused

                # Carried on only by the one process that holds it: one that cannot be held
                # could be carried on twice at once, and read as stopped meanwhile.
                raise Refused(
                    f"{reopens.name} cannot be carried on: its lock cannot be taken",
                    code=409,
                )
            # What it began as is said already; what carries it on is the line it goes on
            # with -- after whatever a process that went was writing, which is cut off.
            try:
                appended(
                    self._at / record,
                    {
                        "event": "reopened",
                        "at": _now(),
                        "task": task,
                        "pid": os.getpid(),
                    },
                    cut=True,
                )
            except BaseException:
                # Not carried on after all: let go of, as nothing goes on in it here.
                os.close(self._held)
                self._held = None
                raise
            self._starts(profile_flow=profile_flow, profile_env=profile_environment)
            return
        if kind == CHAT:
            began: dict[str, Any] = {
                "task": task,
                "workspace": str(here),
                "pid": os.getpid(),
                "agents": [one._asdict() for one in agents],
                **({"backup": list(backup)} if backup else {}),
                **({"ai": True} if ai else {}),
                **({"prefer": prefer} if prefer else {}),
                **({"permission": permission} if permission else {}),
                **({"workdir": workdir} if workdir else {}),
                **({"env": env} if env else {}),
            }
        else:
            from hmz.model.machines import SPELLING

            began = {
                "kind": FLOW,
                "flow": flow,
                "task": task,
                "workspace": str(here),
                "pid": os.getpid(),
                "resumable": resumable,
                **({"attempt": attempt} if attempt else {}),
                **({"ref": ref} if ref else {}),
                **(_before(taken) if taken is not None else {}),
                # What it spends is written under the rule in force, and so was what its
                # line spent before it, where that was.
                **(
                    {"cost_accounting": ACCOUNTING}
                    if taken is None or taken.certified
                    else {}
                ),
                "agents": [one._asdict() for one in agents],
                "envs": list(envs),
                **(
                    {"used": list(used)}
                    if used is not None and list(used) != list(envs)
                    else {}
                ),
                "params": dict(params or {}),
                **({"budget": dict(budget)} if budget is not None else {}),
                **({"profile_flow": True} if profile_flow else {}),
                **({"profile_environment": True} if profile_environment else {}),
                **({"backup": list(backup)} if backup else {}),
                **({"ai": True} if ai else {}),
                "spelling": SPELLING,
            }
        kept = (
            data() / ("chats" if kind == CHAT else "epics") / _PLAIN.sub("-", str(here))
        )
        # The moment names it and six hex say which, since two processes may start flows in
        # one millisecond and neither is the other's run. To the millisecond, and never the
        # same one twice in a process, because these are read back in the order they sort in:
        # which run a flow is picked up from is the last of them, and two named alike would
        # otherwise be ordered by the hex, which is to say at random.
        name = f"{_stamp()}-{uuid.uuid4().hex[:6]}"
        try:
            self._made(kept, name, record, here, flow, began, taken)
        except OSError as why:
            if taken is None:
                raise
            raise Uncarried(
                f"{taken.source.name} cannot be resumed: the epic going on from it could "
                f"not be made ({why.strerror or why})"
            ) from why
        self._starts(profile_flow=profile_flow, profile_env=profile_environment)

    def _made(
        self,
        kept: Path,
        name: str,
        record: str,
        here: Path,
        flow: str,
        began: Mapping[str, Any],
        taken: Taking | None,
    ) -> None:
        """Makes a new epic whole where nothing lists it, and puts it in place.

        Its lock held, the journal it goes on from, its `began` and -- for a flow's -- what it
        has spent so far, which is nothing, written and synced; then it is moved in among the
        others, the directory that holds them synced in turn; then the epic it picks up is
        claimed. An epic in place has said from its first line on what it spent, and which
        epic it picks up -- which no other may pick up then -- whether or not its claim was
        made before a crash.

        Raises:
          Uncarried: Where it picks one up that was claimed meanwhile, or it cannot hold its
            lock, which an epic going on from another must.
          OSError: Where it cannot be made, or the epic it picks up cannot be claimed, which
            leaves nothing of it.
        """
        from .lines import staged

        staging = staged(kept, name)
        at = staging / name
        self._begin(at, record, here, flow)
        try:
            at.mkdir()
            self._held = hold(at / HELD, made=True)
            if taken is not None:
                if self._held is None:
                    _unholdable(taken)
                # A copy rather than the file itself: the run it came from is closed, and the
                # engine compacts what it picks up before it appends to it. The bytes read as
                # it was checked, never read again.
                _privately(at / RESUME, taken.journal)
            elif record == JOURNAL and began.get("resumable"):
                # Its journal from the first, saving nothing yet: so that one that is not
                # there is progress that cannot be read, never progress none was saved of.
                _privately(
                    at / RESUME,
                    json.dumps(HEADER, separators=(",", ":")).encode() + b"\n",
                )
            if record == JOURNAL and self._held is not None:
                # Which file its lock is: a copy of the epic put where it was holds another,
                # which nothing holds, and says nothing of whether this run goes. Where that
                # cannot be told, it is an epic whose lock could not be held.
                try:
                    began = {**began, "held": guard(self._held)}
                except OSError:
                    os.close(self._held)
                    self._held = None
                    (at / HELD).unlink(missing_ok=True)
                    if taken is not None:
                        _unholdable(taken)
            self.write("began", **began)
            if record == JOURNAL:
                # Nothing spent, said as it begins: a record that says nothing of what it
                # spent is never read as one that spent nothing.
                self.write("spending", cost=0.0, output_tokens=0, seconds=0.0)
            synced(at / record)
            synced(at)
            at.rename(kept / name)
            self._at = kept / name
            if taken is not None:
                # In place for good before the claim: its name lasts a crash once the
                # directory holding it is synced, so that no claim names an epic a crash
                # took away.
                synced(kept)
                taken.claim(name)
            else:
                try:
                    synced(kept)
                except OSError:
                    log.warning(
                        "%s may not last a crash: %s cannot be synced", name, kept
                    )
        except BaseException:
            if self._at == kept / name and (taken is None or taken.unclaimed(name)):
                # In place, claiming nothing, and not to go on: taken out of place again,
                # where nothing lists it, before anything ran in it. One whose claim was
                # made, or may have been, stays: the epic going on from the one it picks up.
                try:
                    self._at.rename(at)
                    self._at = at
                except OSError:
                    log.warning("%s could not be taken out of place again", name)
            if self._held is not None:
                os.close(self._held)
                self._held = None
            shutil.rmtree(staging, ignore_errors=True)
            raise
        with contextlib.suppress(OSError):
            staging.rmdir()

    def _starts(self, *, profile_flow: bool, profile_env: bool) -> None:
        """Readies what samples the run while it goes, where it was asked to."""
        #: The programs this run starts, sampled while it runs, or None for a run nobody
        #: asked to profile them -- which is every run not started with
        #: `--profile-environment`.
        self._profiler = self._profiling() if profile_env else None
        #: The flow's own Python, sampled while it runs, or None likewise -- started as
        #: the epic is entered, so that a run refused before then leaves nothing sampling.
        self._sampler = self._sampling() if profile_flow else None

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
        #: The exception class of the flow API that ended it, by name, where one did.
        self._error = ""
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

    def raised(self, error: str) -> None:
        """Says which exception class of the flow API ended the run, for the line it ends with.

        What tells one limit, or one harness's failing, from another once the run is over.

        Args:
          error: The class, by name, or "" for an exception that is none of the flow API's.
        """
        self._error = error

    def _profiling(self) -> Profiler | None:
        """The sampler this run is profiled by, started, or None where there is none.

        Nothing here MUST be able to stop a run: a machine whose processes cannot be read is
        a run with no profile rather than a run that will not start.

        Returns:
          The profiler, already running.
        """
        try:
            from hmz.runtime.tracing.profile import PROFILE, Profiler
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
            from hmz.runtime.tracing.profile import FLOW_PROFILE, Sampler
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
        try:
            self.write(
                "ended",
                how=self._how
                or ("stopped" if stopped else "failed" if kind is not None else "done"),
                **({"error": self._error} if self._error else {}),
            )
        finally:
            # Let go of once it says how it ended, never before: a run read as over while
            # its end is still being written is a run picked up from the line before its
            # last. And let go of however that went: a process that goes on holds no epic
            # it is done with.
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

    def opened(
        self,
        agent: AgentBase,
        session: str,
        parent: str = "",
        *,
        holder: Mapping[str, Any] | None = None,
    ) -> None:
        """Writes down a session one of the agents has just opened.

        Which agent it was, which CLI took its turns and which account they were taken as:
        the backend's own log says none of those, and two agents at one configuration are one
        agent to anything reading the logs alone. And which conversation it was cut from,
        where it was cut from one: a fork's log opens on an agent that already knows things,
        and nothing but the run can say where it knew them from. And what held it to its
        fence, which no log says either.

        Args:
          agent: Whose session it is.
          session: The backend's id for it, which is what a trace of the run is gathered by.
          parent: The id of the conversation it was forked from, or "" for one that
            started from nothing.
          holder: What held it as it was opened, as the session's record says it, or None where
            that is not known.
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
            holder=holder,
        )

    def held(self, agent: AgentBase, session: str, holder: Mapping[str, Any]) -> None:
        """Writes down that what holds a session one of the agents opened is now `holder`.

        Keyed as its `opened` is, by its name. A reader takes a session's holder from its
        last `held`, else from its `opened`.

        Args:
          agent: Whose session it is.
          session: The backend's id for it.
          holder: What holds it now, as the session's record says it.
        """
        self.write(
            "held",
            name=called(agent.id, agent.backend, _provider(agent), session),
            holder=dict(holder),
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
        holder: Mapping[str, Any] | None = None,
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
          holder: What held it to its fence as it was opened, or None where that is not
            known.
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
            **({"holder": dict(holder)} if holder is not None else {}),
        )

    def write(self, event: str, **said: Any) -> None:
        """Appends one line to the epic.

        Appended and flushed apiece rather than held: a flow runs for hours and is watched
        while it does, and a run that died is a run whose epic has to say what it got to.

        Args:
          event: What happened.
          said: What is worth saying about it.
        """
        self._writes({"event": event, "at": _now(), **said}, synced=False)

    def keep(self, event: str, **said: Any) -> None:
        """Appends one line to the epic, as :meth:`write` does, lasting a crash of the machine.

        What the run spent: nothing it went on to keep can be on disk without it.

        Args:
          event: What happened.
          said: What is worth saying about it.
        """
        self._writes({"event": event, "at": _now(), **said}, synced=True)

    def _writes(self, line: Mapping[str, Any], *, synced: bool) -> None:
        with self._writing:
            self._at.mkdir(parents=True, exist_ok=True)
            appended(self._at / self._journal, line, synced=synced)


def _privately(at: Path, said: bytes) -> None:
    """Makes a new file of an epic's or a chat's, on disk before this returns: `0600`.

    Its user's alone whatever the umask, as a record :func:`~hmz.atomic.appended` makes is.

    Raises:
      OSError: Where it cannot be made, or one is there.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
    with os.fdopen(os.open(at, flags, 0o600), "wb") as writing:
        writing.write(said)
        writing.flush()
        os.fsync(writing.fileno())


def _before(taken: Taking) -> dict[str, Any]:
    """What a `began` says of the epic it picks up: its name, and what its line spent before.

    `spent_before` where that is exact, null where it could not be counted, and null beside
    :data:`SPENT_BEFORE_ACCOUNTED` where some of it was accounted rather than exact
    (:func:`hmz.runtime.epic.lines.before`).
    """
    spent = taken.spent
    if spent is None or spent.counting is not Counting.ACCOUNTED:
        cost = None if spent is None else spent.cost
        return {"picked_up": taken.source.name, "spent_before": cost}
    return {
        "picked_up": taken.source.name,
        "spent_before": None,
        SPENT_BEFORE_ACCOUNTED: spent.cost,
    }


def _unholdable(taken: Taking) -> None:
    """Refuses picking an epic up where the epic going on from it cannot hold its lock.

    Raises:
      Uncarried: Always: nothing could then tell whether it goes on, nor take it over after.
    """
    raise Uncarried(
        f"{taken.source.name} cannot be resumed: the epic going on from it cannot hold its "
        "lock, so nothing could tell whether it goes on"
    )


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
    if workspace is not None:
        return _holding(kept / _PLAIN.sub("-", str(Path(workspace).resolve())), CHATTED)
    try:
        everyone = list(kept.iterdir())
    except OSError:
        return []
    found = [at for one in everyone for at in _holding(one, CHATTED)]
    return sorted(found, key=lambda one: one.name)


def _holding(kept: Path, record: str) -> list[Path]:
    """The directories in one directory that hold a record of a name, by name.

    One that cannot be looked at is passed over and the others are not: what lists them
    reads as far as each can be read.
    """
    try:
        entries = list(kept.iterdir())
    except OSError:
        return []
    found: list[Path] = []
    for one in entries:
        try:
            if (one / record).is_file():
                found.append(one)
        except OSError:
            continue
    return sorted(found, key=lambda one: one.name)


def chatted(at: Path) -> bool:
    """Whether the record one directory holds is a chat's, wherever the directory is.

    Args:
      at: A chat's directory, or an epic's.

    Returns:
      True for one whose record is :data:`CHATTED`, and for one whose record is an epic's
      that an earlier Humanize began for a chat.
    """
    record = journal(at)
    if record.name == CHATTED:
        return record.is_file()
    try:
        with record.open(encoding="utf-8", errors="replace") as lines:
            began = began_record(lines)
            return began is not None and chat_began(began)
    except OSError:
        return False


def historical(epic: Path) -> bool:
    """Whether migration copied this run as history."""
    return any(one.get("event") == MIGRATED for one in _events(epic))


def forked(chat: Path) -> Path:
    """A new chat that goes on from a copy of the conversation one chat has kept so far.

    The sessions the chat keeps are copied whole, and the new chat's record says it began
    as that one stands, opened those sessions -- held as that one's record says they were
    held -- and rests: carried on, it goes on from the copy, and the chat it was forked from
    is as it was.

    Args:
      chat: The chat's directory.

    Returns:
      The new chat's directory.

    Raises:
      ValueError: For a directory that is no chat's, and for a chat whose conversation is
        not kept in it -- one its harness kept elsewhere, or none yet -- which leaves
        nothing to copy.
    """
    if historical(chat):
        raise ValueError(
            f"{chat.name} worked in an earlier directory left in place by hmz migrate"
        )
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
        # Each session it kept, as it was opened and held: what carrying the copy on goes
        # on from.
        *_kept(_events(chat)),
        _unspent(),
        {"event": "ended", "at": _now(), "how": "stopped"},
    ]
    _privately(at / CHATTED, "".join(json.dumps(one) + "\n" for one in lines).encode())
    return at


def _kept(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The `opened` of each session a chat keeps, with every `held` of it, in their order."""
    kept: list[dict[str, Any]] = []
    names: set[object] = set()
    for one in events:
        if (
            one.get("event") == "opened"
            and not Path(str(one.get("where") or "")).is_absolute()
        ):
            names.add(one.get("name"))
            kept.append(one)
        elif one.get("event") == "held" and one.get("name") in names:
            kept.append(one)
    return kept


def _unspent() -> dict[str, Any]:
    """What a chat made from another's conversation spent being made: nothing, said so.

    Said rather than left out, since an opening that says nothing of what it spent is one
    whose spend is not known (:func:`figures`).
    """
    return {
        "event": "usage",
        "at": _now(),
        "cost": 0.0,
        "output_tokens": 0,
        "seconds": 0.0,
    }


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

    Each copied through no link (:func:`~hmz.coganchor.beneath.brought`), only where it lies
    under the CLI's home, as that home's own links lead, and only into the chat's directory;
    a link there is never followed.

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
    from hmz.coganchor.beneath import brought

    at = (
        data()
        / "chats"
        / _PLAIN.sub("-", str(workspace.resolve()))
        / f"{_stamp()}-{uuid.uuid4().hex[:6]}"
    )
    kept = at / SESSIONS / agent.backend

    def within(root: str) -> Callable[[str], bool]:
        return lambda path: path == root or path.startswith(f"{root}/")

    try:
        at.mkdir(parents=True)
    except OSError as why:
        raise ValueError(f"{session} cannot be continued: {why}") from why
    chat = os.path.realpath(at)
    try:
        for under, source in files.items():
            home = os.path.realpath(source.parents[len(PurePosixPath(under).parts) - 1])
            brought(source, kept / under, within(home), within(chat))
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
        _unspent(),
        {"event": "ended", "at": _now(), "how": "stopped"},
    ]
    _privately(at / CHATTED, "".join(json.dumps(one) + "\n" for one in lines).encode())
    return at


def epics(workspace: Path | str | None = None) -> list[Path]:
    """The epics run in one workspace, oldest first.

    Args:
      workspace: Where they ran, defaulting to this directory.

    Returns:
      One directory per epic, which is empty where nothing has been run.
    """
    return _holding(under(workspace), JOURNAL)


def every() -> list[Path]:
    """The epics run on this machine, in every workspace, oldest first.

    Returns:
      One directory per epic, ordered by the moment it began, which is what each is named.
    """
    try:
        workspaces = list((data() / "epics").iterdir())
    except OSError:
        return []
    found = [one for kept in workspaces for one in _holding(kept, JOURNAL)]
    return sorted(found, key=lambda one: one.name)


def looked_up(name: str, *, chat: bool = False) -> Path | None:
    """The epic of a name, of whichever workspace it ran in -- or the chat -- or None for none.

    Looked for where it would be, rather than among what can be listed: one there whose record
    cannot be reached now is no epic that is not there.

    Args:
      name: Its name, a plain one.
      chat: Whether it is a chat's.

    Raises:
      OSError: Where one of that name may be there and cannot be told of: the epics of a
        workspace that cannot be looked through, or one whose record cannot be reached.
    """
    root = data() / ("chats" if chat else "epics")
    try:
        workspaces = list(root.iterdir())
    except FileNotFoundError:
        return None
    for workspace in workspaces:
        at = workspace / name
        try:
            (at / (CHATTED if chat else JOURNAL)).stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        return at
    return None


def _events(epic: Path) -> list[dict[str, Any]]:
    """Every line one epic holds, in the order they were written, as far as each can be read.

    Args:
      epic: The epic's directory, or the record inside it.

    Returns:
      One record apiece, less whatever could not be read as one; nothing for a record that
      cannot be read at all.
    """
    at = journal(epic) if epic.is_dir() else epic
    try:
        data = at.read_bytes()
    except OSError:
        return []
    return framed(data)[0]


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
    held = [at] if at.is_file(follow_symlinks=False) else []
    # A directory that went while it was being read is the records that were read, the way
    # a record that cannot be read at all is an epic with nothing in it.
    with contextlib.suppress(OSError):
        held += sorted(
            one for one in epic.glob(RECORDS) if one.is_file(follow_symlinks=False)
        )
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


def checked_event_paths(
    record: Path, said: Mapping[str, Any], flow: str = "", *, imported: bool
) -> Session | None:
    """Checks the paths in a record event.

    Args:
      record: The journal containing the event.
      said: The decoded event.
      flow: The flow that opened the session, when known.
      imported: Whether the event came from a bundle or backup. A local backend's
        session ID can be opaque.

    Returns:
      The session for an opened event, with an imported absolute home relocated
      under the epic. None for any other event.

    Raises:
      ValueError: If a field cannot be used as the path the record says it is.
    """
    event = said.get("event")
    if event not in ("opened", "called"):
        return None

    def invalid(field: str) -> ValueError:
        value = said.get(field)
        detail = reprlib.repr(value) if isinstance(value, str) else type(value).__name__
        return ValueError(f"{record.name}: invalid {event}.{field} {detail}")

    def text(field: str) -> str:
        value = said.get(field)
        if not isinstance(value, str) or not value:
            raise invalid(field)
        return value

    def component(field: str) -> str:
        value = text(field)
        if value in {".", ".."} or any(mark in value for mark in "/\\\0*?["):
            raise invalid(field)
        return value

    if event == "called":
        if "epic" in said and not Path(component("epic")).match(RECORDS):
            raise invalid("epic")
        return None

    home = said.get("where", "")
    if not isinstance(home, str) or "\0" in home:
        raise invalid("where")
    path = Path(home)
    # At the epic root a log could replace a record after validation.
    if (
        home
        and not path.is_absolute()
        and (
            not path.parts
            or ".." in path.parts
            or path.parts[0] in {JOURNAL, CHATTED, RESUME}
            or Path(path.parts[0]).match(RECORDS)
        )
    ):
        raise invalid("where")
    backend = component("backend")
    return Session(
        agent=str(said.get("agent") or ""),
        backend=backend,
        provider=str(said.get("provider") or LOCAL),
        ident=component("session") if imported else text("session"),
        name=component("name"),
        at=str(said.get("at") or ""),
        flow=flow,
        parent=str(said.get("parent") or ""),
        record=record.name,
        where=f"{SESSIONS}/{backend}" if imported and path.is_absolute() else home,
        harness=str(said.get("harness") or ""),
    )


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
    return _opened(epic)[0]


def _opened(epic: Path) -> tuple[list[Session], str]:
    """Every session one epic opened, as :func:`sessions` reads them, and why not every one.

    Every record of the epic is read whole: its own, and every one a flow it called wrote, as
    the epic's directory lists them and as the records that called them name them.

    Returns:
      Those that could be read, and why the rest cannot be told: the epic's records that
      cannot be listed, a record that cannot be read whole or does not begin as one, a called
      flow's record that is not there, or a line saying a session was opened, or a flow
      called, that is not one; "" for none.
    """
    held: list[Session] = []
    why_not: list[str] = []
    own = journal(epic)
    found = [own] if own.is_file(follow_symlinks=False) else []
    if not found and own.exists():
        why_not.append(f"{own.name} is no file of a record")
    try:
        names = sorted(one.name for one in epic.iterdir())
    except OSError as why:
        names = []
        why_not.append(f"its records cannot be listed ({why.strerror or why})")
    for name in names:
        at = epic / name
        if at != own and at.match(RECORDS):
            if at.is_file(follow_symlinks=False):
                found.append(at)
            else:
                why_not.append(f"{name} is no file of a record")
    named: dict[str, str] = {}
    imported = (epic / MANIFEST).is_file(follow_symlinks=False)
    for at in found:
        try:
            events, whole = framed(at.read_bytes())
        except OSError as why:
            why_not.append(f"{at.name} cannot be read ({why.strerror or why})")
            continue
        if not whole:
            why_not.append(f"{at.name} cannot be read whole")
        if not events or events[0].get("event") != "began":
            why_not.append(f"{at.name} does not begin as a record does")
        # Only the main journal is reopened here. Called flows belong to the original run.
        local_from = _here(events) if at.name in (JOURNAL, CHATTED) else 0
        if local_from:
            imported = True
        elif imported:
            local_from = len(events)
        flow = next(
            (
                str(one.get("flow") or "")
                for one in events
                if one.get("event") == "began"
            ),
            "",
        )
        for index, said in enumerate(events):
            try:
                _formed(said)
                one = checked_event_paths(at, said, flow, imported=index < local_from)
            except ValueError as why:
                why_not.append(f"a line of {at.name} is not one ({why})")
                continue
            if said.get("event") == "called" and isinstance(said.get("epic"), str):
                named.setdefault(said["epic"], at.name)
            if one is not None:
                held.append(one)
    there = {at.name for at in found}
    why_not += [
        f"{caller} names {record}, which is not there"
        for record, caller in named.items()
        if record not in there
    ]
    # By when each was opened rather than by which record it is in: the records are one run,
    # and a run happened in one order.
    return sorted(held, key=lambda one: one.at), why_not[0] if why_not else ""


#: The keys of a line saying a session was opened or a flow called that are text where they
#: are written, as the epic record's schema states them.
_TEXT = {
    "opened": (
        "agent",
        "backend",
        "provider",
        "session",
        "name",
        "where",
        "parent",
        "harness",
    ),
    "called": ("flow", "task", "epic"),
}


def _formed(said: Mapping[str, Any]) -> None:
    """Refuses a line saying a session was opened or a flow called that is not one.

    Raises:
      ValueError: For one with no time it was written at, or a key that is not text.
    """
    keys = _TEXT.get(str(said.get("event")))
    if keys is None:
        return
    # ValueError, as every other line that is not one is refused with.
    if not isinstance(said.get("at"), str):
        raise ValueError(f"{said.get('event')} says no time it was written at")  # noqa: TRY004
    for key in keys:
        if key in said and not isinstance(said[key], str):
            raise ValueError(f"{said.get('event')}.{key} is not text")


def read(epic: Path, *, strict: bool = False) -> Ran | None:
    """What one epic was, read back off its own record.

    Args:
      epic: The epic's directory.
      strict: Whether a record there that cannot be read raises, rather than reading as no
        epic at all.

    Returns:
      The run, or None for a directory holding nothing this wrote -- which is a directory
      somebody put there rather than a run to report.

    Raises:
      OSError: Where `strict`, for a record there that cannot be read: as every record read
        whole is (:func:`hmz.runtime.epic.lines.recorded`).
    """
    if strict:
        try:
            events = recorded((journal(epic) if epic.is_dir() else epic).read_bytes())
        except FileNotFoundError:
            return None
        except ValueError as why:
            raise OSError(errno.EIO, str(why)) from why
    else:
        events = _events(epic)
    began = next((one for one in events if one.get("event") == "began"), None)
    if began is None:
        return None
    opened_now, unread = _opened(epic)
    # An epic opened again -- a chat carried on -- has ended only once it has since.
    last = max(
        (at for at, one in enumerate(events) if one.get("event") == "reopened"),
        default=-1,
    )
    ended = next(
        (one for one in reversed(events[last + 1 :]) if one.get("event") == "ended"),
        None,
    )
    said_spent = figures(events)
    # A chat's agent, its own preference and its permission are what the last line to say
    # each says, its `began` among them: any is `set` again as the chat goes.
    kind = CHAT if journal(epic).name == CHATTED else kind_of(began)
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
    from hmz.model.machines import SPELLING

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
        error=str(ended.get("error") or "") if ended else "",
        agents=tuple(agents),
        sessions=tuple(opened_now),
        unread=unread,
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
        # What each time it was opened spent, together: its cost only where each says one.
        spent=tallied(said_spent)
        if any(one is not None for one in said_spent)
        else None,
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
        ai=began.get("ai") is True,
        # What is exact, and no cost for one accounted or not known, as a figure is shown.
        spent_before=said.cost
        if "spent_before" in began
        and (said := before(began)) is not None
        and said.counting is Counting.EXACT
        else None
        if began.get("picked_up")
        else 0.0,
    )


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
    Under the epic's lock, where nothing holds it, a line a process left half-written as it
    went is cut off first; a run that holds it writes its lines whole, and this is written
    after them.

    Args:
      epic: The epic's directory.
      event: What happened.
      said: What is worth saying about it.
    """
    with alone(epic) as only:
        appended(journal(epic), {"event": event, "at": _now(), **said}, cut=only)


def settled(epic: Path, how: str, *, pid: int, workspace: str) -> bool:
    """Writes down how an epic ended whose process went, where nothing holds it.

    Only one that process opened: its last opening says the process's id, and it is of the
    workspace that process ran. Under its own lock, taken without waiting: an epic held, or
    whose lock cannot be taken, is left as it is, and so is one whose record cannot be read
    whole, one that ended or was imported from elsewhere, or one that another process opened
    -- as one opened before openings said their process is.

    Args:
      epic: The epic's directory.
      how: How it ended.
      pid: The process that went.
      workspace: The workspace it ran, as an absolute path.

    Returns:
      Whether it was written.
    """
    with alone(epic) as only:
        if not only:
            return False
        record = journal(epic)
        try:
            events = recorded(record.read_bytes())
        except (OSError, ValueError):
            return False
        last = max(
            (at for at, one in enumerate(events) if one.get("event") == "reopened"),
            default=0,
        )
        opening = events[last:]
        if (
            not opening
            or opening[0].get("pid") != pid
            or events[0].get("workspace") != workspace
            or any(one.get("event") in ("ended", "imported") for one in opening)
        ):
            return False
        # What its process was writing as it went is no line, and is cut off.
        with contextlib.suppress(OSError):
            appended(record, {"event": "ended", "at": _now(), "how": how}, cut=True)
            return True
    return False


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
    files = {at.name: at for at in records(epic)}
    root = files.pop(JOURNAL, None)
    return _tree(files, _events(root), frozenset()) if root is not None else ()


def _tree(
    files: Mapping[str, Path],
    events: Sequence[dict[str, Any]],
    walked: frozenset[str],
) -> tuple[Called, ...]:
    """What one record of an epic called, and what each of those called in turn.

    Each record is read the once and both answers taken off that reading: what it called, and
    how it ended. A run five flows deep is that many files, and reading each of them twice
    over is the whole of the walk paid for twice.

    Args:
      files: The regular child records in this epic, by name.
      events: What that record holds, already read.
      walked: The records already read on the way here, so that an epic somebody wrote by
        hand into a ring is read once rather than forever.

    Returns:
      One apiece, in the order that record called them.
    """
    held: list[Called] = []
    for one in _calls(events):
        child = files.get(one.record)
        if child is None:
            held.append(one)
            continue
        said = _events(child)
        held.append(
            one._replace(
                calls=()
                if one.record in walked
                else _tree(files, said, walked | {one.record}),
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
      session: The session decoded by :func:`sessions`.

    Returns:
      Each by where it is under :func:`where` -- the CLI's own layout, such as
      `projects/<dir>/<id>.jsonl` -- and nothing at all for a backend that logs none or a
      session whose logs have gone. Each a regular file reached through no link below where
      the session is kept, as that directory's own links lead: an agent's fence may write
      there, and a link it left is no log of the session's, wherever it leads. For an epic
      written before sessions were kept, each link that leads to a file inside the epic, or
      inside the session's CLI home for an epic of this machine's, by the name the link is
      under. Sessions brought in by an import can supply only files inside the epic. A
      session opened here afterwards can use its local CLI home.
    """
    from hmz.coganchor.beneath import reached

    home = where(epic, session)
    at = home.resolve()
    root = epic.resolve()

    @cache
    def local() -> bool:
        if Path(session.where).is_absolute():
            return True
        if (epic / MANIFEST).is_file(follow_symlinks=False):
            return False
        record = journal(epic)
        if record.is_file(follow_symlinks=False):
            return not _here(_events(record))
        return not record.exists(follow_symlinks=False)

    if not at.is_relative_to(root) and not local():
        return {}
    profile = backends.named(session.backend)
    held: dict[str, Path] = {}
    if home == epic / SESSIONS / session.name:
        # A link per log in the original layout, made by Humanize where no agent writes, and
        # followed: to a file inside the epic, or inside the CLI's home where the session was
        # this machine's, as that home's own links lead.
        inside = [root]
        if profile is not None and local():
            inside.append(profile.directory().resolve())
        with contextlib.suppress(OSError, ValueError):
            for one in sorted(at.glob("*")):
                source = one.resolve()
                if any(map(source.is_relative_to, inside)) and reached(source):
                    held[one.name] = source
        return held
    for pattern in profile.logged(session.ident) if profile is not None else ():
        with contextlib.suppress(OSError, ValueError):
            for one in sorted(at.glob(pattern)):
                if reached(one):
                    held[one.relative_to(at).as_posix()] = one
    return held
