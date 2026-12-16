"""The accounts the coding agent CLIs run as: kept, made, signed in, and asked what they run.

What a daemon keeps of each account and of the ways into each CLI, and the one form an account is
made, corrected and signed in again on (:class:`Signing`), which puts its CLI under the id an
agent's sheet puts its own under (:data:`_CLI`).
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import (
    Mapping,  # noqa: TC003 -- Kept's annotations, resolved at run time
)
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from rich.markup import escape
from textual.widgets import Label

from hmz.coganchor import backends
from hmz.coganchor.agents import driver
from hmz.coganchor.harnessed import Accounting
from hmz.model.accounts import Asked, Model, Provider, Way, name_refused
from hmz.model.accounts import asks as unanswered
from hmz.model.accounts import env as variables_of
from hmz.words import t

from .calls import _ASKING, _UNREACHED, LOCAL_DAEMON, _rpc, _session
from .form import _STEPS, Form, Question
from .marks import _DOT, _NO, _YES, _worded, iffy

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Sequence

    from textual.app import App

    from hmz.coganchor.agents import AgentBase

__all__ = [
    "_CALLED",
    "_CLI",
    "_CORRECTS",
    "_KEPT",
    "_LOCAL",
    "_OWN",
    "_SIGNS_IN",
    "Kept",
    "Made",
    "Signing",
    "Signs",
    "_account_of",
    "_accounting",
    "_asked_models",
    "_drives",
    "_elsewhere",
    "_sets",
    "asks",
    "catalogued",
    "handed_over",
    "kept",
    "made",
    "signed",
    "signs_in",
]


#: What a variable of an account is held as on its form where the daemon that keeps it hands
#: over its name and never its value: left blank, it keeps what it is.
_KEPT = "\0"

#: The way in every CLI has, whatever else it offers: variables of your own, typed.
_OWN = "env"

#: What a page says of a step that needs this machine -- its terminal, a file on it -- and is
#: asked of another machine's daemon, where it is said rather than done here.
_LOCAL_ONLY = "{what} runs on this machine, so it is done on Local only"


def _elsewhere(what: str) -> str:
    """What a page says of a step that needs this machine, asked of another's daemon."""
    return iffy(escape(t(_LOCAL_ONLY, what=what)))


def _account_of(said: Mapping[str, Any]) -> Provider:
    """One account as `accounts.list` answers it: its variables by name, never by value.

    Args:
      said: The account, as the daemon answered it; what this does not know is left alone.

    Returns:
      It, each variable it sets held as :data:`_KEPT`.
    """
    return Provider(
        cli=str(said.get("cli") or ""),
        name=str(said.get("name") or ""),
        way=str(said.get("way") or "env"),
        env=dict.fromkeys((str(one) for one in said.get("sets") or ()), _KEPT),
        made=str(said.get("made") or ""),
    )


def _way_of(said: Mapping[str, Any]) -> Way:
    """One way in as `accounts.list` answers it.

    A way that runs the CLI's own sign-in is one whose command is the daemon's to say, by
    `accounts.login`, when it is run: so it stands for it here by its own name, which is what
    tells it from a way that is answers alone.

    Args:
      said: The way, as the daemon answered it.
    """
    name = str(said.get("name") or "")
    return Way(
        name=name,
        about=str(said.get("about") or ""),
        argv=(name,) if said.get("terminal") else (),
        asks=tuple(
            Asked(
                env=str(one.get("env") or ""),
                about=str(one.get("about") or ""),
                secret=bool(one.get("secret")),
                fixed=str(one.get("fixed") or ""),
            )
            for one in cast("list[dict[str, Any]]", said.get("asks") or [])
        ),
    )


class Kept(NamedTuple):
    """Every account one daemon keeps, and how each CLI it drives is signed into.

    Read once, off the event loop, before a sheet that needs it is put up -- what that
    daemon's `accounts.list` and `flows.backends` answered -- and handed to it: a form is
    redrawn at every keystroke, and a call of a daemon at every keystroke is a form that
    stutters.

    Attributes:
      listed: What `accounts.list` answered.
      here: The CLIs installed on that daemon's machine.
    """

    listed: Mapping[str, Any]
    here: frozenset[str] = frozenset()

    def _backends(self) -> list[dict[str, Any]]:
        return cast("list[dict[str, Any]]", self.listed.get("backends") or [])

    def clis(self) -> list[str]:
        """Every CLI an account could be for, in the order the daemon lists them."""
        return [str(one.get("cli") or "") for one in self._backends()]

    def accounts(self, cli: str = "") -> list[Provider]:
        """Every account, or every one of a CLI, by CLI and then by name, the machine's last."""
        return sorted(
            (
                one
                for one in map(
                    _account_of,
                    cast("list[dict[str, Any]]", self.listed.get("accounts") or []),
                )
                if not cli or one.cli == cli
            ),
            key=lambda one: (one.cli, not one.name, one.name),
        )

    def find(self, cli: str, name: str) -> Provider | None:
        """The account of a CLI called that, or None."""
        return next(
            (one for one in self.accounts(cli) if one.name == name),
            None,
        )

    def ways(self, cli: str) -> tuple[Way, ...]:
        """Every way into a CLI, in the order it offers them."""
        return tuple(
            _way_of(way)
            for one in self._backends()
            if one.get("cli") == cli
            for way in cast("list[dict[str, Any]]", one.get("ways") or [])
        )

    def way(self, cli: str, name: str) -> Way | None:
        """The way into a CLI called that, or None for one it does not offer."""
        return next((one for one in self.ways(cli) if one.name == name), None)


def kept(daemon: str) -> Kept:
    """Asks one daemon for every account it keeps, and which CLIs its machine has.

    Blocking: asked off the event loop, once, before the sheet that reads it is put up.

    Args:
      daemon: The daemon, by name.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it.
    """
    with _session(daemon) as session:
        listed = cast(
            "dict[str, Any]",
            session.call("accounts.list", {}, idem=None, seconds=_ASKING) or {},
        )
        found = cast(
            "dict[str, Any]",
            session.call("flows.backends", {}, idem=None, seconds=_ASKING) or {},
        )
    return Kept(listed, frozenset(cast("dict[str, Any]", found.get("clis") or {})))


def _sets(provider: Provider) -> str:
    """What one account says about itself on a row: the way it was made by, and what it sets.

    Args:
      provider: The account.

    Returns:
      The line, with the variables named and never a value in it -- this is drawn where
      somebody can read it, and a key on a screen is a key in a photograph.
    """
    variables = ", ".join(sorted(provider.env))
    made = t("made by {way}", way=provider.way)
    return f"{made}{_DOT}{variables}" if variables else made


def _drives(backend: str) -> type[AgentBase] | None:
    """What drives one backend, or None for a name nothing here drives.

    A CLI somebody added themselves is driven too -- by the one class that speaks the Agent
    Client Protocol -- so this asks what would build it rather than reading one table.

    Args:
      backend: The backend, by name.

    Returns:
      The agent class, or None.
    """
    try:
        return driver(backend)[0]
    except KeyError:
        return None


def _serving(cli: str, way: str, names: Iterable[str]) -> tuple[str, ...]:
    """Which other CLIs an account could be written down for, as the store would copy it.

    Facts about the CLIs rather than anything a daemon keeps: what each reads an account from
    is written down with it, and which of an account's variables a way keeps is the way's.

    Args:
      cli: The CLI the account is for.
      way: The way it is made by.
      names: The variables it sets, for a way that asks nothing in particular.

    Returns:
      The other CLIs, in the order they are listed, and none for one that cannot travel.
    """
    from hmz.coganchor import providers

    profile = backends.named(cli)
    if profile is None:
        return ()
    own = next(
        (one for one in profile.ways if one.name == way),
        None,
    )
    env = (
        dict.fromkeys(names, "_")
        if own is None
        else {one.env: "_" for one in own.asks if one.keep} | dict(own.sets)
    )
    return providers.serves(Provider(cli=cli, name="", way=way, env=env))


def _accounting(cli: str) -> Accounting:
    """How accounts of a CLI are made, as its harness driver says: every CLI's way for none."""
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(cli, harnessed.CanAccount)
    return packaged.accounting() if packaged is not None else Accounting()


class Made(NamedTuple):
    """What making an account came to.

    Attributes:
      provider: The account written down, or None where the walk was left without making one.
      status: What the way's own command exited with, or 0 for a way that runs nothing and
        for one nobody got as far as running.
      why: What went wrong, or "" where nothing did: before anything was written down where
        there is no account, or in running its way in where there is one.
      way_runs: Whether the way had a command of its own, which is what tells an account that
        was signed in from one that was only written down.
      copied: The other backends this account was written down for as well, which is nothing
        for one that could run nothing else and for one nobody asked to copy.
    """

    provider: Provider | None = None
    status: int = 0
    why: str = ""
    way_runs: bool = False
    copied: tuple[str, ...] = ()


async def made(host: App[None], cli: str = "", *, daemon: str = "") -> Made:
    """Asks for an account on the one form that makes one, and has the daemon write it down.

    Here rather than beside whatever asked for it, because both places that ask are here:
    the accounts page of `/settings`, which asks which CLI on the form, and the sheets an
    account is chosen on, which know the CLI already and would otherwise have to send
    somebody out of the question they are answering to answer it.

    What it runs is not asked here: that is a coding agent starting up, and whoever asked
    for the account says how that is going where they say things.

    Args:
      host: The interface, which is what the form is pushed onto and what hands the terminal
        over while a login owns it.
      cli: The backend the account is for, or "" to ask on the form.
      daemon: The daemon that keeps it, by name, or "" for this machine's.

    Returns:
      What came of it: the account, whether its way in exited badly, and what stopped it.
      All of them empty for a form that was left.
    """
    import asyncio

    at = daemon or LOCAL_DAEMON
    try:
        held = await asyncio.to_thread(kept, at)
    except _UNREACHED as why:
        return Made(why=str(why))
    signs = await host.push_screen_wait(Signing(held, cli))
    if signs is None:
        return Made()  # walked out of, which changes nothing
    return await signed(host, held, signs, daemon=at)


async def signed(host: App[None], held: Kept, signs: Signs, *, daemon: str) -> Made:
    """Has a daemon write down an account answered on its form, signing it in where it runs.

    Over its methods, where the way in is answers alone. One that runs the CLI's own sign-in
    owns a terminal while it runs, which only this machine has: the daemon says what to run
    and it is run here, where the daemon is this machine's, and said rather than done where
    it is not.

    Args:
      host: The interface, which hands the terminal over while a login owns it.
      held: What the daemon keeps, which the form was answered against.
      signs: What the form answered.
      daemon: The daemon that keeps it, by name.

    Returns:
      What came of it, as :func:`made` answers.
    """
    import asyncio

    way = held.way(signs.cli, signs.way)
    if way is None:  # the form steps through that backend's own, so there are none else
        return Made(
            why=t(
                "{way} is not a sign-in method for {cli}.", way=signs.way, cli=signs.cli
            )
        )
    one = Provider(
        cli=signs.cli,
        name=signs.name,
        way=signs.way,
        env=dict.fromkeys(signs.answers, _KEPT),
    )
    if way.argv:
        if daemon != LOCAL_DAEMON:
            return Made(why=t(_LOCAL_ONLY, what=signs.way))
        # A login is a browser opened, a code read out, a token exchanged: it owns the screen
        # while it runs, and there is nothing for an interface to draw over it.
        there, status, why = await signs_in(host, one, signs.answers)
        if not there:
            return Made(why=why)
        return Made(
            provider=one,
            status=status,
            why=why,
            way_runs=True,
            copied=() if status else await _copied(daemon, one, signs.also),
        )
    try:
        await asyncio.to_thread(
            _rpc,
            daemon,
            "accounts.create",
            {
                "cli": signs.cli,
                "name": signs.name,
                "way": signs.way,
                "answers": signs.answers,
            },
            writes=True,
        )
    except _UNREACHED as why:  # a name taken, or one that will not do
        return Made(why=str(why))
    return Made(provider=one, copied=await _copied(daemon, one, signs.also))


async def signs_in(
    host: App[None], one: Provider, answers: Mapping[str, str]
) -> tuple[bool, int, str]:
    """Signs an account of this machine's daemon in by its way's own command, here.

    The daemon makes the account where there is none, and says what its sign-in runs
    (`accounts.login`); this runs it on this terminal, handed over for as long as it owns it.

    Args:
      host: The interface holding the terminal.
      one: The account, by its CLI, its name and the way it is made by.
      answers: What its way was answered with now.

    Returns:
      Whether the account is there to have been signed in, what its command exited with, and
      why it went wrong where it did.
    """
    import asyncio
    import os

    try:
        said = await asyncio.to_thread(
            _rpc,
            LOCAL_DAEMON,
            "accounts.login",
            {
                "cli": one.cli,
                "name": one.name,
                "way": one.way,
                "answers": dict(answers),
            },
            writes=True,
        )
    except _UNREACHED as why:  # a name taken, an answer missing
        return False, 0, str(why)
    argv = [str(each) for each in cast("list[Any]", said.get("argv") or [])]
    env = {
        **os.environ,
        **{
            str(key): str(value)
            for key, value in cast("dict[str, Any]", said.get("env") or {}).items()
        },
    }
    try:
        with handed_over(host):
            status = _ran(argv, env, str(said.get("cwd") or "") or None)
    except OSError as why:  # the backend's own command is not on this machine
        return True, 127, f"{argv[0] if argv else one.way}: {why}"
    return True, status, ""


def _ran(argv: Sequence[str], env: Mapping[str, str], cwd: str | None) -> int:
    """Runs a command on this process's own terminal, and waits for it.

    A ctrl-c at the terminal is the command's: it reaches the whole group, and the interface
    waiting underneath is not what it was meant for.

    Returns:
      Its exit status, or 128 plus the signal that ended it.
    """
    import signal
    import subprocess

    started = subprocess.Popen(list(argv), env=dict(env), cwd=cwd)
    was = None
    if threading.current_thread() is threading.main_thread():
        with contextlib.suppress(OSError, ValueError):
            was = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        status = started.wait()
    finally:
        if was is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(signal.SIGINT, was)
    return 128 - status if status < 0 else status


async def _copied(daemon: str, one: Provider, among: Sequence[str]) -> tuple[str, ...]:
    """Has an account written down for the other backends it was asked to be, where each takes it.

    Args:
      daemon: The daemon that keeps it, by name.
      one: The account.
      among: The other backends it was switched on for, on the form it was made on.

    Returns:
      The ones it was written down for: a backend that will not take it is one it is not.
    """
    import asyncio

    copied: list[str] = []
    for cli in among:
        try:
            await asyncio.to_thread(
                _rpc,
                daemon,
                "accounts.copy",
                {"cli": one.cli, "name": one.name, "into": cli},
                writes=True,
            )
        except _UNREACHED:
            continue
        copied.append(cli)
    return tuple(copied)


async def asks(cli: str, name: str, *, daemon: str = "") -> tuple[int, str]:
    """Asks a new account's CLI what it runs, so that there is a list when one is asked for.

    Here rather than where an account is written down: what a backend runs is that account's
    and is found by starting that backend, which is a thing to do once an account exists and
    not a thing the store of them should be doing at all.

    Off the event loop, because it is a coding agent starting up.

    Args:
      cli: The backend the account is for.
      name: What the account is called.
      daemon: The daemon that keeps it, by name, or "" for this machine's.

    Returns:
      How many models it said it runs, and why it would not say where it would not -- which
      is a list to ask for again rather than an account that will not work.
    """
    import asyncio

    from rich.text import Text

    try:
        listed = await asyncio.to_thread(
            _rpc,
            daemon or LOCAL_DAEMON,
            "accounts.models",
            {"cli": cli, "name": name},
            writes=True,
        )
    except _UNREACHED as why:
        # As plain words: what a CLI says on its way out is often coloured for a terminal,
        # and escape codes read into markup are markup nobody wrote.
        return 0, Text.from_ansi(str(why)).plain.strip() or type(why).__name__
    for each in cast("list[dict[str, Any]]", listed.get("accounts") or []):
        if each.get("cli") == cli and each.get("name") == name:
            return len(each.get("models") or ()), ""
    return 0, ""


def _catalogued(
    said: Mapping[str, Any],
) -> dict[tuple[str, str], tuple[tuple[Model, ...], str]]:
    """What `flows.backends` says each account of each CLI runs, and when it was asked.

    Args:
      said: What it answered.

    Returns:
      By CLI and account -- "" for the machine's own -- the models, and when the CLI was
      last asked, "" for never.
    """
    found: dict[tuple[str, str], tuple[tuple[Model, ...], str]] = {}
    for cli, held in cast("dict[str, Any]", said.get("clis") or {}).items():
        profile = backends.named(cli)
        swarms = profile.swarms if profile is not None else False
        accounts: object = cast("dict[str, Any]", held or {}).get("accounts")
        for one in cast("list[dict[str, Any]]", accounts or []):
            found[cli, str(one.get("name") or "")] = (
                tuple(
                    Model(
                        str(model.get("name") or ""),
                        tuple(str(effort) for effort in model.get("efforts") or ()),
                        swarms,
                    )
                    for model in cast("list[dict[str, Any]]", one.get("models") or [])
                ),
                str(one.get("asked") or ""),
            )
    return found


def catalogued() -> dict[tuple[str, str], tuple[tuple[Model, ...], str]]:
    """What this machine's daemon says each account of each installed CLI runs.

    Blocking: asked off the event loop. Nothing at all for a daemon that was not reached.

    Returns:
      As :func:`_catalogued` reads it.
    """
    try:
        said = cast("dict[str, Any]", _rpc(LOCAL_DAEMON, "flows.backends") or {})
    except _UNREACHED:
        return {}
    return _catalogued(said)


async def _asked_models(cli: str, name: str) -> tuple[Model, ...]:
    """Asks a CLI what it runs as one account of this machine, and reads back what it said.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached, or the
        CLI would not say, saying why.
    """
    import asyncio

    await asyncio.to_thread(
        _rpc, LOCAL_DAEMON, "accounts.models", {"cli": cli, "name": name}, writes=True
    )
    found = await asyncio.to_thread(catalogued)
    return found.get((cli, name), ((), ""))[0]


@contextlib.contextmanager
def handed_over(host: App[None]) -> Generator[None]:
    """Gives the terminal away for as long as something else needs to own it.

    Where there is one to give: a driver that cannot be suspended is one nobody is watching --
    a test, a web terminal -- and what was going to run still has to run.

    Args:
      host: The interface holding the terminal.
    """
    from textual.app import SuspendNotSupported

    try:
        with host.suspend():
            yield
    except SuspendNotSupported:
        yield


class Signs(NamedTuple):
    """What an account is to be made out of, as the form it is asked on answers.

    Attributes:
      name: What the account is called, which is what an agent is configured with.
      answers: What each question was answered with, by the variable that answer becomes.
      cli: The backend it is for.
      way: The way in it is made by, by name.
      also: The other backends it is to be written down for as well, in the order shown.
    """

    name: str
    answers: dict[str, str]
    cli: str = ""
    way: str = ""
    also: tuple[str, ...] = ()


#: The rows of the form an account is made on that are not what its way asks, by the id each
#: is put up under. Lower case, where every variable a way asks for is upper, so that no
#: question a backend puts can be taken for one of them.
_BY = "way"
_CALLED = "name"
#: The row a way that asks nothing in particular is answered in, and the question on it. Its
#: own id rather than a variable's, since what is typed here is the variables themselves.
_TYPED = " "
_TYPED_ABOUT = t("environment variables, as NAME=VALUE, one per line")
#: What each row asking whether to write the account down for another backend as well is put
#: up under, in front of that backend's name.
_ALSO = "also:"


class Signing(Form[Signs]):
    """The one form an account is made on, corrected on, and signed in again from.

    Making one is one form rather than a walk of five: which CLI and which way in are rows
    stepped where they stand, the name is written for you -- the way in, unless something is
    already called that -- and what the way asks is under them, then which other backends to
    write it down for as well, switched on for the ones installed here. So the one question
    somebody came with, the key, is the one thing there is to type, and where the cursor goes
    once the way in is chosen.

    Correcting one asks what its way asks again, and signing one in again asks only what its
    way still needs; neither asks for its CLI, its way or its name, which it has. A secret is
    drawn as bullets and never shown back -- it is on its way into a credential store, and a
    screen is somewhere it can be read off -- so a secret left blank while correcting keeps
    the one it has rather than being taken for the answer.
    """

    def __init__(
        self,
        kept: Kept,
        cli: str = "",
        way: Way | None = None,
        name: str = "",
        held: Mapping[str, str] | None = None,
        *,
        copies: bool = True,
    ) -> None:
        """Initializes the answering.

        Args:
          kept: What the daemon the account is kept by keeps, read before the form is put
            up: its CLIs, the ways into each, and the accounts it has already.
          cli: The backend this account is for, or "" to ask which on the form.
          way: The way in it is being made by, for one that already has one -- one being
            corrected or signed in again -- or None to ask which on the form.
          name: What it is called already, for one that has a name.
          held: What that account holds now, for one being corrected rather than made. A
            secret among them is not read back on to the screen.
          copies: Whether to ask which other backends to write it down for as well, which
            signing one in again does not.
        """
        super().__init__()
        self._kept = kept
        self._making = way is None
        self._fixed = bool(cli)
        self._name = name
        self._held = dict(held or {})
        self._copies = copies
        #: What is installed where the account is kept.
        self._here = kept.here
        names = kept.clis()
        #: The backends a new account could be for, the ones installed here first.
        self._clis = [one for one in names if one in self._here] + [
            one for one in names if one not in self._here
        ]
        #: Every name an account is kept under already, on any backend: a name taken
        #: nowhere is one a copy lands under without writing over anything.
        self._taken = frozenset(one.name for one in kept.accounts())
        #: Which other backends an account could go to, by what decides it: worked out once
        #: for each, since the form is redrawn per keystroke.
        self._serves: dict[tuple[str, str, tuple[str, ...]], tuple[str, ...]] = {}
        cli = cli or (self._clis[0] if self._clis else "")
        self._typed_in = {_CLI: cli, _BY: way.name if way else ""}
        if not way:
            ways = kept.ways(cli)
            self._typed_in[_BY] = ways[0].name if ways else ""
        self._defaults()
        # And what the account being corrected holds, less its secrets: only what may be
        # read back. Correcting one is then a matter of the row that is wrong.
        asked = {one.env: one for one in way.asks} if way else {}
        self._typed_in |= {
            where: value
            for where, value in self._held.items()
            if where in asked and not asked[where].secret and value != _KEPT
        }

    def _keeps(self, env: str, *, secret: bool) -> bool:
        """Whether a row left blank keeps what the account holds, rather than being asked.

        A secret, which is never drawn back; and any variable a daemon handed over by name
        alone, whose value there is nothing to draw back of.
        """
        held = self._held.get(env, "")
        return not self._making and bool(held) and (secret or held == _KEPT)

    def _cli(self) -> str:
        """The backend the account is for, as the form now says."""
        return self._typed_in.get(_CLI, "")

    def _way(self) -> Way | None:
        """The way in it is made by, as the form now says."""
        return self._kept.way(self._cli(), self._typed_in.get(_BY, ""))

    def _defaults(self) -> None:
        """Answers what has an answer nobody need be asked for, as the way in now stands.

        A question a way answers itself -- a region that is usually right -- and the name,
        which is the way in unless something is already called that. Neither is written over
        once somebody has typed into it.
        """
        way = self._way()
        if way is None:
            return
        for one in way.asks:
            if one.fixed and one.env not in self._typed_in:
                self._typed_in[one.env] = one.fixed
                self._fresh.add(one.env)
        if not self._making:
            return
        if self._typed_in.get(_CALLED, "") and _CALLED not in self._fresh:
            return  # written by somebody, which is theirs
        base, count = way.name, 1
        while (named := base if count == 1 else f"{base}-{count}") in self._taken:
            count += 1
        self._typed_in[_CALLED] = named
        self._fresh.add(_CALLED)

    def _among(self) -> list[str]:
        """The other backends this account could be written down for, as it now stands.

        What it will hold, by name, whether or not it has been typed yet: the rows asking
        about the other backends must not come and go under the typing. Only the ones the
        daemon keeping it drives.
        """
        way = self._way()
        if not self._copies or way is None:
            return []
        names: tuple[str, ...] = ()
        if not way.asks and not way.argv:
            try:
                typed = variables_of(self._typed_in.get(_TYPED, ""))
            except ValueError:
                typed = {}
            # Left blank while correcting, it keeps what it holds, and goes where that goes.
            names = tuple(typed or self._held)
        decides = (self._cli(), way.name, names)
        if decides not in self._serves:
            self._serves[decides] = _serving(*decides)
        clis = self._kept.clis()
        return [one for one in self._serves[decides] if one in clis]

    def _also(self, cli: str) -> bool:
        """Whether the account is to be written down for another backend as well.

        What was switched, or else where it starts: on for a backend installed here, for an
        account being made -- those are the ones an agent could be run on tomorrow -- and on
        for one already holding a copy of it, for one being corrected, since a key rotated is
        a key rotated everywhere it was copied to.
        """
        said = self._typed_in.get(f"{_ALSO}{cli}")
        if said:
            return said == _YES
        if self._making:
            return cli in self._here
        return self._kept.find(cli, self._name) is not None

    def asked(self) -> list[Question]:
        """Which CLI and way, its name, what its way asks, and where else it goes."""
        way = self._way()
        cli = self._cli()
        rows: list[Question] = []
        if self._making:
            if not self._fixed:
                rows.append(
                    Question(
                        _CLI,
                        t("CLI"),
                        t("Installed") if cli in self._here else t("Not installed"),
                        kind=_STEPS,
                    )
                )
            rows.append(
                Question(
                    _BY,
                    t("Sign-in method"),
                    _worded(way.about) if way else "",
                    kind=_STEPS,
                )
            )
            rows.append(
                Question(
                    _CALLED,
                    t("Name"),
                    t("what the account is called, which an agent is given it by"),
                    needed=not self._typed_in.get(_CALLED, "").strip(),
                )
            )
        if way is None:
            return rows
        for one in way.asks:
            keeps = self._keeps(one.env, secret=one.secret)
            rows.append(
                Question(
                    one.env,
                    one.env,
                    f"{_worded(one.about)}{_DOT}{t('Left empty, kept as it is')}"
                    if keeps
                    else _worded(one.about),
                    secret=one.secret,
                    needed=not self._typed_in.get(one.env)
                    and not one.fixed
                    and not keeps,
                )
            )
        if not way.asks and not way.argv:
            # A way that asks nothing in particular is asked for everything at once: the way
            # every backend has is variables of its own, and which ones they are is the
            # answer rather than the question.
            rows.append(
                Question(
                    _TYPED,
                    t("Variables"),
                    t(_TYPED_ABOUT),
                    secret=True,
                    needed=self._making and not self._typed_in.get(_TYPED, "").strip(),
                )
            )
        name = self._name or self._typed_in.get(_CALLED, "")
        for other in self._among():
            about = t("Installed") if other in self._here else t("Not installed")
            if self._making and name and self._kept.find(other, name) is not None:
                about += _DOT + t("overwrites {account}", account=f"{other}/{name}")
            rows.append(
                Question(
                    f"{_ALSO}{other}", t("Also for {cli}", cli=other), about, _STEPS
                )
            )
        return rows

    def shown(self, one: Question) -> str:
        """What a row holds, and on or off for whether it is written down elsewhere too."""
        if one.held.startswith(_ALSO):
            return _YES if self._also(one.held.removeprefix(_ALSO)) else _NO
        return super().shown(one)

    def choices(self, held: str) -> Sequence[str]:
        """The CLIs there are, the ways into the one chosen, and a switch apiece for the rest."""
        if held == _CLI:
            return self._clis
        if held == _BY:
            return [one.name for one in self._kept.ways(self._cli())]
        if held.startswith(_ALSO):
            return (_YES, _NO)
        return ()

    def stepped(self, held: str) -> None:
        """Lets go of what belonged to the CLI or the way in before it moved.

        Args:
          held: The row that moved: a switch for another backend moves nothing else.
        """
        if held.startswith(_ALSO):
            return
        if held == _CLI:
            ways = self._kept.ways(self._cli())
            self._typed_in[_BY] = ways[0].name if ways else ""
        # Which others it goes to is asked again of what it now is.
        for one in [key for key in self._typed_in if key.startswith(_ALSO)]:
            del self._typed_in[one]
        self._defaults()

    def lines(self, held: str) -> bool:
        """The one row that takes a list, a line apiece: variables of your own."""
        return held == _TYPED

    def done_about(self) -> str:
        """What answering it does, which is written down, run, and copied."""
        way = self._way()
        cli = self._cli()
        named = f"{cli}/{self._name or self._typed_in.get(_CALLED, '').strip()}"
        if self._making:
            said = [t("adds the account {account}", account=named)]
        elif self._copies:
            said = [
                t(
                    "updates the account {account} once /settings is saved",
                    account=named,
                )
            ]
        else:
            said = [t("signs the account {account} in again", account=named)]
        if way is not None and way.argv:
            said.append(t("runs the CLI's own sign-in in the terminal"))
        elsewhere = [other for other in self._among() if self._also(other)]
        if elsewhere:
            said.append(t("also for {clis}", clis=", ".join(elsewhere)))
        return _DOT.join(said)

    def note(self) -> str:
        """What to say about a CLI that is not installed here, where one is being made."""
        cli = self._cli()
        if not self._making or not cli or cli in self._here:
            return ""
        way = self._way()
        if way is not None and way.argv:
            return t(
                "{cli} is not installed, and this method has to run its own sign-in",
                cli=escape(cli),
            )
        return t(
            "{cli} is not installed; install it to use this account", cli=escape(cli)
        )

    def _ask(self) -> None:
        """Says what is being made, corrected or signed in, and puts the questions up."""
        cli = escape(self._cli())
        named = f"{cli}/{escape(self._name)}"
        self.query_one("#asked", Label).update(
            (t("New {cli} account", cli=cli) if self._fixed else t("New account"))
            if self._making
            else t("Edit {cli} · {name}", cli=cli, name=escape(self._name))
            if self._copies
            else t("Sign {account} in again", account=named)
        )
        self.query_one("#about", Label).update(
            (
                t(
                    "A saved sign-in for one CLI, kept separate from "
                    "the CLI's own and from other accounts. Secrets "
                    "are masked and never shown."
                )
            )
            if self._making
            else (
                t(
                    "What the account sets. Secrets are never shown, "
                    "so leave one blank to keep it as it is."
                )
            )
            if self._copies
            else t("What this sign-in method asks for.")
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the account, once everything its way in needs has been said.

        What is missing is said where it was typed rather than raised at whoever opened the
        form: a question left blank is a question to answer, and this is where it happens.
        """
        way = self._way()
        cli = self._cli()
        if way is None:
            self._wrong = t(
                "{way} is not a sign-in method for {cli}.",
                way=self._typed_in.get(_BY, ""),
                cli=cli,
            )
            self._fill()
            return
        name = (self._name or self._typed_in.get(_CALLED, "")).strip()
        if why := name_refused(name):
            self._wrong = why
            self._fill()
            return
        answers = {
            one.env: value
            for one in way.asks
            # A secret left blank keeps the one it has: it is never drawn back to be kept.
            if (
                value := self._typed_in.get(one.env, "")
                or (
                    self._held.get(one.env, "")
                    if self._keeps(one.env, secret=one.secret)
                    else ""
                )
            )
        }
        # Only for the way that asks for them: what was typed there before the way was
        # stepped on is on no row of the form now, and nothing on no row is written down.
        typed = not way.asks and not way.argv
        try:
            if typed and (said := self._typed_in.get(_TYPED, "").strip()):
                # Read here rather than where the account is made, so that a line that is not
                # a variable is said on the row it was typed on.
                answers |= variables_of(said.replace("\r", "\n"))
            elif typed and not self._making:
                answers |= self._held  # left blank, so kept as they were
        except ValueError as why:
            self._wrong = str(why)
            self._fill()
            return
        if self._making and self._kept.find(cli, name) is not None:
            self._wrong = t(
                "{cli} already has an account named {name}; edit "
                "that one from its row, or pick another name.",
                cli=cli,
                name=name,
            )
            self._fill()
            return
        if still := unanswered(way, answers):
            self._wrong = t("{what} still has to be filled in.", what=still[0])
            self._fill()
            return
        if not answers and not way.argv:
            self._wrong = t("There are no credentials yet; fill them in to sign in.")
            self._fill()
            return
        self.dismiss(
            Signs(
                name,
                answers,
                cli,
                way.name,
                tuple(other for other in self._among() if self._also(other)),
            )
        )


#: The account an agent runs as when nobody has chosen one, which is always the first row it
#: is chosen from: the machine is signed in already, and that is what an agent nobody was
#: asked about has always run as.
_LOCAL = t("Local")

#: The id the CLI is put up under, on an agent's sheet and on the form an account is made on.
_CLI = "cli"


#: What can be done to one account, which is what enter opens rather than what a row of
#: letter keys does. Each of these is a question about the account under the cursor, and a
#: menu of them is a menu; keys nobody can see are keys nobody presses. Being rid of one is
#: the button under them -- see :data:`hmz.tui.pick.marks._TAKES_AWAY`.
_CORRECTS, _SIGNS_IN = "corrects", "signs-in"
