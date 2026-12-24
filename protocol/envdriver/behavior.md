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

### Requirement: REQ-ENVDRV-003 OpenRequest machine field with runtime input alias

The `OpenRequest` model SHALL expose `machine: str`, accept either `machine` or the legacy `runtime` alias during construction and JSON validation, and serialize the field as `machine`.

#### Scenario: Constructing and serializing OpenRequest with machine
- **GIVEN** valid `OpenRequest` field values specifying `machine="gpu-box"`
- **WHEN** `OpenRequest` is constructed and serialized via `model_dump_json()`
- **THEN** `req.machine` equals `"gpu-box"` and the serialized JSON contains `"machine": "gpu-box"` without `"runtime"`

#### Scenario: Validating legacy OpenRequest input using runtime alias
- **GIVEN** a legacy `OpenRequest` payload providing `"runtime": "gpu-box"` instead of `"machine"`
- **WHEN** `OpenRequest.model_validate` or `OpenRequest.model_validate_json` parses the payload
- **THEN** validation succeeds and `req.machine` equals `"gpu-box"`

#### Scenario: Rejecting OpenRequest missing both machine and runtime
- **GIVEN** an `OpenRequest` payload omitting both `"machine"` and `"runtime"`
- **WHEN** `OpenRequest.model_validate` validates the payload
- **THEN** validation raises `pydantic.ValidationError`

### Requirement: REQ-ENVDRV-004 Removal of Sandbox.placement_harness

The `Sandbox` model SHALL NOT declare `placement_harness` in its model fields, JSON schema, or serialized output.

#### Scenario: Inspecting Sandbox fields and JSON schema
- **GIVEN** the `hmz.envdrivers.Sandbox` model class
- **WHEN** `Sandbox.model_fields` and `Sandbox.model_json_schema()["properties"]` are inspected
- **THEN** `"placement_harness"` is absent from both

#### Scenario: Serializing a Sandbox instance
- **GIVEN** a valid `Sandbox` instance constructed without `placement_harness`
- **WHEN** `sandbox.model_dump()` and `sandbox.model_dump_json()` are called
- **THEN** `"placement_harness"` is absent from the dumped dictionary and JSON string

## Invariants

### Invariant: INV-ENVDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The env driver discovery process SHALL read `hmz.toml` manifests alone without importing or executing untrusted workspace driver code.

### Invariant: INV-ENVDRV-002 OpenRequest alias normalization and JSON round-trip
- **Category:** `idempotency`
- **Verification:** `pbt`

The `OpenRequest` model SHALL normalize any valid `machine` or `runtime` alias input into an equivalent `OpenRequest` instance whose `model_dump_json()` output round-trips through `model_validate_json()` with `machine` preserved.
