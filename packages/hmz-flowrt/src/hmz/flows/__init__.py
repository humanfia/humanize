"""The whole of what a flow imports.

A flow is an async function that declares the agents it drives, the environments they work
in and the params it takes, and is handed exactly those::

    from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowContext
    from hmz.flows import FlowParams, LocalEnv, ShellEnvMixin, flow


    class Workspace(LocalEnv, ShellEnvMixin): ...


    class Agents(AgentCollection):
        coder: Agent


    class Envs(EnvCollection):
        workspace: Workspace


    class Params(FlowParams):
        rounds: int = 3


    @flow(agents=Agents, envs=Envs, params=Params)
    async def ralph(task, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext):
        coder, workspace = agents["coder"], envs["workspace"]
        session = await coder.spawn()
        with workspace:
            for _ in range(params.rounds):
                await coder.run(task, session=session)

What is here is types: the protocols a flow's agents, environments, sessions and context
answer to (:mod:`~hmz.flows.agents`, :mod:`~hmz.flows.envs`, :mod:`~hmz.flows.defining`),
the moments a hook is hung on (:mod:`~hmz.flows.hooks`), the context an outworlder is shown
and the face it is asked in (:mod:`~hmz.flows.asking`, :mod:`~hmz.flows.faces`), and
everything a flow can catch (:mod:`~hmz.flows.errors`), with the reflective tools a role
hands its agent, which are :mod:`hmz.model.reflective`'s own -- one type each, whichever side
holds it. The objects a flow is handed are the runtime's, and answer to these
structurally. Four things here hand their call to the engine when it is made: :func:`flow`,
:func:`load`, :func:`current_env` and `Outworlder.new`, through the `Engine` protocol
:mod:`~hmz.flows.engine` declares and the runtime's engine registers itself against, imported
by name the first time it is needed if nothing imported it yet -- so this imports nothing
above it, and importing it costs pydantic and nothing of Humanize's own but `hmz.model` and
`hmz.places`, which `hmz` hands through.

A worker runs in a Python environment that holds this package, what this package depends on, and
what the `dependencies` of the flow's `hmz.toml` name, as PEP 508 requirements. Whatever else a
flow imports beyond the standard library is to be listed there: `hmz.sdk` too, as `hmz-sdk`.
"""

import sys as _sys

# What Python says while it looks for what `-m` names, for which it imports this. The worker of a
# flow keeps nothing it compiles, and imports nothing before that is settled: not `__future__`
# either, which is a module that is compiled like any other.
if _sys.argv[:1] == ["-m"] and any(
    one.endswith("hmz.flows.worker") for one in _sys.orig_argv
):
    _sys.dont_write_bytecode = True

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

    from ._internal.reflective import ReflectiveCommand, ReflectiveTool
    from .agents import (
        HARNESS_AGENTS,
        PRESETS,
        REFLECTIVE_MODES,
        Access,
        AcpAgent,
        Agent,
        AgentCollection,
        AntigravityAgent,
        AskUserHookAgentMixin,
        BlockingPreToolUseHookAgentMixin,
        Budget,
        ClaudeCodeAgent,
        CodexAgent,
        CursorAgent,
        DeepSeekHarnessAgent,
        DevinAgent,
        ForkAgentMixin,
        ForkInPlaceAgentMixin,
        GoalCommandAgentMixin,
        Graceful,
        GrokBuildAgent,
        HarnessAgent,
        HarnessKind,
        InteractiveAgentMixin,
        KimiCodeAgent,
        LiteLLMAgent,
        LoopCommandAgentMixin,
        MemoryAgentMixin,
        MiMoCodeAgent,
        MiniMaxCodeAgent,
        OhMyPiAgent,
        OpenCodeAgent,
        Outworlder,
        Permission,
        PermissionRequestHookAgentMixin,
        PiAgent,
        QwenCodeAgent,
        Rule,
        Session,
        SteeringAgentMixin,
        SubagentHookAgentMixin,
        SubagentStartHookAgentMixin,
        SubagentStopHookAgentMixin,
        SupervisedAgentMixin,
        Usage,
        allow,
        deny,
        read_only,
    )
    from .asking import Block, Chart, Code, Diff, Image, Json, Markdown, Table
    from .defining import (
        Artifacts,
        Flow,
        FlowContext,
        FlowFn,
        FlowParams,
        FlowState,
        PooledFlowFn,
        flow,
        load,
    )
    from .envs import (
        AcceleratedEnvMixin,
        AcceleratedEnvPoolMixin,
        Acquiring,
        AppleContainerEnv,
        AppleContainerEnvPool,
        BashEnvMixin,
        ComputeEnvMixin,
        ComputeEnvPoolMixin,
        CPUEnvMixin,
        CPUEnvPoolMixin,
        Deriving,
        DockerEnv,
        DockerEnvPool,
        DriverEnv,
        DriverEnvPool,
        Env,
        EnvCollection,
        EnvDriverKind,
        EnvPool,
        EnvPoolCollection,
        ExecResult,
        FilesEnvMixin,
        GitEnvMixin,
        GitWorktreeEnvMixin,
        GPUEnvMixin,
        GPUEnvPoolMixin,
        ImageEnvMixin,
        LocalEnv,
        Machine,
        MemoryEnvMixin,
        MemoryEnvPoolMixin,
        RepoEnvMixin,
        RewindableEnvMixin,
        ScratchDirEnvMixin,
        SequenceNotStr,
        ShellEnvMixin,
        SlurmEnv,
        SlurmEnvPool,
        SshEnv,
        SshEnvPool,
        SubdirEnvMixin,
        SwarmEnv,
        SwarmEnvPool,
        TemporaryClonedDirEnvMixin,
        WorkspaceEnvMixin,
        current_env,
    )
    from .errors import (
        BudgetExceeded,
        CapabilityMissing,
        CapabilityNotGranted,
        CostExceeded,
        CostUnknown,
        DurationExceeded,
        EnvCommandFailed,
        EnvCommandTimeout,
        EnvConnectionError,
        EnvError,
        EnvFileNotFound,
        EnvPermissionDenied,
        EnvUnavailable,
        FlowCancelled,
        FlowDefinitionError,
        FlowDepthExceeded,
        FlowException,
        FlowLoadConflict,
        FlowNotFound,
        FlowRefError,
        FlowRuntimeError,
        FolderUntrusted,
        HarnessContended,
        HarnessDropped,
        HarnessError,
        HarnessKilled,
        HarnessMismatch,
        HarnessMissing,
        HarnessNotInstalled,
        HarnessRefused,
        HarnessSandboxed,
        HarnessThrottled,
        HarnessUnrecoverable,
        MissingRole,
        ModelUnavailable,
        OutputSchemaError,
        OutputTokensExceeded,
        OutworlderAway,
        ParamsError,
        PermissionTooNarrow,
        RequirementError,
        ResourceUnmet,
        RewindError,
        ScratchError,
        SessionError,
        StateNotSerializable,
        TempCloneBusy,
        UnsupportedOperation,
        WorktreeError,
    )
    from .faces import FACE_GUIDE, Face
    from .hooks import (
        HOOK_TYPES,
        AskUserHookParams,
        AskUserHookResult,
        HookFn,
        HookKind,
        HookParams,
        HookResult,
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

#: Which module each of them is written in, imported the first time one of its names is asked for.
_WRITTEN = {
    "_internal.reflective": (
        "ReflectiveCommand",
        "ReflectiveTool",
    ),
    "agents": (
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
    ),
    "asking": (
        "Block",
        "Chart",
        "Code",
        "Diff",
        "Image",
        "Json",
        "Markdown",
        "Table",
    ),
    "defining": (
        "Artifacts",
        "Flow",
        "FlowContext",
        "FlowFn",
        "FlowParams",
        "FlowState",
        "PooledFlowFn",
        "flow",
        "load",
    ),
    "envs": (
        "AcceleratedEnvMixin",
        "AcceleratedEnvPoolMixin",
        "Acquiring",
        "AppleContainerEnv",
        "AppleContainerEnvPool",
        "BashEnvMixin",
        "ComputeEnvMixin",
        "ComputeEnvPoolMixin",
        "CPUEnvMixin",
        "CPUEnvPoolMixin",
        "Deriving",
        "DockerEnv",
        "DockerEnvPool",
        "DriverEnv",
        "DriverEnvPool",
        "Env",
        "EnvCollection",
        "EnvDriverKind",
        "EnvPool",
        "EnvPoolCollection",
        "ExecResult",
        "FilesEnvMixin",
        "GitEnvMixin",
        "GitWorktreeEnvMixin",
        "GPUEnvMixin",
        "GPUEnvPoolMixin",
        "ImageEnvMixin",
        "LocalEnv",
        "Machine",
        "MemoryEnvMixin",
        "MemoryEnvPoolMixin",
        "RepoEnvMixin",
        "RewindableEnvMixin",
        "ScratchDirEnvMixin",
        "SequenceNotStr",
        "ShellEnvMixin",
        "SlurmEnv",
        "SlurmEnvPool",
        "SshEnv",
        "SshEnvPool",
        "SubdirEnvMixin",
        "SwarmEnv",
        "SwarmEnvPool",
        "TemporaryClonedDirEnvMixin",
        "WorkspaceEnvMixin",
        "current_env",
    ),
    "errors": (
        "BudgetExceeded",
        "CapabilityMissing",
        "CapabilityNotGranted",
        "CostExceeded",
        "CostUnknown",
        "DurationExceeded",
        "EnvCommandFailed",
        "EnvCommandTimeout",
        "EnvConnectionError",
        "EnvError",
        "EnvFileNotFound",
        "EnvPermissionDenied",
        "EnvUnavailable",
        "FlowCancelled",
        "FlowDefinitionError",
        "FlowDepthExceeded",
        "FlowException",
        "FlowLoadConflict",
        "FlowNotFound",
        "FlowRefError",
        "FlowRuntimeError",
        "FolderUntrusted",
        "HarnessContended",
        "HarnessDropped",
        "HarnessError",
        "HarnessKilled",
        "HarnessMismatch",
        "HarnessMissing",
        "HarnessNotInstalled",
        "HarnessRefused",
        "HarnessSandboxed",
        "HarnessThrottled",
        "HarnessUnrecoverable",
        "MissingRole",
        "ModelUnavailable",
        "OutputSchemaError",
        "OutputTokensExceeded",
        "OutworlderAway",
        "ParamsError",
        "PermissionTooNarrow",
        "RequirementError",
        "ResourceUnmet",
        "RewindError",
        "ScratchError",
        "SessionError",
        "StateNotSerializable",
        "TempCloneBusy",
        "UnsupportedOperation",
        "WorktreeError",
    ),
    "faces": (
        "FACE_GUIDE",
        "Face",
    ),
    "hooks": (
        "HOOK_TYPES",
        "AskUserHookParams",
        "AskUserHookResult",
        "HookFn",
        "HookKind",
        "HookParams",
        "HookResult",
        "NotificationHookParams",
        "NotificationHookResult",
        "OutworlderRunHookParams",
        "OutworlderRunHookResult",
        "PermissionRequestHookParams",
        "PermissionRequestHookResult",
        "PreToolUseHookParams",
        "PreToolUseHookResult",
        "SessionEndHookParams",
        "SessionEndHookResult",
        "SessionStartHookParams",
        "SessionStartHookResult",
        "StopHookParams",
        "StopHookResult",
        "SubagentStartHookParams",
        "SubagentStartHookResult",
        "SubagentStopHookParams",
        "SubagentStopHookResult",
        "UserPromptSubmitHookParams",
        "UserPromptSubmitHookResult",
    ),
}
_WHERE = {name: module for module, names in _WRITTEN.items() for name in names}

#: The modules here by name: those, and the two that a flow imports nothing of from here.
_MODULES = frozenset({*_WRITTEN, "collecting", "engine"})


def _module(name: str) -> "ModuleType":
    """One of the modules the names here are written in, each import written out."""
    match name:
        case "_internal.reflective":
            import hmz.flows._internal.reflective as held
        case "agents":
            import hmz.flows.agents as held
        case "asking":
            import hmz.flows.asking as held
        case "collecting":
            import hmz.flows.collecting as held
        case "defining":
            import hmz.flows.defining as held
        case "engine":
            import hmz.flows.engine as held
        case "envs":
            import hmz.flows.envs as held
        case "errors":
            import hmz.flows.errors as held
        case "faces":
            import hmz.flows.faces as held
        case "hooks":
            import hmz.flows.hooks as held
        case _:
            raise AssertionError(name)
    return held


def __getattr__(name: str) -> object:
    """Hands through what a flow imports, out of the module it is written in.

    A process that speaks to a flow or to a driver, and is neither, imports
    :mod:`~hmz.flows.wire` alone and none of the rest.

    Raises:
      AttributeError: If nothing here is called that.
    """
    if name in _MODULES:  # a module of this package, there once it was imported whole
        return _module(name)
    written = _WHERE.get(name)
    if written is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    found = globals()[name] = getattr(_module(written), name)
    return found


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
