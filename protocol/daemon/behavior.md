# Behavior Specification: daemon

## Purpose

Serve Humanize's Unix-domain-socket JSON-RPC 2.0 control plane (`hmz ctl`) for workspaces, epics, runs, flows, accounts, environments, and harnesses, persisting versioned records and enforcing session identity, idempotency, and reach boundaries without opening public network listeners directly.

## Out of Scope

- `OOS-001`: Binding TCP, HTTP, or WebRTC listeners directly; remote network transport is delegated exclusively to connector units.
- `OOS-002`: Rendering terminal, web, or desktop user interfaces.
- `OOS-003`: Serving JSON-RPC methods absent from `protocol/daemon/openrpc.json`.

## Requirements

### Requirement: REQ-DAEMON-001 Method discovery and strict dispatch

WHEN a client invokes `rpc.discover` over a daemon session, the daemon SHALL return the canonical OpenRPC document matching `protocol/daemon/openrpc.json`.

#### Scenario: Discovering daemon methods
- **GIVEN** a client has completed `session.hello` on `daemon.sock`
- **WHEN** the client sends a JSON-RPC request for `rpc.discover`
- **THEN** the daemon returns the OpenRPC document whose `info.version` equals the daemon protocol version

#### Scenario: Invoking an undeclared method
- **GIVEN** an active daemon session
- **WHEN** the client sends a JSON-RPC request for a method absent from `protocol/daemon/openrpc.json`
- **THEN** the daemon returns JSON-RPC error code `-32601` without performing side effects

### Requirement: REQ-DAEMON-002 Named parameter validation

IF a JSON-RPC request supplies an undeclared parameter, omits a required parameter, or passes a wrong parameter type, THEN the daemon SHALL reject the request with JSON-RPC error code `-32602`.

#### Scenario: Missing required parameter
- **GIVEN** an active daemon session
- **WHEN** the client invokes a method without a required named parameter
- **THEN** the daemon returns JSON-RPC error code `-32602` naming the missing parameter

#### Scenario: Unknown parameter supplied
- **GIVEN** an active daemon session
- **WHEN** the client invokes a method with an unlisted named parameter
- **THEN** the daemon returns JSON-RPC error code `-32602` naming the rejected parameter

### Requirement: REQ-DAEMON-003 Write idempotency replay and conflict detection

WHERE a write request carries an `idem` key of 1 to 64 characters, the daemon SHALL return the stored answer on repeat within 600 seconds for the same device and method without re-executing the write.

#### Scenario: Replaying an idempotent write
- **GIVEN** a device previously executed a write method with `idem` key `"req-001"` within the last 600 seconds
- **WHEN** the same device repeats the identical method with `idem` key `"req-001"`
- **THEN** the daemon returns the previously stored result or error without repeating the mutation

#### Scenario: Reusing an idem key on a different method
- **GIVEN** a device previously used `idem` key `"req-001"` for one write method within the last 600 seconds
- **WHEN** the same device sends `"req-001"` to a different write method
- **THEN** the daemon refuses the request with error code `409`

### Requirement: REQ-DAEMON-004 Ingress identity downgrade enforcement

WHEN a connector connects to `ingress.sock`, the daemon SHALL require a valid identity-downgrade preamble before accepting JSON-RPC frames and restrict the session to the downgraded reach.

#### Scenario: Missing ingress preamble
- **GIVEN** a client connects directly to `ingress.sock`
- **WHEN** the client sends a JSON-RPC frame without the required downgrade preamble defined in `protocol/daemon/asyncapi.yaml`
- **THEN** the daemon closes the connection without executing any RPC method

### Requirement: REQ-DAEMON-005 Exclusive epic start per host

WHILE an epic is starting or running on a workspace host, the daemon SHALL refuse any competing start request on that host with error code `409`.

#### Scenario: Concurrent epic start rejected
- **GIVEN** an epic is currently running on a host
- **WHEN** a client requests a new epic start on the same host
- **THEN** the daemon refuses the request with error code `409` and leaves the running epic undisturbed

### Requirement: REQ-DAEMON-052 A saved sign-in of the user's for git

WHEN the daemon starts `git` for a repository the user named by its URL, be it a backup target, a flow, a driver or a flowverse, the daemon SHALL hand it every variable that `effects.yaml` lists for a sign-in of git's, as it has it itself.

#### Scenario: A sign-in in the desktop's keyring
- **GIVEN** a backup target over `https` that asks for a sign-in, and a credential helper of the user's that answers only where `DBUS_SESSION_BUS_ADDRESS` is set as the daemon has it
- **WHEN** an epic is backed up
- **THEN** its `backed` record says `ok`

#### Scenario: A program that answers for the password
- **GIVEN** a private repository over `https` with a flow, and `GIT_ASKPASS` naming a program that answers with its password
- **WHEN** a client installs that flow
- **THEN** it is installed

### Requirement: REQ-DAEMON-053 No sign-in for a host only a flow names

WHEN it has `git` started for a repository that REQ-DAEMON-070 lists, the daemon SHALL hand on none of its own `GIT_ASKPASS`, `SSH_ASKPASS`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_PARAMETERS`, `DISPLAY`, `WAYLAND_DISPLAY` and `XAUTHORITY`, have `core.askPass` empty, and hand on `GH_TOKEN` and `GITHUB_TOKEN` only where the host is `github.com` or below `ghe.com`.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS`, or `core.askPass` in the user's git configuration, naming a program that answers any question with a token, no credential helper, and a flow that names a skill at `https://elsewhere.example/skills`, whose server asks for a password
- **WHEN** a client installs that flow
- **THEN** it is refused, and that server got no token

#### Scenario: A private repository on GitHub
- **GIVEN** `GH_TOKEN` set, `gh` as the user's credential helper for `https://github.com`, and a flow that names a skill in a private repository there which that token may read
- **WHEN** a client installs that flow
- **THEN** it is installed with that skill

#### Scenario: The host of a flowverse's ref
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a flowverse on `https://team.example` with a ref to a flow at `git+https://elsewhere.example/flow`, whose server asks for a password
- **WHEN** a client lists the flows of that flowverse, or installs that flow
- **THEN** the flow is listed among what was passed over, or is not installed, saying why, and that server got no token

#### Scenario: A private flow behind a ref
- **GIVEN** a flowverse with a ref to a flow in a private repository, and a credential helper of the user's that has a sign-in kept for its host
- **WHEN** a client installs that flow
- **THEN** it is installed

### Requirement: REQ-DAEMON-070 What somebody else than the user named

The daemon SHALL start `git`, or the `uv` that does, as REQ-DAEMON-053 says, whoever asks for it, for the repository of: a skill a role of a flow names; what a ref of a flowverse that was fetched, or that a project's `.hmz/flows` names, names; what a flow that runs names by a `git+` URL; what a ref in a repository fetched as a driver names; a flowverse a project's `.hmz/flows` names by a `git+` URL; and what a driver's dependencies name by `git+` URLs, whose hosts count for submodules too.

#### Scenario: A flow that another flow calls
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a flow that calls another as `git+https://elsewhere.example/flow`, whose server asks for a password
- **WHEN** an epic of the first flow comes to that call
- **THEN** the call fails, saying that the other could not be fetched, and that server got no token

#### Scenario: A private flow that another flow calls
- **GIVEN** a flow that calls another in a private repository by its `git+` URL, and a credential helper of the user's that has a sign-in kept for its host
- **WHEN** an epic of the first flow comes to that call
- **THEN** the other flow runs

#### Scenario: The refs of a flowverse that a project names
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a project whose `.hmz/flows` names a flowverse in a directory of that project, with a ref to a flow at `git+https://elsewhere.example/flow`, whose server asks for a password
- **WHEN** a client lists the flows of that flowverse, or installs that flow
- **THEN** the flow is listed among what was passed over, or is not installed, saying why, and that server got no token

#### Scenario: A driver behind a ref
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a repository at `https://team.example/driver` that holds a ref to a driver at `git+https://elsewhere.example/driver`, whose server asks for a password
- **WHEN** a client calls `envdrivers.install` with the source `git+https://team.example/driver`
- **THEN** the daemon answers `400`, installs nothing, and `elsewhere.example` got no token

#### Scenario: A dependency of a driver
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a repository at `https://team.example/driver` that holds a driver with the dependency `dep @ git+https://elsewhere.example/dep`, whose server asks for a password
- **WHEN** a client calls `envdrivers.install` with the source `git+https://team.example/driver`
- **THEN** the daemon answers `400`, installs nothing, and `elsewhere.example` got no token

#### Scenario: A flowverse at a URL that a project names
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a project whose `.hmz/flows` names the flowverse `git+https://elsewhere.example/flows`, whose server asks for a password
- **WHEN** a client calls `flowverses.fetch` for it in that project
- **THEN** the daemon answers `400`, and that server got no token

#### Scenario: A flowverse that both name
- **GIVEN** the same project, and a user who added `git+https://elsewhere.example/flows` as a flowverse of their own by the same name
- **WHEN** a client calls `flowverses.fetch` for it in that project
- **THEN** the daemon hands `git` the user's sign-in as REQ-DAEMON-052 says

### Requirement: REQ-DAEMON-071 No variable in the URL of a dependency

WHEN what a driver depends on is to be installed, as the driver is or as it is first needed, and the URL of one of its `dependencies` holds `${`, the daemon SHALL refuse the driver, naming that dependency and saying that it may name no variable of the environment, and ask no host for any of them.

#### Scenario: A driver whose dependency names a variable
- **GIVEN** a driver with the dependency `dep @ https://elsewhere.example/${HOME}/dep-1-py3-none-any.whl`
- **WHEN** a client calls `envdrivers.install` or `harnessdrivers.install` with it
- **THEN** the daemon answers `400`, naming that dependency, installs nothing, and `elsewhere.example` is asked for nothing

#### Scenario: One that is installed already
- **GIVEN** an installed driver with such a dependency
- **WHEN** a client asks for something that needs the driver
- **THEN** it is refused where what it depends on is not installed, and works as before where it is

## Invariants

### Invariant: INV-DAEMON-001 Default-deny outbound effects
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL restrict all filesystem, network, environment, subprocess, and observability interactions to resources declared in `protocol/daemon/effects.yaml`.

### Invariant: INV-DAEMON-002 Persistent record schema conformance
- **Category:** `format`
- **Verification:** `contract`

The daemon SHALL write every settings, secrets, daemon, runner, epic, and resume-journal record in strict conformance with `protocol/daemon/schemas/*.schema.json`.

### Invariant: INV-DAEMON-003 Idempotency replay determinism
- **Category:** `idempotency`
- **Verification:** `pbt`

The daemon SHALL return an identical response payload and perform at most one state transition for repeated write calls sharing the same device, method, and `idem` key within the retention window.
