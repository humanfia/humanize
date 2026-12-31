# Behavior Specification: desktop

## Purpose

Host Humanize Desktop (`hmz-desktop`) on macOS and Windows, bridging the embedded `hmz-web` frontend to local, SSH, and WSL daemons through `hmz-connector stdio` pipes and enforcing single-instance handoff on macOS while keeping window chrome and visual UI inside the black box.

## Out of Scope

- `OOS-001`: Governing visual layout, window chrome, menus, or UI copy as part of the external protocol.
- `OOS-002`: Binding public TCP or HTTP servers directly from the desktop shell.
- `OOS-003`: Communicating with daemons over transports other than the declared stdio connector pipes and effects in `protocol/desktop/effects.yaml`.

## Requirements

### Requirement: REQ-DESKTOP-001 Single-instance handoff on macOS

WHEN a second `hmz-desktop` process launches on macOS while an instance already listens on `/tmp/ai_humanfia_hmz_si.sock`, the second process SHALL forward its launch arguments to the running instance and exit with status `0`.

#### Scenario: Opening an archive with an already-running desktop app
- **GIVEN** `hmz-desktop` is already running and listening on `/tmp/ai_humanfia_hmz_si.sock`
- **WHEN** a second `hmz-desktop ./run-001.hmzepic` process starts
- **THEN** the second process forwards `./run-001.hmzepic` to the existing instance and exits with status `0`

### Requirement: REQ-DESKTOP-002 Stdio pipe bridging to daemons

WHEN the desktop frontend opens a daemon connection, the desktop shell SHALL spawn `hmz-connector stdio` (directly, over SSH, or inside WSL) and relay NDJSON frames over the Tauri pipe IPC channel until closed.

#### Scenario: Opening and closing a local daemon pipe
- **GIVEN** the programs of the app's release on this machine, and no `hmz` on `PATH`
- **WHEN** the frontend opens a pipe to the local daemon and later closes it
- **THEN** the desktop shell spawns `hmz-connector stdio`, relays frames bidirectionally, and terminates the child process on close

### Requirement: REQ-DESKTOP-003 Programs of its release

WHEN a released app is to open a pipe on this Mac, in WSL or, once the user agreed, on the host of an SSH route, and finds no `hmz-connector` of its version there, the desktop shell SHALL put the programs of its version into `${XDG_DATA_HOME}/hmz/programs/<version>/` of that machine.

#### Scenario: WSL with neither Python nor uv
- **GIVEN** a WSL distribution without Python, uv or any program of Humanize
- **WHEN** the released app opens a pipe there
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory
- **AND** neither uv nor a Python package was installed

#### Scenario: Epics that another version runs
- **GIVEN** a daemon of another version in WSL with an epic going on
- **WHEN** the app puts its programs there
- **THEN** that daemon and its programs stay, and the epic goes on

#### Scenario: The user declines
- **GIVEN** the host of an SSH route without any program of Humanize
- **WHEN** the user declines the install
- **THEN** nothing is written on that host

### Requirement: REQ-DESKTOP-004 An archive that is not the release's

IF the SHA-256 of an archive of programs is not the one the app was built with, THEN the desktop shell SHALL unpack nothing of it and leave the programs directory of that machine as it was.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** the app puts its programs in WSL
- **THEN** no directory of that version exists there, and the app says that the install failed

## Invariants

### Invariant: INV-DESKTOP-001 Bounded log file size
- **Category:** `boundary`
- **Verification:** `contract`

The desktop shell SHALL truncate `Humanize Desktop.log` once it exceeds 40,000 bytes rather than growing unbounded on disk.

### Invariant: INV-DESKTOP-002 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The desktop app SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/desktop/effects.yaml`, and an `hmz` found there with `--version` alone.
