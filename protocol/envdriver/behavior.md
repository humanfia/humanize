# Behavior Specification: envdriver

## Purpose

Provide the `hmz.toml` manifest schema, the stdio JSON-RPC 2.0 wire protocol of env-driver processes, and, for Python drivers, the `hmz.envdrivers` API (`protocol/envdriver/sdk/hmz/envdrivers/**/*.pyi`) and the `hmz-envdriver-bridge` CLI contract.

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or schema fields absent from `protocol/envdriver/openrpc.json`, or exposing public symbols in `hmz.envdrivers` absent from `protocol/envdriver/sdk/hmz/envdrivers/`.
- `OOS-002`: Spawning or executing untrusted workspace env drivers automatically during discovery without explicit user installation.
- `OOS-003`: Performing outbound side effects outside `protocol/envdriver/effects.yaml`.

## Requirements

### Requirement: REQ-ENVDRV-013 Sandbox answered after its caller gave up

IF `env.open` answers a managed sandbox after its caller sent `rpc.cancel` for it, THEN the caller SHALL call `env.close` with that sandbox.

#### Scenario: Answer and cancel crossing
- **GIVEN** an `env.open` whose successful answer is on its way
- **WHEN** the caller sends `rpc.cancel` and then reads that answer
- **THEN** it calls `env.close` with the sandbox and no environment is left on it

### Requirement: REQ-ENVDRV-016 Runs that share one machine

WHEN runs of one user open sandboxes on one saved machine of the docker or apple-container driver, the driver SHALL NOT give them together more CPUs, memory or GPUs than that machine may hand out.

#### Scenario: Two runs asking for the last GPU
- **GIVEN** a docker machine with one GPU
- **WHEN** two flow runners call `env.open` for one GPU each at the same moment
- **THEN** one is answered with a sandbox and the other with `ResourceUnmet` naming the first one's container and pid

## Invariants

### Invariant: INV-ENVDRV-001 Drivers nobody installed

- **Category:** `security`
- **Verification:** `contract`

Humanize SHALL read only the `hmz.toml` of an env driver nobody installed, and SHALL run no code of a driver whose `hmz.toml` does not fit the schema.

### Invariant: INV-ENVDRV-004 Living runs keep their sandboxes

- **Category:** `integrity`
- **Verification:** `pbt`

The `env.sweep` method SHALL NOT take down a sandbox whose labels name another user, another host, or a process that exists.
