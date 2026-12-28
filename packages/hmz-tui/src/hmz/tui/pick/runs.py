"""One epic as a daemon says it: its row, what was asked of it, how it went, and its archive.

What `/epics`, another daemon's epics and the transfer pages share: an epic read into a run, the
lines a row says of it, the forms a path to export to or import from is asked on, and its archive
brought here from a daemon or sent to one.
"""

from __future__ import annotations

import contextlib
import datetime
import os
import re
import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast
from urllib.parse import unquote

from textual.widgets import Label

from hmz.tui._internal.model.figures import lasting, money, thousands
from hmz.tui._internal.words import t

from .calls import _ASKING, _READING, LOCAL_DAEMON, _idem, _rpc, _session
from .flowsetup import named_as
from .form import Form, Question

if TYPE_CHECKING:
    from hmz.tui._internal.model.epics import Ran

__all__ = [
    "RESUMES",
    "_CHAT",
    "_COPY_NAME",
    "_COPY_PATH",
    "_COPY_TASK",
    "_EXPORTS",
    "_UPLOADS",
    "Doing",
    "Exporting",
    "ImportingEpic",
    "_asked_for",
    "_backed",
    "_figures",
    "_homed",
    "_how",
    "_named",
    "_ran_in",
    "_when",
    "chatting",
    "exported",
    "imported",
    "ran_of",
    "runs_of",
]


#: What can be done with a run that has already happened, once somebody is inside it: pick it
#: up where it stopped, for a flow that says it can be, and package the whole of it up --
#: trace and all -- to send to somebody who was not there. The first is answered outside this
#: module -- starting a flow is the interface's -- so it is named where it is read, and it is
#: named after the command it is, since a row and a command that did the same thing under two
#: names would be two things to learn.
RESUMES, _EXPORTS = "resume", "export"

#: Backing a run up by hand, to the targets it was started with or else the defaults.
_UPLOADS = "upload"


#: Copying what an epic is called, what it was asked, and where it is written down.
_COPY_NAME, _COPY_TASK, _COPY_PATH = "copy-name", "copy-task", "copy-path"


#: The kind of an epic an earlier hmz kept a chat as -- a chat is no epic now, and is listed
#: by `chat.list` and never here -- which has no timeline to draw; and the flow one earlier
#: still ran one as.
_CHAT = "chat"

#: The kinds an epic can be.
_EPIC_KINDS = ("flow", _CHAT)

#: How much of a task a row of the runs shows, before it is what a run is rather than a line.
_ENOUGH_TASK = 60


class Doing(NamedTuple):
    """What somebody asked to have done with one run that has already happened.

    Attributes:
      epic: The run, by the directory it is written in, or None where this is only what the
        sheet has to say on the way out.
      doing: What to do with it, which is what the menu under it answered, and "" where the
        sheet did it itself.
      said: What happened while the sheet was open, for the transcript: a menu that wrote an
        archive and said nothing afterwards is one nobody can read back.
      daemon: The daemon whose epics to list instead, by name, or "" to stay on this one;
        or, to follow an epic there, the daemon it is on.
      there: The workspace there of the epic to follow.
      slot: Which of that workspace's hosts holds it: "" for its own, `chat:<hex>` for a
        chat's.
      start: What to start there once attached, as `epic.start` takes it, or None to start
        nothing.
    """

    epic: Path | None = None
    doing: str = ""
    said: tuple[str, ...] = ()
    daemon: str = ""
    there: str = ""
    slot: str = ""
    start: dict[str, Any] | None = None


def _asked_for(task: str) -> str:
    """What a run was asked to do, as much of it as a row has room for.

    Args:
      task: The whole of it, which is however long whoever started the run made it.

    Returns:
      Its first line's worth, on one line, cut with an ellipsis where it was cut.
    """
    said = " ".join(task.split())
    return said if len(said) <= _ENOUGH_TASK else f"{said[: _ENOUGH_TASK - 1]}…"


def _homed(said: str) -> str:
    """A path, with a home directory written as `~`, as a shell writes one."""
    home = str(Path.home())
    return (
        f"~{said[len(home) :]}" if said == home or said.startswith(f"{home}/") else said
    )


def _ran_in(ran: Ran) -> str:
    """Where one run ran, as a row says it: an older one may not have written it down."""
    return _homed(ran.workspace) if ran.workspace else t("an unknown folder")


def _figures(ran: Ran) -> list[str]:
    """What one run came to, as its row and its graph say it.

    Args:
      ran: The run.

    Returns:
      Its agents, what it spent and how long it took, where it said, and the targets it is
      backed up to, each a part of a line: none for a part it has nothing to say for.
    """
    spent = ran.spent or {}
    cost, tokens = spent.get("cost"), spent.get("output_tokens")
    backed = [name for name, said in ran.backed.items() if said.get("ok")]
    took = _took(ran) if ran.ended else ""
    return [
        part
        for part in (
            ", ".join(one.name or one.agent for one in ran.agents),
            money(float(cost)) if isinstance(cost, (int, float)) else "",
            t("{tokens} out", tokens=thousands(float(tokens)))
            if isinstance(tokens, (int, float)) and tokens
            else "",
            t("took {time}", time=took) if took else "",
            t("backed up to {targets}", targets=", ".join(backed)) if backed else "",
        )
        if part
    ]


def _took(ran: Ran) -> str:
    """How long one run that ended took, from its start to its end, or "" where unsaid."""
    try:
        began = datetime.datetime.fromisoformat(ran.began)
        ended = datetime.datetime.fromisoformat(ran.ended)
    except ValueError:
        return ""
    return lasting((ended - began).total_seconds())


def chatting(epic: Ran | Mapping[str, Any] | str) -> bool:
    """Whether an epic is of a chat: a conversation, which has no timeline and nothing to stop.

    The host of a chat going, as its status says it, or an epic an earlier hmz kept a chat
    as, which is read and never carried on: a chat is written down as no epic now. Read off the
    kind, which every record, row and status written now
    carries. Where none is said, the epic was written by an hmz that
    ran a chat as the flow `chat`, and it is a chat where that is its flow.

    Args:
      epic: The epic as a run read back off its record; as a row or a status says it, its kind
        under `kind` or `epic_kind`; or only the flow it was named by, for one with no kind
        to say.

    Returns:
      Whether it is a chat.
    """
    if isinstance(epic, str):
        flow, kind = epic, ""
    elif isinstance(epic, Mapping):
        flow = str(epic.get("ref") or epic.get("flow") or "")
        # A host's own status says `kind` of the host, and `epic_kind` of its epic.
        kind = str(epic.get("epic_kind") or epic.get("kind") or "")
    else:
        flow, kind = epic.flow, str(getattr(epic, "kind", "") or "")
    if kind in _EPIC_KINDS:
        return kind == _CHAT
    return re.split(r"[/#]", named_as(flow).rstrip("/#"))[-1] == _CHAT


def _named(epic: Ran | Mapping[str, Any]) -> str:
    """What one epic is, as a row of a list names it: its flow, or `chat` for a chat.

    Args:
      epic: The epic, read back off its record or as a daemon's row says it.

    Returns:
      The word, which for a chat is not its flow: a chat has none.
    """
    if chatting(epic):
        return _CHAT
    return str(epic.get("flow") or "") if isinstance(epic, Mapping) else epic.flow


def _when(said: str) -> str:
    """One of the moments an epic writes down, as a row of a list says one.

    Args:
      said: The moment, as it was written -- `2026-08-16T03:04:05.123Z`.

    Returns:
      It, to the minute, and whatever was written where that is not what it is.
    """
    if len(said) < len("YYYY-MM-DDTHH:MM"):
        return said
    return said[:16].replace("T", " ")


def _backed(name: str, said: dict[str, Any]) -> str:
    """How one epic's last backup to one target went, as a line about it reads."""
    when = _when(str(said.get("at") or ""))
    if said.get("ok"):
        return t("{name}: uploaded {when}", name=name, when=when)
    return t(
        "{name}: failed, {error} {when}",
        name=name,
        error=said.get("error") or t("unknown"),
        when=when,
    )


def _how(ran: Ran) -> str:
    """How one run ended, as a line about it reads.

    Args:
      ran: The run.

    Returns:
      What became of it, in words, as its daemon says it: `running` while a process holds it
      -- a host, an `hmz run` -- and otherwise `unfinished` where it was abandoned where it
      stood: the machine it was on went, or the interface came down under it.
    """
    return {
        "done": t("done"),
        "failed": t("failed"),
        "stopped": t("stopped"),
        "running": t("still going"),
    }.get(ran.how, t("unfinished"))


#: The row an export is told where it goes on.
_TO = "to"


def _downloads() -> str:
    """Where an archive goes and comes from unless somebody says otherwise, as a browser's do.

    Returns:
      `~/Downloads/` where there is one, else `~/`, written as a directory.
    """
    return "~/Downloads/" if (Path.home() / "Downloads").is_dir() else "~/"


def _dropped(said: str) -> str:
    """A path as typed, or as a terminal pastes a file dropped onto it: quoted or escaped.

    Args:
      said: What was written.

    Returns:
      The path it names.
    """
    said = said.strip()
    if said.startswith("file://"):
        said = unquote(said.removeprefix("file://"))
    if os.path.exists(Path(said).expanduser()):  # noqa: PTH110 -- `Path` raises on 3.13
        return said
    try:
        parts = shlex.split(said)
    except ValueError:
        return said
    return parts[0] if len(parts) == 1 else said


class Exporting(Form[str]):
    """Where one run's archive goes: a file, or a directory to put it in under its own name.

    Asked rather than assumed. A bundle is made to be sent, and one that landed somewhere of
    its own choosing is one somebody has to go looking for -- or, landed in the project they
    are standing in, one the next commit of everything carries along. The path is finished as
    it is typed, as every path written on a form is, and starts as the downloads directory,
    as a browser's export lands there: enter twice sends it there, a letter typed replaces it.
    """

    def __init__(self, named: str) -> None:
        """Initializes the form on nowhere: where it goes is somebody's to say.

        Args:
          named: What the run is called, which the archive is named after.
        """
        super().__init__()
        self._named = named
        self._typed_in[_TO] = _downloads()
        self._fresh.add(_TO)

    def asked(self) -> list[Question]:
        """Where it goes."""
        from hmz.tui._internal.model.epics import BUNDLE

        return [
            Question(
                _TO,
                t("To"),
                t(
                    "a file, or a folder to put {name} in",
                    name=BUNDLE.format(epic=self._named),
                ),
                needed=not self._typed_in.get(_TO, "").strip(),
                path=True,
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("writes the archive there")

    def _ask(self) -> None:
        """Says what an export is."""
        self.query_one("#asked", Label).update(t("Export epic"))
        self.query_one("#about", Label).update(
            t(
                "The whole epic as one archive, with its trace, to "
                "send to somebody who was not there. Credentials "
                "are struck out of every byte of it."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with where it goes, once that is somewhere."""
        said = self._typed_in.get(_TO, "").strip()
        if not said:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        # As it was written rather than as a path: a separator it ends in says a directory
        # not made yet, and a path would drop it.
        self.dismiss(said)


#: The row an import is told which file it reads on.
_FILE = "file"


class ImportingEpic(Form[str]):
    """Which `.hmzepic` to read back in, as an epic of the directory it says it ran in.

    Asked as an export asks where it goes: a path, finished as it is typed, starting from the
    downloads directory -- tab takes each file there in turn -- or a file dropped onto the
    terminal, which pastes its path.
    """

    def __init__(self) -> None:
        """Initializes the form on the downloads directory, which a letter typed replaces."""
        super().__init__()
        self._typed_in[_FILE] = _downloads()
        self._fresh.add(_FILE)

    def asked(self) -> list[Question]:
        """Which file."""
        from hmz.tui._internal.model.epics import BUNDLE

        return [
            Question(
                _FILE,
                t("File"),
                t(
                    "Only a {suffix} file is imported.",
                    suffix=BUNDLE.removeprefix("{epic}"),
                ),
                needed=not self._typed_in.get(_FILE, "").strip(),
                path=True,
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("imports the epic")

    def _ask(self) -> None:
        """Says what an import is."""
        self.query_one("#asked", Label).update(t("Import epic"))
        self.query_one("#about", Label).update(
            t("An epic somebody exported, read back in under the folder it ran in.")
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the file, once there is one."""
        said = _dropped(self._typed_in.get(_FILE, ""))
        if not said:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        self.dismiss(said)


#: How much of an epic's archive one `files.read` brings: the most a chunk carries.
_CHUNK = 1 << 20


def _brought(daemon: str, name: str, at: Path) -> tuple[Path, int]:
    """Brings the archive a daemon makes of one epic here, a chunk at a time.

    Written beside where it goes first and moved into place, so that a file there already is
    replaced whole or not at all.

    Args:
      daemon: The daemon, by name.
      name: The epic.
      at: Where it goes.

    Returns:
      Where it went, and how many bytes it is.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it could not be brought, saying why.
    """
    import base64

    at.parent.mkdir(parents=True, exist_ok=True)
    beside = at.with_name(f".{at.name}.new")
    with _session(daemon) as client:
        handle = client.call("runs.bundle", {"name": name}, seconds=_READING)["handle"]
        written = 0
        try:
            # Readable by its owner alone, as every archive hmz writes is: it holds every
            # session the epic kept.
            made = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.fchmod(made, 0o600)
            with os.fdopen(made, "wb") as file:
                while True:
                    chunk = client.call(
                        "files.read",
                        {"handle": handle, "offset": written, "length": _CHUNK},
                        seconds=_ASKING,
                    )
                    read = file.write(base64.b64decode(chunk["data"]))
                    written += read
                    if chunk["eof"]:
                        break
                    if not read:
                        raise OSError(
                            t(
                                "The daemon {daemon} sent nothing of the epic {name}.",
                                daemon=daemon,
                                name=name,
                            )
                        )
            beside.replace(at)
        finally:
            beside.unlink(missing_ok=True)
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                client.call("files.close", {"handle": handle}, seconds=_ASKING)
    return at, written


def exported(daemon: str, name: str, to: str) -> tuple[Path, int]:
    """Writes one epic of a daemon as one archive here, where somebody said it goes.

    The daemon packs it (`runs.bundle`) and it is read across a chunk at a time, whichever
    machine that daemon is on: this machine's epics are exported as another's are.

    Args:
      daemon: The daemon, by name.
      name: The epic.
      to: Where it goes, as :class:`Exporting` answered: a file, or a directory to put it
        in under its own name.

    Returns:
      Where it landed, and how many bytes it is.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it could not be written, saying why.
    """
    return _brought(daemon, name, _lands_at(name, to))


def _lands_at(name: str, to: str) -> Path:
    """Where one epic's archive is written here, out of what was asked for.

    Args:
      name: What the epic is called, which is what its archive is called after.
      to: A file, or a directory to put it in under its own name, from the home a leading
        `~` names where it starts with one.

    Returns:
      The file to write, whole rather than relative: what is shown is a path somebody is
      about to attach something to, and a relative one is a path they then have to remember
      which directory they were standing in for.

    Raises:
      RuntimeError: If it starts from a home directory there is not.
    """
    from hmz.tui._internal.model.epics import BUNDLE

    asked = Path(to).expanduser().absolute()
    # A trailing separator as well as a directory that is already there: `out/` where `out/`
    # has not been made yet is a directory somebody means to fill, and answering it with an
    # extensionless file called `out` would have the next export write over the last.
    if os.path.isdir(asked) or to.endswith(("/", os.sep)):  # noqa: PTH112 -- `Path` raises on 3.13
        return asked / BUNDLE.format(epic=name)
    return asked


def imported(daemon: str, source: str) -> dict[str, Any]:
    """Sends one `.hmzepic` of this machine to a daemon, and reads it in there as an epic.

    Named by its path to this machine's daemon, which reads it where it is; sent to another's a
    chunk at a time through a write handle (`files.create`, `files.write`), which `runs.import`
    takes.

    Args:
      daemon: The daemon, by name.
      source: The file, as it was written or dropped.

    Returns:
      What `runs.import` answered: the epic's `name`, its `workspace`, whether it is
      `resumable` there and `why` not.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not read in, saying why --
        `<name> is already here, at <where>.` for an epic the daemon has already.
    """
    import base64

    path = Path(source).expanduser()
    if daemon == LOCAL_DAEMON:
        return dict(
            _rpc(
                daemon,
                "runs.import",
                {"path": str(path.absolute())},
                writes=True,
                seconds=_READING,
            )
        )
    with path.open("rb") as file, _session(daemon) as client:
        size = os.fstat(file.fileno()).st_size
        handle = client.call(
            "files.create", {"name": path.name, "size": size}, seconds=_ASKING
        )["handle"]
        try:
            sent = 0
            # Never past the size declared: a file still being written is sent as it was.
            while sent < size and (chunk := file.read(min(_CHUNK, size - sent))):
                sent = int(
                    client.call(
                        "files.write",
                        {
                            "handle": handle,
                            "offset": sent,
                            "data": base64.b64encode(chunk).decode("ascii"),
                        },
                        seconds=_ASKING,
                    )["size"]
                )
        except BaseException:
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                client.call("files.close", {"handle": handle}, seconds=_ASKING)
            raise
        # Taken by the import once it is answered, however it is answered.
        return dict(
            client.call(
                "runs.import",
                {"handle": handle},
                idem=_idem(writes=True),
                seconds=_READING,
            )
        )


def runs_of(daemon: str, workspace: str = "") -> list[dict[str, Any]]:
    """Every epic a daemon holds, as `runs.list` rows, newest first, a page at a time.

    Args:
      daemon: The daemon, by name.
      workspace: Only the epics of this workspace there, by its whole path, or "" for every
        workspace's.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    ran: list[dict[str, Any]] = []
    while True:
        said = _rpc(
            daemon,
            "runs.list",
            {
                "offset": len(ran),
                "limit": 200,
                **({"workspace": workspace} if workspace else {}),
            },
        )
        page = cast("list[dict[str, Any]]", said.get("runs") or [])
        ran += page
        if not page or len(ran) >= int(said.get("total") or 0):
            return ran


def ran_of(said: Mapping[str, Any]) -> Ran:
    """One epic as a daemon says it -- a `runs.list` row, or `runs.get` whole -- as a run.

    A row says where an epic is written, which sessions it opened and which flows it called
    no more than a list needs: the run it makes is at a directory named as the epic, opened
    no session and called nothing, which is what `runs.get` fills in. How it went is said as
    the daemon says it, `running` and `unfinished` among the words.

    Args:
      said: The epic, as the daemon answered it.

    Returns:
      The run.
    """
    from hmz.tui._internal.model.epics import FLOW, Called, Drove, Session
    from hmz.tui._internal.model.epics import Ran as Run

    def text(one: Mapping[str, Any], key: str) -> str:
        return str(one.get(key) or "")

    def drove(one: Mapping[str, Any]) -> Drove:
        return Drove(
            agent=text(one, "role"),
            backend=text(one, "backend"),
            model=text(one, "model"),
            effort=text(one, "effort"),
            provider=text(one, "provider"),
            name=text(one, "name"),
        )

    def opened(one: Mapping[str, Any]) -> Session:
        return Session(
            agent=text(one, "agent"),
            backend=text(one, "backend"),
            provider=text(one, "provider"),
            ident=text(one, "ident"),
            name=text(one, "name"),
            at=text(one, "at"),
            flow=text(one, "flow"),
            parent=text(one, "parent"),
            harness=text(one, "harness"),
        )

    def called(one: Mapping[str, Any]) -> Called:
        return Called(
            flow=text(one, "flow"),
            task=text(one, "task"),
            record="",
            began=text(one, "began"),
            ended=text(one, "ended"),
            how=text(one, "how"),
            calls=tuple(called(each) for each in one.get("calls") or ()),
        )

    sessions: object = said.get("sessions")
    spent: object = said.get("spent")
    budget: object = said.get("budget")
    return Run(
        at=Path(text(said, "at") or text(said, "name")),
        flow=text(said, "flow"),
        task=text(said, "task"),
        workspace=text(said, "workspace"),
        began=text(said, "began"),
        ended=text(said, "ended"),
        how=text(said, "how"),
        agents=tuple(drove(one) for one in said.get("agents") or ()),
        sessions=tuple(opened(one) for one in cast("list[Mapping[str, Any]]", sessions))
        if isinstance(sessions, list)
        else (),
        called=tuple(called(one) for one in said.get("calls") or ()),
        resumable=bool(said.get("resumable")),
        ref=text(said, "ref"),
        envs=tuple(str(one) for one in said.get("envs") or ()),
        used=tuple(str(one) for one in said.get("used") or ()),
        params=dict(said.get("params") or {}),
        budget=dict(cast("Mapping[str, Any]", budget))
        if isinstance(budget, Mapping)
        else None,
        picked_up=text(said, "picked_up"),
        profile_flow=bool(said.get("profile_flow")),
        profile_environment=bool(said.get("profile_environment")),
        spent=dict(cast("Mapping[str, Any]", spent))
        if isinstance(spent, Mapping)
        else None,
        backup=tuple(str(one) for one in said.get("backup") or ()),
        backed=dict(said.get("backed") or {}),
        kind=text(said, "kind") or FLOW,
    )
