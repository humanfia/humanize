"""The daemons page of `/settings`: this machine's daemon, and each of another machine's.

The forms a daemon of another machine is added and edited on, the hosts of the ssh config brought
in as daemons, this machine's settings copied to others, and the secrets of this machine's daemon.
"""

from __future__ import annotations

import re
from functools import partial
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import work
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui.words import t

from .accounts import _CALLED
from .calls import _UNREACHED, LOCAL_DAEMON, _registered, _rpc, remotes
from .form import _STEPS, Form, Question, _listed
from .marks import _APART_MARK, _DOT, _NO, _TAKES_AWAY, _YES, _worded, bad, iffy
from .pages import _DAEMONS, Pages
from .runs import _COPY_NAME, _when
from .sheet import (
    _ACT_ADD,
    _ACT_IMPORTS,
    _ACT_REMOVE,
    Action,
    Key,
    Picks,
    Popup,
    _popup,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any, ClassVar

    from textual.app import App

    from hmz.sdk import Route

__all__ = ["_stands"]


#: The row the `Host` of an ssh config is written on, on the form a daemon is added on.
_ALIAS = "alias"


#: The modes a daemon is added or edited in: a `Host` of the ssh config, or its routes, typed
#: in order.
_SSH_CONFIG, _ROUTED = "ssh-config", "routes"
_MODES = (_SSH_CONFIG, _ROUTED)

#: The pages of this machine's settings that :func:`hmz.sdk.frontend.carried` carries: never
#: the accounts, which only a secret sets.
_CARRIED = ("general", "nous", "runtimes", "backup")

#: The rows of the daemon form besides its name and the host of the ssh config: its mode, its
#: routes, and the secret an untrusted route is reached with.
_MODE, _ROUTES, _SECRET = "mode", "routes", "secret"


def _aliases() -> list[str]:
    """Every host of the ssh config, or none where it cannot be read."""
    from hmz.sdk.frontend import ssh_hosts

    try:
        return ssh_hosts()
    except OSError:
        return []


def _ssh(one: Mapping[str, Any] | None) -> Route | None:
    """The `ssh` route a daemon is reached by alone, or None where it is not one."""
    from hmz.sdk import Route

    routes: list[str] = list((one or {}).get("routes") or [])
    if len(routes) != 1:
        return None
    try:
        route = Route.parse(routes[0])
    except ValueError:
        return None
    return route if route.kind == "ssh" else None


def _untrusted(said: str) -> Route | None:
    """The first route of a list typed that is reached only with its daemon's secret.

    Args:
      said: The routes, apart by commas.

    Returns:
      It, or None where every route that reads as one is trusted.
    """
    from hmz.sdk import Route

    def parsed(one: str) -> Route | None:
        try:
            return Route.parse(one)
        except ValueError:
            return None

    routes = (parsed(one) for one in _listed(said))
    return next((one for one in routes if one is not None and not one.trusted), None)


def _secret(said: str) -> str:
    """A secret as it was typed, written as a secret is written, or "" where it is none.

    Args:
      said: The secret, with or without its spaces, `-` and capitals.
    """
    plain = re.sub(r"[\s-]", "", said).lower()
    if not re.fullmatch(r"[a-z2-7]{32}", plain):
        return ""
    return "-".join(plain[at : at + 4] for at in range(0, len(plain), 4))


class Daemoning(Form["dict[str, Any] | str"]):
    """One daemon of another machine, on one form: what it is called, and what reaches it.

    Added from a `Host` of the ssh config, or from routes typed in order with the secret of
    the daemon where one of them is untrusted. Opened on a daemon, it is in the mode its routes
    are in, and keeps the secret it has where none is typed. Written as it is answered, as the
    daemons page writes everything.
    """

    def __init__(
        self, one: dict[str, Any] | None = None, *, taken: frozenset[str]
    ) -> None:
        """Initializes the form on a daemon, or on nothing for one being added.

        Args:
          one: The daemon as it is written down, or None to add one.
          taken: What the others are called, which a new one may not be.
        """
        super().__init__()
        self._one = one
        self._taken = taken
        #: The secret the daemon has, which a blank Secret row keeps.
        self._kept = str((one or {}).get("secret") or "")
        #: The hosts of the ssh config, read once they are first asked for.
        self._hosts: list[str] | None = None
        route = _ssh(one)
        plain = (
            route is not None
            and not (route.user or route.port or route.options)
            and route.host in _aliases()
        )
        self._typed_in = {
            _CALLED: str((one or {}).get("name", "")),
            _MODE: _SSH_CONFIG if one is None or plain else _ROUTED,
            _ALIAS: route.host if route is not None and plain else "",
            _ROUTES: ", ".join((one or {}).get("routes") or []),
            _SECRET: "",
        }

    def asked(self) -> list[Question]:
        """Its name, where it is new, its mode, then what that mode asks."""
        typed = self._typed_in
        mode = typed[_MODE]
        rows = [
            *(
                ()
                if self._one is not None
                else (
                    Question(
                        _CALLED,
                        t("Name"),
                        t(
                            "what the daemon is called, which /epics @<name> "
                            "lists its epics by"
                        ),
                        needed=not typed[_CALLED].strip(),
                    ),
                )
            ),
            Question(_MODE, t("Mode"), self.means(_MODE, mode), _STEPS),
        ]
        return [
            *rows,
            Question(
                _ALIAS,
                t("Host"),
                t("A host in your SSH config"),
                _STEPS,
                needed=not typed[_ALIAS],
            )
            if mode == _SSH_CONFIG
            else Question(
                _ROUTES,
                t("Routes"),
                t("tcp://host:port, ssh://user@host, wsl, p2p"),
                needed=not typed[_ROUTES].strip(),
            ),
            Question(
                _SECRET,
                t("Secret"),
                t("blank keeps the one it has")
                if self._kept
                else t("the secret of the daemon, needed by tcp and p2p routes"),
                secret=True,
                needed=not self._kept
                and not typed[_SECRET].strip()
                and mode == _ROUTED
                and _untrusted(typed[_ROUTES]) is not None,
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """The modes, and the hosts of the ssh config."""
        if held == _MODE:
            return _MODES
        if held == _ALIAS:
            return self._read_hosts()
        return ()

    def worded(self, held: str, value: str) -> str:
        """What a way of adding a daemon is called on its row.

        Args:
          held: The row.
          value: The value, as it is kept.

        Returns:
          The mode in the page's words, and anything else as it is.
        """
        if held != _MODE:
            return value
        return {_SSH_CONFIG: t("SSH Config"), _ROUTED: t("Routes")}.get(value, value)

    def means(self, held: str, value: str) -> str:
        """What each mode is, on the list it is picked from."""
        if held != _MODE:
            return ""
        return {
            _SSH_CONFIG: t("a Host of your ssh config, reached as the config says"),
            _ROUTED: t("the daemon's routes, in the order they are tried"),
        }[value]

    def _read_hosts(self) -> list[str]:
        """Every host of the ssh config, and this one's own where it no longer names it.

        Read once, and none where the config cannot be read.
        """
        if self._hosts is None:
            route = _ssh(self._one)
            mine = route.host if route is not None else ""
            every = _aliases()
            self._hosts = [*((mine,) if mine and mine not in every else ()), *every]
        return self._hosts

    def beside(self) -> list[Action]:
        """Taking it away, for a daemon already written."""
        if self._one is None:
            return []
        return [
            Action(
                _ACT_REMOVE,
                t("Remove"),
                t("removes this daemon"),
                partial(self.dismiss, _TAKES_AWAY),
                variant="error",
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("saves this daemon")

    def _ask(self) -> None:
        """Says which daemon this is, and what one is."""
        self.query_one("#asked", Label).update(
            t("New daemon") if self._one is None else escape(self._typed_in[_CALLED])
        )
        self.query_one("#about", Label).update(
            t(
                "Another machine's hmz, reached by a host of your "
                "ssh config or by its routes. Its epics are listed "
                "with /epics @<name>."
            )
        )
        self._fill()

    def _routes(self, typed: dict[str, str]) -> list[str]:
        """The routes what the mode chosen asks says, in order.

        Args:
          typed: What each row holds, stripped.

        Raises:
          ValueError: Saying what is wrong with them.
        """
        from hmz.sdk import Route

        if typed[_MODE] == _SSH_CONFIG:
            if not typed[_ALIAS]:
                raise ValueError(t("Say the host."))
            return [str(Route("ssh", host=typed[_ALIAS]))]
        said = _listed(typed[_ROUTES])
        if not said:
            raise ValueError(t("A daemon needs at least one route."))
        routes = [str(Route.parse(one)) for one in said]
        untrusted = _untrusted(typed[_ROUTES])
        if untrusted is not None and not (typed[_SECRET] or self._kept):
            raise ValueError(
                t(
                    "{route} needs the secret of the daemon it reaches.",
                    route=str(untrusted),
                )
            )
        return routes

    def action_done(self) -> None:
        """Answers with the daemon's routes and secret, once it is named and they are said."""
        typed = {key: value.strip() for key, value in self._typed_in.items()}
        name = typed[_CALLED]
        self._wrong = ""
        routes: list[str] = []
        if not name:
            self._wrong = t("A name is needed.")
        elif self._one is None and name in self._taken:
            self._wrong = t("There is already a daemon {name}.", name=name)
        else:
            try:
                routes = self._routes(typed)
            except ValueError as why:
                self._wrong = str(why)
        if self._wrong:
            self._fill()
            return
        secret = ""
        if typed[_MODE] == _ROUTED and _untrusted(typed[_ROUTES]) is not None:
            secret = _secret(typed[_SECRET]) if typed[_SECRET] else self._kept
            if not secret:
                self._wrong = t("That is not a secret.")
                self._fill()
                return
        self.dismiss(
            {"name": name, "routes": routes, **({"secret": secret} if secret else {})}
        )


class Bringing(Form[tuple[str, ...]]):
    """Which hosts of the ssh config to bring in as daemons: a switch per host not added yet."""

    def __init__(self, offered: Mapping[str, dict[str, Any]]) -> None:
        """Initializes the form with every host switched off.

        Args:
          offered: Each host not added yet, by its Host, as the daemon it would be.
        """
        super().__init__()
        self._offered = dict(offered)
        self._typed_in = dict.fromkeys(self._offered, _NO)

    def asked(self) -> list[Question]:
        """A switch per host."""
        return [
            Question(alias, alias, t("as {name}", name=one["name"]), _STEPS)
            for alias, one in self._offered.items()
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off."""
        del held
        return (_YES, _NO)

    def done_about(self) -> str:
        """What answering it does."""
        return t("adds each host switched on as a daemon")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Import daemons"))
        self.query_one("#about", Label).update(
            t(
                "Hosts of your ssh config, each reached as its "
                "Host says. Your ssh config is never written."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the hosts switched on."""
        self.dismiss(tuple(one for one, said in self._typed_in.items() if said == _YES))


#: Writing this machine's settings to other daemons, from the daemons page.
_ACT_BATCH = "batch"

#: What a row of the batch apply form is of: a page carried, or a daemon it is carried to.
_PAGE_ROW, _DAEMON_ROW = "page:", "daemon:"


class Batching(Form[tuple[tuple[str, ...], tuple[str, ...]]]):
    """What this machine's settings are copied to other daemons with, as the web's Batch apply.

    A switch per page that can be carried -- on -- and one per daemon to carry it to -- off --
    each answered as every switch on a form is. Never the accounts, which only a secret sets.
    """

    def __init__(self, daemons: Sequence[str]) -> None:
        """Initializes the form on every page carried, to no daemon yet.

        Args:
          daemons: Every daemon there is to carry them to, by name.
        """
        super().__init__()
        self._pages: tuple[str, ...] = _CARRIED
        self._daemons = tuple(daemons)
        self._typed_in = {
            **{f"{_PAGE_ROW}{one}": _YES for one in self._pages},
            **{f"{_DAEMON_ROW}{one}": _NO for one in self._daemons},
        }

    def asked(self) -> list[Question]:
        """A switch per page, then one per daemon."""
        return [
            *(
                Question(f"{_PAGE_ROW}{one}", one, t("carried"), _STEPS)
                for one in self._pages
            ),
            *(
                Question(f"{_DAEMON_ROW}{one}", one, t("written to"), _STEPS)
                for one in self._daemons
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """On and off."""
        del held
        return (_YES, _NO)

    def done_about(self) -> str:
        """What answering it does."""
        return t("writes the pages switched on to each daemon switched on")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Batch apply"))
        self.query_one("#about", Label).update(
            t(
                "This machine's settings, written to other daemons "
                "as each of their pages saves them. Accounts stay "
                "put: only a secret sets them."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the pages and the daemons switched on, once one of each is."""
        on = [held for held, said in self._typed_in.items() if said == _YES]
        pages = tuple(
            one.removeprefix(_PAGE_ROW) for one in on if one.startswith(_PAGE_ROW)
        )
        daemons = tuple(
            one.removeprefix(_DAEMON_ROW) for one in on if one.startswith(_DAEMON_ROW)
        )
        if not pages or not daemons:
            self._wrong = t("Nothing to write yet; switch on a page and a daemon.")
            self._fill()
            return
        self.dismiss((pages, daemons))


#: What can be done to one daemon, which is its menu: Local's being its secrets.
_CONNECTS, _EDITS, _SECRETS = "connect", "edit", "secrets"

#: What the secrets sheet answers with to generate one.
_NEW_SECRET = f"{_APART_MARK}new-secret"

#: What can be done to one secret, and the answer to the question whether to revoke it.
_ROTATES, _REVOKES = "rotate", "revoke"


class Secrets(Picks):
    """The secrets of this machine's daemon, picking one to rotate or revoke, or making one."""

    asked = t("Secrets")
    about = t(
        "Each secret this machine's daemon is reached with over "
        "tcp or p2p. Enter rotates or revokes one."
    )
    adds = t("New secret")
    SEARCHES: ClassVar = False

    def __init__(self, secrets: Sequence[Mapping[str, Any]]) -> None:
        """Lists the secrets `secrets.list` answered with.

        Args:
          secrets: Each secret, as it answered: never the secret itself.
        """
        super().__init__()
        self._secrets = list(secrets)

    def rows(self) -> list[tuple[str, str, str]]:
        """Each secret: when it was made, and when it was last used."""
        return [
            (
                str(one["name"]),
                str(one["name"]),
                _DOT.join(
                    [
                        t("created {when}", when=_when(str(one.get("created") or ""))),
                        t("used {when}", when=_when(str(one["used"])))
                        if one.get("used")
                        else t("never used"),
                    ]
                ),
            )
            for one in self._secrets
        ]

    def nothing(self) -> str:
        """Where there is none."""
        return "" if self._secrets else t("No secret yet.")

    def added(self) -> None:
        """Answers with a secret to generate."""
        self.dismiss(_NEW_SECRET)


class Naming(Form[str]):
    """The name of a secret to generate, which the client that holds it is known by."""

    def __init__(self, taken: frozenset[str]) -> None:
        """Initializes the form on no name yet.

        Args:
          taken: What the others are called, which a new one may not be.
        """
        super().__init__()
        self._taken = taken
        self._typed_in = {_CALLED: ""}

    def asked(self) -> list[Question]:
        """Its name."""
        return [
            Question(
                _CALLED,
                t("Name"),
                t("the device that will hold it, as laptop"),
                needed=not self._typed_in[_CALLED].strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("generates the secret")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("New secret"))
        self.query_one("#about", Label).update(
            t(
                "A secret is shown once, to type into the device that reaches this daemon."
            )
            + "\n"
            + t("Whoever holds a secret can do on this machine what you can.")
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the name, once there is one no other secret has."""
        name = self._typed_in[_CALLED].strip()
        if not name:
            self._wrong = t("A name is needed.")
        elif name in self._taken:
            self._wrong = t(
                "There is already a secret {name}; rotate it instead.", name=name
            )
        else:
            self.dismiss(name)
            return
        self._fill()


class Secreted(Popup):
    """What to do with one secret of this machine's daemon: rotate it, or revoke it."""

    CSS = _popup("Secreted")

    def __init__(self, name: str) -> None:
        """Initializes the question.

        Args:
          name: The secret, by name.
        """
        super().__init__()
        self.asked = escape(name)

    def rows(self) -> list[tuple[str, str, str]]:
        """Rotating it, or revoking it."""
        return [
            (_ROTATES, t("Rotate"), t("replaces the secret, after asking")),
            (_REVOKES, t("Revoke"), t("forgets the secret, after asking")),
        ]


class Confirming(Popup):
    """Whether to rotate or revoke a secret of this machine's daemon, which closes its sessions."""

    CSS = _popup("Confirming")

    def __init__(self, done: str, name: str) -> None:
        """Initializes the question.

        Args:
          done: Rotating it, or revoking it.
          name: The secret, by name.
        """
        super().__init__()
        self._done = done
        rotates = done == _ROTATES
        self.asked = (
            t("Rotate {name}?", name=escape(name))
            if rotates
            else t("Revoke {name}?", name=escape(name))
        )
        self.about = (
            t(
                "Rotating a secret closes the sessions it opened; the "
                "device reaches the daemon again with the new one."
            )
            if rotates
            else t(
                "Revoking a secret closes the sessions it opened; nothing reaches the "
                "daemon with it again."
            )
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Doing it, or keeping the secret."""
        return [
            (_ROTATES, t("Rotate"), t("rotates the secret now"))
            if self._done == _ROTATES
            else (_REVOKES, t("Revoke"), t("revokes the secret now")),
            ("no", t("Cancel"), t("keeps the secret")),
        ]


class Revealed(Popup):
    """A secret just generated or rotated, shown this once, with a way to copy it."""

    CSS = _popup("Revealed")

    PRIMARY: ClassVar = "copy"

    def __init__(self, secret: str) -> None:
        """Initializes the showing.

        Args:
          secret: The secret itself.
        """
        super().__init__()
        self._secret = secret
        self.asked = escape(secret)
        self.about = t("Type this secret into the client now; it is not shown again.")

    def rows(self) -> list[tuple[str, str, str]]:
        """Copying it, or leaving it."""
        return [
            ("copy", t("Copy"), t("copies the secret")),
            ("no", t("Done"), t("the secret is not shown again")),
        ]

    def actions(self) -> list[Action]:
        """The answers, copying it before it goes."""
        copying, *rest = super().actions()
        return [copying._replace(does=self._copies), *rest]

    def _copies(self) -> None:
        """Puts the secret on the clipboard, and goes."""
        self.copies(self._secret)
        self.dismiss("copy")


class Daemons(Pages):
    """The daemons page of `/settings`: this machine's, and each of another machine's.

    Written as each is changed rather than held until the menu is saved: what is written is
    a machine `/epics @<name>` reaches. How each stands is asked of the reach this interface
    holds, and drawn again as it changes.
    """

    #: What the page says it is.
    DAEMONS_ABOUT = t(
        "This machine's daemon, and other machines' "
        "reached by their routes. /epics @<name> lists the "
        "epics of one; m on one is its menu."
    )

    def __init__(self) -> None:
        """Holds no daemons until the menu reads them."""
        super().__init__()
        self._daemons: list[dict[str, Any]] = []
        #: How each stood as the page was last drawn, which it is drawn again as it changes.
        self._standing: list[str] = []

    def _read_daemons(self) -> None:
        """Reads the daemons written down, and watches how each stands from now on."""
        self._daemons = _registered().all()
        self.set_interval(1.0, self._daemons_move)

    def _daemons_move(self) -> None:
        """Draws the page again where a daemon stands otherwise than it was drawn."""
        if self._on_daemons() and self._daemon_rows() != self._standing:
            self._fill()

    def _on_daemons(self) -> bool:
        """Whether the daemons page is the one drawn."""
        return not getattr(self, "_home", False) and self._tab == _DAEMONS

    def _daemon_rows(self) -> list[str]:
        """Each daemon's row, Local first: its routes, and how it stands."""
        reach = remotes()
        return [
            t("this machine"),
            *(
                f"{', '.join(one['routes'])}{_DOT}{_stands(reach.state(one['name']))}"
                for one in self._daemons
            ),
        ]

    def _daemon_actions(self) -> list[Action]:
        """What is done about the daemons: adding one, importing some, searching them."""
        return [
            Action(
                _ACT_ADD,
                t("New daemon"),
                t("adds another machine, by a host of your ssh config or its routes"),
                lambda: self._writes_daemon(None),
            ),
            Action(
                _ACT_IMPORTS,
                t("Import…"),
                t("adds hosts of your ssh config as daemons"),
                self._brings_daemons,
            ),
            Action(
                _ACT_BATCH,
                t("Batch apply…"),
                t("writes this machine's settings to other daemons"),
                self._batches,
                lambda: bool(self._daemons),
            ),
            self._searches(),
        ]

    @work
    async def _batches(self) -> None:
        """Asks which settings go to which daemons, writes them there, and says how each went."""
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Batching([one["name"] for one in self._daemons])
            )
        finally:
            self.opened()
        if chosen is None:
            return
        pages, daemons = chosen
        self._said = t("applying to {daemons}…", daemons=", ".join(daemons))
        self._fill()
        try:
            sent = await asyncio.to_thread(_carried, pages)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return

        def applies(name: str) -> str:
            try:
                for method, params in sent:
                    _rpc(name, method, params, writes=True)
            except (LookupError, OSError, RuntimeError, ValueError) as why:
                return f"{name}: {why}"
            return t("{what}: {value}", what=name, value=t("Applied"))

        said = await asyncio.gather(
            *(asyncio.to_thread(applies, one) for one in daemons)
        )
        self._said = escape(_DOT.join(said))
        self._told.append(f"[dim]{self._said}[/dim]")
        self._fill()

    def _fill_daemons(self) -> None:
        """Puts the daemons up, each saying what reaches it and how it stands."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        self._standing = self._daemon_rows()
        rows = [
            (name, about)
            for name, about in zip(
                ["Local", *(one["name"] for one in self._daemons)],
                self._standing,
                strict=True,
            )
            if self.fits(name, about)
        ]
        landing = self._lands([name for name, _ in rows])
        self._put(
            listing,
            [
                Option(
                    self._row(
                        seen,
                        t("Local") if name == "Local" else name,
                        about,
                        here=name == landing,
                        inforce=False,
                    ),
                    id=f"={name}",
                )
                for seen, (name, about) in enumerate(rows)
            ],
            landing,
        )
        self._drawn = listing.highlighted
        said = self._said or (
            ""
            if self._daemons
            else t("Only Local so far. Add another machine under New daemon.")
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Menu")), Key("esc", t("Close")))

    def menu(self) -> tuple[str, list[Action]] | None:
        """What can be done to the daemon under the cursor: to Local, only its secrets."""
        if not self._on_daemons():
            return None
        under = self.under()
        if under == "Local":
            return (
                t("Local"),
                [
                    Action(
                        _SECRETS,
                        t("Secrets…"),
                        t("the secrets this machine's daemon is reached with"),
                        self._lists_secrets,
                    )
                ],
            )
        one = next((one for one in self._daemons if one["name"] == under), None)
        if one is None:
            return None
        name = one["name"]
        return (
            name,
            [
                Action(
                    _CONNECTS,
                    t("Connect"),
                    t("reaches the daemon now, installing hmz there where it has to"),
                    lambda: self._connects(name),
                ),
                Action(
                    _EDITS,
                    t("Edit"),
                    t("changes what reaches the daemon"),
                    lambda: self._writes_daemon(one),
                ),
                Action(
                    _ACT_REMOVE,
                    t("Remove"),
                    t("removes this daemon"),
                    lambda: self._removes_daemon(name),
                    variant="error",
                ),
                Action(
                    _COPY_NAME,
                    t("Copy name"),
                    name,
                    lambda: self.copies(name),
                ),
            ],
        )

    def _took_daemon(self, named: str) -> None:
        """Opens the menu of the daemon chosen.

        Args:
          named: The row chosen, by its id.
        """
        del named
        self.action_menu()

    def _connects(self, name: str) -> None:
        """Reaches one daemon now, or again at once where it failed."""
        try:
            remotes().connect(name)
        except (LookupError, RuntimeError) as why:
            self._said = bad(escape(str(why)))
        else:
            # How it stands is its row's to say.
            self._said = ""
        self._fill()

    @work
    async def _lists_secrets(self) -> None:
        """Lists this machine's secrets, and generates, rotates or revokes the one asked.

        Over this machine's own socket, the trusted route secrets are managed over. A secret
        generated or rotated is shown once, and never again.
        """
        if self.opening():
            return
        try:
            await self._secrets()
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
            self._fill()
        finally:
            self.opened()

    async def _secrets(self) -> None:
        """Asks which secret and what of it, does that, and shows a secret made.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
            refused it, saying why.
        """
        import asyncio

        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        listed = await asyncio.to_thread(_rpc, LOCAL_DAEMON, "secrets.list")
        secrets = list(cast("list[dict[str, Any]]", listed or []))
        picked = await showing.push_screen_wait(Secrets(secrets))
        if picked is None:
            return
        if picked == _NEW_SECRET:
            taken = frozenset(str(one["name"]) for one in secrets)
            named, done = await showing.push_screen_wait(Naming(taken)), "generate"
        else:
            named, done = picked, await showing.push_screen_wait(Secreted(picked))
            if done not in (_ROTATES, _REVOKES) or (
                await showing.push_screen_wait(Confirming(done, picked)) != done
            ):
                return
        if not named or done not in ("generate", _ROTATES, _REVOKES):
            return
        said = await asyncio.to_thread(
            _rpc, LOCAL_DAEMON, f"secrets.{done}", {"name": named}, writes=True
        )
        if done == _REVOKES:
            self._said = iffy(t("{name} revoked", name=escape(named)))
            self._told.append(
                "[dim]" + t("secret {name} revoked", name=escape(named)) + "[/dim]"
            )
            self._fill()
            return
        self._said = t("{name} saved", name=escape(named))
        self._told.append(
            "[dim]" + t("secret {name} saved", name=escape(named)) + "[/dim]"
        )
        self._fill()
        await showing.push_screen_wait(Revealed(str(said["secret"])))

    def _removes_daemon(self, name: str) -> None:
        """Takes one daemon away, at once."""
        try:
            _registered().remove(name)
        except (LookupError, OSError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._said = iffy(t("{name} removed", name=escape(name)))
            self._told.append(
                "[dim]" + t("daemon {name} removed", name=escape(name)) + "[/dim]"
            )
        self._read_daemons_again()

    def _read_daemons_again(self) -> None:
        """Reads the daemons written down again, and draws them."""
        self._daemons = _registered().all()
        self._fill()

    @work
    async def _writes_daemon(self, one: dict[str, Any] | None) -> None:
        """Asks what one daemon is, on one form, and writes it down at once.

        Args:
          one: The daemon as it is written down, or None for one being added.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        taken = frozenset(each["name"] for each in self._daemons)
        try:
            chosen = await showing.push_screen_wait(Daemoning(one, taken=taken))
        finally:
            self.opened()
        if chosen is None:
            return
        if isinstance(chosen, str):
            if chosen == _TAKES_AWAY and one is not None:
                self._removes_daemon(one["name"])
            return
        name = chosen.pop("name")
        try:
            _registered().write(name, chosen, replace=one is not None)
        except (OSError, RuntimeError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._aim, self._said = name, t("{name} saved", name=escape(name))
            self._told.append(
                "[dim]" + t("daemon {name} saved", name=escape(name)) + "[/dim]"
            )
        self._read_daemons_again()

    @work
    async def _brings_daemons(self) -> None:
        """Asks which hosts of the ssh config to bring in, and writes them down at once."""
        try:
            offered = _registered().offered()
        except OSError as why:
            self._said = bad(
                escape(t("The ssh config could not be read: {why}.", why=why))
            )
            self._fill()
            return
        if not offered:
            self._said = t("every host of your ssh config is a daemon already")
            self._fill()
            return
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(Bringing(offered))
        finally:
            self.opened()
        if not chosen:
            return
        try:
            added = _registered().imported(chosen)
        except (LookupError, OSError, ValueError) as why:
            self._said = bad(escape(str(why)))
        else:
            self._said = escape(t("{n} daemons imported", n=len(added)))
            self._told.append(f"[dim]{self._said}[/dim]")
            if added:
                self._aim = added[0]
        self._read_daemons_again()


def _carried(pages: Sequence[str]) -> list[tuple[str, dict[str, Any]]]:
    """The calls that write this machine's settings to another daemon, of some pages.

    Made of what this machine's daemon answers, as :func:`hmz.reach.daemons.carried` says:
    asked only what the pages carried hold.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If this machine's daemon was not
        reached or refused, saying why.
    """
    from hmz.sdk.frontend import carried

    def asked(method: str, *wanted: str) -> Any:
        return _rpc(LOCAL_DAEMON, method) if set(wanted) & set(pages) else {}

    return carried(
        # The page a machine is written on goes by `runtimes` here, as `/settings runtimes`.
        ["machines" if page == "runtimes" else page for page in pages],
        settings=asked("settings.get", "general", "backup"),
        nous=asked("nous.list", "nous"),
        machines=asked("machines.list", "runtimes"),
    )


def _stands(said: dict[str, str]) -> str:
    """How one daemon stands, as a row says it: its state, and what was said last."""
    state = said.get("state", "")
    word = _worded(state)
    if said.get("detail"):
        word += f": {said['detail']}"
    elif state == "up" and said.get("version"):
        word += f", hmz {said['version']}"
    return word
