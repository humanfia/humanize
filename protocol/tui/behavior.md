# Behavior Specification: tui

## Purpose

Launch and run Humanize's interactive terminal interface (`hmz tui`) connected to the selected daemon target and workspace, exiting with documented status codes while keeping visual layout, screens, keybindings, and copy inside the black box.

## Out of Scope

- `OOS-001`: Specifying or testing visual screen layout, color themes, widget geometry, keybindings, or copy as protocol contracts.
- `OOS-002`: Starting an epic automatically on launch without user action.
- `OOS-003`: Opening network listeners or bypassing the daemon JSON-RPC session.

## Requirements

### Requirement: REQ-TUI-001 Target and workspace attachment on launch

WHEN `hmz tui` starts with `-t <target>` and `-w <dir>`, the TUI SHALL connect to the specified daemon target (starting the local daemon on demand for `local`) and open the specified workspace without starting an epic.

#### Scenario: Launching TUI against local daemon
- **GIVEN** the `hmz-tui` package is installed and a valid workspace directory exists
- **WHEN** `hmz tui -w <dir>` is invoked and later closed by the user
- **THEN** the TUI attaches to the local daemon for `<dir>`, starts no epic on its own, and exits with status `0`

#### Scenario: Missing hmz-tui package
- **GIVEN** the `hmz-tui` package is not installed
- **WHEN** `hmz tui` is invoked
- **THEN** an actionable install hint is written to `stderr` and the process exits with status `4` without contacting any daemon

### Requirement: REQ-TUI-002 Unreachable daemon exit status

IF the specified daemon target cannot be reached or started, THEN the TUI SHALL write an error diagnostic to standard error and exit with status `3`.

#### Scenario: Target daemon unreachable
- **GIVEN** a remote target name whose route fails to connect
- **WHEN** `hmz tui -t unreachable-target` is invoked
- **THEN** the TUI writes a connection error to `stderr` and exits with status `3`

### Requirement: REQ-TUI-003 Python of a daemon it starts

WHEN the TUI starts this machine's daemon, the Python that the TUI runs on has the packages `hmz-flowrt` and `hmz-drivers`, and `HMZ_PYTHON` is not set, the TUI SHALL start it with `HMZ_PYTHON_FOUND` naming that Python, and with `HMZ_PYTHON` left unset.

#### Scenario: Installed for one user
- **GIVEN** the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** `hmz tui` is started
- **THEN** a flow of format 0 can be run through that daemon

#### Scenario: Named by nobody
- **GIVEN** those packages installed with the Python that the TUI runs on, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** `hmz tui` is started
- **THEN** that daemon has `HMZ_PYTHON_FOUND` naming that Python, and no `HMZ_PYTHON`

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** `hmz tui` is started
- **THEN** that daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-TUI-004 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the TUI SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** `hmz tui` shows the epics of that daemon
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s

### Requirement: REQ-TUI-005 One writer of the settings at a time

WHEN it writes `settings.toml`, the TUI SHALL hold an exclusive lock on `.settings.toml.lock` beside it, for which it waits at most 30 seconds, from reading the file to replacing it as a whole.

#### Scenario: Two programs write at once
- **GIVEN** another program that holds the lock and is about to write a key of its own
- **WHEN** the user keeps a daemon in the settings of the interface
- **THEN** `settings.toml` holds both changes once both are done

#### Scenario: A home nothing was written in yet
- **GIVEN** no `settings.toml` and no `.settings.toml.lock`
- **WHEN** the user keeps a daemon in the settings of the interface
- **THEN** `settings.toml` and an empty `.settings.toml.lock` are there, each of mode 0600, and nothing else is left beside them

### Requirement: REQ-TUI-006 The daemon it starts

WHEN the TUI starts this machine's daemon, the TUI SHALL start the first `hmz-daemon` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-daemon` of another version on `PATH` and one of the TUI's version in its programs directory
- **WHEN** the TUI starts the daemon
- **THEN** the one in the programs directory runs

#### Scenario: None but one of another version
- **GIVEN** only an `hmz-daemon` of another version on `PATH`
- **WHEN** the TUI starts the daemon
- **THEN** that one is not started

### Requirement: REQ-TUI-007 Daemons through the SDK alone

The TUI SHALL dial, start, provision and register daemons through the public members of `hmz.sdk` alone.

#### Scenario: An SDK that reaches nothing
- **GIVEN** an `hmz.sdk` whose ways to a daemon raise `OSError`, and a running daemon
- **WHEN** `hmz tui` is started
- **THEN** it opens no connection to that daemon and exits with status `3`

## Invariants

### Invariant: INV-TUI-001 Exit code contract compliance
- **Category:** `boundary`
- **Verification:** `contract`

The TUI SHALL terminate exclusively with exit status codes documented in `protocol/tui/hmz-tui.1.scd`.

### Invariant: INV-TUI-002 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The terminal interface SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/tui/effects.yaml`.

### Invariant: INV-TUI-003 An installation nobody may write to
- **Category:** `security`
- **Verification:** `contract`

IF the user may not write where a module is installed, THEN the terminal interface SHALL run as it does elsewhere, leave no compiled module and say nothing of it.
