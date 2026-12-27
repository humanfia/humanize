"""What holds what is changed in it until it is saved: a menu, and a form.

A menu that holds every change until it is saved (:class:`Drafts`), the question it asks as it is
left holding some (:class:`Confirms`), and a form, which is a menu written into: a row per
:class:`Question`, answered from its button (:class:`Form`).
"""

from __future__ import annotations

import os
import shlex
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from rich.markup import escape
from textual import on
from textual.widgets import Button, Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui._internal.words import t
from hmz.tui.complete import paths
from hmz.tui.dropdown import Value

from .marks import _DROPS, _OPENS, Drop, _chip, switch, switched
from .sheet import (
    _ACT_DONE,
    _ACT_SAVE,
    _CHORD,
    _CHORD_KEYS,
    _CLIMBS,
    _FINISH,
    Action,
    Key,
    Popup,
    Sheet,
    _act,
    _popup,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import ClassVar

    from textual import events
    from textual.screen import Screen

__all__ = [
    "_OPENS_ONTO",
    "_STEPS",
    "_WRITES",
    "Confirms",
    "Drafts",
    "Form",
    "Question",
    "Speaks",
    "_listed",
]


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

    def asks_to_save(self) -> None:
        """Puts the question up, for :meth:`_told_to_save` to do what it is answered with.

        A walk back along the way across the top stops here, whatever is answered: it was a
        click on somewhere else, and this is a question about here.
        """
        if self._answered:
            return  # on its way out with everything held, so there is nothing to ask about
        showing = self._interface()
        _CLIMBS.pop(showing, None)
        showing.push_screen(Confirms(), self._told_to_save)

    def _told_to_save(self, said: str | None) -> None:
        """Saves what is held, drops it, or stays, which is what a third answer is for.

        Args:
          said: What the question was answered with.
        """
        if self._answered:
            return  # what was sent before the question was taken meanwhile
        if said == _KEEP:
            self.applied()
        elif said == _DROP:
            self.dismiss(None)

    def opened_it(self, over: Screen[Any]) -> bool:
        """Whether the screen right over this menu is its question, or was opened from a row.

        Args:
          over: That screen.
        """
        return isinstance(over, Confirms) or super().opened_it(over)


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
        """Puts the questions up, a rule between two, and says what is wrong with them.

        What was answered may be refused once the form is closed, and there is nothing left
        to say it on.
        """
        if not self._up():
            return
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


def _listed(said: str) -> list[str]:
    """A list as its row has it written -- a fallback list, routes: apart by commas."""
    return [one.strip() for one in said.split(",") if one.strip()]
