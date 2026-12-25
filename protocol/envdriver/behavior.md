# Behavior Specification: envdriver

## Purpose

Provide the language-agnostic `format = "1"` `hmz.toml` manifest schema (`protocol/envdriver/schemas/env-driver.schema.json`) and stdio NDJSON JSON-RPC 2.0 wire protocol (`protocol/envdriver/openrpc.json`, `protocol/envdriver/asyncapi.yaml`) for standalone environment driver processes.

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or schema fields absent from `protocol/envdriver/openrpc.json`.
- `OOS-002`: Spawning or executing untrusted workspace env drivers automatically during discovery without explicit user installation.
- `OOS-003`: Performing outbound side effects outside `protocol/envdriver/effects.yaml`.

## Requirements

### Requirement: REQ-ENVDRV-002 Env driver manifest schema validation

IF an env driver `hmz.toml` manifest fails validation against `protocol/envdriver/schemas/env-driver.schema.json` (`format = "1"`), THEN the driver loader SHALL reject the manifest before spawning any driver process.

#### Scenario: Rejecting malformed or legacy format-0 env driver manifest
- **GIVEN** an env driver directory containing a `hmz.toml` with `format = "0"` or omitting `[exec].command`
- **WHEN** the driver manifest is validated
- **THEN** validation fails with a schema error and zero processes are spawned

### Requirement: REQ-ENVDRV-003 OpenRequest machine field with runtime input alias

The `env.open` `OpenRequest` wire schema SHALL expose `machine: string`, accept either `machine` or the legacy `runtime` alias during JSON validation, and serialize the field as `machine`.

#### Scenario: Validating OpenRequest with machine field
- **GIVEN** a valid `env.open` request payload specifying `"machine": "gpu-box"`
- **WHEN** the payload is validated against `protocol/envdriver/openrpc.json`
- **THEN** validation succeeds with `machine` equal to `"gpu-box"`

#### Scenario: Accepting legacy runtime alias in OpenRequest
- **GIVEN** a legacy `OpenRequest` JSON object supplying `"runtime": "gpu-box"` without `"machine"`
- **WHEN** the env-driver normalizes the request
- **THEN** `machine` resolves to `"gpu-box"` and re-serialized output contains `"machine"` without `"runtime"`

#### Scenario: Rejecting OpenRequest missing both machine and runtime
- **GIVEN** an `OpenRequest` JSON object omitting both `"machine"` and `"runtime"`
- **WHEN** the env-driver validates the payload
- **THEN** the driver rejects the call with JSON-RPC error code `-32602`

### Requirement: REQ-ENVDRV-004 Removal of Sandbox.placement_harness

The `Sandbox` wire schema in `protocol/envdriver/openrpc.json` SHALL NOT declare `placement_harness` in its properties or serialized responses.

#### Scenario: Inspecting Sandbox schema and wire response
- **GIVEN** `protocol/envdriver/openrpc.json` and a serialized `env.open` response
- **WHEN** the `Sandbox` schema properties and response JSON object are inspected
- **THEN** `"placement_harness"` is absent from both

### Requirement: REQ-ENVDRV-005 Stdio NDJSON JSON-RPC wire protocol compliance

WHEN the daemon starts an `env-driver` process via `[exec].command`, the driver SHALL serve `driver.info`, `env.open`, `env.close`, and `env.check` (plus any declared optional capabilities) over stdin and stdout conforming to `protocol/envdriver/openrpc.json` and `protocol/envdriver/asyncapi.yaml`.

#### Scenario: Querying driver metadata and config schema
- **GIVEN** a running `format = "1"` env-driver process
- **WHEN** the daemon sends a JSON-RPC request for `driver.info`
- **THEN** the driver replies with its `id`, JSON Schema `config_schema`, and declared `capabilities` without writing non-JSON bytes to stdout

#### Scenario: Streaming progress notifications during env.open
- **GIVEN** an env-driver bringing up a sandbox in response to `env.open`
- **WHEN** progress updates occur before the sandbox is ready
- **THEN** the driver emits `env.progress` JSON-RPC notifications referencing the request id and concludes with a valid `Sandbox` response

#### Scenario: Returning structured errors for unknown methods or invalid parameters
- **GIVEN** a running env-driver process
- **WHEN** the daemon sends an undeclared method or malformed parameters
- **THEN** the driver responds with JSON-RPC error code `-32601` or `-32602` and keeps the session alive

### Requirement: REQ-ENVDRV-006 Standalone exec command for CanExec drivers

WHERE an env-driver returns `Sandbox.target` equal to `"exec"`, the driver SHALL declare `[exec].exec-command` in `hmz.toml` and propagate stdin, stdout, stderr, and exit status verbatim when invoked for a sandbox handle.

#### Scenario: Executing a command via exec-command
- **GIVEN** an env-driver declaring `[exec].exec-command` that returned `target: "exec"` and a sandbox `handle`
- **WHEN** `coganchor` invokes `[exec].exec-command` with the sandbox handle and command arguments
- **THEN** the command's stdin, stdout, stderr, and exit code pass through verbatim

## Invariants

### Invariant: INV-ENVDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The env driver discovery process SHALL read `hmz.toml` manifests alone without spawning or executing untrusted workspace driver executables.

### Invariant: INV-ENVDRV-002 OpenRequest alias normalization and JSON round-trip
- **Category:** `idempotency`
- **Verification:** `pbt`

The `OpenRequest` JSON normalizer SHALL map any valid `machine` or `runtime` alias payload into an equivalent canonical JSON representation whose round-trip serialization preserves `machine` identically.
