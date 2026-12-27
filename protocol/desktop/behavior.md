# Behavior Specification: desktop

## Purpose

Host Humanize Desktop (`hmz-desktop`) on macOS and Windows, bridging the embedded `hmz-web` frontend to local, SSH, and WSL daemons through `hmz connector stdio` pipes and enforcing single-instance handoff on macOS while keeping window chrome and visual UI inside the black box.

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

WHEN the desktop frontend opens a daemon connection, the desktop shell SHALL spawn `hmz connector stdio` (directly, over SSH, or inside WSL) and relay NDJSON frames over the Tauri pipe IPC channel until closed.

#### Scenario: Opening and closing a local daemon pipe
- **GIVEN** `hmz` is available in the resolved user `PATH`
- **WHEN** the frontend opens a pipe to the local daemon and later closes it
- **THEN** the desktop shell spawns `hmz connector stdio`, relays frames bidirectionally, and terminates the child process on close

## Invariants

### Invariant: INV-DESKTOP-001 Bounded log file size
- **Category:** `boundary`
- **Verification:** `contract`

The desktop shell SHALL truncate `Humanize Desktop.log` once it exceeds 40,000 bytes rather than growing unbounded on disk.

### Invariant: INV-DESKTOP-002 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The desktop app SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/desktop/effects.yaml`.
