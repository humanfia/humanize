# Behavior Specification: sdk

## Purpose

Provide the Python client `hmz.sdk` declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`, which connects to a daemon here or on another machine, and puts Humanize's programs on either.

## Out of Scope

- `OOS-001`: Embedding an in-process private daemon or test fakes inside the public `hmz.sdk` API.
- `OOS-002`: Exposing public symbols or method signatures absent from `protocol/sdk/sdk/hmz/sdk/__init__.pyi` and `protocol/sdk/sdk/hmz/sdk/frontend.pyi`.
- `OOS-003`: Importing optional daemon, coganchor, or flow runtime (`hmz-flowrt`) packages as hard runtime dependencies of `hmz-sdk`.
- `OOS-004`: Being imported or required by `hmz-daemon`, `hmz-connector`, `coganchor`, `hmz-flowrt` or a driver package.
- `OOS-005`: Keeping `hmz.sdk.frontend` compatible from one release to the next.
- `OOS-006`: Installing the login service of a daemon.

## Requirements

### Requirement: REQ-SDK-010 The daemon it starts

The SDK SHALL start only an `hmz-daemon` or `hmz-connector` of its own version on this machine, or the connector that the setting `connector` names.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-daemon` of another version on `PATH` and one of the SDK's version in its programs directory
- **WHEN** the SDK starts the daemon
- **THEN** the one in the programs directory runs

#### Scenario: None but one of another version
- **GIVEN** only an `hmz-daemon` of another version on `PATH`
- **WHEN** the SDK starts the daemon
- **THEN** that one is not started

### Requirement: REQ-SDK-014 A machine that has none

The SDK SHALL download programs, or put them on a machine, only where the caller called `provision` or its `install`, `update` or `answer` allows it.

#### Scenario: Nobody said to install
- **GIVEN** a machine with no program of Humanize
- **WHEN** a program calls `Client.named` with `install` left out
- **THEN** it raises `OSError` with `hmz is not installed on <name>.`
- **AND** the machine has no `programs` directory

### Requirement: REQ-SDK-019 Programs whole or not there

WHEN it puts programs on a machine, the SDK SHALL leave there either all the programs of that release or none of them.

#### Scenario: Cut off halfway
- **GIVEN** a caller provisioning a machine
- **WHEN** the connection to it ends before the archive is unpacked
- **THEN** the directory of that version does not exist
- **AND** provisioning it again succeeds

### Requirement: REQ-SDK-020 A daemon that runs is left alone

The SDK SHALL stop no running daemon, and change or remove no programs that a running daemon, a running flow runner or the login service uses.

#### Scenario: A daemon of an earlier release
- **GIVEN** a daemon started from the programs of an earlier release
- **WHEN** a caller provisions that machine, and then calls `Programs.remove` with `keep=1`
- **THEN** the daemon still runs, and its programs are still there

## Invariants

### Invariant: INV-SDK-004 Nothing downloaded runs unchecked

- **Category:** `security`
- **Verification:** `contract`

The SDK SHALL have nothing it downloaded unpacked or run, on whichever machine, before its SHA-256 was found to be the one the installed `hmz-sdk` states.
