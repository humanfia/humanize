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

### Requirement: REQ-HRNDRV-003 Managed MiniMax Code registration

WHEN a local macOS `workspace-write` turn starts MiniMax Code from its managed npm prefix under `${HOME}/.minimax-code`, the harness driver SHALL permit the CLI to register and unregister its process in `.mcode-active/` without granting writes elsewhere in the installation.

#### Scenario: First registration and cleanup
- **GIVEN** a managed installation with no registration directory
- **WHEN** MiniMax Code 0.9.2 starts and exits normally
- **THEN** the CLI can create and remove its PID record
- **AND** writes to the executable, package tree and installation metadata remain denied

#### Scenario: Registration path is a symbolic link
- **GIVEN** `.mcode-active` points to a directory outside the allowed write roots
- **WHEN** a fenced turn is requested
- **THEN** the turn fails before prompt submission without writing to the target

### Requirement: REQ-HRNDRV-004 MiniMax Code account identity

WHEN a local macOS MiniMax Code turn starts under `workspace-write` or `danger-full-access`, the harness driver SHALL preserve the selected account's private OAuth directory identity and shared refresh lock without redirecting authentication to a symbolic link.

#### Scenario: Existing local sign-in
- **GIVEN** MiniMax Code 0.9.2 has a valid sign-in in a private directory
- **WHEN** a first turn and a subsequent turn use that account
- **THEN** both use the original account identity and refresh lock
- **AND** the user's configuration and the isolation of other sessions are preserved

#### Scenario: No sign-in
- **GIVEN** the selected account has an empty private authentication directory
- **WHEN** a turn requires a sign-in
- **THEN** the CLI reports a missing sign-in instead of a directory privacy failure
- **AND** the driver does not substitute another account

#### Scenario: Unsafe authentication path
- **GIVEN** the selected account's authentication directory is a symbolic link
- **WHEN** a turn requires that account
- **THEN** the turn fails before prompt submission without modifying the link or its target

## Invariants

### Invariant: INV-HRNDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The harness driver discovery process SHALL read `hmz.toml` manifests alone without importing or executing untrusted workspace driver code.
