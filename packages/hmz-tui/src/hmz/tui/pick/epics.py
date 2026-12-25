"""`/epics`: every run of a flow here or on this machine, and what there is to do with one."""

from __future__ import annotations

import contextlib
import re
import threading
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui._internal.words import t
from hmz.tui.dropdown import Value

from .calls import _ASKING, _UNREACHED, LOCAL_DAEMON, _machine_wide, _rpc, _session
from .marks import _DOT, _DROPS, Drop, _chip, _worded, bad, iffy
from .remote import _switching
from .runs import (
    _COPY_NAME,
    _COPY_PATH,
    _COPY_TASK,
    _EXPORTS,
    _UPLOADS,
    RESUMES,
    Doing,
    Exporting,
    ImportingEpic,
    _asked_for,
    _backed,
    _figures,
    _homed,
    _how,
    _named,
    _ran_in,
    _when,
    chatting,
    exported,
    imported,
    ran_of,
    runs_of,
)
from .sheet import (
    _ACT_IMPORTS,
    _ACT_NEWER,
    _ACT_OLDER,
    _ACT_SCOPE,
    Action,
    Key,
    Picks,
    Sheet,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any, ClassVar

    from textual.app import App

    from hmz.tui._internal.model.epics import Ran

__all__ = ["Does", "Epics"]


#: And reading it as a timeline, which is a screen of its own (:mod:`hmz.tui.exomyth`).
_EXOMYTH = "exomyth"


#: And reading it as its graph, its called flows and its sessions (:mod:`hmz.tui.epic`).
_GRAPH = "graph"


class Does(Picks):
    """One run that has already happened, gone into: what it was, and what there is to do.

    Which is a second sheet rather than more keys on the first: a list of runs is a list
    somebody is reading, and what there is to do with one of them depends on the one under
    the cursor -- a flow that says it can be picked up is picked up, and one that says
    nothing is a run to read rather than a run to continue.

    Going into a run is how its directory is reached, so that is said here rather than
    fetched: where a run is written down was a row of its own that printed a path, which is
    an errand to send somebody on for something the sheet was already about.
    """

    #: A few rows, read rather than narrowed.
    SEARCHES: ClassVar = False

    def __init__(
        self, ran: Ran, *, resumable: bool, foreign: str = "", uploads: bool = False
    ) -> None:
        """Goes into one run.

        Args:
          ran: The run, as it was written down.
          resumable: Whether its flow says now that it can be picked up, which is asked of
            the flow rather than of the run: a flow may have been rewritten since.
          foreign: Why a run imported from another machine cannot be picked up on this
            one, or "" for none.
          uploads: Whether there is a backup target to back it up to.
        """
        super().__init__()
        self._ran = ran
        # Never what an earlier hmz kept of a chat, which is read and no more: a chat is
        # carried on as a chat, by `/resume` in one, and this is none.
        self._resumable = resumable and not foreign and not chatting(ran)
        self._foreign = foreign
        self._uploads = uploads
        self.asked = f"{_when(ran.began)}{_DOT}{_named(ran)}"
        #: Where it is written first, on a line of its own: it is the long part and the part
        #: somebody copies, and a path wrapped into the middle of a sentence is one that has
        #: to be picked back out of it.
        self.about = (
            f"{escape(str(ran.at))}\n"
            + _DOT.join(
                [
                    _how(ran),
                    t("{n} agents", n=len(ran.agents)),
                    t("{n} sessions", n=len(ran.sessions)),
                ]
            )
            + "".join(
                "\n" + escape(_backed(name, said)) for name, said in ran.backed.items()
            )
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Carrying on where it stopped, where this flow can, sending it, and reading it.

        No row for gathering a trace: an export carries every trace the epic has, and
        Exomyth lays the epic out afresh from the logs it kept.
        """
        held: list[tuple[str, str, str]] = []
        if self._resumable:
            held.append(
                (
                    RESUMES,
                    t("Resume epic"),
                    t("starts the flow again from this epic"),
                )
            )
        held.append(
            (_GRAPH, t("Graph"), t("its agents, called flows and sessions, read back"))
        )
        held.append(
            (
                _EXPORTS,
                t("Export"),
                t("writes the whole epic as one archive, with its trace"),
            )
        )
        # Not for a chat, which is one conversation rather than a flow of them to lay out.
        if not chatting(self._ran):
            held.append(
                (_EXOMYTH, t("Exomyth"), t("the epic as a timeline of its sessions"))
            )
        if self._uploads:
            held.append(
                (
                    _UPLOADS,
                    t("Upload"),
                    t("backs the epic up to its targets, or to the default ones"),
                )
            )
        held.extend(
            [
                (_COPY_NAME, t("Copy name"), t("copies what the epic is called")),
                (_COPY_TASK, t("Copy task"), t("copies what the epic was asked to do")),
                (
                    _COPY_PATH,
                    t("Copy path"),
                    t("copies where the epic is written down"),
                ),
            ]
        )
        return held

    def nothing(self) -> str:
        """Why carrying on is not one of the things there are to do, where it is not."""
        if self._resumable:
            return ""
        if chatting(self._ran):
            # What an earlier hmz kept of a chat, which is read and no more.
            return t(
                "this epic is of a chat an earlier hmz had, and cannot be carried on"
            )
        if self._foreign:
            return t(
                "this epic cannot be resumed here: {why}", why=escape(self._foreign)
            )
        return t(
            "the flow {flow} is not resumable, so this epic cannot be resumed",
            flow=escape(self._ran.flow),
        )


#: What each copy row of an epic copies, and what the line under the list calls it.
_COPIED: dict[str, Callable[[Ran], tuple[str, str]]] = {
    _COPY_NAME: lambda ran: (ran.name, t("Name copied")),
    _COPY_TASK: lambda ran: (ran.task, t("Task copied")),
    _COPY_PATH: lambda ran: (str(ran.at), t("Path copied")),
}

#: What `/epics` is found by, each a row above its list whose values drop under it: how an
#: epic went, its flow, and -- of a list of more than one directory -- its directory. Words
#: without the `=` an epic's row carries, so that no epic is taken for one.
_BY_HOW, _BY_FLOW, _BY_WORKSPACE = "status", "flow", "workspace"

#: What each is called on its row.
_BY_SAID = {
    _BY_HOW: t("State"),
    _BY_FLOW: t("Flow"),
    _BY_WORKSPACE: t("Folder"),
}

#: How many epics one page of `/epics` holds, as a page of the web's list does.
_PAGE = 50


class Epics(Sheet[Doing]):
    """Every run of a flow here or on this machine, newest first, and what to do with one.

    A run is written down as it happens -- which flow, on what, by which agents, and which
    sessions each of them opened -- and until now nothing showed them. What they are for is
    two things: reading one back afterwards, which is what the sessions kept in it are, and
    carrying one on, which is what a flow that says it can be picked up is for.

    Read rather than chosen from, so enter goes into the run under the cursor rather than
    doing anything to it: what there is to do is what that run is, and the sheet it opens is
    where the run says where it is written down.

    Of this directory, or of every directory on this machine with `ctrl+t`: a run is looked for
    by where it ran as often as by when, and somebody who has forgotten which checkout it was
    in is somebody this directory's alone would tell nothing. Which of the two was last asked
    for is remembered, as how somebody likes to look back rather than as anything about here.

    Found as the web's list is found -- by how each went, its flow and its directory, rows
    above the list whose values drop under them, and by its task with `/` -- and read a page
    at a time, the buttons under it turning to a newer page or an older one.
    """

    BINDINGS: ClassVar = [
        Binding("ctrl+t", "scope", "scope", show=False, priority=True),
        Binding("i", "imports", "import", show=False),
    ]

    def __init__(
        self,
        workspace: Path | None = None,
        *,
        running: Callable[[], bool] | None = None,
        unseen: set[str] | None = None,
        at: str = "",
        elsewhere: bool = False,
    ) -> None:
        """Reads every run of this directory, or of this machine where that was last asked for.

        Args:
          workspace: Which directory's, defaulting to this one.
          running: Whether a flow is going, asked rather than answered once -- a list is
            read while a run goes and outlives it, and one that had taken the answer down
            as it opened would refuse to pick a run up in the name of a flow that has since
            finished. None for nothing to ask, which is nothing running.
          unseen: The epics told of and not opened since, by name: each dotted, and taken
            out of it as it is opened.
          at: An epic to go straight into as the sheet opens, by name, or "" for none: what
            opening one from a list elsewhere in the interface does.
          elsewhere: Whether that epic ran in another directory, which lists this machine's.
        """
        super().__init__()
        #: The daemon whose epics these are: this machine's, read as another's is.
        self._daemon = LOCAL_DAEMON
        #: Whether the list is of every epic on this machine rather than of this directory's:
        #: so for an epic gone straight into that ran elsewhere, and otherwise as the daemon
        #: remembers it was last asked for, once that is read.
        self._every = bool(at) and elsewhere
        #: Whether what the daemon remembers of that has been read yet: off the event loop,
        #: with the list.
        self._scoped = False
        #: What the daemon is told the scope is under, one telling at a time.
        self._scoping = threading.Lock()
        #: The epic gone straight into as the sheet opens, by name, or "" for none.
        self._straight = at
        #: This directory, whole, as the daemon says the workspace of each epic: which tells
        #: one run here from one run elsewhere.
        self._here = str(Path(workspace or Path.cwd()).expanduser().resolve())
        #: Newest first: what somebody opening this came to look at is the run that has just
        #: happened, and a list of a hundred is one nobody scrolls to the end of. Read off the
        #: event loop once the sheet is up, from the daemon.
        self._ran: list[Ran] = []
        #: How many sessions each epic opened, by name, which a row of the list says.
        self._counts: dict[str, int] = {}
        #: Whether each epic of this directory that might be picked up wrote down anything
        #: to pick up from, by name, as the daemon says it of the epic whole.
        self._picks: dict[str, bool] = {}
        #: Whether the list is still being read, which an empty one says rather than that
        #: nothing has been run.
        self._reading = True
        self._underway = running or (lambda: False)
        #: Which run the cursor is on, by the directory it is written in: rows are narrowed
        #: by a search, so a row number is not a run.
        self._was = ""
        #: What is worth saying under the list.
        self._said = ""
        #: Whether each flow says now that it can be picked up, by flow: reading one means
        #: running its file, so it is asked once and only for the flows asked about.
        self._resumes: dict[str, bool] = {}
        #: The flows on offer here, as `flows.list` says them, once asked: only those are
        #: asked whether they resume, and a run of any other goes by what it recorded.
        self._offered: set[str] | None = None
        #: Whether each epic of this directory that might be picked up has a flow that says
        #: so now, by name.
        self._resumable: dict[str, bool] = {}
        #: What is worth saying in the transcript once this sheet is done with.
        self._told: list[str] = []
        self._unseen = unseen if unseen is not None else set[str]()
        #: What the list is found by, by the row it is picked on; missing or "" for any.
        self._by: dict[str, str] = {}
        #: Which of those rows the cursor is on, or "" where it is on an epic.
        self._on = ""
        #: Where the page shown starts, or None for the page the cursor's epic is on.
        self._from: int | None = 0
        #: How many epics the search and the rows above the list leave, every page of them.
        self._total = 0

    def _ask(self) -> None:
        """Says what these are, and puts them up."""
        self.query_one("#asked", Label).update(t("Epics"))
        self._fill()
        if self._straight:
            self._goes_straight()
        elif self._reading:
            self._rereads()

    @work
    async def _goes_straight(self) -> None:
        """Goes into the epic the sheet was opened for, and leaves with it.

        What is done there is done as it is from the list. Walked out of with nothing said,
        the sheet goes too: the list under it was never walked to, so esc is one step back
        to where the epic was picked. Where something was said -- a copy, an export, a
        refusal -- the list stays up to say it.
        """
        from textual.worker import WorkerCancelled

        named, self._straight = self._straight, ""
        self._was, self._on, self._from = named, "", None
        with contextlib.suppress(WorkerCancelled):
            await self._rereads().wait()
            ran = next((one for one in self._ran if one.name == named), None)
            if ran is None:
                self._settles_focus()
                return
            await self._doing(ran).wait()
            if self._up() and not self._said:
                self.dismiss(Doing(None, "", tuple(self._told)))

    def _read(self, *, every: bool) -> tuple[list[Ran], dict[str, int]]:
        """The epics of this directory or of this whole machine, newest first, as its daemon says.

        Args:
          every: Whether of this whole machine.

        Returns:
          Every one `runs.list` answers -- which leaves out an Ai-chan conversation's, listed
          among her conversations and not here -- and how many
          sessions each opened, by name.
        """
        rows = runs_of(self._daemon, "" if every else self._here)
        counts = {
            str(one.get("name") or ""): int(one.get("sessions") or 0) for one in rows
        }
        ran = [ran_of(one) for one in rows]
        # Whether each that could be picked up wrote down anything to pick up from, which a
        # row does not say: asked of the daemon for this directory's alone, on one session.
        could = [one.name for one in ran if self._ours(one) and self._might(one)]
        if could:
            with _session(self._daemon) as client:
                self._resumable |= {
                    one.name: self._picks_up(one, client)
                    for one in ran
                    if one.name in could
                }
                self._picks |= {
                    name: bool(
                        client.call("runs.get", {"name": name}, seconds=_ASKING).get(
                            "picks_up"
                        )
                    )
                    for name in could
                }
        return ran, counts

    @work(group="epics", exclusive=True)
    async def _rereads(self) -> None:
        """Reads the list again for the scope it is now, off the event loop."""
        import asyncio

        was, start = self._was, self._from
        self._ran = []
        self._reading = True
        self._fill()
        if not self._scoped:
            remembered = await asyncio.to_thread(self._remembered)
            self._every, self._scoped = self._every or remembered, True
        every = self._every
        try:
            ran, counts = await asyncio.to_thread(self._read, every=every)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            ran, counts = [], {}
            self._said = bad(escape(str(why)))
        # Gone while it read: closed, or an epic opened from it, it has nothing to show.
        if every == self._every and self._up():
            self._ran, self._counts = ran, counts
            self._reading = False
            self._was, self._from = was, start
            self._fill()
            # Onto the list once it is read, from the buttons an empty one had the focus on.
            if not isinstance(self.focused, (OptionList, Input)):
                self._settles_focus()

    def action_scope(self) -> None:
        """Turns the list between this directory's epics and this whole machine's."""
        self._every = not self._every
        self._remembers()
        self._said = ""
        self._by.pop(_BY_WORKSPACE, None)
        self._from = 0
        self._rereads()

    def _remembered(self) -> bool:
        """Whether the daemon remembers the list was last asked for of this whole machine.

        False for a daemon that was not reached, as for one never told: the epics somebody
        opens the list for are mostly the ones run here.
        """
        try:
            said = _rpc(self._daemon, "settings.get", _machine_wide(self._daemon))
        except _UNREACHED:
            return False
        return bool(cast("dict[str, Any]", said or {}).get("every_epic"))

    @work(group="scope", thread=True)
    def _remembers(self) -> None:
        """Has the daemon remember which the list was last asked for, off the event loop.

        One write at a time, each of the scope as it is by then: turned twice quickly, the
        last word the daemon has is how the list was left. Nothing is said of a daemon that
        was not reached: the list turned all the same, and all that is lost is how it opens
        next time.
        """
        with self._scoping, contextlib.suppress(*_UNREACHED):
            _rpc(
                self._daemon,
                "settings.set",
                {**_machine_wide(self._daemon), "every_epic": self._every},
                writes=True,
            )

    def _scope(self) -> Action:
        """The button the list is turned between this directory and this machine from."""
        return Action(
            _ACT_SCOPE,
            self._other(),
            t("lists the epics of this folder alone")
            if self._every
            else t("lists the epics of every folder on this machine"),
            self.action_scope,
        )

    def _other(self) -> str:
        """The scope the list turns to, as its button and its key say it."""
        return t("This folder") if self._every else t("This machine")

    def _ours(self, ran: Ran) -> bool:
        """Whether one run was run in this directory."""
        return ran.workspace == self._here

    def _about(self, ran: Ran) -> str:
        """What a row says about one run: what it was asked to do, how it went, and its size.

        How it went only where it went some other way than finishing: a list of runs is
        mostly runs that finished, and a column saying so of nearly all of them is a column
        that says nothing while taking the room the ones that did not need.
        """
        said = _asked_for(ran.task) if ran.task else t("(no task)")
        if self._every:
            said = f"{_ran_in(ran)}{_DOT}{said}"
        sessions = self._counts.get(ran.name, len(ran.sessions))
        held = _DOT.join([said, *_figures(ran), t("{n} sessions", n=sessions)])
        if ran.how != "done":
            held += _DOT + _how(ran)
        # Asked of the flow rather than read off the run, for the reason the menu asks it of
        # the flow: a flow is a directory on disk, and one marked resumable since that run is
        # one whose older runs can be picked up now.
        return held + _DOT + t("resumable") if self._carries_on(ran) else held

    def crumb(self) -> str:
        """What the sheet a run is gone into on was opened from: the command."""
        return "/epics"

    def actions(self) -> list[Action]:
        """Searching the runs, turning them between this directory and this machine, importing.

        And a page newer or older, where what is found is more than a page.
        """
        start = self._from or 0
        return [
            self._searches(),
            self._scope(),
            Action(
                _ACT_IMPORTS,
                t("Import…"),
                t("imports an epic from a .hmzepic file"),
                self.action_imports,
            ),
            _switching(self, LOCAL_DAEMON, self._told),
            *(
                [
                    Action(
                        _ACT_NEWER,
                        t("Newer"),
                        t("the page of newer epics"),
                        partial(self._pages, -1),
                        lambda: start > 0,
                    ),
                    Action(
                        _ACT_OLDER,
                        t("Older"),
                        t("the page of older epics"),
                        partial(self._pages, 1),
                        lambda: start + _PAGE < self._total,
                    ),
                ]
                if self._total > _PAGE
                else []
            ),
        ]

    def menu(self) -> tuple[str, list[Action]] | None:
        """The epic under the cursor, whose sheet is its menu."""
        ran = self._under()
        return None if ran is None else (ran.name, [])

    @work
    async def action_menu(self) -> None:
        """Goes into the epic under the cursor, as enter does: its sheet is what it offers."""
        ran = self._under()
        if ran is not None:
            self._doing(ran)

    def _pages(self, by: int) -> None:
        """Turns the list a page newer or older, the cursor on its first epic.

        Or on the row the list is found by that it was on, which a page does not move.

        Args:
          by: One older, or one newer.
        """
        self._from = max(0, (self._from or 0) + by * _PAGE)
        self._on = ""
        self._fill()

    def enters(self, row: str) -> bool:
        """Every row below the ones it is found by is a run, which the arrow right goes into.

        Args:
          row: The row, by id.

        Returns:
          True for a run.
        """
        return bool(row) and not self.drops(row)

    def _finders(self) -> tuple[str, ...]:
        """The rows the list is found by now: by directory only where it is of more than one."""
        return (
            (_BY_HOW, _BY_FLOW, _BY_WORKSPACE) if self._every else (_BY_HOW, _BY_FLOW)
        )

    def drops(self, row: str) -> bool:
        """The rows the list is found by drop their values under them.

        Args:
          row: The row, by id.

        Returns:
          True for one of them.
        """
        return row in self._finders()

    def dropping(self, row: str) -> Drop:
        """Every value one row the list is found by can take, each with how many epics it finds.

        Args:
          row: The row, by id.

        Returns:
          `all`, and every value of it there is among the epics read -- every way an epic
          can go, where the row is how it went -- the one in force ticked.
        """
        from collections import Counter

        from hmz.tui._internal.model.epics import ENDINGS

        counts = Counter(self._value(one, row) for one in self._ran)
        values = list(ENDINGS) if row == _BY_HOW else sorted(counts)
        return Drop(
            t(_BY_SAID[row]),
            [
                Value("", t("All"), str(len(self._ran))),
                *(Value(one, _worded(one), str(counts[one])) for one in values),
            ],
            self._by.get(row, ""),
        )

    def dropped(self, row: str, picked: str) -> None:
        """Finds the list by the value picked, from its first page.

        Args:
          row: The row, by id.
          picked: The value.
        """
        self._by[row] = picked
        self._from = 0

    def _value(self, ran: Ran, row: str) -> str:
        """What one epic is, as one row the list is found by says it.

        Args:
          ran: The epic.
          row: The row, by id.
        """
        if row == _BY_FLOW:
            # A chat is of no flow, and is found as what it is (`found` reads it so too).
            return "chat" if ran.chat else ran.flow
        if row == _BY_WORKSPACE:
            return _ran_in(ran)
        # How it went as its daemon says it: `running` where a process holds it.
        return ran.how

    def _finds(self, ran: Ran) -> bool:
        """Whether one epic is one the rows above the list and the search leave in it."""
        from hmz.tui._internal.model.epics import found

        how = self._by.get(_BY_HOW, "")
        return (
            found(
                ran,
                self._value(ran, _BY_HOW) if how else "",
                how=how,
                flow=self._by.get(_BY_FLOW, ""),
            )
            and (
                not self._every or self._by.get(_BY_WORKSPACE, "") in ("", _ran_in(ran))
            )
            and self.fits(
                _named(ran), ran.task, ran.name, _ran_in(ran) if self._every else ""
            )
        )

    def _fill(self) -> None:
        """Puts the runs up, the first a search found or the one the cursor was on."""
        self.query_one("#about", Label).update(
            t(
                "Every epic on this machine, newest first: its "
                "folder, task, agents, spend, duration, session "
                "count and status."
            )
            if self._every
            else t(
                "Every epic in this folder, newest first: its "
                "task, agents, spend, duration, session count and "
                "status."
            )
        )
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        shown = [one for one in self._ran if self._finds(one)]
        names = [one.name for one in shown]
        sought = self._sought(names)
        if sought is not None:
            self._was, self._on, self._from = sought, "", None
        if self._from is None:
            self._from = (
                names.index(self._was) // _PAGE * _PAGE if self._was in names else 0
            )
        self._from = min(self._from, max(len(shown) - 1, 0) // _PAGE * _PAGE)
        self._total = len(shown)
        page = shown[self._from : self._from + _PAGE]
        if all(one.name != self._was for one in page):
            self._was = page[0].name if page else ""
        # Nothing to find a list by that has nothing in it.
        finders = self._finders() if self._ran else ()
        if self._on not in finders:
            self._on = ""
        listing.set_options(
            [
                *(
                    Option(
                        self._setting(
                            t(_BY_SAID[row]),
                            _chip(
                                _worded(self._by.get(row, "")) or t("All"),
                                _DROPS,
                                here=row == self._on,
                            ),
                            "",
                            here=row == self._on,
                        ),
                        id=row,
                    )
                    for row in finders
                ),
                *([None] if finders else []),
                *(
                    Option(
                        self._row(
                            seen,
                            f"{_when(one.began)}{_DOT}{_named(one)}",
                            self._about(one),
                            here=not self._on and one.name == self._was,
                            inforce=False,
                            unread=one.name in self._unseen,
                        ),
                        id=f"={one.name}",
                    )
                    for seen, one in enumerate(page)
                ),
            ]
        )
        listing.highlighted = (
            finders.index(self._on)
            if self._on
            else next(
                (
                    len(finders) + at
                    for at, one in enumerate(page)
                    if one.name == self._was
                ),
                None,
            )
        )
        self._drawn = listing.highlighted
        said = self._said or (
            self._nothing()
            if not shown
            else t(
                "{from}–{to} of {total}",  # noqa: RUF001 -- the page's
                **{
                    "from": self._from + 1,
                    "to": self._from + len(page),
                    "total": len(shown),
                },
            )
            if len(shown) > _PAGE
            else ""
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(
            Key("enter", t("Open")),
            Key("ctrl+t", self._other()),
            Key("i", t("Import")),
            Key("esc", t("Close")),
        )

    def leaving(self) -> None:
        """Leaves, saying in the transcript whatever was gathered while this was open."""
        self.dismiss(Doing(said=tuple(self._told)) if self._told else None)

    def marks(self) -> None:
        """Dots the rows again, for an epic just told of."""
        self._fill()

    def _nothing(self) -> str:
        """What an empty list says: that it is being read, that nothing found, or nothing ran."""
        if self._reading:
            return t("Reading…")
        if self._ran:
            return t("Nothing is like that.")
        if self._every:
            return t("No epics yet.")
        return t("No epic here yet.")

    async def _exports(self, ran: Ran, to: str) -> None:
        """Writes one epic as one archive where it was asked to go, off the event loop.

        The daemon packs it and it is read across a chunk at a time: seconds more on a long
        run -- and an interface that stopped redrawing while it ran would be one that looked
        as though it had gone away.

        Args:
          ran: The epic, as `runs.get` says it whole.
          to: Where the archive goes, as :class:`hmz.tui.pick.runs.Exporting` answered.
        """
        import asyncio

        from hmz.tui._internal.model.figures import sized

        self._said = t("Exporting…")
        self._fill()
        try:
            at, size = await asyncio.to_thread(exported, self._daemon, ran.name, to)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        held = t("{n} sessions", n=len(ran.sessions))
        said = f"{escape(str(at))}{_DOT}{sized(size)}{_DOT}{escape(held)}"
        self._said = said
        self._told.append(f"[dim]{said}[/dim]")
        self._fill()

    async def _uploads(self, ran: Ran) -> None:
        """Backs one epic up by hand, behind everything else, and says where it went.

        Args:
          ran: The epic.
        """
        import asyncio

        try:
            said = await asyncio.to_thread(
                partial(_rpc, writes=True),
                self._daemon,
                "runs.backup",
                {"name": ran.name},
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            # Refused so where it was started with no target and none is a default; else a target it
            # was started with has since gone.
            self._said = (
                iffy(
                    t(
                        "there is no default backup target: mark one on "
                        "the Backup page of /settings"
                    )
                )
                if str(why).startswith("There is no backup target")
                else bad(escape(str(why)))
            )
        else:
            names = [str(one) for one in said.get("queued") or ()]
            self._said = t("Uploading to {targets}", targets=escape(", ".join(names)))
            self._told.append(f"[dim]{self._said}[/dim]")
        self._fill()

    @work
    async def action_imports(self) -> None:
        """Asks which `.hmzepic` to read back in, sends it to the daemon, and goes to it.

        To the epic it is, wherever that ran: one of another directory turns the list to this
        machine's for as long as the sheet is open, so that the cursor has a row to land on.
        An epic already here is refused, and gone to as it would have been.
        """
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            source = await showing.push_screen_wait(ImportingEpic())
        finally:
            self.opened()
        if source is None:
            return
        self._said = t("Importing…")
        self._fill()
        try:
            got = await asyncio.to_thread(imported, self._daemon, source)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            # What the daemon says of an epic it has already: gone to rather than looked for.
            already = _ALREADY.match(str(why))
            try:
                there = (
                    await asyncio.to_thread(
                        _rpc, self._daemon, "runs.get", {"name": already["name"]}
                    )
                    if already
                    else None
                )
            except (LookupError, OSError, RuntimeError, ValueError):
                there = None
            if already and there is not None:
                await self._goes_to(already["name"], str(there.get("workspace") or ""))
            else:
                self._fill()
            return
        workspace = str(got.get("workspace") or "")
        said = t(
            "imported into {folder}",
            folder=_homed(workspace) if workspace else t("its folder"),
        )
        self._said = escape(said)
        self._told.append(f"[dim]{escape(said)}[/dim]")
        await self._goes_to(str(got.get("name") or ""), workspace)

    async def _goes_to(self, name: str, workspace: str) -> None:
        """Reads the list again with the cursor on one epic, of this machine if it must be.

        Args:
          name: The epic.
          workspace: Where it ran, as its daemon says it.
        """
        from textual.worker import WorkerCancelled

        self._was, self._on, self._from = name, "", None
        # Found by nothing, so that what it is found by cannot hide it.
        self._by.clear()
        if workspace != self._here:
            self._every = True
        # Onto the list once it is read: a list that was empty had the focus on its buttons.
        with contextlib.suppress(WorkerCancelled):
            await self._rereads().wait()
            self._settles_focus()

    def _follows(self, listing: OptionList) -> None:
        """Takes which run or which row it is found by the cursor is on off the list."""
        at = listing.highlighted
        if at is not None and 0 <= at < listing.option_count:
            named = str(listing.get_option_at_index(at).id or "")
            if named.startswith("="):
                self._was, self._on = named.removeprefix("="), ""
            elif named:
                self._on = named

    def _under(self) -> Ran | None:
        """The run the cursor is on, or None where the list has nothing in it."""
        return next((one for one in self._ran if one.name == self._was), None)

    def _carries_on(self, ran: Ran) -> bool:
        """Whether one run can be carried on: its flow says so now, and it left a journal.

        Args:
          ran: The run.

        Returns:
          Whether picking it up would have anything to pick up from.
        """
        return (
            self._ours(ran)
            and self._resumable.get(ran.name, False)
            and self._picks.get(ran.name, False)
        )

    @staticmethod
    def _might(ran: Ran) -> bool:
        """Whether one epic might be picked up, as its row alone says: worth asking the daemon.

        What an earlier hmz kept of a chat is read, and never carried on; nor is one going, nor
        one of a flow that was not resumable when it ran.
        """
        return not chatting(ran) and ran.resumable and ran.how != "running"

    def _picks_up(self, ran: Ran, client: Any = None) -> bool:
        """Whether one run's flow says now that it can be picked up, as its daemon says it.

        Asked of the flow rather than of the run that recorded it, where the flow is on offer
        here as `flows.list` says: a flow is a directory on disk and may have been rewritten
        since, and what can happen next is what it says now. Asked once per flow
        (`flows.get`), since reading one means importing it -- a call, so off the event loop.
        A flow given by its path or its git ref is on offer nowhere: taken at what the run
        recorded of it, it is left to the daemon to load by that as the run is picked up, and
        to refuse in its own words where it will not.

        Args:
          ran: The run.
          client: A session with the daemon to ask on, or None for one of its own.

        Returns:
          Whether it is resumable, and False for a flow on offer that will not load at all --
          a flow that cannot be read cannot be run, which is what carrying on would come to --
          as for a daemon that was not reached.
        """

        def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
            said = (
                client.call(method, params, seconds=_ASKING)
                if client is not None
                else _rpc(self._daemon, method, params)
            )
            return cast("dict[str, Any]", said or {})

        if self._offered is None:
            try:
                listed = call("flows.list", {"workspace": self._here}).get("flows")
            except _UNREACHED:
                return False
            self._offered = {str(one.get("name") or "") for one in listed or ()}
        if ran.flow not in self._offered:
            return ran.resumable
        if ran.flow not in self._resumes:
            try:
                said = call("flows.get", {"workspace": self._here, "name": ran.flow})
            except _UNREACHED:
                said = {}
            self._resumes[ran.flow] = bool(said.get("resumable"))
        return self._resumes[ran.flow]

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Goes into the run under the cursor.

        Args:
          event: What was chosen.
        """
        named = str(event.option.id or "").removeprefix("=")
        one = next((each for each in self._ran if each.name == named), None)
        if one is not None:
            self._doing(one)

    @work
    async def _doing(self, ran: Ran) -> None:
        """Goes into one run, and does what was asked there or answers with it.

        Args:
          ran: The run.
        """
        import asyncio

        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        # Opened, so no longer news.
        if ran.name in self._unseen:
            self._unseen.discard(ran.name)
            self._fill()
        while True:
            # Read again, whole, so that how its last backups went is how they went now.
            try:
                whole, targets = await asyncio.to_thread(self._whole, ran.name)
            except (LookupError, OSError, RuntimeError, ValueError) as why:
                self._said = bad(escape(str(why)))
                self._fill()
                return
            ran = ran_of(whole)
            # Of another directory, what it recorded: a flow named here is not necessarily
            # the one it ran, and carrying it on is refused anyway.
            resumable = (
                await asyncio.to_thread(self._picks_up, ran)
                if self._ours(ran)
                else ran.resumable
            )
            said = await showing.push_screen_wait(
                Does(
                    ran,
                    resumable=resumable,
                    # Of this directory but brought from elsewhere: why it cannot go on here.
                    foreign=str(whole.get("foreign") or "") if self._ours(ran) else "",
                    uploads=bool(targets),
                )
            )
            if said is None:
                # Walked out of it, which does nothing to the run -- but another may have been
                # told of meanwhile, and dotted.
                self._fill()
                return
            if said == _UPLOADS:
                await self._uploads(ran)
                return
            if said in _COPIED:
                what, named = _COPIED[said](ran)
                self.copies(what)
                self._said = named
                self._fill()
                return
            if said == _EXOMYTH:
                from hmz.tui.exomyth.screen import Exomyth

                await showing.push_screen_wait(Exomyth(ran, daemon=self._daemon))
                continue
            if said == _GRAPH:
                from hmz.tui.epic import Graph

                await showing.push_screen_wait(Graph(ran, daemon=self._daemon))
                continue
            if said != _EXPORTS:
                break
            to = await showing.push_screen_wait(Exporting(ran.name))
            # Walked out of where it goes is back to the run it was going to be of, as esc
            # on any sheet is one step back.
            if to is not None:
                await self._exports(ran, to)
                return
        if said == RESUMES and not self._ours(ran):
            # Refused rather than picked up here: a flow carries on in the directory it
            # works in, and this is not the one this epic's work is in.
            self._said = t(
                "this epic ran in the folder {folder}; resume it from hmz there",
                folder=escape(_ran_in(ran)),
            )
            self._fill()
            return
        if said == RESUMES and self._underway():
            # Said here rather than on the way out: the question this sheet is asking is
            # still worth answering, and a flow is stopped with esc rather than from here.
            self._said = t(
                "a flow is running; press ctrl+c twice to stop it "
                "before resuming another"
            )
            self._fill()
            return
        self.dismiss(Doing(ran.at, said, tuple(self._told)))

    def _whole(self, name: str) -> tuple[dict[str, Any], list[str]]:
        """One epic as its daemon says it whole, and the backup targets it can go to.

        Args:
          name: The epic.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
            saying why.
        """
        from hmz.tui.stored import targets

        return dict(_rpc(self._daemon, "runs.get", {"name": name})), targets()


#: What a daemon refuses an import of an epic it has already with: its name first.
_ALREADY = re.compile(r"(?P<name>\S+) is already here, at ")
