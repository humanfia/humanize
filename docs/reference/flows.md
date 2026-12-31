---
title: Flow API
description: Look up every public name of hmz.flows, with its signature and what it means.
---

# Flow API

Import everything a flow needs from `hmz.flows`. This page lists every public name in the package. To learn how to use them, start at [Anatomy of a flow](../builder/flow.md).

```python
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowContext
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
    coder = agents["coder"]
    session = await coder.spawn()
    for _ in range(params.rounds):
        await coder.run(task, session=session)
```

Most names here are type-checker protocols. At run time, the runtime passes objects that match these protocols. You get only what you declare: using an undeclared capability raises `CapabilityNotGranted`.

## Define a flow

Guides: [Anatomy of a flow](../builder/flow.md), [Params](../builder/params.md), [Call another flow](../builder/calling-flows.md), [Resumable flows](../builder/resumable.md).

```python
@overload
def flow(fn: Callable[..., Coroutine[Any, Any, Any]], /) -> Flow
@overload
def flow(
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
) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Flow]

def load(ref: str) -> Flow
```

| Name | Meaning |
| --- | --- |
| `flow` | Decorator that turns an async function into a flow, used bare or with keyword arguments. What the flow takes is read off the function's parameter annotations (see [Declare what the flow takes](../builder/flow.md#declare-what-the-flow-takes)) and the keyword arguments, which must agree where both are given. Raises `FlowDefinitionError` if the function or its declarations are invalid. |
| `load` | Returns the flow named by a ref, ready to call. Raises `FlowRefError`, `FlowNotFound`, `FlowLoadConflict` or `FlowDefinitionError`. |
| `FlowFn` | The shape of a flow function written with collections by name: `async def fn(task, *, agents, envs, params, ctx)`. |
| `PooledFlowFn` | The same, taking `pools` too. |
| `Flow` | A callable flow, returned by `flow` and `load`. |
| `FlowParams` | Pydantic base model for flow parameters. Subclass it with one field per parameter. Undeclared keys are refused, and a field named `budget` raises `FlowDefinitionError`. |
| `FlowContext` | Information about the current flow call, passed as `ctx`. |
| `FlowState` | State a resumable flow keeps across runs: a mapping from string keys to JSON-serializable values, saved on every write. A value may hold a `Session` that has taken a turn; reading it back returns a new session that continues that conversation. |

Arguments of `flow`:

| Argument | Default | Meaning |
| --- | --- | --- |
| `agents` | `None` | Agent roles, as an `AgentCollection` subclass. `None` reads them off the function. |
| `envs` | `None` | Environment roles, as an `EnvCollection` subclass. `None` reads them off the function. |
| `params` | `None` | Configuration parameters, as a `FlowParams` subclass. `None` reads them off the function, or `FlowParams` where it takes none. |
| `pools` | `None` | Pools the flow acquires environments from as it goes, as an `EnvPoolCollection` subclass. See [Pools](#pools). |
| `env` | `None` | What the flow needs where it runs itself, as a `LocalEnv` subclass with mixins and amounts. A run that gives no `--flow-env` goes to a machine saved with `auto = true` that will do, or to this one. |
| `name` | `None` | The flow's own name, shown where its entry point names none. `None` uses the function name. |
| `description` | `None` | One-line summary. `None` uses the first line of the docstring. |
| `hidden` | `False` | Mark a helper flow: a module imported outside any flow's directory never stands for it. Flow lists show only the entry points `hmz.toml` declares. |
| `resumable` | `False` | Allow resuming an interrupted run. Provides a `FlowState`. |

Refs that `load` takes:

| Ref | Names |
| --- | --- |
| `:<key>` | Another entry point of the caller's flow, as its `hmz.toml` declares it. |
| `<id>`, `<id>:<key>` | Search the caller's own location for a sibling, then user flows, then flows installed from `official`, then flows installed from other flowverses. Only project callers search `.hmz/flows/` for siblings. Omitting the key requires a single entry point. Otherwise `FlowNotFound` lists the keys. |
| `@<flowverse>/<id>`, with an optional `:<key>` | A flow of that flowverse only, as in `@local/shipped:shipped`. |
| `./<path>`, `/<path>`, `~/<path>`, each with an optional `:<key>` | A flow directory, or a `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` archive of one. |
| `<pip-style-vcs-url>[#<subdir>][:<key>]` | A flow in a repository, at its root or in the directory (or archive) after `#`. Example: `git+https://github.com/humanfia/flows@humanize1-v0.3.0#humanize1:rlcr`, RLCR at one of its tags. |

A program that is not a running flow may call `load` too, with any ref but `:<key>`. It gets a `Flow` that holds the ref, to hand to [`Hmz.run`](sdk.md): nothing is looked for until you read what the flow declares, such as `expected_params`. That finds the flow on this machine, with the working directory as the project, and imports it. What a flow of a repository or in an archive declares cannot be read there and raises `RuntimeError`, as only the daemon fetches or unpacks one. Calling the flow raises `FlowRuntimeError`.

A flow is a directory holding an `hmz.toml`, or an archive holding one at its root or in its one top-level directory (every key and rule: [hmz.toml](hmz-toml.md)):

```toml
format = "0"
type = "flow"
id = "shipped"                   # [a-z][a-z0-9_-]*
name = "Shipped"
description = "The task as a goal, then a review."

[entries.main]                   # the <key> of <id>:<key>
function = "__init__:shipped"    # <module>:<function>, the function decorated with @flow
name = "Shipped"                 # optional: shown instead of the flow's own name
description = "..."              # optional: shown instead of its docstring
```

`<module>` is a dotted path from the flow's directory, `__init__` for its own `__init__.py`. Humanize imports the directory as a package for relative imports and adds it to `sys.path` only during package import. After import, plain names remain available for sibling `.py` files and packages with `__init__.py` present at load time whose names are Python identifiers. Both forms refer to the same module. Namespace directories, extension modules and standalone `.pyc` files do not get these plain names. A loaded flow's `ref` is `<id>:<key>`.

### Flow

```python
class Flow(Protocol):
    description: str | None
    expected_agents: type[AgentCollection]
    expected_envs: type[EnvCollection]
    expected_params: type[FlowParams]
    expected_pools: type[EnvPoolCollection] | None
    expected_flow_env: type[LocalEnv] | None
    resumable: bool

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
    ) -> Any
```

| Member | Meaning |
| --- | --- |
| `description` | One-line summary, or `None`. |
| `expected_agents` | Declared agents. |
| `expected_envs` | Declared environments. |
| `expected_params` | Declared parameters. |
| `expected_pools` | Declared pools, or `None` for a flow that declares none. |
| `expected_flow_env` | What the flow declares with `env=`, or `None`. |
| `resumable` | Whether an interrupted run can resume. |
| `__call__` | Calls the flow from another flow and returns its result. `params` is an instance of its `FlowParams` subclass. `budget` adds a call-specific limit on top of the caller's remaining budget. `pools` passes pools the caller was handed to a flow that declares pools. `flow_env` is the environment the called flow's `LocalEnv` roles and default environment are, one handed out in this epic; `None` keeps the caller's. |

Passed roles must cover what the flow declares. An omitted `Outworlder` role gets the run's own person, and an omitted `LocalEnv` role the environment the called flow runs in. The call raises `RequirementError` (before anything runs), `ParamsError`, `FlowDepthExceeded` (beyond 64 nested calls), or any exception the flow raises, unwrapped. When a run resumes, a nested call resumes too if it is made by the same caller with the same ref, task, agents, environments and params.

### FlowContext

| Property | Type | Meaning |
| --- | --- | --- |
| `budget` | `Budget` | Active budget for this call: the tighter of its own and its caller's. |
| `flow` | `Flow` | The flow being called. |
| `resumed` | `bool` | Whether this call resumes an earlier run. |
| `attempt` | `str` | What the start of the epic this call is part of is called; a resume is a start of its own. |
| `state` | `FlowState` or `None` | State kept across runs, or `None` if the flow is not resumable. |
| `usage` | `Usage` | Total usage of this call and its child calls so far. |
| `progress(done, total=None)` | method | Reports how far along this call is: `done` of `total`, in units the flow picks, shown beside the call while it runs. Omitting `total` keeps the total last reported; nothing is kept. |
| `artifacts` | `Artifacts` | What keeps files with the epic, see below. |

### Artifacts

```python
class Artifacts(Protocol):
    def add(self, name: str, data: bytes) -> None
```

`ctx.artifacts.add` keeps one file with the epic, under a name whoever lists the epic's files
reads. `/` separates the parts of a name. The same contents added twice are kept once, and count
as two files. An epic takes at most 256 files of 64 MiB each, and 256 MiB of different contents
in all; one more, or a name with a control character in it, raises `FlowRuntimeError`.

### FlowState

| Operation | Meaning |
| --- | --- |
| `state[key]` | Returns the value under `key`, or raises `KeyError`. |
| `state[key] = value` | Saves `value` under `key`. Raises `StateNotSerializable` if `key` is not a string or `value` is not JSON-serializable. |
| `del state[key]` | Deletes `key`, or raises `KeyError`. |
| `key in state` | Whether `key` exists in `state`. |

## Agents

Guides: [Agent roles](../builder/agents.md), [Sessions and turns](../builder/turns.md), [Branch a conversation](../builder/branching.md).

| Name | Meaning |
| --- | --- |
| `AgentCollection` | Base class for declaring agent roles as annotated attributes, read as attributes (`agents.coder`) or keys (`agents["coder"]`). Mark optional roles `Agent \| None = None` (or `NotRequired`). Read-only. |
| `Agent` | A coding agent passed to the flow. |
| `Session` | One conversation with one agent. Holds message history, not a working directory. |
| `Outworlder` | The human user as an agent role. See [The person](#the-person). |
| `HarnessKind` | String enum of coding agent CLIs. |
| `HARNESS_AGENTS` | Mapping from each `HarnessKind` to its harness-typed role class. |
| `REFLECTIVE_MODES` | Mapping from each `HarnessKind` to the `ReflectiveTool` modes its harness takes: `mcp` for all, and `cli` for all but `litellm`. See [Tools](#tools). |

### Agent

```python
class Agent(Protocol):
    permission: ClassVar[Permission] = Permission()
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    default_agent: ClassVar[str | None] = None

    effort: str
    harness: HarnessKind
    model: str
    role: str
    provider: str

    async def spawn(self) -> Session
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_env: Env | None = None,
        output_schema: type[BaseModel] = ...,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str | BaseModel
    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self

    def on_session_start(self, fn: HookFn | None) -> None
    def on_user_prompt_submit(self, fn: HookFn | None) -> None
    def on_pre_tool_use(self, fn: HookFn | None) -> None
    def on_notification(self, fn: HookFn | None) -> None
    def on_stop(self, fn: HookFn | None) -> None
    def on_session_end(self, fn: HookFn | None) -> None
```

Class attributes set on a role:

| Attribute | Meaning |
| --- | --- |
| `permission` | Access required by the role. The supplied agent must grant at least this, and sessions run with this exact permission. Setting `_permission`, a name no longer read, raises `FlowDefinitionError`. |
| `skills` | Skills given to the role's sessions: a skill name in the flow's `skills/` directory, or a git URL, which gives every skill of the repository, or the one named after `#<skill>`. Setting `_skills`, a name no longer read, raises `FlowDefinitionError`. |
| `tools` | Flow functions the agent reaches (`ReflectiveTool`), each named once: `mcp`-mode ones offered as tools, `cli`-mode ones placed on the agent's PATH. Every mode must be in `REFLECTIVE_MODES` for the harness filling the role. Setting `clis`, `_clis` or `_tools`, names no longer read, raises `FlowDefinitionError`. |
| `default_agent` | The agent the flow suggests for the role, as `-a` takes it. A start that gives none for a required role is refused, and is told this one. |

Properties and methods:

| Member | Meaning |
| --- | --- |
| `effort` | Thinking effort level, in the harness's terms, or `""` for the harness default. |
| `harness` | The agent's CLI kind. |
| `model` | The model name. |
| `role` | Role key in the flow's `AgentCollection`. |
| `provider` | Account the turns run under, or `""` for the local CLI login. |
| `spawn` | Opens a new session. The CLI process starts on the first turn. |
| `run` | Runs one turn in `session` and returns the agent's text response, or an `output_schema` instance if given. `env` sets where this turn alone works (`None` uses the default environment, see `current_env`). `harness_env` sets where the agent's CLI runs when that environment is on another machine: that environment runs the CLI installed there, another `Env` runs Humanize's own harness in it, and `None` runs the installed CLI where it is installed and the turn can be held there, else Humanize's own on this machine. A session's first turn decides it; a `litellm` agent takes only `None`. See [Where the harness runs](../builder/turns.md#where-the-harness-runs). `budget` caps this turn within the flow's budget. [`effort`](../builder/turns.md#switch-effort-for-one-turn) asks for a rung for this turn, including continuations and steers, when the agent has no explicit rung. Pass `None` or `""` to inherit the conversation setting and `"auto"` for the harness default. |
| `derive` | Returns a copy of the agent narrowed to a stricter permission or a subset of skills. Raises `CapabilityNotGranted` if either widens the grant. |
| `on_session_start`, `on_user_prompt_submit`, `on_pre_tool_use`, `on_notification`, `on_stop`, `on_session_end` | Registers a hook for all sessions of this agent, replacing any previous hook for that event. Pass `None` to remove it. See [Hooks](#hooks). |

`run` raises `CapabilityNotGranted` if you use `/goal` or `/loop` without its mixin, `BudgetExceeded` when a budget runs out, `SessionError` if the session belongs to another agent or has ended, `TypeError` if `effort` is neither `None` nor a `str`, `ValueError` if `effort` is not on the harness's ladder, `UnsupportedOperation` if the harness cannot move the conversation to the turn's environment, run where `harness_env` asks, or take a named `effort` (generic `acp` and `Outworlder`, where `"auto"` is a no-op), or `HarnessError` if the turn fails.

For named efforts, Humanize checks the cached model lists before placement, session opening or hooks. If no reachable model can serve the request, `run` raises `HarnessMissing`. Rejection leaves the session and pending forks unchanged.

### Session

| Property | Type | Meaning |
| --- | --- | --- |
| `agent` | `Agent` | The agent that owns this session. |
| `usage` | `Usage` | Cumulative usage across this session's turns. |

Sessions close automatically when the flow call that opened them ends, or when garbage-collected.

### Agent mixins

Subclass these mixins on a role to request extra capabilities.

| Mixin | Grants |
| --- | --- |
| `GoalCommandAgentMixin` | Passing `/goal <objective>` to `run`, letting the harness loop until it meets the goal. |
| `LoopCommandAgentMixin` | Passing `/loop <interval> <task>` to `run` for recurring harness tasks. |
| `MemoryAgentMixin` | Opting the role into its harness's cross-session memory (`claude`, `codex`, `grok`, `qwen`), strictly scoped to the run and role so it never reads or writes the user's global home. |
| `SteeringAgentMixin` | Calling `steer` to inject a prompt into a running turn. |
| `PermissionRequestHookAgentMixin` | `on_permission_request`: approve or deny tool execution requests. |
| `SubagentStartHookAgentMixin` | `on_subagent_start`: observe subagent launches. |
| `SubagentStopHookAgentMixin` | `on_subagent_stop`: observe subagent completion. |
| `AskUserHookAgentMixin` | `on_ask_user`: answer mid-turn questions from the agent. |
| `ForkInPlaceAgentMixin` | `fork`: a new session branched from `session`, leaving the original untouched, whose first turn works where `session` last did. Raises `SessionError` if `session` belongs to another agent, has ended, or has no turns. |
| `ForkAgentMixin` | Everything `ForkInPlaceAgentMixin` grants, plus a fork's first turn, or a session's later turn, in another directory on the same machine. |
| `BlockingPreToolUseHookAgentMixin` | A harness on which a `PRE_TOOL_USE` hook's `block` refuses the tool (`claude`, `qwen`). On other harnesses, `on_pre_tool_use` only observes. |

These mixins are common sets: declaring one declares every mixin it is made of.

| Common set | Made of |
| --- | --- |
| `SubagentHookAgentMixin` | `SubagentStartHookAgentMixin`, `SubagentStopHookAgentMixin` |
| `InteractiveAgentMixin` | `SteeringAgentMixin`, `AskUserHookAgentMixin` |
| `SupervisedAgentMixin` | `InteractiveAgentMixin`, `GoalCommandAgentMixin`, `PermissionRequestHookAgentMixin` |

```python
async def steer(self, prompt: str, *, session: Session, queued: bool = True) -> None
```

With `queued=True`, the agent reads the prompt at its next check and continues. With `queued=False`, the turn interrupts immediately and resumes from the new prompt. Raises `SessionError` if `session` is not mid-turn.

### Harness-typed roles

Use a harness-typed role to require a specific CLI and all mixins in its row. Passing a different harness raises `HarnessMismatch`. Mixin names below omit the `AgentMixin` suffix.

| Type | `HarnessKind` | Value | Mixins |
| --- | --- | --- | --- |
| `ClaudeCodeAgent` | `CLAUDE` | `claude` | `GoalCommand`, `LoopCommand`, `Steering`, `PermissionRequestHook`, `SubagentStartHook`, `SubagentStopHook`, `AskUserHook`, `Fork`, `BlockingPreToolUseHook`, `Memory` |
| `CodexAgent` | `CODEX` | `codex` | `GoalCommand`, `Steering`, `PermissionRequestHook`, `SubagentStartHook`, `SubagentStopHook`, `AskUserHook`, `Fork`, `Memory` |
| `CursorAgent` | `CURSOR_AGENT` | `cursor-agent` | `SubagentStartHook`, `SubagentStopHook` |
| `OpenCodeAgent` | `OPENCODE` | `opencode` | `ForkInPlace` |
| `MiMoCodeAgent` | `MIMO` | `mimo` | `ForkInPlace` |
| `MiniMaxCodeAgent` | `MCODE` | `mcode` | `SubagentStartHook`, `SubagentStopHook` |
| `QwenCodeAgent` | `QWEN` | `qwen` | `ForkInPlace`, `BlockingPreToolUseHook`, `Memory` |
| `KimiCodeAgent` | `KIMI` | `kimi` | `GoalCommand`, `Steering`, `PermissionRequestHook`, `AskUserHook`, `Fork` |
| `GrokBuildAgent` | `GROK` | `grok` | `ForkInPlace`, `Memory` |
| `PiAgent` | `PI` | `pi` | `Steering`, `AskUserHook`, `ForkInPlace` |
| `OhMyPiAgent` | `OMP` | `omp` | `Steering`, `AskUserHook`, `ForkInPlace` |
| `AntigravityAgent` | `AGY` | `agy` | none |
| `DeepSeekHarnessAgent` | `DSH` | `dsh` | `GoalCommand` |
| `DevinAgent` | `DEVIN` | `devin` | none |
| `LiteLLMAgent` | `LITELLM` | `litellm` | `Fork`. Direct model call with no CLI, whose only tools are the role's `mcp`-mode `tools`; ignores the default environment, and `env` on turns must be `None`. |
| `AcpAgent` | `ACP` | `acp` | `ForkInPlace`. Custom CLI driven over the Agent Client Protocol; it forks only if it offers forking. |

When a `GrokBuildAgent` role declares `mcp`-mode `tools`, taking the first turn of a fork, running a turn with `network=False`, or running an agent set up with web search off or another setting only `grok -p` takes raises `HarnessUnrecoverable` naming which. Turns with `output_schema` or a permission that cannot write the workdir run with the tools. When an `AcpAgent` role declares `mcp`-mode `tools` and the CLI says in its handshake that it starts no MCP server over stdio (`"stdio": false` in its `mcpCapabilities`), the turn raises `HarnessUnrecoverable`.

## Permissions

Guide: [Skills and permissions](../builder/skills.md).

```python
class Permission:
    preset: str = "workspace-write"
    network: bool = True
    granular: tuple[Rule, ...] = ()

    rules: tuple[Rule, ...]
    def access(self, path: str) -> Access
    def covers(self, other: Permission) -> bool

class Rule:
    path: str
    access: Access

def allow(path: str) -> Rule
def read_only(path: str) -> Rule
def deny(path: str) -> Rule
```

| Name | Meaning |
| --- | --- |
| `Permission` | Frozen filesystem and network policy: a preset, a network flag, and path rules. Defaults to writing the workdir, reading the machine, and allowing network access. |
| `PRESETS` | Valid preset names: `("read-only", "workspace-write", "danger-full-access")`. |
| `Rule` | Frozen access rule for a path and its subtree. |
| `Access` | String enum ordered `NONE < READ < WRITE` (`none`, `read`, `write`). |
| `allow` | Creates a read-write rule for `path`. |
| `read_only` | Creates a read-only rule for `path`. |
| `deny` | Creates a no-access rule for `path`. |

| Preset | Base rules |
| --- | --- |
| `read-only` | Read the whole machine. |
| `workspace-write` | Read the whole machine and write the workdir. |
| `danger-full-access` | Write everything. |

| Member of `Permission` | Meaning |
| --- | --- |
| `preset` | One of `PRESETS`, or raises `ValueError`. |
| `network` | Whether the agent may use the network, including built-in web search and fetch. Anything but a `bool` raises `TypeError`. |
| `granular` | Path rules applied after the preset, in order. An entry that is not a `Rule` raises `TypeError`. |
| `rules` | Preset rules followed by `granular`. The last matching rule wins; unmatched paths get no access. |
| `access` | Returns the effective `Access` for `path`. |
| `covers` | Whether this permission grants at least what `other` grants across all paths and network. |

Rule paths must be `/abs`, `~`, `~/...`, `.` or `./...`, where `~` is the harness user's home directory and `.` is the session workdir. Globs, `..`, or unanchored paths raise `ValueError`, from `Rule` and from `Permission.access`. Write access to the workdir also grants write access to temporary directories.

## Budgets and usage

Guide: [Budgets in a flow](../builder/budgets.md).

```python
class Budget(BaseModel):
    duration: timedelta | None = None
    cost: float | None = None
    output_tokens: int | None = None
    graceful: bool | Graceful = True

    graces: Graceful

class Graceful(BaseModel):
    duration: bool = True
    cost: bool = True
    output_tokens: bool = True

class Usage(BaseModel):
    duration: timedelta = timedelta(0)
    cost: float = 0.0
    output_tokens: int = 0
    cost_complete: bool = True
    cost_accounted: bool = True
    api_equivalent: float = 0.0
```

| Name | Meaning |
| --- | --- |
| `Budget` | Frozen spending limits for a run, flow call, or turn. Must set at least one non-negative limit, or Pydantic raises `ValidationError`. |
| `Graceful` | Frozen flags controlling whether reaching a limit waits for the current turn to finish (`True`) or aborts it immediately (`False`). |
| `Usage` | Frozen record of resources spent so far. |

| Field | Meaning |
| --- | --- |
| `duration` | Wall-clock time limit in `Budget`; active agent turn time in `Usage`. |
| `cost` | Cost in USD. Use `Budget(cost=math.inf)` for unlimited. In `Usage`, priced at the price list the epic read when it started. |
| `output_tokens` | Output tokens allowed or spent. |
| `cost_complete` | In `Usage`, whether `cost` is everything the turns cost. `False` once something they spent could not be priced (a model the price list has no price for, or none named, a kind of token it has no price of its own for, tokens whose long-context tier the harness leaves unknown, tokens served at a service tier Humanize has no price for at that model, a web search), was spent by a harness that does not report every token at the model that served it, was spent in a turn whose harness cannot say exactly what it spent (such as a try left, gone or cut off, with some of what it reported settled by no answer or totals), or was spent in a turn given up on while its harness could still be spending. `cost` then counts only what could be counted. It stays `False`. |
| `cost_accounted` | In `Usage`, whether `cost` is everything the turns cost where what is *accounted* counts as well as what is exact: `True` wherever `cost_complete` is, and also where some of it was counted from the backend's own record of each response under controls Humanize checked, each response priced at the model its record names. An accounted cost is a count, not a bound. `False`, and it stays `False`, for spending neither exact nor accounted. Given no value, it is what `cost_complete` is. |
| `api_equivalent` | In `Usage`, how much of `cost` was spent under a subscription sign-in Humanize checked for the session, on a plan that includes its use, such as ChatGPT Plus, priced at list rates as though it were billed: a convention for budgeting, not what the subscription charges. Never below `0` nor above `cost`; the rest of `cost` is a list-price estimate of billed spend. A cost limit holds it as any other spending. |
| `graceful` | A single boolean for all limits, or a `Graceful` instance. |
| `graces` | `graceful` normalized to a `Graceful` instance. |

## Environments

Guides: [Environment roles](../builder/environments.md), [Worktrees, clones and scratch](../builder/worktrees.md), [Machines and moving sessions](../builder/machines.md).

| Name | Meaning |
| --- | --- |
| `EnvCollection` | Base class for declaring environment roles, read as `AgentCollection` is. |
| `Env` | A working directory on a machine. Also a context manager: `with env:` makes it the default environment. |
| `LocalEnv` | An `Env` that is where the flow runs: the run's starting workspace, or what `--flow-env` names. `-e` can put it somewhere else. |
| `EnvDriverKind` | An env driver's id: a `str` subclass taking any `[a-z][a-z0-9-]*`, with Humanize's own six as constants. |
| `DriverEnv`, `DriverEnvPool[E]` | An environment or pool type bound to the driver its `driver` class attribute names. See [Driver-typed roles](environments.md#driver-typed-roles). |
| `Machine` | The machine an `Env` is on, without its working directory. Opaque: compare two to tell whether two environments are on one machine. |
| `SequenceNotStr` | A sequence of strings (excluding `str` itself) used for argument lists. |
| `current_env()` | Returns the default environment: where a turn without `env` works at this point. Raises `FlowRuntimeError` outside a flow call. |
| `EnvPoolCollection` | `TypedDict` base class for declaring pool roles, passed to `@flow` as `pools`. |
| `EnvPool[E]` | Where a flow acquires environments of type `E` as it goes. See [Pools](#pools). |
| `Acquiring[E]` | What `acquire` returns: a coroutine to await, or an async context manager that releases on exit. |

### Env

```python
class Env(Protocol):
    default_env: ClassVar[str | None] = None

    available: bool
    machine: Machine
    workdir: PurePosixPath

    async def release(self) -> None
    def __enter__(self) -> Self
    def __exit__(self, *exc: object) -> None

def current_env() -> Env
```

| Member | Meaning |
| --- | --- |
| `default_env` | Set on a role: a driver (`ssh`) or a saved machine (`ssh@gpu-box`, with a `/<workdir>` or without) the flow prefers, among the machines saved with `auto = true`, where nobody names one. |
| `available` | Whether the machine was reachable and the workdir existed when last checked. |
| `machine` | The machine the environment is on. Two are `==` exactly when they are the same machine: environments derived on one machine share it, and each container is a machine of its own. The workspace's is this machine, or the one `--flow-env` names. |
| `workdir` | Working directory path (absolute or `~/...`). |
| `release` | Lets go of an environment the flow made: returns an acquired one to its pool, removes a temporary copy or scratch directory, and leaves a subdirectory or worktree in place. Releasing twice does nothing. Raises `CapabilityNotGranted` on an environment the flow was handed. |
| `__enter__`, `__exit__` | `with env:` makes this the default environment until the block is left, and returns it. Blocks nest; leaving one restores the default it found. The block holds in its `contextvars` context: tasks started inside see it, other tasks do not. |

The default environment is that of the innermost open `with` block, or else the one the flow call inherited: the epic's workspace for the top call, or the caller's default at the moment of the call for a called flow. An inherited one has `role` `""` and grants no mixin; an environment entered with `with` keeps its own. A `litellm` agent ignores it. See [The default environment](../builder/environments.md#the-default-environment).

`EnvDriverKind(id)` is any id an env driver package may have, whether or not one is installed, and raises `ValueError` for anything else; made of one of the ids below it is that constant itself. Iterating the class yields the six below.

| `EnvDriverKind` | Value | Machine |
| --- | --- | --- |
| `LOCAL` | `local` | This machine. |
| `SSH` | `ssh` | Remote machine over SSH. |
| `DOCKER` | `docker` | Dedicated container on a Docker daemon. |
| `SWARM` | `swarm` | Dedicated container on a Docker Swarm. |
| `APPLE_CONTAINER` | `apple-container` | Dedicated container run by Apple's `container` on macOS. |
| `SLURM` | `slurm` | Dedicated job on a Slurm cluster. |

### Environment mixins that grant methods

```python
class ExecResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str

class ShellEnvMixin(Protocol):
    async def exec(
        self, argv: SequenceNotStr[str], *, timeout: float = 0, check: bool = False
    ) -> ExecResult
    async def getenv(self, name: str) -> str | None
    async def environ(self) -> dict[str, str]
    async def setenv(self, name: str, value: str | None) -> None

class BashEnvMixin(ShellEnvMixin, Protocol):
    async def exec(self, script: str, *, timeout: float = 0, check: bool = False) -> ExecResult
    async def shell(self, script: str, *, timeout: float = 0, check: bool = False) -> ExecResult

class FilesEnvMixin(Protocol):
    async def read(self, path: str) -> bytes
    async def write(self, path: str, data: bytes) -> None

class SubdirEnvMixin(Protocol):
    def derive_subdir(self, *, subdir: PurePosixPath | str) -> Deriving[Self]

class RewindableEnvMixin(Protocol):
    async def snapshot(self, name: str | None = None) -> str
    async def rewind(self, ref: str) -> None
    async def snapshots(self) -> list[str]

class GitEnvMixin(RewindableEnvMixin, Protocol): ...

class GitWorktreeEnvMixin(GitEnvMixin, SubdirEnvMixin, Protocol):
    def derive_worktree(
        self, *, ref: str | None = None, dir: PurePosixPath | str | None = None
    ) -> Deriving[Self]

class TemporaryClonedDirEnvMixin(SubdirEnvMixin, Protocol):
    def derive_temp_clone(self, id: str) -> Deriving[Self]
    async def destroy_temp_clone(self, id: str) -> None

class ScratchDirEnvMixin(SubdirEnvMixin, Protocol):
    def derive_scratch(self, id: str) -> Deriving[Self]
    def derive_scratch[T: Env](self, id: str, *, as_: type[T]) -> Deriving[T]
    async def destroy_scratch(self, id: str) -> None
```

A `Deriving` is a coroutine (every method of `collections.abc.Coroutine`) and an async context manager: `await` it for the environment, or `async with` it to release the environment when the block is left. Nothing is derived until it is first awaited, driven or entered.

| Mixin | Method | Meaning |
| --- | --- | --- |
| `ShellEnvMixin` | `exec` | Runs one program directly in `workdir` without a shell and returns an `ExecResult`, which unpacks as `(status, stdout, stderr)`. `timeout` is in seconds (`0` means no limit). `check=True` raises `EnvCommandFailed` on a non-zero status. Raises `EnvCommandTimeout` or `EnvError`. |
| `ShellEnvMixin` | `getenv`, `environ` | The value of one variable (`None` if unset), or every variable, that `exec` would give a program: the machine's own, with the environment's `setenv` values on top. Asks the machine with `env -0`. Raises `ValueError` for a name that is empty or holds `=` or NUL, or `EnvError` if the machine cannot be asked. |
| `ShellEnvMixin` | `setenv` | Gives a variable `value` in every later `exec` and `shell`, or unsets it there, the machine's own value included, if `value` is `None`. It overrides the machine's value, and a Docker runtime's `exec_env`. Raises `ValueError` for a name that is empty or holds `=` or NUL, or a value that holds NUL. |
| `BashEnvMixin` | `exec`, `shell` | Run a script string via `bash -c`. Requires `bash` on the machine. A string `exec` on a role without this mixin raises `CapabilityNotGranted`. |
| `SubdirEnvMixin` | `derive_subdir` | An environment at `subdir` inside `workdir`, creating the directory and those above it if needed; a symbolic link at `subdir` itself must lead to a directory that exists. It shares this environment's workspace (see below). Raises `ValueError` if `subdir` is absolute or escapes `workdir`, `EnvPermissionDenied` if a symbolic link on the way leads out of the workspace, or `EnvError` if creation fails. |
| `FilesEnvMixin` | `read` | Reads file bytes at `path`: relative to `workdir`, absolute, or `~/...`. Raises `EnvFileNotFound` or `EnvPermissionDenied`. |
| `FilesEnvMixin` | `write` | Writes bytes to `path`, creating parent directories. Raises `EnvPermissionDenied`. |
| `GitWorktreeEnvMixin` | `derive_worktree` | Returns an environment in a new git worktree detached at `ref` (`None` uses current HEAD) in `dir` (`None` uses a fresh directory). Requires `git`. Raises `WorktreeError`. |
| `RewindableEnvMixin` | `snapshot`, `rewind`, `snapshots` | Interface implemented by `GitEnvMixin`. Declare `GitEnvMixin` on roles. |
| `GitEnvMixin` | `snapshot` | Saves the working tree (including untracked files) as a commit under `refs/hmz/snapshots/<first epic of the line>/<name>` without changing HEAD, and returns the ref. Raises `RewindError`. |
| `GitEnvMixin` | `rewind` | Restores the working tree to match a snapshot or commit ref, as `git reset --hard` and `git clean` would. Raises `RewindError`. |
| `GitEnvMixin` | `snapshots` | Lists saved snapshot refs from oldest to newest, shared across all worktrees of the repo. |
| `TemporaryClonedDirEnvMixin` | `derive_temp_clone` | Returns an environment in a temporary copy of `workdir` keyed by `id`. Raises `TempCloneBusy` if another environment holds `id`. |
| `TemporaryClonedDirEnvMixin` | `destroy_temp_clone` | Deletes the temporary copy for `id` and frees the ID. |
| `ScratchDirEnvMixin` | `derive_scratch` | Returns an environment in an empty directory beside `workdir` keyed by `id`. With `as_`, it is granted exactly that type's mixins, which must be ones this environment was granted and no git ones, else `CapabilityMissing`. Raises `ScratchError`. |
| `ScratchDirEnvMixin` | `destroy_scratch` | Deletes the scratch directory for `id`. Raises `ScratchError`. |

A relative `path` given to `read` or `write` stays inside the environment's workspace: its `workdir`, or for an environment from `derive_subdir`, the workspace of the environment it was derived from. Its `.` and `..` are taken as written, and a symbolic link on the way is followed only while it stays inside; a link with an absolute target counts as inside only where it names the workspace by its path as given. A path that would lead outside raises `EnvPermissionDenied`, and nothing outside is read or written. The workspace is the directory at its path at each call; on a runtime, the one found at the first such call, held open until the environment it is the workspace of (never one from `derive_subdir`, which shares it) is released or destroyed and the calls in flight through it have ended, or until that environment is closed or the connection is made again; the next such call finds it again. An absolute or `~/...` path is read or written as given, every link on the way followed.

Temporary clones and scratch directories are deleted when the flow call that created them ends, unless the run's top flow is resumable. `GitEnvMixin` neither records nor touches the files git ignores when it is called, nor the `.hmz/` of the workdir and the one at the top of the working tree. Declaring `BashEnvMixin`, `GitWorktreeEnvMixin`, or `GitEnvMixin` on a machine without the required binary raises `CapabilityMissing` before the flow starts.

### Environment mixins that declare requirements

Set these class attributes on a role. A machine with fewer CPUs, GPUs or less memory than declared raises `ResourceUnmet`.

Read on an environment a flow is given, derives or acquires, `cpu_count`, `memory`, `gpu_count` and `gpu_memory` are what its machine has, whether or not the role declares them: what the driver says the machine was given, or else what was measured there. An amount that is not known is `1` for `cpu_count` and `0` for the others. `gpu_memory` is that of the smallest GPU.

| Mixin | Attribute | Default | Meaning |
| --- | --- | --- | --- |
| `CPUEnvMixin` | `cpu_count` | `1` | Minimum logical CPUs. |
| `MemoryEnvMixin` | `memory` | `0` | Minimum RAM in bytes. |
| `GPUEnvMixin` | `gpu_count` | `1` | Minimum GPUs. |
| `GPUEnvMixin` | `gpu_memory` | `0` | Minimum VRAM per GPU in bytes. |
| `ImageEnvMixin` | `image` | `""` | Container image as taken by `docker run` (`""` uses the provider default, or `python:3.12-slim`). Must provide `/bin/sh`. Docker, Swarm, and Apple container environments only. |

### Pools

Guide: [Pools](../builder/pools.md).

```python
class EnvPool[E: Env](Protocol):
    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Acquiring[E]
```

`acquire` asks for `E`'s own amounts where an argument is left out. It raises `ValueError` for an amount under `E`'s, over the pool's `max_` cap, or over a `total_` cap on its own, and `TypeError` for one that is not an `int`. Nothing is acquired until the result is awaited, driven or entered. The environment is fresh, with an empty workdir, and granted exactly `E`'s mixins. An acquire that would go over a `total_` cap waits for a release. `ResourceUnmet` is raised where no runtime tried has the amounts asked for.

| Mixin | Attribute | Default | Meaning |
| --- | --- | --- | --- |
| `CPUEnvPoolMixin` | `max_cpu_count`, `total_cpu_count` | `None` | Most CPUs for one acquire, and for every acquire held at once. |
| `MemoryEnvPoolMixin` | `max_memory`, `total_memory` | `None` | The same for memory, in bytes. |
| `GPUEnvPoolMixin` | `max_gpu_count`, `total_gpu_count` | `None` | The same for GPUs. |
| `GPUEnvPoolMixin` | `max_gpu_memory` | `None` | Most memory per GPU for one acquire, in bytes. |

A flow that declares pools is called with `pools`, a mapping from pool role to `EnvPool`, and `@flow` checks that its function takes it. Pool roles share their names with environment roles and are filled with `-e`.

## Hooks

Guide: [Hooks](../builder/hooks.md).

A hook is an async function that takes a moment's params and returns its result for every session of the agent. Returning a default-constructed result makes no changes. An exception a hook raises fails the turn: `run` raises it. A hook called from inside the harness that has not answered within 900 seconds is skipped; `ASK_USER` has no such limit. If the harness stops waiting sooner, its own policy for an unanswered hook applies.

| Name | Meaning |
| --- | --- |
| `HookFn` | Hook signature: `async def hook(params) -> result`. |
| `HookKind` | String enum of hook events (lowercase values like `pre_tool_use`). |
| `HookParams` | Base class for hook inputs. Always includes `ctx` (`FlowContext`) and `session` (`Session`). |
| `HookResult` | Base class for hook outputs. |
| `HOOK_TYPES` | Mapping from each `HookKind` to its params and result classes. |

All params and result classes are frozen, keyword-only dataclasses. Every params class includes `ctx` and `session`.

| `HookKind` | Hung with | Params class and fields | Result class and fields |
| --- | --- | --- | --- |
| `SESSION_START` | `Agent.on_session_start` | `SessionStartHookParams` | `SessionStartHookResult`: `context: str = ""` (prepended before the first prompt). |
| `USER_PROMPT_SUBMIT` | `Agent.on_user_prompt_submit` | `UserPromptSubmitHookParams`: `prompt: str` | `UserPromptSubmitHookResult`: `block: bool = False` (rejects the prompt and makes `run` raise `SessionError` with `reason: str = ""`), `context: str = ""` (appended to the prompt). |
| `PRE_TOOL_USE` | `Agent.on_pre_tool_use` | `PreToolUseHookParams`: `tool: str`, `input: Mapping[str, Any] = {}` | `PreToolUseHookResult`: `block: bool = False` (skips the tool and sends `reason: str = ""` to the agent, on `claude` and `qwen` only; other harnesses run the tool anyway). |
| `PERMISSION_REQUEST` | `on_permission_request` of `PermissionRequestHookAgentMixin` | `PermissionRequestHookParams`: `tool: str`, `input: Mapping[str, Any] = {}` | `PermissionRequestHookResult`: `allow: bool = True`, `reason: str = ""`. |
| `NOTIFICATION` | `Agent.on_notification` | `NotificationHookParams`: `message: str` | `NotificationHookResult`: no fields. |
| `STOP` | `Agent.on_stop` | `StopHookParams`: `said: str` (final message), `again: int = 0` (times a stop hook has already continued this turn). | `StopHookResult`: `block: bool = False` (continues the turn using `reason: str = ""` as the next prompt; an empty `reason` does not block). |
| `SESSION_END` | `Agent.on_session_end` | `SessionEndHookParams` | `SessionEndHookResult`: no fields. |
| `SUBAGENT_START` | `on_subagent_start` of `SubagentStartHookAgentMixin` | `SubagentStartHookParams`: `subagent: str`, `task: str = ""` | `SubagentStartHookResult`: `context: str = ""` (reaches no harness: the hook only observes). |
| `SUBAGENT_STOP` | `on_subagent_stop` of `SubagentStopHookAgentMixin` | `SubagentStopHookParams`: `subagent: str`, `said: str = ""` | `SubagentStopHookResult`: `block: bool = False`, `reason: str = ""` (reach no harness: the hook only observes). |
| `ASK_USER` | `on_ask_user` of `AskUserHookAgentMixin` | `AskUserHookParams`: `question: str`, `options: tuple[str, ...] = ()` | `AskUserHookResult`: `answer: str \| None = None` (`None` leaves it unanswered). |
| `OUTWORLDER_RUN` | `Outworlder.on_outworlder_run` | `OutworlderRunHookParams`: `prompt: str`, `output_schema` (Pydantic model class, or `None` for text; default `None`), `context: tuple[Block, ...] = ()`, `face` (`Face`, or `None` for the form; default `None`) | `OutworlderRunHookResult`: `output` (required string or schema instance). |

## The person

Guides: [The person as an agent](../builder/outworlder.md), [Faces](../builder/faces.md).

```python
class Outworlder(Agent, Protocol):
    away: bool

    @classmethod
    def new(cls) -> Self
    async def spawn(self, *, face: Face | None = None) -> Session
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        output_schema: type[BaseModel] = ...,
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Block] = (),
    ) -> str | BaseModel
    async def show(self, context: Sequence[Block], *, session: Session) -> None
    def on_outworlder_run(self, fn: HookFn | None) -> None
```

The runtime fills `Outworlder` roles automatically (never via `-a`). In a top-level flow, it represents the person who started the run.

| Member | Meaning |
| --- | --- |
| `away` | `True` when no one can answer (`/afk` is active or running under `hmz run`). |
| `new` | Creates a virtual outworlder answered by the flow via `on_outworlder_run`. Starts `away` until a hook is set. |
| `spawn` | Opens a session. `face` sets a custom web UI page for questions (`None` renders a form from `output_schema`). |
| `run` | Asks the person a question alongside `context` and returns the text or `output_schema` response. |
| `show` | Displays `context` blocks without waiting for an answer. No-op when `away` or on a `new` outworlder. Raises `SessionError` if `session` is not one of this outworlder's. |
| `on_outworlder_run` | Registers the hook that answers `run` calls on a `new` outworlder. Raises `CapabilityNotGranted` on any other outworlder. |

When `away`, `run` returns immediately: `""` for text prompts, a default-constructed model if every `output_schema` field has a default, or raises `OutworlderAway`. `fork` on an outworlder raises `UnsupportedOperation`.

### Context blocks

Every block is a frozen, keyword-only dataclass with `title: str = ""` and an `as_json()` serialization method. `Block` is the union of all seven types. The `context` of one `run` or `show` holds at most 16 MiB, or raises `ValueError`.

| Block | Fields | Shown as |
| --- | --- | --- |
| `Markdown` | `text: str` | Rendered Markdown. |
| `Code` | `text: str`, `language: str = ""` | Syntax-highlighted source code. |
| `Diff` | `patch: str` | Per-file unified diff. |
| `Table` | `columns: tuple[str, ...]`, `rows: tuple[tuple[Any, ...], ...]` | Table. Raises `ValueError` if a row length mismatches the columns. |
| `Image` | `data: bytes`, `mime: str`, `alt: str = ""` | Image up to 4 MiB where `mime` starts with `image/`, or raises `ValueError`. |
| `Json` | `value: Any` | Collapsible JSON tree. |
| `Chart` | `spec: Mapping[str, Any]` | Vega-Lite chart with inline `data.values`. |

### Face

```python
class Face:
    def __init__(self, html: str, title: str = "") -> None
    html: str
    title: str
    hash: str

    @classmethod
    def html(cls, text: str, /, *, title: str = "") -> Face
    @classmethod
    def file(cls, path: str | Path, *, title: str = "") -> Face
    @classmethod
    async def design(
        cls,
        agent: Agent,
        *,
        session: Session,
        about: str,
        output_schema: type[BaseModel] | None = None,
        env: Env | None = None,
    ) -> Face
```

| Name | Meaning |
| --- | --- |
| `Face` | Frozen, self-contained HTML page used to prompt an outworlder. |
| `Face.html` | Class method: builds a `Face` from an HTML string. Instance attribute: the HTML string. |
| `Face.file` | Reads an HTML file immediately (relative to the caller's module). Raises `OSError`. |
| `Face.design` | Runs one turn in `session` asking `agent` to build a face for `about` following `FACE_GUIDE`. Raises `ValueError` if no HTML is produced. |
| `title` | Page title, or `""`. |
| `hash` | Hex SHA-256 of its HTML. |
| `FACE_GUIDE` | Markdown specification for authoring faces, including the `window.hmz` bridge and an example. |

## Tools

Guide: [Tools the agent can call](../builder/tools.md).

```python
class ReflectiveTool:
    name: str
    about: str
    call: Callable[..., Any] | None = None
    takes: type[BaseModel] | None = None
    mode: Literal["mcp", "cli"] = "mcp"  # keyword-only
    commands: tuple[ReflectiveCommand, ...] = ()  # keyword-only

    def schema(self) -> dict[str, Any]
    def called(self, given: Mapping[str, Any]) -> str
    def run(self, argv: Sequence[str]) -> tuple[int, str, str]

class ReflectiveCommand:
    name: str
    about: str
    call: Callable[..., Any]
    takes: type[BaseModel] | None = None
```

| Name | Meaning |
| --- | --- |
| `ReflectiveTool` | Flow function the agent reaches via `tools`: in `mcp` mode a tool, in `cli` mode a program on its PATH. |
| `ReflectiveCommand` | Subcommand of a `cli`-mode `ReflectiveTool` given `commands`. |

| Member | Meaning |
| --- | --- |
| `name` | Tool name, subcommand name, or executable filename (must be a plain filename in `cli` mode, or raises `ValueError`). |
| `about` | One-sentence description shown to the model (in `mcp` mode) or in `--help` (in `cli` mode). |
| `call` | Sync or async handler. Takes a `takes` instance, or no arguments if `takes` is `None`. Required in `mcp` mode; in `cli` mode, exactly one of `call` and `commands` is given. |
| `takes` | Pydantic model for arguments, or `None`. In `cli` mode, fields become `--flag` options (required if no default; `--flag/--no-flag` for booleans). |
| `mode` | `mcp` (default) or `cli`. |
| `commands` | In `cli` mode, uniquely named `ReflectiveCommand` items, for a program of subcommands; empty in `mcp` mode. |
| `ReflectiveTool.schema` | JSON Schema sent to the agent. `mcp` mode only; raises `ValueError` in `cli` mode. |
| `ReflectiveTool.called` | Validates the input, runs `call`, and formats the return value as a string. |
| `ReflectiveTool.run` | Parses arguments, runs `call` or the matching subcommand, and returns exit status, stdout, and stderr. `cli` mode only; raises `ValueError` in `mcp` mode. |

In `mcp` mode, `call` returns strings as-is, `None` as `done`, and other values as JSON; exceptions report a tool error to the agent without stopping the turn. In `cli` mode, strings print as-is, `None` prints nothing, and other values print as JSON; raising `SystemExit` uses its exit code, other exceptions exit with `1`, and arguments the options refuse exit with `2`.

## Errors

Guide: [Context, errors and cleanup](../builder/context.md).

All flow exceptions inherit from `FlowException` and take a single message argument. Exceptions from child flows propagate unwrapped. Classes also inherit from matching Python builtins where applicable.

### Runtime errors

| Class | Base | Raised when |
| --- | --- | --- |
| `FlowException` | `Exception` | Base class for all flow API exceptions. |
| `FlowRuntimeError` | `FlowException` | Base class for runtime refusals and limit violations. |
| `FlowNotFound` | `FlowRuntimeError` | `load` could not find the target flow. |
| `FlowRefError` | `FlowRuntimeError`, `ValueError` | `load` received an invalid ref, or a relative ref outside a flow. |
| `FlowDefinitionError` | `FlowRuntimeError` | A flow definition is invalid. |
| `FlowLoadConflict` | `FlowRuntimeError` | `load` would overwrite a module already imported by another flow in the run. |
| `RequirementError` | `FlowRuntimeError` | Supplied agents or environments do not meet role declarations (raised before execution). |
| `MissingRole` | `RequirementError` | A required role was not supplied. |
| `CapabilityMissing` | `RequirementError` | A supplied agent or environment lacks a declared mixin. |
| `PermissionTooNarrow` | `RequirementError` | A supplied agent has a narrower `Permission` than the role declares. |
| `ResourceUnmet` | `RequirementError` | An environment has fewer CPUs, GPUs, or memory than declared. |
| `HarnessMismatch` | `RequirementError` | An agent's harness does not match its harness-typed role. |
| `CapabilityNotGranted` | `FlowRuntimeError` | The flow used a capability its role did not declare. |
| `ParamsError` | `FlowRuntimeError`, `ValueError` | Parameters failed validation against the `FlowParams` subclass. |
| `FlowDepthExceeded` | `FlowRuntimeError`, `RecursionError` | Nested flow calls exceeded the maximum depth. |
| `BudgetExceeded` | `FlowRuntimeError` | A turn or flow budget was exhausted. Once a flow's budget is spent, every later turn raises again. `own` is `True` if only the turn's own `budget` expired, allowing the flow to continue. |
| `DurationExceeded` | `BudgetExceeded`, `TimeoutError` | Budget `duration` elapsed. |
| `CostExceeded` | `BudgetExceeded` | Budget `cost` was spent. |
| `OutputTokensExceeded` | `BudgetExceeded` | Budget `output_tokens` were spent. |
| `CostUnknown` | `FlowRuntimeError` | Under [strict cost caps](../user/budgets.md#strict), a turn under a finite `cost` limit spent what cannot be counted: not known, or, unless `strict_cost_caps` is `"accounted"`, accounted rather than exact. The turn stopped at once; every later turn under that limit raises it too. An epic whose own budget's `cost` is finite ends refused. |
| `FlowCancelled` | `FlowRuntimeError` | The run was cancelled externally. |
| `StateNotSerializable` | `FlowRuntimeError`, `TypeError` | A value assigned to `FlowState` is not JSON-serializable. |
| `OutworlderAway` | `FlowRuntimeError` | The outworlder is away and the prompt has no default answer. |

### Harness errors

| Class | Base | Raised when |
| --- | --- | --- |
| `HarnessError` | `FlowException` | Base class for coding agent CLI failures. |
| `HarnessNotInstalled` | `HarnessError` | The CLI or its SDK is missing on the machine it is to run on. |
| `HarnessContended` | `HarnessError` | Concurrent turns collided on the CLI's local state store. |
| `HarnessThrottled` | `HarnessError` | The provider rate-limited the request or exhausted quota. |
| `HarnessRefused` | `HarnessError` | Credentials are missing, expired, or revoked. |
| `ModelUnavailable` | `HarnessError` | The requested model does not exist, is retired, or is not available to the account. |
| `HarnessMissing` | `HarnessError` | The CLI process failed to start. |
| `HarnessSandboxed` | `HarnessError` | The CLI could not set up its sandbox, or the role's permission cannot be fenced where the CLI runs. |
| `HarnessKilled` | `HarnessError` | The CLI process died mid-turn. |
| `HarnessDropped` | `HarnessError` | Connection to the CLI or provider dropped mid-turn. |
| `HarnessUnrecoverable` | `HarnessError` | The turn failed with a non-retryable error. |
| `OutputSchemaError` | `HarnessError`, `ValueError` | The agent's output did not match `output_schema`. |
| `SessionError` | `HarnessError` | The session is invalid, ended, or misused. |
| `UnsupportedOperation` | `HarnessError` | The harness does not support the requested operation. |

### Environment errors

| Class | Base | Raised when |
| --- | --- | --- |
| `EnvError` | `FlowException` | Base class for environment failures. |
| `EnvCommandFailed` | `EnvError` | A command run with `check=True` exited with another status than 0. Its `returncode`, `stdout` and `stderr` are attributes. |
| `EnvUnavailable` | `EnvError` | The machine is unreachable or `workdir` is missing. |
| `EnvConnectionError` | `EnvError`, `ConnectionError` | Connection to a remote environment failed or dropped. |
| `EnvCommandTimeout` | `EnvError`, `TimeoutError` | `exec` exceeded `timeout` and was killed. Partial output is on `stdout` and `stderr`. |
| `EnvFileNotFound` | `EnvError`, `FileNotFoundError` | `read` target does not exist. |
| `EnvPermissionDenied` | `EnvError`, `PermissionError` | The environment refused a read, a write or a command, or a relative path led out of the workspace. |
| `WorktreeError` | `EnvError` | `derive_worktree` failed (not a git repo, bad ref, or target directory exists). |
| `TempCloneBusy` | `EnvError` | `derive_temp_clone` was called with an `id` already in use. |
| `ScratchError` | `EnvError` | Creating or removing a scratch directory failed. |
| `RewindError` | `EnvError` | `snapshot` or `rewind` failed, or `rewind` was refused as a session of another epic or chat has a turn open in the working tree. |
