# Behavior Specification: flow

## Purpose

Provide the public `hmz.flows` Python authoring API (`protocol/flow/sdk/hmz/**/*.pyi`), the flow and ref manifest schemas (`protocol/flow/schemas/`), and the JSON-RPC 2.0 wire protocol between a flow worker process and the daemon (`protocol/flow/openrpc.json`).

## Out of Scope

- `OOS-001`: Exposing private or undocumented public symbols in `hmz.flows` absent from `protocol/flow/sdk/hmz/flows/__init__.pyi`.
- `OOS-002`: Performing filesystem, network, or subprocess side effects directly inside `hmz.flows` declarations (`protocol/flow/effects.yaml` permits none).
- `OOS-003`: Bundling first-party production flows inside Humanize; flows live in external repositories.

## Requirements

### Requirement: REQ-FLOW-001 Public stub parity for hmz.flows

The `hmz.flows` package SHALL expose every public symbol, class, function, and parameter signature declared in `protocol/flow/sdk/hmz/flows/__init__.pyi` with zero undeclared public exports.

#### Scenario: Verifying runtime exports against stubs
- **GIVEN** the installed `hmz.flows` package and `protocol/flow/sdk/hmz/flows/__init__.pyi`
- **WHEN** `mypy.stubtest hmz.flows` executes against `protocol/flow/sdk`
- **THEN** `stubtest` exits with status `0` and reports zero signature or symbol mismatches

### Requirement: REQ-FLOW-002 Flow reference manifest schema compliance

IF a `hmz.toml` flow reference manifest violates `protocol/flow/schemas/ref.schema.json`, THEN schema validation SHALL reject the manifest before execution.

#### Scenario: Rejecting an invalid ref manifest
- **GIVEN** a `hmz.toml` with `type = "ref"` missing required fields declared in `protocol/flow/schemas/ref.schema.json`
- **WHEN** the manifest is validated against `ref.schema.json`
- **THEN** validation fails with a schema error

### Requirement: REQ-FLOW-003 Agent.run harness_env parameter contract

The `Agent.run` method SHALL accept `harness_env: Env | None = None` and reject the removed `harness_runtime` keyword argument or a non-`Env` value with `TypeError`.

#### Scenario: Calling Agent.run with a valid harness_env
- **GIVEN** an epic with a handed `Agent`, `Session`, and `Env` handle
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=other_env)`
- **THEN** `Agent.run` accepts `harness_env` without raising `TypeError`

#### Scenario: Rejecting removed harness_runtime keyword or foreign value
- **GIVEN** an epic with a handed `Agent` and `Session`
- **WHEN** the flow calls `agent.run(prompt, session=session, harness_runtime=work_env)` or passes a value not handed out in the epic to `harness_env`
- **THEN** `Agent.run` raises `TypeError` before starting a turn

### Requirement: REQ-FLOW-004 Automatic harness placement when harness_env is None

WHEN `Agent.run` is called with `harness_env=None`, the flow engine SHALL run the harness in the target `work_env` if the harness CLI is installed and fenceable and hook-compatible there, or fall back to the default local harness env otherwise, refusing with `HarnessSandboxed` a session held to a permission in a `work_env` whose runtime says its machines cannot fence.

#### Scenario: Auto selects target work_env when eligible
- **GIVEN** a target `work_env` where the agent's harness CLI is installed and satisfies the session's fencing and hook requirements
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in `work_env`

#### Scenario: Auto falls back to default local harness env when target is ineligible
- **GIVEN** a target `work_env` whose runtime does not say that its machines cannot fence, and where the harness CLI is missing, unfenceable for the session permission, or incompatible with a hung hook
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in the default local harness env instead of `work_env`

#### Scenario: A runtime that says its machines cannot fence
- **GIVEN** a target `work_env` for whose runtime `env.unfenced` answers `true`, and a session of the default permission
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the turn raises `HarnessSandboxed` with a message that names the runtime and the agent, and no harness is started

### Requirement: REQ-FLOW-005 Forced harness execution in target work_env

WHEN `Agent.run` is called with `harness_env` equal to the target `work_env`, the flow engine SHALL force harness execution in `work_env` without falling back to another environment.

#### Scenario: Forced execution in work_env succeeds
- **GIVEN** a target `work_env` with the agent's harness CLI installed
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=work_env)`
- **THEN** the harness runs directly in `work_env`

#### Scenario: Forced execution in work_env fails when CLI is missing
- **GIVEN** a target `work_env` without the agent's harness CLI installed
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=work_env)`
- **THEN** `Agent.run` raises `HarnessNotInstalled` without falling back to the local harness env

### Requirement: REQ-FLOW-006 Forced harness execution in another env with env_vars propagation

WHEN `Agent.run` is called with `harness_env` set to another environment `other_env`, the flow engine SHALL execute the harness in `other_env` with `other_env`'s `env_vars` propagated while keeping all mirror files outside `other_env.workdir`.

#### Scenario: Propagating env_vars from other_env to the harness
- **GIVEN** an environment `other_env` where a variable was set via `setenv`
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=other_env)`
- **THEN** the harness process runs on `other_env`'s machine with `other_env`'s `env_vars` present in its environment

#### Scenario: Isolating mirror files from other_env.workdir
- **GIVEN** `other_env` on a different machine from `work_env` with an existing `other_env.workdir`
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=other_env)`
- **THEN** any workspace mirror is stored under the machine cache directory and zero mirror files are created inside `other_env.workdir`

### Requirement: REQ-FLOW-007 Automatic mirroring derived from Machine identity

WHEN a turn resolves `harness_env` and `work_env`, the flow engine SHALL run directly without a workspace mirror if `harness_env.machine == work_env.machine` and mirror the workspace automatically if `harness_env.machine != work_env.machine`.

#### Scenario: Same-machine execution runs without a mirror
- **GIVEN** `harness_env` and `work_env` whose `machine` handles compare equal
- **WHEN** `agent.run(prompt, session=session, env=work_env, harness_env=harness_env)` executes
- **THEN** the harness accesses `work_env.workdir` directly without creating a workspace mirror

#### Scenario: Cross-machine execution mirrors automatically
- **GIVEN** `harness_env` and `work_env` whose `machine` handles compare unequal
- **WHEN** `agent.run(prompt, session=session, env=work_env, harness_env=harness_env)` executes
- **THEN** the flow engine mirrors `work_env.workdir` automatically to `harness_env`'s machine

### Requirement: REQ-FLOW-008 Canonical Machine identity deduplication

The `Machine` protocol exposed via `Env.machine` SHALL define `__eq__` and `__hash__` by canonical `(machine_id, uid)` identity so distinct routes to the same host or container under the same `uid` compare equal.

#### Scenario: Distinct routes to the same machine and uid compare equal
- **GIVEN** two environments `env_a` and `env_b` opened via different routes that resolve to the same `(machine_id, uid)`
- **WHEN** the flow evaluates `env_a.machine == env_b.machine` and `hash(env_a.machine) == hash(env_b.machine)`
- **THEN** both comparisons evaluate to `True`

#### Scenario: Different machine_id or uid compare unequal
- **GIVEN** two environments `env_a` and `env_b` with different `machine_id` or different `uid`
- **WHEN** the flow evaluates `env_a.machine == env_b.machine`
- **THEN** the comparison evaluates to `False`

### Requirement: REQ-FLOW-009 LocalEnv redefinition as flow execution environment

The `LocalEnv` protocol SHALL represent the flow's own execution environment rather than being hardcoded to the daemon host machine.

#### Scenario: Resolving LocalEnv on a remote flow_env
- **GIVEN** an epic whose `flow_env` is bound to a remote machine
- **WHEN** the flow accesses a `LocalEnv` role or `current_env()` before entering any `with env:` block
- **THEN** `LocalEnv` resolves to the remote `flow_env` machine rather than the daemon host machine

#### Scenario: Resolving LocalEnv when running locally without override
- **GIVEN** an epic started with no remote `flow_env` override and local workspace execution
- **WHEN** the flow accesses a `LocalEnv` role
- **THEN** `LocalEnv` resolves to the epic's workspace environment on the local machine

### Requirement: REQ-FLOW-010 Flow execution environment requirements and soft defaults

WHEN a flow declares `@flow(..., env=...)` or a `LocalEnv` subclass in `EnvCollection`, the flow API SHALL preserve its declared hard requirement mixins and optional soft default preferences for `flow_env`, environment roles, and agent roles.

#### Scenario: Declaring hard requirements via @flow env parameter
- **GIVEN** a flow decorated with `@flow(env=GpuFlowEnv)` where `GpuFlowEnv` subclasses `LocalEnv` and `GPUEnvMixin`
- **WHEN** the flow is inspected via `Flow.expected_flow_env`
- **THEN** `Flow.expected_flow_env` returns `GpuFlowEnv` with its `GPUEnvMixin` requirement preserved

#### Scenario: Declaring optional soft default preferences on role types
- **GIVEN** a flow whose `LocalEnv`, `Env`, or `Agent` role subclasses declare optional soft default preferences
- **WHEN** the flow is loaded and described
- **THEN** the declared soft default preferences are preserved without raising `FlowDefinitionError`

#### Scenario: Rejecting duplicate flow execution environment declarations
- **GIVEN** a flow that declares conflicting execution environment types via both `@flow(..., env=...)` and an incompatible `LocalEnv` declaration
- **WHEN** the flow is decorated or loaded
- **THEN** the flow API raises `FlowDefinitionError`

### Requirement: REQ-FLOW-011 Subflow flow_env inheritance and explicit override

WHEN a flow invokes a subflow via `Flow.__call__`, the flow engine SHALL inherit the caller's `flow_env` if `flow_env` is `None` and satisfies the subflow's hard requirements, or run the subflow in the caller-provided `flow_env` override.

#### Scenario: Subflow inherits caller flow_env by default
- **GIVEN** a caller flow running in `caller_flow_env` and a subflow whose hard requirements are satisfied by `caller_flow_env`
- **WHEN** the caller invokes `await subflow(task, agents=..., envs=..., params=...)` without `flow_env`
- **THEN** the subflow executes in `caller_flow_env`

#### Scenario: Subflow uses explicit caller-provided flow_env override
- **GIVEN** a caller flow with a handed environment `other_env` that satisfies a subflow's hard requirements
- **WHEN** the caller invokes `await subflow(task, agents=..., envs=..., params=..., flow_env=other_env)`
- **THEN** the subflow executes in `other_env`

#### Scenario: Subflow rejects incompatible explicit flow_env override
- **GIVEN** a subflow declaring `GPUEnvMixin` and a handed `other_env` lacking GPUs
- **WHEN** the caller invokes `await subflow(task, agents=..., envs=..., params=..., flow_env=other_env)`
- **THEN** `Flow.__call__` raises `ResourceUnmet` before running any code of the subflow

#### Scenario: Subflow rejects foreign non-epic flow_env value
- **GIVEN** an object not handed out as an `Env` in the current epic
- **WHEN** the caller passes that object as `flow_env` to `Flow.__call__`
- **THEN** `Flow.__call__` raises `TypeError` before running the subflow

### Requirement: REQ-FLOW-012 Flow manifest schema validation

IF a `hmz.toml` with `type = "flow"` fails validation against `protocol/flow/schemas/flow.schema.json`, THEN the loader SHALL reject it before starting any worker process.

#### Scenario: Format 0 flow
- **GIVEN** a flow directory whose `hmz.toml` has `format = "0"`, `type`, `id`, `name`, one entry with a `function`, and no `[exec]`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Format 0 entry without a function
- **GIVEN** a `format = "0"` manifest whose only entry has no `function`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Format 1 flow without a command
- **GIVEN** a `format = "1"` manifest without `[exec].command`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Unknown format
- **GIVEN** a manifest with `format = "2"`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Unknown key
- **GIVEN** a valid manifest of either format with an additional key `later`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Dependencies
- **GIVEN** a valid manifest with `dependencies = ["httpx>=0.28", "dep @ git+https://example.com/dep@v1"]`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Dependency that is no requirement
- **GIVEN** a manifest whose `dependencies` hold `--index-url=https://example.com`, `./dep`, `dep @ file:///srv/dep` or `dep @ https://example.com/${HOME}/dep.whl`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

### Requirement: REQ-FLOW-013 Flow worker process and its one channel

WHEN the daemon describes or runs a flow, it SHALL do so through a flow worker process that speaks `protocol/flow/openrpc.json` only over the socket named by `HMZ_FLOW_CALLBACK`: hmz's Python worker for `format = "0"`, `[exec].command` for `format = "1"`.

#### Scenario: Format 0 flow
- **GIVEN** an installed format 0 flow that imports, beyond the standard library, only `hmz.flows` and what its `dependencies` name
- **WHEN** an epic of it starts
- **THEN** `python -Pm hmz.flows.worker` is started, takes `flow.run`, and no module of the flow is imported by the daemon

#### Scenario: Format 1 flow
- **GIVEN** an installed format 1 flow
- **WHEN** an epic of it starts
- **THEN** its `[exec].command` is started in the flow's directory and takes `flow.run`

#### Scenario: Worker on another machine
- **GIVEN** a flow whose `flow_env` is another machine
- **WHEN** an epic of it starts
- **THEN** the worker there exchanges its lines with a socket of coganchor's on that machine, and opens no connection to `hmz-daemon`

#### Scenario: Worker on this machine
- **GIVEN** a flow whose `flow_env` is the machine of the daemon
- **WHEN** an epic of it starts
- **THEN** the worker exchanges the same lines with a socket of coganchor's on this machine, and opens no connection to `hmz-daemon`

#### Scenario: Worker that prints
- **GIVEN** a flow that calls `print("hello")`
- **WHEN** it runs
- **THEN** `hello` is written to the worker's log and no message of the protocol is affected

#### Scenario: Describing a flow
- **WHEN** a worker takes `flow.describe` naming one entry
- **THEN** it answers the `FlowSpec` of that entry, with the JSON Schema of its params and all its roles

#### Scenario: Worker that dies
- **GIVEN** a flow under way
- **WHEN** its worker exits before answering `flow.run`
- **THEN** the epic ends as failed, its harnesses are stopped, and what its calls derived and acquired is released as `call.end` does

### Requirement: REQ-FLOW-014 Connections to the callback socket

WHEN a flow worker opens a connection to the socket named by `HMZ_FLOW_CALLBACK`, it SHALL send `callback.hello` with the token as the first line and then hold at most one unanswered call on that connection.

#### Scenario: Two turns at once
- **GIVEN** a flow awaiting two `agent.run` calls together
- **WHEN** both are under way
- **THEN** each is on a connection of its own, and `worker.take` is on a third

#### Scenario: Wrong token
- **GIVEN** a worker holding a token that is not its socket's
- **WHEN** it sends `callback.hello`
- **THEN** the connection is closed without a byte

#### Scenario: Connection lost under a call
- **GIVEN** an `env.exec` that has been sent and not answered
- **WHEN** its connection closes
- **THEN** the call raises `FlowRuntimeError` in the flow and is not sent again

### Requirement: REQ-FLOW-015 Calls from the daemon

WHEN the daemon has a call for a flow worker, it SHALL hand that call out once, as an item of a `worker.take` answer.

#### Scenario: Running a flow
- **GIVEN** a worker with a `worker.take` under way
- **WHEN** the epic starts
- **THEN** that `worker.take` is answered with one `flow.run`
- **AND** the worker answers it with one `worker.done` carrying the same id

#### Scenario: Nothing to do
- **WHEN** `worker.take` is called with `wait` 25 and no call arrives for 25 seconds
- **THEN** it is answered `{"calls": [], "stop": false}`

#### Scenario: Unknown protocol
- **WHEN** the first `worker.take` carries `protocol` `"2"`
- **THEN** it is answered with error 426 and `data.kind` `ProtocolMismatch`, and the epic does not start

### Requirement: REQ-FLOW-016 End of a flow worker

WHEN `worker.take` answers `stop` true, the flow worker SHALL exit with status 0.

#### Scenario: Epic over
- **GIVEN** a worker whose `flow.run` has been answered
- **WHEN** its `worker.take` is answered `{"calls": [], "stop": true}`
- **THEN** the process exits with status 0 and none of its connections stays open

#### Scenario: Calls still under way
- **GIVEN** a `hook.fire` handed out and not answered
- **WHEN** the daemon is to stop the worker
- **THEN** `stop` stays false until that `hook.fire` is answered

#### Scenario: Daemon gone
- **GIVEN** a flow under way
- **WHEN** the connection of `worker.take` closes before `stop`
- **THEN** the worker cancels the flow and exits with a status other than 0

### Requirement: REQ-FLOW-017 Cancelled calls

WHEN the caller of an unanswered call sends `rpc.cancel` with its id, the callee SHALL stop the work and answer that id once, with error `-32800` or, where the work was done already, with its result.

#### Scenario: Flow gives up a turn
- **GIVEN** a flow whose task awaiting `agent.run` is cancelled
- **WHEN** the worker sends `rpc.cancel` on another connection
- **THEN** the harness is interrupted, the `agent.run` is answered with error `-32800`, and the task ends with `asyncio.CancelledError`

#### Scenario: Epic stopped
- **GIVEN** a flow under way
- **WHEN** `worker.take` hands out `rpc.cancel` naming the `flow.run`
- **THEN** the worker cancels the flow, ends its calls with `call.end`, and answers `worker.done` with error `-32800`

#### Scenario: Pool request given up
- **WHEN** a waiting `pool.acquire` is cancelled
- **THEN** it leaves no environment up and frees what it counted against the caps

#### Scenario: Answered already
- **WHEN** `rpc.cancel` names an id already answered
- **THEN** nothing is sent and nothing changes, and no later call has that id

#### Scenario: Cancel that arrives first
- **GIVEN** an `agent.run` and the `rpc.cancel` naming it, on two connections
- **WHEN** the daemon reads the `rpc.cancel` first
- **THEN** the `agent.run` is answered with error `-32800` as it arrives, and no turn is taken

#### Scenario: Result that crosses the cancel
- **GIVEN** a `pool.acquire` answered with an environment as its `rpc.cancel` is sent
- **WHEN** the worker reads that answer
- **THEN** it sends `env.release` for the environment, and the flow sees `asyncio.CancelledError`

#### Scenario: End of a call given up
- **GIVEN** a `call.end` waiting for a temporary copy to be removed
- **WHEN** it is cancelled
- **THEN** it is answered, and the copy is removed all the same

### Requirement: REQ-FLOW-018 Payloads over the line limit

IF a message to or from a flow worker would exceed 65536 bytes, THEN its sender SHALL replace strings or JSON values in it by `$blob` references until it fits.

#### Scenario: Long prompt
- **GIVEN** a prompt of 1 MiB
- **WHEN** the flow calls `agent.run`
- **THEN** the worker sends it with `blob.create` and `blob.write`, and the harness is given the prompt byte for byte

#### Scenario: Large file
- **GIVEN** a file of 200 MiB
- **WHEN** the flow awaits `env.read`
- **THEN** the answer names a blob, and `Env.read` returns the file's bytes

#### Scenario: Incomplete blob
- **GIVEN** a blob made with `size` 100000 of which 45056 bytes were written
- **WHEN** a call names it
- **THEN** the call is answered with error 409 and `data.kind` `Conflict`, and does nothing

### Requirement: REQ-FLOW-019 Errors rebuilt as their class

IF a call of a flow worker is answered with an error, THEN the worker SHALL raise the exception class `data.kind` names, with the error's message and that class's fields.

#### Scenario: Budget of one turn spent
- **WHEN** `agent.run` is answered with `data` `{"kind": "CostExceeded", "own": true}`
- **THEN** `Agent.run` raises `hmz.flows.CostExceeded` whose `own` is `True`

#### Scenario: What a command wrote before its time was up
- **WHEN** `env.exec` is answered with `data` `{"kind": "EnvCommandTimeout", "stdout": "1\n", "stderr": ""}`
- **THEN** the `EnvCommandTimeout` raised has `stdout` `"1\n"` and `stderr` `""`

#### Scenario: Exception derived from one of hmz.flows
- **GIVEN** a flow raising its own `class Stuck(HarnessError)`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `HarnessError` and the message is that of the exception

#### Scenario: Built-in base class
- **WHEN** `env.read` is answered with `data.kind` `EnvFileNotFound`
- **THEN** the exception raised is caught by `except FileNotFoundError`

#### Scenario: The flow's own exception
- **GIVEN** a `STOP` hook raising an exception class of the flow's
- **WHEN** `hook.fire` answers `data` `{"kind": "Raised", "raised": "7"}`
- **THEN** `agent.run` is answered with the same `raised`, and `Agent.run` raises the very object the hook raised

### Requirement: REQ-FLOW-020 Subflows run in their caller's worker

WHEN a flow calls a flow it loaded, the worker SHALL run the callee's function in its own process and pass its return value or exception to the caller unchanged.

#### Scenario: Value that is not JSON
- **GIVEN** a subflow returning an object of a class of its own
- **WHEN** the caller awaits it
- **THEN** the caller receives that object

#### Scenario: Subflow of format 1
- **GIVEN** a format 1 flow whose entry `main` has a `function`
- **WHEN** a Python flow loads `other:main` and calls it
- **THEN** the function runs in the caller's worker and `[exec].command` is not started

#### Scenario: Flow in a repository
- **GIVEN** a flow whose module loads `git+https://example.com/flows#check` and calls it only on failure
- **WHEN** the flow succeeds
- **THEN** no `flow.resolve` is sent for it and nothing is fetched

#### Scenario: Entry without a function
- **GIVEN** a format 1 flow whose entry `main` has no `function`
- **WHEN** a Python flow loads `other:main`
- **THEN** `load` raises `FlowDefinitionError`

### Requirement: REQ-FLOW-021 A flow call begins before its callee's code

WHEN a flow call starts, the worker SHALL await `call.begin` before running any code of the callee's function.

#### Scenario: Requirement not met
- **GIVEN** a callee whose env role declares `GitEnvMixin`, and an environment without it
- **WHEN** the caller calls it
- **THEN** `call.begin` is answered with `data.kind` `CapabilityMissing`, no code of the callee runs, and nothing is spent

#### Scenario: Too deep
- **GIVEN** 64 flow calls nested in each other
- **WHEN** the innermost calls another flow
- **THEN** `call.begin` is answered with `data.kind` `FlowDepthExceeded`

### Requirement: REQ-FLOW-022 Digest of a flow call

WHEN a flow worker begins a call another flow made, it SHALL send as `digest` the lowercase hex BLAKE2b of 16 bytes over the UTF-8 of the callee's ref, the task and one line per role given or filled, joined by NUL, then a NUL, then the params as their model writes them in JSON. The lines are those `call.begin` states in `protocol/flow/openrpc.json`.

#### Scenario: Epic journaled before this change
- **GIVEN** an epic of a resumable flow journaled by hmz at 3c92922b0
- **WHEN** it is resumed and makes the same nested calls
- **THEN** each nested call sends the digest its journal holds, and `call.begin` answers `resumed` true

#### Scenario: Lines of the roles
- **GIVEN** an agent role `coder` and an env role `repo`
- **WHEN** the digest is computed
- **THEN** `coder=claude@main/opus:high|{"preset":"workspace-write","network":true,"granular":[["docs","read"]]}|review,lint` precedes `repo=<chain>`, and roles of a kind are in order of their names

#### Scenario: Top call
- **WHEN** the worker begins the top call
- **THEN** `call.begin` has no `digest`, and `resumed` is true where the epic is a resumed one

### Requirement: REQ-FLOW-023 Durable state

WHEN `state.set` or `state.delete` is answered, the daemon SHALL have written that change to the epic's journal on disk.

#### Scenario: Daemon killed after a write
- **GIVEN** a flow whose `ctx.state["n"] = 3` has returned
- **WHEN** the daemon is killed and the epic resumed
- **THEN** `call.begin` answers `state` `{"n": "3"}`

#### Scenario: Journal that cannot be written
- **GIVEN** a full disk
- **WHEN** the flow sets a key
- **THEN** `state.set` is answered with `data.kind` `FlowRuntimeError`, and the assignment raises it

#### Scenario: Value that is not JSON
- **WHEN** the flow sets a key to a `set`
- **THEN** the assignment raises `StateNotSerializable` and no `state.set` is sent

### Requirement: REQ-FLOW-024 Members that are no coroutine

WHEN the daemon receives a method marked `x-sync` in `protocol/flow/openrpc.json`, it SHALL answer it without waiting for the answer of any call to that worker.

#### Scenario: Usage read inside a hook
- **GIVEN** a hook that reads `params.ctx.usage`
- **WHEN** `call.status` is sent while that `hook.fire` is unanswered
- **THEN** `call.status` is answered and the hook goes on

### Requirement: REQ-FLOW-025 Hooks

WHEN a moment a hook hangs on is reached, the daemon SHALL send `hook.fire` and hold that moment until it is answered, for at most 900 seconds where the moment is `pre_tool_use`, `permission_request`, `notification`, `subagent_start` or `subagent_stop`.

#### Scenario: Tool refused
- **GIVEN** a `PRE_TOOL_USE` hook that blocks with `reason` `"no"`, on a harness serving `BlockingPreToolUseHookAgentMixin`
- **WHEN** the agent reaches for a tool
- **THEN** the tool does not run and the agent is told `no`

#### Scenario: Hook that does not return
- **GIVEN** a `PRE_TOOL_USE` hook that has run for 900 seconds
- **WHEN** the time is up
- **THEN** the daemon sends `rpc.cancel` for it and goes on as if no hook were hung

#### Scenario: Slow check as a turn ends
- **GIVEN** a `STOP` hook that runs a test suite for 40 minutes and then blocks
- **WHEN** the agent stops
- **THEN** the turn waits those 40 minutes and goes on with the hook's `reason`

#### Scenario: Moment without a hook
- **GIVEN** an agent for which `agent.hook` never said `notification`
- **WHEN** its harness notifies
- **THEN** no `hook.fire` is sent

### Requirement: REQ-FLOW-026 Reflective tools

WHEN an agent uses a reflective tool of its role, the daemon SHALL have the worker run it, by `tool.call` for an `mcp` tool and by `cli.run` for a `cli` one, and give the agent the answer.

#### Scenario: Tool that raises
- **GIVEN** an `mcp` tool raising `ValueError("no such row")`
- **WHEN** the agent calls it
- **THEN** `tool.call` answers `{"text": "ValueError: no such row", "failed": true}`, and the turn goes on

#### Scenario: Command line refused
- **WHEN** a `cli` tool is run with an option it does not take
- **THEN** `cli.run` answers `code` 2 with usage and an error in `err`, and the program exits 2

### Requirement: REQ-FLOW-027 Params checked by the flow's own model

WHEN `flow.params` is called, the worker SHALL validate the params with the entry's `FlowParams` model and answer them as that model writes them.

#### Scenario: Number given as text
- **GIVEN** a model with a field `rounds: list[int]`
- **WHEN** `flow.params` is called with `{"rounds": "[1, 2]"}`
- **THEN** it answers `{"params": {"rounds": [1, 2]}}`

#### Scenario: Secret in the params
- **GIVEN** a model with a field `key: SecretStr`
- **WHEN** an epic is started with `{"key": "abc"}`
- **THEN** `flow.run` carries `{"key": "abc"}` and not the masked text `flow.params` answers

#### Scenario: Undeclared key
- **WHEN** `flow.params` is called with a key the model does not declare
- **THEN** it is answered with `data.kind` `ParamsError`, whose `errors` hold the path and the message of that key

### Requirement: REQ-FLOW-028 Answers of a person checked by the flow's own model

WHEN a person answers an `outworlder.run` that has an `output_schema`, the daemon SHALL take the answer only once `answer.check` finds no errors in it.

#### Scenario: Answer that does not fit
- **GIVEN** an ask whose model has a validator refusing negative numbers
- **WHEN** a person answers `{"n": -1}`
- **THEN** the answer is refused to that person with the path and message of the error, and the ask stays open

#### Scenario: Nobody there
- **GIVEN** an away outworlder and a schema with a field without a default
- **WHEN** the flow calls `Outworlder.run`
- **THEN** `outworlder.run` answers `{"away": true}` and the worker raises `OutworlderAway`

### Requirement: REQ-FLOW-029 Deadline of a flow call

WHEN the `duration` of a flow call's budget has passed, the daemon SHALL send `call.expire` for that call, unless a call around it has a deadline that is no later.

#### Scenario: Subflow over time
- **GIVEN** a subflow called with a budget of 60 seconds, awaiting `asyncio.sleep`
- **WHEN** 60 seconds have passed
- **THEN** the worker cancels it and its caller sees `DurationExceeded`

#### Scenario: Turn under way
- **GIVEN** the same subflow in a turn, with `graceful` true
- **WHEN** 60 seconds have passed
- **THEN** `call.expire` is sent once no turn under that subflow is under way

#### Scenario: Deadline that arrives first
- **GIVEN** a `call.begin` whose answer the worker has not read
- **WHEN** `worker.take` hands out the `call.expire` of that call
- **THEN** the worker keeps it, and cancels the call as the answer of `call.begin` is read

#### Scenario: Deadline of a call that has ended
- **WHEN** `call.expire` names a call whose function has returned
- **THEN** nothing is cancelled and its value reaches the caller

### Requirement: REQ-FLOW-030 End of a flow call

WHEN a flow call and every call under it have ended, the daemon SHALL close the call's sessions, release what it acquired and remove its temporary copies and scratch directories, save those a resumable epic keeps, and only then, or once 30 seconds have passed, answer the last `call.end` of them.

#### Scenario: Hook at the end
- **GIVEN** an agent with a `SESSION_END` hook and one session
- **WHEN** the call ends
- **THEN** `hook.fire` for `session_end` is answered before `call.end` is

#### Scenario: Subflow that goes on after its caller
- **GIVEN** a flow that returns while a subflow it started as a task still works in a temporary copy of the flow's
- **WHEN** the flow's `call.end` is received
- **THEN** it is answered with the copy still there, and the copy is removed as the subflow's `call.end` is received

#### Scenario: Slow release
- **GIVEN** a container that takes 50 seconds to go
- **WHEN** the call that acquired it ends
- **THEN** `call.end` is answered after 30 seconds, and the container goes 20 seconds later

#### Scenario: Handle used after the end
- **GIVEN** an environment handed to a call that has ended
- **WHEN** `env.exec` names it
- **THEN** it is answered with `data.kind` `FlowCancelled`

#### Scenario: Subflow its caller cancelled
- **GIVEN** a flow that cancels the task in which it called another
- **WHEN** the called flow ends by that and `call.end` is received with `ok` false and `cause` `cancelled`
- **THEN** its record says it ended `stopped`

#### Scenario: Subflow that fails after its budget ran out
- **GIVEN** a subflow that catches `CostExceeded` and then raises an error of its own
- **WHEN** `call.end` is received with `ok` false and `cause` `raised`
- **THEN** its record says it ended `failed`

### Requirement: REQ-FLOW-031 Profile of a flow

WHERE `flow.run` carries `profile` true, the worker SHALL sample the run and send the samples with `profile.write` before answering `flow.run`.

#### Scenario: Profile asked for
- **GIVEN** the setting `profile_flow` is on
- **WHEN** a flow ends, by returning or by raising
- **THEN** one `profile.write` precedes the `worker.done` of its `flow.run`

#### Scenario: Profile not asked for
- **WHEN** `flow.run` carries `profile` false
- **THEN** no `profile.write` is sent and the run is not sampled

#### Scenario: Profile that cannot be kept
- **WHEN** `profile.write` is answered with an error
- **THEN** `flow.run` is answered as it would have been without a profile

### Requirement: REQ-FLOW-032 Tasks a flow leaves behind

WHEN the function of the top call has ended, the worker SHALL cancel every task the flow started that is still running, and wait for them for at most 30 seconds, before answering `flow.run`.

#### Scenario: State written on the way out
- **GIVEN** a resumable flow that returned and left a task whose `finally` sets `ctx.state["done"] = True`
- **WHEN** the worker cancels that task
- **THEN** `state.set` is taken although its call has ended, and `flow.run` is answered after it

#### Scenario: Task that does not end
- **GIVEN** a task that catches every cancel
- **WHEN** 30 seconds have passed
- **THEN** `flow.run` is answered, and each later call of that task is answered with `data.kind` `FlowCancelled`

### Requirement: REQ-FLOW-033 Prompt for a turn that has ended

IF no turn of the session is under way when `agent.steer` is received, THEN the daemon SHALL answer it with `data.kind` `SessionError` and give its prompt to no later turn.

#### Scenario: Turn ends first
- **GIVEN** a turn whose last message has been taken
- **WHEN** `agent.steer` for its session is received
- **THEN** `Agent.steer` raises `SessionError`, and the next `agent.run` of that session has its own prompt alone

#### Scenario: Turn takes it
- **GIVEN** a turn under way that is not cancelled and spends no budget out
- **WHEN** `agent.steer` with `queued` true is answered without an error
- **THEN** the harness is given the prompt before that `agent.run` is answered

### Requirement: REQ-FLOW-034 Refusal a flow ends by

IF a flow ends by an exception that is an `hmz.sdk.Refused`, THEN the flow worker SHALL answer `flow.run` with an error whose `data.refused` names the class of `hmz.flows` outside `BudgetExceeded` it was raised from, or is empty where there is none.

#### Scenario: A refusal that is a spent budget too
- **GIVEN** a flow raising its own `class Stop(Refused, CostExceeded)`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `CostExceeded` and `data.refused` is empty
- **AND** the epic ends `refused` with an empty `error`

#### Scenario: A refusal raised from a throttled harness
- **GIVEN** a flow that runs `raise Refused("try again later") from HarnessThrottled("busy")`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `Raised` and `data.refused` is `HarnessThrottled`
- **AND** the epic ends `refused` with the `error` `HarnessThrottled`

#### Scenario: A refusal raised from a spent budget
- **GIVEN** a flow that runs `raise Refused("declined") from CostExceeded("over")`
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is empty

#### Scenario: A worker that does not say it
- **GIVEN** a flow worker that answers `flow.run` with `data` `{"kind": "CostExceeded", "own": false}`
- **WHEN** the epic ends
- **THEN** it ends `budget` with the `error` `CostExceeded`, as it did before

#### Scenario: A refusal raised from a command that failed
- **GIVEN** a flow that runs `raise Refused("no tests") from failed`, `failed` being the `EnvCommandFailed` of a command that exited with 3
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is `EnvCommandFailed` and `data.returncode` is `3`

### Requirement: REQ-FLOW-035 Loading a flow in a script

WHEN code that no flow worker runs calls `load` with a ref other than `:KEY`, the `hmz.flows` package SHALL answer a `Flow` that holds that ref, a path made absolute, without asking a daemon or looking for the flow.

#### Scenario: A loaded flow is run
- **GIVEN** a script in a workspace whose `.hmz/flows/goal` is a flow of one entry point
- **WHEN** it runs `Hmz().run(load("@local/goal"), "win", agents={"worker": spec}, budget={"cost": 1})`
- **THEN** the daemon starts the epic that `Hmz().run("@local/goal", ...)` starts

#### Scenario: A relative path
- **GIVEN** a script that loads `./flows/goal` and then changes its working directory
- **WHEN** it hands the flow to `Hmz.run`
- **THEN** the flow run is the one at `flows/goal` below the directory it was loaded in

#### Scenario: A ref that is none
- **GIVEN** a script
- **WHEN** it calls `load("@local/")`
- **THEN** `load` raises `FlowRefError`

#### Scenario: A flow called with no run
- **GIVEN** a script that loaded `@local/goal`
- **WHEN** it awaits the flow
- **THEN** `FlowRuntimeError` is raised and no agent is started

### Requirement: REQ-FLOW-036 What a flow loaded in a script declares

WHEN a script reads what a flow it loaded declares, the `hmz.flows` package SHALL import the flow from the files of this machine that the ref names and answer from it.

#### Scenario: Params of an installed flow
- **GIVEN** a script that loaded a flow installed on this machine
- **WHEN** it reads `expected_params`
- **THEN** it gets the `FlowParams` class the flow declares

#### Scenario: Nothing of that name
- **GIVEN** a script that loaded `@local/none`, which is not there
- **WHEN** it reads `expected_params`
- **THEN** `FlowNotFound` is raised

#### Scenario: A flow of a repository
- **GIVEN** a script that loaded `git+https://example.com/flows#check`
- **WHEN** it reads `expected_params`
- **THEN** `RuntimeError` is raised, saying that only the daemon fetches it, and nothing is fetched

### Requirement: REQ-FLOW-037 Amounts of an environment's machine

WHEN a flow reads `cpu_count`, `memory`, `gpu_count` or `gpu_memory` of an environment, be it one a role was given, one derived or one acquired from a pool, the environment SHALL answer what its driver says the machine was given of it, or else what the daemon found that machine to have, whether or not its role declares that amount.

#### Scenario: Machine larger than its role asks for
- **GIVEN** a role declaring `CPUEnvMixin` with `cpu_count = 1`, filled by an environment on a machine with 64 CPUs
- **WHEN** the flow reads `cpu_count` of that environment
- **THEN** it reads 64, and `cpu_count` of the role's class still reads 1

#### Scenario: Role that asks for nothing
- **GIVEN** a role that declares none of `CPUEnvMixin`, `MemoryEnvMixin` and `GPUEnvMixin`, filled by an environment on a machine with 8 CPUs, 34359738368 bytes of memory and 2 GPUs of 25769803776 bytes
- **WHEN** the flow reads the four amounts of that environment
- **THEN** it reads 8, 34359738368, 2 and 25769803776

#### Scenario: Container with a limit
- **GIVEN** an environment whose driver answered `env.open` with `resources` of `cpu_count` 4 and nothing else, on a host with 64 CPUs where `/proc/meminfo` says 137438953472 bytes
- **WHEN** the flow reads `cpu_count` and `memory` of it
- **THEN** it reads 4 and 137438953472

#### Scenario: Directory derived from an environment
- **GIVEN** an environment on a machine with 64 CPUs
- **WHEN** the flow reads `cpu_count` of what `derive_subdir` answered of it
- **THEN** it reads 64

#### Scenario: Amount the machine does not tell
- **GIVEN** a machine without `nvidia-smi` that does not say how many CPUs or how much memory it has
- **WHEN** the flow reads the four amounts of an environment on it
- **THEN** it reads 1, 0, 0 and 0

### Requirement: REQ-FLOW-038 Dependencies of a flow

WHEN hmz's Python worker is started for a flow in an environment the daemon made, the worker SHALL be able to import what each entry of the manifest's `dependencies` installs.

#### Scenario: A flow that lists what it imports
- **GIVEN** a format 0 flow with `dependencies = ["httpx>=0.28"]` whose module imports `httpx`
- **WHEN** a worker takes `flow.describe` or `flow.run` for it
- **THEN** the module is imported and the call is answered

#### Scenario: A flow that lists the SDK
- **GIVEN** a flow with `dependencies = ["hmz-sdk"]` that raises `hmz.sdk.Refused`
- **WHEN** `flow.run` is answered
- **THEN** it is answered as REQ-FLOW-034 says

#### Scenario: A flow that does not list what it imports
- **GIVEN** a flow without `dependencies` whose module imports `hmz.sdk`
- **WHEN** a worker takes `flow.describe`
- **THEN** it answers an error of kind `FlowDefinitionError` whose message names `hmz.sdk`

### Requirement: REQ-FLOW-039 Dependencies of a loaded flow

IF a flow loads another whose `dependencies` hold an entry that the manifest of the flow its worker was started for does not hold, character for character, THEN the daemon SHALL answer `flow.resolve` with an error of kind `FlowDefinitionError` that names that entry.

#### Scenario: A caller that lists it too
- **GIVEN** a flow and one it loads, both with `dependencies = ["httpx>=0.28"]`
- **WHEN** the first calls the second
- **THEN** the second runs in the worker of the first

#### Scenario: A caller that does not
- **GIVEN** a flow without `dependencies` that loads one with `dependencies = ["httpx>=0.28"]`
- **WHEN** `load` is called
- **THEN** `FlowDefinitionError` is raised, naming `httpx>=0.28` and saying to list it in the caller's `hmz.toml`, and no module of the loaded flow is imported

### Requirement: REQ-FLOW-040 Earlier names of a role's grants

IF an agent role of a flow sets `_permission` or `_skills`, THEN the flow API SHALL refuse the flow with `FlowDefinitionError` that names the role, that attribute, and `permission` or `skills` as what to write in its place.

#### Scenario: A flow written for 0.3
- **GIVEN** a flow whose role `coder` sets `_permission = Permission()` and no `permission`
- **WHEN** the flow is loaded
- **THEN** `FlowDefinitionError` is raised, and its message holds `coder`, `_permission` and `permission`
- **AND** no epic of it starts

#### Scenario: Both names
- **GIVEN** a flow whose role sets `skills` and `_skills`
- **WHEN** the flow is loaded
- **THEN** it is refused in the same way

## Invariants

### Invariant: INV-FLOW-001 Pure zero-effect library surface
- **Category:** `security`
- **Verification:** `contract`

The `hmz.flows` authoring library SHALL perform zero filesystem, network, environment, subprocess, or observability side effects on import or declaration.

### Invariant: INV-FLOW-002 PEP 420 namespace package purity
- **Category:** `integrity`
- **Verification:** `contract`

The `hmz` namespace package root SHALL remain an implicit PEP 420 namespace package with no `__file__` and no `__all__`.

### Invariant: INV-FLOW-003 Machine identity equivalence relation
- **Category:** `integrity`
- **Verification:** `pbt`

The `Machine` equality and hash operations SHALL form a reflexive, symmetric, and transitive equivalence relation over canonical `(machine_id, uid)` pairs where equal handles yield equal hashes.

### Invariant: INV-FLOW-004 Harness env workdir non-pollution
- **Category:** `security`
- **Verification:** `contract`

WHEN `harness_env` is distinct from `work_env`, the flow engine SHALL NOT create, modify, or delete workspace mirror files inside `harness_env.workdir`.

### Invariant: INV-FLOW-005 Flow execution environment hard-requirement soundness
- **Category:** `integrity`
- **Verification:** `pbt`

The flow engine SHALL reject every main flow or subflow execution whose resolved `flow_env` violates any hard requirement mixin declared by the flow before running flow body code.

### Invariant: INV-FLOW-006 Bounded callback line size
- **Category:** `boundary`
- **Verification:** `pbt`

The flow worker and the daemon SHALL send on `HMZ_FLOW_CALLBACK` only JSON-RPC lines, requests and answers alike, of at most `65536` UTF-8 bytes including the trailing newline.

### Invariant: INV-FLOW-007 State value round trip
- **Category:** `integrity`
- **Verification:** `pbt`

The flow worker SHALL read back from a state, in the same epic and in one resuming it, a value with the same JSON text as the one set, for every JSON value, infinities and NaN included.

### Invariant: INV-FLOW-008 Every exception has a kind
- **Category:** `integrity`
- **Verification:** `contract`

The `ErrorKind` enum of `protocol/flow/openrpc.json` SHALL contain the name of every exception class `hmz.flows.__all__` exports.

### Invariant: INV-FLOW-009 Blob integrity
- **Category:** `integrity`
- **Verification:** `pbt`

The receiver of a `$blob` reference SHALL use it only as the bytes whose length and SHA-256 are the `size` and `sha256` it states.
