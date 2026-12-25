# Behavior Specification: harnessdriver

## Purpose

Provide the language-agnostic `format = "1"` `hmz.toml` manifest schema (`protocol/harnessdriver/schemas/harness-driver.schema.json`) and bidirectional stdio NDJSON JSON-RPC 2.0 wire protocol (`protocol/harnessdriver/openrpc.json`, `protocol/harnessdriver/asyncapi.yaml`) for standalone agent harness driver processes.

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or fields absent from `protocol/harnessdriver/openrpc.json`.
- `OOS-002`: Spawning or executing untrusted workspace harness drivers automatically during discovery without explicit installation.
- `OOS-003`: Performing outbound side effects outside `protocol/harnessdriver/effects.yaml`.

## Requirements

### Requirement: REQ-HRNDRV-002 Harness driver manifest schema validation

IF a harness driver `hmz.toml` manifest fails validation against `protocol/harnessdriver/schemas/harness-driver.schema.json` (`format = "1"`), THEN the driver loader SHALL reject the manifest before spawning any driver process.

#### Scenario: Rejecting malformed or legacy format-0 harness driver manifest
- **GIVEN** a harness driver directory containing a `hmz.toml` with `format = "0"` or omitting `[exec].command`
- **WHEN** the manifest is validated
- **THEN** validation fails with a schema error and zero processes are spawned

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

### Requirement: REQ-HRNDRV-008 Bidirectional stdio NDJSON JSON-RPC wire protocol compliance

WHEN the daemon starts a `harness-driver` process via `[exec].command`, the driver SHALL serve `driver.describe` and all declared capability and session methods over stdin and stdout conforming to `protocol/harnessdriver/openrpc.json` and `protocol/harnessdriver/asyncapi.yaml`.

#### Scenario: Describing driver profile and capabilities
- **GIVEN** a running `format = "1"` harness-driver process
- **WHEN** the daemon sends `driver.describe`
- **THEN** the driver replies with a valid `Profile` matching its `hmz.toml` `id` and `aliases`, plus its capability flags and `agent_mixins`

#### Scenario: Streaming turn events, usage accounting, and bidirectional hooks
- **GIVEN** an open session on a running harness-driver process
- **WHEN** the daemon invokes `turn.start` with a prompt and active hooks
- **THEN** the driver executes the turn via `host.turn.*` callbacks, invokes `hook.invoke` / `tool.invoke` when triggered, streams `turn.event` and `turn.usage` notifications with `Counting` classification, and returns a final `TurnResult`

#### Scenario: Rejecting undeclared methods or invalid parameters
- **GIVEN** a running harness-driver process
- **WHEN** the daemon sends an unknown method or invalid parameter object
- **THEN** the driver replies with JSON-RPC error code `-32601` or `-32602` without terminating the session

## Invariants

### Invariant: INV-HRNDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The harness driver discovery process SHALL read `hmz.toml` manifests alone without spawning or executing untrusted workspace driver executables.

### Invariant: INV-HRNDRV-002 Monotonic attempt counting degradation
- **Category:** `ordering`
- **Verification:** `pbt`

The harness driver usage accounting protocol SHALL ensure that within any single attempt, `Counting` quality (`exact` > `accounted` > `unknown`) never increases once downgraded.
