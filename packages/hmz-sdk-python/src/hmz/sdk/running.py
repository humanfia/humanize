"""Making, running and following an epic through a daemon, as a program of the SDK does.

:class:`Hmz` is a workspace as a program outside Humanize holds it: a client of this machine's
daemon, which keeps its stores, and whose epics are run by a daemon rather than in the calling
process. :meth:`Hmz.runner` has the daemon check the epic, and :class:`Run` is that epic held
on a new exec slot of the workspace and followed by one epic subscription of a
:class:`hmz.sdk.client.Client` of its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import sys
import threading
import time
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, cast

from hmz.sdk._internal.model import Refused

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from hmz.sdk._internal.model.asks import OutworlderDriver
    from hmz.sdk._internal.model.budget import Budget, Usage
    from hmz.sdk._internal.model.kinds import AgentSpec, EnvSpec
    from hmz.sdk._internal.reach.daemons import Daemons
    from hmz.sdk.accounts import Accounts
    from hmz.sdk.client import Client
    from hmz.sdk.envdrivers import EnvDrivers
    from hmz.sdk.epics import Backups, Epics
    from hmz.sdk.families.epics import Frontend
    from hmz.sdk.families.flows import Backends, Model
    from hmz.sdk.flows import Flows as SdkFlows
    from hmz.sdk.flows import Flowverses as SdkFlowverses
    from hmz.sdk.harnessdrivers import HarnessDrivers
    from hmz.sdk.lines import Line
    from hmz.sdk.machines import Machines
    from hmz.sdk.nous import NousBook
    from hmz.sdk.runtimes import Runtimes
    from hmz.sdk.settings import Settings

__all__ = ["BACKING", "Hmz", "Opened", "Run", "Runner", "backed", "located"]

#: Why a run whose daemon cannot be reached again ended.
_WENT = "the daemon went away"

#: How a host's `gone` begins for a frontend that fell behind, which attaches again.
_BEHIND = "too far behind"

#: How long a call to the epic is given to be answered.
_ANSWERING = 30.0

#: How many answers a question is given before its role is set away for it: the first, and
#: one more for each the daemon refused as not fitting.
_TRIES = 3

#: The code an answer that does not fit its question is refused with.
_MISFIT = 400

#: How often a run looks at whether its session is still open.
_LOOKING = 0.5

#: How long an epic that has ended is waited on for its backups.
BACKING = 60.0


def backed(client: Client, name: str) -> bool:
    """Whether every backup of an epic has finished, as `backed` of `runs.get` says it.

    Each target its end backs it up to -- one whose policies hold `end`, as the settings the
    daemon answers say -- has been backed up to since it ended: a backup of an earlier time it
    was open, or one made by hand while it ran, is not the one its end queued, and a target
    of no such policy has none queued to wait on. An epic the daemon cannot say, or no longer
    has, is waited on no longer.

    Args:
      client: A session with the daemon that holds the epic.
      name: The epic.
    """
    try:
        row = client.call("runs.get", {"name": name}, seconds=_ANSWERING)
        ended = str(row.get("ended") or "")
        done: dict[str, dict[str, Any]] = row.get("backed") or {}
        left = {
            one
            for one in row.get("backup") or ()
            if one not in done or str(done[one].get("at") or "") < ended
        }
        if not left:
            return True
        kept = client.call(
            "settings.get", {"workspace": row.get("workspace")}, seconds=_ANSWERING
        )
    except (Refused, TimeoutError):
        return True
    return not any(
        one["name"] in left and "end" in one["policies"]
        for one in kept["backup"]["targets"]
    )


@dataclass(frozen=True, slots=True)
class Opened:
    """One session of a run, as its `opened` record says it.

    Attributes:
      key: `<agent>/<n>`.
      role: The role its agent fills.
      agent: The agent's own name.
      cli: Its harness.
      model: Its model.
      person: Whether it is a person rather than an agent.
      env: Where it works, or None.
      harness: Where its harness runs.
    """

    key: str
    role: str
    agent: str
    cli: str
    model: str
    person: bool
    env: dict[str, Any] | None
    harness: str


#: How a module keeps its namespace, read past whatever its class computes in its stead.
_NAMESPACE = vars(ModuleType)["__dict__"]

#: The module an entry point names for the flow's own `__init__.py`.
_OWN = "__init__"


@dataclass(frozen=True, slots=True)
class StrictCostCaps:
    """Whether strict cost caps are in effect, and which layer of the settings decided it.

    Attributes:
      on: Whether the machine's `strict_cost_caps` setting holds finite cost limits strictly,
        as a run reads it: `true`, `"accounted"`, or any value but `false`.
      by: `settings` where `settings.toml` says anything, `default` where it says nothing;
        or whatever names the layer a distribution of hmz decided it in instead.
      accounted: Whether a strict cost limit also holds what is accounted rather than exact
        (`"accounted"`); False from a daemon too old to say.
    """

    on: bool
    by: str
    accounted: bool = False


@dataclass(frozen=True, slots=True)
class Predicted:
    """What the daemon's check predicts would hold an agent at one route its turns can take.

    Attributes:
      route: The route, `<nous> (via <role>[=<given>])`: the concrete nous a turn is taken at
        and the role whose agent takes it.
      holder: As `flows.check` says it: `none`, `native` or `refused`; or what the check
        cannot tell, `placement` (the session may work on another machine, unless every
        runtime there says its machines cannot fence) or `start` (the daemon's machine
        decides, which the check asks nothing): the start may refuse the role already, and
        what remains is found as the session is placed and opens, or as its route is first
        used.
      why: Why nothing could hold it, for `refused`; "" otherwise.
    """

    route: str
    holder: str
    why: str = ""


class Runner:
    """An epic as the daemon checked it, and what it is to be started with.

    Attributes:
      workspace: The workspace, as the daemon knows it.
      started: What `epic.start` is called with, but the task.
      checked: What the daemon's `flows.check` answered.
      daemon: The daemon that checked it, as it says itself (`session.hello`); "" for one
        that says not.
    """

    def __init__(
        self,
        workspace: str,
        started: dict[str, Any],
        checked: dict[str, Any],
    ) -> None:
        self.workspace = workspace
        self.started = started
        self.checked = checked
        self.daemon = ""

    def client(self) -> Client:
        """A session of its own with the daemon that holds the epic.

        Raises:
          OSError: If the daemon cannot be reached.
        """
        from hmz.sdk.client import Client

        return Client.local(kind="sdk")


def _spoken(
    given: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec | EnvSpec],
    kind: str,
    flow: str,
) -> dict[str, Any]:
    """What each role is given as the daemon takes it: a spec string (or list for multi-agent).

    Raises:
      Refused: For a duplicate environment role.
      TypeError: For anything other than a spec string (or sequence of them for agents) or
        `AgentSpec`/`EnvSpec`.
    """
    from hmz.sdk._internal.model.kinds import AgentSpec, EnvSpec

    def _one(role: str, value: object) -> str:
        if isinstance(value, str):
            return value
        if isinstance(value, (AgentSpec, EnvSpec)) or (
            hasattr(value, "role")
            and (hasattr(value, "harness") or hasattr(value, "driver"))
        ):
            return str(value).partition("=")[2]
        raise TypeError(
            f"{flow}: {kind} role {role!r} must be a spec string, "
            f"not {type(value).__name__}"
        )

    pairs: list[tuple[str, Any]] = (
        list(cast("Mapping[str, Any]", given).items())
        if isinstance(given, Mapping)
        else [(one.role, one) for one in given]
    )
    said: dict[str, Any] = {}
    for role, one in pairs:
        if (
            kind == "agent"
            and isinstance(one, Sequence)
            and not isinstance(one, (str, bytes))
        ):
            items = [_one(role, item) for item in cast("Sequence[object]", one)]
            if role in said:
                held = said[role]
                said[role] = (
                    [*held, *items] if isinstance(held, list) else [held, *items]
                )
            else:
                said[role] = items
            continue
        spelled = _one(role, one)
        if role in said:
            if kind != "agent":
                raise Refused(f"{flow}: duplicate {kind} role {role!r}")
            held = said[role]
            said[role] = [*held, spelled] if isinstance(held, list) else [held, spelled]
        else:
            said[role] = spelled
    return said


def _budget(budget: Budget | Mapping[str, Any] | None) -> Any:
    """A budget as JSON, checked as `Budget` checks one.

    Raises:
      Refused: For a mapping that is not one.
    """
    import pydantic

    from hmz.sdk._internal.model.budget import Budget

    if budget is None:
        return None
    if not isinstance(budget, Budget):
        raw: Any = (
            json.loads(budget.model_dump_json())  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownArgumentType]
            if hasattr(budget, "model_dump_json")
            else budget
        )
        try:
            budget = Budget.model_validate(raw)
        except pydantic.ValidationError as why:
            raise Refused(f"the budget is invalid: {why}") from why
    return json.loads(budget.model_dump_json())


def _params(params: Mapping[str, Any] | Any | None) -> Any:
    """The params as JSON: a mapping as it is, a model as its JSON."""
    if params is None:
        return None
    if hasattr(params, "model_dump_json"):
        return json.loads(params.model_dump_json())  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownArgumentType]
    return dict(params)


def located(flow: object) -> str:
    """The ref a flow is sent to a daemon as: a ref as it is, a `Flow` or module where it is.

    A path that is no string is sent as a path is written, a relative one with `./` before it:
    `x` alone is the name of a flow on offer.

    A module is sent as the directory of the flow it is in, and a `Flow` as that directory and
    the key of the entry point its `hmz.toml` declares it as, or, where a script loaded it by a
    ref, as that ref.

    Raises:
      Refused: For a `Flow` or module a daemon cannot load from a flow's directory, and for
        anything else that is not a flow.
    """
    if isinstance(flow, str):
        return flow
    if isinstance(flow, os.PathLike):
        at = os.fspath(cast("os.PathLike[str]", flow))
        return at if at.startswith((".", "/", "~")) else f"./{at}"
    if isinstance(flow, ModuleType):
        from hmz.sdk._internal.places import imported_from

        where = imported_from(vars(flow))
        if where is None:
            raise Refused(
                f"{flow.__name__} is not imported from a file a daemon can load"
            )
        return where
    # One `hmz.flows.load` answered outside a flow worker says what it was asked for as.
    asked = getattr(flow, "asked_as", None)
    return asked if isinstance(asked, str) else _located_flow(flow)


def _located_flow(flow: object) -> str:
    """Locates a `Flow` object as `<where>:<key>` from its defining file and `hmz.toml`."""
    from hmz.sdk._internal.places import MANIFEST, imported_from

    fn = getattr(flow, "fn", None)
    globals_ = getattr(flow, "globals", None)
    locals_ = getattr(flow, "locals", None)
    ref = getattr(flow, "ref", None)
    if (
        not callable(fn)
        or not hasattr(fn, "__code__")
        or not isinstance(globals_, Mapping)
        or not isinstance(locals_, Mapping)
        or not isinstance(ref, str)
        or not hasattr(flow, "expected_agents")
    ):
        raise Refused(f"{flow!r} is not a flow")
    globals_map = cast("Mapping[str, object]", globals_)
    if (
        locals_ is not globals_
        or globals_map.get("__name__") == "__main__"
        or not isinstance(globals_map.get("__file__"), str)
    ):
        raise Refused(f"{ref} is not imported from a file a daemon can load")
    home = getattr(flow, "home", None)
    entries: dict[str, tuple[str, str]]
    if home is not None and hasattr(home, "at") and hasattr(home, "manifest"):
        where = str(home.at)
        entries = {
            str(key): (str(entry.module), str(entry.attr))
            for key, entry in home.manifest.entries.items()
        }
    else:
        found = imported_from(globals_map)
        if found is None:
            raise Refused(f"{ref} is not imported from a file a daemon can load")
        where = found
        entries = _read_flow_entries(Path(where) / MANIFEST, where, ref)
    key = _entry_key(
        flow,
        fn,
        cast("Mapping[str, object]", globals_),
        home,
        ref,
        Path(where),
        entries,
    )
    if key is None:
        raise Refused(f"{ref}: {where}'s hmz.toml declares no entry point of it")
    return f"{where}:{key}"


def _read_flow_entries(
    manifest: Path, where: str, ref: str
) -> dict[str, tuple[str, str]]:
    """Reads `[entries.<key>]` (`function = "<module>:<attr>"`) from a flow's `hmz.toml`."""
    try:
        raw = tomllib.loads(manifest.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as why:
        raise Refused(f"{ref}: {why}") from None
    kind = raw.get("type")
    if kind != "flow":
        raise Refused(f"{ref}: {where} holds a {kind}, not a flow")
    declared = raw.get("entries")
    if not isinstance(declared, dict):
        return {}
    entries: dict[str, tuple[str, str]] = {}
    for key, item in cast("dict[str, Any]", declared).items():
        if not isinstance(item, dict):
            continue
        fn_spec = cast("dict[str, Any]", item).get("function")
        if isinstance(fn_spec, str) and ":" in fn_spec:
            module, _, attr = fn_spec.partition(":")
            entries[str(key)] = (module, attr)
    return entries


def _entry_key(
    flow: object,
    fn: Any,
    globals_: Mapping[str, object],
    home: object,
    ref: str,
    root: Path,
    entries: Mapping[str, tuple[str, str]],
) -> str | None:
    """The key of the entry point `hmz.toml` declares `flow` as, or None."""
    key = ref.rpartition(":")[2]
    if home is not None and key in entries:
        return key
    return next(
        (
            one
            for one, (mod, attr) in entries.items()
            if _hands_out(mod, attr, root, flow, fn, globals_)
        ),
        None,
    )


def _hands_out(
    module_name: str,
    attr: str,
    root: Path,
    flow: object,
    fn: Any,
    globals_: Mapping[str, object],
) -> bool:
    """Whether the module an entry names hands `flow` out by `attr`, without importing."""
    from hmz.sdk._internal.places import placed

    file = _entry_file(root, module_name)
    if file is None:
        return False
    if globals_.get(attr) is flow and placed(fn.__code__.co_filename) == file:
        return True
    for module in list(sys.modules.values()):
        names = _module_names(module)
        if (
            names.get(attr) is flow
            and isinstance(said := names.get("__file__"), str)
            and placed(said) == file
        ):
            return True
    return False


def _module_names(module: object) -> Mapping[str, object]:
    """A module's own namespace as it is, triggering no lazy loader."""
    if not issubclass(type(module), ModuleType):
        return {}
    return cast("Mapping[str, object]", _NAMESPACE.__get__(module))


def _entry_file(root: Path, module: str) -> Path | None:
    """The file a flow module name resolves to under `root`, or None."""
    from hmz.sdk._internal.places import FLOW_ENTRY, placed

    if module == _OWN:
        return placed(root / FLOW_ENTRY)
    at = root.joinpath(*module.split("."))
    for one in (at / FLOW_ENTRY, at.with_suffix(".py")):
        if one.is_file():
            return placed(one)
    return None


def absent(missing: ModuleNotFoundError, module: str) -> bool:
    """Whether a module handed off to is not there to import: it, or a package above it.

    One there whose own import fails is that failure, to be raised as it is.
    """
    return missing.name is not None and (
        missing.name == module or module.startswith(f"{missing.name}.")
    )


def checked(
    workspace: str,
    flow: str | os.PathLike[str],
    *,
    agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec],
    envs: Mapping[str, str] | Iterable[EnvSpec],
    flow_env: str | None = None,
    params: Any,
    budget: Any,
    profile_flow: bool,
    profile_environment: bool,
    resume: bool | str | os.PathLike[str],
    backup: Iterable[str] | None,
) -> Runner:
    """Has this machine's daemon check an epic, and holds what it answered.

    Raises:
      Refused: For everything the daemon refuses, a role given twice and a budget that is
        not one.
      OSError: If the daemon cannot be reached.
    """
    from hmz.sdk._internal import where

    named = located(flow)
    started: dict[str, Any] = {
        "flow": named,
        "agents": _spoken(agents, "agent", named),
        "envs": _spoken(envs, "environment", named),
        "params": _params(params),
        "budget": _budget(budget),
        "profile_flow": profile_flow,
        "profile_environment": profile_environment,
        "resume": resume if isinstance(resume, bool) else str(resume),
        "backup": None if backup is None else list(backup),
    }
    if flow_env is not None:
        started["flow_env"] = flow_env
    runner = Runner(where.workspace(workspace), started, {})
    if isinstance(resume, str) and resume and not {"/", os.sep} & set(resume):
        # An epic by its name, as the SDK names every epic: picked up from where it is
        # kept.
        with runner.client() as client:
            started["resume"] = str(client.runs.get(resume)["at"])
    # A `git+` flow is loaded only once fetched, which a check does not do:
    # `epic.start` checks it there.
    checks = not started["flow"].startswith("git+")
    with runner.client() as client:
        runner.daemon = client.daemon
        if checks:
            runner.checked = client.call(
                "flows.check", {"workspace": runner.workspace, **started}
            )
    return runner


class Hmz:
    """One workspace, and everything Humanize can be asked to do in it, through a daemon.

    Each store is made the first time it is asked for, and is the same one after.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        """Holds the workspace, and nothing else until something is asked of it.

        Args:
          workspace: The project directory this is about, or None for wherever the program
            is run. Kept exactly as it was given: a workspace nobody named follows a program
            that changes directory, and one that was named is the directory it named, spelled
            the way it was named.
        """
        self._workspace = workspace
        self._epics: Epics | None = None
        self._backups: Backups | None = None
        self._env_drivers: EnvDrivers | None = None
        self._harness_drivers: HarnessDrivers | None = None
        self._flows: SdkFlows | None = None
        self._settings: Settings | None = None
        self._nous: NousBook | None = None
        self._accounts: Accounts | None = None
        self._machines: Machines | None = None
        self._runtimes: Runtimes | None = None
        self._daemons: Daemons | None = None

    @property
    def workspace(self) -> Path:
        """The project directory this is about."""
        return Path(self._workspace) if self._workspace is not None else Path.cwd()

    @property
    def epics(self) -> Epics:
        """The epics of this workspace, as this machine's daemon holds them."""
        if self._epics is None:
            from hmz.sdk.epics import Epics

            self._epics = Epics(self._workspace)
        return self._epics

    @property
    def backups(self) -> Backups:
        """This machine's daemon's backup targets, and backing its epics up by hand."""
        if self._backups is None:
            from hmz.sdk.epics import Backups

            self._backups = Backups()
        return self._backups

    @property
    def env_drivers(self) -> EnvDrivers:
        """The env drivers of this workspace and this machine, as the daemon finds them."""
        if self._env_drivers is None:
            from hmz.sdk.envdrivers import EnvDrivers

            self._env_drivers = EnvDrivers(self._workspace)
        return self._env_drivers

    @property
    def harness_drivers(self) -> HarnessDrivers:
        """The harness drivers of this workspace and this machine, as the daemon finds them."""
        if self._harness_drivers is None:
            from hmz.sdk.harnessdrivers import HarnessDrivers

            self._harness_drivers = HarnessDrivers(self._workspace)
        return self._harness_drivers

    @property
    def flows(self) -> SdkFlows:
        """The flows on offer here, and the flowverses they come from, as the daemon keeps them."""
        if self._flows is None:
            from hmz.sdk.flows import Flows

            self._flows = Flows(self._workspace)
        return self._flows

    @property
    def verses(self) -> SdkFlowverses:
        """Where flows come from: :attr:`flows`' own."""
        return self.flows.verses

    @property
    def settings(self) -> Settings:
        """The settings of this workspace and of this machine, as the daemon keeps them."""
        if self._settings is None:
            from hmz.sdk.settings import Settings

            self._settings = Settings(self._workspace)
        return self._settings

    @property
    def nous(self) -> NousBook:
        """Every nous the daemon has written down, and writing them there."""
        if self._nous is None:
            from hmz.sdk.nous import NousBook

            self._nous = NousBook()
        return self._nous

    @property
    def accounts(self) -> Accounts:
        """The accounts an agent may be run as, as this machine's daemon holds them."""
        if self._accounts is None:
            from hmz.sdk.accounts import Accounts

            self._accounts = Accounts()
        return self._accounts

    @property
    def machines(self) -> Machines:
        """The saved execution machines envs are put on, as this machine's daemon holds them."""
        if self._machines is None:
            from hmz.sdk.machines import Machines

            self._machines = Machines()
        return self._machines

    @property
    def runtimes(self) -> Runtimes:
        """The runtimes envs are put on, as this machine's daemon has them written down."""
        if self._runtimes is None:
            from hmz.sdk.runtimes import Runtimes

            self._runtimes = Runtimes()
        return self._runtimes

    @property
    def daemons(self) -> Daemons:
        """The daemons of other machines a program may reach, as they are written down here."""
        if self._daemons is None:
            from hmz.sdk._internal.reach.daemons import Daemons

            self._daemons = Daemons()
        return self._daemons

    def installed(self) -> dict[str, tuple[Model, ...]]:
        """The harnesses on the daemon's machine, each as the models it last said it runs.

        Returns:
          One entry per harness installed there, as the models it said it runs as the
          machine's own sign-in: `()` for one never asked.
        """
        return {
            cli: next((one.models for one in held if not one.name), ())
            for cli, held in _backends().clis.items()
        }

    def installable(self) -> dict[str, tuple[Model, ...]]:
        """The optional harnesses on the daemon's machine whose Python extra is not there.

        Returns:
          Each, as the models it will offer once its extra is added.
        """
        return dict(_backends().installable)

    def adding(self, backend: str) -> str:
        """What the daemon's machine is missing for a harness, and the command that adds it.

        Raises:
          ValueError: For a harness Humanize does not drive.
        """
        said: dict[str, str] = _backends().answer.get("adding") or {}
        if backend not in said:
            raise ValueError(f"{backend!r} is not a harness Humanize drives.")
        return said[backend]

    def ready_to_open(self, backend: str) -> bool:
        """Whether a harness installed on the daemon's machine may be picked unasked.

        Never `litellm`, and `dsh` only once its local account there is configured; False
        for one not installed there.
        """
        clis: dict[str, dict[str, Any]] = _backends().answer.get("clis") or {}
        return bool((clis.get(backend) or {}).get("ready"))

    def reports(self) -> bool:
        """Starts reporting Humanize's own failures, where that has been answered yes.

        Returns:
          Whether anything is being reported. Nothing is by a machine nobody has been asked
          on: a program with nobody at a terminal has nobody to ask, and silence is not an
          answer.
        """
        from hmz.sdk._internal import telemetry

        return telemetry.start()

    def read(self, argv: list[str]) -> Line:
        """Reads an `hmz run` line: the flow, what each role is given, the params and budget.

        `-a` and `-e` are read by this machine's daemon, for this workspace; a line with
        neither reaches no daemon.

        Args:
          argv: The line, as `hmz run` takes it.

        Returns:
          The line, read. Nothing is loaded: whether the flow takes what it names is asked
          of it once it is checked.

        Raises:
          SystemExit: If the line is not one argparse accepts, or an `-a`, `-e` or `-p`
            on it cannot be read.
          OSError: For a line with `-a` or `-e`, if the daemon cannot be reached.
          Refused: For a line with `-a` or `-e` the daemon refuses to read for anything but
            what they say.
        """
        from hmz.sdk.lines import read

        return read(argv, self._workspace)

    def runner(
        self,
        flow: str | os.PathLike[str] | Any | ModuleType,
        *,
        agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str] | Iterable[EnvSpec] = (),
        flow_env: str | None = None,
        params: Mapping[str, Any] | Any | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        backup: Iterable[str] | None = None,
    ) -> Runner:
        """Has the daemon check the epic these make, and holds what it answered.

        Args:
          flow: The flow, by the name it is offered under, a path, or a ref; or a `Flow`
            or its module, sent as the path it was imported from (see :func:`located`).
          agents: What each agent role runs, by role -- an `-a` spec after `<role>=` --
            or the specs a line read.
          envs: What each environment role is, likewise with `-e`.
          flow_env: Flow execution environment spec (`DRIVER[@MACHINE][/WORKDIR]` or
            `DRIVER@[ADDRESS]/WORKDIR`), or None for default local execution.
          params: The flow's params, or None for its defaults.
          budget: What the epic may spend, which every flow must be given.
          profile_flow: Whether to sample the flow's own Python while it runs.
          profile_environment: Whether to profile the programs its agents start, as well as
            trace them.
          resume: Whether to pick up the newest epic of it here, or the epic to pick up:
            by its name, or by its directory.
          backup: The backup targets the epic goes to, by name, or None for the defaults.

        Returns:
          The epic, checked, and nothing started: this machine's daemon is started where
          none runs.

        Raises:
          Refused: For everything `hmz run` refuses before an epic starts, and a `Flow`
            or module a daemon cannot load from a file.
          OSError: If the daemon cannot be reached.
        """
        return checked(
            str(self.workspace),
            located(flow),
            agents=agents,
            envs=envs,
            flow_env=flow_env,
            params=params,
            budget=budget,
            profile_flow=profile_flow,
            profile_environment=profile_environment,
            resume=resume,
            backup=backup,
        )

    def run(
        self,
        flow: str | os.PathLike[str] | Any | ModuleType,
        task: str,
        *,
        agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str] | Iterable[EnvSpec] = (),
        flow_env: str | None = None,
        params: Mapping[str, Any] | Any | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        outworlder: OutworlderDriver | None = None,
        backup: Iterable[str] | None = None,
    ) -> Run:
        """An epic, checked by the daemon that is to hold it, and not started.

        Args:
          flow: The flow, by the name it is offered under, a path, or a ref; or a `Flow`
            or its module, as :meth:`runner` takes it.
          task: What it is to do.
          agents: What each agent role runs; see :meth:`runner`.
          envs: What each environment role is; see :meth:`runner`.
          flow_env: Flow execution environment spec; see :meth:`runner`.
          params: The flow's params, or None for its defaults.
          budget: What the epic may spend, which every flow must be given.
          profile_flow: Whether to sample the flow's own Python while it runs.
          profile_environment: Whether to profile the programs its agents start, as well as
            trace them.
          resume: Whether to pick up the newest epic of it here, or the epic to pick up:
            by its name, or by its directory.
          outworlder: Whoever answers its `Outworlder` roles, or None for nobody.
          backup: The backup targets the epic goes to, by name, or None for the defaults.

        Raises:
          Refused: For everything `hmz run` refuses before an epic starts.
          OSError: If the daemon cannot be reached.
        """
        return Run(
            self.runner(
                flow,
                agents=agents,
                envs=envs,
                flow_env=flow_env,
                params=params,
                budget=budget,
                profile_flow=profile_flow,
                profile_environment=profile_environment,
                resume=resume,
                backup=backup,
            ),
            task,
            outworlder=outworlder,
        )

    def exec(self, argv: list[str]) -> Any:
        """Runs the flow one `hmz run` line names, on what it names, through the daemon.

        Args:
          argv: The line, as `hmz run` takes it.

        Returns:
          What the flow returned, as its `ended` record says it.

        Raises:
          Refused: If the line was wrong before anything ran.
          OSError: If the daemon cannot be reached.
          SystemExit: If the line is not one argparse accepts.
        """
        line = self.read(argv)
        return self.run(
            line.flow,
            line.task,
            agents=line.agents,
            envs=line.envs,
            flow_env=line.flow_env,
            params=line.params,
            budget=line.budget,
            profile_flow=line.profile_flow,
            profile_environment=line.profile_environment,
            resume=line.resume,
            backup=line.backup,
        ).run()


def _backends() -> Backends:
    """What `flows.backends` of this machine's daemon answers."""
    from hmz.sdk.client import Client

    with Client.local(kind="sdk") as client:
        return client.flows.backends()


class Run:
    """One epic, held by a daemon on a new exec slot of the workspace, and followed."""

    def __init__(
        self, runner: Runner, task: str, *, outworlder: OutworlderDriver | None = None
    ) -> None:
        """Holds the epic as the daemon checked it; nothing is started.

        Args:
          runner: The epic, checked.
          task: What it is to do.
          outworlder: Whoever answers its `Outworlder` roles, or None for nobody.
        """
        self._runner = runner
        self._task = task
        self._outworlder = outworlder
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self._client: Client | None = None
        self._started = False
        self._slot = "exec:"
        self._since: dict[str, Any] | None = None
        self._watching: list[Callable[[str, str | None, dict[str, Any]], None]] = []
        self._opening: list[Callable[[str, Opened], None]] = []
        self._noticing: list[Callable[[str], None]] = []
        self._printing: list[Callable[[str], None]] = []
        self._opened: dict[str, Opened] = {}
        self._open: list[str] = []
        self._names: dict[str, str] = dict(runner.checked.get("names") or {})
        self._epic = ""
        self._usage: Any = None
        # Whether its cost is all the run spent, exactly and where what is accounted counts
        # too, as the same snapshot says beside it: an older daemon, which says nothing of
        # it, counted nothing it could not price apart, and nothing accounted at all.
        self._complete = True
        self._accounted = True
        # What of its cost is API-equivalent, as the snapshot says beside it, which a usage
        # reads as it reads the cost: None from a daemon that says nothing of it, which tells
        # no subscription apart.
        self._equivalent: Any = None
        # The budget the run is held to, as its `usage` snapshots say it, once they do.
        self._held_to: Any = None
        self._sub = ""
        self._over = False
        # Whether its start is being asked, and why its host went meanwhile: taken once the
        # start's own answer is, which says first whether it started.
        self._starting = False
        self._went: str | None = None
        # Whether it was asked to stop, which its host refuses before it has started.
        self._stopped = False
        # Whether the host let go of this for falling behind, to attach again.
        self._behind = False
        self._claimed: set[str] = set()
        # The `started` record of a flow no check answered: a `git+` one, checked as fetched.
        self._began: dict[str, Any] = {}
        # Clear while the `Outworlder` roles that record names are being claimed.
        self._claims = threading.Event()
        self._claims.set()
        self._raised: BaseException | None = None
        self._result: Any = None
        self._letting_go = threading.Event()
        # Named before anything is sent, so that whoever starts it knows what to find it by
        # however its start goes: after the daemon it is to be found at, where one says so.
        own = secrets.token_urlsafe(16)
        self._attempt = f"{runner.daemon}_{own}" if runner.daemon else own

    # ----------------------------------------------------------------------- what it is

    @property
    def flow(self) -> str:
        """The flow, as it was named."""
        return str(self._runner.checked.get("flow") or self._runner.started["flow"])

    @property
    def ref(self) -> str:
        """The flow's canonical ref, as the daemon's check answered it."""
        return str(self._said("ref") or "")

    @property
    def task(self) -> str:
        """What it was asked to do."""
        return self._task

    @property
    def declaration(self) -> dict[str, Any]:
        """What the flow declares, as the daemon's check answered it."""
        return dict(self._runner.checked.get("declared") or {})

    @property
    def budget(self) -> Budget:
        """What the epic may spend: once it runs, as its `usage` snapshots say it.

        Which is what the run is held to: where it picks an epic up, its cost less what its
        line spent before it, settled as the epic picked it up.
        """
        from hmz.sdk._internal.model.budget import Budget

        with self._lock:
            held = self._held_to
        budget = held or self._said("budget") or self._runner.started["budget"]
        return Budget.model_validate(budget or {})

    @property
    def profile_flow(self) -> bool:
        """Whether the epic samples the flow's own Python while it runs."""
        return bool(self._runner.started["profile_flow"])

    @property
    def profile_environment(self) -> bool:
        """Whether the epic profiles the programs its agents start."""
        return bool(self._runner.started["profile_environment"])

    @property
    def backup(self) -> tuple[str, ...]:
        """The backup targets the epic goes to, by name."""
        return tuple(self._said("backup") or ())

    @property
    def usage(self) -> Usage:
        """What the epic has spent so far, as the latest `usage` snapshot says.

        Its `cost_complete`, `cost_accounted` and `api_equivalent` as the snapshot says beside
        it; an older daemon's, which says no `cost_accounted`, as `cost_complete` says, and
        one that says no `api_equivalent`, 0.
        """
        from hmz.sdk._internal.model.budget import Usage

        with self._lock:
            usage, complete, accounted = self._usage, self._complete, self._accounted
            equivalent = self._equivalent
        if usage is None:
            return Usage()
        return Usage.model_validate(
            {
                **usage,
                "cost_complete": complete,
                "cost_accounted": accounted,
                "api_equivalent": equivalent or 0.0,
            }
        )

    @property
    def agents(self) -> tuple[Opened, ...]:
        """Each session still open, oldest first."""
        with self._lock:
            return tuple(one for key, one in self._opened.items() if key in self._open)

    @property
    def names(self) -> dict[str, str]:
        """The name of the agent filling each agent role, by role."""
        with self._lock:
            return dict(self._names)

    @property
    def attempt(self) -> str:
        """What this start is called: what `Epics.attempt` finds it by, before and after."""
        return self._attempt

    @property
    def epic(self) -> str | None:
        """The epic's name, once the `run` snapshot names it."""
        with self._lock:
            return self._epic or None

    @property
    def running(self) -> bool:
        """Whether it is going: from `start()` until its `ended` record."""
        return self._started and not self._ended.is_set()

    @property
    def raised(self) -> BaseException | None:
        """What it raised, once its `ended` record has come."""
        return self._raised

    @property
    def result(self) -> Any:
        """What it returned, once its `ended` record has come."""
        return self._result

    @property
    def strict_cost_caps(self) -> StrictCostCaps | None:
        """Whether strict cost caps hold the epic, as the daemon's check read them.

        None where no check answered: a flow fetched from another machine, checked only as it
        starts, or a daemon too old to say.
        """
        said = self._runner.checked.get("strict_cost_caps")
        if not isinstance(said, dict):
            return None
        held = cast("dict[str, Any]", said)
        return StrictCostCaps(
            on=held.get("on") is True,
            by=str(held.get("by") or ""),
            accounted=held.get("accounted") is True,
        )

    @property
    def holders(self) -> dict[str, tuple[Predicted, ...]] | None:
        """What would hold each agent role's agent at each route, as the daemon's check says.

        Every role a driver of Humanize's own fills, its own route first. None where no check
        answered: a flow fetched from another machine, checked only as it starts. A check
        refused for a role nothing could hold raised `Refused`, whose `data["holders"]` says
        the same in the daemon's words.
        """
        said = self._runner.checked.get("holders")
        if not isinstance(said, dict):
            return None
        held = cast("dict[str, object]", said)
        return {
            role: tuple(
                Predicted(
                    route=str(one.get("route") or ""),
                    holder=str(one.get("holder") or ""),
                    why=str(one.get("why") or ""),
                )
                for one in _objects(routes)
            )
            for role, routes in held.items()
        }

    def unreadable(self) -> str:
        """Every limit of the budget nothing the epic drives can enforce, in words, or ""."""
        return str(self._runner.checked.get("unreadable") or "")

    # ------------------------------------------------------------------------ observing

    def watch(
        self, listener: Callable[[str, str | None, dict[str, Any]], None]
    ) -> None:
        """Has every `event` record told to `listener`: the agent, its session's key, the record.

        Args:
          listener: What to tell, from whichever thread.
        """
        self._watching.append(listener)

    def opened(self, callback: Callable[[str, Opened], None]) -> None:
        """Has every `opened` record told to `callback`, before any event of that session.

        Args:
          callback: What to tell: the role, and the session.
        """
        self._opening.append(callback)

    def noticed(self, callback: Callable[[str], None]) -> None:
        """Has every `notice` record of the epic told to `callback`.

        Args:
          callback: What to tell.
        """
        self._noticing.append(callback)

    def printed(self, callback: Callable[[str], None]) -> None:
        """Has every line the host printed while it held the epic told to `callback`.

        Args:
          callback: What to tell.
        """
        self._printing.append(callback)

    # -------------------------------------------------------------------------- driving

    def run(self) -> Any:
        """Starts the epic, waits for its `ended` record, and answers what it returned.

        Raises:
          BaseException: What it raised, as :attr:`raised` says it.
        """
        self.start()
        self.wait()
        if self._raised is not None:
            raise self._raised
        return self._result

    def start(self) -> None:
        """Attaches to a new exec slot, sets away or claims its roles, and starts the epic.

        What it raises, the run ends with -- unless the epic's end came first, which stands,
        and nothing is raised.

        Raises:
          Refused: If `epic.start` was refused before it was carried out.
          ConnectionError: If an answer was lost, the daemon's session or its host's link
            gone first: the start may have been carried out.
          RuntimeError: If it has already been started.
          OSError: If the daemon cannot be reached.
        """
        with self._lock:
            if self._started:
                raise RuntimeError("this run has already been started")
            self._started, self._starting = True, True
        try:
            client = self._attaches(self._runner.client(), attempt=self._attempt)
            outworlder = self._outworlder
            if outworlder is None:
                self._asks(client).afk(on=True, **_once())
            else:
                for role in self._outworlders():
                    self._asks(client).claim(role, **_once())
                    self._claimed.add(role)
                    if outworlder.away_for(role):
                        self._asks(client).afk(on=True, role=role, **_once())
            # As long as loading the flow takes, a fetch of it included.
            self._asks(client).start(
                task=self._task, idem=_key(), **self._runner.started
            )
            if self._stopped:
                self.stop()
            threading.Thread(target=self._follows, daemon=True, name="hmz-run").start()
            with self._lock:
                self._starting, went = False, self._went
            if went is not None:
                # Its host went as it was started: an end its answer did not stand in for.
                self._ends(RuntimeError(went or "the host went away"), None)
        except BaseException as said:
            refused: BaseException = said
            if isinstance(said, Refused) and said.data.get("lost") is True:
                # Its answer lost on the way, never a refusal: it may have started, which
                # `Epics.attempt` tells by `attempt`.
                refused = ConnectionError(str(said))
                refused.__cause__ = said
            with self._lock:
                # Started no longer, and over already only where its end came first or it was
                # closed, at one moment: a host gone meanwhile waited for this answer, and
                # what the start raised is the end.
                self._starting = False
                began, client = self._over, self._client
                if not began:
                    self._client = None
                    self._over, self._raised = True, refused
            if began:
                # Its end came before the answer did: the epic began, and its end stands.
                if isinstance(refused, Exception):
                    return
                raise
            # Over, as far as this run can follow it: what refused it is what it raised, and
            # nothing waits on.
            try:
                if client is not None:
                    client.close()
            finally:
                self._ended.set()
            if refused is said:
                raise
            raise refused from said

    def _said(self, key: str) -> Any:
        """One field of the daemon's check, or of the `started` record where none answered."""
        with self._lock:
            return (self._runner.checked or self._began).get(key)

    def _claims_late(self, roles: list[str]) -> None:
        """Claims the `Outworlder` roles of a flow no check answered, as `started` names them."""
        outworlder = self._outworlder
        if outworlder is None:
            return
        with self._lock:
            client = self._client
            new = [role for role in roles if role not in self._claimed]
            self._claimed.update(new)
        if client is None or not new:
            return
        self._claims.clear()

        def claims() -> None:
            try:
                for role in new:
                    self._asks(client).claim(role, **_once())
                    if outworlder.away_for(role):
                        self._asks(client).afk(on=True, role=role, **_once())
            except (OSError, Refused, TimeoutError):
                return
            finally:
                self._claims.set()

        threading.Thread(target=claims, daemon=True, name="hmz-claims").start()

    def _outworlders(self) -> list[str]:
        """The `Outworlder` roles of the flow, as the daemon's check declared them."""
        declared: list[dict[str, Any]] = self.declaration.get("agents") or []
        return [str(one["name"]) for one in declared if one.get("auto")]

    def _attaches(self, client: Client, *, attempt: str | None = None) -> Client:
        """Attaches a session to the epic's slot, following it from where it was left.

        Args:
          client: The session.
          attempt: What the start this session is to ask is called, reserved as it attaches;
            None for a session following a start already asked.
        """
        client.heard(self._heard)
        with self._lock:
            self._client = client
            slot, since = self._slot, self._since
        try:
            said = client.call(
                "epic.attach",
                {
                    "workspace": self._runner.workspace,
                    "slot": slot,
                    "since": since,
                    **({"attempt": attempt} if attempt is not None else {}),
                },
            )
        except BaseException:
            client.close()
            raise
        with self._lock:
            self._slot = str(said.get("slot") or slot)
            self._sub = str(said["sub"])
        return client

    def _asks(self, client: Client) -> Frontend:
        """The calls to the epic of this run's subscription, made through a session."""
        from hmz.sdk.families.epics import Epics

        with self._lock:
            sub = self._sub
        return Epics(client).of(sub)

    def _follows(self) -> None:
        """Attaches again where the session ends before the `ended` record."""
        while not self._ended.wait(_LOOKING):
            with self._lock:
                client = self._client
                behind, self._behind = self._behind, False
            if client is None:
                continue
            if behind:
                # Let go of for falling behind, its roles released.
                try:
                    again = self._attaches(self._runner.client())
                    for role in sorted(self._claimed):
                        self._asks(again).claim(role, **_once())
                except (OSError, Refused, TimeoutError) as error:
                    self._ends(RuntimeError(str(error)), None)
                    return
                finally:
                    client.close()
                continue
            if not client.wait(0):
                continue
            try:
                self._attaches(self._runner.client())
            except (OSError, Refused):
                self._ends(RuntimeError(_WENT), None)
                return

    def _heard(self, method: str, params: dict[str, Any]) -> None:
        """Takes one message of the epic's subscription."""
        said: Any = params.get("message")
        if method != "epic.event" or not isinstance(said, dict):
            return
        message: dict[str, Any] = said  # pyright: ignore[reportUnknownVariableType]
        kind = message.get("type")
        seq = message.get("seq")
        with self._lock:
            was = self._since
            if kind == "welcome":
                self._since = {"epoch": message.get("epoch"), "seq": 0}
            elif isinstance(seq, int) and self._since is not None:
                self._since["seq"] = seq
        if (
            kind == "welcome"
            and was is not None
            and was["epoch"] != message.get("epoch")
        ):
            # Another life of the slot's host: a daemon started
            # since made it, and the epic went with the host the daemon before it held.
            self._ends(RuntimeError(_WENT), None)
            return
        if kind == "event":
            for one in tuple(self._watching):
                one(str(message.get("agent")), message.get("session") or None, message)
        elif kind == "opened":
            self._opens(message)
        elif kind == "notice":
            for one in tuple(self._noticing):
                one(str(message.get("text") or ""))
        elif kind == "printed":
            for one in tuple(self._printing):
                one(str(message.get("text") or ""))
        elif kind == "asked":
            self._answers(message)
        elif kind == "shown":
            self._shows(message)
        elif kind in ("started", "run", "sessions", "usage"):
            self._snapshot(message)
        elif kind == "ended":
            self._ended_as(message)
        elif kind == "gone":
            self._goes(str(message.get("why") or ""))

    def _goes(self, why: str) -> None:
        """Takes the host letting go of this: to attach again, or as the end of the run."""
        if why.startswith(_BEHIND):
            with self._lock:
                self._behind = True
            return
        with self._lock:
            if self._starting:
                # Its start is still being asked: whether it started is the answer's to say.
                self._went = why
                return
        self._ends(RuntimeError(why or "the host went away"), None)

    def _opens(self, message: dict[str, Any]) -> None:
        opened = Opened(
            key=str(message.get("key") or ""),
            role=str(message.get("role") or ""),
            agent=str(message.get("agent") or ""),
            cli=str(message.get("cli") or ""),
            model=str(message.get("model") or ""),
            person=bool(message.get("person")),
            env=message.get("env"),
            harness=str(message.get("harness") or ""),
        )
        with self._lock:
            self._opened[opened.key] = opened
            if opened.key not in self._open:
                self._open.append(opened.key)
        for one in tuple(self._opening):
            one(opened.role, opened)

    def _snapshot(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        with self._lock:
            if kind == "started":
                self._names = dict(message.get("names") or self._names)
                if not self._runner.checked:
                    self._began = message
            elif kind == "run" and message.get("epic"):
                self._epic = str(message["epic"])
            elif kind == "sessions":
                self._open = [str(one) for one in message.get("open") or ()]
            elif kind == "usage" and message.get("usage") is not None:
                self._usage = message["usage"]
                self._complete = message.get("cost_complete") is not False
                said = message.get("cost_accounted")
                self._accounted = self._complete if said is None else said is True
                self._equivalent = message.get("api_equivalent")
                self._held_to = message.get("budget") or self._held_to
        if kind == "started" and not self._runner.checked:
            self._claims_late([str(one) for one in message.get("outworlders") or ()])

    def _answers(self, message: dict[str, Any]) -> None:
        """Answers a question of a role the outworlder claims, on a thread of its own."""
        role, outworlder = str(message.get("role") or ""), self._outworlder
        if outworlder is None or role not in self._claimed:
            return
        from hmz.sdk._internal.model.asks import Ask

        face = _object(message.get("face")) or {}
        first = Ask(
            prompt=str(message.get("text") or ""),
            schema=_object(message.get("schema")),
            context=_objects(message.get("context")),
            face=str(face.get("hash") or ""),
            session=str(message.get("session") or ""),
        )

        def answers() -> None:
            with self._lock:
                client = self._client
            if client is None:
                return
            ask = first
            self._claims.wait()
            # One loop for every try, so that what the driver holds of it lasts between them.
            with asyncio.Runner() as loop:
                for _ in range(_TRIES):
                    try:
                        said = _answer(
                            loop.run(outworlder.run(ask, role)),
                            shaped=ask.schema is not None,
                        )
                    except Exception:  # noqa: BLE001 -- answered with nothing, as away is
                        said = None
                    if said is None:
                        break
                    try:
                        self._asks(client).answer(
                            str(message.get("question") or ""), **said, **_once()
                        )
                    except Refused as refused:
                        errors = _misfits(refused)
                        if not errors:
                            return
                        # Asked again, told what did not fit the last time.
                        ask = replace(ask, errors=errors)
                    except TimeoutError:
                        return
                    else:
                        return
            # Nothing said, or nothing that fits, is the question answered as an away role's.
            with contextlib.suppress(Refused, TimeoutError):
                self._asks(client).afk(on=True, role=role, **_once())
                if not outworlder.away_for(role):
                    self._asks(client).afk(on=False, role=role, **_once())

        threading.Thread(target=answers, daemon=True, name="hmz-answers").start()

    def _shows(self, message: dict[str, Any]) -> None:
        """Hands context pushed to a role the outworlder claims to its `show`, if it has one."""
        role, outworlder = str(message.get("role") or ""), self._outworlder
        if outworlder is None or role not in self._claimed:
            return
        show: Any = getattr(outworlder, "show", None)
        if not callable(show):
            return
        try:
            show(
                _objects(message.get("context")),
                str(message.get("session") or ""),
                role,
            )
        except Exception:  # noqa: BLE001 -- shown to nobody, as a driver without `show` is
            return

    def _ended_as(self, message: dict[str, Any]) -> None:
        """Takes the `ended` record: what the epic returned, or the exception its end names."""
        # Taken before it is read, so that nothing asked while it is read or let go of -- a
        # start that lost its answer meanwhile -- is taken in its place.
        with self._lock:
            if self._over:
                return
            self._over = True
        try:
            try:
                how = str(message.get("how") or "")
                why = str(message.get("why") or "")
                raised = _raised(message, how, why)
                result = message.get("result") if how == "done" else None
            except BaseException as unread:  # noqa: BLE001 -- taken, an end ends the run
                # Its end all the same, never a success: what reading it raised.
                raised, result = unread, None
            with self._lock:
                self._raised, self._result = raised, result
                client, named = self._client, self._epic
            if client is not None and not named:
                # Named by the `run` snapshot that follows; asked now, before letting go.
                with contextlib.suppress(Refused, TimeoutError):
                    said = self._asks(client).status(wait=_ANSWERING)
                    with self._lock:
                        self._epic = str(said.get("epic") or "")
        finally:
            self._over_with()

    def _ends(self, raised: BaseException | None, result: Any) -> None:
        """Says how the epic ended, and lets go of the daemon once its backups are done."""
        if self._takes(raised, result):
            self._over_with()

    def _takes(self, raised: BaseException | None, result: Any) -> bool:
        """Takes how the epic ended, unless an end was taken already: whether this one was."""
        with self._lock:
            if self._over:
                return False
            self._over = True
            self._raised, self._result = raised, result
        return True

    def _over_with(self) -> None:
        """Lets go of the daemon once the epic's backups are done, and says it ended.

        Said however letting go goes: the end taken is what it ended with.
        """
        try:
            with self._lock:
                client, name = self._client, self._epic
            if client is not None:
                # Attached while it is backed up, so that its host waits for the backups too.
                lingering = threading.Thread(
                    target=self._lingers,
                    args=(client, name),
                    daemon=True,
                    name="hmz-backing",
                )
                try:
                    lingering.start()
                except RuntimeError:
                    # No thread to wait for the backups on: let go of the daemon now.
                    self._lets_go()
        finally:
            self._ended.set()

    def _lingers(self, client: Client, name: str) -> None:
        """Stays attached until the epic's backups are done, or for so long, and lets go."""
        ending = time.monotonic() + BACKING
        while (
            name
            and time.monotonic() < ending
            and not backed(client, name)
            and not self._letting_go.wait(_LOOKING)
        ):
            pass
        self._lets_go()

    def _lets_go(self) -> None:
        """Lets go of the daemon."""
        self._letting_go.set()
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the `ended` record, and says whether it has come.

        Args:
          timeout: How long to wait, or None for as long as it takes.
        """
        return self._ended.wait(timeout)

    def stop(self) -> None:
        """Stops the epic (`epic.stop`), without waiting for it to unwind. From any thread.

        One yet to start is stopped as it does.
        """
        self._stopped = True
        with self._lock:
            client = self._client
        if client is not None:
            with contextlib.suppress(Refused, TimeoutError):
                self._asks(client).stop(**_once())

    def close(self) -> None:
        """Stops the epic, forces it where it is stopping, and lets go of the daemon."""
        self.stop()
        with self._lock:
            client = self._client
        if client is not None and not self._ended.is_set():
            with contextlib.suppress(Refused, TimeoutError):
                self._asks(client).force(**_once())
        # Let go of before its end came: it ended, for this run, as a stopped one does.
        self._ends(asyncio.CancelledError(), None)
        self._lets_go()


def _raised(message: dict[str, Any], how: str, why: str) -> BaseException | None:
    """What an epic raised, as its `ended` record says it.

    The class of the flow API the end names, with the fields it carried, where the end is of
    that branch: the limit a budget ran out of, a harness's failing, and -- as a refusal's
    cause -- what refused it. An end that names none of its branch -- an older runner's
    budget, a flow's failing nothing names -- as its kind, or as words alone; and a crash as
    words alone, whatever it names.
    """
    if how == "done":
        return None
    if how == "stopped":
        return asyncio.CancelledError()
    from hmz.sdk._internal import errors
    from hmz.sdk._internal.errors import BudgetExceeded, FlowException

    error, said = str(message.get("error") or ""), message.get("fields")
    fields = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    if how == "budget":
        made = errors.remade(error, why, within=BudgetExceeded, said=fields)
        return made or BudgetExceeded(why)
    # A failure's class, or the one that refused an epic before its flow was called: either
    # outside `BudgetExceeded`, which only a budget's end names.
    made = (
        errors.remade(error, why, within=FlowException, said=fields)
        if how in ("failed", "refused")
        else None
    )
    if isinstance(made, BudgetExceeded):
        made = None
    if how == "refused":
        refused = Refused(why, code=409)
        refused.__cause__ = made
        return refused
    return RuntimeError(why) if made is None else made


def _key() -> str:
    """A key one write is made once under."""
    return secrets.token_urlsafe(12)


def _once() -> dict[str, Any]:
    """What a write to the epic is made with: a key of its own, and how long it is given."""
    return {"idem": _key(), "wait": _ANSWERING}


def _object(said: Any) -> dict[str, Any] | None:
    """A JSON object of a record, or None where it is not one."""
    return dict(said) if isinstance(said, dict) else None  # pyright: ignore[reportUnknownArgumentType]


def _objects(said: Any) -> tuple[dict[str, Any], ...]:
    """The JSON objects of a record's array, nothing where it is not one."""
    if not isinstance(said, list):
        return ()
    return tuple(one for one in map(_object, said) if one is not None)  # pyright: ignore[reportUnknownArgumentType]


def _answer(said: Any, *, shaped: bool = True) -> dict[str, Any] | None:
    """The params of `epic.answer` saying an answer, or None where nothing was said.

    Text is sent as `text`; a model or a mapping is a value of the question's schema, sent as
    `value` -- or, for a question asked in text (not `shaped`), as its JSON in `text`.
    """
    if isinstance(said, str):
        return {"text": said} if said else None
    if isinstance(said, Mapping):
        # Raised where it is not JSON, rather than sent as what it is not.
        value: Any = json.loads(json.dumps(dict(said)))  # pyright: ignore[reportUnknownArgumentType]
    else:
        # A pydantic model, told by its method: pydantic is not imported to ask.
        dump = getattr(said, "model_dump", None)
        if not callable(dump):
            return None
        value = dump(mode="json")
    return {"value": value} if shaped else {"text": json.dumps(value)}


def _misfits(refused: Refused) -> tuple[dict[str, Any], ...]:
    """What did not fit of a refused answer; nothing where it was refused for another reason."""
    return _objects(refused.data.get("errors")) if refused.code == _MISFIT else ()
