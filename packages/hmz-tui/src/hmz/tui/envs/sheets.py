"""What the sheets and the panes of `/env` are drawn from: rows, lists, forms and dialogs.

The rows a directory, a repository and a change are read into, alike for a sheet and a pane; the
shared base of the list sheets (:class:`_Listing`); and what the pages, the panes and the editor
open over them: the forms a name and a commit are written on (:class:`Named`, :class:`Commit`), the
questions a step that cannot be taken back and a conflicting write ask (:class:`Sure`,
:class:`Conflict`), a file's change (:class:`Diff`), and the lists of the files to open and of the
lines a search found (:class:`Opens`, :class:`Matches`).
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from rich.markup import escape
from rich.syntax import Syntax
from textual import on
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from hmz.tui._internal.words import t
from hmz.tui.closing import Closes
from hmz.tui.pick.form import Form, Question
from hmz.tui.pick.sheet import Key, Popup, Sheet

from .model import _CONFLICTS, _DOT, _STAGED, _decoded, _sized, grouped, unified

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any, ClassVar

    from textual.app import ComposeResult

    from hmz.tui.pick.sheet import Action

    from .reach import Desk

__all__ = [
    "COMPARE",
    "KEEP",
    "RELOAD",
    "_SEP",
    "Commit",
    "Conflict",
    "Diff",
    "Matches",
    "Named",
    "Opens",
    "Sure",
    "_Differed",
    "_Listing",
    "_Row",
    "_changed",
    "_differed",
    "_discarding",
    "_entries",
    "_entry",
    "_removing",
    "_rewinding",
    "_staged",
    "_standing",
    "_unstaged",
]


#: What the ids of the headings of a list are put under: a byte no path has.
_HEADING = "\x1e"

#: What separates a group from a path in the id of a row of the changes.
_SEP = "\x1f"


# -- What a sheet and a pane read alike ---------------------------------------------------------


def _entries(said: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """One directory as `env.list` answered it, its folders first."""
    # Directories first, as the host lists them -- and as it is listed here whatever it does.
    return sorted(said.get("entries") or (), key=lambda one: one.get("kind") != "dir")


def _entry(one: Mapping[str, Any]) -> tuple[str, str]:
    """One entry of a directory as a row: what it is called, and the line about it."""
    name, kind = str(one.get("name")), str(one.get("kind") or "file")
    if kind == "dir":
        return f"{name}/", ""
    if kind == "link":
        return f"{name}@", f"→ {one.get('target') or '?'}"
    return name, _sized(int(one.get("size") or 0))


def _standing(said: Mapping[str, Any]) -> str:
    """Where a repository stands, in a line: its branch, its upstream, its top directory."""
    branch = str(said.get("branch") or "")
    head = str(said.get("head") or "")[:7]
    upstream = str(said.get("upstream") or "")
    return _DOT.join(
        one
        for one in (
            branch or (t("{commit} (detached)", commit=head) if head else ""),
            f"↑{said.get('ahead') or 0} ↓{said.get('behind') or 0} {upstream}".strip()
            if upstream
            else "",
            str(said.get("root") or ""),
        )
        if one
    )


def _changed(files: Sequence[Mapping[str, Any]]) -> list[_Row]:
    """The changed files as rows, a heading over each group that has any."""
    rows: list[_Row] = []
    for group, held in grouped(files):
        rows.append(
            _Row(f"{_HEADING}{group}", f"{t(group)} ({len(held)})", heading=True)
        )
        for one in held:
            path = str(one.get("path"))
            code = (
                "U"
                if group == _CONFLICTS
                else "?"
                if group == "Untracked"
                else str(one.get("index" if group == _STAGED else "worktree"))
            )
            orig = one.get("orig")
            rows.append(
                _Row(
                    f"{group}{_SEP}{path}", path, code + (f"  ← {orig}" if orig else "")
                )
            )
    return rows


def _staged(files: Sequence[Mapping[str, Any]], path: str | None = None) -> list[str]:
    """The paths that unstage `path`, or all that is staged: a rename's old path too."""
    return sorted(
        {
            str(one[key])
            for group, held in grouped(files)
            if group == _STAGED
            for one in held
            if path in (None, str(one.get("path")))
            for key in ("path", "orig")
            if one.get(key)
        }
    )


def _unstaged(files: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every path with a change that is not staged, which staging all stages."""
    return sorted(
        {
            str(one.get("path"))
            for group, held in grouped(files)
            if group != _STAGED
            for one in held
        }
    )


class _Differed(NamedTuple):
    """One file's change, read: what it is headed, the diff, and what is said for none."""

    title: str
    diff: str
    said: str


async def _differed(desk: Desk, path: str, *, staged: bool) -> _Differed:
    """Reads one file's change off the host, as a unified diff or as why there is none."""
    said = await desk.asks("env.git.diff", path=path, staged=staged)
    title = f"{path}{_DOT}{t(_STAGED if staged else 'Changes')}"
    old, new = said.get("old"), said.get("new")
    if said.get("binary"):
        return _Differed(
            title,
            "",
            t(
                "{name} is a binary file ({before}, {after}): there is no text to compare.",
                name=posixpath.basename(path),
                before=_sized(len(_decoded(old))),
                after=_sized(len(_decoded(new))),
            ),
        )
    diff = unified(
        None if old is None else _decoded(old),
        None if new is None else _decoded(new),
        path,
    )
    return _Differed(title, diff, "" if diff else t("An empty diff."))


def _removing(name: str, *, folder: bool) -> Sure:
    """The box that asks before a file or a folder is deleted, naming it."""
    return Sure(
        t("Delete the folder {name} and everything in it?", name=name)
        if folder
        else t("Delete {name}?", name=name),
        "",
        t("Delete"),
    )


def _discarding(path: str, *, untracked: bool) -> Sure:
    """The box that asks before a file's changes are thrown away, naming it."""
    return Sure(
        t(
            "Delete the untracked file {name}? It is removed from the disk, and this "
            "cannot be undone.",
            name=path,
        )
        if untracked
        else t("Discard the changes to {name}? This cannot be undone.", name=path),
        "",
        t("Discard Changes"),
    )


def _rewinding(ref: str) -> Sure:
    """The box that asks before an environment is rewound, naming the snapshot."""
    return Sure(
        t(
            "Rewind this environment to {ref}? Its working tree is reset to that "
            "snapshot: every change made since, committed or not, is lost.",
            ref=ref,
        ),
        "",
        t("Rewind"),
    )


# -- Sheets -------------------------------------------------------------------------------------


@dataclass
class _Row:
    """One row of a list: what it answers with, what it is called, and the line about it."""

    id: str
    label: str
    about: str = ""
    muted: bool = False
    heading: bool = False


#: The most rows a list draws: one of every file of a large repository is a list to narrow.
_SHOWN = 400


class _Listing(Sheet[str]):
    """A list of rows the sheets of `/env` draw alike, with headings, read off the host."""

    #: The question across the top, and the line under it.
    asked = ""
    about = ""
    #: Whether the list is searched, which gives it the button and `/`.
    SEARCHES: ClassVar[bool] = True
    #: Whether the row the list opened on is ticked as the one in force.
    TICKS: ClassVar[bool] = True
    #: Whether the rows are read off the host once it has opened, rather than given.
    READS: ClassVar[bool] = False

    def __init__(self) -> None:
        super().__init__()
        self._rows_now: list[_Row] = []
        #: Whether the rows have been read, for a list read off the host as it opens.
        self._read_in = not self.READS
        self._current = ""
        #: What went wrong last, said under the list until something else is.
        self._said = ""

    def listed(self) -> list[_Row]:
        """The rows, as this sheet last read them."""
        return self._rows_now

    def keys(self) -> list[Key]:
        """This sheet's keys for its list, in the order they are reached for."""
        return [Key("enter", t("Open")), Key("esc", t("Back"))]

    def actions(self) -> list[Action]:
        """Searching, for a list that is searched."""
        return [self._searches()] if self.SEARCHES else []

    def _ask(self) -> None:
        self.query_one("#asked", Label).update(escape(self.asked))
        self.query_one("#about", Label).update(escape(self.about))
        self._fill()

    def shows(self, rows: list[_Row], said: str = "") -> None:
        """Puts new rows up, and what to say under them."""
        self._rows_now, self._said = rows, said
        self._read_in = True
        if self.is_mounted:
            self._ask()
            if not isinstance(self.focused, Input):
                self._settles_focus()

    def _settles_focus(self) -> None:
        """Puts the focus on the list while it is still being read, as on one that has rows.

        A list read off the host is empty for a moment as it opens, and the bar the focus
        would land on then is not where it should be once the rows arrive.
        """
        listing = self.query_one("#choices", OptionList)
        if not self._read_in and listing.display:
            self.set_focus(listing)
            return
        super()._settles_focus()

    def _fill(self) -> None:
        listing = self.query_one("#choices", OptionList)
        rows = [
            one
            for one in self.listed()
            if one.heading or self.fits(one.label, one.about)
        ]
        if self._typed:
            rows = sorted(
                (one for one in rows if not one.heading),
                key=lambda one: self.ranks(one.label, one.about),
            )
        rows = rows[:_SHOWN]
        ids = [one.id for one in rows if not one.heading]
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
            if self._current in ids
            else ids[0]
            if ids
            else ""
        )
        options: list[Option] = []
        for at, one in enumerate(rows):
            if one.heading:
                options.append(
                    Option(
                        f"[b $accent]{escape(one.label)}[/]",
                        id=f"{_HEADING}{at}",
                        disabled=True,
                    )
                )
            elif one.muted:
                options.append(
                    Option(
                        f" [$text-muted]{escape(one.label)}  {escape(one.about)}[/]",
                        id=f"={one.id}",
                    )
                )
            else:
                options.append(
                    Option(
                        self._row(
                            at,
                            one.label,
                            one.about,
                            here=one.id == landing,
                            inforce=self.TICKS
                            and bool(self._current)
                            and one.id == self._current,
                        ),
                        id=f"={one.id}",
                    )
                )
        listing.set_options(options)
        at = next(
            (
                at
                for at, one in enumerate(rows)
                if not one.heading and one.id == landing
            ),
            None,
        )
        listing.highlighted = at
        self._drawn = at
        self.query_one("#tuning", Label).update(
            f"[$error]{escape(self._said)}[/]" if self._said else self.nothing()
        )
        self._footed(*self.keys())

    def nothing(self) -> str:
        """What to say under the list while nothing went wrong, as markup."""
        return ""

    def under(self) -> str:
        """The row under the cursor, "" on a heading."""
        said = super().under()
        return "" if said.startswith(_HEADING) else said

    @on(OptionList.OptionSelected)
    def _picked(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        picked = str(event.option.id or "").removeprefix("=")
        if picked and not picked.startswith(_HEADING):
            self.chosen(picked)

    def chosen(self, row: str) -> None:
        """Takes a row picked, which answers the sheet unless a sheet says otherwise.

        Args:
          row: The row, by id.
        """
        self.dismiss(row)

    def fails(self, why: BaseException | str) -> None:
        """Says what went wrong, under the list."""
        self._said = str(why)
        if self.is_mounted:
            self._fill()

    def typing(self) -> bool:
        """Whether the keys are going to the search box, where a letter is a letter."""
        return (
            self._searching and self.focused is not None and self.focused.id == "seek"
        )


# -- Files --------------------------------------------------------------------------------------


class Named(Form[str]):
    """One thing to write: a name, a query, a message."""

    def __init__(self, title: str, label: str, about: str, value: str = "") -> None:
        """Asks for one thing.

        Args:
          title: What is asked, across the top.
          label: What the row is called.
          about: What it asks, beside it.
          value: What it says to begin with.
        """
        super().__init__()
        self._title = title
        self._label = label
        self._about = about
        self._typed_in = {"value": value}
        if value:
            self._fresh = {"value"}

    def asked(self) -> list[Question]:
        return [
            Question(
                "value",
                self._label,
                self._about,
                needed=not self._typed_in.get("value", "").strip(),
            )
        ]

    def _ask(self) -> None:
        self.query_one("#asked", Label).update(escape(self._title))
        self.query_one("#about", Label).update("")
        self._fill()

    def action_done(self) -> None:
        said = self._typed_in.get("value", "").strip()
        if not said:
            self._wrong = t("This needs an answer.")
            self._fill()
            return
        self.dismiss(said)


#: The stylesheet of a box of this module's, by its name.
_BOX = """
{name} {{ align: center middle; background: transparent; }}
{name} #sheet {{ width: 66; max-width: 100%; height: auto; padding: 1 2;
    border: round $primary; background: $background; }}
{name} #top {{ height: auto; }}
{name} #asked {{ width: 1fr; }}
{name} #about {{ padding: 0; }}
{name} #choices {{ display: none; }}
{name} #tuning {{ display: none; }}
{name} #pending {{ display: none; }}
{name} #spacer {{ display: none; }}
"""


class Sure(Popup):
    """Whether to do something that cannot be taken back."""

    CSS = _BOX.format(name="Sure")

    def __init__(self, asked: str, about: str = "", doing: str = "") -> None:
        """Asks.

        Args:
          asked: The question.
          about: What doing it does.
          doing: What the button that does it says, or "" for the page's Yes.
        """
        super().__init__()
        self.asked = escape(asked)
        self.about = escape(about)
        self._doing = doing or t("Yes")

    def rows(self) -> list[tuple[str, str, str]]:
        return [
            ("yes", self._doing, t("does what was asked")),
            ("no", t("Cancel"), t("changes nothing")),
        ]


#: What the question about a write refused as a conflict is answered with.
RELOAD, KEEP, COMPARE = "reload", "keep", "compare"


class Conflict(Popup):
    """What to do about a file that changed on disk since it was read."""

    CSS = _BOX.format(name="Conflict")

    def __init__(self, path: str) -> None:
        """Asks about one file.

        Args:
          path: The file.
        """
        super().__init__()
        self.asked = t(
            "{name} changed in the environment since you opened it.", name=escape(path)
        )
        self.about = t("Something else wrote this file on disk since you read it.")

    def rows(self) -> list[tuple[str, str, str]]:
        return [
            (
                RELOAD,
                t("Reload"),
                t("throws away your edit and reads the file again"),
            ),
            (KEEP, t("Keep mine"), t("writes your edit over what is on disk")),
            (
                COMPARE,
                t("Show the diff"),
                t("compares what is on disk with your edit"),
            ),
        ]


class Diff(ModalScreen[None], Closes[None]):
    """A diff, coloured, to read and leave."""

    DEFAULT_CSS = """
    Diff { background: $background; }
    Diff #title { height: 1; padding: 0 1; color: $accent; text-style: bold; }
    Diff #diff { height: 1fr; }
    Diff #keys { height: 1; padding: 0 1; color: $text-muted; }
    """
    BINDINGS: ClassVar = [
        Binding("escape", "dismiss", "back", show=False, priority=True),
        Binding("q", "dismiss", "back", show=False),
    ]

    def __init__(self, title: str, diff: str, said: str = "") -> None:
        """Shows one diff.

        Args:
          title: What it is of.
          diff: The unified diff.
          said: What is said in place of a diff that is empty, or "" for the page's own.
        """
        super().__init__()
        self._title = title
        self._diff = diff
        self._said = said or t("An empty diff.")

    def compose(self) -> ComposeResult:
        yield Label(escape(self._title), id="title")
        with VerticalScroll(id="diff"):
            yield Static(
                Syntax(self._diff, "diff", word_wrap=False)
                if self._diff
                else escape(self._said),
                id="body",
            )
        yield Label(f"[b $primary]esc[/] {t('Back')}", id="keys")


class Opens(_Listing):
    """Every file of an environment, narrowed by typing, to open one."""

    def __init__(self, paths: Sequence[str], *, truncated: bool = False) -> None:
        super().__init__()
        self.asked = t("Go to file")
        self.about = (
            t("{n} files, and more not shown", n=len(paths))
            if truncated
            else t("{n} files", n=len(paths))
        )
        self._rows_now = [_Row(one, one) for one in paths]

    def on_mount(self) -> None:
        # After the sheet's own, which puts the focus on the list.
        self.call_after_refresh(self.action_search)


class Matches(_Listing):
    """Every line a search found, to open a file at one."""

    def __init__(
        self,
        query: str,
        matches: Sequence[Mapping[str, Any]],
        *,
        truncated: bool = False,
    ) -> None:
        super().__init__()
        self.asked = t("Search in files")
        self.about = (
            t(
                "{n} lines with {query}, and more not shown",
                n=len(matches),
                query=repr(query),
            )
            if truncated
            else t("{n} lines with {query}", n=len(matches), query=repr(query))
        )
        self._rows_now = [
            _Row(
                f"{one.get('path')}{_SEP}{one.get('line')}",
                f"{one.get('path')}:{one.get('line')}",
                str(one.get("text") or "").strip(),
            )
            for one in matches
        ]

    def nothing(self) -> str:
        return "" if self._rows_now else f"[$text-muted]{t('No results.')}[/]"


# -- Changes ------------------------------------------------------------------------------------


class Commit(Form[tuple[str, bool]]):
    """What to commit the staged changes as, and whether as the last commit again."""

    def __init__(self) -> None:
        super().__init__()
        self._typed_in = {"message": "", "amend": "off"}

    def asked(self) -> list[Question]:
        return [
            Question(
                "message",
                t("Message"),
                t("Commit message"),
                needed=not self._typed_in.get("message", "").strip(),
            ),
            Question(
                "amend",
                t("Amend"),
                t("amend the commit checked out instead of adding a new one"),
                kind="steps",
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        return ("off", "on") if held == "amend" else ()

    def lines(self, held: str) -> bool:
        return held == "message"

    def done_about(self) -> str:
        return t("commit what is staged")

    def _ask(self) -> None:
        self.query_one("#asked", Label).update(t("Commit"))
        self.query_one("#about", Label).update("")
        self._fill()

    def action_done(self) -> None:
        said = self._typed_in.get("message", "").strip()
        amend = self._typed_in.get("amend") == "on"
        if not said:
            self._wrong = t("Write a commit message first.")
            self._fill()
            return
        self.dismiss((said, amend))
