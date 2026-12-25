"""An environment's terminals as a pane beside the log: an emulator drawn in it, typed into."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pyte
from rich.markup import escape
from rich.style import Style
from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from hmz.tui import humanfia
from hmz.tui._internal.words import t

from .model import _decoded, _encoded
from .panes import Pane
from .reach import Credit, Escape, Viewing
from .sheets import Sure

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any, ClassVar

    from textual import events
    from textual.app import App, ComposeResult

    from .reach import Desk, Reach

__all__ = ["TerminalPane", "Tty"]


# -- The terminal in a pane ---------------------------------------------------------------------

#: What each key that is not a character is to a terminal.
_SENT = {
    "enter": "\r",
    "tab": "\t",
    "shift+tab": "\x1b[Z",
    "backspace": "\x7f",
    "escape": "\x1b",
    "up": "\x1b[A",
    "down": "\x1b[B",
    "right": "\x1b[C",
    "left": "\x1b[D",
    "home": "\x1b[H",
    "end": "\x1b[F",
    "insert": "\x1b[2~",
    "delete": "\x1b[3~",
    "pageup": "\x1b[5~",
    "pagedown": "\x1b[6~",
    "f1": "\x1bOP",
    "f2": "\x1bOQ",
    "f3": "\x1bOR",
    "f4": "\x1bOS",
    "f5": "\x1b[15~",
    "f6": "\x1b[17~",
    "f7": "\x1b[18~",
    "f8": "\x1b[19~",
    "f9": "\x1b[20~",
    "f10": "\x1b[21~",
    "f11": "\x1b[23~",
    "f12": "\x1b[24~",
}

#: How many hundredths of a second a terminal waits to be laid out before it is opened.
_LAID_OUT = 100

#: The arrows and their like, which a terminal in application mode is sent differently.
_CURSOR = frozenset({"up", "down", "right", "left", "home", "end"})

#: The mode a program sets to be sent them so (DECCKM), as the emulator keeps private modes.
_APPLICATION = 1 << 5

#: The emulator's names for the colours that are not Rich's.
_HUES = {"brown": "yellow", "brightbrown": "bright_yellow"}

#: How long a colour written as its red, green and blue is.
_HEX = 6


def _hue(name: str) -> str | None:
    """One of the emulator's colours, as Rich names it; None for the terminal's own."""
    if name == "default":
        return None
    if name in _HUES:
        return _HUES[name]
    if name.startswith("bright"):
        return f"bright_{name.removeprefix('bright')}"
    if len(name) == _HEX and all(one in "0123456789abcdefABCDEF" for one in name):
        return f"#{name}"
    return name


@functools.cache
def _cell(
    fg: str,
    bg: str,
    *,
    bold: bool,
    italics: bool,
    underscore: bool,
    reverse: bool,
) -> Style:
    """The style of one cell of the emulator's screen."""
    try:
        return Style(
            color=_hue(fg),
            bgcolor=_hue(bg),
            bold=bold or None,
            italic=italics or None,
            underline=underscore or None,
            reverse=reverse or None,
        )
    except Exception:  # noqa: BLE001 -- a colour Rich has no name for: the terminal's own
        return Style(bold=bold or None, reverse=reverse or None)


class Tty(Widget, can_focus=True):
    """One terminal of an environment, drawn in a pane and typed into while it has the keys.

    What the terminal prints is read by a terminal emulator and drawn as its screen; every
    key pressed while this has the keys is the terminal's, but for `~.` after a newline,
    which gives the keys back and leaves it running, as it does in the shell `/env` hands
    the whole screen to.
    """

    DEFAULT_CSS = """
    Tty { height: 1fr; }
    """

    class Left(Message):
        """`~.` was typed: the keys are to go back to the pane."""

    class Opened(Message):
        """The terminal is open, and which it is is known."""

        def __init__(self, tty: Tty) -> None:
            """Says which.

            Args:
              tty: What draws it.
            """
            super().__init__()
            self.tty = tty

    class Ended(Message):
        """The terminal ended, or could not be opened."""

        def __init__(self, tty: Tty) -> None:
            """Says which.

            Args:
              tty: What drew it.
            """
            super().__init__()
            self.tty = tty

    def __init__(self, desk: Desk, term: str = "") -> None:
        """Draws one terminal.

        Args:
          desk: The environment.
          term: The terminal to come back to, or "" to open a new one.
        """
        super().__init__()
        self._desk = desk
        #: The terminal, or "" until a new one is open.
        self.term = term
        #: How it ended, as it is said in the pane, or "" while it runs.
        self.ended = ""
        emulator = cast("Any", pyte)
        self._screen: Any = emulator.Screen(80, 24)
        self._stream: Any = emulator.ByteStream(self._screen)
        # What a program asks the terminal -- where the cursor is -- is answered as typed.
        self._screen.write_process_input = self._answers
        self._escape = Escape()
        self._credit = Credit()
        self._typed: asyncio.Queue[bytes] = asyncio.Queue()
        #: What was told of terminals before this one was known, or None once it is.
        self._early: list[tuple[dict[str, Any], bool]] | None = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._viewing = Viewing(self._told, term)
        self._stops: Callable[[], None] = lambda: None
        #: Each row as it was drawn last, the size they were drawn at, and where the cursor was.
        self._rows: dict[int, Text] = {}
        self._sized = (0, 0)
        self._cursor: tuple[int, int] | None = None

    @property
    def text(self) -> str:
        """What the terminal's screen shows, a line to a row, as plain text."""
        return "\n".join(one.rstrip() for one in self._screen.display)

    def _cells(self) -> tuple[int, int]:
        """How many columns and rows there are to draw in."""
        return self.size.width or 80, self.size.height or 24

    def on_mount(self) -> None:
        """Watches the terminal, and opens it once there is a size to open it at."""
        self._loop = asyncio.get_running_loop()
        self._stops = self._desk.reach.views(self._viewing)
        self.call_after_refresh(
            lambda: self.run_worker(self._attaches(), group="attach", exclusive=True)
        )

    def on_unmount(self) -> None:
        """Stops watching; the terminal keeps running, and what was drawn is acknowledged."""
        self._stops()
        if self.term and (rest := self._credit.rest()):
            threading.Thread(
                target=self._acked, args=(rest,), daemon=True, name="hmz-env-ack"
            ).start()

    def _acked(self, drawn: int) -> None:
        with contextlib.suppress(Exception):
            self._desk.reach.ask("env.term.ack", {"term": self.term, "bytes": drawn})

    async def _asks(self, method: str, /, **params: Any) -> dict[str, Any]:
        """Asks the host one thing of this terminal, which is named by itself alone."""
        return await asyncio.to_thread(
            self._desk.reach.ask, method, {"term": self.term, **params}
        )

    async def _attaches(self) -> None:
        """Opens the terminal, or comes back to it, then sends on what is typed, in order."""
        # Opened at the size it is drawn at, which is known once the pane has been laid out.
        for _ in range(_LAID_OUT):
            if self.size.width and self.size.height:
                break
            await asyncio.sleep(0.01)
        cols, rows = self._cells()
        self._screen.resize(rows, cols)
        try:
            opened = await self._desk.asks(
                "env.term.open",
                cols=cols,
                rows=rows,
                **({"term": self.term} if self.term else {}),
            )
        except Exception as why:  # noqa: BLE001 -- refused, in the host's words
            self._stops()
            self._early = None
            self._ends(str(why))
            return
        self.term = self._viewing.term = str(opened.get("term") or self.term)
        self._draws(_decoded(opened.get("replay")), acked=True)
        early, self._early = self._early or [], None
        for message, acked in early:
            self._hears(message, acked)
        self.post_message(self.Opened(self))
        if self._cells() != (cols, rows):
            # Made another size while it was being opened, which nothing was told of.
            cols, rows = self._cells()
            with contextlib.suppress(Exception):
                await self._asks("env.term.resize", cols=cols, rows=rows)
        while True:
            data = await self._typed.get()
            while not self._typed.empty():
                data += self._typed.get_nowait()
            try:
                await self._asks("env.term.input", data=_encoded(data))
            except Exception as why:  # noqa: BLE001 -- refused: said where it would print
                self._draws(f"\r\n{why}\r\n".encode(), acked=True)

    def _told(self, message: dict[str, Any], acked: bool) -> None:  # noqa: FBT001
        """Takes a terminal's message on whatever thread, and hands it to the interface's."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._hears(message, acked)
        else:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._hears, message, acked)

    def _hears(self, message: dict[str, Any], acked: bool) -> None:  # noqa: FBT001
        if self._early is not None:
            self._early.append((message, acked))
            return
        if message.get("term") != self.term or self.ended:
            return
        if message.get("type") == "term_exit":
            status = message.get("status")
            self._ends(
                t("[exited]")
                if status is None
                else t("[exited with status {status}]", status=status)
            )
        elif message.get("type") == "term":
            self._draws(_decoded(message.get("data")), acked=acked)

    def _draws(self, data: bytes, *, acked: bool) -> None:
        """Has the emulator read what was printed, and acknowledges it once enough is."""
        if not data:
            return
        self._stream.feed(data)
        self.refresh()
        if not acked and (drawn := self._credit.took(len(data))) and self.is_attached:
            self.run_worker(
                self._asks("env.term.ack", bytes=drawn),
                group="ack",
                exit_on_error=False,
            )

    def _ends(self, said: str) -> None:
        """Says how the terminal ended where it would have printed, and tells the pane."""
        self.ended = said
        self._stream.feed(f"\r\n{said}\r\n".encode())
        self.refresh()
        self.post_message(self.Ended(self))

    def _answers(self, data: str) -> None:
        self._typed.put_nowait(data.encode())

    def types(self, data: bytes) -> None:
        """Types into the terminal, but for `~.` after a newline, which leaves it.

        Args:
          data: What was typed, as a terminal is sent it.
        """
        sent, leaves = self._escape.typed(data)
        if sent and not self.ended:
            self._typed.put_nowait(sent)
        if leaves:
            self.post_message(self.Left())

    def on_key(self, event: events.Key) -> None:
        """Sends the key to the terminal, and to nothing else."""
        event.stop()
        event.prevent_default()
        key = event.key
        if key in _SENT:
            sent = _SENT[key]
            if key in _CURSOR and _APPLICATION in self._screen.mode:
                sent = sent.replace("[", "O")
        elif event.character:
            sent = event.character
        elif key.startswith("ctrl+") and len(key) == len("ctrl+a"):
            sent = chr(ord(key[-1]) & 0x1F)
        else:
            return
        self.types(sent.encode())

    def on_paste(self, event: events.Paste) -> None:
        """Types what was pasted."""
        event.stop()
        self.types(event.text.encode())

    def on_resize(self, _: events.Resize) -> None:
        """Makes the terminal the size it is drawn at."""
        cols, rows = self._cells()
        if (cols, rows) == (self._screen.columns, self._screen.lines):
            return
        self._screen.resize(rows, cols)
        self.refresh()
        if self.term and not self.ended and self._early is None:
            self.run_worker(
                self._asks("env.term.resize", cols=cols, rows=rows),
                group="size",
                exclusive=True,
                exit_on_error=False,
            )

    def on_focus(self) -> None:
        """Draws the cursor, now that what is typed goes here."""
        self.refresh()

    def on_blur(self) -> None:
        """Stops drawing it."""
        self.refresh()

    def render(self) -> Text:
        """The emulator's screen, the cursor drawn where the keys are here.

        A row is drawn again only where the emulator says it changed, or the cursor came to
        it or left it; the others are as they were drawn last.
        """
        screen = self._screen
        cursor: tuple[int, int] | None = (
            (int(screen.cursor.y), int(screen.cursor.x))
            if self.has_focus and not screen.cursor.hidden and not self.ended
            else None
        )
        size = (int(screen.columns), int(screen.lines))
        if size != self._sized:
            self._sized, self._rows = size, {}
        stale = {int(one) for one in screen.dirty}
        screen.dirty.clear()
        for one in (cursor, self._cursor):
            if one is not None:
                stale.add(one[0])
        self._cursor = cursor
        for y in stale:
            self._rows.pop(y, None)
        drawn = Text(no_wrap=True, end="")
        for y in range(size[1]):
            row = self._rows.get(y)
            if row is None:
                row = self._rows[y] = self._row(y, cursor)
            drawn.append_text(row)
            if y < size[1] - 1:
                drawn.append("\n")
        return drawn

    def _row(self, y: int, cursor: tuple[int, int] | None) -> Text:
        """One row of the emulator's screen, a run of cells of one style at a time."""
        cells = self._screen.buffer[y]
        row = Text(no_wrap=True, end="")
        run: list[str] = []
        held: Style | None = None
        for x in range(self._screen.columns):
            char = cells[x]
            style = _cell(
                char.fg,
                char.bg,
                bold=bool(char.bold),
                italics=bool(char.italics),
                underscore=bool(char.underscore),
                reverse=bool(char.reverse) != ((y, x) == cursor),
            )
            if style is not held:
                if run and held is not None:
                    row.append("".join(run), held)
                run, held = [], style
            # The second cell of a wide character holds nothing, and takes no column.
            run.append(str(char.data))
        if run and held is not None:
            row.append("".join(run), held)
        return row


@dataclass
class _Tab:
    """One terminal of the pane: which it is, what it is called, and what draws it."""

    term: str
    title: str
    tty: Tty | None = None


class _Tabs(Static, can_focus=True):
    """The row of terminals, which has the keys while no terminal does."""

    DEFAULT_CSS = """
    _Tabs { height: auto; padding: 0 1; color: $text-muted; }
    """


class TerminalPane(Pane):
    """An environment's terminals beside the log, as tabs: one drawn, and typed into."""

    PAGE: ClassVar = "shell"
    NONE: ClassVar = "No terminal in this environment"

    DEFAULT_CSS = """
    TerminalPane > #pane-ttys { height: 1fr; }
    """
    BINDINGS: ClassVar = [
        Binding("enter", "into", "Type in", show=False),
        Binding("left", "step(-1)", "Previous", show=False),
        Binding("right", "step(1)", "Next", show=False),
        Binding("n", "new", "New terminal", show=False),
        Binding("x", "close", "Close terminal", show=False),
    ]

    def __init__(self, reach: Reach, host: App[Any]) -> None:
        """Makes the pane.

        Args:
          reach: The host.
          host: The interface.
        """
        super().__init__(reach, host)
        self._tabs: list[_Tab] = []
        self._at = 0

    @property
    def tty(self) -> Tty | None:
        """What draws the terminal shown, or None where there is none."""
        return self._tabs[self._at].tty if self._at < len(self._tabs) else None

    def body(self) -> ComposeResult:
        """The row of terminals, and under it the one shown."""
        yield _Tabs(id="pane-tabs")
        yield Vertical(id="pane-ttys")

    def keys(self) -> list[tuple[str, str]]:
        """`~.` while a terminal has the keys, which takes every other; else the row's."""
        tty = self.tty
        if tty is not None and tty.has_focus:
            return [("~.", "Leave terminal")]
        return [
            ("enter", "Type in"),
            ("left", "Previous"),
            ("right", "Next"),
            ("n", "New terminal"),
            ("x", "Close terminal"),
            *super().keys(),
        ]

    def nothing(self) -> str:
        """That no terminal is open, where none is."""
        return "" if self._tabs else t("No terminal is open here.")

    def aim(self) -> Widget:
        """The terminal shown, while it runs; else the row of terminals."""
        tty = self.tty
        return (
            tty if tty is not None and not tty.ended else self.query_one("#pane-tabs")
        )

    def opened(self) -> None:
        """Lists the terminals of the environment now shown, and opens one where none runs."""
        for tab in self._tabs:
            if tab.tty is not None:
                tab.tty.remove()
        self._tabs, self._at = [], 0
        self._draws_tabs()
        if self._desk is not None:
            self.run_worker(self._reads(first=True), group="list", exclusive=True)

    def freshens(self) -> None:
        """Reads which terminals run again: one may have been opened or ended elsewhere."""
        self.run_worker(self._reads(), group="list", exclusive=True)

    async def _reads(self, *, first: bool = False) -> None:
        """Reads which terminals run in the environment, and what each is called."""
        desk = self._desk
        if desk is None:
            return
        try:
            listed = await desk.asks("env.term.list")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        if self._gone(desk):
            return
        alive = {
            str(one.get("term")): str(one.get("title") or one.get("term"))
            for one in listed.get("terms") or ()
            if one.get("alive", True) and one.get("env", desk.id) == desk.id
        }
        shown = self._tabs[self._at] if self._at < len(self._tabs) else None
        # One ended elsewhere that was never drawn here has nothing to show: its tab goes.
        self._tabs = [
            tab
            for tab in self._tabs
            if tab.tty is not None or not tab.term or tab.term in alive
        ]
        for tab in self._tabs:
            tab.title = alive.pop(tab.term, tab.title)
        self._tabs += [_Tab(term, title) for term, title in alive.items()]
        self._at = self._tabs.index(shown) if shown in self._tabs else 0
        if first:
            within = self.has_focus_within
            if self._tabs:
                await self._shows(0)
            else:
                await self._adds()
            if within:
                self.focus()
        self._draws_tabs()
        self.draws()

    async def _adds(self) -> None:
        """Opens a new terminal in a tab of its own, and shows it."""
        self._tabs.append(_Tab("", t("Terminal")))
        await self._shows(len(self._tabs) - 1)

    async def _shows(self, at: int) -> None:
        """Shows one terminal, opening or coming back to it the first time it is shown."""
        desk = self._desk
        if desk is None or not self._tabs:
            return
        self._at = at % len(self._tabs)
        tab = self._tabs[self._at]
        for other in self._tabs:
            if other.tty is not None:
                other.tty.display = other is tab
        if tab.tty is None:
            tab.tty = Tty(desk, tab.term)
            await self.query_one("#pane-ttys", Vertical).mount(tab.tty)
        self._draws_tabs()
        self.draws()

    def _draws_tabs(self) -> None:
        row = self.query_one("#pane-tabs", _Tabs)
        held = row.has_focus
        parts: list[str] = []
        for at, tab in enumerate(self._tabs):
            ended = f" {t('[exited]')}" if tab.tty is not None and tab.tty.ended else ""
            said = escape(f"{at + 1} {tab.title}{ended}")
            if at == self._at:
                said = f"[b {'reverse ' if held else ''}$primary] {said} [/]"
            else:
                said = f" {said} "
            parts.append(said)
        row.update(f"[$hmz-line-strong]{humanfia.BAR}[/]".join(parts) or t("Terminals"))

    def on_descendant_focus(self, _: events.DescendantFocus) -> None:
        """Draws the row as having the keys or not, and says the keys."""
        self._draws_tabs()
        self.draws()

    def on_descendant_blur(self, _: events.DescendantBlur) -> None:
        """Draws the row again once the keys have settled somewhere."""
        self.call_after_refresh(self._draws_tabs)
        self.call_after_refresh(self.draws)

    @on(Tty.Left)
    def _left(self, event: Tty.Left) -> None:
        event.stop()
        self.query_one("#pane-tabs").focus()

    @on(Tty.Opened)
    def _named(self, event: Tty.Opened) -> None:
        event.stop()
        for tab in self._tabs:
            if tab.tty is event.tty:
                tab.term = event.tty.term
        self.run_worker(self._reads(), group="list", exclusive=True)

    @on(Tty.Ended)
    def _ended(self, event: Tty.Ended) -> None:
        event.stop()
        if event.tty.has_focus:
            self.query_one("#pane-tabs").focus()
        self._draws_tabs()
        self.draws()

    def action_into(self) -> None:
        """Gives the keys to the terminal shown."""
        tty = self.tty
        if tty is not None and not tty.ended:
            tty.focus()

    def action_step(self, by: int) -> None:
        """Shows the terminal before or after the one shown."""
        if len(self._tabs) > 1:
            self.run_worker(self._shows(self._at + by), group="show", exclusive=True)

    def action_new(self) -> None:
        """Opens another terminal, and gives it the keys."""
        self.run_worker(self._news(), group="show", exclusive=True)

    async def _news(self) -> None:
        if self._desk is None:
            return
        await self._adds()
        self.action_into()

    def action_close(self) -> None:
        """Closes the terminal shown, once a box has asked: what runs in it is ended."""
        if self._at < len(self._tabs):
            self.run_worker(self._closes(self._tabs[self._at]), group="do")

    async def _closes(self, tab: _Tab) -> None:
        desk = self._desk
        if desk is None:
            return
        running = tab.tty is None or not tab.tty.ended
        if running:
            sure = await self._host.push_screen_wait(
                Sure(
                    t("Close {name}? What runs in it is ended.", name=tab.title),
                    "",
                    t("Close terminal"),
                )
            )
            if sure != "yes":
                return
        if tab.term:
            try:
                await asyncio.to_thread(
                    desk.reach.ask, "env.term.close", {"term": tab.term}
                )
            except Exception as why:  # noqa: BLE001 -- said over the keys
                if running:
                    self.fails(why)
                    return
        if tab not in self._tabs:
            return
        if tab.tty is not None:
            await tab.tty.remove()
        self._tabs.remove(tab)
        self._said = ""
        if self._tabs:
            await self._shows(min(self._at, len(self._tabs) - 1))
        else:
            self._at = 0
        self.query_one("#pane-tabs").focus()
        self._draws_tabs()
        self.draws()
