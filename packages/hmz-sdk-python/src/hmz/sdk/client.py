"""One JSON-RPC session with one daemon, as a program of the SDK holds it.

The client is the one every frontend holds (:class:`hmz.reach.daemons.Client`, what the registry
of other machines' daemons hands out too): this adds only reaching this machine's daemon,
which starting it where none runs is the daemon layer's to do,
reaching another machine's by the name that registry keeps it under, and the families of
:mod:`hmz.sdk.families`, each the typed calls of one group of methods.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING

from hmz.sdk._internal.reach.daemons import Client as Session

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk._internal.reach.daemons import Remotes
    from hmz.sdk._internal.rpc import Kind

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

__all__ = ["Client"]

#: How long this machine's daemon is given to take the session.
_PATIENCE = 10.0

#: How long is waited before a daemon on its way up is asked for again.
_AGAIN = 0.2


def _listens(start: Callable[[], object]) -> None:
    """Starts this machine's daemon until one listens, for as long as one is given to.

    A daemon that is going holds the machine until its process ends, and none started meanwhile
    can: started again until one is up, or its patience is spent.

    Args:
      start: What starts this machine's daemon where none listens.

    Raises:
      OSError: If none came up in time, as the last start said; at once where a daemon of
        another release, or another user's, holds the machine.
    """
    import errno
    import time

    from hmz.sdk._internal import where

    ending = time.monotonic() + _PATIENCE
    while True:
        try:
            start()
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
        cls, *, name: str = "", kind: Kind = "sdk", newest: bool = False
    ) -> Client:
        """A session with this machine's daemon over `unix:`, started where none runs.

        One that goes as it is reached -- found and then gone, or closing as hello is said, as
        an idle daemon does -- is reached once more, once a daemon listens again.

        Ai-chan (`kind` `ai-chan`) reaches it over the scoped link `HUMANIZE_AICHAN_LINK`
        names instead, and starts no daemon.

        Args:
          name: What this client is called, "" for this machine's host name.
          kind: What it is: `sdk`, `cli`, `tui`, `ai-chan`.
          newest: Whether hello asks the daemon to learn the newest release first, where it
            never did, so that `newer` says which is: a few seconds at most.

        Raises:
          OSError: If the daemon cannot be reached or started, or speaks another protocol --
            `EADDRINUSE`, saying so -- and, for `ai-chan`, where no scoped link is named.
        """
        from hmz.sdk._internal.rpc.pipe import SocketPipe

        if kind == "ai-chan":
            from hmz.sdk._internal.reach.unix import linked

            one = linked()
        else:
            from hmz.sdk._internal import where
            from hmz.sdk._internal.reach.local import start

            start()
            try:
                one = where.connects(where.at(), _PATIENCE)
                one.settimeout(None)
                return cls.over(
                    SocketPipe(one, trusted=True), name=name, kind=kind, newest=newest
                )
            except (ConnectionResetError, ConnectionRefusedError, FileNotFoundError):
                # Gone as it was reached: found and then closed, or closing as this said
                # hello. Once more, once a daemon listens again -- the one that went having
                # let go of the machine, or one another client started in its place.
                _listens(start)
            one = where.connects(where.at(), _PATIENCE)
        one.settimeout(None)
        return cls.over(
            SocketPipe(one, trusted=True), name=name, kind=kind, newest=newest
        )

    #: What reached the daemon of a client made by :meth:`named`, closed with it.
    _remotes: Remotes | None = None

    #: Why the `hmz` on the machine of a client made by :meth:`named` is not this one's, as it
    #: was reached; "" where it is, and of every other client.
    standing: str = ""

    @classmethod
    def named(cls, name: str, *, kind: Kind = "sdk", replace: bool = True) -> Client:
        """A session with another machine's daemon, by the name the registry keeps it under.

        Reached over its routes as :class:`hmz.reach.daemons.Remotes` reaches it,
        never installing `hmz` on a machine that has none, and let go of whole when the
        client is closed. A daemon being reached or brought
        to this version is waited for, until it is up or has failed.

        Args:
          name: What the daemon is written down as.
          kind: What this client is: `sdk`, `cli`, `tui`.
          replace: Whether an `hmz` of another version there is replaced with this one's,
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

        remotes = Daemons().remotes(kind=kind, replace=replace)
        try:
            while True:
                try:
                    made = remotes.client(name, cls)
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
