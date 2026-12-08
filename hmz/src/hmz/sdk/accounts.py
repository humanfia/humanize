"""The accounts an agent is run as, asked of this machine's daemon, as a program of the SDK does.

:class:`Accounts` is what `Hmz().accounts` is: every member a call of `accounts.*` or
`flows.backends`, or what can be worked out from what they answered, and nothing read off
this machine's disk in the calling process. An account is handed as the daemon lists it -- the
names of the variables it sets, never what they hold -- so a program can list, make, correct,
copy and remove accounts without being handed a credential, and a credential it gives is held
by the daemon from then on.
"""

from __future__ import annotations

import contextlib
import datetime
import os
from typing import TYPE_CHECKING

from hmz.model import Refused

from .families.accounts import Account
from .families.flows import Model

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .client import Client
    from .families.accounts import Listing, Way

__all__ = ["Accounts"]

#: The code a daemon says an account it has not got with.
_MISSING = 404

#: The code a daemon says a harness that would not say what it runs with.
_SILENT = 502

#: How long what a harness said it runs is taken as what it runs: what the daemon asks again.
_STALE = datetime.timedelta(days=7)


def _local() -> Client:
    """A session with this machine's daemon, started where none runs."""
    from .client import Client

    return Client.local(kind="sdk")


class Accounts:
    """Every account this machine's daemon holds, the ways into each harness, and its models."""

    #: The heading the ways in through the local LiteLLM gateway are listed under.
    GATEWAY = "LiteLLM"

    def _listing(self) -> Listing:
        with _local() as client:
            return client.accounts.list()

    def all(self, cli: str = "") -> list[Account]:
        """Every account somebody made, or one harness's, by harness and then by name.

        Args:
          cli: The harness, or "" for every one.
        """
        return sorted(
            (
                one
                for one in self._listing().accounts
                if one.name and (not cli or one.cli == cli)
            ),
            key=lambda one: (one.cli, one.name),
        )

    def ways(self, cli: str) -> tuple[Way, ...]:
        """How a harness can be signed into, in the order it offers them; `()` for none."""
        backend = self._listing().backend(cli)
        return backend.ways if backend is not None else ()

    def wants(self, cli: str) -> str:
        """The line adding the `litellm` extra where the gateway's ways wait on it, else ""."""
        backend = self._listing().backend(cli)
        return backend.wants if backend is not None else ""

    def way(self, cli: str, name: str) -> Way | None:
        """The way into a harness called that, or None."""
        backend = self._listing().backend(cli)
        return backend.way(name) if backend is not None else None

    def find(self, cli: str, name: str) -> Account | None:
        """The account of a harness called that, or None.

        Args:
          cli: The harness.
          name: What the account is called, or "" for what the daemon's machine is signed
            into already: an account of every harness the daemon drives, which nobody made.
        """
        listing = self._listing()
        found = listing.account(cli, name)
        if found is not None or name or listing.backend(cli) is None:
            return found
        models, asked = _catalogue(cli, "")
        return Account(
            cli=cli,
            name="",
            way="",
            sets=(),
            made="",
            models=tuple(one.name for one in models),
            asked=asked,
            serves=(),
        )

    def make(
        self,
        cli: str,
        name: str,
        way: Way | str,
        answers: Mapping[str, str] | None = None,
    ) -> Account:
        """Has the daemon make an account out of what a way in was answered with.

        Args:
          cli: The harness it is for.
          name: What to call it.
          way: The way in it is made by, or its name: one that runs no sign-in of the
            harness's own, which needs a terminal.
          answers: What each variable the way asks is, by the variable's name.

        Raises:
          hmz.sdk.Refused: For an unknown way, one that needs a terminal, a variable left
            unanswered, an invalid name, or a name taken.
        """
        named = way if isinstance(way, str) else way.name
        with _local() as client:
            listing = client.accounts.create(cli, name, named, answers)
        return _held(listing, cli, name)

    def correct(
        self, cli: str, name: str, answers: Mapping[str, str] | None = None
    ) -> Account:
        """Has the daemon write an account again, every variable not answered keeping its value.

        Args:
          cli: The harness it is for.
          name: What it is called.
          answers: What changes, by the variable's name.

        Raises:
          hmz.sdk.Refused: For no such account, a variable its way does not ask, and a way
            that needs a terminal.
        """
        with _local() as client:
            listing = client.accounts.correct(cli, name, answers)
        return _held(listing, cli, name)

    def sign_in(
        self,
        provider: Account,
        way: Way | str,
        answers: Mapping[str, str] | None = None,
    ) -> int:
        """Signs an account in by its harness's own sign-in, on this process's terminal.

        The daemon makes the account where there is none of that name, and says what its
        sign-in runs (`accounts.login`); that runs here, on the daemon's machine, with this
        process's three streams, for as long as it takes -- a browser opened, a code read
        out. A ctrl-c at the terminal is the sign-in's.

        Args:
          provider: The account, by its harness and its name.
          way: The way in it is signed in by, or its name.
          answers: What each variable the way asks is, by the variable's name.

        Returns:
          What the sign-in exited with, 128 plus the signal that ended it, or 0 for a way
          that runs nothing of its own, which has nothing to sign in.

        Raises:
          hmz.sdk.Refused: For an unknown way, a variable left unanswered, an invalid name,
            or a name taken by an account made another way.
          OSError: If the daemon cannot be reached, or what the sign-in runs cannot start.
        """
        if not isinstance(way, str) and not way.terminal:
            return 0
        named = way if isinstance(way, str) else way.name
        with _local() as client:
            login = client.accounts.login(provider.cli, provider.name, named, answers)
        return _ran(login.argv, {**os.environ, **login.env}, login.cwd or None)

    def asks(self, way: Way, given: Mapping[str, str]) -> list[str]:
        """The variables of a way that `given` leaves unanswered and that have no fixed answer."""
        return [one.env for one in way.asks if not given.get(one.env) and not one.fixed]

    def serves(self, one: Account) -> tuple[str, ...]:
        """The other harnesses the account's credentials could run, as the daemon lists them."""
        found = self._listing().account(one.cli, one.name)
        return found.serves if found is not None else ()

    def copies(self, one: Account, cli: str) -> Account:
        """Has the daemon write the same account, under the same name, for another harness.

        Raises:
          hmz.sdk.Refused: If there is no such account, or that harness could not run it.
        """
        with _local() as client:
            listing = client.accounts.copy(one.cli, one.name, cli)
        return _held(listing, cli, one.name)

    def remove(self, cli: str, name: str) -> bool:
        """Has the daemon take an account away, credentials and all; whether there was one.

        Raises:
          hmz.sdk.Refused: For `name` "", the account the daemon's machine is signed into.
        """
        try:
            with _local() as client:
                client.accounts.remove(cli, name)
        except Refused as why:
            if why.code == _MISSING and name:
                return False
            raise
        return True

    def env(self, said: str) -> dict[str, str]:
        """`NAME=VALUE` lines, read as a mapping; blank lines and `#` lines are nothing.

        Raises:
          ValueError: For a line that is not a variable.
        """
        held: dict[str, str] = {}
        for line in said.splitlines():
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            name, sep, value = text.partition("=")
            if not sep or not name.strip():
                raise ValueError(f"{line!r} is not NAME=VALUE")
            held[name.strip()] = value.strip()
        return held

    def models(self, cli: str, provider: str = "") -> tuple[Model, ...]:
        """What a harness last said it runs as an account, `()` where it was never asked.

        Args:
          cli: The harness.
          provider: The account, or "" for what the daemon's machine is signed into.
        """
        return _catalogue(cli, provider)[0]

    def asked(self, cli: str, provider: str = "") -> str:
        """When a harness was last asked what it runs as an account, as ISO 8601; "" for never."""
        return _catalogue(cli, provider)[1]

    def stale(self, cli: str, provider: str = "") -> bool:
        """Whether `models` is to be asked again: never asked, or asked over a week ago."""
        try:
            when = datetime.datetime.strptime(
                self.asked(cli, provider), "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=datetime.UTC)
        except ValueError:
            return True
        return datetime.datetime.now(datetime.UTC) - when > _STALE

    def ask(
        self, cli: str, provider: str = "", seconds: float | None = None
    ) -> tuple[Model, ...]:
        """Has the daemon ask a harness what it runs as an account, and keep what it said.

        Args:
          cli: The harness.
          provider: The account, or "" for what the daemon's machine is signed into.
          seconds: How long the answer is waited for, or None for as long as it takes.

        Returns:
          What it said it runs: `()` for a harness that would not say, or did not within
          `seconds`.

        Raises:
          hmz.sdk.Refused: For no such account.
        """
        try:
            with _local() as client:
                client.accounts.models(cli, provider, wait=seconds)
        except TimeoutError:
            return ()
        except Refused as why:
            if why.code == _SILENT:
                return ()
            raise
        return self.models(cli, provider)


def _catalogue(cli: str, provider: str) -> tuple[tuple[Model, ...], str]:
    """What a harness last said it runs as an account, and when, in one session.

    `flows.backends` says it for a harness installed, efforts and all, and for the machine's
    own sign-in of one that could be; `accounts.list` names the models of any other.
    """
    with _local() as client:
        backends = client.flows.backends()
        held = backends.clis.get(cli, ())
        if (
            one := next((one for one in held if one.name == provider), None)
        ) is not None:
            return one.models, one.asked
        found = client.accounts.list().account(cli, provider)
    if cli in backends.installable and not provider:
        return backends.installable[cli], found.asked if found is not None else ""
    if found is None:
        return (), ""
    return tuple(Model(name, ()) for name in found.models), found.asked


def _ran(argv: Sequence[str], env: Mapping[str, str], cwd: str | None) -> int:
    """Runs a command with this process's own three streams, and waits for it.

    Returns:
      Its exit status, or 128 plus the signal that ended it.
    """
    import signal
    import subprocess
    import threading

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


def _held(listing: Listing, cli: str, name: str) -> Account:
    """The account a write the daemon answered left, which it lists as it lists every one."""
    found = listing.account(cli, name)
    if found is None:
        raise Refused(f"{cli} lists no account called {name} after writing it.")
    return found
