"""What opens over the monitor and beside an epic: a line of the board, an environment, the epic.

A line of the board typed, an environment opened, the epic's own page with its figures and its
budget against what it has spent, and whether to stop it.
"""

# The monitor draws with the marks the sheets draw with and opens their entry sheet, so it reads
# what they keep to themselves.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import functools
import json
import time
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui._internal.model.board import FLOW
from hmz.tui._internal.model.figures import lasting
from hmz.tui._internal.model.watching import tallied
from hmz.tui._internal.words import t
from hmz.tui.pick.agents import _IDLE, _WORKING
from hmz.tui.pick.flowsetup import named_as
from hmz.tui.pick.marks import _DOT, _shade
from hmz.tui.pick.runs import chatting
from hmz.tui.pick.sheet import Action, Key, Popup, Sheet, _popup

from .model import (
    _FIELD,
    _LIMITS,
    _LIVE,
    _WIDEST,
    Drawn,
    _fits,
    _flowing,
    _meters,
    harnessed,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any, ClassVar

    from textual import events
    from textual.app import App

    from hmz.tui._internal.model.watching import Figures

    from .model import BoardSeen, Placed

__all__ = ["Details", "Entry", "Halts", "Place", "details"]


#: How many cells a meter of the budget is drawn across: enough to read a tenth off.
_METER = 10


class Entry(Sheet[tuple[str, str]]):
    """One line of the board, typed: what it is called, and then what it says.

    Typed rather than picked, because it is words: a line of a board is what somebody wants
    said, and a list has nothing to offer them. Two questions in one sheet, since a line
    nobody named is not a line and a name with nothing under it is a line that says nothing.
    """

    BINDINGS: ClassVar = [
        ("escape", "back", "back"),
        Binding("enter", "onward", "next", priority=True),
    ]

    def __init__(self, key: str, value: str, board: BoardSeen) -> None:
        """Initializes the writing.

        Args:
          key: The line being changed, or "" for one being put up now -- which is what makes
            this ask for a name first.
          value: What it says now, which is what is offered to change.
          board: The board it goes on, so a name already taken can be said about here rather
            than found on the way out.
        """
        super().__init__()
        self._key = key
        self._value = value
        self._board = board
        #: Which of the two is being typed: a line already there is named, so it opens on
        #: what it says.
        self._naming = not key
        self._typed = key if self._naming else value
        self._said = ""

    def _ask(self) -> None:
        """Says what a line of the board is, and takes what is typed from here on."""
        self.query_one("#asked", Label).update(
            t("Board line") if self._naming else f"{escape(self._key)}"
        )
        self.query_one("#about", Label).update(
            t("You and the flow share the board, and neither waits for the other.")
        )
        self._fill()

    def crumb(self) -> str:
        """What a line of the board is, before it has a name of its own."""
        return t("Board line")

    def actions(self) -> list[Action]:
        """Going on to what the line says, once it is named, or writing it down."""
        return [
            Action(
                "onward",
                t("Next") if self._naming else t("Save"),
                t("name the line first, then type what it says")
                if self._naming
                else t("write the line to the board, or remove it if empty"),
                self.action_onward,
                variant="primary",
            )
        ]

    def _fill(self) -> None:
        """Puts up what has been typed, which is the whole of what this sheet shows."""
        listing = self.query_one("#choices", OptionList)
        asked = t("Name") if self._naming else t("Value")
        listing.set_options(
            [
                Option(
                    f" [b]{asked}[/]  {escape(self._typed)}[reverse] [/reverse]",
                    id="=typed",
                )
            ]
        )
        listing.highlighted = 0
        self._drawn = 0
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{self._said}[/]" if self._said else ""
        )
        self._footed(
            Key("type", t("Write")),
            Key("backspace", t("Delete")),
            Key(
                "enter",
                t("Type value") if self._naming else t("Save or remove"),
            ),
            Key("esc", t("Back")),
        )

    def on_key(self, event: events.Key) -> None:
        """Takes every printable key as what is being typed, which is what this sheet is.

        Not a search that has to be asked for, as it is on a sheet of choices: there is
        nothing here to choose between, so the letters have nowhere else to go.

        Args:
          event: The key.
        """
        if event.key == "backspace":
            self._typed = self._typed[:-1]
        elif event.is_printable and event.character:
            self._typed += event.character
        else:
            return
        event.prevent_default()
        event.stop()
        self._said = ""
        self._fill()

    def _action_onward(self) -> None:
        self._turn("onward")

    def action_onward(self) -> None:
        """Takes the name and asks what it says, or writes the line down."""
        if not self._naming:
            self.dismiss((self._key, self._typed))
            return
        named = self._typed.strip()
        if not named:
            self._said = t("A name is needed.")
            self._fill()
            return
        held = self._board.held(named)
        if held is not None and held.whose == FLOW:
            self._said = t("Only the flow changes this line")
            self._fill()
            return
        self._key, self._naming = named, False
        self._typed = held.value if held is not None else self._value
        self._said = ""
        self.query_one("#asked", Label).update(escape(self._key))
        self._fill()

    @on(OptionList.OptionSelected)
    def _took(self, _event: OptionList.OptionSelected) -> None:
        """A click on the one row means what enter means, there being one thing to do."""
        self.action_onward()


class Place(Sheet[str]):
    """One environment of a run, opened: what it is, what the flow may do in it, who works there.

    A reading rather than a question. An environment keeps no transcript and nothing is said
    to it, so what opening one is for is what the graph has no room for -- the whole of where
    it is, what the flow declared of it, and which sessions work in it -- and the one thing
    to do from here is read one of those. Kept live while it is up, as the graph under it is.
    """

    def __init__(
        self,
        key: str,
        places: Callable[[], Sequence[Placed]],
        sessions: Callable[[], Sequence[Drawn]],
    ) -> None:
        """Opens one environment.

        Args:
          key: Which, by its key.
          places: The environments of the run, asked afresh each time this is drawn.
          sessions: Every session of the run that has worked, asked afresh the same way.
        """
        super().__init__()
        self._key = key
        self._places = places
        self._sessions = sessions

    def _ask(self) -> None:
        """Says which environment this is, and keeps saying how it stands."""
        self._fill()
        self.set_interval(_LIVE, self._fill)

    def _fill(self) -> None:
        """Puts up what it is, and under that the sessions working in it."""
        place = next((one for one in self._places() if one.key == self._key), None)
        listing = self.query_one("#choices", OptionList)
        if place is None:
            # The run it was of has gone, and a new run's environments are not this one.
            self.query_one("#about", Label).update(
                t("This environment is no longer part of the epic.")
            )
            listing.set_options([])
            self._footed(Key("esc", t("Back")))
            return
        self.query_one("#asked", Label).update(escape(place.role or place.kind))
        self.query_one("#about", Label).update(
            t("An environment of the epic, where its sessions work.")
        )
        by = {one.who: one for one in self._sessions()}
        using = [by.get(key, Drawn(key)) for key in place.sessions]
        working = sum(one.working for one in using)
        facts = [
            (t("kind"), place.kind.upper()),
            (t("target"), place.target or t("this machine")),
            (t("workdir"), place.workdir),
            (t("set up as"), place.given),
            (t("image"), place.image),
            (
                t("grants"),
                ", ".join(place.grants) or t("none beyond running here"),
            ),
            (t("machine"), _DOT.join(place.needs)),
            (t("Harness").lower(), harnessed(place)),
            (
                t("status"),
                t("{working} of {n} sessions working", working=working, n=len(using)),
            ),
        ]
        at = self.under()
        landing = at if at in place.sessions else next(iter(place.sessions), "")
        rows = [
            Option(
                f" [$text-muted]{field:<{_FIELD}}[/]{escape(value)}",
                disabled=True,
            )
            for field, value in facts
            if value
        ]
        rows.append(Option("", disabled=True))
        rows.append(Option(f" [$primary]{t('Sessions')}[/]", disabled=True))
        rows += [
            Option(
                " "
                + _shade(
                    "$primary" if one.working else "$text-muted",
                    _WORKING if one.working else _IDLE,
                    here=one.who == landing,
                )
                + f" {escape(one.named or one.who)}"
                + (
                    f"{_DOT}{_shade('$text-muted', one.runs, here=one.who == landing)}"
                    if one.runs
                    else ""
                ),
                id=f"={one.who}",
            )
            for one in using
        ]
        listing.set_options(rows)
        if landing:
            listing.highlighted = len(rows) - len(using) + place.sessions.index(landing)
            self._drawn = listing.highlighted
        self._footed(Key("enter", t("Read log")), Key("esc", t("Back")))

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Reads the session picked, enter or a click, which leaves the monitor for its log.

        Args:
          event: What was picked.
        """
        self.dismiss(str(event.option.id or "").removeprefix("="))


def details(
    epic: Mapping[str, Any],
    *,
    calls: Sequence[Mapping[str, Any]],
    lasted: float,
    tally: tuple[str, str] | None,
) -> list[tuple[str, list[tuple[str, str]]]]:
    """What the epic's own page says, under the headings the web's panel says it under.

    Args:
      epic: The epic: what it started as, how it stands as `state` -- `running`, `stopping`,
        or "" once over -- and what it has spent so far as `usage`.
      calls: The flow calls going, oldest first.
      lasted: How long it has been going, or went, in seconds.
      tally: What it has cost, as every frontend draws it, or None before anything has.

    Returns:
      Each heading with its rows, a row a field and its value as markup: the figures, the
      budget against what has gone of it, what it was set up with, and the flows called.
    """
    meters = _meters(epic, lasted)
    budget: list[tuple[str, str]] = []
    for named, have, may, has, of in meters:
        full = min(1.0, have / may)
        filled = round(full * _METER)
        budget.append(
            (
                t(_LIMITS[named]),
                (
                    f"{has} of {of}  [{'$error' if full >= 1 else '$secondary'}]"
                    f"{'█' * filled}[/][$text-muted]{'░' * (_METER - filled)} "
                    f"{full:.0%}[/]"
                ),
            )
        )
    if meters:
        from hmz.tui._internal.model.budget import Budget

        # Of the limits it sets, which cut a turn off at once, by the name its meter has.
        graces = Budget.model_validate(epic.get("budget")).graces
        flags = {
            "cost": graces.cost,
            "output": graces.output_tokens,
            "time": graces.duration,
        }
        hard = [named for named, *_ in meters if not flags[named]]
        budget.append(
            (
                t("when spent"),
                t("the last turn finishes")
                if not hard
                else t("cut off at once")
                if len(hard) == len(meters)
                else t(
                    "{limits} cut off at once; otherwise the last turn finishes",
                    limits=", ".join(t(_LIMITS[named]) for named in hard),
                ),
            )
        )
    # Which of the two parts it profiles, as it started.
    profiled = ", ".join(
        t(part) for part in ("flow", "environment") if epic.get(f"profile_{part}")
    ) or t("no")
    names = dict(epic.get("names") or {})
    flow = str(epic.get("flow") or "")
    listed = [
        (
            t("agents"),
            [
                f"{names[role]} · {role}={runs}"
                if names.get(role, role) != role
                else f"{role}={runs}"
                for role, runs in dict(epic.get("agents") or {}).items()
            ],
        ),
        (
            t("environments"),
            [f"{role}={given}" for role, given in dict(epic.get("envs") or {}).items()],
        ),
        (
            t("params"),
            [
                f"{name}={json.dumps(value)}"
                for name, value in dict(epic.get("params") or {}).items()
            ],
        ),
    ]
    return [
        (
            t("Figures"),
            [
                (
                    t("time"),
                    (
                        f"{lasting(lasted)} "
                        f"{t('elapsed') if epic.get('state') else t('total')}"
                    ),
                ),
                (t("spent"), escape(tally[1]) if tally else t("nothing")),
                (t("tokens"), escape(tally[0]) if tally else t("none")),
            ],
        ),
        (t("Budget"), budget or [(t("limit"), t("none"))]),
        (
            t("Set up"),
            [
                (t("flow"), escape(named_as(flow))),
                (t("Task").lower(), escape(_task(epic, _WIDEST))),
                *(
                    ("" if at else field, escape(value))
                    for field, values in listed
                    for at, value in enumerate(values)
                ),
                (t("profiled"), profiled),
            ],
        ),
        (t("Flows"), [("", line) for line in _flowing(named_as(flow), calls)]),
    ]


def _task(epic: Mapping[str, Any], room: int) -> str:
    """What an epic was started on, as one line cut to the room there is: a task is pages."""
    return _fits(" ".join(str(epic.get("task") or "").split()), room)


class Halts(Popup):
    """Whether to stop the epic, or to close every session of one stopping, asked first.

    A box over the epic's page, as every question that arrives is: a day's work is behind the
    button, and it stops the epic for every frontend reading it.
    """

    CSS = _popup("Halts")

    ESC: ClassVar = "cancel"

    def __init__(self, *, force: bool) -> None:
        """Initializes the question.

        Args:
          force: Whether it is an epic already stopping whose sessions are to close now.
        """
        super().__init__()
        self._force = force
        self.asked = t("Close every session now?") if force else t("Stop this epic?")
        self.about = (
            t("Every turn under way fails rather than finishing.")
            if force
            else t("It stops for everyone reading it.")
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Stopping it, or leaving it be."""
        return [
            (
                "yes",
                t("Force stop") if self._force else t("Stop"),
                t("closes every session now") if self._force else t("stops the epic"),
            ),
            ("no", t("Cancel"), t("leaves the epic running")),
        ]


class Details(Sheet[None]):
    """The epic itself, opened: its figures, its budget against what has gone, its set-up.

    A reading, as an environment's page is, kept live while it is up -- and where an epic is
    stopped by a button rather than a key: `Stop` while it runs and `Force stop` once it is
    stopping, each asked first. Neither on a conversation, which nobody stops.
    """

    def __init__(
        self,
        epic: Callable[[], Mapping[str, Any]],
        monitor: Callable[[], Figures],
        calls: Callable[[], Sequence[Mapping[str, Any]]],
        stop: Callable[[bool], None],
    ) -> None:
        """Opens the epic.

        Args:
          epic: The epic, as :func:`details` reads it, asked afresh each time it is drawn.
          monitor: The run, likewise.
          calls: The flow calls going, oldest first, likewise.
          stop: Stops the epic, or, given True, closes every session of one stopping.
        """
        super().__init__()
        self._epic = epic
        self._monitor = monitor
        self._calls = calls
        self._stop = stop

    def crumb(self) -> str:
        """What this page is, across the top of anything opened over it."""
        return "epic"

    def _ask(self) -> None:
        """Says which epic this is, and keeps saying how it stands."""
        self._fill()
        self.set_interval(_LIVE, self._fill)

    def actions(self) -> list[Action]:
        """Stop while the epic runs, Force stop while it is stopping, and nothing otherwise."""
        epic = self._epic()
        state = str(epic.get("state") or "")
        if chatting(epic) or state not in ("running", "stopping"):
            return []
        force = state == "stopping"
        return [
            Action(
                "force" if force else "stop",
                t("Force stop") if force else t("Stop"),
                t("closes every session now")
                if force
                else t("stop the epic for everyone reading it"),
                functools.partial(self._halts, force=force),
                variant="error",
            )
        ]

    @work
    async def _halts(self, *, force: bool) -> None:
        """Asks whether to stop the epic, or force it, and does so on a yes.

        Args:
          force: Whether to close every session of an epic already stopping.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        asked = (self._epic().get("run"), force)
        if await showing.push_screen_wait(Halts(force=force)) != "yes":
            return
        # Only the epic the box was about, as it stood: another may have started meanwhile.
        now = self._epic()
        if (now.get("run"), now.get("state") == "stopping") == asked:
            self._stop(force)
        self._fill()

    def _fill(self) -> None:
        """Puts up what the epic is now, heading by heading, the cursor kept where it was.

        A clock in it moves every second, so a row whose words changed is put back where it
        stands, as the monitor's are, and the list is only put up again when its rows change.
        """
        epic = self._epic()
        monitor = self._monitor()
        state = str(epic.get("state") or "")
        self.query_one("#asked", Label).update(
            escape(_task(epic, _WIDEST) or t("epic"))
        )
        self.query_one("#about", Label).update(
            t({"running": "Running", "stopping": "Stopping"}.get(state, "Ended"))
        )
        rows: list[Option] = []
        for heading, said in details(
            epic,
            calls=self._calls(),
            lasted=(monitor.until or time.monotonic()) - monitor.began,
            tally=tallied(monitor),
        ):
            if rows:
                rows.append(Option("", disabled=True))
            rows.append(Option(f" [$primary]{heading}[/]", disabled=True))
            # Rows the cursor walks, so that a page longer than the screen is read with the
            # keys; enter on one does nothing, there being nothing under it to open.
            rows += [
                Option(
                    f" [$text-muted]{field:<{_FIELD}}[/]{value}",
                    id=f"{heading}\x1f{at}",
                )
                for at, (field, value) in enumerate(said)
            ]
        listing = self.query_one("#choices", OptionList)
        ids = [one.id for one in rows]
        if ids != [
            listing.get_option_at_index(at).id for at in range(listing.option_count)
        ]:
            listing.set_options(rows)
        else:
            for at, one in enumerate(rows):
                if str(listing.get_option_at_index(at).prompt) != str(one.prompt):
                    listing.replace_option_prompt_at_index(at, one.prompt)
        self._footed(Key("esc", t("Back")))
