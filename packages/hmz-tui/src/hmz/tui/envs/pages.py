"""`/env` and its pages: the environments, and each one's files, changes, snapshots and terminals.

One module because the pages and the way between them are one cycle: the files, the changes and
the snapshots (each a :class:`_Page`) step to an environment's next and last panel with `tab` and
`shift+tab` through :func:`opens_page`, which makes each of them -- or, for the shell, hands this
terminal to a new shell or to one left running (:class:`Terminals`).
"""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, cast

from textual.binding import Binding
from textual.widgets import OptionList

from hmz.tui._internal.words import t
from hmz.tui.pick.sheet import Action, Key

from .bridge import _shell
from .editor import Editing, _outside, _too_large
from .model import _DOT, _STAGED, LARGE, PANELS, default_panel, panels_of, tree
from .reach import Desk
from .sheets import (
    _SEP,
    Commit,
    Diff,
    Matches,
    Named,
    Opens,
    _changed,
    _differed,
    _discarding,
    _entries,
    _entry,
    _Listing,
    _removing,
    _rewinding,
    _Row,
    _staged,
    _standing,
    _unstaged,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any, ClassVar

    from textual.app import App

    from .reach import Reach

__all__ = [
    "Changes",
    "Envs",
    "Files",
    "Snapshots",
    "Terminals",
    "about",
    "opens_env",
    "opens_page",
]


class Envs(_Listing):
    """The environments of the epic or chat in front of you, by role: each one's panels."""

    def __init__(self, reach: Reach, host: App[Any]) -> None:
        """Lists the environments.

        Args:
          reach: The host, which says what they are.
          host: The interface, which a shell hands its terminal over from.
        """
        super().__init__()
        self._reach = reach
        self._host = host
        self._stops: Callable[[], None] = lambda: None
        self.asked = t("Environments")
        self.about = t("Every environment that this chat or epic uses.")
        self._rows_now = self._rows()

    def _rows(self) -> list[_Row]:
        rows: list[_Row] = []
        for depth, one in tree(self._reach.envs()):
            chain = str(one.get("chain") or one.get("role") or one.get("id"))
            label = ("  " * (depth - 1) + "└ " if depth else "") + chain
            closed = not one.get("open", True)
            rows.append(_Row(str(one.get("id")), label, about(one), muted=closed))
        return rows

    def crumb(self) -> str:
        return t("Environments")

    def on_mount(self) -> None:
        self._stops = self._reach.watching(lambda: self.shows(self._rows(), self._said))

    def on_unmount(self) -> None:
        self._stops()

    def nothing(self) -> str:
        return (
            ""
            if self._rows_now
            else f"[$text-muted]{t('No environment is open here yet.')}[/]"
        )

    def chosen(self, row: str) -> None:
        env = next((one for one in self._reach.envs() if one.get("id") == row), None)
        if env is not None:
            desk = Desk(env, self._reach)
            opens_page(self._host, desk, default_panel(env))


def about(env: Mapping[str, Any]) -> str:
    """What one environment is, in a line: driver, provider, workdir, facts, and closed."""
    facts = cast("dict[str, Any]", env.get("facts") or {})
    sized = [
        t(what, n=facts[key], size=facts[key])
        for key, what in (
            ("cpu", "{n} CPUs"),
            ("memory", "{size} memory"),
            ("gpu_count", "{n} GPUs"),
        )
        if facts.get(key)
    ]
    return _DOT.join(
        str(one)
        for one in (
            env.get("driver"),
            env.get("provider"),
            env.get("workdir"),
            *sized,
            *(() if env.get("open", True) else (t("closed"),)),
        )
        if one
    )


def opens_page(host: App[Any], desk: Desk, page: str) -> None:
    """Opens one page of an environment: a sheet, or the shell, which takes the terminal.

    Args:
      host: The interface.
      desk: The environment.
      page: `files`, `changes`, `shell` or `snapshots`.
    """
    if page == "shell":
        host.run_worker(_shells(host, desk), group="shell", exclusive=True)
    elif page == "changes":
        host.push_screen(Changes(desk, host))
    elif page == "snapshots":
        host.push_screen(Snapshots(desk, host))
    else:
        host.push_screen(Files(desk, host))


async def _shells(host: App[Any], desk: Desk) -> None:
    """Comes back to a terminal this interface left running in an environment, or opens one."""
    try:
        listed = await desk.asks("env.term.list")
    except Exception as why:  # noqa: BLE001 -- said
        desk.reach.say(f"hmz: {why}", "red")
        return
    alive = [
        one
        for one in listed.get("terms") or ()
        if one.get("alive", True) and one.get("env", desk.id) == desk.id
    ]
    term = ""
    if alive:
        picked = await host.push_screen_wait(Terminals(alive))
        if picked is None:
            return
        term = "" if picked == _NEW else picked
    await _shell(host, desk, term)


class _Page(_Listing):
    """One page of an environment: `tab` and `shift+tab` step to the next and the last."""

    #: Which page this is.
    PAGE: ClassVar[str] = ""
    READS: ClassVar = True
    BINDINGS: ClassVar = [
        Binding("tab", "page(1)", "next page", show=False, priority=True),
        Binding("shift+tab", "page(-1)", "last page", show=False, priority=True),
    ]

    def __init__(self, desk: Desk, host: App[Any]) -> None:
        super().__init__()
        self._desk = desk
        self._host = host

    def crumb(self) -> str:
        title = next(title for name, title, _ in PANELS if name == self.PAGE)
        return f"{self._desk.named} · {t(title)}"

    def page_keys(self) -> list[Key]:
        """`tab`, where there is another page to step to."""
        return (
            [Key("tab", t("Next page"))] if len(panels_of(self._desk.env)) > 1 else []
        )

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "page":
            return not self.typing() and not self._editing
        return super().check_action(action, parameters)

    def action_page(self, by: int) -> None:
        pages = panels_of(self._desk.env)
        if self.PAGE not in pages or len(pages) < 2:  # noqa: PLR2004 -- one to step to
            return
        going = pages[(pages.index(self.PAGE) + by) % len(pages)]
        self.dismiss(None)
        opens_page(self._host, self._desk, going)


#: What the row that opens a new terminal answers with: a byte no terminal's id has.
_NEW = "\x1dnew"


class Terminals(_Listing):
    """The terminals left running in an environment, and a new one."""

    SEARCHES: ClassVar = False

    def __init__(self, alive: Sequence[Mapping[str, Any]]) -> None:
        super().__init__()
        self.asked = t("Terminals")
        self.about = t(
            "Come back to a terminal left running in this environment, or open a new "
            "one."
        )
        self._rows_now = [
            _Row(
                _NEW,
                t("New terminal"),
                t("a new login shell of its own in this environment"),
            ),
            *(
                _Row(
                    str(one.get("term")),
                    str(one.get("title") or one.get("term")),
                    f"{one.get('cols')}×{one.get('rows')}",
                )
                for one in alive
            ),
        ]


class Files(_Page):
    """One directory of an environment, its folders first: open, make, rename, remove."""

    PAGE: ClassVar = "files"
    TICKS: ClassVar = False
    BINDINGS: ClassVar = [
        Binding("n", "new_file", "new file", show=False),
        Binding("N", "new_folder", "new folder", show=False),
        Binding("r", "rename", "rename", show=False),
        Binding("d", "delete", "delete", show=False),
        Binding("e", "outside", "editor", show=False),
        Binding("ctrl+p", "quick", "open", show=False),
        Binding("question_mark", "find", "search", show=False),
        Binding("ctrl+shift+f", "find", "search", show=False),
    ]

    #: Its own keys, which are letters, and so typing while the search box is open.
    _OWN = frozenset(
        {"new_file", "new_folder", "rename", "delete", "outside", "quick", "find"}
    )

    def __init__(self, desk: Desk, host: App[Any], path: str = "") -> None:
        """Opens on one directory.

        Args:
          desk: The environment.
          host: The interface, which an editor of your own hands its terminal over from.
          path: The directory, or "" for where the environment works.
        """
        super().__init__(desk, host)
        self._path = path or desk.workdir
        self.asked = f"{desk.named}: {self._path}"
        self.about = ""
        self._entries: dict[str, Mapping[str, Any]] = {}

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in self._OWN:
            return not self.typing() and not self._editing
        return super().check_action(action, parameters)

    def keys(self) -> list[Key]:
        return [
            Key("enter", t("Open")),
            Key("backspace", t("Up")),
            Key("n", t("New file")),
            Key("N", t("New folder")),
            Key("r", t("Rename")),
            Key("d", t("Delete")),
            Key("e", t("External editor")),
            Key("ctrl+p", t("Go to file")),
            Key("?", t("Search in files")),
            *self.page_keys(),
            Key("esc", t("Back")),
        ]

    def on_mount(self) -> None:
        self.lists(self._path)

    def on_screen_resume(self) -> None:
        if self._entries:
            self.lists(self._path, keep=True)

    def lists(self, path: str, *, keep: bool = False, landing: str = "") -> None:
        """Reads one directory, and lists it.

        Args:
          path: The directory.
          keep: Whether the cursor stays where it was, as it does when the same one is read
            again.
          landing: The name to put the cursor on, or "".
        """
        self.run_worker(self._lists(path, keep, landing), group="list", exclusive=True)

    async def _lists(self, path: str, keep: bool, landing: str) -> None:  # noqa: FBT001
        try:
            said = await self._desk.asks("env.list", path=path)
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        was = self._path
        self._path = str(said.get("path") or path)
        entries = _entries(said)
        self._entries = {str(one.get("name")): one for one in entries}
        rows: list[_Row] = []
        for one in entries:
            label, line = _entry(one)
            rows.append(_Row(str(one.get("name")), label, line or t("Folder").lower()))
        self.asked = f"{self._desk.named}: {self._path}"
        if not keep or was != self._path:
            self._current = landing or posixpath.basename(was.rstrip("/"))
            if self.is_mounted:
                self.query_one("#choices", OptionList).clear_options()
        if self._searching:
            self._clears_search()
        # The same directory read again keeps what was said under it: why a file did not open.
        self.shows(rows, self._said if keep else "")
        self._current = ""

    def nothing(self) -> str:
        return "" if self._rows_now else f"[$text-muted]{t('Nothing here yet')}[/]"

    def _at(self, name: str) -> str:
        return posixpath.join(self._path, name)

    def _edits(self, path: str, line: int = 0) -> None:
        """Opens one file in the editor; one it will not open is said under the list."""
        entry = self._entries.get(posixpath.basename(path), {})
        if (
            posixpath.dirname(path) == self._path
            and int(entry.get("size") or 0) > LARGE
        ):
            self.fails(
                _too_large(posixpath.basename(path), int(entry.get("size") or 0))
            )
            return
        self._interface().push_screen(
            Editing(self._desk, path, self._host, line=line),
            lambda why: self.fails(why) if why else None,
        )

    def chosen(self, row: str) -> None:
        kind = self._entries.get(row, {}).get("kind")
        if kind == "dir":
            self.lists(self._at(row))
        elif kind == "link":
            self.run_worker(self._follows(row), group="list", exclusive=True)
        else:
            self._edits(self._at(row))

    async def _follows(self, row: str) -> None:
        """Opens a link: listed where it leads to a directory, edited where to a file."""
        try:
            await self._desk.asks("env.list", path=self._at(row))
        except Exception:  # noqa: BLE001 -- not a directory, so a file to edit
            self._edits(self._at(row))
            return
        self.lists(self._at(row))

    def action_up(self) -> None:
        if self._path in ("/", ""):
            self.leaving()
            return
        self.lists(posixpath.dirname(self._path.rstrip("/")) or "/")

    def action_new_file(self) -> None:
        self.run_worker(self._makes(folder=False), group="do")

    def action_new_folder(self) -> None:
        self.run_worker(self._makes(folder=True), group="do")

    def action_rename(self) -> None:
        if row := self.under():
            self.run_worker(self._renames(row), group="do")

    def action_delete(self) -> None:
        if row := self.under():
            self.run_worker(self._removes(row), group="do")

    def action_outside(self) -> None:
        row = self.under()
        if row and self._entries.get(row, {}).get("kind") != "dir":
            self.run_worker(_outside(self._host, self._desk, self._at(row)), group="do")

    def action_quick(self) -> None:
        self.run_worker(self._quick(), group="do")

    def action_find(self) -> None:
        self.run_worker(self._finds(), group="do")

    async def _makes(self, *, folder: bool) -> None:
        named = await self._interface().push_screen_wait(
            Named(
                t("New folder") if folder else t("New file"),
                t("Folder name") if folder else t("File name"),
                self._path,
            )
        )
        if not named:
            return
        path = self._at(named)
        try:
            if folder:
                await self._desk.asks("env.mkdir", path=path)
            else:
                await self._desk.asks("env.write", path=path, data="", if_match="")
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        self.lists(self._path, landing=named.split("/")[0])
        if not folder:
            self._edits(path)

    async def _renames(self, row: str) -> None:
        named = await self._interface().push_screen_wait(
            Named(t("New name for {name}", name=row), t("New name"), "", row)
        )
        if not named or named == row:
            return
        try:
            await self._desk.asks("env.rename", path=self._at(row), to=self._at(named))
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        self.lists(self._path, landing=named)

    async def _removes(self, row: str) -> None:
        folder = self._entries.get(row, {}).get("kind") == "dir"
        sure = await self._interface().push_screen_wait(_removing(row, folder=folder))
        if sure != "yes":
            return
        try:
            await self._desk.asks("env.remove", path=self._at(row))
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        self._said = ""
        self.lists(self._path, keep=True)

    async def _quick(self) -> None:
        try:
            found = await self._desk.asks("env.find")
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        picked = await self._interface().push_screen_wait(
            Opens(
                [str(one) for one in found.get("paths") or ()],
                truncated=bool(found.get("truncated")),
            )
        )
        if picked:
            path = (
                picked
                if picked.startswith("/")
                else posixpath.join(self._desk.workdir, picked)
            )
            self._edits(path)

    async def _finds(self) -> None:
        query = await self._interface().push_screen_wait(
            Named(t("Search in files"), t("Search"), self._desk.named)
        )
        if not query:
            return
        try:
            found = await self._desk.asks("env.search", query=query)
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        matches = list(found.get("matches") or ())
        picked = await self._interface().push_screen_wait(
            Matches(query, matches, truncated=bool(found.get("truncated")))
        )
        if not picked:
            return
        path, _, line = picked.rpartition(_SEP)
        path = (
            path if path.startswith("/") else posixpath.join(self._desk.workdir, path)
        )
        self._edits(path, int(line or 0))


class Changes(_Page):
    """An environment's git changes, as a source-control view groups them."""

    PAGE: ClassVar = "changes"
    BINDINGS: ClassVar = [
        Binding("s", "stage", "stage", show=False),
        Binding("u", "unstage", "unstage", show=False),
        Binding("x", "discard", "discard", show=False),
        Binding("c", "commit", "commit", show=False),
        Binding("r", "refresh", "refresh", show=False),
    ]
    _OWN = frozenset({"stage", "unstage", "discard", "commit", "refresh"})

    def __init__(self, desk: Desk, host: App[Any]) -> None:
        """Opens on one environment's changes.

        Args:
          desk: The environment.
          host: The interface.
        """
        super().__init__(desk, host)
        self.asked = f"{desk.named}: {t('Changes')}"
        self._stops: Callable[[], None] = lambda: None
        self._files: list[Mapping[str, Any]] = []

    def crumb(self) -> str:
        return t("Changes")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in self._OWN:
            return not self.typing() and not self._editing
        return super().check_action(action, parameters)

    def keys(self) -> list[Key]:
        return [
            Key("enter", t("Show the diff")),
            Key("s", t("Stage Changes")),
            Key("u", t("Unstage Changes")),
            Key("x", t("Discard Changes")),
            Key("c", t("Commit")),
            Key("r", t("Refresh")),
            *self.page_keys(),
            Key("esc", t("Back")),
        ]

    def actions(self) -> list[Action]:
        return [
            Action(
                "stage-all",
                t("Stage All Changes"),
                t("stage every change"),
                self._stages_all,
            ),
            Action(
                "unstage-all",
                t("Unstage All Changes"),
                t("unstage everything staged"),
                self._unstages_all,
            ),
            Action(
                "commit",
                t("Commit"),
                t("commit what is staged"),
                self.action_commit,
            ),
            *super().actions(),
        ]

    def on_mount(self) -> None:
        self.action_refresh()
        self._stops = self._desk.reach.watching(self.action_refresh)

    def on_unmount(self) -> None:
        self._stops()

    def action_refresh(self) -> None:
        self.run_worker(self._reads(), group="status", exclusive=True)

    async def _reads(self) -> None:
        try:
            said = await self._desk.asks("env.git.status")
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        self._files = list(said.get("files") or ())
        self.about = _standing(said)
        self.shows(_changed(self._files))

    def nothing(self) -> str:
        return "" if self._rows_now else f"[$text-muted]{t('No changes')}[/]"

    def _under(self) -> tuple[str, str]:
        group, _, path = self.under().partition(_SEP)
        return group, path

    def chosen(self, row: str) -> None:
        group, _, path = row.partition(_SEP)
        if path:
            self.run_worker(self._diffs(path, staged=group == _STAGED), group="do")

    async def _diffs(self, path: str, *, staged: bool) -> None:
        try:
            read = await _differed(self._desk, path, staged=staged)
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        await self._interface().push_screen_wait(Diff(read.title, read.diff, read.said))

    async def _does(self, method: str, /, **params: Any) -> None:
        try:
            await self._desk.asks(method, **params)
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        self._said = ""
        await self._reads()

    def action_stage(self) -> None:
        group, path = self._under()
        if path and group != _STAGED:
            self.run_worker(self._does("env.git.stage", paths=[path]), group="do")

    def action_unstage(self) -> None:
        group, path = self._under()
        if path and group == _STAGED:
            self.run_worker(
                self._does("env.git.unstage", paths=_staged(self._files, path)),
                group="do",
            )

    def action_discard(self) -> None:
        group, path = self._under()
        if path and group != _STAGED:
            self.run_worker(
                self._discards(path, untracked=group == "Untracked"), group="do"
            )

    async def _discards(self, path: str, *, untracked: bool) -> None:
        sure = await self._interface().push_screen_wait(
            _discarding(path, untracked=untracked)
        )
        if sure == "yes":
            await self._does("env.git.discard", paths=[path])

    def _stages_all(self) -> None:
        paths = _unstaged(self._files)
        if paths:
            self.run_worker(self._does("env.git.stage", paths=paths), group="do")

    def _unstages_all(self) -> None:
        paths = _staged(self._files)
        if paths:
            self.run_worker(self._does("env.git.unstage", paths=paths), group="do")

    def action_commit(self) -> None:
        self.run_worker(self._commits(), group="do")

    async def _commits(self) -> None:
        said = await self._interface().push_screen_wait(Commit())
        if said is None:
            return
        message, amend = said
        await self._does("env.git.commit", message=message, amend=amend)


class Snapshots(_Page):
    """The snapshots an environment can be rewound to."""

    PAGE: ClassVar = "snapshots"
    SEARCHES: ClassVar = False

    def __init__(self, desk: Desk, host: App[Any]) -> None:
        """Opens on one environment's snapshots.

        Args:
          desk: The environment.
          host: The interface.
        """
        super().__init__(desk, host)
        self.asked = f"{desk.named}: {t('Snapshots')}"
        self.about = t(
            "Rewinding puts the environment's files back as they were at that snapshot."
        )

    def keys(self) -> list[Key]:
        return [
            Key("enter", t("Rewind")),
            *self.page_keys(),
            Key("esc", t("Back")),
        ]

    def on_mount(self) -> None:
        self.run_worker(self._reads(), group="list", exclusive=True)

    async def _reads(self) -> None:
        try:
            said = await self._desk.asks("env.git.snapshots")
        except Exception as why:  # noqa: BLE001 -- said under the list
            self.fails(why)
            return
        refs = [str(one) for one in said.get("snapshots") or ()]
        self.shows([_Row(one, one) for one in refs], self._said)

    def nothing(self) -> str:
        return "" if self._rows_now else f"[$text-muted]{t('No snapshots yet.')}[/]"

    def chosen(self, row: str) -> None:
        self.run_worker(self._rewinds(row), group="do")

    async def _rewinds(self, ref: str) -> None:
        sure = await self._interface().push_screen_wait(_rewinding(ref))
        if sure != "yes":
            return
        try:
            await self._desk.asks("env.git.rewind", ref=ref)
        except Exception as why:  # noqa: BLE001 -- the guard's refusal, said
            self.fails(why)
            return
        self._said = ""
        self._desk.reach.say(t("Rewound the environment to {ref}.", ref=ref), "dim")
        self.dismiss(None)


def _matching(
    envs: Sequence[Mapping[str, Any]], named: str
) -> Mapping[str, Any] | None:
    """The environment `/env <role>` means: by id, chain or role, an open one first."""
    found = [
        one
        for one in envs
        if named in (one.get("id"), one.get("chain"), one.get("role"))
    ]
    found.sort(
        key=lambda one: (not one.get("open", True), one.get("parent") is not None)
    )
    return found[0] if found else None


def opens_env(host: App[Any], reach: Reach, named: str = "") -> str:
    """Opens `/env`: the environments, and one's first page where it is named.

    Args:
      host: The interface.
      reach: The host.
      named: The role, chain or id given after `/env`, or "".

    Returns:
      What is wrong with what was given, or "" once it is open.
    """
    envs = reach.envs()
    env = _matching(envs, named) if named else None
    if named and env is None:
        roles = sorted({str(one.get("role")) for one in envs})
        return t(
            "/env {name}: no such environment here; choose {roles}.",
            name=named,
            roles=", ".join(roles),
        )
    host.push_screen(Envs(reach, host))
    if env is not None:
        opens_page(host, Desk(env, reach), default_panel(env))
    return ""
