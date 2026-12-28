"""What the drawn flows are made of: the names, values and pieces they are drawn from."""

from __future__ import annotations

AGENT_MIXINS = (
    "ForkAgentMixin", "ForkInPlaceAgentMixin", "GoalCommandAgentMixin", "SteeringAgentMixin",
    "MemoryAgentMixin", "BlockingPreToolUseHookAgentMixin", "AskUserHookAgentMixin",
    "PermissionRequestHookAgentMixin", "SubagentHookAgentMixin", "InteractiveAgentMixin",
    "SupervisedAgentMixin", "LoopCommandAgentMixin",
)  # fmt: skip

ENV_MIXINS = (
    "ShellEnvMixin", "BashEnvMixin", "FilesEnvMixin", "SubdirEnvMixin", "GitEnvMixin",
    "GitWorktreeEnvMixin", "TemporaryClonedDirEnvMixin", "ScratchDirEnvMixin",
    "WorkspaceEnvMixin", "RepoEnvMixin", "CPUEnvMixin", "MemoryEnvMixin",
)  # fmt: skip

HOOKS = {
    "session_start": ("SessionStartHookResult", ("context='from the hook'",)),
    "user_prompt_submit": (
        "UserPromptSubmitHookResult",
        ("context='and more'", "block=True, reason='not that'"),
    ),
    "stop": ("StopHookResult", ("block=params.again == 0, reason='once more'",)),
    "session_end": ("SessionEndHookResult", ()),
    "notification": ("NotificationHookResult", ()),
    "pre_tool_use": ("PreToolUseHookResult", ("block=True, reason='no'",)),
    "subagent_start": ("SubagentStartHookResult", ()),
    "subagent_stop": ("SubagentStopHookResult", ()),
    "ask_user": ("AskUserHookResult", ("answer='blue'",)),
    "permission_request": ("PermissionRequestHookResult", ("allow=False",)),
}

#: What the stand-in may be told to ask in the middle of a turn, as `asks: ` takes it.
ASKS = (
    ("gate", "Bash", {"command": "ls -l"}),
    ("may", "Edit", {"file_path": "a.py", "n": [1, {"é": None}]}),
    (
        "may",
        "AskUserQuestion",
        {
            "questions": [
                {
                    "question": "which?",
                    "options": [{"label": "red"}, {"label": "blue"}],
                },
                {"header": "why"},
            ]
        },
    ),
    ("agent", "it is done", {"description": "look", "prompt": "look around"}),
)

ERRORS = (
    "FlowRuntimeError", "FlowDefinitionError", "MissingRole", "CapabilityMissing", "ParamsError",
    "FlowDepthExceeded", "DurationExceeded", "CostExceeded", "OutputTokensExceeded",
    "CostUnknown", "FlowCancelled", "StateNotSerializable", "OutworlderAway", "HarnessThrottled",
    "HarnessRefused", "HarnessKilled", "HarnessUnrecoverable", "OutputSchemaError",
    "SessionError", "UnsupportedOperation", "EnvError", "EnvCommandFailed", "EnvFileNotFound",
    "EnvCommandTimeout", "EnvPermissionDenied", "WorktreeError", "TempCloneBusy", "RewindError",
    "ValueError", "KeyError", "Own", "RuntimeError", "OSError", "asyncio.CancelledError",
    "TimeoutError", "StopAsyncIteration", "AssertionError", "SystemExit", "KeyboardInterrupt",
)  # fmt: skip

NAMES = (
    "Agent", "Budget", "Usage", "Graceful", "FlowParams", "Permission", "Rule", "Access", "Env",
    "LocalEnv", "DockerEnv", "EnvPool", "ReflectiveTool", "ReflectiveCommand", "HarnessKind",
    "EnvDriverKind", "ExecResult", "Face", "Markdown", "Code", "Diff", "Table", "Image", "Json",
    "Chart", "Session", "FlowContext", "FlowState", "Outworlder", "ClaudeCodeAgent", "HookKind",
    "HOOK_TYPES", "PRESETS", "REFLECTIVE_MODES", "HARNESS_AGENTS", "AgentCollection",
    "StopHookParams", "EnvCollection", "FlowException", "BudgetExceeded", "load", "flow",
    "current_env", "allow", "deny", "read_only", "Flow", "Machine", "CodexAgent", "SshEnv",
)  # fmt: skip

WORDS = (
    "fix it",
    "é ü 漢字",
    "two\\nlines",
    "",
    "a 'quoted' \\\"word\\\"",
    "x" * 300,
    "{braces}",
)

VALUES = (
    "1", "'text'", "None", "[1, {'a': [None, 2.5]}]", "math.inf", "float('nan')", "{'é': True}",
    "{1: 2}", "{1, 2}", "object()", "b'raw'", "(1, 2)", "Record('r')", "Verdict(done=True)",
    "datetime.date(2026, 1, 2)", "10**30", "enum.Enum('Color', 'red')('red')" , "''",
)  # fmt: skip

#: What a mixin derives from, which a class that has it cannot name before it.
IMPLIES = {
    "ForkAgentMixin": ("ForkInPlaceAgentMixin",),
    "InteractiveAgentMixin": ("SteeringAgentMixin", "AskUserHookAgentMixin"),
    "SupervisedAgentMixin": (
        "InteractiveAgentMixin", "SteeringAgentMixin", "AskUserHookAgentMixin",
        "GoalCommandAgentMixin", "PermissionRequestHookAgentMixin",
    ),
    "BashEnvMixin": ("ShellEnvMixin",),
    "WorkspaceEnvMixin": ("ShellEnvMixin", "FilesEnvMixin"),
    "RepoEnvMixin": ("WorkspaceEnvMixin", "ShellEnvMixin", "FilesEnvMixin", "GitEnvMixin"),
    "GitWorktreeEnvMixin": ("GitEnvMixin", "SubdirEnvMixin"),
    "TemporaryClonedDirEnvMixin": ("SubdirEnvMixin",),
    "ScratchDirEnvMixin": ("SubdirEnvMixin",),
}  # fmt: skip

#: What a `LocalEnv` has of itself.
LOCAL = {
    "ShellEnvMixin", "FilesEnvMixin", "SubdirEnvMixin", "TemporaryClonedDirEnvMixin",
    "ScratchDirEnvMixin",
}  # fmt: skip


def apart(mixins: list[str]) -> list[str]:
    """Mixins a class may have together: none that another of them has already."""
    had = {one for of in mixins for one in IMPLIES.get(of, ())}
    return [one for one in mixins if one not in had]


#: Every name a drawn flow may use, for one that takes them one by one.
EVERY = sorted(
    {
        *(one for one in NAMES if one != "flow"), "flow", "PreToolUseHookResult", "RewindError",
        "Outworlder", "OutworlderRunHookResult", "EnvPoolCollection", "CPUEnvPoolMixin",
        *AGENT_MIXINS, *ENV_MIXINS, *(result for result, _ in HOOKS.values()),
        *(one for one in ERRORS if one not in {
            "ValueError", "KeyError", "Own", "RuntimeError", "OSError", "asyncio.CancelledError",
            "TimeoutError", "StopAsyncIteration", "AssertionError", "SystemExit",
            "KeyboardInterrupt"}),
        "HarnessError", "FlowException", "Permission",
    }
)  # fmt: skip

TOOLS = """\
class By(pydantic.BaseModel):
    by: int = 1


def _counts(takes):
    # Not whatever the turn was asked for in, which it once ran in nothing of.
    BRANCH.set("tool")
    says("tool", takes)
    return {"counted": takes.by}


async def _breaks():
    raise Own("of a tool")


class Wordless(Exception):
    pass


async def _wordless():
    raise Wordless


COUNTS = ReflectiveTool("counts", "Counts.", _counts, By)
BREAKS = ReflectiveTool("breaks", "Breaks.", _breaks)
WORDLESS = ReflectiveTool("wordless", "Breaks without a word.", _wordless)"""

POOLS = """\
class Box(Env, ShellEnvMixin, FilesEnvMixin, CPUEnvMixin):
    cpu_count = 1


class Boxes(EnvPool[Box], CPUEnvPoolMixin):
    max_cpu_count = 2
    total_cpu_count = 2


class Pools(EnvPoolCollection):
    boxes: Boxes"""
