"""The backup page of `/settings` (:class:`Backups`): the repositories epics are backed up to."""

from __future__ import annotations

import re
from functools import partial
from typing import TYPE_CHECKING, NamedTuple, cast

from rich.markup import escape
from textual import work
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui._internal.model.verses import plain
from hmz.tui._internal.words import t

from .calls import LOCAL_DAEMON, _machine_wide, _rpc
from .form import _STEPS, Form, Question
from .marks import _DOT, _NO, _TAKES_AWAY, _YES, iffy
from .pages import Pages
from .sheet import _ACT_ADD, _ACT_DOWNLOAD, _ACT_REMOVE, Action, Key

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any

    from textual.app import App

__all__ = ["Backing", "Backups", "Repo", "Targets"]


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
        from hmz.tui.stored import Stored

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
