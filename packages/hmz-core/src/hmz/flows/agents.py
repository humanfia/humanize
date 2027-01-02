"""The agents a flow drives, what a flow may ask of each, and what a turn may spend.

An agent is one coding agent CLI -- a harness, a model and an effort -- that a flow opens
sessions of and takes turns in. A flow declares the agents it needs as an
:class:`AgentCollection`, one role apiece, and says what it will do with each by the mixins
the role's type carries::

    class Worker(Agent, GoalCommandAgentMixin, SteeringAgentMixin):
        _permission = Permission(granular=(deny("~/.ssh"),))

    class Agents(AgentCollection):
        worker: Worker
        human: Outworlder

The flow is then handed an agent that can do exactly that and nothing more: `steer` on an
agent declared without :class:`SteeringAgentMixin`, or a `/goal` prompt without
:class:`GoalCommandAgentMixin`, raises :class:`~hmz.flows.CapabilityNotGranted`
whatever the harness underneath could do. A role typed as one harness's own protocol --
:class:`ClaudeCodeAgent` and the rest -- asks for that harness and everything it can do.

Everything here but the enums, :class:`Rule` and its three makers, :class:`Permission`,
:class:`Budget`, :class:`Graceful` and :class:`Usage` is a protocol for a type checker. What a
flow is handed at run time is the runtime's own object, shaped however is fastest, and answers
to these structurally. :class:`HarnessKind`, :class:`Budget`, :class:`Graceful` and
:class:`Usage` are written in :mod:`hmz.model`, where a frontend names them without the flow
API, and are the very classes found here.
"""

from __future__ import annotations

import functools
import itertools
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    Literal,
    Protocol,
    Self,
    cast,
    overload,
)

import pydantic

from hmz.model.budget import Budget, Graceful, Usage
from hmz.model.kinds import HarnessKind

from .collecting import RoleCollection
from .engine import registered

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from hmz.model.reflective import ReflectiveTool

    from .asking import Block
    from .envs import Env, Machine
    from .faces import Face
    from .hooks import (
        AskUserHookParams,
        AskUserHookResult,
        HookFn,
        NotificationHookParams,
        NotificationHookResult,
        OutworlderRunHookParams,
        OutworlderRunHookResult,
        PermissionRequestHookParams,
        PermissionRequestHookResult,
        PreToolUseHookParams,
        PreToolUseHookResult,
        SessionEndHookParams,
        SessionEndHookResult,
        SessionStartHookParams,
        SessionStartHookResult,
        StopHookParams,
        StopHookResult,
        SubagentStartHookParams,
        SubagentStartHookResult,
        SubagentStopHookParams,
        SubagentStopHookResult,
        UserPromptSubmitHookParams,
        UserPromptSubmitHookResult,
    )

__all__ = [
    "HARNESS_AGENTS",
    "PRESETS",
    "REFLECTIVE_MODES",
    "Access",
    "AcpAgent",
    "Agent",
    "AgentCollection",
    "AntigravityAgent",
    "AskUserHookAgentMixin",
    "BlockingPreToolUseHookAgentMixin",
    "Budget",
    "ClaudeCodeAgent",
    "CodexAgent",
    "CursorAgent",
    "DeepSeekHarnessAgent",
    "DevinAgent",
    "ForkAgentMixin",
    "ForkInPlaceAgentMixin",
    "GoalCommandAgentMixin",
    "Graceful",
    "GrokBuildAgent",
    "HarnessAgent",
    "HarnessKind",
    "InteractiveAgentMixin",
    "KimiCodeAgent",
    "LiteLLMAgent",
    "LoopCommandAgentMixin",
    "MemoryAgentMixin",
    "MiMoCodeAgent",
    "MiniMaxCodeAgent",
    "OhMyPiAgent",
    "OpenCodeAgent",
    "Outworlder",
    "Permission",
    "PermissionRequestHookAgentMixin",
    "PiAgent",
    "QwenCodeAgent",
    "Rule",
    "Session",
    "SteeringAgentMixin",
    "SubagentHookAgentMixin",
    "SubagentStartHookAgentMixin",
    "SubagentStopHookAgentMixin",
    "SupervisedAgentMixin",
    "Usage",
    "allow",
    "deny",
    "read_only",
]


#: How far each access reaches, so that the three order the way they widen.
_RANKS = {"none": 0, "read": 1, "write": 2}


def _rank(access: object) -> int:
    """Where one access stands among the three, for ordering them.

    Raises:
      TypeError: For anything that is not one of them.
    """
    rank = _RANKS.get(access) if isinstance(access, str) else None
    if rank is None:
        raise TypeError(f"{access!r} is not an access")
    return rank


class Access(StrEnum):
    """How much of a path an agent may touch, ordered `NONE < READ < WRITE`."""

    #: Nothing at all.
    NONE = "none"
    #: Read, and not write.
    READ = "read"
    #: Read and write.
    WRITE = "write"

    def __lt__(self, other: str, /) -> bool:
        return _rank(self) < _rank(other)

    def __le__(self, other: str, /) -> bool:
        return _rank(self) <= _rank(other)

    def __gt__(self, other: str, /) -> bool:
        return _rank(self) > _rank(other)

    def __ge__(self, other: str, /) -> bool:
        return _rank(self) >= _rank(other)


#: What a rule's path may not hold: a glob would name paths a rule cannot be held to one by
#: one, and a NUL no path at all.
_UNSAID = frozenset("*?[\0")


def _normal(path: object) -> str:
    """A rule's path, tidied: its anchor, then its components, none empty and none `.`.

    Raises:
      ValueError: If it is not anchored at `/`, `~` or `.`, climbs out with `..`, or holds a
        glob or a NUL.
    """
    said = path if isinstance(path, str) else ""
    head, _, rest = said.partition("/")
    parts = [part for part in rest.split("/") if part not in ("", ".")]
    if (
        not said
        or head not in ("", "~", ".")
        or ".." in parts
        or not _UNSAID.isdisjoint(said)
    ):
        raise ValueError(
            "a rule's path is /..., ~, ~/..., . or ./..., with no '..' and no glob; "
            f"not {path!r}"
        )
    return "/" + "/".join(parts) if not head else "/".join((head, *parts))


def _under(rule: str, path: str) -> bool:
    """Whether a rule at `rule` matches `path`, component by component, unresolved."""
    return rule in ("/", path) or path.startswith(rule + "/")


@dataclass(frozen=True, slots=True)
class Rule:
    """How much of one path, and everything beneath it, an agent may touch.

    The path is anchored, and is not resolved until a session opens: an absolute path is
    where it says, `~` the home directory of the user the harness runs as, and `.` the
    workdir the session works in. It is kept tidied -- `~/a//b/` is `~/a/b`, `./` is `.` --
    and names a path exactly: no glob, and no `..` climbing out of its anchor.

    Attributes:
      path: The path, `/abs`, `~` or `~/...`, `.` or `./...`.
      access: How much of it may be touched.

    Raises:
      ValueError: If `path` is anchored nowhere, climbs out of its anchor or holds a glob or
        a NUL, or `access` is not an :class:`Access`.
    """

    path: str
    access: Access

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", _normal(self.path))
        object.__setattr__(self, "access", Access(self.access))


def allow(path: str) -> Rule:
    """A rule that lets `path` be read and written."""
    return Rule(path, Access.WRITE)


def read_only(path: str) -> Rule:
    """A rule that lets `path` be read, and not written."""
    return Rule(path, Access.READ)


def deny(path: str) -> Rule:
    """A rule that keeps `path` from being read or written; under Landlock, not its metadata."""
    return Rule(path, Access.NONE)


#: Where a permission starts from: each comes to rules said ahead of its own.
PRESETS = ("read-only", "workspace-write", "danger-full-access")

_EXPANSIONS: Mapping[str, tuple[Rule, ...]] = MappingProxyType(
    {
        "read-only": (read_only("/"),),
        "workspace-write": (read_only("/"), allow(".")),
        "danger-full-access": (allow("/"),),
    }
)

#: The temporary directories a session that may write its workdir may write too, `$TMPDIR`
#: standing for wherever that is.
_TMPDIR = "$TMPDIR"
_TEMPORARY = ("/tmp", "/var/tmp", _TMPDIR)  # noqa: S108 -- named, not written to

#: What a fresh directory is named by where :meth:`Permission.covers` lays the anchors out:
#: a NUL, which no rule's path holds, so that it is beneath no rule but those above it.
_FRESH = "\0"

#: A path laid out, component by component from the root.
type _Laid = tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Permission:
    """What an agent may touch: a preset, the network, and rules over them path by path.

    The preset is where the rules start -- `read-only` grants reads from `/`,
    `workspace-write` writes the workdir besides, `danger-full-access` writes everything --
    and `granular` follows it. Each rule matches its path and everything beneath it, and the
    last that matches a path decides it; a path no rule matches is neither read nor written.
    A session that may write its workdir may write the temporary directories as well, and
    whatever the rules say, a harness keeps its own state, its sign-in and its temporary
    files -- but never its own program, which stays read-only, with every link on the way to
    it, wherever its state would hold it unless a rule grants it. `network` is the network,
    the harness's own web search and fetching included, and is independent of the rules. By
    default an agent may write its workdir, read elsewhere and go online, subject to the
    fence's exclusions.

    On each machine the fence excludes Humanize's credential stores, daemon secrets,
    run records and cache from broad grants. The selected sign-in and this session's
    own paths remain available. Landlock withdraws writes above protected stores while
    keeping private scratch and independent deeper writes. Linux `auto` prefers
    bubblewrap when needed to keep a write, when Landlock would close to new
    entries a write no rule requests that holds more than what it keeps read-only,
    such as the harness's state around its program, when Landlock cannot list an
    ancestor, or when Landlock cannot give the session pseudo-terminals of its
    own. With Landlock pinned or the only option, hmz names withdrawn writes and
    their stores once per session, even for fenced Full access, refuses the
    session where a temporary directory it grants holds a protected store (where
    the build Humanize installed on a machine it works on remotely holds the
    fence, names it read-only instead), names each directory so closed once per
    session, and says once per session where Landlock itself withholds the
    session's pseudo-terminals; a session left without them by an enclosing
    Landlock fence gets no such notice.

    Landlock requires ABI 3 or later to prevent truncation. It leaves metadata
    subject to the harness user's permissions. Even on read-only or denied paths
    the agent can read metadata and change the mode, owner, times and extended
    attributes wherever that user can.

    Whatever is granted, an agent's actions are never put to anybody for approval: every
    harness runs with approvals bypassed, or where a managed policy refuses that, in the most
    permissive mode short of the model reviewing itself, with every request approved. What
    limits an agent is this, and whatever hooks the flow hangs on it.

    Attributes:
      preset: One of :data:`PRESETS`.
      network: Whether the agent may reach the network.
      granular: Rules over the preset's, in the order they are said.

    Raises:
      ValueError: If `preset` is not one of :data:`PRESETS`.
      TypeError: If `network` is not a bool or a rule is not a :class:`Rule`.
    """

    preset: str = "workspace-write"
    network: bool = True
    granular: tuple[Rule, ...] = ()

    def __post_init__(self) -> None:
        if self.preset not in PRESETS:
            raise ValueError(
                f"preset is one of {', '.join(PRESETS)}, not {self.preset!r}"
            )
        if not isinstance(self.network, bool):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(f"network is a bool, not {self.network!r}")
        granular = tuple(self.granular)
        for rule in granular:
            if not isinstance(rule, Rule):  # pyright: ignore[reportUnnecessaryIsInstance]
                raise TypeError(f"{rule!r} is not a Rule")
        object.__setattr__(self, "granular", granular)

    @property
    def rules(self) -> tuple[Rule, ...]:
        """The preset's rules, then :attr:`granular`: the last that matches a path decides it."""
        return _EXPANSIONS[self.preset] + self.granular

    def access(self, path: str) -> Access:
        """How much of a path this lets an agent touch, read without resolving `~` or `.`.

        Args:
          path: A path as a rule's is said: `/abs`, `~` or `~/...`, `.` or `./...`.

        Returns:
          The access of the last rule that matches it -- `/` matching every path -- or NONE
          where none does.

        Raises:
          ValueError: If `path` is not one a rule could name.
        """
        said = _normal(path)
        found = Access.NONE
        for rule in self.rules:
            if _under(rule.path, said):
                found = rule.access
        return found

    def covers(self, other: Permission) -> bool:
        """Whether this grants at least what `other` does, at every path and on the network.

        Wherever the home directory, the workdir and `$TMPDIR` turn out to be: the two are
        compared at every path a rule of either names, at each temporary directory and at a
        fresh child of each, with each anchor laid out at a fresh directory beneath nothing,
        or beneath any one of those paths not anchored at itself -- every way the rules of
        either could fall one beneath another once resolved.

        On any machine: on a Mac too, which takes names for one that are spelled otherwise.
        Which machine it is for is not known here.

        Args:
          other: The permission asked for.

        Returns:
          True if no path, and not the network, is granted `other` more than this.
        """
        if not other.network <= self.network:
            return False
        if self.rules == other.rules:
            return True
        ours = tuple((rule.path, rule.access) for rule in self.rules)
        theirs = tuple((rule.path, rule.access) for rule in other.rules)
        return (
            _stands(ours, theirs)
            and _covers(ours, theirs)
            and all(
                _covers(_as_a_mac(ours, folds=folds), _as_a_mac(theirs, folds=folds))
                for folds in (False, True)
            )
        )


_Rules = tuple[tuple[str, "Access"], ...]


def _taken(path: str, *, folds: bool) -> str:
    """A path as a Mac may take it for another, its names in one case where a volume `folds`.

    With its accents in one form, and not by way of the volume of its users.
    """
    if not path.isascii():
        path = unicodedata.normalize("NFD", path)
        if folds:
            path = unicodedata.normalize("NFD", path.casefold())
    elif folds:
        path = path.lower()
    users = "/system/volumes/data"
    head = "".join(one.lower() if one.isascii() else one for one in path[: len(users)])
    rest = path[len(users) :]
    if head != users:
        return path
    if not rest:
        return "/"
    return rest if rest.startswith("/") else path


def _on_a_mac(path: str, *, folds: bool) -> str:
    """A path as a Mac may take it for another, where its volume `folds` names or does not.

    By way of the links that each Mac has for what is in `/private` too.
    """
    path = _taken(path, folds=folds)
    way, rest = path[: len("/private")], path[len("/private") :]
    parts = rest.split("/")
    name = parts[1] if len(parts) > 1 else ""
    linked = name.isascii() and name.lower() in ("tmp", "var", "etc")
    if way.isascii() and way.lower() == "/private" and rest.startswith("/") and linked:
        return rest
    return path


def _as_a_mac(rules: _Rules, *, folds: bool) -> _Rules:
    return tuple((_on_a_mac(path, folds=folds), access) for path, access in rules)


_GIVES: Final = {"none": 0, "read": 1, "write": 2}


def _stands(ours: _Rules, theirs: _Rules) -> bool:
    """Whether nothing is granted more by a path that may be one that `ours` holds to less.

    Nor held by such a path without being said so, unless `theirs` says that again after it.
    That may be so of each name by itself, as one path may be of two volumes that compare names
    otherwise; and of any path that is said by a number alone, by which a Mac has each thing.
    """

    def is_number(path: str) -> bool:
        return _taken(path, folds=True).startswith("/.vol/")

    def is_in(path: str, root: str) -> bool:
        root = root.rstrip("/")
        return path.startswith(root) and (
            len(path) == len(root) or path[len(root)] == "/"
        )

    def meets(one: str, other: str) -> tuple[bool, bool]:
        return is_in(one, other), is_in(other, one)

    def may_be(path: str, held: str) -> bool:
        mac = meets(_on_a_mac(path, folds=True), _on_a_mac(held, folds=True))
        return is_number(path) or is_number(held) or mac != meets(path, held)

    def gives(access: Access) -> int:
        return _GIVES[access.value]

    for at, (path, access) in enumerate(theirs):
        for start, (held, to) in enumerate(ours):
            if (
                gives(access) <= gives(to)
                or not may_be(path, held)
                or any(
                    one == path and gives(given) >= gives(access)
                    for one, given in ours[start:]
                )
                or any(
                    one == held and gives(given) <= gives(to)
                    for one, given in theirs[at:]
                )
            ):
                continue
            return False
    return True


@functools.lru_cache(maxsize=1024)
def _covers(wide: _Rules, narrow: _Rules) -> bool:
    """Whether the first rules grant at least what the second do, each path as it is said.

    Kept: a flow asks it of every call.
    """
    paths = {path for path, _ in (*wide, *narrow)}
    # Where no rule says `~`, where the home lies changes nothing; and beneath `/` is
    # beneath nothing.
    anchors = [".", _TMPDIR, *(["~"] if any(p[0] == "~" for p in paths) else [])]
    parents = sorted({*paths, *_TEMPORARY[:2]} - {"/"})
    for chosen in itertools.product(
        *([None, *(p for p in parents if p.partition("/")[0] != a)] for a in anchors)
    ):
        where = _placed(dict(zip(anchors, chosen, strict=True)))
        if where is None:
            continue
        ours, theirs = _resolved(wide, where), _resolved(narrow, where)
        for laid in {_at(path, where) for path in (*paths, *_TEMPORARY)}:
            for at in (laid, (*laid, _FRESH)):
                if _held(*ours, at) < _held(*theirs, at):
                    return False
    return True


def _at(path: str, where: Mapping[str, _Laid]) -> _Laid:
    """A rule's path, or `$TMPDIR`, laid out where its anchor was put."""
    head, _, rest = path.partition("/")
    return (where[head] if head else ()) + (tuple(rest.split("/")) if rest else ())


def _placed(chosen: Mapping[str, str | None]) -> dict[str, _Laid] | None:
    """Each anchor at a fresh directory beneath what was chosen for it; None for a cycle."""
    where: dict[str, _Laid] = {}
    for _ in chosen:
        for anchor, parent in chosen.items():
            head = parent.partition("/")[0] if parent else ""
            if anchor not in where and (not head or head in where):
                laid = _at(parent, where) if parent else ()
                where[anchor] = (*laid, _FRESH + anchor)
    return where if len(where) == len(chosen) else None


def _resolved(
    permission: _Rules, where: Mapping[str, _Laid]
) -> tuple[list[tuple[_Laid, Access]], list[_Laid]]:
    """A permission's rules laid out, and the temporary directories it writes besides."""
    rules = [(_at(path, where), access) for path, access in permission]
    writes = _held(rules, [], where["."]) is Access.WRITE
    return rules, [_at(path, where) for path in _TEMPORARY] if writes else []


def _held(
    rules: list[tuple[_Laid, Access]], granted: list[_Laid], path: _Laid
) -> Access:
    """How much of a laid-out path the rules and the grants allow: the deeper decides.

    The last rule that matches decides among the rules; a grant as deep as it or deeper
    writes the path all the same, so that a rule takes a temporary directory's grant away
    only beneath it.
    """
    depth, found = -1, Access.NONE
    for laid, access in rules:
        if path[: len(laid)] == laid:
            depth, found = len(laid), access
    if any(path[: len(one)] == one and len(one) >= depth for one in granted):
        return Access.WRITE
    return found


class Session(Protocol):
    """One conversation of one agent: its history, and nothing of where it works.

    Where a turn works is the turn's to say -- `env` on :meth:`Agent.run` -- so one session
    may take its turns in different environments. A flow does not close one: it is closed
    when the flow call that opened it ends, or as soon as nothing holds it any more,
    whichever comes first. Keep it in a variable for as long as there are turns to take in
    it, and let go of it when there are not.
    """

    @property
    def agent(self) -> Agent:
        """The agent whose conversation this is."""
        ...

    @property
    def usage(self) -> Usage:
        """What its turns have spent so far, up to date whenever it is read."""
        ...


class Agent(Protocol):
    """A coding agent, as a flow is handed one.

    `run` takes one turn in a session, in an environment, and answers with what the agent
    said, or, given an `output_schema`, with an instance of it::

        session = await agent.spawn()
        text = await agent.run("fix the build", session=session, env=repo)
        verdict = await agent.run("review it", session=session, output_schema=Verdict)

    `env` is where that one turn works -- commands run in its workdir, on its machine -- and
    None is the run's own workspace. A session's turns may each work somewhere else: the
    conversation goes with it, where its harness can carry it there, and
    :class:`~hmz.flows.UnsupportedOperation` is raised where it cannot. A `budget`
    there limits that one turn, on top of the flow's own. A prompt starting
    `/goal` or `/loop` hands the turn to the harness's own goal or loop command, which the
    role must be declared with :class:`GoalCommandAgentMixin` or
    :class:`LoopCommandAgentMixin` to use. It raises
    :class:`~hmz.flows.CapabilityNotGranted` for either without its mixin,
    :class:`~hmz.flows.BudgetExceeded` once a budget is spent,
    :class:`~hmz.flows.SessionError` for a session of another agent or one that is
    over, and the :class:`~hmz.flows.HarnessError` a failed turn came to.

    `harness_runtime` is where the session's harness runs. An environment is the harness
    installed on its machine, which must be the machine the turn works on; a
    :class:`~hmz.flows.Machine` is hmz's own harness carried there, working in a mirror of
    the turn's workdir where that is another machine -- and `envs.x.machine` of an
    environment on the machine hmz runs on is the harness here. None is the harness
    installed where the turn works, where it is there and can hold the turn, and else hmz's
    own here. It is settled by a session's first turn: a later turn whose choice comes to
    another machine, or to an installed harness where it was carried or the other way
    round, raises :class:`~hmz.flows.UnsupportedOperation`, as does a machine other than
    this one for a turn working on this one, an installed harness of another machine, and
    any choice for litellm. An environment or machine this run did not hand out raises
    `TypeError`.

    The `on_*` methods hang a hook on one moment of every session of this agent, replacing
    the one hung there before; `None` takes it down. The moments here are the ones every
    harness reaches; the mixins add the rest.

    Attributes:
      permission: What the role may touch. An agent given for it must hold at least this,
        and the flow's sessions run under exactly this.
      skills: The skills the role's sessions are given: a skill in the flow's own `skills/`
        by name, or one elsewhere as a git URL with `#<skill>`.
      tools: The flow's own functions the role's sessions hand the agent, each
        :class:`~hmz.flows.ReflectiveTool` of a name of its own: an `mcp`-mode one offered as
        a tool, a `cli`-mode one put on its PATH as a program. A role declaring one of a mode
        is filled only by a harness :data:`REFLECTIVE_MODES` lists that mode for.
    """

    permission: ClassVar[Permission] = Permission()
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    #: The names the first two above had before; still read, and refused where both are set
    #: to different things.
    _permission: ClassVar[Permission] = Permission()
    _skills: ClassVar[tuple[str, ...]] = ()

    @property
    def effort(self) -> str:
        """How hard the model is asked to think, in the harness's own words."""
        ...

    @property
    def harness(self) -> HarnessKind:
        """Which CLI it is."""
        ...

    @property
    def model(self) -> str:
        """Which model it runs."""
        ...

    @property
    def role(self) -> str:
        """The role it fills in the flow's `AgentCollection`."""
        ...

    @property
    def provider(self) -> str:
        """The account its turns run as, or "" for whoever this machine's CLI is logged in as."""
        ...

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        """The same agent, narrowed.

        Args:
          permission: What the derived agent may touch, or None for this one's.
          skills: Which of this one's skills it is given, or None for all of them.

        Returns:
          An agent whose sessions run under the narrower grant. This one is unchanged.

        Raises:
          CapabilityNotGranted: If either would widen what this agent was granted.
        """
        ...

    def on_session_start(
        self, fn: HookFn[SessionStartHookParams, SessionStartHookResult] | None
    ) -> None:
        """Hangs a hook on a session's first turn being about to start."""
        ...

    def on_user_prompt_submit(
        self, fn: HookFn[UserPromptSubmitHookParams, UserPromptSubmitHookResult] | None
    ) -> None:
        """Hangs a hook on a prompt being about to go to the agent."""
        ...

    def on_pre_tool_use(
        self, fn: HookFn[PreToolUseHookParams, PreToolUseHookResult] | None
    ) -> None:
        """Hangs a hook on the agent having reached for a tool.

        Its `block` refuses the tool on a harness that gates tools through its hooks, and is
        heard and refuses nothing on any other; a role declaring
        :class:`BlockingPreToolUseHookAgentMixin` is filled only by one that gates.
        """
        ...

    def on_notification(
        self, fn: HookFn[NotificationHookParams, NotificationHookResult] | None
    ) -> None:
        """Hangs a hook on the agent stopping to tell its user something."""
        ...

    def on_stop(self, fn: HookFn[StopHookParams, StopHookResult] | None) -> None:
        """Hangs a hook on a turn being about to end."""
        ...

    def on_session_end(
        self, fn: HookFn[SessionEndHookParams, SessionEndHookResult] | None
    ) -> None:
        """Hangs a hook on a session being closed."""
        ...

    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str: ...

    @overload
    async def run[TOutput: pydantic.BaseModel](
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[TOutput],
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> TOutput: ...

    async def spawn(self) -> Session:
        """Opens a new session of this agent, which works wherever its turns are taken.

        Its CLI is started as its first turn goes, which is where a harness that cannot be
        started there raises :class:`~hmz.flows.HarnessError`.

        Returns:
          The session, with no turns taken yet.
        """
        ...


class Outworlder(Agent, Protocol):
    """Whoever is outside the run -- the person at the prompt, or whatever stands in for one.

    A role typed as this is filled by the runtime and never by `-a`: at the top of a run it
    is the person who started it, and a flow calling another passes its own, or one made
    with :meth:`new`, or leaves the role out and the callee gets the run's. This is not
    steering: steering puts words into an agent's turn, while an outworlder takes turns of
    its own, as an agent of the flow.

    A turn is a question, and its answer is text or, given an `output_schema`, an instance
    of it: the whole schema is asked at once -- as one form, or as one value a caller hands
    back -- never field by field. `context` is what the person reads to decide, and `show`
    tells them something with nothing to answer::

        session = await human.spawn(face=Face.file("review.html"))
        await human.show((Markdown(text="tests pass; asking for review"),), session=session)
        review = await human.run(
            "Merge this?", session=session, output_schema=Review, context=(Diff(patch=p),)
        )

    While it is `away`, `run` answers at once: `""` for text, the schema's defaults where
    every field has one, and :class:`~hmz.flows.OutworlderAway` otherwise.
    """

    @classmethod
    def new(cls) -> Self:
        """An outworlder the caller stands in for, through :meth:`on_outworlder_run`.

        What a flow passes a callee that asks for an outworlder when it means to answer for
        it. Until a hook is hung on it, it is away.

        Returns:
          The outworlder.
        """
        return cast("Self", registered().new_outworlder())

    @property
    def away(self) -> bool:
        """Whether nobody is there to answer: `/afk` is on, or the run is `hmz run`."""
        ...

    def on_outworlder_run(
        self, fn: HookFn[OutworlderRunHookParams, OutworlderRunHookResult] | None
    ) -> None:
        """Hangs a hook that answers every `run` of an outworlder made with :meth:`new`."""
        ...

    async def spawn(self, *, face: Face | None = None) -> Session:
        """Opens a new session: one conversation with whoever is outside, asked in one place.

        Args:
          face: The page the session's questions are asked in where a person answers on the
            web, mounted for as long as the session lasts and keeping its state across them;
            or None for the form made from each question's schema. A caller answering for
            the person is told which face it would have been.

        Returns:
          The session, with no turns taken yet.
        """
        ...

    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Block] = (),
    ) -> str: ...

    @overload
    async def run[TOutput: pydantic.BaseModel](  # pyright: ignore[reportIncompatibleMethodOverride] -- it has no harness to place
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        output_schema: type[TOutput],
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Block] = (),
    ) -> TOutput: ...

    async def show(self, context: Sequence[Block], *, session: Session) -> None:
        """Tells whoever is outside something, with nothing to answer.

        It is shown in the session's place -- beside its questions, or in its face -- and a
        caller answering for the person through an SDK driver is handed it too where it
        listens. It never waits: nothing is held up for it to be read. While `away`, and on
        an outworlder made with :meth:`new`, it does nothing.

        Args:
          context: What to show.
          session: The session it belongs to.

        Raises:
          SessionError: If `session` is not one of this outworlder's.
        """
        ...


class AgentCollection(RoleCollection[Agent]):
    """The agents a flow declares, one attribute per role.

    Subclassed to declare roles, each typed as `Agent` or a subclass carrying mixins::

        class Agents(AgentCollection):
            coder: Coder
            reviewer: Agent | None = None

    A role annotated `X | None = None` may be left out by whoever runs the flow, and reads
    as `None` then; `NotRequired[X]` says the same, as collections declared it before.
    A flow reads its agents as attributes (`agents.coder`) or by key (`agents["coder"]`).
    """


# ------------------------------------------------------------------------------ the mixins


class ForkInPlaceAgentMixin(Protocol):
    """Lets a flow branch a session, the branch working in the workdir the session was in."""

    async def fork(self, session: Session) -> Session:
        """A new session that carries on from where one of this agent's sessions is.

        The fork is cut as its first turn goes, in the environment that turn works in: the
        same workdir as `session`'s last turn, or, granted :class:`ForkAgentMixin`, any
        workdir on the same machine.

        Args:
          session: The conversation to branch. It carries on unchanged.

        Returns:
          The new session.

        Raises:
          SessionError: If `session` is not one of this agent's, is over, or has taken no
            turn to carry on from.
        """
        ...


class ForkAgentMixin(ForkInPlaceAgentMixin, Protocol):
    """Lets a flow branch a session, or carry its next turn, into any workdir of its machine."""


class BlockingPreToolUseHookAgentMixin(Protocol):
    """Asks for a harness on which a `PRE_TOOL_USE` hook refuses a tool before it runs."""


class GoalCommandAgentMixin(Protocol):
    """Lets `run` take `/goal <objective>`: the harness keeps going until it decides it is met."""


class LoopCommandAgentMixin(Protocol):
    """Lets `run` take `/loop <interval> <task>`, the harness's own recurring task."""


class MemoryAgentMixin(Protocol):
    """Opts the role into its harness's cross-session memory, scoped to the run and role."""


class SteeringAgentMixin(Protocol):
    """Lets a flow put words into a turn while it runs."""

    async def steer(
        self,
        prompt: str,
        *,
        session: Session,
        queued: bool = True,
    ) -> None:
        """Puts a prompt into the turn a session is taking, as typing at the agent would.

        Args:
          prompt: What to say.
          session: The session whose turn it is.
          queued: Whether the agent takes it when it next looks, carrying on; or whether the
            turn is interrupted and goes on from this prompt, as pressing Esc first would.

        Raises:
          SessionError: If `session` is not taking a turn.
        """
        ...


class PermissionRequestHookAgentMixin(Protocol):
    """Lets a flow answer the harness asking whether a tool may run."""

    def on_permission_request(
        self,
        fn: HookFn[PermissionRequestHookParams, PermissionRequestHookResult] | None,
    ) -> None:
        """Hangs a hook on a tool asking to run. Its answer overrides bypassed approvals."""
        ...


class SubagentStartHookAgentMixin(Protocol):
    """Lets a flow hear of the agent starting subagents of its own."""

    def on_subagent_start(
        self, fn: HookFn[SubagentStartHookParams, SubagentStartHookResult] | None
    ) -> None:
        """Hangs a hook on a subagent starting."""
        ...


class SubagentStopHookAgentMixin(Protocol):
    """Lets a flow hear of, and hold on, the agent's subagents finishing."""

    def on_subagent_stop(
        self, fn: HookFn[SubagentStopHookParams, SubagentStopHookResult] | None
    ) -> None:
        """Hangs a hook on a subagent being about to finish."""
        ...


class AskUserHookAgentMixin(Protocol):
    """Lets a flow answer the agent stopping mid-turn to ask its user a question."""

    def on_ask_user(
        self, fn: HookFn[AskUserHookParams, AskUserHookResult] | None
    ) -> None:
        """Hangs a hook on the agent asking a question."""
        ...


class SubagentHookAgentMixin(
    SubagentStartHookAgentMixin, SubagentStopHookAgentMixin, Protocol
):
    """Hears of the agent's subagents both starting and finishing."""


class InteractiveAgentMixin(SteeringAgentMixin, AskUserHookAgentMixin, Protocol):
    """Talks with the agent mid-turn: steering it, and answering what it asks."""


class SupervisedAgentMixin(
    InteractiveAgentMixin,
    GoalCommandAgentMixin,
    PermissionRequestHookAgentMixin,
    Protocol,
):
    """Hands the agent an objective, talks with it mid-turn, and says whether each tool runs."""


# ---------------------------------------------------------------------- the harnesses


class HarnessAgent(Agent, Protocol):
    """An agent of one harness, and of no other: the harness driver `driver` names.

    A role typed as a subclass of it setting `driver` to a harness driver's id takes only that
    harness: another on `-a` is refused before the run starts, and a caller passing an agent
    of another harness raises :class:`~hmz.flows.CapabilityMissing`. It may be declared only
    with the agent mixins the driver says it serves -- its `hmz.toml`'s `agent-mixins` -- and a
    driver nobody has installed is refused as the flow is read::

        class Coder(HarnessAgent, ForkAgentMixin, SteeringAgentMixin):
            driver = "my-cli"

    Each of Humanize's own harnesses is one, with every mixin it serves: :class:`ClaudeCodeAgent`
    is `driver = "claude"`, and so on.

    Attributes:
      driver: The harness driver's id, as `-a <role>=<id>/...` names it.
    """

    driver: ClassVar[str] = ""


class ClaudeCodeAgent(
    HarnessAgent,
    BlockingPreToolUseHookAgentMixin,
    ForkAgentMixin,
    GoalCommandAgentMixin,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    """Claude Code, with everything it can do."""

    driver: ClassVar[str] = "claude"


class CodexAgent(
    HarnessAgent,
    ForkAgentMixin,
    GoalCommandAgentMixin,
    MemoryAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    """Codex, with everything it can do."""

    driver: ClassVar[str] = "codex"


class CursorAgent(
    HarnessAgent,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    Protocol,
):
    """Cursor Agent, with everything it can do."""

    driver: ClassVar[str] = "cursor-agent"


class OpenCodeAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    """opencode, with everything it can do."""

    driver: ClassVar[str] = "opencode"


class MiMoCodeAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    """MiMo Code, with everything it can do."""

    driver: ClassVar[str] = "mimo"


class MiniMaxCodeAgent(
    HarnessAgent,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    Protocol,
):
    """MiniMax Code, with everything it can do."""

    driver: ClassVar[str] = "mcode"


class QwenCodeAgent(
    HarnessAgent,
    BlockingPreToolUseHookAgentMixin,
    ForkInPlaceAgentMixin,
    MemoryAgentMixin,
    Protocol,
):
    """Qwen Code, with everything it can do."""

    driver: ClassVar[str] = "qwen"


class KimiCodeAgent(
    HarnessAgent,
    ForkAgentMixin,
    GoalCommandAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    """Kimi Code, with everything it can do."""

    driver: ClassVar[str] = "kimi"


class GrokBuildAgent(HarnessAgent, ForkInPlaceAgentMixin, MemoryAgentMixin, Protocol):
    """Grok Build, with everything it can do.

    Its `mcp`-mode tools reach it over ACP, the one way grok is given a tool of the flow's.
    While any are offered, a turn with an `output_schema` stays on ACP with the schema asked
    for in its prompt, and a permission whose fence writes nothing stays there too, held by
    the fence around the process. What only `grok -p` can say has no ACP equivalent, so the
    first turn of a fork and a turn with web search off or the network cut each raise
    :class:`~hmz.flows.HarnessUnrecoverable`, whose message names which.
    """

    driver: ClassVar[str] = "grok"


class PiAgent(
    HarnessAgent,
    ForkInPlaceAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    """pi, with everything it can do."""

    driver: ClassVar[str] = "pi"


class OhMyPiAgent(
    HarnessAgent,
    ForkInPlaceAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    """Oh My Pi, with everything it can do."""

    driver: ClassVar[str] = "omp"


class AntigravityAgent(HarnessAgent, Protocol):
    """Antigravity, with everything it can do."""

    driver: ClassVar[str] = "agy"


class DeepSeekHarnessAgent(HarnessAgent, GoalCommandAgentMixin, Protocol):
    """DeepSeek Harness, with everything it can do."""

    driver: ClassVar[str] = "dsh"


class DevinAgent(HarnessAgent, Protocol):
    """Devin CLI, with everything it can do."""

    driver: ClassVar[str] = "devin"


class LiteLLMAgent(HarnessAgent, ForkAgentMixin, Protocol):
    """A model called through litellm, with everything it can do: its turns take no `env`.

    Its tools are the flow's own alone, offered as functions its completions call and run in
    the flow's process; it has no shell, so no `clis`.
    """

    driver: ClassVar[str] = "litellm"


class AcpAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    """A CLI added by hand, known by the protocol it speaks, with everything that serves."""

    driver: ClassVar[str] = "acp"


class _Harnessed[V](Mapping[HarnessKind, V]):
    """A table of every harness, as its driver says: what is written here, else asked.

    Iterating it, and its length, are Humanize's own harnesses alone; looking up a harness
    not written here asks the engine what that harness driver's `hmz.toml` says, and a
    harness no driver answers is a `KeyError` as in any table.
    """

    def __init__(
        self,
        own: Mapping[HarnessKind, V],
        made: Callable[[HarnessKind], V | None],
        every: Iterable[HarnessKind] = (),
    ) -> None:
        self._own = MappingProxyType(dict(own))
        self._made = made
        self._every = tuple(every) or tuple(self._own)

    def __getitem__(self, kind: HarnessKind | str) -> V:
        held = self._own.get(cast("HarnessKind", kind))
        if held is not None:
            return held
        try:
            harness = HarnessKind(kind)
        except ValueError:
            raise KeyError(kind) from None
        made = self._made(harness)
        if made is None:
            raise KeyError(kind)
        return made

    def __iter__(self) -> Iterator[HarnessKind]:
        return iter(self._every)

    def __len__(self) -> int:
        return len(self._every)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({list(self._every)!r})"


def _said(kind: HarnessKind) -> tuple[frozenset[type], frozenset[str]] | None:
    """What a harness driver's `hmz.toml` says it serves, as the engine reads it, or None."""
    asked = getattr(registered(), "harness", None)
    return asked(str(kind)) if asked is not None else None


def _modes(kind: HarnessKind) -> frozenset[Literal["mcp", "cli"]] | None:
    said = _said(kind)
    if said is None:
        return None
    return frozenset[Literal["mcp", "cli"]](
        one for one in said[1] if one in ("mcp", "cli")
    )


#: The protocol made for each harness driver asked about, by its id and what it serves.
_MADE: dict[tuple[str, frozenset[type]], type] = {}


def _protocol(kind: HarnessKind) -> type | None:
    said = _said(kind)
    if said is None:
        return None
    key = (str(kind), said[0])
    made = _MADE.get(key)
    if made is None:
        bases = tuple(sorted(said[0], key=lambda one: one.__name__))
        made = _MADE[key] = cast(
            "type",
            cast("Any", type(HarnessAgent))(
                f"HarnessAgent[{kind}]",
                (HarnessAgent, *bases, Protocol),
                {
                    "__doc__": f"The {kind} harness, with everything it can do.",
                    "__module__": __name__,
                    "driver": str(kind),
                },
            ),
        )
    return made


#: The modes of :class:`~hmz.flows.ReflectiveTool` each harness takes, as its harness
#: driver's `hmz.toml` says in `reflective`: `mcp` for the flow's tools handed over as MCP
#: servers or, to a model called directly, as functions its chat completions call; `cli`
#: wherever there is a shell to run a program in.
REFLECTIVE_MODES: Mapping[HarnessKind, frozenset[Literal["mcp", "cli"]]] = _Harnessed(
    {}, _modes, HarnessKind
)

#: Each harness's own protocol, which is what a role typed as it asks for: that harness, and
#: every mixin it serves. A CLI added by hand is known by the protocol it speaks and nothing
#: else, so it is an `AcpAgent`. Humanize's own are the protocols written above, whose mixins
#: are what each built-in driver's `hmz.toml` names in `agent-mixins` -- tests hold the two
#: to each other; any other driver's is a :class:`HarnessAgent` made with the mixins its
#: `agent-mixins` names.
HARNESS_AGENTS: Mapping[HarnessKind, type] = _Harnessed(
    {
        HarnessKind.CLAUDE: ClaudeCodeAgent,
        HarnessKind.CODEX: CodexAgent,
        HarnessKind.CURSOR_AGENT: CursorAgent,
        HarnessKind.OPENCODE: OpenCodeAgent,
        HarnessKind.MIMO: MiMoCodeAgent,
        HarnessKind.MCODE: MiniMaxCodeAgent,
        HarnessKind.QWEN: QwenCodeAgent,
        HarnessKind.KIMI: KimiCodeAgent,
        HarnessKind.GROK: GrokBuildAgent,
        HarnessKind.PI: PiAgent,
        HarnessKind.OMP: OhMyPiAgent,
        HarnessKind.AGY: AntigravityAgent,
        HarnessKind.DSH: DeepSeekHarnessAgent,
        HarnessKind.DEVIN: DevinAgent,
        HarnessKind.LITELLM: LiteLLMAgent,
        HarnessKind.ACP: AcpAgent,
    },
    _protocol,
)
