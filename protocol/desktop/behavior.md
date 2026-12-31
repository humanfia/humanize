# Behavior Specification: desktop

## Purpose

Provide Humanize Desktop (`hmz-desktop`) on macOS and Windows, which shows the page of `hmz-web` and connects it to local, SSH and WSL daemons.

## Out of Scope

- `OOS-001`: Governing visual layout, window chrome, menus, or UI copy as part of the external protocol.
- `OOS-002`: Binding public TCP or HTTP servers directly from the desktop shell.
- `OOS-003`: Communicating with daemons over transports other than the declared stdio connector pipes and effects in `protocol/desktop/effects.yaml`.

## Requirements

### Requirement: REQ-DESKTOP-002 Pipes to daemons

WHILE a pipe the page opened is open, the desktop shell SHALL carry its bytes both ways, unchanged and in order, and SHALL end the process behind it once either side closes.

#### Scenario: Opening and closing a local daemon pipe
- **GIVEN** the programs of the app's release on this machine, and no `hmz` on `PATH`
- **WHEN** the frontend opens a pipe to the local daemon and later closes it
- **THEN** the desktop shell spawns `hmz-connector stdio`, relays frames bidirectionally, and terminates the child process on close

### Requirement: REQ-DESKTOP-003 Programs of its release

The desktop shell SHALL put programs on the host of an SSH route only once the user agreed, and leave a running daemon, and the programs it was started from, as they are.

#### Scenario: Epics that another version runs
- **GIVEN** a daemon of another version in WSL with an epic going on
- **WHEN** the app puts its programs there
- **THEN** that daemon and its programs stay, and the epic goes on

#### Scenario: The user declines
- **GIVEN** the host of an SSH route without any program of Humanize
- **WHEN** the user declines the install
- **THEN** nothing is written on that host

### Requirement: REQ-DESKTOP-004 An archive that is not the release's

The desktop shell SHALL unpack no archive of programs whose SHA-256 is not the one the app was built with.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** the app puts its programs in WSL
- **THEN** no directory of that version exists there, and the app says that the install failed
