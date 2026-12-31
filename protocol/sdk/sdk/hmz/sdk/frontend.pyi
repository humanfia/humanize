# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""What Humanize's own clients, `hmz` and `hmz-web`, take from the SDK beside `hmz.sdk`.

It is locked to the version: each of them requires the `hmz-sdk` of exactly its own version,
and any name here may change or go in any release. No other program is to import it. The
modules `hmz.sdk.families.*`, whose classes the attributes of `Client` answer with, are for
the same clients on the same terms.

The names imported from `hmz.sdk` below are the types stated there, importable from here.
"""

import datetime
import os
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import TracebackType
from typing import Any, Literal, NamedTuple, Protocol, Self, type_check_only

from hmz.sdk import AgentSpec as AgentSpec
from hmz.sdk import Asked as Asked
from hmz.sdk import Budget as Budget
from hmz.sdk import Called as Called
from hmz.sdk import Client, Remotes, Route
from hmz.sdk import Drove as Drove
from hmz.sdk import EnvDriverKind as EnvDriverKind
from hmz.sdk import EnvSpec as EnvSpec
from hmz.sdk import Graceful as Graceful
from hmz.sdk import Graph as Graph
from hmz.sdk import HarnessKind as HarnessKind
from hmz.sdk import Line as Line
from hmz.sdk import MachineRecord as MachineRecord
from hmz.sdk import Model as Model
from hmz.sdk import Node as Node
from hmz.sdk import Nous as Nous
from hmz.sdk import Opened as Opened
from hmz.sdk import Provider as Provider
from hmz.sdk import Ran as Ran
from hmz.sdk import Session as Session
from hmz.sdk import Usage as Usage
from hmz.sdk import Way as Way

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

# Attached to a workspace's runs

class Older(RuntimeError):  # noqa: N818
    """The daemon that holds the runs speaks another protocol; its message says so."""

class Link:
    """One frontend attached to a workspace's runs; a context manager.

    Made by `attach` and `remote`. Each request returns the daemon's answer and raises
    `hmz.sdk.Refused` where it is refused.
    """

    client: str
    """Its client id, which the messages it is told name it by."""

    def heard(self, listener: Callable[[dict[str, Any]], None]) -> None:
        """Give every message to `listener`, those waiting first, in order, on a thread.

        Raises:
            RuntimeError: It has a listener already.
        """

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """Every message in order, until one of type `gone` or `close`.

        Raises:
            RuntimeError: A listener takes them.
        """

    def asked(
        self, said: Mapping[str, Any], *, seconds: float | None = None
    ) -> dict[str, Any]:
        """Make the request `said["do"]` names, `epic.<do>`, `chat.*` or `env.*`, with the rest.

        Raises:
            Refused: It was refused.
            TimeoutError: No answer within `seconds`.
        """

    def start(
        self,
        flow: str | os.PathLike[str],
        task: str,
        *,
        agents: Mapping[str, Any] | None = None,
        envs: Mapping[str, Any] | None = None,
        params: Any = None,
        budget: Any = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        backup: Iterable[str] | None = None,
    ) -> dict[str, Any]: ...
    def say(self, text: str, *, to: str = "") -> dict[str, Any]: ...
    def answer(
        self, question: str, text: str | None = None, value: Any = None
    ) -> dict[str, Any]: ...
    def stop(self) -> dict[str, Any]: ...
    def force(self) -> dict[str, Any]: ...
    def afk(self, *, on: bool, role: str = "") -> dict[str, Any]: ...
    def claim(self, role: str, *, take: bool = False) -> dict[str, Any]: ...
    def release(self, role: str) -> dict[str, Any]: ...
    def board(self, key: str, value: str) -> dict[str, Any]: ...
    def chat(
        self,
        agent: str,
        task: str,
        *,
        resume: str | os.PathLike[str] | None = None,
        prefer: str | None = None,
        permission: str | None = None,
        remember: bool = False,
        worktree: bool = False,
        env: str = "",
    ) -> dict[str, Any]: ...
    def chat_say(self, text: str) -> dict[str, Any]: ...
    def chat_stop(self) -> dict[str, Any]: ...
    def chat_commands(self) -> dict[str, Any]: ...
    def chat_set(
        self, prefer: str | None = None, *, permission: str | None = None
    ) -> dict[str, Any]: ...
    def chat_move(self, env: str) -> dict[str, Any]: ...
    def aside(self, **said: Any) -> dict[str, Any]: ...
    def close(self) -> None:
        """Let go of the runs, which go on."""

    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

def attach(
    kind: str,
    name: str = "",
    *,
    workspace: str | os.PathLike[str] | None = None,
    slot: str = "",
    figures: bool = False,
) -> Link:
    """Attach to a workspace's runs on this machine, starting the daemon and the host.

    `workspace` is the current directory for `None`; `slot` is `""` for its own host, or a
    chat's; `figures` asks for the epic's figures too.

    Raises:
        Older: The daemon speaks another protocol.
        OSError: No host could be reached or started.
    """

def remote(
    remotes: Remotes,
    daemon: str,
    workspace: str,
    slot: str = "",
    *,
    figures: bool = False,
) -> Link:
    """Attach to a workspace's runs at a registered daemon, over the session of `remotes`.

    Raises:
        OSError: That daemon is not reached, or refused it.
    """

def reached(remotes: Remotes, name: str) -> Client:
    """`remotes.client(name)`, but raising as soon as that daemon is `installing`.

    Raises:
        LookupError: No daemon is registered by that name.
        RuntimeError: It is not up within 30 seconds, is `asking` or `installing`, or failed.
    """

def attaching(asks: Callable[[], Any]) -> Any:
    """`asks()`, which calls `epic.attach`; again, twice at most, where its host just closed."""

def chat_slot() -> str:
    """The slot of a new chat, never one given before."""

def backed(client: Client, name: str) -> bool:
    """Whether every backup that the end of the epic `name` queued has finished."""

BACKING: float
"""How many seconds `Run.run` waits for them."""

# Carrying a page's bytes to a daemon

LONGEST: int
"""The longest line of a session in bytes, its line feed aside."""

@type_check_only
class Pipe(Protocol):
    """Bytes both ways; `recv` gives `b""` once it has closed."""

    def recv(self, size: int, /) -> bytes: ...
    def sendall(self, data: bytes, /) -> None: ...
    def close(self) -> None: ...

class Carrier:
    """One route to a daemon, opened for bytes that somebody else speaks. Made by `carrier`."""

    def opens(self) -> tuple[Pipe, str]:
        """Open it, inside TLS where it is untrusted; also what `Client.standing` would say.

        `unix:` starts this machine's daemon where none runs.

        Raises:
            ValueError, OSError: Saying why; `<route> did not accept this secret.` where the
                daemon refused the secret.
        """

    def answer(self, install: bool) -> None:
        """Answer the state `asking`; nothing in any other."""

    def close(self) -> None:
        """Close it, opening or open, and end every process started for it."""

def carrier(
    route: Route | str,
    secret: str = "",
    told: Callable[[str, str], None] | None = None,
) -> Carrier:
    """A carrier for `route`, not opened yet.

    `told(state, detail)` is given each state on the way: `connecting`, `asking`,
    `installing`, `failed`.

    Raises:
        ValueError: `<route> is not a route.`
    """

# This machine

@type_check_only
@dataclass(frozen=True, slots=True)
class Controller:
    """This machine's daemon as it wrote itself down; `pid` 0 and `""` where it did not.

    `running` is whether it accepts a connection.
    """

    running: bool
    pid: int
    started: str
    protocol: str
    socket: Path

@type_check_only
class Directories(NamedTuple):
    """Where Humanize keeps its files; `machine` holds the daemon's sockets."""

    config: Path
    data: Path
    state: Path
    cache: Path
    machine: Path

def controller(*, dial: bool = True) -> Controller:
    """This machine's daemon, looked at and not started.

    Not connected to where not `dial`: `running` is then whether the process that it wrote
    down is there.
    """

def knock(seconds: float = 1.0) -> None:
    """Connect to this machine's daemon and let go, starting none.

    Raises:
        FileNotFoundError, ConnectionRefusedError: Nothing listens there.
        TimeoutError, BlockingIOError: What does is slow to accept.
        PermissionError: What does is another user's, or `machine` raises it.
    """

def start_daemon(seconds: float = 10.0) -> None:
    """Have this machine's daemon run, started where none does, and say nothing to it.

    Raises:
        OSError: One of an older Humanize runs -- `EADDRINUSE`, saying so -- or none came up in
            `seconds`.
    """

def daemon() -> Path | None:
    """The `hmz-daemon` that the SDK would start, or `None`."""

def daemon_hint() -> str:
    """What puts one where the SDK looks, as a person is told it."""

def daemon_python() -> str | None:
    """This Python, where the daemon can run flows and drivers on it, or `None`."""

def connector() -> Path | None:
    """The `hmz-connector` that the SDK would run, or `None`."""

CONNECTOR_HINT: str
"""What puts one where the SDK looks, as a person is told it."""

def listener(text: str) -> tuple[str, int]:
    """The address and the port of `tcp://<address>:<port>`; `("", 0)` for `p2p`.

    Raises:
        ValueError: `<text> is not a listener.`
    """

def programs() -> Path:
    """The programs directory of this version, there or not."""

def release() -> str:
    """This SDK's release, as its tag has it without the `v`; `""` for a checkout."""

def directories() -> Directories:
    """The directories, none of them made or looked at."""

def machine() -> Path:
    """`directories().machine`, made with mode 0700 where it is not there.

    Raises:
        PermissionError: What is there is not a directory that only this user can write.
    """

def private_directory(path: Path) -> bool:
    """Whether `path`, not followed, is a directory that only this user can write.

    Raises:
        OSError: It is not there, or cannot be looked at.
    """

def scratch(at: str | os.PathLike[str] | None = None) -> Path:
    """Make an empty directory `hmz.*`, mode 0700, for its maker alone, who removes it.

    In `at`, made with mode 0700 where it is not there, or in the temporary directory for `None`.

    Raises:
        OSError: It cannot be made.
    """

def service_unit(config: Path | None = None) -> Path | None:
    """Where the login service of this user is written down, there or not; `None` elsewhere.

    On Linux under `config`, the configuration directory of the user's systemd manager, or
    under this process's for `None`.
    """

def settings_file() -> Path:
    """`settings.toml`, there or not."""

def read_settings() -> dict[str, Any] | None:
    """What `settings.toml` holds, `{}` where it is not there, `None` where it is not TOML."""

def change_settings(
    change: Callable[[dict[str, Any]], None], *, alone: bool = True
) -> dict[str, Any]:
    """Have `change` alter what `settings.toml` holds, under its lock; return what it holds then.

    A key set to `None` is removed; comments beside what was not changed stay. Without
    `alone`, it is altered as well where the lock was not had.

    Raises:
        OSError: The file cannot be read or written; or, `alone`, the lock was not had in 30
            seconds.
        ValueError: The change left a value TOML cannot hold.
    """

def settings_locked(at: Path) -> AbstractContextManager[bool | None]:
    """The lock that every writer of the settings at `at` holds, waited for 30 seconds.

    It gives `True` where it is had, `False` where another writer still holds it, and `None`
    where there is none to be had.
    """

def settings_from_yaml(said: str) -> str:
    """What an earlier release's `settings.yaml` says, as `settings.toml` says it.

    Raises:
        ValueError: It is no such settings, or TOML cannot hold them.
    """

def write_whole(
    at: str | os.PathLike[str],
    said: str | bytes | Iterable[bytes],
    *,
    mode: int | None = None,
    dir_fd: int | None = None,
) -> None:
    """Replace a file with `said`, whole and on disk before it takes the place of what is there.

    With permissions `mode`; for `None` those of what is there, and 0600 where nothing is.

    Raises:
        OSError: It cannot be written; what is there is as it was.
    """

# The registry

def secret(text: str) -> str:
    """A daemon's secret as typed, written as it is shown: eight groups of four.

    Raises:
        ValueError: It is not a secret.
    """

def ssh_hosts() -> list[str]:
    """Every `Host` of the user's ssh config that is no pattern.

    Raises:
        OSError: The config cannot be read.
    """

def carried(
    pages: Sequence[str],
    *,
    settings: Mapping[str, Any],
    nous: Mapping[str, Any],
    machines: Mapping[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    """The calls that write one daemon's settings to another, in order: method and params.

    `pages` are among `general`, `nous`, `machines` and `backup`; the rest is what
    `settings.get`, `nous.list` and `machines.list` answered there.
    """

# Reports of failures

def answered(*, enable_sentry: bool | None) -> None:
    """Start or stop reporting, as the settings read through a daemon say; `None` is no."""

def about(name: str, said: Callable[[], object]) -> None:
    """Attach what `said` returns, asked as a report is sent, to each report as `name`."""

# Reading what a person writes

class SpecError(ValueError):
    """The value of an option that cannot be read; the message names the option."""

class FlowException(Exception):  # noqa: N818
    """The root of the failures of a flow, as `Run.raised` gives them."""

class BudgetExceeded(FlowException):
    """A budget is spent; `own` where it was the turn's alone."""

    own: bool

def read_line(
    argv: list[str],
    workspace: str | os.PathLike[str] | None,
    *,
    colour: bool = True,
) -> Line:
    """`Hmz(workspace).read(argv)`, its help and errors without colour where not `colour`."""

def validate_env_spec(spec: str, option: str = "--flow-env") -> str:
    """`spec`, where it is an env spec.

    Raises:
        SpecError: It is not; the message names `option`.
    """

def parse_params(values: Sequence[str]) -> dict[str, str]:
    """Each param of the flow that the `-p` values give, as written.

    Raises:
        SpecError: One cannot be read, or a key is given twice.
    """

def parse_budget(values: Sequence[str]) -> Budget | None:
    """The budget that the `-p budget.<limit>=` values give, or `None`.

    Raises:
        SpecError: A limit is unknown or cannot be read, or the budget limits nothing.
    """

def parse_duration(text: str) -> datetime.timedelta:
    """A duration in seconds, in units (`1h30m`), as `HH:MM:SS` or as ISO 8601.

    Raises:
        ValueError: It is none of these.
    """

# Accounts and agents

AUTO: str
"""The effort `auto`, which is written for `""`."""
SWARM: str
"""What begins the name of an effort that runs a swarm."""

def effort_written(effort: str) -> str:
    """`effort`, or `AUTO` for `""`."""

def unanswered(way: Way, given: Mapping[str, str]) -> list[str]:
    """The variables that `way` asks for and `given` does not answer."""

def variables(said: str) -> dict[str, str]:
    """The variables of `NAME=VALUE` lines; blank ones and those that begin with `#` are none.

    Raises:
        ValueError: Any other line that is not a variable.
    """

def name_refused(name: str) -> str:
    """Why an account may not be called `name`, or `""`."""

def overdue(when: str) -> bool:
    """Whether models last asked for at `when` are over 7 days old, or were never asked for."""

@dataclass(frozen=True, slots=True)
class NativeCommand:
    """What may be typed at an agent's own prompt: `name` after `sigil`."""

    sigil: Literal["/", "$", "!", "@"]
    name: str
    about: str
    how: Literal["pass", "call", "emulate", "refuse"]

class Runs(NamedTuple):
    """What an agent runs: `<harness>/<model>:<effort>` or a virtual nous, and its account."""

    spec: str
    provider: str = ""

def runs_written(runs: Runs) -> str:
    """`runs` as `-a` takes it after `<role>=`."""

def runs_read(
    said: object, *, harness: Callable[[str], object] | None = None
) -> Runs | None:
    """What `runs_written` wrote, or `None`; `harness` says whether a word names a harness."""

def parted(said: str) -> tuple[str, str]:
    """`<model>[:<effort>]` as its model and its effort, `""` for none."""

# Epics, machines, notices, nous and flowverses

BUNDLE: str
"""The name of an exported epic, with `{epic}` in it."""
ENDINGS: tuple[str, ...]
"""Every way an epic can have gone, in the order they are listed."""
FLOW: str
"""The kind of an epic that a flow runs."""

def epic_found(
    ran: Ran, went: str, *, how: str = "", flow: str = "", text: str = ""
) -> bool:
    """Whether a search for these finds `ran`, which went `went`; `""` matches all."""

IMPORTED: str
"""How a machine that its driver discovered was made."""

def env_where(driver: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """An environment as `-e` takes it after `<role>=`."""

NOTICES: tuple[str, ...]
"""Every kind of notice."""

def notice_preferences(held: Mapping[str, Any]) -> dict[str, Any]:
    """Which notices the settings `held` want: `kinds`, and `system`."""

DEFAULT_POLICY: str
"""How a nous is retried where it does not say."""

def nous_spec(backend: str, model: str, provider: str = "", effort: str = "") -> str:
    """`<backend>[@<provider>]/<model>[:<effort>]`."""

def nous_named(one: Nous) -> set[str]:
    """Every nous that `one` names."""

def nous_loops(held: Mapping[str, Nous]) -> None:
    """Check that the nous of `held` neither name one another round nor one that is not there.

    Raises:
        ValueError: They do.
    """

def graph_of(said: object) -> Graph | None:
    """A graph as the settings or the daemon write it.

    Raises:
        TypeError: It has another shape.
        ValueError: It holds a value a graph cannot.
    """

def graph_shown(graph: Graph | None) -> dict[str, Any] | None:
    """`graph` as the daemon's methods take it."""

LOCAL: str
"""The flowverse of a project's own flows."""
MINE: tuple[str, ...]
"""The flowverses of the user's own flows, in the order they are listed."""
OFFICIAL: str
"""The flowverse whose flows are named without it."""

def flow_called(verse: str, flow: str) -> str:
    """The name of a flow of a flowverse: `<flow>` or `@<verse>/<flow>`."""

def flow_split(name: str) -> tuple[str, str]:
    """`flow_called` undone.

    Raises:
        ValueError: `name` is no such name.
    """

def flow_renamed(name: str, verses: Collection[str]) -> str:
    """`name`, or what an earlier release's `<verse>/<flow>` is called now."""

def plain(url: str) -> str:
    """`url` with any user and password in it replaced."""

def verse_kept_at(name: str) -> PurePosixPath:
    """Where a flowverse is kept under the data directory.

    Raises:
        ValueError: No flowverse may be called `name`.
    """

def verse_fetched_at(
    name: str, url: str, *, resolve: Callable[[Path], Path]
) -> PurePosixPath:
    """Where what was fetched of `url` for a flowverse is kept under the data directory."""
