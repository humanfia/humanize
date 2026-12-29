"""The monitor's screen: the run drawn as a graph or a list, and the prompt under it."""

# The monitor draws with the marks the sheets draw with and opens their entry sheet, so it reads
# what they keep to themselves.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import time
from typing import TYPE_CHECKING, NamedTuple, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option

from hmz.tui._internal.model.board import ANYONE, FLOW
from hmz.tui._internal.model.figures import lasting, money, short, thousands
from hmz.tui._internal.model.watching import Shape
from hmz.tui._internal.words import t
from hmz.tui.pick.agents import _IDLE, _WORKING, reads
from hmz.tui.pick.flowsetup import setting
from hmz.tui.pick.marks import _DOT, _INDENT, _LABEL
from hmz.tui.selecting import Choices

from .model import (
    _ENV,
    _FIELD,
    _LAST_UNDER,
    _LIMITS,
    _LIVE,
    _NARROWEST,
    _OPEN,
    _SHUT,
    _WIDEST,
    OUTWORLDER,
    _clock,
    _fits,
    _flagged,
    _flowing,
    _kinds,
    _marked,
    _meters,
    _where,
    columns,
    diagram,
    elsewhere,
    floated,
    listed_row,
    place_row,
    session_row,
)
from .sheets import Details, Entry, Place

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, MutableSet, Sequence
    from typing import Any, ClassVar

    from pydantic import BaseModel
    from textual import events
    from textual.app import App, ComposeResult

    from hmz.tui._internal.model.agents import Runs
    from hmz.tui._internal.model.watching import Figures

    from .model import BoardSeen, Drawn, Placed

__all__ = ["Monitoring"]


#: What a row of the board is put up under, so that a row about a line and a row about an
#: agent are told apart by their ids alone: an id is a name somebody chose, and a character
#: no name has is the one thing no agent can be called by accident.
_ON_BOARD = "\x00"

#: What the board's own heading is put up under, which is a row nothing lands on. Not one of
#: the ids a line is put up under either: a heading that read as a line would be a row
#: something could be pressed on.
_BOARDED = "\x01"

#: What the row saying nothing has worked yet is put up under, which is a row nothing lands
#: on either: the diagram is empty until a first turn starts, and one line says more about a
#: run that has not begun than a blank page does.
_NOTHING = "\x02"

#: What an environment's node is put up under, ahead of its key: a character no role and no
#: key of a session is called by, as the board's is.
_PLACE = "\x03"

#: What stands between an environment's key and the session it hangs under on the graph,
#: where one environment hangs under every session that works in it and a row apiece needs an
#: id apiece.
_AT = "\x04"

#: The row naming the columns of the list, which nothing lands on.
_COLUMNS = "\x05"

#: The epic's own row, which leads the graph and opens its page: a character nothing else is
#: called by either.
_EPIC = "\x06"


#: How far across the graph a click opens or shuts an agent rather than only picking it out:
#: the gutter and the side of a box, which is where its `▸` is.
_FOLDS = 8

#: What the two ways of drawing the run are called, on the switch above it and the status line.
_VIEWS = {False: "graph", True: "list"}


def _viewed(*, listed: bool) -> str:
    """What one of the two ways of drawing the run is called, as the page calls it."""
    return t("List") if listed else t("Graph")


#: The mark against a line of the board. One mark, one kind of thing: whose a line is is said
#: in words beside it and in the colour it is drawn, which is what a reader actually reads --
#: a second glyph would be a second thing to learn for the same fact.
_ON_IT = "◈"


#: What the row that puts a new line on the board is put up under: the board's own mark with
#: no name after it, there being no line yet.
_NEW = _ON_BOARD


class _Graph(OptionList):
    """The graph's list, which says where across it was clicked as well as on which row.

    Because a click on an agent means two things. On its left edge, where its `▸` is, or on
    one the cursor is already on, it opens the agent out to its sessions or shuts it again;
    anywhere else it picks the agent out, and a second click straight after reads it.
    """

    #: Where across the last click landed, how many clicks in a row it was, and which row
    #: the cursor was on before it, or None before any.
    clicked: tuple[int, int, int | None] | None = None

    async def _on_click(self, event: events.Click) -> None:
        """Notes where the click landed, before the list picks the row as it would.

        Only notes it: textual hands the click to the list's own handler after this one, as
        it hands every event to each class that has a handler for it, and a second pick of
        the row would be a second click.

        Args:
          event: The click.
        """
        at = event.get_content_offset(self)
        self.clicked = (at.x if at is not None else 0, event.chain, self.highlighted)


class _Switch(Static):
    """One half of the switch above the graph: the graph, or the list. Clicked, it is drawn."""

    def __init__(self, *, listed: bool) -> None:
        """Makes one half.

        Args:
          listed: Whether it is the list's half.
        """
        super().__init__(_viewed(listed=listed), id=f"as-{_VIEWS[listed]}")
        self.listed = listed

    def on_click(self) -> None:
        """Draws the run the way this half says."""
        screen = self.screen
        if isinstance(screen, Monitoring):
            screen.view(listed=self.listed)


class _Exomyth(Static):
    """The epic going opened in Exomyth, beside the switch above the graph: clicked, as `ctrl+e`."""

    def __init__(self) -> None:
        """Makes it."""
        super().__init__(t("Exomyth"), id="exomyth")

    def on_click(self) -> None:
        """Opens the epic going in Exomyth."""
        screen = self.screen
        if isinstance(screen, Monitoring):
            screen.action_exomyth()


class _Row(NamedTuple):
    """One row of the graph: what it is about, what it draws, and whether it is landed on.

    A row here is a picture rather than a line of text -- a box with the arrows above it, a
    line of the board -- so it is built as markup and kept as markup: the markup is what is
    compared against the last redraw, and what is put back in place of it where they differ.

    Attributes:
      who: The node this is about -- a view key, as the log reads one -- or the board line,
        or one of the ids nothing lands on.
      said: The row, as markup.
      landing: Whether the cursor stops on it. A heading is not something to press enter on.
    """

    who: str
    said: str
    landing: bool = True


class Monitoring(Screen[str | None]):
    """The run, drawn full screen: a node per agent, opened out to its sessions, and the board.

    The graph is the screen. What somebody comes here for is the shape of the run and where it
    has got to -- which agent is thinking, how long it has been thinking, which way the work
    went last -- and all of that is in the picture. So the picture takes the height, and what
    is written under it is only what a picture cannot say: the flows running, what this one
    was set up with, the handovers no arrow could be drawn for, and what has been spent.

    An agent is one node however many sessions it opens, and opens out to them with space or
    a click: each session a branch under its box, and under each the environment it works
    in, which opens for what it is. Or the run is drawn as a list, which says nothing of who
    handed to whom and puts whatever is working at the top -- the question a run of twelve
    agents is watched to answer, and one a picture of twelve boxes answers slowly.

    It is where a log is picked to be read. The first row says how far the run has got and is
    no node, there being no log every agent is on; each node under it reads its own, the one
    being read selected when this opens; `→` goes back to whichever was read last. A node
    stays for the rest of the run, working or not.

    And the prompt is under it, the same prompt as the log's: every command works here, and a
    line typed goes where it would have gone from the log. The arrows, space and enter are
    the graph's only while nothing is typed, since a line being written needs them back.

    Redrawn twice a second, since what it is about moves without anybody touching it. Answers
    with the view to read, or None for the one that was being read.
    """

    DEFAULT_CSS = """
    #views { height: 1; padding: 0 2; background: $surface; }
    #views > Static { width: auto; padding: 0 1; color: $text-muted; }
    #views > Static.on { color: $primary; text-style: bold reverse; }
    #views > #exomyth { dock: right; }
    #graph { height: 1fr; padding: 0 1; border: none; background: $surface; }
    #graph:focus { border: none; }
    #graph > .option-list--option-highlighted { background: $surface; text-style: none; }
    #graph > .option-list--option-hover { background: $surface; }
    #under { height: auto; padding: 0 2; color: $text-muted; }
    """

    BINDINGS: ClassVar = [
        # Priority, so they reach the graph ahead of the prompt -- and only while nothing is
        # typed, which `check_action` says: a line being written needs its arrows and its
        # enter, and walks what was typed before with them.
        Binding("up", "step(-1)", "previous node", show=False, priority=True),
        Binding("down", "step(1)", "next node", show=False, priority=True),
        Binding("enter", "open", "open", show=False, priority=True),
        Binding("space", "fold", "sessions", show=False, priority=True),
        Binding("right", "back", "back to the log", show=False, priority=True),
        Binding("ctrl+t", "turn", "graph or list", show=False, priority=True),
        Binding("ctrl+e", "exomyth", "Exomyth", show=False, priority=True),
    ]

    def __init__(
        self,
        *,
        monitor: Callable[[], Figures],
        drawn: Callable[[], Sequence[Drawn]],
        setup: Callable[[], tuple[str, tuple[str, ...], list[Runs], BaseModel | None]],
        reading: Callable[[], str] = lambda: "",
        board: Callable[[], BoardSeen | None] = lambda: None,
        outworlders: Callable[[], Sequence[str]] = tuple,
        calls: Callable[[], Sequence[Mapping[str, Any]]] = tuple,
        whose: Callable[[str], str] = lambda _: "",
        frontends: Callable[[], Sequence[str]] = tuple,
        sessions: Callable[[], Sequence[Drawn]] = tuple,
        places: Callable[[], Sequence[Placed]] = tuple,
        listed: bool = False,
        opened: MutableSet[str] | None = None,
        turned: Callable[[bool], None] = lambda _: None,
        epic: Callable[[], Mapping[str, Any]] = dict,
        stop: Callable[[bool], None] = lambda _: None,
        timelined: Callable[[], bool] = lambda: False,
        exomyth: Callable[[], None] = lambda: None,
        asking: Callable[[], Collection[str]] | None = None,
    ) -> None:
        """Watches the run, asking about it afresh each time it is drawn.

        Asked rather than given, every one of them, because the answers move while this is
        up: an agent appears as its first turn starts, a run started from the prompt here is a
        new run with a new monitor, and a command typed here may change what is set up.

        Args:
          monitor: The run itself.
          drawn: The agents there are, in the order the flow takes them.
          setup: The flow set up to run, what it calls each agent it drives, what each of
            them runs, and what it was set up with.
          reading: Which view the log was on, so the graph can say so.
          board: What the flow and whoever is at the prompt both write on, or None on a run
            whose flow does not talk to the person.
          outworlders: The roles of the run that are the person, each of which is a view of
            its own.
          calls: The flow calls going, oldest first: the flow started and whatever it called.
          whose: Who holds an outworlder role to answer: `yours`, `<name>'s`, or "".
          frontends: Every frontend reading the runs, by name, this one said to be.
          sessions: The sessions there are, each saying whose it is and where it works.
          places: The environments the run's sessions work in.
          listed: Whether to open drawn as a list rather than as a graph.
          opened: The agents opened out to their sessions. Held by whoever opens this and
            changed where it stands, so the monitor opens again the way it was left.
          turned: Told which of the two `ctrl+t` turned it to, for the same reason.
          epic: The epic, as :func:`hmz.tui.monitoring.sheets.details` reads it, or nothing
            before there is one.
          stop: Stops the epic, or, given True, closes every session of one stopping.
          timelined: Whether there is a run going to open in Exomyth: not a chat, which has
            no timeline.
          exomyth: Opens it there, as the epic's own sheet in `/epics` does.
          asking: The outworlder roles the flow waits on for an answer now, whose nodes are
            drawn as what waits on the person is; None where nothing is said to wait.
        """
        super().__init__()
        self._asking = asking or frozenset[str]
        self._monitoring = monitor
        self._boxing = drawn
        self._setup = setup
        self._reading = reading
        self._boarding = board
        self._outworlding = outworlders
        self._calling = calls
        self._whose = whose
        self._frontends = frontends
        self._turned = turned
        self._timelined = timelined
        self._exomyth = exomyth
        self._placing = places
        self._branching = sessions
        self._epic = epic
        self._stop = stop
        self._boxes: list[Drawn] = []
        #: Every session that has worked, and by key, as the graph was last drawn.
        self._sessions: list[Drawn] = []
        self._keyed: dict[str, Drawn] = {}
        #: The environments, by key, as the graph was last drawn.
        self._places: dict[str, Placed] = {}
        #: The run a session at a time, taken where the run an agent at a time was.
        self._by_session = Shape({}, frozenset(), {})
        #: Whether this has answered already, and is on its way down to a log.
        self._left = False
        #: Whether the run is drawn as a list rather than as a graph, which `ctrl+t` turns.
        self._listed = listed
        #: The agents opened out, which space and a click change.
        self._opened: MutableSet[str] = set() if opened is None else opened
        #: The last thing the interface said while this was up, where the log would have
        #: shown it: under the graph, until the next one.
        self._said = ""
        #: Which row the cursor is on, by node: the rows are put up again twice a second,
        #: and a row number would move under it as the flow opens and drops agents. The
        #: node being read to begin with, or the agent it is of, else the first node.
        self._was = reading()
        #: The rows as they were last drawn, by id and as markup. A clock in a box moves
        #: every second, so something changes on nearly every redraw -- and a list cleared
        #: and rebuilt that often is one that loses the click somebody is making on it and
        #: jumps back to the top under anybody scrolling. So the rows that changed are put
        #: back where they were, and the list is only built again when the run grows a node.
        self._ids: list[str] = []
        self._shown: list[str] = []

    def crumb(self) -> str:
        """What a menu opened over the monitor says it was opened from."""
        return "monitor"

    def crumbs(self) -> list[str]:
        """Nothing: the monitor is one level, which the way back to it goes to."""
        return []

    def compose(self) -> ComposeResult:
        """The graph, what it cannot say, and the log's own prompt and status line under it."""
        # Here rather than at the top: the interface imports this screen to open it.
        from hmz.tui.interface.prompt import Editor
        from hmz.tui.interface.state import _YOURS

        # A switch across the top, the way it is drawn now lit: clicked, as `ctrl+t` turns it.
        yield Horizontal(
            _Switch(listed=False), _Switch(listed=True), _Exomyth(), id="views"
        )
        yield _Graph(id="graph")
        yield Static(id="under")
        yield Choices(id="offers")
        yield Static(id="rule-above", classes="rule")
        # Built whole rather than in a `with`: that reads the app composing from a context
        # the caller of `push_screen` may not have set, and an empty row is no prompt.
        yield Horizontal(
            Static(_YOURS, id="caret"),
            Editor(id="editor", show_line_numbers=False),
            id="prompt",
        )
        yield Static(id="rule-below", classes="rule")
        yield Static(id="status")

    def on_mount(self) -> None:
        """Draws the run, keeps drawing it, and gives the prompt the keys."""
        # The prompt is the only thing to type at, so it is the only thing that takes focus:
        # the graph is clicked and walked with the arrows without ever holding it.
        for widget in self.query("#graph, #offers"):
            widget.can_focus = False
        self._fill()
        self.set_interval(_LIVE, self._fill)
        # Once the prompt is there: what it sits in is mounted after this screen is.
        self.call_after_refresh(lambda: self.query_one("#editor", TextArea).focus())

    def _typed(self) -> bool:
        """Whether anything is typed at the prompt under the graph: nothing before it is up."""
        from hmz.tui.interface.prompt import Editor

        return any(one.typed for one in self.query(Editor))

    def says(self, said: str) -> None:
        """Shows a line the interface said, where the log would have put it.

        Args:
          said: What it said, as markup. Its first line only: under the graph is not a
            transcript, and a paragraph there pushes the prompt off the screen.
        """
        self._said = said.split("\n", 1)[0]
        if self.is_mounted:
            self._fill()

    def check_action(
        self,
        action: str,
        parameters: tuple[object, ...],  # noqa: ARG002 -- the same key, whatever it carries
    ) -> bool | None:
        """Whether one of the graph's keys is the graph's right now.

        Every one but `ctrl+t` is the prompt's while anything is typed or offered: an arrow
        walks a line or the offers, and enter sends it. Refused here, the key goes on to the
        prompt rather than being swallowed.

        Args:
          action: What the key would do.
          parameters: What it would do it with.

        Returns:
          Whether to run it.
        """
        if action == "turn":
            return True
        if action == "exomyth" and not self._timelined():
            return False
        offering = any(
            one.has_class("offering")
            for one in self.query("#offers").results(OptionList)
        )
        return not (self._typed() or offering)

    def action_step(self, by: int) -> None:
        """Moves the cursor to the next node that way, past whatever is not one.

        Args:
          by: Which way: -1 up and 1 down.
        """
        listing = self.query_one("#graph", OptionList)
        if by < 0:
            listing.action_cursor_up()
        else:
            listing.action_cursor_down()
        self._fill()

    def action_open(self) -> None:
        """Reads the node under the cursor, or writes the line of the board it is on."""
        listing = self.query_one("#graph", OptionList)
        if listing.highlighted is not None:
            picked = listing.get_option_at_index(listing.highlighted)
            if not picked.disabled:
                self._took(str(picked.id or ""))

    def action_back(self) -> None:
        """Goes back to the log that was being read, which is what `→` is."""
        self._leaves(None)

    def _leaves(self, reading: str | None) -> None:
        """Goes down to a log, once however many times it is asked for.

        A double click is two clicks, and the second of them may land before the first has
        taken this screen away: a second answer to it would pop whatever is under it.

        Args:
          reading: The view to read, or None for the one that was being read.
        """
        if self._left:
            return
        self._left = True
        self.dismiss(reading)

    def action_exomyth(self) -> None:
        """Opens the run going in Exomyth, as the epic's own sheet in `/epics` does."""
        if self._timelined():
            self._exomyth()

    def action_turn(self) -> None:
        """Draws the run as a list where it was a graph, and the other way round."""
        self.view(listed=not self._listed)

    def view(self, *, listed: bool) -> None:
        """Draws the run as a list or as a graph, whichever it was not drawn as already.

        Args:
          listed: Whether as a list.
        """
        if listed == self._listed:
            return
        self._listed = listed
        self._turned(listed)
        self._ids = []  # every row is another row now, so the list is put up again
        self._fill()

    def action_fold(self) -> None:
        """Opens the agent under the cursor out to its sessions, or shuts it again.

        On one of its sessions, or the environment under one, it shuts the agent they hang
        under and puts the cursor back on it: the way back up from a branch is the key that
        went down it.
        """
        listing = self.query_one("#graph", OptionList)
        at = listing.highlighted
        if at is None or not 0 <= at < listing.option_count:
            return
        who = str(listing.get_option_at_index(at).id or "")
        if any(one.who == who for one in self._boxes):
            self._folds(who)
            return
        owner = self._owner(who)
        if owner != who and owner in self._opened:
            self._was = owner
            self._folds(owner)

    def _folds(self, agent: str) -> None:
        """Opens one agent out, or shuts it, and draws it so.

        Args:
          agent: Which.
        """
        if agent in self._opened:
            self._opened.discard(agent)
        else:
            self._opened.add(agent)
        self._fill()

    def _owner(self, who: str) -> str:
        """The agent a row hangs under: a session's, an environment's session's, or itself.

        Args:
          who: The row's id.

        Returns:
          The agent, or the id as it was for a row that hangs under nobody.
        """
        if who.startswith(_PLACE):
            who = who.partition(_AT)[2] or who
        held = self._keyed.get(who)
        return held.of if held is not None and held.of else who

    def _fill(self) -> None:
        """Draws the run as it stands, keeping the cursor on the node it was on.

        Drawn again rather than adjusted, because everything in it moves: an agent starts a
        turn, a handover happens, a clock ticks. The cursor is held by node rather than by
        row so that it stays on the same box while that happens -- and, where the row it was
        on has gone, on the agent that row hung under.
        """
        listing = self.query_one("#graph", OptionList)
        at = listing.highlighted
        if self._ids and at is not None and 0 <= at < listing.option_count:
            self._was = str(listing.get_option_at_index(at).id or "")
        self._boxes = list(self._boxing())
        self._sessions = list(self._branching())
        self._keyed = {one.who: one for one in self._sessions}
        self._places = {one.key: one for one in self._placing()}
        monitor = self._monitoring()
        shape = monitor.shape()
        self._by_session = monitor.shape(sessions=True)
        rows = self._rows(monitor, shape)
        ids = [one.who for one in rows]
        if ids != self._ids:
            owner = self._owner(self._was)
            landing = [one for one, row in enumerate(rows) if row.landing]
            landed = next(
                (one for one in landing if ids[one] == self._was),
                next(
                    (one for one in landing if self._owner(ids[one]) == owner),
                    landing[0] if landing else None,
                ),
            )
            if landed is not None and ids[landed] != self._was:
                # Moved to another node, so the markers are drawn against that one.
                self._was = ids[landed]
                rows = self._rows(monitor, shape)
            self._ids, self._shown = ids, [one.said for one in rows]
            listing.clear_options()
            listing.add_options(
                [Option(one.said, id=one.who, disabled=not one.landing) for one in rows]
            )
            listing.highlighted = landed
        else:
            said = [one.said for one in rows]
            # The same rows saying something else, which is what a clock ticking comes to.
            # Put back one at a time so that the list itself never moves: a picture somebody
            # is watching must not scroll out from under them twice a second.
            for one, (was, now) in enumerate(zip(self._shown, said, strict=True)):
                if was != now:
                    listing.replace_option_prompt_at_index(one, now)
            self._shown = said
        for half in self.query(_Switch).results(_Switch):
            half.set_class(half.listed == self._listed, "on")
        self.query_one(_Exomyth).display = self._timelined()
        self._says(monitor, shape)
        self._status()

    def _rows(self, monitor: Figures, shape: Shape) -> list[_Row]:
        """Every row of the graph, top to bottom, drawn against where the cursor is now.

        Args:
          monitor: The run.
          shape: The run as a graph, taken at the same moment the boxes were.

        Returns:
          How far the run has got, the outworlders, the diagram or the list, and the board.
        """
        return [
            self._epic_row(monitor, shape),
            *self._outworlders(),
            *(self._list(shape) if self._listed else self._agents(shape)),
            *self._lines(),
        ]

    def _epic_row(self, monitor: Figures, shape: Shape) -> _Row:
        """The first row: the epic in one line, which opens its page once there is one.

        No log is read from it: there is no transcript every agent is on, each node under it
        being where one of them is read. What it opens is the epic itself -- how it stands,
        its budget, what it was set up with -- which is no agent's.

        Args:
          monitor: The run.
          shape: The run as a graph, taken at the same moment the boxes were.

        Returns:
          How the epic stands, how many of the nodes below are working, how many turns they
          have taken between them, how long it has all been going, and its budget gone --
          landed on only once there is an epic to open.
        """
        epic = self._epic()
        working = sum(1 for one in self._boxes if one.working)
        over = (monitor.until or time.monotonic()) - monitor.began
        turns = sum(shape.turns.values())
        said = [
            *(
                [
                    t(
                        {"running": "running", "stopping": "stopping"}.get(
                            str(epic.get("state") or ""), "ended"
                        )
                    )
                ]
                if epic.get("run")
                else []
            ),
            t("{working} of {total} working", working=working, total=len(self._boxes)),
            t("{n} turns", n=turns),
            lasting(over),
            *(
                f"{t(_LIMITS[named])} {t('{at} of {total}', at=has, total=of)}"
                for named, _, _, has, of in (
                    _meters(epic, over) if epic.get("run") else []
                )
            ),
        ]
        # Cut to the row rather than wrapped under it: a limit's meter is the last thing
        # on it, and the epic's own page says every one of them whole.
        room = self.size.width - len(_INDENT) - 2 - len(t("epic")) - len(_DOT)
        return _Row(
            _EPIC,
            f"{_marked(here=self._was == _EPIC)}"
            f"[{'$primary' if working else '$text-muted'}]◫[/] {t('epic')}"
            f"{_DOT}[$text-muted]{escape(_fits(_DOT.join(said), room))}[/]",
            landing=bool(epic.get("run")),
        )

    def _outworlders(self) -> list[_Row]:
        """A node per outworlder: the person, as each role of the run that is them.

        Returns:
          One row apiece, under the first row and above the agents: a person is not an
          agent the flow drives, and reading what the flow says to them is where they answer.
        """
        asking = self._asking()
        return [
            _Row(
                key,
                (
                    f"{_marked(here=self._was == key)}"
                    f"[{'$accent' if role in asking else '$primary'}]◉[/] "
                    f"{escape(role)}{_DOT}[$text-muted]"
                    f"{t('outworlder: carries messages from the flow to you')}[/]"
                )
                + (f"{_DOT}[$text-muted]{escape(whose)}[/]" if whose else "")
                + (
                    f"{_DOT}[$primary]{t('reading')}[/]"
                    if self._reading() == key
                    else ""
                ),
            )
            for role in self._outworlding()
            if (key := f"{OUTWORLDER}{role}")
            for whose in [self._whose(role)]
        ]

    def _agents(self, shape: Shape) -> list[_Row]:
        """The diagram itself, one row per node that has worked.

        Args:
          shape: The run as a graph, taken at the same moment the boxes were.

        Returns:
          A row apiece, each holding the arrows above that node's box, the box, and whatever
          it started of its own hanging under it; under an agent opened out, a row per
          session and one for the environment each works in -- and one row saying so where
          none has worked yet, since a graph of a run that has not begun is a blank page
          otherwise.
        """
        if not self._boxes:
            return [
                _Row(
                    _NOTHING,
                    f"{_INDENT}  [$text-muted]"
                    f"{t('no agent has taken a turn yet; they appear as they do')}[/]",
                    landing=False,
                )
            ]
        width = self.size.width
        held: dict[str, list[Drawn]] = {}
        for one in self._sessions:
            held.setdefault(one.of, []).append(one)
        placed = {
            agent: list(
                {
                    one.env: self._places[one.env]
                    for one in sessions
                    if one.env in self._places
                }.values()
            )
            for agent, sessions in held.items()
        }
        rows: list[_Row] = []
        for one, block in zip(
            self._boxes,
            diagram(
                self._boxes,
                shape,
                width,
                self._was,
                opened=self._opened,
                sessions={agent: len(sessions) for agent, sessions in held.items()},
                places=placed,
            ),
            strict=True,
        ):
            rows.append(_Row(one.who, "\n".join(block)))
            if one.who not in self._opened:
                continue
            sessions = held.get(one.who, [])
            if not sessions:
                rows.append(
                    _Row(
                        f"{_NOTHING}{one.who}",
                        f"{_INDENT}  [$text-muted]{_LAST_UNDER}"
                        f"{t('no session yet')}[/]",
                        landing=False,
                    )
                )
            for at, session in enumerate(sessions):
                last = at == len(sessions) - 1
                rows.append(
                    _Row(
                        session.who,
                        session_row(
                            session,
                            self._by_session,
                            width,
                            here=self._was == session.who,
                            last=last,
                        ),
                    )
                )
                place = self._places.get(session.env)
                if place is not None:
                    key = f"{_PLACE}{place.key}{_AT}{session.who}"
                    rows.append(
                        _Row(
                            key,
                            place_row(place, width, here=self._was == key, last=last),
                        )
                    )
        return rows

    def _list(self, shape: Shape) -> list[_Row]:
        """The run as a list: every node, whatever is working at the top, and no arrows.

        What a run of a dozen agents is watched to find out -- who is doing something now --
        without the picture of how they are joined, which is what takes the room. Agents,
        the sessions of the ones opened out, and every environment, each a row of the same
        columns.

        Args:
          shape: The run an agent at a time, taken at the same moment the boxes were.

        Returns:
          A row naming the columns, and a row per node.
        """
        width = self.size.width
        nodes: list[tuple[bool, _Row]] = []
        for one in self._boxes:
            taken = shape.turns.get(one.who, 0)
            nodes.append(
                (
                    one.working,
                    _Row(
                        one.who,
                        listed_row(
                            width,
                            mark=_WORKING if one.working else _IDLE,
                            named=one.named or short(one.who),
                            what=one.runs,
                            turns=t("{n} turns", n=taken),
                            clock=_clock(shape, one.who, working=one.working),
                            tokens=thousands(shape.used.get(one.who, 0)),
                            working=one.working,
                            here=self._was == one.who,
                            fold=_OPEN if one.who in self._opened else _SHUT,
                            flag=_flagged(one),
                        ),
                    ),
                )
            )
            if one.who not in self._opened:
                continue
            for session in self._sessions:
                if session.of != one.who:
                    continue
                taken = self._by_session.turns.get(session.who, 0)
                nodes.append(
                    (
                        session.working,
                        _Row(
                            session.who,
                            listed_row(
                                width,
                                mark=_WORKING if session.working else _IDLE,
                                named=session.named or session.who,
                                what=session.runs,
                                turns=t("{n} turns", n=taken),
                                clock=_clock(
                                    self._by_session,
                                    session.who,
                                    working=session.working,
                                ),
                                tokens=thousands(
                                    self._by_session.used.get(session.who, 0)
                                ),
                                working=session.working,
                                here=self._was == session.who,
                                flag=_flagged(session),
                            ),
                        ),
                    )
                )
        for place in self._places.values():
            key = f"{_PLACE}{place.key}"
            working = any(
                self._keyed[one].working for one in place.sessions if one in self._keyed
            )
            count = len(place.sessions)
            nodes.append(
                (
                    working,
                    _Row(
                        key,
                        listed_row(
                            width,
                            mark=_ENV,
                            named=place.role or place.kind,
                            what=_where(place),
                            turns=t("{n} sessions", n=count),
                            clock="",
                            tokens="",
                            working=working,
                            here=self._was == key,
                        ),
                    ),
                )
            )
        if not nodes:
            return self._agents(shape)  # which says why there is nothing
        return [_Row(_COLUMNS, columns(width), landing=False), *floated(nodes)]

    def _says(self, monitor: Figures, shape: Shape) -> None:
        """Puts what the graph cannot say under it, which is not much, and that is the point.

        Which flows are running, what this one was set up with, the handovers no arrow could
        be drawn for, and what has been spent. Who is working, how long each has been at it,
        what each of them runs and how many turns it has taken are all in the boxes, and
        saying them again here would be two places to keep in step and one more thing between
        the graph and the eye. What the agents are is said only while none of them has
        worked, there being no boxes yet to read it off.

        Args:
          monitor: The run.
          shape: The run as a graph, taken at the same moment the boxes were.
        """
        flow, named, models, config = self._setup()
        spending = monitor.spending()
        counted = monitor.reckoning()
        # Grouped as Claude Code groups its own: what is set up, what has happened that the
        # picture has no room for, what it has cost, a blank line between one and the next.
        groups: list[list[tuple[str, list[str]]]] = [
            [
                (t("Flow"), _flowing(flow, self._calling())),
                (
                    t("Agents"),
                    (reads(named, models) or [t("None installed")])
                    if not self._boxes
                    else [],
                ),
                # Only what was changed: a flow of forty settings says nothing by listing
                # the ones nobody touched, and this is read to see what this run is.
                (t("Changes"), [escape(one) for one in setting(config)]),
                # Who else is reading, where anybody is: which of them holds which role is
                # on the outworlders' nodes, and who said what is on the log.
                (
                    t("Readers"),
                    [escape(one) for one in frontends]
                    if len(frontends := self._frontends()) > 1
                    else [],
                ),
            ],
            [
                # Only the ones the boxes have no arrow for: the rest are drawn above. And
                # none on the list, which is drawn to say nothing of who handed to whom.
                (
                    t("Handovers"),
                    [] if self._listed else elsewhere(self._boxes, shape),
                ),
            ],
            [
                (
                    t("Tokens"),
                    [
                        f"{escape(spend.model):<26}{thousands(spend.tokens):>8}"
                        # Blank rather than nought for a model nobody prices: a run whose
                        # bill is not known has still cost something, and `$0.00` would say
                        # it had not.
                        f"{money(spend.dollars) if spend.dollars is not None else '':>10}"
                        # Output alone: the input of a turn is the conversation so far, sent
                        # again at every request, so a rate counting it says how long the
                        # transcript has got rather than how fast the model is writing.
                        f"   [$text-muted]"
                        f"{t('{rate} out/s', rate=f'{spend.rate:.0f}')}[/]"
                        for spend in spending
                    ]
                    or [f"[$text-muted]{t('Nothing used yet')}[/]"],
                ),
                # Under the models rather than beside them, because it is a different
                # question: what a model cost is per model, and what a run spent its tokens
                # *on* is the run's, a cached read being the same thing whichever model made
                # it. A `+` is a figure some agent of this run does not report and which is
                # therefore a floor.
                (t("Kinds"), _kinds(counted)),
            ],
        ]
        lines: list[str] = []
        for group in groups:
            written = False
            for field, values in group:
                for at, value in enumerate(values):
                    # The field is named against the first of its values and the rest are
                    # left to line up under it, which is how a list reads as one field.
                    head = f"{field}:" if at == 0 else ""
                    lines.append(f"[$text-muted]{head:<{_FIELD}}[/]{value}")
                    written = True
            if written:  # a group with nothing in it is not a blank line to read past
                lines.append("")
        if self._said:
            lines.append(self._said)
        elif lines:
            lines.pop()  # the prompt's own rule is the line under the last group
        self.query_one("#under", Static).update("\n".join(lines))

    def _status(self) -> None:
        """The status line under the prompt, which is the graph's where the log's would be.

        What the log's says about the run is on the first row here, so this says which
        screen this is and how its nodes are drawn, and the keys that do something now --
        space among them only where the cursor is on something it opens or shuts.
        """
        from hmz.tui.interface.state import _RULE

        width = self.size.width
        for ruled in self.query(".rule").results(Static):
            ruled.update(_RULE * width)
        said = f"{t('monitor')}{_DOT}{_viewed(listed=self._listed).lower()}"
        left = (
            f"[$secondary]▣[/] {t('monitor')}[$text-muted]{_DOT}"
            f"{_viewed(listed=self._listed).lower()}[/]"
        )
        if self._typed():
            keys = [f"enter {t('Send')}", f"ctrl+c {t('Clear')}"]
        else:
            under = self._was
            folding = (
                [
                    f"space {t('Hide sessions')}"
                    if under in self._opened
                    else f"space {t('Sessions')}"
                ]
                if any(one.who == under for one in self._boxes)
                else [f"space {t('Hide sessions')}"]
                if self._owner(under) in self._opened and self._owner(under) != under
                else []
            )
            keys = [
                f"↑↓ {t('Node')}",
                *folding,
                f"enter {t('Open')}",
                f"→ {t('Back')}",
                f"ctrl+t {_viewed(listed=not self._listed)}",
                *([f"ctrl+e {t('Exomyth')}"] if self._timelined() else []),
                f"/ {t('Commands')}",
            ]
        # Measured as drawn: the mark and a space ahead of the words, and the padding.
        room = width - 4 - 2 - len(said)
        while len(keys) > 1 and len(_DOT.join(keys)) > room:
            keys.pop()
        gap = room - len(_DOT.join(keys))
        self.query_one("#status", Static).update(
            left + " " * max(2, gap) + f"[$text-muted]{_DOT.join(keys)}[/]",
            layout=False,
        )

    def _lines(self) -> list[_Row]:
        """The board, as the rows under the diagram.

        Returns:
          A heading, one row per line and the row that puts one up, or nothing at all for a
          run whose flow does not talk to the person -- there being no board on one nobody
          can write to.
        """
        board = self._boarding()
        if board is None:
            return []
        rows = [
            # A row of air between the diagram and the board: they are two things about the
            # run rather than one list, and a heading pressed against a box reads as part of
            # the diagram.
            _Row(f"{_BOARDED}{_NOTHING}", "", landing=False),
            _Row(
                _BOARDED,
                f"{_INDENT}[$primary]{t('Board')}[/]{_DOT}[$text-muted]"
                f"{t('shared by you and the flow')}[/]",
                landing=False,
            ),
        ]
        room = max(
            _NARROWEST, min(_WIDEST, self.size.width - len(_INDENT) - 5) - _LABEL - 6
        )
        # Cut and padded before anything is put round it, for the reason a box's lines are:
        # a bracket a name happens to hold is a bracket, and an escape of one is characters
        # that are not columns.
        rows += [
            _Row(
                f"{_ON_BOARD}{one.key}",
                f"{_marked(here=self._was == f'{_ON_BOARD}{one.key}')}"
                f"[{'$text-muted' if one.whose == FLOW else '$secondary'}]"
                f"{_ON_IT}[/] {escape(named)}{' ' * max(0, _LABEL - len(named))}"
                f"[$text-muted]{escape(_fits(one.value or one.about, room))}[/]"
                + (
                    f"{_DOT}[$text-muted]{one.whose}'s[/]"
                    if one.whose != ANYONE
                    else ""
                ),
            )
            for one in board.items()
            if (named := _fits(one.key, _LABEL))
        ]
        # And the way to put one up, as the last line of the board: enter on it is a new
        # line, as enter on any other is that line.
        rows.append(
            _Row(
                _NEW,
                f"{_marked(here=self._was == _NEW)}[$primary]+[/] "
                f"[$text-muted]{t('new entry')}[/]",
            )
        )
        return rows

    @on(OptionList.OptionSelected, "#graph")
    def _clicked(self, event: OptionList.OptionSelected) -> None:
        """A click on a node means what enter on it means -- but on an agent, what space does.

        An agent opens out on its left edge, where its `▸` is, or where the cursor is already
        on it; anywhere else a click only picks it out, and a second straight after reads it,
        which is how a log is reached with the mouse alone.

        Args:
          event: The click, as the list says it.
        """
        named = str(event.option.id or "")
        clicked = self.query_one("#graph", _Graph).clicked
        if not any(one.who == named for one in self._boxes) or clicked is None:
            self._took(named)
            return
        across, chain, before = clicked
        if chain > 1:
            self._took(named)
        elif across < _FOLDS or before == event.option_index:
            self._folds(named)
        else:
            self._fill()  # picked out, which the marker says

    def _took(self, named: str) -> None:
        """Reads a node, opens an environment or the epic, or writes a line of the board.

        Args:
          named: The row's id.
        """
        if named.startswith(_PLACE):
            self._visits(named.removeprefix(_PLACE).partition(_AT)[0])
            return
        if named == _EPIC:
            showing = cast(
                "App[None]",
                self.app,  # pyright: ignore[reportUnknownMemberType]
            )
            if showing.screen is self:  # not again, on the second of two clicks
                showing.push_screen(
                    Details(self._epic, self._monitoring, self._calling, self._stop)
                )
            return
        if not named.startswith(_ON_BOARD):
            self._leaves(named)
            return
        key = named.removeprefix(_ON_BOARD)
        board = self._boarding()
        held = board.held(key) if board is not None and key else None
        if held is not None and held.whose == FLOW:
            self._said = t("Only the flow changes this line")
            self._fill()
            return
        self._writes(key)

    @work
    async def _visits(self, key: str) -> None:
        """Opens one environment, and reads the session picked on it, if one is.

        Args:
          key: Which environment.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        picked = await showing.push_screen_wait(
            Place(key, self._placing, self._branching)
        )
        if picked:
            self._leaves(picked)

    @work
    async def _writes(self, key: str) -> None:
        """Asks what a line is to say, and writes it down -- or takes it away, left empty.

        Args:
          key: Which line, or "" for one being put up now.
        """
        board = self._boarding()
        if board is None:
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        held = board.held(key) if key else None
        said = await showing.push_screen_wait(
            Entry(key, held.value if held is not None else "", board)
        )
        if said is None:
            return  # walked out of it, which changes nothing
        named, value = said
        if value:
            board.put(named, value)
            self._said = t("{name} saved", name=escape(named))
        elif board.held(named) is not None:
            # Written down as nothing, which is a line with nothing to say: taken off rather
            # than left up empty, there being no key of its own that does it.
            board.drop(named)
            self._said = t("{name} removed", name=escape(named))
        else:
            self._said = t("nothing typed")
        self._ids = []  # the rows have moved, so they are put up again
        self._fill()
