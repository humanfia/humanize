# Behavior Specification: envdriver

## Purpose

Provide the `hmz.envdrivers` Python API (`protocol/envdriver/sdk/hmz/envdrivers/**/*.pyi`), the `hmz.toml` manifest schema (`protocol/envdriver/schemas/env-driver.schema.json`), and the `hmz-envdriver-bridge` CLI contract (`protocol/envdriver/hmz-envdriver-bridge.1.scd`) for authoring and bridging custom environment drivers.

## Out of Scope

- `OOS-001`: Exposing undocumented public symbols in `hmz.envdrivers` absent from `protocol/envdriver/sdk/hmz/envdrivers/`.
- `OOS-002`: Importing untrusted workspace env drivers automatically without explicit user installation.
- `OOS-003`: Performing outbound side effects outside `protocol/envdriver/effects.yaml`.

## Requirements

### Requirement: REQ-ENVDRV-001 Public stub parity for hmz.envdrivers

The `hmz.envdrivers` package SHALL match every public symbol, class, and function signature declared in `protocol/envdriver/sdk/hmz/envdrivers/__init__.pyi` and `sharing.pyi`.

#### Scenario: Verifying hmz.envdrivers runtime against stubs
- **GIVEN** the installed `hmz.envdrivers` package and `protocol/envdriver/sdk/hmz/`
- **WHEN** `mypy.stubtest hmz.envdrivers` runs against `protocol/envdriver/sdk`
- **THEN** `stubtest` exits with status `0`

### Requirement: REQ-ENVDRV-002 Env driver manifest schema validation

IF an env driver `hmz.toml` manifest fails validation against `protocol/envdriver/schemas/env-driver.schema.json`, THEN the driver loader SHALL reject the manifest before importing driver code.

#### Scenario: Rejecting malformed env driver manifest
- **GIVEN** an env driver directory containing a `hmz.toml` that omits required fields from `env-driver.schema.json`
- **WHEN** the driver manifest is validated
- **THEN** validation fails with a schema error and zero driver code is imported

## Invariants

### Invariant: INV-ENVDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The env driver discovery process SHALL read `hmz.toml` manifests alone without importing or executing untrusted workspace driver code.
