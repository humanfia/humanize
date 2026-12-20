# Behavior Specification: cli

## Purpose

Provide the `hmz` command-line interface documented in `protocol/cli/hmz*.1.scd`, dispatching user commands to local or remote daemons and emitting structured JSON or human-readable output to standard output with deterministic exit codes and diagnostics on standard error.

## Out of Scope

- `OOS-001`: Accepting undocumented CLI flags, subcommands, or implicit fallback arguments absent from `protocol/cli/hmz*.1.scd`.
- `OOS-002`: Writing diagnostic logs to standard output when standard output carries command data or JSON payloads.
- `OOS-003`: Embedding daemon orchestration logic that bypasses the daemon JSON-RPC contract.

## Requirements

### Requirement: REQ-CLI-001 Help output and exit status

WHEN invoked with `-h` or `--help` on `hmz` or any documented subcommand, the CLI SHALL write usage help to standard output and exit with status `0`.

#### Scenario: Subcommand help invocation
- **GIVEN** any working directory
- **WHEN** `hmz run --help` is executed
- **THEN** the CLI writes usage help to `stdout`, writes nothing to `stderr`, and exits with status `0`

### Requirement: REQ-CLI-002 Usage error exit status

IF an unknown subcommand, unknown flag, or invalid argument value is passed, THEN the CLI SHALL write a diagnostic message to standard error and exit with status `2`.

#### Scenario: Unknown option supplied
- **GIVEN** any working directory
- **WHEN** `hmz --unknown-flag` is executed
- **THEN** the CLI writes an error diagnostic to `stderr` and exits with status `2`

### Requirement: REQ-CLI-003 JSON schema conformance for machine output

WHERE a command is invoked with `--json`, the CLI SHALL emit valid JSON conforming to the corresponding schema in `protocol/cli/schemas/*.schema.json` on standard output.

#### Scenario: Machine-readable error payload
- **GIVEN** a command invoked with `--json` encounters a refusal or runtime error
- **WHEN** the command fails
- **THEN** the emitted error payload conforms to `protocol/cli/schemas/error.schema.json` and the CLI exits with the documented non-zero exit code

### Requirement: REQ-CLI-004 Color suppression under NO_COLOR

WHERE the `NO_COLOR` environment variable is set to a non-empty value or `--no-color` is supplied, the CLI SHALL omit ANSI color escape sequences from its output.

#### Scenario: Color disabled via environment
- **GIVEN** `NO_COLOR=1` is set in the environment
- **WHEN** a command produces text output on `stdout` or `stderr`
- **THEN** the output contains zero ANSI escape sequences

## Invariants

### Invariant: INV-CLI-001 Stdout data purity
- **Category:** `format`
- **Verification:** `contract`

The CLI SHALL never write debug logs or diagnostic warnings to `stdout` for commands whose `stdout` is a structured data interface.

### Invariant: INV-CLI-002 Exit code contract fidelity
- **Category:** `boundary`
- **Verification:** `pbt`

The CLI SHALL exit exclusively with exit status codes documented in the invoked command's man page under `protocol/cli/hmz*.1.scd`.
