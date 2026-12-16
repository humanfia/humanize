"""The pages of `/settings`: what each page shares, the order they are listed in, and the answer.

Each page that is a list of things is a :class:`Pages` of a module of its own, and says which page
it is when it says something; the menu that holds them is :mod:`hmz.tui.settings`, and what it
answers with is :class:`Adjusted`.
"""

from __future__ import annotations

from collections.abc import (
    Mapping,  # noqa: TC003 -- Adjusted's annotations, resolved at run time
)
from typing import TYPE_CHECKING, Any, NamedTuple

from .form import Drafts

if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual.widgets import OptionList
    from textual.widgets.option_list import Option

__all__ = ["_ACCOUNTS", "_DAEMONS", "_MACHINES", "_NOUS", "Pages"]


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
    where the page holds anything until it is saved -- said as a list of
    :class:`hmz.tui.pick.sheet.Action`, which :class:`hmz.tui.settings.Adjusts` draws as the
    buttons under the list. Enter on something listed opens its own menu; adding one opens a
    :class:`hmz.tui.pick.form.Form`, answered from its `done` button.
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


#: The pages of `/settings`, in the order they are listed on its first screen: from the
#: broadest to the nearest. Which epics this machine tells of follows what is true of it, and
#: the daemons -- this machine's and other machines' -- come after. The nous are beside
#: the accounts, since a concrete nous is an account and a model; the machines a
#: flow's environments go on follow, then
#: the repositories epics are backed up to; this directory's own come last. Where flows come
#: from is `/flow`'s (:mod:`hmz.tui.flows`). The menu itself is :mod:`hmz.tui.settings`; the
#: pages are counted here because each page that is a list of things is a class of this
#: package, and says which page it is when it says something.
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
