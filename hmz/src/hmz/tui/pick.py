"""The sheets: which flow, how it is set up, what each of its agents runs, and how it goes.

Every one of them is drawn as `/settings` is (:mod:`hmz.tui.settings`), on a screen of its own:
the way here across the top -- each menu it was opened from, any of them a click back to --
then the question and a line about it, the list in a bordered box with the row under the
cursor filled, a bar of buttons under it, and the keys under that. A value that is one of a
few -- an effort, a switch, a backend -- is picked out of every value it can take, dropped under
its row (:mod:`hmz.tui.dropdown`), rather than stepped along with the arrows across: a value
nobody has seen listed is a value nobody knows is there.

Two things are said in one place for the whole file. The keys are said at the bottom and
nowhere else: :meth:`Sheet._footed` builds that row, so that `no key said twice on one sheet`
is a rule about the whole row rather than about any line of it -- a sheet that wrote its own
had no way of knowing it had said `esc` in the line about itself and `esc` again at the
bottom. And whatever is to be done about a list rather than picked out of it -- searching it,
adding one more of what it is of, asking again what it is of, being rid of what the sheet is
about, answering a form, saving what the menu holds -- is a button under it rather than one
of its rows: each sheet says those as a list of :class:`Action`, drawn in its order with the
one that answers the menu last and apart, so that each menu is laid out as the last one was
and its way out never looks like one more thing to pick.

A flow is set up by role: each agent role it declares is a CLI, an account, a model and an
effort (:class:`Agent`); each environment role is a backend, a machine and a directory there
(:class:`Placing`), which is what `-e` writes; and beside them are the flow's own params and
what a run of it may spend. The order of one agent's
rows is the order of what depends on what: an account belongs to a backend and a model belongs
to the CLI that runs it, so neither can be asked before the CLI has been. The backends are read
one at a time, a tab apiece: the ones installed here plus an optional one the sheet can teach
somebody to install. Every model of
every CLI in one list is a list that grows each time any of them ships a model. The effort is
picked from the ones the model takes, dropped under its row.

The run itself, drawn, is not a sheet: it is the monitor, a screen of its own in
:mod:`hmz.tui.monitoring`.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import shlex
import textwrap
import threading
from collections.abc import Mapping
from dataclasses import replace
from enum import Enum
from functools import partial
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Literal,
    NamedTuple,
    Protocol,
    cast,
    get_args,
    get_origin,
    runtime_checkable,
)
from urllib.parse import unquote
from weakref import WeakKeyDictionary

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import to_json
from rich.cells import cell_len
from rich.markup import escape
from textual import events, on, work
from textual.await_complete import AwaitComplete
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.geometry import Offset
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from hmz.coganchor import backends
from hmz.coganchor.agents import driver
from hmz.model.accounts import AUTO, SWARM, Asked, Model, Provider, Way, name_refused
from hmz.model.accounts import asks as unanswered
from hmz.model.accounts import env as variables_of
from hmz.model.accounts import written as effort_written
from hmz.model.agents import Runs, parted
from hmz.model.budget import Budget, Graceful
from hmz.model.figures import lasting, money, thousands
from hmz.model.nous import DEFAULT, Graph, Node, Nous, graph_of, loops, names_of
from hmz.model.nous import shown as graph_shown
from hmz.model.nous import spec as nous_spec
from hmz.model.reports import KEPT, SENT
from hmz.model.verses import plain
from hmz.words import known, t

from . import humanfia
from .complete import paths
from .dropdown import Dropdown, Value, anchor
from .selecting import Choices

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Sequence

    from pydantic.fields import FieldInfo
    from textual.app import App, ComposeResult
    from textual.screen import Screen
    from textual.widgets.button import ButtonVariant

    from hmz.coganchor.agents import AgentBase
    from hmz.daemon import Hmz
    from hmz.model.epics import Ran
    from hmz.model.flows import AgentRole, Declaration, EnvRole
    from hmz.model.machines import (
        AppleContainerRuntime,
        DockerRuntime,
        Runtime,
        SlurmRuntime,
        SSHHost,
        SSHRuntime,
        SwarmRuntime,
    )
    from hmz.reach.daemons import Daemons as Registry
    from hmz.reach.routes import Route


__all__ = [
    "AI_MARKS",
    "AI_NEW",
    "DETACHES",
    "RESUMES",
    "STAYS",
    "STOPS",
    "Account",
    "Accounts",
    "Agent",
    "AiAsked",
    "AiChanNew",
    "AiChans",
    "AiForgets",
    "AiMarks",
    "AiRenames",
    "Backing",
    "Backups",
    "Catalogue",
    "Chosen",
    "Clis",
    "Configures",
    "Confirms",
    "Declared",
    "Does",
    "Doing",
    "Drafts",
    "Epics",
    "GraphForm",
    "Held",
    "Kept",
    "Leaves",
    "Made",
    "NodeForm",
    "NousForm",
    "NousPage",
    "Picks",
    "Places",
    "Popup",
    "Providers",
    "Repo",
    "Sheet",
    "Signing",
    "Signs",
    "Speaks",
    "Targets",
    "adding",
    "agents_here",
    "ai_chan",
    "ai_scope",
    "asks",
    "budget_from",
    "budget_of",
    "called",
    "catalogued",
    "chatting",
    "complete",
    "declaration",
    "declared_of",
    "declared_soon",
    "exported",
    "flows_here",
    "forget_declared",
    "handed_over",
    "hinted",
    "imported",
    "keeps_here",
    "kept",
    "kept_here",
    "made",
    "named_as",
    "nous_named",
    "opens_on",
    "params_model",
    "params_of",
    "ran_of",
    "read_machines",
    "reads",
    "runs_of",
    "serves",
    "sets_up_here",
    "setting",
    "settled",
    "signed",
    "signs_in",
    "spent",
]


def called(roles: Sequence[str], at: int) -> str:
    """What to call the agent being configured, which every step of configuring it says.

    In one place because it is said in three, and an agent that read as two different things
    between one step and the next would be two.

    Args:
      roles: The agent roles the flow declares, in the order it declares them.
      at: Which of them is being asked about, counting from zero.

    Returns:
      The role, which is what the flow calls it.
    """
    return (
        roles[at]
        if at < len(roles)
        else t("agent {at} of {total}", at=at + 1, total=len(roles))
    )


#: How far in a line under a heading sits.
_INDENT = "   "

#: The dot Claude Code separates the parts of a line with.
_DOT = " · "

#: The marker against the choice under the cursor, and against the one already in force.
_HERE = "❯"
_INFORCE = "✔"

#: What marks a thing told of that has not been opened since, as the page's sidebar marks one.
_UNREAD = "●"

#: What says a row opens onto a sheet of its own, and what says its values are dropped under
#: it to be picked from, as a `<select>` says so on a web page. Two marks because they are the
#: two things a row of a menu can be besides one that is written, and a reader who has to press
#: a key to find out which one they are on is a reader the row did not tell.
_OPENS, _DROPS = "▸", "▾"

#: What the ids a sheet makes up for itself are put under, beside the ones its rows are put up
#: under by name: the answer that takes a sheet's subject away, a row of a flow's roles that is
#: no role. Each carries a byte no name has in it, because the names beside them are names
#: somebody chose: a role may be called `budget` and an agent `another`, and one taken for the
#: other is one that can never be opened.
_APART_MARK = "\x1e"

#: What a sheet whose subject can be taken away answers with when it is to go: an account, a
#: runtime, a fallback rule. One spelling, so that it is one thing for the sheet that opened
#: them to read back, and one no name can be.
_TAKES_AWAY = f"{_APART_MARK}take-away"

#: How wide the column of names is before the line about each one starts. A model id
#: may hold slashes of its own -- Kimi Code's and opencode's are `provider/id` -- and is
#: shown as the CLI is given it, since a name shortened here is not the name of anything.
_LABEL = 26

#: How wide the column of field names under the diagram is, so the values line up beside
#: them.
_FIELD = 18

#: How often the monitor is redrawn, in seconds. It is read while a flow is running, which is
#: the whole point of it: a sheet that froze what it said the moment it opened would be a
#: snapshot of a run, and the run is what is being watched. Twice a second because the clocks
#: on it count in seconds, and a second hand that stutters reads as a run that has stalled.
_LIVE = 0.5


class Held(NamedTuple):
    """What one agent of a running flow is holding, and whether it is the one being read.

    Attributes:
      many: How many conversations it has open, which is none for an agent that has opened
        none and for every agent of a flow that is not running.
      reading: Whether this agent's transcript is the one on the screen. All of its
        conversations are that one transcript, so this is a yes or a no rather than which of
        them: an agent is what is stepped onto, and a loop that opens one conversation a
        turn runs them all down the same screen.
      unread: Whether it has said something since it was last looked at.
      working: Whether any of its conversations has a turn open. Which is the first thing
        somebody looks for with several agents going at once -- who is thinking and who has
        stopped -- and the only one of these that changes by itself.
    """

    many: int = 0
    reading: bool = False
    unread: bool = False
    working: bool = False


#: What says an agent is working and what says it is not. A filled circle and a hollow one:
#: the same two marks the sheets use for what is in force and what is not, and the one thing
#: on this line that moves on its own.
_WORKING, _IDLE = "●", "○"


def _holds(held: Held) -> str:
    """What one agent's conversations say about themselves beside what it runs.

    Args:
      held: What it is holding.

    Returns:
      Whether it is working, how many conversations it has, `reading` for the one whose
      transcript is on the screen and `unread` for one that has said something since it was
      last looked at. Nothing at all for an agent holding none, which is every agent of a
      flow that is not running.
    """
    if not held.many:
        return ""
    said = f"{_WORKING if held.working else _IDLE} {held.many}"
    if held.reading:
        return f"{said}{_DOT}{t('reading')}"
    return f"{said}{_DOT}{t('unread')}" if held.unread else said


def reads(
    named: tuple[str, ...], runs: Sequence[Runs], holding: Sequence[Held] = ()
) -> list[str]:
    """One line per agent role a flow declares: what it runs, and what it is holding.

    In one place because it is read in two -- above the prompt while a flow runs, and under
    the monitor before any agent has worked -- and an agent that read as two
    different things in them would be two. What it is holding is only asked for above the
    prompt, that being where a conversation is read and said to; the sheet asks for the same
    line without it, and it says nothing there.

    Args:
      named: What each of them is called: its agent's name and the role it fills once a
        run has said it, and the role alone before.
      runs: What each of them runs.
      holding: The conversations each of them has open, in the same order, or nothing at all
        for a flow that is not running -- which holds none.

    Returns:
      One line apiece, in the order the flow takes them.
    """
    return [
        _DOT.join(
            escape(part)
            for part in (
                named[at] if at < len(named) else "",
                one.spec,
                # The account it runs as, where it is not the one this machine is already
                # signed in as -- which is the line saying nothing new.
                one.provider,
                _holds(holding[at]) if at < len(holding) else "",
            )
            if part
        )
        for at, one in enumerate(runs)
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


class Drop(NamedTuple):
    """What a row whose values are dropped under it drops: every one of them, and which is in force.

    Attributes:
      title: What the row is called, which the list is headed with.
      values: Every value it can take, in order.
      current: The one in force, which is ticked.
      cursor: Which value the list opens on where not the one in force: a switch opens on the
        other of its two, so that enter twice turns it round as a switch is turned.
    """

    title: str
    values: Sequence[Value]
    current: str
    cursor: str | None = None


#: What a switch reads as, on every sheet that has one: the two words its dropped list says.
_YES, _NO = "on", "off"


def switch(values: Sequence[str]) -> bool:
    """Whether a row's values are a switch's: `on` and `off`, in either order.

    Args:
      values: Every value the row can take.

    Returns:
      True for the two words of a switch and nothing else.
    """
    return len(values) == 2 and set(values) == {_YES, _NO}  # noqa: PLR2004 -- two sides


def switched(title: str, current: str, means: tuple[str, str] = ("", "")) -> Drop:
    """The two values of a switch, dropped under its row, opening on the one it is not.

    Args:
      title: What the row is called.
      current: `on` or `off`, as it is now.
      means: What each of the two means, said beside it.

    Returns:
      The list.
    """
    return Drop(
        title,
        (Value(_YES, t("On"), means[0]), Value(_NO, t("Off"), means[1])),
        current,
        cursor=_NO if current == _YES else _YES,
    )


def _shade(style: str, said: str, *, here: bool) -> str:
    """Words in a colour, or in none on the row under the cursor.

    That row is drawn in the cursor's own pair of colours, which carry their own contrast
    whatever the terminal's are: grey or yellow words inside it are words on blue.

    Args:
      style: The colour, as markup names it.
      said: The words, unescaped.
      here: Whether they are on the row under the cursor.

    Returns:
      The words, as markup.
    """
    return escape(said) if here else f"[{style}]{escape(said)}[/]"


def _chip(
    value: str, moves: str, *, here: bool, caret: str = "", toggles: bool = False
) -> tuple[str, int]:
    """What a row says it is set to, as markup at the far end of it, and how many cells that is.

    A switch is a dot that is filled while it is on; a value picked from a list says so with
    the mark a `<select>` has, and one that opens a sheet of its own with the mark a link to
    one has; one written where it stands is what was written, with the block the next letter
    lands on while it is being written, and a dash while nothing is.

    Args:
      value: What it is set to, unescaped.
      moves: :data:`_DROPS` for a value picked from a list, :data:`_OPENS` for one opened
        onto, or "" for one written where it stands.
      here: Whether it is the row under the cursor.
      caret: What follows the value while it is being written, as markup one cell wide.
      toggles: Whether the row is a switch, whose values are `on` and `off`.

    Returns:
      The markup, and its width.
    """
    if toggles:
        dot = "●" if value == _YES else "○"
        word = t("On") if value == _YES else t("Off") if value == _NO else value
        if value == _YES and not here:
            return f"[$success]{dot}[/] {word} [$text-muted]{_DROPS}[/]", cell_len(
                word
            ) + 4
        said = f"{dot} {word} {_DROPS}"
        return _shade("$text-muted", said, here=here), cell_len(said)
    if not value and not moves and not caret:
        return _shade("$text-muted", "—", here=here), 1
    tail = (f" {moves}" if value else moves) if moves else ""
    shown = escape(value) if here else f"[$secondary]{escape(value)}[/]"
    return (
        f"{shown}{caret}{_shade('$text-muted', tail, here=here) if tail else ''}",
        cell_len(value) + (1 if caret else 0) + cell_len(tail),
    )


def _capitals(said: str) -> Content:
    """A title as a frame says it: in capitals, whatever it is drawn in kept.

    Args:
      said: The title, as markup.

    Returns:
      It, in capitals.
    """
    held = Content.from_markup(said)
    upper = held.plain.upper()
    # A letter whose capital is two letters would put what it is drawn in a letter out.
    return Content(upper, list(held.spans) if len(upper) == len(held.plain) else None)


def hinted(does: str) -> str:
    """What a key does, as the row of keys says it: in the words of :mod:`hmz.words`.

    A sheet not yet written in those words says its keys in lower case -- `open`, `back`;
    where the texts have the same word with a capital, as the page writes a button, that is
    what is said, so that one row of keys reads as one.

    Args:
      does: What the sheet says the key does.

    Returns:
      The text for it, or what was said where there is none.
    """
    capital = does[:1].upper() + does[1:]
    return t(capital) if known(capital) else does


def _worded(said: str) -> str:
    """What another part of Humanize says, in the words of :mod:`hmz.words` where it is one.

    An account's way of signing in says what it is in the page's own words, and a flow says
    what a parameter is in its own: the first is said in the language spoken, the second as
    it was written.

    Args:
      said: The text.

    Returns:
      It, in the language spoken where it is one of the words, else as it is.
    """
    return t(said) if said and known(said) else said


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
                listing.focus()
            return
        if isinstance(focus, Button):
            if by < 0 and listing.display:
                listing.focus()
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
            self.query_one("#choices", OptionList).focus()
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
                shown[(shown.index(focus) + by) % len(shown)].focus()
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

        Which on a list with nothing in it is the button that adds the first thing.
        """
        listing = self.query_one("#choices", OptionList)
        if listing.display and any(not one.disabled for one in listing.options):
            listing.focus()
            return
        for one in self._buttons():
            one.focus()
            return
        listing.focus()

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
        asks this before it draws, since being attached says nothing of the widgets.
        """
        return self.is_attached and self in self._interface().screen_stack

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
        seek.focus()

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
        :class:`Drafts` -- because walking out of one of those is a decision rather than a
        step back.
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
            :func:`_chip`.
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
          True where one is already open, which is a press to ignore.
        """
        if self._walking:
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

        Args:
          result: What the sheet is answered with.

        Returns:
          The waiting, as Textual's own does -- and a waiting on nothing for a second answer,
          there being nothing left to pop.
        """
        if self._answered:
            return AwaitComplete()
        self._answered = True
        return super().dismiss(result)

    def _fill(self) -> None:
        """Puts the choices up, which each sheet says for itself."""
        raise NotImplementedError

    def _ask(self) -> None:
        """Draws whatever is being asked for now, which each sheet says for itself."""
        raise NotImplementedError


#: What the sheet that asks about unsaved changes answers with.
_KEEP, _DROP = "keep", "drop"


class Drafts[T](Sheet[T]):
    """A sheet that holds everything changed in it until it is asked to apply the lot.

    Which is what makes several pages one menu: going to another applies nothing, so what is
    read on the second page is what the first page is holding rather than what is written
    down. Nothing lands until the menu is saved, from the button that saves it or as the
    answer to the question leaving it asks -- and esc on a menu holding changes asks, because
    walking out of one is a decision rather than a step back. Saving is that button and that
    answer and nothing else: a key that saved from anywhere would be one more key to know.
    """

    #: Whether anything has been changed since it opened, which is the whole of what esc has
    #: to ask about.
    _changed = False

    def changed(self) -> None:
        """Says that something has been changed, so that esc asks before throwing it away."""
        self._changed = True

    def _holding(self) -> bool:
        """Whether anything has been changed, which is what saving would land."""
        return self._changed

    def edited(self) -> None:
        """Takes a row changed and kept as a change the menu is holding."""
        self.changed()

    def applied(self) -> None:
        """Answers with everything held, which each menu says for itself."""
        raise NotImplementedError

    def _saves_all(self) -> Action:
        """The button the whole menu is saved from, last on a menu that holds anything."""
        return Action(
            _ACT_SAVE,
            t("Save"),
            t("save changes") if self._holding() else t("no changes yet"),
            self.applied,
            self._holding,
            "primary",
        )

    def leaving(self) -> None:
        """Asks whether to save what is held, and does whichever was asked for.

        Nothing at all where nothing was changed: a walk in to look and out again is not a
        question anybody wants asked of them.
        """
        self.closes()

    def closes(self) -> None:
        """Leaves altogether, asking first whether to save what is held, where anything is."""
        if not self._holding():
            self.dismiss(None)
            return
        self.asks_to_save()

    @work
    async def asks_to_save(self) -> None:
        """Puts the question up, and does what it is answered with.

        A walk back along the way across the top stops here, whatever is answered: it was a
        click on somewhere else, and this is a question about here.
        """
        showing = self._interface()
        _CLIMBS.pop(showing, None)
        said = await showing.push_screen_wait(Confirms())
        if said == _KEEP:
            self.applied()
        elif said == _DROP:
            self.dismiss(None)
        # And anything else is staying here, which is what a third answer is for.


class Chosen(NamedTuple):
    """What the flow menu was answered with: what to run, on what, and set up how.

    One answer rather than four, because the menu is one thing answered once: what is held
    on each of its pages lands together when it is saved, or none of it does.

    Attributes:
      flow: The flow to run, by the name it was offered under.
      agents: What each of its agent roles runs, by role.
      envs: Where each of its environment roles is, by role, as `-e` spells one.
      params: What the flow itself is set up with, or None for a flow that takes no params
        and one that was left at its defaults.
      budget: What a run of it may spend, or None for none -- which no flow may be run with,
        and which is here only for a menu that answers before one was set.
      profile_flow: Whether a run of it profiles the flow's own Python, as well as tracing
        it.
      profile_environment: Whether a run of it profiles the programs its agents start, as
        well as tracing them.
      backup: The backup targets an epic of it goes to, by name, or None for the defaults.
    """

    flow: str
    agents: dict[str, Runs]
    envs: dict[str, str] = {}  # noqa: RUF012 -- a NamedTuple's default, never written to
    params: BaseModel | None = None
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    backup: tuple[str, ...] | None = None


class Declared(NamedTuple):
    """What a flow declares that the menu asks about, as this machine's daemon says it.

    Attributes:
      agents: The agent roles somebody chooses an agent for, in the order the flow declares
        them. An `Outworlder` role is whoever is at this prompt, and is not among them.
      envs: The environment roles somebody names a place for, and then the pools, which are
        given a place as an environment role is. A `LocalEnv` role is the workspace a run is
        started in, and is not among them either.
      params: What the flow can be set up with, read back out of the schema the daemon
        answers it as.
      resumable: Whether a run of it can be picked up where it left off.
      outworlders: The `Outworlder` roles, by name, in the order the flow declares them:
        whoever is at this prompt, once apiece, each with a transcript of what it asks.
    """

    agents: tuple[AgentRole, ...]
    envs: tuple[EnvRole, ...]
    params: type[BaseModel]
    resumable: bool = False
    outworlders: tuple[str, ...] = ()

    @property
    def roles(self) -> tuple[str, ...]:
        """The agent roles, by name, in the order the flow declares them."""
        return tuple(one.name for one in self.agents)

    @property
    def places(self) -> tuple[str, ...]:
        """The environment roles, by name, in the order the flow declares them."""
        return tuple(one.name for one in self.envs)


#: What a daemon answered `flows.get` with for each flow, by the daemon, the workspace it was
#: asked in and the flow -- or why it refused to, in its words. Kept while a page is open on
#: it: what a flow declares is read once, never as something is drawn, and read again when a
#: page opens or lands something that may change it (:func:`forget_declared`).
_DECLARED: dict[tuple[str, str, str], Declaration | str] = {}


def forget_declared(flow: str | None = None) -> None:
    """Lets go of what was answered of a flow, for it to be asked of the daemon again.

    Called where a page opens on flows and where something lands that may have changed one --
    an install, an update, an edit, a set-up saved -- rather than on a clock.

    Args:
      flow: The flow, by the name it is offered under, or None for every flow.
    """
    for key in list(_DECLARED):
        if flow is None or key[2] == flow:
            _DECLARED.pop(key, None)


def declaration(flow: str, daemon: str | None = None) -> Declaration | str:
    """What a daemon says a flow declares, or why it will not say.

    Asked once per flow and kept (:data:`_DECLARED`), so called off the event loop the first
    time and anywhere after. Only the daemon's 404 is kept as the flow's refusal: a daemon
    that could not be reached, or failed to answer, is asked again next time, rather than
    the flow being held broken.

    Args:
      flow: The flow, by the name it is offered under.
      daemon: The daemon, by name: this machine's, in the workspace the interface runs in,
        unless another is named, in its user's home. None for this machine's.

    Returns:
      The declaration, or why the daemon refused it -- a flow not on offer there, or one that
      will not load -- in its words, or why it could not be asked.
    """
    daemon = daemon or LOCAL_DAEMON
    within = _machine_wide(daemon)
    key = (daemon, within.get("workspace", ""), flow)
    held = _DECLARED.get(key)
    if held is not None:
        return held
    from hmz.model.flows import Declaration
    from hmz.rpc import Code, RpcError

    try:
        said = _rpc(daemon, "flows.get", {**within, "name": flow})
    except _UNREACHED as why:
        refused = why.__cause__
        if not isinstance(refused, RpcError) or refused.code != Code.NOT_FOUND:
            # Not a refusal of the flow, but of this call: asked again next time.
            return str(why)
        held = str(why).removeprefix(f"{flow} cannot be set up: ")
    else:
        held = Declaration.read(cast("Mapping[str, Any]", said or {}))
    _DECLARED[key] = held
    return held


#: The flows being asked of this machine's daemon off the event loop by :func:`declared_soon`.
_ASKING_DECLARED: set[str] = set()
_ASKING_LOCK = threading.Lock()


def declared_soon(flow: str) -> Declaration | str | None:
    """What this machine's daemon has said a flow declares, without waiting for it to say.

    For what is drawn: a flow not yet asked about is asked off the event loop, once at a time,
    and is answered at the next drawing.

    Args:
      flow: The flow, by the name it is offered under.

    Returns:
      What :func:`declaration` answered, or None while it has not yet.
    """
    within = _machine_wide(LOCAL_DAEMON)
    held = _DECLARED.get((LOCAL_DAEMON, within.get("workspace", ""), flow))
    if held is not None:
        return held
    with _ASKING_LOCK:
        if flow in _ASKING_DECLARED:
            return None
        _ASKING_DECLARED.add(flow)

    def asks() -> None:
        try:
            declaration(flow)
        finally:
            with _ASKING_LOCK:
                _ASKING_DECLARED.discard(flow)

    threading.Thread(target=asks, name="flow-declared", daemon=True).start()
    return None


def declared_of(flow: str, daemon: str | None = None) -> Declared | None:
    """What a flow declares, or None for a flow that will not load.

    Args:
      flow: The flow, by the name it was offered under -- not by the file that name resolves
        to, since a module may hold several and which of them was asked for is the half after
        the colon.
      daemon: The daemon to ask, as :func:`declaration` takes it.

    Returns:
      Its roles, params and marks, and None where the daemon would not say -- which is a flow
      to report rather than a reason for a menu not to draw.
    """
    from hmz.model.flows import params_model as modelled

    said = declaration(flow, daemon)
    if isinstance(said, str):
        return None
    try:
        params = modelled(said.params or {})
    except Exception:  # noqa: BLE001 -- a schema nothing here reads is a flow to report
        return None
    return Declared(
        tuple(one for one in said.agents if not one.auto),
        tuple(one for one in said.envs if not one.auto),
        params,
        resumable=said.resumable,
        outworlders=tuple(one.name for one in said.agents if one.auto),
    )


#: What this machine's daemon last said of each CLI as `flows.backends` answered it: whether
#: it may be fallen back on in this workspace, what is missing for each and the line that
#: adds it, and which are still to install. Written wherever that is asked
#: (:func:`agents_here`), and read beside what was answered with it.
_READY: dict[str, bool] = {}
_INSTALLS: dict[str, str] = {}
_UNINSTALLED: set[str] = set()


def serves(backend: str, role: AgentRole | None) -> bool:
    """Whether one CLI could fill an agent role, as a run of the flow would ask it.

    As the daemon said: it names, for each role, the CLIs installed there that could. One not
    installed yet is held only to the harness the role names, which is all that can be said
    of a CLI that is not there to ask.

    Args:
      backend: The CLI.
      role: What the flow declared of the role, or None for an agent that is no flow's --
        either end of a fallback step, which a flow says nothing about.

    Returns:
      False for a CLI that is not the harness the role names, or that cannot do what the
      role declares it must; True otherwise.
    """
    if role is None or backend in role.clis:
        return True
    return backend in _UNINSTALLED and role.harness in ("", backend)


def adding(backend: str) -> str:
    """The line that installs a CLI whose extra is missing, as the daemon last said it.

    Args:
      backend: The CLI.

    Returns:
      What is missing and the command that adds it, or "" for a CLI it said nothing of.
    """
    return _INSTALLS.get(backend, "")


def opens_on(
    agents: Mapping[str, tuple[Model, ...]], role: AgentRole | None = None
) -> list[Runs]:
    """The one agent to fall back on where nothing has been remembered for a role.

    The first backend installed here that has said what it runs, can be opened without
    further setup and could fill the role, at the first model it named -- which is that CLI's
    own idea of what it runs by default, and the only idea of it worth having. Nothing is
    written down here: a model named in this file would be a model this file was right about
    on the day it was written.

    Args:
      agents: The backends there are, and what each of them says it runs, as
        :func:`agents_here` answered them -- which is also what says which of them may be
        opened without further setup.
      role: What the flow declared of the role, or None for any.

    Returns:
      The one agent, or nothing at all where no backend here has both said what it runs and
      can be opened without further setup.
    """
    for backend, found in agents.items():
        if found and serves(backend, role) and _READY.get(backend, False):
            # Not the hardest effort, which is where the cursor starts: that is the one to
            # reach for, and this is the one to spend before anybody has asked for anything.
            # `high` where the model takes it, which is nearly always -- and the least it
            # does take otherwise, since a model that is offered at three efforts and run at
            # a fourth is a turn its backend refuses before it starts.
            one = found[0]
            # And no effort at all for a model that takes none, which is what a backend
            # whose models carry their own effort in their names says of the rest of them.
            effort = "high" if "high" in one.efforts else ""
            if not effort and one.efforts:
                effort = one.efforts[-1]
            return [Runs(f"{backend}/{one.name}:{effort_written(effort)}")]
    return []


def why_not(flow: str, daemon: str | None = None) -> str:
    """Why a flow will not load, in the words of whatever refused it.

    "will not load" on its own is a dead end: the reasons are nothing alike -- a flowverse
    that has not been fetched, a module the flow imports that is not installed, a syntax
    error somebody just wrote, a module holding several flows and none of them named -- and
    each is fixed somewhere else. So the reason is what the daemon refused the flow with,
    and shown where the flow is picked.

    Args:
      flow: The flow, by the name it was offered under.
      daemon: The daemon to ask, as :func:`declaration` takes it.

    Returns:
      The first line of what the daemon said -- or "" for a flow that loads, this being
      asked only of one that did not.
    """
    said = declaration(flow, daemon)
    if not isinstance(said, str):
        return ""
    lines = said.strip().splitlines()
    return lines[0].strip() if lines else ""


def bad(said: str) -> str:
    """One line about something that went wrong, in the colour wrong things are drawn in.

    Written down once and reached for by everything that says one. The lines under a list are
    otherwise all the same grey -- what was fetched, what stays, what goes, and what failed --
    and a failure that reads like a description is a failure nobody sees. Red for what did not
    work and yellow for what did but is worth knowing about, which is :func:`iffy`.

    Args:
      said: The line, already escaped.

    Returns:
      It, marked up, or "" for nothing to say -- an empty line is not a colour.
    """
    return f"[red]{said}[/red]" if said else ""


def iffy(said: str) -> str:
    """One line about something worth knowing, in the colour such things are drawn in.

    Args:
      said: The line, already escaped.

    Returns:
      It, marked up, or "" for nothing to say.
    """
    return f"[yellow]{said}[/yellow]" if said else ""


def params_model(flow: str) -> type[BaseModel] | None:
    """What a flow can be set up with, where it takes anything at all.

    Args:
      flow: The flow, by the name it is offered under.

    Returns:
      Its params model, read back out of the schema the daemon answers, or None for a flow
      whose params have no fields -- a sheet with nothing on it is not a question -- and for
      one that will not load, which is a flow to report where it is run rather than here.
    """
    declared = declared_of(flow)
    if declared is None or not declared.params.model_fields:
        return None
    return declared.params


def params_of(flow: str, kept: Mapping[str, Any]) -> BaseModel | None:
    """How a flow was last set up, read back through the flow's own model rather than trusted.

    Args:
      flow: The flow.
      kept: What was written down for it, field by field.

    Returns:
      What it was set up with, or None for a flow that takes no params, has not been set
      up here, or has since changed enough that what was kept no longer reads -- a settings
      file is a convenience, and one that no longer fits is one to start over from.
    """
    model = params_model(flow)
    if model is None or not kept:
        return None
    try:
        return model.model_validate(dict(kept))
    except Exception:  # noqa: BLE001 -- what was kept no longer fits the flow
        return None


#: The units a duration is written back in, largest first, in microseconds. Days and not
#: weeks: `12d` is read at a glance where `1w5d` has to be added up.
_WRITTEN_IN = (("d", 86_400_000_000), ("h", 3_600_000_000), ("m", 60_000_000))


def _units(duration: datetime.timedelta) -> str:
    """A duration, written the way `-p budget.duration=` reads one.

    Counted in whole microseconds, which is all a duration holds, so that what is written is
    exactly what is read back however long it is: `12d`, `1h30m`, `1.5s`, `0s`.

    Args:
      duration: The duration. Not negative, which no budget's is.

    Returns:
      Each unit that is not nothing, largest first, and seconds to the microsecond.
    """
    left = duration // datetime.timedelta(microseconds=1)
    said = ""
    for unit, size in _WRITTEN_IN:
        whole, left = divmod(left, size)
        if whole:
            said += f"{whole}{unit}"
    seconds, micro = divmod(left, 1_000_000)
    if micro:
        said += f"{seconds}.{micro:06d}".rstrip("0") + "s"
    elif seconds or not said:
        said += f"{seconds}s"
    return said


def spent(budget: Budget) -> str:
    """What a budget caps, shortest first, as a row says it.

    Args:
      budget: The budget.

    Returns:
      Each limit it sets -- the time as the sheet it is set on writes it, the output tokens,
      the money -- and `no limit` for the one a conversation runs under, whose one cap is an
      infinite cost. Where every limit it sets cuts a turn off at once, that is said once,
      after them all; where only some do, after each of those.
    """
    import math

    graces = budget.graces
    caps: list[tuple[str, bool]] = []
    if budget.duration is not None:
        caps.append((_units(budget.duration), graces.duration))
    if budget.output_tokens is not None:
        caps.append(
            (
                t("{tokens} out", tokens=thousands(budget.output_tokens)),
                graces.output_tokens,
            )
        )
    if budget.cost is not None and not math.isinf(budget.cost):
        caps.append((money(budget.cost), graces.cost))
    if not caps:
        return t("no limit")
    if not any(graceful for _, graceful in caps):
        return t("{limits}, cut off at once", limits=", ".join(cap for cap, _ in caps))
    return ", ".join(
        cap if graceful else t("{limit} cut off at once", limit=cap)
        for cap, graceful in caps
    )


def budget_of(flow: str) -> Budget | None:
    """What a run of one flow here was last set to be allowed to spend.

    Args:
      flow: The flow.

    Returns:
      The budget, as this machine's daemon says the workspace last set it, or None for a
      flow nobody has set one for here. A flow the daemon says nothing of -- one named by
      its path, which `flows.get` never loads, or one that will not load -- is read where
      the workspace keeps it. What was written down is read back rather than trusted, so a
      settings file somebody edited by hand into something that is not a budget is one that
      asks again.
    """
    said = declaration(flow)
    return budget_from(
        _hmz().settings.budget(flow)
        if isinstance(said, str)
        else (said.remembered or {}).get("budget")
    )


def budget_from(kept: object) -> Budget | None:
    """A budget as it was written down, read back rather than trusted.

    Args:
      kept: What was written down, as `flows.get` says it under `remembered`.

    Returns:
      The budget, or None for none, and for one somebody edited by hand into something that
      is not a budget -- which is one that asks again.
    """
    if not kept:
        return None
    try:
        return Budget.model_validate(kept)
    except ValueError:
        return None


def settled(
    runs: Mapping[str, Runs],
    roles: Sequence[AgentRole],
    agents: Mapping[str, tuple[Model, ...]] | None = None,
) -> dict[str, Runs]:
    """One agent per role a flow declares, out of whatever was remembered for it.

    A flow that has grown a role since it was last run here is a flow with a role nothing was
    remembered for, and one that has lost one is a flow with an agent nobody will drive.
    Neither is a reason to start over: what is there is kept, and what is missing falls back
    on the agent the interface opens talking to, where one here could fill that role.

    Args:
      runs: What was remembered, by role.
      roles: What the flow declares now.
      agents: The backends there are, for a role nothing was remembered for, or None where
        there is nothing to fall back on -- which leaves such a role unanswered.

    Returns:
      One agent per role that has one, by role, in the order the flow declares them.
    """
    held: dict[str, Runs] = {}
    for role in roles:
        one = runs.get(role.name)
        if one is None and agents is not None:
            spare = opens_on(agents, role)
            one = spare[0] if spare else None
        if one is not None:
            held[role.name] = one
    return held


def complete(runs: Runs) -> bool:
    """Whether one agent has been answered at all, which is a CLI and a model of that CLI.

    Args:
      runs: The agent.

    Returns:
      True if there is something to run it on.
    """
    return bool(_cli(runs) and _model(runs))


def _cli(runs: Runs) -> str:
    """Which backend one agent of the menu is driven by, out of what it was set up as.

    Args:
      runs: The agent.

    Returns:
      The CLI, or "" for an agent nobody has answered yet.
    """
    return runs.spec.partition("/")[0]


def _model(runs: Runs) -> str:
    """What one agent of the menu runs, out of the `cli/model:effort` it was set up as.

    Read from both ends, as :func:`hmz.model.agents.read_back` reads the same word: a model
    may hold slashes and colons of its own, while a CLI and an effort never do.

    Args:
      runs: The agent.

    Returns:
      The model, or "" for an agent nobody has answered yet.
    """
    return parted(runs.spec.partition("/")[2])[0]


def placed(role: str, spec: str) -> str:
    """What is wrong with where an environment role was said to be, or "" for nothing.

    Read the way `-e` is read, so that what the menu takes is what a command line would.

    Args:
      role: The role.
      spec: Where it is, as `-e` spells one after `<role>=`.

    Returns:
      Why it is not one, in words, or "" for a spec that reads.
    """
    from hmz.model import SpecError
    from hmz.runtime.flowing import parse_envs

    try:
        parse_envs([f"{role}={spec}"])
    except SpecError as why:
        return str(why)
    return ""


#: What separates the two halves of a row's id where it is made of two names -- a CLI and
#: an account of it. A byte no name has in it, since either half may hold anything.
_HALVES = "\x1f"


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


class Pages(Drafts["Adjusted"]):
    """What every page of `/settings` shares: where the cursor is, and what has been said.

    One menu rather than six, so there is one line under the list and one account of what
    happened for the transcript however many pages it happened on. Each page after the first
    two is a class of its own that :class:`Adjusts` is made of -- what a list of accounts does
    is a good deal of code, and it reads better beside the sheets it opens than folded into
    one class five times as long -- and this is what they have in common.

    And each of those is put up the same way, so that a page is laid out as the last one was:
    the list, with the cursor landed by :meth:`_lands` and put there by :meth:`_put`, and what
    is done about the list -- `add …`, anything else that brings one in, search, and saving
    where the page holds anything until it is saved -- said as a list of :class:`Action`, which
    :class:`hmz.tui.settings.Adjusts` draws as the buttons under the list. Enter on something
    listed opens its own menu; adding one opens a :class:`Form`, answered from its `done`
    button.
    """

    def __init__(self) -> None:
        """Starts with the cursor nowhere and nothing said."""
        super().__init__()
        #: Which page is open, in the order `/settings` lists them.
        self._tab = 0
        #: Which row the cursor is on, by the id it was put up under: a search narrows the
        #: rows and a heading is not one, so a row number is not the thing it was on.
        self._was = ""
        #: What became of the last thing done, said under the list.
        self._said = ""
        #: What was just added to the list, which the cursor goes to next time it is put up.
        self._aim = ""
        #: What was last said on each page that is not the one open, by page.
        self._saids: dict[int, str] = {}
        #: What is worth saying again once this menu is done with, as it was said: whoever
        #: opened it says it where they say things, which is not always a transcript.
        self._told: list[str] = []

    def _follows(self, listing: OptionList) -> None:
        """Takes which row the cursor is on off the list, by its id.

        Args:
          listing: The list.
        """
        at = listing.highlighted
        if at is not None and 0 <= at < listing.option_count:
            named = str(listing.get_option_at_index(at).id or "").removeprefix("=")
            if named:
                self._was = named

    def _lands(self, items: Sequence[str]) -> str:
        """Which row the cursor goes on as a page is put up again, by its id.

        The first thing a search found while one is narrowing the list; else something just
        added; else the row it was on, where that is still there; else the first thing listed,
        since what is on a list is what somebody turning to it came to read.

        Args:
          items: The things listed, by id, as a search has narrowed them.

        Returns:
          The id, or "" for a list with nothing in it.
        """
        sought = self._sought(items)
        if sought is not None and sought in items:
            self._was = sought
            return sought
        if self._aim in items:
            # Something just made or written, which is what somebody wants to see next.
            self._was, self._aim = self._aim, ""
            return self._was
        if self._was not in items:
            self._was = items[0] if items else ""
        return self._was

    def _tell(self, page: int, said: str) -> None:
        """Says what became of something done on one page, whichever page is open now.

        Under the list where it is the page open, and kept for when it is turned back to
        where it is not: what finishes in the background -- a clone, a CLI asked what it runs
        -- finishes whichever page somebody went on to read meanwhile.

        Args:
          page: The page it was done on.
          said: What to say, as markup.
        """
        if self._tab == page:
            self._said = said
        else:
            self._saids[page] = said

    def _put(self, listing: OptionList, rows: list[Option], landing: str) -> None:
        """Puts the rows up with the cursor on one of them, by its id.

        On the first thing listed where what it was to land on is not there.

        Args:
          listing: The list.
          rows: The rows.
          landing: The id of the row the cursor goes on.
        """
        listing.set_options(rows)
        listing.highlighted = next(
            (at for at, one in enumerate(rows) if one.id == f"={landing}"),
            next((at for at, one in enumerate(rows) if not one.disabled), None),
        )


#: The three kinds of row a form is made of: one written into, one whose values are dropped
#: under it to be picked from, and one that opens a sheet of its own to be answered on.
_WRITES, _STEPS, _OPENS_ONTO = "writes", "steps", "opens"


class Question(NamedTuple):
    """One row of a form: what the answer is kept under, what it is called, what it asks.

    Attributes:
      held: What the answer is kept under, which is also the row's id.
      named: What the row is called on the screen.
      about: What is asked, said quietly beside it.
      kind: Written into, picked from a list dropped under it, or opened -- see
        :data:`_WRITES`.
      secret: Whether what is typed is drawn as bullets and never shown back.
      needed: Whether it is still to be answered, which is where keeping a row moves on to.
      path: Whether what is written is a path, which is finished as it is typed -- see
        :func:`hmz.tui.complete.paths`.
    """

    held: str
    named: str
    about: str
    kind: str = _WRITES
    secret: bool = False
    needed: bool = False
    path: bool = False


#: The key that finishes a path being written, as it finishes one in a shell.
_FINISH = "tab"

#: How many of the paths one being written could become are said under the list: a directory
#: of a thousand files is a list to narrow by typing, not one to read.
_PATHS_SHOWN = 8


class Form[T](Drafts[T]):
    """A sheet written into rather than picked from: a row per question, a button to answer.

    Typing on a written row writes it, and enter keeps what was written and moves on to the
    next row still to be answered, or to the button that answers the form where none is -- so a
    form of three questions is three answers and an enter apiece, not an enter to begin each,
    an enter to keep it and an arrow to the next. A stepped row drops every value it can
    take under it on enter or a click, one picked with enter or a click and none with esc --
    see :meth:`Sheet.pressed` -- and moves on as a written row does; an opened row opens a
    sheet of its own. Esc puts back a row being written, and on a form holding something asks
    whether to keep it, as every menu holding changes does.

    Answered from its `done` button, last and apart under the list, which says what answering
    it will do while it has the focus or the pointer: the same word in the same place on every
    form, so the way out of one is where it was on the last.
    """

    TYPES: ClassVar = True

    def __init__(self) -> None:
        """Initializes the asking."""
        super().__init__()
        self._typed_in: dict[str, str] = {}
        #: The written rows still holding an answer nobody typed -- a name the form made up
        #: -- which the first letter typed into one replaces rather than lands after.
        self._fresh: set[str] = set()
        #: What was wrong with it, once the form has been answered.
        self._wrong = ""
        #: The questions as they were last put up, which is what a row's kind is read off:
        #: asking them can read the disk, and a row's kind is asked of per keystroke.
        self._now: list[Question] | None = None
        #: What a path being written could become, while tab is taking each of them in turn:
        #: the list it is taking them from, which taking one would otherwise change.
        self._turns: list[str] = []

    def asked(self) -> list[Question]:
        """Every question, in the order they are asked, which each form says for itself."""
        raise NotImplementedError

    def choices(self, held: str) -> Sequence[str]:
        """What a stepped row is picked from, which each form with one says for itself.

        Args:
          held: The row.

        Returns:
          Its values, in order: `on` and `off` for a switch.
        """
        del held
        return ()

    def means(self, held: str, value: str) -> str:
        """What one value of a stepped row means, said beside it on the list it is picked from.

        Args:
          held: The row.
          value: The value.

        Returns:
          A few words, or "" for a value that says itself.
        """
        del held, value
        return ""

    def stepped(self, held: str) -> None:
        """Answers a stepped row having moved, for a form whose other rows follow from it.

        Args:
          held: The row.
        """

    def opens(self, held: str) -> None:
        """Opens what an opened row is a way of asking, which each form with one says.

        Args:
          held: The row.
        """

    def lines(self, held: str) -> bool:
        """Whether a written row takes a list, a line apiece, which is where one can break.

        Args:
          held: The row.

        Returns:
          False, unless a form says otherwise.
        """
        del held
        return False

    def worded(self, held: str, value: str) -> str:
        """What a value picked on a row is called on the screen, where it is not the value.

        Args:
          held: The row.
          value: The value, as it is kept.

        Returns:
          The value, unless a form says otherwise.
        """
        del held
        return value

    def shown(self, one: Question) -> str:
        """What one row says it holds: what was typed, or a bullet apiece for a secret."""
        value = self._typed_in.get(one.held, "")
        return "•" * len(value) if one.secret else value

    def beside(self) -> list[Action]:
        """What else the form does besides being answered, for a form that does anything else.

        Returns:
          The buttons, which stand before the one that answers it.
        """
        return []

    def actions(self) -> list[Action]:
        """What else the form does, and answering it, last and apart."""
        return [
            *self.beside(),
            Action(
                _ACT_DONE,
                t(self.DONE),
                self.done_about(),
                self.action_done,
                variant="primary",
            ),
        ]

    def done_about(self) -> str:
        """What answering the form will do, said beside the button that answers it."""
        return ""

    def note(self) -> str:
        """What to say under the form while nothing is wrong with it, already escaped."""
        return ""

    def _fill(self) -> None:
        """Puts the questions up, a rule between two, and says what is wrong with them."""
        listing = self.query_one("#choices", OptionList)
        rows = self._now = self.asked()
        at = min(listing.highlighted or 0, max(len(rows) - 1, 0))
        options: list[Option | None] = []
        for seen, one in enumerate(rows):
            if options:
                options.append(None)
            options.append(Option(self._line(one, here=seen == at), id=f"={one.held}"))
        listing.set_options(options)
        listing.highlighted = at if rows else None
        self._drawn = listing.highlighted
        finishing = bool(self._editing) and self._path(self._editing)
        note = self._could_be() if finishing else self.note()
        self.query_one("#tuning", Label).update(
            f"[$error]{escape(self._wrong)}[/]"
            if self._wrong
            else f"[$text-muted]{note}[/]"
            if note
            else ""
        )
        # A line broken only in a row that takes a list, and only while it is being written:
        # enter keeps what was written, so that row needs a key of its own to hold more than
        # one line at all. Said where it works and nowhere else.
        self._footed(
            *(
                (Key(_CHORD, t("New line")),)
                if self._editing and self.lines(self._editing)
                else ()
            ),
            *((Key(_FINISH, t("Complete")),) if finishing else ()),
            *(
                (Key("enter", t("Open")),)
                if self._kind(self.under()) == _OPENS_ONTO
                else ()
            ),
            Key("esc", t("Back")),
        )

    def _line(self, one: Question, *, here: bool) -> str:
        """One question: what it is called, what it holds at the far end, and what it asks.

        The row being written carries a block where the next letter goes -- a caret is what
        says the letters are going somewhere -- and a row that drops its values or opens a
        sheet of its own says which with its mark: a reader who has to press a key to find
        out is a reader the row did not tell.

        Args:
          one: The question.
          here: Whether the cursor is on it.

        Returns:
          The row, as markup.
        """
        caret = (
            "[reverse] [/reverse]"
            if self._editing == one.held and one.kind == _WRITES
            else ""
        )
        moves = {_STEPS: _DROPS, _OPENS_ONTO: _OPENS}.get(one.kind, "")
        toggles = one.kind == _STEPS and switch(self.choices(one.held))
        return self._setting(
            one.named,
            _chip(
                self.worded(one.held, self.shown(one)),
                moves,
                here=here,
                caret=caret,
                toggles=toggles,
            ),
            one.about,
            here=here,
        )

    def _kind(self, row: str) -> str:
        """Which kind of row one is, or "" for one that is not a question."""
        rows = self._now if self._now is not None else self.asked()
        return next((one.kind for one in rows if one.held == row), "")

    def _path(self, row: str) -> bool:
        """Whether a row is written as a path, which tab finishes while it is being written."""
        rows = self._now if self._now is not None else self.asked()
        return any(one.held == row and one.path for one in rows)

    def _could_be(self) -> str:
        """What the path being written could become, said by name, as markup.

        Returns:
          The last part of each -- the directory they are in is the one being typed -- the one
          tab took last picked out, and how many more there are past those there is room for.
        """
        typed = self._typed_in.get(self._editing, "")
        found = self._turns if typed in self._turns else paths(typed)
        said: list[str] = []
        for one in found[:_PATHS_SHOWN]:
            named = one.rstrip(os.sep).rpartition(os.sep)[2]
            named = escape(named + os.sep if one.endswith(os.sep) else named)
            said.append(
                f"[reverse]{named}[/reverse]"
                if one == typed and len(found) > 1
                else named
            )
        if len(found) > _PATHS_SHOWN:
            said.append(t("{n} more", n=len(found) - _PATHS_SHOWN))
        return "  ".join(said)

    def _finishes(self, row: str) -> None:
        """Finishes the path being written as far as it goes, or takes the next it could be.

        As a shell's tab does: as much as everything it could become shares, and where that is
        no more than is written already, each of them in turn, round and round.

        Args:
          row: The row, by id.
        """
        typed = self._typed_in.get(row, "")
        if typed in self._turns:
            at = self._turns.index(typed)
            self._typed_in[row] = self._turns[(at + 1) % len(self._turns)]
            return
        found = paths(typed)
        shared = os.path.commonprefix(found)
        if len(shared) > len(typed):
            self._typed_in[row] = shared
        elif len(found) > 1:
            self._turns = found
            self._typed_in[row] = found[0]

    def editable(self, row: str) -> bool:
        """A written row is written where it stands; the others drop or open.

        Args:
          row: The row, by id.

        Returns:
          True for a question that is written.
        """
        return self._kind(row) == _WRITES

    def drops(self, row: str) -> bool:
        """A stepped row drops its values under it, where it has any.

        Args:
          row: The row, by id.

        Returns:
          True for a stepped row with something to pick from: one whose values are not
          known yet -- the ways into a CLI nothing knows -- has nothing to drop.
        """
        return self._kind(row) == _STEPS and bool(self.choices(row))

    def dropping(self, row: str) -> Drop:
        """Every value a stepped row can take, and the one it holds.

        A switch -- a row of `on` and `off` -- opens on the other of its two answers, so that
        enter twice turns it round as a switch is turned.

        Args:
          row: The row, by id.

        Returns:
          The list.
        """
        rows = self._now if self._now is not None else self.asked()
        question = next(one for one in rows if one.held == row)
        now = self.shown(question)
        values = list(self.choices(row))
        if switch(values):
            return switched(question.named, now)
        return Drop(
            question.named,
            [Value(one, self.worded(row, one), self.means(row, one)) for one in values],
            now,
        )

    def dropped(self, row: str, picked: str) -> None:
        """Holds the value picked, and lets whatever follows from it follow.

        Args:
          row: The row, by id.
          picked: The value.
        """
        self._typed_in[row] = picked
        self._wrong = ""
        self.stepped(row)

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter as answering the question being written.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        if event.key == _FINISH and self._path(row):
            # Taken whether or not it finishes anything: a tab that fell through would
            # take the focus off a row still being written.
            self._fresh.discard(row)
            self._finishes(row)
            return True
        self._turns = []
        typed = event.key == "backspace" or (event.is_printable and event.character)
        if typed and row in self._fresh:
            # An answer nobody typed is replaced by the first letter that is, and corrected by
            # a backspace: `gateway` backspaced is `gatewa`, not nothing, which is somebody
            # trimming a name rather than starting another.
            self._fresh.discard(row)
            if event.key != "backspace":
                self._typed_in[row] = ""
        if event.key == "backspace":
            self._typed_in[row] = self._typed_in.get(row, "")[:-1]
        elif event.key in _CHORD_KEYS and self.lines(row):
            self._typed_in[row] = self._typed_in.get(row, "") + "\n"
        elif event.is_printable and event.character:
            self._typed_in[row] = self._typed_in.get(row, "") + event.character
        else:
            return False
        self._wrong = ""
        return True

    def held(self) -> object:
        """Everything the form holds now, which esc on a row being changed puts back."""
        return (dict(self._typed_in), frozenset(self._fresh))

    def put_back(self, was: object) -> None:
        """Puts back what the form held before the row was begun on.

        Args:
          was: What :meth:`held` answered.
        """
        typed, fresh = cast("tuple[dict[str, str], frozenset[str]]", was)
        self._typed_in, self._fresh = dict(typed), set(fresh)
        self._turns = []

    def pressed(self) -> bool:
        """Takes enter as a form's sheet does, ending any turn tab was taking through paths.

        Keeping a path tab took is the end of choosing among what it could be, and beginning
        on it again is finishing it further: the next tab is into the directory it now names,
        not on to the one beside it.

        Returns:
          Whether enter was taken, as there.
        """
        self._turns = []
        return super().pressed()

    def kept(self, row: str) -> None:
        """Moves on from a row just kept: to the next, or to what is still to be answered.

        To the next row still to be answered, where there is one: the key a way in asks for,
        once the way in is chosen. Where there is none, a stepped row moves on to the row
        after it, which is usually what it decided -- the way in after the CLI -- and a
        written or opened one to the next written row nothing is in, which is one that may be
        left blank and has not been yet, and then to the button that answers the form: a form
        whose rows are all answered is a form to be done with.

        Args:
          row: The row, by id.
        """
        # Put up first, so that the row moved on to is counted among rows that are there:
        # the way in kept on an account's form is a form one row longer.
        self._fill()
        rows = self._now if self._now is not None else self.asked()
        at = next((seen for seen, one in enumerate(rows) if one.held == row), None)
        if at is None:
            return
        after = range(at + 1, len(rows))
        onward = next((seen for seen in after if rows[seen].needed), None)
        if onward is None and rows[at].kind != _STEPS:
            onward = next(
                (
                    seen
                    for seen in after
                    if rows[seen].kind == _WRITES
                    and not self._typed_in.get(rows[seen].held)
                ),
                None,
            )
        if onward is None and rows[at].kind == _STEPS and at + 1 < len(rows):
            onward = at + 1
        if onward is not None:
            self.query_one("#choices", OptionList).highlighted = onward
            return
        # Past the questions is always the button that answers the form, and never one beside
        # it: keeping the last question must not leave enter over `remove`.
        for done in self.query(f"#{_act(_ACT_DONE)}").results(Button):
            done.focus()

    def on_paste(self, event: events.Paste) -> None:
        """Pastes an answer into a written row, begun on as typing into one begins it."""
        event.stop()
        row = self._editing or self.under()
        if not event.text or not self.written(row):
            return
        if not self._editing:
            self._editing, self._before = row, self.held()
        if row in self._fresh:
            self._fresh.discard(row)
            self._typed_in[row] = ""
        pasted = event.text.replace("\r\n", "\n").replace("\r", "\n")
        if not self.lines(row):
            # A clipboard commonly ends in a newline. A row of one value takes one line, as
            # Textual's own Input does; only a row that takes a list takes several.
            pasted = pasted.split("\n", 1)[0]
        self._typed_in[row] = self._typed_in.get(row, "") + pasted
        self._wrong = ""
        self._fill()

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Opens an opened row, which is the one kind of row picking does anything to.

        Args:
          event: What was chosen.
        """
        held = str(event.option.id or "").removeprefix("=")
        if self._kind(held) == _OPENS_ONTO:
            self.opens(held)

    def enters(self, row: str) -> bool:
        """Whether a row opens a sheet of its own, which the arrow right goes into.

        Args:
          row: The row, by id.

        Returns:
          True for an opened row.
        """
        return self._kind(row) == _OPENS_ONTO

    def applied(self) -> None:
        """Saving a form on the way out of it is answering it."""
        self.action_done()

    def action_done(self) -> None:
        """Answers with what was written, which each form says for itself."""
        raise NotImplementedError


class Speaks(Form[str]):
    """A CLI of your own that speaks the Agent Client Protocol, and what starts it.

    A form rather than a list, as adding a flowverse is: there is nothing to pick, the one row
    being written where it stands. One question because the protocol answers it -- it has no
    discovery and no flag every agent agrees on, so the command is asked for -- and because
    the other question has only one answer: a backend answers to the command it registers, so
    what this is called here is what the command is called.
    """

    def asked(self) -> list[Question]:
        """What starts it."""
        return [
            Question(
                "command",
                t("Command"),
                t("the command that runs the agent, like my-agent --acp"),
                needed=not self._typed_in.get("command", "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("saves it as a backend")

    def _ask(self) -> None:
        """Says what one of these is."""
        self.query_one("#asked", Label).update(t("Add a CLI that speaks ACP"))
        self.query_one("#about", Label).update(
            t(
                "Any coding agent that speaks the Agent Client "
                "Protocol over stdin and stdout when started by "
                "your command. The protocol does not set models or "
                "effort, so the agent runs with its own "
                "configuration."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the command, once there is something to start."""
        said = self._typed_in.get("command", "").strip()
        try:
            argv = shlex.split(said)
        except ValueError as why:  # an unbalanced quote is a line to correct
            self._wrong = str(why)
            self._fill()
            return
        if not argv:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        self.dismiss(said)


#: How many times over a turn may be tried again, and how long the retrying may be given.
#: Values to pick from rather than a number to type: a list says what is sensible, and a text
#: box for an integer is a text box to validate.
_TRIES = (0, 1, 2, 3, 5, 8, 13, 21)
_FOR = (0.0, 30.0, 60.0, 300.0, 900.0, 3600.0)

#: The rows a step is tried again by, on the sheet a step is written on.
_HOW_MANY = "tries"
_POLICY = "policy"
_HOW_LONG = "for"


def _lasting(seconds: float) -> str:
    """How long something may go on for, as a row of a sheet says it."""
    if not seconds:
        return t("no limit")
    if seconds < 60:  # noqa: PLR2004 -- a minute, in the units the number is in
        return f"{seconds:.0f}s"
    return f"{seconds / 60:.0f}m"


#: How wide the column of setting names is where what a flow was set up with is read back,
#: so that it reads down two columns: what it is called, and what it is. Wide enough for the
#: longest name any flow here has, since a column that a name overruns is one the two of them
#: stop lining up in.
_SETTING = 34


class Budgeted(BaseModel):
    """What a run of a flow may spend, as the menu asks it.

    A model rather than four rows written by hand, so that the budget is asked with the same
    sheet a flow's own params are asked with: one place that knows how a number is typed
    and read back, and a description apiece saying what each limit means. What comes
    out of it is a :class:`hmz.model.budget.Budget`, which is where "at least one limit" is settled.

    Not a turn's budget, which is a flow's to give. This is the run's.
    """

    duration: str = Field(
        default="",
        description=t(
            "the longest the epic may take, like 1h30m, 90s or PT2H; empty for no limit"
        ),
    )
    cost: float = Field(
        default=0.0,
        ge=0,
        description=t("the most the epic may cost, in US dollars; 0 for no limit"),
    )
    output_tokens: int = Field(
        default=0,
        ge=0,
        description=t("the most output tokens the epic may write; 0 for no limit"),
    )
    graceful_duration: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the time limit is reached is let finish"
        ),
    )
    graceful_cost: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the cost limit is reached is let finish"
        ),
    )
    graceful_output_tokens: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the output token limit is reached is let finish"
        ),
    )

    @field_validator("duration")
    @classmethod
    def _reads(cls, said: str) -> str:
        """Refuses a duration that is not one, where it is typed."""
        from hmz.model import parse_duration

        if said.strip():
            parse_duration(said)
        return said.strip()

    @model_validator(mode="after")
    def _limits_something(self) -> Budgeted:
        """Refuses a budget that limits nothing, which is no budget."""
        if not (self.duration or self.cost or self.output_tokens):
            raise ValueError(t("Set at least one limit of the budget."))
        return self

    @classmethod
    def of(cls, budget: Budget) -> Budgeted:
        """A budget, as the sheet shows it.

        Built rather than validated: this is what the sheet opens on, and the sheet is where
        a budget is checked, when it is set. A budget that was valid when it was written --
        one whose only limit is a cost of nothing, say -- is shown so that it can be changed,
        rather than refused before anybody sees it.
        """
        import math

        graces = budget.graces
        return cls.model_construct(
            duration=_units(budget.duration) if budget.duration is not None else "",
            cost=budget.cost
            if budget.cost is not None and not math.isinf(budget.cost)
            else 0.0,
            output_tokens=budget.output_tokens or 0,
            graceful_duration=graces.duration,
            graceful_cost=graces.cost,
            graceful_output_tokens=graces.output_tokens,
        )

    def budget(self) -> Budget:
        """What the sheet was answered with, as a run's budget."""
        from hmz.model import parse_duration

        return Budget(
            duration=parse_duration(self.duration) if self.duration else None,
            cost=self.cost or None,
            output_tokens=self.output_tokens or None,
            graceful=Graceful(
                duration=self.graceful_duration,
                cost=self.graceful_cost,
                output_tokens=self.graceful_output_tokens,
            ),
        )


def _shown(value: object) -> str:
    """One setting's value, as a line about it says it.

    Args:
      value: What it is set to.

    Returns:
      A switch as `on` or `off` -- words pydantic takes back as a boolean, so what is shown is
      also what is validated -- anything else as it is written, and something unset as the
      empty string rather than as `None` -- a setting nobody has given a value is blank.
    """
    if isinstance(value, bool):
        return _YES if value else _NO
    return "" if value is None else str(value)


def _written(value: object) -> str:
    """One setting's value, as the sheet that sets it writes it: the text that reads back.

    Args:
      value: What it is set to.

    Returns:
      A member of an `Enum` as its value and a list, a mapping or a model as JSON -- `str()`
      of one is a spelling no model takes -- and anything else as :func:`_shown` says it.
    """
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, (list, tuple, set, frozenset, Mapping, BaseModel)):
        return to_json(value).decode()
    return _shown(value)


def _grouped(field: FieldInfo) -> str:
    """Which part of the sheet a setting belongs under, if the flow said.

    A flow groups its settings by writing `json_schema_extra={"section": "..."}` where it
    declares them: twenty settings in one list is a list nobody reads, and the flow is the
    only thing that knows which of them belong together.

    Args:
      field: The field, as the model declared it.

    Returns:
      The heading to draw above it, or "" for a flow that grouped nothing.
    """
    extra = field.json_schema_extra
    if not isinstance(extra, dict):
        return ""
    said = cast("dict[str, Any]", extra).get("section")
    return str(said) if said else ""


def named_as(ref: str) -> str:
    """A flow's canonical ref as a line about it says it.

    Args:
      ref: `<module>:<flow>`, as the running tree names a call.

    Returns:
      The module alone for the flow named after it -- `ralph_loop` rather than
      `ralph_loop:ralph_loop` -- and
      the ref as it is otherwise.
    """
    where, _, name = ref.partition(":")
    return where if name == where else ref


def setting(config: BaseModel | None) -> list[str]:
    """What a flow was set up with, one line per setting that is not at its default.

    Read in two places -- the monitor and the box a run opens with -- and only the settings
    that were changed: a flow with forty of them says nothing by listing the thirty-nine
    nobody touched, and the one that was touched is the thing worth reading.

    Args:
      config: What the flow was set up with, or None for a flow that takes no setting up or
        was left as it comes.

    Returns:
      One `name value` apiece, in the order the model declares them, and nothing at all for
      a flow left entirely at its defaults.
    """
    if config is None:
        return []
    return [
        f"{name:<{_SETTING}}{_shown(getattr(config, name))}"
        for name, field in type(config).model_fields.items()
        if getattr(config, name) != field.get_default(call_default_factory=True)
    ]


class Configures(Drafts["BaseModel"]):
    """How the flow is set up, asked once between choosing it and choosing its agents.

    A flow says what it can be set up with by declaring a model, and this is that model with
    a cursor on it: one row per field, the name, what it is set to, and the line the field
    was declared with. Nothing here knows what any of the settings mean -- the types say how
    a value is moved, and the model itself says which combinations it will not take, so a
    flow that refuses `gen_idea` without `gen_plan` refuses it here rather than an hour in.

    Every value is held as it is typed and handed to the model to read back, so a field is
    only ever wrong in one place: pydantic coerces `on`, `42` and `discussion` into the bool,
    the int and the literal the flow declared, and says what is wrong with anything else.
    """

    DONE = t("Set")

    def __init__(
        self,
        flow: str,
        model: type[BaseModel],
        now: BaseModel | None,
        *,
        asked: str = "",
        about: str = "",
    ) -> None:
        """Initializes the setting up.

        Args:
          flow: The flow these settings are for.
          model: What it says it can be set up with.
          now: How it is set up already, or None to start from the model's own defaults.
          asked: What to call the sheet, or "" for setting the flow up. Given by the one
            other thing asked this way -- what a run of the flow may spend, which is a
            question about the run rather than about the flow and has to say so.
          about: The line under it, or "" for the one setting a flow up carries.
        """
        super().__init__()
        self._flow = flow
        self._asked = asked
        self._about = about
        self._model = model
        self._fields = list(model.model_fields.items())
        #: Every value as text, which is what is shown and what is read back: one spelling
        #: of a setting, so that what is on screen is what the model is given.
        self._typed_in: dict[str, str] = {
            name: _written(
                getattr(now, name)
                if now is not None
                else field.get_default(call_default_factory=True)
            )
            for name, field in self._fields
        }
        #: What the model said was wrong with them, if it has been asked yet.
        self._wrong = ""
        #: The setting just begun on whose whole value is still selected, or "" for none:
        #: the first letter typed replaces it and backspace clears it, as a form's pre-filled
        #: answer is replaced. Without it `5` typed into a cost of `0.0` is `0.05`.
        self._whole = ""
        #: Which setting the cursor was last on, counting settings rather than rows: the
        #: headings between them are rows nothing can land on, so a row number is not one.
        self._was = 0

    def _ask(self) -> None:
        """Says what is being set up."""
        self.query_one("#asked", Label).update(
            self._asked or t("Set up {name}", name=self._flow)
        )
        self.query_one("#about", Label).update(
            self._about
            or (
                t(
                    "Set how this flow runs. The flow itself defines "
                    "the options and checks them."
                )
            )
        )
        self._fill()

    def actions(self) -> list[Action]:
        """Setting them all, which the model is asked whether it takes."""
        return [
            Action(
                _ACT_DONE,
                t(self.DONE),
                t("all of the above"),
                self.applied,
                variant="primary",
            )
        ]

    def _fill(self) -> None:
        """Puts the settings up, grouped, a rule between two of one group."""
        listing = self.query_one("#choices", OptionList)
        at = self._at(listing.highlighted)
        rows: list[Option | None] = []
        group = ""
        for seen, (name, field) in enumerate(self._fields):
            under = _grouped(field)
            if under != group:
                group = under
                # A heading, and a blank line above it once there is something above it. It
                # cannot be landed on, so the arrows walk the settings and step over these.
                # A flow that grouped nothing gets neither, and reads as one list.
                if group:
                    if rows:
                        rows[-1] = Option("", disabled=True)
                    rows.append(Option(f" [$primary]{escape(group)}[/]", disabled=True))
            rows.append(Option(self._line(name, here=seen == at), id=name))
            rows.append(None)
        listing.set_options(rows[:-1])
        listing.highlighted = self._row_of(at)
        self._drawn = listing.highlighted
        self.query_one("#tuning", Label).update(
            f"[$error]{escape(self._wrong)}[/]" if self._wrong else ""
        )
        self._footed(Key("esc", t("Back")))

    def _row_of(self, at: int) -> int:
        """Which row of the list one setting is on, once the headings are counted.

        Args:
          at: Which setting it is, counting from zero.

        Returns:
          The row.
        """
        rows = 0
        group = ""
        for seen, (_, field) in enumerate(self._fields):
            under = _grouped(field)
            if under != group:
                group = under
                if group:
                    rows += 2 if rows else 1
            if seen == at:
                return rows
            rows += 1
        return rows

    def _at(self, row: int | None) -> int:
        """Which setting a row of the list is, which is what the cursor is really on.

        Args:
          row: Where the cursor is, or None for a list nothing is highlighted in.

        Returns:
          The setting, counting from zero, and the nearest one where the cursor is on a
          heading -- which is where it lands when the list is first put up.
        """
        listing = self.query_one("#choices", OptionList)
        if row is not None and 0 <= row < listing.option_count:
            named = listing.get_option_at_index(row).id
            if named is not None:
                self._was = next(
                    (
                        seen
                        for seen, (one, _) in enumerate(self._fields)
                        if one == named
                    ),
                    0,
                )
        return self._was

    def _line(self, name: str, *, here: bool) -> str:
        """One setting: what it is called, what it is set to at the far end, what it is for.

        It is called by the title the flow gave it, or by its name where it gave none.

        A setting being written carries a caret, where the next letter would land. Without it
        a blank one reads as a setting nothing can be typed into -- which is the one thing
        about this list that has to be visible, since a switch and a word look the same until
        you try to type at one; the mark on one picked from a list is the other half of that.

        Args:
          name: The field.
          here: Whether the cursor is on it.

        Returns:
          The row, as markup.
        """
        value = self._typed_in[name]
        field = dict(self._fields)[name]
        about = _worded(field.description or "")
        # A value still selected whole is drawn reversed, as a selection is, and the next
        # letter replaces it rather than landing after it; there is no caret beside it.
        if value and self._editing == name and self._whole == name:
            chip = (f"[reverse]{escape(value)}[/reverse]", len(value))
        else:
            values = self._values(name)
            chip = _chip(
                value,
                _DROPS if values else "",
                here=here,
                caret="[reverse] [/reverse]" if self._editing == name else "",
                toggles=switch(values),
            )
        return self._setting(field.title or name, chip, about, here=here)

    def _values(self, name: str) -> tuple[str, ...]:
        """What a setting is picked from, where it is one of a fixed few.

        Args:
          name: The field.

        Returns:
          Every value it takes, in the order the flow wrote them -- the two words of a
          switch, or the words of a literal -- and nothing at all for one that is written.
        """
        kind = dict(self._fields)[name].annotation
        # `Literal["a", "b"] | None` and `Literal["a", "b"]` are the same few words to pick
        # from, so the union is unwrapped before the literal is read off it.
        for said in (kind, *get_args(kind)):
            if get_origin(said) is Literal:
                return tuple(str(one) for one in get_args(said))
        if kind is bool:
            return (_YES, _NO)
        return ()

    def editable(self, row: str) -> bool:
        """Whether a setting is written where it stands, which one of a fixed few is not.

        Args:
          row: The row, by id.

        Returns:
          True for a setting that is written -- a word or a number -- and False for one
          picked from a list, and for the row that sets them all.
        """
        return row in dict(self._fields) and not self._values(row)

    def drops(self, row: str) -> bool:
        """Whether a setting's values are dropped under it: a switch's, and a literal's.

        Args:
          row: The row, by id.

        Returns:
          True for a setting that is one of a fixed few.
        """
        return row in dict(self._fields) and bool(self._values(row))

    def dropping(self, row: str) -> Drop:
        """Every value a setting can take, and the one it is set to.

        Args:
          row: The setting.

        Returns:
          The list: a switch's opening on the other of its two.
        """
        values = self._values(row)
        now = self._typed_in[row]
        if switch(values):
            return switched(row, now)
        return Drop(row, [Value(one, one) for one in values], now)

    def dropped(self, row: str, picked: str) -> None:
        """Sets a setting to the value picked for it.

        Args:
          row: The setting.
          picked: The value.
        """
        self._typed_in[row] = picked
        self._wrong = ""

    def held(self) -> object:
        """Every setting as it is written now."""
        return dict(self._typed_in)

    def put_back(self, was: object) -> None:
        """Puts every setting back as it was written before.

        Args:
          was: What :meth:`held` answered.
        """
        self._typed_in = dict(cast("dict[str, str]", was))

    def pressed(self) -> bool:
        """Takes enter as :meth:`Sheet.pressed` does, selecting a written value it begins on.

        Returns:
          Whether enter was taken, as there.
        """
        begun = not self._editing
        taken = super().pressed()
        self._whole = ""
        if begun and self._editing:
            self._whole = self._editing
            self._fill()
        return taken

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter as writing the setting being changed.

        Args:
          row: The setting.
          event: The key.

        Returns:
          Whether it was taken.
        """
        typed = event.key == "backspace" or (event.is_printable and event.character)
        if typed and self._whole == row:
            # A value selected whole is replaced by the first thing typed.
            self._whole = ""
            self._typed_in[row] = ""
        if event.key == "backspace":
            self._typed_in[row] = self._typed_in[row][:-1]
        elif event.is_printable and event.character:
            self._typed_in[row] += event.character
        else:
            return False
        self._wrong = ""
        return True

    def applied(self) -> None:
        """Reads every setting back into the model, and answers with it if it takes them.

        What the model refuses is shown where it was typed rather than raised at the flow:
        a combination the flow will not run is a combination to correct before it starts,
        and this is the moment it is being said. A setting left blank that is unset where
        nobody gives it a value is left out, for the model to leave it unset: blank is how
        `None` is shown, and no number is written that way. A setting the model refuses as
        text is read as JSON where it is JSON and the whole asked once more, as `-p` reads
        params: that is how a list, a mapping or a number among a literal's choices is
        written.
        """
        from pydantic import ValidationError

        fields = self._model.model_fields
        given = {
            name: text
            for name, text in self._typed_in.items()
            if text.strip()
            or fields[name].get_default(call_default_factory=True) is not None
        }
        try:
            try:
                taken = self._model.model_validate(given)
            except ValidationError as first:
                failed = {str(one["loc"][0]) for one in first.errors() if one["loc"]}
                read: dict[str, object] = dict(given)
                for name in failed & read.keys():
                    with contextlib.suppress(ValueError):
                        read[name] = json.loads(given[name])
                if read == given:
                    raise
                taken = self._model.model_validate(read)
            self.dismiss(taken)
        except ValidationError as refused:
            first = refused.errors()[0]
            where = ".".join(str(part) for part in first.get("loc") or ())
            self._wrong = f"{where}: {first['msg']}" if where else str(first["msg"])
            self._fill()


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


def _hmz() -> Hmz:
    """Humanize, as the one object every sheet reaches a store through.

    Made where it is wanted rather than held: it costs nothing until something is asked of
    it, and a sheet that reads a store twice reads the same store both times.
    """
    from hmz.daemon import Hmz

    return Hmz()


#: What a daemon that was not reached, or that refused what it was asked, raises.
_UNREACHED = (LookupError, OSError, RuntimeError, ValueError)

#: What a variable of an account is held as on its form where the daemon that keeps it hands
#: over its name and never its value: left blank, it keeps what it is.
_KEPT = "\0"

#: The way in every CLI has, whatever else it offers: variables of your own, typed.
_OWN = "env"

#: What a page says of a step that needs this machine -- its terminal, a file on it -- and is
#: asked of another machine's daemon, where it is said rather than done here.
_LOCAL_ONLY = "{what} runs on this machine, so it is done on Local only"


def _elsewhere(what: str) -> str:
    """What a page says of a step that needs this machine, asked of another's daemon."""
    return iffy(escape(t(_LOCAL_ONLY, what=what)))


def _account_of(said: Mapping[str, Any]) -> Provider:
    """One account as `accounts.list` answers it: its variables by name, never by value.

    Args:
      said: The account, as the daemon answered it; what this does not know is left alone.

    Returns:
      It, each variable it sets held as :data:`_KEPT`.
    """
    return Provider(
        cli=str(said.get("cli") or ""),
        name=str(said.get("name") or ""),
        way=str(said.get("way") or "env"),
        env=dict.fromkeys((str(one) for one in said.get("sets") or ()), _KEPT),
        made=str(said.get("made") or ""),
    )


def _way_of(said: Mapping[str, Any]) -> Way:
    """One way in as `accounts.list` answers it.

    A way that runs the CLI's own sign-in is one whose command is the daemon's to say, by
    `accounts.login`, when it is run: so it stands for it here by its own name, which is what
    tells it from a way that is answers alone.

    Args:
      said: The way, as the daemon answered it.
    """
    name = str(said.get("name") or "")
    return Way(
        name=name,
        about=str(said.get("about") or ""),
        argv=(name,) if said.get("terminal") else (),
        asks=tuple(
            Asked(
                env=str(one.get("env") or ""),
                about=str(one.get("about") or ""),
                secret=bool(one.get("secret")),
                fixed=str(one.get("fixed") or ""),
            )
            for one in cast("list[dict[str, Any]]", said.get("asks") or [])
        ),
    )


class Kept(NamedTuple):
    """Every account one daemon keeps, and how each CLI it drives is signed into.

    Read once, off the event loop, before a sheet that needs it is put up -- what that
    daemon's `accounts.list` and `flows.backends` answered -- and handed to it: a form is
    redrawn at every keystroke, and a call of a daemon at every keystroke is a form that
    stutters.

    Attributes:
      listed: What `accounts.list` answered.
      here: The CLIs installed on that daemon's machine.
    """

    listed: Mapping[str, Any]
    here: frozenset[str] = frozenset()

    @property
    def gateway(self) -> str:
        """The heading the ways in through the local LiteLLM gateway are listed under."""
        return str(self.listed.get("gateway") or "")

    def _backends(self) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.listed.get("backends") or [])

    def clis(self) -> list[str]:
        """Every CLI an account could be for, in the order the daemon lists them."""
        return [str(one.get("cli") or "") for one in self._backends()]

    def accounts(self, cli: str = "") -> list[Provider]:
        """Every account, or every one of a CLI, by CLI and then by name, the machine's last."""
        return sorted(
            (
                one
                for one in map(
                    _account_of,
                    cast("list[dict[str, Any]]", self.listed.get("accounts") or []),
                )
                if not cli or one.cli == cli
            ),
            key=lambda one: (one.cli, not one.name, one.name),
        )

    def find(self, cli: str, name: str) -> Provider | None:
        """The account of a CLI called that, or None."""
        return next(
            (one for one in self.accounts(cli) if one.name == name),
            None,
        )

    def ways(self, cli: str) -> tuple[Way, ...]:
        """Every way into a CLI, in the order it offers them."""
        return tuple(
            _way_of(way)
            for one in self._backends()
            if one.get("cli") == cli
            for way in cast("list[dict[str, Any]]", one.get("ways") or [])
        )

    def way(self, cli: str, name: str) -> Way | None:
        """The way into a CLI called that, or None for one it does not offer."""
        return next((one for one in self.ways(cli) if one.name == name), None)

    def wants(self, cli: str) -> str:
        """The line that adds what a CLI's ways through the gateway need, or ""."""
        return next(
            (
                str(one.get("wants") or "")
                for one in self._backends()
                if one.get("cli") == cli
            ),
            "",
        )


def kept(daemon: str) -> Kept:
    """Asks one daemon for every account it keeps, and which CLIs its machine has.

    Blocking: asked off the event loop, once, before the sheet that reads it is put up.

    Args:
      daemon: The daemon, by name.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it.
    """
    with _session(daemon) as session:
        listed = cast(
            "dict[str, Any]",
            session.call("accounts.list", {}, idem=None, seconds=_ASKING) or {},
        )
        found = cast(
            "dict[str, Any]",
            session.call("flows.backends", {}, idem=None, seconds=_ASKING) or {},
        )
    return Kept(listed, frozenset(cast("dict[str, Any]", found.get("clis") or {})))


def _sets(provider: Provider) -> str:
    """What one account says about itself on a row: the way it was made by, and what it sets.

    Args:
      provider: The account.

    Returns:
      The line, with the variables named and never a value in it -- this is drawn where
      somebody can read it, and a key on a screen is a key in a photograph.
    """
    variables = ", ".join(sorted(provider.env))
    made = t("made by {way}", way=provider.way)
    return f"{made}{_DOT}{variables}" if variables else made


def _drives(backend: str) -> type[AgentBase] | None:
    """What drives one backend, or None for a name nothing here drives.

    A CLI somebody added themselves is driven too -- by the one class that speaks the Agent
    Client Protocol -- so this asks what would build it rather than reading one table.

    Args:
      backend: The backend, by name.

    Returns:
      The agent class, or None.
    """
    try:
        return driver(backend)[0]
    except KeyError:
        return None


def _serving(cli: str, way: str, names: Iterable[str]) -> tuple[str, ...]:
    """Which other CLIs an account could be written down for, as the store would copy it.

    Facts about the CLIs rather than anything a daemon keeps: what each reads an account from
    is written down with it, and which of an account's variables a way keeps is the way's.

    Args:
      cli: The CLI the account is for.
      way: The way it is made by.
      names: The variables it sets, for a way that asks nothing in particular.

    Returns:
      The other CLIs, in the order they are listed, and none for one that cannot travel.
    """
    from hmz.coganchor import providers

    profile = backends.named(cli)
    if profile is None:
        return ()
    own = next(
        (one for one in (*profile.ways, *backends.routed(profile)) if one.name == way),
        None,
    )
    env = (
        dict.fromkeys(names, "_")
        if own is None
        else {one.env: "_" for one in own.asks if one.keep} | dict(own.sets)
    )
    return providers.serves(Provider(cli=cli, name="", way=way, env=env))


#: The ways an account of DeepSeek Harness can be made by, read off its profile rather than
#: named here: every one of them asks for `DEEPSEEK_API_KEY` -- the key on its own, or a
#: gateway's URL and the key that endpoint takes -- and its driver refuses an account made
#: any other way, so these are the accounts of it worth offering at all.
_DSH_WAYS = frozenset(
    way.name for one in backends.PROFILES if one.name == "dsh" for way in one.ways
)


class Made(NamedTuple):
    """What making an account came to.

    Attributes:
      provider: The account written down, or None where the walk was left without making one.
      status: What the way's own command exited with, or 0 for a way that runs nothing and
        for one nobody got as far as running.
      why: What went wrong, or "" where nothing did: before anything was written down where
        there is no account, or in running its way in where there is one.
      way_runs: Whether the way had a command of its own, which is what tells an account that
        was signed in from one that was only written down.
      copied: The other backends this account was written down for as well, which is nothing
        for one that could run nothing else and for one nobody asked to copy.
    """

    provider: Provider | None = None
    status: int = 0
    why: str = ""
    way_runs: bool = False
    copied: tuple[str, ...] = ()


async def made(host: App[None], cli: str = "", *, daemon: str = "") -> Made:
    """Asks for an account on the one form that makes one, and has the daemon write it down.

    Here rather than beside whatever asked for it, because both places that ask are here:
    the accounts page of `/settings`, which asks which CLI on the form, and the sheets an
    account is chosen on, which know the CLI already and would otherwise have to send
    somebody out of the question they are answering to answer it.

    What it runs is not asked here: that is a coding agent starting up, and whoever asked
    for the account says how that is going where they say things.

    Args:
      host: The interface, which is what the form is pushed onto and what hands the terminal
        over while a login owns it.
      cli: The backend the account is for, or "" to ask on the form.
      daemon: The daemon that keeps it, by name, or "" for this machine's.

    Returns:
      What came of it: the account, whether its way in exited badly, and what stopped it.
      All of them empty for a form that was left.
    """
    import asyncio

    at = daemon or LOCAL_DAEMON
    try:
        held = await asyncio.to_thread(kept, at)
    except _UNREACHED as why:
        return Made(why=str(why))
    signs = await host.push_screen_wait(Signing(held, cli))
    if signs is None:
        return Made()  # walked out of, which changes nothing
    return await signed(host, held, signs, daemon=at)


async def signed(host: App[None], held: Kept, signs: Signs, *, daemon: str) -> Made:
    """Has a daemon write down an account answered on its form, signing it in where it runs.

    Over its methods, where the way in is answers alone. One that runs the CLI's own sign-in
    owns a terminal while it runs, which only this machine has: the daemon says what to run
    and it is run here, where the daemon is this machine's, and said rather than done where
    it is not.

    Args:
      host: The interface, which hands the terminal over while a login owns it.
      held: What the daemon keeps, which the form was answered against.
      signs: What the form answered.
      daemon: The daemon that keeps it, by name.

    Returns:
      What came of it, as :func:`made` answers.
    """
    import asyncio

    way = held.way(signs.cli, signs.way)
    if way is None:  # the form steps through that backend's own, so there are none else
        return Made(
            why=t(
                "{way} is not a sign-in method for {cli}.", way=signs.way, cli=signs.cli
            )
        )
    one = Provider(
        cli=signs.cli,
        name=signs.name,
        way=signs.way,
        env=dict.fromkeys(signs.answers, _KEPT),
    )
    if way.argv:
        if daemon != LOCAL_DAEMON:
            return Made(why=t(_LOCAL_ONLY, what=signs.way))
        # A login is a browser opened, a code read out, a token exchanged: it owns the screen
        # while it runs, and there is nothing for an interface to draw over it.
        there, status, why = await signs_in(host, one, signs.answers)
        if not there:
            return Made(why=why)
        return Made(
            provider=one,
            status=status,
            why=why,
            way_runs=True,
            copied=() if status else await _copied(daemon, one, signs.also),
        )
    try:
        await asyncio.to_thread(
            _rpc,
            daemon,
            "accounts.create",
            {
                "cli": signs.cli,
                "name": signs.name,
                "way": signs.way,
                "answers": signs.answers,
            },
            writes=True,
        )
    except _UNREACHED as why:  # a name taken, or one that will not do
        return Made(why=str(why))
    return Made(provider=one, copied=await _copied(daemon, one, signs.also))


async def signs_in(
    host: App[None], one: Provider, answers: Mapping[str, str]
) -> tuple[bool, int, str]:
    """Signs an account of this machine's daemon in by its way's own command, here.

    The daemon makes the account where there is none, and says what its sign-in runs
    (`accounts.login`); this runs it on this terminal, handed over for as long as it owns it.

    Args:
      host: The interface holding the terminal.
      one: The account, by its CLI, its name and the way it is made by.
      answers: What its way was answered with now.

    Returns:
      Whether the account is there to have been signed in, what its command exited with, and
      why it went wrong where it did.
    """
    import asyncio
    import os

    try:
        said = await asyncio.to_thread(
            _rpc,
            LOCAL_DAEMON,
            "accounts.login",
            {
                "cli": one.cli,
                "name": one.name,
                "way": one.way,
                "answers": dict(answers),
            },
            writes=True,
        )
    except _UNREACHED as why:  # a name taken, an answer missing
        return False, 0, str(why)
    argv = [str(each) for each in cast("list[Any]", said.get("argv") or [])]
    env = {
        **os.environ,
        **{
            str(key): str(value)
            for key, value in cast("dict[str, Any]", said.get("env") or {}).items()
        },
    }
    try:
        with handed_over(host):
            status = _ran(argv, env, str(said.get("cwd") or "") or None)
    except OSError as why:  # the backend's own command is not on this machine
        return True, 127, f"{argv[0] if argv else one.way}: {why}"
    return True, status, ""


def _ran(argv: Sequence[str], env: Mapping[str, str], cwd: str | None) -> int:
    """Runs a command on this process's own terminal, and waits for it.

    A ctrl-c at the terminal is the command's: it reaches the whole group, and the interface
    waiting underneath is not what it was meant for.

    Returns:
      Its exit status, or 128 plus the signal that ended it.
    """
    import signal
    import subprocess

    started = subprocess.Popen(list(argv), env=dict(env), cwd=cwd)
    was = None
    if threading.current_thread() is threading.main_thread():
        with contextlib.suppress(OSError, ValueError):
            was = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        status = started.wait()
    finally:
        if was is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(signal.SIGINT, was)
    return 128 - status if status < 0 else status


async def _copied(daemon: str, one: Provider, among: Sequence[str]) -> tuple[str, ...]:
    """Has an account written down for the other backends it was asked to be, where each takes it.

    Args:
      daemon: The daemon that keeps it, by name.
      one: The account.
      among: The other backends it was switched on for, on the form it was made on.

    Returns:
      The ones it was written down for: a backend that will not take it is one it is not.
    """
    import asyncio

    copied: list[str] = []
    for cli in among:
        try:
            await asyncio.to_thread(
                _rpc,
                daemon,
                "accounts.copy",
                {"cli": one.cli, "name": one.name, "into": cli},
                writes=True,
            )
        except _UNREACHED:
            continue
        copied.append(cli)
    return tuple(copied)


async def asks(cli: str, name: str, *, daemon: str = "") -> tuple[int, str]:
    """Asks a new account's CLI what it runs, so that there is a list when one is asked for.

    Here rather than where an account is written down: what a backend runs is that account's
    and is found by starting that backend, which is a thing to do once an account exists and
    not a thing the store of them should be doing at all.

    Off the event loop, because it is a coding agent starting up.

    Args:
      cli: The backend the account is for.
      name: What the account is called.
      daemon: The daemon that keeps it, by name, or "" for this machine's.

    Returns:
      How many models it said it runs, and why it would not say where it would not -- which
      is a list to ask for again rather than an account that will not work.
    """
    import asyncio

    from rich.text import Text

    try:
        listed = await asyncio.to_thread(
            _rpc,
            daemon or LOCAL_DAEMON,
            "accounts.models",
            {"cli": cli, "name": name},
            writes=True,
        )
    except _UNREACHED as why:
        # As plain words: what a CLI says on its way out is often coloured for a terminal,
        # and escape codes read into markup are markup nobody wrote.
        return 0, Text.from_ansi(str(why)).plain.strip() or type(why).__name__
    for each in cast("list[dict[str, Any]]", listed.get("accounts") or []):
        if each.get("cli") == cli and each.get("name") == name:
            return len(each.get("models") or ()), ""
    return 0, ""


def _catalogued(
    said: Mapping[str, Any],
) -> dict[tuple[str, str], tuple[tuple[Model, ...], str]]:
    """What `flows.backends` says each account of each CLI runs, and when it was asked.

    Args:
      said: What it answered.

    Returns:
      By CLI and account -- "" for the machine's own -- the models, and when the CLI was
      last asked, "" for never.
    """
    found: dict[tuple[str, str], tuple[tuple[Model, ...], str]] = {}
    for cli, held in cast("dict[str, Any]", said.get("clis") or {}).items():
        profile = backends.named(cli)
        swarms = profile.swarms if profile is not None else False
        accounts: object = cast("dict[str, Any]", held or {}).get("accounts")
        for one in cast("list[dict[str, Any]]", accounts or []):
            found[cli, str(one.get("name") or "")] = (
                tuple(
                    Model(
                        str(model.get("name") or ""),
                        tuple(str(effort) for effort in model.get("efforts") or ()),
                        swarms,
                    )
                    for model in cast("list[dict[str, Any]]", one.get("models") or [])
                ),
                str(one.get("asked") or ""),
            )
    return found


def catalogued() -> dict[tuple[str, str], tuple[tuple[Model, ...], str]]:
    """What this machine's daemon says each account of each installed CLI runs.

    Blocking: asked off the event loop. Nothing at all for a daemon that was not reached.

    Returns:
      As :func:`_catalogued` reads it.
    """
    try:
        said = cast("dict[str, Any]", _rpc(LOCAL_DAEMON, "flows.backends") or {})
    except _UNREACHED:
        return {}
    return _catalogued(said)


async def _asked_models(cli: str, name: str) -> tuple[Model, ...]:
    """Asks a CLI what it runs as one account of this machine, and reads back what it said.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached, or the
        CLI would not say, saying why.
    """
    import asyncio

    await asyncio.to_thread(
        _rpc, LOCAL_DAEMON, "accounts.models", {"cli": cli, "name": name}, writes=True
    )
    found = await asyncio.to_thread(catalogued)
    return found.get((cli, name), ((), ""))[0]


@contextlib.contextmanager
def handed_over(host: App[None]) -> Generator[None]:
    """Gives the terminal away for as long as something else needs to own it.

    Where there is one to give: a driver that cannot be suspended is one nobody is watching --
    a test, a web terminal -- and what was going to run still has to run.

    Args:
      host: The interface holding the terminal.
    """
    from textual.app import SuspendNotSupported

    try:
        with host.suspend():
            yield
    except SuspendNotSupported:
        yield


class Signs(NamedTuple):
    """What an account is to be made out of, as the form it is asked on answers.

    Attributes:
      name: What the account is called, which is what an agent is configured with.
      answers: What each question was answered with, by the variable that answer becomes.
      cli: The backend it is for.
      way: The way in it is made by, by name.
      also: The other backends it is to be written down for as well, in the order shown.
    """

    name: str
    answers: dict[str, str]
    cli: str = ""
    way: str = ""
    also: tuple[str, ...] = ()


#: The rows of the form an account is made on that are not what its way asks, by the id each
#: is put up under. Lower case, where every variable a way asks for is upper, so that no
#: question a backend puts can be taken for one of them.
_BY = "way"
_CALLED = "name"
#: The row a way that asks nothing in particular is answered in, and the question on it. Its
#: own id rather than a variable's, since what is typed here is the variables themselves.
_TYPED = " "
_TYPED_ABOUT = t("environment variables, as NAME=VALUE, one per line")
#: What each row asking whether to write the account down for another backend as well is put
#: up under, in front of that backend's name.
_ALSO = "also:"


def _routed(way: Value) -> bool:
    """Whether a way in, as a dropped list says it, is one through the local LiteLLM gateway.

    Args:
      way: The way, by the name it is picked by.

    Returns:
      True for one of the ways :func:`hmz.coganchor.backends.routed` makes.
    """
    return bool(backends.upstream(way.value))


class Signing(Form[Signs]):
    """The one form an account is made on, corrected on, and signed in again from.

    Making one is one form rather than a walk of five: which CLI and which way in are rows
    stepped where they stand, the name is written for you -- the way in, unless something is
    already called that -- and what the way asks is under them, then which other backends to
    write it down for as well, switched on for the ones installed here. So the one question
    somebody came with, the key, is the one thing there is to type, and where the cursor goes
    once the way in is chosen.

    Correcting one asks what its way asks again, and signing one in again asks only what its
    way still needs; neither asks for its CLI, its way or its name, which it has. A secret is
    drawn as bullets and never shown back -- it is on its way into a credential store, and a
    screen is somewhere it can be read off -- so a secret left blank while correcting keeps
    the one it has rather than being taken for the answer.
    """

    def __init__(
        self,
        kept: Kept,
        cli: str = "",
        way: Way | None = None,
        name: str = "",
        held: Mapping[str, str] | None = None,
        *,
        copies: bool = True,
    ) -> None:
        """Initializes the answering.

        Args:
          kept: What the daemon the account is kept by keeps, read before the form is put
            up: its CLIs, the ways into each, and the accounts it has already.
          cli: The backend this account is for, or "" to ask which on the form.
          way: The way in it is being made by, for one that already has one -- one being
            corrected or signed in again -- or None to ask which on the form.
          name: What it is called already, for one that has a name.
          held: What that account holds now, for one being corrected rather than made. A
            secret among them is not read back on to the screen.
          copies: Whether to ask which other backends to write it down for as well, which
            signing one in again does not.
        """
        super().__init__()
        self._kept = kept
        self._making = way is None
        self._fixed = bool(cli)
        self._name = name
        self._held = dict(held or {})
        self._copies = copies
        #: What is installed where the account is kept.
        self._here = kept.here
        names = kept.clis()
        #: The backends a new account could be for, the ones installed here first.
        self._clis = [one for one in names if one in self._here] + [
            one for one in names if one not in self._here
        ]
        #: Every name an account is kept under already, on any backend: a name taken
        #: nowhere is one a copy lands under without writing over anything.
        self._taken = frozenset(one.name for one in kept.accounts())
        #: Which other backends an account could go to, by what decides it: worked out once
        #: for each, since the form is redrawn per keystroke.
        self._serves: dict[tuple[str, str, tuple[str, ...]], tuple[str, ...]] = {}
        cli = cli or (self._clis[0] if self._clis else "")
        self._typed_in = {_CLI: cli, _BY: way.name if way else ""}
        if not way:
            ways = kept.ways(cli)
            self._typed_in[_BY] = ways[0].name if ways else ""
        self._defaults()
        # And what the account being corrected holds, less its secrets: only what may be
        # read back. Correcting one is then a matter of the row that is wrong.
        asked = {one.env: one for one in way.asks} if way else {}
        self._typed_in |= {
            where: value
            for where, value in self._held.items()
            if where in asked and not asked[where].secret and value != _KEPT
        }

    def _keeps(self, env: str, *, secret: bool) -> bool:
        """Whether a row left blank keeps what the account holds, rather than being asked.

        A secret, which is never drawn back; and any variable a daemon handed over by name
        alone, whose value there is nothing to draw back of.
        """
        held = self._held.get(env, "")
        return not self._making and bool(held) and (secret or held == _KEPT)

    def _cli(self) -> str:
        """The backend the account is for, as the form now says."""
        return self._typed_in.get(_CLI, "")

    def _way(self) -> Way | None:
        """The way in it is made by, as the form now says."""
        return self._kept.way(self._cli(), self._typed_in.get(_BY, ""))

    def _defaults(self) -> None:
        """Answers what has an answer nobody need be asked for, as the way in now stands.

        A question a way answers itself -- a region that is usually right -- and the name,
        which is the way in unless something is already called that. Neither is written over
        once somebody has typed into it.
        """
        way = self._way()
        if way is None:
            return
        for one in way.asks:
            if one.fixed and one.env not in self._typed_in:
                self._typed_in[one.env] = one.fixed
                self._fresh.add(one.env)
        if not self._making:
            return
        if self._typed_in.get(_CALLED, "") and _CALLED not in self._fresh:
            return  # written by somebody, which is theirs
        base, count = way.name, 1
        while (named := base if count == 1 else f"{base}-{count}") in self._taken:
            count += 1
        self._typed_in[_CALLED] = named
        self._fresh.add(_CALLED)

    def _among(self) -> list[str]:
        """The other backends this account could be written down for, as it now stands.

        What it will hold, by name, whether or not it has been typed yet: the rows asking
        about the other backends must not come and go under the typing. Only the ones the
        daemon keeping it drives.
        """
        way = self._way()
        if not self._copies or way is None:
            return []
        names: tuple[str, ...] = ()
        if not way.asks and not way.argv:
            try:
                typed = variables_of(self._typed_in.get(_TYPED, ""))
            except ValueError:
                typed = {}
            # Left blank while correcting, it keeps what it holds, and goes where that goes.
            names = tuple(typed or self._held)
        decides = (self._cli(), way.name, names)
        if decides not in self._serves:
            self._serves[decides] = _serving(*decides)
        clis = self._kept.clis()
        return [one for one in self._serves[decides] if one in clis]

    def _also(self, cli: str) -> bool:
        """Whether the account is to be written down for another backend as well.

        What was switched, or else where it starts: on for a backend installed here, for an
        account being made -- those are the ones an agent could be run on tomorrow -- and on
        for one already holding a copy of it, for one being corrected, since a key rotated is
        a key rotated everywhere it was copied to.
        """
        said = self._typed_in.get(f"{_ALSO}{cli}")
        if said:
            return said == _YES
        if self._making:
            return cli in self._here
        return self._kept.find(cli, self._name) is not None

    def asked(self) -> list[Question]:
        """Which CLI and way, its name, what its way asks, and where else it goes."""
        way = self._way()
        cli = self._cli()
        rows: list[Question] = []
        if self._making:
            if not self._fixed:
                rows.append(
                    Question(
                        _CLI,
                        t("CLI"),
                        t("Installed") if cli in self._here else t("Not installed"),
                        kind=_STEPS,
                    )
                )
            rows.append(
                Question(
                    _BY,
                    t("Sign-in method"),
                    _worded(way.about) if way else "",
                    kind=_STEPS,
                )
            )
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("what the account is called, which an agent is given it by"),
                    needed=not self._typed_in.get(_CALLED, "").strip(),
                )
            )
        if way is None:
            return rows
        for one in way.asks:
            keeps = self._keeps(one.env, secret=one.secret)
            rows.append(
                Question(
                    one.env,
                    one.env,
                    f"{_worded(one.about)}{_DOT}{t('Left empty, kept as it is')}"
                    if keeps
                    else _worded(one.about),
                    secret=one.secret,
                    needed=not self._typed_in.get(one.env)
                    and not one.fixed
                    and not keeps,
                )
            )
        if not way.asks and not way.argv:
            # A way that asks nothing in particular is asked for everything at once: the way
            # every backend has is variables of its own, and which ones they are is the
            # answer rather than the question.
            rows.append(
                Question(
                    _TYPED,
                    t("Variables"),
                    t(_TYPED_ABOUT),
                    secret=True,
                    needed=self._making and not self._typed_in.get(_TYPED, "").strip(),
                )
            )
        name = self._name or self._typed_in.get(_CALLED, "")
        for other in self._among():
            about = t("Installed") if other in self._here else t("Not installed")
            if self._making and name and self._kept.find(other, name) is not None:
                about += _DOT + t("overwrites {account}", account=f"{other}/{name}")
            rows.append(
                Question(
                    f"{_ALSO}{other}", t("Also for {cli}", cli=other), about, _STEPS
                )
            )
        return rows

    def shown(self, one: Question) -> str:
        """What a row holds, and on or off for whether it is written down elsewhere too."""
        if one.held.startswith(_ALSO):
            return _YES if self._also(one.held.removeprefix(_ALSO)) else _NO
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The CLIs there are, the ways into the one chosen, and a switch apiece for the rest."""
        if held == _CLI:
            return self._clis
        if held == _BY:
            return [one.name for one in self._kept.ways(self._cli())]
        if held.startswith(_ALSO):
            return (_YES, _NO)
        return ()

    def dropping(self, row: str) -> Drop:
        """The ways in, those through the local LiteLLM gateway last and under a heading.

        Every way litellm has in is one more way into a CLI the gateway can speak to, which
        is a long list of somebody else's: the CLI's own come first and alone. Where the
        `[litellm]` extra is missing they are not offered, and the line that adds it is said
        under the heading in their place.
        """
        drop = super().dropping(row)
        if row != _BY:
            return drop
        heading = self._kept.gateway
        group = [one._replace(group=heading) for one in drop.values if _routed(one)]
        if wants := self._kept.wants(self._cli()):
            group.append(Value("", wants, group=heading, inert=True))
        own = [one for one in drop.values if not _routed(one)]
        return drop._replace(values=[*own, *group])

    def stepped(self, held: str) -> None:
        """Lets go of what belonged to the CLI or the way in before it moved.

        Args:
          held: The row that moved: a switch for another backend moves nothing else.
        """
        if held.startswith(_ALSO):
            return
        if held == _CLI:
            ways = self._kept.ways(self._cli())
            self._typed_in[_BY] = ways[0].name if ways else ""
        # Which others it goes to is asked again of what it now is.
        for one in [key for key in self._typed_in if key.startswith(_ALSO)]:
            del self._typed_in[one]
        self._defaults()

    def lines(self, held: str) -> bool:
        """The one row that takes a list, a line apiece: variables of your own."""
        return held == _TYPED

    def done_about(self) -> str:
        """What answering it does, which is written down, run, and copied."""
        way = self._way()
        cli = self._cli()
        named = f"{cli}/{self._name or self._typed_in.get(_CALLED, '').strip()}"
        if self._making:
            said = [t("adds the account {account}", account=named)]
        elif self._copies:
            said = [
                t(
                    "updates the account {account} once /settings is saved",
                    account=named,
                )
            ]
        else:
            said = [t("signs the account {account} in again", account=named)]
        if way is not None and way.argv:
            said.append(t("runs the CLI's own sign-in in the terminal"))
        elsewhere = [other for other in self._among() if self._also(other)]
        if elsewhere:
            said.append(t("also for {clis}", clis=", ".join(elsewhere)))
        return _DOT.join(said)

    def note(self) -> str:
        """What to say about a CLI that is not installed here, where one is being made."""
        cli = self._cli()
        if not self._making or not cli or cli in self._here:
            return ""
        way = self._way()
        if way is not None and way.argv:
            return t(
                "{cli} is not installed, and this method has to run its own sign-in",
                cli=escape(cli),
            )
        return t(
            "{cli} is not installed; install it to use this account", cli=escape(cli)
        )

    def _ask(self) -> None:
        """Says what is being made, corrected or signed in, and puts the questions up."""
        cli = escape(self._cli())
        named = f"{cli}/{escape(self._name)}"
        self.query_one("#asked", Label).update(
            (t("New {cli} account", cli=cli) if self._fixed else t("New account"))
            if self._making
            else t("Edit {cli} · {name}", cli=cli, name=escape(self._name))
            if self._copies
            else t("Sign {account} in again", account=named)
        )
        self.query_one("#about", Label).update(
            (
                t(
                    "A saved sign-in for one CLI, kept separate from "
                    "the CLI's own and from other accounts. Secrets "
                    "are masked and never shown."
                )
            )
            if self._making
            else (
                t(
                    "What the account sets. Secrets are never shown, "
                    "so leave one blank to keep it as it is."
                )
            )
            if self._copies
            else t("What this sign-in method asks for.")
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the account, once everything its way in needs has been said.

        What is missing is said where it was typed rather than raised at whoever opened the
        form: a question left blank is a question to answer, and this is where it happens.
        """
        way = self._way()
        cli = self._cli()
        if way is None:
            self._wrong = t(
                "{way} is not a sign-in method for {cli}.",
                way=self._typed_in.get(_BY, ""),
                cli=cli,
            )
            self._fill()
            return
        name = (self._name or self._typed_in.get(_CALLED, "")).strip()
        if why := name_refused(name):
            self._wrong = why
            self._fill()
            return
        answers = {
            one.env: value
            for one in way.asks
            # A secret left blank keeps the one it has: it is never drawn back to be kept.
            if (
                value := self._typed_in.get(one.env, "")
                or (
                    self._held.get(one.env, "")
                    if self._keeps(one.env, secret=one.secret)
                    else ""
                )
            )
        }
        # Only for the way that asks for them: what was typed there before the way was
        # stepped on is on no row of the form now, and nothing on no row is written down.
        typed = not way.asks and not way.argv
        try:
            if typed and (said := self._typed_in.get(_TYPED, "").strip()):
                # Read here rather than where the account is made, so that a line that is not
                # a variable is said on the row it was typed on.
                answers |= variables_of(said.replace("\r", "\n"))
            elif typed and not self._making:
                answers |= self._held  # left blank, so kept as they were
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        if self._making and self._kept.find(cli, name) is not None:
            self._wrong = t(
                "{cli} already has an account named {name}; edit "
                "that one from its row, or pick another name.",
                cli=cli,
                name=name,
            )
            self._fill()
            return
        if still := unanswered(way, answers):
            self._wrong = t("{what} still has to be filled in.", what=still[0])
            self._fill()
            return
        if not answers and not way.argv:
            self._wrong = t("There are no credentials yet; fill them in to sign in.")
            self._fill()
            return
        self.dismiss(
            Signs(
                name,
                answers,
                cli,
                way.name,
                tuple(other for other in self._among() if self._also(other)),
            )
        )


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
            shown[(at + by if at is not None else 0) % len(shown)].focus()

    def on_click(self, event: events.Click) -> None:
        """Takes a click off the box as answering nothing, as esc is.

        Args:
          event: The click.
        """
        if event.widget is self:
            self.leaving()


class Confirms(Popup):
    """Whether to keep what a menu is holding, asked as it is walked out of.

    A menu applies nothing until it is saved, so leaving one is the moment the changes in it
    either land or do not. Asked rather than assumed either way: what was changed took typing
    to change, and throwing it away silently is worse than one more question.

    Drawn as a box in the middle of the screen rather than as a sheet, because it is not one:
    a sheet is a question somebody walked to, and this is one that arrived over the menu they
    were walking out of. Two answers, since the third -- going back to the menu -- is what esc
    already is everywhere else, and an answer that is also a key is a button that says the key
    is not there.
    """

    CSS = _popup("Confirms")

    #: Five words for the whole question, keys and all: it arrives over a menu somebody has
    #: just spent a minute in, it asks the one thing that is left, and either answer is a
    #: word. Anything more is prose read at the moment nobody is reading.
    asked = t("Save changes?")

    PRIMARY: ClassVar = _KEEP

    def rows(self) -> list[tuple[str, str, str]]:
        """The two things there are to do about a menu holding changes."""
        return [
            (_KEEP, t("Save"), t("save and close")),
            (_DROP, t("Discard"), t("drop changes and close")),
        ]


#: What to do about a flow that is running when the interface is being closed: stop it, let
#: go of the terminal and leave it running, or stay here after all. Named out here because
#: what to do about each is the interface's rather than this sheet's: one of them closes it.
STOPS, DETACHES, STAYS = "stops", "detaches", "stays"


class Leaves(Popup):
    """What is to become of the flow that is running, asked as the interface is closed.

    Closing the interface is not on its own a thing to do to a run. A flow is a loop and a
    turn thinks for minutes, so a day's work is behind the same three letters that close a
    window -- and where the runs are held by a host this interface closing cannot reach, the
    two are genuinely different things and only the person at the prompt knows which is meant:
    leaving lets go of this interface alone, and stopping stops the run for everybody reading
    it.

    Drawn as a box in the middle of the screen rather than as a sheet, for the reason the
    question about a menu holding changes is: a sheet is a question somebody walked to, and
    this is one that arrived.
    """

    CSS = _popup("Leaves")

    asked = t("A flow is running.")

    ESC: ClassVar = t("Stay")

    def __init__(self, *, held: bool) -> None:
        """Initializes the question.

        Args:
          held: Whether the runs are held by a host that outlives this interface, which is
            what makes leaving it running an answer there is.
        """
        super().__init__()
        self._held = held
        # The one line worth a word: that the run outlives this interface is the whole of
        # what makes letting go of it an answer rather than a way of abandoning it.
        self.about = (
            t("Detached, the flow keeps running; run `hmz` in this folder to reattach.")
            if held
            else ""
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """The two answers, the second of which is whichever one is true here."""
        return [
            (STOPS, t("Stop the flow and quit"), t("stops for everyone reading it")),
            (DETACHES, t("Detach and quit"), t("run `hmz` in this folder to reattach"))
            if self._held
            else (STAYS, t("Cancel"), t("stay here")),
        ]


#: The two answers to the question Humanize asks about itself on a first start.
_REPORTS, _QUIET = "on", "off"

#: The pages of `/settings`, in the order they are listed on its first screen: from the
#: broadest to the nearest. Which epics this machine tells of follows what is true of it, and
#: the daemons -- this machine's and other machines' -- come after. The nous are beside
#: the accounts, since a concrete nous is an account and a model; the machines a
#: flow's environments go on follow, then
#: the repositories epics are backed up to; this directory's own come last. Where flows come
#: from is `/flow`'s (:mod:`hmz.tui.flows`). The menu itself is :mod:`hmz.tui.settings`; the
#: pages are counted here because each page that is a list of things is a class of this
#: module, and says which page it is when it says something.
(
    _EVERYWHERE,
    _NOTIFICATIONS,
    _DAEMONS,
    _ACCOUNTS,
    _NOUS,
    _MACHINES,
    _BACKUP,
    _DIRECTORY,
) = range(8)


#: How much of a directory a row says: the last of it, which is what tells one project from
#: another. The rest is a home directory, which says nothing and is nobody else's business.
_ENOUGH = 2


def _shortly(said: str) -> str:
    """One path, as much of it as a row has room for: the last parts of it."""
    parts = said.rstrip("/").split("/")
    return "/".join(parts[-_ENOUGH:]) if len(parts) > _ENOUGH else said


class Reports(Popup):
    """Whether Humanize reports its own failures, asked once, on a first start.

    Asked rather than assumed either way. Assumed on, it would be a tool that started sending
    things about somebody's machine before they had heard of it; assumed off, it would be a
    tool whose crashes nobody ever sees, which on something this young is how a bug survives
    a year. So it is a question, put once, with what it means written out beside it -- what
    goes, and what does not -- and answered for every project from then on.

    Drawn as a box in the middle of the screen, for the reason the save question is: it is
    not a sheet somebody walked to. Esc leaves it unanswered, and unanswered is asked again
    next time rather than taken as a no.
    """

    CSS = _popup("Reports")

    asked = t("Send error reports to Humanize?")

    ESC: ClassVar = t("Ask again next time")

    PRIMARY: ClassVar = _REPORTS

    def __init__(self) -> None:
        """Initializes the question on its default answer, which is yes."""
        super().__init__()
        sent, kept = "; ".join(SENT), "; ".join(KEPT)
        # What goes and what does not, where the question is asked rather than somewhere to
        # go and read: this is the whole of what anybody has to decide on, so it stays.
        self.about = t(
            "Error reports help fix bugs. Sent: {sent}. Never sent: {kept}. "
            "Change this anytime in /settings.",
            sent=sent,
            kept=kept,
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """The two answers, the one that helps first.

        Two words: what is sent and what never is, is said in the question above them, and
        saying it again beside the answers would be the same list twice in a box that is read
        in a second.
        """
        return [
            (_REPORTS, t("Yes"), t("send error reports")),
            (_QUIET, t("No"), t("send nothing")),
        ]


#: The account an agent runs as when nobody has chosen one, which is always the first row it
#: is chosen from: the machine is signed in already, and that is what an agent nobody was
#: asked about has always run as.
_LOCAL = t("Local")

#: The rows the sheet is made of, by the id each is put up under. In the order they are asked,
#: which is the order of what depends on what: the CLI settles which accounts and which models
#: there are, and the account settles which models that CLI will name.
_CLI = "cli"
_ACCOUNT = "provider"
_MODEL = "model"
_EFFORT = "effort"
_SWARM = "swarm"

#: Which of them have their values dropped under them rather than being opened. One is a
#: switch -- whether the turn runs as a fleet -- and it is a thing about the model rather than
#: about what the agent is allowed.
_DROPPED = (_EFFORT, _SWARM)


class Agent(Drafts[Runs]):
    """Everything one agent is, on one sheet, each row opened or picked from under it.

    An agent is a CLI, an account, and a model at an effort -- the word `-a` takes after the
    role -- and nothing else. What it may do, what it is capable of and the skills it carries
    are the flow's, declared where the flow declares the role this agent fills; where its work
    lands is the environment the flow opens its session in. A row offering to set any of
    those would be a second answer to a question already settled.

    The order the rows go in is still the order of what depends on what: the CLI settles which
    accounts there are to choose from and which models that CLI will name, and the account
    settles which of them it may name. Changing the CLI therefore lets go of the model, which
    belonged to the CLI before it.
    """

    def __init__(
        self,
        named: str,
        runs: Runs,
        agents: dict[str, tuple[Model, ...]],
        *,
        role: AgentRole | None = None,
        unavailable: frozenset[str] = frozenset(),
    ) -> None:
        """Initializes the sheet on what the agent is now.

        Args:
          named: The role being set up, which the question at the top says.
          runs: What it is now, which every row reads back.
          agents: The backends offered here, and what each of them says it runs.
          role: What the flow declared of the role, which is what rules a CLI out, or None
            for an agent that is no flow's.
          unavailable: The optional backends that still need installing.
        """
        super().__init__()
        self._named = named
        self._agents = dict(agents)
        self._unavailable = unavailable
        self._role = role
        cli, _, rest = runs.spec.partition("/")
        model, effort = parted(rest)
        # Said outright, all of them: each is read where it is set -- what a CLI runs is
        # looked up as the CLI that is chosen now -- so what they are has to be settled
        # without reading what reads them.
        self._cli: str = cli
        self._model: str = model
        # `swarm` in front of the effort is how a fleet is written down, so it comes off again
        # before the effort is looked for among the ones the model takes.
        self._swarm: bool = effort.startswith(SWARM)
        self._effort: str = effort.removeprefix(SWARM)
        self._provider: str = runs.provider
        #: What the chosen CLI says it runs as the chosen account, read once per pair: this
        #: is redrawn each time the cursor moves, and reading it is reading a file.
        self._catalogue: tuple[Model, ...] | None = None
        self._read_for: tuple[str, str] = ("", "")
        #: What this machine's daemon says each account of each CLI runs, and when it was
        #: asked: read once the sheet is up, and again whenever an account is asked.
        self._offers: dict[tuple[str, str], tuple[tuple[Model, ...], str]] = {}
        #: What became of asking a CLI what it runs, said under the rows rather than raised
        #: at whoever opened the sheet.
        self._said = ""

    def on_mount(self) -> None:
        """Asks, and then what each account runs, which the model row reads."""
        super().on_mount()
        self._reads_offers()

    @work
    async def _reads_offers(self) -> None:
        """Reads what each account of each CLI runs, off the event loop, and draws it."""
        import asyncio

        self._offers = await asyncio.to_thread(catalogued)
        self._catalogue, self._read_for = None, ("", "")
        self._fill()

    def _ask(self) -> None:
        """Says whose agent this is, and what setting it up settles."""
        self.query_one("#asked", Label).update(
            t("Set up {name}", name=escape(self._named))
        )
        self.query_one("#about", Label).update(
            t("Set up this agent: its CLI, account, model and reasoning effort.")
        )
        self._fill()

    def _rows(self) -> list[tuple[str, str, str]]:
        """Every row this agent is made of: its id, what it is now, and what it means.

        Returns:
          One `(id, what it is set to, the line about it)` apiece, in the order they are
          asked. The fleet row only for a model that runs a turn as one.
        """
        rows: list[tuple[str, str, str]] = [
            (_CLI, self._cli or "—", t("the CLI the agent runs")),
            (_ACCOUNT, self._provider or t(_LOCAL), t("the account the agent runs as")),
            (_MODEL, self._model or "—", t("the model the agent runs")),
            (_EFFORT, self._effort or "—", t("how hard the model is asked to think")),
        ]
        if self._swarms():
            rows.append(
                (
                    _SWARM,
                    _YES if self._swarm else _NO,
                    t("on: a turn is run as a swarm"),
                )
            )
        return rows

    def crumb(self) -> str:
        """The role, which is what a menu opened from this one was opened for."""
        return escape(self._named)

    def actions(self) -> list[Action]:
        """Saving the agent, once there is anything to save."""
        return [self._saves_all()]

    def enters(self, row: str) -> bool:
        """Whether a row opens a sheet of its own: the CLI, the account and the model do.

        Args:
          row: The row, by id.

        Returns:
          True for those three.
        """
        return row in (_CLI, _ACCOUNT, _MODEL)

    def _fill(self) -> None:
        """Puts the rows up, a rule between two, and what became of asking a CLI under them."""
        listing = self.query_one("#choices", OptionList)
        rows = self._rows()
        at = min(listing.highlighted or 0, len(rows) - 1)
        options: list[Option | None] = []
        for seen, (held, value, about) in enumerate(rows):
            if options:
                options.append(None)
            options.append(
                Option(self._line(held, value, about, here=seen == at), id=f"={held}")
            )
        listing.set_options(options)
        listing.highlighted = at
        self._drawn = at
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{self._said}[/]" if self._said else ""
        )
        self._footed(Key("enter", t("Open")), Key("esc", t("Close")))

    def _line(self, held: str, value: str, about: str, *, here: bool) -> str:
        """One row: what is being said, what it is set to at the far end, and what it means.

        Args:
          held: What the row is called.
          value: What it is set to.
          about: The line about it, said quietly.
          here: Whether the cursor is on it.

        Returns:
          The row, as markup.
        """
        # Which of the two kinds of row this is, said on the row: one opens a sheet of its
        # own and one drops its values under it, and a reader who has to press a key to find
        # out which is a reader the row did not tell.
        moves = _DROPS if self.drops(held) else "" if held in _DROPPED else _OPENS
        # Called what the rest of Humanize calls it -- an account -- whatever it is kept
        # under.
        said = {
            _CLI: t("CLI"),
            _ACCOUNT: t("Account"),
            _MODEL: t("Model"),
            _EFFORT: t("Effort"),
            _SWARM: t("Swarm"),
        }.get(held, held)
        chip = _chip(value, moves, here=here, toggles=held == _SWARM)
        return self._setting(said, chip, about, here=here)

    def _models(self) -> tuple[Model, ...]:
        """What the chosen CLI says it runs as the chosen account, read once per pair."""
        if self._catalogue is None or self._read_for != (self._cli, self._provider):
            self._read_for = (self._cli, self._provider)
            self._catalogue = (
                self._offers.get((self._cli, self._provider), ((), ""))[0]
                if self._provider
                else self._agents.get(self._cli, ())
            )
        return self._catalogue

    def _under_model(self) -> Model | None:
        """The model this agent runs, as the CLI described it, or None where it named none."""
        return next(
            (one for one in self._models() if one.name == self._model),
            None,
        )

    def _efforts(self) -> tuple[str, ...]:
        """What the chosen model takes, hardest first.

        Returns:
          The efforts, or the one this agent is already at for a model the CLI has not
          described -- an agent read back off a file names a model whose catalogue may not
          have been fetched yet, and its effort is still the effort it runs at. A model whose
          own name carries its effort -- Antigravity lists `gemini-3.7-flash-low` -- says so
          by offering that one and no other.
        """
        model = self._under_model()
        if model is not None and model.efforts:
            return model.efforts
        return (self._effort,) if self._effort else ()

    def _swarms(self) -> bool:
        """Whether the chosen model runs a turn as a fleet as well as as an agent."""
        model = self._under_model()
        return model is not None and model.swarms

    def _made(self) -> Runs:
        """This agent as it now stands, which is what the sheet answers with."""
        # `swarm` in front of the effort is how a fleet is asked for: one turn at one effort,
        # run wide. A model that does not take it is asked for at the effort alone.
        wide = SWARM if self._swarm and self._swarms() else ""
        return Runs(
            f"{self._cli}/{self._model}:{wide}{effort_written(self._effort)}",
            self._provider,
        )

    def applied(self) -> None:
        """Answers with the agent as it now stands."""
        self.dismiss(self._made())

    def drops(self, row: str) -> bool:
        """Whether a row's values are dropped under it rather than opened.

        Args:
          row: The row, by id.

        Returns:
          True for how hard it thinks, once there is a model to say what it takes, and for
          whether a turn is run as a fleet.
        """
        return row == _SWARM or (row == _EFFORT and bool(self._efforts()))

    def dropping(self, row: str) -> Drop:
        """The efforts the model takes, hardest first, or the two sides of the switch.

        Args:
          row: The row, by id.

        Returns:
          The list.
        """
        if row == _SWARM:
            return switched(
                t("Swarm"),
                _YES if self._swarm else _NO,
                (
                    t("on: a turn is run as a swarm"),
                    t("off: a turn is run as one agent"),
                ),
            )
        return Drop(
            t("Effort"), [Value(one, one) for one in self._efforts()], self._effort
        )

    def dropped(self, row: str, picked: str) -> None:
        """Holds the effort or the switch picked.

        Args:
          row: The row, by id.
          picked: The value.
        """
        if row == _EFFORT:
            self._effort = picked
        else:
            self._swarm = picked == _YES
        self._said = ""

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Opens the row under the cursor.

        Args:
          event: What was chosen.
        """
        held = str(event.option.id or "").removeprefix("=")
        if held in (_CLI, _ACCOUNT, _MODEL):
            self._opens(held)
        elif held == _EFFORT:
            # Not dropped, so there is no model yet to say which efforts it takes.
            self._said = t("pick a model first: the efforts are the model's")
            self._fill()

    @work
    async def _opens(self, held: str) -> None:
        """Asks whatever that row is a way of asking, and holds the answer.

        Args:
          held: The row, by id.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        if held == _CLI:
            await self._chose_cli(showing)
        elif held == _ACCOUNT:
            await self._chose_account(showing)
        elif held == _MODEL:
            await self._chose_model(showing)
        self._fill()

    async def _chose_cli(self, showing: App[None]) -> None:
        """Asks which coding agent takes this one's turns, and lets go of what was its."""
        chosen = await showing.push_screen_wait(
            Clis(
                self._agents,
                self._cli,
                role=self._role,
                unavailable=self._unavailable,
            )
        )
        if chosen is None or chosen == self._cli:
            return
        # An account belongs to a backend and a model belongs to the CLI that runs it, so
        # neither of them survives the CLI changing under it.
        self._cli, self._provider, self._model, self._effort = chosen, "", "", ""
        self._swarm = False
        self._said = ""
        self.changed()

    async def _chose_account(self, showing: App[None]) -> None:
        """Asks which account its turns run as, out of that CLI's own."""
        import asyncio

        if not self._cli:
            self._said = t("pick a CLI first: the accounts are the CLI's")
            return
        try:
            held = await asyncio.to_thread(kept, LOCAL_DAEMON)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            return
        chosen = await showing.push_screen_wait(
            Accounts(self._cli, self._provider, held)
        )
        if chosen is None or chosen == self._provider:
            return
        # What one account may name is not what another may: the models are the account's.
        self._provider, self._said = chosen, ""
        self.changed()
        # Read again: the account may have been made a moment ago, on the sheet it was
        # chosen on.
        self._offers = await asyncio.to_thread(catalogued)
        self._catalogue, self._read_for = None, ("", "")
        if chosen and not self._offers.get((self._cli, chosen), ((), ""))[1]:
            # One never asked -- one just made, most often -- is asked now, without holding
            # the sheet up: the model row is what it is asked for.
            self._asks_models()

    @work
    async def _asks_models(self) -> None:
        """Asks this agent's CLI what it runs as its account, saying so while it does."""
        cli, provider = self._cli, self._provider
        self._said = t(
            "Asking {name} for models…",
            name=escape(f"{cli}@{provider}" if provider else cli),
        )
        self._fill()
        import asyncio

        runs, why = await asks(cli, provider)
        offers = await asyncio.to_thread(catalogued)
        if (self._cli, self._provider) != (cli, provider):
            return  # chosen away from while it was asked, which is somebody else's answer
        self._offers = offers
        self._catalogue, self._read_for = None, ("", "")
        self._said = (
            ""
            if runs
            else bad(
                t(
                    "{harness} would not answer: {why}",
                    harness=escape(f"{cli}@{provider}" if provider else cli),
                    why=escape(why),
                )
                if why
                else t("No models listed")
            )
        )
        self._fill()

    async def _chose_model(self, showing: App[None]) -> None:
        """Asks which of that CLI's models it runs, and starts it at the hardest effort."""
        if not self._cli:
            self._said = t("pick a CLI first: the models are the CLI's")
            return
        catalogue = Catalogue(self._cli, self._provider, self._models(), self._model)
        chosen = await showing.push_screen_wait(catalogue)
        if chosen is None:
            return
        self._model, self._said = chosen, ""
        # Checked again in there, perhaps: what the CLI runs is what it said last, not what
        # it had said when this sheet was opened.
        if self._provider:
            asked = self._offers.get((self._cli, self._provider), ((), ""))[1]
            self._offers[self._cli, self._provider] = (catalogue.models, asked)
        else:
            self._agents[self._cli] = catalogue.models
        self._catalogue, self._read_for = None, ("", "")
        efforts = self._efforts()
        if self._effort not in efforts:
            # The hardest the model takes, which is where the cursor of the sheet that used
            # to ask this started: what is reached for rather than what is spent by default.
            self._effort = efforts[0] if efforts else ""
        self.changed()


class Clis(Picks):
    """Which coding agent takes one agent's turns, out of the ones that could.

    Not always all of them: a role typed as one harness -- `ClaudeCodeAgent` -- is that
    harness and no other, and one declared with a capability -- `/goal`, steering, a hook
    only some harnesses fire -- is one only the harnesses that have it can fill. A CLI that
    cannot is one choosing would make the run refuse to start, so it is not offered.
    """

    asked = t("Pick a CLI")
    about = t(
        "The CLI this agent runs. Accounts and models are "
        "a CLI's own, so picking another resets them."
    )

    def __init__(
        self,
        agents: dict[str, tuple[Model, ...]],
        current: str = "",
        *,
        role: AgentRole | None = None,
        unavailable: frozenset[str] = frozenset(),
    ) -> None:
        """Initializes the choosing.

        Args:
          agents: The backends offered here, and what each of them says it runs.
          current: The one it is now.
          role: What the flow declared of the role this agent fills, which is what rules a
            CLI out, or None where a CLI is being chosen for something that is not a flow's
            agent -- the two ends of a fallback step, which a flow says nothing about.
          unavailable: The optional backends that still need installing.
        """
        super().__init__(current)
        self._agents = dict(agents)
        self._role = role
        self._unavailable = unavailable

    def rows(self) -> list[tuple[str, str, str]]:
        """Every CLI that could take this one's turns, and what each of them runs."""
        listed: list[tuple[str, str, str]] = []
        for backend in sorted(self._agents):
            if _drives(backend) is None or not serves(backend, self._role):
                continue
            listed.append(
                (
                    backend,
                    backend,
                    adding(backend)
                    if backend in self._unavailable
                    else t("{n} models", n=len(self._agents[backend]))
                    if self._agents[backend]
                    else t("No models listed"),
                )
            )
        return listed

    def nothing(self) -> str:
        """Says so where the flow has ruled every backend here out, which is worth knowing."""
        if self._rows:
            return ""
        role = self._role
        if role is not None and role.harness:
            return t(
                "the role {role} needs {needs}, and no CLI installed here has that",
                role=escape(role.name),
                needs=escape(role.harness),
            )
        return t("No harness installed here can fill it.")


class Accounts(Picks):
    """Which account one agent's turns run as, out of one CLI's own.

    The machine's own is always the first of them: an agent nobody has been asked about runs
    as whoever signed the CLI in, and that is a row rather than a blank. Making one is a row
    here, this being the moment somebody finds out they have none for this CLI.
    """

    asked = t("Pick an account")
    about = t(
        "An account is one CLI's: each CLI has its own "
        "sign-ins. Sessions, settings and skills are the "
        "CLI's whichever account it runs as."
    )
    adds = t("Add account")

    def __init__(self, backend: str, current: str, held: Kept) -> None:
        """Initializes the choosing.

        Args:
          backend: The CLI whose accounts these are.
          current: The account it runs as now, or "" for the machine's own.
          held: What this machine's daemon keeps, read before the sheet was put up.
        """
        super().__init__(current)
        self._backend = backend
        self._held = held
        self._said = ""

    def crumb(self) -> str:
        """What the sheet an account is made on was opened from."""
        return t("Account")

    def rows(self) -> list[tuple[str, str, str]]:
        """The machine's own first, and then every account that CLI has here."""
        found = [one for one in self._held.accounts(self._backend) if one.name]
        if self._backend == "dsh":
            # Only the accounts a turn of it would actually run under. Its driver refuses one
            # made some other way -- dsh is the one backend with no `env` way, so an account
            # claiming one was not made here -- and a row offered here that every turn
            # refuses is a row whose only effect is the failure it leads to. Which ways those
            # are is read off the profile rather than listed, so that one added there is one
            # this list offers without being touched.
            found = [
                one
                for one in found
                if one.way in _DSH_WAYS and one.env.get("DEEPSEEK_API_KEY", "").strip()
            ]
        return [
            (
                "",
                t(_LOCAL),
                (
                    t(
                        "uses the credentials and base URL dsh saved, or "
                        "environment variables"
                    )
                )
                if self._backend == "dsh"
                else t(
                    "uses the API keys litellm reads from this machine's environment"
                )
                if self._backend == "litellm"
                else t("signed in outside Humanize"),
            ),
            *((one.name, one.name, _sets(one)) for one in found),
        ]

    def nothing(self) -> str:
        """Says what came of making one, or where they come from for a CLI that has none."""
        if self._said:
            return self._said
        if self._backend == "dsh" and len(self._rows or []) < 2:  # noqa: PLR2004
            return t(
                "the DeepSeek harness needs an API key: add an "
                "account to save one, or set DEEPSEEK_API_KEY and "
                "open hmz again"
            )
        if len(self._rows or []) > 1:
            return ""
        return t("No account yet.")

    def added(self) -> None:
        """Makes one, which is what the button under the choices is for."""
        self._new()

    @work
    async def _new(self) -> None:
        """Makes an account for this CLI without leaving the question it is chosen in.

        The same form the accounts page opens, less the question it has already answered:
        which backend. What comes of it is what this list is now showing, so a new account is
        chosen straight away -- making one here is choosing it -- and the agent's sheet asks
        its CLI what it runs. Unless its own way in failed, which is said under the list and
        left for whoever is looking to decide about.
        """
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            outcome = await made(showing, self._backend)
        finally:
            self.opened()
        if outcome.why:
            self._said = bad(escape(outcome.why))
        if outcome.provider is None or outcome.status:
            # It may have been made and then failed: look again.
            with contextlib.suppress(*_UNREACHED):
                self._held = await asyncio.to_thread(kept, LOCAL_DAEMON)
        if outcome.provider is None:
            self._rows = None
            self._fill()
            return
        if outcome.status:
            self._said = t(
                "the account {name} was saved, but its sign-in "
                "exited with status {status}",
                name=escape(outcome.provider.name),
                status=outcome.status,
            )
            self._rows = None
            self._fill()
            return
        self.dismiss(outcome.provider.name)


class Catalogue(Picks):
    """Which model one agent runs, out of what its CLI last said it runs as its account.

    The rows are what that CLI said rather than a list written down anywhere: a CLI ships a
    model without asking anybody, and which of them a turn may name is the account's. The row
    below them asks it again, which is what somebody who came here for a model that is not
    in the list wants -- and is the whole reason the row is on this sheet rather than
    somewhere else.
    """

    again = t("Refresh models")

    def __init__(
        self,
        backend: str,
        provider: str,
        models: tuple[Model, ...],
        current: str = "",
    ) -> None:
        """Initializes the choosing.

        Args:
          backend: The CLI whose models these are.
          provider: The account it was asked as, or "" for the machine's own.
          models: What it last said it runs as that account, which is nothing at all for one
            that has never been asked -- and is what asking again here fills.
          current: The model it runs now.
        """
        super().__init__(current)
        self.asked = t("Pick a model of {cli}", cli=backend)
        self.about = t(
            "The model {cli} runs this agent's turns on, and "
            "its reasoning effort. These are the models it "
            "last listed for this account.",
            cli=backend,
        )
        self._backend = backend
        self._provider = provider
        self._models = models
        self._asking = False
        self._said = ""

    @property
    def models(self) -> tuple[Model, ...]:
        """What the CLI last said it runs: what it was opened on, or what checking again found."""
        return self._models

    def rows(self) -> list[tuple[str, str, str]]:
        """Every model that CLI named, and what efforts each of them takes."""
        return [
            (
                one.name,
                one.name,
                ", ".join(one.efforts) + (_DOT + t("swarms") if one.swarms else ""),
            )
            for one in self._models
        ]

    def nothing(self) -> str:
        """What to say where there is no model to say anything else about."""
        if self._asking:
            return t("Asking {harness} for models…", harness=escape(self._backend))
        if self._said:
            return self._said
        if self._models:
            return ""  # narrowed away by what was typed, which the search itself says
        whose = f"{self._backend}@{self._provider}" if self._provider else self._backend
        return t(
            "{name} has listed no models yet; {button} asks it for them",
            name=escape(whose),
            button=t("Refresh models"),
        )

    def asked_again(self) -> None:
        """Asks this CLI what it runs, from the button under the models."""
        self._refresh()

    @work
    async def _refresh(self) -> None:
        """Asks this CLI what it runs as this account, and puts up what it answers.

        Off the event loop, because asking means starting a coding agent -- some of them take
        the better part of a minute over it -- or reaching an endpoint that may not answer at
        all: an interface that stopped redrawing while either ran would be one that looked as
        though it had gone away.
        """
        if not self._backend or self._asking:
            return
        self._asking, self._said = True, ""
        self._fill()
        try:
            found = await _asked_models(self._backend, self._provider)
        except Exception as why:  # noqa: BLE001 -- a CLI that would not answer, however
            # Said under the list rather than raised at whoever opened the sheet: a CLI that
            # is not signed in cannot say what it runs, and the question here still stands.
            self._said = bad(escape(str(why) or type(why).__name__))
            self._asking = False
            self._fill()
            return
        self._asking, self._models = False, found
        self._said = "" if found else t("No models listed")
        self._rows = None
        self.query_one("#choices", OptionList).highlighted = 0
        self._drawn = 0
        self._fill()


#: What a row of the list of nous is put up under when the account it is of has not said
#: what it runs: this, then the CLI and the account either side of :data:`_HALVES`.
_UNASKED = "\x1d"


class Places(Picks):
    """Which nous: the virtual ones written, then every concrete one there is -- one list.

    One list rather than three questions in a row. A concrete nous is a CLI, an account and a
    model together, and somebody looking for one knows it by any of them -- `opus`, `work`,
    `codex` -- which a search of one list finds and a walk of three sheets makes them answer in
    order. An account that has not said what it runs is a row of its own, and choosing it
    asks.
    """

    def __init__(
        self,
        clis: Mapping[str, Any],
        asked: str,
        current: str = "",
        *,
        daemon: str,
        named: Sequence[str] = (),
    ) -> None:
        """Initializes the choosing.

        Args:
          clis: The CLIs installed on the daemon's machine, each account they run as and its
            models, as `flows.backends` answers them.
          asked: What the sheet asks.
          current: The nous in force now, which the tick goes against.
          daemon: The daemon whose CLIs these are, by name: the one an account is asked of.
          named: The virtual nous that may be chosen too, listed first.
        """
        super().__init__(current)
        self.asked = asked
        self.about = t(
            "A concrete nous is a CLI, an account and a model; "
            "a virtual nous is a name for a graph of others. "
            "Search by any of them."
        )
        self._clis = dict(clis)
        self._daemon = daemon
        self._named = tuple(named)
        self._asking = ""
        self._said = ""

    def rows(self) -> list[tuple[str, str, str]]:
        """The virtual nous, then every concrete one by CLI and account, and those not asked."""
        listed = [(one, one, t("Virtual nous")) for one in self._named]
        for cli in sorted(self._clis):
            if _drives(cli) is None:
                continue
            for account in _accounts_of(self._clis, cli):
                name = str(account.get("name") or "")
                # What each account last said it runs, as the daemon keeps it: drawing the
                # list starts no CLI.
                models = account.get("models") or ()
                if not models:
                    whose = f"{cli}@{name}" if name else cli
                    listed.append(
                        (
                            f"{_UNASKED}{cli}{_HALVES}{name}",
                            f"{whose}/…",
                            t(
                                "its models are not listed yet; picking it asks "
                                "for them"
                            ),
                        )
                    )
                    continue
                for model in models:
                    spec = nous_spec(cli, str(model.get("name") or ""), name)
                    listed.append(
                        (spec, spec, ", ".join(map(str, model.get("efforts") or ())))
                    )
        return listed

    def nothing(self) -> str:
        """What came of asking, or that there is nothing to choose."""
        if self._asking:
            return t("Asking {name} for models…", name=escape(self._asking))
        if self._said:
            return self._said
        return "" if self._rows else t("no CLI installed here has a model to offer")

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Answers with the nous, or asks an account that has not said what it runs.

        Args:
          event: What was chosen.
        """
        # All of it answered here: the list's own would answer an account asked with its row.
        event.prevent_default()
        held = str(event.option.id).removeprefix("=")
        if held.startswith(_UNASKED):
            cli, _, account = held.removeprefix(_UNASKED).partition(_HALVES)
            self._asks(cli, account)
            return
        self.dismiss(held)

    @work
    async def _asks(self, cli: str, account: str) -> None:
        """Asks the daemon to ask one account what it runs, and puts up what it said.

        Args:
          cli: The backend.
          account: The account, or "" for the one the daemon's machine is signed into.
        """
        import asyncio

        from rich.text import Text

        if self._asking:
            return
        self._asking, self._said = f"{cli}@{account}" if account else cli, ""
        self._fill()
        why = ""
        try:
            await asyncio.to_thread(
                _rpc,
                self._daemon,
                "accounts.models",
                {"cli": cli, "name": account},
                writes=True,
            )
            said = await asyncio.to_thread(_rpc, self._daemon, "flows.backends")
        except _UNREACHED as failed:
            # As plain words: what a CLI says on its way out is often coloured for a
            # terminal, and escape codes read into markup are markup nobody wrote.
            why = Text.from_ansi(str(failed)).plain.strip() or type(failed).__name__
        else:
            self._clis = dict(said.get("clis") or {})
        runs = any(
            one.get("models")
            for one in _accounts_of(self._clis, cli)
            if one.get("name") == account
        )
        self._asking = ""
        self._said = bad(escape(why)) if why else "" if runs else t("No models listed")
        self._rows = None
        self._fill()


def _accounts_of(clis: Mapping[str, Any], cli: str) -> list[Mapping[str, Any]]:
    """Every account one CLI runs as, as `flows.backends` answers them: its machine's own first.

    Args:
      clis: The CLIs, as `flows.backends` answers them.
      cli: The CLI.
    """
    held: object = clis.get(cli)
    found: object = (
        cast("Mapping[str, Any]", held).get("accounts")
        if isinstance(held, Mapping)
        else None
    )
    rows = cast("list[object]", found) if isinstance(found, list) else []
    return [cast("Mapping[str, Any]", one) for one in rows if isinstance(one, Mapping)]


def _tried(tries: int) -> str:
    """How many times over a failed turn is tried again, as its row says it."""
    return str(tries) if tries else "none"


#: The rows of the nous form, the graph form and the node form, by the id each is put up
#: under. A node of the graph form is its id after :data:`_NODE`, and an edge of the node form
#: its fault class after :data:`_ON`.
_NAME, _CHOOSE, _OF_GRAPH, _THEN = "name", "choose", "graph", "then"
_START, _NODE, _ADD_NODE = "start", "node:", "add"
_ID, _KIND, _USE, _BALANCE, _AMONG, _SPREAD, _ON = (
    "id",
    "kind",
    "use",
    "balance",
    "among",
    "spread",
    "on:",
)

#: The edge a failure with any fault no other edge names follows.
_ANY = "*"

#: An edge to no node, which is the graph failing with that fault: no word, so no node's id.
_NO_EDGE = "—"

#: A balance node that tries every nous it picks among before it fails.
_EVERY = "all"


def _ordered(graph: Graph) -> list[Node]:
    """A graph's nodes in order from its start, each before the nodes its edges go on to."""
    seen: dict[str, Node] = {}

    def visit(at: str) -> None:
        node = graph.node(at)
        if node is None or node.id in seen:
            return
        seen[node.id] = node
        for _, to in node.on:
            visit(to)

    visit(graph.start)
    return [*seen.values(), *(one for one in graph.nodes if one.id not in seen)]


def _node_said(node: Node) -> str:
    """One node as a row says it: its nous, or its strategy and its nous with their weights."""
    if node.use:
        return node.use
    among = ", ".join(f"{name}×{weight}" for name, weight in node.among)
    if node.spread:
        return t(
            "{balance}: {among}, {spread} at most",
            balance=node.balance,
            among=among,
            spread=node.spread,
        )
    return f"{node.balance}: {among}"


def _graph_said(graph: Graph | None) -> str:
    """A graph as a row says it: its nodes in order from the start, or `none`."""
    if graph is None:
        return t("none")
    return " → ".join(_node_said(one) for one in _ordered(graph))


def _nous_said(one: Nous) -> str:
    """One nous as its row says it: which kind, how it is tried again, its graph, its then."""
    tries = (
        t("once")
        if not one.tries
        else t("{n} more goes, {policy}", n=one.tries, policy=one.policy)
    )
    graph = (
        (t("graph {graph}", graph=_graph_said(one.graph)),)
        if one.graph is not None
        else ()
    )
    return _DOT.join(
        (
            t("Virtual") if one.virtual else t("Concrete"),
            tries,
            t("at most {time}", time=_lasting(one.timeout))
            if one.timeout
            else t("no limit"),
            *graph,
            t("then {graph}", graph=_graph_said(one.then)),
        )
    )


def _nous_of(said: Mapping[str, Any]) -> Nous:
    """One nous as `nous.list` answers it.

    Args:
      said: The nous, as the daemon answered it; what this does not know is left alone.

    Raises:
      TypeError: For a graph of a shape this interface cannot read.
    """
    return Nous(
        str(said.get("name") or ""),
        tries=int(said.get("tries") or 0),
        policy=str(said.get("policy") or DEFAULT),
        timeout=float(said.get("timeout") or 0),
        graph=graph_of(said.get("graph")),
        then=graph_of(said.get("then")),
    )


def _renamed(one: Nous, was: str, name: str) -> Nous:
    """One nous with a virtual nous it is or names called by another name."""

    def moved(graph: Graph | None) -> Graph | None:
        if graph is None:
            return None
        return replace(
            graph,
            nodes=tuple(
                replace(
                    node,
                    use=name if node.use == was else node.use,
                    among=tuple(
                        (name if member == was else member, weight)
                        for member, weight in node.among
                    ),
                )
                for node in graph.nodes
            ),
        )

    return replace(
        one,
        name=name if one.name == was else one.name,
        graph=moved(one.graph),
        then=moved(one.then),
    )


#: What a graph is checked as the graph of where the nous it is of has no name a nous could
#: have yet: a word, so a name a virtual nous could have, and said in what is wrong with it.
_UNNAMED = "nous"

#: A name a virtual nous could have, as far as it can be told without the harnesses.
_WORDED = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")

#: How the refusals of nous naming one another end: what the nous written down say of one
#: another, which the nous the page holds unsaved may say otherwise
#: (:func:`hmz.model.nous.loops`).
_AMONG_THEM = (" comes round", ", which is no nous written down")


class _Book:
    """The nous of one daemon as the nous forms are drawn from and checked against.

    One `nous.list` and one `flows.backends`, read off the event loop once as the page opens
    and handed down from form to form: the ways of waiting and picking, the fault classes, the
    CLIs a concrete nous is chosen out of. What a form holds is checked by `nous.check`, as the
    daemon would write it, so that what is refused here is refused there in its words -- but
    for a virtual nous only the page holds yet, which the daemon cannot know of until /settings
    is saved: a nous naming one is kept as written, and the save says what the daemon says.
    """

    def __init__(
        self,
        daemon: str,
        listed: Mapping[str, Any],
        clis: Mapping[str, Any],
        held: Sequence[Nous] = (),
    ) -> None:
        """Holds what was read.

        Args:
          daemon: The daemon, by name.
          listed: What its `nous.list` answered.
          clis: What its `flows.backends` answered as `clis`.
          held: Every nous the page holds, saved or not.
        """
        self.daemon = daemon
        self.clis: Mapping[str, Any] = clis
        self._listed = listed
        self._held = list(held)
        try:
            saved = [_nous_of(one) for one in listed.get("nous") or ()]
        except TypeError:
            saved = []
        #: Whether the page holds the nous otherwise than the daemon has them written.
        self._differs = saved != self._held

    @property
    def default(self) -> str:
        """How a failed turn waits where nobody said."""
        return str(self._listed.get("default") or DEFAULT)

    def policies(self) -> list[tuple[str, str]]:
        """Every way of waiting, by name, with what it is."""
        return _named_abouts(self._listed.get("policies"))

    def strategies(self) -> list[tuple[str, str]]:
        """Every way a balance node picks, by name, with what it picks."""
        return _named_abouts(self._listed.get("strategies"))

    def faults(self) -> list[str]:
        """What a node's edges may be named after: every fault class, and `*` for any."""
        return [str(one) for one in self._listed.get("faults") or ()]

    def check(
        self, one: Nous, others: Sequence[Nous] | None = None
    ) -> tuple[Nous | None, str]:
        """One nous as the daemon would write it, or why it would refuse it.

        Asks the daemon (`nous.check`): called off the event loop. Where the daemon refuses
        it only for what the nous written down say of one another, and the page holds them
        otherwise, it is the nous the page holds that it is checked beside instead.

        Args:
          one: The nous.
          others: Every other nous the page holds, renames made, or None for those it held
            as the book was made.

        Returns:
          The nous, its name and the nous its graphs name spelled as they are written, and ""
          -- or None and why not. One checked beside the nous the page holds comes back as
          it was typed.
        """
        try:
            said = _rpc(
                self.daemon,
                "nous.check",
                {
                    "name": one.name,
                    "tries": one.tries,
                    "policy": one.policy,
                    "timeout": one.timeout,
                    "graph": graph_shown(one.graph),
                    "then": graph_shown(one.then),
                },
            )
        except _UNREACHED as why:
            if not (self._differs and str(why).endswith(_AMONG_THEM)):
                return None, str(why)
            return self._among(one, others)
        listed: list[Mapping[str, Any]] = [
            cast("Mapping[str, Any]", row)
            for row in cast("list[object]", said.get("nous") or [])
            if isinstance(row, Mapping)
        ]
        found = next((row for row in listed if row.get("name") == one.name), None)
        if found is None and listed and one.says():
            # Spelled otherwise than it was typed: the one a write would put last.
            found = listed[-1]
        try:
            return (_nous_of(found) if found is not None else one), ""
        except TypeError as why:
            return None, str(why)

    def _among(
        self, one: Nous, others: Sequence[Nous] | None
    ) -> tuple[Nous | None, str]:
        """One nous checked beside the nous the page holds rather than those written down.

        Args:
          one: The nous.
          others: Every other nous the page holds, or None for those it held.
        """
        held = {
            other.name: other
            for other in (self._held if others is None else others)
            if other.name != one.name
        }
        if one.says():
            held[one.name] = one
        try:
            loops(held)
        except ValueError as why:
            return None, str(why)
        return one, ""

    def graph(
        self, owner: str, graph: Graph, *, then: bool
    ) -> tuple[Graph | None, str]:
        """One graph as the daemon would write it for its nous, or why it would refuse it.

        Called off the event loop.

        Args:
          owner: The nous it is of, which what is wrong with it names, or "" for one not
            named yet.
          graph: The graph.
          then: Whether it is that nous's then rather than its graph.

        Returns:
          The graph, its nous spelled as they are written, and "" -- or None and why not.
        """
        concrete = "/" in owner
        name = owner if concrete or _WORDED.fullmatch(owner) else _UNNAMED
        made, why = self.check(
            Nous(
                name,
                graph=None if concrete else graph,
                then=graph if then or concrete else None,
            )
        )
        if made is None:
            return None, why
        return (made.then if then or concrete else made.graph) or graph, ""


def _named_abouts(said: object) -> list[tuple[str, str]]:
    """Each `{name, about}` of a list the daemon answered, as a pair."""
    rows = cast("list[object]", said) if isinstance(said, list) else []
    return [
        (
            str(cast("dict[str, Any]", one).get("name") or ""),
            str(cast("dict[str, Any]", one).get("about") or ""),
        )
        for one in rows
        if isinstance(one, dict)
    ]


class NousForm(Form["Nous | str"]):
    """Everything about one nous, on one form: its name, how it is tried again, its graphs.

    The name is typed, or chosen from every concrete nous the accounts and installed harnesses
    run, with an effort picked beside it; a name with no `/` is a virtual nous, which has a
    graph. Its tries, wait policy and limit are stepped where they stand, and its graph and its
    then each open the graph form.

    Held until `/settings` is saved, as the rest of the page is. On a virtual nous already
    written the name renames it; taking a nous away is a button beside the one that keeps it.
    """

    def __init__(
        self,
        book: _Book,
        one: Nous | None = None,
        *,
        held: Sequence[Nous] = (),
    ) -> None:
        """Initializes the form on a nous, or on nothing for one being added.

        Args:
          book: The daemon's nous, which a concrete nous is chosen out of and this one is
            checked against.
          one: The nous as the page holds it now, or None to add one.
          held: Every nous the page holds, which this one is checked beside.
        """
        super().__init__()
        self._book = book
        self._unwritten = one is None
        start = one or Nous("", policy=book.default)
        self._from = start.name
        self._renames = start.virtual
        self._others = [other for other in held if other.name != start.name]
        self._graph: Graph | None = start.graph
        self._then: Graph | None = start.then
        self._timeout = start.timeout
        self._typed_in = {
            _NAME: start.name,
            _HOW_MANY: _tried(start.tries),
            _POLICY: start.policy,
            _HOW_LONG: _lasting(start.timeout),
        }

    def _said_name(self) -> str:
        return self._typed_in[_NAME].strip()

    def _concrete(self) -> bool:
        return "/" in self._said_name()

    def _parts(self) -> tuple[str, str, str, str] | None:
        """The concrete nous named: its CLI, model, account and effort, or None for none."""
        if not self._concrete():
            return None
        whose, _, rest = self._said_name().partition("/")
        cli, _, provider = whose.partition("@")
        model, effort = parted(rest)
        if not (cli.strip() and model.strip()):
            return None
        return cli.strip(), model.strip(), provider.strip(), effort.strip()

    def _efforts(self) -> list[str]:
        """The efforts the concrete nous named runs at, `auto` first."""
        parts = self._parts()
        if parts is None:
            return []
        cli, model, provider, effort = parts
        found = next(
            (
                one.get("efforts") or ()
                for account in _accounts_of(self._book.clis, cli)
                if account.get("name") == provider
                for one in account.get("models") or ()
                if one.get("name") == model
            ),
            (),
        )
        return list(
            dict.fromkeys((AUTO, *map(str, found), *((effort,) if effort else ())))
        )

    def asked(self) -> list[Question]:
        """The name, how it is tried again, and its graphs."""
        said = dict(self._book.policies()).get(self._typed_in[_POLICY])
        naming = self._unwritten or self._renames
        return [
            *(
                (
                    Question(
                        _NAME,
                        t("Name"),
                        t(
                            "a concrete nous as "
                            "HARNESS[@ACCOUNT]/MODEL[:EFFORT], or a name for a "
                            "virtual nous"
                        )
                        if self._unwritten
                        else t("renames this virtual nous"),
                        needed=not self._said_name(),
                    ),
                )
                if naming
                else ()
            ),
            *(
                (
                    Question(
                        _CHOOSE,
                        t("Choose"),
                        t(
                            "opens the list of concrete nous the accounts and "
                            "installed CLIs run"
                        ),
                        _OPENS_ONTO,
                    ),
                )
                if self._unwritten
                else ()
            ),
            *(
                (
                    Question(
                        _EFFORT,
                        t("Effort"),
                        t("how hard the model is asked to think"),
                        _STEPS,
                    ),
                )
                if self._unwritten and self._concrete()
                else ()
            ),
            Question(
                _HOW_MANY,
                t("Tries"),
                t("how many more times a turn that fails is tried"),
                _STEPS,
            ),
            Question(
                _POLICY,
                t("Wait"),
                _worded(said)
                if said
                else t("how long is waited between one try and the next"),
                _STEPS,
            ),
            Question(
                _HOW_LONG,
                t("Limit"),
                t("the longest a turn is tried again for"),
                _STEPS,
            ),
            *(
                ()
                if self._concrete()
                else (
                    Question(
                        _OF_GRAPH,
                        t("Graph"),
                        t("what this virtual nous is: nodes tried along their edges"),
                        _OPENS_ONTO,
                        needed=self._graph is None,
                    ),
                )
            ),
            Question(
                _THEN,
                t("Then"),
                t("where a turn goes once its tries are spent, in a new conversation"),
                _OPENS_ONTO,
            ),
        ]

    def shown(self, one: Question) -> str:
        """What a row holds: the effort of the name, a graph in order from its start."""
        if one.held == _CHOOSE:
            return ""
        if one.held == _EFFORT:
            parts = self._parts()
            return (parts[3] if parts else "") or AUTO
        if one.held == _OF_GRAPH:
            return _graph_said(self._graph)
        if one.held == _THEN:
            return _graph_said(self._then)
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The efforts, and the rungs of trying again."""
        if held == _EFFORT:
            return self._efforts()
        if held == _HOW_MANY:
            return [_tried(one) for one in sorted({*_TRIES, self._tries()})]
        if held == _POLICY:
            return [name for name, _ in self._book.policies()]
        if held == _HOW_LONG:
            return [_lasting(one) for one in sorted({*_FOR, self._timeout})]
        return ()

    def _tries(self) -> int:
        said = self._typed_in[_HOW_MANY]
        return int(said) if said.isdigit() else 0

    def stepped(self, held: str) -> None:
        """Writes an effort picked into the name, which is where an effort is kept."""
        if held != _EFFORT:
            return
        picked = self._typed_in.pop(_EFFORT)
        parts = self._parts()
        if parts is not None:
            cli, model, provider, _ = parts
            self._typed_in[_NAME] = nous_spec(cli, model, provider, picked)

    def beside(self) -> list[Action]:
        """Taking it away, for a nous already written."""
        if self._unwritten:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this nous once the settings are saved"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does, which is hold it."""
        return t("keeps this nous, written once /settings is saved")

    def opens(self, held: str) -> None:
        """Opens the list of concrete nous, or the graph form on its graph or its then."""
        self._chooses(held)

    @work
    async def _chooses(self, held: str) -> None:
        """Asks which nous, or what graph, and holds the answer.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        showing = self._interface()
        try:
            if held == _CHOOSE:
                chosen: object = await showing.push_screen_wait(
                    Places(
                        self._book.clis,
                        t("Pick a concrete nous"),
                        self._said_name(),
                        daemon=self._book.daemon,
                    )
                )
            else:
                chosen = await showing.push_screen_wait(
                    GraphForm(
                        self._book,
                        self._graph if held == _OF_GRAPH else self._then,
                        owner=self._said_name(),
                        named=[
                            one.name
                            for one in self._others
                            if one.virtual and one.name != self._said_name()
                        ],
                        then=held == _THEN,
                    )
                )
        finally:
            self.opened()
        if chosen is None:
            return
        if held == _CHOOSE:
            self._typed_in[_NAME] = str(chosen)
        else:
            graph = None if isinstance(chosen, str) else chosen
            if held == _OF_GRAPH:
                self._graph = graph
            else:
                self._then = graph
        self._wrong = ""
        self.changed()
        self.kept(held)
        self._fill()

    def _ask(self) -> None:
        """Says which nous this is, and what a nous is."""
        self.query_one("#asked", Label).update(
            t("New nous") if self._unwritten else escape(self._from)
        )
        self.query_one("#about", Label).update(
            t(
                "What an agent thinks with: a concrete nous, or a "
                "virtual one that stands for a graph. A turn that "
                "fails is tried again as it says, then goes to its "
                "then."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the nous, once it is one the daemon would take."""
        name = self._said_name()
        made = Nous(
            name,
            self._tries(),
            self._typed_in[_POLICY],
            next(
                (one for one in _FOR if _lasting(one) == self._typed_in[_HOW_LONG]),
                self._timeout,
            ),
            None if self._concrete() else self._graph,
            self._then,
        )
        self._wrong = ""
        if not name:
            self._wrong = t("A name is needed.")
        elif self._renames and self._concrete():
            self._wrong = t(
                "{name} is written as a concrete nous, so it "
                "cannot name a virtual one.",
                name=repr(name),
            )
        if self._wrong:
            self._fill()
            return
        self._checks(made)

    @work(exclusive=True)
    async def _checks(self, made: Nous) -> None:
        """Asks the daemon whether it would take the nous, and answers with it if it would.

        Args:
          made: The nous as the form holds it.
        """
        import asyncio

        others = self._others
        if self._renames and made.name != self._from:
            others = [_renamed(one, self._from, made.name) for one in others]
        checked, self._wrong = await asyncio.to_thread(self._book.check, made, others)
        if checked is None:
            pass
        elif checked.name in {one.name for one in others}:
            self._wrong = t("{name} is there already.", name=checked.name)
        elif not checked.says():
            self._wrong = t(
                "{name} says nothing; give it more tries or a then.", name=checked.name
            )
        if self._wrong or checked is None:
            self._fill()
            return
        self.dismiss(checked)


class GraphForm(Form["Graph | str"]):
    """One graph, on one form: its start node, a row per node, and a row to add one.

    A node opens the node form, which changes it or takes it away; taking one away takes the
    edges to it with it. A graph with no nodes is no graph -- a then that goes nowhere.
    """

    def __init__(
        self,
        book: _Book,
        graph: Graph | None,
        *,
        owner: str,
        named: Sequence[str] = (),
        then: bool = False,
    ) -> None:
        """Initializes the form on a graph, or on none.

        Args:
          book: The daemon's nous, which a node's nous is chosen out of and the graph is
            checked against.
          graph: The graph, or None for none yet.
          owner: The nous it is of, which what is wrong with it names, or "" for one not
            named yet.
          named: The virtual nous a node may use.
          then: Whether it is a then, which may be taken away.
        """
        super().__init__()
        self._book = book
        self._owner = owner
        self._named = tuple(named)
        self._is_then = then
        self._graph_nodes: list[Node] = list(graph.nodes) if graph is not None else []
        self._typed_in = {_START: graph.start if graph is not None else ""}

    def _ids(self) -> list[str]:
        return [one.id for one in self._graph_nodes]

    def asked(self) -> list[Question]:
        """The start, a row per node, and one to add another."""
        return [
            *(
                (
                    Question(
                        _START,
                        t("Start"),
                        t("the node a turn is taken at first"),
                        _STEPS,
                    ),
                )
                if self._graph_nodes
                else ()
            ),
            *(
                Question(f"{_NODE}{one.id}", one.id, _edges_said(one), _OPENS_ONTO)
                for one in self._graph_nodes
            ),
            Question(
                _ADD_NODE,
                t("Add node"),
                t(
                    "a use node naming one nous, or a balance node "
                    "picking among several"
                ),
                _OPENS_ONTO,
                needed=not self._graph_nodes,
            ),
        ]

    def shown(self, one: Question) -> str:
        """What a node is, as the page says it."""
        if one.held.startswith(_NODE):
            node = next(
                (n for n in self._graph_nodes if n.id == one.held.removeprefix(_NODE)),
                None,
            )
            return _node_said(node) if node is not None else ""
        if one.held == _ADD_NODE:
            return ""
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The nodes, for the start."""
        return self._ids() if held == _START else ()

    def beside(self) -> list[Action]:
        """Taking a then away, where there is one."""
        if not (self._is_then and self._graph_nodes):
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes the then: a turn goes nowhere once its tries are spent"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("keeps this graph on the nous form")

    def opens(self, held: str) -> None:
        """Opens the node form on a node, or on a node to add."""
        self._edits(held)

    @work
    async def _edits(self, held: str) -> None:
        """Asks what one node is, and holds it, its edges following a new id.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        was = next(
            (one for one in self._graph_nodes if f"{_NODE}{one.id}" == held), None
        )
        try:
            chosen = await self._interface().push_screen_wait(
                NodeForm(
                    self._book,
                    was,
                    taken=[one for one in self._ids() if was is None or one != was.id],
                    named=self._named,
                    owner=self._owner,
                    then=self._is_then,
                )
            )
        finally:
            self.opened()
        if chosen is None or chosen == was:
            return
        start = self._typed_in[_START]
        if isinstance(chosen, str):
            if was is None:
                return
            gone = was.id
            self._graph_nodes = [
                replace(one, on=tuple((f, to) for f, to in one.on if to != gone))
                for one in self._graph_nodes
                if one.id != gone
            ]
            if start == gone:
                start = self._graph_nodes[0].id if self._graph_nodes else ""
            held = _ADD_NODE
        elif was is None:
            self._graph_nodes.append(chosen)
            start = start or chosen.id
            held = f"{_NODE}{chosen.id}"
        else:
            self._graph_nodes = [
                chosen
                if one.id == was.id
                else replace(
                    one,
                    on=tuple(
                        (f, chosen.id if to == was.id else to) for f, to in one.on
                    ),
                )
                for one in self._graph_nodes
            ]
            start = chosen.id if start == was.id else start
            held = f"{_NODE}{chosen.id}"
        self._typed_in[_START], self._wrong = start, ""
        self.changed()
        self.kept(held)
        self._fill()

    def _ask(self) -> None:
        """Says whose graph this is, and what one is."""
        self.query_one("#asked", Label).update(
            f"{escape(self._owner or t('this nous'))}: "
            f"{t('Then') if self._is_then else t('Graph')}"
        )
        self.query_one("#about", Label).update(
            t(
                "A turn starts at the start node. A node that "
                "fails follows the edge named after its fault, or "
                "else its * edge; with neither, the graph fails."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the graph, once the daemon would take it; with none for no nodes."""
        if not self._graph_nodes:
            self.dismiss(_TAKES_AWAY)
            return
        self._checks(Graph(self._typed_in[_START], tuple(self._graph_nodes)))

    @work(exclusive=True)
    async def _checks(self, graph: Graph) -> None:
        """Asks the daemon whether it would take the graph, and answers with it if it would.

        Args:
          graph: The graph as the form holds it.
        """
        import asyncio

        made, self._wrong = await asyncio.to_thread(
            partial(self._book.graph, self._owner, graph, then=self._is_then)
        )
        if made is None:
            self._fill()
            return
        self.dismiss(made)


def _edges_said(node: Node) -> str:
    """Where a node's failures go, as its row on the graph form says it."""
    if not node.on:
        return t("a node with no edges: a failure here fails the graph")
    return ", ".join(f"{fault} → {to}" for fault, to in node.on)


class NodeForm(Form["Node | str"]):
    """One node of a graph: its id, its kind and what it takes the turn at, and its edges.

    A use node names one nous, typed or chosen; a balance node a strategy, the nous it picks
    among each with a weight, written `NOUS WEIGHT` apart by commas, and its spread. An edge
    apiece for each fault class and for `*`, each to another node or to none.
    """

    def __init__(
        self,
        book: _Book,
        node: Node | None,
        *,
        taken: Sequence[str],
        named: Sequence[str] = (),
        owner: str = "",
        then: bool = False,
    ) -> None:
        """Initializes the form on a node, or on a new one.

        Args:
          book: The daemon's nous, which its nous is chosen out of and it is checked against.
          node: The node, or None for one being added.
          taken: The ids of the graph's other nodes, which its edges may go to.
          named: The virtual nous it may use.
          owner: The nous whose graph it is a node of, or "" for one not named yet.
          then: Whether that graph is the nous's then.
        """
        super().__init__()
        self._book = book
        self._owner = owner
        self._is_then = then
        self._unwritten = node is None
        self._taken = list(taken)
        self._named = tuple(named)
        free = next(
            f"n{at}" for at in range(1, len(taken) + 2) if f"n{at}" not in taken
        )
        start = node or Node(free)
        edges = dict(start.on)
        self._faults = book.faults()
        strategies = [name for name, _ in book.strategies()]
        self._typed_in = {
            _ID: start.id,
            _KIND: _BALANCE if start.balance else _USE,
            _USE: start.use,
            _BALANCE: start.balance or next(iter(strategies), ""),
            _AMONG: ", ".join(f"{name} {weight}" for name, weight in start.among),
            _SPREAD: str(start.spread) if start.spread else _EVERY,
            **{f"{_ON}{fault}": edges.get(fault, _NO_EDGE) for fault in self._faults},
        }

    def _balances(self) -> bool:
        return self._typed_in[_KIND] == _BALANCE

    def asked(self) -> list[Question]:
        """Its id and kind, what it takes the turn at, and an edge per fault class."""
        balances = self._balances()
        strategy = next(
            (
                _worded(about)
                for name, about in self._book.strategies()
                if name == self._typed_in[_BALANCE]
            ),
            t("how a balance node picks among its nous"),
        )
        what = (
            [
                Question(_BALANCE, t("Strategy"), strategy, _STEPS),
                Question(
                    _AMONG,
                    t("Among"),
                    t("nous with their weights, as claude/opus 2, codex/gpt-5 1"),
                    needed=not self._typed_in[_AMONG].strip(),
                ),
                Question(
                    _CHOOSE,
                    t("Choose"),
                    t("adds a nous to pick among, at weight 1"),
                    _OPENS_ONTO,
                ),
                Question(
                    _SPREAD,
                    t("Spread"),
                    t("how many of them are tried before the node fails"),
                    _STEPS,
                ),
            ]
            if balances
            else [
                Question(
                    _USE,
                    t("Nous"),
                    t("the nous the node takes the turn at, concrete or virtual"),
                    needed=not self._typed_in[_USE].strip(),
                ),
                Question(
                    _CHOOSE,
                    t("Choose"),
                    t("opens the list the nous it uses is picked from"),
                    _OPENS_ONTO,
                ),
            ]
        )
        edges = (
            [
                Question(
                    f"{_ON}{fault}",
                    t("On {fault}", fault=fault),
                    t("where a failure no other edge names goes")
                    if fault == _ANY
                    else t("where a failure of the fault {fault} goes", fault=fault),
                    _STEPS,
                )
                for fault in self._faults
            ]
            if self._taken
            else []
        )
        return [
            Question(
                _ID,
                t("Node id"),
                t("what the edges call the node"),
                needed=not self._typed_in[_ID],
            ),
            Question(
                _KIND,
                t("Kind"),
                t("use: one nous; balance: one of several, picked by a strategy"),
                _STEPS,
            ),
            *what,
            *edges,
        ]

    def shown(self, one: Question) -> str:
        """What a row holds; choosing holds nothing."""
        return "" if one.held == _CHOOSE else super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The kinds, the strategies, the spreads, and the nodes an edge may go to."""
        if held == _KIND:
            return (_USE, _BALANCE)
        if held == _BALANCE:
            return [name for name, _ in self._book.strategies()]
        if held == _SPREAD:
            most = max(len(self._among()), 1)
            return [_EVERY, *(str(at) for at in range(1, most + 1))]
        if held.startswith(_ON):
            return [_NO_EDGE, *self._taken]
        return ()

    def means(self, held: str, value: str) -> str:
        """What a strategy does, said beside it."""
        if held == _BALANCE:
            return next(
                (
                    _worded(about)
                    for name, about in self._book.strategies()
                    if name == value
                ),
                "",
            )
        if held.startswith(_ON) and value == _NO_EDGE:
            return t("with no edge for a fault, the graph fails")
        return ""

    def note(self) -> str:
        """That edges need another node to go to."""
        return "" if self._taken else t("add another node to give this one edges")

    def _among(self) -> list[tuple[str, int]]:
        """The nous it picks among, each with its weight, as written."""
        found: list[tuple[str, int]] = []
        for piece in self._typed_in[_AMONG].split(","):
            said = piece.strip()
            if not said:
                continue
            name, _, weight = said.rpartition(" ")
            if name.strip() and weight.isdigit():
                found.append((name.strip(), int(weight)))
            else:
                found.append((said, 1))
        return found

    def opens(self, held: str) -> None:
        """Opens the list of nous to choose one from."""
        self._chooses(held)

    @work
    async def _chooses(self, held: str) -> None:
        """Asks which nous, and uses it, or adds it to those picked among.

        Args:
          held: The row opened.
        """
        if self.opening():
            return
        try:
            chosen = await self._interface().push_screen_wait(
                Places(
                    self._book.clis,
                    t("Pick a nous"),
                    "" if self._balances() else self._typed_in[_USE],
                    daemon=self._book.daemon,
                    named=self._named,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        if self._balances():
            among = self._typed_in[_AMONG].strip()
            self._typed_in[_AMONG] = f"{among}, {chosen} 1" if among else f"{chosen} 1"
        else:
            self._typed_in[_USE] = chosen
        self._wrong = ""
        self.changed()
        self.kept(held)
        self._fill()

    def done_about(self) -> str:
        """What answering it does."""
        return t("keeps this node on the graph form")

    def beside(self) -> list[Action]:
        """Taking it away, for a node already on the graph."""
        if self._unwritten:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this node and the edges to it"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def _ask(self) -> None:
        """Says which node this is."""
        self.query_one("#asked", Label).update(
            t("Add node") if self._unwritten else escape(self._typed_in[_ID])
        )
        self.query_one("#about", Label).update(
            t(
                "A use node takes the turn at one nous; a balance "
                "node picks one of several and moves to another "
                "when it fails, until as many as its spread have "
                "failed."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the node, once it holds together."""
        id_ = self._typed_in[_ID].strip()
        on = tuple(
            (fault, to)
            for fault in self._faults
            if (to := self._typed_in[f"{_ON}{fault}"]) != _NO_EDGE
        )
        spread = self._typed_in[_SPREAD]
        node = (
            Node(
                id_,
                balance=self._typed_in[_BALANCE],
                among=tuple(self._among()),
                spread=int(spread) if spread.isdigit() else 0,
                on=on,
            )
            if self._balances()
            else Node(id_, use=self._typed_in[_USE].strip(), on=on)
        )
        if id_ in self._taken:
            self._wrong = t("{name} is there already.", name=id_)
            self._fill()
            return
        self._wrong = ""
        self._checks(node)

    @work(exclusive=True)
    async def _checks(self, node: Node) -> None:
        """Asks the daemon whether it would take the node, and answers with it if it would.

        Checked alone, its edges left off: they go to nodes only the graph has.

        Args:
          node: The node as the form holds it.
        """
        import asyncio

        made, self._wrong = await asyncio.to_thread(
            partial(
                self._book.graph,
                self._owner,
                Graph(node.id, (replace(node, on=()),)),
                then=self._is_then,
            )
        )
        if made is None:
            self._fill()
            return
        self.dismiss(replace(made.nodes[0], on=node.on))


class NousPage(Pages):
    """The nous page of `/settings`: what agents think with, and where a turn goes from each.

    A row per nous written down, concrete or virtual, saying how a failed turn is tried again
    there and the graphs it goes along. Held until the menu is saved, renames and removals
    included, and written as the settings write a nous: one at a time, each checked.
    """

    #: What the page says it is.
    NOUS_ABOUT = t(
        "What agents think with. A concrete nous is "
        "HARNESS[@ACCOUNT]/MODEL[:EFFORT]; a virtual nous "
        "is a name for a graph of others. A turn that "
        "fails is tried again as the nous says, then goes "
        "to its then."
    )

    #: The daemon whose nous these are, by name: what every one is read from and written
    #: to, which the menu aims.
    _target: str

    def __init__(self) -> None:
        """Holds no nous until the menu reads them."""
        super().__init__()
        #: The nous, held until the menu is saved, and as they were read.
        self._nous: list[Nous] = []
        self._nous_was: list[Nous] = []
        #: The virtual nous renamed, in order, from and to.
        self._moves: list[tuple[str, str]] = []
        #: What the daemon's `nous.list` answered, and its `flows.backends` as `clis`: what
        #: the forms are drawn from, read with the nous.
        self._nous_listed: dict[str, Any] = {}
        self._nous_clis: dict[str, Any] = {}
        #: Whether the nous have been read, before which none is opened.
        self._nous_read = False

    def _read_nous(self) -> None:
        """Asks the daemon for every nous written down, and the CLIs its machine runs.

        Off the event loop: it is two calls of a daemon, perhaps another machine's.
        """
        target = self._target
        listed: dict[str, Any]
        held: list[Nous]
        try:
            listed = _rpc(target, "nous.list")
            # A graph of a shape this interface cannot read is said, as a daemon not reached.
            held = [_nous_of(one) for one in listed.get("nous") or ()]
        except (*_UNREACHED, TypeError) as why:
            listed, held = {}, []
            self._tell(_NOUS, bad(escape(str(why))))
        try:
            clis = dict(_rpc(target, "flows.backends").get("clis") or {})
        except _UNREACHED:
            # Nothing to choose a concrete nous out of: one is still typed.
            clis = {}
        if target != self._target:
            return  # aimed elsewhere meanwhile, which is read in its turn
        # All at once, as it was read: a page drawn meanwhile draws the nous read before.
        self._nous, self._nous_was, self._moves = held, list(held), []
        self._nous_listed, self._nous_clis = dict(listed), clis
        self._nous_read = bool(listed)

    @work(group="nous")
    async def _reads_nous(self) -> None:
        """Reads the nous off the event loop, and puts the page up again once they are."""
        import asyncio

        await asyncio.to_thread(self._read_nous)
        self._fill()
        # Onto the list once it is read, from the buttons an empty one had the focus on.
        if not isinstance(self.focused, (OptionList, Input)):
            self._settles_focus()

    def _written(self) -> list[str]:
        """The nous the daemon has written down now, by name."""
        listed = _rpc(self._target, "nous.list")
        return [str(one.get("name") or "") for one in listed.get("nous") or ()]

    def _nous_actions(self) -> list[Action]:
        """What is done about the nous: adding one, searching them, and saving."""
        return [
            Action(
                _ACT_ADD,
                t("Add nous"),
                t("adds a concrete nous, or a virtual one"),
                lambda: self._writes_nous(None),
            ),
            self._searches(),
            self._saves_all(),
        ]

    def _fill_nous(self) -> None:
        """Puts every nous up, each saying what it is and where its turns go."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        rows = [(one.name, _nous_said(one)) for one in self._nous]
        rows = [row for row in rows if self.fits(*row)]
        landing = self._lands([name for name, _ in rows])
        self._put(
            listing,
            [
                Option(
                    self._row(seen, name, said, here=name == landing, inforce=False),
                    id=f"={name}",
                )
                for seen, (name, said) in enumerate(rows)
            ],
            landing,
        )
        self._drawn = listing.highlighted
        said = self._said or ("" if rows else t("No nous yet."))
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Edit")), Key("esc", t("Close")))

    def _took_nous(self, named: str) -> None:
        """Opens the form of the nous chosen.

        Args:
          named: The row chosen, by its id.
        """
        one = next((one for one in self._nous if one.name == named), None)
        if one is not None:
            self._writes_nous(one)

    @work
    async def _writes_nous(self, one: Nous | None) -> None:
        """Asks what one nous is, on one form, and holds what it says.

        Args:
          one: The nous as it is held now, or None for one being added.
        """
        if not self._nous_read or self.opening():
            return
        book = _Book(self._target, self._nous_listed, self._nous_clis, self._nous)
        try:
            chosen = await self._interface().push_screen_wait(
                NousForm(book, one, held=self._nous)
            )
        finally:
            self.opened()
        if chosen is None or chosen == one:
            return
        if isinstance(chosen, str):
            if chosen == _TAKES_AWAY and one is not None:
                self._drops_nous(one.name)
            return
        names = [held.name for held in self._nous]
        at = names.index(one.name) if one is not None else len(names)
        if one is not None and chosen.name != one.name:
            self._moves.append((one.name, chosen.name))
            self._nous = [_renamed(held, one.name, chosen.name) for held in self._nous]
        self._nous[at : at + 1] = [chosen]
        self._aim, self._said = chosen.name, ""
        self.changed()
        self._fill()

    def _drops_nous(self, name: str) -> None:
        """Holds one nous taken away, unless it is a virtual one another names.

        Args:
          name: The nous.
        """
        naming = next(
            (
                one.name
                for one in self._nous
                if "/" not in name and one.name != name and name in names_of(one)
            ),
            None,
        )
        if naming is not None:
            self._said = bad(
                escape(
                    t("The nous {naming} still names {name}.", naming=naming, name=name)
                )
            )
        else:
            self._nous = [one for one in self._nous if one.name != name]
            self._said = iffy(t("{name} is removed when saved", name=escape(name)))
            self.changed()
        self._fill()

    def _applies_nous(self, told: list[str]) -> None:
        """Writes down every nous that was changed, renamed or taken away, and says so.

        One at a time, as the settings take them, and each checked as it is written: a nous
        naming a virtual one not written yet is written once that one is.

        Args:
          told: What the transcript is to say, which this adds to.
        """
        if self._nous == self._nous_was:
            return
        try:
            written = self._written()
        except _UNREACHED as why:
            told.append(f"hmz: {escape(str(why))}")
            return
        for was, name in self._moves:
            if was not in written:
                continue  # never written, so written below under its new name
            try:
                written = self._nous_call("nous.rename", {"name": was, "to": name})
            except _UNREACHED as why:
                told.append(f"hmz: {escape(str(why))}")
            else:
                told.append(
                    "[dim]"
                    + t("{was} is now {name}", was=escape(was), name=escape(name))
                    + "[/dim]"
                )
        before = {one.name: one for one in self._nous_was}
        held = {one.name: one for one in self._nous}
        left: list[tuple[str, Nous | None]] = [
            (name, one) for name, one in held.items() if before.get(name) != one
        ]
        left += [(name, None) for name in written if name not in held]
        while left:
            failed: list[tuple[str, Nous | None, Exception]] = []
            for name, one in left:
                try:
                    if one is None:
                        self._nous_call("nous.clear", {"name": name})
                    else:
                        self._nous_call(
                            "nous.set",
                            {
                                "name": one.name,
                                "tries": one.tries,
                                "policy": one.policy,
                                "timeout": one.timeout,
                                "graph": graph_shown(one.graph),
                                "then": graph_shown(one.then),
                            },
                        )
                except _UNREACHED as why:
                    failed.append((name, one, why))
                else:
                    told.append(
                        "[dim]" + t("{name} removed", name=escape(name)) + "[/dim]"
                        if one is None
                        else f"[dim]{escape(name)}: {escape(_nous_said(one))}[/dim]"
                    )
            if len(failed) == len(left):
                told.extend(f"hmz: {escape(str(why))}" for _, _, why in failed)
                break
            left = [(name, one) for name, one, _ in failed]

    def _nous_call(self, method: str, params: Mapping[str, Any]) -> list[str]:
        """Writes to the daemon's nous, answering the ones written down afterwards, by name.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
        """
        listed = _rpc(self._target, method, params, writes=True)
        return [str(one.get("name") or "") for one in listed.get("nous") or ()]


#: When an epic is backed up without anybody asking, by the word settings keeps each under:
#: what each is called on a row. Every N minutes is a row of minutes rather than a switch.
_POLICIES = {
    "session": t("On session close"),
    "interval": t("Every N minutes"),
    "end": t("On epic end"),
}

#: How many minutes apart Every N minutes may back a running epic up, picked from.
_MINUTES = (5, 10, 15, 30, 60, 120)

#: The rows of a backup target's form that are not policies.
_NAMED, _URL, _BRANCH, _DEFAULT = "name", "url", "branch", "default"

#: What a target may be called, as settings takes it: one short word, a directory and a flag.
_ONE_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


def _minutes(every: int) -> str:
    """How many minutes apart, as the Every N minutes row says it."""
    return t("{n} minutes", n=every)


class Repo(NamedTuple):
    """One backup target, as `/settings` holds it until it is saved.

    Attributes:
      name: What it is called.
      url: Where it is, as git reaches it.
      branch: The branch epics are committed to.
      policies: When an epic is backed up there without anybody asking.
      every: How many minutes apart `interval` backs a running epic up.
      default: Whether a new epic is backed up there unless it is told otherwise.
    """

    name: str
    url: str
    branch: str = "main"
    policies: tuple[str, ...] = ()
    every: int = 30
    default: bool = False


def _when_backed(repo: Repo) -> str:
    """When an epic is backed up to one target, as the one line a row has room for."""
    said = [
        t("Every {n} minutes", n=repo.every) if one == "interval" else t(label)
        for one, label in _POLICIES.items()
        if one in repo.policies
    ]
    return ", ".join(said) or t("Manual")


class Backing(Form["Repo | str"]):
    """Everything about one backup target, on one form: where it is, and when it is used.

    Held until `/settings` is saved, as the rest of the page is. On a target already written,
    taking it away is a row of its own above the one that keeps it.
    """

    def __init__(self, repo: Repo | None = None, *, taken: frozenset[str]) -> None:
        """Initializes the form on a target, or on nothing for one being added.

        Args:
          repo: The target as it is held now, or None to add one.
          taken: What the other targets are called, which this one may not be.
        """
        super().__init__()
        self._unwritten = repo is None
        held = repo or Repo("", "")
        self._taken = taken
        #: How many minutes apart, kept while Every N minutes is off.
        self._every = held.every
        self._typed_in = {
            _NAMED: held.name,
            _URL: held.url,
            _BRANCH: held.branch,
            **{
                one: (_minutes(held.every) if one in held.policies else _NO)
                if one == "interval"
                else (_YES if one in held.policies else _NO)
                for one in _POLICIES
            },
            _DEFAULT: _YES if held.default else _NO,
        }

    def asked(self) -> list[Question]:
        """Where it is, then when an epic goes there."""
        return [
            Question(
                _NAMED,
                t("Name"),
                t("one short word, as --backup takes it"),
                needed=not self._typed_in[_NAMED],
            ),
            Question(
                _URL,
                t("URL"),
                t("the repository, reached with your own git"),
                needed=not self._typed_in[_URL],
            ),
            Question(_BRANCH, t("Branch"), t("the branch epics are committed to")),
            Question(
                "session",
                t(_POLICIES["session"]),
                t("backs an epic up as each of its sessions ends"),
                _STEPS,
            ),
            Question(
                "interval",
                t(_POLICIES["interval"]),
                t("backs an epic up this often while it runs"),
                _STEPS,
            ),
            Question(
                "end", t(_POLICIES["end"]), t("backs an epic up once it ends"), _STEPS
            ),
            Question(
                _DEFAULT,
                t("Default"),
                t("new epics are backed up here unless told otherwise"),
                _STEPS,
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off, and how many minutes apart."""
        if held == "interval":
            every = sorted({*_MINUTES, self._every})
            return [_NO, *(_minutes(one) for one in every)]
        return (_YES, _NO) if held in (*_POLICIES, _DEFAULT) else ()

    def beside(self) -> list[Action]:
        """Taking it away, for a target already written."""
        if self._unwritten:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this backup target once the settings are saved"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does, which is hold it."""
        return t("keeps this backup target, written once /settings is saved")

    def _ask(self) -> None:
        """Says which target this is, and what one is."""
        self.query_one("#asked", Label).update(
            t("New target") if self._unwritten else escape(self._typed_in[_NAMED])
        )
        self.query_one("#about", Label).update(
            t(
                "A repository epics are copied to, one commit a "
                "backup, pushed with your own git. With no policy "
                "on, only when you ask."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the target, once it is named and has somewhere to go."""
        self._wrong = ""
        name = self._typed_in[_NAMED].strip()
        url = self._typed_in[_URL].strip()
        if not _ONE_WORD.fullmatch(name):
            self._wrong = t(
                "A backup target's name is one short word of letters, digits, - and _."
            )
        elif name in self._taken:
            self._wrong = t("{name} is there already.", name=name)
        elif not url:
            self._wrong = t("{what} still has to be filled in.", what=t("URL"))
        if self._wrong:
            self._fill()
            return
        every = self._typed_in["interval"]
        self.dismiss(
            Repo(
                name,
                url,
                self._typed_in[_BRANCH].strip() or "main",
                tuple(one for one in _POLICIES if self._typed_in[one] != _NO),
                int(every.split()[0]) if every != _NO else self._every,
                self._typed_in[_DEFAULT] == _YES,
            )
        )


class Targets(Form[tuple[str, ...]]):
    """Which backup targets one epic goes to: a switch per target, on for each it goes to."""

    def __init__(self, chosen: Sequence[str], targets: Mapping[str, str]) -> None:
        """Initializes the form on the targets switched on now.

        Args:
          chosen: The targets switched on, by name.
          targets: Every target there is, each where it is with nothing signed into it, by
            name in the order settings lists them -- as `settings.get` answers them.
        """
        super().__init__()
        self._targets = dict(targets)
        self._typed_in = {one: _YES if one in chosen else _NO for one in self._targets}

    def asked(self) -> list[Question]:
        """A switch per target."""
        return [
            Question(name, name, url, _STEPS) for name, url in self._targets.items()
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off."""
        del held
        return (_YES, _NO)

    def done_about(self) -> str:
        """What answering it does, which is hold it."""
        return t("backs each epic up to the targets switched on")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Backup"))
        self.query_one("#about", Label).update(
            t(
                "Where each epic of this flow here is backed up, "
                "as each target's policies say, remembered with "
                "its budget. Targets are added on the Backup page "
                "of /settings."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the targets switched on, in the order settings lists them."""
        self.dismiss(tuple(one for one, said in self._typed_in.items() if said == _YES))


class Backups(Pages):
    """The backup page of `/settings`: the repositories epics are backed up to.

    Each target says where it is and when an epic is backed up there without anybody asking;
    the ones marked default are where a new epic goes unless it is told otherwise. Held until
    the menu is saved, and written all at once, as settings writes them.
    """

    #: What the page says it is.
    BACKUP_ABOUT = t(
        "Repositories epics are backed up to, with your "
        "own git. A new epic goes to the ones marked ✔ "
        "unless told otherwise."
    )

    #: The daemon whose targets these are, by name, which the menu sets.
    _target: str

    def __init__(self) -> None:
        """Holds no targets until the menu reads them."""
        super().__init__()
        #: The targets, held until the menu is saved, and as they were read.
        self._repos: list[Repo] = []
        self._repos_was: list[Repo] = []

    def _read_backups(self, backup: Mapping[str, Any] | None = None) -> None:
        """Reads the targets, and which of them are defaults, as the daemon answers them.

        Args:
          backup: What `settings.get` answered as `backup`, or None to ask for it.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
            refused it, saying why.
        """
        if backup is None:
            backup = cast(
                "Mapping[str, Any]", _rpc(self._target, "settings.get")["backup"]
            )
        defaults = set(backup.get("defaults") or ())
        self._repos = [
            Repo(
                str(one["name"]),
                str(one.get("url") or ""),
                str(one.get("branch") or "main"),
                tuple(one.get("policies") or ()),
                int(one.get("every") or 30),
                default=one["name"] in defaults,
            )
            for one in cast("list[dict[str, Any]]", backup.get("targets") or [])
        ]
        self._repos_was = list(self._repos)

    def _backup_actions(self) -> list[Action]:
        """What is done about the targets: adding one, downloading, searching, and saving.

        Downloading from the targets saved, which are the ones there is anything in.
        """
        downloads = (
            [
                Action(
                    _ACT_DOWNLOAD,
                    t("Download…"),
                    t("brings an epic a backup target holds onto this machine"),
                    self._downloads,
                )
            ]
            # Local's targets alone: what is downloaded lands on this machine.
            if self._repos_was and self._target == LOCAL_DAEMON
            else []
        )
        return [
            Action(
                _ACT_ADD,
                t("Add target"),
                t("adds a repository to back epics up to"),
                lambda: self._writes_backup(None),
            ),
            *downloads,
            self._searches(),
            self._saves_all(),
        ]

    @work
    async def _downloads(self) -> None:
        """Lists what the saved targets hold, to download one from, and says what it did."""
        from .stored import Stored

        if self.opening():
            return
        try:
            told = await self._interface().push_screen_wait(
                Stored([one.name for one in self._repos_was])
            )
        finally:
            self.opened()
        if told:
            self._told.extend(told)
            self._said = told[-1]
            self._fill()

    def _fill_backups(self) -> None:
        """Puts the targets up, each saying where it is and when it is used."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        # The daemon answers each URL struck already; one typed here since is held whole
        # until the settings are saved, and is drawn no less struck for it.
        rows = [
            (one, f"{plain(one.url)}{_DOT}{one.branch}{_DOT}{_when_backed(one)}")
            for one in self._repos
        ]
        rows = [row for row in rows if self.fits(row[0].name, row[1])]
        landing = self._lands([one.name for one, _ in rows])
        self._put(
            listing,
            [
                Option(
                    self._row(
                        seen,
                        one.name,
                        about,
                        here=one.name == landing,
                        inforce=one.default,
                    ),
                    id=f"={one.name}",
                )
                for seen, (one, about) in enumerate(rows)
            ],
            landing,
        )
        self._drawn = listing.highlighted
        said = self._said or ("" if rows else t("No backup target yet."))
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Edit")), Key("esc", t("Close")))

    def _took_backup(self, named: str) -> None:
        """Opens the form of the target chosen.

        Args:
          named: The row chosen, by its id.
        """
        repo = next((one for one in self._repos if one.name == named), None)
        if repo is not None:
            self._writes_backup(repo)

    @work
    async def _writes_backup(self, repo: Repo | None) -> None:
        """Asks what one target is, on one form, and holds what it says.

        Args:
          repo: The target as it is held now, or None for one being added.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        others = frozenset(one.name for one in self._repos if one != repo)
        try:
            chosen = await showing.push_screen_wait(Backing(repo, taken=others))
        finally:
            self.opened()
        if chosen is None or chosen == repo:
            return
        if isinstance(chosen, str):
            if chosen == _TAKES_AWAY and repo is not None:
                self._repos.remove(repo)
                self._said = iffy(
                    t("{name} is removed when saved", name=escape(repo.name))
                )
                self.changed()
                self._fill()
            return
        at = self._repos.index(repo) if repo is not None else len(self._repos)
        self._repos[at : at + 1] = [chosen]
        self._aim, self._said = chosen.name, ""
        self.changed()
        self._fill()

    def _applies_backups(self, told: list[str]) -> None:
        """Writes the targets down where they were changed, and says so.

        Args:
          told: What the transcript is to say, which this adds to.
        """
        if self._repos == self._repos_was:
            return
        targets = [
            {
                "name": one.name,
                "url": one.url,
                "branch": one.branch,
                "policies": list(one.policies),
                "every": one.every,
            }
            for one in self._repos
        ]
        defaults = [one.name for one in self._repos if one.default]
        try:
            _rpc(
                self._target,
                "settings.set",
                {
                    **_machine_wide(self._target),
                    "backup": {"targets": targets, "defaults": defaults},
                },
                writes=True,
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            told.append(f"hmz: {escape(str(why))}")
        else:
            told.append(
                "[dim]" + t("{n} backup targets saved", n=len(self._repos)) + "[/dim]"
            )


#: What can be done to one account, which is what enter opens rather than what a row of
#: letter keys does. Each of these is a question about the account under the cursor, and a
#: menu of them is a menu; keys nobody can see are keys nobody presses. Being rid of one is
#: the button under them -- see :data:`_TAKES_AWAY`.
_CORRECTS, _SIGNS_IN = "corrects", "signs-in"


class Account(Picks):
    """What to do with one account: correct it, sign it in, be rid of it.

    Its own menu rather than a letter apiece on the list of accounts. They are questions about
    the account under the cursor, and a sheet whose keys are `l` and `r` is a sheet whose keys
    have to be learned from a line at the bottom of it -- while enter, which every list
    already means, was doing one of them.

    Taking it away is the button under them rather than a key on the list before this: it is
    read beside what the account is and what it is holding, which is what somebody deciding
    to be rid of it is deciding about, and apart from the rows that keep it.

    Where a failed turn goes and how many times over it is tried again are not among them.
    Those are things about the place a turn runs at rather than about the credentials it runs
    with, and the fallback page of `/settings` is where they are said.
    """

    #: A few rows, read rather than narrowed.
    SEARCHES: ClassVar = False

    def __init__(self, cli: str, name: str, *, gone: bool = False) -> None:
        """Asks about one account.

        Args:
          cli: The backend it belongs to.
          name: What it is called, or "" for the account this machine is already signed into.
          gone: Whether the menu behind this is already holding it to be taken away, which is
            what makes the last row say the opposite. What is held may be taken back before
            it is saved, and a row that offered again to take away what is already going
            would be a row somebody pressed and got nothing from.
        """
        super().__init__()
        self._cli = cli
        self._name = name
        self._gone = gone
        self.asked = f"{cli}{_DOT}{name or t(_LOCAL)}"
        self.about = t(
            "An edit and a removal take effect once /settings "
            "is saved; signing in happens at once."
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """The two, neither of which there is anything to do about for this machine's own."""
        if not self._name:
            return []
        return [
            (
                _CORRECTS,
                t("Edit"),
                t("asks again what the account's sign-in method asks for"),
            ),
            (
                _SIGNS_IN,
                t("Sign in again"),
                t(
                    "runs the CLI's own sign-in again, which takes the "
                    "terminal while it runs"
                ),
            ),
        ]

    def actions(self) -> list[Action]:
        """Taking it away, or taking back taking it away, for any account Humanize made."""
        if not self._name:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Keep account") if self._gone else t("Remove"),
                t("keeps the account after all")
                if self._gone
                else t(
                    "removes the account and its credentials once /settings is saved"
                ),
                partial(self.dismiss, _TAKES_AWAY),
                variant="default" if self._gone else "error",
            )
        ]

    def nothing(self) -> str:
        """Why none of them is here.

        Returns:
          The line, or "" for any account Humanize made. Why the rows are not here is said
          rather than left to be noticed: a row somebody went looking for and did not find is
          a menu that has not answered them.
        """
        if self._name:
            return ""
        return t(
            "the CLI {cli} is signed in outside Humanize, "
            "which keeps no credentials for it: there is "
            "nothing to edit, sign in again or remove",
            cli=escape(self._cli),
        )


class Providers(Pages):
    """The accounts page of `/settings`: every account to run an agent as, per CLI.

    Read rather than chosen from: which account an agent runs as is asked where that agent is
    set up, so nothing here is being picked for anything. What it is for is what can happen to
    one -- made, set up again, signed in again, taken away -- and all but the first of those
    are one menu, opened with enter on the account they are about.

    What is written down without running anything is held until the menu is saved: taking one
    away, correcting what one holds. What cannot be held is what
    runs a command of its own -- making an account and signing one in own the terminal while
    they run, and something that has already happened is not a draft. Either way an agent
    reads the account it was configured with once, so what changes here is what its next
    session runs as, and the row says so while it is held.

    Each row is the name, the way it was made by and the variables it sets. Their names and
    never a value: this is drawn where somebody can read it.
    """

    #: What the page says it is.
    ACCOUNTS_ABOUT = t(
        "An agent is given an account where it is set up, "
        "as -a spells it: {spec}. What changes here is "
        "what an agent’s next session runs as.",  # noqa: RUF001 -- the page's
        spec="{spec}",
    )

    #: What a row says about an account whose change lands when the menu is saved, and when
    #: that change is felt: not by a session that is running, which read its account once.
    NEXT_SESSION = t("from an agent's next session")

    #: The daemon whose accounts these are, by name: what every one is read from and written
    #: to, which the menu aims.
    _target: str

    def __init__(self) -> None:
        """Holds nothing until the page is first read."""
        super().__init__()
        self._accounts: list[Provider] = []
        #: The ones to take away when this is saved, as `cli/name`.
        self._gone: set[str] = set()
        #: What each corrected one is to hold, by `cli/name`.
        self._edits: dict[str, dict[str, str]] = {}
        #: The accounts saving corrected, whose models the interface asks for again.
        self._corrected: list[tuple[str, str]] = []
        #: Which other backends each corrected one is to be written down for as well, by
        #: `cli/name`: an account that several CLIs can be run as is corrected for all of
        #: them at once, which is the point of having copied it in the first place.
        self._alike: dict[str, tuple[str, ...]] = {}
        #: The ones whose CLI is being asked what it runs, which their rows say.
        self._asking: set[str] = set()

    def _read_accounts(self) -> None:
        """Asks the daemon for every account, which is what the rows are drawn from.

        The account its machine is already signed into is one of them, under each CLI that
        has one of its own: it is what an agent nobody gave an account runs as, and a group of
        accounts is read beside it.

        Last in each CLI's group rather than first: what somebody came here to read is the
        accounts they made, and this is the one that was always there.
        """
        try:
            listed = _rpc(self._target, "accounts.list")
        except _UNREACHED as why:
            self._accounts = []
            self._tell(_ACCOUNTS, bad(escape(str(why))))
            return
        self._accounts = sorted(
            (_account_of(one) for one in listed.get("accounts") or ()),
            key=lambda one: (one.cli, not one.name, one.name),
        )

    @staticmethod
    def _named(one: Provider) -> str:
        """One account as it is keyed here, which is by the CLI it belongs to and its name."""
        return f"{one.cli}/{one.name}"

    def _account_about(self, one: Provider) -> str:
        """What a row says about one account, what is going to happen to it, and when."""
        named = self._named(one)
        said = _sets(one) if one.name else t("signed in outside Humanize")
        if named in self._asking:
            said += _DOT + t("Asking…")
        if named in self._edits:
            said += _DOT + t("edited")
        if named in self._gone:
            said += _DOT + t("will be removed")
        if named in self._edits or named in self._gone:
            said += _DOT + t(self.NEXT_SESSION)
        return said

    def _account_actions(self) -> list[Action]:
        """What is done about the accounts: adding one, adding a CLI, searching, saving."""
        return [
            Action(
                _ACT_ADD,
                t("Add account"),
                t(
                    "adds a sign-in for one CLI: an API key, its own "
                    "login, or a gateway"
                ),
                self._adds_account,
            ),
            Action(
                _ACT_SPEAKS,
                t("Add CLI"),
                t(
                    "adds a CLI of your own, by the command that "
                    "starts it, which has to speak ACP"
                ),
                self._speaks,
            ),
            self._searches(),
            self._saves_all(),
        ]

    def _fill_accounts(self) -> None:
        """Puts the accounts up under a heading per CLI."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        shown = [one for one in self._accounts if self.fits(one.name, one.cli, one.way)]
        landing = self._lands([self._named(one) for one in shown])
        rows: list[Option] = []
        group = ""
        for seen, one in enumerate(shown):
            named = self._named(one)
            if one.cli != group:
                # A heading, and a blank line above it once there is a group above it.
                # Neither can be landed on, so the arrows walk the accounts and step over.
                if group:
                    rows.append(Option("", disabled=True))
                group = one.cli
                rows.append(Option(f" [$primary]{escape(group)}[/]", disabled=True))
            rows.append(
                Option(
                    self._row(
                        seen,
                        one.name or t(_LOCAL),
                        self._account_about(one),
                        here=named == landing,
                        inforce=False,
                    ),
                    id=f"={named}",
                )
            )
        self._put(listing, rows, landing)
        self._drawn = listing.highlighted
        said = self._said or ("" if self._accounts else t("No account yet."))
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Open")), Key("esc", t("Close")))

    @staticmethod
    def _machines(cli: str) -> str:
        """Why the account this machine is signed into is not one to edit or sign in.

        Args:
          cli: The backend it is of.

        Returns:
          The line to say under the list. Humanize did not make that account and keeps no
          credentials for it -- it is the CLI as whoever is at this machine runs it -- so
          there is nothing here to do to it.
        """
        return t(
            "the CLI {cli} is signed in outside Humanize, "
            "which keeps no credentials for it: there is "
            "nothing to edit, sign in again or remove",
            cli=escape(cli),
        )

    def _drops_account(self, one: Provider) -> None:
        """Holds one account to be taken away when this menu is saved, or takes that back.

        Held rather than done, as the rest of what this menu writes down is: credentials go
        with it, and a menu that deleted as it was read would be one where walking out had
        changed something nobody confirmed. The row stays where it is, saying what is going
        to happen to it, so the cursor is left on the thing it was on.

        Args:
          one: The account.
        """
        named = self._named(one)
        if named in self._gone:
            # Said and taken back, which is the other half of what that row offers.
            self._gone.discard(named)
            self._said = t("{name} stays", name=escape(named))
        else:
            self._gone.add(named)
            self._said = t("{name} is removed when saved", name=escape(named))
        self.changed()
        self._fill()

    def _took_account(self, named: str) -> None:
        """Opens what there is to do with the account chosen.

        Args:
          named: The row chosen, by its id.
        """
        one = next(
            (each for each in self._accounts if self._named(each) == named), None
        )
        if one is not None:
            self._doing_account(one)

    @work
    async def _doing_account(self, one: Provider) -> None:
        """Asks what to do with one account, and does it.

        Args:
          one: The account.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        said = await showing.push_screen_wait(
            Account(one.cli, one.name, gone=self._named(one) in self._gone)
        )
        if said is None:
            return  # walked out of it, which does nothing to the account
        if said == _CORRECTS:
            self._corrects(one)
        elif said == _SIGNS_IN:
            self._again(one)
        elif said == _TAKES_AWAY:
            self._drops_account(one)

    @work
    async def _corrects(self, one: Provider) -> None:
        """Asks what one account is to hold, starting from what it holds now.

        A secret is never read back on to the screen, so one left blank keeps what it holds
        and one typed replaces it: a key is written once and read never. Which other backends
        hold it too is asked on the same form, so a rotated key is typed once. One made by a
        way that runs the CLI's own sign-in is corrected by signing it in again, which is what
        writes what it holds.

        Args:
          one: The account.
        """
        import asyncio

        if not one.name:
            self._said = self._machines(one.cli)
            self._fill()
            return
        try:
            held = await asyncio.to_thread(kept, self._target)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        way = held.way(one.cli, one.way)
        if way is None:
            self._said = bad(
                t(
                    "{way} is not a sign-in method for {cli}.",
                    way=escape(one.way),
                    cli=escape(one.cli),
                )
            )
            self._fill()
            return
        if way.argv:
            self._again(one, asking=True)
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        signs = await showing.push_screen_wait(
            Signing(held, one.cli, way, one.name, dict(one.env))
        )
        if signs is None:
            return  # walked out, which corrects nothing
        named = self._named(one)
        self._edits[named] = signs.answers
        self._alike[named] = signs.also
        self._said = t("{name} is updated when saved", name=escape(named))
        if signs.also:
            self._said += _DOT + t(
                "also for {clis}", clis=escape(", ".join(signs.also))
            )
        self.changed()
        self._fill()

    @work
    async def _adds_account(self) -> None:
        """Asks for an account on the one form that makes one, and writes it down.

        What comes of it has already happened by the time it lands -- a login owns the
        terminal while it runs -- so it is not one of the things this menu holds until it is
        saved. What it runs is asked afterwards, without holding the page up: see
        :meth:`_probes`.
        """
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            held = await asyncio.to_thread(kept, self._target)
            signs = await showing.push_screen_wait(Signing(held))
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        finally:
            self.opened()
        if signs is None:
            return  # walked out of, which changes nothing
        outcome = await signed(showing, held, signs, daemon=self._target)
        one = outcome.provider
        if one is None:  # walked out, or a name or a directory that will not do
            if outcome.why:
                self._said = bad(escape(outcome.why))
                self._fill()
            return
        self._told.append(
            "[dim]"
            + t(
                "{name} saved to {path}",
                name=f"{escape(one.cli)}/{escape(one.name)}",
                path=escape(
                    t(_LOCAL) if self._target == LOCAL_DAEMON else self._target
                ),
            )
            + "[/dim]"
        )
        if outcome.way_runs and not outcome.status:
            # Said as well as written down: a way with a command of its own owned the
            # terminal while it ran, and whether it landed is the half worth reading.
            self._told.append(
                "[dim]"
                + t(
                    "{account} is signed in",
                    account=f"{escape(one.cli)}/{escape(one.name)}",
                )
                + "[/dim]"
            )
        elif outcome.status:
            self._told.append(
                f"hmz: {escape(outcome.why)}"
                if outcome.why
                else "hmz: "
                + t("sign-in exited with status {status}", status=outcome.status)
            )
        if outcome.copied:
            self._told.append(
                "[dim]"
                + t(
                    "{name} also saved for {clis}",
                    name=escape(one.name),
                    clis=escape(", ".join(outcome.copied)),
                )
                + "[/dim]"
            )
        self._read_accounts()
        self._aim = self._named(one)
        if outcome.status:
            self._said = bad(
                escape(outcome.why)
                or t(
                    "the sign-in of {name} exited with status {status}",
                    name=escape(one.name),
                    status=outcome.status,
                )
            )
            self._fill()
            return
        self._probes(one, copied=outcome.copied)

    @work
    async def _probes(self, one: Provider, *, copied: tuple[str, ...] = ()) -> None:
        """Asks a new account's CLI what it runs, saying so while it does and after.

        In the background: it is a coding agent starting up, some of which take the better
        part of a minute over it, and a page that could not be read or left while it did
        would be a page that looked as though it had hung. So the row says it is being asked
        and the line under the list says how it went -- and why, where the answer was none.

        Args:
          one: The account.
          copied: The other backends it was written down for as well, said alongside.
        """
        named = self._named(one)
        self._asking.add(named)
        self._tell(
            _ACCOUNTS,
            t("Asking {name} for models…", name=escape(f"{one.cli}@{one.name}")),
        )
        self._fill()
        runs, why = await asks(one.cli, one.name, daemon=self._target)
        self._asking.discard(named)
        said = self._landed(one, 0, runs=runs, why=why)
        if copied:
            said = (
                t(
                    "{name} also saved for {clis}",
                    name=escape(one.name),
                    clis=escape(", ".join(copied)),
                )
                + f"\n{said}"
            )
        self._tell(_ACCOUNTS, said)
        self._fill()

    @staticmethod
    def _landed(one: Provider, status: int, *, runs: int, why: str = "") -> str:
        """What to say about an account that has just been made or signed in again.

        Args:
          one: The account.
          status: What its way in exited with, or 0 for one that ran nothing.
          runs: How many models its CLI then said it runs as it.
          why: Why it said none, where it would not say.

        Returns:
          The line to say under the list.
        """
        if status:
            return t(
                "the sign-in of {name} exited with status {status}",
                name=escape(one.name),
                status=status,
            )
        if runs:
            return t(
                "{cli} lists {n} models as {name}",
                cli=escape(one.cli),
                n=runs,
                name=escape(one.name),
            )
        return bad(
            (
                t(
                    "{harness} would not answer: {why}",
                    harness=escape(f"{one.cli}@{one.name}"),
                    why=escape(why),
                )
                if why
                else t("No models listed")
            )
            + _DOT
            + t("try again from the model row of an agent that runs as it")
        )

    @work
    async def _again(self, one: Provider, *, asking: bool = False) -> None:
        """Runs one account's own way in again, asking for whatever it still needs.

        Args:
          one: The account.
          asking: Whether to ask everything its way asks, which correcting it does, rather
            than only what it does not hold.
        """
        import asyncio

        if not one.name:
            self._said = self._machines(one.cli)
            self._fill()
            return
        if self._target != LOCAL_DAEMON:
            # The CLI's own sign-in owns a terminal while it runs, which only this machine has.
            self._said = _elsewhere(t("Edit") if asking else t("Sign in again"))
            self._fill()
            return
        try:
            held = await asyncio.to_thread(kept, LOCAL_DAEMON)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        one = held.find(one.cli, one.name) or one
        way = held.way(one.cli, one.way)
        if way is None or not way.argv:
            self._said = t(
                "{name} was made by {way}, which runs no command "
                "to sign in; edit it instead",
                name=escape(one.name),
                way=escape(one.way),
            )
            self._fill()
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        # What it already holds answers what it can, by name: the daemon keeps the values. A
        # key the CLI keeps in its own store is not among them -- it was never kept here -- so
        # it is asked for again.
        answers: dict[str, str] = {}
        if asking or unanswered(way, dict(one.env)):
            signs = await showing.push_screen_wait(
                Signing(held, one.cli, way, one.name, dict(one.env), copies=False)
            )
            if signs is None:
                return  # walked out, which signs nothing in and changes nothing
            answers = {
                key: value for key, value in signs.answers.items() if value != _KEPT
            }
        there, status, why = await signs_in(showing, one, answers)
        if not there or why:
            # Refused before it ran, or the backend's own command is not on this machine.
            self._said = bad(escape(why))
            self._fill()
            return
        self._told.append(
            "[dim]"
            + t(
                "{account} is signed in",
                account=f"{escape(one.cli)}/{escape(one.name)}",
            )
            + "[/dim]"
            if not status
            else f"hmz: {escape(one.cli)}: " + t("exit {status}", status=status)
        )
        if status:
            self._said = self._landed(one, status, runs=0)
            self._fill()
            return
        # Signed in again is possibly a different account, and certainly a fresh answer to
        # what it runs: an account that has just changed hands is one to ask again.
        self._probes(one)

    @work
    async def _speaks(self) -> None:
        """Asks for a CLI of your own that speaks ACP, and writes it down as a backend.

        A row of its own beside the one that adds an account: this is where somebody looks
        who cannot find their agent among the CLIs an account is made for, and what is
        written down is a backend rather than an account. It outlives the run, so it is a
        backend from the next prompt on, in this workspace and every other -- which is why it
        is not one of the things this menu holds until it is saved.
        """
        from hmz.coganchor import backends

        if self._target != LOCAL_DAEMON:
            # A backend is written down where the interface runs, not where a daemon is.
            self._said = _elsewhere(t("Add CLI"))
            self._fill()
            return
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            command = await showing.push_screen_wait(Speaks())
        finally:
            self.opened()
        if command is None:
            return
        try:
            # What it is called here is what the command is called, which is the one thing
            # this does not have to ask about: every backend answers to the command that CLI
            # registers, and the writing down is where that is settled.
            name = backends.remember("", shlex.split(command))
        except (OSError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._said = t("{name} added as a backend", name=escape(name))
        self._told.append(
            "[dim]"
            + t(
                "{name} is saved as a backend; {command} starts it",
                name=escape(name),
                command=escape(command),
            )
            + "[/dim]"
        )
        self._fill()

    def _writes_account(self, one: Provider, answers: Mapping[str, str]) -> None:
        """Writes one account down again with what its form was answered with.

        Over the daemon's methods, which keep every variable not answered: a variable held
        by name alone is one left as it is. Variables of your own typed again are the whole
        of what the account sets, every value said, so one left out of them is one it no
        longer sets: written down again whole, which keeping what is not answered would not
        do.

        Args:
          one: The account.
          answers: What its form answered, a variable held by name alone among them.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was not written, saying why.
        """
        said = {key: value for key, value in answers.items() if value != _KEPT}
        if one.way == _OWN and said == dict(answers) and set(one.env) - set(said):
            named = {"cli": one.cli, "name": one.name}
            _rpc(self._target, "accounts.remove", named, writes=True)
            _rpc(
                self._target,
                "accounts.create",
                {**named, "way": one.way, "answers": said},
                writes=True,
            )
            return
        _rpc(
            self._target,
            "accounts.correct",
            {
                "cli": one.cli,
                "name": one.name,
                "answers": said,
            },
            writes=True,
        )

    def _applies_accounts(self, told: list[str]) -> None:
        """Does everything the accounts page was holding, and says what became of each.

        Args:
          told: What the transcript is to say, which this adds to.
        """
        was = len(told)
        # Taken away first, and then everything that is left: an account corrected and taken
        # away in the same save is an account taken away.
        for taken in sorted(self._gone):
            cli, _, name = taken.partition("/")
            try:
                _rpc(
                    self._target,
                    "accounts.remove",
                    {"cli": cli, "name": name},
                    writes=True,
                )
            except _UNREACHED as why:
                # No such account, or credentials that would not go: said, like an edit that
                # could not be written.
                told.append(f"hmz: {escape(str(why))}")
                continue
            told.append(
                "[dim]"
                + t("{name} and its credentials were removed", name=escape(taken))
                + "[/dim]"
            )
        for one in self._accounts:
            named = self._named(one)
            if named in self._gone:
                continue  # gone above, so there is nothing to correct
            if (answers := self._edits.get(named)) is not None:
                try:
                    self._writes_account(one, answers)
                except _UNREACHED as why:
                    told.append(f"hmz: {escape(str(why))}")
                    continue
                told.append(
                    "[dim]" + t("{name} updated", name=escape(named)) + "[/dim]"
                )
                if self._target == LOCAL_DAEMON:
                    # Asked again what it runs by the interface, which asks this machine.
                    self._corrected.append((one.cli, one.name))
                for cli in self._alike.get(named, ()):
                    try:
                        _rpc(
                            self._target,
                            "accounts.copy",
                            {"cli": one.cli, "name": one.name, "into": cli},
                            writes=True,
                        )
                    except _UNREACHED as why:
                        told.append(f"hmz: {escape(str(why))}")
                        continue
                    told.append(
                        "[dim]"
                        + t(
                            "{name} updated with it",
                            name=f"{escape(cli)}/{escape(one.name)}",
                        )
                        + "[/dim]"
                    )
        if len(told) > was:
            # When it is felt, said once rather than on every line: an agent reads the
            # account it was configured with once, so one running now carries on as it was.
            told.append(
                "[dim]"
                + t("account changes take effect from an agent's next session")
                + "[/dim]"
            )


# -------------------------------------------------------------------------------- runtimes

#: The backends a runtime is saved for, as `-e` and the store name them. A swarm's is not
#: `_SWARM`, which is the row an agent's turns are run as a fleet on: the same word, for
#: another thing.
_SSH, _DOCKER, _DOCKER_SWARM, _APPLE, _SLURM = (
    "ssh",
    "docker",
    "swarm",
    "apple-container",
    "slurm",
)

#: What one runtime of each is called on the form that adds one.
_KINDS = {
    _SSH: t("SSH host"),
    _DOCKER: t("Docker container"),
    _DOCKER_SWARM: t("Docker swarm"),
    _APPLE: t("Apple container"),
    _SLURM: t("Slurm cluster"),
}

#: The kinds the one button that adds a runtime drops, in its order, each with what it is.
_ADDING = (
    Value(_SSH, t("SSH host"), t("a machine reached over ssh")),
    Value(
        _DOCKER, t("Docker container"), t("a docker daemon, here or on another machine")
    ),
    Value(
        _DOCKER_SWARM,
        t("Docker swarm"),
        t("a docker swarm, through one of its managers"),
    ),
    Value(_APPLE, t("Apple container"), t("Apple's Linux containers on this Mac")),
    Value(_SLURM, t("Slurm cluster"), t("the Slurm cluster this machine submits to")),
)

#: How many of a swarm's nodes, or a Slurm partition's, a check names before it only counts
#: the rest: a cluster's hundred names are no line anybody reads.
_NAMED_NODES = 8

#: The ssh config an import reads unless it is told another, as the row says it.
_OWN_CONFIG = "~/.ssh/config"

#: What checking one runtime answers with, on its own menu.
_CHECKS = "checks"

#: What memory is written as on a form: a number and a unit, in docker's units of 1024.
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:([KMGTP])(?:I?B)?|B)", re.IGNORECASE)
_UNITS = "KMGTP"


class _Had(Protocol):
    """What a runtime said it has when it was checked, as the runtime answers it."""

    @property
    def reached(self) -> bool: ...
    @property
    def said(self) -> str: ...
    @property
    def home(self) -> str: ...
    @property
    def cpus(self) -> float: ...
    @property
    def memory(self) -> int: ...
    @property
    def gpus(self) -> tuple[str, ...]: ...
    @property
    def usable(self) -> tuple[str, ...] | None: ...
    @property
    def gpu_memory(self) -> int: ...
    @property
    def runtimes(self) -> tuple[str, ...]: ...
    @property
    def version(self) -> str: ...
    @property
    def short(self) -> tuple[str, ...]: ...
    @property
    def nodes(self) -> tuple[str, ...]: ...


def _sized(amount: int, *, exact: bool = False) -> str:
    """Bytes as a row says them and a form takes them back: `64G`, `512M`.

    Whole: the largest unit of a megabyte or more that divides it, else what it comes to in
    whole G -- or M, under one -- rounded down. A daemon's memory is not a round number, and
    one written in rounded up would be more than it has.

    Args:
      amount: The bytes.
      exact: Whether it is to be read back as the very same amount -- a form correcting what
        was saved, which must not change what nobody touched -- in the largest unit that
        divides it, bytes and all.
    """
    for at in range(len(_UNITS), 0 if exact else 1, -1):
        if amount and not amount % 1024**at:
            return f"{amount // 1024**at}{_UNITS[at - 1]}"
    if exact:
        return f"{amount}B"
    for at in (3, 2, 1):
        if amount >= 1024**at:
            return f"{amount // 1024**at}{_UNITS[at - 1]}"
    return str(amount)


def _bytes(said: str) -> int:
    """An amount of memory as a form was given it, in bytes.

    Raises:
      ValueError: For one that is not a number and a unit: a bare number is bytes to docker
        and gigabytes to whoever typed it.
    """
    read = _SIZE.fullmatch(said.strip())
    if read is None:
        raise ValueError(
            t(
                "Memory {said} has to be a number and a unit, like 64G or 512M.",
                said=repr(said),
            )
        )
    unit = read[2] or ""
    return int(float(read[1]) * 1024 ** (_UNITS.index(unit.upper()) + 1 if unit else 0))


def _number(said: str, what: str) -> float:
    """A number a form was given, or 0 for none.

    Raises:
      ValueError: For one that is not a number, `nan` and `inf` among them.
    """
    import math

    if not said:
        return 0.0
    try:
        value = float(said)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(
            t("{what}: {value}", what=what, value=t("This needs a number."))
        )
    return value


#: Where one option ends and the next begins: a comma before a keyword, and not every comma --
#: a value may be a list of its own, as `Ciphers=aes128-ctr,aes256-ctr` is.
_OPTION = re.compile(r",\s*(?=[A-Za-z][A-Za-z0-9]*\s*[=\s])")


def _options(said: str) -> dict[str, str]:
    """What else `ssh` is told, as a form was given it: `KEYWORD=VALUE`, a comma apart.

    Raises:
      ValueError: For one that says no value.
    """
    held: dict[str, str] = {}
    for one in (part.strip() for part in _OPTION.split(said)):
        if not one:
            continue
        key, _, value = one.partition("=") if "=" in one else one.partition(" ")
        if not key.strip() or not value.strip():
            raise ValueError(
                t("The ssh option {said} is not written KEYWORD=VALUE.", said=repr(one))
            )
        held[key.strip()] = value.strip()
    return held


def _unique(base: str, taken: frozenset[str]) -> str:
    """A name nothing is called yet: the base, or the base with `-2`, `-3` after it."""
    count = 1
    while (named := base if count == 1 else f"{base}-{count}") in taken:
        count += 1
    return named


def _called_after(host: str, fallback: str) -> str:
    """What a runtime reached at a host is called until somebody says: the host's first label.

    An address is called what it is, and anything a runtime's name cannot hold is a dash.
    """
    host = host.rpartition("@")[2].partition(":")[0].strip()
    if not re.fullmatch(r"[\d.]+", host):
        host = host.partition(".")[0]
    return re.sub(r"[^A-Za-z0-9._-]", "-", host).lstrip("._-") or fallback


def _config_named(config: str) -> str:
    """An ssh config as a row says it: the user's own as `~/.ssh/config`, another shortly."""
    if not config:
        return _OWN_CONFIG
    said = _homed(str(Path(config).expanduser()))
    return said if len(said) <= _LABEL else f"…/{_shortly(said)}"


def _hands_out(cpus: float, memory: int, gpus: Sequence[str] = ()) -> str:
    """What a docker daemon may hand out, or a swarm's tasks or a cluster's jobs reserve."""
    held = [
        *((t("{n} CPUs", n=f"{cpus:g}"),) if cpus else ()),
        *((_sized(memory),) if memory else ()),
        *(
            (t("{what}: {value}", what=t("GPUs"), value=", ".join(gpus)),)
            if gpus
            else ()
        ),
    ]
    return ", ".join(held) or t("no limit")


def _swarm_line(one: SwarmRuntime) -> list[str]:
    """What a row says about a swarm: its manager, where its tasks go, and what they may have.

    Not its nodes: how each is reached is a thing for when one is, and a swarm of a hundred
    is no row.
    """
    return [
        one.endpoint,
        *((one.image,) if one.image else ()),
        *(
            (
                t(
                    "{what}: {value}",
                    what=t("Constraints"),
                    value=", ".join(one.constraints),
                ),
            )
            if one.constraints
            else ()
        ),
        _hands_out(one.cpus, one.memory),
        *(
            (t("gpus as {resource}", resource=one.gpu_resource),)
            if one.gpu_resource
            else ()
        ),
        *((t("at most {n} tasks", n=one.max_tasks),) if one.max_tasks else ()),
    ]


def _slurm_line(one: SlurmRuntime) -> list[str]:
    """What a row says about a Slurm cluster: what its jobs are submitted under, and may have.

    Each of what `sbatch` is told only where it says something: blank is the cluster's own.
    """
    return [
        t("{what}: {value}", what=t("Partition"), value=one.partition)
        if one.partition
        else t("default partition"),
        *(
            (t("{what}: {value}", what=t("Account"), value=one.account),)
            if one.account
            else ()
        ),
        *((t("{what}: {value}", what=t("QoS"), value=one.qos),) if one.qos else ()),
        *((t("{what}: {value}", what=t("Time"), value=one.time),) if one.time else ()),
        *(
            (t("{what}: {value}", what=t("Constraint"), value=one.constraint),)
            if one.constraint
            else ()
        ),
        *(
            (t("{what}: {value}", what=t("Python"), value=one.python),)
            if one.python
            else ()
        ),
        *(
            (t("{what}: {value}", what=t("Via"), value=one.via),)
            if one.via != "srun"
            else ()
        ),
        _hands_out(one.cpus, one.memory),
        *((t("at most {n} jobs", n=one.max_jobs),) if one.max_jobs else ()),
        *((t("waits {n}s for a node", n=one.max_wait),) if one.max_wait else ()),
    ]


def _machine_line(one: Runtime) -> str:
    """What a row says about one runtime: how it is reached, and what it has.

    A key by its path and never by what is in it, as everywhere here: `ssh` reads a key.
    """
    if one.backend == _SSH:
        host = cast("SSHRuntime", one)
        reach = host.login() + (f":{host.port}" if host.port else "")
        if host.alias:
            config = _config_named(host.config)
            reach = (
                t("from {config}", config=config)
                if reach == host.name and not host.host
                else f"{reach}, " + t("from {config}", config=config)
            )
        said = [
            reach,
            *(
                (
                    t(
                        "{what}: {value}",
                        what=t("Identity file"),
                        value=host.identity_file,
                    ),
                )
                if host.identity_file
                else ()
            ),
            *(
                (t("{what}: {value}", what=t("Proxy jump"), value=host.proxy_jump),)
                if host.proxy_jump
                else ()
            ),
            *((f"-o {', '.join(host.options)}",) if host.options else ()),
        ]
    elif one.backend == _DOCKER_SWARM:
        said = _swarm_line(cast("SwarmRuntime", one))
    elif one.backend == _APPLE:
        boxes = cast("AppleContainerRuntime", one)
        said = [
            t("this Mac"),
            *((boxes.image,) if boxes.image else ()),
            _hands_out(boxes.cpus, boxes.memory),
            *(
                (t("at most {n} containers", n=boxes.max_containers),)
                if boxes.max_containers
                else ()
            ),
        ]
    elif one.backend == _SLURM:
        said = _slurm_line(cast("SlurmRuntime", one))
    else:
        daemon = cast("DockerRuntime", one)
        said = [
            daemon.endpoint,
            *((daemon.image,) if daemon.image else ()),
            *(
                (t("{what}: {value}", what=t("OCI runtime"), value=daemon.runtime),)
                if daemon.runtime
                else ()
            ),
            t("in the running container {container}", container=daemon.container)
            if daemon.container
            else _hands_out(daemon.cpus, daemon.memory, daemon.gpus),
            *(
                (t("{what}: {value}", what=t("User"), value=daemon.exec_user),)
                if daemon.exec_user
                else ()
            ),
            *(
                (t("at most {n} containers", n=daemon.max_containers),)
                if daemon.max_containers
                else ()
            ),
        ]
    if one.workdir:
        said.append(t("{what}: {value}", what=t("Workdir"), value=one.workdir))
    if one.fallback:
        said.append(
            t("{what}: {value}", what=t("Falls back to"), value=", ".join(one.fallback))
        )
    return _DOT.join(said)


def _answered(one: Runtime, said: _Had) -> str:
    """What to say once a runtime has been asked what it has, as markup.

    What it has, and in yellow what it was saved as handing out and has not got: a resource
    the daemon does not have is a run refused later, so it is said now. A swarm says it is
    one, and which of its nodes may be given a task, and a Slurm cluster which nodes of its
    partition may be given a job -- what it has being all told, for either.
    """
    named = f"{one.backend}/{one.name}"
    if not said.reached:
        return bad(
            escape(t("{name} could not be reached: {why}", name=named, why=said.said))
        )
    swarm = one.backend in (_DOCKER_SWARM, _SLURM)
    lead = (
        f": {_SERVED_BY.get(one.backend, 'docker')} {said.version}"
        if said.version
        else ": " + t("{what}: {value}", what=t("Home"), value=said.home)
        if said.home
        else ""
    )
    has = (
        f"{_nodes(said.nodes, job=one.backend == _SLURM)}; "
        + t("{has} all told", has=_has(said))
        if swarm
        else _has(said)
    )
    line = escape(t("{name} answers", name=named) + f"{lead}; {has}")
    if failed := _failed(said):
        line += "\n" + iffy(escape(failed))
    if said.short:
        line += "\n" + iffy(escape(t("short of: {what}", what="; ".join(said.short))))
    return line


#: What a runtime that says its version is, by backend, as a check says it: `docker 29.4.3`.
_SERVED_BY = {_DOCKER_SWARM: "swarm", _APPLE: "container", _SLURM: "slurm"}


def _nodes(names: Sequence[str], *, job: bool = False) -> str:
    """A swarm's nodes that may take a task, as a line says them: counted, the first named.

    Or a Slurm partition's that may take a job.

    Args:
      names: Their host names.
      job: Whether what one of them may take is a job, of Slurm, rather than a task.
    """
    if not names:
        return t("no node may take a job") if job else t("no node may take a task")
    count = t("{n} nodes", n=len(names))
    shown = ", ".join(names[:_NAMED_NODES])
    more = len(names) - _NAMED_NODES
    return f"{count}: {shown}" + (", " + t("{n} more", n=more) if more > 0 else "")


def _through(one: Runtime, host: str) -> bool:
    """Whether a runtime is reached through a saved ssh host, which taking that away strands.

    A docker daemon is where its endpoint is `ssh:<host>`; a swarm is as well, and where one
    of its nodes is reached through it.

    Args:
      one: The runtime.
      host: The ssh host, by the name it is saved under.
    """
    if one.backend == _DOCKER_SWARM:
        swarm = cast("SwarmRuntime", one)
        return swarm.endpoint == f"ssh:{host}" or host in swarm.nodes.values()
    return (
        one.backend == _DOCKER and cast("DockerRuntime", one).endpoint == f"ssh:{host}"
    )


async def _checked(daemon: str, one: Runtime, *, saved: bool = False) -> _Had | str:
    """Asks a daemon to reach a runtime, off the loop: what it has, or why asking went wrong.

    Args:
      daemon: The daemon whose machine reaches it, by name.
      one: The runtime.
      saved: Whether it is the one saved under its name, asked for by that name; otherwise
        it is reached as it is described here, and saved nowhere.

    Returns:
      What it has, or -- where asking raised rather than answering, as a daemon not reached
      or a TLS directory under a `~somebody` nobody is does -- why, in words.
    """
    import asyncio

    params: dict[str, Any] = {"backend": one.backend, "name": one.name}
    if not saved:
        params["fields"] = _fields_of(one)
    try:
        said = await asyncio.to_thread(_rpc, daemon, "runtimes.check", params)
    except _UNREACHED as why:
        return t(
            "{name} could not be checked: {why}",
            name=f"{one.backend}/{one.name}",
            why=why,
        )
    return _had_of(said)


def _fields_of(one: Runtime) -> dict[str, Any]:
    """What a runtime says besides its backend and its name, as `runtimes.set` takes it."""
    return {
        key: value
        for key, value in one.held().items()
        if key not in ("backend", "name")
    }


def _sets_runtime(daemon: str, one: Runtime, *, replace: bool) -> None:
    """Writes one runtime down on a daemon, in place of its own where it replaces it.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
    """
    _rpc(
        daemon,
        "runtimes.set",
        {
            "backend": one.backend,
            "name": one.name,
            "fields": _fields_of(one),
            "replace": replace,
        },
        writes=True,
    )


def _machines_of(daemon: str) -> list[Runtime]:
    """Every runtime a daemon has, as `runtimes.list` answers them.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached, saying why.
    """
    listed = _rpc(daemon, "runtimes.list")
    return [
        one
        for each in listed.get("runtimes") or ()
        if (one := _runtime_of(each)) is not None
    ]


async def read_machines(daemon: str) -> list[Runtime] | None:
    """Every runtime a daemon has, read off the loop, or None where it was not reached.

    What a role's machine is chosen out of, which is read once as its sheet opens: a daemon
    that does not answer has nothing to choose from, and says why when it is asked to save.

    Args:
      daemon: The daemon, by name.
    """
    import asyncio

    try:
        return await asyncio.to_thread(_machines_of, daemon)
    except _UNREACHED:
        return None


def _among(saved: Sequence[Runtime], backend: str, name: str) -> Runtime | None:
    """The runtime of a backend saved under a name, of those a daemon has, or None."""
    return next(
        (one for one in saved if one.backend == backend and one.name == name), None
    )


def _failed(said: _Had) -> str:
    """How many of the GPUs a daemon lists answer, where one does not, or "".

    A GPU the driver is bound to but that has failed since the daemon's CDI specs were written
    is listed still, and no container is handed it: said beside what it lists, so that what
    it lists is not taken for what a run may have.
    """
    if said.usable is None or len(said.usable) >= len(said.gpus):
        return ""
    gone = [one for one in said.gpus if one not in said.usable]
    return t(
        "{usable} of {total} GPUs answer; {gone} does not.",
        usable=len(said.usable),
        total=len(said.gpus),
        gone=", ".join(gone),
    )


def _has(said: _Had) -> str:
    """What a runtime said it has, as one line: its CPUs, memory, GPUs and OCI runtimes."""
    has = [t("{n} CPUs", n=f"{said.cpus:g}"), _sized(said.memory)]
    if said.gpus:
        gpus = t("{what}: {value}", what=t("GPUs"), value=", ".join(said.gpus))
        has.append(
            t("{gpus}, {size} each", gpus=gpus, size=_sized(said.gpu_memory))
            if said.gpu_memory
            else gpus
        )
    runs = (
        "; "
        + t("{what}: {value}", what=t("OCI runtimes"), value=", ".join(said.runtimes))
        if said.runtimes
        else ""
    )
    return f"{', '.join(has)}{runs}"


def _runtime_of(said: Mapping[str, Any]) -> Runtime | None:
    """One runtime as `runtimes.list` answers it, or None for one this cannot make out.

    Args:
      said: Its fields, with `backend` and `name`; a field this does not know is left alone.
    """
    import dataclasses

    from hmz.model import machines

    kinds: dict[str, type[Runtime]] = {
        one.backend: one
        for one in (
            machines.SSHRuntime,
            machines.DockerRuntime,
            machines.SwarmRuntime,
            machines.AppleContainerRuntime,
            machines.SlurmRuntime,
        )
    }
    backend, name = str(said.get("backend") or ""), str(said.get("name") or "")
    kind = kinds.get(backend)
    if kind is None:
        return None
    known = {one.name for one in dataclasses.fields(kind)} - {"backend", "name"}
    try:
        return machines.new(
            backend, name, **{key: said[key] for key in said if key in known}
        )
    except ValueError:
        return None


def _had_of(said: Mapping[str, Any]) -> _Had:
    """What `runtimes.check` answered, as a check made here answers it."""
    from types import SimpleNamespace

    def listed(key: str) -> tuple[str, ...]:
        return tuple(str(one) for one in said.get(key) or ())

    usable = said.get("usable")
    return cast(
        "_Had",
        SimpleNamespace(
            reached=bool(said.get("reached")),
            said=str(said.get("said") or ""),
            home=str(said.get("home") or ""),
            cpus=float(said.get("cpus") or 0),
            memory=int(said.get("memory") or 0),
            gpus=listed("gpus"),
            usable=None if usable is None else listed("usable"),
            gpu_memory=int(said.get("gpu_memory") or 0),
            runtimes=listed("runtimes"),
            version=str(said.get("version") or ""),
            short=listed("short"),
            nodes=listed("nodes"),
        ),
    )


async def _formed(
    host: App[None],
    daemon: str,
    backend: str,
    one: Runtime | None,
    saved: Sequence[Runtime],
) -> Runtime | None:
    """Asks for a runtime of a backend on the form it is written on, saving nothing.

    Args:
      host: The interface, which the form is pushed onto.
      daemon: The daemon it is for, by name, which reaches it where the form asks it what it
        has.
      backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
      one: The runtime as it is written now, for one being corrected, or None for a new one.
      saved: Every runtime the daemon has, which a new one is not called after.

    Returns:
      What the form answered, or None for a form walked out of.
    """
    form: Form[Runtime] = (
        Hosting(cast("SSHRuntime | None", one), saved=saved)
        if backend == _SSH
        else Swarming(cast("SwarmRuntime | None", one), daemon=daemon, saved=saved)
        if backend == _DOCKER_SWARM
        else Containing(
            cast("AppleContainerRuntime | None", one), daemon=daemon, saved=saved
        )
        if backend == _APPLE
        else Slurming(cast("SlurmRuntime | None", one), saved=saved)
        if backend == _SLURM
        else Docking(cast("DockerRuntime | None", one), daemon=daemon, saved=saved)
    )
    return await host.push_screen_wait(form)


async def provided(
    host: App[None], daemon: str, backend: str, saved: Sequence[Runtime]
) -> tuple[Runtime | None, str]:
    """Asks for a runtime on the one form that makes one, and saves it on a daemon.

    Here rather than beside either place that asks: the runtimes page of `/settings`,
    and the list a role's machine is chosen from on `/flow` -- which is where somebody finds
    out the one they want is not saved yet.

    Args:
      host: The interface, which the form is pushed onto.
      daemon: The daemon it is saved on, by name.
      backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
      saved: Every runtime the daemon has.

    Returns:
      The runtime, saved -- or None, and why not: "" for a form walked out of.
    """
    import asyncio

    one = await _formed(host, daemon, backend, None, saved)
    if one is None:
        return None, ""
    try:
        await asyncio.to_thread(_sets_runtime, daemon, one, replace=False)
    except _UNREACHED as why:  # saved meanwhile, or a directory that will not do
        return None, str(why)
    return one, ""


#: The rows of the form an ssh host is written on, by the field each answers.
_ALIAS, _HOST, _USER, _PORT, _KEY, _JUMP, _OPTIONS, _WORKDIR = (
    "alias",
    "host",
    "user",
    "port",
    "identity_file",
    "proxy_jump",
    "options",
    "workdir",
)

#: The row of either form a runtime's fallback list is written on.
_FALLEN_TO = "fallback"


def _fallback_row() -> Question:
    """The row a runtime's fallback list is written on, which both forms ask last."""
    return Question(
        _FALLEN_TO,
        t("Falls back to"),
        t(
            "the runtimes tried in order where this one cannot "
            "be used, as docker:box, ssh:gpu2"
        ),
    )


def _listed(said: str) -> list[str]:
    """A list as its row has it written -- a fallback list, routes: apart by commas."""
    return [one.strip() for one in said.split(",") if one.strip()]


class Hosting(Form["Runtime"]):
    """An ssh host, on one form: what reaches it, what it is called, where it works.

    The host first, it being the one thing there is to type: the name is written in after it
    -- its first label, unless a host is already saved as that -- and follows it until
    somebody types over it. The rest is what `ssh` is told on top of the user's own config,
    each blank for what that config says, so a host the config already knows is one row.

    Correcting one asks the same less the name it is saved under; one imported from an ssh
    config is asked its `Host` as well, which is what `ssh` resolves it through.
    """

    def __init__(
        self, one: SSHRuntime | None = None, *, saved: Sequence[Runtime] = ()
    ) -> None:
        """Initializes the form on a host, or on nothing for one being added.

        Args:
          one: The host being corrected, or None to add one.
          saved: Every runtime the daemon it is saved on has.
        """
        super().__init__()
        self._one = one
        self._saved = tuple(saved)
        #: What ssh hosts are saved as: the name is written in per keystroke.
        self._taken = frozenset(each.name for each in saved if each.backend == _SSH)
        if one is None:
            self._typed_in = {_HOST: ""}
            self._names()
            return
        self._typed_in = {
            _ALIAS: one.alias,
            _HOST: one.host,
            _USER: one.user,
            _PORT: str(one.port) if one.port else "",
            _KEY: one.identity_file,
            _JUMP: one.proxy_jump,
            _OPTIONS: ", ".join(f"{key}={value}" for key, value in one.options.items()),
            _WORKDIR: one.workdir,
            _FALLEN_TO: ", ".join(one.fallback),
        }

    def _names(self) -> None:
        """Calls it after its host, until somebody has typed a name of their own."""
        if self._one is not None:
            return
        if self._typed_in.get(_CALLED) and _CALLED not in self._fresh:
            return
        self._typed_in[_CALLED] = _unique(
            _called_after(self._typed_in.get(_HOST, ""), _SSH), self._taken
        )
        self._fresh.add(_CALLED)

    def asked(self) -> list[Question]:
        """The host, its name, and what ssh is told on top of your own config."""
        typed = self._typed_in
        one = self._one
        aliased = one is not None and bool(one.alias)
        rows: list[Question] = []
        if one is not None and aliased:
            rows.append(
                Question(
                    _ALIAS,
                    t("Alias"),
                    t(
                        "the Host entry it is read from in the ssh config {config}",
                        config=_config_named(one.config),
                    ),
                    needed=not typed.get(_ALIAS, "").strip()
                    and not typed.get(_HOST, "").strip(),
                )
            )
        rows.append(
            Question(
                _HOST,
                t("Host"),
                t("the host to reach instead; blank for what the ssh config says")
                if aliased
                else t("a hostname, an IP address, or user@host:port"),
                needed=not aliased and not typed.get(_HOST, "").strip(),
            )
        )
        if one is None:
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("the name a runtime is given, which -e and /flow name it by"),
                    needed=not typed.get(_CALLED, "").strip(),
                )
            )
        rows.extend(
            [
                Question(
                    _USER,
                    t("User"),
                    t("the user to sign in as; blank for what your ssh config says"),
                ),
                Question(
                    _PORT,
                    t("Port"),
                    t("the port; blank for what your ssh config says, or 22"),
                ),
                Question(
                    _KEY,
                    t("Identity file"),
                    t("the path of the private key"),
                    path=True,
                ),
                Question(_JUMP, t("Proxy jump"), t("the host to jump through, if any")),
                Question(
                    _OPTIONS,
                    t("SSH options"),
                    t("more ssh options, as KEYWORD=VALUE, …"),
                ),
                Question(
                    _WORKDIR,
                    t("Workdir"),
                    t("the working directory where -e names none: /abs or ~/path"),
                ),
                _fallback_row(),
            ]
        )
        return rows

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and calls it after the host being typed, where it is.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        if taken and row == _HOST:
            self._names()
        return taken

    def edited(self) -> None:
        """Takes a host written as ssh takes one -- `user@host:port` -- apart into its rows.

        Into the rows for the login and the port where nothing is written in them yet: one
        somebody typed is theirs. And the name follows what is left.
        """
        super().edited()
        typed = self._typed_in
        host = typed.get(_HOST, "").strip()
        user, at, rest = host.rpartition("@")
        if at and user and not typed.get(_USER, "").strip():
            typed[_USER], host = user, rest
        named, colon, port = host.rpartition(":")
        if colon and named and port.isdigit() and not typed.get(_PORT, "").strip():
            typed[_PORT], host = port, named
        typed[_HOST] = host
        self._names()

    def done_about(self) -> str:
        """What answering it does: saves it, and asks it what it has."""
        name = self._one.name if self._one else self._typed_in.get(_CALLED, "").strip()
        named = f"ssh/{name}"
        does = (
            t("updates the runtime {name}", name=named)
            if self._one
            else t("adds the runtime {name}", name=named)
        )
        return does + _DOT + t("checks its resources")

    def _ask(self) -> None:
        """Says what is being added or corrected, and puts the questions up."""
        self.query_one("#asked", Label).update(
            t("Edit {name}", name=escape(f"ssh/{self._one.name}"))
            if self._one
            else f"{t('New runtime')}{_DOT}{t('SSH host')}"
        )
        self.query_one("#about", Label).update(
            t(
                "A machine flow environments run on. It is reached "
                "with your ssh config and what is set here. A key "
                "is named by its path and never read."
            )
        )
        self._fill()

    def _fields(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Everything the form says of the host besides its name, as the store takes it.

        Raises:
          ValueError: For a port that is not one, or an option with no value.
        """
        port = typed.get(_PORT, "")
        if port and not port.isdigit():
            raise ValueError(
                t(
                    "{what}: {value}",
                    what=t("Port"),
                    value=t("This needs a whole number."),
                )
            )
        fields: dict[str, Any] = {
            "host": typed.get(_HOST, ""),
            "user": typed.get(_USER, ""),
            "port": int(port or 0),
            "identity_file": typed.get(_KEY, ""),
            "proxy_jump": typed.get(_JUMP, ""),
            "options": _options(typed.get(_OPTIONS, "")),
            "workdir": typed.get(_WORKDIR, ""),
            "fallback": _listed(typed.get(_FALLEN_TO, "")),
        }
        if self._one is not None:
            fields |= {
                "alias": typed.get(_ALIAS, ""),
                "config": self._one.config,
                "made": self._one.made,
            }
        return fields

    def action_done(self) -> None:
        """Answers with the host, once `ssh` could be told everything it says."""
        from hmz.model import machines

        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = self._one.name if self._one is not None else typed.get(_CALLED, "")
        if self._one is None and _among(self._saved, _SSH, name) is not None:
            self._wrong = t(
                "A runtime {name} is there already; edit it from "
                "its row, or pick another name.",
                name=f"ssh/{name}",
            )
            self._fill()
            return
        try:
            made = machines.new(_SSH, name, **self._fields(typed))
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self.dismiss(made)


#: The rows of the forms a docker daemon and a docker swarm are written on, by the field or
#: the part of its endpoint each answers.
_ENDPOINT, _SOCKET, _ADDRESS, _TLS, _VIA, _CONTEXT = (
    "endpoint",
    "socket",
    "address",
    "tls_dir",
    "via",
    "context",
)
_IMAGE, _RUNTIME, _ARGS, _CPUS, _MEMORY, _GPUS, _AT_ONCE = (
    "image",
    "runtime",
    "run_args",
    "cpus",
    "memory",
    "gpus",
    "max_containers",
)
_CONSTRAINTS, _TASKS, _RESOURCE, _NODES = (
    "constraints",
    "max_tasks",
    "gpu_resource",
    "nodes",
)

#: The ways a docker daemon is reached, as its form steps through them, and what each is.
_ENDPOINTS = {
    "local": t("the docker daemon this machine uses by default"),
    "socket": t("a daemon's unix socket on this machine"),
    "tcp": t("a daemon listening at an address"),
    "saved ssh host": t("the daemon on an ssh host saved as a runtime"),
    "ssh address": t("the daemon on any host ssh reaches"),
    "context": t("a docker context there already is"),
}

#: What each is called on the row it is picked on.
_ENDPOINT_SAID = {
    "local": t("Local"),
    "socket": t("Socket"),
    "tcp": t("TCP"),
    "saved ssh host": t("Saved SSH host"),
    "ssh address": t("SSH address"),
    "context": t("Context"),
}

#: What each of them but `local` is spelled with, and the row the rest of it is written on.
_REACHED = {
    "ssh address": ("ssh://", _ADDRESS),
    "socket": ("unix://", _SOCKET),
    "tcp": ("tcp://", _ADDRESS),
    "saved ssh host": ("ssh:", _VIA),
    "context": ("context:", _CONTEXT),
}


class _Daemon[T: (DockerRuntime, SwarmRuntime)](Form["Runtime"]):
    """What is reached through a docker daemon, on one form: where, what it is, what it holds.

    The part a docker host and a docker swarm have in common, which is most of either: where
    the daemon is is a row stepped through the ways one is reached, and the rows under it are
    the one that way asks -- a socket, an address, a saved ssh host, a context. Then the name,
    the image, what else docker is told, where it works, and how much of the CPUs and memory
    it may have, each blank for all of it; `detect` asks the daemon and writes what it has in,
    for somebody to type less over. What else each asks is its own form's to say.

    Correcting one asks the same, less the name it is saved under.
    """

    #: The backend it is saved for.
    BACKEND: ClassVar[str] = _DOCKER
    #: What one is called on the form, after `a`.
    KIND: ClassVar[str] = t("Docker container")
    #: What the form says it is, under its title.
    ABOUT: ClassVar[str] = ""
    #: What answering it does besides saving it.
    CHECKS: ClassVar[str] = t("detects the host's resources")
    #: The rows detecting writes into, in the order it walks through them.
    DETECTED: ClassVar[tuple[str, ...]] = (_CPUS, _MEMORY)

    def __init__(
        self, one: T | None = None, *, daemon: str, saved: Sequence[Runtime] = ()
    ) -> None:
        """Initializes the form on one, or on nothing for one being added.

        Args:
          one: The one being corrected, or None to add one.
          daemon: The daemon it is saved on, by name, which detecting asks.
          saved: Every runtime that daemon has.
        """
        super().__init__()
        self._one = one
        self._daemon = daemon
        self._saved = tuple(saved)
        self._taken = frozenset(
            each.name for each in saved if each.backend == self.BACKEND
        )
        #: What to say under the form, as markup: what detecting found, or that it is asking.
        self._noted = ""
        self._detecting = False
        if one is None:
            self._typed_in = {_ENDPOINT: "local"}
            self._names()
            return
        self._typed_in = {
            _ENDPOINT: "local",
            _TLS: one.tls_dir,
            _IMAGE: one.image,
            _ARGS: shlex.join(one.run_args),
            _CPUS: f"{one.cpus:g}" if one.cpus else "",
            _MEMORY: _sized(one.memory, exact=True) if one.memory else "",
            _WORKDIR: one.workdir,
            _FALLEN_TO: ", ".join(one.fallback),
            **self._held(one),
        }
        for kind, (spelled, row) in _REACHED.items():
            if one.endpoint.startswith(spelled):
                self._typed_in |= {_ENDPOINT: kind, row: one.endpoint[len(spelled) :]}
                break

    def _held(self, one: T) -> dict[str, str]:
        """What the rows only this form asks hold, for one being corrected.

        Args:
          one: The one.
        """
        raise NotImplementedError

    def _holds(self) -> list[Question]:
        """The rows under the name, what it may hand out last."""
        raise NotImplementedError

    def _more(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """What the rows only this form asks come to, as the store takes it.

        Args:
          typed: The rows, stripped.

        Raises:
          ValueError: For one that does not read.
        """
        raise NotImplementedError

    def _names(self) -> None:
        """Calls it after where it is, until somebody has typed a name of their own."""
        typed = self._typed_in
        if self._one is not None or (typed.get(_CALLED) and _CALLED not in self._fresh):
            return
        kind = typed.get(_ENDPOINT, "local")
        base = (
            kind
            if kind == "local"
            else _called_after(typed.get(_ADDRESS, ""), self.BACKEND)
            if kind in ("tcp", "ssh address")
            else typed.get(_VIA, "") or self.BACKEND
            if kind == "saved ssh host"
            else typed.get(_CONTEXT, "").strip() or self.BACKEND
            if kind == "context"
            else self.BACKEND
        )
        typed[_CALLED] = _unique(base, self._taken)
        self._fresh.add(_CALLED)

    def _via_host(self) -> Runtime | None:
        """The saved ssh host the `on` row names, or None where it names none."""
        via = self._typed_in.get(_VIA, "")
        return _among(self._saved, _SSH, via) if via else None

    def _endpoint(self) -> str:
        """Where the daemon is, spelled as a runtime spells it."""
        kind = self._typed_in.get(_ENDPOINT, "local")
        if kind not in _REACHED:
            return "local"
        spelled, row = _REACHED[kind]
        return spelled + self._typed_in.get(row, "").strip()

    def worded(self, held: str, value: str) -> str:
        """What a kind of endpoint is called on its row.

        Args:
          held: The row.
          value: The value, as it is kept.

        Returns:
          The kind of endpoint in words, and anything else as it is.
        """
        if held == _ENDPOINT and value in _ENDPOINT_SAID:
            return t(_ENDPOINT_SAID[value])
        return value

    def asked(self) -> list[Question]:
        """Where it is, its name, and what it may hand out."""
        typed = self._typed_in
        kind = typed.get(_ENDPOINT, "local")
        rows = [
            Question(
                _ENDPOINT, t("Endpoint"), _worded(_ENDPOINTS.get(kind, "")), _STEPS
            )
        ]
        if kind == "socket":
            rows.append(
                Question(
                    _SOCKET,
                    t("Socket"),
                    t("the path of the socket, as /run/docker.sock"),
                    needed=not typed.get(_SOCKET, "").strip(),
                    path=True,
                )
            )
        elif kind in ("tcp", "ssh address"):
            rows.append(
                Question(
                    _ADDRESS,
                    t("Address"),
                    t("the host:port to connect to")
                    if kind == "tcp"
                    else t("the host, as [user@]host[:port]"),
                    needed=not typed.get(_ADDRESS, "").strip(),
                )
            )
            if kind == "tcp":
                rows.append(
                    Question(
                        _TLS,
                        t("TLS directory"),
                        t(
                            "the directory holding ca.pem, cert.pem and "
                            "key.pem; blank for none"
                        ),
                        path=True,
                    )
                )
        elif kind == "saved ssh host":
            via = self._via_host()
            rows.append(
                Question(
                    _VIA,
                    t("SSH host"),
                    _machine_line(via)
                    if via is not None
                    else t("the saved ssh host the docker daemon runs on"),
                    _OPENS_ONTO,
                    needed=via is None,
                )
            )
        elif kind == "context":
            rows.append(
                Question(
                    _CONTEXT,
                    t("Context"),
                    t("the name of the docker context"),
                    needed=not typed.get(_CONTEXT, "").strip(),
                )
            )
        if self._one is None:
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("the name a runtime is given, which -e and /flow name it by"),
                    needed=not typed.get(_CALLED, "").strip(),
                )
            )
        # What it may hand out last, over the row that asks the daemon what it has: what is
        # written in there is walked through and typed over, and then the form is done.
        rows.extend(self._holds())
        return rows

    def choices(self, held: str) -> Sequence[str]:
        """The ways a daemon is reached."""
        return list(_ENDPOINTS) if held == _ENDPOINT else ()

    def stepped(self, held: str) -> None:
        """Calls it after where it now is, where nobody has named it.

        Args:
          held: The row that moved.
        """
        del held
        self._names()

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and calls it after where it is as that is typed.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        if taken and row in (_ADDRESS, _CONTEXT):
            self._names()
        return taken

    def edited(self) -> None:
        """Takes a row kept, pasted into or walked off, which the name may follow."""
        super().edited()
        self._names()

    def opens(self, held: str) -> None:
        """Opens the ssh hosts saved here, for the one its daemon is on.

        Args:
          held: The row, which is that one.
        """
        if held == _VIA:
            self._via()

    @work
    async def _via(self) -> None:
        """Asks which saved ssh host the daemon is on, and moves on."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Hosts(
                    _SSH,
                    self._typed_in.get(_VIA, ""),
                    daemon=self._daemon,
                    saved=self._saved,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        if _among(self._saved, _SSH, chosen) is None:
            # Added on the way, and so saved on the daemon since its runtimes were read.
            self._saved = tuple(await read_machines(self._daemon) or ())
        if chosen != self._typed_in.get(_VIA):
            self._typed_in[_VIA], self._wrong = chosen, ""
            self._names()
            self.changed()
        self.kept(_VIA)
        self._fill()

    def beside(self) -> list[Action]:
        """Asking the daemon what it has, beside the button that answers the form."""
        return [
            Action(
                _ACT_DETECT,
                t("Detect"),
                t("asks the host what resources it has, and fills them in"),
                self._detects,
            )
        ]

    def _detected(self, said: _Had) -> dict[str, str]:
        """What detecting writes into each row it fills, by the row: "" for nothing.

        Args:
          said: What the daemon has.
        """
        return {
            _CPUS: f"{said.cpus:g}" if said.cpus else "",
            _MEMORY: _sized(said.memory) if said.memory else "",
        }

    @work
    async def _detects(self) -> None:
        """Asks the daemon what it has, off the loop, and writes it in to be typed over.

        Written in as what the form guessed, so the first letter typed into one replaces it:
        what somebody wants is usually less than all of it, and now they can see how much all
        of it is.
        """
        from hmz.model import machines

        if self._detecting:
            return
        try:
            probe = machines.new(
                self.BACKEND,
                self.BACKEND,
                endpoint=self._endpoint(),
                tls_dir=self._typed_in.get(_TLS, "").strip()
                if self._typed_in.get(_ENDPOINT) == "tcp"
                else "",
            )
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self._detecting, self._wrong = True, ""
        self._noted = t("detecting resources on {name}…", name=escape(self._endpoint()))
        self._fill()
        said = await _checked(self._daemon, probe)
        self._detecting, self._noted = False, ""
        if isinstance(said, str) or not said.reached:
            self._wrong = (
                said
                if isinstance(said, str)
                else t("The docker daemon did not answer: {why}", why=said.said)
            )
            self._fill()
            return
        for held, value in self._detected(said).items():
            if value:
                self._typed_in[held] = value
                self._fresh.add(held)
        failed = _failed(said)
        self._noted = escape(t("detected {has}; filled in", has=_has(said))) + (
            f"\n{iffy(escape(failed))}" if failed else ""
        )
        self.changed()
        self._fill()
        # On the first of them, for the typing over, from the button that asked. Moved now
        # rather than by `focus`, which leaves it to a message after this: what detecting
        # wrote in and where the focus is are one change, never seen one without the other.
        rows = [one.held for one in self._now or []]
        if _CPUS in rows:
            listing = self.query_one("#choices", OptionList)
            listing.highlighted = rows.index(_CPUS)
            self.set_focus(listing)
            self._fill()

    def kept(self, row: str) -> None:
        """Moves on to the next of what detecting wrote in, while there is one to type over.

        Args:
          row: The row, by id.
        """
        rows = [one.held for one in self.asked()]
        detected = self.DETECTED
        if row in detected and row in rows:
            onward = [
                at
                for at, held in enumerate(rows)
                if at > rows.index(row) and held in detected and held in self._fresh
            ]
            if onward:
                self.query_one("#choices", OptionList).highlighted = onward[0]
                return
        super().kept(row)

    def note(self) -> str:
        """What detecting found, or that it is asking."""
        return self._noted

    def done_about(self) -> str:
        """What answering it does: saves it, and asks the daemon what it has."""
        name = self._one.name if self._one else self._typed_in.get(_CALLED, "").strip()
        named = f"{self.BACKEND}/{name}"
        does = (
            t("updates the runtime {name}", name=named)
            if self._one
            else t("adds the runtime {name}", name=named)
        )
        return does + _DOT + t(self.CHECKS)

    def _ask(self) -> None:
        """Says what is being added or corrected, and puts the questions up."""
        self.query_one("#asked", Label).update(
            t("Edit {name}", name=escape(f"{self.BACKEND}/{self._one.name}"))
            if self._one
            else f"{t('New runtime')}{_DOT}{t(self.KIND)}"
        )
        self.query_one("#about", Label).update(t(self.ABOUT))
        self._fill()

    def _fields(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Everything the form says of it besides its name, as the store takes it.

        Raises:
          ValueError: For an amount that is not one, or run args that do not split.
        """
        tls = typed.get(_TLS, "")
        try:
            Path(tls).expanduser()
        except (
            RuntimeError
        ):  # `~somebody` nobody is, which would crash whatever reads it
            raise ValueError(
                t(
                    "The TLS directory {path} is under the home "
                    "directory of a user there is not.",
                    path=repr(tls),
                )
            ) from None
        try:
            argv = shlex.split(typed.get(_ARGS, ""))
        except ValueError as why:
            raise ValueError(
                t("{what}: {value}", what=t("Run arguments"), value=why)
            ) from None
        return {
            "endpoint": self._endpoint(),
            "tls_dir": tls if typed.get(_ENDPOINT) == "tcp" else "",
            "image": typed.get(_IMAGE, ""),
            "run_args": argv,
            "cpus": _number(typed.get(_CPUS, ""), t("CPUs")),
            "memory": _bytes(typed[_MEMORY]) if typed.get(_MEMORY) else 0,
            "workdir": typed.get(_WORKDIR, ""),
            "fallback": _listed(typed.get(_FALLEN_TO, "")),
            # Not on the form: what it was saved with, kept.
            "name_prefix": self._one.name_prefix if self._one is not None else "",
            **self._more(typed),
        }

    def action_done(self) -> None:
        """Answers with it, once everything said of it reads."""
        from hmz.model import machines

        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = self._one.name if self._one is not None else typed.get(_CALLED, "")
        if self._one is None and _among(self._saved, self.BACKEND, name) is not None:
            self._wrong = t(
                "A runtime {name} is there already; edit it from "
                "its row, or pick another name.",
                name=f"{self.BACKEND}/{name}",
            )
            self._fill()
            return
        try:
            made = machines.new(self.BACKEND, name, **self._fields(typed))
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self.dismiss(made)


def _how_many(said: str, what: str) -> int:
    """A count a form was given, or 0 for none.

    Raises:
      ValueError: For one that is not a whole number.
    """
    if said and not said.isdigit():
        raise ValueError(
            t("{what}: {value}", what=what, value=t("This needs a whole number."))
        )
    return int(said or 0)


class Docking(_Daemon["DockerRuntime"]):
    """A docker daemon, on one form: where it is, what it is called, what it may hand out.

    Where it is is a row stepped through the ways a daemon is reached, and the rows under it
    are the one that way asks: a socket, an address, a saved ssh host, a context. What it may
    hand out -- CPUs, memory, GPUs -- is each blank for all it has, and `detect` asks the
    daemon and writes what it has in, for somebody to type less over.

    Correcting one asks the same, less the name it is saved under.
    """

    BACKEND: ClassVar[str] = _DOCKER
    KIND: ClassVar[str] = t("Docker container")
    ABOUT: ClassVar[str] = t(
        "A docker daemon flow environments run on, in "
        "containers: on this machine, over ssh, or at an "
        "address. Flows on it are held to the resources "
        "set here."
    )
    DETECTED: ClassVar[tuple[str, ...]] = (_CPUS, _MEMORY, _GPUS)

    def _held(self, one: DockerRuntime) -> dict[str, str]:
        """Its OCI runtime, its GPUs and how many containers it may run.

        Args:
          one: The daemon.
        """
        return {
            _RUNTIME: one.runtime,
            _GPUS: ", ".join(one.gpus),
            _AT_ONCE: str(one.max_containers) if one.max_containers else "",
        }

    def _holds(self) -> list[Question]:
        """The image, how a container is run, where it works, and what it may hand out."""
        return [
            Question(
                _IMAGE,
                t("Image@@container"),
                t("the image an environment starts from, unless the flow names one"),
            ),
            Question(
                _RUNTIME,
                t("OCI runtime"),
                t("an OCI runtime, like nvidia; blank for the daemon's own"),
            ),
            Question(_ARGS, t("Run arguments"), t("more arguments for docker run")),
            Question(
                _AT_ONCE,
                t("Max containers"),
                t("the most containers running at once; blank for no limit"),
            ),
            Question(
                _WORKDIR,
                t("Workdir"),
                t("the working directory where -e names none"),
            ),
            _fallback_row(),
            Question(_CPUS, t("CPUs"), t("the most CPUs; blank for all the host has")),
            Question(
                _MEMORY,
                t("Memory"),
                t("the most memory, like 64G; blank for all the host has"),
            ),
            Question(
                _GPUS, t("GPUs"), t("GPU ids, like 0, 1; blank for all the host has")
            ),
        ]

    def _detected(self, said: _Had) -> dict[str, str]:
        """Its CPUs and memory, and the GPUs that answer.

        Args:
          said: What the daemon has.
        """
        # Those that answer, where it could say: a GPU listed but failed is one no container
        # is handed, and one saved to be handed out is one a check says lacks.
        return super()._detected(said) | {
            _GPUS: ", ".join(said.gpus if said.usable is None else said.usable)
        }

    def _more(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Its OCI runtime, its GPUs and how many containers it may run.

        Raises:
          ValueError: For a count that is not one.
        """
        kept = self._one
        return {
            "runtime": typed.get(_RUNTIME, ""),
            "gpus": [one for one in re.split(r"[,\s]+", typed.get(_GPUS, "")) if one],
            "max_containers": _how_many(typed.get(_AT_ONCE, ""), t("Max containers")),
            "gpu_memory": kept.gpu_memory if kept is not None else 0,
            # Not on this form, as the GPUs' memory is not: kept as they were, so that
            # correcting a runtime here takes none of them away.
            "container": kept.container if kept is not None else "",
            "exec_user": kept.exec_user if kept is not None else "",
            "exec_env": list(kept.exec_env) if kept is not None else [],
            "exec_wrapper": list(kept.exec_wrapper) if kept is not None else [],
        }


def _pairs(said: str) -> dict[str, str]:
    """A swarm's nodes as a form was given them: `HOSTNAME=SSH-HOST`, a comma apart.

    Raises:
      ValueError: For one that says no ssh host.
    """
    held: dict[str, str] = {}
    for one in (part.strip() for part in said.split(",")):
        if not one:
            continue
        node, _, via = one.partition("=")
        if not node.strip() or not via.strip():
            raise ValueError(
                t(
                    "The swarm node {said} is not written as HOSTNAME=SSH-HOST.",
                    said=repr(one),
                )
            )
        held[node.strip()] = via.strip()
    return held


class Swarming(_Daemon["SwarmRuntime"]):
    """A docker swarm, on one form: where its manager is, what its tasks may have, and where.

    The manager is reached every way a docker daemon is, on the rows a docker host's form
    has -- `local` being the swarm this machine manages. Under it, where a task may be put:
    the constraints `docker service create` is told, and which generic resource the nodes
    advertise their GPUs as. What all of its tasks together may reserve -- CPUs, memory -- is
    a quota rather than a host's size, each blank for none, and `detect` writes in what the
    nodes that may take a task have all told. No OCI runtime and no GPU ids: a service is
    told neither.

    The nodes row is for a node not reached at `ssh://<its address>`: its host name and the
    saved ssh host or the destination that does reach it, which is how what a task does gets
    to the node the swarm put it on.

    Correcting one asks the same, less the name it is saved under.
    """

    BACKEND: ClassVar[str] = _DOCKER_SWARM
    KIND: ClassVar[str] = t("Docker swarm")
    ABOUT: ClassVar[str] = t(
        "A docker swarm flow environments run on as "
        "services of one task, placed on whichever node "
        "has room. It is reached through a manager's "
        "daemon: on this machine, over ssh, or at an "
        "address. Flows on it are held to the quota set "
        "here."
    )
    CHECKS: ClassVar[str] = t("checks its nodes")

    def _held(self, one: SwarmRuntime) -> dict[str, str]:
        """Its constraints, GPU resource, nodes and how many tasks it may run.

        Args:
          one: The swarm.
        """
        return {
            _CONSTRAINTS: ", ".join(one.constraints),
            _TASKS: str(one.max_tasks) if one.max_tasks else "",
            _RESOURCE: one.gpu_resource,
            _NODES: ", ".join(f"{node}={via}" for node, via in one.nodes.items()),
        }

    def _holds(self) -> list[Question]:
        """The image, where a task is put and reached, and what its tasks may reserve."""
        return [
            Question(
                _IMAGE,
                t("Image@@container"),
                t(
                    "the image an environment starts from, unless the "
                    "flow names one; every node pulls it"
                ),
            ),
            Question(
                _ARGS, t("Run arguments"), t("more arguments for docker service create")
            ),
            Question(
                _CONSTRAINTS,
                t("Constraints"),
                t("placement constraints, like node.labels.gpu==true, …"),
            ),
            Question(
                _TASKS,
                t("Max tasks"),
                t("the most tasks running at once; blank for no limit"),
            ),
            Question(
                _NODES,
                t("Nodes"),
                t(
                    "how each node is reached, as HOSTNAME=SSH-HOST, "
                    "…; blank to reach each at ssh://its address"
                ),
            ),
            Question(
                _WORKDIR,
                t("Workdir"),
                t("the working directory, on every node, where -e names none"),
            ),
            _fallback_row(),
            Question(
                _RESOURCE,
                t("GPU resource"),
                t(
                    "the generic resource nodes advertise their GPUs "
                    "as, like NVIDIA-GPU"
                ),
            ),
            Question(
                _CPUS,
                t("CPUs"),
                t("the CPUs all tasks may reserve between them; blank for no quota"),
            ),
            Question(
                _MEMORY,
                t("Memory"),
                t(
                    "the memory all tasks may reserve between them, "
                    "like 64G; blank for no quota"
                ),
            ),
        ]

    def _more(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Its constraints, GPU resource, nodes and how many tasks it may run.

        Raises:
          ValueError: For a count that is not one, or a node with no ssh host.
        """
        return {
            "constraints": [
                one.strip()
                for one in typed.get(_CONSTRAINTS, "").split(",")
                if one.strip()
            ],
            "max_tasks": _how_many(typed.get(_TASKS, ""), t("Max tasks")),
            "gpu_resource": typed.get(_RESOURCE, ""),
            "nodes": _pairs(typed.get(_NODES, "")),
        }


class Containing(Form["Runtime"]):
    """This Mac's Apple containers, on one form: what they are called, and what they may have.

    What a docker host's form asks, less where the daemon is: Apple's `container` is this
    Mac's and no other's. The name, where an agent's harness runs, the image, what else
    `container run` is told, how many containers at once, where it works, what it falls back
    to, and how much of the Mac's CPUs and memory its containers may have between them, each
    blank for all of it; `detect` asks `container` and writes what the Mac has in, for
    somebody to type less over. No GPUs: a container of Apple's is given none.

    Correcting one asks the same, less the name it is saved under.
    """

    #: What one is called, after `a`.
    KIND: ClassVar[str] = t("Apple container")
    #: The rows detecting writes into, in the order it walks through them.
    DETECTED: ClassVar[tuple[str, ...]] = (_CPUS, _MEMORY)

    def __init__(
        self,
        one: AppleContainerRuntime | None = None,
        *,
        daemon: str,
        saved: Sequence[Runtime] = (),
    ) -> None:
        """Initializes the form on one, or on nothing for one being added.

        Args:
          one: The one being corrected, or None to add one.
          daemon: The daemon it is saved on, by name, which detecting asks.
          saved: Every runtime that daemon has.
        """
        super().__init__()
        self._one = one
        self._daemon = daemon
        self._saved = tuple(saved)
        #: What to say under the form, as markup: what detecting found, or that it is asking.
        self._noted = ""
        self._detecting = False
        if one is None:
            # Called `local` unless that is taken, as a docker host here is.
            taken = frozenset(each.name for each in saved if each.backend == _APPLE)
            self._typed_in = {_CALLED: _unique("local", taken)}
            self._fresh.add(_CALLED)
            return
        self._typed_in = {
            _IMAGE: one.image,
            _ARGS: shlex.join(one.run_args),
            _AT_ONCE: str(one.max_containers) if one.max_containers else "",
            _WORKDIR: one.workdir,
            _FALLEN_TO: ", ".join(one.fallback),
            _CPUS: f"{one.cpus:g}" if one.cpus else "",
            _MEMORY: _sized(one.memory, exact=True) if one.memory else "",
        }

    def asked(self) -> list[Question]:
        """Its name, where its harness runs, how a container is run, and what it may have."""
        rows: list[Question] = []
        if self._one is None:
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("the name a runtime is given, which -e and /flow name it by"),
                    needed=not self._typed_in.get(_CALLED, "").strip(),
                )
            )
        return [
            *rows,
            Question(
                _IMAGE,
                t("Image@@container"),
                t("the image an environment starts from, unless the flow names one"),
            ),
            Question(_ARGS, t("Run arguments"), t("more arguments for container run")),
            Question(
                _AT_ONCE,
                t("Max containers"),
                t("the most containers running at once; blank for no limit"),
            ),
            Question(
                _WORKDIR,
                t("Workdir"),
                t("the working directory where -e names none"),
            ),
            _fallback_row(),
            Question(_CPUS, t("CPUs"), t("the most CPUs; blank for all this Mac has")),
            Question(
                _MEMORY,
                t("Memory"),
                t("the most memory, like 16G; blank for all this Mac has"),
            ),
        ]

    def beside(self) -> list[Action]:
        """Asking what the Mac has, beside the button that answers the form."""
        return [
            Action(
                _ACT_DETECT,
                t("Detect"),
                t("asks this Mac what resources it has, and fills them in"),
                self._detects,
            )
        ]

    @work
    async def _detects(self) -> None:
        """Asks what the Mac has, off the loop, and writes it in to be typed over."""
        from hmz.model import machines

        if self._detecting:
            return
        self._detecting, self._wrong = True, ""
        self._noted = t("detecting resources on this Mac…")
        self._fill()
        said = await _checked(self._daemon, machines.new(_APPLE, "local"))
        self._detecting, self._noted = False, ""
        if isinstance(said, str) or not said.reached:
            self._wrong = (
                said
                if isinstance(said, str)
                else t("Apple's container did not answer: {why}.", why=said.said)
            )
            self._fill()
            return
        for held, value in (
            (_CPUS, f"{said.cpus:g}" if said.cpus else ""),
            (_MEMORY, _sized(said.memory) if said.memory else ""),
        ):
            if value:
                self._typed_in[held] = value
                self._fresh.add(held)
        self._noted = escape(t("detected {has}; filled in", has=_has(said)))
        self.changed()
        self._fill()
        # On the first of them, for the typing over, from the button that asked. Moved now
        # rather than by `focus`, which leaves it to a message after this: what detecting
        # wrote in and where the focus is are one change, never seen one without the other.
        rows = [one.held for one in self._now or []]
        if _CPUS in rows:
            listing = self.query_one("#choices", OptionList)
            listing.highlighted = rows.index(_CPUS)
            self.set_focus(listing)
            self._fill()

    def kept(self, row: str) -> None:
        """Moves on to the next of what detecting wrote in, while there is one to type over.

        Args:
          row: The row, by id.
        """
        rows = [one.held for one in self.asked()]
        if row in self.DETECTED and row in rows:
            onward = [
                at
                for at, held in enumerate(rows)
                if at > rows.index(row)
                and held in self.DETECTED
                and held in self._fresh
            ]
            if onward:
                self.query_one("#choices", OptionList).highlighted = onward[0]
                return
        super().kept(row)

    def note(self) -> str:
        """What detecting found, or that it is asking."""
        return self._noted

    def done_about(self) -> str:
        """What answering it does: saves it, and asks what the Mac has."""
        name = self._one.name if self._one else self._typed_in.get(_CALLED, "").strip()
        named = f"{_APPLE}/{name}"
        does = (
            t("updates the runtime {name}", name=named)
            if self._one
            else t("adds the runtime {name}", name=named)
        )
        return does + _DOT + t("detects the host's resources")

    def _ask(self) -> None:
        """Says what is being added or corrected, and puts the questions up."""
        self.query_one("#asked", Label).update(
            t("Edit {name}", name=escape(f"{_APPLE}/{self._one.name}"))
            if self._one
            else f"{t('New runtime')}{_DOT}{t(self.KIND)}"
        )
        self.query_one("#about", Label).update(
            t(
                "This Mac, where flow environments run in Linux "
                "containers of Apple's container, each a small "
                "virtual machine of its own. Flows on it are held "
                "to the resources set here."
            )
        )
        self._fill()

    def _fields(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Everything the form says of it besides its name, as the store takes it.

        Raises:
          ValueError: For an amount that is not one, or run args that do not split.
        """
        try:
            argv = shlex.split(typed.get(_ARGS, ""))
        except ValueError as why:
            raise ValueError(
                t("{what}: {value}", what=t("Run arguments"), value=why)
            ) from None
        return {
            "image": typed.get(_IMAGE, ""),
            "run_args": argv,
            "cpus": _number(typed.get(_CPUS, ""), t("CPUs")),
            "memory": _bytes(typed[_MEMORY]) if typed.get(_MEMORY) else 0,
            "max_containers": _how_many(typed.get(_AT_ONCE, ""), t("Max containers")),
            "workdir": typed.get(_WORKDIR, ""),
            "fallback": _listed(typed.get(_FALLEN_TO, "")),
        }

    def action_done(self) -> None:
        """Answers with it, once everything said of it reads."""
        from hmz.model import machines

        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = self._one.name if self._one is not None else typed.get(_CALLED, "")
        if self._one is None and _among(self._saved, _APPLE, name) is not None:
            self._wrong = t(
                "A runtime {name} is there already; edit it from "
                "its row, or pick another name.",
                name=f"{_APPLE}/{name}",
            )
            self._fill()
            return
        try:
            made = machines.new(_APPLE, name, **self._fields(typed))
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self.dismiss(made)


#: The rows of the form a Slurm cluster is written on, by the field each answers: what
#: `sbatch` is told, and how many jobs it may have and for how long one waits.
_PARTITION, _CHARGED, _QOS, _TIME_LIMIT, _CONSTRAINT, _PYTHON, _JOBS, _WAIT = (
    "partition",
    "account",
    "qos",
    "time",
    "constraint",
    "python",
    "max_jobs",
    "max_wait",
)

#: How a job's node is reached once it runs, as the `via` row steps through them.
_SLURM_VIAS = {
    "srun": t("a step of the job for each connection, which every cluster allows"),
    "tcp": t("a port the job serves, which needs this machine to reach its nodes"),
}


class Slurming(Form["Runtime"]):
    """The Slurm cluster this machine submits to, on one form: what its jobs are submitted under.

    No daemon to say where: the cluster is the one this machine's `sbatch` submits to. The
    partition first, the name following it until somebody types over it, so that a cluster's
    partitions are a runtime apiece; then what else `sbatch` is told -- the account, the
    quality of service, the time, the node features, each blank for the cluster's own -- the
    Python its nodes run the serving half with, how a job's node is reached, and what all of
    its jobs together may reserve, how many jobs at once and how long one waits for a node,
    each blank for no limit.

    Correcting one asks the same, less the name it is saved under.
    """

    #: What one is called, after `a`.
    KIND: ClassVar[str] = t("Slurm cluster")

    def __init__(
        self, one: SlurmRuntime | None = None, *, saved: Sequence[Runtime] = ()
    ) -> None:
        """Initializes the form on one, or on nothing for one being added.

        Args:
          one: The one being corrected, or None to add one.
          saved: Every runtime the daemon it is saved on has.
        """
        super().__init__()
        self._one = one
        self._saved = tuple(saved)
        #: What Slurm clusters are saved as: the name is written in per keystroke.
        self._taken = frozenset(each.name for each in saved if each.backend == _SLURM)
        if one is None:
            self._typed_in = {_VIA: "srun"}
            self._names()
            return
        self._typed_in = {
            _PARTITION: one.partition,
            _CHARGED: one.account,
            _QOS: one.qos,
            _TIME_LIMIT: one.time,
            _CONSTRAINT: one.constraint,
            _PYTHON: one.python,
            _VIA: one.via,
            _ARGS: shlex.join(one.run_args),
            _JOBS: str(one.max_jobs) if one.max_jobs else "",
            _WAIT: str(one.max_wait) if one.max_wait else "",
            _WORKDIR: one.workdir,
            _FALLEN_TO: ", ".join(one.fallback),
            _CPUS: f"{one.cpus:g}" if one.cpus else "",
            _MEMORY: _sized(one.memory, exact=True) if one.memory else "",
        }

    def _names(self) -> None:
        """Calls it after its partition, until somebody has typed a name of their own."""
        if self._one is not None:
            return
        if self._typed_in.get(_CALLED) and _CALLED not in self._fresh:
            return
        self._typed_in[_CALLED] = _unique(
            _called_after(self._typed_in.get(_PARTITION, ""), _SLURM), self._taken
        )
        self._fresh.add(_CALLED)

    def asked(self) -> list[Question]:
        """Its partition, its name, what `sbatch` is told, and what its jobs may have."""
        rows = [
            Question(
                _PARTITION,
                t("Partition"),
                t(
                    "the partition jobs are submitted to; blank for "
                    "the cluster's default"
                ),
            ),
        ]
        if self._one is None:
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("the name a runtime is given, which -e and /flow name it by"),
                    needed=not self._typed_in.get(_CALLED, "").strip(),
                )
            )
        return [
            *rows,
            Question(
                _CHARGED,
                t("Account"),
                t("the Slurm account jobs are charged to; blank for your default"),
            ),
            Question(
                _QOS, t("QoS"), t("the quality of service; blank for the default")
            ),
            Question(
                _TIME_LIMIT,
                t("Time"),
                t("the longest a job may run, like 4:00:00; blank for the partition's"),
            ),
            Question(
                _CONSTRAINT,
                t("Constraint"),
                t("the node features a job needs, like a100"),
            ),
            Question(
                _PYTHON,
                t("Python"),
                t(
                    "a Python 3.12 or newer on its nodes, as /abs or "
                    "~/path; blank for the nodes' own"
                ),
            ),
            Question(
                _VIA,
                t("Via"),
                _worded(_SLURM_VIAS.get(self._typed_in.get(_VIA, ""), "")),
                _STEPS,
            ),
            Question(_ARGS, t("Run arguments"), t("more arguments for sbatch")),
            Question(
                _JOBS,
                t("Max jobs"),
                t("the most jobs running at once; blank for no limit"),
            ),
            Question(
                _WAIT,
                t("Max wait"),
                t(
                    "the seconds a job may wait for a node; blank for "
                    "as long as it takes"
                ),
            ),
            Question(
                _WORKDIR,
                t("Workdir"),
                t("the working directory, on every node, where -e names none"),
            ),
            _fallback_row(),
            Question(
                _CPUS,
                t("CPUs"),
                t("the CPUs all jobs may reserve between them; blank for no quota"),
            ),
            Question(
                _MEMORY,
                t("Memory"),
                t(
                    "the memory all jobs may reserve between them, "
                    "like 64G; blank for no quota"
                ),
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """The ways a job's node is reached."""
        return list(_SLURM_VIAS) if held == _VIA else ()

    def means(self, held: str, value: str) -> str:
        """What each way a job's node is reached is, on the list it is picked from.

        Args:
          held: The row.
          value: The way.

        Returns:
          A few words.
        """
        del held
        return _worded(_SLURM_VIAS.get(value, ""))

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and calls it after the partition being typed, where it is.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        if taken and row == _PARTITION:
            self._names()
        return taken

    def edited(self) -> None:
        """Takes a row kept, pasted into or walked off, which the name may follow."""
        super().edited()
        self._names()

    def done_about(self) -> str:
        """What answering it does: saves it, and asks the cluster what its partition has."""
        name = self._one.name if self._one else self._typed_in.get(_CALLED, "").strip()
        named = f"{_SLURM}/{name}"
        does = (
            t("updates the runtime {name}", name=named)
            if self._one
            else t("adds the runtime {name}", name=named)
        )
        return does + _DOT + t("checks the nodes of its partition")

    def _ask(self) -> None:
        """Says what is being added or corrected, and puts the questions up."""
        self.query_one("#asked", Label).update(
            t("Edit {name}", name=escape(f"{_SLURM}/{self._one.name}"))
            if self._one
            else f"{t('New runtime')}{_DOT}{t(self.KIND)}"
        )
        self.query_one("#about", Label).update(
            t(
                "The Slurm cluster this machine submits to, where "
                "each flow environment is a job of its own, placed "
                "on whichever node of its partition has room. "
                "Flows on it are held to the quota set here."
            )
        )
        self._fill()

    def _fields(self, typed: Mapping[str, str]) -> dict[str, Any]:
        """Everything the form says of it besides its name, as the store takes it.

        Raises:
          ValueError: For an amount that is not one, or run args that do not split.
        """
        try:
            argv = shlex.split(typed.get(_ARGS, ""))
        except ValueError as why:
            raise ValueError(
                t("{what}: {value}", what=t("Run arguments"), value=why)
            ) from None
        return {
            "partition": typed.get(_PARTITION, ""),
            "account": typed.get(_CHARGED, ""),
            "qos": typed.get(_QOS, ""),
            "time": typed.get(_TIME_LIMIT, ""),
            "constraint": typed.get(_CONSTRAINT, ""),
            "python": typed.get(_PYTHON, ""),
            "via": typed.get(_VIA, "") or "srun",
            "run_args": argv,
            "cpus": _number(typed.get(_CPUS, ""), t("CPUs")),
            "memory": _bytes(typed[_MEMORY]) if typed.get(_MEMORY) else 0,
            "max_jobs": _how_many(typed.get(_JOBS, ""), t("Max jobs")),
            "max_wait": _how_many(typed.get(_WAIT, ""), t("Max wait")),
            "workdir": typed.get(_WORKDIR, ""),
            "fallback": _listed(typed.get(_FALLEN_TO, "")),
        }

    def action_done(self) -> None:
        """Answers with it, once everything said of it reads."""
        from hmz.model import machines

        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = self._one.name if self._one is not None else typed.get(_CALLED, "")
        if self._one is None and _among(self._saved, _SLURM, name) is not None:
            self._wrong = t(
                "A runtime {name} is there already; edit it from "
                "its row, or pick another name.",
                name=f"{_SLURM}/{name}",
            )
            self._fill()
            return
        try:
            made = machines.new(_SLURM, name, **self._fields(typed))
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        self.dismiss(made)


class Imported(NamedTuple):
    """Which hosts of an ssh config to save, as the form they are switched on in answers.

    Attributes:
      config: The config, or None for the user's own.
      names: The hosts to save, by their `Host`.
      again: The ones saved already to save again, over what an import left.
      left: The ones switched off.
    """

    config: str | None
    names: tuple[str, ...] = ()
    again: tuple[str, ...] = ()
    left: tuple[str, ...] = ()


#: The row an import is told which ssh config to read on, and what each host's switch is put
#: up under, in front of its `Host`.
_CONFIG = "config"
_HOSTED = "host:"


class Importing(Form[Imported]):
    """The hosts an ssh config names, each switched on or off, saved from the button that answers.

    Read by the daemon as `ssh -G` reads them -- the machine, the login, the port, the key,
    the jump host, `Include` and `Match` and all -- off the drawing path: it is a program.
    Each is switched on unless it is saved already, so bringing in a config's new hosts is
    the one row. The config is the user's own on the daemon's machine unless the first row
    says another file there, and nothing here writes to it: a host imported goes on reading
    it, so the config stays the one place it is written.
    """

    def __init__(self, daemon: str, saved: Sequence[Runtime]) -> None:
        """Initializes the form on the user's own config, read once it is up.

        Args:
          daemon: The daemon the hosts are saved on, by name, whose machine's own ssh config
            is the one read unless another file of that machine is typed.
          saved: The runtimes saved on it already.
        """
        super().__init__()
        self._daemon = daemon
        # Written in as a guess, so that a path typed over it replaces it.
        self._typed_in = {_CONFIG: _OWN_CONFIG}
        self._fresh.add(_CONFIG)
        self._hosts: list[SSHHost] = []
        #: What the hosts were last read from, as the row said it, or None before they were.
        self._read: str | None = None
        self._reading = False
        #: The ssh hosts saved already, by name: what an import would write over.
        self._saved = {one.name: one for one in saved if one.backend == _SSH}
        #: Why a host starts switched off, by its `Host`, for the ones that do.
        self._off: dict[str, str] = {}

    def _config(self) -> str | None:
        """The config to read, or None for the user's own -- which ssh reads with the system's."""
        said = self._typed_in.get(_CONFIG, "").strip()
        try:
            own = not said or Path(said).expanduser() == Path(_OWN_CONFIG).expanduser()
        except (
            RuntimeError
        ):  # `~somebody` nobody is: a path that reads nothing, said so
            own = False
        if own:
            return None
        if self._daemon == LOCAL_DAEMON and not said.startswith("~"):
            # Typed in this terminal, where a relative path is under its directory: the
            # daemon reading it was started somewhere else.
            return str(Path(said).absolute())
        return said

    def _standing(self, found: Sequence[SSHHost]) -> dict[str, str]:
        """Why each host that starts switched off does, by its `Host`.

        Read as the store names an imported host -- its `Host`, anything a name cannot hold
        made a dash -- since that name is what it would be saved under: a host saved under it
        already, one typed in under it, and one an earlier host takes it from.
        """
        from hmz.model.machines import IMPORTED, imported_as

        off: dict[str, str] = {}
        taken: dict[str, str] = {}
        for one in found:
            name = imported_as(one.alias)
            saved = self._saved.get(name)
            if not name:
                off[one.alias] = t("That name is not allowed.")
            elif name in taken:
                off[one.alias] = t(
                    "another host of the config, {other}, already "
                    "takes the name {name}",
                    other=taken[name],
                    name=name,
                )
            elif saved is not None and saved.made != IMPORTED:
                off[one.alias] = t(
                    "a runtime added by hand is saved as {name} already", name=name
                )
            elif saved is not None:
                off[one.alias] = t("Imported")
            taken.setdefault(name, one.alias)
        return off

    def _hosts_named(self) -> list[SSHHost]:
        """The hosts of the config the first row names, as the daemon's `ssh -G` reads them.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be read, saying why.
        """
        from hmz.model.machines import SSHHost

        config = self._config()
        listed = _rpc(
            self._daemon,
            "runtimes.hosts",
            {"config": config} if config is not None else {},
        )
        return [
            SSHHost(
                str(one.get("alias") or ""),
                str(one.get("host") or ""),
                str(one.get("user") or ""),
                int(one.get("port") or 0),
                tuple(str(each) for each in one.get("identity_files") or ()),
                str(one.get("proxy_jump") or ""),
            )
            for one in listed.get("hosts") or ()
        ]

    def _on(self, alias: str) -> bool:
        """Whether one host is switched on to be imported."""
        return self._typed_in.get(f"{_HOSTED}{alias}") == _YES

    def asked(self) -> list[Question]:
        """The config, and a switch per host it names."""
        rows = [
            Question(
                _CONFIG,
                t("SSH config"),
                t("the ssh config to read: your own, or another file"),
                needed=not self._typed_in.get(_CONFIG, "").strip(),
                path=True,
            )
        ]
        rows.extend(
            Question(f"{_HOSTED}{one.alias}", one.alias, self._about_host(one), _STEPS)
            for one in self._hosts
        )
        return rows

    def _about_host(self, one: SSHHost) -> str:
        """What a host's row says: where it reaches, as whom, with what, and if it is saved."""
        said = [
            f"{one.user}@{one.host}:{one.port}"
            if one.user
            else f"{one.host}:{one.port}",
            *(
                (
                    t(
                        "{what}: {value}",
                        what=t("Identity file"),
                        value=", ".join(one.identity_files),
                    ),
                )
                if one.identity_files
                else ()
            ),
            *(
                (t("{what}: {value}", what=t("Proxy jump"), value=one.proxy_jump),)
                if one.proxy_jump
                else ()
            ),
            *((self._off[one.alias],) if one.alias in self._off else ()),
        ]
        return _DOT.join(said)

    def choices(self, held: str) -> Sequence[str]:
        """On and off, for a host."""
        return (_YES, _NO) if held.startswith(_HOSTED) else ()

    def note(self) -> str:
        """That the config is being read, or that it names nothing."""
        if self._reading:
            return t("Reading {name}…", name=escape(self._typed_in.get(_CONFIG, "")))
        if self._read is not None and not self._hosts and not self._wrong:
            return t("It names no host.")
        return ""

    def done_about(self) -> str:
        """What answering it does: which hosts it saves."""
        on = [one.alias for one in self._hosts if self._on(one.alias)]
        if not on:
            return t("imports nothing until a host is ticked")
        # Three by name, which a row has room for, and a count past that.
        return (
            t("imports the hosts {hosts}", hosts=", ".join(on))
            if len(on) <= 3  # noqa: PLR2004
            else t("imports {n} hosts", n=len(on))
        )

    def edited(self) -> None:
        """Reads the hosts again once the config the first row names has changed."""
        super().edited()
        if self._typed_in.get(_CONFIG, "").strip() != self._read:
            self._reads()

    def _ask(self) -> None:
        """Says what an import is, puts the form up, and reads the config."""
        self.query_one("#asked", Label).update(t("Import SSH hosts"))
        self.query_one("#about", Label).update(
            t(
                "Hosts of an ssh config, as ssh reads it. Each is "
                "saved under its Host name and goes on being read "
                "from the config, which is never written."
            )
        )
        self._fill()
        self._reads()

    @work(exclusive=True)
    async def _reads(self) -> None:
        """Reads the hosts the config names, off the loop, and lands on the row that imports.

        Exclusive, so that a config typed while another is being read is the one read.
        """
        import asyncio

        said = self._typed_in.get(_CONFIG, "").strip()
        self._reading, self._wrong = True, ""
        self._fill()
        try:
            found = await asyncio.to_thread(self._hosts_named)
        except _UNREACHED as why:  # no ssh, or a config nobody's home holds
            found, self._wrong = [], f"{said}: {why}"
        self._reading, self._read, self._hosts = False, said, found
        self._off = self._standing(found)
        for one in found:
            self._typed_in.setdefault(
                f"{_HOSTED}{one.alias}", _NO if one.alias in self._off else _YES
            )
        self._fill()
        if any(self._on(one.alias) for one in found):
            # On the button that imports them, now that there is something to import.
            self.query_one(f"#{_act(_ACT_DONE)}", Button).focus()

    def action_done(self) -> None:
        """Answers with the hosts switched on, once there are any."""
        if self._reading:
            self._wrong = t("Reading SSH config…")
        elif not any(self._on(one.alias) for one in self._hosts):
            self._wrong = t("Pick a host of your SSH config.")
        if self._wrong:
            self._fill()
            return
        on = [one.alias for one in self._hosts if self._on(one.alias)]
        # Switched on over one saved already is saving it again, which the store is told.
        again = {alias for alias in on if alias in self._off}
        self.dismiss(
            Imported(
                self._config(),
                tuple(alias for alias in on if alias not in again),
                tuple(alias for alias in on if alias in again),
                tuple(one.alias for one in self._hosts if not self._on(one.alias)),
            )
        )


class Machine(Picks):
    """What to do with one runtime: correct it, check it, or take it away.

    Its own menu, as an account's is: questions about the one under the cursor, and taking it
    away the button under them. Each happens at once -- checking one runs `ssh`, `docker`,
    `container` or `sinfo`, one corrected is checked as it lands, and one taken away is a
    directory gone; a run already on it keeps what it read as it started.
    """

    SEARCHES: ClassVar = False

    def __init__(self, one: Runtime) -> None:
        """Asks about one runtime.

        Args:
          one: The runtime.
        """
        super().__init__()
        self._one = one
        self.asked = escape(f"{one.backend}/{one.name}")
        self.about = escape(_machine_line(one))

    def rows(self) -> list[tuple[str, str, str]]:
        """Correcting it, and checking it."""
        return [
            (_CORRECTS, t("Edit"), t("changes what is saved of the runtime")),
            (
                _CHECKS,
                t("Check"),
                t(
                    "asks an ssh host what it has: its home directory, "
                    "CPUs, memory and GPUs"
                )
                if self._one.backend == _SSH
                else t("checks a swarm's nodes against its quota")
                if self._one.backend == _DOCKER_SWARM
                else t("checks this Mac's resources against its limits")
                if self._one.backend == _APPLE
                else t("checks the nodes of a Slurm partition against its quota")
                if self._one.backend == _SLURM
                else t("checks a docker daemon's resources against its limits"),
            ),
        ]

    def actions(self) -> list[Action]:
        """Taking it away, which happens at once."""
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this runtime at once"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]


class Hosts(Picks):
    """Which saved runtime of one backend a role's machine is -- or one more, added here.

    The runtimes saved on the runtimes page of `/settings`, each with what reaches it.
    Adding one is the button under them, on the form that page opens, and it comes back
    chosen. For a role on ssh a host nobody saved is a button as well: `-e` takes any host
    `ssh` reaches, in brackets, and saving one under a name is a convenience rather than a
    condition. It comes back in its brackets, which is how `-e` tells it from a name saved.
    """

    def __init__(
        self,
        backend: str,
        current: str = "",
        *,
        unsaved: bool = False,
        daemon: str,
        saved: Sequence[Runtime],
    ) -> None:
        """Initializes the choosing.

        Args:
          backend: The backend whose runtimes these are.
          current: The one chosen now, which the tick goes against.
          unsaved: Whether a host nobody saved may be named instead.
          daemon: The daemon they are saved on, by name, where one added is saved.
          saved: Every runtime that daemon has.
        """
        super().__init__(current)
        self._backend = backend
        self._unsaved = unsaved
        self._daemon = daemon
        self._saved = tuple(saved)
        self._said = ""
        self.adds = t("Add runtime") if backend in _KINDS else ""
        self.asked = t(
            "Choose {what}", what=t(_KINDS[backend]) if backend in _KINDS else backend
        )
        self.about = t(
            "Saved on the Runtimes page of /settings; a "
            "runtime added here is saved there."
        )

    def crumb(self) -> str:
        """What the form a host is added on was opened from."""
        return t("Host")

    def rows(self) -> list[tuple[str, str, str]]:
        """Every runtime of the backend saved here, each with what reaches it."""
        return [
            (one.name, one.name, _machine_line(one))
            for one in self._saved
            if one.backend == self._backend
        ]

    def actions(self) -> list[Action]:
        """Adding one, naming one nobody saved, and searching."""
        made = super().actions()
        if self._unsaved:
            made.insert(
                1 if self.adds else 0,
                Action(
                    _ACT_UNSAVED,
                    t("Other host…"),
                    t("names a host nobody saved: any host ssh reaches"),
                    self._types,
                ),
            )
        return made

    def nothing(self) -> str:
        """What came of adding one, or that there is none saved yet."""
        if self._said:
            return self._said
        return "" if self._rows else t("No other runtime yet.")

    def added(self) -> None:
        """Adds one, which is then the one chosen."""
        self._new()

    @work
    async def _new(self) -> None:
        """Adds a runtime of this backend without leaving the question, and chooses it."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            one, why = await provided(showing, self._daemon, self._backend, self._saved)
        finally:
            self.opened()
        if one is None:
            if why:
                self._said = bad(escape(why))
                self._fill()
            return
        self.dismiss(one.name)

    @work
    async def _types(self) -> None:
        """Asks which host, and answers with it as it was typed, in brackets."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        saved = any(one[0] == self._current for one in self._rows or [])
        host = self._current.removeprefix("[").removesuffix("]")
        try:
            said = await showing.push_screen_wait(Unsaved("" if saved else host))
        finally:
            self.opened()
        if said:
            self.dismiss(f"[{said}]")


class Unsaved(Form[str]):
    """An ssh host nobody saved, named as `ssh` takes one: for one role, and nowhere else."""

    def __init__(self, host: str = "") -> None:
        """Initializes the form on a host already named, or on none.

        Args:
          host: The host named now, or "".
        """
        super().__init__()
        self._typed_in = {_HOST: host}

    def asked(self) -> list[Question]:
        """The host."""
        return [
            Question(
                _HOST,
                t("Host"),
                t("the host, as [user@]host[:port], or an alias of your ssh config"),
                needed=not self._typed_in.get(_HOST, "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("puts the role on this host without saving it")

    def _ask(self) -> None:
        """Says what a host not saved is."""
        self.query_one("#asked", Label).update(t("Other host"))
        self.query_one("#about", Label).update(
            t(
                "It is reached with your ssh config and nothing "
                "more. To save a host under a name, go to the "
                "Runtimes page of /settings."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the host, once it is one."""
        said = self._typed_in.get(_HOST, "").strip()
        if not said:
            self._wrong = t("Say the host.")
        elif re.search(r"[\s/\[\]]", said):
            self._wrong = t(
                "{said} is not a host; one has no spaces, slashes or brackets.",
                said=repr(said),
            )
        if self._wrong:
            self._fill()
            return
        self.dismiss(said)


def _spelled(role: str, spec: str) -> tuple[str, str, str] | None:
    """What an `-e` spec comes to -- its backend, its machine, its directory -- read as `-e` is.

    Args:
      role: The role it is for.
      spec: What follows `<role>=`.

    Returns:
      The three, or None for a spec that does not read.
    """
    from hmz.model import SpecError
    from hmz.runtime.flowing import parse_envs

    try:
        (one,) = parse_envs([f"{role}={spec}"])
    except (SpecError, ValueError):
        return None
    # A directory the spec leaves out is its runtime's, followed rather than copied: `-e`
    # fills it in from the runtime, and a spec read back must not have it written in. It is
    # what follows the backend and the provider, neither of which holds a slash.
    kept = "/" in (spec.partition("@")[2] if "@" in spec else spec)
    return one.backend.value, one.provider, str(one.workdir) if kept else ""


#: The rows of the form an environment role is placed on, besides its workdir.
_BACKEND, _PROVIDER, _SPELLED = "backend", "provider", "spelled"

#: What each backend is, said beside its row and beside it on the list it is picked from.
_BACKENDS_ABOUT = {
    "local": t("this machine"),
    _SSH: t("a machine reached over ssh"),
    _DOCKER: t("a container on a docker daemon"),
    _DOCKER_SWARM: t("a container on whichever node of a docker swarm has room"),
    _APPLE: t("an Apple container on this Mac"),
    _SLURM: t("a job on whichever node of a Slurm partition has room"),
}

#: What the machine is called on the row it is chosen on.
_ON_ROW = {
    _SSH: t("Host"),
    _DOCKER: t("Daemon"),
    _DOCKER_SWARM: t("Docker swarm"),
    _APPLE: t("Host"),
    _SLURM: t("Slurm cluster"),
}


class Placing(Form[str]):
    """Where one environment role works: the backend, the machine, and the directory there.

    In the order they depend on each other, which is the order `-e` spells them in: the
    backend -- every one `-e` takes -- settles which machines there are to choose from, and a
    saved one brings where it works unless somebody says otherwise. What the rows come to is
    the last row, spelled as `-e` spells it; typing a whole one there sets the rows above,
    because a spec copied off a command line is a spec, and somebody holding one should not
    have to take it apart to say it here.
    """

    def __init__(
        self,
        role: str,
        spec: str = "",
        backend: str = "",
        *,
        daemon: str,
        saved: Sequence[Runtime] | None = (),
    ) -> None:
        """Initializes the form on where the role is now.

        Args:
          role: The environment role.
          spec: Where it is now, as `-e` spells it after `<role>=`, or "" for nowhere yet --
            which starts on the first backend anything is saved for.
          backend: The only backend the role may be filled by, typed as that backend's own,
            or "" for any.
          daemon: The daemon the role's flow runs on, by name, whose runtimes these are.
          saved: Every runtime that daemon has, read once as the form opens, or None where
            it could not be read -- which leaves every name the rows hold as it is written.
        """
        from hmz.model.kinds import EnvBackendKind

        super().__init__()
        self._role = role
        self._local = EnvBackendKind.LOCAL.value
        self._kinds = [backend] if backend else [kind.value for kind in EnvBackendKind]
        self._daemon = daemon
        self._known = saved is not None
        self._saved = tuple(saved or ())
        read = _spelled(role, spec) if spec else None
        if read is not None and read[0] not in self._kinds:
            read = None
        # One that does not read is kept as it was written, for somebody to correct.
        raw = spec if read is None else ""
        if read is None:
            backend = next(
                (
                    one
                    for one in self._kinds
                    if one in _KINDS
                    and any(each.backend == one for each in self._saved)
                ),
                self._kinds[0],
            )
            read = (backend, "", "")
        self._reads_in(read)
        if raw:
            self._typed_in[_SPELLED] = raw
        else:
            self._spells()

    def _reads_in(self, read: tuple[str, str, str]) -> None:
        """Puts a backend, a machine and a directory in the rows, the runtime's own if none.

        Args:
          read: The three, the directory "" for the one the runtime is saved with.
        """
        self._typed_in |= dict(zip((_BACKEND, _PROVIDER, _WORKDIR), read, strict=True))
        self._fresh.discard(_WORKDIR)
        found = self._machine()
        if not read[2] and found is not None and found.workdir:
            self._typed_in[_WORKDIR] = found.workdir
            self._fresh.add(_WORKDIR)

    def _machine(self) -> Runtime | None:
        """The runtime the rows name, where one is saved under that name."""
        backend, name = (self._typed_in.get(one, "") for one in (_BACKEND, _PROVIDER))
        return _among(self._saved, backend, name) if name else None

    def _composed(self) -> str:
        """The rows, as `-e` spells them after `<role>=`, or "" where they say too little.

        Where the directory is still the one the runtime is saved with, it is left out, so
        that the role goes on working wherever that runtime is saved to. No machine is this
        one, for docker, the swarm, Apple's containers and the cluster as for `local`; and an
        ssh host nobody saved goes in the brackets `-e` takes one in, however it came to be in
        the row.
        """
        from hmz.runtime.flowing.specs import where

        backend, provider, workdir = (
            self._typed_in.get(one, "").strip()
            for one in (_BACKEND, _PROVIDER, _WORKDIR)
        )
        found = None if backend == self._local else self._machine()
        if backend == self._local:
            provider = ""
        elif backend == _SSH and not provider:
            return ""
        elif (
            backend == _SSH
            and not provider.startswith("[")
            and found is None
            and self._known
        ):
            # A name the daemon has no ssh runtime under is a host nobody saved, which `-e`
            # takes in brackets; where its runtimes could not be read, no name is taken for
            # one nobody saved.
            provider = f"[{provider}]"
        if _WORKDIR in self._fresh and found is not None and workdir == found.workdir:
            workdir = ""
        if not workdir:
            return where(backend, provider) if provider else ""
        return where(backend, provider, workdir)

    def _spells(self) -> None:
        """Spells the last row out of the rows above it, to be typed over."""
        self._typed_in[_SPELLED] = self._composed()
        self._fresh.add(_SPELLED)

    def asked(self) -> list[Question]:
        """The backend, the machine where it has one, the directory, and all of it spelled."""
        typed = self._typed_in
        backend = typed.get(_BACKEND, "")
        rows = [
            Question(
                _BACKEND,
                t("Backend"),
                t(_BACKENDS_ABOUT[backend])
                if backend in _BACKENDS_ABOUT
                else t("where the environment runs"),
                _STEPS,
            )
        ]
        found = self._machine()
        saved = found.workdir if found is not None else ""
        if backend != self._local:
            provider = typed.get(_PROVIDER, "").strip()
            rows.append(
                Question(
                    _PROVIDER,
                    t(_ON_ROW[backend]) if backend in _ON_ROW else t("Runtime"),
                    _machine_line(found)
                    if found is not None
                    else t(
                        "a host that is not saved: reached with ssh as it is written"
                    )
                    if provider and backend == _SSH
                    else t("Not saved")
                    if provider
                    else t("pick a saved host, or add one")
                    if backend == _SSH
                    else t(
                        "none named: {backend} on this machine, or pick a saved one",
                        backend=backend,
                    ),
                    _OPENS_ONTO if backend in _KINDS else _WRITES,
                    needed=not provider and backend == _SSH,
                )
            )
        rows.append(
            Question(
                _WORKDIR,
                t("Workdir"),
                t("Directory on this computer")
                if backend == self._local or (backend == _APPLE and not saved)
                else t(
                    "blank for the working directory saved with the runtime: {saved}",
                    saved=saved,
                )
                if saved
                else t("the working directory there: /path, or ~/path under home"),
                needed=not typed.get(_WORKDIR, "").strip() and not saved,
                # Finished only where it is a directory here: one on another machine is
                # one this machine's disk says nothing about.
                path=backend == self._local or (backend == _APPLE and not saved),
            )
        )
        rows.append(
            Question(
                _SPELLED,
                t("As -e"),
                t("the whole of what -e takes; writing one sets the rows above"),
            )
        )
        return rows

    def choices(self, held: str) -> Sequence[str]:
        """Every backend `-e` takes."""
        return self._kinds if held == _BACKEND else ()

    def means(self, held: str, value: str) -> str:
        """What each backend is, on the list it is picked from.

        Args:
          held: The row.
          value: The backend.

        Returns:
          A few words.
        """
        del held
        return _worded(_BACKENDS_ABOUT.get(value, ""))

    def stepped(self, held: str) -> None:
        """Lets go of the machine and the directory, which were the last backend's.

        Args:
          held: The row that moved.
        """
        del held
        self._typed_in[_PROVIDER] = self._typed_in[_WORKDIR] = ""
        self._fresh.discard(_WORKDIR)
        self._spells()

    def _takes(self, provider: str) -> None:
        """Puts the role on a machine, working where it is saved to unless somebody said.

        Args:
          provider: The machine, by the name it is saved under or as it was typed.
        """
        self._typed_in[_PROVIDER] = provider
        if not self._typed_in.get(_WORKDIR) or _WORKDIR in self._fresh:
            found = self._machine()
            saved = found.workdir if found is not None else ""
            self._typed_in[_WORKDIR] = saved
            if saved:
                self._fresh.add(_WORKDIR)
            else:
                self._fresh.discard(_WORKDIR)
        self._spells()

    def opens(self, held: str) -> None:
        """Opens the machines of the backend chosen.

        Args:
          held: The row, which is the machine's.
        """
        if held == _PROVIDER:
            self._chooses()

    @work
    async def _chooses(self) -> None:
        """Asks which machine, and moves on to what is still to be answered."""
        if self.opening():
            return
        backend = self._typed_in.get(_BACKEND, "")
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Hosts(
                    backend,
                    self._typed_in.get(_PROVIDER, ""),
                    unsaved=backend == _SSH,
                    daemon=self._daemon,
                    saved=self._saved,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        if not chosen.startswith("[") and _among(self._saved, backend, chosen) is None:
            # Added on the way, and so saved on the daemon since its runtimes were read.
            again = await read_machines(self._daemon)
            self._known = again is not None
            self._saved = tuple(again or ())
        if chosen != self._typed_in.get(_PROVIDER):
            self._takes(chosen)
            self._wrong = ""
            self.changed()
        self.kept(_PROVIDER)
        self._fill()

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and spells the last row again out of what it changed.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        if taken and row == _PROVIDER:
            self._takes(self._typed_in[_PROVIDER])
        elif taken and row == _WORKDIR:
            self._spells()
        return taken

    def edited(self) -> None:
        """Takes a spec typed whole into the last row as the rows above, where it reads."""
        super().edited()
        if _SPELLED in self._fresh:
            self._spells()  # something above it moved, pasted in or walked off
            return
        read = _spelled(self._role, self._typed_in.get(_SPELLED, "").strip())
        if read is None:
            return  # kept as written, and said what is wrong with it once it is answered
        self._reads_in(read)
        self._spells()

    def done_about(self) -> str:
        """What answering it does: holds where the role is until the flow is saved."""
        spec = self._typed_in.get(_SPELLED, "").strip()
        if not spec:
            return t("leaves the role {role} with no environment", role=self._role)
        return t(
            "puts the role {role} on {spec} once the flow is saved",
            role=self._role,
            spec=spec,
        )

    def _ask(self) -> None:
        """Says which role this is, and lands on the first thing still to be answered."""
        self.query_one("#asked", Label).update(
            escape(t("Runtime for {role}", role=self._role))
        )
        self.query_one("#about", Label).update(
            t(
                "The machine and working directory of this "
                "environment role. A runtime saved on the Runtimes "
                "page of /settings, picked by its name, brings the "
                "working directory saved with it."
            )
        )
        self._fill()
        first = next((at for at, one in enumerate(self._now or []) if one.needed), None)
        if first is not None:
            self.query_one("#choices", OptionList).highlighted = first
            self._fill()

    def action_done(self) -> None:
        """Answers with where the role is, read as `-e` reads it, or with nowhere at all."""
        typed = self._typed_in
        spec = typed.get(_SPELLED, "").strip()
        workdir = typed.get(_WORKDIR, "").strip()
        if (
            typed.get(_BACKEND) == self._local
            and _SPELLED in self._fresh
            and workdir
            and not workdir.startswith(("/", "~"))
        ):
            # `-e` reads what follows `local` from its slash, so a relative one would be
            # spelled as one under the root rather than refused.
            self._wrong = t(
                "{path} is not an absolute path on this machine.", path=repr(workdir)
            )
        elif not spec and any(
            typed.get(one, "").strip() for one in (_PROVIDER, _WORKDIR)
        ):
            missing = next((one for one in self.asked() if one.needed), None)
            self._wrong = (
                t("{what} still has to be filled in.", what=missing.named)
                if missing
                else t("No environment is written yet.")
            )
        elif spec and self._daemon == LOCAL_DAEMON:
            # Read as `-e` reads it against the runtimes saved here, which are another
            # machine's daemon's only where it is this one: that daemon reads it as a start
            # is checked (`flows.check`).
            self._wrong = placed(self._role, spec)
        if self._wrong:
            self._fill()
            return
        self.dismiss(spec)


class Machines(Pages):
    """The runtimes page of `/settings`: every saved machine a flow's environments may go on.

    What a role's machine is chosen out of on `/flow` -- ssh hosts, docker daemons with what
    each may hand out, docker swarms with what their tasks may reserve all told, this Mac's
    Apple containers, and Slurm clusters with what their jobs are submitted under -- under a
    heading per backend, over the buttons that bring one in: adding any of them on one form,
    and importing the hosts an ssh config names. Enter on one opens what can be done to it:
    correcting it, checking it, taking it away.

    Nothing here is held until the menu is saved, so the page has no button to save from. What
    is added or corrected is asked what it has as it lands -- `ssh` into the host, `docker
    info` of the daemon, `docker node ls` of the swarm's manager, `sinfo` of the cluster --
    and an import runs `ssh -G`: each is a command run, and something that has already run is
    not a draft. Taking one away goes with them, as a flowverse's does, on a page that holds
    nothing.
    """

    #: What the page says it is.
    MACHINES_ABOUT = t(
        "Saved ssh hosts, docker daemons with the "
        "resources each may hand out, docker swarms with "
        "what their tasks may reserve, this Mac's Apple "
        "containers, and Slurm clusters with what their "
        "jobs are submitted under, named as flow "
        "environments by -e and /flow. A change takes "
        "effect at once."
    )

    #: The daemon whose runtimes these are, by name: what every one is read from and written
    #: to, which the menu aims.
    _target: str

    def __init__(self) -> None:
        """Holds nothing until the page is first read."""
        super().__init__()
        self._saved_machines: list[Runtime] = []
        #: The ones being asked what they have, as `backend/name`, which their rows say.
        self._checking: dict[str, object] = {}

    def _read_machines(self) -> None:
        """Asks the daemon for every runtime, which is what the rows are drawn from."""
        try:
            self._saved_machines = _machines_of(self._target)
        except _UNREACHED as why:
            self._saved_machines = []
            self._tell(_MACHINES, bad(escape(str(why))))

    @staticmethod
    def _machine_key(one: Runtime) -> str:
        """One runtime as it is keyed here: by its backend and its name."""
        return f"{one.backend}/{one.name}"

    def _machine_actions(self) -> list[Action]:
        """What is done about the machines: adding one of any kind, importing, and searching.

        One button adds every kind, dropping the kinds over it, as one `+` does in an editor's
        panel: a button per kind was a bar wider than a terminal, and three ways of saying
        add. No saving: nothing on this page is held.
        """
        return [
            Action(
                _ACT_ADD,
                t("Add runtime…"),
                t(
                    "adds an ssh host, a docker daemon, a docker "
                    "swarm, Apple containers or a Slurm cluster"
                ),
                self._picks_kind,
            ),
            Action(
                _ACT_IMPORTS,
                t("Read SSH config"),
                t("Import hosts from your SSH config as runtimes."),
                self._imports_hosts,
            ),
            self._searches(),
        ]

    def _fill_machines(self) -> None:
        """Puts the runtimes up under a heading per backend."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        lined = [(one, _machine_line(one)) for one in self._saved_machines]
        shown = [
            (one, line) for one, line in lined if self.fits(one.name, one.backend, line)
        ]
        landing = self._lands([self._machine_key(one) for one, _ in shown])
        rows: list[Option] = []
        group = ""
        for seen, (one, line) in enumerate(shown):
            keyed = self._machine_key(one)
            if one.backend != group:
                # A heading, with a blank line above it once there is a group above it.
                if group:
                    rows.append(Option("", disabled=True))
                group = one.backend
                rows.append(Option(f" [$primary]{escape(group)}[/]", disabled=True))
            about = line + _DOT + t("Asking…") if keyed in self._checking else line
            rows.append(
                Option(
                    self._row(
                        seen, one.name, about, here=keyed == landing, inforce=False
                    ),
                    id=f"={keyed}",
                )
            )
        self._put(listing, rows, landing)
        self._drawn = listing.highlighted
        said = self._said or (
            "" if self._saved_machines else t("No other runtime yet.")
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Open")), Key("esc", t("Close")))

    def _took_machine(self, named: str) -> None:
        """Opens what there is to do with the runtime chosen.

        Args:
          named: The row chosen, by its id.
        """
        one = next(
            (each for each in self._saved_machines if self._machine_key(each) == named),
            None,
        )
        if one is not None:
            self._doing_machine(one)

    @work
    async def _doing_machine(self, one: Runtime) -> None:
        """Asks what to do with one runtime, and does it.

        Args:
          one: The runtime.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            said = await showing.push_screen_wait(Machine(one))
        finally:
            self.opened()
        if said == _CORRECTS:
            self._corrects_machine(one)
        elif said == _CHECKS:
            self._checks(one)
        elif said == _TAKES_AWAY:
            self._drops_machine(one)

    @work
    async def _picks_kind(self) -> None:
        """Drops the kinds of runtime over the button that adds one, and adds the one picked.

        Esc, or a click off the list, adds nothing.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        button = self.query_one(f"#act-{_ACT_ADD}")
        try:
            picked = await showing.push_screen_wait(
                Dropdown(
                    t("Add runtime"),
                    [Value(one.value, t(one.label), t(one.about)) for one in _ADDING],
                    "",
                    at=button.region.offset,
                )
            )
        finally:
            self.opened()
        if picked:
            self._adds_machine(picked)

    @work
    async def _adds_machine(self, backend: str) -> None:
        """Asks for a runtime on the form that makes one, saves it, and asks what it has.

        Args:
          backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        import asyncio

        try:
            one = await _formed(
                showing, self._target, backend, None, self._saved_machines
            )
        finally:
            self.opened()
        if one is None:
            return
        try:
            await asyncio.to_thread(_sets_runtime, self._target, one, replace=False)
        except _UNREACHED as why:  # saved meanwhile, or a directory that will not do
            self._said = bad(escape(str(why)))
            self._fill()
            return
        named = escape(self._machine_key(one))
        self._told.append(
            "[dim]"
            + (
                t("{name} saved", name=named)
                if self._target == LOCAL_DAEMON
                else t("{name} saved to {path}", name=named, path=escape(self._target))
            )
            + "[/dim]"
        )
        self._read_machines()
        self._aim = self._machine_key(one)
        self._checks(one)

    @work
    async def _corrects_machine(self, one: Runtime) -> None:
        """Asks what one runtime is to say, starting from what it says, and saves it.

        Args:
          one: The runtime.
        """
        import asyncio

        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        fixed = await _formed(
            showing, self._target, one.backend, one, self._saved_machines
        )
        if fixed is None or fixed == one:
            return  # walked out, or nothing changed
        try:
            await asyncio.to_thread(_sets_runtime, self._target, fixed, replace=True)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._told.append(
            "[dim]"
            + t("{name} updated", name=escape(self._machine_key(fixed)))
            + "[/dim]"
        )
        self._read_machines()
        self._aim = self._machine_key(fixed)
        self._checks(fixed)

    @work
    async def _drops_machine(self, one: Runtime) -> None:
        """Takes one runtime away, and says what that leaves reaching nothing.

        Args:
          one: The runtime.
        """
        import asyncio

        keyed = self._machine_key(one)
        try:
            await asyncio.to_thread(
                _rpc,
                self._target,
                "runtimes.remove",
                {"backend": one.backend, "name": one.name},
                writes=True,
            )
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._told.append("[dim]" + t("{name} removed", name=escape(keyed)) + "[/dim]")
        self._said = t("{name} removed", name=escape(keyed))
        # A docker daemon reached through the host that went is reached through nothing, and
        # so is a swarm whose manager was, or one of whose nodes was.
        if one.backend == _SSH:
            for backend in (_DOCKER, _DOCKER_SWARM):
                stranded = [
                    each.name
                    for each in self._saved_machines
                    if each.backend == backend and _through(each, one.name)
                ]
                if stranded:
                    self._said += "\n" + iffy(
                        escape(
                            t(
                                "{names} reached their daemon through this host; "
                                "edit them",
                                names=", ".join(stranded),
                            )
                        )
                    )
        self._was = ""
        self._read_machines()
        self._fill()

    @work
    async def _imports_hosts(self) -> None:
        """Asks which hosts of an ssh config to save, and saves them."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Importing(self._target, self._saved_machines)
            )
        finally:
            self.opened()
        if chosen is None:
            return
        try:
            made = await self._imports(chosen)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._read_machines()
            self._fill()
            return
        names = ", ".join(one.name for one in made)
        whence = _config_named(chosen.config or "")
        if made:
            self._told.append(
                "[dim]"
                + t(
                    "{names} imported from {config}",
                    names=escape(names),
                    config=escape(whence),
                )
                + "[/dim]"
            )
        said = (
            t("{names} imported from {config}", names=names, config=whence)
            if made
            else t("nothing imported from {config}", config=whence)
        )
        if chosen.left:
            said += "; " + t("left {names}", names=", ".join(chosen.left))
        self._said = escape(said + _DOT + t("open a host to check it"))
        self._read_machines()
        if made:
            self._aim = self._machine_key(made[0])
        self._fill()

    async def _imports(self, chosen: Imported) -> list[Runtime]:
        """Saves the hosts an import switched on, on the daemon, answering the ones saved.

        The ones imported again first: the one that is refused -- a host somebody typed in
        under that name -- is then refused before anything is written. Another ssh config
        than the user's own is a file of the daemon's machine, which the daemon reads.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
        """
        import asyncio

        config = {"config": chosen.config} if chosen.config is not None else {}
        listed: Mapping[str, Any] = {}
        for names, update in ((chosen.again, True), (chosen.names, False)):
            if names:
                listed = await asyncio.to_thread(
                    _rpc,
                    self._target,
                    "runtimes.import",
                    {"names": list(names), "update": update, **config},
                    writes=True,
                )
        imported = {*chosen.again, *chosen.names}
        return [
            one
            for each in listed.get("runtimes") or ()
            if each.get("backend") == _SSH
            and each.get("alias") in imported
            and (one := _runtime_of(each)) is not None
        ]

    @work
    async def _checks(self, one: Runtime) -> None:
        """Asks one runtime what it has, saying so while it does and after.

        In the background: it is `ssh` reaching a machine or `docker` reaching a daemon, and
        either may take the better part of a minute to give up -- a page that could not be
        read or left meanwhile would be a page that looked as though it had hung.

        Args:
          one: The runtime.
        """
        keyed = self._machine_key(one)
        # This one's own, so that the answer to one asked before it was corrected is not
        # taken for the answer to what it is now: the last asked is the one said.
        turn = self._checking[keyed] = object()
        self._tell(_MACHINES, t("checking {name}…", name=escape(keyed)))
        self._fill()
        said = await _checked(self._target, one, saved=True)
        if self._checking.get(keyed) is not turn:
            return
        del self._checking[keyed]
        self._tell(
            _MACHINES,
            bad(escape(said)) if isinstance(said, str) else _answered(one, said),
        )
        self._fill()


#: The modes a daemon is added or edited in: a `Host` of the ssh config, or its routes, typed
#: in order.
_SSH_CONFIG, _ROUTED = "ssh-config", "routes"
_MODES = (_SSH_CONFIG, _ROUTED)

#: The rows of the daemon form besides its name and the host of the ssh config: its mode, its
#: routes, and the secret an untrusted route is reached with.
_MODE, _ROUTES, _SECRET = "mode", "routes", "secret"


def _aliases() -> list[str]:
    """Every host of the ssh config, or none where it cannot be read."""
    from hmz.coganchor.machines import sshconfig

    try:
        return sshconfig.aliases()
    except OSError:
        return []


def _ssh(one: Mapping[str, Any] | None) -> Route | None:
    """The `ssh` route a daemon is reached by alone, or None where it is not one."""
    from hmz.reach.routes import Route

    routes: list[str] = list((one or {}).get("routes") or [])
    if len(routes) != 1:
        return None
    try:
        route = Route.parse(routes[0])
    except ValueError:
        return None
    return route if route.kind == "ssh" else None


def _untrusted(said: str) -> Route | None:
    """The first route of a list typed that is reached only with its daemon's secret.

    Args:
      said: The routes, apart by commas.

    Returns:
      It, or None where every route that reads as one is trusted.
    """
    from hmz.reach.routes import Route

    def parsed(one: str) -> Route | None:
        try:
            return Route.parse(one)
        except ValueError:
            return None

    routes = (parsed(one) for one in _listed(said))
    return next((one for one in routes if one is not None and not one.trusted), None)


def _secret(said: str) -> str:
    """A secret as it was typed, written as a secret is written, or "" where it is none.

    Args:
      said: The secret, with or without its spaces, `-` and capitals.
    """
    plain = re.sub(r"[\s-]", "", said).lower()
    if not re.fullmatch(r"[a-z2-7]{32}", plain):
        return ""
    return "-".join(plain[at : at + 4] for at in range(0, len(plain), 4))


class Daemoning(Form["dict[str, Any] | str"]):
    """One daemon of another machine, on one form: what it is called, and what reaches it.

    Added from a `Host` of the ssh config, or from routes typed in order with the secret of
    the daemon where one of them is untrusted. Opened on a daemon, it is in the mode its routes
    are in, and keeps the secret it has where none is typed. Written as it is answered, as the
    daemons page writes everything.
    """

    def __init__(
        self, one: dict[str, Any] | None = None, *, taken: frozenset[str]
    ) -> None:
        """Initializes the form on a daemon, or on nothing for one being added.

        Args:
          one: The daemon as it is written down, or None to add one.
          taken: What the others are called, which a new one may not be.
        """
        super().__init__()
        self._one = one
        self._taken = taken
        #: The secret the daemon has, which a blank Secret row keeps.
        self._kept = str((one or {}).get("secret") or "")
        #: The hosts of the ssh config, read once they are first asked for.
        self._hosts: list[str] | None = None
        route = _ssh(one)
        plain = (
            route is not None
            and not (route.user or route.port or route.options)
            and route.host in _aliases()
        )
        self._typed_in = {
            _CALLED: str((one or {}).get("name", "")),
            _MODE: _SSH_CONFIG if one is None or plain else _ROUTED,
            _ALIAS: route.host if route is not None and plain else "",
            _ROUTES: ", ".join((one or {}).get("routes") or []),
            _SECRET: "",
        }

    def asked(self) -> list[Question]:
        """Its name, where it is new, its mode, then what that mode asks."""
        typed = self._typed_in
        mode = typed[_MODE]
        rows = [
            *(
                ()
                if self._one is not None
                else (
                    Question(
                        _CALLED,
                        t("Name"),
                        t(
                            "what the daemon is called, which /epics @<name> "
                            "lists its epics by"
                        ),
                        needed=not typed[_CALLED].strip(),
                    ),
                )
            ),
            Question(_MODE, t("Mode"), self.means(_MODE, mode), _STEPS),
        ]
        return [
            *rows,
            Question(
                _ALIAS,
                t("Host"),
                t("A host in your SSH config"),
                _STEPS,
                needed=not typed[_ALIAS],
            )
            if mode == _SSH_CONFIG
            else Question(
                _ROUTES,
                t("Routes"),
                t("tcp://host:port, ssh://user@host, wsl, p2p"),
                needed=not typed[_ROUTES].strip(),
            ),
            Question(
                _SECRET,
                t("Secret"),
                t("blank keeps the one it has")
                if self._kept
                else t("the secret of the daemon, needed by tcp and p2p routes"),
                secret=True,
                needed=not self._kept
                and not typed[_SECRET].strip()
                and mode == _ROUTED
                and _untrusted(typed[_ROUTES]) is not None,
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """The modes, and the hosts of the ssh config."""
        if held == _MODE:
            return _MODES
        if held == _ALIAS:
            return self._read_hosts()
        return ()

    def worded(self, held: str, value: str) -> str:
        """What a way of adding a daemon is called on its row.

        Args:
          held: The row.
          value: The value, as it is kept.

        Returns:
          The mode in the page's words, and anything else as it is.
        """
        if held != _MODE:
            return value
        return {_SSH_CONFIG: t("SSH Config"), _ROUTED: t("Routes")}.get(value, value)

    def means(self, held: str, value: str) -> str:
        """What each mode is, on the list it is picked from."""
        if held != _MODE:
            return ""
        return {
            _SSH_CONFIG: t("a Host of your ssh config, reached as the config says"),
            _ROUTED: t("the daemon's routes, in the order they are tried"),
        }[value]

    def _read_hosts(self) -> list[str]:
        """Every host of the ssh config, and this one's own where it no longer names it.

        Read once, and none where the config cannot be read.
        """
        if self._hosts is None:
            route = _ssh(self._one)
            mine = route.host if route is not None else ""
            every = _aliases()
            self._hosts = [*((mine,) if mine and mine not in every else ()), *every]
        return self._hosts

    def beside(self) -> list[Action]:
        """Taking it away, for a daemon already written."""
        if self._one is None:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this daemon"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("saves this daemon")

    def _ask(self) -> None:
        """Says which daemon this is, and what one is."""
        self.query_one("#asked", Label).update(
            t("New daemon") if self._one is None else escape(self._typed_in[_CALLED])
        )
        self.query_one("#about", Label).update(
            t(
                "Another machine's hmz, reached by a host of your "
                "ssh config or by its routes. Its epics are listed "
                "with /epics @<name>."
            )
        )
        self._fill()

    def _routes(self, typed: dict[str, str]) -> list[str]:
        """The routes what the mode chosen asks says, in order.

        Args:
          typed: What each row holds, stripped.

        Raises:
          ValueError: Saying what is wrong with them.
        """
        from hmz.reach.routes import Route

        if typed[_MODE] == _SSH_CONFIG:
            if not typed[_ALIAS]:
                raise ValueError(t("Say the host."))
            return [str(Route("ssh", host=typed[_ALIAS]))]
        said = _listed(typed[_ROUTES])
        if not said:
            raise ValueError(t("A daemon needs at least one route."))
        routes = [str(Route.parse(one)) for one in said]
        untrusted = _untrusted(typed[_ROUTES])
        if untrusted is not None and not (typed[_SECRET] or self._kept):
            raise ValueError(
                t(
                    "{route} needs the secret of the daemon it reaches.",
                    route=str(untrusted),
                )
            )
        return routes

    def action_done(self) -> None:
        """Answers with the daemon's routes and secret, once it is named and they are said."""
        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = typed[_CALLED]
        self._wrong = ""
        routes: list[str] = []
        if not name:
            self._wrong = t("A name is needed.")
        elif self._one is None and name in self._taken:
            self._wrong = t("There is already a daemon {name}.", name=name)
        else:
            try:
                routes = self._routes(typed)
            except ValueError as why:
                self._wrong = str(why)
        if self._wrong:
            self._fill()
            return
        secret = ""
        if typed[_MODE] == _ROUTED and _untrusted(typed[_ROUTES]) is not None:
            secret = _secret(typed[_SECRET]) if typed[_SECRET] else self._kept
            if not secret:
                self._wrong = t("That is not a secret.")
                self._fill()
                return
        self.dismiss(
            {"name": name, "routes": routes, **({"secret": secret} if secret else {})}
        )


class Bringing(Form[tuple[str, ...]]):
    """Which hosts of the ssh config to bring in as daemons: a switch per host not added yet."""

    def __init__(self, offered: Mapping[str, dict[str, Any]]) -> None:
        """Initializes the form with every host switched off.

        Args:
          offered: Each host not added yet, by its Host, as the daemon it would be.
        """
        super().__init__()
        self._offered = dict(offered)
        self._typed_in = dict.fromkeys(self._offered, _NO)

    def asked(self) -> list[Question]:
        """A switch per host."""
        return [
            Question(alias, alias, t("as {name}", name=one["name"]), _STEPS)
            for alias, one in self._offered.items()
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off."""
        del held
        return (_YES, _NO)

    def done_about(self) -> str:
        """What answering it does."""
        return t("adds each host switched on as a daemon")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Import daemons"))
        self.query_one("#about", Label).update(
            t(
                "Hosts of your ssh config, each reached as its "
                "Host says. Your ssh config is never written."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the hosts switched on."""
        self.dismiss(tuple(one for one, said in self._typed_in.items() if said == _YES))


#: Writing this machine's settings to other daemons, from the daemons page.
_ACT_BATCH = "batch"

#: What a row of the batch apply form is of: a page carried, or a daemon it is carried to.
_PAGE_ROW, _DAEMON_ROW = "page:", "daemon:"


class Batching(Form[tuple[tuple[str, ...], tuple[str, ...]]]):
    """What this machine's settings are copied to other daemons with, as the web's Batch apply.

    A switch per page that can be carried -- on -- and one per daemon to carry it to -- off --
    each answered as every switch on a form is. Never the accounts, which only a secret sets.
    """

    def __init__(self, daemons: Sequence[str]) -> None:
        """Initializes the form on every page carried, to no daemon yet.

        Args:
          daemons: Every daemon there is to carry them to, by name.
        """
        super().__init__()
        self._pages: tuple[str, ...] = _registered().CARRIED
        self._daemons = tuple(daemons)
        self._typed_in = {
            **{f"{_PAGE_ROW}{one}": _YES for one in self._pages},
            **{f"{_DAEMON_ROW}{one}": _NO for one in self._daemons},
        }

    def asked(self) -> list[Question]:
        """A switch per page, then one per daemon."""
        return [
            *(
                Question(f"{_PAGE_ROW}{one}", one, t("carried"), _STEPS)
                for one in self._pages
            ),
            *(
                Question(f"{_DAEMON_ROW}{one}", one, t("written to"), _STEPS)
                for one in self._daemons
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off."""
        del held
        return (_YES, _NO)

    def done_about(self) -> str:
        """What answering it does."""
        return t("writes the pages switched on to each daemon switched on")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Batch apply"))
        self.query_one("#about", Label).update(
            t(
                "This machine's settings, written to other daemons "
                "as each of their pages saves them. Accounts stay "
                "put: only a secret sets them."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the pages and the daemons switched on, once one of each is."""
        on = [held for held, said in self._typed_in.items() if said == _YES]
        pages = tuple(
            one.removeprefix(_PAGE_ROW) for one in on if one.startswith(_PAGE_ROW)
        )
        daemons = tuple(
            one.removeprefix(_DAEMON_ROW) for one in on if one.startswith(_DAEMON_ROW)
        )
        if not pages or not daemons:
            self._wrong = t("Nothing to write yet; switch on a page and a daemon.")
            self._fill()
            return
        self.dismiss((pages, daemons))


#: What can be done to one daemon, which is its menu: Local's being its secrets.
_CONNECTS, _EDITS, _SECRETS = "connect", "edit", "secrets"

#: What the secrets sheet answers with to generate one.
_NEW_SECRET = f"{_APART_MARK}new-secret"

#: What can be done to one secret, and the answer to the question whether to revoke it.
_ROTATES, _REVOKES = "rotate", "revoke"


class Secrets(Picks):
    """The secrets of this machine's daemon, picking one to rotate or revoke, or making one."""

    asked = t("Secrets")
    about = t(
        "Each secret this machine's daemon is reached with over "
        "tcp or p2p. Enter rotates or revokes one."
    )
    adds = t("New secret")
    SEARCHES: ClassVar = False

    def __init__(self, secrets: Sequence[Mapping[str, Any]]) -> None:
        """Lists the secrets `secrets.list` answered with.

        Args:
          secrets: Each secret, as it answered: never the secret itself.
        """
        super().__init__()
        self._secrets = list(secrets)

    def rows(self) -> list[tuple[str, str, str]]:
        """Each secret: when it was made, and when it was last used."""
        return [
            (
                str(one["name"]),
                str(one["name"]),
                _DOT.join(
                    [
                        t("created {when}", when=_when(str(one.get("created") or ""))),
                        t("used {when}", when=_when(str(one["used"])))
                        if one.get("used")
                        else t("never used"),
                    ]
                ),
            )
            for one in self._secrets
        ]

    def nothing(self) -> str:
        """Where there is none."""
        return "" if self._secrets else t("No secret yet.")

    def added(self) -> None:
        """Answers with a secret to generate."""
        self.dismiss(_NEW_SECRET)


class Naming(Form[str]):
    """The name of a secret to generate, which the client that holds it is known by."""

    def __init__(self, taken: frozenset[str]) -> None:
        """Initializes the form on no name yet.

        Args:
          taken: What the others are called, which a new one may not be.
        """
        super().__init__()
        self._taken = taken
        self._typed_in = {_CALLED: ""}

    def asked(self) -> list[Question]:
        """Its name."""
        return [
            Question(
                _CALLED,
                t("Name"),
                t("the device that will hold it, as laptop"),
                needed=not self._typed_in[_CALLED].strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("generates the secret")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("New secret"))
        self.query_one("#about", Label).update(
            t(
                "A secret is shown once, to type into the device that reaches this daemon."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the name, once there is one no other secret has."""
        name = self._typed_in[_CALLED].strip()
        if not name:
            self._wrong = t("A name is needed.")
        elif name in self._taken:
            self._wrong = t(
                "There is already a secret {name}; rotate it instead.", name=name
            )
        else:
            self.dismiss(name)
            return
        self._fill()


class Secreted(Popup):
    """What to do with one secret of this machine's daemon: rotate it, or revoke it."""

    CSS = _popup("Secreted")

    def __init__(self, name: str) -> None:
        """Initializes the question.

        Args:
          name: The secret, by name.
        """
        super().__init__()
        self.asked = escape(name)

    def rows(self) -> list[tuple[str, str, str]]:
        """Rotating it, or revoking it."""
        return [
            (_ROTATES, t("Rotate"), t("replaces the secret, after asking")),
            (_REVOKES, t("Revoke"), t("forgets the secret, after asking")),
        ]


class Confirming(Popup):
    """Whether to rotate or revoke a secret of this machine's daemon, which closes its sessions."""

    CSS = _popup("Confirming")

    def __init__(self, done: str, name: str) -> None:
        """Initializes the question.

        Args:
          done: Rotating it, or revoking it.
          name: The secret, by name.
        """
        super().__init__()
        self._done = done
        rotates = done == _ROTATES
        self.asked = (
            t("Rotate {name}?", name=escape(name))
            if rotates
            else t("Revoke {name}?", name=escape(name))
        )
        self.about = (
            t(
                "Rotating a secret closes the sessions it opened; the "
                "device reaches the daemon again with the new one."
            )
            if rotates
            else t(
                "Revoking a secret closes the sessions it opened; nothing reaches the "
                "daemon with it again."
            )
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Doing it, or keeping the secret."""
        return [
            (_ROTATES, t("Rotate"), t("rotates the secret now"))
            if self._done == _ROTATES
            else (_REVOKES, t("Revoke"), t("revokes the secret now")),
            ("no", t("Cancel"), t("keeps the secret")),
        ]


class Revealed(Popup):
    """A secret just generated or rotated, shown this once, with a way to copy it."""

    CSS = _popup("Revealed")

    PRIMARY: ClassVar = "copy"

    def __init__(self, secret: str) -> None:
        """Initializes the showing.

        Args:
          secret: The secret itself.
        """
        super().__init__()
        self._secret = secret
        self.asked = escape(secret)
        self.about = t("Type this secret into the client now; it is not shown again.")

    def rows(self) -> list[tuple[str, str, str]]:
        """Copying it, or leaving it."""
        return [
            ("copy", t("Copy"), t("copies the secret")),
            ("no", t("Done"), t("the secret is not shown again")),
        ]

    def actions(self) -> list[Action]:
        """The answers, copying it before it goes."""
        copying, *rest = super().actions()
        return [copying._replace(does=self._copies), *rest]

    def _copies(self) -> None:
        """Puts the secret on the clipboard, and goes."""
        self.copies(self._secret)
        self.dismiss("copy")


def _rpc(
    daemon: str,
    method: str,
    params: Mapping[str, Any] | None = None,
    *,
    writes: bool = False,
    seconds: float | None = None,
) -> Any:
    """One call of a daemon, answered: this machine's over its socket, another's over its session.

    Args:
      daemon: The daemon, by name.
      method: The method.
      params: What it takes.
      writes: Whether it is a write, which carries an `idem` of its own.
      seconds: How long it is given to answer, or None for :data:`_ASKING`.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    with _session(daemon) as session:
        return session.call(
            method,
            params,
            idem=_idem(writes=writes),
            seconds=_ASKING if seconds is None else seconds,
        )


def _idem(*, writes: bool) -> str | None:
    """The `idem` one call carries: one of its own for a write, none for a read."""
    import secrets

    return secrets.token_urlsafe(12) if writes else None


class _Here:
    """A session with this machine's daemon over its socket, called as another's is."""

    def __init__(self, peer: Any) -> None:
        """Holds the session.

        Args:
          peer: The session, hello said.
        """
        self._peer = peer

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        """One call, answered.

        Raises:
          OSError: If the daemon refused it or went away, saying why.
        """
        from hmz.rpc import Closed, RpcError

        try:
            return self._peer.call(
                method,
                {**(params or {}), **({"idem": idem} if idem else {})},
                timeout=seconds,
            )
        except RpcError as why:
            raise OSError(why.message) from why
        except Closed as why:
            raise OSError(
                t("This machine's daemon went away while it was asked.")
            ) from why


@contextlib.contextmanager
def _session(daemon: str) -> Generator[Any]:
    """One session with a daemon, for calls that go together: a handle is its session's.

    This machine's over its socket, started where it is not up; another's over the session
    it is reached by. Either is called as `call(method, params, idem=, seconds=)`.

    Args:
      daemon: The daemon, by name.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached, saying why.
    """
    if daemon != LOCAL_DAEMON:
        with remotes().client(daemon) as client:
            yield client
        return
    from hmz import where
    from hmz.reach.link import dialed
    from hmz.reach.local import start

    start()
    peer, _ = dialed(where.at(), kind="tui")
    try:
        yield _Here(peer)
    finally:
        peer.close()


def _machine_wide(daemon: str) -> dict[str, str]:
    """The `workspace` a `settings.set` of a machine's own settings names on one daemon.

    The settings are the machine's whichever workspace is named, but the one named has to be
    a directory there: this one, on this machine, which is there wherever Humanize's home is
    not yet; on another machine, none, which is that daemon's user's home.

    Args:
      daemon: The daemon, by name.
    """
    return {"workspace": str(Path.cwd())} if daemon == LOCAL_DAEMON else {}


def agents_here() -> tuple[dict[str, tuple[Model, ...]], dict[str, tuple[Model, ...]]]:
    """The coding agent CLIs this machine's daemon has, as `flows.backends` answers them.

    Each as the models its CLI last said it runs as this machine's own sign-in, the account
    nobody chose; nothing at all for a daemon that was not reached, as for one with nothing
    installed.

    Which of them may be fallen back on in this workspace, and the line that installs each
    of the rest, are kept as it answered them, for :func:`opens_on` and :func:`adding`.

    Returns:
      The CLIs installed, and apart from them the ones whose extra is missing, each as the
      models it will offer once added.
    """
    try:
        said = cast(
            "dict[str, Any]",
            _rpc(LOCAL_DAEMON, "flows.backends", _machine_wide(LOCAL_DAEMON)) or {},
        )
    except (LookupError, OSError, RuntimeError, ValueError):
        return {}, {}

    def models(cli: str, listed: object) -> tuple[Model, ...]:
        profile = backends.named(cli)
        swarms = profile.swarms if profile is not None else False
        return tuple(
            Model(
                str(one.get("name") or ""),
                tuple(str(effort) for effort in one.get("efforts") or ()),
                swarms,
            )
            for one in cast("list[dict[str, Any]]", listed or [])
        )

    def own(held: object) -> object:
        accounts = cast(
            "list[dict[str, Any]]",
            cast("dict[str, Any]", held or {}).get("accounts") or [],
        )
        return next(
            (one.get("models") for one in accounts if one.get("name") == ""), None
        )

    clis = cast("dict[str, Any]", said.get("clis") or {})
    installable = cast("dict[str, Any]", said.get("installable") or {})
    _READY.clear()
    _READY.update(
        {
            cli: bool(cast("dict[str, Any]", held or {}).get("ready"))
            for cli, held in clis.items()
        }
    )
    _UNINSTALLED.clear()
    _UNINSTALLED.update(str(cli) for cli in installable)
    _INSTALLS.clear()
    _INSTALLS.update(
        {
            str(cli): str(line)
            for cli, line in cast("dict[str, Any]", said.get("adding") or {}).items()
        }
    )
    return (
        {cli: models(cli, own(held)) for cli, held in clis.items()},
        {cli: models(cli, listed) for cli, listed in installable.items()},
    )


def flows_here(workspace: str) -> tuple[str, ...] | None:
    """The flows on offer in a workspace, by name, as this machine's daemon lists them.

    Args:
      workspace: The workspace, which need not exist: its own flows are among them.

    Returns:
      Their names, in the order `flows.list` answers them, or None for a daemon that was not
      reached.
    """
    try:
        said = cast(
            "dict[str, Any]",
            _rpc(LOCAL_DAEMON, "flows.list", {"workspace": workspace}) or {},
        )
    except _UNREACHED:
        return None
    listed = cast("list[dict[str, Any]]", said.get("flows") or [])
    return tuple(str(one.get("name") or "") for one in listed)


def kept_here(workspace: str) -> dict[str, Any]:
    """What this machine's daemon has written down for a workspace, as `settings.get` answers.

    Args:
      workspace: The workspace, which need not exist.

    Returns:
      The answer, or nothing for a daemon that was not reached.
    """
    try:
        return dict(_rpc(LOCAL_DAEMON, "settings.get", {"workspace": workspace}) or {})
    except (LookupError, OSError, RuntimeError, ValueError):
        return {}


def keeps_here(workspace: str, **said: Any) -> dict[str, Any]:
    """Writes settings on this machine's daemon, as `settings.set` takes them.

    Args:
      workspace: The workspace, which must be a directory.
      **said: What to write, by its name in `settings.set`.

    Returns:
      What `settings.get` answers afterwards.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
        refused it, saying why.
    """
    return dict(
        _rpc(
            LOCAL_DAEMON, "settings.set", {"workspace": workspace, **said}, writes=True
        )
        or {}
    )


def sets_up_here(workspace: str, flow: str, **said: Any) -> None:
    """Writes down what a workspace runs a flow with, as `flows.setup` takes it.

    Args:
      workspace: The workspace.
      flow: The flow, by the name it is offered under.
      **said: Its `agents` as `-a` spells them, and the rest as `flows.setup` takes them.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
        refused it, saying why: a flow not on offer there, or a role it needs left out.
    """
    _rpc(
        LOCAL_DAEMON,
        "flows.setup",
        {"workspace": workspace, "flow": flow, **said},
        writes=True,
    )


class Daemons(Pages):
    """The daemons page of `/settings`: this machine's, and each of another machine's.

    Written as each is changed rather than held until the menu is saved: what is written is
    a machine `/epics @<name>` reaches. How each stands is asked of the reach this interface
    holds, and drawn again as it changes.
    """

    #: What the page says it is.
    DAEMONS_ABOUT = t(
        "This machine's daemon, and other machines' "
        "reached by their routes. /epics @<name> lists the "
        "epics of one; m on one is its menu."
    )

    def __init__(self) -> None:
        """Holds no daemons until the menu reads them."""
        super().__init__()
        self._daemons: list[dict[str, Any]] = []
        #: How each stood as the page was last drawn, which it is drawn again as it changes.
        self._standing: list[str] = []

    def _read_daemons(self) -> None:
        """Reads the daemons written down, and watches how each stands from now on."""
        self._daemons = _registered().all()
        self.set_interval(1.0, self._daemons_move)

    def _daemons_move(self) -> None:
        """Draws the page again where a daemon stands otherwise than it was drawn."""
        if self._on_daemons() and self._daemon_rows() != self._standing:
            self._fill()

    def _on_daemons(self) -> bool:
        """Whether the daemons page is the one drawn."""
        return not getattr(self, "_home", False) and self._tab == _DAEMONS

    def _daemon_rows(self) -> list[str]:
        """Each daemon's row, Local first: its routes, and how it stands."""
        reach = remotes()
        return [
            t("this machine"),
            *(
                f"{', '.join(one['routes'])}{_DOT}{_stands(reach.state(one['name']))}"
                for one in self._daemons
            ),
        ]

    def _daemon_actions(self) -> list[Action]:
        """What is done about the daemons: adding one, importing some, searching them."""
        return [
            Action(
                _ACT_ADD,
                t("New daemon"),
                t("adds another machine, by a host of your ssh config or its routes"),
                lambda: self._writes_daemon(None),
            ),
            Action(
                _ACT_IMPORTS,
                t("Import…"),
                t("adds hosts of your ssh config as daemons"),
                self._brings_daemons,
            ),
            Action(
                _ACT_BATCH,
                t("Batch apply…"),
                t("writes this machine's settings to other daemons"),
                self._batches,
                lambda: bool(self._daemons),
            ),
            self._searches(),
        ]

    @work
    async def _batches(self) -> None:
        """Asks which settings go to which daemons, writes them there, and says how each went."""
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Batching([one["name"] for one in self._daemons])
            )
        finally:
            self.opened()
        if chosen is None:
            return
        pages, daemons = chosen
        self._said = t("applying to {daemons}…", daemons=", ".join(daemons))
        self._fill()
        try:
            sent = await asyncio.to_thread(_carried, pages)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return

        def applies(name: str) -> str:
            try:
                for method, params in sent:
                    _rpc(name, method, params, writes=True)
            except (LookupError, OSError, RuntimeError, ValueError) as why:
                return f"{name}: {why}"
            return t("{what}: {value}", what=name, value=t("Applied"))

        said = await asyncio.gather(
            *(asyncio.to_thread(applies, one) for one in daemons)
        )
        self._said = escape(_DOT.join(said))
        self._told.append(f"[dim]{self._said}[/dim]")
        self._fill()

    def _fill_daemons(self) -> None:
        """Puts the daemons up, each saying what reaches it and how it stands."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        self._standing = self._daemon_rows()
        rows = [
            (name, about)
            for name, about in zip(
                ["Local", *(one["name"] for one in self._daemons)],
                self._standing,
                strict=True,
            )
            if self.fits(name, about)
        ]
        landing = self._lands([name for name, _ in rows])
        self._put(
            listing,
            [
                Option(
                    self._row(
                        seen,
                        t("Local") if name == "Local" else name,
                        about,
                        here=name == landing,
                        inforce=False,
                    ),
                    id=f"={name}",
                )
                for seen, (name, about) in enumerate(rows)
            ],
            landing,
        )
        self._drawn = listing.highlighted
        said = self._said or (
            ""
            if self._daemons
            else t("Only Local so far. Add another machine under New daemon.")
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Menu")), Key("esc", t("Close")))

    def menu(self) -> tuple[str, list[Action]] | None:
        """What can be done to the daemon under the cursor: to Local, only its secrets."""
        if not self._on_daemons():
            return None
        under = self.under()
        if under == "Local":
            return (
                t("Local"),
                [
                    Action(
                        _SECRETS,
                        t("Secrets…"),
                        t("the secrets this machine's daemon is reached with"),
                        self._lists_secrets,
                    )
                ],
            )
        one = next((one for one in self._daemons if one["name"] == under), None)
        if one is None:
            return None
        name = one["name"]
        return (
            name,
            [
                Action(
                    _CONNECTS,
                    t("Connect"),
                    t("reaches the daemon now, installing hmz there where it has to"),
                    lambda: self._connects(name),
                ),
                Action(
                    _EDITS,
                    t("Edit"),
                    t("changes what reaches the daemon"),
                    lambda: self._writes_daemon(one),
                ),
                Action(
                    _ACT_REMOVE,
                    t("Remove"),
                    t("removes this daemon"),
                    lambda: self._removes_daemon(name),
                    variant="error",
                ),
                Action(
                    _COPY_NAME,
                    t("Copy name"),
                    name,
                    lambda: self.copies(name),
                ),
            ],
        )

    def _took_daemon(self, named: str) -> None:
        """Opens the menu of the daemon chosen.

        Args:
          named: The row chosen, by its id.
        """
        del named
        self.action_menu()

    def _connects(self, name: str) -> None:
        """Reaches one daemon now, or again at once where it failed."""
        try:
            remotes().connect(name)
        except (LookupError, RuntimeError) as why:
            self._said = bad(escape(str(why)))
        else:
            # How it stands is its row's to say.
            self._said = ""
        self._fill()

    @work
    async def _lists_secrets(self) -> None:
        """Lists this machine's secrets, and generates, rotates or revokes the one asked.

        Over this machine's own socket, the trusted route secrets are managed over. A secret
        generated or rotated is shown once, and never again.
        """
        if self.opening():
            return
        try:
            await self._secrets()
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
        finally:
            self.opened()

    async def _secrets(self) -> None:
        """Asks which secret and what of it, does that, and shows a secret made.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
            refused it, saying why.
        """
        import asyncio

        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        listed = await asyncio.to_thread(_rpc, LOCAL_DAEMON, "secrets.list")
        secrets = list(cast("list[dict[str, Any]]", listed or []))
        picked = await showing.push_screen_wait(Secrets(secrets))
        if picked is None:
            return
        if picked == _NEW_SECRET:
            taken = frozenset(str(one["name"]) for one in secrets)
            named, done = await showing.push_screen_wait(Naming(taken)), "generate"
        else:
            named, done = picked, await showing.push_screen_wait(Secreted(picked))
            if done not in (_ROTATES, _REVOKES) or (
                await showing.push_screen_wait(Confirming(done, picked)) != done
            ):
                return
        if not named or done not in ("generate", _ROTATES, _REVOKES):
            return
        said = await asyncio.to_thread(
            _rpc, LOCAL_DAEMON, f"secrets.{done}", {"name": named}, writes=True
        )
        if done == _REVOKES:
            self._said = iffy(t("{name} revoked", name=escape(named)))
            self._told.append(
                "[dim]" + t("secret {name} revoked", name=escape(named)) + "[/dim]"
            )
            self._fill()
            return
        self._said = t("{name} saved", name=escape(named))
        self._told.append(
            "[dim]" + t("secret {name} saved", name=escape(named)) + "[/dim]"
        )
        self._fill()
        await showing.push_screen_wait(Revealed(str(said["secret"])))

    def _removes_daemon(self, name: str) -> None:
        """Takes one daemon away, at once."""
        try:
            _registered().remove(name)
        except (LookupError, OSError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._said = iffy(t("{name} removed", name=escape(name)))
            self._told.append(
                "[dim]" + t("daemon {name} removed", name=escape(name)) + "[/dim]"
            )
        self._read_daemons_again()

    def _read_daemons_again(self) -> None:
        """Reads the daemons written down again, and draws them."""
        self._daemons = _registered().all()
        self._fill()

    @work
    async def _writes_daemon(self, one: dict[str, Any] | None) -> None:
        """Asks what one daemon is, on one form, and writes it down at once.

        Args:
          one: The daemon as it is written down, or None for one being added.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        taken = frozenset(each["name"] for each in self._daemons)
        try:
            chosen = await showing.push_screen_wait(Daemoning(one, taken=taken))
        finally:
            self.opened()
        if chosen is None:
            return
        if isinstance(chosen, str):
            if chosen == _TAKES_AWAY and one is not None:
                self._removes_daemon(one["name"])
            return
        name = chosen.pop("name")
        try:
            _registered().write(name, chosen, replace=one is not None)
        except (OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._aim, self._said = name, t("{name} saved", name=escape(name))
            self._told.append(
                "[dim]" + t("daemon {name} saved", name=escape(name)) + "[/dim]"
            )
        self._read_daemons_again()

    @work
    async def _brings_daemons(self) -> None:
        """Asks which hosts of the ssh config to bring in, and writes them down at once."""
        try:
            offered = _registered().offered()
        except OSError as why:
            self._said = bad(
                escape(t("The ssh config could not be read: {why}.", why=why))
            )
            self._fill()
            return
        if not offered:
            self._said = t("every host of your ssh config is a daemon already")
            self._fill()
            return
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(Bringing(offered))
        finally:
            self.opened()
        if not chosen:
            return
        try:
            added = _registered().imported(chosen)
        except (LookupError, OSError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._said = escape(t("{n} daemons imported", n=len(added)))
            self._told.append(f"[dim]{self._said}[/dim]")
            if added:
                self._aim = added[0]
        self._read_daemons_again()


class Adjusted(NamedTuple):
    """What the settings menu answers with: what was changed, and what happened.

    Attributes:
      enable_sentry: Whether Humanize reports its own failures from now on, or None where
        that was not touched.
      details: Whether the working of each turn is shown, or None where that was not touched.
      notifications: Which notifications are wanted from now on, as `settings.set` answered
        them, or None where they were not touched.
      forget: Whether to forget what this workspace was set up to run.
      told: What the pages that write for themselves -- the accounts, the runtimes and the
        nous -- did, as lines for the transcript.
      corrected: The accounts corrected, as `(cli, name)`, whose models are to be asked for
        again: what an account runs follows from where it signs in, and a gateway moved is a
        list of models from the one it left.
    """

    enable_sentry: bool | None = None
    details: bool | None = None
    notifications: Mapping[str, Any] | None = None
    forget: bool = False
    told: tuple[str, ...] = ()
    corrected: tuple[tuple[str, str], ...] = ()


#: What can be done with a run that has already happened, once somebody is inside it: pick it
#: up where it stopped, for a flow that says it can be, and package the whole of it up --
#: trace and all -- to send to somebody who was not there. The first is answered outside this
#: module -- starting a flow is the interface's -- so it is named where it is read, and it is
#: named after the command it is, since a row and a command that did the same thing under two
#: names would be two things to learn.
RESUMES, _EXPORTS = "resume", "export"

#: Backing a run up by hand, to the targets it was started with or else the defaults.
_UPLOADS = "upload"

#: And reading it as a timeline, which is a screen of its own (:mod:`hmz.tui.exomyth`).
_EXOMYTH = "exomyth"

#: Copying what an epic is called, what it was asked, and where it is written down.
_COPY_NAME, _COPY_TASK, _COPY_PATH = "copy-name", "copy-task", "copy-path"

#: And reading it as its graph, its called flows and its sessions (:mod:`hmz.tui.epic`).
_GRAPH = "graph"

#: The kind of an epic an earlier hmz kept a chat as -- a chat is no epic now, and is listed
#: by `chat.list` and never here -- which has no timeline to draw; and the flow one earlier
#: still ran one as.
_CHAT = "chat"

#: The kinds an epic can be.
_EPIC_KINDS = ("flow", _CHAT)

#: How much of a task a row of the runs shows, before it is what a run is rather than a line.
_ENOUGH_TASK = 60


class Doing(NamedTuple):
    """What somebody asked to have done with one run that has already happened.

    Attributes:
      epic: The run, by the directory it is written in, or None where this is only what the
        sheet has to say on the way out.
      doing: What to do with it, which is what the menu under it answered, and "" where the
        sheet did it itself.
      said: What happened while the sheet was open, for the transcript: a menu that wrote an
        archive and said nothing afterwards is one nobody can read back.
      daemon: The daemon whose epics to list instead, by name, or "" to stay on this one;
        or, to follow an epic there, the daemon it is on.
      there: The workspace there of the epic to follow.
      slot: Which of that workspace's hosts holds it: "" for its own, `chat:<hex>` for a
        chat's.
      start: What to start there once attached, as `epic.start` takes it, or None to start
        nothing.
    """

    epic: Path | None = None
    doing: str = ""
    said: tuple[str, ...] = ()
    daemon: str = ""
    there: str = ""
    slot: str = ""
    start: dict[str, Any] | None = None


def _asked_for(task: str) -> str:
    """What a run was asked to do, as much of it as a row has room for.

    Args:
      task: The whole of it, which is however long whoever started the run made it.

    Returns:
      Its first line's worth, on one line, cut with an ellipsis where it was cut.
    """
    said = " ".join(task.split())
    return said if len(said) <= _ENOUGH_TASK else f"{said[: _ENOUGH_TASK - 1]}…"


def _homed(said: str) -> str:
    """A path, with a home directory written as `~`, as a shell writes one."""
    home = str(Path.home())
    return (
        f"~{said[len(home) :]}" if said == home or said.startswith(f"{home}/") else said
    )


def _ran_in(ran: Ran) -> str:
    """Where one run ran, as a row says it: an older one may not have written it down."""
    return _homed(ran.workspace) if ran.workspace else t("an unknown folder")


def _figures(ran: Ran) -> list[str]:
    """What one run came to, as its row and its graph say it.

    Args:
      ran: The run.

    Returns:
      Its agents, what it spent and how long it took, where it said, and the targets it is
      backed up to, each a part of a line: none for a part it has nothing to say for.
    """
    spent = ran.spent or {}
    cost, tokens = spent.get("cost"), spent.get("output_tokens")
    backed = [name for name, said in ran.backed.items() if said.get("ok")]
    took = _took(ran) if ran.ended else ""
    return [
        part
        for part in (
            ", ".join(one.name or one.agent for one in ran.agents),
            money(float(cost)) if isinstance(cost, (int, float)) else "",
            t("{tokens} out", tokens=thousands(float(tokens)))
            if isinstance(tokens, (int, float)) and tokens
            else "",
            t("took {time}", time=took) if took else "",
            t("backed up to {targets}", targets=", ".join(backed)) if backed else "",
        )
        if part
    ]


def _took(ran: Ran) -> str:
    """How long one run that ended took, from its start to its end, or "" where unsaid."""
    try:
        began = datetime.datetime.fromisoformat(ran.began)
        ended = datetime.datetime.fromisoformat(ran.ended)
    except ValueError:
        return ""
    return lasting((ended - began).total_seconds())


def chatting(epic: Ran | Mapping[str, Any] | str) -> bool:
    """Whether an epic is of a chat: a conversation, which has no timeline and nothing to stop.

    The host of a chat going, as its status says it, or an epic an earlier hmz kept a chat
    as, which is read and never carried on: a chat is written down as no epic now. Read off the
    kind, which every record, row and status written now
    carries. Where none is said, the epic was written by an hmz that
    ran a chat as the flow `chat`, and it is a chat where that is its flow.

    Args:
      epic: The epic as a run read back off its record; as a row or a status says it, its kind
        under `kind` or `epic_kind`; or only the flow it was named by, for one with no kind
        to say.

    Returns:
      Whether it is a chat.
    """
    if isinstance(epic, str):
        flow, kind = epic, ""
    elif isinstance(epic, Mapping):
        flow = str(epic.get("ref") or epic.get("flow") or "")
        # A host's own status says `kind` of the host, and `epic_kind` of its epic.
        kind = str(epic.get("epic_kind") or epic.get("kind") or "")
    else:
        flow, kind = epic.flow, str(getattr(epic, "kind", "") or "")
    if kind in _EPIC_KINDS:
        return kind == _CHAT
    return re.split(r"[/#]", named_as(flow).rstrip("/#"))[-1] == _CHAT


def _named(epic: Ran | Mapping[str, Any]) -> str:
    """What one epic is, as a row of a list names it: its flow, or `chat` for a chat.

    Args:
      epic: The epic, read back off its record or as a daemon's row says it.

    Returns:
      The word, which for a chat is not its flow: a chat has none.
    """
    if chatting(epic):
        return _CHAT
    return str(epic.get("flow") or "") if isinstance(epic, Mapping) else epic.flow


def _when(said: str) -> str:
    """One of the moments an epic writes down, as a row of a list says one.

    Args:
      said: The moment, as it was written -- `2026-08-16T03:04:05.123Z`.

    Returns:
      It, to the minute, and whatever was written where that is not what it is.
    """
    if len(said) < len("YYYY-MM-DDTHH:MM"):
        return said
    return said[:16].replace("T", " ")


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


def _backed(name: str, said: dict[str, Any]) -> str:
    """How one epic's last backup to one target went, as a line about it reads."""
    when = _when(str(said.get("at") or ""))
    if said.get("ok"):
        return t("{name}: uploaded {when}", name=name, when=when)
    return t(
        "{name}: failed, {error} {when}",
        name=name,
        error=said.get("error") or t("unknown"),
        when=when,
    )


def _how(ran: Ran) -> str:
    """How one run ended, as a line about it reads.

    Args:
      ran: The run.

    Returns:
      What became of it, in words, as its daemon says it: `running` while a process holds it
      -- a host, an `hmz exec` -- and otherwise `unfinished` where it was abandoned where it
      stood: the machine it was on went, or the interface came down under it.
    """
    return {
        "done": t("done"),
        "failed": t("failed"),
        "stopped": t("stopped"),
        "running": t("still going"),
    }.get(ran.how, t("unfinished"))


#: The row an export is told where it goes on.
_TO = "to"


def _downloads() -> str:
    """Where an archive goes and comes from unless somebody says otherwise, as a browser's do.

    Returns:
      `~/Downloads/` where there is one, else `~/`, written as a directory.
    """
    return "~/Downloads/" if (Path.home() / "Downloads").is_dir() else "~/"


def _dropped(said: str) -> str:
    """A path as typed, or as a terminal pastes a file dropped onto it: quoted or escaped.

    Args:
      said: What was written.

    Returns:
      The path it names.
    """
    said = said.strip()
    if said.startswith("file://"):
        said = unquote(said.removeprefix("file://"))
    if Path(said).expanduser().exists():
        return said
    try:
        parts = shlex.split(said)
    except ValueError:
        return said
    return parts[0] if len(parts) == 1 else said


class Exporting(Form[str]):
    """Where one run's archive goes: a file, or a directory to put it in under its own name.

    Asked rather than assumed. A bundle is made to be sent, and one that landed somewhere of
    its own choosing is one somebody has to go looking for -- or, landed in the project they
    are standing in, one the next commit of everything carries along. The path is finished as
    it is typed, as every path written on a form is, and starts as the downloads directory,
    as a browser's export lands there: enter twice sends it there, a letter typed replaces it.
    """

    def __init__(self, named: str) -> None:
        """Initializes the form on nowhere: where it goes is somebody's to say.

        Args:
          named: What the run is called, which the archive is named after.
        """
        super().__init__()
        self._named = named
        self._typed_in[_TO] = _downloads()
        self._fresh.add(_TO)

    def asked(self) -> list[Question]:
        """Where it goes."""
        from hmz.model.epics import BUNDLE

        return [
            Question(
                _TO,
                t("To"),
                t(
                    "a file, or a folder to put {name} in",
                    name=BUNDLE.format(epic=self._named),
                ),
                needed=not self._typed_in.get(_TO, "").strip(),
                path=True,
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("writes the archive there")

    def _ask(self) -> None:
        """Says what an export is."""
        self.query_one("#asked", Label).update(t("Export epic"))
        self.query_one("#about", Label).update(
            t(
                "The whole epic as one archive, with its trace, to "
                "send to somebody who was not there. Credentials "
                "are struck out of every byte of it."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with where it goes, once that is somewhere."""
        said = self._typed_in.get(_TO, "").strip()
        if not said:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        # As it was written rather than as a path: a separator it ends in says a directory
        # not made yet, and a path would drop it.
        self.dismiss(said)


#: The row an import is told which file it reads on.
_FILE = "file"


class ImportingEpic(Form[str]):
    """Which `.hmzepic` to read back in, as an epic of the directory it says it ran in.

    Asked as an export asks where it goes: a path, finished as it is typed, starting from the
    downloads directory -- tab takes each file there in turn -- or a file dropped onto the
    terminal, which pastes its path.
    """

    def __init__(self) -> None:
        """Initializes the form on the downloads directory, which a letter typed replaces."""
        super().__init__()
        self._typed_in[_FILE] = _downloads()
        self._fresh.add(_FILE)

    def asked(self) -> list[Question]:
        """Which file."""
        from hmz.model.epics import BUNDLE

        return [
            Question(
                _FILE,
                t("File"),
                t(
                    "Only a {suffix} file is imported.",
                    suffix=BUNDLE.removeprefix("{epic}"),
                ),
                needed=not self._typed_in.get(_FILE, "").strip(),
                path=True,
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("imports the epic")

    def _ask(self) -> None:
        """Says what an import is."""
        self.query_one("#asked", Label).update(t("Import epic"))
        self.query_one("#about", Label).update(
            t("An epic somebody exported, read back in under the folder it ran in.")
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the file, once there is one."""
        said = _dropped(self._typed_in.get(_FILE, ""))
        if not said:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        self.dismiss(said)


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

        from hmz.model.epics import ENDINGS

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
        from hmz.model.epics import found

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
          to: Where the archive goes, as :class:`Exporting` answered.
        """
        import asyncio

        from hmz.model.figures import sized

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
                from .exomyth import Exomyth

                await showing.push_screen_wait(Exomyth(ran, daemon=self._daemon))
                continue
            if said == _GRAPH:
                from .epic import Graph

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
        from .stored import targets

        return dict(_rpc(self._daemon, "runs.get", {"name": name})), targets()


#: This machine's daemon, which `/epics` lists the epics of until another is picked.
LOCAL_DAEMON = "local"

#: The daemons of other machines, reached as each is first asked for: one reach for the
#: whole interface, let go of as it closes (:func:`let_go`).
_REACH: list[Any] = []
_REACHING = threading.Lock()

#: How long a daemon is given to answer one call, in seconds.
_ASKING = 120.0

#: And one that reads or packs every log an epic kept, or reads a whole archive in, which an
#: epic of gigabytes of logs takes minutes over: a day, as good as no limit.
_READING = 86400.0

#: How much of an epic's archive one `files.read` brings: the most a chunk carries.
_CHUNK = 1 << 20


def remotes() -> Any:
    """Every daemon of another machine, as this interface reaches each."""
    # Asked from the screen's thread and from workers alike: one reach, however many ask.
    with _REACHING:
        if not _REACH:
            # Asked of whoever is at this interface where a machine has no hmz.
            _REACH.append(_registered().remotes(install=None, kind="tui"))
        return _REACH[0]


def asking() -> list[str]:
    """The daemons of other machines that ask whether to install hmz there, by name."""
    with _REACHING:
        if not _REACH:
            return []
        reach = _REACH[0]
    return [
        name for name in daemon_names()[1:] if reach.state(name)["state"] == "asking"
    ]


def reached() -> list[str]:
    """The daemons of other machines this interface has reached and that are up, by name."""
    with _REACHING:
        if not _REACH:
            return []
        reach = _REACH[0]
    return [name for name in daemon_names()[1:] if reach.state(name)["state"] == "up"]


class Installs(Popup):
    """Whether to install hmz on the machine of a daemon that has none."""

    CSS = _popup("Installs")

    ESC: ClassVar = t("Not now")

    PRIMARY: ClassVar = "yes"

    def __init__(self, daemon: str) -> None:
        """Initializes the question.

        Args:
          daemon: The daemon that asks.
        """
        super().__init__()
        self.daemon = daemon
        self.asked = t("hmz is not installed on {name}. Install it?", name=daemon)

    def rows(self) -> list[tuple[str, str, str]]:
        """Installing it, or leaving the daemon unreached."""
        return [
            ("yes", t("Install"), t("installs hmz there, and uv where there is none")),
            (
                "no",
                t("Not now"),
                t("leaves the daemon unreached until it is connected again"),
            ),
        ]


def let_go() -> None:
    """Stops reaching every daemon of another machine, where any was reached."""
    while _REACH:
        _REACH.pop().close()


def _registered() -> Registry:
    """The daemons of other machines written down here: this interface's, not a daemon's."""
    from hmz.reach.daemons import Daemons as Registry

    return Registry()


def _carried(pages: Sequence[str]) -> list[tuple[str, dict[str, Any]]]:
    """The calls that write this machine's settings to another daemon, of some pages.

    Made of what this machine's daemon answers, as :func:`hmz.reach.daemons.carried` says:
    asked only what the pages carried hold.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If this machine's daemon was not
        reached or refused, saying why.
    """
    from hmz.reach.daemons import carried

    def asked(method: str, *wanted: str) -> Any:
        return _rpc(LOCAL_DAEMON, method) if set(wanted) & set(pages) else {}

    return carried(
        pages,
        settings=asked("settings.get", "general", "backup"),
        nous=asked("nous.list", "nous"),
        runtimes=asked("runtimes.list", "runtimes"),
    )


def daemon_names() -> list[str]:
    """Every daemon there is to switch to, by name: Local first, then each written down."""
    return [LOCAL_DAEMON, *(one["name"] for one in _registered().all())]


def _stands(said: dict[str, str]) -> str:
    """How one daemon stands, as a row says it: its state, and what was said last."""
    state = said.get("state", "")
    word = _worded(state)
    if said.get("detail"):
        word += f": {said['detail']}"
    elif state == "up" and said.get("version"):
        word += f", hmz {said['version']}"
    return word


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
    set_up = _rpc(daemon, "flows.get", {"workspace": workspace, "name": flow})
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
        import asyncio

        from hmz.model.figures import sized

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
            at, size = await asyncio.to_thread(exported, self._daemon, name, to)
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


def _brought(daemon: str, name: str, at: Path) -> tuple[Path, int]:
    """Brings the archive a daemon makes of one epic here, a chunk at a time.

    Written beside where it goes first and moved into place, so that a file there already is
    replaced whole or not at all.

    Args:
      daemon: The daemon, by name.
      name: The epic.
      at: Where it goes.

    Returns:
      Where it went, and how many bytes it is.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it could not be brought, saying why.
    """
    import base64

    at.parent.mkdir(parents=True, exist_ok=True)
    beside = at.with_name(f".{at.name}.new")
    with _session(daemon) as client:
        handle = client.call("runs.bundle", {"name": name}, seconds=_READING)["handle"]
        written = 0
        try:
            # Readable by its owner alone, as every archive hmz writes is: it holds every
            # session the epic kept.
            made = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.fchmod(made, 0o600)
            with os.fdopen(made, "wb") as file:
                while True:
                    chunk = client.call(
                        "files.read",
                        {"handle": handle, "offset": written, "length": _CHUNK},
                        seconds=_ASKING,
                    )
                    read = file.write(base64.b64decode(chunk["data"]))
                    written += read
                    if chunk["eof"]:
                        break
                    if not read:
                        raise OSError(
                            t(
                                "The daemon {daemon} sent nothing of the epic {name}.",
                                daemon=daemon,
                                name=name,
                            )
                        )
            beside.replace(at)
        finally:
            beside.unlink(missing_ok=True)
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                client.call("files.close", {"handle": handle}, seconds=_ASKING)
    return at, written


def exported(daemon: str, name: str, to: str) -> tuple[Path, int]:
    """Writes one epic of a daemon as one archive here, where somebody said it goes.

    The daemon packs it (`runs.bundle`) and it is read across a chunk at a time, whichever
    machine that daemon is on: this machine's epics are exported as another's are.

    Args:
      daemon: The daemon, by name.
      name: The epic.
      to: Where it goes, as :class:`Exporting` answered: a file, or a directory to put it
        in under its own name.

    Returns:
      Where it landed, and how many bytes it is.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it could not be written, saying why.
    """
    return _brought(daemon, name, _lands_at(name, to))


def _lands_at(name: str, to: str) -> Path:
    """Where one epic's archive is written here, out of what was asked for.

    Args:
      name: What the epic is called, which is what its archive is called after.
      to: A file, or a directory to put it in under its own name, from the home a leading
        `~` names where it starts with one.

    Returns:
      The file to write, whole rather than relative: what is shown is a path somebody is
      about to attach something to, and a relative one is a path they then have to remember
      which directory they were standing in for.

    Raises:
      RuntimeError: If it starts from a home directory there is not.
    """
    from hmz.model.epics import BUNDLE

    asked = Path(to).expanduser().absolute()
    # A trailing separator as well as a directory that is already there: `out/` where `out/`
    # has not been made yet is a directory somebody means to fill, and answering it with an
    # extensionless file called `out` would have the next export write over the last.
    if asked.is_dir() or to.endswith(("/", os.sep)):
        return asked / BUNDLE.format(epic=name)
    return asked


def imported(daemon: str, source: str) -> dict[str, Any]:
    """Sends one `.hmzepic` of this machine to a daemon, and reads it in there as an epic.

    Named by its path to this machine's daemon, which reads it where it is; sent to another's a
    chunk at a time through a write handle (`files.create`, `files.write`), which `runs.import`
    takes.

    Args:
      daemon: The daemon, by name.
      source: The file, as it was written or dropped.

    Returns:
      What `runs.import` answered: the epic's `name`, its `workspace`, whether it is
      `resumable` there and `why` not.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not read in, saying why --
        `<name> is already here, at <where>.` for an epic the daemon has already.
    """
    import base64

    path = Path(source).expanduser()
    if daemon == LOCAL_DAEMON:
        return dict(
            _rpc(
                daemon,
                "runs.import",
                {"path": str(path.absolute())},
                writes=True,
                seconds=_READING,
            )
        )
    with path.open("rb") as file, _session(daemon) as client:
        size = os.fstat(file.fileno()).st_size
        handle = client.call(
            "files.create", {"name": path.name, "size": size}, seconds=_ASKING
        )["handle"]
        try:
            sent = 0
            # Never past the size declared: a file still being written is sent as it was.
            while sent < size and (chunk := file.read(min(_CHUNK, size - sent))):
                sent = int(
                    client.call(
                        "files.write",
                        {
                            "handle": handle,
                            "offset": sent,
                            "data": base64.b64encode(chunk).decode("ascii"),
                        },
                        seconds=_ASKING,
                    )["size"]
                )
        except BaseException:
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                client.call("files.close", {"handle": handle}, seconds=_ASKING)
            raise
        # Taken by the import once it is answered, however it is answered.
        return dict(
            client.call(
                "runs.import",
                {"handle": handle},
                idem=_idem(writes=True),
                seconds=_READING,
            )
        )


#: What a daemon refuses an import of an epic it has already with: its name first.
_ALREADY = re.compile(r"(?P<name>\S+) is already here, at ")


def runs_of(daemon: str, workspace: str = "") -> list[dict[str, Any]]:
    """Every epic a daemon holds, as `runs.list` rows, newest first, a page at a time.

    Args:
      daemon: The daemon, by name.
      workspace: Only the epics of this workspace there, by its whole path, or "" for every
        workspace's.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    ran: list[dict[str, Any]] = []
    while True:
        said = _rpc(
            daemon,
            "runs.list",
            {
                "offset": len(ran),
                "limit": 200,
                **({"workspace": workspace} if workspace else {}),
            },
        )
        page = cast("list[dict[str, Any]]", said.get("runs") or [])
        ran += page
        if not page or len(ran) >= int(said.get("total") or 0):
            return ran


def ran_of(said: Mapping[str, Any]) -> Ran:
    """One epic as a daemon says it -- a `runs.list` row, or `runs.get` whole -- as a run.

    A row says where an epic is written, which sessions it opened and which flows it called
    no more than a list needs: the run it makes is at a directory named as the epic, opened
    no session and called nothing, which is what `runs.get` fills in. How it went is said as
    the daemon says it, `running` and `unfinished` among the words.

    Args:
      said: The epic, as the daemon answered it.

    Returns:
      The run.
    """
    from hmz.model.epics import FLOW, Called, Drove, Session
    from hmz.model.epics import Ran as Run

    def text(one: Mapping[str, Any], key: str) -> str:
        return str(one.get(key) or "")

    def drove(one: Mapping[str, Any]) -> Drove:
        return Drove(
            agent=text(one, "role"),
            backend=text(one, "backend"),
            model=text(one, "model"),
            effort=text(one, "effort"),
            provider=text(one, "provider"),
            name=text(one, "name"),
        )

    def opened(one: Mapping[str, Any]) -> Session:
        return Session(
            agent=text(one, "agent"),
            backend=text(one, "backend"),
            provider=text(one, "provider"),
            ident=text(one, "ident"),
            name=text(one, "name"),
            at=text(one, "at"),
            flow=text(one, "flow"),
            parent=text(one, "parent"),
            harness=text(one, "harness"),
        )

    def called(one: Mapping[str, Any]) -> Called:
        return Called(
            flow=text(one, "flow"),
            task=text(one, "task"),
            record="",
            began=text(one, "began"),
            ended=text(one, "ended"),
            how=text(one, "how"),
            calls=tuple(called(each) for each in one.get("calls") or ()),
        )

    sessions: object = said.get("sessions")
    spent: object = said.get("spent")
    budget: object = said.get("budget")
    return Run(
        at=Path(text(said, "at") or text(said, "name")),
        flow=text(said, "flow"),
        task=text(said, "task"),
        workspace=text(said, "workspace"),
        began=text(said, "began"),
        ended=text(said, "ended"),
        how=text(said, "how"),
        agents=tuple(drove(one) for one in said.get("agents") or ()),
        sessions=tuple(opened(one) for one in cast("list[Mapping[str, Any]]", sessions))
        if isinstance(sessions, list)
        else (),
        called=tuple(called(one) for one in said.get("calls") or ()),
        resumable=bool(said.get("resumable")),
        ref=text(said, "ref"),
        envs=tuple(str(one) for one in said.get("envs") or ()),
        used=tuple(str(one) for one in said.get("used") or ()),
        params=dict(said.get("params") or {}),
        budget=dict(cast("Mapping[str, Any]", budget))
        if isinstance(budget, Mapping)
        else None,
        picked_up=text(said, "picked_up"),
        profile_flow=bool(said.get("profile_flow")),
        profile_environment=bool(said.get("profile_environment")),
        spent=dict(cast("Mapping[str, Any]", spent))
        if isinstance(spent, Mapping)
        else None,
        backup=tuple(str(one) for one in said.get("backup") or ()),
        backed=dict(said.get("backed") or {}),
        kind=text(said, "kind") or FLOW,
    )


#: The first row of `/ai`, which makes a conversation rather than carrying one on.
AI_NEW = "new"

#: What an Ai-chan conversation may reach, widest first, and what it may change there.
_AI_SCOPES = ("daemon", "workspace", "epic")
_AI_PRESETS = ("read-only", "danger-full-access")

#: The rows of the form a new conversation is asked on, in the order they are asked.
_AI_SCOPE, _AI_NOUS, _AI_PRESET = "scope", "nous", "preset"

#: How each state of a conversation is said on its row.
_AI_STATES = {
    "running": t("typing…"),
    "waiting": t("between turns"),
    "folded": t("folded away"),
}


class AiMarks:
    """What this interface keeps of her conversations: the pinned, the unread, what was read.

    Kept here and nowhere else, as the web page keeps its own in the browser: pinning a
    conversation or marking it unread changes how this interface lists it, and nothing about
    the conversation.
    """

    def __init__(self) -> None:
        """Starts with nothing pinned and nothing read."""
        #: The ids pinned, which are listed first.
        self.pinned: set[int] = set()
        #: The ids marked unread by hand, until each is opened.
        self.unread: set[int] = set()
        #: Up to when each conversation was read, by id, as its `updated` said it then.
        self.seen: dict[int, str] = {}
        #: The id of the conversation on the screen, which is read as it is said in, or None.
        self.following: int | None = None

    def reads(self, one: Mapping[str, Any]) -> None:
        """Takes a conversation as read up to what was last said in it."""
        number = int(one["id"])
        self.unread.discard(number)
        self.seen[number] = str(one.get("updated") or "")

    def follows(self, one: Mapping[str, Any] | None) -> None:
        """Takes one conversation as the one on the screen, or none of them for None."""
        self.following = None if one is None else int(one["id"])
        if one is not None:
            self.reads(one)

    def is_unread(self, one: Mapping[str, Any]) -> bool:
        """Whether one is unread here: marked so, or said in since it was last read."""
        number = int(one["id"])
        if number == self.following:
            self.seen[number] = str(one.get("updated") or "")
            return False
        if number in self.unread:
            return True
        seen = self.seen.get(number)
        return seen is not None and str(one.get("updated") or "") > seen

    def ordered(self, listed: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """The conversations as they are listed: the pinned first, then the latest said in."""

        def when(one: Mapping[str, Any]) -> tuple[str, int]:
            return str(one.get("updated") or one.get("created") or ""), int(one["id"])

        latest = sorted((dict(one) for one in listed), key=when, reverse=True)
        return sorted(latest, key=lambda one: int(one["id"]) not in self.pinned)


#: What this interface keeps of the conversations of this machine's daemon.
AI_MARKS = AiMarks()


def ai_chan(method: str, **params: Any) -> Any:
    """One `aichan.*` call of this machine's daemon, answered.

    Args:
      method: `list`, `create` or `forget`.
      **params: What it takes.

    Returns:
      What the daemon answered.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    return _rpc(LOCAL_DAEMON, f"aichan.{method}", params, writes=method != "list")


def nous_named() -> list[str]:
    """Every nous this machine's daemon has, by name, as `nous.list` answers them.

    Returns:
      The names, in the order written down.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    listed = _rpc(LOCAL_DAEMON, "nous.list")
    return [str(one["name"]) for one in listed.get("nous") or ()]


def ai_scope(one: Mapping[str, Any], *, short: bool = False) -> str:
    """What one Ai-chan conversation may reach, as a row and the status line say it.

    Args:
      one: The conversation, as `aichan.list` answers it.
      short: Whether to name a workspace by its last part alone, as the status line does,
        which a whole path would push off the screen.

    Returns:
      `daemon`, `workspace <dir>` or `epic <name>`.
    """
    scope = str(one.get("scope") or "")
    if scope == "epic":
        return f"epic {one.get('epic') or ''}"
    if scope == "workspace":
        there = str(one.get("workspace") or "")
        named = (
            there.rstrip("/").rsplit("/", 1)[-1] or there if short else _homed(there)
        )
        return f"workspace {named}"
    return scope


def _ai_row(one: Mapping[str, Any]) -> str:
    """What one conversation is, beside its title: scope, nous, permission and how it stands."""
    state = str(one.get("state") or "")
    return _DOT.join(
        [
            ai_scope(one),
            str(one.get("nous") or ""),
            str(one.get("preset") or ""),
            t(_AI_STATES[state]) if state in _AI_STATES else state,
        ]
    )


class AiChans(Picks):
    """`/ai`: a new Ai-chan conversation, and every one the daemon holds.

    The pinned first, then the latest said in, as the web page's drawer lists them. Enter on
    one follows it in the log screen; `m` on one offers what the drawer's menu does --
    renaming it, pinning it, marking it read or unread, and deleting it after asking. Read
    once as the menu opens, and again after a conversation is renamed or deleted.
    """

    asked = t("Ai-chan")
    about = t(
        "Ask Ai-chan what your epics did, have her steer a session, or run something "
        "for you."
    )

    def __init__(
        self,
        conversations: Sequence[Mapping[str, Any]],
        marks: AiMarks | None = None,
    ) -> None:
        """Lists the conversations `aichan.list` answered.

        Args:
          conversations: Each, as it answered.
          marks: Which of them are pinned and which unread; this interface's own for None.
        """
        super().__init__(AI_NEW)
        self._marks = AI_MARKS if marks is None else marks
        self._conversations = self._marks.ordered(conversations)
        self._said = ""
        #: What became of the last thing done from the menu.
        self._done = ""
        #: The ids of the conversations forgotten from here.
        self.forgotten: set[int] = set()

    def conversation(self, picked: str) -> dict[str, Any] | None:
        """One conversation listed now, by the id the menu answered with.

        Args:
          picked: The id, as the menu answered it.

        Returns:
          The conversation, as `aichan.list` answered it, or None for none of them.
        """
        return next(
            (one for one in self._conversations if str(one["id"]) == picked), None
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """New, then each conversation by its id."""
        return [
            (
                AI_NEW,
                t("New conversation"),
                t("a conversation with a scope, nous and permissions of its own"),
            ),
            *(
                (
                    str(one["id"]),
                    (
                        f"{humanfia.SQUARE} "
                        if int(one["id"]) in self._marks.pinned
                        else ""
                    )
                    + f"Ai-chan#{one['id']}{_DOT}{one.get('title') or ''}",
                    _ai_row(one),
                )
                for one in self._conversations
            ),
        ]

    def unread(self, answer: str) -> bool:
        """Whether a conversation was said in since it was read here, or is marked unread."""
        one = self.conversation(answer)
        return one is not None and self._marks.is_unread(one)

    def nothing(self) -> str:
        """What went wrong with the last thing done, what it did, or that there are none."""
        if self._said:
            return f"[$error]{escape(self._said)}[/]"
        if self._done:
            return escape(self._done)
        return "" if self._conversations else t("No conversations yet")

    def menu(self) -> tuple[str, list[Action]] | None:
        """What the drawer's menu does to the conversation under the cursor."""
        one = self.conversation(self.under())
        if one is None:
            return None
        number = int(one["id"])
        pinned = number in self._marks.pinned
        unread = self._marks.is_unread(one)
        return (
            f"Ai-chan#{number}",
            [
                Action(
                    "rename",
                    t("Rename"),
                    t("gives the conversation another title"),
                    partial(self._renames, one),
                ),
                Action(
                    "pin",
                    t("Unpin") if pinned else t("Pin"),
                    t("lists the conversation by when it was last said in again")
                    if pinned
                    else t(
                        "keeps the conversation at the top of the list on this machine"
                    ),
                    partial(self._pins, number, on=not pinned),
                ),
                Action(
                    "read",
                    t("Mark as read") if unread else t("Mark as unread"),
                    t("takes the unread dot off it")
                    if unread
                    else t("dots the conversation until it is opened"),
                    partial(self._reads, one, read=unread),
                ),
                Action(
                    "forget",
                    t("Delete"),
                    t(
                        "deletes the conversation and its scratch directory, "
                        "after asking"
                    ),
                    partial(self._forgets, number),
                    variant="error",
                ),
            ],
        )

    def _redrawn(self, done: str = "", wrong: str = "") -> None:
        """Draws the list again, saying what the last thing done came to."""
        self._done, self._said = done, wrong
        self._conversations = self._marks.ordered(self._conversations)
        self._rows = None
        self._fill()

    def _pins(self, number: int, *, on: bool) -> None:
        """Pins one conversation to the top of this interface's list, or lets it go."""
        (self._marks.pinned.add if on else self._marks.pinned.discard)(number)
        self._redrawn(t("Pinned") if on else "")

    def _reads(self, one: Mapping[str, Any], *, read: bool) -> None:
        """Marks one conversation read up to now, or unread until it is opened."""
        if read:
            self._marks.reads(one)
        else:
            self._marks.unread.add(int(one["id"]))
        self._redrawn()

    def _showing(self) -> App[None]:
        return cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )

    @work
    async def _renames(self, one: dict[str, Any]) -> None:
        """Asks what one conversation is to be called, and renames it by `aichan.rename`.

        Args:
          one: The conversation.
        """
        import asyncio

        title = await self._showing().push_screen_wait(
            AiRenames(str(one.get("title") or ""))
        )
        if not title:
            return
        try:
            await asyncio.to_thread(ai_chan, "rename", id=int(one["id"]), title=title)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._redrawn(wrong=str(why))
            return
        one["title"] = title
        self._redrawn(t("Renamed"))

    @work
    async def _forgets(self, number: int) -> None:
        """Asks whether to delete one conversation, and forgets it by `aichan.forget`.

        Args:
          number: Its id.
        """
        import asyncio

        if await self._showing().push_screen_wait(AiForgets(number)) != "yes":
            return
        try:
            await asyncio.to_thread(ai_chan, "forget", id=number)
            self.forgotten.add(number)
            listed = await asyncio.to_thread(ai_chan, "list")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._redrawn(wrong=str(why))
            return
        self._marks.pinned.discard(number)
        self._marks.unread.discard(number)
        self._conversations = [dict(one) for one in listed["conversations"]]
        self._redrawn(t("Deleted"))

    @on(OptionList.OptionSelected)
    def _opened(self, event: OptionList.OptionSelected) -> None:
        """Takes the conversation picked as read: it is about to be on the screen."""
        one = self.conversation(str(event.option.id).removeprefix("="))
        if one is not None:
            self._marks.follows(one)


class AiForgets(Popup):
    """Whether to delete one Ai-chan conversation, which cannot be carried on after."""

    CSS = _popup("AiForgets")

    PRIMARY: ClassVar = "yes"

    def __init__(self, number: int) -> None:
        """Initializes the question.

        Args:
          number: The conversation's id.
        """
        super().__init__()
        self.asked = f"Ai-chan#{number}{_DOT}{t('Delete this conversation?')}"
        self.about = t(
            "This removes the conversation and its scratch directory, and it "
            "cannot be carried on afterwards."
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Keeping it, which the keys open on, or deleting it."""
        return [
            ("no", t("Cancel"), t("keeps the conversation")),
            ("yes", t("Delete"), t("deletes the conversation now")),
        ]


class AiRenames(Form[str]):
    """What an Ai-chan conversation is to be called: one written row, opening on its title."""

    def __init__(self, title: str) -> None:
        """Opens on the title the conversation has.

        Args:
          title: It.
        """
        super().__init__()
        self._typed_in = {"title": title}
        self._fresh = {"title"}

    def asked(self) -> list[Question]:
        """The title."""
        return [
            Question(
                "title",
                t("New name"),
                t("what the conversation is listed by"),
                needed=not self._typed_in.get("title", "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("renames the conversation")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Rename conversation"))
        self.query_one("#about", Label).update(
            t(
                "A conversation is listed by its title, which is the start of "
                "the first thing said in it until it is given another."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the title, once it says something."""
        title = " ".join(self._typed_in.get("title", "").split())
        if not title:
            self._wrong = t("This needs a title.")
            self._fill()
            return
        self.dismiss(title)


class AiAsked(NamedTuple):
    """A new Ai-chan conversation as the form of `/ai` set it up, waiting for its task.

    Attributes:
      scope: `daemon`, `workspace` or `epic`.
      workspace: The workspace of a `workspace` or `epic` scope, else "".
      epic: The epic of an `epic` scope, else "".
      nous: What Ai-chan thinks with: a nous's name or an agent spec.
      preset: `read-only` or `danger-full-access`.
    """

    scope: str
    workspace: str
    epic: str
    nous: str
    preset: str

    def made(self, task: str) -> dict[str, Any]:
        """What `aichan.create` takes for this conversation, `task` its first message.

        Args:
          task: The first line said.

        Returns:
          The params.
        """
        return {
            "scope": self.scope,
            **({"workspace": self.workspace} if self.scope != "daemon" else {}),
            **({"epic": self.epic} if self.scope == "epic" else {}),
            "nous": self.nous,
            "preset": self.preset,
            "task": task,
        }


class AiChanNew(Form[AiAsked]):
    """A new Ai-chan conversation: its scope, its nous and its preset.

    Asked in order, each with its default; the task is the first line said once the form is done.
    """

    def __init__(
        self, nouses: Sequence[str], *, workspace: str, epic: str, nous: str
    ) -> None:
        """Opens on the defaults.

        Args:
          nouses: Every nous, by name, as `nous.list` answers them.
          workspace: The workspace this interface follows.
          epic: The epic going or last on the host this interface follows, or "" for none.
          nous: The nous the last conversation was made with, the `ai_chan` setting, or ""
            where none was made yet.
        """
        super().__init__()
        self._workspace, self._epic = workspace, epic
        self._typed_in = {
            _AI_SCOPE: "epic" if epic else "workspace",
            _AI_NOUS: nous,
            _AI_PRESET: _AI_PRESETS[0],
        }
        self._nouses = list(nouses)
        if nous and nous not in self._nouses:
            self._nouses.insert(0, nous)

    def asked(self) -> list[Question]:
        """The scope, the nous and the preset."""
        typed = self._typed_in
        return [
            Question(
                _AI_SCOPE, t("Scope"), self.means(_AI_SCOPE, typed[_AI_SCOPE]), _STEPS
            ),
            Question(
                _AI_NOUS,
                t("Nous"),
                t("Pick a nous for Ai-chan.")
                if self._nouses
                else t(
                    "what Ai-chan thinks with, written the way `-a` spells an agent"
                ),
                _STEPS if self._nouses else _WRITES,
                needed=not typed[_AI_NOUS].strip(),
            ),
            Question(
                _AI_PRESET,
                t("Permissions"),
                self.means(_AI_PRESET, typed[_AI_PRESET]),
                _STEPS,
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """What each stepped row is picked from.

        Args:
          held: The row.

        Returns:
          Its values.
        """
        if held == _AI_SCOPE:
            return _AI_SCOPES if self._epic else _AI_SCOPES[:2]
        if held == _AI_NOUS:
            return self._nouses
        return _AI_PRESETS

    def means(self, held: str, value: str) -> str:
        """What a scope reaches, and what a preset lets her change.

        Args:
          held: The row.
          value: The value.

        Returns:
          A few words, or "" for a value that says itself.
        """
        if held == _AI_SCOPE:
            return {
                "daemon": t("Every workspace and epic here"),
                "workspace": t("In the folder {name}", name=_homed(self._workspace)),
                "epic": t(
                    "the epic {epic} of the folder {folder}",
                    epic=self._epic,
                    folder=_homed(self._workspace),
                ),
            }.get(value, "")
        if held == _AI_PRESET:
            return {
                "read-only": t("Reads, and changes nothing"),
                "danger-full-access": t("Changes what her scope reaches"),
            }.get(value, "")
        return ""

    def done_about(self) -> str:
        """What answering it does."""
        return t("nothing is made yet; the first line you say starts the conversation")

    def _ask(self) -> None:
        """Says what this is."""
        self.query_one("#asked", Label).update(t("New conversation"))
        self.query_one("#about", Label).update(t("Set when the conversation was made"))
        self._fill()

    def action_done(self) -> None:
        """Answers with the conversation set up, once it has a nous."""
        typed = {key: value.strip() for key, value in self._typed_in.items()}
        if not typed[_AI_NOUS]:
            self._wrong = t("Pick a nous for Ai-chan.")
            self._fill()
            return
        scope = typed[_AI_SCOPE]
        self.dismiss(
            AiAsked(
                scope=scope,
                workspace="" if scope == "daemon" else self._workspace,
                epic=self._epic if scope == "epic" else "",
                nous=typed[_AI_NOUS],
                preset=typed[_AI_PRESET],
            )
        )
