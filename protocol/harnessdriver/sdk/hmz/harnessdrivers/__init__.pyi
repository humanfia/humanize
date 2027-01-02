# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""The harness driver API: the module a harness driver is written against.

Only user, flowverse and built-in packages are active, in that order. Sources under
`.hmz/harnessdrivers/` are metadata only. Use `hmz driver harness install PATH` to
install an independent copy and reinstall after edits.

A harness driver is the object an `hmz.toml` of `type = "harness-driver"` names by its
`[driver] object = "MODULE:ATTR"` (`schemas/harness-driver.schema.json`), the module a dotted
path from the driver's root: an instance satisfying `HarnessDriver`, or a class whose instance
made with no arguments does. It is imported into the process that drives its CLI, the driver's
root and the site its `dependencies` are installed into last on the module path; its
`profile.name` is the driver's `id` and its `profile.aliases` hold the id and every alias, or
the driver is refused.

A driver answers a harness: every question hmz asks of the harness -- which class drives it,
what it is, and each of the capabilities below -- is asked of the driver, hmz's own harnesses
being built-in drivers found as any other is. Each capability is a protocol of one method,
told apart with `isinstance`, answering a frozen record; a driver without one is a harness
that does not do that: lists no models, reads no traces, and so on.

What a driver's agent and sessions are written with is `hmz.harnessdrivers.engine`.
`hmz.harnessdrivers.__all__` lists exactly the names below.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from hmz.harnessdrivers.profile import ALIKE as ALIKE
from hmz.harnessdrivers.profile import UNSAID as UNSAID
from hmz.harnessdrivers.profile import Bundled as Bundled
from hmz.harnessdrivers.profile import Hooked as Hooked
from hmz.harnessdrivers.profile import Launcher as Launcher
from hmz.harnessdrivers.profile import Profile as Profile
from hmz.harnessdrivers.profile import Sign as Sign
from hmz.harnessdrivers.profile import alike as alike

__all__ = [
    "ALIKE",
    "UNSAID",
    "Accounting",
    "Adoption",
    "Bundled",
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
    "Hooked",
    "Installing",
    "Launcher",
    "Listing",
    "Mirroring",
    "Profile",
    "Sign",
    "Tallying",
    "alike",
]

#: `hmz.harnessdrivers.engine.Model`: one model a CLI runs, at the rungs it takes.
type _Model = Any
#: The account asked about: its name, way, variables, arguments and directory.
type _Provider = Any
#: `hmz.harnessdrivers.engine.Skill`: one skill a CLI would load.
type _Skill = Any
#: `hmz.harnessdrivers.engine.AgentConfig`, `hmz.harnessdrivers.engine.Permit`.
type _AgentConfig = Any
type _Permit = Any

@runtime_checkable
class HarnessDriver(Protocol):
    """One coding agent CLI, and its driver.

    `profile` is what the CLI is; `agent` the `hmz.harnessdrivers.engine.AgentBase` subclass
    driving it; `config` the `hmz.harnessdrivers.engine.AgentConfig` subclass it is built
    from, made as `config(model=..., effort=..., provider=..., nous=...)`.
    """

    profile: Profile
    agent: type[Any]
    config: type[Any]

@runtime_checkable
class CanListModels(Protocol):
    """A harness that can be asked which models it runs."""

    def listing(self) -> Listing:
        """How it is asked."""

@runtime_checkable
class CanReadTraces(Protocol):
    """A harness whose session logs a trace gathers."""

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Any]:
        """The sessions asked for, read off the CLI's home `home`, as trace sessions.

        `home` is given with its own links followed, and an agent's fence may write there: a
        file under it is read on a descriptor opened through no link (the engine's `records`
        and `opened`), and a database opened by its name is checked with `reached` first, which
        says only what stands there as it is asked. `workspace` narrows them to one workspace
        (None: every one), `sessions` to the `<harness>:<id>` keys listed (None: every
        session), `window` to the records within those epoch seconds, both ends included.
        """

@runtime_checkable
class CanAdopt(Protocol):
    """A harness whose own sessions are listed, and may be carried on in a chat."""

    def adoption(self) -> Adoption:
        """Where they are kept."""

@runtime_checkable
class CanTally(Protocol):
    """A harness whose own log says what each request cost."""

    def tallying(self) -> Tallying:
        """How it is read."""

@runtime_checkable
class CanMirror(Protocol):
    """A harness that keeps state of its own, which a mirror of another machine leaves here."""

    def mirroring(self) -> Mirroring:
        """What stays here."""

@runtime_checkable
class CanHarnessFlows(Protocol):
    """A harness a flow's session sets up in a way of its own."""

    def flowing(self) -> Flowing:
        """How."""

@runtime_checkable
class CanInstall(Protocol):
    """A harness needing more than its program on PATH."""

    def installing(self) -> Installing:
        """What it needs."""

@runtime_checkable
class CanAccount(Protocol):
    """A harness whose accounts are made, or reached, otherwise than every CLI's."""

    def accounting(self) -> Accounting:
        """How."""

@runtime_checkable
class CanListSkills(Protocol):
    """A harness that finds the skills it loads its own way, rather than by its profile's globs."""

    def skills(self, where: Path) -> list[_Skill]:
        """The skills it would load working in `where`, a whole path, in the order it lists them.

        Each a `hmz.harnessdrivers.engine.Skill`: its name, its description on one line
        (`hmz.harnessdrivers.engine.shortened_skill`) and whose it is, `yours` or `this project`.
        """

@dataclass(frozen=True, slots=True)
class Listing:
    """How a harness is asked which models it runs.

    Attributes:
      read: Asks the CLI, as `read(profile, run)`: `run(*argv, **kwargs)` runs a command of
        the CLI's under the account being asked for and answers what it printed. Answers each
        model as a :class:`~hmz.harnessdrivers.engine.Model` at the rungs it takes.
      advisory: The models offered for a harness that has never been asked, for a CLI whose
        list is written down rather than asked for.
    """

    read: Callable[[Profile, Callable[..., str]], list[_Model]]
    advisory: tuple[str, ...] = ...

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
        under its home and what reads every row of it as `stored[1](harness, database)` into
        one record per session, of its id, directory, title and time; None for one keeping logs.
      carried: Whether a session of it can be carried on in a chat.
      package: The module that says the harness is installed, for one that is a package of
        this Python and no program; "" for a program.
    """

    logs: tuple[str, ...] = ...
    ident: Callable[[Path], str] | None = ...
    placed: Callable[[Path, str, Path], str] | None = ...
    stored: tuple[str, Callable[[str, Path], list[Any]]] | None = ...
    carried: bool = ...
    package: str = ...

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
    everywhere: bool = ...
    hour: Callable[[dict[str, Any]], int] | None = ...
    tier: Callable[[dict[str, Any]], str] | None = ...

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

    state_paths: tuple[str, ...] = ...
    programs: Callable[[str, tuple[str, ...]], list[str]] | None = ...
    launched: tuple[str, ...] = ...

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
        `unoffered(permit)`, or None where it may: grok's refusal of a fence writing nothing.
        None for a harness offered them under any fence.
    """

    configure: Callable[[_AgentConfig, frozenset[str]], Mapping[str, Any]] | None = ...
    reasonless: bool = ...
    unoffered: Callable[[_Permit | None], str | None] | None = ...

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

    modules: tuple[str, ...] = ...
    missing: str = ...
    requirement: str = ...
    programless: bool = ...
    ready: Callable[[Path], bool] | None = ...

@dataclass(frozen=True, slots=True)
class Accounting:
    """How accounts of a harness are made.

    Attributes:
      ways: Which ways an account of it may be made by: `own` for its own ways alone, as
        litellm's and dsh's (`providers.store`), `any` for those and an environment of any
        variables too.
      local: What the account nobody made is, in words, where it is not one signed in
        outside Humanize: where its CLI reads its credentials from. "" for that.
      unaccounted: What is said where it has no account a turn of it runs under, for a
        harness that cannot run on the account nobody made alone. "" for one that can.
      usable: Whether an account of it is one a turn of it runs under, as `usable(account)`:
        one its driver would refuse is not offered. None for every one.
    """

    ways: Literal["own", "any"] = ...
    local: str = ...
    unaccounted: str = ...
    usable: Callable[[_Provider], bool] | None = ...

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
      order: Where it is offered among the harnesses, lower first; those of one order by id:
        its `[driver] order`.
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
    order: int = ...
    @property
    def names(self) -> tuple[str, ...]:
        """Every name `-a` may call it by: its id, then its aliases."""
