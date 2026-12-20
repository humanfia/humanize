# Behavior Specification: harnessdriver

## Purpose

Provide the `hmz.harnessdrivers` Python API (`protocol/harnessdriver/sdk/hmz/harnessdrivers/**/*.pyi`) and manifest schema (`protocol/harnessdriver/schemas/harness-driver.schema.json`) for declaring, loading, and executing agent harness drivers and profiles.

## Out of Scope

- `OOS-001`: Exposing undocumented public symbols in `hmz.harnessdrivers` absent from `protocol/harnessdriver/sdk/hmz/harnessdrivers/`.
- `OOS-002`: Importing untrusted workspace harness drivers automatically during discovery without explicit installation.
- `OOS-003`: Performing outbound side effects outside `protocol/harnessdriver/effects.yaml`.

## Requirements

### Requirement: REQ-HRNDRV-001 Public stub parity for hmz.harnessdrivers

The `hmz.harnessdrivers` package SHALL match every public symbol, class, and function signature declared in `protocol/harnessdriver/sdk/hmz/harnessdrivers/__init__.pyi`, `engine.pyi`, and `profile.pyi`.

#### Scenario: Verifying hmz.harnessdrivers runtime against stubs
- **GIVEN** the installed `hmz.harnessdrivers` package and `protocol/harnessdriver/sdk/hmz/`
- **WHEN** `mypy.stubtest hmz.harnessdrivers` runs against `protocol/harnessdriver/sdk`
- **THEN** `stubtest` exits with status `0`

### Requirement: REQ-HRNDRV-002 Harness driver manifest schema validation

IF a harness driver `hmz.toml` manifest fails validation against `protocol/harnessdriver/schemas/harness-driver.schema.json`, THEN the driver loader SHALL reject the manifest before importing driver code.

#### Scenario: Rejecting malformed harness driver manifest
- **GIVEN** a harness driver directory containing a `hmz.toml` that omits required fields from `harness-driver.schema.json`
- **WHEN** the manifest is validated
- **THEN** validation fails with a schema error and zero driver code is imported

## Invariants

### Invariant: INV-HRNDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The harness driver discovery process SHALL read `hmz.toml` manifests alone without importing or executing untrusted workspace driver code.
