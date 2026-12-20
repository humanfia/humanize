# Behavior Specification: connector-stdio

## Purpose

Bridge NDJSON JSON-RPC 2.0 streams bidirectionally between standard input/output and a target daemon Unix-domain socket (locally or over SSH/WSL) as specified in `protocol/connector-stdio/hmz-connector-stdio.1.scd`.

## Out of Scope

- `OOS-001`: Listening on TCP, UDP, or WebRTC network sockets.
- `OOS-002`: Writing diagnostic logs or status prose to standard output, which is reserved exclusively for framed JSON-RPC bytes.
- `OOS-003`: Interpreting or mutating JSON-RPC payloads beyond framing and transport forwarding.

## Requirements

### Requirement: REQ-CONSTDIO-001 Bidirectional NDJSON forwarding

WHEN `hmz connector stdio` connects to the target daemon socket, the connector SHALL forward newline-delimited JSON-RPC bytes bidirectionally between `stdin`/`stdout` and the daemon socket until either side closes.

#### Scenario: Forwarding a JSON-RPC request and response
- **GIVEN** a running daemon listening on `daemon.sock`
- **WHEN** a client writes a valid NDJSON JSON-RPC request to `hmz connector stdio` `stdin`
- **THEN** the connector forwards the frame to `daemon.sock` and writes the daemon's NDJSON response verbatim to `stdout`

#### Scenario: Clean termination on EOF
- **GIVEN** an active `hmz connector stdio` bridge
- **WHEN** `stdin` reaches EOF or the daemon closes the socket
- **THEN** the connector closes the peer stream and exits cleanly

### Requirement: REQ-CONSTDIO-002 Connection failure exit code

IF the target daemon socket cannot be reached or started, THEN the connector SHALL write an error diagnostic to standard error and exit with a non-zero status without writing partial JSON to standard output.

#### Scenario: Unreachable target socket
- **GIVEN** no daemon is listening at the configured route and startup fails
- **WHEN** `hmz connector stdio` is invoked
- **THEN** `stdout` receives zero bytes, `stderr` receives an error message, and the process exits non-zero

## Invariants

### Invariant: INV-CONSTDIO-001 Stdout framing integrity
- **Category:** `integrity`
- **Verification:** `contract`

The stdio connector SHALL write zero non-protocol bytes to `stdout` for the entire lifetime of the process.
