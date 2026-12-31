"""One file of an environment, edited: in the code editor here, or in the editor you set.

The code editor that saves itself a second after an edit (:class:`Editing`), a file too large for
it, a copy edited outside and written back, and a write the host refused because the file changed
on disk since it was read.
"""

from __future__ import annotations

import asyncio
import os
import posixpath
import shlex
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static, TextArea
from textual.widgets.text_area import LanguageDoesNotExist

from hmz.tui.closing import Closes
from hmz.tui.pick.accounts import handed_over
from hmz.tui.words import t

from .model import _DOT, LARGE, _encoded, _sized, language_of, unified
from .reach import _read
from .sheets import COMPARE, KEEP, RELOAD, Conflict, Diff, Sure

if TYPE_CHECKING:
    from typing import Any, ClassVar

    from textual.app import App, ComposeResult
    from textual.timer import Timer

    from .reach import Desk

__all__ = ["Editing", "_outside", "_too_large"]


#: How long the editor waits after the last edit before it saves, in seconds.
_IDLE = 1.0

#: What a refusal of a write says, ending, where the file changed since it was read.
_CHANGED = "changed since you read it."


def _conflicted(why: BaseException) -> bool:
    """Whether a refused write was refused because the file changed since it was read."""
    return str(why).endswith(_CHANGED)


async def _outside(host: App[Any], desk: Desk, path: str) -> None:
    """Edits one file in the editor you set, on a copy, and writes it back."""
    try:
        await _edits_outside(host, desk, path)
    except Exception as why:  # noqa: BLE001 -- an editor not there, a host gone: said
        desk.reach.say(f"hmz: {why}", "red")


#: Where in the cache directory a file opened in the user's own editor is copied to, in a
#: directory of its own until the editor closes.
_EDITS = "edits"


async def _edits_outside(host: App[Any], desk: Desk, path: str) -> None:
    from hmz.sdk.frontend import directories, scratch

    say = desk.reach.say
    read = await _read(desk, path, cap=sys.maxsize)
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    kept = scratch(directories().cache / _EDITS)
    try:
        copy = kept / (posixpath.basename(path) or "file")
        copy.write_bytes(read.data)
        with handed_over(cast("App[None]", host)):
            # Waited on where it stands, as a shell is: the terminal is the editor's now.
            subprocess.call([*shlex.split(editor), str(copy)])  # noqa: ASYNC221
        after = copy.read_bytes()
    finally:
        shutil.rmtree(kept, ignore_errors=True)
    if after == read.data:
        return
    etag: str | None = read.etag
    while True:
        try:
            await desk.asks("env.write", path=path, data=_encoded(after), if_match=etag)
        except Exception as why:  # noqa: BLE001 -- a conflict is asked about, the rest said
            if not _conflicted(why):
                say(f"hmz: {why}", "red")
                return
            answer = await host.push_screen_wait(Conflict(path))
            if answer == KEEP:
                etag = None
                continue
            if answer == COMPARE:
                now = await _read(desk, path, cap=sys.maxsize)
                await host.push_screen_wait(
                    Diff(
                        t("{path} · on disk and your edit", path=path),
                        unified(now.data, after, path),
                    )
                )
                continue
            say(
                t("{path}: kept what is on disk and dropped your edit", path=path),
                "dim",
            )
            return
        say(t("Saved {path} back into {name}", path=path, name=desk.named), "dim")
        return


#: What opens a file the editor here does not, said after why it does not.
_OUTSIDE = "Press e to open it in your own editor."


def _too_large(name: str, size: int) -> str:
    """That a file is too large for the editor here, and what opens it instead."""
    said = t(
        "{name} is {size}; files over {limit} are not opened here.",
        name=name,
        size=_sized(size),
        limit=_sized(LARGE),
    )
    return f"{said} {t(_OUTSIDE)}"


class Editing(ModalScreen[str | None], Closes[str | None]):
    """One file of an environment, in a code editor that saves itself a second after an edit."""

    DEFAULT_CSS = """
    Editing { background: $background; }
    Editing #code { height: 1fr; border: none; }
    Editing #status { height: 1; padding: 0 1; background: $panel; }
    """
    BINDINGS: ClassVar = [
        Binding("ctrl+s", "save", "save", show=False, priority=True),
        Binding("escape", "close", "close", show=False, priority=True),
    ]

    def __init__(self, desk: Desk, path: str, host: App[Any], *, line: int = 0) -> None:
        """Opens one file.

        Args:
          desk: The environment.
          path: The file.
          host: The interface.
          line: The line to put the cursor on, from 1, or 0 for the top.
        """
        super().__init__()
        self._desk = desk
        self._path = path
        self._host = host
        self._line = line
        self._etag: str | None = None
        self._saved = ""
        self._loaded = False
        self._state = t("Reading…")
        #: Whether what the status line says of saving is that it is saved, which an edit
        #: takes off it.
        self._settled = False
        self._timer: Timer | None = None
        self._lock = asyncio.Lock()
        self._conflict = False
        self._leaving = False

    def _ui(self) -> App[None]:
        """The interface this editor is drawn over."""
        return cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )

    @property
    def path(self) -> str:
        """The file."""
        return self._path

    @property
    def state(self) -> str:
        """What the status line says of saving: Saving…, Saved, a conflict, an error."""
        return self._state

    def compose(self) -> ComposeResult:
        yield TextArea.code_editor("", id="code", read_only=True)
        yield Static(id="status")

    def on_mount(self) -> None:
        self._says()
        self.run_worker(self._loads(), group="load", exclusive=True)

    def _area(self) -> TextArea:
        return self.query_one("#code", TextArea)

    async def _loads(self) -> None:
        area = self._area()
        try:
            read = await _read(self._desk, self._path)
        except Exception as why:  # noqa: BLE001 -- said on the status line
            self._state = str(why)
            self._says()
            return
        named = posixpath.basename(self._path)
        if not read.whole:
            self.dismiss(_too_large(named, read.size))
            return
        try:
            if b"\0" in read.data[:8192]:
                raise UnicodeDecodeError("utf-8", b"", 0, 1, "a NUL")  # noqa: TRY301
            text = read.data.decode("utf-8")
        except UnicodeDecodeError:
            self.dismiss(
                t("{name} is not text and cannot be opened here.", name=named)
                + f" {t(_OUTSIDE)}"
            )
            return
        self._etag = read.etag
        self._saved = text
        language = language_of(self._path, sorted(area.available_languages))
        area.load_text(text)
        try:
            area.language = language
        except LanguageDoesNotExist:
            # A parser is here without its grammars, which are those of `hmz[tui]`.
            area.language = None
        area.read_only = False
        self._loaded = True
        self._state = ""
        if self._line > 0:
            area.move_cursor((self._line - 1, 0), center=True)
        area.focus()
        self._says()

    def _says(self) -> None:
        area = self._area()
        row, column = area.cursor_location
        dirty = self._loaded and area.text != self._saved
        state = self._state or (f"● {t('Unsaved')}" if dirty else "")
        self.query_one("#status", Static).update(
            f"[b]{escape(self._path)}[/]  "
            + t("Ln {line}, Col {column}", line=row + 1, column=column + 1)
            + (f"  [$text-muted]{escape(state)}[/]" if state else "")
            + f"   [$text-muted]ctrl+s {t('Save')}{_DOT}esc {t('Close')}[/]"
        )

    @on(TextArea.SelectionChanged, "#code")
    def _moved(self) -> None:
        self._says()

    @on(TextArea.Changed, "#code")
    def _edited(self) -> None:
        if not self._loaded:
            return
        if self._settled:
            self._state, self._settled = "", False
        if self._timer is not None:
            self._timer.stop()
        self._timer = (
            None
            if self._conflict
            else self.set_timer(_IDLE, lambda: self.run_worker(self.saves()))
        )
        self._says()

    def dirty(self) -> bool:
        """Whether the editor holds what is not written yet."""
        return self._loaded and self._area().text != self._saved

    async def saves(self, *, over: bool = False) -> bool:
        """Writes what the editor holds, where it holds anything new; one write at a time.

        Args:
          over: Whether to write over whatever is there, as keeping yours after a conflict.

        Returns:
          Whether what the editor holds is written now.
        """
        async with self._lock:
            text = self._area().text
            if not self.dirty() and not over:
                return True
            if self._conflict and not over:
                return False
            self._state = t("Saving…")
            self._says()
            try:
                said = await self._desk.asks(
                    "env.write",
                    path=self._path,
                    data=_encoded(text.encode("utf-8")),
                    if_match=None if over else self._etag,
                )
            except Exception as why:  # noqa: BLE001 -- a conflict is asked about
                if _conflicted(why):
                    self._conflict = True
                    self._state = t("Conflict")
                    self._says()
                    self.run_worker(self._resolves(), group="conflict", exclusive=True)
                else:
                    self._state = t("Not saved: {why}", why=why)
                    self._says()
                return False
            self._etag = str(said.get("etag") or "")
            self._saved = text
            self._conflict = False
            self._state, self._settled = t("Saved"), True
            self._says()
        if self.dirty():
            # Typed into while it was being written: what was typed is written next.
            return await self.saves()
        return True

    async def _resolves(self) -> None:
        """Asks what to do about a write refused because the file changed on disk."""
        while self._conflict:
            answer = await self._ui().push_screen_wait(Conflict(self._path))
            if answer == RELOAD:
                self._conflict = self._leaving = False
                self._loaded = False
                await self._loads()
                return
            if answer == KEEP:
                self._conflict = False
                if await self.saves(over=True) and self._leaving:
                    self.dismiss()
                return
            if answer == COMPARE:
                try:
                    disk = await _read(self._desk, self._path, cap=sys.maxsize)
                except Exception as why:  # noqa: BLE001 -- said on the status line
                    self._state = str(why)
                    self._says()
                    return
                mine = self._area().text.encode("utf-8")
                await self._ui().push_screen_wait(
                    Diff(
                        t("{path} · on disk and your edit", path=self._path),
                        unified(disk.data, mine, self._path),
                    )
                )
                continue
            self._leaving = False
            return

    async def action_save(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        if self._conflict:
            self.run_worker(self._resolves(), group="conflict", exclusive=True)
            return
        await self.saves()

    def action_close(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        self._leaving = True
        if self._conflict:
            self.run_worker(self._resolves(), group="conflict", exclusive=True)
            return
        self.run_worker(self._closes(), group="close", exclusive=True)

    async def _closes(self) -> None:
        """Saves what is held, then closes; a conflict asks first, and keeps it open.

        A write that failed for any other reason -- the host gone, the disk full -- asks
        whether to close without it, rather than holding the editor open for good.
        """
        if await self.saves():
            if self._leaving:
                self.dismiss()
            return
        if self._conflict:
            return
        sure = await self._ui().push_screen_wait(
            Sure(
                t(
                    "{name} has edits not written to the environment. Close and lose "
                    "them?",
                    name=posixpath.basename(self._path),
                ),
                self._state,
                t("Close"),
            )
        )
        if sure == "yes":
            self.dismiss()
        else:
            self._leaving = False
