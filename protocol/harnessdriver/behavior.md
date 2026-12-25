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

### Requirement: REQ-HRNDRV-005 OpenCode family turn compatibility

WHEN a supported OpenCode or MiMo Code CLI runs a turn, the harness driver SHALL submit the prompt once in the selected workspace with the requested model and effort using the CLI's supported interface.

#### Scenario: Current OpenCode in a workspace
- **GIVEN** OpenCode 2.6.6 or 2.6.7 and a workspace different from the caller's directory
- **WHEN** a turn supplies a multiline prompt starting with a dash and a model with a variant
- **THEN** the CLI receives the prompt intact on stdin in that workspace and uses that model and variant
- **AND** the caller receives the session ID, the answer and the reported token usage

#### Scenario: Independent CLI capabilities
- **GIVEN** OpenCode 1.19.6 or MiMo Code 0.1.18
- **WHEN** a first turn and a subsequent turn run
- **THEN** each turn uses the installed CLI's own supported flags and account configuration
- **AND** both turns belong to the same conversation

#### Scenario: Unsupported option or failed run
- **WHEN** an explicitly requested feature cannot be represented by the installed CLI
- **THEN** the driver reports the incompatibility before submitting the prompt
- **AND** a failed run is never retried as a different CLI dialect

### Requirement: REQ-HRNDRV-006 OpenCode family permission preservation

WHEN a turn runs under an OpenCode family harness, the driver SHALL preserve its filesystem and web restrictions without delegating the turn to an unfenced background service.

#### Scenario: Restricted turn
- **GIVEN** a read-only turn with web search disabled
- **WHEN** the driver starts the CLI
- **THEN** the turn cannot edit the workspace or use the disabled web tools
- **AND** the user's configuration is unchanged

#### Scenario: Unsupported restriction
- **WHEN** the CLI cannot honor a requested restriction
- **THEN** the driver refuses the turn before submitting the prompt

### Requirement: REQ-HRNDRV-007 OpenCode family session continuity

WHEN an OpenCode family session is resumed, forked or read back, the driver SHALL preserve its identity and distinguish a missing session from an existing one.

#### Scenario: Existing session
- **GIVEN** an existing conversation in the selected account's session store
- **WHEN** a turn resumes or forks that conversation
- **THEN** a resume continues its history and a fork has a distinct ID
- **AND** recorded messages and usage can be read back without changing the store

#### Scenario: Missing session
- **WHEN** a turn asks to continue a session that does not exist
- **THEN** the driver reports the missing session without submitting the prompt or starting a new conversation

## Invariants

### Invariant: INV-HRNDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The harness driver discovery process SHALL read `hmz.toml` manifests alone without importing or executing untrusted workspace driver code.
