"""What a row of a sheet is said with: its marks, its widths, its colours, and a switch.

The glyphs and the widths every row is laid out by, the ids a sheet makes up beside the names
its rows are kept under, the two values a switch drops, and the colours a line about something
that went wrong, or something worth knowing, is drawn in. None of it needs a sheet, so what draws
the run (:mod:`hmz.tui.monitoring`) and the pages beside the sheets say their rows with it too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from rich.cells import cell_len
from rich.markup import escape
from textual.content import Content

from hmz.tui._internal.words import known, t
from hmz.tui.dropdown import Value

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "_APART_MARK",
    "_DOT",
    "_DROPS",
    "_INFORCE",
    "_LABEL",
    "_NO",
    "_OPENS",
    "_TAKES_AWAY",
    "_UNREAD",
    "_YES",
    "Drop",
    "_capitals",
    "_chip",
    "_shade",
    "_shortly",
    "_worded",
    "bad",
    "hinted",
    "iffy",
    "switch",
    "switched",
]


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


#: How much of a directory a row says: the last of it, which is what tells one project from
#: another. The rest is a home directory, which says nothing and is nobody else's business.
_ENOUGH = 2


def _shortly(said: str) -> str:
    """One path, as much of it as a row has room for: the last parts of it."""
    parts = said.rstrip("/").split("/")
    return "/".join(parts[-_ENOUGH:]) if len(parts) > _ENOUGH else said
