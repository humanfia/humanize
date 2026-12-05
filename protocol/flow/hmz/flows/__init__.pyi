# ruff: noqa: N818 -- the exceptions are named as the protocol names them
import dataclasses
import datetime
import os
import pathlib
from collections.abc import Callable, Coroutine, Generator, Iterator, Mapping, Sequence
from enum import StrEnum
from types import TracebackType
from typing import Any, ClassVar, NamedTuple, Protocol, Self, SupportsIndex, overload

import pydantic

__all__ = [
    "ENV_BACKENDS",
    "ENV_POOL_BACKENDS",
    "FACE_GUIDE",
    "HARNESS_AGENTS",
    "HOOK_TYPES",
    "PRESETS",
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
    "CursorAgent",
    "DeepSeekHarnessAgent",
    "Deriving",
    "Diff",
    "DockerEnv",
    "DockerEnvPool",
    "DurationExceeded",
    "Env",
    "EnvBackendKind",
    "EnvCollection",
    "EnvCommandFailed",
    "EnvCommandTimeout",
    "EnvConnectionError",
    "EnvError",
    "EnvFileNotFound",
    "EnvPermissionDenied",
    "EnvPool",
    "EnvPoolCollection",
    "EnvUnavailable",
    "ExecResult",
    "Face",
    "FakeCli",
    "FakeCommand",
    "FakeTool",
    "FakeToolAgentMixin",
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
    "ForkAgentMixin",
    "ForkInPlaceAgentMixin",
    "GPUEnvMixin",
    "GPUEnvPoolMixin",
    "GitEnvMixin",
    "GitWorktreeEnvMixin",
    "GoalCommandAgentMixin",
    "Graceful",
    "GrokBuildAgent",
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
def flow(fn: Callable[..., Coroutine[Any, Any, Any]], /) -> Flow: ...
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
) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Flow]: ...

class FlowFn[A: AgentCollection, E: EnvCollection, P: FlowParams](Protocol):
    async def __call__(
        self, task: str, *, agents: A, envs: E, params: P, ctx: FlowContext
    ) -> Any: ...

class PooledFlowFn[
    A: AgentCollection,
    E: EnvCollection,
    P: FlowParams,
    Q: EnvPoolCollection,
](Protocol):
    async def __call__(
        self, task: str, *, agents: A, envs: E, params: P, pools: Q, ctx: FlowContext
    ) -> Any: ...

class Flow(Protocol):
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
    def resumable(self) -> bool: ...
    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Agent],
        envs: Mapping[str, Env],
        params: FlowParams,
        budget: Budget | None = None,
        pools: Mapping[str, EnvPool[Any]] | None = None,
    ) -> Any: ...

class FlowParams(pydantic.BaseModel):
    model_config: ClassVar[pydantic.ConfigDict]

# Flow context and state

class FlowContext(Protocol):
    @property
    def budget(self) -> Budget: ...
    @property
    def flow(self) -> Flow: ...
    @property
    def resumed(self) -> bool: ...
    @property
    def state(self) -> FlowState | None: ...
    @property
    def usage(self) -> Usage: ...

class FlowState(Protocol):
    def __getitem__(self, key: str) -> Any: ...
    def __setitem__(self, key: str, value: Any) -> None: ...
    def __delitem__(self, key: str) -> None: ...
    def __contains__(self, key: str) -> bool: ...

# Agents

class AgentCollection(Mapping[str, Agent]):
    def __init__(
        self, roles: Mapping[str, Agent] | None = None, /, **named: Agent
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

class Agent(Protocol):
    permission: ClassVar[Permission] = ...
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[FakeTool, ...]] = ()
    clis: ClassVar[tuple[FakeCli, ...]] = ()
    _permission: ClassVar[Permission] = ...
    _skills: ClassVar[tuple[str, ...]] = ()
    _tools: ClassVar[tuple[FakeTool, ...]] = ()
    _clis: ClassVar[tuple[FakeCli, ...]] = ()
    @property
    def effort(self) -> str: ...
    @property
    def harness(self) -> HarnessKind: ...
    @property
    def model(self) -> str: ...
    @property
    def role(self) -> str: ...
    @property
    def provider(self) -> str: ...
    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self: ...
    async def spawn(self) -> Session: ...
    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        budget: Budget | None = None,
    ) -> str: ...
    @overload
    async def run[T: pydantic.BaseModel](
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[T],
        budget: Budget | None = None,
    ) -> T: ...
    def on_session_start(
        self, fn: HookFn[SessionStartHookParams, SessionStartHookResult] | None
    ) -> None: ...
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

class HarnessKind(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"
    CURSOR_AGENT = "cursor-agent"
    OPENCODE = "opencode"
    MIMO = "mimo"
    MCODE = "mcode"
    QWEN = "qwen"
    KIMI = "kimi"
    GROK = "grok"
    PI = "pi"
    OMP = "omp"
    AGY = "agy"
    DSH = "dsh"
    LITELLM = "litellm"
    ACP = "acp"

HARNESS_AGENTS: Mapping[HarnessKind, type]

# Agent mixins

class ForkInPlaceAgentMixin(Protocol):
    async def fork(self, session: Session) -> Session: ...

class ForkAgentMixin(ForkInPlaceAgentMixin, Protocol): ...
class BlockingPreToolUseHookAgentMixin(Protocol): ...
class FakeToolAgentMixin(Protocol): ...
class GoalCommandAgentMixin(Protocol): ...
class LoopCommandAgentMixin(Protocol): ...

class SteeringAgentMixin(Protocol):
    async def steer(
        self, prompt: str, *, session: Session, queued: bool = True
    ) -> None: ...

class PermissionRequestHookAgentMixin(Protocol):
    def on_permission_request(
        self,
        fn: HookFn[PermissionRequestHookParams, PermissionRequestHookResult] | None,
    ) -> None: ...

class SubagentStartHookAgentMixin(Protocol):
    def on_subagent_start(
        self, fn: HookFn[SubagentStartHookParams, SubagentStartHookResult] | None
    ) -> None: ...

class SubagentStopHookAgentMixin(Protocol):
    def on_subagent_stop(
        self, fn: HookFn[SubagentStopHookParams, SubagentStopHookResult] | None
    ) -> None: ...

class AskUserHookAgentMixin(Protocol):
    def on_ask_user(
        self, fn: HookFn[AskUserHookParams, AskUserHookResult] | None
    ) -> None: ...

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

class ClaudeCodeAgent(
    Agent,
    BlockingPreToolUseHookAgentMixin,
    ForkAgentMixin,
    FakeToolAgentMixin,
    GoalCommandAgentMixin,
    LoopCommandAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
): ...
class CodexAgent(
    Agent,
    ForkAgentMixin,
    FakeToolAgentMixin,
    GoalCommandAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
): ...
class CursorAgent(
    Agent, SubagentStartHookAgentMixin, SubagentStopHookAgentMixin, Protocol
): ...
class OpenCodeAgent(Agent, ForkInPlaceAgentMixin, FakeToolAgentMixin, Protocol): ...
class MiMoCodeAgent(Agent, ForkInPlaceAgentMixin, FakeToolAgentMixin, Protocol): ...
class MiniMaxCodeAgent(
    Agent, SubagentStartHookAgentMixin, SubagentStopHookAgentMixin, Protocol
): ...
class QwenCodeAgent(
    Agent,
    BlockingPreToolUseHookAgentMixin,
    ForkInPlaceAgentMixin,
    FakeToolAgentMixin,
    Protocol,
): ...
class KimiCodeAgent(
    Agent,
    ForkAgentMixin,
    GoalCommandAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
): ...
class GrokBuildAgent(Agent, ForkInPlaceAgentMixin, FakeToolAgentMixin, Protocol): ...
class PiAgent(
    Agent,
    ForkInPlaceAgentMixin,
    FakeToolAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
): ...
class OhMyPiAgent(
    Agent,
    ForkInPlaceAgentMixin,
    FakeToolAgentMixin,
    SteeringAgentMixin,
    AskUserHookAgentMixin,
    Protocol,
): ...
class AntigravityAgent(Agent, FakeToolAgentMixin, Protocol): ...
class DeepSeekHarnessAgent(
    Agent, FakeToolAgentMixin, GoalCommandAgentMixin, Protocol
): ...
class LiteLLMAgent(Agent, ForkAgentMixin, Protocol): ...
class AcpAgent(Agent, ForkInPlaceAgentMixin, Protocol): ...

# Fake tools and fake command lines

@dataclasses.dataclass(frozen=True, slots=True)
class FakeTool:
    name: str
    about: str
    call: Callable[..., Any]
    takes: type[pydantic.BaseModel] | None = None

@dataclasses.dataclass(frozen=True, slots=True)
class FakeCommand:
    name: str
    about: str
    call: Callable[..., Any]
    takes: type[pydantic.BaseModel] | None = None

@dataclasses.dataclass(frozen=True, slots=True)
class FakeCli:
    name: str
    about: str
    commands: tuple[FakeCommand, ...]
    def run(self, argv: Sequence[str]) -> tuple[int, str, str]: ...

# Permissions

class Access(StrEnum):
    NONE = "none"
    READ = "read"
    WRITE = "write"
    def __lt__(self, other: str, /) -> bool: ...
    def __le__(self, other: str, /) -> bool: ...
    def __gt__(self, other: str, /) -> bool: ...
    def __ge__(self, other: str, /) -> bool: ...

@dataclasses.dataclass(frozen=True, slots=True)
class Rule:
    path: str
    access: Access

def allow(path: str) -> Rule: ...
def read_only(path: str) -> Rule: ...
def deny(path: str) -> Rule: ...

PRESETS: tuple[str, str, str]

@dataclasses.dataclass(frozen=True, slots=True)
class Permission:
    preset: str = "workspace-write"
    network: bool = True
    granular: tuple[Rule, ...] = ()
    @property
    def rules(self) -> tuple[Rule, ...]: ...
    def access(self, path: str) -> Access: ...
    def covers(self, other: Permission) -> bool: ...

# Sessions

class Session(Protocol):
    @property
    def agent(self) -> Agent: ...
    @property
    def usage(self) -> Usage: ...

# Hooks

class HookKind(StrEnum):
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
    async def __call__(self, params: P, /) -> R: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class HookParams:
    ctx: FlowContext
    session: Session

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class HookResult: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionStartHookParams(HookParams): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SessionStartHookResult(HookResult):
    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class UserPromptSubmitHookParams(HookParams):
    prompt: str

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class UserPromptSubmitHookResult(HookResult):
    block: bool = False
    reason: str = ""
    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PreToolUseHookParams(HookParams):
    tool: str
    input: Mapping[str, Any] = ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PreToolUseHookResult(HookResult):
    block: bool = False
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PermissionRequestHookParams(HookParams):
    tool: str
    input: Mapping[str, Any] = ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PermissionRequestHookResult(HookResult):
    allow: bool = True
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class NotificationHookParams(HookParams):
    message: str

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class NotificationHookResult(HookResult): ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class StopHookParams(HookParams):
    said: str
    again: int = 0

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class StopHookResult(HookResult):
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
    context: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStopHookParams(HookParams):
    subagent: str
    said: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SubagentStopHookResult(HookResult):
    block: bool = False
    reason: str = ""

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class AskUserHookParams(HookParams):
    question: str
    options: tuple[str, ...] = ()

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class AskUserHookResult(HookResult):
    answer: str | None = None

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class OutworlderRunHookParams(HookParams):
    prompt: str
    output_schema: type[pydantic.BaseModel] | None = None
    context: tuple[Block, ...] = ()
    face: Face | None = None

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class OutworlderRunHookResult(HookResult):
    output: str | pydantic.BaseModel

HOOK_TYPES: Mapping[HookKind, tuple[type[HookParams], type[HookResult]]]

# The outworlder

class Outworlder(Agent, Protocol):
    @classmethod
    def new(cls) -> Self: ...
    @property
    def away(self) -> bool: ...
    async def spawn(self, *, face: Face | None = None) -> Session: ...
    async def run(  # type: ignore[override]
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        output_schema: type[pydantic.BaseModel] | None = None,
        budget: Budget | None = None,
        context: Sequence[Block] = (),
    ) -> str | pydantic.BaseModel: ...
    async def show(self, context: Sequence[Block], *, session: Session) -> None: ...
    def on_outworlder_run(
        self, fn: HookFn[OutworlderRunHookParams, OutworlderRunHookResult] | None
    ) -> None: ...

# Context blocks

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Markdown:
    text: str
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Code:
    text: str
    language: str = ""
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Diff:
    patch: str
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Image:
    data: bytes
    mime: str
    alt: str = ""
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Json:
    value: Any
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Chart:
    spec: Mapping[str, Any]
    title: str = ""
    def as_json(self) -> dict[str, Any]: ...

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
    __slots__ = ("_hash", "_text", "_title")
    html: _Html
    def __init__(self, html: str, title: str = "") -> None: ...
    @property
    def title(self) -> str: ...
    @property
    def hash(self) -> str: ...
    @classmethod
    def file(cls, path: str | os.PathLike[str], *, title: str = "") -> Face: ...
    @classmethod
    async def design(
        cls,
        agent: Agent,
        *,
        session: Session,
        about: str,
        output_schema: type[pydantic.BaseModel] | None = None,
        env: Env | None = None,
    ) -> Face: ...

FACE_GUIDE: str

# Environments

class EnvCollection(Mapping[str, Env]):
    def __init__(
        self, roles: Mapping[str, Env] | None = None, /, **named: Env
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

class Machine(Protocol):
    def __eq__(self, other: object, /) -> bool: ...
    def __hash__(self) -> int: ...

class Env(Protocol):
    @property
    def available(self) -> bool: ...
    @property
    def machine(self) -> Machine: ...
    @property
    def workdir(self) -> pathlib.PurePosixPath: ...
    async def release(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc: object) -> None: ...

class Acquiring[E: Env](Protocol):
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
    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Acquiring[E]: ...

class EnvPoolCollection(Mapping[str, EnvPool[Any]]):
    def __init__(
        self, roles: Mapping[str, EnvPool[Any]] | None = None, /, **named: EnvPool[Any]
    ) -> None: ...
    def __getitem__(self, key: str) -> Any: ...
    def __iter__(self) -> Iterator[str]: ...
    def __len__(self) -> int: ...

def current_env() -> Env: ...

class EnvBackendKind(StrEnum):
    LOCAL = "local"
    SSH = "ssh"
    DOCKER = "docker"
    SWARM = "swarm"
    APPLE_CONTAINER = "apple-container"
    SLURM = "slurm"

class SequenceNotStr[T](Protocol):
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

class SubdirEnvMixin(Protocol):
    def derive_subdir(
        self, *, subdir: pathlib.PurePosixPath | str
    ) -> Deriving[Self]: ...

class ExecResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str

class ShellEnvMixin(Protocol):
    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult: ...

class BashEnvMixin(ShellEnvMixin, Protocol):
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
    async def read(self, path: str) -> bytes: ...
    async def write(self, path: str, data: bytes) -> None: ...

class RewindableEnvMixin(Protocol):
    async def snapshot(self, name: str | None = None) -> str: ...
    async def rewind(self, ref: str) -> None: ...
    async def snapshots(self) -> list[str]: ...

class GitEnvMixin(RewindableEnvMixin, Protocol): ...

class GitWorktreeEnvMixin(GitEnvMixin, SubdirEnvMixin, Protocol):
    def derive_worktree(
        self,
        *,
        ref: str | None = None,
        dir: pathlib.PurePosixPath | str | None = None,  # noqa: A002
    ) -> Deriving[Self]: ...

class TemporaryClonedDirEnvMixin(SubdirEnvMixin, Protocol):
    def derive_temp_clone(self, id: str) -> Deriving[Self]: ...  # noqa: A002
    async def destroy_temp_clone(self, id: str) -> None: ...  # noqa: A002

class ScratchDirEnvMixin(SubdirEnvMixin, Protocol):
    @overload
    def derive_scratch(self, id: str, *, as_: None = None) -> Deriving[Self]: ...
    @overload
    def derive_scratch[T: Env](self, id: str, *, as_: type[T]) -> Deriving[T]: ...
    async def destroy_scratch(self, id: str) -> None: ...  # noqa: A002

class CPUEnvMixin(Protocol):
    cpu_count: ClassVar[int] = 1
    _cpu_count: ClassVar[int] = 1

class MemoryEnvMixin(Protocol):
    memory: ClassVar[int] = 0
    _memory: ClassVar[int] = 0

class GPUEnvMixin(Protocol):
    gpu_count: ClassVar[int] = 1
    _gpu_count: ClassVar[int] = 1
    gpu_memory: ClassVar[int] = 0
    _gpu_memory: ClassVar[int] = 0

class ImageEnvMixin(Protocol):
    image: ClassVar[str] = ""
    _image: ClassVar[str] = ""

# Pool mixins

class CPUEnvPoolMixin(Protocol):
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

# Backend environment and pool types

class LocalEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    Protocol,
): ...
class SshEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    Protocol,
): ...
class DockerEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    ImageEnvMixin,
    Protocol,
): ...
class SwarmEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    ImageEnvMixin,
    Protocol,
): ...
class AppleContainerEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    ImageEnvMixin,
    Protocol,
): ...
class SlurmEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    Protocol,
): ...
class SshEnvPool[E: SshEnv](EnvPool[E], AcceleratedEnvPoolMixin, Protocol): ...
class DockerEnvPool[E: DockerEnv](EnvPool[E], AcceleratedEnvPoolMixin, Protocol): ...
class SwarmEnvPool[E: SwarmEnv](EnvPool[E], AcceleratedEnvPoolMixin, Protocol): ...
class AppleContainerEnvPool[E: AppleContainerEnv](
    EnvPool[E], ComputeEnvPoolMixin, Protocol
): ...
class SlurmEnvPool[E: SlurmEnv](EnvPool[E], AcceleratedEnvPoolMixin, Protocol): ...

ENV_BACKENDS: Mapping[EnvBackendKind, type]
ENV_POOL_BACKENDS: Mapping[EnvBackendKind, type]

# Budgets and usage

class Graceful(pydantic.BaseModel):
    model_config: ClassVar[pydantic.ConfigDict]
    duration: bool = True
    cost: bool = True
    output_tokens: bool = True

class Budget(pydantic.BaseModel):
    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta | None = None
    cost: float | None = None
    output_tokens: int | None = None
    graceful: bool | Graceful = True
    @property
    def graces(self) -> Graceful: ...

class Usage(pydantic.BaseModel):
    model_config: ClassVar[pydantic.ConfigDict]
    duration: datetime.timedelta = ...
    cost: float = 0.0
    output_tokens: int = 0

def load(ref: str) -> Flow: ...

# Exceptions

class FlowException(Exception):
    def __init__(self, message: str, /) -> None: ...

class FlowRuntimeError(FlowException): ...
class FlowNotFound(FlowRuntimeError): ...
class FlowRefError(FlowRuntimeError, ValueError): ...
class FlowDefinitionError(FlowRuntimeError): ...
class FlowLoadConflict(FlowRuntimeError): ...
class RequirementError(FlowRuntimeError): ...
class MissingRole(RequirementError): ...
class CapabilityMissing(RequirementError): ...
class PermissionTooNarrow(RequirementError): ...
class ResourceUnmet(RequirementError): ...
class HarnessMismatch(RequirementError): ...
class CapabilityNotGranted(FlowRuntimeError): ...
class ParamsError(FlowRuntimeError, ValueError): ...
class FlowDepthExceeded(FlowRuntimeError, RecursionError): ...

class BudgetExceeded(FlowRuntimeError):
    own: bool

class DurationExceeded(BudgetExceeded, TimeoutError): ...
class CostExceeded(BudgetExceeded): ...
class OutputTokensExceeded(BudgetExceeded): ...
class FlowCancelled(FlowRuntimeError): ...
class StateNotSerializable(FlowRuntimeError, TypeError): ...
class OutworlderAway(FlowRuntimeError): ...
class HarnessError(FlowException): ...
class HarnessNotInstalled(HarnessError): ...
class HarnessContended(HarnessError): ...
class HarnessThrottled(HarnessError): ...
class HarnessRefused(HarnessError): ...
class ModelUnavailable(HarnessError): ...
class HarnessMissing(HarnessError): ...
class HarnessSandboxed(HarnessError): ...
class HarnessKilled(HarnessError): ...
class HarnessDropped(HarnessError): ...
class HarnessUnrecoverable(HarnessError): ...
class OutputSchemaError(HarnessError, ValueError): ...
class SessionError(HarnessError): ...
class UnsupportedOperation(HarnessError): ...
class EnvError(FlowException): ...

class EnvCommandFailed(EnvError):
    returncode: int
    stdout: str
    stderr: str

class EnvUnavailable(EnvError): ...
class EnvConnectionError(EnvError, ConnectionError): ...
class EnvCommandTimeout(EnvError, TimeoutError): ...
class EnvFileNotFound(EnvError, FileNotFoundError): ...
class EnvPermissionDenied(EnvError, PermissionError): ...
class WorktreeError(EnvError): ...
class TempCloneBusy(EnvError): ...
class ScratchError(EnvError): ...
class RewindError(EnvError): ...
