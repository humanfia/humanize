"""The accounts page of `/settings`, and what can be done with one account there."""

from __future__ import annotations

import asyncio
import shlex
from functools import partial
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import work
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from hmz.sdk.frontend import unanswered
from hmz.tui.words import t

from .accounts import (
    _CORRECTS,
    _KEPT,
    _LOCAL,
    _OWN,
    _SIGNS_IN,
    Signing,
    _account_of,
    _elsewhere,
    _held_by,
    _sets,
    asks,
    kept,
    signed,
    signs_in,
)
from .calls import _UNREACHED, LOCAL_DAEMON, _rpc
from .form import Speaks
from .marks import _DOT, _TAKES_AWAY, bad
from .pages import _ACCOUNTS, Pages
from .sheet import _ACT_ADD, _ACT_REMOVE, _ACT_SPEAKS, Action, Key, Picks

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any, ClassVar

    from textual.app import App

    from hmz.sdk.frontend import Provider

__all__ = ["Account", "Providers"]


#: The key of `settings.toml` the CLIs somebody added are kept under.
_CLIS = "clis"


def _remember_cli(command: Sequence[str]) -> str:
    """Writes down an ACP CLI in `settings.toml` (`clis`), refusing built-in harnesses."""
    from pathlib import PurePath

    from hmz.sdk.frontend import HarnessKind, change_settings, read_settings

    argv = [str(one) for one in command if str(one).strip()]
    if not argv:
        raise ValueError(t("an added CLI needs a command to start it with"))
    runs = PurePath(argv[0]).name
    held_clis = (read_settings() or {}).get(_CLIS)
    added: set[str] = (
        set(cast("dict[str, object]", held_clis))
        if isinstance(held_clis, dict)
        else set()
    )
    claimed = {kind.value for kind in HarnessKind if kind is not HarnessKind.ACP}
    try:
        said = cast("dict[str, Any]", _rpc(LOCAL_DAEMON, "harnesses.skills", {}) or {})
        for one in cast("list[dict[str, Any]]", said.get("harnesses") or []):
            harness = str(one.get("harness") or "")
            if harness and harness not in added:
                claimed.add(harness)
                claimed.update(
                    str(alias) for alias in cast("list[Any]", one.get("aliases") or ())
                )
    except _UNREACHED:
        pass
    if runs in claimed:
        raise ValueError(t("{runs} is already a backend Humanize drives", runs=runs))

    def change(settled: dict[str, Any]) -> None:
        held = settled.get(_CLIS)
        entries = (
            dict(cast("dict[str, object]", held)) if isinstance(held, dict) else {}
        )
        was = entries.pop(runs, None)
        said = cast("dict[str, object]", was) if isinstance(was, dict) else {}
        hosts = [
            str(one)
            for one in cast("list[object]", said.get("hosts") or ())
            if isinstance(one, str)
        ]
        state = [
            str(one)
            for one in cast("list[object]", said.get("state") or ())
            if isinstance(one, str)
        ]
        if hosts or state:
            entries[runs] = {"command": list(argv), "hosts": hosts, "state": state}
        else:
            entries[runs] = list(argv)
        settled[_CLIS] = entries

    # Where no lock is to be had it is written all the same: a CLI is added once, by hand.
    change_settings(change, alone=False)
    return runs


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
        target = self._target
        try:
            listed = _rpc(target, "accounts.list")
        except _UNREACHED as why:
            self._accounts = []
            self._tell(_ACCOUNTS, bad(escape(str(why))))
            return
        if target != self._target:
            return  # aimed elsewhere meanwhile, which is read in its turn
        self._accounts = sorted(
            (_account_of(one) for one in listed.get("accounts") or ()),
            key=lambda one: (one.cli, not one.name, one.name),
        )

    @work(group="accounts")
    async def _reads_accounts(self) -> None:
        """Reads the accounts off the event loop, and puts the page up again once they are.

        A daemon that has yet to bring the packages of the drivers answers once it has.
        """
        await asyncio.to_thread(self._read_accounts)
        self._fill()
        # Onto the list once it is read, from the buttons an empty one had the focus on.
        if not isinstance(self.focused, (OptionList, Input)):
            self._settles_focus()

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
        if way.terminal:
            self._again(one, asking=True)
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        signs = await showing.push_screen_wait(
            Signing(held, one.cli, way, one.name, _held_by(one))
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
        if way is None or not way.terminal:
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
        if asking or unanswered(way, _held_by(one)):
            signs = await showing.push_screen_wait(
                Signing(held, one.cli, way, one.name, _held_by(one), copies=False)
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
            name = _remember_cli(shlex.split(command))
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
        if one.way == _OWN and said == dict(answers) and set(one.sets) - set(said):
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
