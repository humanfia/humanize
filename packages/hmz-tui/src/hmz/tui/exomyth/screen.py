"""The screen Exomyth is drawn on, and the epic it reads from a daemon to draw.

The chart drawn a line at a time and only where it is on screen, the flame, the slices and the pane
under them, the keys that zoom, pan, search and pick a stretch, and the theme's colours they are
all drawn in.
"""

from __future__ import annotations

import bisect
from typing import TYPE_CHECKING, cast
from weakref import WeakKeyDictionary

from rich.cells import set_cell_size
from rich.markup import escape
from rich.segment import Segment
from rich.style import Style
from textual import on, work
from textual.binding import Binding
from textual.color import Color
from textual.containers import Horizontal, Vertical
from textual.geometry import Size
from textual.screen import ModalScreen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import ContentSwitcher, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from hmz.tui import humanfia
from hmz.tui._internal.model.figures import thousands
from hmz.tui._internal.words import t
from hmz.tui.closing import Closes
from hmz.tui.pick.calls import _READING, LOCAL_DAEMON, _rpc
from hmz.tui.pick.marks import bad
from hmz.tui.pick.sheet import Crumbed, Key

from .model import (
    _DOT,
    _LISTED,
    Flamed,
    Laid,
    _deepest,
    _ruled,
    _spans,
    bar,
    described,
    flamed,
    icicle,
    listed,
    portrayed,
    sliced,
    spaced,
    summed,
)

if TYPE_CHECKING:
    from typing import Any, ClassVar

    from rich.color import Color as RichColor
    from textual.app import App, ComposeResult
    from textual.timer import Timer

    from hmz.tui._internal.model.epics import Ran

    from .model import Cell, Row, Slice

__all__ = ["Exomyth"]


class _Timeline:
    """One epic laid out, as its daemon laid it out: the document, and each span asked for.

    A span is asked of the daemon once (`runs.span`), of the layout the document is, and held
    for as long as this is: a live epic laid out again is another of these.
    """

    def __init__(self, daemon: str, name: str, document: dict[str, Any]) -> None:
        """Holds what `runs.timeline` answered.

        Args:
          daemon: The daemon that holds the epic, by name.
          name: The epic.
          document: The timeline.
        """
        self.document = document
        self._daemon = daemon
        self._name = name
        self._spans: dict[int, dict[str, Any]] = {}
        #: The spans asked for and not answered yet, and why each the daemon refused was.
        self.asking: set[int] = set()
        self.refused: dict[int, str] = {}

    def held(self, ident: int) -> dict[str, Any] | None:
        """One span, whole, where it has been asked for already; None where not yet."""
        return self._spans.get(ident)

    def span(self, ident: int) -> dict[str, Any]:
        """One span, whole: asked of the daemon the first time, and held after.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon could not say it.
        """
        if ident not in self._spans:
            self._spans[ident] = dict(
                _rpc(
                    self._daemon,
                    "runs.span",
                    {
                        "name": self._name,
                        "id": ident,
                        "layout": str(self.document.get("layout") or ""),
                    },
                )
            )
        return self._spans[ident]


#: How wide the column of process names is, at most.
_GUTTER = 28


#: How long a live epic is left before it is read again, in seconds.
_LIVE = 3.0

#: How far one press zooms, and how much of the screen one press pans.
_ZOOM = 2.0
_PAN = 0.25

#: The narrowest a cell gets: an eighth of a microsecond, so a microsecond is a whole cell.
_FINEST = 0.125


#: What the flame can be weighed by, and what each is called.
_WEIGHTS = {"time": "Time", "in": "Tokens in", "out": "Tokens out", "count": "Count"}

#: What the column of the flame's weights is headed, by what it is weighed by.
_WEIGHED = {"time": "time", "in": "In", "out": "Out", "count": "Count"}


#: What each category and kind of process is coloured as, by the theme's own name for a colour:
#: the lanes the web page draws them in, a turn the first of them. A kind is said with a `~`
#: before it: `flow` and `session` are both. The one the page draws in the second lane is the
#: mark's green here instead, since the second lane is pink and pink is the span under the
#: cursor; it is only ever drawn inside a turn, which is cyan, and green stands beside cyan.
_HUES = {
    "flow": "hmz-ink-3",
    "session": "hmz-lane-3",
    "turn": "hmz-lane-1",
    "llm": "hmz-green",
    "tool": "hmz-lane-4",
    "message": "hmz-lane-5",
    "event": "hmz-lane-6",
    "process": "hmz-lane-3",
    "~flow": "hmz-ink-3",
    "~session": "hmz-lane-3",
    "~os": "hmz-lane-6",
}

#: What any other category is coloured as: the last lane, which is the one in no order.
_OTHER = "hmz-lane-6"

#: What a span's name is written in, on its bar, and what the span under the cursor is filled
#: with: the cursor's own pair, which is the one pink plane.
_INK = "block-cursor-foreground"
_CHOSEN = "block-cursor-background"


def _inks(app: App[Any]) -> dict[str, str]:
    """The theme's colours by name, humanfia's own given a value where the theme has none."""
    return {**humanfia.FALLBACK, **app.theme_variables}


#: The styles cells are drawn in, by interface: the theme's colours they were made of, and the
#: styles by what they are.
_STYLES: WeakKeyDictionary[
    App[Any], tuple[dict[str, str], dict[tuple[str, str, bool], Style]]
] = WeakKeyDictionary()


def _style(app: App[Any], hue: str, how: str, *, chosen: bool) -> Style:
    """The style one kind of cell is drawn in, in the interface's theme.

    Args:
      app: The interface.
      hue: What the cell is coloured as.
      how: What part of a span it is.
      chosen: Whether the span is the one under the cursor, drawn in the pair turned round.

    Returns:
      The style.
    """
    variables = app.theme_variables
    made = _STYLES.get(app)
    if made is None or made[0] is not variables:
        made = _STYLES[app] = (variables, {})
    styles = made[1]
    key = (hue, how, chosen)
    held = styles.get(key)
    if held is None:
        inks = _inks(app)

        def colour(name: str) -> RichColor:
            return Color.parse(inks.get(name) or inks["primary"]).rich_color

        paint, ink = colour(_CHOSEN if chosen else _HUES.get(hue, _OTHER)), colour(_INK)
        held = styles[key] = {
            "fill": Style(color=ink, bgcolor=paint, bold=chosen),
            "start": Style(color=paint, reverse=True),
            "end": Style(color=paint),
            "tiny": Style(color=paint),
        }.get(how, Style())
    return held


def _segments(app: App[Any], cells: list[Cell], chosen: int) -> list[Segment]:
    """Cells as segments, a run of cells drawn alike as one."""
    held: list[Segment] = []
    run: list[str] = []
    was: tuple[str, str, bool] | None = None
    for cell in cells:
        now = (cell.hue, cell.how, cell.span == chosen and cell.span >= 0)
        if now != was and run and was is not None:
            held.append(
                Segment("".join(run), _style(app, was[0], was[1], chosen=was[2]))
            )
            run = []
        was = now
        run.append(cell.text)
    if run and was is not None:
        held.append(Segment("".join(run), _style(app, was[0], was[1], chosen=was[2])))
    return held


class _Chart(ScrollView, can_focus=True, inherit_bindings=False):
    """The rows of the timeline, drawn a line at a time and only where they are on screen."""

    DEFAULT_CSS = """
    _Chart { height: 1fr; overflow-x: hidden; overflow-y: auto; scrollbar-size: 1 1; }
    """

    def __init__(self, *, id: str) -> None:  # noqa: A002 -- Textual's own name for it
        super().__init__(id=id)
        self.laid: Laid | None = None
        self.rows: list[Row] = []
        #: Where the window starts, µs, and how many µs a cell is.
        self.t0 = 0.0
        self.scale = 1.0
        #: The row under the cursor, and the span, or -1 for none.
        self.row = 0
        self.chosen = -1
        #: The moment the cursor is at, which zooming keeps where it is.
        self.at = 0.0
        self._strips: dict[tuple[Any, ...], Strip] = {}
        #: How wide the chart was last drawn.
        self._wide = 80

    @property
    def cells(self) -> int:
        """How many cells across the time is drawn in."""
        return max(self._wide - self.names, 1)

    @property
    def names(self) -> int:
        """How wide the column of names is."""
        return min(_GUTTER, max(self._wide // 3, 8))

    def on_resize(self) -> None:
        """Keeps how wide the chart is: the flame weighs its window while it has no width."""
        if self.size.width:
            self._wide = self.size.width

    def drawn(self, laid: Laid, rows: list[Row]) -> None:
        """Draws another timeline, or the same one laid out again."""
        self.laid, self.rows = laid, rows
        self.row = min(self.row, max(len(rows) - 1, 0))
        self.virtual_size = Size(0, len(rows))
        self.moved()

    def moved(self) -> None:
        """Draws everything again, the cursor kept on screen."""
        if len(self._strips) > 4096:  # noqa: PLR2004 -- a few screens of zooming
            self._strips.clear()
        top = self.scroll_offset.y
        if self.row < top:
            self.scroll_to(y=self.row, animate=False, immediate=True)
        elif self.row >= top + self.size.height > top:
            self.scroll_to(
                y=self.row - self.size.height + 1, animate=False, immediate=True
            )
        self.refresh()

    def forget(self) -> None:
        """Throws away every line drawn, for a timeline that changed under them."""
        self._strips.clear()

    def render_line(self, y: int) -> Strip:
        """One line of the chart: its name, and its lane across the window."""
        at = self.scroll_offset.y + y
        width = self.size.width
        laid = self.laid
        if laid is None or at >= len(self.rows):
            return Strip.blank(width)
        row = self.rows[at]
        chosen = (
            self.chosen
            if self.chosen >= 0 and laid.lane_of(self.chosen) == row.lane
            else -1
        )
        key = (
            at,
            row,
            self.t0,
            self.scale,
            width,
            chosen,
            at == self.row,
            # The theme's colours, which change as a whole when the theme does.
            id(_app(self).theme_variables),
        )
        held = self._strips.get(key)
        if held is None:
            held = self._strips[key] = self._line(
                laid, row, chosen, here=at == self.row
            )
        return held

    def _line(self, laid: Laid, row: Row, chosen: int, *, here: bool) -> Strip:
        """One line, drawn."""
        gutter = self.names
        variables = _inks(_app(self))
        name = Style(
            color=Color.parse(
                variables[
                    "primary" if here else "foreground" if row.head else "hmz-ink-3"
                ]
            ).rich_color,
            bold=here,
        )
        mark = "❯" if here else " "
        segments = [Segment(f"{mark}{set_cell_size(row.label, gutter - 2)} ", name)]
        if row.lane >= 0:
            cells = bar(
                laid, laid.lanes[row.lane], self.t0, self.scale, self.cells, chosen
            )
            segments += _segments(_app(self), cells, chosen)
        return Strip(segments).crop_extend(0, self.size.width, None)


class _Icicle(Widget):
    """The flame, drawn: a line per level."""

    DEFAULT_CSS = "_Icicle { height: 3; }"

    def __init__(self, *, id: str) -> None:  # noqa: A002 -- Textual's own name for it
        super().__init__(id=id)
        self.whole = Flamed("all", "")
        self.chosen = -1
        self._drawn: tuple[Flamed, int, list[list[Cell]]] | None = None

    def render_line(self, y: int) -> Strip:
        """One level of the flame."""
        width = self.size.width
        if (
            self._drawn is None
            or self._drawn[0] is not self.whole
            or self._drawn[1] != width
        ):
            self._drawn = (self.whole, width, icicle(self.whole, width))
        rows = self._drawn[2]
        if y >= len(rows):
            return Strip.blank(width)
        return Strip(_segments(_app(self), rows[y], self.chosen)).crop_extend(
            0, width, None
        )


class Exomyth(ModalScreen[None], Closes[None]):
    """One epic, drawn: a timeline of its sessions, a flame of where its time went, its slices.

    Opened from the sheet of one epic in `/epics`, and left with esc back to it. The timeline
    is read off the screen -- it is every session log the epic opened -- and read again every
    few seconds while the epic is still going.
    """

    DEFAULT_CSS = """
    Exomyth { background: $background; }
    Exomyth #sheet { width: 100%; height: 100%; padding: 1 2 0 2; }
    Exomyth #top { height: 1; width: 100%; }
    Exomyth #trail { width: auto; color: $text-muted; }
    Exomyth #asked { width: 1fr; text-style: bold; color: $primary; }
    Exomyth #tabs { width: auto; }
    Exomyth #about { width: 100%; padding: 0 0 1 0; color: $text-muted; }
    Exomyth #views { height: 1fr; }
    Exomyth #ruler { height: 1; color: $text-muted; }
    Exomyth #detail {
        display: none; height: auto; max-height: 16; padding: 0 1;
        border: heavy $border-blurred; overflow-y: auto; }
    Exomyth #heading, Exomyth #columns {
        padding: 1 0 0 0; height: 2; color: $text-muted; }
    Exomyth #stacks, Exomyth #sliced {
        height: 1fr; padding: 0; background: $background;
        border: heavy $border-blurred; scrollbar-size: 1 1;
        border-title-color: $text-muted; border-title-style: bold; }
    Exomyth #sliced { text-wrap: nowrap; text-overflow: ellipsis; }
    Exomyth #stacks:focus, Exomyth #sliced:focus {
        border: heavy $primary; background-tint: $background 0%;
        border-title-color: $primary; }
    Exomyth OptionList > .option-list--option-highlighted {
        background: $block-cursor-blurred-background;
        color: $block-cursor-blurred-foreground; text-style: none; }
    Exomyth OptionList:focus > .option-list--option-highlighted {
        background: $block-cursor-background; color: $block-cursor-foreground;
        text-style: bold; }
    Exomyth #seek { display: none; border: heavy $primary; background: $background; }
    Exomyth #tuning { width: 100%; height: auto; padding: 0 1; }
    Exomyth #keys { width: 100%; height: auto; padding: 1 0 0 0; color: $text-muted; }
    """

    BINDINGS: ClassVar = [
        Binding("escape", "back", "back", show=False, priority=True),
        Binding("tab", "turn(1)", "turn", show=False, priority=True),
        Binding("shift+tab", "turn(-1)", "turn back", show=False, priority=True),
        Binding("up", "rows(-1)", "up", show=False),
        Binding("down", "rows(1)", "down", show=False),
        Binding("pageup", "rows(-10)", "page up", show=False),
        Binding("pagedown", "rows(10)", "page down", show=False),
        Binding("left", "step(-1)", "previous", show=False),
        Binding("right", "step(1)", "next", show=False),
        Binding("a,shift+left", "pan(-1)", "pan", show=False),
        Binding("d,shift+right", "pan(1)", "pan", show=False),
        Binding("w,plus,equals_sign", "zoom(1)", "zoom in", show=False),
        Binding("s,minus", "zoom(-1)", "zoom out", show=False),
        Binding("enter", "open", "details", show=False),
        Binding("p", "process", "process", show=False),
        Binding("v", "range", "range", show=False),
        Binding("f", "fit", "fit", show=False),
        Binding("0", "whole", "whole", show=False),
        Binding("space", "fold", "fold", show=False),
        Binding("slash", "search", "search", show=False),
        Binding("n", "next(1)", "next", show=False),
        Binding("N", "next(-1)", "previous", show=False),
        Binding("r", "reread", "refresh", show=False),
        Binding("t", "weigh", "weight", show=False),
        Binding("m", "merge", "sessions", show=False),
        Binding("o", "sort", "sort", show=False),
        Binding("O", "order", "order", show=False),
    ]

    #: The views, in the order `tab` goes round them.
    _VIEWS: ClassVar = ("timeline", "flame", "slices")

    #: The keys of one view alone, by the view.
    _ONLY: ClassVar = {
        **dict.fromkeys(
            (
                "rows",
                "step",
                "pan",
                "zoom",
                "open",
                "process",
                "range",
                "fit",
                "whole",
                "fold",
                "search",
                "next",
            ),
            "timeline",
        ),
        "weigh": "flame",
        "merge": "flame",
        "sort": "slices",
        "order": "slices",
    }

    #: The columns of the slices, in the order they are drawn and `o` goes round them: what
    #: each is called, the field it says, and how wide it is.
    _COLUMNS: ClassVar = (
        ("Count", "spans", 6),
        ("total", "total", 6),
        ("Self", "own", 6),
        ("Avg", "mean", 6),
        ("p50", "p50", 6),
        ("p95", "p95", 6),
        ("Max", "longest", 6),
        ("In", "ins", 6),
        ("Out", "outs", 6),
        ("Category", "cat", -9),
        ("name", "name", 0),
    )

    def __init__(self, ran: Ran, *, daemon: str = LOCAL_DAEMON) -> None:
        """Opens on one epic, which is read once the screen is up.

        Args:
          ran: The epic.
          daemon: The daemon that holds it, by name, which lays it out.
        """
        super().__init__()
        self._ran = ran
        self._daemon = daemon
        self._timeline: _Timeline | None = None
        self._laid: Laid | None = None
        self._folded: set[int] = set()
        #: Which view is up.
        self._view = "timeline"
        #: What the flame weighs, and whether it puts each session apart.
        self._weight = "time"
        self._apart = False
        self._whole = Flamed("all", "")
        #: The slices, and the field they are sorted by, the most first or the least.
        self._slices: list[Slice] = []
        self._by = "total"
        self._down = True
        #: What the pane under the chart says: `span`, `process`, `range`, or "" for nothing.
        self._pane = ""
        #: The stretch of time a range was begun at -- the span under the cursor then -- and
        #: whether it is held there, rather than following the cursor.
        self._marked: tuple[float, float] | None = None
        self._held = False
        #: What the pane last said of a range, and of which: it is summed once.
        self._summed: tuple[tuple[Laid | None, tuple[float, float] | None], str] = (
            (None, None),
            "",
        )
        #: What is worth saying under the view.
        self._said = t("Reading the timeline…")
        #: The spans the last search found, and which of them the cursor is on.
        self._sought = ""
        #: The category of the slice the search was picked as, or "" for words typed.
        self._exact = ""
        self._found: list[int] = []
        self._finding = -1
        self._again: Timer | None = None

    def compose(self) -> ComposeResult:
        """The way here, the view, what it says, and the keys."""
        with Vertical(id="sheet"):
            with Horizontal(id="top"):
                yield Label(id="trail")
                yield Label(t("Exomyth"), id="asked")
                yield Label(id="tabs")
            yield Label(id="about")
            with ContentSwitcher(initial="timeline", id="views"):
                with Vertical(id="timeline"):
                    yield Static(id="ruler")
                    yield _Chart(id="chart")
                    yield Static(id="detail")
                with Vertical(id="flame"):
                    yield _Icicle(id="icicle")
                    yield Label(id="heading")
                    stacks = OptionList(id="stacks")
                    stacks.border_title = t("Flame").upper()
                    yield stacks
                with Vertical(id="slices"):
                    yield Label(id="columns")
                    sliced = OptionList(id="sliced")
                    sliced.border_title = t("Slices").upper()
                    yield sliced
            yield Input(placeholder=t("span name"), id="seek")
            yield Label(id="tuning")
            yield Label(id="keys")

    def on_mount(self) -> None:
        """Says where this is, and reads the epic."""
        stack = _app(self).screen_stack
        steps = [
            one.crumb()
            for one in stack[1 : stack.index(self) if self in stack else len(stack)]
            if isinstance(one, Crumbed)
        ]
        # The epic's own sheet, which is put away while this is up and back once it is not.
        ran = self._ran
        named = escape(f"{ran.began[:16].replace('T', ' ')}{_DOT}{ran.flow}")
        # Or the sheet of its graph, which is named as that sheet is and is still up.
        if steps[-1:] != [named]:
            steps.append(named)
        self.query_one("#trail", Label).update(
            "".join(
                f"{one} \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "
                for one in ["hmz", *steps]
            )
        )
        self._chart.focus()
        self._drawn()
        self._reads()

    @property
    def _chart(self) -> _Chart:
        return self.query_one("#chart", _Chart)

    # -- Reading -------------------------------------------------------------------------------

    @work(group="exomyth", exclusive=True)
    async def _reads(self) -> None:
        """Reads the epic's timeline off the event loop, and draws it."""
        import asyncio

        was = self._laid
        try:
            made, laid = await asyncio.to_thread(
                _laid_out, self._daemon, self._ran.name
            )
        except Exception as why:  # noqa: BLE001 -- every log every backend wrote is read
            if not self.is_running:
                return
            self._said = bad(escape(str(why) or type(why).__name__))
            self._drawn()
            if was is not None and was.live:
                self._again = self.set_timer(_LIVE, self._reads)
            return
        # Left while it read: what was drawn on is gone, and the thread is not stopped by that.
        if not self.is_running:
            return
        chart = self._chart
        # What was folded and the span under the cursor, found again where they are now: a
        # live epic is laid out again with every span it grows, which moves every id.
        place = (
            was.place(chart.chosen) if was is not None and chart.chosen >= 0 else None
        )
        folded = (
            {was.key(one) for one in self._folded} if was is not None else set[str]()
        )
        self._folded = {
            at for at in range(len(laid.processes)) if laid.key(at) in folded
        }
        self._timeline, self._laid = made, laid
        self._said = ""
        chart.forget()
        chart.drawn(laid, laid.rows(self._folded))
        self._found = self._finds()
        self._finding = min(self._finding, len(self._found) - 1)
        if was is None:
            self._whole_view()
            if chart.rows and chart.rows[0].lane >= 0:
                lane = laid.lanes[chart.rows[0].lane]
                if lane.ids:
                    self._choose(lane.ids[0])
        else:
            chart.chosen = laid.placed(place) if place is not None else -1
            if chart.chosen >= 0:
                lane = laid.lane_of(chart.chosen)
                chart.row = next(
                    (at for at, one in enumerate(chart.rows) if one.lane == lane),
                    chart.row,
                )
            self._moved()
        self._weighs()
        self._drawn()
        if laid.live:
            self._again = self.set_timer(_LIVE, self._reads)

    def action_reread(self) -> None:
        """Reads the epic again."""
        if self._again is not None:
            self._again.stop()
        self._said = t("Reading the timeline…")
        self._drawn()
        self._reads()

    # -- The view ------------------------------------------------------------------------------

    def check_action(
        self,
        action: str,
        parameters: tuple[object, ...],  # noqa: ARG002 -- the same key, whatever it carries
    ) -> bool | None:
        """Whether one of the keys is live: not while searching, and each in its own view."""
        if action in ("back", "turn", "reread"):
            return action == "back" or not isinstance(self.focused, Input)
        if isinstance(self.focused, Input) or self._laid is None:
            return False
        return self._ONLY.get(action, self._view) == self._view

    def action_back(self) -> None:
        """Comes out of the search, then the range, then the pane, then leaves."""
        seek = self.query_one("#seek", Input)
        timeline = self._view == "timeline"
        if seek.display:
            seek.display = False
            self._chart.focus()
        elif self._marked is not None and timeline:
            self.action_range(drop=True)
            return
        elif self._pane and timeline:
            self._pane = ""
        else:
            self.dismiss(None)
            return
        self._drawn()

    def action_turn(self, by: int) -> None:
        """Turns to the view after this one, or before it.

        Args:
          by: On, or back.
        """
        self._view = self._VIEWS[
            (self._VIEWS.index(self._view) + by) % len(self._VIEWS)
        ]
        self.query_one("#views", ContentSwitcher).current = self._view
        self._weighs()
        focus = {"flame": "#stacks", "slices": "#sliced"}.get(self._view)
        (self._chart if focus is None else self.query_one(focus)).focus()
        self._drawn()

    def _whole_view(self) -> None:
        """The whole epic across the screen."""
        chart = self._chart
        if self._laid is not None:
            chart.t0, chart.scale = 0.0, self._laid.end / chart.cells

    def _span(self) -> float:
        """How many µs the window is."""
        return self._chart.cells * self._chart.scale

    def _clamped(self) -> None:
        """Keeps the window on the epic, a half of it off either end at most."""
        chart = self._chart
        end = self._laid.end if self._laid is not None else 1
        chart.scale = min(max(chart.scale, _FINEST), 4 * end / chart.cells)
        lo = -self._span() / 2
        chart.t0 = min(max(chart.t0, lo), max(lo, end - self._span() / 2))

    def _moved(self) -> None:
        """Draws the view again, after the window or the cursor moved."""
        self._clamped()
        self._chart.moved()
        self._drawn()

    def action_zoom(self, by: int) -> None:
        """Zooms in or out around the moment the cursor is at.

        Args:
          by: In, or out.
        """
        chart = self._chart
        at = chart.at if chart.t0 <= chart.at <= chart.t0 + self._span() else None
        at = chart.t0 + self._span() / 2 if at is None else at
        factor = 1 / _ZOOM if by > 0 else _ZOOM
        chart.t0 = at - (at - chart.t0) * factor
        chart.scale *= factor
        self._moved()

    def action_pan(self, by: int) -> None:
        """Moves the window a quarter of itself back or on.

        Args:
          by: Back, or on.
        """
        self._chart.t0 += by * self._span() * _PAN
        self._moved()

    def action_whole(self) -> None:
        """Shows the whole epic."""
        self._whole_view()
        self._moved()

    def action_fit(self) -> None:
        """Zooms to the range, or to the span under the cursor where there is none."""
        picked = self._range()
        if picked is not None and picked[1] > picked[0]:
            self._fits(*picked)
        elif self._laid is not None and self._chart.chosen >= 0:
            self._fits(*self._here())

    def _fits(self, start: float, end: float) -> None:
        """Zooms to a stretch of time, with a little on either side."""
        chart = self._chart
        dur = max(end - start, 1)
        chart.scale = dur * 1.1 / chart.cells
        chart.t0 = start - dur * 0.05
        self._moved()

    def _choose(self, ident: int, *, follow: bool = False) -> None:
        """Puts the cursor on one span.

        Args:
          ident: The span.
          follow: Whether to bring it on to the screen where it is off it.
        """
        laid, chart = self._laid, self._chart
        if laid is None:
            return
        chart.chosen = ident
        start, end = laid.starts[ident], laid.starts[ident] + laid.durs[ident]
        chart.at = (start + end) / 2
        if follow and (end < chart.t0 or start > chart.t0 + self._span()):
            if end - start > self._span():
                self._fits(start, end)
                return
            chart.t0 = chart.at - self._span() / 2
        self._moved()

    def action_rows(self, by: int) -> None:
        """Moves the cursor up or down the rows, on to the span nearest the moment it is at.

        Args:
          by: How many rows, up for fewer than none.
        """
        laid, chart = self._laid, self._chart
        if laid is None or not chart.rows:
            return
        chart.row = min(max(chart.row + by, 0), len(chart.rows) - 1)
        lane = chart.rows[chart.row].lane
        chart.chosen = -1
        if lane >= 0:
            held = laid.lanes[lane]
            lo = bisect.bisect_left(held.ends, chart.t0)
            hi = bisect.bisect_left(held.starts, chart.t0 + self._span(), lo)
            if hi > lo:
                near = min(
                    max(bisect.bisect_right(held.starts, chart.at) - 1, lo), hi - 1
                )
                best = min(
                    range(near, min(near + 2, hi)),
                    key=lambda at: max(
                        held.starts[at] - chart.at, chart.at - held.ends[at], 0
                    ),
                )
                chart.chosen = held.ids[best]
        self._moved()

    def action_step(self, by: int) -> None:
        """Moves the cursor to the span before or after it in its row.

        Args:
          by: Before, or after.
        """
        laid, chart = self._laid, self._chart
        if laid is None or not chart.rows or chart.rows[chart.row].lane < 0:
            return
        lane = laid.lanes[chart.rows[chart.row].lane]
        if (
            chart.chosen >= 0
            and laid.lane_of(chart.chosen) == chart.rows[chart.row].lane
        ):
            at = bisect.bisect_left(lane.ids, chart.chosen) + by
        else:
            at = bisect.bisect_left(lane.starts, chart.at) - (1 if by < 0 else 0)
        if 0 <= at < len(lane.ids):
            self._choose(lane.ids[at], follow=True)

    def action_fold(self) -> None:
        """Folds the process under the cursor to one row, or opens it out again."""
        laid, chart = self._laid, self._chart
        if laid is None or not chart.rows:
            return
        process = chart.rows[chart.row].process
        if not laid.folds(process):
            return
        self._folded ^= {process}
        chart.drawn(laid, laid.rows(self._folded))
        chart.row = next(
            at
            for at, one in enumerate(chart.rows)
            if one.process == process and one.head
        )
        # On to a span of the row the cursor is left on: the one it was on may be folded away.
        self.action_rows(0)

    # -- The pane ------------------------------------------------------------------------------

    def _shows(self, pane: str) -> None:
        """Opens the pane on one thing, or shuts it where it is open on that already."""
        self._pane = "" if self._pane == pane else pane
        self._drawn()

    def action_open(self) -> None:
        """Opens the pane of the span under the cursor, or shuts it."""
        self._shows("span" if self._chart.chosen >= 0 else "")

    def action_process(self) -> None:
        """Opens the pane of the process of the row under the cursor, or shuts it."""
        self._shows("process" if self._chart.rows else "")

    def _here(self) -> tuple[float, float]:
        """The stretch of the span under the cursor, or the moment it is at."""
        laid, chart = self._laid, self._chart
        if laid is None or chart.chosen < 0:
            return (chart.at, chart.at)
        start = laid.starts[chart.chosen]
        return (start, start + laid.durs[chart.chosen])

    def _range(self) -> tuple[float, float] | None:
        """The range: from where it was begun to the span under the cursor, or where held."""
        if self._marked is None or self._held:
            return self._marked
        here = self._here()
        return (min(self._marked[0], here[0]), max(self._marked[1], here[1]))

    def action_range(self, *, drop: bool = False) -> None:
        """Begins a range at the span under the cursor, holds it, or lets it go.

        Args:
          drop: Whether to let it go, however far it has got.
        """
        if self._marked is None and not drop:
            self._marked, self._held, self._pane = self._here(), False, "range"
        elif not self._held and not drop:
            self._marked, self._held = self._range(), True
        else:
            self._marked = None
            self._pane = "" if self._pane == "range" else self._pane
        self._drawn()

    def _stretch(self) -> tuple[float, float]:
        """What the flame and the slices weigh: the range, or the window where there is none."""
        return self._range() or (self._chart.t0, self._chart.t0 + self._span())

    # -- Searching -----------------------------------------------------------------------------

    def action_search(self) -> None:
        """Opens the search."""
        seek = self.query_one("#seek", Input)
        seek.display = True
        seek.focus()
        self._drawn()

    @on(Input.Submitted, "#seek")
    def _sought_for(self, event: Input.Submitted) -> None:
        """Finds every span named what was typed, and goes to the first after the cursor."""
        event.stop()
        seek = self.query_one("#seek", Input)
        seek.display = False
        self._chart.focus()
        self._sought, self._exact = event.value.strip(), ""
        self._found = self._finds()
        self._goes()

    def _finds(self) -> list[int]:
        """The spans the search finds: named what was typed, or of the slice picked."""
        laid, sought = self._laid, self._sought
        if laid is None or not sought:
            return []
        found = laid.found(sought)
        if not self._exact:
            return found
        return [
            ident
            for ident in found
            if laid.strings[laid.names[ident]] == sought
            and laid.strings[laid.cats[ident]] == self._exact
        ]

    def _goes(self) -> None:
        """Goes to the first span found after the cursor."""
        laid = self._laid
        self._finding = -1
        if self._found and laid is not None:
            at = bisect.bisect_left(
                [laid.starts[one] for one in self._found], self._chart.at
            )
            self._finding = at - 1 if at < len(self._found) else -1
            self.action_next(1)
            return
        self._drawn()

    def action_next(self, by: int) -> None:
        """Goes to the next span the search found, or the one before.

        Args:
          by: On, or back.
        """
        laid = self._laid
        if not self._found or laid is None:
            return
        self._finding = (self._finding + by) % len(self._found)
        ident = self._found[self._finding]
        process = laid.process_of(ident)
        hidden = {process, *laid.parents(process)} & self._folded
        if hidden:
            self._folded -= hidden
        chart = self._chart
        chart.drawn(laid, laid.rows(self._folded))
        lane = laid.lane_of(ident)
        chart.row = next(
            (at for at, one in enumerate(chart.rows) if one.lane == lane), chart.row
        )
        self._choose(ident, follow=True)

    # -- The flame and the slices --------------------------------------------------------------

    def _weighs(self) -> None:
        """Weighs the range or the window, for the view up: the flame, or the slices."""
        laid = self._laid
        if laid is None or self._view == "timeline":
            return
        if self._view == "slices":
            self._slices = sliced(laid, *self._stretch())
            self._sorts()
            return
        self._whole = flamed(
            laid, *self._stretch(), weight=self._weight, apart=self._apart
        )
        icicle = self.query_one("#icicle", _Icicle)
        icicle.whole = self._whole
        icicle.styles.height = _deepest(self._whole)
        self._listed(
            "#stacks",
            [
                f"{self._weighed(node.weight):>9}  {node.count:>7}  "
                f"{'  ' * level}{escape(node.name)}"
                for level, node in listed(self._whole)
            ],
        )
        self._lights()

    def _listed(self, where: str, lines: list[str]) -> None:
        """Puts lines up in a list, its cursor kept where it was."""
        listing = self.query_one(where, OptionList)
        was = listing.highlighted or 0
        listing.set_options(Option(one) for one in lines)
        listing.highlighted = min(was, len(lines) - 1) if lines else None

    def _weighed(self, weight: float) -> str:
        """A weight, as the flame says one."""
        if self._weight == "time":
            return spaced(weight)
        return f"{weight:.0f}" if self._weight == "count" else thousands(weight)

    def action_weigh(self) -> None:
        """Weighs the flame by the next of time, tokens in, tokens out and count."""
        self._weight = _after(list(_WEIGHTS), self._weight)
        self._weighs()
        self._drawn()

    def action_merge(self) -> None:
        """Puts each session apart under its agent, or merges them again."""
        self._apart = not self._apart
        self._weighs()
        self._drawn()

    @on(OptionList.OptionHighlighted, "#stacks")
    def _lights(self) -> None:
        """Lights the stack under the cursor of the list up in the flame."""
        icicle = self.query_one("#icicle", _Icicle)
        icicle.chosen = self.query_one("#stacks", OptionList).highlighted or 0
        icicle.refresh()

    def _sorts(self) -> None:
        """Sorts the slices by their column, and puts them up."""
        by = self._by
        self._slices.sort(key=lambda one: -one.total)
        self._slices.sort(key=lambda one: getattr(one, by), reverse=self._down)
        say = {
            "spans": str,
            "ins": thousands,
            "outs": thousands,
            "cat": str,
            "name": str,
        }
        self._listed(
            "#sliced",
            [
                " ".join(
                    escape(_aligned(say.get(field, spaced)(getattr(one, field)), wide))
                    for _, field, wide in self._COLUMNS
                )
                for one in self._slices[:_LISTED]
            ],
        )

    def action_sort(self) -> None:
        """Sorts the slices by the next column: a number the most first, words from a."""
        self._by = _after([field for _, field, _ in self._COLUMNS], self._by)
        self._down = self._by not in ("cat", "name")
        self._sorts()
        self._drawn()

    def action_order(self) -> None:
        """Sorts the slices the other way round."""
        self._down = not self._down
        self._sorts()
        self._drawn()

    @on(OptionList.OptionSelected, "#sliced")
    def _shown(self, event: OptionList.OptionSelected) -> None:
        """Finds the spans of the slice picked on the timeline, the first after the cursor."""
        event.stop()
        laid = self._laid
        if laid is None or event.option_index >= len(self._slices):
            return
        one = self._slices[event.option_index]
        self._sought, self._exact = one.name, one.cat
        self._found = self._finds()
        self.action_turn(-self._VIEWS.index(self._view))
        self._goes()

    # -- Saying --------------------------------------------------------------------------------

    def _drawn(self) -> None:
        """Says what the view is, what is under the cursor, and the keys."""
        laid, chart = self._laid, self._chart
        view = self._view
        self.query_one("#tabs", Label).update(
            "   ".join(
                f"[b $primary]{t(one.title())}[/]"
                if one == view
                else f"[$text-muted]{t(one.title())}[/]"
                for one in self._VIEWS
            )
        )
        about = escape(f"{self._ran.name}")
        if laid is not None:
            sessions = sum(one["kind"] == "session" for one in laid.processes)
            about += _DOT + _DOT.join(
                (
                    t("{n} sessions", n=sessions),
                    _spans(len(laid.starts)),
                    spaced(laid.end),
                    *((t("live"),) if laid.live else ()),
                )
            )
        self.query_one("#about", Label).update(about)
        picked = self._range()
        if laid is not None:
            self.query_one("#ruler", Static).update(
                " " * chart.names + _ruled(chart.t0, chart.scale, chart.cells, picked)
            )
        said = self._said
        if not said and self._sought and view == "timeline":
            said = (
                t("{at} of {total}", at=self._finding + 1, total=len(self._found))
                + f"{_DOT}{escape(self._sought)}"
                if self._found
                else t("no span named {name}", name=escape(self._sought))
            )
        self.query_one("#heading", Label).update(
            f"{t(_WEIGHED[self._weight]).lower():>9}  {t('spans'):>7}  {t('stack')}"
        )
        self.query_one("#columns", Label).update(
            escape(
                " ".join(
                    _aligned(self._heading(field), wide)
                    for _, field, wide in self._COLUMNS
                )
            )
        )
        if not said and view != "timeline":
            lo, hi = self._stretch()
            how = (
                (
                    t("weighed by {weight}", weight=t(_WEIGHTS[self._weight]).lower()),
                    t("sessions apart") if self._apart else t("sessions merged"),
                )
                if view == "flame"
                else (t("sorted by {column}", column=self._heading(self._by)),)
            )
            said = _DOT.join(
                (*how, *((t("range"),) if picked else ()), spaced(lo), spaced(hi))
            )
        self.query_one("#tuning", Label).update(
            said if said.startswith("[") or not said else f"[$text-muted]{said}[/]"
        )
        self._paned()
        self.query_one("#keys", Label).update(
            "   ".join(
                f"[b $primary]{escape(one.key)}[/] {escape(one.does)}"
                for one in self._keys()
            )
        )

    def _heading(self, field: str) -> str:
        """What a column of the slices is called, with which way it is sorted where it is."""
        name = next(said for said, one, _ in self._COLUMNS if one == field)
        return f"{t(name).lower()}{('↓' if self._down else '↑') if field == self._by else ''}"

    def _paned(self) -> None:
        """Says in the pane under the chart what it is open on, or shuts it."""
        laid, chart, timeline = self._laid, self._chart, self._timeline
        detail = self.query_one("#detail", Static)
        picked = self._range()
        said = ""
        if laid is not None and timeline is not None:
            if self._pane == "range" and picked is not None:
                if self._summed[0] != (laid, picked):
                    self._summed = ((laid, picked), summed(laid, *picked))
                said = self._summed[1]
            elif self._pane == "span" and chart.chosen >= 0:
                held = timeline.held(chart.chosen)
                if held is not None:
                    said = described(laid, held)
                elif chart.chosen in timeline.refused:
                    said = bad(escape(timeline.refused[chart.chosen]))
                else:
                    # Asked of the daemon off the event loop, once, and drawn once it answers.
                    if chart.chosen not in timeline.asking:
                        timeline.asking.add(chart.chosen)
                        self._spans(timeline, chart.chosen)
                    said = t("Reading…")
            elif self._pane == "process" and chart.rows:
                said = portrayed(laid, chart.rows[chart.row].process)
        self._pane = self._pane if said else ""
        detail.display = bool(said)
        if said:
            detail.update(said)

    @work(group="span")
    async def _spans(self, timeline: _Timeline, ident: int) -> None:
        """Asks the daemon for one span off the event loop, and draws the pane once it has it.

        A refusal is kept and said in the pane rather than asked again; one saying the epic
        has been laid out since reads the timeline again, whose ids are the ones to ask by.

        Args:
          timeline: The timeline the span is of.
          ident: The span, by its id there.
        """
        import asyncio

        try:
            await asyncio.to_thread(timeline.span, ident)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            timeline.refused[ident] = str(why)
            if "laid out again" in str(why) and timeline is self._timeline:
                self.action_reread()
                return
        finally:
            timeline.asking.discard(ident)
        # Drawn only where it is still what the pane is open on.
        if timeline is self._timeline and self._chart.chosen == ident:
            self._paned()

    def _keys(self) -> list[Key]:
        """The keys of the view as it is."""
        if isinstance(self.focused, Input):
            return [Key("enter", t("Find")), Key("esc", t("Clear"))]
        after = t(_after(list(self._VIEWS), self._view).title())
        if self._view == "flame":
            return [
                Key("↑/↓", t("Stack")),
                Key("t", t(_WEIGHTS[_after(list(_WEIGHTS), self._weight)])),
                Key("m", t("Merge sessions") if self._apart else t("Split sessions")),
                Key("r", t("Refresh")),
                Key("tab", after),
                Key("esc", t("Back")),
            ]
        if self._view == "slices":
            return [
                Key("↑/↓", t("Slice")),
                Key("enter", t("Show in timeline")),
                Key("o", t("Sort by")),
                Key("O", t("Reverse order")),
                Key("r", t("Refresh")),
                Key("tab", after),
                Key("esc", t("Back")),
            ]
        found = [Key("n/N", t("Next"))] if self._found else []
        ranging = (
            t("Mark range")
            if self._marked is None
            else t("Hold range")
            if not self._held
            else t("Clear range")
        )
        return [
            Key("w/s", t("Zoom")),
            Key("a/d", t("Pan")),
            Key("←/→", t("Span")),
            Key("enter", t("Details")),
            Key("p", t("Process")),
            Key("v", ranging),
            Key("f", t("Fit")),
            Key("0", t("Whole run")),
            Key("space", t("Fold")),
            Key("/", t("Search")),
            *found,
            Key("tab", after),
            Key("esc", t("Back")),
        ]

    def on_resize(self) -> None:
        """Draws the ruler again across a screen that changed width."""
        self._drawn()


def _aligned(text: str, wide: int) -> str:
    """Words in a column: to the right of one so wide, to the left of one less than none."""
    return f"{text:>{wide}}" if wide > 0 else f"{text:<{-wide}}"


def _after(ones: list[str], one: str) -> str:
    """The one after one, round the end."""
    return ones[(ones.index(one) + 1) % len(ones)]


def _app(widget: Widget) -> App[Any]:
    """The interface a widget is drawn in."""
    return cast("App[Any]", widget.app)  # pyright: ignore[reportUnknownMemberType]


def _laid_out(daemon: str, name: str) -> tuple[_Timeline, Laid]:
    """One epic's timeline, as the daemon that holds it lays it out, and read for drawing."""
    document = dict(_rpc(daemon, "runs.timeline", {"name": name}, seconds=_READING))
    return _Timeline(daemon, name, document), Laid(document)
