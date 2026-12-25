# Behavior Specification: flow

## Purpose

Provide the public `hmz.flows` Python authoring API (`protocol/flow/sdk/hmz/**/*.pyi`) and flow reference manifest schema (`protocol/flow/schemas/ref.schema.json`) that user flows import to declare agents, steps, budgets, and outputs without performing side effects outside the declared contract.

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

WHEN `Agent.run` is called with `harness_env=None`, the flow engine SHALL run the harness in the target `work_env` if the harness CLI is installed and fenceable and hook-compatible there, or fall back to the default local harness env otherwise.

#### Scenario: Auto selects target work_env when eligible
- **GIVEN** a target `work_env` where the agent's harness CLI is installed and satisfies the session's fencing and hook requirements
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in `work_env`

#### Scenario: Auto falls back to default local harness env when target is ineligible
- **GIVEN** a target `work_env` where the harness CLI is missing, unfenceable for the session permission, or incompatible with a hung hook
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in the default local harness env instead of `work_env`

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

### Requirement: REQ-FLOW-012 Format-1 flow manifest schema validation

IF a `hmz.toml` flow manifest fails validation against `protocol/flow/schemas/flow.schema.json` (`format = "1"`), THEN the loader SHALL reject the manifest before spawning any worker process.

#### Scenario: Rejecting a legacy format-0 or incomplete flow manifest
- **GIVEN** a flow directory whose `hmz.toml` declares `format = "0"` or omits `[exec].command`
- **WHEN** the flow manifest is validated
- **THEN** validation fails with a schema error and zero worker processes are spawned

### Requirement: REQ-FLOW-013 Standalone flow worker wire protocol and callback bound

WHEN a flow worker executes `flow.describe` or `flow.run`, the worker SHALL speak `protocol/flow/openrpc.json` over its control transport while rejecting any `HMZ_FLOW_CALLBACK` control frame exceeding `65536` bytes without opening direct connections to `hmz-daemon`.

#### Scenario: Describing flow entries and placement requirements via flow.describe
- **GIVEN** a `format = "1"` flow worker started via `[exec].command`
- **WHEN** the daemon sends `flow.describe`
- **THEN** the worker returns its declared entries, JSON Schema `params`, and role hard requirements and soft defaults

#### Scenario: Rejecting an oversized control callback frame
- **GIVEN** an active flow worker connected to `HMZ_FLOW_CALLBACK`
- **WHEN** the flow attempts to send a control callback payload larger than `65536` bytes
- **THEN** the worker client refuses the frame locally with a payload-too-large error without transmitting it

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

### Invariant: INV-FLOW-006 Bounded control-plane callback frame size
- **Category:** `boundary`
- **Verification:** `pbt`

The flow worker callback transport SHALL enforce a UTF-8 byte length less than or equal to `65536` bytes including the trailing newline on every `HMZ_FLOW_CALLBACK` JSON-RPC line.
