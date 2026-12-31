"""The prompt: the lines around the editor, the commands offered and refused there, and btw mode.

What is offered above the editor, and why each command can or cannot run now, which the rows of
the command table read; what is pinned above the prompt and said on the status line under it; the
keys; and btw mode, in which a line typed at the prompt is a side question asked of the session on
the screen. With the editor itself (:class:`Editor`) and the one table of commands.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import events, on
from textual.binding import Binding
from textual.content import Content
from textual.message import Message
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option

from hmz.tui.complete import Command, flow_names, hinted, offered, tagged
from hmz.tui.model.btw import Btw, Left
from hmz.tui.model.figures import short
from hmz.tui.model.watching import tallied
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.pick.agents import reads
from hmz.tui.pick.aichan import ai_scope
from hmz.tui.pick.flowsetup import called_as
from hmz.tui.settings import PAGES as _PAGES
from hmz.tui.words import t

from .state import _DOT, _OUTWORLDER, _RULE, _YOURS, _escaped, _State

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import ClassVar

    from hmz.tui.app import Humanize
    from hmz.tui.model.btw import FlowSnapshot

__all__ = [
    "_AGAIN",
    "_BY_NAME",
    "_COMMANDS",
    "_PREFERS",
    "_REFRESH",
    "_SAID",
    "_YOU",
    "Editor",
    "_Prompt",
    "_clipped",
    "_viewed",
]


#: How often the right-hand column and the status line are redrawn, in seconds.
_REFRESH = 0.5

#: How long the status line says that something was copied, in seconds. Long enough to be
#: read after a drag that ended somewhere else on the screen, and gone before it is mistaken
#: for a thing about the run.
_COPIED = 2.0

#: How many lines of what is waiting to be said are pinned above the prompt before the rest
#: is counted instead. A pin that grew without limit would push the transcript off the screen
#: to say that a lot is queued, which one line says. The stylesheet holds it to one row more
#: than this, for the line that does the counting.
_PINNED = 5

#: How narrow a terminal a pinned line is still given room in, so that the arithmetic below
#: cannot ask for a negative number of columns.
_NARROW = 20


def _viewed(kind: str) -> str:
    """How a view is said where a command is refused in it, which is saying where it works."""
    return {
        "monitor": t("the monitor"),
        "home": t("the home transcript"),
        "session": t("an agent's transcript"),
        "outworlder": t("an outworlder's transcript"),
    }[kind]


#: How long a second ctrl+c has to arrive in for the two to be one gesture. Long enough to
#: read the line that says what the next press does and then press it, and short enough that
#: a press minutes later is a first press rather than half of one nobody remembers making.
_AGAIN = 3.0

#: What stands for this interface's own person where somebody is named: no frontend's name.
_YOU = "\x00"


#: What `/prefer` takes, in the order it names them.
_PREFERS = ("native", "flow")


def _where() -> str:
    """The directory this is working in, as somebody reading a status line wants it.

    Read each time rather than kept: a flow is a Python file and may change directory under
    the interface, and the one thing this line must not do is name the wrong one.

    Returns:
      The path, with a home directory written as `~` -- the shortening every shell does, and
      the only one that shortens without losing anything.
    """
    here = Path.cwd()
    try:
        home = Path.home()
    except RuntimeError:
        return str(here)  # nobody's home directory, so nothing to shorten it against
    return str("~" / here.relative_to(home)) if here.is_relative_to(home) else str(here)


def _clipped(said: str, room: int) -> str:
    """One line of what is waiting, cut to a row rather than wrapped over several.

    Args:
      said: The line.
      room: How many columns there are for it.

    Returns:
      It, or as much of it as fits with an ellipsis where the rest was.
    """
    return said if len(said) <= room else said[: room - 1] + "…"


#: What Claude Code marks each thing on screen with, taken from its own source and its own
#: screen: `⏺` where it can and `●` everywhere else for anything the agent said or did, `❯`
#: for a line you typed and for the prompt itself, `⎿` under a tool for what it came back
#: with, and `✻` for the line that closes a turn.
_SAID = "⏺" if sys.platform == "darwin" else "●"


#: The frames Claude Code spins while a turn is running, and the words it spins them beside.
_SPINNER = ("·|·", "·/·", "·—·", "·\\·")


class Editor(TextArea):
    """The prompt: multi-line, but enter sends rather than breaking the line."""

    BINDINGS: ClassVar = [
        Binding("enter", "send", "send", priority=True),
        # Both, because only one of them always arrives. A terminal reports shift+enter as
        # itself only where it speaks the keyboard protocol that has a way to say so, and
        # sends a bare carriage return where it does not -- which is enter, and would send
        # the line. `ctrl+j` is a line feed, so it reaches here from any terminal there is.
        Binding("shift+enter", "newline", "newline", priority=True),
        Binding("ctrl+j", "newline", "newline", priority=True),
    ]

    class Sent(Message):
        """What was typed, now that it has been sent."""

        def __init__(self, text: str) -> None:
            """Initializes the message.

            Args:
              text: What was typed.
            """
            super().__init__()
            self.text = text

    class Enters(Message, bubble=False):
        """The enter, on its way back to the queue the keys pressed with it are in.

        The editor's own and nobody else's: what came of it is `Sent`, and this is only how
        it waits its turn behind them.
        """

    class Breaks(Message, bubble=False):
        """The line break, waiting its turn behind the keys that arrived with it.

        The same queue and for the same reason as `Enters`: a break applied ahead of the
        characters typed before it would put the line's end in the wrong place, and the enter
        that follows would send the two lines joined.
        """

    def action_send(self) -> None:
        """Puts the enter behind whatever else arrived in the same read of the terminal.

        Bound with priority, so Textual matches it on the application's pump -- which is
        ahead of the characters of that read, still queued at this editor. A terminal hands
        over everything that has arrived since it was last read, so a pasted line, or one a
        proxy writes in a single go, reaches here with the whole line still behind it. Acting
        now would act on an editor nothing has been typed into: the line would land in the
        prompt a moment later and the enter would be gone, which is a keypress to make again
        for a person and a command that silently did nothing for anything driving this.
        Posted rather than done, so what the handler reads is the characters of that read.
        Only those: a key a binding resolves -- backspace, delete -- is resolved on the
        application's pump too, so it lands ahead of this whatever order it was typed in.
        """
        self.post_message(self.Enters())

    @on(Enters)
    def _sends(self) -> None:
        """Takes what is offered, if anything is, and otherwise sends what is in the editor.

        Enter means over the offers what it means over any list: take the one under the
        cursor. What was typed goes when the offers are gone -- which is a line they have
        nothing more to add to, or esc, which puts them away. The line left showing about a
        finished command is not one of them: it is read, and enter sends what it is about.
        """
        listing = self.screen.query_one("#offers", OptionList)
        if listing.has_class("offering") and listing.highlighted is not None:
            whole = str(listing.get_option_at_index(listing.highlighted).id)
            # The list is filled from a message the application handles, so it can be a
            # keystroke behind the editor. An offer that no longer finishes what is typed is
            # not the one enter was pressed over, and the line goes as it stands instead.
            if whole in offered(self.text, _COMMANDS):
                self.take(whole)
                return
        said, self.text = self.text.strip(), ""
        # Sent empty as well: enter on an empty prompt opens the form a question waits on.
        self.post_message(self.Sent(said))

    def action_newline(self) -> None:
        """Breaks the line, which is what enter would do anywhere else.

        Behind the keys that arrived with it, exactly as `action_send` is: bound with
        priority and so matched ahead of them, and a break put in ahead of the characters
        typed before it is a line broken in the wrong place -- which the enter after it would
        then send.
        """
        self.post_message(self.Breaks())

    @on(Breaks)
    def _breaks(self) -> None:
        """Puts the break in, now that what was typed before it is in."""
        self.insert("\n")

    #: What is queued here and not handled yet that changes whether anything is typed, oldest
    #: first: True for what types, and False for an enter, which leaves the prompt empty.
    _coming: tuple[bool, ...] = ()

    @staticmethod
    def _types(message: Message) -> bool | None:
        """Whether a message types something here, or empties it; None where it does neither."""
        match message:
            case events.Key():
                return True if message.is_printable else None
            case events.Paste():
                return True if message.text else None
            case Editor.Breaks():
                return True
            case Editor.Enters():
                return False
            case _:
                return None

    def post_message(self, message: Message) -> bool:
        """Queues a message, remembering what it will do to what is typed.

        Args:
          message: The message.

        Returns:
          Whether it was queued.
        """
        queued = super().post_message(message)
        if queued and (types := self._types(message)) is not None:
            self._coming += (types,)
        return queued

    async def _dispatch_message(self, message: Message) -> None:
        """Handles a message, which is then no longer on its way."""
        try:
            await super()._dispatch_message(message)
        finally:
            if self._types(message) is not None:
                self._coming = self._coming[1:]

    @property
    def typed(self) -> bool:
        """Whether anything is typed here, the keys not handled yet included.

        What a key pressed now is judged by. The application matches the bindings of a key as
        it reads it, ahead of the keys of the same read, which are still queued here: `text`
        alone says that nothing is typed while a whole line is on its way.
        """
        return self._coming[-1] if self._coming else bool(self.text)

    #: What was typed and where the cursor stood when the offers were last worked out.
    offered_at: tuple[str, tuple[int, int]] = ("", (0, 0))

    @property
    def behind(self) -> bool:
        """Whether the offers above are of an earlier line than what is typed, or on its way.

        They are worked out by the application, from a message this sends it once the text
        has changed: a key that arrived with the letters is matched before that.
        """
        return bool(self._coming) or self.offered_at != (
            self.text,
            self.cursor_location,
        )

    #: Whether what is in the editor was put there by walking what was typed here before,
    #: rather than typed. Nothing is offered against it while that is so: a line walked to
    #: is a line that already exists, and a list opening over it would take the arrows that
    #: are walking it -- one step back through a command, and there is no step forward.
    #: Sticky, because the message saying the text changed is posted rather than called: a
    #: flag held only around the assignment is clear again by the time it arrives. The next
    #: key that is not an arrow is a key that is typing, and clears it.
    walking = False

    def check_consume_key(self, key: str, character: str | None = None) -> bool:
        """Whether a key is typing, which a space on an empty prompt under the monitor is not.

        There it opens the node under the cursor out, as the arrows walk the nodes: nothing
        has been typed for it to be the next character of. Anywhere else, and once anything
        is typed, it is a space.

        Args:
          key: The key.
          character: What it types, if anything.

        Returns:
          Whether this editor takes it, which keeps any binding of it from being matched.
        """
        if key == "space" and not self.typed and isinstance(self.screen, Monitoring):
            return False
        return super().check_consume_key(key, character)

    #: Whether the offers were put away with esc and nothing has been typed since, which is
    #: a list not to bring back when what it offers changes under it.
    dismissed = False

    async def _on_key(self, event: events.Key) -> None:
        """Gives tab and the arrows to the offers, but only while there are any.

        Bound here rather than on the application, and only when the list is showing: a key
        the offers are not using is the editor's, and a prompt of more than one line needs
        its arrows back. With nothing offered they walk what was typed here before, and only
        from the ends of what is being typed now -- up off the first line, down off the last
        -- so that a prompt of several lines is still moved around in. Tab reaches here only
        while there are offers to take, or may be: with none it is the interface's, which
        attaches to the next conversation with it.
        """
        if event.key in ("tab", "up", "down", "escape") and self.offered_at != (
            self.text,
            self.cursor_location,
        ):
            # Pressed in the same read as what was typed before it, which is in by now, and
            # the message that has the offers worked out from it still on its way.
            cast(
                "Humanize",
                self.app,  # pyright: ignore[reportUnknownMemberType]
            ).offers_anew(self)
        if event.key not in ("up", "down"):
            self.walking = False
        listing = self.screen.query_one("#offers", OptionList)
        if not listing.has_class("offering"):
            # textual types the property off the bare generic, so what it hands back is an
            # `App` of nothing in particular.
            showing = cast(
                "Humanize",
                self.app,  # pyright: ignore[reportUnknownMemberType]
            )
            if event.key == "tab" and showing.steps_back():
                event.prevent_default()
                event.stop()
                return
            # Out of btw mode, which is the one thing esc means while it is on; else back
            # from an epic followed on another daemon, to its list.
            if event.key == "escape" and (
                showing.leaves_btw() or showing.leaves_afar()
            ):
                event.prevent_default()
                event.stop()
                return
            if event.key in ("up", "down"):
                history = showing.history
                row, _ = self.cursor_location
                if event.key == "up" and row == 0:
                    said = history.back(self.text)
                elif event.key == "down" and row == self.document.line_count - 1:
                    said = history.forward()
                else:
                    return  # inside a prompt of more than one line, which is the editor's
                if said is None:
                    return  # nothing that way, so the key is the editor's as it always was
                event.prevent_default()
                event.stop()
                self.walking = True
                self.text = said
                self.move_cursor(self.document.end)
            return
        if event.key == "tab":
            event.prevent_default()
            event.stop()
            if listing.highlighted is not None:
                self.take(str(listing.get_option_at_index(listing.highlighted).id))
        elif event.key in ("up", "down"):
            event.prevent_default()
            event.stop()
            listing.action_cursor_down() if event.key == "down" else (
                listing.action_cursor_up()
            )
        elif event.key == "escape":
            event.prevent_default()
            event.stop()
            # Positional because textual's is: the class names follow it as *args.
            listing.set_class(False, "offering")  # noqa: FBT003
            self.dismissed = True

    def on_mouse_up(self) -> None:
        """Copies what was just dragged across in the editor, as everywhere else does.

        The editor selects for itself rather than letting the screen do it -- it holds a
        selection so that what is typed can be changed, not only read -- so the screen has
        nothing to copy after a drag in here, and this is the only place that knows there was
        one. A click rather than a drag leaves nothing selected, and copies nothing.
        """
        # textual types the property off the bare generic, so what it hands back is an
        # `App` of nothing in particular.
        cast(
            "Humanize",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        ).copied(self.selected_text)

    def take(self, whole: str) -> None:
        """Replaces the part being finished with what was offered for it.

        Args:
          whole: The offer, in full.
        """
        typed = self.text
        self.text = typed[: len(typed) - len(typed.split(" ")[-1])] + whole + " "
        self.move_cursor(self.document.end)


class _Prompt(_State):
    """The prompt: the lines around the editor, its commands, and btw mode."""

    def copied(self, text: str) -> None:
        """Puts something on the clipboard, and says on the status line that it went.

        By the escape a terminal takes for its clipboard, which is the only way to reach the
        clipboard of the machine somebody is sitting at while the interface runs on another
        one. Nothing else about it is ours: a terminal that will not take the escape is one to
        turn it on in, and holding shift while dragging is what every terminal keeps for
        itself.

        Args:
          text: What to copy, and "" for a gesture that came to nothing -- a click that
            landed on no text, an empty selection -- which is not a thing to say happened.
        """
        if not text:
            return
        self.copy_to_clipboard(text)
        self._copied = time.monotonic()
        self._draw()

    @on(TextArea.Changed)
    @on(TextArea.SelectionChanged)
    def _offer(self, event: TextArea.Changed | TextArea.SelectionChanged) -> None:
        """Offers whatever the line being typed could be finished with.

        Reconsidered when the cursor moves as well as when the text does: an offer made at
        the end of a line does not still stand once the cursor is back in the middle of it.
        Over whichever prompt it was typed at -- the log's or the monitor's, each of which
        has its offers above it.

        Args:
          event: What changed, which says which prompt it was.
        """
        # Once for one line: a key that came with it may have had them worked out already,
        # and have walked them or put them away since.
        if isinstance(editor := event.text_area, Editor) and editor.offered_at != (
            editor.text,
            editor.cursor_location,
        ):
            self.offers_anew(editor)

    def offers_anew(self, editor: Editor) -> None:
        """Offers what a prompt's line could be finished with, now that it is another line.

        Args:
          editor: The prompt.
        """
        editor.dismissed = False  # typed at since, so what esc put away is asked again
        self._offers_on(editor)

    def _offers_on(self, editor: Editor, *, keeping: bool = False) -> None:
        """Works out what one prompt's line could be finished with, and lists it above it.

        Args:
          editor: The prompt.
          keeping: Whether to keep the cursor on the offer it was on, where that is still
            offered: for a list worked out again under somebody who has not typed anything.
        """
        listing = editor.screen.query_one("#offers", OptionList)
        was = (
            listing.get_option_at_index(listing.highlighted).id
            if keeping and listing.highlighted is not None and listing.option_count
            else None
        )
        typed = editor.text
        editor.offered_at = (typed, editor.cursor_location)
        # At the end of what is being typed, and being typed rather than walked to.
        at_end = editor.cursor_location == editor.document.end and not editor.walking
        # And nothing against a `$` while an agent is waiting on an answer: the next line
        # typed is that answer, whatever it begins with, so a list that took the enter would
        # finish a flow's name over an answer nobody ever gave.
        # Not in a chat, where every line goes to the chat whatever it waits on, and a `$` is
        # read before anything is answered.
        answering = (
            self._answers_to() is not None
            and typed.startswith("$")
            and not self.chatting()
        )
        # Only what works in the view in front of the person, and as things stand: a command
        # offered where it is refused is one offered to be told off for. The flows likewise,
        # which are offered to be chosen, and are not while one runs.
        here = self._commands_here()
        chat = self.chatting()
        offers = (
            offered(
                typed,
                here,
                flows=self._run is None or chat,
                natives=self._natives if chat else None,
            )
            if at_end and not answering
            else []
        )
        # Nothing left to finish, but a command still being written: its own line stays up,
        # since what it takes after its name is written there and is what is wanted just
        # then. Shown and not offered -- `offering` is what says a key is the list's.
        hint = hinted(typed, here) if at_end and not offers else ""
        listing.clear_options()
        listing.set_class(bool(offers), "offering")
        listing.set_class(bool(hint), "hinting")
        if hint:
            listing.add_option(self._offer_of(f"/{hint}"))
        if offers:
            # Name on the left and what it is for on the right, as opencode lists its own.
            # The bare name is kept as the option's id, since that is what replaces the text.
            # The name and what it takes on the left, what it is for on the right. The bare
            # name is the option's id, since that is what replaces the text: taking an offer
            # must not type the arguments in as well.
            # And, in a chat, the flows a `$` offer may be as well as a skill.
            flows = flow_names() if chat and typed.startswith("$") else ()
            listing.add_options([self._offer_of(offer, flows) for offer in offers])
            listing.highlighted = offers.index(was) if was in offers else 0

    def _commands_here(self) -> tuple[Command, ...]:
        """The commands that work in the view in front of the person, and would do so now."""
        kind = self._view_kind()
        return tuple(
            one
            for one in _COMMANDS
            if kind in one.where
            and not (one.refuses is not None and one.refuses(self))
            and not (one.unlisted is not None and one.unlisted(self))
        )

    def _about(self, command: Command) -> str:
        """What one command is said to be for, as things stand.

        Args:
          command: The command.

        Returns:
          What its row says beside its name.
        """
        now = command.now(self) if command.now is not None else ""
        return now or t(command.about, pages=", ".join(_PAGES))

    def _reconsiders(self) -> None:
        """Offers and binds again where what either is worked out from has moved.

        Asked at every redraw, which is twice a second and after anything the runs say: a run
        starting, stopping or ending, a view stepped to, btw mode entered or left. A list that
        went on offering `/stop` after the flow ended, or not offering it once one started,
        would be a list true as of the last key pressed rather than as of now -- so it is
        worked out again the moment it differs, and left alone, cursor and all, while not.
        """
        here = self._commands_here()
        standing = (
            self._run is None,
            self._answers_to() is None,
            self.screen,
            self.chatting(),
            len(self._natives),
            self._prefer,
            *((one.name, self._about(one)) for one in here),
        )
        if standing == self._standing:
            return
        self._standing = standing
        # Not one somebody put away with esc since they last typed: a list that came back
        # of its own accord would take the enter that was meant to send the line. Nor an
        # empty prompt, which has nothing to finish and so nothing listed to change.
        for editor in self.screen.query(Editor):
            if editor.text and not editor.dismissed:
                self._offers_on(editor, keeping=True)
        self.refresh_bindings()

    def _offer_of(self, offer: str, flows: Sequence[str] = ()) -> Option:
        """One row of the list: what would be typed, and what it is for.

        Args:
          offer: What taking it would leave in the editor, in full.
          flows: In a chat, the flows a `$` offer may name, by the name each is offered
            under: what tells a skill from a flow and from both.

        Returns:
          The row. The bare name is its id, since that is what replaces the text -- taking
          an offer must not type the arguments in as well.
        """
        # A flow is the other thing offered here, and it says nothing about itself: only a
        # `/` names a command, so a flow that happens to be called `monitor` is not one. In
        # a chat, what the harness's own input is and whether a `$` name is a skill or a flow
        # is said beside it instead.
        command = _BY_NAME.get(offer[1:]) if offer.startswith("/") else None
        takes = command.takes if command else ""
        about = (
            self._about(command)
            if command
            else tagged(offer, self._natives, flows, self._prefer)
            if self.chatting() and offer[:1] in "$/@"
            else ""
        )
        # Escaped: what a command takes is written in brackets, and a bracket left as it is
        # would be read as markup and swallowed -- which is what `[path]` did. Padded first,
        # since the escaping adds characters that are not columns.
        return Option(
            escape(f"{f'{offer} {takes}'.rstrip():<19}")
            + f"[dim]{escape(about)}[/dim]",
            id=offer,
        )

    def _draw(self) -> None:
        """Redraws the lines around the editor: what is above it, the rules, the status.

        Called on a timer, which keeps ticking while the interface is being taken down -- so
        there may be nothing left to draw on.
        """
        if not self.is_running:
            return
        # First, since the keys drawn below are read off whether anything is offered.
        self._reconsiders()
        # Left, first match wins, as opencode's status line resolves it: what is running if
        # anything is, else where this is. Right, the usage. The two ends are pushed apart.
        working = self._monitor.now_working()
        # A chat is running or done, by its turn: running while the assistant answers, done
        # once it has and waits for you. Nothing about stopping, which a chat is not.
        chat = self.chatting()
        waits = self._waits_on() if self._run is not None and not working else ""
        bar = _SPINNER[int(time.monotonic() / _REFRESH) % len(_SPINNER)]
        # Entered and not sent: it is in the editor still, unless it was changed since.
        unsent = (
            self._unsent is not None
            and self.query_one("#editor", Editor).text.strip() == self._unsent[0]
        )
        if self._starting or unsent:
            # Asked to start and not yet started: a host may be coming up and a flow being
            # imported, and a line that still read as idle would be a line typed into nothing.
            left = f"[$secondary]{bar}[/] {t('Starting…')}"
        elif chat and (self._turn == "done" or (self._turn != "running" and waits)):
            left = f"[$secondary]◉[/] {t('Done')}"
        elif chat and not self._turn and self._run is None:
            # No chat going here yet, or none any more: the agent the next line talks to,
            # and the directory it would talk to it in.
            agent = (
                self._chat_runs.spec
                if self._chat_runs is not None
                else t("No agent")
                if self._agents_known
                else t("Reading…")
            )
            left = (
                f"[$secondary]◉[/] {escape(agent)}"
                f"[$text-muted]{_DOT}{escape(_where())}[/]"
            )
        elif waits:
            # A flow that has run out of things to do until it is told one. Spinning a bar at
            # it would read as a turn that has been thinking for as long as you have been
            # deciding what to say, which is the opposite of what is happening.
            waiting = (
                t("Waiting for you")
                if waits == _YOU
                else t("Waiting for {who}", who=escape(waits))
            )
            left = f"[$text-muted]{_SPINNER[0]} {waiting}{_DOT}{t('ctrl+c twice to stop')}[/]"
        elif self._stopping is not None and self._run is None and not chat:
            # Forced or not, until it has ended: the next one is not to be started meanwhile
            # by somebody who takes this one for over. One that was is what is shown.
            left = (
                f"[$secondary]{bar}[/] {t('Stopping…')} "
                f"[$text-muted]{escape(self._flowing())}[/]"
            )
        elif chat or self._run is not None or working:
            # Whoever is talking and how long their turn has been going, or -- between two
            # turns -- the flow itself and how long the run has. A flow sleeps off a round,
            # commits, reads what the last turn wrote, and none of that is a flow that has
            # stopped: a clock still moving is what says so.
            since = min(
                (self._began[who] for who in working if who in self._began),
                default=self._monitor.began,
            )
            named = (
                t("Running")
                if chat
                else ", ".join(short(who) for who in working) or self._flowing()
            )
            hint = "" if chat else _DOT + t("ctrl+c twice to stop")
            left = (
                f"[$secondary]{bar}[/] {escape(named)}… "
                f"[$text-muted]({time.monotonic() - since:.0f}s{hint})[/]"
            )
        else:
            # The flow that is set up to run, and the directory it would run in. Only with
            # nothing running: the two lines above are about a run once there is one, and
            # where it is working has not changed since it started.
            left = (
                f"[$secondary]◉[/] {escape(self._flowing() or t('No flow set up'))}"
                f"[$text-muted]{_DOT}{escape(_where())}[/]"
            )
        # The modes this is in, ahead of everything else on the line. Both change what the
        # interface does without changing anything drawn on it, and a mode nobody can see
        # they are in is one they find out about from what did not happen -- an agent that
        # wanted a person and was told there is none. In front rather than beside, since
        # that is the one place on this row that survives a narrow terminal: the keys are
        # clipped from their end and the flow and the directory can fill a small screen on
        # their own, so a marker anywhere else is one that is there until it is needed.
        # `afk` in the colour of a warning, being the one that decides whether an agent may
        # reach you at all.
        # And how many flows have a newer release, until they are updated from `/flow`.
        if self._updates:
            said = t("{n} flow updates", n=self._updates)
            left = f"[$secondary]{said}[/]{_DOT}{left}"
        if self._details:
            left = f"[$text-muted]{t('Details')}[/]{_DOT}{left}"
        if away := self._away_marker():
            left = f"[$warning]{escape(away)}[/]{_DOT}{left}"
        # And the daemon of another machine whose epic this follows, until esc comes back.
        if self._afar is not None:
            daemon, there = self._afar
            named = there.rstrip("/").rsplit("/", 1)[-1] or there
            left = f"[$accent]@{escape(daemon)}{_DOT}{escape(named)}[/]{_DOT}{left}"
        # And btw mode, in the colour its answers are in: every line typed goes to a side
        # conversation rather than to the flow while it is on.
        if (mode := self._btw) is not None:
            left = f"[cyan]btw{_DOT}{escape(mode.target)}[/]{_DOT}{left}"
        # And the Ai-chan conversation followed, or the one waiting for its first line.
        if (new := self._ai_new) is not None:
            left = (
                f"[$accent]Ai-chan{_DOT}{t('New')}{_DOT}"
                f"{escape(ai_scope(new._asdict(), short=True))}[/]{_DOT}{left}"
            )
        elif (ai := self._ai) is not None:
            scope = escape(ai_scope(ai, short=True))
            left = f"[$accent]Ai-chan#{ai['id']}{_DOT}{scope}[/]{_DOT}{left}"
        # For a moment after it happens, beside whatever else the line says: writing to a
        # clipboard is silent, and a person who has just dragged across half a screen is
        # owed the one word that says it went somewhere.
        if time.monotonic() - self._copied < _COPIED:
            left += f"[$text-muted]{_DOT}{t('Copied')}[/]"
        # Above the prompt on the right, where Claude Code says what it is running as. One
        # agent to a line rather than a row of them separated by commas: a flow drives several
        # and they are read one at a time, against the name the flow calls each one by -- and
        # with the conversations each of them is holding, since one of those is what is being
        # read and what a typed line goes to.
        lines = reads(self._agents_named(), self._in_order(), self._held()) or [
            t("No harness installed") if self._named_by else t("No agents")
        ]
        lines.extend(self._outworlder_lines())
        # What the run has cost, as every frontend draws it.
        lines.extend(tallied(self._monitor) or ())
        # Beside it, and cut to what it leaves: the two are one block, and a pinned line
        # the width of the screen would push what the run is running as off the side of it.
        waiting = self._waiting_lines(max(len(line) for line in lines) + 2)
        if waiting:
            # Bottom up, both sides ending on the row above the rule: the last thing typed
            # and the running total are the two halves of where the run has got to, and one
            # of them hanging a row above the other reads as two things rather than one.
            rows = max(len(waiting), len(lines))
            lines = [""] * (rows - len(lines)) + lines
            waiting = [""] * (rows - len(waiting)) + waiting
        self.query_one("#above", Static).update(
            "[$text-muted]" + "\n".join(lines) + "[/]"
        )
        pinned = self.query_one("#queued", Static)
        pinned.set_class(bool(waiting), "waiting")
        # As content rather than as markup: this is what somebody typed, and a `[TODO]` in it
        # is a word rather than a tag. Neither escaper is safe here -- both only escape a
        # bracket that already looks like a tag to them, and the two disagree about which do.
        pinned.update(Content("\n".join(waiting)))
        for ruled in self.query(".rule").results(Static):
            ruled.update(_RULE * self.size.width)
        # Measured as drawn rather than as written: markup is not what takes up columns.
        # Textual's own, since these are Textual's markup and name its colours.
        # Against the line's own width, which a zone open beside the log takes from: hints
        # laid out to the screen's would run past its end, and off the row.
        status = self.query_one("#status", Static)
        wide = status.size.width or self.size.width - 4
        room = wide - Content.from_markup(left).cell_length
        keys = self._keys()
        while len(keys) > 1 and len(_DOT.join(keys)) + 2 > room:
            # The row is drawn against the right-hand edge, so what will not fit falls off
            # that end -- which is where the keys that change are. The ones at the front are
            # the ones that mean the same thing whenever they are pressed, so they are what
            # gives: a row that clipped `ctrl+c` to say `shift+enter New line` would be a row
            # holding the one key nobody has to be told about and losing the one they do.
            keys.pop(0)
        right = f"[$text-muted]{_DOT.join(keys)}[/]"
        gap = room - len(_DOT.join(keys))
        status.update(left + " " * max(2, gap) + right, layout=False)

    def _away(self, role: str) -> bool:
        """Whether one outworlder is away: as `/afk` set it, or as every one was set."""
        return self._afk_of.get(role, self._afk)

    def _away_marker(self) -> str:
        """What the status line says of being away: `afk`, the ones away, or nothing."""
        if self._afk and all(self._afk_of.values()):
            return "afk"
        away = [role for role, off in self._afk_of.items() if off]
        if self._afk:
            away = [one for one in self._outworlders if self._away(one)]
        return f"afk {', '.join(away)}" if away else ""

    def _whose(self, role: str) -> str:
        """Who holds one outworlder role: `_YOU`, another frontend's name, or "" for nobody."""
        owner = self._claims.get(role)
        if owner is None:
            return ""
        if owner == self._me:
            return _YOU
        return self._frontends.get(owner) or owner

    def _whose_said(self, role: str) -> str:
        """Whose one outworlder role is, in words: `yours`, `<name>'s`, or "" for nobody's."""
        whose = self._whose(role)
        if whose == _YOU:
            return t("yours")
        return t("{who}'s", who=whose) if whose else ""

    def _other(self, role: str) -> str:
        """The frontend other than this one that holds a role, by name, or "" for none."""
        whose = self._whose(role)
        return "" if whose == _YOU else whose

    def _waits_on(self) -> str:
        """Who the run is waiting on to say what next, or "" where it is not waiting.

        Returns:
          `_YOU` where this interface may answer what it waits on, the name of whoever
          holds the role asking otherwise.
        """
        listening = [one for one in self._pending if one.get("mode") == "listen"]
        if not listening:
            return ""
        if any(one.get("owner") in (None, self._me) for one in listening):
            return _YOU
        owner = str(listening[0].get("owner"))
        return self._frontends.get(owner, owner)

    def _outworlder_lines(self) -> list[str]:
        """One line per outworlder of the run going, under the agents above the prompt.

        Each says it is an outworlder, whose it is to answer where somebody has claimed it,
        whether it is asking something now, and -- as an agent's does -- whether it is the
        one being read or has something unread, since what it asks is on a transcript of its
        own.
        """
        # Nor in a chat, whose one outworlder is you: the conversation is what you say in it.
        if self._run is None or self.chatting():
            return []
        asking = {one.get("role") for one in self._pending}
        lines: list[str] = []
        for role in self._outworlders:
            key = f"{_OUTWORLDER}{role}"
            marks = [
                role,
                t("outworlder"),
                *([whose] if (whose := self._whose_said(role)) else []),
                *([t("away")] if self._away(role) else []),
                *([t("asking")] if role in asking else []),
                *(
                    [t("reading")]
                    if key == self._attached
                    else [t("unread")]
                    if self._unread(key)
                    else []
                ),
            ]
            lines.append(escape(_DOT.join(marks)))
        return lines

    def _flowing(self) -> str:
        """What is running now, flow inside flow, for the line that names one.

        A flow may reach for another by ref and run it, so what is running is a list rather
        than a name: the one that was started, and whatever it called, innermost last. Read
        from the running tree rather than asked of the flow -- a flow may branch any way it
        likes, so what it is doing is only ever visible where it is being run.

        Returns:
          The flows, innermost last, and the one that is set up to run where none is running --
          which is what this line says with nothing going on.
        """
        # Of the run that is going, where others are stopping still beside it.
        of = self._run.ref if self._run is not None else ""
        return called_as(self._called, of) or self._flow_named

    def _waiting_lines(self, beside: int = 0) -> list[str]:
        """What has been said to the flow and not taken yet, as the pin above the prompt.

        Behind the same `❯` the transcript marks what you said with, and dim: it is yours,
        and it has not gone anywhere yet. Held to a few lines, with the rest counted -- a pin
        that grew without limit would push the transcript off the screen to say that a lot
        was queued, which the count says in one line.

        Args:
          beside: How many columns the block to the right of it takes, which are not the
            pin's to draw in.

        Returns:
          The lines to draw, oldest first, as text rather than as markup -- a bracket
          somebody typed is a bracket, and nothing here is drawn in a colour of its own.
          Nothing at all with nothing waiting.
        """
        # What has gone to an agent went before anything still queued, the queue being
        # drained from the front, so it reads oldest first the same way the transcript does.
        numbered = len(self._queued) > 1
        held = [
            (str(one.get("agent") or ""), str(one.get("text")), self._by(one), 0)
            for one in self._given
        ] + [
            ("", str(one.get("text")), self._by(one), idx if numbered else 0)
            for idx, one in enumerate(self._queued, 1)
        ]
        if not held:
            return []
        # One line of the pin is one row of the screen: what is over is cut with an ellipsis
        # rather than wrapped, or a pasted paragraph would be five lines and fifty rows, and
        # the transcript, the editor and the status line would all go off the bottom.
        room = max(_NARROW, self.size.width - beside - len(_YOURS) - 5)
        lines: list[str] = []
        for at, (who, said, by, number) in enumerate(held):
            first, *rest = said.splitlines() or [""]
            # Who has it, for a word already put to somebody: a flow drives several agents,
            # and which of them is holding your line is the half of this worth knowing. And
            # who said it, where it was not this interface: several may be saying things.
            with_it = _DOT + t("with {agent}", agent=short(who)) if who else ""
            with_it += by
            # As the transcript sets one: the first line behind the marker, the rest lined
            # up under it.
            prefix = f"{_YOURS} {number}. " if number else f"{_YOURS} "
            indent = " " * len(prefix)
            extra = len(prefix) - len(_YOURS) - 1
            shown = [
                f"{prefix}{_clipped(first, room - len(with_it) - extra)}{with_it}",
                *(f"{indent}{_clipped(line, room)}" for line in rest),
            ]
            if lines and len(lines) + len(shown) > _PINNED:
                # This one will not fit whole, so it is counted with the ones after it
                # rather than shown in half.
                lines.append(f"  … {t('{n} more waiting', n=len(held) - at)}")
                return lines
            if len(shown) > _PINNED:
                # The first, and longer on its own than there is room for: what is left of
                # it is counted too, so that half a message never reads as the whole of one.
                lines.extend(shown[: _PINNED - 1])
                over = len(shown) - _PINNED + 1
                left = (
                    t(
                        "{lines} more lines and {n} more waiting",
                        lines=over,
                        n=len(held) - at - 1,
                    )
                    if at + 1 < len(held)
                    else t("{n} more lines", n=over)
                )
                lines.append(f"  … {left}")
                return lines
            lines.extend(shown)
            if len(lines) >= _PINNED and at + 1 < len(held):
                lines.append(f"  … {t('{n} more waiting', n=len(held) - at - 1)}")
                return lines
        return lines

    def _keys(self) -> list[str]:
        """The keys that do something right now, said in the order they are reached for.

        Only the ones that work: a shortcut listed in a state it does nothing in is worse
        than one that is not listed at all, and there is nowhere else to look them up. What
        ctrl+c would do next is what it is called by, since it is the one key here that
        means something different for having just been pressed.
        """
        if self.query_one("#offers", OptionList).has_class("offering"):
            return [
                f"↑↓ {t('Move')}",
                f"tab {t('Choose')}",
                f"esc {t('Cancel')}",
            ]
        keys: list[str] = []
        typed = self.query_one(Editor).text
        named = _BY_NAME.get(typed[1:].partition(" ")[0]) if typed[:1] == "/" else None
        if typed.startswith("/"):
            # A command is run whatever else is going on -- and only one that would be: a
            # line naming one that is turned down here, or none at all, is only told off.
            if (
                named is not None
                and self._view_kind() in named.where
                and not (named.refuses is not None and named.refuses(self))
            ):
                keys.append(f"enter {t('Run')}")
        elif typed:
            # Enter does nothing with nothing typed, and a key that does nothing is not one
            # to offer: what it would do next is what it is called here. In btw mode every
            # line is a side question.
            does = (
                t("Start")
                if self._ai_new is not None
                else t("Ask")
                if self._btw is not None
                else t("Send")
                if self.chatting() and (self._turn or self._starting)
                else t("Start")
                if self.chatting()
                else t("Answer")
                if self._answers_to() is not None
                else t("Send")
                if self._run is not None
                else t("Start")
            )
            keys.append(f"enter {does}")
        if set(self._ring()) - {self._attached, self._reading()}:
            # Only with somewhere else to step: a key that lands back on what is being read,
            # or on the one conversation of the agent being read, is not a key.
            keys.append(f"shift+tab {t('Next view')}")
        keys.append(f"/ {t('Commands')}")
        keys.append(f"shift+enter {t('New line')}")
        if not self.query_one(Editor).text and not self.chatting():
            keys.append(f"← {t('Monitor')}")
        if self.query_one(Editor).text:
            does = t("Clear")
        elif self._counting():
            does = (
                t("Again to stop")
                if self._run is not None and not self.chatting()
                else t("Again to exit")
            )
        elif self.chatting():
            does = t("Exit")
        elif self._run is not None:
            does = t("Stop")
        elif self._forceable():
            does = t("Force stop")
        else:
            does = t("Exit")
        keys.append(f"ctrl+c {does}")
        return keys

    def _counting(self) -> bool:
        """Whether a ctrl+c has been pressed and the next one is still the second of it.

        Read where the keys are drawn, which is twice a second, so this is also where a
        gesture nobody finished is forgotten: a line saying what the next press does is
        wrong the moment that press would be a first press again.

        Returns:
          Whether the last press still stands.
        """
        if not self._presses:
            return False
        if time.monotonic() - self._pressed < _AGAIN:
            return True
        self._presses = 0
        return False

    def _mid_run_why(self) -> str:
        """What `_mid_run` would say, without saying it: "" with nothing going.

        Of resuming an epic, which is the one thing turned down for it. One state reads as
        one state only while it is said in one wording, so a flow told to stop and not yet
        gone is said to be finishing the turn it was in here as it is to `/stop`.

        Returns:
          Why it is turned down, or "" where it is not.
        """
        if self._run is not None and self.chatting():
            # A chat is on a host of its own and takes no flow's turn: what starts goes on
            # the workspace's, and the chat goes on by itself.
            return ""
        if self._run is not None:
            return t(
                "An epic cannot be resumed while a flow is running; press ctrl+c twice "
                "to stop it first."
            )
        # Told to stop and not yet gone. A flow unwinds in its own time -- a loop sleeps off
        # its round, a turn is closed out -- and it writes down where it got to as it goes,
        # so a run picked up from a state that is still moving is a round done twice. And
        # `ctrl+c twice` is not the answer here: it has already been pressed.
        if self._stopping is not None:
            return t(
                "An epic cannot be resumed while the flow is still stopping; it is "
                "finishing the turn it was in."
            )
        return ""

    def flow_running(self) -> bool:
        """Whether a flow is running, as the rows of the command table read it: not a chat."""
        return self._run is not None and not self.chatting()

    def refused_chat(self) -> str:
        """Why `/chat` has nothing to do now: the chat is on the screen already."""
        # An Ai-chan conversation is drawn as a chat, but is not this interface's chat.
        # Nor is what is followed on another daemon, chat or not: its own is this machine's.
        return t("The chat is already open.") if self._on_chat() else ""

    def refused_prefer(self) -> str:
        """Why `/prefer` cannot run now: anywhere but in a chat, which is what it is about."""
        return (
            ""
            if self.chatting() and self._ai is None
            else t("`/prefer` works only in a chat; `/chat` goes back to it.")
        )

    def refused_stop(self) -> str:
        """Why `/stop` has nothing to do now, or "" while a flow runs for it to stop.

        A flow already told to stop is said to be stopping rather than told again: stopping
        hands the agents it is holding on to the ones on their way out, and running it over an
        empty list would hand nothing on and drop the ones already there -- which is the third
        press losing its only way to the conversations still open under their turns.

        Nothing running at all is said as well. The key never says that, because with nothing
        running it is the key that leaves and what it says is about leaving; `/stop` has only
        the one thing to mean, and a command typed on purpose that answers with nothing reads
        as a command that did not work.
        """
        if self._ai is not None:
            # Her open turn, which stopping interrupts and leaves the conversation between
            # turns.
            return (
                ""
                if self._working
                else t("Ai-chan is not answering, so there is nothing to stop.")
            )
        if self.chatting():
            # Its open turn, which stopping interrupts and leaves the chat between turns.
            return (
                ""
                if self._turn == "running"
                else t("No turn is open, so there is nothing to stop.")
            )
        if self._run is not None:
            return ""
        if self._stopping is not None:
            return t(
                "The flow is already stopping; it is finishing the turn it was in."
            )
        return t("No flow is running.")

    def refused_unsay(self) -> str:
        """Why `/unsay` has nothing to withdraw now, or "" while a queued line waits."""
        if self.chatting() or not self._queued:
            return t("Nothing is queued to withdraw.")
        return ""

    def action_unsay(self, argv: Sequence[str] = ()) -> None:
        """Withdraws a queued line not yet claimed by a turn back into the editor."""
        if len(argv) > 1:
            self.show("hmz: " + t("`/unsay` takes at most one number."), "red")
            return
        if not self._queued:
            self.show("hmz: " + t("Nothing is queued to withdraw."), "red")
            return
        if not argv:
            index = len(self._queued) - 1
        else:
            try:
                parsed = int(argv[0])
            except ValueError:
                parsed = 0
            if not 1 <= parsed <= len(self._queued):
                self.show(
                    "hmz: "
                    + t(
                        "Pick a queued line from 1 to {n}.",
                        n=len(self._queued),
                    ),
                    "red",
                )
                return
            index = parsed - 1
        line_id = str(self._queued[index].get("id") or "")
        if not line_id:
            self.show("hmz: " + t("Nothing is queued to withdraw."), "red")
            return
        self._asks("unsay", then=self._unsaid, id=line_id)

    def _unsaid(self, answer: dict[str, object]) -> None:
        """Puts a withdrawn line back into the editor and confirms it quietly."""
        text = str(answer.get("text") or "")
        editor = self.query_one("#editor", Editor)
        editor.text = text
        editor.move_cursor(editor.document.end)
        self.show(f"[dim]— {escape(t('Withdrew queued line'))} —[/dim]")
        self._draw()

    def refused_resume(self) -> str:
        """Why `/resume` cannot run now, which is a flow still going, or "" where it can."""
        return self._mid_run_why()

    def nothing_to_resume(self) -> bool:
        """Whether there was no run here to carry on, as it was last looked for.

        As it was last looked for, which is off the screen and not as the list is drawn:
        finding the run means reading the flow it was of, and reading a flow is running it.
        Looked for again whenever what it depends on may have moved -- as the interface opens,
        as a run ends, as a menu closes, as a fetch lands -- and by `/resume` itself, which is
        why this leaves it out of the list and does not turn it down: a run another terminal
        left here since is one it finds.
        """
        return bool(self._no_resume)

    def refused_env(self) -> str:
        """Why `/env` cannot be run: there being no environment here to open.

        Never for a chat to be carried on, which no host holds: its workspace is brought up
        as it is asked for.
        """
        if self._opened_envs or self._continuing is not None:
            return ""
        return t("No environment is open here.")

    def held_elsewhere(self) -> dict[str, str]:
        """Whose the outworlder being read is, where it is not this interface's to act on.

        Returns:
          Its `role` and `who` holds it where another frontend does -- the runs refuse both
          `/claim` and `/afk` on a role somebody else holds -- or nothing where it is this
          one's or nobody's, and anywhere but on an outworlder's transcript.
        """
        if self._view_kind() != "outworlder":
            return {}
        role = self._attached.removeprefix(_OUTWORLDER)
        if not (other := self._other(role)):
            return {}
        return {"role": role, "who": other}

    def _says(self, said: str) -> None:
        """Says something that happened, quietly, and redraws what it changed."""
        self.show(f"[dim]{escape(said)}[/dim]")
        self._draw()

    def action_btw(self, question: str = "") -> None:
        """Enters btw mode, asks in it, or leaves it, which is what `/btw` is.

        A side question must never become a steer. It is asked of the session read -- the
        newest of an agent's where the view is the agent's own -- and goes to a read-only fork
        of that session where its CLI can fork one, and otherwise to a read-only, skill-free
        copy of the same agent seeded from a snapshot, ended sessions included. The flow's own
        sessions carry on untouched on their own threads. About an
        epic as a whole, Ai-chan answers: `/ai`.

        Once in, every line typed is one more turn of the same side conversation, until
        `/btw` on its own or esc leaves it and closes what it opened.

        Args:
          question: What to ask, without the ``/btw`` command name, or "" to enter or leave.
        """
        question = " ".join(question.split())
        mode = self._btw
        if mode is None:
            mode = self._enter_btw()
            if mode is None:
                return
        elif not question:
            self._leave_btw()
            return
        if question:
            self._btw_ask(mode, question)

    def _btw_target(self) -> str:
        """The session a side question here is asked of, as `<agent>/<n>`, or "" for none.

        Returns:
          The session read, or the newest of an agent's where the view is the agent's own;
          "" off a session view, and on an agent's that has opened none yet.
        """
        if self._view_kind() != "session":
            return ""
        key = self._attached
        if "/" in key:
            return key
        keys = [held for held in self._btw_sessions() if held.startswith(f"{key}/")]
        return keys[-1] if keys else ""

    def _btw_sessions(self) -> list[str]:
        """Every conversation of this run or the last, keyed as the views name them.

        The key its transcript and its node go by, so that a side question asked of
        `NeiKos496/2` is asked of the conversation `NeiKos496/2` shows.

        Returns:
          `<agent>/<n>` apiece, `n` counting an agent's from 1, and the person's left out --
          theirs is this prompt.
        """
        return list(self._seen)

    def in_btw(self) -> bool:
        """Whether btw mode is on, as the rows of the command table read it."""
        return self._btw is not None

    def refused_btw(self) -> str:
        """Why btw mode cannot be entered here, or "" where it can -- and always to leave it.

        Returns:
          Why there is no session to ask: an Ai-chan conversation followed, whose questions
          are its own turns, or the session on the screen gone.
        """
        if self._btw is not None:
            return ""
        kind = self._view_kind()
        if self._ai is not None or kind != "session":
            # As a command is refused off the views it works in, and pointing at Ai-chan:
            # the epic as a whole is hers to answer.
            here = (
                t("an Ai-chan conversation") if self._ai is not None else _viewed(kind)
            )
            return t(
                "`/btw` is only available on {works}, not on {here}; `/ai` asks "
                "Ai-chan about the epic.",
                works=_viewed("session"),
                here=here,
            )
        target = self._btw_target()
        if not target:
            return t(
                "A side question is asked of a session, and this agent has none yet; "
                "`/ai` asks Ai-chan about the epic."
            )
        if target not in self._btw_sessions():
            return t("No conversation was found for {target}.", target=target)
        return ""

    def _enter_btw(self) -> Btw | None:
        """Starts btw mode against the session on the screen, saying so."""
        if why := self.refused_btw():
            self.show(f"hmz: {why}", "red")
            return None
        target = self._btw_target()
        mode = Btw(
            target,
            aside=self._link.aside,
            unaside=lambda side: self._asks("unaside", quiet=True, side=side),
            sessions=self._btw_sessions,
        )
        with self._btw_lock:
            self._btw = mode
        self.show(
            f"[cyan]btw · {escape(target)}[/] [dim]"
            + t("Every line is a side question; `/btw` or esc leaves")
            + "[/dim]"
        )
        self._draw()
        return mode

    def leaves_btw(self) -> bool:
        """Leaves btw mode, for esc, answering whether there was one to leave."""
        if self._btw is None:
            return False
        self._leave_btw()
        return True

    def _leave_btw(self, because: str = "") -> None:
        """Leaves btw mode, closing every side conversation it opened.

        Args:
          because: Why, where it was not asked for, or "" for `/btw` or esc.
        """
        self._close_btw()
        said = (
            t("Side questions ended: {why}", why=escape(because))
            if because
            else t("Side questions ended")
        )
        self.show(f"[dim]btw: {said}[/dim]")
        self._draw()

    def _close_btw(self) -> None:
        """Closes the side conversations without touching any flow session."""
        with self._btw_lock:
            mode, self._btw = self._btw, None
        # Asked of the runs, which hold them; and nothing to ask on the way out, since this
        # interface going is every side conversation it opened going with it.
        if mode is not None:
            mode.close(unasking=not self._quitting)

    def _btw_ask(self, mode: Btw, question: str) -> None:
        """Puts one more question to btw mode's side conversation, on a thread of its own.

        Args:
          mode: The btw mode it is asked in.
          question: What was asked.
        """
        if mode.busy:
            self.show(f"hmz: {t('A side question is still being answered.')}", "red")
            return
        try:
            snapshot = self._btw_snapshot()
        except Exception as why:  # noqa: BLE001 -- an observation failure must not break the UI
            self.show(
                f"hmz: {t("`/btw` could not read the flow's progress: {why}", why=why)}",
                "red",
            )
            return
        mode.busy = True
        worker = threading.Thread(
            target=self._run_btw,
            args=(mode, question, snapshot),
            daemon=True,
            name="humanize-btw",
        )
        try:
            worker.start()
        except RuntimeError as why:
            mode.busy = False
            self.show(f"hmz: {t('`/btw` could not start: {why}', why=why)}", "red")

    def _btw_snapshot(self) -> FlowSnapshot:
        """Copies the current run into a prompt-sized, immutable observation."""
        return self._following.snapshot(
            # A chat has no flow to name, and says what it is instead.
            flow="chat" if self.chatting() else self._flowing(),
            task=self._flow_task,
            workspace=_where(),
            going=self._run is not None,
            waiting=len(self._queued) + len(self._given),
            waiting_for_input=bool(self._waits_on()),
        )

    def _run_btw(self, mode: Btw, question: str, snapshot: FlowSnapshot) -> None:
        """Runs one side turn and posts only its final display event."""
        answer = failure = ""
        try:
            answer = mode.ask(question, snapshot)
            failure = "" if answer else t("The agent returned no answer.")
        except Left:
            pass
        except Exception as why:  # noqa: BLE001 -- a backend may fail independently
            failure = str(why) or type(why).__name__
        with self._btw_lock:
            if self._btw is not mode:
                return
        if answer:
            self._on_screen(self._btw_answer, question, answer)
        else:
            self._on_screen(self._btw_failed, question, failure)

    def _btw_answer(self, question: str, answer: str) -> None:
        """Shows a completed side answer, in cyan, in the current transcript."""
        lines = _escaped(answer) or [""]
        self._part(
            None,
            "\n".join(
                [
                    (
                        f"[cyan]{_SAID}[/] [dim]btw · {escape(question)}[/] "
                        f"[cyan]{lines[0]}[/]"
                    ),
                    *(f"  [cyan]{line}[/]" for line in lines[1:]),
                ]
            ),
            packs=False,
        )
        self._draw()

    def _btw_failed(self, question: str, failure: str) -> None:
        """Reports a side-question failure without reporting it as a flow failure."""
        del question  # The question itself is already in the transcript.
        self.show(f"hmz: /btw: {failure}", "red")

    def ai_now(self) -> str:
        """What `/ai` does as things stand, for the row of the command table."""
        return (
            t("Continue another Ai-chan conversation, or start one")
            if self._ai is not None
            else ""
        )


#: What the editor understands, named as opencode names them, one step along: what answers
#: here is a flow rather than an agent, so opencode's `/agents` is `/flow`, and what a flow
#: runs on is an agent apiece rather than one model, so its `/models` is the page along from
#: it. There is no command for an agent on its own: an agent belongs to the flow that drives
#: it, and is set up on the page of `/flow` its agents are on. `coganchor cog` is not here
#: either: it is not a thing to do to a flow that is running, and it is a command line of its
#: own. What a run left behind is `/epics`, which is where the runs of this directory are --
#: and packaging one up to send is one of the things offered about the run under the cursor
#: there, rather than a command of its own about whichever run this screen happens to show.
#:
#: One table, read by everything that has anything to do with a command: the list offers what
#: is in it, the line under the editor says what each takes, and a line that was sent is
#: carried out by the row it names. Adding one is one row here rather than an entry in three
#: files that only a test kept in step.
#:
#: Written down here rather than beside the class, since a row names the method that carries
#: it out and the class has to exist first.
#: `/exit`, and `/quit` under the name the harnesses give it.
_EXIT = Command(
    "exit",
    "Exit",
    lambda app, _: app.action_exit(),
    # What becomes of the run is asked: left to the daemon holding it, or stopped.
    now=lambda app: (
        "" if not app.flow_running() else t("Exit · a running flow can be left running")
    ),
)

_COMMANDS: tuple[Command, ...] = (
    Command(
        "flow",
        "Set up a flow, or start one on a task",
        lambda app, argv: app.action_flow(
            argv[0] if argv else "", task=" ".join(argv[1:])
        ),
        takes="[flow] [task]",
        # Never refused -- the agents of a run are set up whatever is happening -- but only
        # that while one runs: no flow is offered after it, and one named is turned down.
        now=lambda app: (
            t("Set up the running flow's agents") if app.flow_running() else ""
        ),
    ),
    Command(
        "btw",
        "Ask side questions of this session; esc or /btw stops",
        lambda app, argv: app.action_btw(" ".join(argv).strip()),
        takes="[question]",
        # Of a session, which is where it is refused elsewhere -- but leaving it is not.
        refuses=lambda app: app.refused_btw(),
        now=lambda app: (
            t("Ask one more · alone, it leaves btw mode (Esc too)")
            if app.in_btw()
            else ""
        ),
    ),
    Command(
        "ai",
        "Talk to Ai-chan, who operates hmz for you",
        lambda app, _: app.action_ai(),
        now=lambda app: app.ai_now(),
    ),
    Command(
        "epics",
        "View and manage the epics here, or those of another daemon",
        lambda app, argv: app.action_epics(argv[0] if argv else ""),
        takes="[@daemon]",
    ),
    Command(
        "resume",
        "Resume the last epic in this folder",
        lambda app, argv: app.action_resume(argv),
        # Turned down with a flow going. And left out of the list with nothing here to carry
        # on, which is looked for off the screen, reading a flow being running it -- and so
        # only left out: typed, it looks again for itself, and says what it found.
        refuses=lambda app: app.refused_resume(),
        # In a chat it lists the chats had here, which it looks for as it is typed.
        unlisted=lambda app: not app.chatting() and app.nothing_to_resume(),
        now=lambda app: t("Resume an earlier chat here") if app.chatting() else "",
    ),
    Command(
        "env",
        "Files, changes and a terminal of the run's environments",
        lambda app, argv: app.action_env(argv[0] if argv else ""),
        takes="[role]",
        refuses=lambda app: app.refused_env(),
    ),
    Command(
        "settings",
        "Every setting: {pages}",
        lambda app, argv: app.action_settings(argv[0] if argv else ""),
        takes="[page]",
        offers=_PAGES,
    ),
    Command(
        "clear",
        "Clear the screen",
        lambda app, _: app.action_clear(),
        now=lambda app: t("Start a new chat") if app.chatting() else "",
    ),
    Command(
        "afk",
        "Toggle whether an agent may ask you",
        lambda app, argv: app.action_afk(argv),
        takes="[on|off]",
        # One outworlder from its own transcript, and every one of them from anywhere else.
        refuses=lambda app: (
            t(
                "{role} is held by {who}, so whether it is away cannot be said from "
                "here.",
                **held,
            )
            if (held := app.held_elsewhere())
            else ""
        ),
    ),
    Command(
        "claim",
        "Answer for this outworlder exclusively; `off` releases it",
        lambda app, argv: app.action_claim(argv),
        takes="[on|off]",
        # On the transcript of the one outworlder it holds, and nowhere else: which role is
        # meant is the one being read.
        where=frozenset({"outworlder"}),
        refuses=lambda app: (
            t("{role} is held by {who}, so it cannot be claimed here.", **held)
            if (held := app.held_elsewhere())
            else ""
        ),
    ),
    Command(
        "unsay",
        "Withdraw a queued line back into the editor",
        lambda app, argv: app.action_unsay(argv),
        takes="[n]",
        refuses=lambda app: app.refused_unsay(),
    ),
    Command(
        "stop",
        "Stop the flow without asking",
        lambda app, _: app.action_stop(),
        refuses=lambda app: app.refused_stop(),
        now=lambda app: (
            t("Stop the turn, and go on with the chat") if app.chatting() else ""
        ),
    ),
    _EXIT,
    # The harnesses' own word for it, which is what fingers used to one of them type.
    replace(_EXIT, name="quit"),
    Command(
        "chat",
        "Back to the chat, which went on while a flow was on the screen",
        lambda app, argv: app.action_chat(argv),
        refuses=lambda app: app.refused_chat(),
    ),
    Command(
        "prefer",
        "What `$<name>` runs where it names both a skill and a flow",
        lambda app, argv: app.action_prefer(argv),
        takes="[native|flow]",
        offers=_PREFERS,
        refuses=lambda app: app.refused_prefer(),
    ),
)

#: The same rows by name, for the two readers that have a name in hand rather than a line to
#: finish: the row drawn beside an offer, and the command a sent line turned out to be.
_BY_NAME = {one.name: one for one in _COMMANDS}
