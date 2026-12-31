# Behavior Specification: web

## Purpose

Serve the `hmz-web` local HTTP and WebSocket interface specified in `protocol/web/openapi.yaml`, enforcing loopback origin checks, optional `Host` allowlists, per-start session key authentication, and strict Content-Security-Policy headers.

## Out of Scope

- `OOS-001`: Accepting unauthenticated HTTP or WebSocket requests when a session key is required by `protocol/web/openapi.yaml`.
- `OOS-002`: Serving routes or methods absent from `protocol/web/openapi.yaml`.
- `OOS-003`: Modifying daemon state directly without routing through the daemon JSON-RPC session.

## Requirements

### Requirement: REQ-WEB-001 Loopback client restriction

WHILE bound to a loopback address (`127.0.0.1` or `::1`), the web server SHALL reject any request originating from a non-loopback client IP with HTTP status `403`.

#### Scenario: Non-loopback client rejected
- **GIVEN** `hmz-web` is bound to loopback addresses
- **WHEN** a request arrives from a non-loopback client address
- **THEN** the server responds with HTTP `403` and the refusal message declared in `protocol/web/openapi.yaml`

### Requirement: REQ-WEB-002 Allowed Host header enforcement

WHERE `--allow-host` is configured, the web server SHALL reject any HTTP request whose `Host` header does not match an allowed host with HTTP status `403`.

#### Scenario: Disallowed Host header
- **GIVEN** `hmz-web` was started with `--allow-host example.internal`
- **WHEN** a request arrives with `Host: evil.invalid`
- **THEN** the server responds with HTTP `403` before checking session cookies or routes

### Requirement: REQ-WEB-003 Per-start cryptographic session key

WHEN `hmz-web` starts, the web server SHALL generate a fresh 32-byte random URL-safe base64 key and require that key via query bootstrap or authenticated session cookie before granting access to protected endpoints.

#### Scenario: Missing key on protected endpoint
- **GIVEN** a running `hmz-web` server
- **WHEN** a client requests a protected route or WebSocket without a valid key or session cookie
- **THEN** the server denies access with the unauthorized status declared in `protocol/web/openapi.yaml`

### Requirement: REQ-WEB-004 Strict Content-Security-Policy on served pages

The web server SHALL attach the exact Content-Security-Policy header declared in `protocol/web/openapi.yaml` to every served HTML document.

#### Scenario: Fetching the web UI index page
- **GIVEN** an authenticated request to `/`
- **WHEN** the server returns the HTML page
- **THEN** the HTTP response includes the Content-Security-Policy header specified in `protocol/web/openapi.yaml`

### Requirement: REQ-WEB-005 Python of a daemon it starts

WHEN the web client starts this machine's daemon, the Python that the web client runs on has the packages `hmz-flowrt` and `hmz-drivers`, and `HMZ_PYTHON` is not set, the web client SHALL start it with `HMZ_PYTHON_FOUND` naming that Python, and with `HMZ_PYTHON` left unset.

#### Scenario: Installed for one user
- **GIVEN** the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** the web client connects to the local daemon
- **THEN** a flow of format 0 can be run through that daemon

#### Scenario: Named by nobody
- **GIVEN** those packages installed with the Python that the web client runs on, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** the web client connects to the local daemon
- **THEN** that daemon has `HMZ_PYTHON_FOUND` naming that Python, and no `HMZ_PYTHON`

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** the web client connects to the local daemon
- **THEN** that daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-WEB-006 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, `hmz-web` SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** the page opens that daemon
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s

### Requirement: REQ-WEB-007 The daemon it starts

WHEN the web client starts this machine's daemon, the web client SHALL start the first `hmz-daemon` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-daemon` of another version on `PATH` and one of the web client's version in its programs directory
- **WHEN** the web client starts the daemon
- **THEN** the one in the programs directory runs

#### Scenario: None but one of another version
- **GIVEN** only an `hmz-daemon` of another version on `PATH`
- **WHEN** the web client starts the daemon
- **THEN** that one is not started

### Requirement: REQ-WEB-008 This machine's controller alone

IF `-t` names another controller than `local`, THEN `hmz-web` SHALL name it on `stderr`, serve nothing, and exit with status `1`.

#### Scenario: Another controller named
- **WHEN** the user runs `hmz-web -t nosuch`
- **THEN** it exits with status `1`, and `stderr` names `nosuch`
- **AND** nothing is served

### Requirement: REQ-WEB-009 The options its page names

The options that `hmz-web` takes SHALL be those that the synopsis of `protocol/web/hmz-web.1.scd` names, and `-h` and `--help`.

#### Scenario: An option of the synopsis
- **WHEN** `hmz-web` is given each option its synopsis names
- **THEN** none is refused as an unrecognized argument

#### Scenario: Any other option
- **WHEN** `hmz-web --unknown-flag` is executed
- **THEN** it writes a usage diagnostic to `stderr`, serves nothing, and exits with status `2`

### Requirement: REQ-WEB-010 Programs of its release

WHEN a released `hmz-web` is to start this machine's daemon and finds no `hmz-daemon` of its version, `hmz-web` SHALL fetch the archive for this machine from that version's GitHub release into `${XDG_DATA_HOME}/hmz/programs/<version>/`.

#### Scenario: Installed without hmz
- **GIVEN** a released `hmz-web`, no `hmz`, no programs, and no daemon running
- **WHEN** `hmz-web --no-open` is executed
- **THEN** the `hmz-daemon` of its version runs, and the page is served

#### Scenario: It cannot be fetched
- **GIVEN** the same, and no way to GitHub
- **WHEN** `hmz-web --no-open` is executed
- **THEN** nothing is served, and it exits with status `3`

### Requirement: REQ-WEB-011 Daemons through the SDK alone

The `hmz-web` program SHALL dial, start and provision daemons through the public members of `hmz.sdk` alone.

#### Scenario: Installed with the SDK alone
- **GIVEN** a Python environment with `hmz-web`, `hmz-sdk` and what those need from elsewhere, no other package of Humanize, and a running daemon
- **WHEN** the page opens `/rpc`
- **THEN** the daemon answers over it

## Invariants

### Invariant: INV-WEB-001 OpenAPI contract compliance
- **Category:** `format`
- **Verification:** `contract`

The web server SHALL serve only paths, methods, status codes, and headers declared in `protocol/web/openapi.yaml`.

### Invariant: INV-WEB-002 Request check ordering
- **Category:** `ordering`
- **Verification:** `contract`

The web server SHALL evaluate loopback client IP checks before `Host` allowlist checks and before session authentication on every incoming request.

### Invariant: INV-WEB-003 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The web interface SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/web/effects.yaml`, and an `hmz` found there with `--version` alone.

### Invariant: INV-WEB-004 An installation nobody may write to
- **Category:** `security`
- **Verification:** `contract`

IF the user may not write where a module is installed, THEN the web interface SHALL run as it does elsewhere, leave no compiled module and say nothing of it.

### Invariant: INV-WEB-005 Exit code contract compliance

- **Category:** `boundary`
- **Verification:** `contract`

The `hmz-web` program SHALL terminate exclusively with exit status codes documented in `protocol/web/hmz-web.1.scd`.
