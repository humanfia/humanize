"""An environment's files and changes as panes beside the log, rather than sheets over it."""

from __future__ import annotations

import asyncio
import posixpath
from typing import TYPE_CHECKING

from rich.cells import cell_len
from rich.markup import escape
from rich.syntax import Syntax
from textual import on
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from hmz.tui import humanfia
from hmz.tui._internal.words import t
from hmz.tui.shell import Zone

from .editor import Editing
from .model import _DOT, _STAGED, CHUNK, _sized
from .reach import _read
from .sheets import (
    _SEP,
    Commit,
    Matches,
    Named,
    Opens,
    _changed,
    _differed,
    _discarding,
    _entries,
    _entry,
    _removing,
    _rewinding,
    _staged,
    _standing,
    _unstaged,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any, ClassVar, Self

    from textual import events
    from textual.app import App, ComposeResult
    from textual.timer import Timer
    from textual.widget import Widget

    from .reach import Desk, Reach
    from .sheets import _Differed

__all__ = ["VIEWED", "ChangesPane", "FilesPane", "Pane"]


#: How large a file is still read in a pane, which colours all of it at once.
VIEWED = CHUNK


# -- Panes --------------------------------------------------------------------------------------

#: How long a pane waits, after being told an environment may have changed, before it reads
#: it again: a turn that writes ten files is read once, in seconds.
_SETTLE = 0.3

#: What every character that would move a terminal's cursor is drawn as in a file read here.
_PLAIN = dict.fromkeys((*range(9), 11, 12, *range(14, 32), 127), "·") | {13: None}

#: How many rows of a file are left above the line it is opened at.
_ABOVE = 3

#: What is between one key and the next on the line of a pane's keys.
_GAP = "   "

#: The folder that is open, in a tree; one that is shut is `humanfia.POINT`.
_OPEN = "▾"


def _keyed(key: str) -> str:
    """A key as it is written for a person, as the hint line writes it: `ctrl+p` is `^P`."""
    held, _, name = key.rpartition("+")
    name = name.upper() if len(name) == 1 and held else name
    return f"^{name}" if held == "ctrl" else f"{held}+{name}" if held else name


class Pane(Vertical):
    """One page of an environment as a pane beside the log: the environment's, whichever.

    The pane shows the environment its chat or epic was last turned to that has this page,
    else the first that does; with several, a first row names the one shown and `tab` turns
    to the next, for every pane of that chat or epic. It reads the environment again when
    the host says it may have changed, and says its own keys on a line at its foot.
    """

    #: Which page this is: one of :data:`hmz.tui.envs.model.PANELS`.
    PAGE: ClassVar[str] = ""
    #: What is said where environments are open and none has this page.
    NONE: ClassVar[str] = ""

    DEFAULT_CSS = """
    Pane { height: 1fr; }
    Pane > #pane-env { display: none; height: 1; padding: 0 1; color: $text-muted; }
    Pane > #pane-env.several { display: block; }
    Pane > #pane-about { height: auto; padding: 0 1; color: $text-muted; }
    Pane > #pane-list { height: 1fr; border: none; padding: 0 1; background: $surface; }
    Pane > #pane-path { height: auto; padding: 0 1; text-style: bold; }
    Pane > #pane-view { height: 1fr; padding: 0 1; }
    Pane > #pane-view:focus { background: $boost; }
    Pane > #pane-said { height: auto; padding: 0 1; color: $text-muted; }
    Pane > #pane-foot { height: auto; padding: 0 1; color: $text-muted;
        border-top: heavy $hmz-line; }
    """
    BINDINGS: ClassVar = [
        Binding("ctrl+w", "widen", "Widen", show=False),
        Binding("tab", "turn", "Next environment", show=False),
    ]

    def __init__(self, reach: Reach, host: App[Any]) -> None:
        """Makes the pane.

        Args:
          reach: The host, which says what the environments are.
          host: The interface, which the boxes and the editor open over.
        """
        super().__init__()
        self._reach = reach
        self._host = host
        self._desk: Desk | None = None
        #: What went wrong last, said over the keys until something else is.
        self._said = ""
        self._stops: Callable[[], None] = lambda: None
        self._again: Timer | None = None

    @property
    def desk(self) -> Desk | None:
        """The environment shown, or None where there is none to show."""
        return self._desk

    def compose(self) -> ComposeResult:
        """The environment shown, what the page is, what went wrong, and the keys."""
        yield Static(id="pane-env")
        yield from self.body()
        yield Static(id="pane-said")
        yield Static(id="pane-foot")

    def body(self) -> ComposeResult:
        """What this page is made of, between the environment's row and the keys."""
        yield OptionList(id="pane-list")

    def keys(self) -> list[tuple[str, str]]:
        """The keys this pane takes where the keys are now, each with what it does."""
        several = len(self._reach.desks(self.PAGE)) > 1
        return [
            *((("tab", "Next environment"),) if several else ()),
            ("ctrl+w", "Widen"),
        ]

    def nothing(self) -> str:
        """What is said while nothing went wrong, as plain text: that the page is empty."""
        return ""

    def opened(self) -> None:
        """Reads the environment now shown from the start: another one, or the first."""

    def freshens(self) -> None:
        """Reads the environment shown again, since it may have changed."""

    def aim(self) -> Widget:
        """What the keys go to when the pane is given them."""
        return self.query_one("#pane-list")

    def focus(self, scroll_visible: bool = True) -> Self:  # noqa: FBT001, FBT002
        """Gives the keys to what in the pane takes them."""
        self.aim().focus(scroll_visible)
        return self

    def on_mount(self) -> None:
        """Shows the environment, and watches for it changing."""
        self._stops = self._reach.watching(self._moved)
        self._settles()

    def on_unmount(self) -> None:
        """Stops watching."""
        self._stops()

    def on_descendant_focus(self, _: events.DescendantFocus) -> None:
        """Says the keys of whatever in the pane has them now."""
        self.draws()

    def on_descendant_blur(self, _: events.DescendantBlur) -> None:
        """Says them again once the keys have settled somewhere."""
        self.call_after_refresh(self.draws)

    def _moved(self) -> None:
        if self._again is not None:
            self._again.stop()
        self._again = self.set_timer(_SETTLE, self._settled)

    def _settled(self) -> None:
        was = self._desk.id if self._desk is not None else None
        self._settles()
        if self._desk is not None and self._desk.id == was:
            self.freshens()

    def _settles(self) -> None:
        """Turns to the environment to show, reading it from the start where it is another."""
        desks = self._reach.desks(self.PAGE)
        desk = self._reach.desk(self.PAGE)
        was = self._desk
        self._desk = desk
        row = self.query_one("#pane-env", Static)
        row.set_class(len(desks) > 1, "several")
        if desk is not None:
            at = next(at for at, one in enumerate(desks, 1) if one.id == desk.id)
            row.update(
                f"{t('Environment')} [b $primary]{escape(desk.named)}[/]"
                f"  {at}/{len(desks)}"
            )
        if (was.id if was is not None else None) != (
            desk.id if desk is not None else None
        ) or (was is None and desk is None):
            self._said = ""
            self.opened()
        self.draws()

    def draws(self) -> None:
        """Draws what is said over the keys, and the keys."""
        if not self.is_mounted:
            return
        if self._said:
            said = f"[$error]{escape(self._said)}[/]"
        elif self._desk is None:
            said = escape(
                t(self.NONE)
                if self._reach.envs()
                else t("No environment is open here yet.")
            )
        else:
            said = escape(self.nothing())
        line = self.query_one("#pane-said", Static)
        line.display = bool(said)
        line.update(said)
        # A row at a time, so that a key is never at the end of one row and what it does at
        # the start of the next.
        room = max(self.size.width - 2, 1)
        rows: list[list[str]] = [[]]
        used = 0
        for key, does in self.keys():
            shown, doing = _keyed(key), t(does)
            wide = len(shown) + 1 + len(doing)
            if rows[-1] and used + len(_GAP) + wide > room:
                rows.append([])
                used = 0
            used += wide + (len(_GAP) if rows[-1] else 0)
            rows[-1].append(f"[b $primary]{escape(shown)}[/] {escape(doing)}")
        self.query_one("#pane-foot", Static).update(
            "\n".join(_GAP.join(row) for row in rows)
        )

    def on_resize(self, _: events.Resize) -> None:
        """Lays the keys out again in however wide the pane is now."""
        self.draws()

    def fails(self, why: BaseException | str) -> None:
        """Says what went wrong, over the keys."""
        self._said = str(why)
        self.draws()

    def says(self, said: str = "") -> None:
        """Says something over the keys, or takes back what was said."""
        self._said = said
        self.draws()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Leaves `tab` to the interface where there is one environment only."""
        if action == "turn":
            return len(self._reach.desks(self.PAGE)) > 1
        return super().check_action(action, parameters)

    def action_widen(self) -> None:
        """Makes the zone the pane is in one step wider."""
        for one in self.ancestors:
            if isinstance(one, Zone):
                one.widens()
                return

    def action_turn(self) -> None:
        """Turns every pane of this chat or epic to the next environment that has this page."""
        desks = self._reach.desks(self.PAGE)
        if len(desks) < 2 or self._desk is None:  # noqa: PLR2004 -- one to turn to
            return
        ids = [one.id for one in desks]
        at = ids.index(self._desk.id) if self._desk.id in ids else -1
        self._reach.turns(ids[(at + 1) % len(ids)])
        self._settles()

    def _gone(self, desk: Desk) -> bool:
        """Whether the pane has turned from an environment since something was asked of it."""
        return self._desk is None or self._desk.id != desk.id

    def _under(self) -> str:
        """The row of the list under the cursor, by its id, or ""."""
        listing = self.query_one("#pane-list", OptionList)
        if listing.highlighted is None:
            return ""
        return str(listing.get_option_at_index(listing.highlighted).id or "")

    def _lists(self, options: Sequence[Option], landing: str = "") -> None:
        """Puts rows in the list, the cursor on `landing` or where it was, else the first."""
        listing = self.query_one("#pane-list", OptionList)
        was = landing or self._under()
        listing.set_options(options)
        at = next(
            (
                at
                for at, one in enumerate(options)
                if one.id == was and not one.disabled
            ),
            next((at for at, one in enumerate(options) if not one.disabled), None),
        )
        listing.highlighted = at

    def _shade(self) -> str:
        """The colours code is read in: the terminal's own sixteen, light or dark."""
        return "ansi_dark" if self._host.current_theme.dark else "ansi_light"


class FilesPane(Pane):
    """An environment's files as a tree beside the log, and one of them to read."""

    PAGE: ClassVar = "files"
    NONE: ClassVar = "No files in this environment"

    DEFAULT_CSS = """
    FilesPane > #pane-path { display: none; }
    FilesPane > #pane-view { display: none; }
    FilesPane.reading > #pane-list { display: none; }
    FilesPane.reading > #pane-path { display: block; }
    FilesPane.reading > #pane-view { display: block; }
    """
    BINDINGS: ClassVar = [
        Binding("e", "edit", "Edit", show=False),
        Binding("n", "new_file", "New file", show=False),
        Binding("N", "new_folder", "New folder", show=False),
        Binding("r", "rename", "Rename", show=False),
        Binding("d", "delete", "Delete", show=False),
        Binding("ctrl+p", "quick", "Go to file", show=False),
        Binding("slash", "find", "Search in files", show=False),
        Binding("backspace", "back", "Back", show=False),
    ]

    #: The keys of the tree, which do nothing while a file is being read.
    _TREE = frozenset({"new_file", "new_folder", "rename", "delete"})

    def __init__(self, reach: Reach, host: App[Any]) -> None:
        """Makes the pane.

        Args:
          reach: The host.
          host: The interface.
        """
        super().__init__(reach, host)
        self._root = ""
        #: Each directory read, by its path: its entries, folders first.
        self._kids: dict[str, list[Mapping[str, Any]]] = {}
        #: What each path listed is: `dir`, `file` or `link`.
        self._kinds: dict[str, str] = {}
        #: The folders open in the tree.
        self._unfolded: set[str] = set()
        #: The file being read, or "", and what it was when it was drawn.
        self._reading: str = ""
        self._drawn: str = ""

    @property
    def reading(self) -> str:
        """The file being read in the pane, by its path, or "" while the tree is shown."""
        return self._reading

    def body(self) -> ComposeResult:
        """The tree, and over it once a file is opened, the file."""
        yield OptionList(id="pane-list")
        yield Static(id="pane-path")
        with VerticalScroll(id="pane-view"):
            yield Static(id="pane-text")

    def keys(self) -> list[tuple[str, str]]:
        """The tree's keys, or those of the file being read."""
        if self._reading:
            return [
                ("backspace", "Back"),
                ("e", "Edit"),
                ("ctrl+p", "Go to file"),
                ("/", "Search in files"),
                *super().keys(),
            ]
        return [
            ("enter", "Open"),
            ("e", "Edit"),
            ("n", "New file"),
            ("shift+n", "New folder"),
            ("r", "Rename"),
            ("d", "Delete"),
            ("ctrl+p", "Go to file"),
            ("/", "Search in files"),
            *super().keys(),
        ]

    def nothing(self) -> str:
        """That the environment's directory is empty, once it has been read and is."""
        empty = self._root in self._kids and not self._kids[self._root]
        return t("Nothing here yet") if empty and not self._reading else ""

    def aim(self) -> Widget:
        """The file where one is being read, else the tree."""
        return self.query_one("#pane-view" if self._reading else "#pane-list")

    def opened(self) -> None:
        """Forgets the tree, and reads the top of the environment now shown."""
        self._kids, self._kinds, self._unfolded = {}, {}, set()
        self._shuts()
        self._root = self._desk.workdir if self._desk is not None else ""
        self._trees()
        if self._desk is not None:
            self.run_worker(self._reads([self._root]), group="list", exclusive=True)

    def freshens(self) -> None:
        """Reads every folder open again, and the file being read."""
        folders = [self._root, *sorted(self._unfolded)]
        self.run_worker(self._reads(folders), group="list", exclusive=True)
        if self._reading:
            self.run_worker(
                self._shows(self._reading, quiet=True), group="view", exclusive=True
            )

    async def _reads(self, folders: Sequence[str], landing: str = "") -> None:
        """Reads directories off the host, and draws the tree with what they hold."""
        desk = self._desk
        if desk is None:
            return
        read = await asyncio.gather(
            *(desk.asks("env.list", path=folder) for folder in folders),
            return_exceptions=True,
        )
        if self._gone(desk):
            return
        for folder, said in zip(folders, read, strict=True):
            if isinstance(said, BaseException):
                if folder == self._root:
                    self.fails(said)
                    return
                # A folder gone since it was opened: shut, and nothing said of it.
                self._unfolded.discard(folder)
                self._kids.pop(folder, None)
                continue
            at = folder
            if folder == self._root:
                at = self._root = str(said.get("path") or folder)
            self._kids[at] = _entries(said)
            for one in self._kids[at]:
                path = posixpath.join(at, str(one.get("name")))
                kind = str(one.get("kind") or "file")
                # A link opened as the folder it leads to is still that, read again.
                if not (kind == "link" and path in self._unfolded):
                    self._kinds[path] = kind
        self._trees(landing)
        self.draws()

    def _trees(self, landing: str = "") -> None:
        """Draws the tree: each folder open with what it holds under it, a step in."""
        options: list[Option] = []

        def lays(folder: str, depth: int) -> None:
            for one in self._kids.get(folder, ()):
                label, line = _entry(one)
                path = posixpath.join(folder, str(one.get("name")))
                pad = "  " * depth
                if self._kinds.get(path) == "dir":
                    shut = path not in self._unfolded
                    mark = humanfia.POINT if shut else _OPEN
                    options.append(
                        Option(f"{pad}[$text-muted]{mark}[/] {escape(label)}", id=path)
                    )
                    if not shut:
                        lays(path, depth + 1)
                else:
                    options.append(
                        Option(
                            f"{pad}  {escape(label)}  [$text-muted]{escape(line)}[/]",
                            id=path,
                        )
                    )

        lays(self._root, 0)
        self._lists(options, landing)

    @on(OptionList.OptionSelected, "#pane-list")
    def _picked(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        path = str(event.option.id or "")
        kind = self._kinds.get(path)
        if kind == "dir":
            self._folds(path)
        elif kind == "link":
            self.run_worker(self._follows(path), group="list", exclusive=True)
        elif path:
            self.shows(path)

    def _folds(self, path: str) -> None:
        """Opens a folder of the tree, reading it, or shuts one that is open."""
        if path in self._unfolded:
            self._unfolded.discard(path)
            self._trees()
        else:
            self._unfolded.add(path)
            self.run_worker(self._reads([path]), group="list", exclusive=True)

    async def _follows(self, path: str) -> None:
        """Opens a link: as a folder where it leads to one, as a file where it does not."""
        desk = self._desk
        if desk is None:
            return
        try:
            await desk.asks("env.list", path=path)
        except Exception:  # noqa: BLE001 -- not a directory, so a file to read
            await self._shows(path)
            return
        self._kinds[path] = "dir"
        self._unfolded.add(path)
        await self._reads([path])

    def shows(self, path: str, line: int = 0) -> None:
        """Opens one file to read in the pane, in place of the tree.

        Args:
          path: The file.
          line: The line to show, from 1, or 0 for the top.
        """
        self.run_worker(self._shows(path, line), group="view", exclusive=True)

    async def _shows(self, path: str, line: int = 0, *, quiet: bool = False) -> None:
        """Reads one file and draws it, coloured by its name; `quiet` reads one again."""
        desk = self._desk
        if desk is None:
            return
        name = posixpath.basename(path)
        try:
            read = await _read(desk, path, cap=VIEWED)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            if quiet:
                # Gone since it was opened: back to the tree, which no longer lists it.
                self._shuts()
            self.fails(why)
            return
        if self._gone(desk):
            return
        if not read.whole:
            self.fails(
                t(
                    "{name} is {size}; files over {limit} are not opened here.",
                    name=name,
                    size=_sized(read.size),
                    limit=_sized(VIEWED),
                )
            )
            return
        if quiet and path == self._reading and read.etag == self._drawn:
            return
        said = ""
        try:
            if b"\0" in read.data[:8192]:
                raise UnicodeDecodeError("utf-8", b"", 0, 1, "a NUL")  # noqa: TRY301
            text = read.data.decode("utf-8")
        except UnicodeDecodeError:
            text = read.data.decode("utf-8", "replace")
            said = t("{name} is not UTF-8 text, so it is open read-only.", name=name)
        text = text.translate(_PLAIN)
        within = self.has_focus_within
        self._reading, self._drawn = path, read.etag
        self.add_class("reading")
        shown = posixpath.relpath(path, self._root) if self._root else path
        self.query_one("#pane-path", Static).update(escape(shown))
        self.query_one("#pane-text", Static).update(
            Syntax(
                text,
                Syntax.guess_lexer(path, code=text),
                theme=self._shade(),
                line_numbers=True,
                word_wrap=True,
                highlight_lines={line} if line else None,
            )
        )
        if not quiet:
            self._said = said
            view = self.query_one("#pane-view", VerticalScroll)
            if within:
                view.focus()
            view.scroll_to(y=self._row_of(text, line, view), animate=False)
        self.draws()

    @staticmethod
    def _row_of(text: str, line: int, view: VerticalScroll) -> int:
        """The row a line of a file is drawn on, less a few, counting the rows lines wrap to."""
        if line <= 1:
            return 0
        lines = text.split("\n")
        # What is left of the pane's width for code, beside the numbers and their margin.
        room = max(view.size.width - 2 - len(str(len(lines))) - 3, 1)
        rows = sum(max(-(-cell_len(one) // room), 1) for one in lines[: line - 1])
        return max(rows - _ABOVE, 0)

    def _shuts(self) -> None:
        """Puts the tree back in place of the file being read."""
        within = self.is_mounted and self.has_focus_within
        self._reading = self._drawn = ""
        self.remove_class("reading")
        if within:
            self.query_one("#pane-list").focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Leaves the tree's keys alone while a file is read, and `backspace` while not."""
        if action in self._TREE:
            return not self._reading
        if action == "back":
            return bool(self._reading)
        return super().check_action(action, parameters)

    def action_back(self) -> None:
        """Back from the file to the tree."""
        self._shuts()
        self.says()

    def _picked_file(self) -> str:
        """The file `e` means: the one being read, else the one under the cursor."""
        if self._reading:
            return self._reading
        path = self._under()
        return path if path and self._kinds.get(path) != "dir" else ""

    def action_edit(self) -> None:
        """Opens the file in the editor, which saves itself, over the screen."""
        if (path := self._picked_file()) and self._desk is not None:
            self._edits(path)

    def _edits(self, path: str, line: int = 0) -> None:
        if self._desk is None:
            return

        def closed(why: str | None) -> None:
            if why:
                self.fails(why)
            self.freshens()

        self._host.push_screen(Editing(self._desk, path, self._host, line=line), closed)

    def _folder(self) -> str:
        """Where a new file goes: the open folder under the cursor, else beside the row."""
        path = self._under()
        if not path:
            return self._root
        if self._kinds.get(path) == "dir" and path in self._unfolded:
            return path
        return posixpath.dirname(path)

    def action_new_file(self) -> None:
        """Asks for a name, makes an empty file of it, and opens it in the editor."""
        self.run_worker(self._makes(folder=False), group="do")

    def action_new_folder(self) -> None:
        """Asks for a name, and makes a folder of it."""
        self.run_worker(self._makes(folder=True), group="do")

    def action_rename(self) -> None:
        """Asks what the row under the cursor is called now."""
        if path := self._under():
            self.run_worker(self._renames(path), group="do")

    def action_delete(self) -> None:
        """Deletes the row under the cursor, once a box has asked."""
        if path := self._under():
            self.run_worker(self._removes(path), group="do")

    def action_quick(self) -> None:
        """Opens a file by its name, narrowed by typing."""
        self.run_worker(self._quick(), group="do")

    def action_find(self) -> None:
        """Searches the environment's files for a text, and opens a file at a line found."""
        self.run_worker(self._finds(), group="do")

    async def _makes(self, *, folder: bool) -> None:
        desk, within = self._desk, self._folder()
        if desk is None:
            return
        named = await self._host.push_screen_wait(
            Named(
                t("New folder") if folder else t("New file"),
                t("Folder name") if folder else t("File name"),
                within,
            )
        )
        if not named:
            return
        path = posixpath.join(within, named)
        try:
            if folder:
                await desk.asks("env.mkdir", path=path)
            else:
                await desk.asks("env.write", path=path, data="", if_match="")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        self._said = ""
        await self._reads([within], landing=posixpath.join(within, named.split("/")[0]))
        if not folder:
            self._edits(path)

    async def _renames(self, path: str) -> None:
        desk, was = self._desk, posixpath.basename(path)
        if desk is None:
            return
        named = await self._host.push_screen_wait(
            Named(t("New name for {name}", name=was), t("New name"), "", was)
        )
        if not named or named == was:
            return
        to = posixpath.join(posixpath.dirname(path), named)
        try:
            await desk.asks("env.rename", path=path, to=to)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        self._said = ""
        if path in self._unfolded:
            self._unfolded.discard(path)
        await self._reads([posixpath.dirname(path)], landing=to)

    async def _removes(self, path: str) -> None:
        desk = self._desk
        if desk is None:
            return
        folder = self._kinds.get(path) == "dir"
        sure = await self._host.push_screen_wait(
            _removing(posixpath.basename(path), folder=folder)
        )
        if sure != "yes":
            return
        try:
            await desk.asks("env.remove", path=path)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        self._said = ""
        self._unfolded = {
            one
            for one in self._unfolded
            if one != path and not one.startswith(f"{path}/")
        }
        await self._reads([posixpath.dirname(path)])

    def _whole(self, path: str) -> str:
        """A path the host named, from the top: one given from where the environment works."""
        return path if path.startswith("/") else posixpath.join(self._root, path)

    async def _quick(self) -> None:
        desk = self._desk
        if desk is None:
            return
        try:
            found = await desk.asks("env.find")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        picked = await self._host.push_screen_wait(
            Opens(
                [str(one) for one in found.get("paths") or ()],
                truncated=bool(found.get("truncated")),
            )
        )
        if picked:
            await self._shows(self._whole(picked))

    async def _finds(self) -> None:
        desk = self._desk
        if desk is None:
            return
        query = await self._host.push_screen_wait(
            Named(t("Search in files"), t("Search"), desk.named)
        )
        if not query:
            return
        try:
            found = await desk.asks("env.search", query=query)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        picked = await self._host.push_screen_wait(
            Matches(
                query,
                list(found.get("matches") or ()),
                truncated=bool(found.get("truncated")),
            )
        )
        if picked:
            path, _, line = picked.rpartition(_SEP)
            await self._shows(self._whole(path), int(line or 0))


class ChangesPane(Pane):
    """An environment's git changes beside the log: the list, and the change of one file."""

    PAGE: ClassVar = "changes"
    NONE: ClassVar = "No changes in this environment"

    DEFAULT_CSS = """
    ChangesPane > #pane-list { height: auto; max-height: 40%; }
    ChangesPane > #pane-path { border-top: heavy $hmz-line; color: $text-muted; }
    ChangesPane.listing > #pane-list { height: 1fr; max-height: 100%; }
    ChangesPane.listing > #pane-path { display: none; }
    ChangesPane.listing > #pane-view { display: none; }
    """
    BINDINGS: ClassVar = [
        Binding("s", "stage", "Stage Changes", show=False),
        Binding("u", "unstage", "Unstage Changes", show=False),
        Binding("x", "discard", "Discard Changes", show=False),
        Binding("S", "stage_all", "Stage All Changes", show=False),
        Binding("U", "unstage_all", "Unstage All Changes", show=False),
        Binding("c", "commit", "Commit", show=False),
        Binding("l", "log", "Commits", show=False),
        Binding("p", "snapshots", "Snapshots", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("backspace", "back", "Back", show=False),
    ]

    #: The keys of the list of changes, which do nothing on the commits or the snapshots.
    _STATUS = frozenset(
        {
            "stage",
            "unstage",
            "discard",
            "stage_all",
            "unstage_all",
            "commit",
            "log",
            "snapshots",
        }
    )

    def __init__(self, reach: Reach, host: App[Any]) -> None:
        """Makes the pane.

        Args:
          reach: The host.
          host: The interface.
        """
        super().__init__(reach, host)
        #: What the list is of: `status`, `log` or `snapshots`.
        self._mode = "status"
        self._files: list[Mapping[str, Any]] = []
        #: Whether the list has been read, and so may be said to be empty.
        self._read_in = False
        #: The row whose change is drawn under the list, and that row with what was drawn.
        self._diffed = ""
        self._shown: tuple[str, _Differed] | None = None

    @property
    def mode(self) -> str:
        """What the list is of now: `status`, `log` or `snapshots`."""
        return self._mode

    def body(self) -> ComposeResult:
        """Where the repository stands, the list, and under it the change of one file."""
        yield Static(id="pane-about")
        yield OptionList(id="pane-list")
        yield Static(id="pane-path")
        with VerticalScroll(id="pane-view"):
            yield Static(id="pane-text")

    def keys(self) -> list[tuple[str, str]]:
        """The keys of the list of changes, of the diff, of the commits, or of the snapshots."""
        if self._mode == "log":
            return [("backspace", "Back"), ("r", "Refresh"), *super().keys()]
        if self._mode == "snapshots":
            return [
                ("enter", "Rewind"),
                ("backspace", "Back"),
                ("r", "Refresh"),
                *super().keys(),
            ]
        if self.query_one("#pane-view").has_focus:
            return [("backspace", "Close the diff"), *super().keys()]
        return [
            ("enter", "Show the diff"),
            ("s", "Stage Changes"),
            ("u", "Unstage Changes"),
            ("x", "Discard Changes"),
            ("shift+s", "Stage All Changes"),
            ("shift+u", "Unstage All Changes"),
            ("c", "Commit"),
            ("l", "Commits"),
            ("p", "Snapshots"),
            ("r", "Refresh"),
            *super().keys(),
        ]

    def nothing(self) -> str:
        """That there is nothing to list, once the list has been read and is empty."""
        listing = self.query_one("#pane-list", OptionList)
        if not self._read_in or listing.option_count:
            return ""
        return t(
            {"log": "No commits yet.", "snapshots": "No snapshots yet."}.get(
                self._mode, "No changes"
            )
        )

    def opened(self) -> None:
        """Reads the changes of the environment now shown."""
        self._files, self._read_in = [], False
        self._turns_to("status")

    def freshens(self) -> None:
        """Reads what is listed again."""
        self.action_refresh()

    def _turns_to(self, mode: str) -> None:
        """Lists the changes, the commits or the snapshots, read from the host."""
        self._mode = mode
        self._read_in = False
        self.set_class(mode != "status", "listing")
        self._lists([])
        self._diffs_none()
        self.query_one("#pane-about", Static).update("")
        if self.has_focus_within:
            self.query_one("#pane-list").focus()
        self.action_refresh()

    def action_refresh(self) -> None:
        """Reads what is listed off the host again."""
        if self._desk is None:
            return
        reads = {"log": self._logs, "snapshots": self._snaps}.get(
            self._mode, self._reads
        )
        self.run_worker(reads(), group="status", exclusive=True)

    async def _reads(self) -> None:
        desk = self._desk
        if desk is None:
            return
        try:
            said = await desk.asks("env.git.status")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        if self._gone(desk) or self._mode != "status":
            return
        self._files = list(said.get("files") or ())
        self.query_one("#pane-about", Static).update(escape(_standing(said)))
        options = [
            Option(f"[b $text-muted]{escape(one.label)}[/]", id=one.id, disabled=True)
            if one.heading
            else Option(
                f" {escape(one.label)}  [$text-muted]{escape(one.about)}[/]", id=one.id
            )
            for one in _changed(self._files)
        ]
        self._read_in = True
        # A change staged or unstaged is in another group now: the cursor goes with it.
        was = self._under().partition(_SEP)[2]
        moved = next(
            (
                str(one.id)
                for one in options
                if was and not one.disabled and str(one.id).endswith(f"{_SEP}{was}")
            ),
            "",
        )
        self._lists(
            options, "" if self._under() in {one.id for one in options} else moved
        )
        if not self._under():
            self._diffs_none()
        self.draws()

    async def _logs(self) -> None:
        desk = self._desk
        if desk is None:
            return
        try:
            said = await desk.asks("env.git.log")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        if self._gone(desk) or self._mode != "log":
            return
        self.query_one("#pane-about", Static).update(t("Commits"))
        self._read_in = True
        self._lists(
            [
                Option(
                    f"[$primary]{escape(str(one.get('hash'))[:7])}[/] "
                    f"{escape(str(one.get('subject') or ''))}  [$text-muted]"
                    f"{escape(str(one.get('author') or ''))}{_DOT}"
                    f"{escape(str(one.get('date') or '')[:10])}[/]",
                    id=str(one.get("hash")),
                )
                for one in said.get("commits") or ()
            ]
        )
        self.draws()

    async def _snaps(self) -> None:
        desk = self._desk
        if desk is None:
            return
        try:
            said = await desk.asks("env.git.snapshots")
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        if self._gone(desk) or self._mode != "snapshots":
            return
        self.query_one("#pane-about", Static).update(t("Snapshots"))
        self._read_in = True
        self._lists(
            [
                Option(escape(str(one)), id=str(one))
                for one in said.get("snapshots") or ()
            ]
        )
        self.draws()

    def _row(self) -> tuple[str, str]:
        """The change under the cursor: its group and its path, or two of ""."""
        if self._mode != "status":
            return "", ""
        group, _, path = self._under().partition(_SEP)
        return group, path

    @on(OptionList.OptionHighlighted, "#pane-list")
    def _moved_to(self, event: OptionList.OptionHighlighted) -> None:
        event.stop()
        group, path = self._row()
        if not path:
            return
        self._diffed = self._under()
        self.run_worker(
            self._diffs(path, staged=group == _STAGED), group="diff", exclusive=True
        )

    def _diffs_none(self) -> None:
        """Says to pick a file, where the change of none is drawn."""
        self._diffed, self._shown = "", None
        self.query_one("#pane-path", Static).update("")
        self.query_one("#pane-text", Static).update(
            f"[$text-muted]{escape(t('Pick a file in the list to see its diff.'))}[/]"
        )

    async def _diffs(self, path: str, *, staged: bool) -> None:
        desk, row = self._desk, self._diffed
        if desk is None:
            return
        try:
            read = await _differed(desk, path, staged=staged)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        if self._gone(desk) or row != self._diffed or self._shown == (row, read):
            return
        another = self._shown is None or self._shown[0] != row
        self._shown = row, read
        self.query_one("#pane-path", Static).update(escape(read.title))
        self.query_one("#pane-text", Static).update(
            Syntax(
                read.diff,
                "diff",
                theme=self._shade(),
                word_wrap=True,
            )
            if read.diff
            else f"[$text-muted]{escape(read.said)}[/]"
        )
        if another:
            self.query_one("#pane-view", VerticalScroll).scroll_home(animate=False)

    @on(OptionList.OptionSelected, "#pane-list")
    def _picked(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if self._mode == "snapshots":
            self.run_worker(self._rewinds(str(event.option.id or "")), group="do")
        elif self._mode == "status" and self._row()[1]:
            self.query_one("#pane-view").focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Leaves the keys of the changes alone on the commits and on the snapshots."""
        if action in self._STATUS:
            return self._mode == "status"
        if action == "back":
            return self._mode != "status" or self.query_one("#pane-view").has_focus
        return super().check_action(action, parameters)

    def action_back(self) -> None:
        """Back from the diff to the list, or from the commits or snapshots to the changes."""
        if self._mode == "status":
            self.query_one("#pane-list").focus()
        else:
            self.says()
            self._turns_to("status")

    def action_log(self) -> None:
        """Lists the commits, newest first."""
        self.says()
        self._turns_to("log")

    def action_snapshots(self) -> None:
        """Lists the snapshots the environment can be rewound to."""
        self.says()
        self._turns_to("snapshots")

    async def _does(self, method: str, /, **params: Any) -> None:
        desk = self._desk
        if desk is None:
            return
        try:
            await desk.asks(method, **params)
        except Exception as why:  # noqa: BLE001 -- said over the keys
            self.fails(why)
            return
        self._said = ""
        await self._reads()

    def action_stage(self) -> None:
        """Stages the change under the cursor."""
        group, path = self._row()
        if path and group != _STAGED:
            self.run_worker(self._does("env.git.stage", paths=[path]), group="do")

    def action_unstage(self) -> None:
        """Unstages the change under the cursor."""
        group, path = self._row()
        if path and group == _STAGED:
            self.run_worker(
                self._does("env.git.unstage", paths=_staged(self._files, path)),
                group="do",
            )

    def action_stage_all(self) -> None:
        """Stages every change."""
        if paths := _unstaged(self._files):
            self.run_worker(self._does("env.git.stage", paths=paths), group="do")

    def action_unstage_all(self) -> None:
        """Unstages everything staged."""
        if paths := _staged(self._files):
            self.run_worker(self._does("env.git.unstage", paths=paths), group="do")

    def action_discard(self) -> None:
        """Throws the change under the cursor away, once a box has asked."""
        group, path = self._row()
        if path and group != _STAGED:
            self.run_worker(
                self._discards(path, untracked=group == "Untracked"), group="do"
            )

    async def _discards(self, path: str, *, untracked: bool) -> None:
        sure = await self._host.push_screen_wait(_discarding(path, untracked=untracked))
        if sure == "yes":
            await self._does("env.git.discard", paths=[path])

    def action_commit(self) -> None:
        """Asks for a message, and commits what is staged, or amends the last commit."""
        self.run_worker(self._commits(), group="do")

    async def _commits(self) -> None:
        said = await self._host.push_screen_wait(Commit())
        if said is None:
            return
        message, amend = said
        await self._does("env.git.commit", message=message, amend=amend)

    async def _rewinds(self, ref: str) -> None:
        desk = self._desk
        if desk is None or not ref:
            return
        sure = await self._host.push_screen_wait(_rewinding(ref))
        if sure != "yes":
            return
        try:
            await desk.asks("env.git.rewind", ref=ref)
        except Exception as why:  # noqa: BLE001 -- the guard's refusal, said
            self.fails(why)
            return
        self.says()
        self._turns_to("status")
