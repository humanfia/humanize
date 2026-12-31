# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""The SDK: how a program that is not hmz drives hmz over JSON-RPC.

It reads and writes this machine's settings (`Flows`, `Accounts`, `Runtimes`,
`NousBook`, `Epics`, backups) and makes, runs and steers epics (`Hmz.run`, `Run`,
`Hmz.exec`). Every epic runs in a daemon, never in the calling process; every role is
given as a spec, and the SDK is standalone with zero internal `hmz-*` package
dependencies.

Importing `hmz.sdk` imports no other `hmz` module, and an offered name imports only
what it needs. A name not in `__all__` raises
`AttributeError("module 'hmz.sdk' has no attribute '<name>'")`.

The `@type_check_only` classes are returned types: not importable, and only the members
stated here are part of the API.
"""

import builtins
import datetime
import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import ModuleType, TracebackType
from typing import (
    IO,
    Any,
    ClassVar,
    Literal,
    NamedTuple,
    Protocol,
    Self,
    type_check_only,
)

import pydantic

__all__ = [
    "Accounts",
    "Ask",
    "Channel",
    "Client",
    "EnvDrivers",
    "Epics",
    "Flows",
    "Flowverses",
    "HarnessDrivers",
    "Hmz",
    "Machines",
    "NousBook",
    "Programs",
    "ProvisionError",
    "Refused",
    "Remotes",
    "Route",
    "Run",
    "Runtimes",
    "Unfetched",
    "Unreachable",
    "Unsupported",
    "Untrusted",
]

def __getattr__(name: str) -> object: ...

# Offered names

class Hmz:
    """hmz for one workspace; constructing it reads no file, starts no process and imports no flow.

    `flows`, `accounts`, `machines`, `runtimes`, `env_drivers`, `harness_drivers`, `nous`,
    `epics`, `backups` and `daemons` each return the same object on every access; `verses` is
    `flows.verses`.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    @property
    def workspace(self) -> Path:
        """`Path(workspace)` as given, unexpanded and unresolved; else the current directory now."""

    @property
    def settings(self) -> Settings:
        """This workspace's and this machine's settings, as this machine's daemon keeps them."""

    @property
    def flows(self) -> Flows: ...
    @property
    def verses(self) -> Flowverses: ...
    @property
    def accounts(self) -> Accounts: ...
    @property
    def machines(self) -> Machines: ...
    @property
    def runtimes(self) -> Runtimes: ...
    @property
    def env_drivers(self) -> EnvDrivers: ...
    @property
    def harness_drivers(self) -> HarnessDrivers: ...
    @property
    def nous(self) -> NousBook: ...
    @property
    def epics(self) -> Epics:
        """The `Epics` of `workspace`."""

    @property
    def backups(self) -> Backups: ...
    @property
    def daemons(self) -> Daemons:
        """The registry of other machines' daemons."""

    def installed(self) -> dict[str, tuple[Model, ...]]:
        """Each backend present on the daemon's machine, extra included, to its models.

        The models are those it last reported as the machine's own sign-in, or `()`.
        """

    def installable(self) -> dict[str, tuple[Model, ...]]:
        """Each backend present there without its Python extra, to the models it would offer."""

    def adding(self, backend: str) -> str:
        """What the daemon's machine is missing for `backend`, and how to install its CLI.

        It never names a command that changes the daemon's own Python environment, and says
        no way to install what the daemon installs itself.

        Raises:
            ValueError: A backend hmz does not drive.
        """

    def ready_to_open(self, backend: str) -> bool:
        """Whether `backend`, installed on the daemon's machine, may be picked unasked.

        Never `litellm`; `dsh` only once its account there is configured; `False` for a
        backend not installed there.
        """

    def reports(self) -> bool:
        """Start reporting hmz's own failures if the settings say yes; return whether reporting.

        Asks nothing; an absent answer is no, and no environment variable overrides it.
        Nothing is reported before this starts reporting, and a failure to report
        changes no member's behaviour.
        """

    def read(self, argv: list[str]) -> Line:
        """Parse `argv` as the options and task of `hmz run` (see `hmz-run(1)`).

        Imports no flow. `-a` and `-e` are read by this machine's daemon, started if none
        runs, as its `flows.parse` reads them for this workspace; a line with neither, and
        a line refused for an empty item or a role given twice, reaches no daemon. Help
        writes to stdout and raises `SystemExit(0)`; an invalid line, `-a` and `-e` the
        daemon refuses as unreadable included, writes usage and the error to stderr and
        raises `SystemExit(2)`.

        Raises:
            OSError: A line with `-a` or `-e`, and the daemon cannot be reached or
                started, or its session ends before it answers.
            Refused: A line with `-a` or `-e` the daemon refuses to read for anything
                but what they say, with its message and code.
        """

    def runner(
        self,
        flow: str | os.PathLike[str] | Flow | ModuleType,
        *,
        agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str] | Iterable[EnvSpec] = (),
        flow_env: str | None = None,
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        backup: Iterable[str] | None = None,
    ) -> Runner:
        """Have this machine's daemon, started if none runs, check the epic these arguments make.

        It starts no agent, reaches no other machine and never imports the flow here. A `git+`
        flow is not checked here: it is fetched and checked as `Run.start` starts the epic;
        this machine's daemon is asked which daemon it is all the same, for the start's name
        (`Run.attempt`). Returns the arguments and, but for a `git+` flow, the check's answer.
        Parameters are as for `run`.

        Raises:
            Refused: As for `run`.
            OSError: This machine's daemon cannot be reached or started.
        """

    def run(
        self,
        flow: str | os.PathLike[str] | Flow | ModuleType,
        task: str,
        *,
        agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str] | Iterable[EnvSpec] = (),
        flow_env: str | None = None,
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        outworlder: OutworlderDriver | None = None,
        backup: Iterable[str] | None = None,
    ) -> Run:
        """`Run(self.runner(flow, ...), task, outworlder=outworlder)`; starts nothing.

        `flow` is read as `-f` reads it, or is a `Flow` or the module of one, which is
        sent to the daemon as the absolute path of the flow it was imported out of:
        `<where>:<key>` for a `Flow`, `<where>` for a module. `<where>` is the nearest
        directory above the module's file holding an `hmz.toml`, and `<key>` the entry
        point it declares the `Flow` as (by the function's name where the `Flow` was not
        loaded as one). A `Flow` that `hmz.flows.load` answered outside a flow worker is
        sent as the ref it holds, which is read as `-f` reads it. The object is never sent
        and nothing is imported here. `agents`
        and `envs` map role names to specs as `-a` and `-e` take them, or are iterables of
        specs. `params` is a mapping (text values read as `-p` reads them), a `FlowParams`
        instance, or `None` for the defaults. `budget` is a `Budget` or a mapping
        validated as one, and is required. `resume` is `False`, `True` (the newest epic
        of the flow here that is the newest of its line, passing over one running and one
        that saved no progress), an epic's name (a `str` holding no path separator;
        `Refused` with code 404 for one no epic has), or an epic directory. An epic is
        picked up once: the run checks it as `Epics.standing` does, for this workspace and
        flow, and claims it as the new epic begins, which a run that lost the claim ends
        `refused` for. Under a finite `budget.cost`, a resumed epic's cost is that less
        what its line spent before it (`Run.budget`); its duration and output tokens are
        its own.
        `outworlder=None` sets every `Outworlder` role away. `backup=None` means the
        default targets. Where each harness runs is not a parameter: each turn of the
        flow decides it.

        Raises:
            Refused: Whatever the daemon refuses before an epic starts, with its
                message; `<flow>: duplicate agent role '<role>'` and `<flow>: duplicate
                environment role '<role>'`; `the budget is invalid: ...`;
                `<name> is not imported from a file a daemon can load` for a `Flow`
                or module of `__main__`, one with no file or in no flow's directory,
                and a `Flow` made inside a function; `<ref>: <where>'s hmz.toml
                declares no entry point of it` for a `Flow` its flow does not declare,
                and `<ref>: <why>` for an `hmz.toml` that cannot be read or is no
                flow's; `<repr> is not a flow` for any other object;
                `<epic> has no saved progress to resume from` (with `data`
                `{"unsaved": True}`, which no other refusal has: a run started afresh is
                not stood in the way of by it), `<flow> has no run to
                resume here: none saved any progress` (or `: <epic>, the newest epic
                of its line, is still going`), `<epic> cannot be resumed[ here]:
                <why>` as `Epics.standing` says it in `barred`, and, under a finite
                `budget.cost`,
                `<epic> cannot be resumed: what its line spent cannot be counted, ...` and
                `<epic> cannot be resumed: its line has spent <money> of cost=<cost>
                already; raise budget.cost to go on`.
        """

    def exec(self, argv: list[str]) -> Any:
        """`read(argv)`, `run` of every field of the `Line` with no outworlder, then `Run.run()`.

        Draws nothing and installs no signal handler; raises what `Run.run()` raises.

        Raises:
            OSError: The daemon cannot be reached or started.
        """

class Run:
    """One epic, run by a daemon; constructing it starts nothing."""

    def __init__(
        self, runner: Runner, task: str, *, outworlder: OutworlderDriver | None = None
    ) -> None: ...
    @property
    def flow(self) -> str:
        """The flow as it was named."""

    @property
    def ref(self) -> str:
        """The flow's canonical ref, as checked."""

    @property
    def task(self) -> str: ...
    @property
    def declaration(self) -> dict[str, Any]:
        """What the flow declares, as checked."""

    @property
    def budget(self) -> Budget:
        """What the epic may spend, as checked, and once it runs as its `usage` snapshots say.

        For a resumed epic under a finite cost, that cost less what its line spent before
        it, as counted when the epic picked it up.
        """

    @property
    def profile_flow(self) -> bool: ...
    @property
    def profile_environment(self) -> bool: ...
    @property
    def backup(self) -> tuple[str, ...]:
        """The backup targets the epic goes to."""

    @property
    def usage(self) -> Usage:
        """What the epic has spent so far, how well that is known and what is API-equivalent.

        `cost_complete`, `cost_accounted` and `api_equivalent` among it. See
        `hmz.flows.Usage`; from a daemon too old to say `cost_accounted`, it is as
        `cost_complete` says, and from one too old to say `api_equivalent`, 0.
        """

    @property
    def agents(self) -> tuple[Opened, ...]:
        """Each session of the epic still open, oldest first."""

    @property
    def names(self) -> dict[str, str]:
        """Each agent role to the name of its agent, as started, or as checked before."""

    @property
    def attempt(self) -> str:
        """What this start is called: made with the `Run`, before anything is sent.

        `<daemon>_<rest>`, naming the daemon that checked the run (its machine, store and directory,
        as `session.hello` says it), where that daemon says one. `start()` reserves it as it
        attaches, so that `Epics.attempt` finds the start by it from then on, under way or
        done; the epic it makes says it, and its flow reads it as `ctx.attempt`. A daemon
        other than the one it names refuses to take it (`Epics.attempt` says what it knows).
        """

    @property
    def epic(self) -> str | None:
        """The epic's name, once there is one."""

    @property
    def running(self) -> bool:
        """`True` from `start()` until the epic ends."""

    @property
    def raised(self) -> BaseException | None:
        """`None` until the epic ends, then by its ending and the exception it names.

        `done`: `None`. `stopped`: `asyncio.CancelledError`, for an epic cancelled,
        interrupted or stopped from outside. `refused`: `Refused` (409),
        its `__cause__` the SDK's standalone protocol exception matching the flow error
        class outside `BudgetExceeded` the refusal was raised from -- what refused the
        epic before its flow was called, what the flow refused it for, or `CostUnknown`
        where under strict cost caps a turn spent what could not be counted -- where its
        ending names one, made as `failed`'s is.
        `budget`: the `BudgetExceeded` for the limit its ending names (`DurationExceeded`,
        `CostExceeded`, `OutputTokensExceeded`), or `BudgetExceeded` where it names none,
        as an older runner's does. `failed`: the SDK's standalone protocol exception
        matching the flow error class outside `BudgetExceeded` its ending names
        (`HarnessThrottled`, `EnvCommandFailed`, `FlowCancelled`, ...).
        Either is made with the ending's `why` as its message, `own` and `returncode` set
        as the ending carried them; a command's `stdout` and `stderr` are not carried.
        `failed` naming none, `crashed`, or a daemon lost for good: `RuntimeError` (`the
        daemon went away` for the last).
        """

    @property
    def result(self) -> Any:
        """`None` until the epic ends; then the flow's return value as JSON, the rest as text."""

    @property
    def strict_cost_caps(self) -> StrictCostCaps | None:
        """Whether strict cost caps are in effect for the epic, as the daemon's check read them.

        `None` where no check answered: a `git+` flow, checked only as it starts, and a
        daemon too old to say. The start reads the setting again, which may have changed
        since.
        """

    @property
    def holders(self) -> dict[str, tuple[Predicted, ...]] | None:
        """What would hold each agent role's agent, as the daemon's check predicts it.

        By role: every role a driver of Humanize's own fills, each route a turn of it can be
        taken at, its own first. `None` where no check answered: a `git+` flow, checked only
        as it starts. A check refused for a role nothing could hold raises `Refused` instead,
        whose `data["holders"]` holds the same in the daemon's words (`flows.check`).
        """

    def unreadable(self) -> str:
        """In words, every budget limit nothing the epic drives can enforce; `""` for none.

        Under strict cost caps, where the daemon's price list was stale or missing and no
        route whose harness cannot say what each model spends refused the check, that it
        needs refreshing before the cost limit can be checked: the start decides once it has
        been fetched.
        """

    def watch(
        self, listener: Callable[[str, str | None, dict[str, Any]], None]
    ) -> None:
        """Call `listener(agent, key, event)` for every event an agent reports, in order.

        `key` is the session's key or `None`; calls may come from any thread.
        """

    def opened(self, callback: Callable[[str, Opened], None]) -> None:
        """Call `callback(role, opened)` for every session opened, before any of its events."""

    def noticed(self, callback: Callable[[str], None]) -> None:
        """Call `callback(text)` with every notice of the epic."""

    def run(self) -> Any:
        """`start()`, wait for the end, then return `result` or raise `raised`.

        Needs no event loop of the caller's and blocks none the calling thread runs.
        """

    def start(self) -> None:
        """Start the epic and return once the daemon took the start or refused it.

        Where the daemon refuses the start or cannot be reached, the run ends with what
        `start` raises: `running` is `False` and `raised` that exception -- unless the
        epic's end came before the answer did, which stands, and `start` returns. One the
        epic refuses once it began -- before its flow ran, or its flow as it ran -- ends it
        as `refused` (see `raised`).

        Raises:
            Refused: The epic was refused before it was carried out.
            ConnectionError: The answer was lost -- the daemon's session, or its host's link,
                went before it came -- so the start may have been carried out: ask
                `Epics.attempt` with `attempt`.
            OSError: The daemon cannot be reached or started.
            RuntimeError: Called a second time.
        """

    def wait(self, timeout: float | None = None) -> bool:
        """Block until the epic ends or `timeout` seconds pass; return whether it ended."""

    def stop(self) -> None:
        """Stop the epic from any thread, without waiting for the flow to unwind."""

    def close(self) -> None:
        """`stop()`, force the epic if it is stopping, and let go of it without waiting."""

@dataclass(frozen=True, slots=True, kw_only=True)
class Ask:
    """One question an outworlder is asked, as `Run` hands it to an `OutworlderDriver`.

    `schema` is the ask's JSON Schema, `None` for text; `model` is `None` from a `Run`;
    `context` holds the blocks' JSON forms; `face` is the face's hash, `""` for none;
    `session` is `<role>/<n>`; `errors` are the `{"path", "message"}` of the answer
    last refused.
    """

    prompt: str
    schema: dict[str, Any] | None
    model: type[pydantic.BaseModel] | None = None
    context: tuple[dict[str, Any], ...] = ()
    face: str = ""
    session: str = ""
    errors: tuple[dict[str, Any], ...] = ()

class Refused(ValueError):  # noqa: N818
    """An epic or request refused: before anything of it ran, or, for an epic, by its flow.

    An epic's flow may raise it as it runs, after work of the epic was done; its end says
    `refused` then too (`Run.raised`).

    `str()` is the one sentence why (the daemon error's `message`); a causing exception
    is its `__cause__`. `code`: 400 a value refused, 403 out of reach, 404 not found,
    409 refused in the current state, 413 too large, 502 a program or service did not
    answer, 503 unreachable now, 0 refused in this process. `data`: the error's `data`,
    or `{}`.
    """

    code: int
    data: dict[str, Any]

class Flows:
    """The flows on offer in a workspace, asked of this machine's daemon (`flows.*`).

    `named` is a flow by the name it is offered under, as `Offer.name` says it. Every
    member raises `OSError` where the daemon cannot be reached or started.

    Bare names search user and installed flows. A workspace flow needs
    `@local/<id>`. The daemon's separate `flows.parse` call reads only agent and
    environment specs and loads no flow. Use `Hmz.read` to parse an `hmz run` line.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    @property
    def verses(self) -> Flowverses: ...
    def all(self) -> list[Offer]:
        """Every flow on offer, in offer order."""

    def about(self, named: str) -> str:
        """The flow's one-line description, or `""` for one that says none or is not on offer."""

    def declared(self, named: str) -> Declared:
        """What the flow declares now, and what the workspace last set it up with.

        Raises:
            Refused: 404, the flow is not on offer or cannot be loaded.
        """

    def resumes(self, named: str) -> bool:
        """Whether an epic of the flow can be picked up: `declared(named).resumable`.

        Raises:
            Refused: 404, the flow is not on offer or cannot be loaded.
        """

    def fork(self, named: str) -> str:
        """Copy the flow, the files it imports from its directory and its skills; return the copy.

        Return the directory on the daemon's machine, in the workspace's `.hmz/flows/`
        or the user's flows if `.hmz` is a former Humanize home. No installation record
        is copied.

        Raises:
            Refused: `named` is not a flow, is already a copy there, or the copy fails.
        """

    def running(self) -> tuple[LiveCall, ...]:
        """Every flow call in progress in the daemon, oldest first."""

class Flowverses:
    """The flowverses and the two places for your own flows, `local` and `user`.

    A flowverse is a directory or archive whose root `hmz.toml` says `type = "flowverse"`;
    it lists the flows it holds and the refs to flows it points at. Asked of this machine's
    daemon (`flowverses.*`, and `flows.list` for `holds`); every member but `plain` and
    `whence` raises `OSError` where it cannot be reached or started. A `flow` argument is
    the name it is offered under: `<id>` for `official`, `@<verse>/<id>` otherwise.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    def all(self) -> list[Flowverse]:
        """List all flowverses in offer order.

        After `official` come flowverses named by a ref, then those without a ref.
        Each group is sorted by flowverse name. `local` and `user` come last, in that order.
        """

    def nearest(self) -> list[Flowverse]:
        """Bare name lookup follows `all()` with `user` moved first and `local` omitted."""

    def find(self, name: str) -> Flowverse | None: ...
    def add(self, url: str, name: str = "") -> Flowverse:
        """Write a ref to the flowverse at `url` into the daemon's user flows, and fetch it.

        `url` is `git+<url>[@<ref>][#<dir>]`, an `https://` URL of an archive, or an absolute
        path to a directory or archive. It is named `name`, or the name `url` ends in where
        `name` is `""`. Nothing is installed.

        Raises:
            Refused: Another `url`, a name taken, reserved or not a valid directory name, a
                failed fetch, or no `hmz.toml` of type `flowverse` at its root; nothing is
                left written.
        """

    def fetch(self, name: str) -> Flowverse:
        """Fetch it again, discarding changes to a clone; installed flows are unchanged.

        Git clones are separate per source, including the ref and subdirectory.
        The tags of its refs' repositories are asked again when it is next listed.

        Raises:
            Refused: An unknown name, `local`, `user`, or the fetch fails.
        """

    def remove(self, name: str) -> bool:
        """Delete its ref, what was fetched and every flow installed from it.

        Returns whether it existed.

        Raises:
            Refused: `official`, `local` or `user`; 409 while an epic is going.
        """

    def holds(self, one: Flowverse) -> list[Offer]:
        """What it offers to run, each imported: installed flows, or the files of `local`/`user`."""

    def index(self, name: str) -> Index:
        """What it lists as last fetched; empty for `local`, `user`, unfetched or unknown."""

    def skipped(self) -> list[Skipped]:
        """Every ref to a flowverse of the user's or the workspace's passed over: its name taken."""

    def install(self, flow: str, version: str = "") -> list[Installed]:
        """Install a version of a flow; return the one flow installed.

        `version=""` is the default: the newest `v<semver>` or `<id>-v<semver>` tag that is
        not a prerelease, else the newest prerelease, else the one version there is. Another
        installed version is switched. A change of source, including a different Git
        ref or subdirectory, requires uninstalling first. Login details do not affect
        source identity. Installing copies files and executes none.

        Raises:
            Refused: A change of source, an unknown or unfetched flowverse, flow or
                version, a version with no `hmz.toml` of type `flow` and that id, or a failed
                fetch or copy. 409 while an epic is going.
        """

    def uninstall(self, flow: str) -> bool:
        """Remove an installed flow; return whether it was installed.

        Raises:
            Refused: It cannot be removed; 409 while an epic is going.
        """

    def installed(self) -> list[Installed]:
        """Every installed flow, by flowverse then id."""

    def updates(self) -> list[Update]:
        """Every installed flow at a `v<semver>` tag with a newer one from the same source."""

    def edited(self, one: Flowverse) -> bool:
        """Whether its clone holds changes a fetch would discard; `False` for a non-clone."""

    def plain(self, url: str) -> str:
        """`url` with credentials removed."""

    def whence(self, one: Flowverse, nowhere: str = "-") -> str:
        """The credential-free URL, or where the flows are.

        `local`: `your own flows in .hmz/flows`; `user`: `your own flows in <dir>`, the
        user's flows in this machine's data directory, a leading home written `~`; `nowhere`
        for a directory nothing names any more.
        """

class EnvDrivers:
    """The env drivers of a workspace and its daemon's machine (`envdrivers.*`).

    An env driver is a directory or archive whose root `hmz.toml` says
    `type = "env-driver"`. An id resolves in order to a user driver (`user`), one installed
    from a flowverse (`flowverse`) or one shipped in hmz (`builtin`). A project source
    under `.hmz/envdrivers` requires `install` first. Reinstall after editing the source.
    Every member raises `OSError` where the daemon cannot be reached or started.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    def all(self) -> list[EnvDriverRecord]:
        """The driver each id is answered by, by id."""

    def find(self, id: str) -> EnvDriverRecord | None:  # noqa: A002
        """The driver `id` is answered by, or `None` for one no place holds."""

    def install(self, source: str, version: str = "") -> EnvDriverRecord:
        """Install a driver and the Python packages its `dependencies` name; return it.

        `source` is `@<verse>/<id>`, one the fetched flowverse lists, installed into that
        flowverse's drivers, `version` being one of its versions or `""` for the default; or
        an absolute path to a directory or archive on the daemon's machine,
        `git+<url>[@<ref>][#<dir>]` or an `https://` archive URL, installed into the user
        drivers, `version` being `""`. An installed one of the same id is replaced. Installing
        copies files and runs `uv pip install --target`; it executes no file of the driver.

        Raises:
            Refused: No env driver there, a `version` for a source that is no flowverse's, a
                `requires-python` excluding the daemon's Python, `uv` missing, or a failed
                fetch or install; 409 while an epic is going.
        """

    def remove(self, id: str) -> bool:  # noqa: A002
        """Remove the nearest installed copy of `id`, or `@<verse>/<id>`'s; return whether one was.

        Raises:
            Refused: A project source or a driver without an install record.
                Also refused with 409 while an epic is going.
        """

class HarnessDrivers:
    """The harness drivers of a workspace and its daemon's machine (`harnessdrivers.*`).

    A harness driver drives one coding agent CLI. A harness driver package is a directory or
    archive whose root `hmz.toml` says `type = "harness-driver"`. Names resolve in order to
    user drivers (`user`), drivers installed from a flowverse (`flowverse`) and those shipped
    in hmz (`builtin`). Project sources under `.hmz/harnessdrivers` require `install` first.
    Reinstall after edits. Listing can import active and shadowed drivers on the daemon.
    Every member raises `OSError` where the daemon cannot be reached or started.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    def all(self) -> list[HarnessDriverPackage]:
        """Every driver: the package each id is answered by, by id."""

    def find(self, id: str) -> HarnessDriverPackage | None:  # noqa: A002
        """The driver `id` -- its id or any alias -- is answered by, or `None` for none."""

    def install(self, source: str) -> HarnessDriverPackage:
        """Install a harness driver package and the Python packages its `dependencies` name.

        `source` is an absolute path to a directory or archive on the daemon's machine,
        `git+<url>[@<ref>][#<dir>]` or an `https://` archive URL, installed into the user
        harness drivers. An installed one of the same id is replaced. The daemon
        attempts to load the installed driver and the other active and shadowed packages
        when building its response. Returns the installed package.

        Raises:
            Refused: No harness driver there, `@<verse>/<id>`, a `requires-python` excluding
                the daemon's Python, `uv` missing, or a failed fetch or install; 409 while an
                epic is going.
        """

    def remove(self, id: str) -> bool:  # noqa: A002
        """Remove the user's installed copy of `id`; return whether there was one.

        Raises:
            Refused: A project source or a driver without an install record.
                Also refused with 409 while an epic is going.
        """

class Accounts:
    """Accounts per backend, as this machine's daemon holds them.

    A `cli` is a backend's name; `name=""` is the daemon's machine's own sign-in of it. No
    member hands back the value of an account's variable. Every member but `asks` and `env`
    calls the daemon, started where none runs, and raises `OSError` where it cannot be reached.
    """

    def all(self, cli: str = "") -> list[Provider]:
        """Every account somebody made, or every one of `cli`, by backend then name."""

    def ways(self, cli: str) -> tuple[Way, ...]:
        """Every way the backend can be signed into, in offer order; `()` for an unknown one."""

    def way(self, cli: str, name: str) -> Way | None: ...
    def find(self, cli: str, name: str) -> Provider | None:
        """The account; for `name=""`, the machine's own sign-in of a backend the daemon drives."""

    def make(
        self,
        cli: str,
        name: str,
        way: Way | str,
        answers: Mapping[str, str] | None = None,
    ) -> Provider:
        """Have the daemon make an account from a way, or a way's name, and its answers.

        Raises:
            Refused: An unknown way, one that runs the backend's own sign-in (`terminal`),
                a variable left unanswered or an invalid name (`code` 400); a name taken
                (409).
        """

    def correct(
        self, cli: str, name: str, answers: Mapping[str, str] | None = None
    ) -> Provider:
        """Have the daemon write the account again, each variable not answered unchanged.

        Raises:
            Refused: No such account (`code` 404); a variable its way does not ask, or a way
                that is `terminal` (400).
        """

    def sign_in(
        self,
        provider: Provider,
        way: Way | str,
        answers: Mapping[str, str] | None = None,
    ) -> int:
        """Sign the account in by the backend's own sign-in, on this process's terminal.

        The daemon makes the account where there is none of that name and says what the
        sign-in runs (`accounts.login`), which runs here with this process's streams.
        Returns its exit status, 128 plus a signal that ended it, or 0 for a way that is not
        `terminal`.

        Raises:
            Refused: An unknown way, a variable left unanswered or an invalid name (`code`
                400); a name taken by an account made another way (409).
        """

    def asks(self, way: Way, given: Mapping[str, str]) -> list[str]:
        """The way's variables that `given` leaves unanswered and that have no `fixed` value."""

    def serves(self, one: Provider) -> tuple[str, ...]:
        """The other backends the account's credentials can run."""

    def copies(self, one: Provider, cli: str) -> Provider:
        """Have the daemon write the same account, under its name, for another backend.

        Raises:
            Refused: No such account (`code` 404); a backend that cannot use it (400).
        """

    def remove(self, cli: str, name: str) -> bool:
        """Have the daemon delete the account and its credentials; return whether it existed.

        Raises:
            Refused: `name` is `""` (`code` 400).
        """

    def env(self, said: str) -> dict[str, str]:
        """`NAME=VALUE` lines as a mapping; blank and `#` lines are skipped.

        Raises:
            ValueError: A line that is not `NAME=VALUE`.
        """

    def models(self, cli: str, provider: str = "") -> tuple[Model, ...]:
        """What the backend last reported it runs as the account; `()` if never asked."""

    def asked(self, cli: str, provider: str = "") -> str:
        """When `models` was last asked, as `YYYY-MM-DDTHH:MM:SSZ`, or `""`."""

    def stale(self, cli: str, provider: str = "") -> bool:
        """Never asked, or last asked over a week ago."""

    def ask(
        self, cli: str, provider: str = "", seconds: float | None = None
    ) -> tuple[Model, ...]:
        """Have the daemon ask the backend for its models, keep and return them.

        `()` for a backend that does not answer, or not within `seconds`; the daemon keeps
        what it says after `seconds` all the same.

        Raises:
            Refused: No such account (`code` 404).
        """

class Machines:
    """Saved execution machines, as this machine's daemon holds them (`machines.*`).

    A `driver` is the id of an env driver the daemon finds -- `ssh`, `docker`, `swarm`,
    `apple-container`, `slurm`, or one installed as a package -- and every machine is the
    same record whatever its driver: its `config`, which that driver's `Config` checks, and
    its `workdir`, `fallback`, and `auto`. What a driver finds and every machine reached are
    the daemon's machine's. Every member calls the daemon, started where none runs, and
    raises `OSError` where it cannot be reached.
    """

    def kinds(self) -> list[str]:
        """Every driver an environment can be put on, as `-e` spells it, `local` first."""

    def drivers(self) -> list[MachineDriver]:
        """Every driver a machine may be saved for, all but `local`, with its `Config`'s schema."""

    def list(self, driver: str = "") -> builtins.list[MachineRecord]:
        """Every saved machine, or every one of `driver`, by driver then name."""

    def all(self, driver: str = "") -> builtins.list[MachineRecord]:
        """Alias of `list(driver)`."""

    def find(self, driver: str, name: str) -> MachineRecord | None: ...
    def new(
        self,
        driver: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        auto: bool = False,
    ) -> MachineRecord:
        """Build a machine without saving it; a field of `config` left out is its default.

        Values are checked by the driver's `Config`, through the daemon, when the machine is
        saved or checked.

        Raises:
            ValueError: A driver no machine may be saved for, or a field its schema has not.
        """

    def set(self, machine: MachineRecord, *, replace: bool = True) -> MachineRecord:
        """Have the daemon save the machine (`machines.set`); return it as saved.

        Raises:
            Refused: An invalid machine (`code` 400, the `Config`'s message); the name is
                taken when `replace=False` (409).
        """

    def add(self, machine: MachineRecord) -> MachineRecord:
        """Have the daemon save a new machine (`replace=False`); return it as saved.

        Raises:
            Refused: An invalid machine (`code` 400, the `Config`'s message); the name is
                taken (409).
        """

    def write(self, machine: MachineRecord) -> MachineRecord:
        """Have the daemon save the machine, replacing any of its name; return it as saved.

        Raises:
            Refused: An invalid machine (`code` 400, the `Config`'s message).
        """

    def remove(self, driver: str, name: str) -> bool:
        """Have the daemon delete the machine; return whether it existed."""

    def discover(
        self, driver: str, source: str | None = None
    ) -> builtins.list[Discovered]:
        """The machines `driver` finds set up on the daemon's machine, as it would save them.

        `source` is where it looks, as it reads it (for `ssh`, an ssh config file), else its
        default. Save one with `add(new(driver, found.name, found.config))`.

        Raises:
            OSError: The driver cannot be found or started, or failed looking.
        """

    def check(self, machine: MachineRecord, seconds: float = 30.0) -> Checked:
        """Have the daemon reach the machine as given, saved or not, by its driver's check.

        Waits at most `seconds` for the answer, never prompts for a password and raises
        only `OSError`: a machine that does not answer, or is invalid, is reported
        unreached, with why.
        """

class Runtimes(Machines):
    """Backward-compatible alias for `Machines` delegating to the `machines.*` daemon family."""

class NousBook:
    """The nous this machine's daemon has written.

    A nous is `<backend>[@<provider>]/<model>[:<effort>]`, or virtual. Every member that
    reads or writes what is written asks the daemon (`nous.*`) in a session of its own;
    `spec`, `reads`, `graph` and `shown` ask nothing. A nous is looked up as `reads`
    spells it, so one named by another name of its backend is not found.
    """

    @property
    def default(self) -> str:
        """`"exponential-jitter"`."""

    def all(self) -> list[Nous]:
        """Every nous written, in order."""

    def policies(self) -> tuple[Policy, ...]:
        """`none`, `constant`, `linear`, `exponential`, `exponential-jitter`, `fibonacci`."""

    def named(self, policy: str) -> Policy | None: ...
    def strategies(self) -> tuple[Strategy, ...]:
        """The strategies the daemon's balance nodes pick by."""

    def reads(self, said: str) -> str:
        """The canonical spelling of a concrete nous, a virtual one's name, or `""`.

        Read from its words alone: `auto` is no effort, and a backend is not checked
        against those hmz drives nor its other names resolved.
        """

    def spec(
        self, backend: str, model: str, provider: str = "", effort: str = ""
    ) -> str:
        """The concrete nous `<backend>[@<provider>]/<model>[:<effort>]`."""

    def rule(self, said: str) -> Nous:
        """The nous under `said`, else under `said` without its effort, else an empty one."""

    def graph(self, said: object) -> Graph | None:
        """Read a nous graph, also with `nodes` as a list and `among` as nous or `{nous, weight}`.

        Raises:
            TypeError: Any other shape.
        """

    def shown(self, graph: Graph | None) -> dict[str, Any] | None:
        """The graph as `{start, nodes}`, or `None` for `None`."""

    def check(self, nous: Nous, among: Sequence[Nous] | None = None) -> Nous:
        """The nous as `put` would write it beside `among` (default: all); writes nothing.

        Names are read as `reads` reads them, so `put` may still be refused what this
        passes, as a virtual nous named as a backend is.
        """

    def checked(self, name: str, graph: Graph) -> Graph:
        """As `check`, for one graph of the nous `name`."""

    def put(self, nous: Nous) -> Nous:
        """Write the nous and return it as written.

        `write`, `retrying` and `then` do the same.

        Raises:
            ValueError: The daemon refuses the nous or its graph (`Refused`).
        """

    def write(
        self,
        name: str,
        *,
        tries: int = 0,
        policy: str = "",
        timeout: float = 0.0,
        graph: object = None,
        then: object = None,
    ) -> Nous: ...
    def faults(self) -> tuple[str, ...]:
        """Every fault class, then `*`."""

    def retrying(self, said: str, tries: int, policy: str, timeout: float) -> Nous: ...
    def then(self, said: str, to: Graph | Sequence[str] | None) -> Nous: ...
    def renamed(self, said: str, name: str) -> Nous:
        """Rename a virtual nous.

        Raises:
            ValueError: `said` is no virtual nous, or `name` is taken.
        """

    def entry(self, said: str) -> str:
        """The concrete nous a walk of `said` starts at."""

    def clear(self, said: str) -> bool:
        """Remove the nous; return whether there was one.

        Raises:
            ValueError: A virtual nous another nous names.
        """

class Epics:
    """The epics of a workspace, as this machine's daemon holds them, by name.

    Every `epic` argument is an epic's name. Each call is a session with this machine's
    daemon, started where none runs; the SDK reads no epic's files. Every method but `read`
    raises `Refused` (code 404) for a name no epic has, and every one raises `OSError`
    where the daemon cannot be reached or started, and `Refused` with data `{lost: true}`
    where its answer was lost. For an epic whose record is there and
    cannot be read now, `read`, `standing` and `picks_up` raise `OSError`, `going` says
    `True`, and the others raise `Refused` (code 503).
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        """`workspace` `None` is the current directory at each call."""

    def all(self) -> list[str]:
        """The name of every epic of the workspace, oldest first.

        One whose record cannot be read now among them, kept where the workspace's epics
        are (`read` raises `OSError` for it): which workspace it is of cannot be read. Raises
        `Refused` (code 503) where the directory the workspace's epics are kept in cannot be
        listed, and `OSError` where the epics changed while they were being listed, each of
        a few listings, or the daemon says not which epics it cannot read.
        """

    def every(self) -> list[str]:
        """The name of every epic of every workspace the daemon holds, oldest first.

        One whose record cannot be read now among them; `OSError` as for `all`.
        """

    def read(self, epic: str) -> Ran | None:
        """The epic, or `None` for a name no epic has."""

    def tree(self, epic: str) -> tuple[Called, ...]:
        """Every flow call of the epic, as a tree."""

    def sessions(self, epic: str) -> list[Session]:
        """Every session of the epic, across its records, oldest first."""

    def opened(self, epic: str) -> dict[str, list[str]]:
        """Each agent's name to the ids of the sessions it opened."""

    def resumed(self, flow: str) -> str | None:
        """The epic `resume=True` of `flow` would pick up, or `None`.

        Asked of the flow as it is on offer, and chosen by its canonical ref as `Hmz.run`
        chooses one: what else stands in the way of picking that one up (`barred`)
        refuses the run, never an older epic in its place.

        Raises:
            Refused: 404, `flow` is not on offer or cannot be loaded.
        """

    def attempt(self, attempt: str) -> tuple[str, str]:
        """Where one start of an epic of the workspace is, by what it is called (`Run.attempt`).

        `("present", <epic>)` for the epic it made; `("pending", "")` for one reserved by
        a starter still attached, or taken by a host whose run has not put its epic in place
        nor ended; `("absent", "")` for one neither under way nor made, as far as every host
        of the workspace and every epic kept for it could say; `("unknown", "")` where one of
        them could not, or more than one epic says it, or where the attempt names another
        daemon than this machine's (on another machine, store or directory), which cannot
        have seen it -- though the one epic in place that says it is `present` all the same.
        Of the epics of this machine's daemon.
        """

    def standing(self, epic: str) -> Standing:
        """Whether it can be picked up now, every part of it from one reading (`runs.get`).

        Raises:
            OSError: Its record cannot be read now.
        """

    def picks_up(self, epic: str) -> bool:
        """Whether a run can pick it up now, as `standing(epic).picks_up` says.

        Raises:
            OSError: Its record cannot be read now.
        """

    def foreign(self, epic: str) -> str:
        """Why an imported epic cannot be picked up here, or `""`."""

    def going(self, epic: str) -> bool:
        """Whether the epic may still be going, in any process.

        Its `standing`'s `liveness` is not `stopped`, or its record cannot be read now.
        """

    def ending(self, epic: str) -> str:
        """`done`, `failed`, `stopped`, `running` or `unfinished`, as `going` reads it.

        `running` while it may be going, as one closing may be; `unfinished` if abandoned.
        """

    def state(self, epic: str) -> dict[str, Any]:
        """The `ctx.state` the epic's own flow kept, `{}` for none.

        Raises `OSError` where what it kept cannot be told: its journal cannot be read
        whole, or is not there for a flow that keeps one.
        """

    def traced(
        self,
        epic: str,
        *,
        output: str | os.PathLike[str] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> tuple[Path, dict[str, Any]]:
        """Have the daemon gather the epic's sessions into a Chrome trace; return path and trace.

        Written to `output` alone, its directories made; for `None`, by the daemon into
        the epic's `traces/`, the path returned being on the daemon's machine. `start`
        and `end` take any wording `dateparser` reads.

        Raises:
            Refused: A time that cannot be read (code 400).
            OSError: `output` cannot be written.
        """

    def transcripts(self, epic: str) -> list[dict[str, Any]]:
        """What each session said and did, from its logs; writes nothing."""

    def timeline(self, epic: str) -> Timeline:
        """The epic as an Exomyth timeline; writes nothing."""

    def artifacts(self, epic: str) -> list[dict[str, Any]]:
        """List the files registered for the epic, with verified availability status."""

    def artifact(self, epic: str, digest: str) -> bytes:
        """Read and return the verified bytes of one artifact blob of the epic.

        Raises:
            Refused: Malformed digest (code 400), unregistered/missing/omitted artifact
                (code 404), or blob failing size/digest verification (code 409).
        """

    def bundled(
        self,
        epic: str,
        *,
        output: str | os.PathLike[str],
        artifacts: bool = False,
    ) -> tuple[Path, dict[str, Any]]:
        """Write the epic, credentials struck out, as one `.hmzepic`; return its path and manifest.

        `output` is the file, or a directory to write `<name>.hmzepic` into: one there
        is, or a path ending in a separator. Its directories are made; a file already
        there is replaced. Pass `artifacts=True` to carry registered artifact bytes too.
        """

    def imported(self, archive: str | os.PathLike[str]) -> str:
        """Have the daemon read a `.hmzepic` back as an epic of where it ran; return its name.

        Raises:
            Refused: Not a `.hmzepic` or an unsafe member (code 400), or the epic already
                present (code 409).
            OSError: `archive` cannot be read.
        """

class Client:
    """One session with one daemon; a context manager, closed to end it.

    Made by `local`, `named` and `Remotes.client`, never by its constructor.

    `call` makes any call of `protocol/daemon/openrpc.json`. Each attribute that is `Any`
    here makes the calls of one group of those methods under Python names. Those names and
    what they answer are for Humanize's own clients of the same version, and may change in
    any release; any other program uses `call`, or `Hmz`.
    """

    standing: str
    """Why what was reached on the machine of `named` is not of this version, or `""`."""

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
        """A session with this machine's daemon, started where none runs unless not `start`.

        It downloads nothing. `name` is what the client is called, `""` for this machine's
        host name. `ai-chan` goes over the link `HUMANIZE_AICHAN_LINK` names, and starts
        none. `newest` has the daemon learn the newest release first, for `newer`.
        `seconds` is how long the daemon is given to answer.

        Raises:
            OSError: It cannot be reached or started, there is no `hmz-daemon` to start, or
                it speaks another protocol (`errno.EADDRINUSE`).
        """

    @classmethod
    def named(
        cls,
        name: str,
        *,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
        install: bool = False,
        update: bool = True,
    ) -> Client:
        """A session with the daemon registered as `name`, over the first route that answers.

        `install` and `update` are as for `Remotes`. It waits until the daemon is reached
        or has failed.

        Raises:
            LookupError: No daemon is registered by that name.
            OSError: It cannot be reached, saying why; it speaks another protocol
                (`errno.EADDRINUSE`).
        """

    @property
    def version(self) -> str:
        """The daemon's version."""

    @property
    def protocol(self) -> str:
        """The daemon's protocol version."""

    @property
    def newer(self) -> str:
        """A release newer than the daemon's, as it last learned of one, or `""`."""

    @property
    def device(self) -> str:
        """The name of the secret this session was let in by; `local` on a trusted route."""

    @property
    def daemon(self) -> str:
        """Which daemon this is, as `session.hello` says it, or `""`."""

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        """Make one call and return its result; `idem` is the key a write is made once under.

        Raises:
            Refused: The daemon's error; or code 503 where the session has ended, with
                `data` `{"lost": True}` where the call may have been carried out.
            TimeoutError: No answer within `seconds`.
        """

    def heard(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        """Call `listener(method, params)` with every notification, in order, on a thread.

        Raises:
            RuntimeError: This client has a listener already.
        """

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the session to end; return whether it has."""

    def close(self) -> None:
        """Let go of the session; every epic goes on."""

    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...
    @property
    def accounts(self) -> Any: ...
    @property
    def aichan(self) -> Any: ...
    @property
    def backups(self) -> Any: ...
    @property
    def btw(self) -> Any: ...
    @property
    def chats(self) -> Any: ...
    @property
    def envdrivers(self) -> Any: ...
    @property
    def envs(self) -> Any: ...
    @property
    def epics(self) -> Any: ...
    @property
    def files(self) -> Any: ...
    @property
    def flows(self) -> Any: ...
    @property
    def flowverses(self) -> Any: ...
    @property
    def harnessdrivers(self) -> Any: ...
    @property
    def harnesses(self) -> Any: ...
    @property
    def hosts(self) -> Any: ...
    @property
    def machines(self) -> Any: ...
    @property
    def notices(self) -> Any: ...
    @property
    def nous(self) -> Any: ...
    @property
    def paths(self) -> Any: ...
    @property
    def runs(self) -> Any: ...
    @property
    def runtimes(self) -> Any: ...
    @property
    def secrets(self) -> Any: ...
    @property
    def settings(self) -> Any: ...
    @property
    def workspaces(self) -> Any: ...

@dataclass(frozen=True, slots=True)
class Route:
    """One way to reach a daemon; `str()` writes what `parse` reads back as the same route.

    `kind` is `unix`, `tcp`, `ssh`, `wsl` or `p2p`. `host` and `port` are of `tcp` and
    `ssh`, `user` and `options` (ssh keyword, value) of `ssh`, `path` of `unix`, and `name`
    is the distribution of `wsl`; each is empty where the route names none.
    """

    kind: str
    host: str = ""
    port: int | None = None
    user: str = ""
    path: str = ""
    name: str = ""
    options: tuple[tuple[str, str], ...] = ()

    @classmethod
    def parse(cls, text: str) -> Route:
        """Read a route.

        Raises:
            ValueError: `<text> is not a route.`
        """

    @property
    def trusted(self) -> bool:
        """Whether it takes no secret: `unix`, `ssh` and `wsl`."""

class Remotes:
    """The registered daemons of other machines, each reached as it is first asked for.

    One that is lost is reached again, after 1 second at first and 60 at most.

    `install` is what is done where a machine has no program of Humanize: `False` puts
    nothing there, `True` provisions it, and `None` has the daemon `asking` until `answer`.
    `update` is whether a machine of another release is provisioned with this one's
    programs; an SDK of no release leaves it as it is. `kind` is what `session.hello` says
    this client is.
    """

    def __init__(
        self,
        *,
        install: bool | None = False,
        update: bool = True,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
    ) -> None: ...
    def state(self, name: str) -> dict[str, str]:
        """`{state, detail, version}` of a daemon.

        `state` is `idle`, `connecting`, `asking`, `installing`, `up` or `failed`; `local`
        is always `up`.
        """

    def connect(self, name: str) -> dict[str, str]:
        """Start reaching a daemon, at once where it had failed; return its `state`.

        Raises:
            LookupError: No daemon is registered by that name.
            RuntimeError: These were closed.
        """

    def answer(self, name: str, install: bool) -> dict[str, str]:
        """Answer a daemon that is `asking`; return its `state`.

        `True` holds until these are closed or its routes change. `False` fails it until
        `connect`. A daemon that is not `asking` is left as it is.
        """

    def client(self, name: str) -> Client:
        """A client of the one session to a daemon, reached first; closing it keeps the session.

        Raises:
            LookupError: No daemon is registered by that name.
            RuntimeError: It is not up within 30 seconds, is `asking`, or failed; `state`
                says which.
        """

    def close(self) -> None:
        """End every session and every process started for one."""

class Channel(Protocol):
    """A way to run commands on one machine, as a caller of `Programs` has it.

    `Programs` does everything that it does on that machine through `run`.
    """

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        """Run `argv` there, read by no shell on the way, and return its exit status.

        `stdin` is what the command reads, nothing for `None`. `heard` is given each line it
        writes to standard output and standard error, without its line end.

        Raises:
            OSError: The machine cannot be reached.
        """

class Programs:
    """The programs of Humanize on one machine: `hmz-daemon`, `hmz-connector`, `coganchor`.

    `at` is `local`, an `ssh://` or `wsl` route as `Route` reads it, or a `Channel`.
    Constructing it reaches nothing.

    Raises:
        ValueError: `at` is none of these.
    """

    def __init__(self, at: str | Channel = "local") -> None: ...
    def probe(self) -> Probed:
        """What is on the machine; changes nothing there.

        Raises:
            Unreachable: The machine cannot be reached, or did not answer in 60 seconds.
        """

    def provision(
        self,
        *,
        source: Literal["auto", "fetch", "push"] = "auto",
        heard: Callable[[Progress], None] | None = None,
    ) -> Provisioned:
        """Have the programs of this SDK's release there.

        `fetch` has the machine download the archive, `push` downloads it here and sends it,
        and `auto` is `fetch`, then `push` where the machine cannot. All three are the same
        for `local`. `heard` is called on the calling thread. It installs no signal handler
        and writes to no stream. Once it has put them there, it removes those of every other
        release but the one put there last before, and those that `remove` keeps as in use.

        Raises:
            Unfetched: The archive could not be downloaded, or this SDK is of no release.
            Untrusted: The archive is not the one of this release.
            Unsupported: No build is for the machine, it lacks `sh`, `tar` or another
                program this needs, which the message names, or the directory of this
                release there holds the programs of another platform, which are left as they
                are.
            Unreachable: The machine cannot be reached, or 900 seconds passed.
            ProvisionError: The programs could not be written there.
        """

    def remove(self, *, keep: int = 2) -> list[str]:
        """Remove the programs of all but `keep` releases; return the versions removed.

        This SDK's own release is kept first, then those put there last. The programs that a
        running daemon or flow runner was started from, or that the login service names, are
        kept too, and are not counted; so are, on a machine other than this one, those that
        `~/.local/bin/hmz-daemon` or `~/.local/bin/hmz-connector` there leads to.

        Raises:
            ValueError: `keep` is under 1.
            Unreachable: As for `probe`.
            ProvisionError: Some could not be removed.
        """

class ProvisionError(OSError):
    """A machine could not be given the programs; its message is one sentence why."""

class Unfetched(ProvisionError):  # noqa: N818
    """The archive could not be downloaded; the message names it, never a proxy's address."""

class Untrusted(ProvisionError):  # noqa: N818
    """The archive's SHA-256 is not the one this SDK states."""

class Unsupported(ProvisionError):  # noqa: N818
    """No build is for the machine, or it lacks a program that this needs.

    Or its directory of this release holds the programs of another platform.
    """

class Unreachable(ProvisionError):  # noqa: N818
    """The machine could not be reached, or did not answer in time."""

# Returned types: not offered names, and not importable from here.

@type_check_only
@dataclass(frozen=True, slots=True)
class Probed:
    """What `Programs.probe` found.

    `system` is `linux`, `darwin` or as `uname -s` says it in small letters; `arch` is
    `x86_64`, `aarch64` or as `uname -m` says it. `versions` are the releases whose programs
    are there, the one put there last first; `ready` whether this SDK's is among them.
    `earlier` is the version of an `hmz` on `PATH` there, or `""`. `daemon` is whether one
    runs there.
    """

    system: str
    arch: str
    versions: tuple[str, ...]
    ready: bool
    earlier: str
    daemon: Literal["none", "running", "unknown"]

@type_check_only
@dataclass(frozen=True, slots=True)
class Provisioned:
    """`version` of the programs, their directory `at` on that machine, and `how` they came."""

    version: str
    at: str
    how: Literal["there", "fetched", "pushed"]

@type_check_only
@dataclass(frozen=True, slots=True)
class Progress:
    """One step of `Programs.provision`; `done` of `size` bytes, `size` 0 where not known."""

    step: Literal["probing", "fetching", "sending", "unpacking"]
    done: int
    size: int

@type_check_only
class EnvDriverInstall:
    """What an installed driver's `.installed.json` says: `url` is credential-free."""

    version: str
    commit: str
    url: str
    path: str

@type_check_only
class EnvDriverRecord:
    """One env driver.

    `origin` is `user`, `flowverse` or `builtin`; `verse` is its flowverse or `""`;
    `at` its directory or archive and `site` the directory its dependencies are installed in,
    `""` for none, both on the daemon's machine; `object` is `<module>:<attr>`; `pool` is
    `accelerated`, `compute` or `none`; `installed` is `None` for one no install put there;
    `ready` is whether `site` is `""` or there.
    """

    id: str
    name: str
    description: str
    origin: str
    verse: str
    at: str
    object: str
    env_mixins: tuple[str, ...]
    pool: str
    here_default: bool
    dependencies: tuple[str, ...]
    requires_python: str
    url: str
    installed: EnvDriverInstall | None
    site: str
    ready: bool

@type_check_only
class HarnessDriverInstall:
    """What an installed driver package's `.installed.json` says: `url` is credential-free."""

    version: str
    commit: str
    url: str
    path: str

@type_check_only
class HarnessDriverPackage:
    """One harness driver.

    `name` is the product it drives; `origin` is `user`, `flowverse` or `builtin`;
    `verse` is its flowverse or `""`; `at` its directory or archive and `site` the directory
    its dependencies are installed in, `""` for none, both on the daemon's machine; `object`
    is `<module>:<attr>`; `aliases` every other name `-a` may call it; `agent_mixins` the
    agent mixins it serves as `agent-mixins` spells them; `reflective` the modes of a
    reflective tool it takes; `environment` whether its turns work in an environment;
    `installed` is `None` for one no install put there; `ready` is whether `site` is `""` or
    there; `loads` whether its object imports and is a harness driver, `error` why not or `""`.
    """

    id: str
    name: str
    description: str
    origin: str
    verse: str
    at: str
    object: str
    aliases: tuple[str, ...]
    agent_mixins: tuple[str, ...]
    reflective: tuple[str, ...]
    environment: bool
    dependencies: tuple[str, ...]
    requires_python: str
    url: str
    installed: HarnessDriverInstall | None
    site: str
    ready: bool
    loads: bool
    error: str

@type_check_only
class Settings:
    """`Hmz.workspace`'s settings and its machine's, as `settings.*` of the daemon has them.

    Each call is a session of its own; the workspace is sent as a whole path.
    """

    def get(self) -> dict[str, Any]:
        """What `settings.get` answers for the workspace."""

    def set(self, **settings: Any) -> dict[str, Any]:
        """Write the settings given, as `settings.set` takes them; answer as `get`.

        Raises:
            Refused: A value the setting does not take, or a workspace that is no
                directory; nothing is written.
            TypeError: A setting `settings.set` has no parameter for.
        """

    def forget(self) -> bool:
        """Forget what the workspace was set up with; whether there was anything."""

@type_check_only
class Runner: ...

@type_check_only
class OutworlderDriver(Protocol):
    """What answers a `Run`'s `Outworlder` roles; it claims every one of them.

    Each question is `run(ask, role)`: a text return answers as text, a mapping or
    model answers a schema (or as JSON text without one). An answer refused for its
    schema is asked again with `errors`, three tries in all. Raising, returning `""` or
    a third refusal answers nothing, as an away role would, and sets the role away
    until `away_for` says otherwise. `show(context, session, role)`, where present,
    gets what the flow shows. A `Run` never calls `mount`.
    """

    def away_for(self, role: str) -> bool: ...
    async def run(
        self, ask: Ask, role: str
    ) -> str | pydantic.BaseModel | Mapping[str, Any]: ...
    # Optional, called only where the driver has them:
    # def show(self, context: tuple[dict[str, Any], ...], session: str, role: str) -> None
    # def mount(self, face: hmz.flows.Face) -> None

@type_check_only
class Backups:
    """This machine's daemon's backup targets; every `epic` argument is an epic's name.

    Every method raises `OSError` where the daemon cannot be reached or started.
    """

    def targets(self) -> tuple[Target, ...]:
        """Every backup target in the settings, in order."""

    def defaults(self) -> tuple[str, ...]:
        """The names of the default targets."""

    def push(self, epic: str, names: Iterable[str] | None = None) -> tuple[str, ...]:
        """Have the daemon queue backups of the epic; return the targets queued for.

        To `names`, else the epic's own targets, else the defaults; `()` where there is no
        target at all.

        Raises:
            Refused: A name no target has (code 400), or no epic (code 404).
        """

    def state(self, epic: str) -> dict[str, dict[str, Any]]:
        """Each target ever used to `at`, `ok`, `error` and `why` of its last backup."""

    def wait(self, seconds: float | None = None) -> bool:
        """Wait at most `seconds` for what `push` queued here; return whether none is left."""

    def listed(self, name: str) -> list[Stored]:
        """Have the daemon fetch the target; return every epic and chat it holds, oldest first.

        Raises:
            Refused: An unknown target (code 400).
            OSError: git fails or times out.
        """

    def pulled(self, name: str, key: str) -> str:
        """Have the daemon download the epic (or chat) at `key`; return its name.

        It lands as an import would.

        Raises:
            Refused: An unknown target, a key naming nothing, a bad layout, or the epic
                already present (code 400).
            OSError: git fails.
        """

@type_check_only
@dataclass(frozen=True)
class Target:
    """`policies` of `session`, `interval`, `end`; `every` in minutes."""

    name: str
    url: str
    branch: str
    policies: tuple[str, ...]
    every: int
    default: bool

@type_check_only
@dataclass(frozen=True)
class Stored:
    """An epic (or chat) a target holds; `key` is `<machine>/<workspace>/<epic>`.

    `epic` is a chat's name where `chat`; `here` whether the daemon's machine holds it.
    """

    key: str
    machine: str
    workspace: str
    epic: str
    flow: str
    task: str
    began: str
    ended: str
    how: str
    head: str
    chat: bool
    here: bool

@type_check_only
class Daemons:
    """Other machines' daemons, `{name, routes, secret}`; `local` (this one) is not written."""

    def all(self) -> list[dict[str, Any]]:
        """Every daemon written, in order; `secret` only where written, bad entries skipped."""

    def find(self, name: str) -> dict[str, Any] | None: ...
    def write(
        self, name: str, fields: dict[str, Any], *, replace: bool = False
    ) -> dict[str, Any]:
        """Write the daemon of `fields`' `routes` and optional `secret`; return it as written.

        Raises:
            ValueError: It cannot be one: an untrusted route without a secret
                (`<route> needs the secret of the daemon it reaches.`), or an invalid
                secret.
            FileExistsError: The name is taken and not `replace`.
            OSError: The write fails.
        """

    def remove(self, name: str) -> None:
        """Remove the daemon.

        Raises:
            ValueError: `local`.
            LookupError: An unknown name.
            OSError: The write fails.
        """

    def offered(self) -> dict[str, dict[str, Any]]:
        """Each ssh-config `Host` not yet written, as a daemon at `ssh://<Host>` with no secret."""

    def imported(self, wanted: Sequence[str]) -> list[str]:
        """Write a daemon per named `Host`, skipping those written; return their names.

        Raises:
            ValueError: An empty list, or a host that cannot be one.
            LookupError: A host the config does not name.
            OSError: The config cannot be read or the file written.
        """

    def remotes(
        self,
        *,
        install: bool | None = False,
        update: bool = True,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
    ) -> Remotes:
        """`Remotes(install=install, update=update, kind=kind)`; reaches nothing yet."""

@type_check_only
class Line(NamedTuple):
    """A command line read by `Hmz.read`, a field per option.

    `budget` is `None` where no `budget.` limit is given; `backup` is `()` for
    `--backup none` and `None` where none is given.
    """

    flow: str
    task: str
    agents: tuple[AgentSpec, ...] = ()
    envs: tuple[EnvSpec, ...] = ()
    params: dict[str, str] = ...
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    resume: bool = False
    as_json: bool = False
    backup: tuple[str, ...] | None = None
    flow_env: str | None = None

@type_check_only
@dataclass(frozen=True)
class AgentSpec:
    """`str()` is the text `-a` takes after `<role>=`.

    `provider` and `effort` are `""` for the machine's own sign-in and automatic.
    `nous` is the virtual nous named, else `""`; the other fields are then the concrete
    nous it starts at.
    """

    role: str
    harness: HarnessKind
    provider: str
    model: str
    effort: str
    cli: str
    nous: str = ""

@type_check_only
@dataclass(frozen=True)
class EnvSpec:
    """`str()` is the text `-e` takes after `<role>=`; `provider` is `""` for this machine."""

    role: str
    driver: EnvDriverKind
    provider: str
    workdir: PurePosixPath

@type_check_only
class Provider:
    """An account as the daemon lists it.

    `sets` names the variables it sets, never their values; `made` is `""` for the
    machine's own sign-in; `models` and `asked` are what `Accounts.models` and
    `Accounts.asked` said when it was listed; `serves` is `Accounts.serves`; `usable` is
    whether a turn of its harness runs under it, as the harness's driver says, and always
    true for the machine's own sign-in.
    """

    cli: str
    name: str
    way: str
    sets: tuple[str, ...]
    made: str
    models: tuple[str, ...]
    asked: str
    serves: tuple[str, ...]
    usable: bool

@type_check_only
class Way:
    """One way into a backend.

    `terminal` is whether the way runs the backend's own sign-in, which only a terminal can
    make and `Accounts.make` refuses.
    """

    name: str
    about: str
    terminal: bool
    asks: tuple[Asked, ...]

@type_check_only
class Asked:
    """One variable a way asks for; `fixed` is its value left unanswered, `""` where required."""

    env: str
    about: str
    secret: bool
    fixed: str

@type_check_only
class Model:
    """`efforts` lists the model's efforts hardest first."""

    name: str
    efforts: tuple[str, ...]

@type_check_only
class Nous:
    name: str
    tries: int
    policy: str
    timeout: float
    graph: Graph | None
    then: Graph | None
    @property
    def virtual(self) -> bool: ...

@type_check_only
class Graph:
    start: str
    nodes: tuple[Node, ...]

@type_check_only
class Node:
    id: str
    use: str
    balance: str
    among: tuple[tuple[str, int], ...]
    spread: int
    on: tuple[tuple[str, str], ...]

@type_check_only
class Policy:
    name: str
    about: str

@type_check_only
class Strategy:
    name: str
    about: str

@type_check_only
class Offer:
    """`whose` is a flowverse, `local` or `user`; `name` is the text `-f` takes."""

    whose: str
    name: str
    about: str

@type_check_only
class AgentRole:
    name: str
    declared: type
    required: bool
    auto: bool
    harness: HarnessKind | None
    capabilities: frozenset[type]
    permission: Permission
    skills: tuple[str, ...]
    grant: Any
    multiple: bool = False

@type_check_only
class Declared:
    """A flow as `flows.get` answers it: what it declares, and what the workspace last set.

    `params` is its params as a JSON Schema; `resumes` whether an epic of it in the workspace
    is to be picked up now; `resumed` the epic `resume=True` chooses, by name (`""` for
    none), which `Epics.standing` may yet say stands in the way (`barred`); `remembered`
    what the workspace last set it up with: `agents`,
    `envs`, `params`, `budget`, `profile_flow`, `profile_environment` and `backup`. A pool
    role is one of `envs`, its `pool` true.
    """

    name: str
    ref: str
    description: str
    resumable: bool
    resumes: bool
    resumed: str
    agents: tuple[DeclaredAgent, ...]
    envs: tuple[DeclaredEnv, ...]
    params: dict[str, Any]
    remembered: dict[str, Any]

@type_check_only
class DeclaredAgent:
    """`harness` is `""` for any; `clis` those installed on the daemon's machine that fill it.

    `permission` holds `preset`, `network` and `granular`.
    """

    name: str
    required: bool
    auto: bool
    harness: str
    permission: dict[str, Any]
    skills: tuple[str, ...]
    clis: tuple[str, ...]
    multiple: bool = False

@type_check_only
class DeclaredEnv:
    """`driver` is `""` for any; the `max_*` and `total_*` limits are a pool's, else `None`."""

    name: str
    required: bool
    auto: bool
    cpu: Any
    memory: Any
    gpu: Any
    image: Any
    pool: bool
    max_cpu: Any
    total_cpu: Any
    max_memory: Any
    total_memory: Any
    max_gpu: Any
    total_gpu: Any
    max_gpu_memory: Any
    driver: str

@type_check_only
class LiveCall:
    """`depth` is 1 for the epic's flow; `since` the daemon's monotonic seconds; `id` 0 for none."""

    ref: str
    name: str
    depth: int
    since: float
    id: int
    parent: LiveCall | None
    task: str
    resumable: bool

@type_check_only
class Flowverse:
    """`url` is credential-free, and `""` for `local` and `user`.

    `error` is why it lists no flow -- no `hmz.toml` at its root, or one of another type --
    and `""` for none. `source` is `git`, `archive` (an `https://` archive) or `local` (a
    directory or archive on the daemon's machine). `origin` is `builtin` for `official`,
    `workspace` for one a ref to a flowverse in the workspace's `.hmz/flows` names, and `user` for
    any other: a ref to a flowverse in the user's flows, `add`'s or hand-written alike, or one
    nothing names any more. Both are `""` for `local` and `user`, and `source` for one nothing
    names any more.
    """

    name: str
    url: str
    fetched: bool
    fixed: bool
    error: str
    source: str
    origin: str

@type_check_only
class Index(NamedTuple):
    """`error` is why it lists nothing, `""` for none."""

    verse: str
    flows: tuple[Listed, ...]
    skipped: tuple[Skipped, ...]
    error: str
    def find(self, flow: str) -> Listed | None: ...

@type_check_only
class Listed:
    """A flow a flowverse lists: `kind` is `flow` for one it holds, `ref` for one it points at.

    `url` is credential-free; `path` the directory of the flowverse it is in, `""` for a
    ref to a flow. `versions` are the `v<semver>` versions newest first, then the rest; a
    ref to a flow at `#<dir>` without `@<ref>` has no tag `<other>-v<semver>` of another directory.
    `entries` are the entry points its `hmz.toml` declares, by key: always for a flow it
    holds, and for a ref to a flow only where its default version is on the daemon's machine
    already, `()` otherwise.
    """

    id: str
    kind: str
    name: str
    description: str
    url: str
    path: str
    versions: tuple[Version, ...]
    chosen: str
    entries: tuple[Entry, ...]
    def version(self, said: str) -> Version | None: ...
    def default(self) -> Version | None: ...

@type_check_only
class Entry:
    """An entry point, called `<id>:<key>`; `name` and `description` are `""` where undeclared."""

    key: str
    name: str
    description: str

@type_check_only
class Version:
    """`version` is a tag, the ref a ref to a flow names, or `current`.

    `semver` is whether it is `v<semver>` or `<id>-v<semver>`; `commit` is `""` where unknown.
    """

    version: str
    semver: bool
    prerelease: bool
    ref: str
    commit: str

@type_check_only
class Installed:
    """`skills` maps each skill URL the roles name to the skills fetched from it at install.

    `version` is a tag, a ref or `current`; `commit` is `""` for what is no repository; `url`
    is credential-free; `called` is the name it is offered under, which `install` and
    `uninstall` take.
    """

    verse: str
    id: str
    version: str
    commit: str
    url: str
    path: str
    skills: dict[str, list[str]]
    called: str

@type_check_only
class Update(NamedTuple):
    installed: Installed
    version: str

@type_check_only
class Standing(NamedTuple):
    """Whether one epic can be picked up now, as one reading of it says (`Epics.standing`).

    `picks_up`: whether a run can pick it up now: nothing stands in its way and its run saved
    progress.

    `barred`: what stands in the way of picking it up now, in words, or `""`. Copied as
    history, imported from what is not here (`Epics.foreign`), running or not known not to
    be (`liveness`), saved progress that cannot be read whole, or picked up already, naming
    the epic that did and the newest of its line, or, where more than one picked it up, each
    of them -- or whether it was picked up that cannot be told, where its claim, or an epic
    beside it, cannot be read. `""` also for an epic whose run saved no progress and that
    nothing else stands in the way of, which a run started afresh is not stood in the way
    of, and which `picks_up` tells apart; an epic of a resumable flow whose journal is not
    there, or holds no line, has lost what it saved, which stands in the way.

    `line`: the epics of its line, oldest first, each picked up by the next, as far as each
    can be read and while one alone picked it up: at an epic two picked up -- as an older
    Humanize let happen, and as an import going on from an epic another claimed does -- it
    stops. The last is the one to pick up, where `barred` says nothing stands in its way.

    `liveness`: `running`, `stopped` or `unknown`, whether its run is going, as its lock
    says: running while its lock is held, stopped once it is free; where its lock cannot
    say, as its record settles it, else `unknown`. Never read as ended.
    """

    picks_up: bool
    barred: str
    line: tuple[str, ...]
    liveness: str

@type_check_only
class Skipped(NamedTuple):
    """`at` is the entry's directory or archive on the daemon's machine."""

    at: Path
    why: str

@type_check_only
class Ran(tuple[Any, ...]):
    """An epic as the daemon reads it, a named tuple.

    `at` is its directory on the daemon's machine; `ended` and `how` are `""` while going
    or abandoned; `error` is the exception class of `hmz.flows` it ended with, by name, as
    `Run.raised` reads one, `""` for none; `spent` is what each time it was opened spent
    as its last figure says (its `usage` as it ended, else its last `spending`: as it
    began, or as a turn of it last began or ended), or `None` where none says one: its
    `output_tokens` and `seconds` summed over those that say them, and its `cost`, in US
    dollars, only where every time it was opened says one exactly -- a figure says no
    cost while a turn of it is under way, nor once it has spent what could not be priced,
    and an accounted cost is no cost here -- so that one without `cost` spent what is not
    known exactly; `spent_before` is what its line spent before it, in US dollars, as its
    `began` says (`0.0` for an epic that picked none up, `None` for one that picked one up
    without counting it exactly); `backed` is as
    `Backups.state` says it; `unread` says why not every session it opened can be read --
    a record of it that cannot be read whole, or a line of one opening a session or
    calling a flow that is not one, or that the daemon says nothing of it -- `""` for
    none: `sessions` are then those that could be read.
    """

    at: Path
    flow: str
    task: str
    workspace: str
    began: str
    ended: str
    how: str
    agents: tuple[Drove, ...]
    sessions: tuple[Session, ...]
    called: tuple[Called, ...]
    resumable: bool
    ref: str
    envs: tuple[str, ...]
    params: dict[str, Any]
    budget: dict[str, Any] | None
    picked_up: str
    profile_flow: bool
    profile_environment: bool
    spent: dict[str, Any] | None
    backup: tuple[str, ...]
    backed: dict[str, dict[str, Any]]
    error: str
    spent_before: float | None
    unread: str
    @property
    def name(self) -> str: ...

@type_check_only
class Drove:
    """`agent` is the role; `name` the agent's name (`""` in old epics); `spec` its agent spec."""

    agent: str
    backend: str
    model: str
    effort: str
    provider: str
    name: str
    @property
    def spec(self) -> str: ...

@type_check_only
class Called:
    flow: str
    task: str
    record: str
    began: str
    ended: str
    how: str
    calls: tuple[Called, ...]

@type_check_only
class Session:
    agent: str
    backend: str
    provider: str
    ident: str
    name: str
    at: str
    flow: str
    parent: str
    record: str
    where: str
    harness: str

@type_check_only
class Timeline:
    """One epic laid out as the daemon's `runs.timeline` answers it."""

    document: dict[str, Any]
    def span(self, ident: int | str) -> dict[str, Any]:
        """One span of this layout, whole.

        Raises:
            Refused: No such span (code 404), or the epic laid out again since (code 409).
        """

@type_check_only
@dataclass(frozen=True)
class MachineRecord:
    """A machine as the daemon lists it: the same record whatever its driver.

    `config` is its settings as its driver's `Config` reads them, but its name, every field
    as JSON holds it; `made` is its config's `made` -- `"typed"`, or `"imported"` by a
    driver's `discover` -- or `""` for a driver that keeps none.
    """

    driver: str
    name: str
    config: dict[str, Any]
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    auto: bool = False
    @property
    def made(self) -> str: ...

@type_check_only
@dataclass(frozen=True)
class Runtime(MachineRecord):
    """Backward-compatible alias for `MachineRecord`."""

@type_check_only
@dataclass(frozen=True)
class MachineDriver:
    """An env driver a machine may be saved for.

    `schema` is the JSON Schema of its `Config`, field hints (`label`, `order`, `secret`,
    `file`, `textarea`, `advanced`) in it, or None where its host could not say; `said` is
    everything the daemon answered of it.
    """

    id: str
    name: str
    description: str
    source: str
    schema: dict[str, Any] | None
    discovers: bool
    said: dict[str, Any]

@type_check_only
@dataclass(frozen=True)
class RuntimeDriver(MachineDriver):
    """Backward-compatible alias for `MachineDriver`."""

@type_check_only
@dataclass(frozen=True)
class Discovered:
    """A runtime a driver found; `saved` is whether one of its name is saved already."""

    name: str
    config: dict[str, Any]
    saved: bool

@type_check_only
@dataclass(frozen=True)
class Checked:
    reached: bool
    said: str
    home: str
    cpus: float
    memory: int
    gpus: tuple[str, ...]
    usable: tuple[str, ...] | None
    gpu_memory: int
    runtimes: tuple[str, ...]
    version: str
    short: tuple[str, ...]
    nodes: tuple[str, ...]

@type_check_only
@dataclass(frozen=True)
class Predicted:
    """What the daemon's check predicts would hold an agent at one route its turns can take.

    `route` is `<nous> (via <role>[=<given>])`. `holder` is `"none"` (the permission holds
    nothing wherever the role works), `"native"` (the agent taking the turn runs nothing a
    fence could hold: a built-in harness whose turns work nowhere), `"refused"` (nothing could
    hold it: the CLI refuses the permission wherever it runs; `why` says why, and is `""`
    otherwise), or what the check cannot tell: `"placement"`, where the session may work on
    another machine, which could change it (unless every runtime there says its machines
    cannot fence, which leaves it to the daemon's machine: `"start"`), and `"start"`, where
    the daemon's machine decides, which the check asks nothing. The start may refuse the role
    already; what remains is found as the session is placed and opens, or as its route is
    first used.
    """

    route: str
    holder: str
    why: str = ""

@type_check_only
@dataclass(frozen=True)
class StrictCostCaps:
    """Whether strict cost caps are in effect, and which layer of the settings decided it.

    `on` is whether the machine's `strict_cost_caps` setting holds finite cost limits
    strictly, as a run reads it: `true`, `"accounted"`, or any value but `false`.
    `accounted` is whether they also hold what is accounted rather than exact
    (`"accounted"`, `hmz.flows.Usage.cost_accounted`); False from a daemon too old to say.
    `by` is `"settings"` where `settings.toml` says anything, and `"default"` where it says
    nothing; a distribution of hmz may decide it in a layer of its own and name that layer
    instead, such as the path of a policy file, so `by` is any non-empty text.
    """

    on: bool
    by: str
    accounted: bool = False

@type_check_only
@dataclass(frozen=True)
class Opened:
    """A session's opening as the epic recorded it; `key` is `<agent>/<n>`."""

    key: str
    role: str
    agent: str
    cli: str
    model: str
    person: bool
    env: dict[str, Any] | None
    harness: str

@type_check_only
class Flow(Protocol):
    """Structural protocol for a flow object passed to `Hmz.run` / `Hmz.runner`."""

    @property
    def expected_agents(self) -> Any: ...

@type_check_only
class FlowParams(pydantic.BaseModel):
    """Protocol-aligned base model for flow parameters passed to `Hmz.run` / `Hmz.runner`."""

    model_config: ClassVar[pydantic.ConfigDict]

@type_check_only
class Graceful(pydantic.BaseModel):
    """Per limit, whether reaching it lets a turn under way finish."""

    model_config: ClassVar[pydantic.ConfigDict]
    duration: bool = True
    cost: bool = True
    output_tokens: bool = True

@type_check_only
class Budget(pydantic.BaseModel):
    """Limits on an epic or turn, wire-aligned to `protocol/daemon/openrpc.json`."""

    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta | None = None
    cost: float | None = None
    output_tokens: int | None = None
    graceful: bool | Graceful = True
    @property
    def graces(self) -> Graceful: ...

@type_check_only
class Usage(pydantic.BaseModel):
    """Spending snapshot returned by `Run.usage`, wire-aligned to `protocol/daemon/openrpc.json`."""

    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta = ...
    cost: float = 0.0
    output_tokens: int = 0
    cost_complete: bool = True
    cost_accounted: bool = True
    api_equivalent: float = 0.0

@type_check_only
class _Harnesses(type):
    def __iter__(cls) -> Iterator[HarnessKind]: ...
    def __len__(cls) -> int: ...

@type_check_only
class HarnessKind(str, metaclass=_Harnesses):
    """A harness's id: `[a-z][a-z0-9-]*`."""

    CLAUDE: ClassVar[HarnessKind]
    CODEX: ClassVar[HarnessKind]
    CURSOR_AGENT: ClassVar[HarnessKind]
    OPENCODE: ClassVar[HarnessKind]
    MIMO: ClassVar[HarnessKind]
    MCODE: ClassVar[HarnessKind]
    QWEN: ClassVar[HarnessKind]
    KIMI: ClassVar[HarnessKind]
    GROK: ClassVar[HarnessKind]
    PI: ClassVar[HarnessKind]
    OMP: ClassVar[HarnessKind]
    AGY: ClassVar[HarnessKind]
    DSH: ClassVar[HarnessKind]
    DEVIN: ClassVar[HarnessKind]
    LITELLM: ClassVar[HarnessKind]
    ACP: ClassVar[HarnessKind]

    def __new__(cls, value: object) -> HarnessKind: ...  # noqa: PYI034
    @property
    def value(self) -> str: ...
    @property
    def name(self) -> str: ...

@type_check_only
class _Drivers(type):
    def __iter__(cls) -> Iterator[EnvDriverKind]: ...
    def __len__(cls) -> int: ...

@type_check_only
class EnvDriverKind(str, metaclass=_Drivers):
    """An env driver's id: `[a-z][a-z0-9-]*`."""

    LOCAL: ClassVar[EnvDriverKind]
    SSH: ClassVar[EnvDriverKind]
    DOCKER: ClassVar[EnvDriverKind]
    SWARM: ClassVar[EnvDriverKind]
    APPLE_CONTAINER: ClassVar[EnvDriverKind]
    SLURM: ClassVar[EnvDriverKind]

    def __new__(cls, value: object) -> EnvDriverKind: ...  # noqa: PYI034
    @property
    def value(self) -> str: ...

@type_check_only
class Access(StrEnum):
    NONE = "none"
    READ = "read"
    WRITE = "write"

@type_check_only
@dataclass(frozen=True, slots=True)
class Rule:
    path: str
    access: Access

@type_check_only
@dataclass(frozen=True, slots=True)
class Permission:
    preset: str = "workspace-write"
    network: bool = True
    granular: tuple[Rule, ...] = ()
    @property
    def rules(self) -> tuple[Rule, ...]: ...
    def access(self, path: str) -> Access: ...
    def covers(self, other: Permission) -> bool: ...
