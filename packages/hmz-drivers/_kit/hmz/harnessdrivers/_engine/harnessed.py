"""Harness drivers, as the engine asks after them: the interface, and the registry seam.

A harness -- one coding agent CLI, the `claude` of `-a coder=claude/...` -- is driven by a
harness driver: a directory whose `hmz.toml` is of `type = "harness-driver"`, naming an object
that implements :class:`HarnessDriver`. Humanize's own are the packages of
the directories beside `_kit`, found as any other is. A driver says what a CLI is (its
:class:`~hmz.harnessdrivers.profile.Profile`), what drives it (an :class:`AgentBase` and the
:class:`AgentConfig` it is built from) and, through the optional `Can*` protocols below, each
other thing Humanize can do with it. Whoever needs one of those asks the driver here; a
harness whose driver lacks a capability is one that does not do that.

The interface is declared here, in the layer that drives harnesses, and is what
:mod:`hmz.harnessdrivers` hands a driver's author. Which drivers there are is not known here:
finding them reads `hmz.toml` files where the runtime keeps them, which is a layer above. So
that layer registers a :class:`Registry` with :func:`register` when it is imported, as the
engine registers itself with the flow API; the first ask made before anything imported it
imports :data:`DEFAULT` by name, the one place the engine reaches above itself.

Every capability is one method answering a record. The records are frozen, and a package
answers the same one every time it is asked.
"""

from __future__ import annotations

import importlib
import logging
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from hmz.drivers._internal.model.accounts import Model, Provider
    from hmz.harnessdrivers._engine.base import AgentBase
    from hmz.harnessdrivers._engine.config import AgentConfig
    from hmz.harnessdrivers._engine.owned import Permit
    from hmz.harnessdrivers._engine.skills import Skill
    from hmz.harnessdrivers.profile import Profile

__all__ = [
    "DEFAULT",
    "Accounting",
    "Adoption",
    "CanAccount",
    "CanAdopt",
    "CanHarnessFlows",
    "CanInstall",
    "CanListModels",
    "CanListSkills",
    "CanMirror",
    "CanReadTraces",
    "CanTally",
    "Described",
    "Flowing",
    "HarnessDriver",
    "Installing",
    "Listing",
    "Mirroring",
    "Registry",
    "Tallying",
    "capable",
    "described",
    "driven",
    "find",
    "register",
    "registry",
]

log = logging.getLogger(__name__)


# ------------------------------------------------------------------------ the interface


@runtime_checkable
class HarnessDriver(Protocol):
    """What a harness driver's `[driver] object` is: one coding agent CLI, and its driver.

    Attributes:
      profile: What the CLI is, as everything outside its driver needs to know it. Its
        `name` is the package's `id`, and its `aliases` hold every name of the package's.
      agent: The class driving the CLI, an :class:`~hmz.harnessdrivers.engine.AgentBase`:
        :class:`~hmz.harnessdrivers.engine.CommandSessionBase` for a CLI run once a turn,
        :class:`~hmz.harnessdrivers.engine.StreamSessionBase` for one held open over a stream.
      config: What `agent` is built from, an :class:`~hmz.harnessdrivers.engine.AgentConfig`:
        made as `config(model=..., effort=..., provider=..., nous=...)`.
    """

    profile: Profile
    agent: type[AgentBase]
    config: type[AgentConfig]


@dataclass(frozen=True, slots=True)
class Listing:
    """How a harness is asked which models it runs.

    Attributes:
      read: Asks the CLI, as `read(profile, run)`: `run(*argv, **kwargs)` runs a command of
        the CLI's under the account being asked for and answers what it printed. Answers each
        model as a :class:`~hmz.model.accounts.Model` at the rungs it takes.
      advisory: The models offered for a harness that has never been asked, for a CLI whose
        list is written down rather than asked for.
    """

    read: Callable[[Profile, Callable[..., str]], list[Model]]
    advisory: tuple[str, ...] = ()


@runtime_checkable
class CanListModels(Protocol):
    """A harness that can be asked which models it runs."""

    def listing(self) -> Listing:
        """How it is asked."""
        ...


@runtime_checkable
class CanReadTraces(Protocol):
    """A harness whose session logs a trace gathers: a reader of `runtime/tracing/readers/`."""

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Any]:
        """The sessions asked for, read off the CLI's home.

        Args:
          home: The CLI's home, :meth:`Profile.directory` or a copy laid out as it, its own
            links followed. An agent's fence may write there, so a file under it is read on a
            descriptor opened through no link (:func:`hmz.drivers.tracing.session.records`,
            :func:`hmz.drivers._internal.beneath.opened`), and a database opened by its name is
            checked first (:func:`hmz.drivers._internal.beneath.reached`).
          workspace: The workspace whose sessions are wanted, absolute, or None for every one.
          sessions: The ids to keep, as `<harness>:<id>` keys, or None for every session.
          window: The epoch seconds a record must fall within, both ends included.

        Returns:
          One :class:`hmz.drivers.tracing.session.Session` per session log.
        """
        ...


@dataclass(frozen=True, slots=True)
class Adoption:
    """Where a harness keeps the sessions a person had of it, for a chat to carry one on.

    Attributes:
      logs: The globs a session's log is found by under the CLI's home, taking `{plain}` --
        the workspace with every character but `[a-zA-Z0-9]` a `-` -- and `{quoted}`, the
        workspace URL-quoted whole; empty for a harness whose sessions are rows of a
        database (`stored`).
      ident: What reads a session's id off its log's path.
      placed: Where a session worked, for a log that does not say, as
        `placed(home, ident, log)`, "" where unknown; None for a log that always says.
      stored: For a harness keeping every session as a row of one database, that database
        under its home and what reads every row of it, as `stored[1](harness, database)`;
        None for one keeping logs.
      carried: Whether a session of it can be carried on in a chat.
      package: The module that says the harness is installed, for one that is a package of
        this Python and no program; "" for a program.
    """

    logs: tuple[str, ...] = ()
    ident: Callable[[Path], str] | None = None
    placed: Callable[[Path, str, Path], str] | None = None
    stored: tuple[str, Callable[[str, Path], list[Any]]] | None = None
    carried: bool = False
    package: str = ""


@runtime_checkable
class CanAdopt(Protocol):
    """A harness whose own sessions are listed, and may be carried on in a chat."""

    def adoption(self) -> Adoption:
        """Where they are kept."""
        ...


@dataclass(frozen=True, slots=True)
class Tallying:
    """How a run's spending is read off a harness's own log as it is written.

    Attributes:
      kinds: What the log calls each kind of token, as `(kind, field)` pairs, the kinds being
        `input`, `output`, `cache_read` and `cache_write`.
      spent: What one row says was spent, as `spent(row)`: the model it names or None, the
        tokens the request cost (0 for a row that is no request), those tokens kind by kind,
        and which request it is or None.
      written: When one row says its request came back, in epoch seconds, or None.
      everywhere: Whether a request's name is unique across every log, so that a row naming
        one already counted is that request again anywhere.
      hour: How many of a row's cache writes went to a one-hour cache, or None for a log that
        never says.
      tier: The service tier a row's request was served at, as its provider names it (`fast`),
        "" for the standard one, or None for a log that never says.
    """

    kinds: tuple[tuple[str, str], ...]
    spent: Callable[
        [dict[str, Any]], tuple[str | None, int, dict[str, float], str | None]
    ]
    written: Callable[[dict[str, Any]], float | None]
    everywhere: bool = False
    hour: Callable[[dict[str, Any]], int] | None = None
    tier: Callable[[dict[str, Any]], str] | None = None


@runtime_checkable
class CanTally(Protocol):
    """A harness whose own log says what each request cost."""

    def tallying(self) -> Tallying:
        """How it is read."""
        ...


@dataclass(frozen=True, slots=True)
class Mirroring:
    """Which files and programs of a CLI's stay on this machine when its work is elsewhere.

    Attributes:
      state_paths: Its own state: `~/...` paths always served from this machine, its
        `AgentProfile.state_paths`, which a fenced turn of it writes.
      programs: The programs of its own runtime beside the one started, as
        `programs(program, shebang)` -- the program's resolved path and the command its `#!`
        line names -- as Codex's driver lists its Node and native CLI; None for none. A
        directory among them is the tree itself, a store of every version its installer
        keeps. A fenced turn never writes any of them, nor the one started, nor the tree each
        was installed in, nor a link on the way to it, wherever they are among its state.
        What it names that is not there is left out, but for a store the CLI fills on its
        first run, directly in its state, which a fenced turn here makes empty before it
        starts. Asked with an empty program, for a CLI not installed here, it names every
        store the CLI may keep, whether or not it is here; only absolute paths count.
      launched: Prefixes of the names of other programs that are this CLI: an SDK starting a
        bundled executable rather than the CLI, as `dsh-jsonrpc-agent-` is DeepSeek's.
    """

    state_paths: tuple[str, ...] = ()
    programs: Callable[[str, tuple[str, ...]], list[str]] | None = None
    launched: tuple[str, ...] = ()


@runtime_checkable
class CanMirror(Protocol):
    """A harness that keeps state of its own, which a mirror of another machine leaves here."""

    def mirroring(self) -> Mirroring:
        """What stays here."""
        ...


@dataclass(frozen=True, slots=True)
class Flowing:
    """What a flow's session asks of a harness beyond its config.

    Attributes:
      configure: What a session's config is changed by for the hooks hung on it, as
        `configure(config, hung)` -- `hung` the :class:`hmz.flows.HookKind` values among
        `PRE_TOOL_USE`, `PERMISSION_REQUEST` and `ASK_USER` hung on its agent -- answering
        the fields to replace: Codex's approval policy and asking feature, say, or whether
        Claude Code or Kimi Code is started so that it asks. None for nothing.
      reasonless: Whether a refusal of a permission request reaches the CLI with no reason,
        which is then put into the turn instead.
      unoffered: Why a turn held to a permission may not be offered the flow's own tools, as
        `unoffered(permit)`, or None where it may: grok's refusal of one that writes nothing.
        None for a harness offered them under any permission.
    """

    configure: Callable[[AgentConfig, frozenset[str]], Mapping[str, Any]] | None = None
    reasonless: bool = False
    unoffered: Callable[[Permit | None], str | None] | None = None


@runtime_checkable
class CanHarnessFlows(Protocol):
    """A harness a flow's session sets up in a way of its own."""

    def flowing(self) -> Flowing:
        """How."""
        ...


@dataclass(frozen=True, slots=True)
class Installing:
    """What says a harness is installed here, and what installs it.

    Attributes:
      modules: The modules of this Python it needs, each of which must be found; the first
        of them says a flow's session of it can be opened.
      missing: What is missing while they are not, in words.
      requirement: The PEP 508 requirements that add them, shell-quoted, for an install no
        index has an extra of.
      programless: Whether it starts no program, so that nothing is looked for on PATH:
        dsh, driven through its SDK, and litellm, a model called from this process.
      ready: Whether it may be chosen without anybody choosing it, as `ready(workspace)`:
        `ready_to_open`. None for always.
    """

    modules: tuple[str, ...] = ()
    missing: str = ""
    requirement: str = ""
    programless: bool = False
    ready: Callable[[Path], bool] | None = None


@runtime_checkable
class CanInstall(Protocol):
    """A harness needing more than its program on PATH."""

    def installing(self) -> Installing:
        """What it needs."""
        ...


@dataclass(frozen=True, slots=True)
class Accounting:
    """How accounts of a harness are made.

    Attributes:
      ways: Which ways an account of it may be made by: `own` for its own ways alone, as
        litellm's and dsh's, `any` for those and an environment of any
        variables too.
      local: What the account nobody made is, in words, where it is not one signed in
        outside Humanize: where its CLI reads its credentials from. "" for that.
      unaccounted: What is said where it has no account a turn of it runs under, for a
        harness that cannot run on the account nobody made alone. "" for one that can.
      usable: Whether an account of it is one a turn of it runs under, as `usable(account)`:
        one its driver would refuse is not offered. None for every one.
    """

    ways: Literal["own", "any"] = "any"
    local: str = ""
    unaccounted: str = ""
    usable: Callable[[Provider], bool] | None = None


@runtime_checkable
class CanAccount(Protocol):
    """A harness whose accounts are made, or reached, otherwise than every CLI's."""

    def accounting(self) -> Accounting:
        """How."""
        ...


@runtime_checkable
class CanListSkills(Protocol):
    """A harness that finds the skills it loads its own way, rather than by its profile's globs."""

    def skills(self, where: Path) -> list[Skill]:
        """The skills it would load working in `where`, a whole path, in the order it lists them.

        Each a :class:`~hmz.harnessdrivers.engine.Skill`: its name, its description on one line
        (:func:`~hmz.harnessdrivers.engine.shortened_skill`) and whose it is, `yours` or `this
        project`.
        """
        ...


# ------------------------------------------------------------------------ the registry


@dataclass(frozen=True, slots=True)
class Described:
    """One harness driver found, as its `hmz.toml` says: nothing of it imported.

    Attributes:
      id: What it is called by, the harness of `-a <role>=<id>/...`.
      name: What it is shown as: the product's own name.
      description: One line about it.
      aliases: Every other name `-a` may call it by.
      agent_mixins: The agent mixins of `hmz.flows` its agents serve, by the names
        `agent-mixins` gives them.
      reflective: The modes of a reflective tool it takes: `cli`, `mcp`.
      environment: Whether its turns work in an environment.
      origin: The place it was found in: `user`, `flowverse` or `builtin`.
      at: Its directory, or the archive holding it.
      order: Where it is offered among the harnesses, lower first; those of one order by id.
    """

    id: str
    name: str
    description: str
    aliases: tuple[str, ...]
    agent_mixins: tuple[str, ...]
    reflective: frozenset[str]
    environment: bool
    origin: str
    at: Path
    order: int = 1000

    @property
    def names(self) -> tuple[str, ...]:
        """Every name `-a` may call it by: its id, then its aliases."""
        return (self.id, *self.aliases)


class Registry(Protocol):
    """What finds harness drivers, and loads one: :mod:`hmz.drivers.harnessdriving`."""

    def described(self) -> Mapping[str, Described]:
        """Every harness driver found, by id, the nearest of each id: read, not imported."""
        ...

    def uninstalled(self, name: str) -> str | None:
        """How to install a project source answering this name, if present."""
        ...

    def driven(self, id_: str, *, prepare: bool = False) -> HarnessDriver:
        """The driver of an id, imported once and kept.

        Args:
          id_: The driver's id.
          prepare: Whether to install what it depends on where that is not installed yet:
            the first turn of it does; asking what it is never does, and refuses it instead.

        Raises:
          KeyError: For an id no driver has.
          ValueError: For a driver that will not load: whose object is no harness driver,
            says of itself what its `hmz.toml` does not, or cannot be imported or made.
          OSError: For one whose dependencies are not installed, or cannot be.
        """
        ...


#: The registry imported by name where none is registered: it registers itself.
DEFAULT = "hmz.drivers.harnessdriving"

_registry: Registry | None = None

#: The drivers :func:`driven` loaded, by the name asked, and of what: the drivers found and
#: the registry that found them, each by identity.
_drove: tuple[object, object, dict[str, HarnessDriver]] | None = None
_lock = threading.Lock()

#: The packages that would not load, each said once a process.
_told: set[tuple[str, str]] = set()


def register(found: Registry | None) -> Registry | None:
    """Makes `found` the registry asked, or with None, none.

    Args:
      found: The registry, or None to have none: until another is registered, every ask
        imports :data:`DEFAULT` again.

    Returns:
      The one registered before, or None.
    """
    global _registry
    with _lock:
        before, _registry = _registry, found
    return before


def registry() -> Registry:
    """The registry registered, :data:`DEFAULT` imported first where none is.

    Raises:
      RuntimeError: If importing :data:`DEFAULT` registers none.
    """
    if _registry is None:
        importlib.import_module(DEFAULT)
    held = _registry
    if held is None:
        raise RuntimeError(f"importing {DEFAULT} registered no harness registry")
    return held


def described() -> Mapping[str, Described]:
    """Every harness driver found, by id: what their `hmz.toml` files say."""
    return registry().described()


def find(name: str) -> Described | None:
    """The harness driver a name stands for, by its id or any alias, or None."""
    held = described()
    found = held.get(name)
    if found is not None:
        return found
    return next((one for one in held.values() if name in one.aliases), None)


def driven(name: str, *, prepare: bool = False) -> HarnessDriver | None:
    """The driver of the harness driver a name stands for, or None where none has it.

    Args:
      name: The harness, by its id or any alias.
      prepare: Whether to install what it depends on where that is not installed yet, as
        :meth:`Registry.driven` takes it: what is about to drive it does.

    Raises:
      ValueError: For a driver there is that will not load, or whose dependencies are not
        installed (and `prepare` is False), saying why.
    """
    held = registry()
    table = held.described()
    kept = _drove
    if kept is not None and kept[0] is table and kept[1] is held and name in kept[2]:
        return kept[2][name]
    one = find(name)
    if one is None:
        return None
    try:
        made = held.driven(one.id, prepare=prepare)
    except Exception as why:
        raise ValueError(f"the harness driver {one.id} ({one.at}): {why}") from why
    # Kept for as long as the same drivers are found: every table of every harness asks
    # this, often once a harness in a loop over them, and a driver loaded is the same
    # driver until something under the places it was found in changes.
    drove = kept[2] if kept is not None and kept[0] is table and kept[1] is held else {}
    _set_drove((table, held, {**drove, name: made}))
    return made


def _set_drove(kept: tuple[object, object, dict[str, HarnessDriver]]) -> None:
    global _drove  # noqa: PLW0603 -- one table of the drivers a process
    _drove = kept


def driver(
    backend: str, *, prepare: bool = True
) -> tuple[type[AgentBase], type[AgentConfig]]:
    """What drives one backend, whether Humanize wrote the driver or somebody added the CLI.

    Args:
      backend: The backend, by the name a command line calls it.
      prepare: Whether what its harness driver depends on is installed where it is not yet,
        as what is about to drive it does; False for whoever only asks what it is, which a
        driver missing what it depends on refuses (:func:`driven`).

    Returns:
      The agent class and the config class to build it from: the harness driver's own that
      answers the name. A CLI added by hand is driven by the
      one class that speaks the Agent Client Protocol, since the protocol is the whole of
      what is known about it.

    Raises:
      KeyError: If nothing here drives it and nobody has added it.
      ValueError: If it was written down as an added CLI that cannot be read as one, or a
        harness driver answers it that will not load, or with `prepare` False, whose
        dependencies are not installed.
    """
    from hmz.harnessdrivers._engine import backends
    from hmz.harnessdrivers._engine.acp import AcpAgent, AcpAgentConfig

    packaged = driven(backend, prepare=prepare)
    if packaged is not None:
        return (packaged.agent, packaged.config)
    if backend in backends.unclaimed():
        return (AcpAgent, AcpAgentConfig)
    why = backends.broken(backend)
    if why is not None:
        raise ValueError(why)
    raise KeyError(backend)


def capable[T](name: str, capability: type[T]) -> T | None:
    """The driver of a harness driver, where it has a capability; never raises.

    What every table of a harness asks first: a package that will not load is said once in
    the log and taken as having none, so that one broken package leaves every other harness
    as it was.

    Args:
      name: The harness, by its id or any alias.
      capability: One of the `Can*` protocols here.

    Returns:
      The driver, where a package has the harness and it is an instance of `capability`;
      None for a harness no package has -- a CLI added by hand -- and for one that has not
      the capability.
    """
    try:
        held = driven(name)
    except ValueError as why:
        key = (name, str(why))
        if key not in _told:
            _told.add(key)
            log.warning("%s", why)
        return None
    except Exception:
        log.exception("the harness registry could not be asked about %s", name)
        return None
    return held if isinstance(held, capability) else None
