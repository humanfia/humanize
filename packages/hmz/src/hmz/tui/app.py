"""Humanize as a coding agent's own terminal, with a flow underneath instead of one agent.

Laid out the way Claude Code is, and no wider: a transcript the width of the terminal, an
editor under it between two rules, and a status line under that. Nothing sits beside them --
how the run is going is the monitor, the screen `←` goes up to, and `/flow` both chooses the
loop and, inside the one it opens, sets what each of its agents runs.

The transcript is a tab per agent, and never one where all of them appear together. A flow
drives several agents and each of them holds as many conversations as it likes; every agent's
lines interleaved is none of them readable, and a screen wiped every time a loop opened its
next conversation is a screen nobody can read back through. So each agent keeps a transcript
of its own, all of its conversations running on down it, and a run lands on the agent of the
first conversation it opens -- the monitor being where somebody watches a flow rather than an
agent. tab and shift+tab step between whichever agents are working.

It opens on a chat -- one conversation with one agent, no flow around it -- so that saying
something is all it takes to start. A flow is what you reach for once talking to one agent is
not the shape of the work, and nobody knows that before they have said anything: `$<flow>` or
`/flow <flow> <task>` starts one, the chat goes on on a host of its own meanwhile, and `/chat`
comes back to it.

The editor means several things at once: a line starting with `/` is a command, a line starting
with `$` names a flow to start and what to start it on, and any other line is said -- to the
chat, or to the conversation of a flow being read. In a chat, a line starting with `/`, `$`, `!`
or `@` is first what the chat's harness makes of it at its own prompt: one of its commands or
skills, a shell command, a file.

Drawn in the terminal's own colours: every surface is the terminal's background and every
colour is one of the sixteen it already has a setting for, so nothing is read from it and
nothing is imposed on it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shlex
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import OptionList, Static

from hmz.sdk import Client
from hmz.sdk.frontend import about, answered
from hmz.sdk.frontend import notice_preferences as preferences
from hmz.tui import humanfia, own
from hmz.tui.complete import flow_names
from hmz.tui.flows.menu import VERSES
from hmz.tui.keyboard import reads_long_reports
from hmz.tui.model.chat import resolve
from hmz.tui.monitoring.model import Drawn, Placed, declared_places, needs, place_key
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.noticing import Noticed, local
from hmz.tui.pick.accounts import asks
from hmz.tui.pick.calls import (
    _READING,
    _UNREACHED,
    LOCAL_DAEMON,
    _rpc,
    agents_here,
    apart,
    asking,
    keeps_here,
    let_go,
    reached,
    remotes,
)
from hmz.tui.pick.epics import Epics
from hmz.tui.pick.questions import DETACHES, STOPS, Installs, Leaves, Reports
from hmz.tui.pick.runs import ran_of
from hmz.tui.selecting import Choices, Transcript
from hmz.tui.settings import MOVED, Adjusts, page_of
from hmz.tui.settings import PAGES as _PAGES
from hmz.tui.shell import Hints, Zone, bindings
from hmz.tui.views import aichan as ai_kept
from hmz.tui.views.navigator import told as lists_told
from hmz.tui.words import t

from .interface.chats import _PATIENCE, _prefer_of
from .interface.flows import _Flows
from .interface.prompt import (
    _AGAIN,
    _BY_NAME,
    _COMMANDS,
    _REFRESH,
    Editor,
    _clipped,
    _viewed,
)
from .interface.state import _DOT, _OUTWORLDER, _YOURS

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any, ClassVar

    from textual import events
    from textual.app import ComposeResult

    from hmz.tui.complete import Command
    from hmz.tui.monitoring.model import BoardSeen

    from .interface.requests import Asked


# Once, and before any terminal is read: an input method commits what was composed as one key
# report, and Textual types out any longer than 32 characters as though it were keys.
reads_long_reports()


#: The kinds of view a command is refused in or works in, in the order they are said.
_VIEWS = ("monitor", "home", "session", "outworlder")


#: What a `$` may name, which is a flow by the name it is offered under,
#: `[@<flowverse>/]<id>[:<key>]`: `@<flowverse>/` for one that is not Humanize's, then its id,
#: which begins with a letter, and `:<key>` for one of the several entry points it declares.
#: Only a line whose `$` is followed by that and then by whitespace or nothing is a flow being
#: started -- anything else after the `$`, a space, a bracket, a figure, nothing at all, names
#: no flow there could be, and is a line somebody happened to begin with a `$`.
_NAMED = re.compile(r"(?:@[\w.-]+/)?(?=[A-Za-z])[\w.-]+(?::[\w.-]+)?")

#: A command that starts a flow at once, which one naming no task does not.
_STARTS_FLOW = re.compile(r"/flow\s+\S+\s+\S")

#: How long the daemon has to say what is installed before the settings open without, in seconds.
_SOON = 5.0


#: How long a daemon that has only just started is given to hear from PyPI which release is the
#: newest: the time it gives PyPI, and some.
_HEARD = 15.0

#: How long this machine's daemon is given to say everything it says for a report of something
#: going wrong: it may be what went wrong, and a report waits on nothing.
_GLANCE = 2.0


#: How many cells the bar opencode spins in its status line is wide. Blocks, not braille --
#: watching it run is what says so.
_BLOCKS = 8


#: How long the card telling that a chat left meanwhile refused something is up, in seconds:
#: it is told nowhere else. And how much of what was said to it the card names it by.
_TOLD_LATE = 20.0
_ABOUT = 40


def _told(kind: str) -> str:
    """What a card telling of a notice is titled, by its kind: as the web interface titles it."""
    return {
        "done": t("Done"),
        "failed": t("Failed"),
        "stopped": t("Stopped"),
        "asked": t("Question"),
        "listening": t("Waiting"),
    }.get(kind, kind)


class Humanize(_Flows):
    """A transcript, an editor under it, and a status line under that.

    The last layer of the interface (:mod:`hmz.tui.interface`), and the one made: the app as
    Textual runs it. It composes the screen, starts and leaves, and sends what comes in where
    it goes -- each key and command, each line said (to the chat, as an answer, or to the agent
    taking its turn), each request, asked in order on the one thread, and each notice a daemon
    sends. As it starts it reads what is installed here and what each backend runs; the
    monitor, the settings and what a first start asks are screens it opens over the rest, on
    what the layers under it hold.
    """

    CSS = """
    /* Nothing here names a colour of its own: every one is the theme's. Humanfia's are the
       web page's, and the terminal theme's are the sixteen the terminal already has a
       setting for, so that under it the interface reads as part of whatever it was opened
       in (`humanfia.py`). */
    Screen { background: $background; }
    /* The log in the middle, a zone either side of it that is not there until something is
       opened in it (`shell.py`). */
    #zones { width: 1fr; height: 1fr; }
    #work { width: 1fr; height: 1fr; }
    /* An ANSI surface is transparent, and Textual paints a modal over what is behind it by
       blending -- which over a transparent screen blends with nothing. Named, so a sheet is
       a sheet rather than something the transcript reads through. */
    ModalScreen { background: $background; }
    #transcript { width: 1fr; height: 1fr; padding: 0; }

    /* What was said to a flow and has not been taken yet, pinned above the prompt rather
       than written into the transcript: it has not happened, and a transcript is what has.
       Claude Code holds a queued message here too, and for the same reason -- it is still
       yours to see go, rather than something to scroll back for.

       On the left of the block that sits on the editor, beside what the run is running as:
       one thing above the prompt rather than two, so that neither pushes the other up the
       screen. As wide as what is in it, the right-hand side taking the rest. */
    #pinned { height: auto; }
    #queued { display: none; width: auto; height: auto; max-height: 6; padding: 0 2;
              color: $text-muted; }
    #queued.waiting { display: block; }

    /* Above the prompt and unbordered, at most ten rows: what Claude Code offers a
       half-typed command in. The row under the cursor is coloured, not filled. */
    #offers { display: none; max-height: 10; padding: 0 2; background: $background;
              border: none; scrollbar-size: 0 0; }
    #offers.offering, #offers.hinting { display: block; }
    #offers > .option-list--option-highlighted {
        background: $background; color: $primary; text-style: none; }

    /* The prompt: a rule across, what you are typing behind a `❯`, a rule across. Which is
       how Claude Code draws its own -- no box, no bar, no shadow. */
    #above { width: 1fr; height: auto; padding: 0 1; color: $text-muted;
             text-align: right; }
    .rule { height: 1; color: $text-muted; }
    #prompt { height: auto; background: $background; }
    #caret { width: 2; color: $text-muted; }
    #editor { height: auto; max-height: 10; border: none; padding: 0;
              background: $background; }
    /* One row, cut at its end where it is too long for it: wrapped, what is past the end
       is on a row that is not drawn, and the line reads as though it had stopped. */
    #status { height: 1; padding: 0 2; color: $text-muted;
              text-wrap: nowrap; text-overflow: clip; }
    """

    #: Off, and its key given back. Nothing here is chosen from a dialog -- a `/` offers the
    #: commands and a flag offers whatever it is for -- so a palette of them over the top is a
    #: second way to say the same things, and one nothing else in this interface leads to.
    ENABLE_COMMAND_PALETTE = False

    BINDINGS: ClassVar = [
        Binding("ctrl+c", "interrupt", "interrupt", priority=True),
        # Textual's own is bound to leaving outright, which on a run being held apart from
        # the terminal would end a day's work on one keypress and without the question
        # `/exit` asks. It is not taken away -- a key somebody's fingers know is a key they
        # will press -- but it means what `/exit` means.
        Binding("ctrl+q", "exit", "exit", show=False, priority=True),
        # Up to the monitor, the screen the log is read from, as Claude Code goes up a level
        # with the same key. Only off an empty prompt, which `check_action` says: anywhere
        # else it is the editor's, moving back along what is being typed.
        Binding("left", "monitor", "monitor", show=False, priority=True),
        # Round the views: the conversations running, then the outworlders -- forward on
        # shift+tab, as Claude Code rounds its modes, and back on tab. Priority, since tab
        # and shift+tab are the screen's own way of moving the focus about, and there is
        # nowhere here for the focus to go.
        Binding("shift+tab", "attach_next", "next view", priority=True),
        Binding("tab", "attach_previous", "previous view", priority=True),
        # Each view's own key, which opens it from anywhere (`shell.py`).
        *bindings(),
    ]

    def check_action(
        self,
        action: str,
        parameters: tuple[object, ...],  # noqa: ARG002  -- the same key, whatever it carries
    ) -> bool | None:
        """Whether one of the interface's own keys is live, with something up over it.

        Attaching to a conversation is not, twice over: a sheet is open in order to be
        answered, and both keys are its own while it is there, and the offers are open to be
        taken from, which is what tab does over them. A binding that is refused here is one
        the sheet or the editor is then offered rather than one that is swallowed, since the
        interface's own are priority bindings and would otherwise be matched first wherever
        the cursor was.

        Args:
          action: What the key would do.
          parameters: What it would do it with.

        Returns:
          Whether to run it.
        """
        if (
            action in ("monitor", "attach_next", "attach_previous")
            and self.shell.held() is not None
        ):
            # The log's own keys, and the keys are in a zone: the view open there has its
            # own use for the arrows and for tab, as a sheet has.
            return False
        if action == "monitor":
            # From the log alone, and only with nothing typed or offered: the monitor is up
            # already over anything else, and a sheet has its own use for the arrows. Never
            # in a chat, which is one conversation and has no graph to draw.
            return (
                len(self.screen_stack) == 1
                and not self.chatting()
                and not self.query_one(Editor).typed
                and not self.query_one("#offers", OptionList).has_class("offering")
            )
        # Every other one of ours is either the editor's, which a sheet has taken the focus
        # from, or means the same thing wherever it is pressed.
        if action not in ("attach_next", "attach_previous"):
            return True
        if len(self.screen_stack) > 1:
            return False
        # Asked of whatever is on the screen rather than of one widget, since a key may be
        # pressed before the offers themselves have been laid out.
        offering = any(offers.has_class("offering") for offers in self.query("#offers"))
        # Nor where they are still to be worked out: the prompt has tab then, behind the
        # letters it came with, and gives it back where nothing is offered.
        behind = any(editor.behind for editor in self.query(Editor))
        return not (action == "attach_previous" and (offering or behind))

    def action_quit(self) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        """Leaves, having first stopped whatever was running.

        A flow is a loop and a turn can think for minutes, so leaving without stopping it
        would leave the interface gone and the work going -- which reads as a hang. Runs held
        in this process go with it; runs a host holds are forced to a stop for everybody,
        which is what `stop it, then leave` asks for, and are otherwise left alone.
        """
        self._quitting = True
        if self._run is not None or self._stopping is not None:
            # Asked here rather than in the background: this process is about to go, and a
            # request on a thread of its own would go with it before it was sent.
            with contextlib.suppress(Exception):
                self._link.asked({"do": "force"}, seconds=_PATIENCE)
        self._close_btw()
        self.exit()

    @work
    async def action_exit(self) -> None:
        """Closes the interface, having first asked what is to become of a running flow.

        Closing the interface and stopping the run are two things wherever the runs are held
        somewhere this interface closing cannot reach: the flow goes on taking its turns for
        whoever else is reading it, and the next `hmz` here reads it from the top. So it is
        asked rather than assumed, and it is asked only where there is something to ask about
        -- with nothing running, `/exit` is a window being closed.

        What it lets go of is this interface and nothing else: another reading the same runs
        goes on reading them, and whatever this one held for a role is anybody's again.
        """
        if self._run is None or self.chatting():
            self._leaves()
            return
        said = await self.push_screen_wait(Leaves(held=True))
        if said == STOPS:
            self.action_quit()
        elif said == DETACHES:
            self._leaves()

    def _leaves(self) -> None:
        """Leaves without asking: letting go of a run a host holds, closing on any other.

        Which is all leaving a chat ever is -- leaving ends no chat, so there is nothing
        to ask -- and what `/exit` does once it has been told to leave a flow running. A run
        a host holds goes on for whoever else reads it; one held here goes with the process.
        """
        if self._run is None:
            self.action_quit()
            return
        self._quitting = True
        self._close_btw()
        self._link.close()
        self.exit()

    def get_css_variables(self) -> dict[str, str]:
        """The theme's variables, with humanfia's own given a value in a theme that has none."""
        return {**humanfia.FALLBACK, **super().get_css_variables()}

    async def action_view(self, name: str) -> None:
        """Opens a view, or closes it where it is already the one open in its zone."""
        await self.shell.toggles(name)

    def action_interrupt(self) -> None:
        """Takes back the nearest thing there is to take back, on a press or two or three.

        The half-written line first, if there is one, which is what ctrl+c does in every
        terminal there is and what nobody presses it twice for.

        With nothing typed it is the run, and it is asked twice: a flow is a day's work
        behind a key that is also pressed by mistake, so the first press says what the next
        one does and the second one does it. Every agent is told to take no further turn, so
        the turn running now is closed out and the loop ends rather than handing on.

        A third press does not wait for it. A flow that has been told to stop unwinds in its
        own time -- a loop sleeps off its round, a server is given its seconds -- and a third
        press closes every conversation still open under whatever turn it is in, which is the
        backend's process going. That is the last thing a key can do about a flow.

        With nothing running it is the interface, asked the same way: twice, because leaving
        is not what ctrl+c means anywhere else and a first press that left would be a run
        somebody ended while reaching to clear a line. In a chat it is the interface whatever
        is going on, as it is in Claude Code: a key never stops a chat, only leaves it.
        """
        editor = self._prompt()
        if editor.text:
            editor.text = ""
            self._presses = 0
            return
        now = time.monotonic()
        # A press long enough after the last is the first of its own gesture: nobody
        # remembers pressing this two minutes ago, and the line that said what the next one
        # would do has been gone for most of that.
        self._presses = self._presses + 1 if now - self._pressed < _AGAIN else 1
        self._pressed = now
        if self.chatting():
            if self._presses > 1:
                self._leaves()
            else:
                self.show(f"[dim]— {t('Press ctrl+c again to exit')} —[/dim]")
        elif self._run is not None:
            self._interrupts()
        elif self._forceable():
            # A flow told to stop and not yet gone. However long ago it was told: this is
            # the one thing left that a key can do about it, and asking for it twice over
            # would be asking twice about a run that ends by itself in a moment.
            self._forces()
        elif self._presses > 1:
            self.action_quit()
        else:
            self.show(f"[dim]— {t('Press ctrl+c again to exit')} —[/dim]")
        self._draw()

    def _prompt(self) -> Editor:
        """The prompt on the screen: the monitor's while it is up, the log's otherwise.

        Returns:
          The editor being typed at. The log's where a sheet is up over either, as it was
          before the sheet opened.
        """
        held = self.screen.query(Editor)
        return held.first() if held else self.query_one(Editor)

    def _reads_here(self) -> None:
        """Asks the daemon what this workspace remembers, and then what is installed here.

        As this is mounted: the agent a chat opens talking to, what `$<name>` prefers and the
        agent a role of the flow held ready falls back on.
        """
        kept = self._kept_here()
        self._chooses_agent(kept)
        if self._prefer_from == "settings":
            self._prefer = _prefer_of(kept)

    def _role_named(self, agent: str) -> str:
        """The agent role one agent of the run going or the last one fills, or "" for none."""
        ran = self._run or self._seen_last
        names: Mapping[str, str] = ran.names if ran is not None else {}
        return next((role for role, name in names.items() if name == agent), "")

    def _runs_as(self, agent: str) -> str:
        """What one agent runs, behind the role it fills: what its box says under its name."""
        role = self._role_named(agent) or agent
        return _DOT.join(
            part
            for part in (role if role != agent else "", self._runs_of(role).spec)
            if part
        )

    def compose(self) -> ComposeResult:
        """The transcript, the offers, the editor, the status; a zone either side; the keys.

        Nothing sits beside the log until it is asked for: a zone is closed, and takes no
        column, until a view is opened in it, so that a transcript read on its own has the
        whole width. What the flow is doing is on the monitor, which is gone up to when it
        is wanted.
        """
        with Horizontal(id="zones"):
            yield Zone(id="navigator")
            with Vertical(id="work"):
                yield Transcript(id="transcript")
                yield Choices(id="offers")
                # Both sides of the same block, right on top of the editor: what is waiting
                # to go on the left, what it would be going to on the right. Read from the
                # bottom up -- the last thing typed and the running total sit on the row
                # above the rule.
                with Horizontal(id="pinned"):
                    yield Static(id="queued")
                    yield Static(id="above")
                yield Static(id="rule-above", classes="rule")
                with Horizontal(id="prompt"):
                    yield Static(_YOURS, id="caret")
                    yield Editor(id="editor", show_line_numbers=False)
                yield Static(id="rule-below", classes="rule")
                yield Static(id="status")
            yield Zone(id="context")
        yield Hints(id="hints")

    def on_mount(self) -> None:
        """Says what this understands, then waits to be told something."""
        # Everything printed anywhere under this process lands in the transcript, which is what
        # makes a flow watchable: a session tees each agent's streams to ours as they arrive.
        self.begin_capture_print(self)
        self._welcome()
        # Which of Ai-chan's conversations are pinned and unread, as this person left them.
        ai_kept.remembers()
        # Reached now rather than as this was made, so that nothing the runs say arrives
        # before there is a screen to say it on: through this machine's daemon where no link
        # was handed over, and the run so far first however they are reached.
        if self._linked is None:
            self._linked = self._reaches("")
        self._hearing = self._linked
        self._me = self._linked.client
        self._linked.heard(self._hears(self._linked))
        self._reads_here()
        threading.Thread(
            target=self._requested, daemon=True, name="humanize-requests"
        ).start()
        # The flows a `$` or `/flow` offers, read off the loop before the first is typed.
        threading.Thread(target=flow_names, daemon=True, name="flows-offered").start()
        self._draw()
        self.shell.starts()
        self.set_interval(_REFRESH, self._draw)
        self.set_interval(_REFRESH, self._asks_to_install)
        self._asks_what_runs()
        self._asks_about_reports()
        self._freshens_flows()
        self._looks_for_resume()
        threading.Thread(
            target=self._tells_of_releases, daemon=True, name="humanize-releases"
        ).start()
        self._notices = Noticed(
            self._hears_notice,
            local,
            lambda name: remotes().client(name),
            reached,
        )
        self._notices.start()
        # The editor is the only thing to type at, so it is the only thing that takes focus:
        # a transcript or a list that could hold it would swallow the keystrokes meant for it.
        for elsewhere in self.query("#transcript, #offers"):
            elsewhere.can_focus = False
        self.query_one(Editor).focus()

    @work
    async def _asks_what_runs(self) -> None:
        """Asks what runs here, and takes what is known then as all there is to open on."""
        await self._asks_each()
        self._models_asked = True
        self._reads_agents()

    async def _asks_each(self) -> None:
        """Asks each backend here what it runs, for the account nobody chose, where it is due.

        Only the ones never asked or asked too long ago: what a CLI runs is kept, and this is
        the first filling of it -- the moment before that, there is nothing to offer at any
        of the sheets and nothing to open talking to -- and the refilling of one a vendor has
        since moved under.

        In the background and one at a time, because asking means starting a coding agent,
        or reaching the endpoint an account points one at: a prompt cannot wait on either, and
        six at once is six of them. A backend that will not answer is left alone rather than
        retried -- the `Refresh models` button under its models is what asks again.

        All of it of this machine's daemon: `flows.backends` for when each was last asked,
        `accounts.models` to ask one. A daemon asks the stale ones itself as it starts, so each
        is looked at again just before it is asked, and one the daemon has asked in the
        meantime is only read.
        """

        def asked() -> dict[str, str]:
            """When each installed CLI last said what it runs as the account nobody chose."""
            said = cast(
                "dict[str, Any]",
                _rpc(LOCAL_DAEMON, "flows.backends", seconds=_READING) or {},
            )
            clis = cast("dict[str, dict[str, Any]]", said.get("clis") or {})

            def own(held: dict[str, Any]) -> str:
                accounts = cast("list[dict[str, Any]]", held.get("accounts") or [])
                return next(
                    (
                        str(one.get("asked") or "")
                        for one in accounts
                        if one.get("name") == ""
                    ),
                    "",
                )

            return {cli: own(held) for cli, held in clis.items()}

        from hmz.sdk.frontend import overdue

        try:
            due = [cli for cli, when in (await apart(asked)).items() if overdue(when)]
        except _UNREACHED as why:
            self.log(f"failed to read which backends report their models: {why}")
            return
        for backend in due:
            try:
                if overdue((await apart(asked)).get(backend, "")):
                    await apart(
                        _rpc,
                        LOCAL_DAEMON,
                        "accounts.models",
                        {"cli": backend, "name": ""},
                        writes=True,
                    )
            except _UNREACHED as why:
                # Not raised at whoever opened the interface: nobody asked for this, and a
                # backend that will not answer is one to ask again from the models.
                self.log(f"{backend} failed to report available models: {why}")
                continue
            # Which may be the first model there is to open on, for an interface that opened
            # with nothing installed to talk to.
            self._reads_agents()

    def _tells_of_releases(self) -> None:
        """Says, once, that a newer release of Humanize is out, as this machine's daemon knows it.

        The daemon asks PyPI where what it keeps has got old, as it starts and a day at a time
        after, and says what it last learned as `newer` in every `session.hello`. One that has
        only just started may not have heard back yet, so where it says nothing it is asked
        once more, after the time PyPI is given to answer.

        On a thread of its own, which is what waiting for that holds up.
        """
        newer = _newer()
        if not newer:
            time.sleep(_HEARD)
            newer = _newer()
        # Closed before the daemon said, which leaves nobody to say it to.
        with contextlib.suppress(RuntimeError):
            if newer:
                self.call_from_thread(
                    self._says,
                    t(
                        "hmz {version} is out; run `hmz update` to update.",
                        version=newer,
                    ),
                )

    def on_print(self, event: events.Print) -> None:
        """Puts something printed under this process into the transcript, as a barred block.

        Where the runs are held in this process, which is where what a flow prints lands; a
        host apart from it says what is printed there as a `printed` message instead, which
        lands in the same place.

        Args:
          event: What was printed.
        """
        self._prints(event.text)

    def on_text_selected(self) -> None:
        """Puts what was just selected with the mouse on the clipboard.

        Letting go of a selection is the whole gesture. The interface has the mouse -- it is
        drawing the highlight itself, the terminal never having been told a drag was going on
        -- so a selection nobody copied is one that goes nowhere.

        What is copied is the text the transcript was written as rather than the screen: a
        line that took four rows comes back as the line, without the breaks the width put in
        it and without the spaces that padded each row out to the edge.
        """
        self.copied(self.screen.get_selected_text() or "")

    def action_attach_next(self) -> None:
        """Reads the next view round the ring, which is what shift+tab is for."""
        self._attach_by(1)

    def action_attach_previous(self) -> None:
        """Reads the one before it, which is what tab is for."""
        self._attach_by(-1)

    def steps_back(self) -> bool:
        """Reads the view before this one, for a tab the prompt had and offered nothing on.

        Returns:
          Whether tab does that where the interface stands: with nothing up over the log.
        """
        if len(self.screen_stack) > 1:
            return False
        self.action_attach_previous()
        return True

    def _attach_by(self, step: int) -> None:
        """Moves what is being read one step round the ring, either way.

        Args:
          step: How far, and which way.
        """
        ring = self._ring()
        if not set(ring) - {self._attached, self._reading()}:
            return  # nowhere else to step, which the status line offers no key for
        # From where the one being read stands -- an agent's being where the conversation it
        # is in stands -- and from either end where it is not on the ring at all: an agent
        # that has stopped since it was stepped onto, which is left up until somebody asks for
        # something else, or the interface's own.
        here = self._attached if self._attached in ring else self._reading()
        at = ring.index(here) if here in ring else -1 if step > 0 else 0
        self._now_reading(ring[(at + step) % len(ring)])
        self._draw()

    def action_monitor(self) -> None:
        """Goes up to the monitor, the run drawn, which is what `←` off an empty prompt is.

        Never refused while a flow runs: it changes nothing about the run, so there is nothing
        for it to conflict with. It answers with the view to read -- a node picked out by
        name, working or not, which is what tab is held to -- or with nothing for `→`, which
        comes back to the one that was being read.
        """
        if any(isinstance(up, Monitoring) for up in self.screen_stack):
            return  # up already, under whatever is over it
        self.push_screen(
            Monitoring(
                monitor=lambda: self._monitor,
                drawn=self._boxes,
                sessions=self._branches,
                places=self._places,
                setup=lambda: (
                    self._run.flow if self._run is not None else self._flow_named,
                    self._agents_named(),
                    self._in_order(),
                    self._params,
                ),
                reading=lambda: self._attached,
                board=self._board,
                outworlders=self._outworlding,
                calls=lambda: self._called,
                whose=self._whose_said,
                frontends=self._reading_too,
                listed=self._monitor_listed,
                opened=self._monitor_opened,
                turned=self._turns_monitor,
                epic=self._epic,
                stop=self._stops,
                timelined=self._timelined,
                exomyth=self._exomyth,
                asking=self.asked_roles,
            ),
            self._back_from_monitor,
        )

    def _epic(self) -> dict[str, Any]:
        """The run in front of us as the epic's page reads it: as started, standing, spent.

        Returns:
          What it started as, its `state` -- `running`, `stopping`, or "" once over -- and
          what it has spent as `usage`, what of that is API-equivalent as `api_equivalent`,
          or nothing before any run.
        """
        spent = (
            self._usage if self._usage.get("run") == self._epic_as.get("run") else {}
        )
        return {
            **self._epic_as,
            # And stopping until it has ended, forced or not.
            "state": "running"
            if self._run is not None
            else "stopping"
            if self._stopping is not None
            else "",
            "usage": spent.get("usage"),
            "api_equivalent": spent.get("api_equivalent"),
        }

    def _stops(self, force: bool) -> None:  # noqa: FBT001 -- which of the two
        """Stops the run from the epic's page, as `/stop` does, or forces it as ctrl+c does.

        Args:
          force: Whether to close every session of a run already stopping.
        """
        if not force:
            self.action_stop()
        elif self._stopping is not None:
            self._forces()
            self._draw()

    def _timelined(self) -> bool:
        """Whether a run is going that Exomyth can draw: any but a chat, which has no timeline."""
        return self._run is not None and not self.chatting()

    def _exomyth(self) -> None:
        """Opens the epic of the run going in Exomyth, as its host names it.

        Asked rather than looked for: two runs of one flow may be going here, and the host
        says which epic is this one's.
        """

        def opens(answer: dict[str, Any]) -> None:
            self._opens_exomyth(str(answer.get("epic") or ""))

        self._asks("status", opens)

    @work(group="exomyth", exclusive=True)
    async def _opens_exomyth(self, named: str) -> None:
        """Opens one epic in Exomyth, as the daemon holding it says it whole.

        Read off the screen, of the daemon whose host runs it: this machine's, or the one
        followed.

        Args:
          named: The epic, by its name, or "" where its host has written none yet.
        """
        from .exomyth.screen import Exomyth

        if not named:
            self.show(t("The epic has not been written yet."), "dim")
            return
        daemon = self._afar[0] if self._afar is not None else LOCAL_DAEMON
        try:
            whole = await asyncio.to_thread(_rpc, daemon, "runs.get", {"name": named})
        except _UNREACHED as why:
            self.show(f"hmz: {why}", "red")
            return
        self.push_screen(Exomyth(ran_of(whole), daemon=daemon))

    def _turns_monitor(self, listed: bool) -> None:  # noqa: FBT001 -- what it was turned to
        """Remembers whether the monitor draws a list, for the next time it opens.

        Args:
          listed: Whether it does.
        """
        self._monitor_listed = listed

    def _back_from_monitor(self, key: str | None) -> None:
        """Reads what was picked on the monitor, or the log that was being read.

        Args:
          key: The view picked, or None for the one that was up before.
        """
        if key is not None:
            self._now_reading(key)
        self._draw()

    def _outworlding(self) -> list[str]:
        """The outworlders of the run, each a node of the monitor of its own.

        Returns:
          Their roles, in the order the flow declares them and then as they first asked.
        """
        return list(self._outworlders)

    def _board(self) -> BoardSeen | None:
        """The board this run has, or None for one whose flow does not talk to the person.

        The person's rather than the flow's: a flow is a function that returns, and the board
        outlives any one turn of it. As the runs last said it, what is written on it put and
        taken off by asking them.

        Returns:
          The board, or None where the flow being run declares no person.
        """
        return self._boarded

    def _reading_too(self) -> list[str]:
        """Every frontend reading the runs, this one first and said to be this one.

        Returns:
          Their names, in the order they arrived, and `you` beside this interface's own.
        """
        return [
            f"{name}{_DOT}you" if client == self._me else name
            for client, name in sorted(
                self._frontends.items(), key=lambda one: one[0] != self._me
            )
        ]

    def _boxes(self) -> list[Drawn]:
        """The agents that have worked, as the monitor draws them, in the flow's own order.

        The ones that have worked rather than the ones the flow declares. A flow may declare
        ten roles and reach three of them, and seven boxes that have never done anything are
        seven rows saying nothing -- the monitor is what the run *is doing*. Each appears as
        its first turn starts and stays for the rest of the run, which is what makes this a
        picture of the run growing rather than a list of what was configured.

        Returns:
          One per agent that has taken a turn, in the order the flow declares its roles, and
          nothing at all before the first turn of a run -- which is a monitor about what is
          set up rather than about what it is doing.
        """
        shape = self._monitor.shape()
        drawn: list[Drawn] = []
        for who in self._agents_seen():
            working = any(key in self._working for key in self._of(who))
            if not (working or shape.turns.get(who, 0)):
                continue
            drawn.append(
                Drawn(
                    who=who,
                    named=who,
                    runs=self._runs_as(who),
                    working=working,
                    reading=who == self._attached,
                    unread=self._unread(who),
                )
            )
        return drawn

    def _branches(self) -> list[Drawn]:
        """The sessions that have worked, as the monitor hangs them under their agents.

        Returns:
          One per session that has taken a turn, keyed `<agent>/<n>`, its agent's in the order
          the flow declares the roles they fill and each agent's in the order they were
          opened -- each saying which agent it is of and which environment it works in.
        """
        shape = self._monitor.shape(sessions=True)
        seen = self._agents_seen()
        return [
            Drawn(
                who=key,
                named=f"{agent}{_DOT}session {at}",
                runs=self._runs_as(agent),
                working=key in shape.working,
                # A session read on its own where it has a log of its own, and on its agent's
                # where it does not: that is the log reading it opens.
                reading=self._attached in (key, agent),
                unread=self._unread(key if key in self._kept else agent),
                of=agent,
                env=place_key(placed) if (placed := self._placed.get(key)) else "",
            )
            for key in sorted(
                shape.turns,
                key=lambda key: (
                    seen.index(key.partition("/")[0])
                    if key.partition("/")[0] in seen
                    else len(seen),
                    int(key.partition("/")[2] or 0),
                ),
            )
            for agent, _, at in [key.partition("/")]
        ]

    def _agents_seen(self) -> list[str]:
        """The agents the run has opened sessions for, by name, in the order of their roles."""
        named = self._named_by
        seen = list(dict.fromkeys(one.agent for one in list(self._seen.values())))
        seen.sort(
            key=lambda who: (
                named.index(role)
                if (role := self._role_named(who) or who) in named
                else len(named)
            )
        )
        return seen

    def _places(self) -> list[Placed]:
        """The environments the run's sessions work in, as the monitor hangs them under them.

        What the run said of each as it opened a session there, and what the flow declares of
        the role it fills: what it may do there and what it asks of the machine.

        Returns:
          One per environment, in the order a session first worked in it.
        """
        # The run's own, while there is one to read it off: another frontend may have started
        # a flow this one never set up, and the menu may have set up another since.
        ran = self._run or self._seen_last
        declared = {
            one.name: one
            for one in declared_places(ran.flow if ran else self._flow_named)
        }
        given = ran.envs if ran is not None else self._envs
        held: dict[str, Placed] = {}
        for key, placed in list(self._placed.items()):
            known = place_key(placed)
            was = held.get(known)
            went = str(placed.get("harness") or "")
            if was is not None:
                held[known] = was._replace(
                    sessions=(*was.sessions, key), harnesses=(*was.harnesses, went)
                )
                continue
            role = str(placed.get("role") or "")
            of = declared.get(role)
            held[known] = Placed(
                key=known,
                role=role,
                kind=str(placed.get("kind") or ""),
                target=str(placed.get("target") or ""),
                workdir=str(placed.get("workdir") or ""),
                given=given.get(role, ""),
                anchored=bool(placed.get("anchored")),
                grants=tuple(one.removesuffix("EnvMixin") for one in of.capabilities)
                if of is not None
                else (),
                needs=needs(of) if of is not None else (),
                image=of.image if of is not None else "",
                sessions=(key,),
                harnesses=(went,),
            )
        return list(held.values())

    @on(Editor.Sent)
    def _sent(self, event: Editor.Sent) -> None:
        """Takes what was typed as a command, a flow to start, the chat's own input, or words.

        In the order a line is read in: a side question in btw mode; one
        of Humanize's own commands; in a chat, a line starting with a sigil read as the
        chat's harness reads it at its own prompt; a `$` line starting a flow; any other
        command; and words, said.
        """
        line = event.text
        if not line:
            # Nothing typed, which opens the form of the question waiting, where one is: the
            # one key a question arriving mid-sentence asks for, and only once it is pressed.
            if (asked := self._answers_to()) is not None and self._form_of(asked):
                self._opens_form(asked)
            return
        if self._waits_for_agents(line):
            self._unsent = line, self._place()
            editor = self._prompt()
            editor.text = line
            editor.move_cursor(editor.document.end)
            self._draw()
            return
        # Written down whatever it turns out to be: a task, a word put into a running flow,
        # a command. All three were typed, and any of them may be worth typing again.
        self.history.add(line)
        # In btw mode every line that is not a command is one more side question: that is
        # what the mode is, and the flow is not told any of it.
        if self._btw is not None and not line.startswith("/"):
            self._said_by_you(line)
            self._btw_ask(self._btw, line)
            return
        # Humanize's own commands come first, wherever they are typed: in a chat those the
        # harnesses have too -- `/clear`, `/resume`, `/exit` -- do there what the harness's
        # own would, and none of them is the harness's to serve.
        if line.startswith("/") and line[1:].partition(" ")[0] in _BY_NAME:
            self._commands(line)
            return
        # Not over an Ai-chan conversation, which is drawn as a chat but has no harness's
        # input to read a line as.
        if (
            self.chatting()
            and self._ai is None
            and line[:1] in "$/!@"
            and self._natively(line)
        ):
            return
        # A `$` names the flow to run and, after it, what to run it on. Not while a question
        # is up: the next line typed is the answer to that, whatever it begins with, and an
        # agent left waiting on an answer that went off to start a flow is a stopped turn.
        if line.startswith("$") and self._answers_to() is None:
            named = _NAMED.match(line[1:])
            # The name, and then whitespace or the end of the line. Matched rather than split
            # on, so that the space after `$` is not eaten the way splitting on runs of it
            # would eat it -- `$ ls -la` names nothing -- and so that a prompt written on the
            # line under the name is the prompt rather than part of it.
            at = 1 + named.end() if named else 0
            if named and (at == len(line) or line[at].isspace()):
                # Written down as it was typed, not as its halves go back together: a prompt
                # broken under the name is two lines, and one space is not what that was.
                self._said_by_you(line)
                self._quick_flow(named.group(), line[at:].strip())
                return
        if not line.startswith("/"):
            self._said(line)
            return
        self._commands(line)

    def _waits_for_agents(self, line: str) -> bool:
        """Whether a line needs an agent before it is known which there are.

        A flow to start does, what it was set up with here falling back on them, and the first
        line of a chat with no agent of its own. Such a line stays in the editor, where it can
        still be changed or taken back, and is sent once that is known.

        Args:
          line: The line, as it was typed.
        """
        if (
            self._run is not None
            or self._starting
            or self._ai is not None
            or self._ai_new is not None
            or self._btw is not None
        ):
            return False
        if line.startswith("$") or _STARTS_FLOW.match(line):
            return not self._agents_read
        return (
            not self._agents_known
            and self._chat_runs is None
            and not line.startswith("/")
            and not self._chat_id
            and self._continuing is None
            and self._afar is None
        )

    def _place(self) -> object:
        """Where a line sent now goes, to be compared with where one sent later would."""
        return (
            self._afar,
            self._slot,
            self._chat_id,
            self._continuing,
            self._run is not None,
        )

    def _sends_held(self) -> None:
        """Sends the line held, as enter would, unless it was changed or is of another place."""
        if self._unsent is None:
            return
        (line, place), editor = self._unsent, self._prompt()
        if editor.text.strip() != line or self._place() != place:
            self._unsent = None
        elif not self._waits_for_agents(line):
            self._unsent = None
            editor.text = ""
            self._sent(Editor.Sent(line))

    def _natively(self, line: str) -> bool:
        """Serves a line of the chat that starts with a sigil as its harness would, if it is one.

        Read against the chat's catalogue, the flows
        here and the chat's preference: a flow is started, the harness's own input and words are
        said to the chat, and what only the harness's own interface serves is refused saying
        so. A `/` naming nothing of a catalogue that holds no `/` entry, or of one not yet
        listed, is said as text.

        Args:
          line: The line, as it was typed.

        Returns:
          Whether it was served here; False for a line that is a command of Humanize's.
        """
        # Its name ended by any whitespace, as a `$` line's is, and a task put on the line
        # under it: read as the name and what follows it. A shell command or a path is read
        # as it was typed.
        head, *rest = line.split(None, 1) if line[0] in "$/" else [line]
        reading = " ".join([head, *(one.strip() for one in rest)])
        resolved = resolve(
            reading,
            catalog=self._natives,
            flows=flow_names(),
            prefer=self._prefer,
            listed=self._listed,
        )
        if resolved.kind == "reserved":
            return False
        if resolved.kind == "flow":
            self._said_by_you(line)
            self._quick_flow(resolved.name, resolved.rest)
        elif resolved.kind == "refused":
            self._said_by_you(line)
            self.show(f"hmz: {resolved.why}", "red")
            self._presses = 0
            self._draw()
        else:
            self._said(line)
        return True

    def _commands(self, line: str) -> None:
        """Carries out one command line, or says why it is not one that can be carried out.

        Args:
          line: The line, starting with `/`.
        """
        self._said_by_you(line)
        name, _, rest = line[1:].partition(" ")
        try:
            argv = shlex.split(rest)
        except (
            ValueError
        ) as error:  # an unbalanced quote is a line to correct, not a crash
            self.show(f"hmz: {error}", "red")
            return
        command = _BY_NAME.get(name)
        if command is None:
            self.show(f"hmz: {t('No such command: `/{name}`.', name=name)}", "red")
            return
        if (kind := self._view_kind()) not in command.where:
            works = ", ".join(_viewed(one) for one in _VIEWS if one in command.where)
            said = t(
                "`/{name}` is only available on {works}, not on {here}.",
                name=name,
                works=works,
                here=_viewed(kind),
            )
            self.show(f"hmz: {said}", "red")
            return
        # And only while there is something for it to do, which is when it is offered. Said
        # rather than done, and in the words the command would have used: a command typed out
        # while it is not offered is somebody asking why not.
        if command.refuses is not None and (why := command.refuses(self)):
            self.show(f"hmz: {why}", "red")
            # Nor is a press made before it left standing: a line typed in between is two
            # gestures, and the press after it is a first press -- not one that leaves.
            self._presses = 0
            self._draw()
            return
        command.does(self, argv)

    def action_stop(self) -> None:
        """Stops the flow on a line typed rather than a key pressed, and asks once for it.

        The key asks twice because a day's work is behind a key that a finger also lands on
        by mistake. Nothing is typed by mistake: writing `/stop` out and sending it is the
        deliberation the second press stands in for, so asking again would be a question with
        one answer.

        Reached only while a flow runs: with none, or with one already stopping, the command
        is not offered and a line naming it is turned down saying which (`refused_stop`).

        The count of presses goes back to nothing, which is what the second press does after
        it stops a flow. A `/stop` is not a press and must not be counted as one -- but
        neither may it leave a press made before it standing, or the press made after it
        would be the second of a gesture the command interrupted.

        Following an Ai-chan conversation it stops her open turn alone, and the conversation
        goes on between turns; and so it does a chat's, which it never ends.
        """
        if self._ai is not None:
            self._asks("stop")
        elif self.chatting():
            self._asks("chat.stop", slot=self._slot)
        else:
            self.action_stop_flow()
        self._presses = 0
        self._draw()  # rather than at the next tick: it was just typed

    def on_unmount(self) -> None:
        """Lets go of the runs as the interface goes, however it goes.

        Runs held in this process go with it -- nothing else would ever close them -- and
        runs a host holds are left to it and whoever else is reading them. Said to nobody
        rather than to the transcript, which has gone with everything else.
        """
        self._quitting = True
        self._close_btw()
        ai_kept.keeps()
        if self._notices is not None:
            self._notices.close()
        let_go()
        if self._linked is not None:
            self._linked.close()
        self._requests.put(None)

    def _requested(self) -> None:
        """Asks every request put in, in order, until the interface goes: the one thread."""
        self._requests.asks(self._does)

    def _does(self, asked: Asked) -> None:
        """Asks one request, off the screen's thread, and hands the screen what came of it."""
        try:
            answer = (
                self._chat_asked(asked.request, asked.afar)
                if asked.do.startswith("chat.")
                else self._link.asked(asked.request)
            )
        except Exception as why:  # noqa: BLE001 -- a refusal, or runs gone: said either way
            self._on_screen(self._turned_down, asked, why)
        else:
            self._on_screen(self._answered_with, asked, answer)

    def _has_left(self, asked: Asked) -> bool:
        """Whether the screen has gone on to another host than the one asked."""
        return (asked.at or asked.place) not in (None, (self._afar, self._slot))

    def _answered_with(self, asked: Asked, answer: dict[str, Any]) -> None:
        """Does what is to be done with an answer, unless it is of a chat the screen left."""
        if asked.then is not None and (asked.late or not self._has_left(asked)):
            asked.then(answer)

    def _turned_down(self, asked: Asked, why: Exception) -> None:
        """Says a refusal: in the transcript, or in a card where that is another chat's."""
        left = self._has_left(asked)
        if left and not asked.quiet:
            # By what was said, which is all this chat may have to be known by.
            line = str(asked.request.get("task") or asked.request.get("text") or "")
            about = _DOT.join(one for one in (_clipped(line, _ABOUT), str(why)) if one)
            self.notify(
                escape(about),
                title=_told("failed"),
                severity="error",
                timeout=_TOLD_LATE,
            )
        elif not asked.quiet:
            self.show(f"hmz: {why}", "red")
        if asked.refused is not None and (asked.late or not left):
            asked.refused()
        if asked.failed is not None and not left:
            asked.failed(why)

    def _asks_to_install(self) -> None:
        """Asks whether to install hmz where a daemon asks it, over whatever is on the screen.

        One daemon at a time, and the question goes, unanswered, once its daemon no longer
        asks.
        """
        names = asking()
        shown = self._installing
        if shown is None:
            if names:
                self._installing = Installs(names[0])
                self._installs(self._installing)
        elif shown.daemon not in names and shown is self.screen:
            shown.dismiss(None)

    @work
    async def _installs(self, asked: Installs) -> None:
        """Puts the question up, and gives its daemon the answer: esc is not now."""
        said = await self.push_screen_wait(asked)
        # Nothing to one that no longer asks, as where the question went unanswered.
        remotes().answer(asked.daemon, said == "yes")
        self._installing = None

    @work
    async def _asks_about_reports(self) -> None:
        """Asks, once, whether Humanize reports its own failures.

        Only where nobody has been asked yet, and only here: the interface is the one thing
        Humanize has that has somebody at it. A headless run reports if this was answered yes
        and is silent otherwise -- silence is not consent, and a question nobody is there to
        answer is a run that has stopped.

        Left unanswered by esc, which is asked again next time rather than taken as a no. And
        what the interface knows about the machine is said here either way, so that a report
        made later carries it: registered rather than gathered, so nothing is looked at on a
        machine that reports nothing.

        The answer is this machine's daemon's to keep (`reports` of `settings.*`); what this
        process reports is its own, started or stopped here on what the daemon keeps.
        """
        about("machine", _machine)
        answer: object = self._opened_on.get("reports")
        if isinstance(answer, bool):
            answered(enable_sentry=answer)
            return
        if "reports" not in self._opened_on:
            # A daemon not reached says nothing of what was answered: not a question to put.
            return
        said = await self.push_screen_wait(Reports())
        if said is None:
            return  # asked again next time: walking away is not an answer
        try:
            await asyncio.to_thread(keeps_here, str(Path.cwd()), reports=said == "on")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: {escape(str(why))}", "red")
            return  # not written down, so asked again next time
        answered(enable_sentry=said == "on")
        told = (
            t("Error reporting is enabled, and `/settings` turns it off.")
            if said == "on"
            else t("Error reporting is disabled, and `/settings` turns it on.")
        )
        self.show(f"[dim]{told}[/dim]")

    def action_settings(self, page: str = "") -> None:
        """Opens every setting Humanize has, which is what `/settings` is for.

        Five pages: what is true of this machine, what is remembered about this workspace,
        the accounts agents run as, the machines environments go on, and where a turn goes
        when it cannot run -- opened on the screen of them all, or inside the one named, so
        that the page somebody came for is not a walk away. Not refused while a flow runs --
        what lands at once does not touch what is running, and what does not says when it
        will. What it was answered with comes back as a message rather than to here.

        The flowverses were a page here once, and are `/flow`'s now: asked for by that name,
        the flow menu opens on them, saying so, rather than refusing a word somebody's fingers
        know.

        Args:
          page: Which page to open inside, by its name, or "" for none of them.
        """
        if page.lower() == MOVED:
            if self._run is not None:
                self.show(
                    "hmz: "
                    + t(
                        "Flowverses are on `/flow` now, which offers them while no flow runs."
                    ),
                    "red",
                )
                return
            self.show(f"[dim]{t('Flowverses are on `/flow` now.')}[/dim]")
            self.action_flow(page=VERSES)
            return
        opens = page_of(page) if page else None
        if page and opens is None:
            self.show(
                "hmz: "
                + t(
                    "`/settings` has no page {page}; the pages are {pages}.",
                    page=repr(page),
                    pages=", ".join(_PAGES),
                ),
                "red",
            )
            return
        self._opens_settings(opens)

    @work(exclusive=True, group="settings")
    async def _opens_settings(self, page: int | None) -> None:
        """Opens the settings menu, on what the daemon says is installed here.

        Or on what it last said, where it does not say in :data:`_SOON`: a daemon that cannot
        bring the packages of the drivers may be one with a setting to change. And not over what
        has been opened meanwhile.

        Args:
          page: Which page to open inside, or None for the screen of them all.
        """
        asked_on = self.screen
        try:
            agents, unavailable = await asyncio.wait_for(apart(agents_here), _SOON)
        except TimeoutError:
            agents, unavailable = dict(self._agents), {}
        if self.screen is not asked_on:
            return
        agents.update(unavailable)
        self.push_screen(Adjusts(agents, page=page, unavailable=frozenset(unavailable)))

    @on(Adjusts.Settled)
    def _took_settings(self, event: Adjusts.Settled) -> None:
        """Does what the settings menu was holding, at once wherever it can be done at once.

        Args:
          event: What it answered with: only what was changed, and what the pages that
            write for themselves did.
        """
        said = event.said
        for one in said.told:
            self.show(one)
        if not self._chat_id:
            # What the pages wrote for themselves is the next chat's, and with no chat had
            # here yet the next line starts it: a chat that is going keeps its own.
            kept = self._kept_here()
            self._chooses_agent(kept)
            if self._prefer_from == "settings":
                self._prefer = _prefer_of(kept)
            self._draw()
        if said.enable_sentry is not None:
            # Written down by the menu, on the daemon; reporting from this process starts or
            # stops now rather than at the next start.
            answered(enable_sentry=said.enable_sentry)
            told = (
                t("Error reporting is enabled.")
                if said.enable_sentry
                else t("Error reporting is disabled.")
            )
            self.show(f"[dim]{told}[/dim]")
        if said.notifications is not None:
            self._wanted = preferences({"notifications": said.notifications})
        if said.details is not None:
            # Written down by the menu, on the daemon.
            self._details = said.details
            told = (
                t("Details are on: tool calls, thinking and backend output are shown.")
                if said.details
                else t("Details are off: only the responses of turns are shown.")
            )
            self.show(f"[dim]{told}[/dim]")
            self._draw()  # and the status line says which mode this is in from now on
        if said.forget:
            # Forgotten by the menu, on the daemon. What this interface opened on is already
            # in hand, so it is the next one that opens without it.
            self.show(
                "[dim]"
                + t(
                    "Cleared the settings saved for this folder; Humanize opens "
                    "without them next time."
                )
                + "[/dim]"
            )
        for cli, name in said.corrected:
            self._asks_again(cli, name)

    @work
    async def _asks_again(self, cli: str, name: str) -> None:
        """Asks a corrected account's CLI what it runs now, and says what it answered.

        In the background, as a new account's are: the list kept was the answer of where the
        account signed in before, and an agent offered models from a gateway it has left is
        an agent whose first turn fails.

        Args:
          cli: The backend.
          name: The account.
        """
        runs, why = await asks(cli, name)
        named = {"cli": escape(cli), "name": escape(name)}
        if runs:
            self.show(
                f"[dim]{t('{cli} supports {n} models as {name}.', n=runs, **named)}[/dim]"
            )
        elif why:
            self.show(
                "hmz: "
                + t(
                    "Could not get models for {cli} as {name}: {why}; retry from the "
                    "model row of an agent using this account.",
                    why=escape(why),
                    **named,
                )
            )
        else:
            self.show(
                "hmz: "
                + t(
                    "Could not get models for {cli} as {name}; retry from the model "
                    "row of an agent using this account.",
                    **named,
                )
            )

    def _hears_notice(self, daemon: str, notice: dict[str, Any]) -> None:
        """Hands a notice of a kind wanted, as a daemon tells it on a thread, to the screen.

        What is wanted is asked of this machine's daemon here, off the screen's thread, as
        another interface may have changed it; or, where it is not reached, what it last said.

        Args:
          daemon: The daemon that told it, "" for this machine's.
          notice: The notice, as the daemon said it.
        """
        said = self._kept_here().get("notifications")
        if isinstance(said, dict):
            self._wanted = preferences({"notifications": said})
        wanted = self._wanted
        if not self._quitting and wanted["kinds"].get(str(notice.get("kind")), True):
            told = {**notice, "daemon": daemon}
            self.call_from_thread(self._notified, told, system=wanted["system"])

    def _notified(self, notice: dict[str, Any], *, system: bool) -> None:
        """Tells of one notice, where its epic or chat is not the one on the screen.

        A card in the corner, and a dot on its epic in `/epics` until that is opened -- a
        chat is no epic, and has no row there to dot; and,
        unless the system is turned off in Notifications, the terminal's bell and a system
        notification of it, which a terminal that knows the sequence shows.

        Args:
          notice: The notice, as its daemon said it, with `daemon`: "" for this machine's.
          system: Whether the system is told too.
        """
        shown = self._shows(notice)
        # The list of every chat and epic reads them again, and marks this one unread: this
        # machine's, which is the one it lists.
        if not notice.get("daemon"):
            lists_told(self, notice, unread=not shown)
        if shown:
            return
        kind = str(notice.get("kind") or "")
        epic = str(notice.get("epic") or "")
        # Dotted by its name, which is told apart only among this machine's epics.
        if epic and not notice.get("daemon"):
            self._unseen.add(epic)
            if isinstance(self.screen, Epics):
                self.screen.marks()
        about = str(notice.get("text") or notice.get("task") or "")
        where = Path(str(notice.get("workspace") or "")).name
        if notice.get("daemon"):
            # Of another machine: which, beside the workspace there.
            where = f"{notice['daemon']}:{where}"
        said = _DOT.join(
            one for one in (str(notice.get("flow") or ""), where, about) if one
        )
        title = _told(kind)
        self.notify(
            escape(said) or title,
            title=title,
            severity="error" if kind == "failed" else "information",
        )
        if system:
            # Through the terminal, while it is not what is being looked at (`own.py`).
            own.tells(self, os.environ, f"hmz: {title}", said)

    def _shows(self, notice: Mapping[str, Any]) -> bool:
        """Whether a notice's epic or chat is the one on the screen.

        That of the host attached to, on its log or on the monitor rather than under a menu
        -- by which it is rather than by the workspace, since every chat is on a host of its
        own and one turn done in another of them is news here; and of the daemon it is on.
        """
        epic, chat = str(notice.get("epic") or ""), str(notice.get("chat") or "")
        here = self._afar[0] if self._afar is not None else ""
        return (
            str(notice.get("daemon") or "") == here
            and (
                (bool(epic) and epic == self._epic_now)
                or (bool(chat) and chat == self._chat_now)
            )
            and (len(self.screen_stack) == 1 or isinstance(self.screen, Monitoring))
        )

    def action_resume(self, argv: Sequence[str] = ()) -> None:
        """Carries the last run here of a flow that can be picked up on: what `/resume` is for.

        `/epics` already offers this of whichever run you go into, and needing to find that
        row is the whole of what is wrong with it: a loop is left running overnight, the
        machine goes down, and what somebody who comes back to a stopped one wants is the
        work carried on rather than a list to look for it in. So this is the last run here of
        a resumable flow and no other -- a conversation had since is not a run to carry on,
        and there is nothing to choose, which is why it is a command rather than a row -- and
        a run that cannot be carried on says why rather than quietly handing the one before
        it over: a loop resumed from the day before yesterday because yesterday's died early
        is a day's work thrown away without anybody being told.

        Args:
          argv: Whatever was typed after the command, which is nothing: said back rather
            than dropped, since a run named here and quietly ignored would be somebody
            watching a different run start than the one they asked for.
        """
        if argv:
            self.show(
                "hmz: "
                + t(
                    "`/resume` takes no arguments; it resumes the last epic here, and "
                    "`/epics` chooses another."
                ),
                "red",
            )
            return
        if self.chatting():
            # What the harness's own `/resume` is in a chat: one of the chats had here, picked
            # and carried on.
            self._resumes_chat()
            return
        # Looked for again rather than taken from what the list was drawn from: that is as
        # it was, and this is somebody asking about now.
        # And what it finds is what the list goes by from now, over anything still looking.
        self._resume_looks += 1
        self._resumes_last()

    def _said(self, text: str) -> None:
        """Takes a line that is not a command, which is a message, an answer, or a word put in.

        In a chat, and wherever no flow is going, it is said to this interface's chat --
        the way a first message to Claude Code is the thing it is asked to do -- which puts
        the chat on the screen. With a flow running, it is the answer
        to whatever the flow stopped to ask that is this interface's to answer, or it goes
        to the agent taking its turn -- into the turn under way, or to the flow waiting to be
        told the next one.

        Args:
          text: What was said.
        """
        if (new := self._ai_new) is not None:
            # The first line of a new Ai-chan conversation, which is its task and makes it.
            self._ai_new = None
            self._said_by_you(text)
            self._makes_ai(new, text)
            self._draw()
        elif self.chatting() and self._ai is None:
            self._says_to_chat(text)
        elif (asked := self._answers_to()) is not None and self._form_of(asked):
            self._types_into_form(asked, text)
        elif asked is not None:
            # Set aside here rather than when the runs say it was answered, so that a second
            # line typed before they do answers the next question -- and put back where it
            # is refused, since the question is still waiting.
            question = str(asked["question"])
            self._answering.add(question)
            self._asks(
                "answer",
                refused=lambda: self._answering.discard(question),
                question=question,
                text=text,
            )
            self._draw()
        elif self._run is not None and self._view_kind() == "outworlder":
            # Nothing of its own is up, and a line typed here is for this outworlder alone:
            # left in the queue, whichever other outworlder asked next would take it.
            role = self._attached.removeprefix(_OUTWORLDER)
            said = (
                t("{role} is {who}'s to answer, not yours.", role=role, who=other)
                if (other := self._other(role))
                else t(
                    "{role} is not asking anything now; read another transcript to say "
                    "it to an agent.",
                    role=role,
                )
            )
            self.show(f"hmz: {said}", "red")
        elif self._ai is not None:
            # Into her open turn, or her next turn once her flow waits on what to say next:
            # `to=""` steers her open turn and also answers her between-turns listen wait.
            self._asks("say", text=text, to="")
        elif self._run is not None or self._starting:
            # Into the turn on the view being read, or the next one to start there: the runs
            # pin it above the prompt until it goes, and say who said it once it has. Asked
            # after the start before it, so a run still starting is the one it is said to.
            self._asks("say", text=text, to=self._attached)
        else:
            # No flow going, which leaves the chat to say it to.
            self._says_to_chat(text)


def _machine() -> dict[str, object]:
    """What the interface knows about this machine, for a report of something going wrong.

    Which coding agents are installed, which accounts exist and how each was signed in, and
    where flows come from -- each as this machine's daemon answers it (`flows.backends`,
    `accounts.list`, `flowverses.list`), where it answers within a glance. Names and counts
    only: an account's variables are named nowhere and its values are read nowhere.

    A report is made where the daemon may be what went wrong, so none is started for it and
    none is waited on: what it does not say at once is left out, and nothing is raised.

    Returns:
      The description, as plain values something can write out as YAML.
    """
    import platform

    from .flows.shelf import source_of

    found: dict[str, object] = {
        "python": platform.python_version(),
        "system": platform.system(),
    }
    # The cheap ones first: `flows.backends` reads every account's models.
    said = _glances("accounts.list", "flowverses.list", "flows.backends")
    backends = said.get("flows.backends")
    if backends is not None:
        found["clis"] = sorted(cast("dict[str, Any]", backends.get("clis") or {}))
    accounts = said.get("accounts.list")
    if accounts is not None:
        found["accounts"] = [
            {
                "cli": str(one.get("cli") or ""),
                "name": str(one.get("name") or "") or "as local",
                "way": str(one.get("way") or "") or "-",
            }
            for one in cast("list[dict[str, Any]]", accounts.get("accounts") or [])
        ]
    verses = said.get("flowverses.list")
    if verses is not None:
        found["flowverses"] = [
            {
                "name": str(one.get("name") or ""),
                "source": source_of(str(one.get("url") or "")) or "-",
                "fetched": bool(one.get("fetched")),
                "installed": int(one.get("installed") or 0),
                **({"error": str(one["error"])} if one.get("error") else {}),
            }
            for one in cast("list[dict[str, Any]]", verses.get("verses") or [])
        ]
        if verses.get("updates"):
            found["flow_updates"] = len(verses["updates"])
    return found


def _glances(*methods: str) -> dict[str, dict[str, Any]]:
    """What this machine's daemon answers to each method, asked without starting or waiting.

    One session, and :data:`_GLANCE` for all of it, saying hello included: a method it
    refused, answered with other than an object, or had not answered by then is left out,
    and one not reached leaves everything out.

    Args:
      methods: The methods, each taking nothing.

    Returns:
      Each answer, by its method.
    """
    said_of: dict[str, dict[str, Any]] = {}
    until = time.monotonic() + _GLANCE
    try:
        client = Client.local(kind="tui", start=False, seconds=_GLANCE)
    except Exception:  # noqa: BLE001 -- no daemon to ask is a report without its answers
        return said_of
    try:
        for method in methods:
            left = until - time.monotonic()
            if left <= 0:
                break
            try:
                said: object = client.call(method, seconds=left)
            except Exception:  # noqa: BLE001, S112 -- one it would not answer is left out
                continue
            if isinstance(said, dict):
                said_of[method] = cast("dict[str, Any]", said)
    finally:
        with contextlib.suppress(Exception):
            client.close()
    return said_of


def _newer() -> str:
    """A newer release of Humanize, as this machine's daemon says it in hello, or "".

    The daemon this interface reached as it opened, which is not started again for this.
    """
    try:
        with Client.local(kind="tui", start=False) as client:
            return client.newer
    except _UNREACHED:
        return ""


def commands() -> tuple[Command, ...]:
    """Every command of the editor, as the table declares them."""
    return _COMMANDS
