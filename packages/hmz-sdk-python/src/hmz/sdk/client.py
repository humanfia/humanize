"""One JSON-RPC session with one daemon, and one with each daemon of another machine.

The client is the one every frontend holds (:class:`hmz.reach.daemons.Client`, what the registry
of other machines' daemons hands out too): this adds only reaching this machine's daemon,
which starting it where none runs is the daemon layer's to do,
reaching another machine's by the name that registry keeps it under, and the families of
:mod:`hmz.sdk.families`, each the typed calls of one group of methods.

:class:`Remotes` holds one session to each daemon of another machine, reached as it is first
asked for, and hands out clients of them.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Literal

from hmz.sdk._internal.reach.daemons import Client as Session

if TYPE_CHECKING:
    import socket
    from collections.abc import Callable

    from .families.accounts import Accounts
    from .families.aichan import AiChan
    from .families.backups import Backups
    from .families.btw import SideQuestions
    from .families.chats import Chats
    from .families.envdrivers import EnvDrivers
    from .families.envs import Envs
    from .families.epics import Epics
    from .families.files import Files
    from .families.flows import Flows
    from .families.flowverses import Flowverses
    from .families.harnessdrivers import HarnessDrivers
    from .families.harnesses import Harnesses
    from .families.hosts import Hosts
    from .families.machines import Machines
    from .families.notices import Notices
    from .families.nous import Nous
    from .families.paths import Paths
    from .families.runs import Runs
    from .families.runtimes import Runtimes
    from .families.secrets import Secrets
    from .families.settings import Settings
    from .families.workspaces import Workspaces

__all__ = ["Client", "Remotes"]

#: How long is waited before a daemon on its way up is asked for again.
_AGAIN = 0.2


def _listens(start: Callable[[float], object], seconds: float) -> None:
    """Starts this machine's daemon until one listens, for as long as one is given to.

    A daemon that is going holds the machine until its process ends, and none started meanwhile
    can: started again until one is up, or its patience is spent.

    Args:
      start: What starts this machine's daemon where none listens, given so long to come up.
      seconds: How long it is given in all.

    Raises:
      OSError: If none came up in time, as the last start said; at once where a daemon of
        another release, or another user's, holds the machine.
    """
    import errno
    import time

    from hmz.sdk._internal import where

    ending = time.monotonic() + seconds
    while True:
        try:
            start(seconds)
        except where.NotOurs:
            raise
        except OSError as why:
            if why.errno == errno.EADDRINUSE or time.monotonic() > ending:
                raise
            time.sleep(_AGAIN)
            continue
        return


class Client(Session):
    """One session with one daemon; a context manager, closed to end it."""

    @classmethod
    def local(
        cls,
        *,
        name: str = "",
        kind: Literal["sdk", "cli", "tui", "web", "ai-chan"] = "sdk",
        newest: bool = False,
        start: bool = True,
        seconds: float = 10.0,
    ) -> Client:
        """A session with this machine's daemon over `unix:`, started where none runs.

        One that goes as it is reached -- found and then gone, or closing as hello is said, as
        an idle daemon does -- is reached once more, once a daemon listens again.

        Ai-chan (`kind` `ai-chan`) reaches it over the scoped link `HUMANIZE_AICHAN_LINK`
        names instead, and starts no daemon.

        Args:
          name: What this client is called, "" for this machine's host name.
          kind: What it is: `sdk`, `cli`, `tui`, `web`, `ai-chan`.
          newest: Whether hello asks the daemon to learn the newest release first, where it
            never did, so that `newer` says which is: a few seconds at most.
          start: Whether one is started where none runs; else the one that runs is reached, or
            nothing is.
          seconds: How long the daemon is given to answer, and one started to come up.

        Raises:
          OSError: If the daemon cannot be reached or started, or speaks another protocol --
            `EADDRINUSE`, saying so -- and, for `ai-chan`, where no scoped link is named.
        """
        from hmz.sdk._internal.rpc.pipe import SocketPipe

        def said(one: socket.socket) -> Client:
            one.settimeout(None)
            return cls.over(
                SocketPipe(one, trusted=True),
                name=name,
                kind=kind,
                newest=newest,
                seconds=seconds,
            )

        if kind == "ai-chan":
            from hmz.sdk._internal.reach.unix import linked

            return said(linked())
        from hmz.sdk._internal import where

        if start:
            from hmz.sdk._internal.reach import local

            local.start(seconds)
            try:
                return said(where.connects(where.at(), seconds))
            except (ConnectionResetError, ConnectionRefusedError, FileNotFoundError):
                # Gone as it was reached: found and then closed, or closing as this said
                # hello. Once more, once a daemon listens again -- the one that went having
                # let go of the machine, or one another client started in its place.
                _listens(local.start, seconds)
        return said(where.connects(where.at(), seconds))

    #: What reached the daemon of a client made by :meth:`named`, closed with it.
    _remotes: Remotes | None = None

    #: Why the `hmz` on the machine of a client made by :meth:`named` is not this one's, as it
    #: was reached; "" where it is, and of every other client.
    standing: str = ""

    @classmethod
    def named(
        cls,
        name: str,
        *,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
        install: bool = False,
        update: bool = True,
    ) -> Client:
        """A session with another machine's daemon, by the name the registry keeps it under.

        Reached over its routes as :class:`Remotes` reaches it, and let go of whole when the
        client is closed. A daemon being reached or brought to this version is waited for,
        until it is up or has failed.

        Args:
          name: What the daemon is written down as.
          kind: What this client is: `sdk`, `cli`, `tui`, `web`.
          install: Whether `hmz` is installed on a machine that has none.
          update: Whether an `hmz` of another version there is replaced with this one's,
            where nothing runs under it. Where not, :attr:`standing` says which is there.

        Raises:
          LookupError: If no daemon is written down by that name.
          OSError: If it cannot be reached, saying how it stands -- `EADDRINUSE` where it
            speaks another protocol.
        """
        import errno
        import time

        from hmz.sdk._internal.reach.daemons import (
            CONNECTING,
            INSTALLING,
            Daemons,
            Unreached,
        )
        from hmz.sdk._internal.rpc import Code

        remotes = Daemons().remotes(install=install, update=update, kind=kind)
        try:
            while True:
                try:
                    made = remotes.client(name)
                    break
                except Unreached as why:
                    # Still on its way: closing now would stop what is bringing it up.
                    if why.seen.get("state") not in (CONNECTING, INSTALLING):
                        failed = ConnectionError(str(why))
                        if why.status == Code.PROTOCOL_MISMATCH:
                            failed.errno = errno.EADDRINUSE
                        raise failed from why
                    time.sleep(_AGAIN)
        except BaseException:
            remotes.close()
            raise
        made._remotes = remotes  # noqa: SLF001 -- this class's own, of one it had made
        made.standing = remotes.state(name)["detail"]
        return made

    def close(self) -> None:
        """Lets go of the session; every epic goes on."""
        super().close()
        remotes, self._remotes = self._remotes, None
        if remotes is not None:
            remotes.close()

    @functools.cached_property
    def chats(self) -> Chats:
        """Chats and harness sessions (`chat.*`)."""
        from .families.chats import Chats

        return Chats(self)

    @functools.cached_property
    def epics(self) -> Epics:
        """An epic of a host, as a frontend of it (`epic.*`)."""
        from .families.epics import Epics

        return Epics(self)

    @functools.cached_property
    def hosts(self) -> Hosts:
        """The hosts epics and chats are held in (`hosts.*`)."""
        from .families.hosts import Hosts

        return Hosts(self)

    @functools.cached_property
    def runs(self) -> Runs:
        """Recorded epics (`runs.*`)."""
        from .families.runs import Runs

        return Runs(self)

    @functools.cached_property
    def backups(self) -> Backups:
        """Backup targets (`backups.*`)."""
        from .families.backups import Backups

        return Backups(self)

    @functools.cached_property
    def files(self) -> Files:
        """File handles (`files.*`)."""
        from .families.files import Files

        return Files(self)

    @functools.cached_property
    def envs(self) -> Envs:
        """A host's environments (`env.*`, `hosts.env.*`)."""
        from .families.envs import Envs

        return Envs(self)

    @functools.cached_property
    def flows(self) -> Flows:
        """Flows (`flows.*`)."""
        from .families.flows import Flows

        return Flows(self)

    @functools.cached_property
    def flowverses(self) -> Flowverses:
        """Flowverses (`flowverses.*`)."""
        from .families.flowverses import Flowverses

        return Flowverses(self)

    @functools.cached_property
    def envdrivers(self) -> EnvDrivers:
        """Env drivers (`envdrivers.*`)."""
        from .families.envdrivers import EnvDrivers

        return EnvDrivers(self)

    @functools.cached_property
    def workspaces(self) -> Workspaces:
        """Workspaces (`workspaces.*`)."""
        from .families.workspaces import Workspaces

        return Workspaces(self)

    @functools.cached_property
    def paths(self) -> Paths:
        """The daemon machine's directories (`paths.*`)."""
        from .families.paths import Paths

        return Paths(self)

    @functools.cached_property
    def settings(self) -> Settings:
        """Settings (`settings.*`)."""
        from .families.settings import Settings

        return Settings(self)

    @functools.cached_property
    def accounts(self) -> Accounts:
        """Accounts (`accounts.*`)."""
        from .families.accounts import Accounts

        return Accounts(self)

    @functools.cached_property
    def nous(self) -> Nous:
        """Nous (`nous.*`)."""
        from .families.nous import Nous

        return Nous(self)

    @functools.cached_property
    def harnesses(self) -> Harnesses:
        """The harnesses of the daemon's machine (`harnesses.*`)."""
        from .families.harnesses import Harnesses

        return Harnesses(self)

    @functools.cached_property
    def harnessdrivers(self) -> HarnessDrivers:
        """Harness drivers (`harnessdrivers.*`)."""
        from .families.harnessdrivers import HarnessDrivers

        return HarnessDrivers(self)

    @functools.cached_property
    def machines(self) -> Machines:
        """Machines (`machines.*`)."""
        from .families.machines import Machines

        return Machines(self)

    @functools.cached_property
    def runtimes(self) -> Runtimes:
        """Runtimes (`runtimes.*`)."""
        from .families.runtimes import Runtimes

        return Runtimes(self)

    @functools.cached_property
    def secrets(self) -> Secrets:
        """The named secrets the daemon lets clients in by (`secrets.*`)."""
        from .families.secrets import Secrets

        return Secrets(self)

    @functools.cached_property
    def btw(self) -> SideQuestions:
        """Side questions (`btw.*`)."""
        from .families.btw import SideQuestions

        return SideQuestions(self)

    @functools.cached_property
    def aichan(self) -> AiChan:
        """Ai-chan's conversations (`aichan.*`)."""
        from .families.aichan import AiChan

        return AiChan(self)

    @functools.cached_property
    def notices(self) -> Notices:
        """Notices (`notices.*`)."""
        from .families.notices import Notices

        return Notices(self)


class Remotes:
    """The daemons of other machines, each reached as it is first asked for.

    One session to each, which every client of it shares, reached again wherever it is lost
    (:class:`hmz.reach.daemons.Remotes`, which does it).

    Args:
      install: What is done where a machine has no `hmz`: `False` puts nothing there, `True`
        installs it, and `None` has the daemon `asking` until :meth:`answer`.
      update: Whether an `hmz` of another version there is replaced with this one's.
      kind: What whoever reaches them is, as each session's `session.hello` says it.
    """

    def __init__(
        self,
        *,
        install: bool | None = False,
        update: bool = True,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
    ) -> None:
        from hmz.sdk._internal.reach.daemons import Remotes as Reached

        self._reached = Reached(install=install, replace=update, kind=kind)

    def state(self, name: str) -> dict[str, str]:
        """How a daemon stands, `{state, detail, version}`.

        Its state is `idle`, `connecting`, `asking`, `installing`, `up` or `failed`; that of
        `local` is always `up`.
        """
        return self._reached.state(name)

    def connect(self, name: str) -> dict[str, str]:
        """Starts reaching a daemon, at once where it had failed, and returns its `state`.

        Raises:
          LookupError: If no daemon is written down by that name.
          RuntimeError: If these were closed.
        """
        return self._reached.connect(name)

    def answer(
        self,
        name: str,
        install: bool,  # noqa: FBT001 -- the answer is one
    ) -> dict[str, str]:
        """Answers a daemon that is `asking`, and returns its `state`.

        A yes is kept until these are closed or its routes change; a no fails it until
        :meth:`connect`. A daemon that is not asking is left as it is.
        """
        return self._reached.answer(name, install)

    def client(self, name: str) -> Client:
        """A client of the one session to a daemon, reached first; closing it keeps the session.

        Raises:
          LookupError: If no daemon is written down by that name.
          RuntimeError: If it is not up within 30 seconds, is `asking`, or failed.
        """
        return self._reached.client(name, Client, installing=True)

    def close(self) -> None:
        """Ends every session, and every process started for one."""
        self._reached.close()
