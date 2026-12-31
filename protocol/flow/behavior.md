# Behavior Specification: flow

## Purpose

Provide the public `hmz.flows` Python authoring API (`protocol/flow/sdk/hmz/**/*.pyi`), the flow and ref manifest schemas (`protocol/flow/schemas/`), and the JSON-RPC 2.0 wire protocol between a flow worker process and the daemon (`protocol/flow/openrpc.json`).

## Out of Scope

- `OOS-001`: Exposing private or undocumented public symbols in `hmz.flows` absent from `protocol/flow/sdk/hmz/flows/__init__.pyi`.
- `OOS-002`: Performing filesystem, network, or subprocess side effects directly inside `hmz.flows` declarations (`protocol/flow/effects.yaml` permits none).
- `OOS-003`: Bundling first-party production flows inside Humanize; flows live in external repositories.

## Requirements

### Requirement: REQ-FLOW-004 A permission that cannot be held

IF a session's permission cannot be enforced where it would work, THEN the flow engine SHALL raise `HarnessSandboxed` before it starts a harness.

#### Scenario: A runtime that says its machines cannot fence
- **GIVEN** a target `work_env` for whose runtime `env.unfenced` answers `true`, and a session of the default permission
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the turn raises `HarnessSandboxed` with a message that names the runtime and the agent, and no harness is started

### Requirement: REQ-FLOW-012 A manifest that does not fit

IF the `hmz.toml` of a flow or a ref fails its schema in `protocol/flow/schemas/`, THEN the loader SHALL reject it before it starts any process of that flow.

#### Scenario: Format 0 entry without a function
- **GIVEN** a `format = "0"` manifest whose only entry has no `function`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

### Requirement: REQ-FLOW-014 A connection that closes under a call

IF a connection closes under an unanswered call, THEN the worker SHALL raise `FlowRuntimeError` in the flow and SHALL NOT send that call again.

#### Scenario: Connection lost under a call
- **GIVEN** an `env.exec` that has been sent and not answered
- **WHEN** its connection closes
- **THEN** the call raises `FlowRuntimeError` in the flow and is not sent again

## Invariants

### Invariant: INV-FLOW-004 No mirror where the harness runs

- **Category:** `security`
- **Verification:** `contract`

WHEN `harness_env` is distinct from `work_env`, the flow engine SHALL NOT create, modify, or delete workspace mirror files inside `harness_env.workdir`.
