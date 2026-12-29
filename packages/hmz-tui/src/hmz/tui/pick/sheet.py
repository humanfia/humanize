"""One question on a screen of its own (:class:`Sheet`), and the kinds every sheet is made from.

A list picked from (:class:`Picks`), a row's own menu opened on it with `m` (:class:`Acts`), and a
question that arrives in a box rather than being walked to (:class:`Popup`) -- with what each is
drawn and worked with: the stylesheets, the keys said under the list, the buttons over them
(:class:`Action`), and the way across the top, each step of which is a way back.
"""

from __future__ import annotations

import textwrap
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, cast, runtime_checkable
from weakref import WeakKeyDictionary, WeakSet

from rich.cells import cell_len
from rich.markup import escape
from textual import events, on, work
from textual.await_complete import AwaitComplete
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.geometry import Offset
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option
from textual.worker import (
    NoActiveWorker,
    get_current_worker,  # pyright: ignore[reportUnknownVariableType]
)

from hmz.tui._internal.words import t
from hmz.tui.dropdown import Dropdown, anchor
from hmz.tui.selecting import Choices

from .marks import _INFORCE, _LABEL, _UNREAD, _capitals, _shade, hinted

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import ClassVar

    from textual.app import App, ComposeResult
    from textual.screen import Screen
    from textual.signal import Signal
    from textual.widgets.button import ButtonVariant
    from textual.worker import Worker

    from .marks import Drop

__all__ = [
    "_ACT_ADD",
    "_ACT_AGAIN",
    "_ACT_DAEMON",
    "_ACT_DETECT",
    "_ACT_DONE",
    "_ACT_DOWNLOAD",
    "_ACT_DRIVERS",
    "_ACT_IMPORTS",
    "_ACT_NEWER",
    "_ACT_OLDER",
    "_ACT_REMOVE",
    "_ACT_SAVE",
    "_ACT_SCOPE",
    "_ACT_SPEAKS",
    "_ACT_UNSAVED",
    "_CHORD",
    "_CHORD_KEYS",
    "_CLIMBS",
    "_FINISH",
    "Action",
    "Acts",
    "Key",
    "Picks",
    "Popup",
    "Sheet",
    "_act",
    "_always",
    "_popup",
]


#: How every sheet is drawn, which is how `/settings` is: a screen of its own, the way here
#: across the top, the list in a box whose border says whether the keys are in it, the row
#: under the cursor filled rather than marked, and the buttons under it. Said as the default
#: of :class:`Sheet` rather than of each sheet, so that it is one rule for all of them and a
#: sheet that draws itself otherwise -- a box in the middle of the screen -- says only how.
_SHEET = """
Sheet { align: left top; background: $background; }
Sheet #sheet { width: 100%; height: 100%; padding: 1 2 0 2; }
Sheet #top { height: 1; width: 100%; }
Sheet #top .crumb { width: auto; color: $text-muted; }
Sheet #top .crumb:hover { color: $primary; text-style: underline; }
Sheet #top .crumb-sep { width: auto; color: $text-muted; }
Sheet #asked { width: auto; padding: 0; text-style: bold; color: $primary; }
Sheet #pending { width: 1fr; text-align: right; color: $warning; }
Sheet #about { width: 100%; padding: 0 0 1 0; color: $text-muted; }
Sheet #seek { display: none; border: heavy $primary; background: $background; }
/* A square frame ruled heavily, its title in capitals in the rule: quiet until the keys are
   in it, and then the colour of what has the keys. */
Sheet #choices {
    height: 1fr; max-height: 100%; padding: 0; background: $background;
    border: heavy $border-blurred; scrollbar-size: 1 1;
    border-title-color: $text-muted; border-title-style: bold; }
Sheet #choices:focus {
    border: heavy $primary; background-tint: $background 0%;
    border-title-color: $primary; }
Sheet #choices > .option-list--option-highlighted {
    background: $block-cursor-blurred-background;
    color: $block-cursor-blurred-foreground; text-style: none; }
Sheet #choices:focus > .option-list--option-highlighted {
    background: $block-cursor-background; color: $block-cursor-foreground;
    text-style: bold; }
Sheet #choices > .option-list--separator { color: $border-blurred; }
/* Where the pointer is, as a link is marked: the terminal's own colours have no shade of the
   background to fill a row with, so a theme's hover fill is nothing there. */
Sheet #choices > .option-list--option-hover { text-style: underline; }
/* As wide as the sheet, so that what is said under the list and the keys under that wrap
   onto a second row rather than running off the side of a narrow terminal: a key nobody can
   see is a key nobody has. */
Sheet #tuning { width: 100%; height: auto; padding: 0 1; }
Sheet #actions { width: 100%; height: auto; padding: 1 0 0 0; }
/* Flat planes, borderless in every state: the terminal's own colours give a button that
   cannot be pressed a tall border of its own, which would make the bar three rows high. The
   one that has the keys is the colour of what has the keys; the one to press -- what keeps,
   or what removes -- is the one thing in pink, whether or not the keys are on it. */
Sheet #actions Button {
    height: 1; min-width: 0; padding: 0 2; margin: 0 1 0 0; border: none !important;
    background: $block-cursor-blurred-background;
    color: $block-cursor-blurred-foreground; text-style: none; }
Sheet #actions Button:hover { text-style: underline; }
Sheet #actions Button:focus {
    background: $primary; color: $block-cursor-foreground; text-style: bold; }
Sheet #actions Button.-primary, Sheet #actions Button.-error {
    background: $accent; color: $block-cursor-foreground; }
Sheet #actions Button.-primary:focus, Sheet #actions Button.-error:focus {
    background: $accent; color: $block-cursor-foreground; text-style: bold; }
Sheet #actions Button:disabled {
    background: $background; color: $text-muted; text-opacity: 100%;
    text-style: none; }
Sheet #actions #spacer { width: 1fr; height: 1; }
Sheet #keys { width: 100%; height: auto; padding: 1 0 0 0; color: $text-muted; }
"""


#: The one question that is not a sheet: a box in the middle of the screen, over the menu it
#: is about rather than instead of it. A sheet is walked to and fills the screen; this
#: arrives, says one thing, and is answered in a keypress -- so it is drawn as the thing every
#: terminal draws that as, which is a bordered box with the question in it and its answers as
#: buttons. The parts a sheet has and this has no use for are taken away rather than left
#: blank. Said again by each box under its own name, as every rule in this file selects by the
#: name of the sheet it is about -- and a rule apiece, since only the last selector of a list is
#: scoped to the box.
_POPUP = """
#sheet { width: 66; max-width: 100%; height: auto; padding: 1 2; border: heavy $primary;
         background: $background; border-title-color: $primary;
         border-title-style: bold; }
#top { height: auto; }
#asked { width: 1fr; }
#about { padding: 0; }
#choices { display: none; }
#tuning { display: none; }
#pending { display: none; }
#spacer { display: none; }
"""


def _popup(name: str) -> str:
    """The box one question is drawn in, said under that question's own name.

    Args:
      name: The class of the question.

    Returns:
      Its stylesheet.
    """
    return f"{name} {{ align: center middle; background: transparent; }}\n{_POPUP}"


#: The arrows across, as the row of keys says them: along the buttons under a list, between
#: the lists a page is made of, and into what the row under the cursor opens and back out.
_ACROSS = "←/→"

#: The one chord left on any sheet, which breaks the line in the one row that takes a list of
#: them while it is being written: enter keeps what was written, so a line break needs a key
#: of its own. Two spellings because only one of them always arrives -- a terminal reports
#: shift+enter as itself only where it speaks a keyboard protocol that has a way to say so,
#: and `ctrl+j` is a line feed that arrives from every terminal there is.
_CHORD_KEYS = ("shift+enter", "ctrl+j")
_CHORD = "/".join(_CHORD_KEYS)


class Key(NamedTuple):
    """One key of a sheet and what it does, as the row of keys under the list says it.

    Attributes:
      key: The key, spelled as the terminal names it and in the case a keyboard has it in.
      does: What it does, in as few words as it takes. A row of keys is read at a glance
        while the eye is on the list above it, so `open` says what `to open the row under
        the cursor` says and takes a sixth of the width doing it.
    """

    key: str
    does: str


#: Where a search sends the cursor once letters have narrowed the list: its first row.
_FIRST = "\x1ffirst"


class Body(Vertical):
    """What a sheet is drawn down, which says when the terminal it is drawn in changed size.

    The list is as tall as the screen leaves it and scrolls, so the keys under it stay on a
    short terminal; but its rows are laid out across the width they are drawn in -- a line
    about a row wraps under itself -- so a sheet has to hear when that changes. Resize does
    not bubble, so nothing else would hear about it.
    """

    def on_resize(self) -> None:
        """Tells whoever is holding this column that it is a different size now."""
        sheet = self.screen
        if isinstance(sheet, Sheet):
            sheet.shortens()


def _act(key: str) -> str:
    """The id of the button an action is drawn as."""
    return f"act-{key}"


@runtime_checkable
class Crumbed(Protocol):
    """A screen that is a step of the way across the top of a menu opened over it.

    Every sheet is, and so is the monitor: a menu says which ones it was opened from, and a
    click on one goes back to it, as a breadcrumb on a web page does.
    """

    def crumb(self) -> str:
        """What it is called on the way across the top, as markup."""
        ...

    def crumbs(self) -> list[str]:
        """The levels of itself it is inside of now, outermost first, as markup."""
        ...


class _Crumb(NamedTuple):
    """One step of the way across the top of a menu: what it says, and where it goes back to.

    Attributes:
      said: What it says, as markup.
      screen: The menu it is a step of.
      depth: How far inside itself that menu is to be left, counting its own levels.
    """

    said: str
    screen: Screen[Any]
    depth: int


#: What the prompt is called, as the first step of the way across the top of a menu.
_HOME = "hmz"


class _Climb(NamedTuple):
    """A walk back along the way across the top of a menu, to one step of it.

    Attributes:
      to: The step it goes back to.
      left: The menus between still to be left on the way, the next of them first.
    """

    to: _Crumb
    left: list[Screen[Any]]


#: The walk back a click on the way across the top of a menu started, by interface. Kept
#: outside any one menu, because the walk is made by the menus between: each leaves in turn as
#: it comes back on top, as esc pressed on each would -- and only those, in that order, so
#: that a menu coming back on top for any other reason ends the walk rather than carrying it.
_CLIMBS: WeakKeyDictionary[App[Any], _Climb] = WeakKeyDictionary()


class Sheet[T](ModalScreen[T | None]):
    """One question on a screen of its own, drawn as `/settings` is and worked the same way.

    What answering it comes to is the sheet's own: a flow is a name, an agent is what it runs
    and where, and walking out without answering is None wherever it is asked. What is reached
    by picking something is opened with enter on the thing it is about and left on esc, rather
    than being a tab beside the list it was picked from: a tab between a list and the thing
    picked out of it reads as a view that was there all along, which hides that anything was
    picked at all.

    Every menu has the same keys, so that nothing about working one has to be learned again on
    the next: the arrows up and down walk the rows, enter opens the row under the cursor, esc
    steps back -- out of a row being written or a search first -- the arrows across go into
    what a row opens and back out again, as a file manager's do, or along the buttons, and
    backspace goes back up to the menu this one was opened from. Tab moves between the search
    box, the list and the buttons under it, and `/` opens the search where the list has one.
    Whatever a sheet does about its list rather than to one row of it is one of those buttons
    (:meth:`actions`), and every row, button and step of the way across the top is a click as
    well. A row whose value is one of a few has every one of them dropped under it by enter or
    a click (:mod:`hmz.tui.dropdown`); a row that is written is written where it stands: enter
    begins, typing changes it, enter keeps what it now says and esc puts back what it said.
    """

    DEFAULT_CSS = _SHEET
    # The arrows, enter and esc priority, so that they are taken in the order they were pressed:
    # a key the list under the cursor took for itself would be handled after one the sheet
    # took, and enter then an arrow pressed quickly would step on before the row was begun on.
    # Behind the letters typed before them, though, which come by way of the list: `_turn`.
    BINDINGS: ClassVar = [
        Binding("escape", "back", "back", show=False, priority=True),
        Binding("up", "walk(-1)", "up", show=False, priority=True),
        Binding("down", "walk(1)", "down", show=False, priority=True),
        Binding("enter", "enter", "open", show=False, priority=True),
        # Refused while something is being typed -- see :meth:`check_action` -- so that the
        # search box moves its own cursor with them.
        Binding("left", "across(-1)", "back", show=False, priority=True),
        Binding("right", "across(1)", "next", show=False, priority=True),
        # And these two not priority at all: the search box and a row being written take
        # them as typing before the sheet is asked. Backspace goes up a level, as it does in
        # a file manager and a browser.
        Binding("backspace", "up", "up", show=False),
        Binding("slash", "search", "search", show=False),
        # What the row under the cursor offers, as a click with the other button does on
        # the web page: a letter, so taken as typing wherever something is being typed.
        Binding("m", "menu", "menu", show=False),
    ]

    #: Which row the cursor was last drawn on. Putting the rows up moves the cursor, which
    #: asks for them to be put up again -- and the message saying so is posted rather than
    #: called, so a flag set around the drawing is already clear by the time it arrives. What
    #: breaks the loop is having nothing to do: the row is already drawn as the one it is on.
    _drawn: int | None = None
    #: How far in the column of values starts, which a list dropped under a row is dropped
    #: under.
    _values_at = 0
    #: What has been typed to narrow the list down. A list of every model of every CLI is
    #: longer than a screen, and a list you walk to the end of to find one thing is one you
    #: read rather than use -- so there is somewhere for the letters to go.
    _typed: str = ""
    #: Where the next search moved the cursor to -- see :meth:`_sought` -- or "" where it
    #: moved nothing.
    _seek = ""
    #: Whether the search box is open. Asked for rather than assumed, with `/` or its button:
    #: a sheet where typing always searched would be one where a stray letter quietly emptied
    #: the list.
    _searching = False
    #: Which row is being written, by its id, or "" while none is. Writing one is begun on
    #: purpose, with enter, so that walking past a row can never change it.
    _editing = ""
    #: What the sheet held before that row was begun on, which esc puts back.
    _before: object = None
    #: Whether this sheet has answered already. A key pressed twice before the first press
    #: has been handled is two answers to one question, and the second of them pops the sheet
    #: underneath this one -- which is a crash on the first start, where the question about
    #: reporting is the only thing on the stack.
    _answered = False
    #: What it answered with, in a tuple of its own, while something not opened from it is still
    #: over it: only the screen on top can close, so this one closes once that has gone.
    _late: tuple[Any] | None = None
    #: And whether a walk out of a row of this sheet is already open. The same two presses on
    #: a row that opens something rather than answering are two walks started, one stacked on
    #: the other -- and the second is answered by somebody who thought they were answering the
    #: first. See :meth:`opening`.
    _walking = False

    #: What the button that answers a form says, for a sheet that is one. The same word on
    #: every form, so that the way out of one is found where it was found on the last.
    DONE: ClassVar[str] = t("Done")

    #: Whether typing on a row that is written begins writing it, which a form's rows are:
    #: a letter on a sheet of questions can only be an answer, so the enter that used to
    #: begin one was a keypress spent saying so.
    TYPES: ClassVar[bool] = False

    #: The keys this sheet last said it had, as :meth:`_footed` drew them.
    _keyed: tuple[Key, ...] = ()
    #: What the line under the list says about the button with the focus, while that is what
    #: it says: what a sheet says there itself -- something wrong, something worth knowing --
    #: comes first.
    hinted = ""

    def __init__(self) -> None:
        """Starts with nothing drawn: no buttons, no keys, and nowhere it was opened from."""
        super().__init__()
        #: Every screen a walk out of this sheet has put up, which goes with it once it is
        #: answered: see :meth:`dismiss`.
        self._put_up: WeakSet[Screen[Any]] = WeakSet()
        #: What the sheet does about its list now, which the buttons under it are.
        self._acts: list[Action] = []
        #: The keys the sheet last said its list had, before where the focus is was said too.
        self._page_keys: tuple[Key, ...] = ()
        #: The way across the top as it was last drawn.
        self._crumbed: list[_Crumb] = []
        #: What the frame of the list is headed with now, as markup, or None before it is.
        self._headed: str | None = None
        #: How wide the screen was last drawn, which the rows are laid out across.
        self._width = 0

    def check_action(
        self,
        action: str,
        parameters: tuple[object, ...],  # noqa: ARG002 -- the same key, whatever it carries
    ) -> bool | None:
        """Whether one of this sheet's own keys is live now.

        The arrows across, backspace and `/` are the search box's own while it has the focus,
        and are not live while a row is being written either; and a search is started only
        where the list has one.

        Args:
          action: What the key would do.
          parameters: What it would do it with.

        Returns:
          Whether to run it. A binding refused here is one the key falls through.
        """
        typing = isinstance(self.focused, Input) or bool(self._editing)
        if action == "across":
            return not typing
        if action == "up":
            # Not on a row written where it stands either, which backspace is about to be
            # the first key of fixing.
            return not typing and not self._on_written()
        if action == "search":
            return not typing and self._searchable()
        if action == "menu":
            return not typing
        if action in ("walk", "enter"):
            return bool(self.query("#choices"))
        return True

    # -- Taking turns --------------------------------------------------------------------------

    class Turn(Message):
        """A key that does something here, on the way the letters typed before it are on."""

        def __init__(self, action: str, *given: object) -> None:
            """Initializes the message.

            Args:
              action: What the key does, as its binding names it.
              given: What it does it with.
            """
            super().__init__()
            self.action = action
            self.given = given

    #: What was typed and has not come to this sheet yet, and the keys waiting behind it.
    _coming: tuple[Message, ...] = ()

    def comes(self, message: Message) -> None:
        """Notes a message on its way here, where it is one a key after it waits behind.

        Args:
          message: The message.
        """
        if isinstance(message, (events.Key, events.Paste, Sheet.Turn)) and not any(
            one is message for one in self._coming
        ):
            self._coming += (message,)

    def post_message(self, message: Message) -> bool:
        """Queues a message, noting a key that comes straight here, no list having the keys.

        Args:
          message: The message.

        Returns:
          Whether it was queued.
        """
        queued = super().post_message(message)
        if queued:
            self.comes(message)
        return queued

    async def _dispatch_message(self, message: Message) -> None:
        """Handles a message, which is then no longer on its way."""
        try:
            await super()._dispatch_message(message)
        finally:
            self._coming = tuple(one for one in self._coming if one is not message)

    def _turn(self, action: str, *given: object) -> None:
        """Does what a key does, once every letter typed before it is in.

        The keys here are matched as the interface reads them, ahead of the letters of the
        same read of the terminal, which come by way of the list: done at once, an arrow
        would walk off a row before it was written, and enter keep it without its letters.

        Args:
          action: What the key does, as its binding names it.
          given: What it does it with.
        """
        if self._coming:
            turn = self.Turn(action, *given)
            self.comes(turn)
            (self.focused or self).post_message(turn)
        else:
            getattr(self, f"action_{action}")(*given)

    @on(Turn)
    def _takes_turn(self, event: Turn) -> None:
        """Does what a key that waited does, where it still does anything."""
        event.stop()
        if self.check_action(event.action, event.given):
            getattr(self, f"action_{event.action}")(*event.given)

    # Textual runs these before the `action_` of the same name, and for a key alone: what is
    # called here by name is done where it is called.
    def _action_back(self) -> None:
        self._turn("back")

    def _action_walk(self, by: int) -> None:
        self._turn("walk", by)

    def _action_enter(self) -> None:
        self._turn("enter")

    def _action_across(self, by: int) -> None:
        self._turn("across", by)

    # -- Walking -------------------------------------------------------------------------------

    def action_walk(self, by: int) -> None:
        """Walks the list, or comes back to it from the search box above it or the bar below.

        A row being written is kept first, as walking off it with the focus does: what was
        typed is what the row now says, and esc on it was the way to put it back.

        Args:
          by: One row down, or one up.
        """
        focus = self.focused
        listing = self.query_one("#choices", OptionList)
        if isinstance(focus, Input):
            if by > 0:
                self.set_focus(listing)
            return
        if isinstance(focus, Button):
            if by < 0 and listing.display:
                self.set_focus(listing)
            return
        if self._editing:
            self._keeps_writing()
        if by < 0:
            listing.action_cursor_up()
        else:
            listing.action_cursor_down()

    def action_enter(self) -> None:
        """Opens the row under the cursor, presses the button with the focus, or ends typing.

        On a row that is the row's own: it drops, begins or keeps it -- see :meth:`pressed`.
        """
        focus = self.focused
        if isinstance(focus, Input):
            self.set_focus(self.query_one("#choices", OptionList))
            return
        if isinstance(focus, Button):
            focus.press()
            return
        self.query_one("#choices", OptionList).action_select()

    def action_across(self, by: int) -> None:
        """Steps along the buttons, or into the row under the cursor and back out.

        Along the bar while a button has the focus, round its ends. On the list, right goes
        into what the row under the cursor opens and left comes back out to the menu this one
        was opened from, as they do in a file manager that lists what is in the folder beside
        the one it is in.

        Args:
          by: One on, or one back.
        """
        focus = self.focused
        if isinstance(focus, Button):
            shown = self._buttons()
            if focus in shown:
                self.set_focus(shown[(shown.index(focus) + by) % len(shown)])
            return
        if by < 0:
            if not self._on_written():
                self.action_up()
        elif self.enters(self.under()):
            self.action_enter()

    def action_up(self) -> None:
        """Goes back up to the menu this one was opened from, which is leaving this one.

        Nothing on a menu opened from nowhere but the prompt: up from there is out of menus
        altogether, which is esc's to do and says so.
        """
        if self._opened_from() is not None:
            self.leaving()

    def _on_written(self) -> bool:
        """Whether the focus is on the list and the row under its cursor is a written one."""
        focus = self.focused
        return (focus is None or focus.id == "choices") and self.editable(self.under())

    def enters(self, row: str) -> bool:
        """Whether a row opens a menu of its own, which the arrow right then goes into.

        Args:
          row: The row, by id.

        Returns:
          False, unless a sheet says otherwise.
        """
        del row
        return False

    def _buttons(self) -> list[Button]:
        """The buttons under the list that can be pressed now, in the order they stand."""
        return [
            one
            for one in self.query_one("#actions", Horizontal).query(Button)
            if one.display and not one.disabled
        ]

    def _settles_focus(self) -> None:
        """Puts the focus on the list, or on the bar where the list has nothing to land on.

        Which on a list with nothing in it is the button that adds the first thing. What a
        list was read for may come once the sheet is closed, and there is nothing left to
        put the focus on.

        At once, as every focus a sheet moves: `focus()` has the interface move it in turn
        with the keys, so on a busy one after a key pressed since, or after a list read since
        was looked at for where the focus is.
        """
        if not self._up():
            return
        listing = self.query_one("#choices", OptionList)
        filled = listing.display and any(not one.disabled for one in listing.options)
        self.set_focus(listing if filled else next(iter(self._buttons()), listing))

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        """Keeps a row being written that the focus left, and says the keys again.

        They are not the same on the list, the search box and the bar, and the row of keys
        says what they are where the focus is.

        Args:
          event: What the focus went to.
        """
        if self._editing and event.widget is not self.query_one("#choices"):
            self._keeps_writing()
        self._footed(*self._page_keys)

    # -- The way across the top ----------------------------------------------------------------

    def crumb(self) -> str:
        """What this sheet is called on the way across the top of a menu opened from it.

        Returns:
          Its question as it says it across its own top, unless it says something shorter.
        """
        return str(self.query_one("#asked", Label).content)

    def crumbs(self) -> list[str]:
        """The levels of itself this sheet is inside of now, for one that has levels.

        Returns:
          Nothing, unless a sheet says otherwise.
        """
        return []

    def climbs_to(self, depth: int) -> None:
        """Goes back out to one of this sheet's own levels, from a click on the way across.

        Args:
          depth: Which, counting from the outermost.
        """

    def _interface(self) -> App[None]:
        """The interface this sheet is drawn over, as every sheet here reaches it."""
        return cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )

    def _up(self) -> bool:
        """Whether this sheet is one of the interface's still, with what it draws on.

        A sheet closed is off the interface's stack at once, loses its widgets after that,
        and is detached only once they are gone: what waited on something off the event loop
        asks this before it draws, since being attached says nothing of the widgets. An
        interface that ends takes the widgets first, and its stack after.
        """
        if not self.is_attached:
            return False
        interface = self._interface()
        return interface.is_running and self in interface.screen_stack

    def _opened_from(self) -> Screen[Any] | None:
        """The menu this one was opened from, or None for one opened from the prompt."""
        stack = self._interface().screen_stack
        at = stack.index(self) if self in stack else 0
        below = stack[at - 1] if at else None
        return below if isinstance(below, Crumbed) else None

    def _trail(self) -> list[_Crumb]:
        """The way here: each menu this one was opened from, oldest first, and its own levels.

        From the prompt itself, where the walk began there: the way out of every menu at once,
        which is what esc pressed on each comes to -- and the one way out of a menu opened
        from the prompt that a pointer has.

        Returns:
          A step apiece, all of them ways back.
        """
        stack = self._interface().screen_stack
        made: list[_Crumb] = []
        for screen in reversed(stack[: stack.index(self)] if self in stack else []):
            if not isinstance(screen, Crumbed):
                if screen is stack[0]:
                    made.insert(0, _Crumb(_HOME, screen, 0))
                break
            levels = screen.crumbs()
            made[:0] = [
                *(_Crumb(said, screen, at) for at, said in enumerate(levels)),
                _Crumb(screen.crumb(), screen, len(levels)),
            ]
            if not isinstance(screen, Sheet):
                break  # the monitor, which was opened from the prompt
        return [*made, *(_Crumb(one, self, at) for at, one in enumerate(self.crumbs()))]

    def _draws_top(self) -> None:
        """Says where this is across the top, each step a way back, and whether it is holding.

        The labels are made the first time there are that many steps and kept after, hidden
        where there are fewer: one taken away and made again under the same name in the same
        breath is two of one name.
        """
        trail = self._trail()
        if [one.said for one in trail] != [one.said for one in self._crumbed]:
            top = self.query_one("#top", Horizontal)
            steps = list(top.query(".crumb").results(Label))
            between = list(top.query(".crumb-sep").results(Label))
            for at in range(len(steps), len(trail)):
                step = Label(id=f"crumb-{at}", classes="crumb")
                sep = Label(" \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} ")
                sep.add_class("crumb-sep")
                top.mount(step, sep, before="#asked")
                steps.append(step)
                between.append(sep)
            for at, (step, sep) in enumerate(zip(steps, between, strict=True)):
                step.display = sep.display = at < len(trail)
                if at < len(trail):
                    step.update(trail[at].said)
        self._crumbed = trail
        self._titled()
        self.query_one("#pending", Label).update(
            f"● {t('Unsaved')}" if self._holding() else ""
        )

    def _titled(self) -> None:
        """Writes what this is, in capitals, into the rule of the frame its list is drawn in."""
        asked = str(self.query_one("#asked", Label).content)
        if asked != self._headed:
            self._headed = asked
            self.query_one("#choices").border_title = _capitals(asked)

    def _holding(self) -> bool:
        """Whether anything is held that saving would land, which only a menu that holds says."""
        return False

    def on_click(self, event: events.Click) -> None:
        """Takes a click on a step of the way across the top as going back to it.

        Args:
          event: The click.
        """
        step = event.widget
        if step is None or not step.has_class("crumb"):
            return
        at = int(str(step.id).removeprefix("crumb-"))
        if at < len(self._crumbed):
            self._climbs(self._crumbed[at])

    def _climbs(self, to: _Crumb) -> None:
        """Goes back to one step of the way here, leaving each menu between as esc would.

        A menu between that is holding changes asks whether to save them, as leaving it any
        other way would; the walk back stops there, whatever is answered.

        Args:
          to: The step.
        """
        if to.screen is self:
            self.climbs_to(to.depth)
            return
        showing = self._interface()
        stack = showing.screen_stack
        between = stack[stack.index(to.screen) + 1 : stack.index(self)]
        _CLIMBS[showing] = _Climb(to, between[::-1])
        self._steps_up()

    def _steps_up(self) -> None:
        """Leaves, on the walk back to a step of the way here that is under this menu."""
        showing = self._interface()
        climb = _CLIMBS.get(showing)
        if climb is None:
            return
        if not climb.left and not isinstance(climb.to.screen, Sheet):
            # The monitor, which has no levels to be left at and no walk to carry on.
            del _CLIMBS[showing]
        self.closes()

    def on_screen_resume(self) -> None:
        """Carries a walk back to a step of the way here on, or ends it here.

        Carried on only by the next of the menus it has to leave, and only once that is the
        menu on top: what opened the one that just left may be about to open another.
        """
        showing = self._interface()
        climb = _CLIMBS.get(showing)
        if climb is None:
            return
        if climb.to.screen is self:
            del _CLIMBS[showing]
            self.climbs_to(climb.to.depth)
        elif climb.left and climb.left[0] is self:
            del climb.left[0]
            self.call_after_refresh(self._climbs_on)
        else:
            del _CLIMBS[showing]

    def _climbs_on(self) -> None:
        """Leaves on the walk back, where this is still the menu on top; else ends the walk."""
        if self.is_attached and self._interface().screen is self:
            self._steps_up()
        else:
            _CLIMBS.pop(self._interface(), None)

    # -- Rows that are changed where they stand ------------------------------------------------

    def editable(self, row: str) -> bool:
        """Whether a row is written where it stands rather than opened, which each sheet says.

        Args:
          row: The row, by id.

        Returns:
          True for one that enter begins writing.
        """
        del row
        return False

    def drops(self, row: str) -> bool:
        """Whether a row's values are dropped under it to be picked from, which each sheet says.

        Args:
          row: The row, by id.

        Returns:
          True for one that enter or a click drops its values under -- see :meth:`dropping`.
        """
        del row
        return False

    def dropping(self, row: str) -> Drop:
        """What a row whose values are dropped under it drops, which each sheet with one says.

        Args:
          row: The row, by id, one :meth:`drops` said is one.

        Returns:
          Its values, and which is in force.
        """
        raise NotImplementedError

    def dropped(self, row: str, picked: str) -> None:
        """Holds the value picked for a row, which each sheet with one says how to.

        Args:
          row: The row, by id.
          picked: The value, which is not the one that was in force.
        """

    def writes(self, row: str, event: events.Key) -> bool:
        """Types one key into a row being written.

        Args:
          row: The row, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        del row, event
        return False

    def held(self) -> object:
        """Everything a row of this sheet can be written to, as esc would put it back.

        Returns:
          Something :meth:`put_back` takes back, and that compares equal while nothing moved.
        """
        return None

    def put_back(self, was: object) -> None:
        """Puts back what :meth:`held` answered, which is esc while a row is being written.

        Args:
          was: What it answered.
        """

    def edited(self) -> None:
        """Says a row was changed and kept, which a menu holding changes takes note of."""

    def kept(self, row: str) -> None:
        """Says a row was kept, which a form answers by moving on to the next question.

        Args:
          row: The row, by id.
        """

    def written(self, row: str) -> bool:
        """Whether a row is one typing begins writing, which only a form's written rows are.

        Args:
          row: The row, by id.

        Returns:
          True for a row written where it stands on a sheet whose letters begin writing.
        """
        return self.TYPES and self.editable(row)

    def _keeps_writing(self) -> None:
        """Keeps what the row being written now says, as walking off it does."""
        self._editing = ""
        if self.held() != self._before:
            self.edited()
        self._fill()

    def pressed(self) -> bool:
        """Takes enter where it drops a row's values, or begins or ends writing it.

        Asked by the list before it picks the row under the cursor, whether enter was pressed
        or the row was clicked: enter on a row whose values are dropped under it drops them,
        enter on a row that is written begins writing it and does not pick it, and enter
        while one is being written keeps what it now says.

        Returns:
          True where that is what enter was, and the row is not to be picked.
        """
        if self._editing:
            row, self._editing = self._editing, ""
            if self.held() != self._before:
                self.edited()
            self.kept(row)
            self._fill()
            return True
        row = self.under()
        if row and self.drops(row):
            self._drops(row)
            return True
        if self.editable(row):
            self._editing, self._before = row, self.held()
            self._fill()
            return True
        return False

    def dropped_at(self) -> Offset:
        """Where the value of the row under the cursor starts, which its list drops under."""
        return anchor(self.query_one("#choices", OptionList)) + Offset(
            self._values_at, 0
        )

    @work
    async def _drops(self, row: str) -> None:
        """Drops every value a row can take under it, and holds the one picked.

        Esc, or a click off the list, picks nothing; picking the one in force changes nothing.

        Args:
          row: The row, by id.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            drop = self.dropping(row)
            picked = await showing.push_screen_wait(
                Dropdown(
                    drop.title,
                    drop.values,
                    drop.current,
                    at=self.dropped_at(),
                    cursor=drop.cursor,
                )
            )
        finally:
            self.opened()
        if picked is None or picked == drop.current:
            return
        # Said to be edited only where what is held moved, as a row written is: a form whose
        # edits throw away what was checked must not throw it away for nothing. A sheet that
        # holds nothing it can put back took a value other than the one in force, which is.
        before = self.held()
        self.dropped(row, picked)
        if before is None or self.held() != before:
            self.edited()
        self.kept(row)
        self._fill()

    def on_key(self, event: events.Key) -> None:
        """Takes a key as writing the row being changed, or as beginning to write it.

        Writing only once a row has been begun on, with enter -- or, on a form, with the first
        letter typed on one of its written rows: a list where typing always wrote is one where
        a stray letter changes something nobody meant to.

        Args:
          event: The key.
        """
        if self._editing:
            if self.writes(self._editing, event):
                event.prevent_default()
                event.stop()
                self._fill()
            return
        focus = self.focused
        row = self.under() if focus is None or focus.id == "choices" else ""
        if (
            row
            and self.written(row)
            and (event.key == "backspace" or (event.is_printable and event.character))
        ):
            # A letter on a written row of a form begins writing it, and is the first letter
            # of what is written: begun exactly as enter begins it, so esc puts it back.
            self._editing, self._before = row, self.held()
            self.writes(row, event)
            event.prevent_default()
            event.stop()
            self._fill()

    # -- Searching -----------------------------------------------------------------------------

    def _searchable(self) -> bool:
        """Whether the list is searched, which a sheet says with a button under it."""
        return self._acting(_ACT_SEARCH) is not None

    def _searches(self) -> Action:
        """The button a list is searched from, as `/` searches it."""
        return Action(
            _ACT_SEARCH,
            t("Search"),
            t("filter the list"),
            self.action_search,
        )

    def action_search(self) -> None:
        """Opens the box a search is typed into, above the list, and puts the letters there."""
        seek = self.query_one("#seek", Input)
        self._searching = True
        seek.display = True
        self.set_focus(seek)

    @on(Input.Changed, "#seek")
    def _seeks(self, event: Input.Changed) -> None:
        """Narrows the list to what has been typed, as it is typed.

        Args:
          event: What the box says now.
        """
        event.stop()
        self._typed = event.value
        # On the first thing found while there is something typed; where it was, once not.
        self._seek = _FIRST if event.value else ""
        if event.value:
            self.query_one("#choices", OptionList).highlighted = 0
            self._drawn = 0
        self._fill()

    def _clears_search(self) -> None:
        """Takes the search away, and the list back to all of itself, the cursor where it was."""
        seek = self.query_one("#seek", Input)
        with seek.prevent(Input.Changed):
            seek.value = ""
        seek.display = False
        self._searching, self._typed = False, ""
        self._fill()

    def _sought(self, items: Sequence[str]) -> str | None:
        """Where a search puts the cursor: on the first thing it found, once it found anything.

        Enter then takes the best of what is left, which is what somebody who typed a few
        letters of it was looking for.

        Args:
          items: The things listed, by id, as the search has narrowed them.

        Returns:
          The id of the row to land on -- which may be "", an answer like any other -- or None
          where the search moved nothing.
        """
        seek, self._seek = self._seek, ""
        if seek == _FIRST:
            return items[0] if items else ""
        return seek or None

    def fits(self, *fields: str) -> bool:
        """Whether a row is one of the ones still worth showing.

        Args:
          fields: Everything the row says, which is all of it that is searched: what a thing
            is called, and where it came from.

        Returns:
          True if what has been typed is spread through one of them in order, so that a few
          letters anywhere in a name find it -- nobody types a model id out to narrow a list
          of them. One of them rather than all of them run together, or a search would run
          off the end of the name it was narrowing to and finish itself in the word beside
          it: `chat` would find `flame_chase official`, which is a match nobody typed.
        """
        if not self._typed:
            return True
        wanted = self._typed.lower()
        for field in fields:
            looking, at = field.lower(), 0
            for letter in wanted:
                at = looking.find(letter, at) + 1
                if not at:
                    break
            else:
                return True
        return False

    def ranks(self, *fields: str) -> int:
        """How near a row that :meth:`fits` comes to what was typed, the nearest being least.

        A search finds by letters spread through a name, which is what makes a few of them
        enough -- and what makes a long name holding every letter of a short one a match for
        it. Left in the order the list came in, the model somebody typed out whole was found
        below one that merely held its letters: `claude-sonnet-5` under `claude-sonnet-4-5`.
        So what was typed is the name itself first, then the start of one, then a run of one,
        and only then letters spread through one; rows equally near keep the list's own order.

        Args:
          fields: Everything the row says, as :meth:`fits` was given it.

        Returns:
          0 for a field that is what was typed, 1 for one it opens, 2 for one it is inside of,
          and 3 for anything else -- which is every row, where nothing has been typed.
        """
        wanted = self._typed.lower()
        if not wanted:
            return 3
        looking = [field.lower() for field in fields]
        if wanted in looking:
            return 0
        if any(one.startswith(wanted) for one in looking):
            return 1
        if any(wanted in one for one in looking):
            return 2
        return 3

    # -- What is done about the list -----------------------------------------------------------

    def actions(self) -> list[Action]:
        """What this sheet does about its list rather than to one row of it, in its order.

        Drawn as the buttons under the list, the one that answers the menu -- saving it,
        answering a form -- last and apart at the far end.

        Returns:
          Nothing, unless a sheet says otherwise.
        """
        return []

    def _acting(self, key: str) -> Action | None:
        """The action of the sheet that a button is, by its key, or None for none."""
        return next((one for one in self._acts if one.key == key), None)

    def _pointed(self) -> Action | None:
        """The action of the button with the focus, or None where the focus is elsewhere."""
        focus = self.focused
        if not isinstance(focus, Button):
            return None
        return self._acting((focus.id or "").removeprefix("act-"))

    def _shows_bar(self) -> None:
        """Draws the actions the sheet said it has, as buttons in its order, and hides the rest.

        A button is made the first time a sheet asks for its action and kept after: a bar made
        again on every keystroke would be one that lost the focus of whoever was walking along
        it. The last stands apart at the far end where it is the one that answers the menu.
        """
        bar = self.query_one("#actions", Horizontal)
        spacer = bar.query_one("#spacer")
        order = [_act(one.key) for one in self._acts]
        for button in bar.query(Button):
            button.display = button.id in order
        apart = bool(self._acts) and self._acts[-1].variant == "primary"
        for one in self._acts:
            found = bar.query(f"#{_act(one.key)}")
            if found:
                button = found.first(Button)
            else:
                button = Button(one.label, id=_act(one.key), compact=True)
                if apart and one is self._acts[-1]:
                    bar.mount(button)
                else:
                    bar.mount(button, before=spacer)
            button.label = one.label[:1].upper() + one.label[1:]
            button.tooltip = one.about or None
            button.disabled = not one.able()
            button.variant = one.variant
        # Put in the sheet's order only where they are not in it already: this is drawn on
        # every keystroke, and a bar laid out again for nothing is a bar redrawn for nothing.
        wanted = [*order[:-1], "spacer", *order[-1:]] if apart else [*order, "spacer"]
        standing = [str(one.id) for one in bar.children if one.id in wanted]
        if standing != wanted:
            # Each after the one before it, which leaves them in order whatever order they
            # were in: the ones hidden between them are hidden.
            for at in range(1, len(wanted)):
                bar.move_child(
                    bar.query_one(f"#{wanted[at]}"),
                    after=bar.query_one(f"#{wanted[at - 1]}"),
                )
        bar.display = bool(self._acts)
        focus = self.focused
        if isinstance(focus, Button) and (not focus.display or focus.disabled):
            self._settles_focus()

    @on(Button.Pressed, "#actions Button")
    def _acted(self, event: Button.Pressed) -> None:
        """Does what the button pressed is for, as the sheet said.

        Args:
          event: The press.
        """
        event.stop()
        act = self._acting((event.button.id or "").removeprefix("act-"))
        if act is not None and act.able():
            act.does()

    # -- The keys ------------------------------------------------------------------------------

    def _footed(self, *keys: Key) -> None:
        """Draws the buttons and the way across the top, and says the keys, as things stand.

        Every sheet writes its row of keys here rather than building one of its own, because
        the rule that matters about it is a rule about the whole row: a key said once in the
        line about the sheet and again at the bottom is a key said twice, and a sheet that
        built its own row had no way of knowing it had done that. And every sheet calls this
        last of all as it puts its rows up, so that what is drawn round the list is drawn from
        what the list now is.

        Args:
          keys: This sheet's keys for its list, in the order they are reached for.
        """
        self._page_keys = keys
        self._acts = self.actions()
        self._shows_bar()
        self._draws_top()
        seek = self.query_one("#seek", Input)
        if seek.display and not self._searching:
            # Put away by the sheet rather than by esc -- a list turned to another of its
            # pages -- which takes the letters with it.
            with seek.prevent(Input.Changed):
                seek.value = ""
            seek.display = False
        # Kept as well as drawn, so that `no key twice on one sheet` is a thing a test can
        # read off the sheet rather than pick back out of a line of markup.
        self._keyed = self._keys_for(keys)
        self.query_one("#keys", Label).update(self.keys_line(self._keyed))
        self._hints()

    def _hints(self) -> None:
        """Says under the list what the button with the focus does, where nothing else is.

        What pointing at a button says is said for the keys as well: what answering a form
        will do is worth reading before it is done, whichever way it is about to be done.
        """
        tuning = self.query_one("#tuning", Label)
        now = str(tuning.content)
        mine = bool(self.hinted) and now == self.hinted
        act = self._pointed()
        if act is not None and act.about and (mine or not now):
            self.hinted = f"[$text-muted]{escape(act.about)}[/]"
            tuning.update(self.hinted)
        elif mine:
            self.hinted = ""
            tuning.update("")

    def _keys_for(self, keys: Sequence[Key]) -> tuple[Key, ...]:
        """What the keys do now, where the focus is: the list's, the search box's, or the bar's.

        While a row is being written that is writing it and nothing else. On the list, enter
        is what the row under the cursor is, and esc comes out of an open search before it
        leaves the sheet.

        Args:
          keys: The sheet's keys for its list.

        Returns:
          The keys, in the order they are reached for.
        """
        if self._editing:
            return (
                # The one chord, which only a row being written that takes a list has, and
                # the tab that finishes a path, which only a path being written has.
                *(one for one in keys if one.key in (_CHORD, _FINISH)),
                Key("enter", t("Keep")),
                Key("esc", t("Cancel")),
            )
        back = next((one for one in keys if one.key == "esc"), Key("esc", t("Back")))
        focus = self.focused
        if isinstance(focus, Input):
            return (Key("enter", t("To list")), Key("esc", t("Clear")))
        if isinstance(focus, Button):
            act = self._pointed()
            return (
                # What the button does, in its first word: `add`, `import`, `save`.
                Key("enter", act.label.split()[0].rstrip("…") if act else t("Press")),
                Key(_ACROSS, t("Move")),
                *(
                    (Key("tab", t("List")),)
                    if self.query_one("#choices").display
                    else ()
                ),
                back,
            )
        under = self.under()
        said = (
            t("Choose")
            if under and self.drops(under)
            else t("Edit")
            if under and self.editable(under)
            else None
        )
        listed = [one for one in keys if one.key != "esc"]
        if under and self.written(under):
            # Typing is what writes it, so typing is what the row of keys says: enter begins
            # it as well, which is the same thing done the long way round.
            listed = [
                Key("type", t("To edit")),
                *(one for one in listed if one.key != "enter"),
            ]
        elif said:
            listed = [
                Key("enter", said),
                *(one for one in listed if one.key != "enter"),
            ]
        if (
            under
            and all(hinted(one.does) != t("Menu") for one in listed)
            and self.menu() is not None
        ):
            listed.append(Key("m", t("Menu")))
        if self._searchable():
            listed.append(Key("/", t("Search")))
        if any(one.able() for one in self._acts):
            listed.append(Key("tab", t("Actions")))
        return (
            *listed,
            Key("esc", t("Clear search")) if self._searching else back,
        )

    def keys_line(self, keys: Sequence[Key]) -> str:
        """The keys with the key picked out from what it does, as a footer draws them.

        Args:
          keys: The keys, as :meth:`_footed` settled them.

        Returns:
          The row, as markup.
        """
        return "   ".join(
            f"[b $primary]{escape(one.key)}[/] {escape(hinted(one.does))}"
            for one in keys
        )

    # -- Drawing -------------------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        """The way here, the question, the search, the list, what it says, the bar, the keys.

        Every sheet is made of the same parts whether or not it uses them; the search box is
        taken away until a search is asked for.
        """
        with Body(id="sheet"):
            with Horizontal(id="top"):
                yield Label(id="asked")
                yield Label(id="pending")
            yield Label(id="about")
            yield Input(placeholder=t("Type to filter"), id="seek")
            yield Choices(id="choices")
            yield Label(id="tuning")
            with Horizontal(id="actions"):
                yield Static(id="spacer")
            yield Label(id="keys")

    def on_mount(self) -> None:
        """Asks, and puts the focus where there is something to do."""
        self._ask()
        self._settles_focus()

    def shortens(self) -> None:
        """Lays the rows out again across a screen that changed width.

        Nothing is shortened: the list is as tall as the screen leaves it, and scrolls.
        """
        width = self.size.width
        if width != self._width and self.query("#choices"):
            self._width = width
            self._fill()

    def _width_of(self, listing: OptionList) -> int:
        """How many cells across the list has to lay its rows out in."""
        return listing.scrollable_content_region.width or max(self.size.width - 6, 40)

    def action_back(self) -> None:
        """Puts back the row being changed, or comes out of the search, or leaves.

        A row being changed and a search are the two places esc has something to step back
        to: leaving from either would throw away the walk in as well as the wrong letters.
        """
        if self._editing:
            self.put_back(self._before)
            self._editing = ""
            self._fill()
            return
        if self._searching:
            self._clears_search()
            return
        self.leaving()

    def leaving(self) -> None:
        """What esc comes to once there is no search to leave, which is walking out.

        A sheet holding changes that have not been applied says something else here -- see
        :class:`hmz.tui.pick.form.Drafts` -- because walking out of one of those is a decision
        rather than a step back.
        """
        self.dismiss(None)

    def closes(self) -> None:
        """Leaves this sheet altogether, as the walk back along the way across the top does.

        Which is leaving, for a sheet with no levels of its own that esc would step out of
        first.
        """
        self.leaving()

    def _row(
        self,
        at: int,
        label: str,
        about: str,
        *,
        here: bool,
        inforce: bool,
        unread: bool = False,
    ) -> str:
        """One thing on a list: its name and what it is, as a row of `/settings` lays one out.

        Args:
          at: Which one it is, which a list with a cursor drawn on it has no use for.
          label: What it is called.
          about: The line about it, which is said quietly.
          here: Whether the cursor is on it.
          inforce: Whether it is the one already in force.
          unread: Whether it was told of and has not been opened since, dotted after its name.

        Returns:
          The row, as markup.
        """
        del at
        named = (
            f"[b]{escape(label)}[/]"
            + (f" {_shade('$success', _INFORCE, here=here)}" if inforce else "")
            + (f" {_shade('$accent', _UNREAD, here=here)}" if unread else "")
        )
        shown = cell_len(label) + (2 if inforce else 0) + (2 if unread else 0)
        pad = " " * max(1, _LABEL - shown)
        # Wrapped here rather than by the list, so that a second line starts under the first
        # rather than under the name: the column of what each thing is stays a column.
        starts = 1 + max(_LABEL, shown + 1)
        room = max(self._width_of(self.query_one("#choices", OptionList)) - starts, 20)
        lines = textwrap.wrap(about, room, break_on_hyphens=False) or [""]
        said = f"\n{' ' * starts}".join(
            _shade("$text-muted", line, here=here) for line in lines
        )
        return f" {named}{pad}{said}"

    def _setting(
        self,
        named: str,
        chip: tuple[str, int],
        about: str,
        *,
        here: bool,
        inforce: bool = False,
    ) -> str:
        """One row that is set to something, as a row of `/settings` lays one out.

        Its name, what it is set to at the far end of it -- so that what each row is set to is
        read down one column whatever the names are -- and the line about it under both.

        Args:
          named: What it is called.
          chip: What it is set to, as markup, and how many cells that takes -- see
            :func:`hmz.tui.pick.marks._chip`.
          about: The line about it, unescaped, or "" for none.
          here: Whether the cursor is on it, which is the row a list of its values is
            dropped under.
          inforce: Whether it is the one already in force, ticked after its name.

        Returns:
          The row, as markup.
        """
        width = self._width_of(self.query_one("#choices", OptionList))
        said, cells = chip
        shown = cell_len(named) + (2 if inforce else 0)
        pad = max(2, width - 2 - shown - cells)
        if here:
            self._values_at = 1 + shown + pad
        tick = f" {_shade('$success', _INFORCE, here=here)}" if inforce else ""
        first = f" [b]{escape(named)}[/]{tick}{' ' * pad}{said}"
        if not about:
            return first
        lines = textwrap.wrap(about, max(width - 4, 20), break_on_hyphens=False)
        return "\n".join(
            [first, *(f"   {_shade('$text-muted', line, here=here)}" for line in lines)]
        )

    def _card(
        self,
        icon: str,
        title: str,
        summary: str,
        blurb: str,
        *,
        here: bool,
        pending: bool = False,
    ) -> str:
        """One card of a menu's first screen: its mark, its name, what is in it, what it is for.

        As a phone's settings open on their categories, and as `/settings` and `/flow` both do.

        Args:
          icon: One cell that tells it from the others at a glance.
          title: What the page is called.
          summary: What is in it, in a few words, at the far end.
          blurb: What it is for, in a line under.
          here: Whether the cursor is on it.
          pending: Whether the page is holding a change that saving would land.

        Returns:
          The card, as markup.
        """
        width = self._width_of(self.query_one("#choices", OptionList))
        unsaved = f"● {t('Unsaved')}"
        said = f"{summary}  {unsaved}" if pending else summary
        pad = " " * max(2, width - 5 - cell_len(title) - cell_len(said))
        right = _shade("$text-muted", summary, here=here) + (
            f"  {_shade('$warning', unsaved, here=here)}" if pending else ""
        )
        return (
            f" {_shade('$primary', icon, here=here)}  "
            f"[b]{escape(title)}[/]{pad}{right}\n"
            f"    {_shade('$text-muted', blurb, here=here)}"
        )

    @on(OptionList.OptionHighlighted)
    def _moved(self, event: OptionList.OptionHighlighted) -> None:
        """Redraws, so the row the cursor moved to is drawn as the one it is on.

        Only when it has moved somewhere it was not already drawn: putting the rows up sets
        the cursor, which posts one of these, and redrawing on that would be one keypress and
        renders without end -- which is what a list that lags is.

        Args:
          event: Where the cursor is now.
        """
        if event.option_index == self._drawn:
            return
        self._drawn = event.option_index
        self._fill()

    def under(self) -> str:
        """What the cursor is on, by the id the row was put up under.

        Returns:
          The id, less the `=` a row whose answer may be the empty string carries, or "" for
          a list with nothing in it and for a cursor sitting on a heading.
        """
        listing = self.query_one("#choices", OptionList)
        at = listing.highlighted
        if at is None or not 0 <= at < listing.option_count:
            return ""
        return str(listing.get_option_at_index(at).id or "").removeprefix("=")

    def menu(self) -> tuple[str, list[Action]] | None:
        """What the row under the cursor offers, for `m`, which each sheet says for itself.

        The web page's menu on a click with the other button, as a sheet of its own: every
        list of things -- epics, flows, flowverses, daemons -- offers on one key whatever is
        done to the one under the cursor, so that nothing about one is a walk away.

        Returns:
          What the row is, as the sheet's question, and what it offers, in the order they
          stand -- or None for a sheet, or a row, that offers nothing.
        """
        return None

    @work
    async def action_menu(self) -> None:
        """Opens what the row under the cursor offers, and does the one taken."""
        offered = self.menu() if self.under() else None
        if offered is None or self.opening():
            return
        named, acts = offered
        acts = [one for one in acts if one.able()]
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            taken = await showing.push_screen_wait(Acts(named, acts))
        finally:
            self.opened()
        chosen = next((one for one in acts if one.key == taken), None)
        if chosen is not None:
            chosen.does()

    def copies(self, what: str) -> None:
        """Puts something on the clipboard, as the terminal lets it be.

        Args:
          what: What is copied.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        showing.copy_to_clipboard(what)

    def opening(self) -> bool:
        """Whether a walk out of this sheet is already open, so this press is a second at it.

        The list posts one message per keypress, so enter pressed twice before the first has
        been handled starts the walk twice: two sheets stacked on this one, and the second of
        them answered by somebody who believed they were answering the first. The first press
        is the one that counts, and the flag goes down when what it opened comes back.

        Returns:
          True where one is already open, which is a press to ignore, as is any on a sheet that
          has answered.
        """
        if self._walking or self._answered:
            return True
        self._walking = True
        return False

    def opened(self) -> None:
        """Says the walk is back, so the row is a row to press again."""
        self._walking = False

    def dismiss(self, result: T | None = None) -> AwaitComplete:
        """Answers the question, and only ever once.

        Two answers to one question is what enter pressed twice before the first press has
        been handled comes to: the list posts one message per press, both are handled, and
        the second pops the sheet underneath this one. On the first start, where the question
        about reporting is the only thing over the interface, that second pop is a crash.

        An answer that was waited for may come with something else over the sheet by then. What
        was opened from the sheet goes with it, unanswered: it was about what is answered now.
        Anything else, as a question the interface puts itself, is somebody's to answer first,
        and the sheet closes after it.

        Args:
          result: What the sheet is answered with.

        Returns:
          The waiting, as Textual's own does -- and a waiting on nothing for a second answer,
          there being nothing left to pop, and for one that closes later.
        """
        if self._answered:
            return AwaitComplete()
        self._answered = True
        self._late = (result,)
        return self._closes_late()

    def _closes_late(self) -> AwaitComplete:
        """Closes with what was answered, unless that was done or something is over it still.

        What was opened from it is taken down from the top, as far as there is nothing else.
        """
        stack = self._interface().screen_stack
        if self._late is None or self not in stack:
            return AwaitComplete()
        over = stack[stack.index(self) + 1 :]
        mine: list[Screen[Any]] = [self]
        for one in over:
            if any(
                one in cast("Sheet[Any]", under)._put_up  # noqa: SLF001
                for under in mine
                if isinstance(under, Sheet)
            ):
                mine.append(one)
        for one in reversed(over):
            if one not in mine:
                return AwaitComplete()
            if not one.is_mounted:
                # It cannot go yet: Textual would wait for it, and for no key again.
                one.call_later(self._tries_to_close)
                return AwaitComplete()
            sheet = cast("Sheet[Any]", one) if isinstance(one, Sheet) else None
            if sheet is not None and sheet._late is not None:  # noqa: SLF001
                sheet._closes_late()  # noqa: SLF001
            else:
                one.dismiss(None)
        (result,), self._late = self._late, None
        return super().dismiss(result)

    def _tries_to_close(self) -> None:
        """Closes late, with nothing for Textual to wait for, which it would in its own way."""
        self._closes_late()

    @on(events.Mount)
    def _heeds_put_up(self) -> None:
        """Has :meth:`_notes_put_up` told of every screen as it is put up."""
        changes = cast(
            "Signal[Screen[Any]]",
            self._interface().screen_change_signal,  # pyright: ignore[reportUnknownMemberType]
        )
        changes.subscribe(self, self._notes_put_up, immediate=True)

    def _notes_put_up(self, screen: Screen[Any]) -> None:
        """Notes a screen a walk out of this sheet has opened, by the worker that puts it up.

        And where this has answered, tries again to close, now that another screen is on top.
        A walk may read for long before it opens anything, and what the interface puts up
        meanwhile is not the sheet's.

        Args:
          screen: The screen that is on top now, which one put up is before it is mounted.
        """
        if self._late is not None:
            self.call_later(self._tries_to_close)
        try:
            worker = cast("Worker[Any]", get_current_worker())
        except NoActiveWorker:
            return
        if self._walking and worker.node is self and not screen.is_mounted:
            self._put_up.add(screen)

    def _fill(self) -> None:
        """Puts the choices up, which each sheet says for itself."""
        raise NotImplementedError

    def _ask(self) -> None:
        """Draws whatever is being asked for now, which each sheet says for itself."""
        raise NotImplementedError


def _always() -> bool:
    """True, for an action that can always be taken."""
    return True


class Action(NamedTuple):
    """One thing done about a sheet's list rather than to one thing on it: a button under it.

    What a sheet does about its list -- adding to it, bringing more into it, asking again what
    it is of, searching it, taking away what the sheet is about, answering it -- is said by the
    sheet as a list of these, in the order they stand, and the bar under the list is drawn from
    that list and nothing else.

    Attributes:
      key: What it is known by, which its button's id is made of: `act-<key>`.
      label: What its button says.
      about: What it does, said when the button is pointed at.
      does: What pressing it does.
      able: Whether it can be pressed now: a save with nothing to save cannot.
      variant: How its button is drawn: `primary` for the one that answers the menu, which
        stands last and apart at the far end, and `error` for one that takes something away.
    """

    key: str
    label: str
    about: str
    does: Callable[[], object]
    able: Callable[[], bool] = _always
    variant: ButtonVariant = "default"


#: What each button under a list is known by: words, because a button is not a row of the
#: list and its id cannot be taken for a name somebody chose.
_ACT_ADD, _ACT_SPEAKS, _ACT_IMPORTS = "add", "speaks", "imports"
_ACT_SEARCH, _ACT_SAVE, _ACT_DONE = "search", "save", "done"
#: Turning `/epics` between this directory and this machine, to another daemon's, and a page
#: newer or older.
_ACT_SCOPE, _ACT_DAEMON, _ACT_NEWER, _ACT_OLDER = "scope", "daemon", "newer", "older"
#: Downloading an epic out of a backup target.
_ACT_DOWNLOAD = "download"
#: Asking again what a list is of, naming an ssh host nobody saved, asking a daemon what it
#: has, and taking away what a sheet is about.
_ACT_AGAIN, _ACT_UNSAVED, _ACT_DETECT, _ACT_REMOVE = (
    "again",
    "unsaved",
    "detect",
    "remove",
)
#: Opening the env drivers a runtime may be written for, from the runtimes page.
_ACT_DRIVERS = "drivers"


#: The key that finishes a path being written, as it finishes one in a shell.
_FINISH = "tab"


class Picks(Sheet[str]):
    """A question that is only a list of named things, answered by picking one of them.

    Most of the sheets a row of another opens are that and nothing else -- which CLI, which
    account, which model -- and two lists drawn two ways would read as two different kinds of
    question. So the drawing is here, and each of them says only what it asks and what there
    is to choose between: the cursor opens on the one in force, and what is done about the
    list -- adding to it, asking again what it is of, searching it -- is a button under it.
    """

    #: The question at the top of the sheet, and the line under it saying what choosing one
    #: does. Every sheet of this shape says both for itself.
    asked = ""
    about = ""

    #: What the button under the list adds, in a word or two, for a list that is added to as
    #: well as picked from -- and "" for one that is only picked from, which has no button.
    adds = ""

    #: What the button that asks again what the list is of says, for a list that is read off
    #: something that can be asked again -- and "" for one that cannot.
    again = ""

    #: Whether the list is long enough to be searched, which gives it the button and the key.
    SEARCHES: ClassVar[bool] = True

    def __init__(self, current: str = "") -> None:
        """Initializes the choosing.

        Args:
          current: What is in force already, which is the row the tick goes against.
        """
        super().__init__()
        self._current = current
        self._rows: list[tuple[str, str, str]] | None = None

    def rows(self) -> list[tuple[str, str, str]]:
        """What there is to choose between, which each sheet says for itself.

        Returns:
          One `(what picking it answers with, what it is called, the line about it)` apiece,
          in the order to show them.
        """
        raise NotImplementedError

    def nothing(self) -> str:
        """What to say under the list where the list alone does not say it.

        Returns:
          The line, already escaped, or "" for a list that speaks for itself.
        """
        return ""

    def unread(self, answer: str) -> bool:
        """Whether a row is dotted as not yet read, which a list of things said in says.

        Args:
          answer: What picking the row answers with.

        Returns:
          False, for a list nothing is read in.
        """
        del answer
        return False

    def _ask(self) -> None:
        """Says what is being chosen, and puts the choices up."""
        # What the class says is a text, said in the language spoken now; what one sheet was
        # given holds what it is about -- a title somebody wrote -- and is said as it is.
        mine = vars(self)
        asked = self.asked if "asked" in mine else t(self.asked)
        about = self.about if "about" in mine else t(self.about)
        self.query_one("#asked", Label).update(asked)
        self.query_one("#about", Label).update(about)
        self._fill()

    def added(self) -> None:
        """Adds one more, for a list that is added to as well as picked from."""

    def asked_again(self) -> None:
        """Asks again what the list is of, for a list that can be."""

    def actions(self) -> list[Action]:
        """Adding one, asking again, and searching, for a list that does each."""
        return [
            *((Action(_ACT_ADD, t(self.adds), "", self.added),) if self.adds else ()),
            *(
                (Action(_ACT_AGAIN, t(self.again), "", self.asked_again),)
                if self.again
                else ()
            ),
            *((self._searches(),) if self.SEARCHES else ()),
        ]

    def _fill(self) -> None:
        """Puts the rows up, the cursor where it was, or on the one in force as it opens."""
        listing = self.query_one("#choices", OptionList)
        if self._rows is None:
            # Once: looking means reading a directory, and this is redrawn per keystroke.
            self._rows = self.rows()
        shown = sorted(
            (row for row in self._rows if self.fits(row[1], row[2])),
            key=lambda row: self.ranks(row[1], row[2]),
        )
        ids = [answer for answer, _, _ in shown]
        sought = self._sought(ids)
        was = (
            (self.under() if sought is None else sought)
            if listing.option_count
            else None
        )
        landing = (
            was
            if was in ids
            else self._current
            if was is None and self._current in ids
            else ids[0]
            if ids
            else ""
        )
        listing.set_options(
            [
                Option(
                    self._row(
                        seen,
                        label,
                        about,
                        here=answer == landing,
                        inforce=answer == self._current,
                        unread=self.unread(answer),
                    ),
                    # Every row answers with a string and "" is one of the answers, which an
                    # id of its own keeps tellable from a row that was never chosen.
                    id=f"={answer}",
                )
                for seen, (answer, label, about) in enumerate(shown)
            ]
        )
        listing.highlighted = ids.index(landing) if landing in ids else None
        self._drawn = listing.highlighted
        said = self.nothing()
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Choose")), Key("esc", t("Back")))

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Answers with what was picked.

        Args:
          event: What was chosen.
        """
        self.dismiss(str(event.option.id).removeprefix("="))


class Acts(Picks):
    """What one row of a list offers, opened on it with `m`: its menu, as a sheet."""

    SEARCHES: ClassVar = False

    def __init__(self, named: str, acts: Sequence[Action]) -> None:
        """Opens on one row's offers.

        Args:
          named: What the row is, said across the top.
          acts: What it offers, in the order they stand.
        """
        super().__init__()
        self.asked = escape(named)
        self._offers = list(acts)

    def rows(self) -> list[tuple[str, str, str]]:
        """Each offer, as its button would say it."""
        return [(one.key, one.label, one.about) for one in self._offers]

    def nothing(self) -> str:
        """That there is nothing to do with it, where there is not."""
        return "" if self._offers else t("no actions")


class Popup(Picks):
    """A question that arrived rather than one somebody walked to, answered with a button.

    Drawn as a box in the middle of the screen rather than as a sheet: a sheet is walked to
    and fills the screen, and this arrives over whatever was there, says one thing and is
    answered in a keypress. Its answers are buttons, as a dialog's are: the arrows move between
    them, enter or a click takes one, and esc or a click off the box takes none -- which each
    of these says the meaning of for itself.
    """

    #: None: two answers are read rather than narrowed.
    SEARCHES: ClassVar = False

    #: What esc is here, which is answering nothing: the third answer, said as what it does.
    ESC: ClassVar[str] = t("Back")

    #: The answer most often given, drawn as the one that answers a menu is, or "" for none.
    PRIMARY: ClassVar[str] = ""

    #: What the box is headed, in capitals, in the rule of its frame.
    HEADED: ClassVar[str] = t("Question")

    def _ask(self) -> None:
        """Says what is being asked, and takes back the line under it where there is none.

        A box is a question and its answers. The line about it is a row of the box paid for,
        so one with nothing in it is a blank row in the middle of the screen.
        """
        super()._ask()
        self.query_one("#about", Label).display = bool(self.about)

    def _trail(self) -> list[_Crumb]:
        """Nothing: a box over a menu is about that menu, which is still drawn under it."""
        return []

    def _titled(self) -> None:
        """Heads the box, in capitals, in the rule of its frame: it has no list to head."""
        self.query_one("#sheet").border_title = t(self.HEADED).upper()

    def actions(self) -> list[Action]:
        """The answers, each a button that answers with it."""
        return [
            Action(
                answer,
                label,
                about,
                partial(self.dismiss, answer),
                variant="primary" if answer == self.PRIMARY else "default",
            )
            for answer, label, about in self.rows()
        ]

    def _fill(self) -> None:
        """Puts the answers up, and says what esc is here."""
        self._footed(Key("esc", t(self.ESC)))

    def _keys_for(self, keys: Sequence[Key]) -> tuple[Key, ...]:
        """Enter, which takes the answer with the focus, and esc, which takes none.

        Args:
          keys: Esc, as this box says it.

        Returns:
          The keys: few, since the box is read in a second and its answers say themselves.
        """
        act = self._pointed()
        return (*((Key("enter", act.label.split()[0]),) if act else ()), *keys)

    def action_walk(self, by: int) -> None:
        """Moves between the answers, there being no list to walk.

        Args:
          by: One on, or one back.
        """
        self.action_across(by)

    def action_across(self, by: int) -> None:
        """Moves between the answers, round the ends.

        Args:
          by: One on, or one back.
        """
        shown = self._buttons()
        at = next((at for at, one in enumerate(shown) if one is self.focused), None)
        if shown:
            self.set_focus(shown[(at + by if at is not None else 0) % len(shown)])

    def on_click(self, event: events.Click) -> None:
        """Takes a click off the box as answering nothing, as esc is.

        Args:
          event: The click.
        """
        if event.widget is self:
            self.leaving()
