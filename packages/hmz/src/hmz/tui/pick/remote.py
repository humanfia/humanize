"""The epics of a daemon on another machine (:class:`RemoteEpics`), and which daemon `/epics` lists.

Turned to from `/epics`, which lists this machine's until another daemon is picked
(:class:`Daemoned`); a new epic is started there on a form of its own (:class:`Starting`).
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui.words import t

from .calls import LOCAL_DAEMON, _registered, _rpc, remotes, to_the_end
from .daemons import _stands
from .form import Form, Question
from .marks import _DOT, _worded, bad
from .runs import (
    _CHAT,
    _COPY_NAME,
    _COPY_PATH,
    _COPY_TASK,
    _EXPORTS,
    _UPLOADS,
    Doing,
    Exporting,
    _asked_for,
    _homed,
    _named,
    _when,
    exported,
    runs_of,
)
from .sheet import _ACT_AGAIN, _ACT_DAEMON, Action, Key, Picks, Sheet

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any, ClassVar

    from textual.app import App

__all__ = ["_switching"]


class Daemoned(Picks):
    """Which daemon's epics `/epics` lists: this machine's, or another reached by its routes."""

    asked = t("Daemon")
    about = t(
        "Whose epics to list: this machine's, or another's reached by its routes."
    )
    SEARCHES: ClassVar = False

    def rows(self) -> list[tuple[str, str, str]]:
        """Local, then every daemon written down, each with how it stands."""
        reach = remotes()
        return [
            (LOCAL_DAEMON, t("Local"), t("this machine")),
            *(
                (
                    one["name"],
                    one["name"],
                    _DOT.join(
                        [", ".join(one["routes"]), _stands(reach.state(one["name"]))]
                    ),
                )
                for one in _registered().all()
            ),
        ]

    def nothing(self) -> str:
        """Where more are added, where there are none."""
        return (
            ""
            if len(self.rows()) > 1
            else t("there is no other daemon: add one on the Daemons page of /settings")
        )


def _switching(sheet: Sheet[Doing], current: str, told: list[str]) -> Action:
    """The button a list of epics is turned to another daemon's from.

    Args:
      sheet: The list.
      current: The daemon it lists the epics of.
      told: What it has gathered for the transcript, which goes with it.
    """

    async def switches() -> None:
        if sheet.opening():
            return
        showing = cast(
            "App[None]",
            sheet.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            picked = await showing.push_screen_wait(Daemoned(current))
        finally:
            sheet.opened()
        if picked is not None and picked != current:
            sheet.dismiss(Doing(said=tuple(told), daemon=picked))

    return Action(
        _ACT_DAEMON,
        t("Daemon…"),
        t("lists the epics of another daemon"),
        lambda: sheet.run_worker(switches()),
    )


#: Following an epic on another daemon, which the interface does once a sheet answers so.
FOLLOWS = "follow"

#: Starting an epic on another daemon.
_ACT_STARTS = "start"

#: The rows a new epic on another daemon is asked on: where it runs there, which flow, what it
#: is to do, and what its agents run.
_THERE, _RUNS, _TASK, _GIVEN = "workspace", "flow", "task", "agents"


class Starting(Form[tuple[str, str, str, dict[str, str]]]):
    """A new epic on another daemon: the directory there it runs in, its flow, task and agents.

    Set up there as that directory last ran the flow, as its web page starts one, but for the
    agents said here as `-a` spells them.
    """

    def __init__(self, daemon: str, workspace: str) -> None:
        """Initializes the form on the directory that daemon last ran an epic in.

        With no flow guessed: a chat, which this form once opened on, is no flow, and a flow guessed
        for somebody is an epic of the wrong flow started
        there.

        Args:
          daemon: The daemon, by name.
          workspace: Where it runs unless another directory there is said.
        """
        super().__init__()
        self._daemon = daemon
        self._typed_in = {_THERE: workspace, _RUNS: "", _TASK: "", _GIVEN: ""}
        # A guess, which the first letter typed into it replaces.
        self._fresh |= {_THERE}

    def asked(self) -> list[Question]:
        """Where, which flow, what to do, and what runs it."""
        typed = self._typed_in
        return [
            Question(
                _THERE,
                t("Workspace"),
                t("Directory on {name}", name=self._daemon),
                needed=not typed[_THERE].strip(),
            ),
            Question(
                _RUNS,
                t("Flow"),
                t("the flow, as -f names it"),
                needed=not typed[_RUNS].strip(),
            ),
            Question(
                _TASK,
                t("Task"),
                t("Describe the task"),
                needed=not typed[_TASK].strip(),
            ),
            Question(
                _GIVEN,
                t("Agents"),
                t(
                    "the agents, as role=cli/model:effort, …; blank "
                    "for what that folder last ran"
                ),
            ),
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("starts the epic on the daemon {daemon}", daemon=self._daemon)

    def _ask(self) -> None:
        """Says what this is."""
        self.query_one("#asked", Label).update(t("New epic"))
        self.query_one("#about", Label).update(
            t(
                "An epic on the daemon {daemon}, set up as that "
                "folder last ran the flow, and followed here once "
                "it starts.",
                daemon=escape(self._daemon),
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with where, which flow, what and what runs it, once each is said."""
        typed = {key: value.strip() for key, value in self._typed_in.items()}
        missing = [key for key in (_THERE, _RUNS, _TASK) if not typed[key]]
        given = [one.strip() for one in typed[_GIVEN].split(",") if one.strip()]
        self._wrong = ""
        if missing:
            self._wrong = t(
                "{what} still has to be filled in.",
                what={_THERE: t("Workspace"), _RUNS: t("Flow"), _TASK: t("Task")}[
                    missing[0]
                ],
            )
        elif wrong := next((one for one in given if "=" not in one), ""):
            self._wrong = t("{said} is not written role=agent.", said=repr(wrong))
        if self._wrong:
            self._fill()
            return
        roles = dict(one.split("=", 1) for one in given)
        self.dismiss((typed[_THERE], typed[_RUNS], typed[_TASK], roles))


def _set_up(
    daemon: str, workspace: str, flow: str, task: str, given: Mapping[str, str]
) -> dict[str, Any]:
    """What an epic on another daemon is started with, as that directory last ran the flow.

    Args:
      daemon: The daemon, by name.
      workspace: The directory there.
      flow: The flow.
      task: What it is to do.
      given: What some of its agent roles run, by role, over what that directory last ran.

    Returns:
      What `epic.start` takes, but its `sub`.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the flow cannot be set up there, or
        a role runs nothing, saying why.
    """
    # Starting it is the press that loads it: what its roles are is read from its code.
    set_up = _rpc(
        daemon, "flows.get", {"workspace": workspace, "flow": flow, "load": True}
    )
    kept: dict[str, Any] = dict(set_up.get("remembered") or {})
    agents = {**dict(kept.get("agents") or {}), **given}
    for role in cast("list[dict[str, Any]]", set_up.get("agents") or []):
        if (
            role.get("required")
            and not role.get("auto")
            and not agents.get(role["name"])
        ):
            raise ValueError(
                t(
                    "The role {role} runs nothing there yet; say it as "
                    "{role}=<cli>/<model>:<effort>.",
                    role=role["name"],
                )
            )
    return {
        "flow": flow,
        "task": task,
        "agents": agents,
        "envs": kept.get("envs") or {},
        "params": kept.get("params"),
        "budget": kept.get("budget") or None,
        "profile_flow": bool(kept.get("profile_flow")),
        "profile_environment": bool(kept.get("profile_environment")),
        "backup": kept.get("backup"),
        "resume": False,
    }


class RemoteEpics(Sheet[Doing]):
    """Every epic of a daemon on another machine, newest first, and what to do with one.

    Read over the session that daemon is reached by, off the event loop. An epic a host there
    holds is followed as an epic of this machine is, by the interface itself, which this
    answers with; the rest is its archive brought here, backing it up there, and copying what
    it is.

    And the chats a host there holds, each a row named `chat` and never an epic: a chat is
    listed by `chat.list` and not among a daemon's epics, and one
    going there is followed from here, which is all there is to do with it.
    """

    BINDINGS: ClassVar = [Binding("n", "starts", "new epic", show=False)]

    def __init__(self, daemon: str) -> None:
        """Reads the epics of one daemon.

        Args:
          daemon: The daemon, by name.
        """
        super().__init__()
        self._daemon = daemon
        self._ran: list[dict[str, Any]] = []
        self._reading = True
        self._was = ""
        self._said = ""
        self._told: list[str] = []

    def _ask(self) -> None:
        """Says whose these are, and reads them."""
        self.query_one("#asked", Label).update(
            t("Epics on {daemon}", daemon=escape(self._daemon))
        )
        self._fill()
        self._rereads()

    def crumb(self) -> str:
        """What the sheet an epic is gone into on was opened from: the command."""
        return "/epics"

    @work(group="epics", exclusive=True)
    async def _rereads(self) -> None:
        """Reads the list off the daemon, off the event loop."""
        import asyncio

        self._reading = True
        self._fill()
        try:
            self._ran = await asyncio.to_thread(self._read)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._ran = []
        self._reading = False
        # Gone while it read -- an epic started from it closes it -- it has nothing to show.
        if not self._up():
            return
        self._fill()
        self._settles_focus()

    def _read(self) -> list[dict[str, Any]]:
        """Every epic the daemon holds, a page at a time, and its chats going: newest first."""
        ran = runs_of(self._daemon)
        going = cast(
            "list[dict[str, Any]]",
            _rpc(self._daemon, "chat.list", {"limit": 200}).get("chats") or [],
        )
        ran += [
            {
                "name": one.get("id"),
                "kind": _CHAT,
                "began": one.get("began"),
                "task": one.get("title"),
                "workspace": one.get("workspace"),
                "how": one.get("state"),
                "held": True,
                "slot": one.get("slot"),
            }
            for one in going
            if one.get("slot")
        ]
        return sorted(ran, key=lambda one: str(one.get("began") or ""), reverse=True)

    def actions(self) -> list[Action]:
        """Searching them, starting one there, reading them again, and turning to another daemon."""
        return [
            self._searches(),
            Action(
                _ACT_STARTS,
                t("New epic…"),
                t(
                    "starts an epic on the daemon {daemon} and follows it",
                    daemon=self._daemon,
                ),
                self.action_starts,
            ),
            Action(_ACT_AGAIN, t("Refresh"), t("reads the epics again"), self._rereads),
            _switching(self, self._daemon, self._told),
        ]

    @work
    async def action_starts(self) -> None:
        """Asks what to start there, sets it up as that directory last ran it, and follows it."""
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        self._said = t("Connecting {name}…", name=escape(self._daemon))
        self._fill()
        try:
            here = await asyncio.to_thread(_rpc, self._daemon, "workspaces.list")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.opened()
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._said = ""
        self._fill()
        places = cast("list[dict[str, Any]]", here.get("workspaces") or [])
        try:
            chosen = await showing.push_screen_wait(
                Starting(
                    self._daemon,
                    str(here.get("here") or (places[0]["path"] if places else "")),
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        workspace, flow, task, given = chosen
        self._said = t(
            "setting {flow} up on {daemon}…",
            flow=escape(flow),
            daemon=escape(self._daemon),
        )
        self._fill()
        try:
            start = await asyncio.to_thread(
                _set_up, self._daemon, workspace, flow, task, given
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self.dismiss(
            Doing(
                doing=FOLLOWS,
                said=tuple(self._told),
                daemon=self._daemon,
                there=workspace,
                start=start,
            )
        )

    def enters(self, row: str) -> bool:
        """Every row is an epic, which the arrow right opens the menu of."""
        return bool(row)

    def _under(self) -> dict[str, Any] | None:
        """The epic the cursor is on, or None where the list has nothing in it."""
        return next((one for one in self._ran if one.get("name") == self._was), None)

    def _fill(self) -> None:
        """Puts the epics up, the first a search found or the one the cursor was on.

        Nothing where the sheet was closed while that daemon was asked something: what it
        answered has nothing left to be put up on.
        """
        if not self._up():
            return
        self.query_one("#about", Label).update(
            t(
                "Every epic the daemon {daemon} holds and every "
                "chat going there, newest first: its folder, task, "
                "status and session count.",
                daemon=escape(self._daemon),
            )
        )
        listing = self.query_one("#choices", OptionList)
        at = listing.highlighted
        if at is not None and 0 <= at < listing.option_count:
            self._was = str(listing.get_option_at_index(at).id or "").removeprefix("=")
        shown = [
            one
            for one in self._ran
            if self.fits(
                _named(one),
                str(one.get("task", "")),
                str(one.get("name", "")),
                str(one.get("workspace", "")),
            )
        ]
        names = [str(one.get("name", "")) for one in shown]
        sought = self._sought(names)
        if sought is not None:
            self._was = sought
        if self._was not in names:
            self._was = names[0] if names else ""
        listing.set_options(
            [
                Option(
                    self._row(
                        seen,
                        f"{_when(str(one.get('began', '')))}{_DOT}{_named(one)}",
                        _DOT.join(
                            [
                                # Made for it alone, and nobody's folder.
                                t("No folder")
                                if one.get("folderless")
                                else _homed(str(one.get("workspace") or "")),
                                _asked_for(str(one.get("task") or ""))
                                or t("(no task)"),
                                # A chat is one conversation, and says no count of them.
                                *(
                                    [t("{n} sessions", n=int(one.get("sessions") or 0))]
                                    if "sessions" in one
                                    else []
                                ),
                                _worded(str(one.get("how") or "")),
                            ]
                        ),
                        here=one.get("name") == self._was,
                        inforce=False,
                    ),
                    id=f"={one.get('name', '')}",
                )
                for seen, one in enumerate(shown)
            ]
        )
        listing.highlighted = names.index(self._was) if self._was in names else None
        self._drawn = listing.highlighted
        said = self._said or (
            t("Connecting {name}…", name=escape(self._daemon))
            if self._reading
            else ""
            if self._ran
            else t("No epics yet.")
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Menu")), Key("esc", t("Close")))

    def menu(self) -> tuple[str, list[Action]] | None:
        """What can be done from here with the epic under the cursor, or the chat."""
        one = self._under()
        if one is None:
            return None
        name = str(one.get("name", ""))
        if "sessions" not in one:
            # A chat going there, which is no epic to export or back up: followed, and named.
            return (
                name,
                [
                    Action(
                        FOLLOWS,
                        t("Follow"),
                        t("reads the chat as it goes, and says the next line"),
                        lambda: self._follows(one),
                    ),
                    Action(
                        _COPY_NAME,
                        t("Copy ID"),
                        name,
                        lambda: self._copies(name, t("ID copied")),
                    ),
                ],
            )
        return (
            name,
            [
                *(
                    [
                        Action(
                            FOLLOWS,
                            t("Follow"),
                            t("reads the epic as it goes, and steers it"),
                            lambda: self._follows(one),
                        )
                    ]
                    if one.get("held")
                    else []
                ),
                Action(
                    _EXPORTS,
                    t("Export"),
                    t("writes the whole epic as one archive, brought here"),
                    lambda: self.run_worker(self._exports(name)),
                    lambda: one.get("how") != "running",
                ),
                Action(
                    _UPLOADS,
                    t("Upload"),
                    t("backs the epic up there, to its targets or to the default ones"),
                    lambda: self.run_worker(self._uploads(name)),
                ),
                Action(
                    _COPY_NAME,
                    t("Copy name"),
                    name,
                    lambda: self._copies(name, t("Name copied")),
                ),
                Action(
                    _COPY_TASK,
                    t("Copy task"),
                    t("copies what the epic was asked to do"),
                    lambda: self.run_worker(self._copies_task(name)),
                ),
                Action(
                    _COPY_PATH,
                    t("Copy workspace"),
                    t("copies where the epic ran, there"),
                    lambda: self._copies(
                        str(one.get("workspace", "")),
                        t("Workspace copied"),
                    ),
                ),
            ],
        )

    def _follows(self, one: Mapping[str, Any]) -> None:
        """Answers with the epic to follow, which the interface attaches to there."""
        self.dismiss(
            Doing(
                doing=FOLLOWS,
                said=tuple(self._told),
                daemon=self._daemon,
                there=str(one.get("workspace") or ""),
                slot=str(one.get("slot") or ""),
            )
        )

    @on(OptionList.OptionSelected)
    def _took(self, _event: OptionList.OptionSelected) -> None:
        """Opens the menu of the epic chosen, which is all there is to do with one here."""
        self.action_menu()

    def _copies(self, what: str, named: str) -> None:
        """Copies something of an epic, and says so under the list."""
        self.copies(what)
        self._said = named
        self._fill()

    async def _copies_task(self, name: str) -> None:
        """Copies the whole of what one epic was asked, which its row has only the start of."""
        import asyncio

        self._said = t("fetching the task…")
        self._fill()
        try:
            said = await asyncio.to_thread(
                _rpc, self._daemon, "runs.get", {"name": name}
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._copies(str(said.get("task") or ""), t("Task copied"))

    def leaving(self) -> None:
        """Leaves, saying in the transcript whatever was gathered while this was open."""
        self.dismiss(Doing(said=tuple(self._told)) if self._told else None)

    async def _exports(self, name: str) -> None:
        """Asks where one epic's archive goes, and brings it there off the event loop.

        Args:
          name: The epic.
        """
        from hmz.tui.model.figures import sized

        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        to = await showing.push_screen_wait(Exporting(name))
        if to is None:
            return
        self._said = t("Exporting…")
        self._fill()
        try:
            at, size = await to_the_end(exported, self._daemon, name, to)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._said = f"{escape(str(at))}{_DOT}{sized(size)}"
            self._told.append(f"[dim]{self._said}[/dim]")
        self._fill()

    async def _uploads(self, name: str) -> None:
        """Backs one epic up there, behind everything else, and says where it went.

        Args:
          name: The epic.
        """
        import asyncio

        self._said = t("Uploading…")
        self._fill()
        try:
            said = await asyncio.to_thread(
                partial(_rpc, writes=True),
                self._daemon,
                "runs.backup",
                {"name": name},
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            queued = cast("list[object]", said.get("queued") or [])
            self._said = escape(
                t("Uploading to {targets}", targets=", ".join(map(str, queued)))
            )
            self._told.append(f"[dim]{self._said}[/dim]")
        self._fill()
