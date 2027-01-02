"""Flows: what the catalogue lists, and one flow as its hmz.toml says it.

The page the web interface calls Flows, over the whole screen: the flows the catalogue lists,
each with its newest version and the line the catalogue gives of it, and what could not be
read, with why; a flow typed by its path or its id; and one flow shown from what its hmz.toml
says -- its name, description, ref and entries -- with nothing of it fetched or run
. A new epic of it is started on the New epic page, which loads it only on the key
that says so, beside which what loading it does is said.
"""

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, cast

from rich.markup import escape
from textual import on, work
from textual.binding import Binding
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from hmz.tui import humanfia
from hmz.tui.closing import Closes
from hmz.tui.flows import menu, questions, shelf, wording
from hmz.tui.flows.refs import runs_there
from hmz.tui.pick.calls import LOCAL_DAEMON
from hmz.tui.pick.flowsetup import forget_declared, told
from hmz.tui.pick.marks import _shade, bad
from hmz.tui.shell import Hints, View
from hmz.tui.words import t

from . import newepic

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual import events
    from textual.app import App, ComposeResult

    from hmz.tui.model.flows import Declaration

__all__ = ["VIEWS", "FlowsPage"]

#: The lists of the page: what the catalogue lists, and what one flow's hmz.toml says.
CATALOGUE, ABOUT = "catalogue", "about"

#: How wide an id is drawn at most before what is said of it.
_NAMED = 48

#: The keys of each list, in the order the hint line says them, each with what it does.
_KEYS: dict[str, tuple[tuple[str, str], ...]] = {
    CATALOGUE: (("enter", "Show"), ("p", "Path or id"), ("n", "New epic")),
    ABOUT: (("n", "New epic"),),
}


class FlowsPage(Closes[None]):
    """The Flows page: the catalogue, and one flow as its hmz.toml says it."""

    DEFAULT_CSS = """
    FlowsPage { background: $background; }
    FlowsPage > #title { height: 1; padding: 0 2; color: $primary; text-style: bold; }
    FlowsPage > #rule { height: 1; color: $primary; }
    FlowsPage > #tabs { height: 1; padding: 0 2; margin: 1 0 0 0; }
    FlowsPage > #about { height: auto; padding: 0 2; margin: 1 0 0 0; color: $text-muted; }
    FlowsPage > #rows { height: 1fr; margin: 1 0 0 0; padding: 0 1; border: none;
                        background: $background; }
    FlowsPage > #rows:focus { border: none; }
    FlowsPage > #detail { display: none; height: 1fr; margin: 1 0 0 0; padding: 0 2;
                          color: $foreground; }
    FlowsPage.reading > #rows { display: none; }
    FlowsPage.reading > #detail { display: block; }
    FlowsPage > #said { height: auto; padding: 0 2; }
    FlowsPage > Hints { padding: 0 2; }
    """

    #: Every key any of the lists takes; which of them the list open takes is `_KEYS`, and
    #: only those are acted on (:meth:`check_action`), which are the ones its hint line says.
    BINDINGS: ClassVar = [
        Binding(key, f"key('{key}')", show=False) for key in ("escape", "n", "p")
    ]

    def __init__(self, *, daemon: str = LOCAL_DAEMON) -> None:
        """Opens on the catalogue.

        Args:
          daemon: The daemon whose catalogue this is, by name: this machine's unless another
            is named.
        """
        super().__init__()
        self._page = CATALOGUE
        self._shelf = shelf.Shelf(daemon)
        #: The flow shown, and what its hmz.toml says, or why the daemon would not say.
        self._flow = ""
        self._told: Declaration | str | None = None
        #: The row the catalogue's cursor was last on, by id.
        self._cursor = ""
        #: What became of the last thing done, as markup.
        self._said = ""

    def compose(self) -> ComposeResult:
        """A title over a heavy rule, the way here, the list, what was said, and the keys."""
        yield Static(t("Flows").upper(), id="title")
        yield Static(id="rule")
        yield Static(id="tabs")
        yield Static(id="about")
        yield OptionList(id="rows")
        yield Static(id="detail")
        yield Static(id="said")
        yield Hints()

    def on_mount(self) -> None:
        """Puts the catalogue up, and gives its list the keys."""
        forget_declared()
        self._fill()
        self.query_one("#rows", OptionList).focus()

    def on_resize(self, event: events.Resize) -> None:
        """Rules the title across however wide the screen is now."""
        self.query_one("#rule", Static).update(humanfia.RULE * event.size.width)

    # -- What a sheet opened over this is told it is in -------------------------------------

    def crumb(self) -> str:
        """What the page is called on the way across the top of a sheet opened over it."""
        return t("Flows")

    def crumbs(self) -> list[str]:
        """Nothing: the page is one step, whichever of its lists is open."""
        return []

    def reread(self) -> None:
        """Drops what was read, and draws the list again."""
        self._shelf.forgets()
        forget_declared()
        self._fill()

    # -- Drawing ----------------------------------------------------------------------------

    def _interface(self) -> App[None]:
        """The interface this page is drawn over."""
        return cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )

    def _fill(self) -> None:
        """Draws the list that is open, the way to it, and the keys it takes."""
        self.set_class(self._page == ABOUT, "reading")
        cut = f" [$hmz-line-strong]{humanfia.CUT}[/] "
        way = f"[b $primary]{humanfia.POINT} {t('Catalogue').upper()}[/]"
        if self._page == ABOUT:
            way += f"{cut}{escape(self._flow)}"
        self.query_one("#tabs", Static).update(way)
        if self._page == ABOUT:
            # Beside the key that starts an epic of it, which loads it, what that does.
            self.query_one("#about", Static).update(
                "\n".join(
                    [
                        t(
                            "What its hmz.toml says; its code is not fetched or run yet."
                        ),
                        runs_there(self._flow, menu.machine_of(self._shelf.daemon)),
                    ]
                )
            )
            self.query_one("#detail", Static).update(self._about())
        else:
            rows, about = self._catalogue()
            self.query_one("#about", Static).update(about)
            self._put(rows)
        said = self._said or (
            bad(escape(self._shelf.failed)) if self._shelf.failed else ""
        )
        self.query_one("#said", Static).update(said)
        self.query_one(Hints).says([*_KEYS[self._page], ("esc", "Back")])

    def _put(self, rows: list[tuple[str, Callable[[bool], str]]]) -> None:
        """Puts the rows up with the cursor where it was, else on the first."""
        listing = self.query_one("#rows", OptionList)
        ids = [held for held, _ in rows]
        landing = self._cursor if self._cursor in ids else ids[0] if ids else ""
        listing.set_options(
            [Option(draws(held == landing), id=held) for held, draws in rows]
        )
        listing.highlighted = ids.index(landing) if landing else None
        self._cursor = landing

    @on(OptionList.OptionHighlighted, "#rows")
    def _moved(self, event: OptionList.OptionHighlighted) -> None:
        """Draws the list again with the cursor's row as one plane, once it has moved."""
        held = str(event.option.id or "")
        if held and self._cursor != held:
            self._cursor = held
            self._fill()

    def _catalogue(self) -> tuple[list[tuple[str, Callable[[bool], str]]], str]:
        """Every flow the catalogue lists, and what it could not read."""
        listed = self._shelf.catalogue()
        wide = min(max((len(one.id) for one in listed), default=0), _NAMED)

        def drawn(one: shelf.Listed, here: bool) -> str:  # noqa: FBT001 -- drawn per row
            newest = one.versions[0] if one.versions else ""
            said = _shade("$secondary", escape(newest), here=here)
            about = _shade("$text-muted", escape(one.description), here=here)
            return f"[b]{escape(one.id.ljust(wide))}[/]  {said}  {about}"

        rows = [(one.id, partial(drawn, one)) for one in listed]
        about = t(
            "The flows the catalogue lists. Nothing of a flow is fetched or run until an "
            "epic of it is loaded or started."
        )
        if not listed:
            about = t("The catalogue lists no flow.")
        return rows, "\n".join([about, *wording.passed_over(self._shelf.skipped())])

    def _about(self) -> str:
        """What the flow shown says of itself, or why the daemon would not say."""
        said = self._told
        if said is None:
            return ""
        if isinstance(said, str):
            return bad(escape(said))
        return "\n".join(wording.entries_of(said))

    # -- Keys -------------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        """Whether a key is one the list open takes, which is what its hint line says."""
        if action != "key" or not parameters:
            return True
        key = str(parameters[0])
        return key == "escape" or key in {held for held, _ in _KEYS[self._page]}

    def action_key(self, key: str) -> None:
        """Does what one key does on the list open.

        Args:
          key: The key.
        """
        if key == "escape":
            self._back()
        elif key == "p":
            self._types()
        elif key == "n":
            self._starts()

    @on(OptionList.OptionSelected, "#rows")
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Shows the flow chosen."""
        held = str(event.option.id or "")
        if held:
            self._opens(held)

    @work(exclusive=True, group="opens")
    async def _opens(self, flow: str) -> None:
        """Shows what a flow's hmz.toml says of it: `flows.get` without `load`.

        Args:
          flow: The flow, by its path or its id.
        """
        said = await asyncio.to_thread(told, flow, self._shelf.daemon)
        self._flow, self._told, self._page, self._said = flow, said, ABOUT, ""
        if self.is_attached:
            self._fill()

    @work
    async def _types(self) -> None:
        """Asks for a flow by its path or its id, and shows it."""
        flow = await self._interface().push_screen_wait(questions.Names())
        if flow:
            self._opens(flow)

    def _back(self) -> None:
        """Goes back to the catalogue, or leaves the page."""
        if self._page == ABOUT:
            self._page = CATALOGUE
            self._fill()
            return
        self.dismiss()

    def _starts(self) -> None:
        """Starts a new epic of the flow on the New epic page, which loads it on a key.

        The page closes first, and what follows is the interface's to do rather than the
        page's: anything a page starts stops with it.
        """
        name = self._flow if self._page == ABOUT else self._cursor
        if not name:
            return
        app: Any = self._interface()

        async def starts() -> None:
            await newepic.opens(app, flow=name)

        self.dismiss()
        app.call_later(starts)


def _made(_app: App[None]) -> FlowsPage:
    return FlowsPage()


VIEWS = (View("flows", "page", "Flows", _made, key="ctrl+l", hint="Flows"),)
