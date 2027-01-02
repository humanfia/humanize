"""`/flow` itself: its pages, what it reads back of how a flow was last set up, and its sheet.

The pages and what is done on them, the switches a flow is set up with, and the sheet they are all
drawn on (:class:`Flows`), with what it holds until it is saved.

Three pages: **Catalogue**, the flows the catalogue lists, and a path or an id typed; **a flow
picked**, what its hmz.toml says of it -- no code of it fetched or run -- with
what loading it does said beside the key that loads it; and **its roles**, what
it runs on, once it is loaded, with what was fetched to load it said under them.
"""

from __future__ import annotations

import asyncio
import json
from functools import partial
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable

from rich.markup import escape
from textual import on, work
from textual.message import Message
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.sdk.frontend import Runs
from hmz.sdk.frontend import runs_read as read_back
from hmz.sdk.frontend import runs_written as written
from hmz.tui.pick.agents import Agent, complete, settled
from hmz.tui.pick.backups import Targets
from hmz.tui.pick.calls import LOCAL_DAEMON
from hmz.tui.pick.flowsetup import (
    Budgeted,
    Chosen,
    Configures,
    declaration,
    declared_of,
    forget_declared,
    params_model,
    params_of,
    params_refused,
    setting,
    told,
)
from hmz.tui.pick.form import Drafts
from hmz.tui.pick.marks import (
    _APART_MARK,
    _DOT,
    _DROPS,
    _NO,
    _OPENS,
    _YES,
    _chip,
    _shade,
    bad,
    iffy,
    switched,
)
from hmz.tui.pick.placing import Placing
from hmz.tui.pick.runtimes import read_drivers, read_machines
from hmz.tui.pick.sheet import _ACT_SAVE, Action, Key
from hmz.tui.words import t

from .questions import Names
from .refs import fetched, runs_there
from .shelf import FAILS, Shelf, _rows, _text
from .wording import _spending, _wont_load, passed_over

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any

    from pydantic import BaseModel
    from textual.await_complete import AwaitComplete

    from hmz.sdk.frontend import Budget, Model
    from hmz.tui.model.flows import Declaration
    from hmz.tui.pick.flowsetup import Declared
    from hmz.tui.pick.marks import Drop
    from hmz.tui.pick.sheet import Sheet

__all__ = ["CATALOGUE", "PICKED", "ROLES", "Flows", "Lists", "machine_of"]


#: The pages, by what each is called on the screen and in the code alike: what the catalogue
#: lists, one flow picked and not loaded, and what a loaded flow runs on.
CATALOGUE, PICKED, ROLES = "catalogue", "picked", "roles"

#: The page each goes back out to.
_UP = {PICKED: CATALOGUE, ROLES: CATALOGUE}

#: The rows of the roles page that are about the run rather than any role: what the flow
#: itself takes, what a run may spend, whether its flow and its environment are each profiled
#: as well as traced, and where it is backed up. Each under
#: a mark no name has, since a row id is otherwise an agent's place among the roles or an
#: environment's name.
_PARAMS = f"{_APART_MARK}params"
_BUDGET = f"{_APART_MARK}budget"
_PROFILING_FLOW = f"{_APART_MARK}profile-flow"
_PROFILING_ENVIRONMENT = f"{_APART_MARK}profile-environment"

#: The two profiling switches: what each row is called, and what it means on.
_PROFILING = {
    _PROFILING_FLOW: ("Profile flow", "samples the flow's own Python"),
    _PROFILING_ENVIRONMENT: (
        "Profile environment",
        "samples the programs agents start",
    ),
}
_BACKING = f"{_APART_MARK}backup"

#: What each button under a page is known by, beside the ones `/settings` has.
_ACT_TYPE, _ACT_LOAD = "type", "load"
#: Saving what a flow is set up with, without choosing it to run.
_ACT_KEEP = "keep-setup"

#: What the menu of a flow opens it with, and copies of it.
_ACT_OPEN, _ACT_NAME = "open", "copy-name"

#: The row of a flow picked that loads the entry its reference names.
_NAMED = f"{_APART_MARK}named"


def machine_of(daemon: str) -> str:
    """The machine a daemon's flows run on, as it is called beside the key that loads one.

    Args:
      daemon: The daemon, by name.

    Returns:
      `this machine` for this machine's own, else the daemon's name.
    """
    return t("this machine") if daemon == LOCAL_DAEMON else daemon


@runtime_checkable
class Lists(Protocol):
    """A sheet holding what it read of the daemon about flows.

    The one thing anything outside it needs: the list was read once, and a set-up landing
    underneath makes it wrong. This is how such a sheet is told so, without whatever changed
    it having to know which sheets there are or how each keeps its list.
    """

    def reread(self) -> None:
        """Drops what was read and draws the list again."""


class Flows(Drafts[Chosen]):
    """Which flow runs and what each of its roles is: `/flow`.

    Opened on what the catalogue lists, where a flow is picked or a path or an id typed; a
    flow picked is shown from what its hmz.toml says, and loaded -- its code fetched and run
    on the machine it runs on -- only on the key that says so. Opened straight into what a
    flow runs on for the flow in force and while one runs, where choosing another is not
    offered: a flow is chosen in order to be started, and there is one going. Esc then leaves
    rather than going back to a list nobody walked through.

    What it holds is a draft of the flow and its roles, landing together from the save button
    or when saving is confirmed on the way out.
    """

    class Told(Message):
        """What was done as it was asked for -- a set-up saved, a flow fetched -- to be said.

        Posted to the interface rather than answered: the menu answers with the flow it was
        saved holding, or with nothing, and what was done was done either way.
        """

        def __init__(self, lines: tuple[str, ...]) -> None:
            """Carries the lines.

            Args:
              lines: What to say, as markup, in the order it happened.
            """
            super().__init__()
            self.lines = lines

    def __init__(
        self,
        flow: str,
        runs: Mapping[str, Runs],
        params: BaseModel | None,
        agents: dict[str, tuple[Model, ...]],
        kept: dict[str, Any],
        *,
        envs: Mapping[str, str] | None = None,
        budget: Budget | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        backup: tuple[str, ...] | None = None,
        backups: Mapping[str, Any] | None = None,
        unavailable: frozenset[str] = frozenset(),
        running: bool = False,
        inside: bool = False,
        picked: str = "",
        daemon: str = LOCAL_DAEMON,
        workspace: str | None = None,
    ) -> None:
        """Initializes the menu on what is set up now.

        Args:
          flow: The flow running now, or the one this workspace is set up to run, which has
            been loaded; "" for none.
          runs: What each of its agent roles runs, by role.
          params: What the flow itself is set up with, for one that takes params.
          agents: The backends offered here, and what each of them says it runs.
          kept: What each flow was last set up with here, by flow -- read when the draft flow
            changes, so that turning to a flow this workspace has run finds it as it was left.
          envs: Where each of its environment roles is, by role.
          budget: What a run of it may spend here, or None for none yet.
          profile_flow: Whether a run of it here profiles the flow's own Python.
          profile_environment: Whether a run of it here profiles the programs its agents
            start.
          backup: The backup targets an epic of it here goes to, by name, or None for the
            defaults.
          backups: The backup targets there are and which of them are the defaults, as
            `settings.get` answers `backup`: read off the loop by whoever opens the menu.
          unavailable: The optional backends among them that still need installing.
          running: Whether a flow is running, which is what takes the other pages away.
          inside: Whether to open on what the flow runs on rather than on a list.
          picked: A flow named and not loaded, to open on what its hmz.toml says, or "".
          daemon: The daemon whose flows these are, by name: this machine's unless another
            is named.
          workspace: The directory set up, or None for the one the interface runs in.
        """
        super().__init__()
        self._agents = dict(agents)
        self._unavailable = unavailable
        self._kept = kept
        #: Where an epic is backed up, or None for wherever the defaults say when it starts.
        self._backup = backup
        targets = backups or {}
        #: The backup targets there are, each where it is with nothing signed into it, by
        #: name in the order settings lists them.
        self._targets = {
            _text(one, "name"): _text(one, "url")
            for one in _rows(targets, "targets")
            if _text(one, "name")
        }
        #: Where an epic goes where nobody said otherwise, by name.
        self._defaults = tuple(
            one for one in targets.get("defaults") or () if isinstance(one, str)
        )
        self._flow: str = flow
        #: What the flow declares, read once per flow rather than on every redraw: reading
        #: it means asking the daemon, and the roles page is drawn on every keystroke. Asked
        #: off the event loop before the menu opens, so that this finds it already answered.
        self._declared: Declared | None = declared_of(flow) if flow else None
        self._runs: dict[str, Runs]
        self._envs: dict[str, str]
        self._params: BaseModel | None
        self._budget: Budget | None
        self._profiled: dict[str, bool]
        if runs:
            self._runs = self._fitted(dict(runs))
            self._envs = dict(envs or {})
            self._params = params
            self._budget = budget
            self._profiled = {
                _PROFILING_FLOW: profile_flow,
                _PROFILING_ENVIRONMENT: profile_environment,
            }
        else:
            # A flow the interface is not set up on, opened straight into: what it was last
            # set up with here is what it opens holding, exactly as turning to it would be.
            self._runs = self._fitted(self._remembered(flow))
            self._envs = self._placed(flow)
            self._params = params_of(flow, self._held(flow).get("params") or {})
            self._budget, self._profiled, self._backup = _about_a_run(self._held(flow))
        #: Whether what the flow runs on is the whole of this menu, there being no list
        #: behind it to step back to: while a flow runs, and for the flow in force opened.
        self._only = running or inside
        #: The flow picked and not loaded, and what its hmz.toml says -- or why the daemon
        #: would not say. Asked off the event loop before the menu opens.
        self._picked = picked
        self._told_of: Declaration | str | None = (
            told(picked, daemon) if picked else None
        )
        self._page = ROLES if self._only else (PICKED if picked else CATALOGUE)
        #: What was read of the daemon, once per opening and again after anything lands.
        self._shelf = Shelf(daemon, workspace)
        #: The row each page's cursor was last on, by id, for when it is gone back into.
        self._cursors: dict[str, str] = {}
        #: Something just made, which the cursor goes to next time the page is drawn.
        self._aim = ""
        #: What became of the last thing done, said under the list.
        self._said = ""
        #: What is being done off the loop now -- loading a flow, saving a set-up -- or "":
        #: one at a time, and said under the list while it runs.
        self._busy = ""
        #: What is worth saying again in the transcript once the menu is done with.
        self._told: list[str] = []

    @property
    def _inside(self) -> bool:
        """Whether what is open is what one flow runs on, rather than a list."""
        return self._page == ROLES

    # -- What the draft holds ----------------------------------------------------------------

    def _fitted(self, runs: Mapping[str, Runs]) -> dict[str, Runs]:
        """One agent per agent role the flow declares, whatever there was to fill it with.

        A role nothing was remembered for and nothing falls back on still has a row: this is
        where it is set up, and a role with no row is a role nobody can answer.

        Args:
          runs: What there is, by role.

        Returns:
          One apiece, by role, in the order the flow declares them.
        """
        declared = self._declared
        if declared is None:
            return dict(runs)
        held = settled(runs, declared.agents, self._agents)
        return {role: held.get(role, Runs("")) for role in declared.roles}

    def _held(self, name: str) -> dict[str, Any]:
        """What one flow was last set up with here, which is nothing for one never run."""
        held = self._kept.get(name)
        return cast("dict[str, Any]", held) if isinstance(held, dict) else {}

    def _remembered(self, name: str) -> dict[str, Runs]:
        """What one flow's agent roles were last set up as here, by role."""
        agents = self._held(name).get("agents")
        if not isinstance(agents, dict):
            return {}
        held: dict[str, Runs] = {}
        for role, said in cast("dict[str, Any]", agents).items():
            runs = read_back(said)
            if runs is not None:
                held[str(role)] = runs
        return held

    def _placed(self, name: str) -> dict[str, str]:
        """Where one flow's environment roles were last said to be here, by role."""
        envs = self._held(name).get("envs")
        if not isinstance(envs, dict):
            return {}
        return {
            str(role): str(said)
            for role, said in cast("dict[str, Any]", envs).items()
            if isinstance(said, str)
        }

    def _roles(self) -> tuple[str, ...]:
        """The agent roles somebody chooses an agent for, in the flow's own order."""
        return self._declared.roles if self._declared is not None else ()

    def _places(self) -> tuple[str, ...]:
        """The environment roles somebody names a place for, in the flow's own order.

        Then the flow's own that were given one, until it is taken away.
        """
        if self._declared is None:
            return ()
        own = (one for one in self._declared.own if self._envs.get(one))
        return (*self._declared.places, *own)

    # -- What is read of the daemon ---------------------------------------------------------

    def _forgets(self) -> None:
        """Drops everything read of the daemon, which something landing has made wrong."""
        self._shelf.forgets()

    def reread(self) -> None:
        """Drops what was read before something landed, and draws the page again.

        What the flow in force declares too: it is asked again off the event loop.
        """
        self._forgets()
        forget_declared()
        self._fill()
        if self._flow:
            self._redeclared()

    @work
    async def _redeclared(self) -> None:
        """Asks the daemon again what the flow in force declares, and draws the page again."""
        flow = self._flow
        declared = await asyncio.to_thread(declared_of, flow)
        if flow != self._flow:
            return  # turned to another flow while it was asked
        self._declared = declared
        self._runs = self._fitted(self._runs)
        if self.is_attached:
            self._fill()

    # -- Opening and drawing -----------------------------------------------------------------

    def _ask(self) -> None:
        """Puts up the page it opened on."""
        self._fill()

    def _key(self) -> str:
        """Which list the page drawn is, for remembering where its cursor was."""
        if self._page == PICKED:
            return f"{PICKED}:{self._picked}"
        return self._page

    def _goes(self, page: str) -> None:
        """Turns to another page, leaving what was typed and said on the one left behind.

        Args:
          page: The page.
        """
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        # A search goes with the page it was typed into, and the box with it.
        self._said = self._typed = ""
        self._searching = False
        listing.clear_options()
        self._drawn = None
        self._page = page
        self._fill()
        self._settles_focus()

    def _follows(self, listing: OptionList) -> None:
        """Takes which row the cursor is on off the list, by its id, for the page drawn."""
        at = listing.highlighted
        if at is not None and 0 <= at < listing.option_count:
            held = str(listing.get_option_at_index(at).id or "").removeprefix("=")
            if held:
                self._cursors[self._key()] = held

    def _lands(self, items: Sequence[str], default: str = "") -> str:
        """Which row the cursor goes on as a page is put up again, by its id.

        The first thing a search found while one is narrowing the list; else something just
        made; else the row it was on; else the one the page says it opens on; else the first.

        Args:
          items: The rows that can be landed on, by id, as a search has narrowed them.
          default: The row to open on where the cursor has not been on this page yet.

        Returns:
          The id, or "" for a list with nothing in it.
        """
        sought = self._sought(items)
        if sought is not None and sought in items:
            return sought
        if self._aim in items:
            # Something just added from a button is what somebody wants to look at next, so
            # the focus comes back to the list it landed on.
            landing, self._aim = self._aim, ""
            self.call_after_refresh(self.query_one("#choices", OptionList).focus)
            return landing
        was = self._cursors.get(self._key(), "")
        if was in items:
            return was
        if default in items:
            return default
        return items[0] if items else ""

    def _put(self, rows: list[Option | None], landing: str) -> None:
        """Puts the rows up with the cursor on one of them, by its id."""
        listing = self.query_one("#choices", OptionList)
        listing.set_options(rows)
        options = listing.options
        listing.highlighted = next(
            (at for at, one in enumerate(options) if one.id == f"={landing}"),
            next((at for at, one in enumerate(options) if not one.disabled), None),
        )
        self._drawn = listing.highlighted
        if landing:
            self._cursors[self._key()] = landing

    def _fill(self) -> None:
        """Puts up the page that is open, what it is, and -- as it lands -- the bar under it.

        Where the cursor is is read first, since what the bar's buttons say and whether they
        can be pressed is about the row it is on; each page ends with :meth:`_footed`, which
        draws the bar and the way here from what the page now is.
        """
        self._follows(self.query_one("#choices", OptionList))
        self.query_one("#asked", Label).update(self.crumb())
        self.query_one("#about", Label).update(self._about())
        {
            CATALOGUE: self._fill_catalogue,
            PICKED: self._fill_picked,
            ROLES: self._fill_roles,
        }[self._page]()

    # -- The way across the top -------------------------------------------------------------

    def _path(self) -> list[str]:
        """The pages above the one open, outermost first: none where it is the whole menu."""
        if self._only:
            return []
        path: list[str] = []
        up = _UP.get(self._page)
        while up is not None:
            path.insert(0, up)
            up = _UP.get(up)
        return path

    def _title(self, page: str) -> str:
        """What one page is called across the top."""
        return {
            CATALOGUE: "/flow",
            PICKED: self._picked,
            ROLES: self._flow,
        }[page]

    def crumb(self) -> str:
        """The page open, which is what a sheet opened from it -- an agent, a budget -- is in."""
        return escape(self._title(self._page))

    def crumbs(self) -> list[str]:
        """The pages on the way to the one open, each a way back to it."""
        return [escape(self._title(page)) for page in self._path()]

    def climbs_to(self, depth: int) -> None:
        """Goes back to one of the pages on the way here, from a click on it across the top.

        Args:
          depth: Which, counting from the outermost.
        """
        path = self._path()
        if depth < len(path):
            self._goes(path[depth])

    def _about(self) -> str:
        """What the page open is for, in a line."""
        if self._page == CATALOGUE:
            return t(
                "Flows the catalogue lists; pick one to see what it says of itself, or type "
                "a path or an id. Nothing of a flow is fetched or run until it is loaded."
            )
        if self._page == PICKED:
            # Beside the key that loads it, what loading it does.
            return "\n".join(
                [
                    t("What its hmz.toml says; its code is not fetched or run yet."),
                    runs_there(self._picked, machine_of(self._shelf.daemon)),
                ]
            )
        return t(
            "Set up each role, an agent (CLI, account, model and effort) or an "
            "environment. Then set what the flow takes and what an epic may spend."
        )

    def _tuned(self, said: str) -> None:
        """Says something under the list, or nothing: what is going on, else what was said.

        Where nothing was done and the daemon did not answer what the list is read from, why
        it did not, so that a list empty for that is not read as one with nothing in it.
        """
        if not self._said and self._shelf.failed:
            said = bad(escape(self._shelf.failed))
        if self._busy:
            said = escape(self._busy) + (f"{_DOT}{said}" if said else "")
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )

    # -- The catalogue -----------------------------------------------------------------------

    def _fill_catalogue(self) -> None:
        """Puts up every flow the catalogue lists: its id, its newest version, its line.

        And under them what the catalogue could not read, and why.
        """
        listed = self._shelf.catalogue()
        shown = [one for one in listed if self.fits(one.id, one.description)]
        landing = self._lands([one.id for one in shown], self._flow)
        rows: list[Option | None] = []
        for one in shown:
            here = one.id == landing
            newest = one.versions[0] if one.versions else ""
            rows.append(
                Option(
                    self._setting(
                        one.id,
                        (_shade("$secondary", newest, here=here), len(newest)),
                        one.description,
                        here=here,
                        inforce=one.id == self._flow,
                    ),
                    id=f"={one.id}",
                )
            )
            rows.append(None)
        self._put(rows[:-1] if rows else [], landing)
        said = self._said
        if not shown:
            said = said or (
                t("No flow matches.")
                if self._typed
                else t("The catalogue lists no flow.")
            )
        if not self._typed:
            said = "\n".join(
                part for part in (said, *passed_over(self._shelf.skipped())) if part
            )
        self._tuned(said)
        self._footed(Key("enter", t("Show")))

    def _catalogue_actions(self) -> list[Action]:
        """What is done from the catalogue: a path or an id typed, a search, saving."""
        return [
            Action(
                _ACT_TYPE,
                t("Path or id"),
                t("shows a flow typed by its path or its id"),
                self._types,
                lambda: not self._busy,
            ),
            self._searches(),
            self._saves_all(),
        ]

    @work
    async def _types(self) -> None:
        """Asks for a path or an id, and shows the flow it names."""
        if self.opening():
            return
        try:
            flow = await self._shown(Names())
        finally:
            self.opened()
        if flow:
            self._picks(flow)

    # -- One flow picked ---------------------------------------------------------------------

    @work(exclusive=True, group="picks")
    async def _picks(self, flow: str) -> None:
        """Shows what a flow's hmz.toml says of it: `flows.get` without `load`.

        Nothing of it is fetched or run: loading it is the key the page offers.

        Args:
          flow: The flow, by its path or its id.
        """
        said = await asyncio.to_thread(told, flow, self._shelf.daemon)
        self._picked, self._told_of = flow, said
        self._goes(PICKED)
        self._said = bad(escape(said)) if isinstance(said, str) else ""
        self._fill()

    def _fill_picked(self) -> None:
        """Puts up what the flow picked says of itself: a row, or one per entry of its package."""
        said = self._told_of
        rows: list[Option | None] = []
        items: list[str] = []
        if said is not None and not isinstance(said, str):
            entries = said.entries if len(said.entries) > 1 else ()
            if not entries:
                items.append(_NAMED)
                rows.append(
                    Option(
                        self._setting(
                            said.name or self._picked,
                            ("", 0),
                            said.description,
                            here=True,
                        ),
                        id=f"={_NAMED}",
                    )
                )
            landing = self._lands([key for key, _, _ in entries])
            for key, name, description in entries:
                items.append(key)
                rows.append(
                    Option(
                        self._setting(
                            f"{name} ({key})" if name and name != key else key,
                            ("", 0),
                            description,
                            here=key == landing,
                        ),
                        id=f"={key}",
                    )
                )
                rows.append(None)
            if entries:
                rows = rows[:-1]
        self._put(rows, self._lands(items))
        lines = [self._said] if self._said else []
        if said is not None and not isinstance(said, str) and said.ref:
            lines.append(t("ref {ref}", ref=escape(said.ref)))
        self._tuned("\n".join(lines))
        self._footed(Key("enter", t("Load")))

    def _loads_of(self, row: str) -> str:
        """The flow a row of a flow picked loads: its reference, or one entry of its package."""
        if not row or row == _NAMED:
            return self._picked
        base = self._picked
        head, colon, entry = base.rpartition(":")
        if colon and "/" not in entry and head:
            base = head
        return f"{base}:{row}"

    def _picked_actions(self) -> list[Action]:
        """What is done about a flow picked: loading it, which fetches and runs its code."""
        return [
            Action(
                _ACT_LOAD,
                t("Load"),
                runs_there(self._picked, machine_of(self._shelf.daemon)),
                lambda: self._chose(self._loads_of(self._cursors.get(self._key(), ""))),
                lambda: (
                    not self._busy
                    and self._told_of is not None
                    and not isinstance(self._told_of, str)
                ),
                "primary",
            ),
        ]

    # -- One loaded flow's roles ---------------------------------------------------------------

    def _fill_roles(self) -> None:
        """Puts up each role the flow declares, what it takes, its budget and profiling."""
        roles, places = self._roles(), self._places()
        unset, none = t("Not set"), t("none")
        lines: list[tuple[str, str, str, str]] = []
        for at, role in enumerate(roles):
            runs = self._runs.get(role, Runs(""))
            about = t("agent")
            if runs.provider:
                about += _DOT + t("as {name}", name=runs.provider)
            lines.append((str(at), role, runs.spec or unset, about))
        lines.extend(
            (f"@{place}", place, self._envs.get(place) or unset, t("environment"))
            for place in places
        )
        if self._declared is not None and self._declared.params.model_fields:
            changed = [" ".join(one.split()) for one in setting(self._params)]
            lines.append(
                (
                    _PARAMS,
                    t("Parameters"),
                    ", ".join(changed) or t("defaults"),
                    t("what the flow itself takes"),
                )
            )
        lines.append(
            (
                _BUDGET,
                t("Budget"),
                t("set") if self._budget is not None else none,
                t("what an epic may spend: {limits}", limits=_spending(self._budget)),
            )
        )
        # Straight under the budget, the ones about the run rather than any role: two
        # switches, each with its two values dropped under it as every switch's are.
        lines.extend(
            (
                held,
                t(named),
                _YES if self._profiled[held] else _NO,
                t(means) if self._profiled[held] else t("traced only"),
            )
            for held, (named, means) in _PROFILING.items()
        )
        backup = self._backup if self._backup is not None else self._defaults
        lines.append(
            (
                _BACKING,
                t("Backup"),
                ", ".join(backup) or none,
                t("where each epic is backed up (the defaults)")
                if self._backup is None
                else t("where each epic is backed up"),
            )
        )
        landing = self._lands([held for held, _, _, _ in lines])
        rows: list[Option | None] = []
        for held, named, value, about in lines:
            here = held == landing
            said = f"{value} {_OPENS}"
            chip = (
                _chip(value, _DROPS, here=here, toggles=True)
                if held in _PROFILING
                else (
                    _shade(
                        "$text-muted" if value in (unset, none) else "$secondary",
                        said,
                        here=here,
                    ),
                    len(said),
                )
            )
            rows.append(
                Option(self._setting(named, chip, about, here=here), id=f"={held}")
            )
            rows.append(None)
        self._put(rows[:-1], landing)
        said = self._said or ("" if roles or places else self._noagents())
        self._tuned(said)
        self._footed(Key("enter", t("Open")))

    def enters(self, row: str) -> bool:
        """Whether the arrow right goes into a row: every row that opens something.

        Not a profiling switch, whose values drop.

        Args:
          row: The row, by id.

        Returns:
          True for a flow, an entry, and what a flow's roles page opens.
        """
        return bool(row) and not self.drops(row)

    def drops(self, row: str) -> bool:
        """Whether a row is one of the profiling switches of a flow's roles page.

        Args:
          row: The row, by id.

        Returns:
          True for either switch.
        """
        return self._page == ROLES and row in _PROFILING

    def dropping(self, row: str) -> Drop:
        """The switch's two values, what each means, and which it is held at.

        Args:
          row: The switch, by id.

        Returns:
          The list, opening on the answer it is not, so that enter twice turns it round.
        """
        named, means = _PROFILING[row]
        return switched(
            t(named),
            _YES if self._profiled[row] else _NO,
            (t(means), t("traced only")),
        )

    def dropped(self, row: str, picked: str) -> None:
        """Holds one profiling switch at the value picked.

        Args:
          row: The switch, by id.
          picked: `on` or `off`.
        """
        self._profiled[row] = picked == _YES
        self._said = ""

    def _noagents(self) -> str:
        """Why there is no role to set up, which is not always the same reason."""
        if self._declared is None:
            return _wont_load(self._flow, t("Nothing can be set up."))
        return t(
            "{name} has no roles to set up; it works only with you.",
            name=escape(self._flow),
        )

    @work(exclusive=True, group="chose")
    async def _chose(self, name: str) -> None:
        """Takes a flow as the one to run, loads it, and reads back how it was last set up.

        Loading it: what it declares is asked of the daemon off the event loop, `flows.get`
        with `load`, which fetches it and runs its code on the machine it runs on -- the key
        that says so was pressed. What was fetched for it is said under its roles and in the
        transcript. Nothing is written down: what the menu holds is a draft,
        and a flow chosen and then walked away from must leave the interface exactly as ready
        as it was.

        Args:
          name: The flow, by its path or its id.
        """
        if name != self._flow:
            self._busy = t("Loading {flow}…", flow=name)
            self._fill()
            try:
                declared = await asyncio.to_thread(declared_of, name)
            finally:
                self._busy = ""
            if declared is None:
                self._said = _wont_load(name)
                self._fill()
                return
            said = declaration(name)
            lines = fetched(said) if not isinstance(said, str) else []
            self._said = "\n".join(lines)
            self._told.extend(f"[dim]{one}[/dim]" for one in lines)
            self._flow, self._declared = name, declared
            self._runs = self._fitted(self._remembered(name))
            self._envs = self._placed(name)
            self._params = params_of(name, self._held(name).get("params") or {})
            self._budget, self._profiled, self._backup = _about_a_run(self._held(name))
            self._cursors.pop(ROLES, None)
            self.changed()
        # On to what the flow itself takes, where it takes anything, and then to its roles:
        # things about one flow, asked in the order they depend on nothing.
        self._configures(then=True)

    @work
    async def _configures(self, *, then: bool = False) -> None:
        """Asks what the flow itself takes, where it takes anything.

        Args:
          then: Whether to turn to the roles afterwards, which choosing a flow does.
        """
        if self.opening():
            return
        model = params_model(self._flow)
        try:
            if model is not None:
                held = await self._shown(
                    Configures(
                        self._flow,
                        model,
                        self._params if isinstance(self._params, model) else None,
                        checks=partial(params_refused, self._flow),
                    )
                )
                if held is not None:
                    self._params = held
                    self.changed()
        finally:
            self.opened()
        if then:
            self._goes(ROLES)
        else:
            self._fill()

    @work
    async def _budgets(self) -> None:
        """Asks what a run of this flow may spend, from its row on the roles page."""
        if self.opening():
            return
        try:
            spends = await self._shown(
                Configures(
                    self._flow,
                    Budgeted,
                    Budgeted.of(self._budget) if self._budget is not None else None,
                    asked=t("Set the budget for {name}", name=self._flow),
                    about=t(
                        "An epic stops at whichever limit it reaches first. At least one "
                        "limit is required; leave a limit empty or 0 for none."
                    ),
                )
            )
        finally:
            self.opened()
        if isinstance(spends, Budgeted):
            self._budget = spends.budget()
            self.changed()
        self._fill()

    @work
    async def _backs_up(self) -> None:
        """Asks which backup targets an epic goes to, from its row on the roles page."""
        if not self._targets:
            self._said = iffy(t("No backup target yet; add one in /settings backup."))
            self._fill()
            return
        if self.opening():
            return
        backup = self._backup if self._backup is not None else self._defaults
        try:
            chosen = await self._shown(Targets(backup, self._targets))
        finally:
            self.opened()
        if chosen is not None and set(chosen) != set(backup):
            self._backup = chosen
            self.changed()
        self._fill()

    @work
    async def _placing(self, role: str) -> None:
        """Asks where one environment role is -- driver, machine, directory -- and holds it.

        Args:
          role: The environment role.
        """
        if self.opening():
            return
        was = self._envs.get(role, "")
        declared = self._declared
        bound = next(
            (
                str(one.driver or "")
                for one in (declared.envs if declared is not None else ())
                if one.name == role
            ),
            "",
        )
        try:
            saved = await read_machines(self._shelf.daemon)
            described = await read_drivers(self._shelf.daemon)
            said = await self._shown(
                Placing(
                    role,
                    was,
                    bound,
                    daemon=self._shelf.daemon,
                    saved=saved,
                    described=described,
                )
            )
        finally:
            self.opened()
        if said is None or said == was:
            return  # walked out of, or nothing moved
        if said:
            self._envs[role] = said
        else:
            self._envs.pop(role, None)
        self._said = ""
        self.changed()
        self._fill()

    @work
    async def _configuring(self, at: int) -> None:
        """Opens one agent role of the flow, and holds whatever comes back as a draft.

        Args:
          at: Which of them, counting from zero.
        """
        declared = self._declared
        if declared is None or not 0 <= at < len(declared.agents) or self.opening():
            return
        role = declared.agents[at]
        try:
            chosen = await self._shown(
                Agent(
                    role.name,
                    self._runs.get(role.name, Runs("")),
                    self._agents,
                    role=role,
                    unavailable=self._unavailable,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return  # walked out of it, which leaves that agent as the draft has it
        self._runs[role.name] = chosen
        self.changed()
        self._fill()

    async def _shown[T](self, sheet: Sheet[T]) -> T | None:
        """Puts a sheet up over this one and waits for what it answers."""
        return await self._interface().push_screen_wait(sheet)

    def applied(self) -> None:
        """Answers with the flow, its roles and how it is set up, all of it at once.

        Unless something a run needs has not been answered (:meth:`_unready`).
        """
        if self._unready():
            return
        self.dismiss(
            Chosen(
                self._flow,
                dict(self._runs),
                dict(self._envs),
                self._params,
                self._budget,
                self._profiled[_PROFILING_FLOW],
                self._profiled[_PROFILING_ENVIRONMENT],
                self._backup,
            )
        )

    def _unready(self) -> bool:
        """Whether something a run needs has not been answered, saying what where it is.

        An agent that names no model is a run that stops on its first turn, an environment
        nobody said the place of is a run refused before it starts, and so is a run given no
        budget, which no flow may be run without. Each is said where
        it would be answered.
        """
        declared = self._declared
        missing = [
            role
            for role, one in self._runs.items()
            if not complete(one) and (declared is None or role in declared.roles)
        ]
        if declared is not None:
            missing.extend(
                one.name
                for one in declared.envs
                if one.required and not self._envs.get(one.name)
            )
        if missing:
            self._said = iffy(
                t("{roles} not set up yet.", roles=escape(", ".join(missing)))
            )
            self._to_roles()
            return True
        if self._budget is None and declared is not None:
            self._said = iffy(t("This flow needs a budget; set the budget first."))
            self._to_roles()
            return True
        return False

    def _set_up(self) -> dict[str, Any]:
        """What the draft sets the flow up with, as `flows.setup` takes it."""
        return {
            "agents": {role: written(one) for role, one in self._runs.items()},
            "envs": dict(self._envs),
            "params": json.loads(self._params.model_dump_json())
            if self._params is not None
            else None,
            "budget": json.loads(self._budget.model_dump_json())
            if self._budget is not None
            else None,
            "profile_flow": self._profiled[_PROFILING_FLOW],
            "profile_environment": self._profiled[_PROFILING_ENVIRONMENT],
            "backup": list(self._backup) if self._backup is not None else None,
        }

    @work
    async def _keeps_setup(self) -> None:
        """Saves what the workspace runs the flow with, starting nothing and choosing nothing.

        Refused as **Save** is, for what a run needs and has not been answered; what the
        daemon refuses is said under the list. The draft stays the menu's: saving the setup
        is not choosing the flow, so the interface goes on as it was set up.
        """
        if self._unready():
            return
        flow, set_up = self._flow, self._set_up()

        def keeping() -> str:
            self._shelf.setup(flow, set_up)
            return t("The setup of {flow} is saved for this workspace.", flow=flow)

        await self._off_loop(t("Saving the setup of {flow}…", flow=flow), keeping)

    def _to_roles(self) -> None:
        """Turns to the roles, keeping what was just said: a refusal is about them."""
        said = self._said
        if self._page != ROLES:
            self._goes(ROLES)
        self._said = said
        self._fill()

    async def _off_loop(self, doing: str, how: Callable[[], str]) -> bool:
        """Does one thing the daemon is asked to write off the event loop, and says how it went.

        One at a time, so that two writes of one flow are never asked for from one menu.

        Args:
          doing: What is being done, said under the list while it is.
          how: What to do, answering with what to say once it is done.

        Returns:
          Whether it was done.
        """
        if self._busy:
            self._said = iffy(t("Wait for the one under way to finish."))
            self._fill()
            return False
        self._busy, self._said = doing, ""
        self._fill()
        try:
            said = await asyncio.to_thread(how)
        except FAILS as why:
            # Said under the list rather than raised at whoever opened the menu: the question
            # the menu is asking is still worth answering.
            self._busy = ""
            self._said = bad(escape(str(why)))
            self._fill()
            return False
        self._busy = ""
        self._said = escape(said)
        self._told.append(f"[dim]{escape(said)}[/dim]")
        self._forgets()
        self._fill()
        return True

    # -- Going in and out --------------------------------------------------------------------

    def action_up(self) -> None:
        """Goes back out to the page this one is under -- or up out of the menu."""
        up = _UP.get(self._page)
        if up is not None and not self._only:
            self._goes(up)
            return
        super().action_up()

    def action_back(self) -> None:
        """Puts back a row, or comes out of a search, or out of the page, or leaves.

        Leaving asks first whether to save what is held, as every menu holding changes does.
        """
        if not (self._editing or self._searching or self._only) and self._page in _UP:
            self._goes(_UP[self._page])
            return
        super().action_back()

    def _keeps(self) -> Action:
        """The button the setup of the flow open is saved from, without running it."""
        return Action(
            _ACT_KEEP,
            t("Save setup"),
            t("saves this setup for the workspace, starting nothing"),
            self._keeps_setup,
            lambda: not self._busy,
        )

    def _saves_all(self) -> Action:
        """The button the flow and its roles are saved from.

        Always pressable on a flow's roles, which is choosing that flow to run as it stands
        there -- a flow named on `/flow <name>` and saved untouched is a flow chosen -- and
        elsewhere only while something is held.
        """

        def able() -> bool:
            return self._changed or self._page == ROLES

        return Action(
            _ACT_SAVE,
            t("Save"),
            t("runs this flow, set up as it is here")
            if able()
            else t("nothing to save yet"),
            self.applied,
            able,
            "primary",
        )

    # -- The bar and the keys ----------------------------------------------------------------

    def actions(self) -> list[Action]:
        """What the page open does about its list, in the order it stands."""
        if self._page == CATALOGUE:
            return self._catalogue_actions()
        if self._page == PICKED:
            return [*self._picked_actions(), self._saves_all()]
        return [self._keeps(), self._saves_all()]

    def menu(self) -> tuple[str, list[Action]] | None:
        """What the flow of the catalogue under the cursor offers, for `m`."""
        if self._page != CATALOGUE:
            return None
        held = self._cursors.get(CATALOGUE, "")
        if not held:
            return None
        return (
            held,
            [
                Action(
                    _ACT_OPEN,
                    t("Show"),
                    t("shows what its hmz.toml says"),
                    lambda: self._picks(held),
                ),
                Action(_ACT_NAME, t("Copy id"), held, lambda: self.copies(held)),
            ],
        )

    def _footed(self, *keys: Key) -> None:
        """Says the keys, with esc saying whether it closes the menu or goes up a page.

        Args:
          keys: The page's keys, for its list.
        """
        back = Key(
            "esc", t("Close") if self._page == CATALOGUE or self._only else t("Back")
        )
        super()._footed(*(one for one in keys if one.key != "esc"), back)

    # -- Choosing ----------------------------------------------------------------------------

    @on(OptionList.OptionSelected, "#choices")
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Does what enter does on the row chosen, which each page says.

        Args:
          event: What was chosen.
        """
        held = str(event.option.id or "").removeprefix("=")
        if not held:
            return
        if self._page == CATALOGUE:
            self._picks(held)
        elif self._page == PICKED:
            act = self._acting(_ACT_LOAD)
            if act is not None and act.able():
                act.does()
        else:
            self._takes_role(held)

    def _takes_role(self, held: str) -> None:
        """Opens what one row of the roles page is a way of setting.

        Args:
          held: The row, by its id.
        """
        if held == _BUDGET:
            self._budgets()
        elif held == _BACKING:
            self._backs_up()
        elif held == _PARAMS:
            self._configures()
        elif held.startswith("@"):
            self._placing(held[1:])
        elif held.isdigit():
            self._configuring(int(held))

    def dismiss(self, result: Chosen | None = None) -> AwaitComplete:
        """Answers, telling the interface what was done as it was asked for either way.

        Args:
          result: The flow and its roles, or None for a menu walked out of.

        Returns:
          The waiting, as a sheet's own is.
        """
        if self._told and not self._answered:
            self._interface().post_message(self.Told(tuple(self._told)))
        return super().dismiss(result)


def _about_a_run(
    held: Mapping[str, Any],
) -> tuple[Budget | None, dict[str, bool], tuple[str, ...] | None]:
    """What a run of a flow here was last said to spend, profile and be backed up to.

    Read out of what the flow was last set up with here rather than asked again: it was
    read with everything else about the flow, off the loop.

    Args:
      held: What the flow was last set up with here, as settings keeps it.

    Returns:
      The budget, or None for none or one that no longer reads back as one; each
      profiling switch by row id; and the backup targets by name, or None for the defaults.
    """
    from hmz.sdk.frontend import Budget

    budget: Budget | None = None
    kept = held.get("budget")
    if isinstance(kept, dict) and kept:
        try:
            budget = Budget.model_validate(kept)
        except ValueError:
            budget = None
    backup = held.get("backup")
    return (
        budget,
        {
            _PROFILING_FLOW: held.get("profile_flow") is True,
            _PROFILING_ENVIRONMENT: held.get("profile_environment") is True,
        },
        tuple(str(one) for one in cast("list[Any]", backup))
        if isinstance(backup, list)
        else None,
    )
