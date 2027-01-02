# ruff: noqa: N818 -- the exceptions are named as the protocol names them
# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""The flow API: the module a flow is written against.

A flow is an async function decorated with `flow`. hmz calls it with handed objects --
agents, environments, sessions, a context and a state -- that satisfy the protocols of
this module structurally and are not instances of them. Every class declared here as a
`typing.Protocol` is one at run time.

A handed agent or environment allows exactly its grant: the mixins, `Permission`,
skills and reflective tools its role type declares. An operation outside
the grant raises `CapabilityNotGranted`, whatever the harness or machine underneath
supports. A role type declares a mixin by deriving from it, directly or through a
common set (a mixin whose only bases are other mixins).

`hmz.flows.__all__` lists exactly the names below, each importable from `hmz.flows`.
Importing `hmz.flows` imports no other hmz module, save those defining
`ReflectiveTool` and `ReflectiveCommand`. The message of an exception hmz raises is informative
unless a docstring here quotes it.

A flow engine does what this module cannot: defining or loading a flow, `current_env`,
`Outworlder.new`, and looking a harness up in `REFLECTIVE_MODES`, or in `HARNESS_AGENTS` where
it is not one of hmz's own (iterating either, and looking up hmz's own in `HARNESS_AGENTS`,
need none). Where none is registered, the first of them registers hmz's own, which this package
ships. What that engine must ask hmz's daemon -- a harness that is not one of hmz's own, and an
env driver -- it can ask only in a flow worker, a process hmz started to run a flow; elsewhere
they raise `RuntimeError` saying so. `load` answers elsewhere too, as it says. A harness the
daemon knows no driver of is still a `KeyError`.
"""

import dataclasses
import datetime
import os
import pathlib
from collections.abc import Callable, Coroutine, Generator, Iterator, Mapping, Sequence
from enum import StrEnum
from types import TracebackType
from typing import (
    Any,
    ClassVar,
    Literal,
    NamedTuple,
    Protocol,
    Self,
    SupportsIndex,
    overload,
)

import pydantic

__all__ = [
    "FACE_GUIDE",
    "HARNESS_AGENTS",
    "HOOK_TYPES",
    "PRESETS",
    "REFLECTIVE_MODES",
    "AcceleratedEnvMixin",
    "AcceleratedEnvPoolMixin",
    "Access",
    "AcpAgent",
    "Acquiring",
    "Agent",
    "AgentCollection",
    "AntigravityAgent",
    "AppleContainerEnv",
    "AppleContainerEnvPool",
    "Artifacts",
    "AskUserHookAgentMixin",
    "AskUserHookParams",
    "AskUserHookResult",
    "BashEnvMixin",
    "Block",
    "BlockingPreToolUseHookAgentMixin",
    "Budget",
    "BudgetExceeded",
    "CPUEnvMixin",
    "CPUEnvPoolMixin",
    "CapabilityMissing",
    "CapabilityNotGranted",
    "Chart",
    "ClaudeCodeAgent",
    "Code",
    "CodexAgent",
    "ComputeEnvMixin",
    "ComputeEnvPoolMixin",
    "CostExceeded",
    "CostUnknown",
    "CursorAgent",
    "DeepSeekHarnessAgent",
    "Deriving",
    "DevinAgent",
    "Diff",
    "DockerEnv",
    "DockerEnvPool",
    "DriverEnv",
    "DriverEnvPool",
    "DurationExceeded",
    "Env",
    "EnvCollection",
    "EnvCommandFailed",
    "EnvCommandTimeout",
    "EnvConnectionError",
    "EnvDriverKind",
    "EnvError",
    "EnvFileNotFound",
    "EnvPermissionDenied",
    "EnvPool",
    "EnvPoolCollection",
    "EnvUnavailable",
    "ExecResult",
    "Face",
    "FilesEnvMixin",
    "Flow",
    "FlowCancelled",
    "FlowContext",
    "FlowDefinitionError",
    "FlowDepthExceeded",
    "FlowException",
    "FlowFn",
    "FlowLoadConflict",
    "FlowNotFound",
    "FlowParams",
    "FlowRefError",
    "FlowRuntimeError",
    "FlowState",
    "FolderUntrusted",
    "ForkAgentMixin",
    "ForkInPlaceAgentMixin",
    "GPUEnvMixin",
    "GPUEnvPoolMixin",
    "GitEnvMixin",
    "GitWorktreeEnvMixin",
    "GoalCommandAgentMixin",
    "Graceful",
    "GrokBuildAgent",
    "HarnessAgent",
    "HarnessContended",
    "HarnessDropped",
    "HarnessError",
    "HarnessKilled",
    "HarnessKind",
    "HarnessMismatch",
    "HarnessMissing",
    "HarnessNotInstalled",
    "HarnessRefused",
    "HarnessSandboxed",
    "HarnessThrottled",
    "HarnessUnrecoverable",
    "HookFn",
    "HookKind",
    "HookParams",
    "HookResult",
    "Image",
    "ImageEnvMixin",
    "InteractiveAgentMixin",
    "Json",
    "KimiCodeAgent",
    "LiteLLMAgent",
    "LocalEnv",
    "LoopCommandAgentMixin",
    "Machine",
    "Markdown",
    "MemoryAgentMixin",
    "MemoryEnvMixin",
    "MemoryEnvPoolMixin",
    "MiMoCodeAgent",
    "MiniMaxCodeAgent",
    "MissingRole",
    "ModelUnavailable",
    "NotificationHookParams",
    "NotificationHookResult",
    "OhMyPiAgent",
    "OpenCodeAgent",
    "OutputSchemaError",
    "OutputTokensExceeded",
    "Outworlder",
    "OutworlderAway",
    "OutworlderRunHookParams",
    "OutworlderRunHookResult",
    "ParamsError",
    "Permission",
    "PermissionRequestHookAgentMixin",
    "PermissionRequestHookParams",
    "PermissionRequestHookResult",
    "PermissionTooNarrow",
    "PiAgent",
    "PooledFlowFn",
    "PreToolUseHookParams",
    "PreToolUseHookResult",
    "QwenCodeAgent",
    "ReflectiveCommand",
    "ReflectiveTool",
    "RepoEnvMixin",
    "RequirementError",
    "ResourceUnmet",
    "RewindError",
    "RewindableEnvMixin",
    "Rule",
    "ScratchDirEnvMixin",
    "ScratchError",
    "SequenceNotStr",
    "Session",
    "SessionEndHookParams",
    "SessionEndHookResult",
    "SessionError",
    "SessionStartHookParams",
    "SessionStartHookResult",
    "ShellEnvMixin",
    "SlurmEnv",
    "SlurmEnvPool",
    "SshEnv",
    "SshEnvPool",
    "StateNotSerializable",
    "SteeringAgentMixin",
    "StopHookParams",
    "StopHookResult",
    "SubagentHookAgentMixin",
    "SubagentStartHookAgentMixin",
    "SubagentStartHookParams",
    "SubagentStartHookResult",
    "SubagentStopHookAgentMixin",
    "SubagentStopHookParams",
    "SubagentStopHookResult",
    "SubdirEnvMixin",
    "SupervisedAgentMixin",
    "SwarmEnv",
    "SwarmEnvPool",
    "Table",
    "TempCloneBusy",
    "TemporaryClonedDirEnvMixin",
    "UnsupportedOperation",
    "Usage",
    "UserPromptSubmitHookParams",
    "UserPromptSubmitHookResult",
    "WorkspaceEnvMixin",
    "WorktreeError",
    "allow",
    "current_env",
    "deny",
    "flow",
    "load",
    "read_only",
]

# Defining a flow

@overload
def flow(fn: Callable[..., Coroutine[Any, Any, Any]], /) -> Flow:
    """Make a flow of an async function: `@flow`, or `@flow(...)` with keywords only.

    A flow declares agent roles, environment roles, pool roles and a params model, each
    by `flow`'s keyword of that name or by a parameter of the function (other than the
    first, the task) annotated as: an `AgentCollection`, `EnvCollection` or
    `EnvPoolCollection` subclass (every role of that kind); a `FlowParams` subclass;
    `FlowContext`; or an `Agent`, `Env` or `EnvPool[E]` subclass (one required role
    named as the parameter, optional where annotated `T | None = None`). An unannotated
    parameter named `agents`, `envs`, `pools`, `params` or `ctx` is read by its name.
    Undeclared kinds default to no roles and `FlowParams`. `env`, a `LocalEnv` subclass,
    declares what the flow's own environment (`flow_env`) must serve; the type of each
    `LocalEnv` role is that one or a base of it.

    The flow's name is `name`, else the function's `__name__`, and matches
    `[A-Za-z0-9_][A-Za-z0-9_.-]*`; its description is `description`, else the first
    line of the docstring, else `None`. A `hidden` flow is listed nowhere but loads and
    runs by its ref. Only a `resumable` flow gets a `FlowState` and can be resumed.

    Raises:
        FlowDefinitionError: As decorated, where the function is not a coroutine
            function, a parameter declares nothing and has no default, a keyword is not
            taken by the function, a keyword is of the wrong class or disagrees with an
            annotation, a thing is declared twice, `params` has a field `budget`, or the
            name is invalid. When the flow is first called or described, where a role
            annotation does not resolve or is not a fitting role type: an agent role
            type deriving from two harness protocols or holding an environment mixin
            (and the reverse), an `Outworlder` with a harness or mixin, an invalid
            `permission`, `skills` or `tools`, a `tools` holding a mode its harness
            protocol's harness does not take (`REFLECTIVE_MODES`) or held by an
            `Outworlder`, a role setting `_permission`, `_skills`, `_tools`, `clis` or
            `_clis` (names no longer read), a negative or `bool` resource,
            an `image` with whitespace, a pool `E` that is `LocalEnv` or bound to
            another driver, a role named `get`, `items`, `keys` or `values`, an
            environment and a pool role of one name, or a class attribute that no
            `hmz.flows` base declares. Where one module defines two flows of one name,
            when its flows are enumerated.
    """

@overload
def flow(
    fn: None = None,
    /,
    *,
    agents: type[AgentCollection] | None = None,
    envs: type[EnvCollection] | None = None,
    params: type[FlowParams] | None = None,
    name: str | None = None,
    description: str | None = None,
    hidden: bool = False,
    resumable: bool = False,
    pools: type[EnvPoolCollection] | None = None,
    env: type[LocalEnv] | None = None,
) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Flow]: ...

class FlowFn[A: AgentCollection, E: EnvCollection, P: FlowParams](Protocol):
    """A flow function: called with the task first and every declaration by keyword.

    Each declaring parameter receives its collection, params, context or role (`None`
    for an optional role left out); a function taking `**kwargs` also receives each of
    `agents`, `envs`, `params`, `ctx` (and `pools`, where declared) it names no
    parameter for. What it returns is the value of the flow call.
    """

    async def __call__(
        self, task: str, *, agents: A, envs: E, params: P, ctx: FlowContext
    ) -> Any: ...

class PooledFlowFn[
    A: AgentCollection,
    E: EnvCollection,
    P: FlowParams,
    Q: EnvPoolCollection,
](Protocol):
    """A flow function that also declares pools."""

    async def __call__(
        self, task: str, *, agents: A, envs: E, params: P, pools: Q, ctx: FlowContext
    ) -> Any: ...

class Flow(Protocol):
    """A flow, as `flow` or `load` returns it.

    `description` is the flow's description; `expected_*` and `resumable` are what was
    passed to `flow`.
    """

    @property
    def description(self) -> str | None: ...
    @property
    def expected_agents(self) -> type[AgentCollection]: ...
    @property
    def expected_envs(self) -> type[EnvCollection]: ...
    @property
    def expected_params(self) -> type[FlowParams]: ...
    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None: ...
    @property
    def expected_flow_env(self) -> type[LocalEnv] | None: ...
    @property
    def resumable(self) -> bool: ...
    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Agent | Sequence[Agent]],
        envs: Mapping[str, Env],
        params: FlowParams,
        budget: Budget | None = None,
        pools: Mapping[str, EnvPool[Any]] | None = None,
        flow_env: Env | None = None,
    ) -> Any:
        """Run the flow as a nested call of the calling flow and return its value.

        `agents`, `envs` and `pools` are keyed by the callee's role names, holding
        objects handed out in this epic; `params` is read as `FlowParams` describes;
        `budget` applies on top of what remains of the caller's. The callee is granted
        exactly what its own roles declare, and its hooks and sessions are its own. An
        exception the callee raises reaches the caller unwrapped.

        `flow_env`, held to what the callee's `env` declares, fills the callee's `LocalEnv`
        roles and is its default environment; `None` keeps the caller's of each.

        Raises:
            TypeError: `budget` is neither `None` nor a `Budget`, or `flow_env` neither
                `None` nor an `Env` handed out in this epic.
            FlowRuntimeError: Awaited outside every epic.
            FlowCancelled: The caller, a call above it, or the epic has ended.
            FlowDepthExceeded: Flow calls would nest more than 64 deep.
            RequirementError: Before anything of the callee runs or is spent, as the
                subclass that applies -- `MissingRole` (a required role not given),
                `CapabilityMissing` (a declared mixin missing, or an agent given for an
                `Outworlder` role), `PermissionTooNarrow`, `HarnessMismatch`,
                `ResourceUnmet` -- or itself for a value not handed out in this epic, a
                pool not handed to the caller, or a role the callee does not declare.
        """

class FlowParams(pydantic.BaseModel):
    """The base of a flow's params model; declare a flow's params as its fields.

    Validation refuses undeclared keys; serialization writes infinite and NaN floats as
    `"Infinity"`, `"-Infinity"` and `"NaN"`. Params given for a flow call are read as:
    an instance of the flow's own model, as it is; another `pydantic.BaseModel`, dumped
    and validated; a mapping, validated, and validated once more with each failing `str`
    value parsed as JSON where it is JSON. Anything else, or a failed validation,
    raises `ParamsError`.
    """

    model_config: ClassVar[pydantic.ConfigDict]

# Flow context and state

class Artifacts(Protocol):
    """The files a flow produced, and where it registers them.

    The bytes are kept once per distinct content, so the same file registered twice is one
    file on disk, remembered as two registrations. A run may register at most 256 files,
    64 MiB each, and 256 MiB of distinct bytes in all.
    """

    def add(self, name: str, data: bytes) -> None:
        """Registers one file this call produced, to be carried with the run.

        Args:
          name: What to call the file, as a reader is shown it. A name, not a path: `/`
            separates the parts the tool that made it names, and a character that is not
            drawn -- a control character or a direction override -- is refused.
          data: Its bytes. Registered again, the same bytes are kept once and counted once.

        Raises:
          FlowRuntimeError: If the run cannot take it: a name that is not a name, more
            than 64 MiB for one file, more than 256 registrations, or more than 256 MiB
            of distinct bytes.
        """

class FlowContext(Protocol):
    """The context of one flow call; each call has its own."""

    @property
    def artifacts(self) -> Artifacts:
        """Where this call registers the files it produced.

        They are carried with the epic: kept beside its record, named by the SHA-256 of
        their bytes, and carried in a bundle only when whoever exports it asks for the
        bytes as well as the records.
        """

    @property
    def attempt(self) -> str:
        """What the start of the epic this call is part of is called, the same in every call.

        As whoever started the epic named it (`Run.attempt`), or one Humanize made where
        none was named. A resumed epic is a start of its own, with an attempt of its own.
        """

    @property
    def budget(self) -> Budget:
        """The call's effective budget now: see `Budget`.

        In a resumed epic, a finite `cost` the epic was given is held less what the epics
        it goes on from spent, so that the line of epics is held to it as one run; `usage`
        counts this epic's spending alone.
        """

    @property
    def flow(self) -> Flow:
        """The flow being called."""

    def progress(self, done: float, total: float | None = None) -> None:
        """Report how far along this call is, shown beside it while it runs.

        `done` is how much of the work is done and `total` how much there is, in units
        the flow picks (items, steps, bytes). The pair is live state of the running
        call: it is not kept, a resumed call reports afresh, and it says nothing about
        what a call costs or when it will end. Omitting `total` keeps the total last
        reported (initially None, an unknown denominator).
        """

    @property
    def resumed(self) -> bool:
        """Whether this call picks up a call of an earlier epic.

        A resumed epic is a new epic whose top call resumes the earlier top call. A
        nested call under a resumed call resumes the earliest unclaimed earlier call
        with the same caller, callee ref, task, agents, environments and params, and
        otherwise starts afresh. Agents are the same where harness, account, model,
        effort, permission and skills are; environments where derived the same way
        from the same driver, provider and workdir.
        """

    @property
    def state(self) -> FlowState | None:
        """The call's `FlowState` for a resumable flow, `None` otherwise."""

    @property
    def usage(self) -> Usage:
        """What this call and every call under it have spent so far."""

class FlowState(Protocol):
    """The durable key-value state of a resumable flow call.

    A value reads back as its JSON round trip, and a resumed call sees the state its
    earlier call had when that epic ended. Every write and deletion is durable before
    it returns, or raises `FlowRuntimeError`: once the epic's journal could not be
    written, or what the epic spent could not be written down, it keeps nothing more,
    and nothing resumes it from beyond what it kept -- save where its journal could be
    neither set aside nor emptied, when a resumed call may see the write or deletion
    that raised. Mutating a value read does not change the state; assign it again.
    A resumable flow called under a non-resumable top call gets a state held for the
    epic only.

    A `Session` may be kept in the state, anywhere inside a value: the write keeps its
    conversation as it stands then. Each read returns a new session of the reading
    call's agent of that role whose first turn carries the kept conversation on as a
    fork, in this epic and in every epic resuming it. That first turn raises
    `UnsupportedOperation` for another harness or a harness off this machine, and
    `SessionError` where the kept conversation is gone.
    """

    def __getitem__(self, key: str) -> Any:
        """The value kept under `key`.

        Raises:
            KeyError: Nothing is kept under `key`.
        """

    def __setitem__(self, key: str, value: Any) -> None:
        """Keep `value` under `key`.

        Raises:
            StateNotSerializable: Writing nothing, where `key` is not a `str`, `value`
                is not JSON (infinities and NaN allowed), or it holds a session that has
                taken no turn, is mid-turn, is closed, is another call's agent's or an
                outworlder's, whose harness does not fork or is `opencode` or `mimo`,
                or whose last turn's harness ran off this machine.
        """

    def __delitem__(self, key: str) -> None:
        """Delete what is kept under `key`.

        Raises:
            KeyError: Nothing is kept under `key`.
        """

    def __contains__(self, key: str) -> bool: ...

# Agents

class AgentCollection(Mapping[str, Agent | Sequence[Agent]]):
    """The agent roles of a flow, as annotated attributes of a subclass.

    Each annotation is the role's type, or a homogeneous sequence of it (`list[T]`,
    `tuple[T, ...]`, or `Sequence[T]`, where `T` is `Agent` or a subclass other than
    `Outworlder`); base classes' annotations count too. A role annotated `T | None = None`,
    `NotRequired[...]`, or a sequence role with an empty sequence default (`()` or `[]`)
    may be left out; every other role must be given, except `Outworlder` roles, which hmz
    fills. An instance maps each role given or filled to its agent (or sequence of agents)
    and exposes it as an attribute; a role left out is absent and reads its class default
    (`None`, `()`, or `[]`). It cannot be changed.
    """

    def __init__(
        self,
        roles: Mapping[str, Agent | Sequence[Agent]] | None = None,
        /,
        **named: Agent | Sequence[Agent],
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

class Agent(Protocol):
    """An agent of a flow: a model behind a harness, filling one role.

    A role type sets `permission` (default `Permission()`), `skills` and `tools`
    (default empty) as class attributes; the first non-`hmz.flows` class of the MRO that
    sets one wins. Every session of the agent runs under exactly that permission
    and those skills, offers exactly the `mcp`-mode tools of `tools` and puts exactly its
    `cli`-mode tools on `PATH`. No two of `tools` share a name. A role filled by a
    harness whose `REFLECTIVE_MODES` lacks a mode of its tools is refused before the
    epic starts, and with `CapabilityMissing` in a nested call.

    Each `skills` entry is a directory under the flow's `skills/` holding `SKILL.md`,
    or a git URL (holding `#` or `://`): `<url>#<skill>` selects one skill of the
    repository's `skills/`, `<url>` all of them; the flow's own skill wins a name
    clash. The repository is one reached over `https` or `ssh`, `<user>@<host>:<path>`
    included, or a path or `file` URL on the daemon's machine; a flow that names one by
    any other scheme is refused as it is installed or started. Skills are resolved
    before the role's first turn, missing ones raising
    `FlowDefinitionError`, and are given only to the session, never installed into a
    harness's user configuration.

    Every harness runs with approvals bypassed and no model reviewing actions: only the
    permission and the flow's hooks limit an agent.
    """

    permission: ClassVar[Permission] = ...
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    default_agent: ClassVar[str | None] = None
    @property
    def effort(self) -> str:
        """The effort in the harness's own words; `""` where none or `auto` was given."""

    @property
    def harness(self) -> HarnessKind: ...
    @property
    def model(self) -> str:
        """The model as it was given."""

    @property
    def role(self) -> str:
        """The role the agent fills."""

    @property
    def provider(self) -> str:
        """The account turns run as; `""` for the harness's own sign-in."""

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        """A narrower handle on the same agent; this one is unchanged.

        `None` keeps this agent's permission or skills. The two share hooks and
        sessions, and the derived one keeps the reflective tools.

        Raises:
            TypeError: `permission` is neither `None` nor a `Permission`.
            CapabilityNotGranted: This permission does not cover `permission`, or
                `skills` names a skill this agent was not granted.
        """

    async def spawn(self) -> Session:
        """A new session that has taken no turn; its first turn settles where it runs.

        Raises:
            FlowCancelled: The caller or the epic has ended.
        """

    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_env: Env | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str:
        """Take one turn in `session` and return the agent's last message.

        With `output_schema`, return an instance of it, validated from the final text
        stripped, else each fenced code block, else the span from the first `{` to the
        last `}`. `env=None` is the default environment (see `current_env`); `budget`
        limits this turn alone, on top of every budget above it. `effort` asks how hard
        the harness thinks for this turn alone (including any `STOP` continuation or
        steer within it), leaving `Agent.effort`, later turns, forks and `FlowState`
        unchanged. An agent configured with an explicit rung (or a pinned nous node or
        a model ID with a fixed rung) keeps it; roles left unset or set to `"auto"`
        take the turn's request. `None` or `""` inherits the conversation's setting,
        `"auto"` asks for the harness's default (a no-op on generic `acp` and
        `Outworlder`), and any other string must name a rung on the harness's ladder.
        For a named request, an unpinned fallback translates the rung to its ladder.
        Before placement, session opening or hooks, built-in drivers skip candidates
        whose cached model list rules out the effective rung.
        A session takes one turn at a time. Sessions of one agent may run concurrently.

        `harness_env` places the harness: `None` is Auto (runs in target `work_env`
        when the harness CLI is installed and fenceable and hook-compatible there, else
        falls back to the default local harness env; a session held to a permission is
        refused with `HarnessSandboxed` where the runtime of `work_env` says that its
        machines cannot fence); `harness_env=work_env` forces
        execution in `work_env` without falling back; `harness_env=other_env` forces
        execution in `other_env`, propagating `other_env`'s `env_vars` without writing
        mirror files into `other_env.workdir`. Same-machine execution
        (`harness_env.machine == work_env.machine`) runs directly without a workspace
        mirror, while cross-machine execution (`harness_env.machine != work_env.machine`)
        mirrors the workspace automatically. The first turn fixes the session's
        placement; a later turn in another workdir on the same machine forks the
        conversation there.

        On the first turn a `SESSION_START` context is prepended; a
        `USER_PROMPT_SUBMIT` context is appended; queued steers are appended; a `STOP`
        result with `block=True` and a `reason` sends `reason` as the next prompt of the
        same turn. A prompt `/goal ...` or `/loop ...` needs `GoalCommandAgentMixin` or
        `LoopCommandAgentMixin`; every other prompt reaches the harness unchanged.

        Raises:
            CapabilityNotGranted: A `/goal` or `/loop` prompt, or a later turn in another
                workdir, without its mixin; nothing is sent.
            BudgetExceeded: The subclass for a limit spent before or during the turn.
            CostUnknown: Under strict cost caps, the turn, or one before it under the
                same finite cost limit, spent what cannot be counted.
            TypeError: `env` or `harness_env` was not handed out in this epic, is not an
                `Env`, or `effort` is neither `None` nor a `str`.
            ValueError: `effort` is not on the harness's ladder.
            SessionError: `session` is not this agent's (or a derived one's), is busy,
                closed or interrupted, is a fork whose parent moved on, `env`'s workdir
                is not a directory, or a `USER_PROMPT_SUBMIT` hook blocked.
            UnsupportedOperation: `env` or `harness_env` on an agent whose harness
                driver says `environment = false`, as `litellm`'s; a named `effort`
                (other than `""` or `"auto"`) on an `Outworlder` or `acp` agent; a
                later turn on another machine, another placement, or another workdir on
                a harness that cannot fork there; a reflective tool on a harness off
                this machine; a harness off this machine that keeps its own memory out
                only on it; or what the harness has no means to do.
            HarnessMissing: No eligible model for a named effort request.
            HarnessNotInstalled: A harness CLI absent from the chosen `harness_env` machine.
            HarnessSandboxed: The session cannot be held to its permission.
            FolderUntrusted: Its project has settings its harness's launchers name, in a
                folder not trusted as it is now.
            OutputSchemaError: No candidate validates as `output_schema`.
            HarnessError: The subclass the harness's failure maps to.
            FlowCancelled: The caller or the epic has ended.
            FlowRuntimeError: What the epic spent could not be written down, as an earlier
                turn ended or before this one was sent, which is then not sent: it takes
                no further turn.
            asyncio.CancelledError: The awaiting task was cancelled; the harness is
                interrupted.
        """

    @overload
    async def run[T: pydantic.BaseModel](
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_env: Env | None = None,
        output_schema: type[T],
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> T: ...
    def on_session_start(
        self, fn: HookFn[SessionStartHookParams, SessionStartHookResult] | None
    ) -> None:
        """Hang `fn` on this moment of every session of this agent; `None` removes it.

        Each `on_*` method replaces the hook hung on its moment. See `HookFn`.
        """

    def on_user_prompt_submit(
        self, fn: HookFn[UserPromptSubmitHookParams, UserPromptSubmitHookResult] | None
    ) -> None: ...
    def on_pre_tool_use(
        self, fn: HookFn[PreToolUseHookParams, PreToolUseHookResult] | None
    ) -> None: ...
    def on_notification(
        self, fn: HookFn[NotificationHookParams, NotificationHookResult] | None
    ) -> None: ...
    def on_stop(self, fn: HookFn[StopHookParams, StopHookResult] | None) -> None: ...
    def on_session_end(
        self, fn: HookFn[SessionEndHookParams, SessionEndHookResult] | None
    ) -> None: ...

class _Harnesses(type):
    def __iter__(cls) -> Iterator[HarnessKind]:
        """Hmz's own harnesses, `CLAUDE` to `ACP` in the order below."""

    def __len__(cls) -> int: ...

class HarnessKind(str, metaclass=_Harnesses):
    """A harness's id: `[a-z][a-z0-9-]*`, whether or not a harness driver of it is installed.

    Made of the id of one of hmz's own, it is that one's constant below (`is` holds); any
    other is the id of a harness driver, valued as the command line names it. `LITELLM` is a
    model called directly, chat completions over the session's history, with no shell or
    filesystem and no tools but the flow's `mcp`-mode tools. `ACP` is a harness a user added,
    driven over the Agent Client Protocol.

    Raises:
        ValueError: Made of anything that is no such id.
    """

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
    def value(self) -> str:
        """The id, as a `str`."""

    @property
    def name(self) -> str:
        """The constant's name for one of hmz's own, such as `CURSOR_AGENT`; else the id."""

REFLECTIVE_MODES: Mapping[HarnessKind, frozenset[Literal["mcp", "cli"]]]
"""Read-only: each `HarnessKind` to the `ReflectiveTool` modes its harness takes.

Each is what the `hmz.toml` of the harness driver answering it names in `reflective`: of
hmz's own, `cli` for every one but `litellm`, which has no shell, and `mcp` for every one.
Iterating it is iterating hmz's own; one no driver answers raises `KeyError`.
"""

HARNESS_AGENTS: Mapping[HarnessKind, type]
"""Read-only: each `HarnessKind` to its harness protocol below.

A harness protocol's bases are exactly the mixins its harness serves. A role typed as
one asks for that harness: another harness is refused before the epic starts, and with
`HarnessMismatch` in a nested call. A role typed `Agent` plus mixins takes any harness
serving them all. Iterating it is iterating hmz's own; looking up a harness driver's id
answers a `HarnessAgent` whose `driver` is that id and whose bases are the mixins its
`hmz.toml`'s `agent-mixins` names, and one no driver answers raises `KeyError`.
"""

# Agent mixins

class ForkInPlaceAgentMixin(Protocol):
    """Grants `fork`, with the fork's first turn in its parent's last workdir."""

    async def fork(self, session: Session) -> Session:
        """A new session continuing `session`'s conversation, which is unchanged.

        The fork is cut by its first turn, in that turn's `env`; `session` stays open
        until then.

        Raises:
            CapabilityNotGranted: The grant lacks this mixin.
            SessionError: `session` is not this agent's, is closed, or has taken no
                turn; and, on the fork's first turn, where `session` took a turn since
                or the harness failed to cut the fork.
        """

class ForkAgentMixin(ForkInPlaceAgentMixin, Protocol):
    """Further grants a fork's first turn, and later turns, in another workdir of the machine."""

class BlockingPreToolUseHookAgentMixin(Protocol):
    """A harness on which a `PRE_TOOL_USE` result with `block=True` refuses the tool."""

class GoalCommandAgentMixin(Protocol):
    """Grants prompts `/goal ...`, handed to the harness's own goal command."""

class LoopCommandAgentMixin(Protocol):
    """Grants prompts starting `/loop`, passed to the harness as written."""

class MemoryAgentMixin(Protocol):
    """Opts the role into its harness's cross-session memory, scoped to the run and role."""

class SteeringAgentMixin(Protocol):
    async def steer(
        self, prompt: str, *, session: Session, queued: bool = True
    ) -> None:
        """Put `prompt` into the turn `session` is taking, as typing at the agent would.

        Queued, the agent reads it at its next opportunity; otherwise the current step
        is interrupted and the turn continues from it.

        Raises:
            CapabilityNotGranted: The grant lacks this mixin.
            SessionError: `session` is another agent's, closed, or has no turn under way.
        """

class PermissionRequestHookAgentMixin(Protocol):
    def on_permission_request(
        self,
        fn: HookFn[PermissionRequestHookParams, PermissionRequestHookResult] | None,
    ) -> None:
        """As `Agent.on_session_start`; `CapabilityNotGranted` without this mixin."""

class SubagentStartHookAgentMixin(Protocol):
    def on_subagent_start(
        self, fn: HookFn[SubagentStartHookParams, SubagentStartHookResult] | None
    ) -> None:
        """As `Agent.on_session_start`; `CapabilityNotGranted` without this mixin."""

class SubagentStopHookAgentMixin(Protocol):
    def on_subagent_stop(
        self, fn: HookFn[SubagentStopHookParams, SubagentStopHookResult] | None
    ) -> None:
        """As `Agent.on_session_start`; `CapabilityNotGranted` without this mixin."""

class AskUserHookAgentMixin(Protocol):
    def on_ask_user(
        self, fn: HookFn[AskUserHookParams, AskUserHookResult] | None
    ) -> None:
        """As `Agent.on_session_start`; `CapabilityNotGranted` without this mixin."""

# Common sets of agent mixins

class SubagentHookAgentMixin(
    SubagentStartHookAgentMixin, SubagentStopHookAgentMixin, Protocol
): ...
class InteractiveAgentMixin(SteeringAgentMixin, AskUserHookAgentMixin, Protocol): ...
class SupervisedAgentMixin(
    InteractiveAgentMixin,
    GoalCommandAgentMixin,
    PermissionRequestHookAgentMixin,
    Protocol,
): ...

# Harness protocols

class HarnessAgent(Agent, Protocol):
    """An agent of one harness, and of no other: the harness driver `driver` names.

    A role typed as a subclass of it setting `driver` to a harness driver's id takes only
    that harness: another on `-a` is refused before the epic starts, and with
    `HarnessMismatch` in a nested call. It may be declared only with the agent mixins the
    driver serves, as its `hmz.toml`'s `agent-mixins` names them; a driver nobody has
    installed, or one not serving a mixin declared, raises `FlowDefinitionError` as the flow
    is read. Each harness protocol below is one, `driver` its harness's id.
    """

    driver: ClassVar[str]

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
    driver: ClassVar[str] = "codex"

class CursorAgent(
    HarnessAgent, SubagentStartHookAgentMixin, SubagentStopHookAgentMixin, Protocol
):
    driver: ClassVar[str] = "cursor-agent"

class OpenCodeAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    driver: ClassVar[str] = "opencode"

class MiMoCodeAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    driver: ClassVar[str] = "mimo"

class MiniMaxCodeAgent(
    HarnessAgent,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    Protocol,
):
    driver: ClassVar[str] = "mcode"

class QwenCodeAgent(
    HarnessAgent,
    BlockingPreToolUseHookAgentMixin,
    ForkInPlaceAgentMixin,
    MemoryAgentMixin,
    Protocol,
):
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
    driver: ClassVar[str] = "kimi"

class GrokBuildAgent(HarnessAgent, ForkInPlaceAgentMixin, MemoryAgentMixin, Protocol):
    """With an `mcp`-mode tool offered, some turns raise `HarnessUnrecoverable`.

    Those are a fork's first turn, a turn without network, and every turn of an agent set
    up with web search off or another setting only `grok -p` takes; the message names
    which. A turn with an `output_schema` or without write access to the workdir runs.
    """

    driver: ClassVar[str] = "grok"

class PiAgent(
    HarnessAgent,
    ForkInPlaceAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    driver: ClassVar[str] = "pi"

class OhMyPiAgent(
    HarnessAgent,
    ForkInPlaceAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
):
    driver: ClassVar[str] = "omp"

class AntigravityAgent(HarnessAgent, Protocol):
    driver: ClassVar[str] = "agy"

class DeepSeekHarnessAgent(HarnessAgent, GoalCommandAgentMixin, Protocol):
    driver: ClassVar[str] = "dsh"

class DevinAgent(HarnessAgent, Protocol):
    driver: ClassVar[str] = "devin"

class LiteLLMAgent(HarnessAgent, ForkAgentMixin, Protocol):
    """Takes no `env` or `harness_env`, and no `cli`-mode tools.

    Its `mcp`-mode tools are offered as functions the model's chat completions may call: a
    completion calling any has each one run, and the model is sent their answers and asked
    again, all within the one turn, until a completion calls none; that one is the turn's
    answer. Every completion counts toward the turn's tokens and budget. A turn whose
    100th completion still calls tools fails with `HarnessUnrecoverable`.
    """

    driver: ClassVar[str] = "litellm"

class AcpAgent(HarnessAgent, ForkInPlaceAgentMixin, Protocol):
    """With an `mcp`-mode tool offered, some CLIs raise `HarnessUnrecoverable` on every turn.

    Those are the CLIs that say at the handshake they start no MCP server over stdio
    (`"stdio": false` in their `mcpCapabilities`).
    """

    driver: ClassVar[str] = "acp"

# Reflective tools

@dataclasses.dataclass(frozen=True, slots=True)
class ReflectiveCommand:
    """One subcommand of a `cli`-mode `ReflectiveTool`, run as the tool's own `call` is.

    It takes one `--<field>` option per field of `takes`, as the tool does.
    """

    name: str
    about: str
    call: Callable[..., Any]
    takes: type[pydantic.BaseModel] | None = None

@dataclasses.dataclass(frozen=True, slots=True)
class ReflectiveTool:
    """A function of the flow's that every session of the role hands the agent.

    `call` -- sync or async -- runs on the flow's event loop with a `takes` instance (or
    nothing), and the turn waits. A harness takes the modes `REFLECTIVE_MODES` lists
    for it.

    In `mcp` mode (the default) it is a tool offered as `name`, described by `about`,
    taking the JSON Schema of `takes` (or no arguments). The agent reads a `str` back as
    it is, `None` as `done`, anything else as JSON; an exception is reported to the
    agent as the tool failing and fails neither the turn nor the flow. Served only by a
    harness running on this machine.

    In `cli` mode it is a program `name` on the `PATH` of every process of the role's
    harness: given `call`, a program of one command, taking one `--<field>` option per
    field of `takes`, required where the field has no default and helped by its
    description -- a `bool` as `--<field>`/`--no-<field>`, a list as one or more words,
    a `Literal` or `Enum` as one of its values; given `commands`, its first argument
    names one of them, each taking options as such a program does. `--help` prints
    help, exit 0. Arguments refused print usage and an error to stderr, exit 2.
    Otherwise it calls the function: a returned `str` is printed (newline added where
    missing), `None` prints nothing, anything else is printed as JSON indented 2, exit
    0; `SystemExit(n)` exits `n`; another exception writes `<name>: <type>: <message>`
    to stderr, exit 1. Run after its session stops offering it: `<name>: command not
    found`, exit 127.

    Raises:
        ValueError: `mode` is neither `mcp` nor `cli`, or `call` is neither `None` nor
            callable. In `mcp` mode: `name` is empty, `call` is `None`, or `commands`
            is not empty. In `cli` mode: `name` is empty, starts with `.` or `-`, or
            holds a character other than ASCII letters, digits, `.`, `_` and `-`; not
            exactly one of `call` and `commands` is given; `takes` is given with
            `commands`; or two commands share a name.
    """

    name: str
    about: str
    call: Callable[..., Any] | None = None
    takes: type[pydantic.BaseModel] | None = None
    _: dataclasses.KW_ONLY
    mode: Literal["mcp", "cli"] = "mcp"
    commands: tuple[ReflectiveCommand, ...] = ()
    def run(self, argv: Sequence[str]) -> tuple[int, str, str]:
        """The exit status, stdout and stderr of the program for `argv`, sans its name.

        Raises:
            ValueError: The tool is in `mcp` mode.
        """

# Permissions

class Access(StrEnum):
    """Access to a path, ordered `NONE < READ < WRITE`.

    Comparing with a value that is none of the three raises `TypeError`.
    """

    NONE = "none"
    READ = "read"
    WRITE = "write"
    def __lt__(self, other: str, /) -> bool: ...
    def __le__(self, other: str, /) -> bool: ...
    def __gt__(self, other: str, /) -> bool: ...
    def __ge__(self, other: str, /) -> bool: ...

@dataclasses.dataclass(frozen=True, slots=True)
class Rule:
    """An access for a path and every path beneath it, by component (`/a` not `/ab`).

    `path` is absolute, `~[/...]` (the harness user's home) or `.[/...]` (the workdir),
    stored normalised (`~/a//b/` is `~/a/b`, `./` is `.`); `access` is coerced by
    `Access(value)`.

    Raises:
        ValueError: `path` is of none of these forms, has a `..` component or holds
            `*`, `?`, `[` or NUL; or `access` is not an `Access` value.
    """

    path: str
    access: Access

def allow(path: str) -> Rule:
    """`Rule(path, Access.WRITE)`."""

def read_only(path: str) -> Rule:
    """`Rule(path, Access.READ)`."""

def deny(path: str) -> Rule:
    """`Rule(path, Access.NONE)`."""

PRESETS: tuple[str, str, str]
"""`("read-only", "workspace-write", "danger-full-access")`."""

@dataclasses.dataclass(frozen=True, slots=True)
class Permission:
    """What a session may read, write and reach.

    `preset` expands to `read_only("/")`; `read_only("/"), allow(".")`; or
    `allow("/")`. `network` governs all network access, the harness's own web tools
    included, independently of the rules. On top of the rules, hmz always grants the
    harness its own state, sign-in and temporary files, but never write access to its own
    program: the program it runs, every link on the way to it, the tree that program was
    installed in and what its driver names of its runtime stay read-only wherever those
    grants would cover them, unless a rule grants them (not where `sandbox.native` lets
    Codex's own sandbox hold the permission instead). A writable `.` also grants
    writes to `/tmp`, `/var/tmp` and `$TMPDIR` subject to the exclusions below.
    The deeper path decides, and for one path the more permissive. On each
    machine a fence excludes Humanize's credential stores, daemon secrets, web
    admission page, client registry, macOS desktop stores, run records and cache.
    The selected sign-in and session's own paths remain available, including a
    directory needed for token replacement or locking. These exclusions do not
    apply when `sandbox.native` replaces the fence with the harness's sandbox.

    Landlock requires ABI 3 or later to protect file contents against truncation.
    Even on read-only or denied paths, a session can read metadata and change
    mode, owner, times and extended attributes where the harness user can.
    Bubblewrap requires a private PID namespace and a fresh `/proc` mount.

    A network cut or path restriction also fences Full access. Linux `auto`
    prefers bubblewrap when a write (including `.`, `~`, `/` or a temporary
    directory) would be withdrawn, Landlock would close to new entries a write no
    rule requests that holds more than what it keeps read-only, such as the
    harness's state around its program, Landlock cannot list a required directory,
    or Landlock cannot give the session pseudo-terminals of its own. If bubblewrap
    cannot hold the fence or Landlock is pinned, hmz names lost writes and their
    stores once per session and suggests a narrower rule, a different workdir or
    bubblewrap, names once per session each directory so closed, with what it
    keeps, warning that a harness saving its sessions there may not resume them,
    and says once per session where Landlock itself withholds the session's
    pseudo-terminals, suggesting bubblewrap or unprivileged user namespaces; a
    session left without them by an enclosing Landlock fence gets no such notice.
    An unlistable directory then causes refusal with its path, and so does a
    temporary directory the fence grants that holds a protected store, such as a
    machine directory of the user: the session is refused, naming the store and
    what to change, rather than running with that directory read-only. Where the
    build Humanize installed on a machine it works on remotely holds the fence,
    the directory is named read-only instead.

    Bubblewrap and Seatbelt keep a containing write grant. Landlock withdraws
    each write grant containing a protected path. The agent's own `TMPDIR` and
    independent grants below the withdrawn write stay writable.
    Landlock grants existing siblings along each path to an exclusion. The program
    can traverse those ancestors but cannot add entries there. Where an exclusion
    keeps a path out of reach, it also cannot list them or reach entries added
    there after launch, including later automounts; where every exclusion beneath
    an ancestor only keeps a path read-only, it can list that ancestor and read
    what is added to it. With the default stores these can include `/`, `~`,
    `~/.config`, `~/.cache`, `~/.local`, `~/.local/share`, `~/.local/state`, the
    parent of the machine directory and a harness's state that holds its program.
    A session never runs wider than its permission. If the fence cannot be
    enforced, hmz raises `HarnessSandboxed`.

    Raises:
        ValueError: `preset` is not in `PRESETS`.
        TypeError: `network` is not a `bool`, or an item of `granular` is not a `Rule`.
    """

    preset: str = "workspace-write"
    network: bool = True
    granular: tuple[Rule, ...] = ()
    @property
    def rules(self) -> tuple[Rule, ...]:
        """The expansion of `preset`, then `granular`."""

    def access(self, path: str) -> Access:
        """The access the last matching rule gives `path`, `NONE` where none matches.

        `path` is read as a rule's is, and `~` and `.` are not resolved, except that `/`
        matches every path.

        Raises:
            ValueError: As `Rule` would for `path`.
        """

    def covers(self, other: Permission) -> bool:
        """Whether this gives every path at least `other`'s access, and network too.

        Decided once both are resolved, wherever the home, the workdir and `$TMPDIR`
        lie.
        """

# Sessions

class Session(Protocol):
    """One conversation of an agent; each turn works in one environment.

    A session closes exactly once, at the end of the flow call that opened it (and
    every call that call started) or when unreferenced, whichever is first, firing
    `SESSION_END`. It offers no method to close it.
    """

    @property
    def agent(self) -> Agent: ...
    @property
    def usage(self) -> Usage:
        """What the session's turns have spent so far."""

# Hooks

class HookKind(StrEnum):
    """The moments a hook is called at; `HOOK_TYPES` gives each its classes."""

    SESSION_START = "session_start"
    USER_PROMPT_SUBMIT = "user_prompt_submit"
    PRE_TOOL_USE = "pre_tool_use"
    PERMISSION_REQUEST = "permission_request"
    NOTIFICATION = "notification"
    STOP = "stop"
    SESSION_END = "session_end"
    SUBAGENT_START = "subagent_start"
    SUBAGENT_STOP = "subagent_stop"
    ASK_USER = "ask_user"
    OUTWORLDER_RUN = "outworlder_run"

class HookFn[P: HookParams, R](Protocol):
    """A hook: called at one moment of every session of its agent, and of agents derived from it.

    It covers sessions opened later too, but not a caller's or callee's sessions. It
    runs on the flow's event loop; an exception it raises fails the turn and `run`
    raises it. Hung mid-turn, it applies to the turn's later moments, or from the next
    turn where it changes how the harness starts. A moment from inside the harness not
    answered within 900 seconds is answered as if no hook were hung, except `ASK_USER`.
    If the harness stops waiting sooner, its own policy for an unanswered hook applies.
    """

    async def __call__(self, params: P, /) -> R: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class HookParams:
    """`ctx`: the context of the call the agent was handed to; `session`: the session."""

    ctx: FlowContext
    session: Session

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class HookResult:
    """A result built with no arguments changes nothing."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionStartHookParams(HookParams): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionStartHookResult(HookResult):
    """A non-empty `context` is prepended to the first prompt, after a blank line."""

    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class UserPromptSubmitHookParams(HookParams):
    prompt: str

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class UserPromptSubmitHookResult(HookResult):
    """`block=True` fails the turn with `SessionError`; `context` is appended to the prompt."""

    block: bool = False
    reason: str = ""
    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PreToolUseHookParams(HookParams):
    """`tool` as the harness names it; `input` its arguments, or empty."""

    tool: str
    input: Mapping[str, Any] = ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PreToolUseHookResult(HookResult):
    """`block=True` refuses the tool and tells the agent `reason`.

    Only on a harness serving `BlockingPreToolUseHookAgentMixin`; elsewhere the hook is
    fired for a tool already reached for, and refuses nothing.
    """

    block: bool = False
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PermissionRequestHookParams(HookParams):
    """`tool` as the harness names it; `input` its arguments, or empty."""

    tool: str
    input: Mapping[str, Any] = ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PermissionRequestHookResult(HookResult):
    """Decides the request: `allow=False` refuses the tool and tells the agent `reason`."""

    allow: bool = True
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class NotificationHookParams(HookParams):
    message: str

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class NotificationHookResult(HookResult): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class StopHookParams(HookParams):
    """`said`: the agent's last text; `again`: how often `STOP` already kept this turn going."""

    said: str
    again: int = 0

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class StopHookResult(HookResult):
    """`block=True` with a non-empty `reason` sends `reason` as the turn's next prompt."""

    block: bool = False
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionEndHookParams(HookParams): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionEndHookResult(HookResult): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStartHookParams(HookParams):
    subagent: str
    task: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStartHookResult(HookResult):
    """Fired on every harness serving the mixin; `context` reaches no harness."""

    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStopHookParams(HookParams):
    subagent: str
    said: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStopHookResult(HookResult):
    """Fired on every harness serving the mixin; no field reaches any harness."""

    block: bool = False
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class AskUserHookParams(HookParams):
    question: str
    options: tuple[str, ...] = ()

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class AskUserHookResult(HookResult):
    """`answer` is told to the agent, even one not among `options`; `None` leaves it unanswered."""

    answer: str | None = None

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class OutworlderRunHookParams(HookParams):
    """What a person would be asked: `run`'s arguments, and the session's face or `None`."""

    prompt: str
    output_schema: type[pydantic.BaseModel] | None = None
    context: tuple[Block, ...] = ()
    face: Face | None = None

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class OutworlderRunHookResult(HookResult):
    """`output` is what the outworlder's `run` returns."""

    output: str | pydantic.BaseModel

HOOK_TYPES: Mapping[HookKind, tuple[type[HookParams], type[HookResult]]]
"""Read-only: each `HookKind` to its `<Moment>HookParams` and `<Moment>HookResult`."""

# The outworlder

class Outworlder(Agent, Protocol):
    """A person taking turns as an agent of the flow.

    In the top call hmz fills every `Outworlder` role with the epic's outworlder: the
    person who started it, through their interface. A caller may pass a callee its own
    outworlder, one from `Outworlder.new()`, or nothing (the epic's); it may also pass
    one for a role typed bare `Agent`, but for a role with a mixin or harness that
    raises `CapabilityMissing`. An outworlder has no `fork`; `derive` with `skills`
    raises `CapabilityNotGranted`.
    """

    @classmethod
    def new(cls) -> Self:
        """A new outworlder answered by its `on_outworlder_run` hook, away until one is hung."""

    @property
    def away(self) -> bool:
        """Whether nobody answers: set by the daemon's `epic.afk`, or started so."""

    async def spawn(self, *, face: Face | None = None) -> Session:
        """A new session, with `face` mounted for its whole life.

        Raises:
            TypeError: `face` lacks `html`, `title` or `hash`.
        """

    async def run(  # type: ignore[override]
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        output_schema: type[pydantic.BaseModel] | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Block] = (),
    ) -> str | pydantic.BaseModel:
        """Ask `prompt`, with `context` beneath it, as one question, and return the answer.

        The answer is text, or, with `output_schema`, the instance validated from one
        JSON value of its whole schema. An answer that does not validate is refused to
        whoever gave it with `{"path": loc, "message": msg}` per error, and the ask stays
        open. Everyone answering is given the same prompt, context and schema. `env` is
        accepted and ignored. Away, it returns `""` for text, or the schema built from
        its defaults.

        Raises:
            OutworlderAway: Away, and `output_schema` has a field without a default.
            TypeError: `effort` is neither `None` nor a `str`.
            UnsupportedOperation: `effort` is a named rung (other than `None`, `""`, or
                `"auto"`).
            ValueError: An `Image` over 4 MiB, or `context` over 16 MiB as JSON.
        """

    async def show(self, context: Sequence[Block], *, session: Session) -> None:
        """Put `context` before whoever answers `session`, asking and awaiting nothing.

        Kept in the epic's history. Does nothing while away or on `Outworlder.new()`.
        Raises `ValueError` past the limits of `run`.
        """

    def on_outworlder_run(
        self, fn: HookFn[OutworlderRunHookParams, OutworlderRunHookResult] | None
    ) -> None:
        """Answer every `run` by `fn`.

        Raises:
            CapabilityNotGranted: The outworlder was not made with `Outworlder.new()`.
        """

# Context blocks

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Markdown:
    """CommonMark `text`.

    For every block, `as_json()` returns `{"kind": ..., <fields>}`, adding `title` where
    it is not `""`; interfaces receive blocks only so, and one that cannot draw a block
    still shows its title.
    """

    text: str
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "markdown", "text"}`."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Code:
    """`text` in `language`, `""` for unknown."""

    text: str
    language: str = ""
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "code", "text", "language"}`."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Diff:
    """`patch`: a unified diff, which may span files."""

    patch: str
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "diff", "patch"}`."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Table:
    """`columns`, and `rows` of cells."""

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "table", "columns", "rows"}`."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Image:
    """`data`: the bytes of an image of media type `mime`, at most 4 MiB; `alt`: its words."""

    data: bytes
    mime: str
    alt: str = ""
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "image", "mime", "data", "alt"}`, `data` as base64."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Json:
    """`value`: any JSON value."""

    value: Any
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "json", "value"}`."""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Chart:
    """`spec`: a Vega-Lite 5 specification."""

    spec: Mapping[str, Any]
    title: str = ""
    def as_json(self) -> dict[str, Any]:
        """`{"kind": "chart", "spec"}`."""

type Block = Markdown | Code | Diff | Table | Image | Json | Chart

# Faces

class _MakesFace(Protocol):
    def __call__(self, text: str, /, *, title: str = "") -> Face: ...

class _Html:
    @overload
    def __get__(self, instance: None, owner: type[Face], /) -> _MakesFace: ...
    @overload
    def __get__(self, instance: Face, owner: type[Face], /) -> str: ...

class Face:
    """One self-contained HTML document drawing an outworlder's asks for a person.

    It changes only how an ask is drawn: what it submits is validated as any answer,
    and it reaches nothing but the bridge `window.hmz` its interface gives it. Every
    interface, hook and SDK outworlder can answer without it, from the schema alone.
    A face is frozen (setting or deleting an attribute raises
    `dataclasses.FrozenInstanceError`), and faces are equal, and hash equal, where
    `hash` and `title` are. `Face.html(text)` on the class makes a face; `.html` on a
    face is its HTML.
    """

    __slots__ = ("_hash", "_text", "_title")
    html: _Html
    def __init__(self, html: str, title: str = "") -> None: ...
    @property
    def title(self) -> str: ...
    @property
    def hash(self) -> str:
        """The lowercase hex SHA-256 of the HTML encoded as UTF-8."""

    @classmethod
    def file(cls, path: str | os.PathLike[str], *, title: str = "") -> Face:
        """A face of the UTF-8 file at `path`, relative to the calling module's directory."""

    @classmethod
    async def design(
        cls,
        agent: Agent,
        *,
        session: Session,
        about: str,
        output_schema: type[pydantic.BaseModel] | None = None,
        env: Env | None = None,
    ) -> Face:
        """Have `agent` write a face in one turn of `session`, in `env`.

        Prompted with `FACE_GUIDE`, `about` and `output_schema`'s JSON Schema; the face
        is the answer's first `html` fenced block, else the whole answer, titled by its
        `<title>` (`""` for none).

        Raises:
            ValueError: What it would make a face of does not start with `<` and a
                letter or `!`.
        """

FACE_GUIDE: str
"""Tells an agent writing a face: one self-contained HTML file reaching no network, the
bridge `window.hmz`, and the theme's CSS variables."""

# Environments

class EnvCollection(Mapping[str, Env]):
    """The environment roles of a flow, as `AgentCollection` is for agent roles.

    `LocalEnv` roles are filled by hmz with the flow's own environment (`flow_env`), which
    is the epic's workspace environment where none was given.
    """

    def __init__(
        self, roles: Mapping[str, Env] | None = None, /, **named: Env
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

class Machine(Protocol):
    """An env machine, opaque: equal and hash-equal by canonical `(machine_id, uid)` identity.

    Distinct routes to the same host or container under the same `uid` compare equal
    and yield equal hashes. An environment derived from another has its machine; each
    container is a machine of its own; a `LocalEnv`'s is the machine of the `flow_env`.
    """

    def __eq__(self, other: object, /) -> bool: ...
    def __hash__(self) -> int: ...

class Env(Protocol):
    """A workdir on a machine.

    Used as `with env:`, it is the default environment of the flow call it was handed
    to (see `current_env`) until the block is left; blocks nest, follow
    `contextvars` across tasks, and restore the previous default when left.
    """

    default_env: ClassVar[str | None] = None
    @property
    def available(self) -> bool:
        """Whether the machine was reachable and the workdir existed when last checked."""

    @property
    def machine(self) -> Machine: ...
    @property
    def workdir(self) -> pathlib.PurePosixPath:
        """Where commands run and relative paths resolve.

        Absolute, or `~/...` under the home of an ssh login.
        """

    async def release(self) -> None:
        """Let go of an environment the flow acquired or derived; again, it does nothing.

        An acquired one as `EnvPool.acquire` says; a temporary copy or scratch directory
        is destroyed; a subdirectory or worktree is kept.

        Raises:
            CapabilityNotGranted: The environment was handed to the flow.
        """

    def __enter__(self) -> Self: ...
    def __exit__(self, *exc: object) -> None: ...

class Acquiring[E: Env](Protocol):
    """A lazy acquire: an awaitable coroutine and an async context manager.

    Nothing is acquired until it is awaited, sent to, thrown into or entered; closing
    it first acquires nothing. Awaiting yields the environment; entering yields it and
    leaving releases it, however the block is left.
    """

    def __await__(self) -> Generator[Any, Any, E]: ...
    def send(self, value: Any, /) -> Any: ...
    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any: ...
    def close(self) -> None: ...
    async def __aenter__(self) -> E: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

class Deriving[E](Protocol):
    """A lazy derivation, as `Acquiring` is; its exceptions are raised when first driven."""

    def __await__(self) -> Generator[Any, Any, E]: ...
    def send(self, value: Any, /) -> Any: ...
    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any: ...
    def close(self) -> None: ...
    async def __aenter__(self) -> E: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

class EnvPool[E: Env](Protocol):
    """Environments of type `E`, brought up on demand where the pool role was filled.

    A pool role type is `EnvPool[E]` or derives from it and from pool mixins. Every
    pool a callee is handed shares what is held, and the `total_` caps, with the top
    call's pool. A flow must not keep an acquired environment in its state.
    """

    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Acquiring[E]:
        """Request an environment, each amount left out being `E`'s.

        The request waits, counting against duration budgets, until every `total_` cap
        holds with it. The environment has at least the amounts, `E`'s image, exactly
        `E`'s mixins, and an empty workdir of its own; releasing it removes the workdir
        and frees the request, and it is released when the acquiring call ends.

        Raises:
            ValueError: An amount below `E`'s or above a `max_` or `total_` cap.
            TypeError: An amount is not an `int`, or is a `bool`.
            CapabilityMissing: A mixin `E` declares cannot be served.
            ResourceUnmet: No runtime tried has the amounts.
            EnvError: Every runtime tried failed to bring one up.
        """

class EnvPoolCollection(Mapping[str, EnvPool[Any]]):
    """The pool roles of a flow, as `AgentCollection` is for agent roles."""

    def __init__(
        self, roles: Mapping[str, EnvPool[Any]] | None = None, /, **named: EnvPool[Any]
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

def current_env() -> Env:
    """The default environment: that of the innermost open `with env:` block of this call.

    Otherwise the `flow_env` the call was given, or the environment it inherits: the
    epic's workspace environment for the top call, and the caller's default at the moment
    of the call for a callee. It is granted no environment mixin.

    Raises:
        FlowRuntimeError: Outside every flow call.
    """

class _Drivers(type):
    def __iter__(cls) -> Iterator[EnvDriverKind]:
        """Hmz's own drivers, `LOCAL` to `SLURM` in the order below."""

    def __len__(cls) -> int: ...

class EnvDriverKind(str, metaclass=_Drivers):
    """An env driver's id: `[a-z][a-z0-9-]*`, whether or not a driver of it is installed.

    Made of the id of one of hmz's own, it is that one's constant below (`is` holds).

    Raises:
        ValueError: Made of anything that is no such id.
    """

    LOCAL: ClassVar[EnvDriverKind]
    SSH: ClassVar[EnvDriverKind]
    DOCKER: ClassVar[EnvDriverKind]
    SWARM: ClassVar[EnvDriverKind]
    APPLE_CONTAINER: ClassVar[EnvDriverKind]
    SLURM: ClassVar[EnvDriverKind]

    def __new__(cls, value: object) -> EnvDriverKind: ...  # noqa: PYI034
    @property
    def value(self) -> str:
        """The id, as a `str`."""

class SequenceNotStr[T](Protocol):
    """Satisfied by lists and tuples of `T`, never by `str`."""

    @overload
    def __getitem__(self, index: SupportsIndex, /) -> T: ...
    @overload
    def __getitem__(self, index: slice, /) -> Sequence[T]: ...
    def __contains__(self, value: object, /) -> bool: ...
    def __len__(self) -> int: ...
    def __iter__(self) -> Iterator[T]: ...
    def index(self, value: Any, start: int = 0, stop: int = ..., /) -> int: ...
    def count(self, value: Any, /) -> int: ...
    def __reversed__(self) -> Iterator[T]: ...

# Environment mixins
#
# Every method below raises `CapabilityNotGranted` on an environment whose grant lacks
# its mixin. A derived environment is on the same machine, fills the same role and
# carries the same grant as its parent.

class SubdirEnvMixin(Protocol):
    def derive_subdir(self, *, subdir: pathlib.PurePosixPath | str) -> Deriving[Self]:
        """An environment at `subdir` under this workdir, made where missing.

        It is made, with the directories missing above it, inside this environment's
        workspace, which is the new environment's workspace too: a link on the way is
        followed as `FilesEnvMixin` says, and a link at `subdir` itself only to a directory
        that is there.

        Raises:
            ValueError: `subdir` is absolute or climbs out of the workdir.
            EnvPermissionDenied: A link on the way leads out of the workspace.
            EnvError: The directory cannot be made.
        """

class ExecResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str

class ShellEnvMixin(Protocol):
    """Runs programs, with variables of the environment's own over the machine's.

    Variables set or unset by `setenv` are the environment's alone, overlaid on the
    machine's for every later `exec` and `shell` through any flow call it is handed to.
    A derived environment starts with a copy, and neither sees the other's later
    changes. They are not kept across a resumption, and an agent's turn does not get
    them.
    """

    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult:
        """Run one program with `argv` and no shell, in the workdir; output decoded as UTF-8.

        `timeout` is in seconds, `0` for none.

        Raises:
            TypeError: Not exactly one command was given.
            EnvCommandFailed: With `check`, a non-zero exit status.
            EnvCommandTimeout: The program ran past `timeout` and was killed.
            EnvError: The program cannot be started.
        """

    async def getenv(self, name: str) -> str | None:
        """The value `exec` would give `name`, or `None` where it would be unset.

        Raises:
            ValueError: `name` is empty or holds `=` or NUL.
            EnvError: The machine cannot be asked.
        """

    async def environ(self) -> dict[str, str]:
        """Every variable `exec` would give a program: the machine's, overlaid by its own.

        Raises:
            EnvError: The machine cannot be asked.
        """

    async def setenv(self, name: str, value: str | None) -> None:
        """Give `name` `value` in every later `exec`, or unset it there where `None`.

        Raises:
            ValueError: `name` is empty or holds `=` or NUL, or `value` holds NUL.
        """

class BashEnvMixin(ShellEnvMixin, Protocol):
    """Further grants `exec` of a `str`, run as `bash -c`; `shell` is the same."""

    @overload
    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult: ...
    @overload
    async def exec(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult: ...
    async def shell(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult: ...

class FilesEnvMixin(Protocol):
    """`path` is relative to the workdir, absolute, or `~/...` under the home directory there.

    A relative path stays inside the environment's workspace: its workdir, or the workspace
    of the environment `derive_subdir` made it from. Its `.` and `..` are taken as written,
    a link on the way is followed only while it stays inside -- one with an absolute target
    only where that names the workspace as its path is written -- and a path that would
    lead out raises `EnvPermissionDenied`, nothing read or written outside. The workspace is
    the directory at its path at each call; on a runtime, the one there at the first such
    call, held open until the environment it is the workspace of -- never one
    `derive_subdir` made, which shares it -- is released or destroyed and the calls in
    flight through it have ended, or until that environment is closed or the connection
    made again; the next such call finds it again. An absolute or `~/...` path is the
    flow's own choice, followed wherever it leads.
    """

    async def read(self, path: str) -> bytes:
        """The bytes of the file at `path`.

        Raises:
            EnvFileNotFound: The file is missing.
            EnvPermissionDenied: It cannot be read, or it leads out of the workspace.
        """

    async def write(self, path: str, data: bytes) -> None:
        """Replace the file at `path` whole with `data`, making the directories above it.

        Raises:
            EnvPermissionDenied: It cannot be written, or it leads out of the workspace.
        """

class RewindableEnvMixin(Protocol):
    """An interface only: granted through `GitEnvMixin`, and refused without it.

    Ignored files and every `.hmz/`, in whichever directory, are neither recorded,
    written nor removed, tracked or not. Every method raises `RewindError` outside a
    git worktree, for a ref or name git refuses, and where git fails.
    """

    async def snapshot(self, name: str | None = None) -> str:
        """Record the whole worktree and return the ref it is kept under.

        That is `refs/hmz/snapshots/<first epic of the line>/<name>`, the line being this
        epic with those it was resumed from: no epic of another line replaces it.
        Records the commit checked out, the index and every other non-ignored file,
        untracked included, changing none of them. A kept `name` is replaced; `None`
        picks `<UTC timestamp>-<4 hex digits>`, ordered as taken. hmz never removes a
        snapshot otherwise.
        """

    async def rewind(self, ref: str) -> None:
        """Restore the worktree to a snapshot or any commit git resolves `ref` to.

        A snapshot restores its commit, index and files (untracked as untracked);
        another commit is checked out with a matching index. The branch checked out
        moves to it, other non-ignored files not in it are removed, and a merge, cherry-pick
        or revert in progress is abandoned. A rewind git refuses part way leaves
        `HEAD` where it was. A `ref` empty or starting with `-` is refused. So is any
        while a session of another epic or chat has a turn open in the worktree: it names
        that one, and nothing is changed.
        """

    async def snapshots(self) -> list[str]:
        """The snapshot refs of the repository, oldest first, by name within a second.

        Every worktree of one repository shares them. They are all refs below
        `refs/hmz/snapshots/`, those of other epics too, and `rewind` takes each.
        """

class GitEnvMixin(RewindableEnvMixin, Protocol):
    """Grants the methods of `RewindableEnvMixin`; needs `git` on the env machine."""

class GitWorktreeEnvMixin(GitEnvMixin, SubdirEnvMixin, Protocol):
    def derive_worktree(
        self,
        *,
        ref: str | None = None,
        dir: pathlib.PurePosixPath | str | None = None,  # noqa: A002
    ) -> Deriving[Self]:
        """A new git worktree of the workdir's repository, never removed by hmz.

        `ref` is checked out detached, or the workdir's checkout where `None`; `dir` is
        relative to the workdir or absolute, or fresh where `None`.

        Raises:
            WorktreeError: No repository, an unknown `ref`, or `dir` taken.
        """

class TemporaryClonedDirEnvMixin(SubdirEnvMixin, Protocol):
    def derive_temp_clone(self, id: str) -> Deriving[Self]:  # noqa: A002
        """An environment at a copy of the workdir; one `id` is one copy, made once.

        Removed when the making call and its callees end, unless the epic is of a
        resumable flow, whose resumption gets the same copy back. Needs only `sh` and
        `cp`, and `git` to copy a linked git worktree.

        Raises:
            TempCloneBusy: Another environment holds the copy under `id`.
            EnvError: The copy fails.
        """

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002
        """Remove the copy and free `id`; nothing to remove is not an error."""

class ScratchDirEnvMixin(SubdirEnvMixin, Protocol):
    @overload
    def derive_scratch(self, id: str, *, as_: None = None) -> Deriving[Self]:
        """An environment at an empty directory beside the workdir; one `id`, one directory.

        Kept and removed as a temporary copy is. With `as_`, an `Env` subclass, it is
        granted exactly the mixins `as_` declares.

        Raises:
            ScratchError: The directory cannot be made.
            CapabilityMissing: `as_` declares a mixin this environment lacks, or a git
                or rewind mixin.
        """

    @overload
    def derive_scratch[T: Env](self, id: str, *, as_: type[T]) -> Deriving[T]: ...
    async def destroy_scratch(self, id: str) -> None:  # noqa: A002
        """Remove the directory and free `id`; nothing to remove is not an error.

        Raises:
            ScratchError: The directory cannot be removed.
        """

class CPUEnvMixin(Protocol):
    """`cpu_count`: the fewest logical CPUs the env machine must have.

    Resource attributes, here and below, may be set under their `_` names, are read
    only where their mixin is declared, and an environment that does not meet them is
    refused with `ResourceUnmet` before any agent starts.

    On an environment a flow is handed, `cpu_count`, `memory`, `gpu_count` and `gpu_memory`
    are what its machine has, whether its role declares them or not: 1 CPU, and 0 of the
    others, where that is not known.
    """

    cpu_count: ClassVar[int] = 1
    _cpu_count: ClassVar[int] = 1

class MemoryEnvMixin(Protocol):
    """`memory`: the fewest bytes of memory."""

    memory: ClassVar[int] = 0
    _memory: ClassVar[int] = 0

class GPUEnvMixin(Protocol):
    """`gpu_count`: the fewest GPUs; `gpu_memory`: the fewest bytes per GPU."""

    gpu_count: ClassVar[int] = 1
    _gpu_count: ClassVar[int] = 1
    gpu_memory: ClassVar[int] = 0
    _gpu_memory: ClassVar[int] = 0

class ImageEnvMixin(Protocol):
    """`image`: what a container is started from, as `docker run` takes it.

    `""` means the provider's own image, or `python:3.12-slim` where it names none.
    """

    image: ClassVar[str] = ""
    _image: ClassVar[str] = ""

# Pool mixins

class CPUEnvPoolMixin(Protocol):
    """Caps: `max_` on one request's amount, `total_` on the sum held; `None` for none."""

    max_cpu_count: ClassVar[int | None] = None
    total_cpu_count: ClassVar[int | None] = None

class MemoryEnvPoolMixin(Protocol):
    max_memory: ClassVar[int | None] = None
    total_memory: ClassVar[int | None] = None

class GPUEnvPoolMixin(Protocol):
    max_gpu_count: ClassVar[int | None] = None
    total_gpu_count: ClassVar[int | None] = None
    max_gpu_memory: ClassVar[int | None] = None

# Common sets of environment and pool mixins

class WorkspaceEnvMixin(ShellEnvMixin, FilesEnvMixin, Protocol): ...
class RepoEnvMixin(WorkspaceEnvMixin, GitEnvMixin, Protocol): ...
class ComputeEnvMixin(CPUEnvMixin, MemoryEnvMixin, Protocol): ...
class AcceleratedEnvMixin(ComputeEnvMixin, GPUEnvMixin, Protocol): ...
class ComputeEnvPoolMixin(CPUEnvPoolMixin, MemoryEnvPoolMixin, Protocol): ...
class AcceleratedEnvPoolMixin(ComputeEnvPoolMixin, GPUEnvPoolMixin, Protocol): ...

# Driver environment and pool types
#
# A role type whose class, or a base of it, sets `driver` to an env driver's id is bound
# to that driver: hmz refuses another driver's environment before the epic starts, never
# falls back to another driver, and raises `CapabilityMissing` where a caller passes one.
# Reading the flow raises `FlowDefinitionError` where two classes of a role type set two
# drivers, where the id is of no driver installed, where an environment type declares a
# machine mixin (CPUEnvMixin, MemoryEnvMixin, GPUEnvMixin, ImageEnvMixin as cpu, memory,
# gpu, image) the driver's `env-mixins` lacks, and where a pool type is bound to a driver
# whose `pool` is `none`, or `compute` and the pool type derives from GPUEnvPoolMixin.

class DriverEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    Protocol,
):
    """Bound to the driver `driver` names, and so is every subclass; "" binds none."""

    driver: ClassVar[str] = ""

class DriverEnvPool[E: DriverEnv](EnvPool[E], Protocol):
    """Bound to the driver `driver` names, as `DriverEnv` is; "" leaves it to `E`'s."""

    driver: ClassVar[str] = ""

class LocalEnv(DriverEnv, Protocol):
    """The flow's own execution environment.

    Filled by hmz with the flow's execution environment (`flow_env`), which may be
    bound locally or to a remote machine, and may declare hard requirement mixins
    and soft default preferences.
    """

    driver: ClassVar[str] = ""

class SshEnv(DriverEnv, Protocol):
    driver: ClassVar[str] = "ssh"

class DockerEnv(DriverEnv, ImageEnvMixin, Protocol):
    driver: ClassVar[str] = "docker"

class SwarmEnv(DriverEnv, ImageEnvMixin, Protocol):
    driver: ClassVar[str] = "swarm"

class AppleContainerEnv(DriverEnv, ImageEnvMixin, Protocol):
    driver: ClassVar[str] = "apple-container"

class SlurmEnv(DriverEnv, Protocol):
    driver: ClassVar[str] = "slurm"

class SshEnvPool[E: SshEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    driver: ClassVar[str] = "ssh"

class DockerEnvPool[E: DockerEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    driver: ClassVar[str] = "docker"

class SwarmEnvPool[E: SwarmEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    driver: ClassVar[str] = "swarm"

class AppleContainerEnvPool[E: AppleContainerEnv](
    DriverEnvPool[E], ComputeEnvPoolMixin, Protocol
):
    driver: ClassVar[str] = "apple-container"

class SlurmEnvPool[E: SlurmEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    driver: ClassVar[str] = "slurm"

# Budgets and usage

class Graceful(pydantic.BaseModel):
    """Per limit, whether reaching it lets a turn under way finish."""

    model_config: ClassVar[pydantic.ConfigDict]
    duration: bool = True
    cost: bool = True
    output_tokens: bool = True

class Budget(pydantic.BaseModel):
    """Limits on a flow call or turn.

    `duration` is wall-clock time, `cost` US dollars, and `output_tokens` the tokens
    agents write. A turn spends whatever each of its attempts did -- a try that failed,
    and every try at a fallback included -- and each model's tokens cost that model's price.

    A graceful limit reached lets the turn under way finish and the next turn raise; a
    limit that is not graceful stops the harness and the turn raises. A spent budget
    stays spent, even when the CLI later says some of what it spent was a cheaper model's.
    Cost and tokens count against a call and every call above it;
    `duration` is a deadline, the earliest over the chain of calls, past which the call
    is cancelled and raises `DurationExceeded`. Every limit around a turn holds by its own
    grace: one that is not graceful stops the harness as it is reached, however much less a
    graceful one had left. `cost=math.inf` is unlimited and
    survives JSON as `"Infinity"`. A cost limit holds what can be priced: what cannot is
    counted as no money and leaves `Usage.cost_complete` false, never a cost of 0. Under
    strict cost caps, a finite `cost` over a turn that spends what cannot be counted as
    they take it -- exactly, or under `strict_cost_caps = "accounted"` exactly or as
    accounted (`Usage.cost_accounted`) -- raises `CostUnknown`, whatever its grace.

    Frozen; refuses undeclared keys; a `Graceful` whose fields agree reads as that
    `bool`.

    Raises:
        pydantic.ValidationError: No limit is set, or one is negative.
    """

    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta | None = None
    cost: float | None = None
    output_tokens: int | None = None
    graceful: bool | Graceful = True
    @property
    def graces(self) -> Graceful:
        """Whether each limit is graceful."""

class Usage(pydantic.BaseModel):
    """Spending: summed turn durations (concurrent turns each count), US dollars and tokens written.

    A harness's turns are priced at hmz's price list as the epic read it when it
    started, which a refresh of the list while the epic goes changes nothing in; a
    request served at a dearer service tier, such as fast mode, at the multiple of
    those prices its provider publishes for that model.
    `cost_complete` says whether `cost` is all the turns cost. It is false where some of
    what they spent could not be priced -- a model the list has no price for, or none
    named; a kind of token the list gives that model no price of its own for; tokens
    whose long-context tier the harness leaves unknown; tokens served at a service tier
    hmz has no price for at that model; a web search -- where the harness does not
    report every token at the model that served it, where the harness cannot say
    exactly what a turn spent -- a try of it left, its harness gone or cut off, with
    some of what it had reported settled by no answer or totals, among others -- and
    where a turn was given up on while its harness could still be
    spending. A try that failed having said its totals spent what they say.
    What was spent is otherwise not known, and `cost` is only what could be counted of
    it. Once false it stays false for whatever this counts. A `Usage` given no
    `cost_complete` is complete, unless it is given a `cost_accounted` that is false.
    `cost_accounted` says whether `cost` is all the turns cost where what is accounted
    counts as well as what is exact: true wherever `cost_complete` is, and also where
    some of what they spent was counted from the backend's own per-response records under
    controls hmz verified -- each response priced at the model its record names, what the
    records cannot see being a residual hmz states, never a bound. Otherwise false, and
    false from then on, as `cost_complete` is. A `Usage` given no `cost_accounted` is as
    its `cost_complete` says; one given `cost_complete` true and `cost_accounted` false is
    refused (`pydantic.ValidationError`).
    `api_equivalent` is what of `cost` was spent under a subscription sign-in hmz verified
    for the session, on a plan that includes its use -- a ChatGPT plan, or a claude.ai plan
    that includes Claude Code's use --
    priced at list rates as though it were billed: a convention for budgeting, not what the
    subscription charges, which can bill use past its allowance, or nothing more. A cost
    limit holds it as any other spending. Never below 0 nor above `cost`, and a value given
    outside that is held to it; the rest of `cost` is a list-price estimate of billed spend.
    0 where nothing was spent under a subscription hmz told apart.

    Frozen; refuses undeclared keys.
    """

    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta = ...
    cost: float = 0.0
    output_tokens: int = 0
    cost_complete: bool = True
    cost_accounted: bool = True
    api_equivalent: float = 0.0

def load(ref: str) -> Flow:
    """The flow `ref` names, resolved relative to the calling module.

    One ref from one module resolves to the same flow throughout an epic, which loads
    flows as their files were when it started. A `git+` ref is fetched lazily, once per
    URL and rev per epic, and pinned to that commit. A ref, stripped of surrounding
    whitespace, is one of:

    - `:KEY` -- the entry point `KEY` of the calling flow; in a module no `hmz.toml`
      describes, the flow `KEY` defined beside the caller.
    - `[@verse/]id[:KEY]` -- a bare `id` is looked up in the calling flow's flowverse
      (`local`, `user`, or the one it was installed from), then in `user`, then in
      flows installed from `official`, then in flows installed from other flowverses.
      Among these other flowverses, those named by a ref come before those without a
      ref. Each group is sorted by flowverse name. Use `@verse/` for that flowverse
      alone. Only a project flow can find a sibling in `local` by bare name.
    - `.../`, `/...` or `~...` `[:KEY]` -- the flow directory at that path, or the
      archive (`.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`) there, unpacked.
    - `git+URL[@rev][#subdir][:KEY]` -- the flow directory `subdir` (the root where
      absent), or the archive `subdir` names, of the repository at `rev` (default branch
      where absent); URL scheme `https`, `ssh` or `file`.

    A flow is a directory holding an `hmz.toml` (`format = "0"` or `"1"`, `type = "flow"`, an
    `id` matching `[a-z][a-z0-9_-]*`, and one `[entries.KEY]` table per entry point, each
    with `function = "MODULE:ATTR"`, which an entry of format 1 may leave out and then cannot
    be loaded), or an archive holding one at its root or in its one
    top-level directory. Within `local`, `user` and an installed flowverse, every such
    directory or archive at any depth is a flow, nothing below one is searched, and names
    starting with `.` or `_` are skipped. `KEY` names an entry point; without `:KEY` the
    flow must declare exactly one, else `FlowNotFound` lists its keys. `MODULE` is a
    dotted path from the flow's directory, `__init__` being its own `__init__.py`; the
    directory is imported as a package so its modules import one another relatively, and
    is on `sys.path` during package import. Afterwards, plain names remain available
    for sibling `.py` files and packages with `__init__.py` present at load time whose
    names are Python identifiers. Both forms import the same module. `ATTR` must be a
    function decorated with `flow`; the `ref` of a flow so loaded is `id:KEY`.

    A `dependencies` list in `hmz.toml` names, as PEP 508 requirements, what the flow imports
    beyond the standard library and `hmz.flows`. A flow runs in its caller's worker, so a
    caller lists what the flows it loads list.

    Outside a flow worker, a ref other than `:KEY` is answered with a `Flow` that holds it,
    a path made absolute, and nothing is looked for: `hmz.sdk.Hmz.run` takes it, and has
    the daemon find the flow. Reading what it declares finds it on this machine, with the
    working directory as the project, and imports it here, once. That raises what is
    listed below but for `FlowRefError`, and `RuntimeError` for a `git+` ref and an
    archive, which only the daemon fetches and unpacks. Awaiting it raises as any flow
    does outside every epic.

    ```
    flow-ref   = own / path [":" entry] / id [":" entry]
    own        = ":" entry                       ; in `load` alone
    path       = "." / ".." / ("./" / "../" / "/" / "~/") text
                 ; text: *(any but NUL and control characters), spaces included
    id         = github / other
    github     = "github.com/" segment "/" segment *("/" segment) ["@" version]
    other      = host "/" segment *("/" segment) ["//" segment *("/" segment)] ["@" version]
    host       = name *("." name) "." top [":" port] / name *("." name) ":" port
                 ; small letters; not github.com, with a port or without
    top        = %x61-7A [*(lower-alnum / "-") lower-alnum]
                 ; begins with a letter: an address in digits is given with its port
    name       = lower-alnum [*(lower-alnum / "-") lower-alnum]
    port       = 1*5DIGIT
    segment    = 1*(ALPHA / DIGIT / "." / "_" / "-" / "~")
                 ; not ".", "..", ".git", nor beginning "-";
                 ; in `github` nor beginning "~", and its repository does not end in ".git"
    version    = a whole commit id, or a tag or branch name that git-check-ref-format(1) allows
                 ; and that holds no character of the Unicode category Cf:
                 ; invisible, or turning the direction of the text
    entry      = (ALPHA / DIGIT / "_") *(ALPHA / DIGIT / "_" / "." / "-")
    ```

    - The entry of a path is what follows its last `:`, where that holds no `/`: `./a:b/`
      names the directory `a:b`.
    - The version of an id goes from its first `@` to the next `:`; git allows no `:` in a
      name, so nothing is escaped.
    - On `github.com` the first two segments are the repository; elsewhere everything before
      `//` is. No other host is ever added.
    - `3.20/M` is no id, as its last label begins with a digit: a price in a chat after `$`
      stays text.
    - Two addresses of one repository, as after a renaming, are two flows: nothing follows a
      redirect to find the name.
    - `~` alone is no path; `/`, `./` and `~/` are. A path may hold characters of Cf: names in
      Persian and in Indian scripts do.
    - The repository is asked for at `https://<host>/<repository>`, through the user's own
      `insteadOf` where there is one.

    Raises:
        FlowRefError: `ref` is malformed, or `:KEY` with no calling flow.
        FlowNotFound: Nothing is found, or a repository cannot be fetched.
        FlowLoadConflict: Importing would replace a module a running epic uses.
        FlowDefinitionError: The flow is written wrong, its `hmz.toml` is missing or
            invalid, an entry point names no `flow`, its module raises, or it lists a
            dependency its caller does not.
    """

# Exceptions
#
# Every exception class is constructed with its message alone and pickles and copies as
# itself. hmz never wraps a flow's own exceptions.

class FlowException(Exception):
    """The base of every exception of `hmz.flows`; raised only as a subclass."""

    def __init__(self, message: str, /) -> None: ...

class FlowRuntimeError(FlowException):
    """What hmz refused or what ran out; itself where a flow runs outside every epic."""

class FlowNotFound(FlowRuntimeError): ...
class FlowRefError(FlowRuntimeError, ValueError): ...

class FlowDefinitionError(FlowRuntimeError):
    """A flow written wrong, a flow module that raises on import, or a skill not found."""

class FlowLoadConflict(FlowRuntimeError): ...

class RequirementError(FlowRuntimeError):
    """What a flow call is given does not meet its declaration; nothing of it ran."""

class MissingRole(RequirementError): ...

class CapabilityMissing(RequirementError):
    """A declared mixin is missing, or a role is given what it cannot take.

    Includes a mixin whose program (`git`, `bash`) the env machine lacks, a `LocalEnv`
    role given another machine, and an outworlder given for a role it cannot fill.
    """

class PermissionTooNarrow(RequirementError): ...
class ResourceUnmet(RequirementError): ...
class HarnessMismatch(RequirementError): ...

class CapabilityNotGranted(FlowRuntimeError):
    """An operation outside the handed object's grant, or a widening `derive`."""

class ParamsError(FlowRuntimeError, ValueError): ...
class FlowDepthExceeded(FlowRuntimeError, RecursionError): ...

class BudgetExceeded(FlowRuntimeError):
    """A budget is spent; raised only as the subclass for the limit.

    `own` is `True` where `run` raises because its own `budget` is spent and no budget
    above it is; where one above is spent too, `run` raises for that one.
    """

    own: bool

class DurationExceeded(BudgetExceeded, TimeoutError): ...
class CostExceeded(BudgetExceeded): ...
class OutputTokensExceeded(BudgetExceeded): ...

class CostUnknown(FlowRuntimeError):
    """What a turn spent cannot be counted, under strict cost caps and a finite cost limit.

    Strict cost caps are the machine's `strict_cost_caps` setting. Where they are on and a
    turn spends what cannot be counted as they take it -- a model or a kind of token the
    price list gives no price, a spend its harness reports against no model; or, unless
    they are `"accounted"`, a spend that is accounted rather than exact
    (`Usage.cost_accounted`) -- while any finite `cost` is over it, the turn is stopped at
    once and raises this, whatever the limit's grace; every
    later `run` under that limit raises it before it starts, since the limit can hold
    nothing any more. An epic whose own budget's `cost` is finite ends refused once this
    is raised in it, even where the flow catches it; under a tighter limit alone, the flow
    may go on with work no finite cost is over.
    """

class FlowCancelled(FlowRuntimeError):
    """An operation of a flow call after its caller, a call above it, or the epic ended."""

class StateNotSerializable(FlowRuntimeError, TypeError): ...
class OutworlderAway(FlowRuntimeError): ...

class HarnessError(FlowException):
    """A harness failed a turn; raised only as exactly one subclass.

    The message carries what the harness said and, where classified, what to do.
    """

class HarnessNotInstalled(HarnessError):
    """The harness or its SDK is not installed where it runs (including exit status 127)."""

class HarnessContended(HarnessError):
    """Another turn won a race for the harness's local store."""

class HarnessThrottled(HarnessError):
    """The provider refused for its rate limit or a spent quota."""

class HarnessRefused(HarnessError):
    """The provider refused the credential: expired, revoked or not signed in."""

class ModelUnavailable(HarnessError):
    """The model is not served to the account, retired, or does not exist."""

class HarnessMissing(HarnessError):
    """The harness would not start, for a reason other than not being installed."""

class HarnessSandboxed(HarnessError):
    """The session cannot be held to its permission there."""

class FolderUntrusted(HarnessError):
    """The project settings the CLI would act on are not trusted as they are now.

    Its harness's launchers name them, in a folder the user has not trusted so: `hmz env trust`.
    """

class HarnessKilled(HarnessError):
    """The harness died mid-turn, by a signal or out of memory."""

class HarnessDropped(HarnessError):
    """The connection to the harness or provider broke mid-turn.

    A `codex` turn whose stream breaks is retried at least once first.
    """

class HarnessUnrecoverable(HarnessError):
    """A failure no retry changes and no other subclass names."""

class OutputSchemaError(HarnessError, ValueError): ...

class SessionError(HarnessError):
    """A session used in a way it cannot be: closed, another agent's, busy, interrupted."""

class UnsupportedOperation(HarnessError):
    """The harness cannot do what was asked at all.

    Includes a mirrored session whose harness is off its env machine where
    program-running project configuration is present; the message names each file and
    key responsible.
    """

class EnvError(FlowException):
    """An environment failed; itself for any failure no subclass names.

    The message names an environment on a saved runtime `<driver>@<runtime>`, and one
    on a default provider `<driver>`.
    """

class EnvCommandFailed(EnvError):
    """A command run with `check=True` exited non-zero; the fields are the command's."""

    returncode: int
    stdout: str
    stderr: str

class EnvUnavailable(EnvError):
    """The env machine is gone or the workdir does not exist."""

class EnvConnectionError(EnvError, ConnectionError): ...
class EnvCommandTimeout(EnvError, TimeoutError): ...
class EnvFileNotFound(EnvError, FileNotFoundError): ...
class EnvPermissionDenied(EnvError, PermissionError): ...
class WorktreeError(EnvError): ...
class TempCloneBusy(EnvError): ...
class ScratchError(EnvError): ...
class RewindError(EnvError): ...
