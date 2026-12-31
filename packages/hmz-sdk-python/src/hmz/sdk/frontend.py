"""What Humanize's own clients, `hmz` and `hmz-web`, take from the SDK beside :mod:`hmz.sdk`.

Locked to the version: each of them requires the `hmz-sdk` of exactly its own version, and any
name here may change or go in any release. No other program is to import it.

The layers under the SDK write most of it, and it is fetched out of them as it is named, as
:mod:`hmz.sdk` fetches what it offers. Written here is what one of those clients asks about this
machine, and :class:`Carrier`, which opens a route for bytes somebody else speaks.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.sdk._internal.atomic import writes as write_whole
    from hmz.sdk._internal.model import SpecError, parse_duration
    from hmz.sdk._internal.model.accounts import (
        AUTO,
        SWARM,
        Model,
        name_refused,
        overdue,
    )
    from hmz.sdk._internal.model.accounts import env as variables
    from hmz.sdk._internal.model.accounts import written as effort_written
    from hmz.sdk._internal.model.agents import NativeCommand, Runs, parted
    from hmz.sdk._internal.model.agents import read_back as runs_read
    from hmz.sdk._internal.model.agents import written as runs_written
    from hmz.sdk._internal.model.budget import (
        Budget,
        BudgetExceeded,
        FlowException,
        Graceful,
        Usage,
        parse_budget,
        parse_params,
    )
    from hmz.sdk._internal.model.epics import (
        BUNDLE,
        ENDINGS,
        FLOW,
        Called,
        Drove,
        Ran,
        Session,
    )
    from hmz.sdk._internal.model.epics import found as epic_found
    from hmz.sdk._internal.model.kinds import (
        AgentSpec,
        EnvDriverKind,
        EnvSpec,
        HarnessKind,
    )
    from hmz.sdk._internal.model.kinds import where as env_where
    from hmz.sdk._internal.model.machines import IMPORTED
    from hmz.sdk._internal.model.machines import Runtime as MachineRecord
    from hmz.sdk._internal.model.notices import KINDS as NOTICES
    from hmz.sdk._internal.model.notices import preferences as notice_preferences
    from hmz.sdk._internal.model.nous import DEFAULT as DEFAULT_POLICY
    from hmz.sdk._internal.model.nous import Graph, Node, Nous, graph_of
    from hmz.sdk._internal.model.nous import loops as nous_loops
    from hmz.sdk._internal.model.nous import names_of as nous_named
    from hmz.sdk._internal.model.nous import shown as graph_shown
    from hmz.sdk._internal.model.nous import spec as nous_spec
    from hmz.sdk._internal.model.verses import LOCAL, MINE, OFFICIAL, plain
    from hmz.sdk._internal.model.verses import called as flow_called
    from hmz.sdk._internal.model.verses import fetched_at as verse_fetched_at
    from hmz.sdk._internal.model.verses import kept_at as verse_kept_at
    from hmz.sdk._internal.model.verses import renamed as flow_renamed
    from hmz.sdk._internal.model.verses import split as flow_split
    from hmz.sdk._internal.places import machine, private_directory, scratch
    from hmz.sdk._internal.reach.connector import RELEASE_HINT as CONNECTOR_HINT
    from hmz.sdk._internal.reach.daemon import hint as daemon_hint
    from hmz.sdk._internal.reach.daemon import python as daemon_python
    from hmz.sdk._internal.reach.daemons import Dialing, carried, secret
    from hmz.sdk._internal.reach.link import Link, attaching, remote
    from hmz.sdk._internal.reach.local import Older, attach
    from hmz.sdk._internal.reach.local import start as start_daemon
    from hmz.sdk._internal.reach.pipes import Pipe
    from hmz.sdk._internal.reach.routes import Route, listener
    from hmz.sdk._internal.rpc.lines import LONGEST
    from hmz.sdk._internal.settings import from_yaml as settings_from_yaml
    from hmz.sdk._internal.settings import locked as settings_locked
    from hmz.sdk._internal.telemetry import about, answered
    from hmz.sdk.client import Client, Remotes
    from hmz.sdk.families.accounts import Account as Provider
    from hmz.sdk.families.accounts import Ask as Asked
    from hmz.sdk.families.accounts import Way
    from hmz.sdk.lines import Line, validate_env_spec
    from hmz.sdk.lines import read as read_line
    from hmz.sdk.running import BACKING, Opened, backed

__all__ = [
    "AUTO",
    "BACKING",
    "BUNDLE",
    "CONNECTOR_HINT",
    "DEFAULT_POLICY",
    "ENDINGS",
    "FLOW",
    "IMPORTED",
    "LOCAL",
    "LONGEST",
    "MINE",
    "NOTICES",
    "OFFICIAL",
    "SWARM",
    "AgentSpec",
    "Asked",
    "Budget",
    "BudgetExceeded",
    "Called",
    "Carrier",
    "Drove",
    "EnvDriverKind",
    "EnvSpec",
    "FlowException",
    "Graceful",
    "Graph",
    "HarnessKind",
    "Line",
    "Link",
    "MachineRecord",
    "Model",
    "NativeCommand",
    "Node",
    "Nous",
    "Older",
    "Opened",
    "Provider",
    "Ran",
    "Runs",
    "Session",
    "SpecError",
    "Usage",
    "Way",
    "about",
    "answered",
    "attach",
    "attaching",
    "backed",
    "carried",
    "carrier",
    "change_settings",
    "chat_slot",
    "connector",
    "controller",
    "daemon",
    "daemon_hint",
    "daemon_python",
    "directories",
    "effort_written",
    "env_where",
    "epic_found",
    "flow_called",
    "flow_renamed",
    "flow_split",
    "graph_of",
    "graph_shown",
    "knock",
    "listener",
    "machine",
    "name_refused",
    "notice_preferences",
    "nous_loops",
    "nous_named",
    "nous_spec",
    "overdue",
    "parse_budget",
    "parse_duration",
    "parse_params",
    "parted",
    "plain",
    "private_directory",
    "programs",
    "reached",
    "read_line",
    "read_settings",
    "release",
    "remote",
    "runs_read",
    "runs_written",
    "scratch",
    "secret",
    "service_unit",
    "settings_file",
    "settings_from_yaml",
    "settings_locked",
    "ssh_hosts",
    "start_daemon",
    "unanswered",
    "validate_env_spec",
    "variables",
    "verse_fetched_at",
    "verse_kept_at",
    "write_whole",
]

#: Where each name that is not written here is.
_WRITTEN = {
    "AUTO": "hmz.sdk._internal.model.accounts",
    "BACKING": "hmz.sdk.running",
    "BUNDLE": "hmz.sdk._internal.model.epics",
    "CONNECTOR_HINT": "hmz.sdk._internal.reach.connector",
    "DEFAULT_POLICY": "hmz.sdk._internal.model.nous",
    "ENDINGS": "hmz.sdk._internal.model.epics",
    "FLOW": "hmz.sdk._internal.model.epics",
    "IMPORTED": "hmz.sdk._internal.model.machines",
    "LOCAL": "hmz.sdk._internal.model.verses",
    "LONGEST": "hmz.sdk._internal.rpc.lines",
    "MINE": "hmz.sdk._internal.model.verses",
    "NOTICES": "hmz.sdk._internal.model.notices",
    "OFFICIAL": "hmz.sdk._internal.model.verses",
    "SWARM": "hmz.sdk._internal.model.accounts",
    "AgentSpec": "hmz.sdk._internal.model.kinds",
    "Asked": "hmz.sdk.families.accounts",
    "Budget": "hmz.sdk._internal.model.budget",
    "BudgetExceeded": "hmz.sdk._internal.model.budget",
    "Called": "hmz.sdk._internal.model.epics",
    "Drove": "hmz.sdk._internal.model.epics",
    "EnvDriverKind": "hmz.sdk._internal.model.kinds",
    "EnvSpec": "hmz.sdk._internal.model.kinds",
    "FlowException": "hmz.sdk._internal.model.budget",
    "Graceful": "hmz.sdk._internal.model.budget",
    "Graph": "hmz.sdk._internal.model.nous",
    "HarnessKind": "hmz.sdk._internal.model.kinds",
    "Line": "hmz.sdk.lines",
    "Link": "hmz.sdk._internal.reach.link",
    "MachineRecord": "hmz.sdk._internal.model.machines",
    "Model": "hmz.sdk._internal.model.accounts",
    "NativeCommand": "hmz.sdk._internal.model.agents",
    "Node": "hmz.sdk._internal.model.nous",
    "Nous": "hmz.sdk._internal.model.nous",
    "Older": "hmz.sdk._internal.reach.local",
    "Opened": "hmz.sdk.running",
    "Provider": "hmz.sdk.families.accounts",
    "Ran": "hmz.sdk._internal.model.epics",
    "Runs": "hmz.sdk._internal.model.agents",
    "Session": "hmz.sdk._internal.model.epics",
    "SpecError": "hmz.sdk._internal.model",
    "Usage": "hmz.sdk._internal.model.budget",
    "Way": "hmz.sdk.families.accounts",
    "about": "hmz.sdk._internal.telemetry",
    "answered": "hmz.sdk._internal.telemetry",
    "attach": "hmz.sdk._internal.reach.local",
    "attaching": "hmz.sdk._internal.reach.link",
    "backed": "hmz.sdk.running",
    "carried": "hmz.sdk._internal.reach.daemons",
    "daemon_hint": "hmz.sdk._internal.reach.daemon",
    "daemon_python": "hmz.sdk._internal.reach.daemon",
    "effort_written": "hmz.sdk._internal.model.accounts",
    "env_where": "hmz.sdk._internal.model.kinds",
    "epic_found": "hmz.sdk._internal.model.epics",
    "flow_called": "hmz.sdk._internal.model.verses",
    "flow_renamed": "hmz.sdk._internal.model.verses",
    "flow_split": "hmz.sdk._internal.model.verses",
    "graph_of": "hmz.sdk._internal.model.nous",
    "graph_shown": "hmz.sdk._internal.model.nous",
    "listener": "hmz.sdk._internal.reach.routes",
    "machine": "hmz.sdk._internal.places",
    "name_refused": "hmz.sdk._internal.model.accounts",
    "notice_preferences": "hmz.sdk._internal.model.notices",
    "nous_loops": "hmz.sdk._internal.model.nous",
    "nous_named": "hmz.sdk._internal.model.nous",
    "nous_spec": "hmz.sdk._internal.model.nous",
    "overdue": "hmz.sdk._internal.model.accounts",
    "parse_budget": "hmz.sdk._internal.model.budget",
    "parse_duration": "hmz.sdk._internal.model",
    "parse_params": "hmz.sdk._internal.model.budget",
    "parted": "hmz.sdk._internal.model.agents",
    "plain": "hmz.sdk._internal.model.verses",
    "private_directory": "hmz.sdk._internal.places",
    "read_line": "hmz.sdk.lines",
    "remote": "hmz.sdk._internal.reach.link",
    "runs_read": "hmz.sdk._internal.model.agents",
    "runs_written": "hmz.sdk._internal.model.agents",
    "scratch": "hmz.sdk._internal.places",
    "secret": "hmz.sdk._internal.reach.daemons",
    "settings_from_yaml": "hmz.sdk._internal.settings",
    "settings_locked": "hmz.sdk._internal.settings",
    "start_daemon": "hmz.sdk._internal.reach.local",
    "validate_env_spec": "hmz.sdk.lines",
    "variables": "hmz.sdk._internal.model.accounts",
    "verse_fetched_at": "hmz.sdk._internal.model.verses",
    "verse_kept_at": "hmz.sdk._internal.model.verses",
    "write_whole": "hmz.sdk._internal.atomic",
}

#: What each is called where it is written, where that is not what it is called here: a name
#: that says enough beside the rest of its own module says too little beside these.
_THERE = {
    "CONNECTOR_HINT": "RELEASE_HINT",
    "DEFAULT_POLICY": "DEFAULT",
    "NOTICES": "KINDS",
    "Asked": "Ask",
    "MachineRecord": "Runtime",
    "Provider": "Account",
    "daemon_hint": "hint",
    "daemon_python": "python",
    "effort_written": "written",
    "env_where": "where",
    "epic_found": "found",
    "flow_called": "called",
    "flow_renamed": "renamed",
    "flow_split": "split",
    "graph_shown": "shown",
    "notice_preferences": "preferences",
    "nous_loops": "loops",
    "nous_named": "names_of",
    "nous_spec": "spec",
    "read_line": "read",
    "runs_read": "read_back",
    "runs_written": "written",
    "settings_from_yaml": "from_yaml",
    "settings_locked": "locked",
    "start_daemon": "start",
    "variables": "env",
    "verse_fetched_at": "fetched_at",
    "verse_kept_at": "kept_at",
    "write_whole": "writes",
}


def __getattr__(name: str) -> object:
    """Hands through what this module offers, out of the layer it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that layer holds.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), _THERE.get(name, name))


# Carrying a page's bytes to a daemon


class Carrier:
    """One route to a daemon, opened for bytes that somebody else speaks. Made by `carrier`.

    Closing it, opening or open, closes what carries it and ends every process started for it.
    """

    def __init__(self, dialing: Dialing, told: Callable[[str, str], None]) -> None:
        self._dialing = dialing
        self._told = told

    def opens(self) -> tuple[Pipe, str]:
        """Opens it, inside TLS where it is untrusted, this machine's daemon started for `unix:`.

        Returns:
          It, and why the `hmz` there is not this one's, "" where it is.

        Raises:
          ValueError: If the route or its secret cannot be used, saying why.
          OSError: If it could not be opened, saying why -- `<route> did not accept this
            secret.` where the daemon refused the secret.
        """
        try:
            return self._dialing.opens()
        except Exception as why:
            said = str(why) or type(why).__name__
            self._told("failed", said)
            if isinstance(why, ValueError | OSError):
                raise
            raise ConnectionError(said) from why

    def answer(self, install: bool) -> None:  # noqa: FBT001 -- as `Remotes.answer` takes it
        """Answers the state `asking`, whether to put the programs there; nothing in any other."""
        self._dialing.answer(install)

    def close(self) -> None:
        """Closes it, opening or open, and ends every process started for it."""
        self._dialing.close()


def carrier(
    route: Route | str,
    secret: str = "",
    told: Callable[[str, str], None] | None = None,
) -> Carrier:
    """A carrier for a route, not opened yet.

    Args:
      route: The route, or its text.
      secret: The secret of the daemon's that an untrusted route is opened with.
      told: Told each state on the way, `connecting`, `asking`, `installing` or `failed`, and
        what was said last.

    Raises:
      ValueError: `<route> is not a route.`
    """
    from hmz.sdk._internal.reach.daemons import Dialing
    from hmz.sdk._internal.reach.routes import Route

    def unheard(_state: str, _detail: str) -> None:
        """Lets go of a state nobody asked to be told."""

    tells = told or unheard
    parsed = Route.parse(route) if isinstance(route, str) else route
    return Carrier(Dialing(parsed, secret, tells), tells)


# This machine


@dataclass(frozen=True, slots=True)
class _Controller:
    """This machine's daemon as it wrote itself down; `pid` 0 and `""` where it did not."""

    running: bool
    pid: int
    started: str
    protocol: str
    socket: Path


class _Directories(NamedTuple):
    """Where Humanize keeps its files; `machine` holds the daemon's sockets."""

    config: Path
    data: Path
    state: Path
    cache: Path
    machine: Path


#: How long, in seconds, this machine's daemon is given to accept a connection being looked for:
#: it is on this machine, and does so at once.
_LOOKING = 1.0


#: What a checkout's packages say they are of.
_CHECKOUT = "0.0.0"


def reached(remotes: Remotes, name: str) -> Client:
    """A client of a registered daemon, as `remotes.client` answers one, but for an install.

    Args:
      remotes: The daemons of other machines, as they are reached here.
      name: Which, by name.

    Raises:
      LookupError: If no daemon is written down by that name.
      RuntimeError: If it is not up within 30 seconds, is `asking`, or failed; or as soon as
        it is `installing`, which takes minutes.
    """
    from hmz.sdk.client import Client

    return remotes._reached.client(name, Client)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


def chat_slot() -> str:
    """The slot of a new chat, never one given before."""
    from hmz.sdk._internal import where

    return where.chat()


def controller(*, dial: bool = True) -> _Controller:
    """This machine's daemon, looked at and not started, nor its directory made.

    Args:
      dial: Whether it is connected to, which it counts as one more client that came and went.
        Else `running` is whether the process that it wrote down is there.
    """
    from hmz.sdk._internal import places, where

    at = places.machine_path()
    said: dict[str, Any] = {}
    running = False
    try:
        # What somebody else could have written there says nothing of this user's daemon.
        if places.private_directory(at):
            said = where.held(at)
            if dial:
                where.connects(at, _LOOKING).close()
            running = dial or bool(said)
    except OSError:
        pass
    pid = said.get("pid")
    return _Controller(
        running=running,
        pid=pid if isinstance(pid, int) else 0,
        started=str(said.get("started") or ""),
        protocol=str(said.get("protocol") or ""),
        socket=at / where.SOCKET,
    )


def knock(seconds: float = _LOOKING) -> None:
    """Connects to this machine's daemon, and lets go: for whoever asks why it cannot be.

    Args:
      seconds: How long it is given to accept.

    Raises:
      FileNotFoundError, ConnectionRefusedError: If nothing listens there.
      TimeoutError, BlockingIOError: If what does is slow to accept.
      PermissionError: If what does is another user's, or `machine` raises it.
      OSError: If it cannot be connected to for any other reason.
    """
    from hmz.sdk._internal import where

    where.connects(where.at(), seconds).close()


def daemon() -> Path | None:
    """The `hmz-daemon` that the SDK would start, or None."""
    from hmz.sdk._internal.reach import daemon as program

    return program.found()


def connector() -> Path | None:
    """The `hmz-connector` that the SDK would run, or None."""
    from hmz.sdk._internal.reach import connector as program

    return program.found()


def programs() -> Path:
    """The programs directory of this version, there or not."""
    from hmz.sdk._internal.reach import daemon as program

    return program.programs()


def release() -> str:
    """This SDK's release, as its tag has it without the `v`; "" for a checkout."""
    from hmz.sdk._internal.reach import daemon as program

    said = program.version()
    return "" if said == _CHECKOUT else said


def directories() -> _Directories:
    """Where Humanize keeps its files, none of it made or looked at."""
    from hmz.sdk._internal import places

    return _Directories(
        config=places.config(),
        data=places.data(),
        state=places.state(),
        cache=places.cache(),
        machine=places.machine_path(),
    )


def service_unit(config: Path | None = None) -> Path | None:
    """Where the login service of this user is written down, there or not.

    Args:
      config: The configuration directory of the user's systemd manager, which may have been
        started with another than this process, and is not asked here; None for the one of this
        process's environment. Nothing but Linux looks at it.

    Returns:
      Its unit on Linux, its property list on macOS, and None elsewhere.
    """
    if sys.platform == "darwin":
        agents = Path.home() / "Library" / "LaunchAgents"
        return agents / "ai.humanfia.hmz.daemon.plist"
    if not sys.platform.startswith("linux"):
        return None
    from hmz.sdk._internal import where

    if config is None:
        said = Path(os.environ.get("XDG_CONFIG_HOME", ""))
        config = said if said.is_absolute() else Path.home() / ".config"
    return where.unit_path(config)


def settings_file() -> Path:
    """`settings.toml`, there or not."""
    from hmz.sdk._internal import settings

    return settings.where()


def read_settings() -> dict[str, Any] | None:
    """What `settings.toml` holds, `{}` where it is not there, None where it cannot be read."""
    from hmz.sdk._internal import settings

    return settings.reading()


def change_settings(
    change: Callable[[dict[str, Any]], None], *, alone: bool = True
) -> dict[str, Any]:
    """Makes one change to what `settings.toml` holds, under its lock, and to nothing else.

    Args:
      change: What to do to a reading of the file, in place. A key it sets to None is removed.
      alone: Whether it is refused where the lock was not had. Else it is made all the same,
        for somebody at an interface whom a lock that cannot be made is not to keep from it.

    Returns:
      What the file holds then.

    Raises:
      OSError: If it cannot be read or written; or, `alone`, its lock was not had in 30
        seconds.
      ValueError: If the change left a value TOML cannot hold.
    """
    from hmz.sdk._internal import settings

    return settings.changes(change, alone=alone)


# The registry and its accounts


def unanswered(way: Way, given: Mapping[str, str]) -> list[str]:
    """The variables that a way asks for and `given` does not answer, in the order it asks.

    One with a fixed answer is not among them.
    """
    return [one.env for one in way.asks if not given.get(one.env) and not one.fixed]


def ssh_hosts() -> list[str]:
    """Every `Host` of the user's ssh config that is no pattern.

    Raises:
      OSError: If the config cannot be read.
    """
    from hmz.sdk._internal.reach import sshconfig

    try:
        # Read by whoever looks for hosts as one naming none, where it cannot be.
        sshconfig.default().open("rb").close()
    except FileNotFoundError:
        return []
    return sshconfig.aliases()
