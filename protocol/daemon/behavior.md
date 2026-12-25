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

### Requirement: REQ-DAEMON-006 Machine settings storage and opt-in auto flag

WHEN a client writes a machine via `machines.set`, the daemon SHALL persist the entry under `machines.<driver>.<name>` in `settings.toml` with boolean `auto` defaulting to `false`.

#### Scenario: Saving a machine with default auto flag
- **GIVEN** an active daemon session and a valid `ssh` driver configuration
- **WHEN** the client invokes `machines.set` for driver `"ssh"` and name `"gpu-box"` without specifying `auto`
- **THEN** the daemon persists `machines.ssh.gpu-box` in `settings.toml` and returns the machine record with `auto` equal to `false`

#### Scenario: Saving a machine with opt-in auto enabled
- **GIVEN** an active daemon session and a valid `ssh` driver configuration
- **WHEN** the client invokes `machines.set` for driver `"ssh"` and name `"gpu-box"` with `auto: true`
- **THEN** the daemon persists `machines.ssh.gpu-box` with `auto = true` and returns `auto` equal to `true`

#### Scenario: Rejecting self-referential fallback or invalid config
- **GIVEN** an active daemon session
- **WHEN** the client invokes `machines.set` with `fallback` naming the same `<driver>:<name>` or an invalid driver config
- **THEN** the daemon refuses the request with error code `400` without modifying `settings.toml`

### Requirement: REQ-DAEMON-007 Deprecated runtimes settings compatibility and auto-migration

WHEN `settings.toml` contains a legacy `runtimes` table, the daemon SHALL read those entries as machines and migrate them to `machines` while removing `runtimes` on the next machine write.

#### Scenario: Reading legacy runtimes table transparently
- **GIVEN** `settings.toml` defines `runtimes.ssh.lab` and has no `machines` table
- **WHEN** a client invokes `machines.list`
- **THEN** the daemon returns `"lab"` under `machines` with `driver: "ssh"` and `auto: false`

#### Scenario: Auto-migrating runtimes to machines on write
- **GIVEN** `settings.toml` defines `runtimes.ssh.lab` and has no `machines` table
- **WHEN** a client invokes `machines.set` to add `ssh` machine `"gpu-box"`
- **THEN** `settings.toml` contains both `machines.ssh.lab` and `machines.ssh.gpu-box` and no longer contains the top-level `runtimes` key

### Requirement: REQ-DAEMON-008 Machines JSON-RPC method family

WHEN a client invokes `machines.list`, `machines.drivers`, `machines.set`, `machines.remove`, `machines.check`, or `machines.discover`, the daemon SHALL validate named parameters and return payloads conforming to `protocol/daemon/openrpc.json`.

#### Scenario: Removing an unknown machine
- **GIVEN** an active daemon session where `machines.ssh.missing` does not exist
- **WHEN** the client invokes `machines.remove` with `driver: "ssh"` and `name: "missing"`
- **THEN** the daemon refuses the request with error code `404`

#### Scenario: Checking an unreachable machine
- **GIVEN** a saved machine `machines.ssh.offline` whose host cannot be reached
- **WHEN** the client invokes `machines.check` with `driver: "ssh"` and `name: "offline"`
- **THEN** the daemon returns a `MachineCheck` payload with `reached: false` rather than an RPC error

#### Scenario: Discovering machines from a driver
- **GIVEN** an active daemon session and a valid SSH config source path
- **WHEN** the client invokes `machines.discover` with `driver: "ssh"` and `source`
- **THEN** the daemon returns `found` entries with `name`, `config`, and `saved` status reflecting `machines`

### Requirement: REQ-DAEMON-009 Deprecated runtimes JSON-RPC alias forwarding

WHEN a client invokes a deprecated `runtimes.*` method (`list`, `drivers`, `set`, `remove`, `check`, or `discover`), the daemon SHALL forward the call to the corresponding `machines.*` handler and return the compatibility response schema.

#### Scenario: Listing via deprecated runtimes.list
- **GIVEN** a machine `machines.ssh.gpu-box` was saved via `machines.set`
- **WHEN** a client invokes `runtimes.list`
- **THEN** the daemon returns a `Runtimes` payload containing `gpu-box` under `runtimes`

#### Scenario: Writing via deprecated runtimes.set
- **GIVEN** an active daemon session
- **WHEN** a client invokes `runtimes.set` for driver `"ssh"` and name `"legacy-box"`
- **THEN** the daemon persists the record under `machines.ssh.legacy-box` in `settings.toml` and returns a `Runtimes` payload

### Requirement: REQ-DAEMON-010 Optional flow_env parameter on epic.start and flows.check

WHEN a client invokes `epic.start` or `flows.check` with an optional `flow_env` string parameter, the daemon SHALL parse `flow_env` under the unified env spec grammar and treat it as the explicit override for the flow's execution environment.

#### Scenario: Starting an epic with an explicit flow_env spec
- **GIVEN** an active daemon session with a configured `ssh` machine `gpu-box`
- **WHEN** the client invokes `epic.start` with `flow_env: "ssh@gpu-box/srv/work"`
- **THEN** the daemon accepts `flow_env` and schedules the flow's execution environment on `ssh@gpu-box/srv/work`

#### Scenario: Rejecting a malformed flow_env spec
- **GIVEN** an active daemon session
- **WHEN** the client invokes `epic.start` or `flows.check` with an invalid `flow_env` string such as `"://invalid"`
- **THEN** the daemon rejects the request with error code `400` without starting an epic

### Requirement: REQ-DAEMON-011 Layer 1 hard-requirement validation for placement

IF any candidate or selected binding for `flow_env`, an environment role, or an agent role fails a flow's declared driver, mixin, or resource hard requirements, THEN the daemon SHALL refuse placement with `ResourceUnmet` or `CapabilityMissing` before execution starts.

#### Scenario: Refusing a machine that fails resource requirements
- **GIVEN** a flow declaring `GPUEnvMixin` with `gpu_count = 2` and a candidate machine with `0` GPUs
- **WHEN** placement evaluates that machine for `flow_env` or an environment role
- **THEN** the daemon refuses placement with `ResourceUnmet` before running the flow

#### Scenario: Refusing a machine or agent missing a declared capability
- **GIVEN** a flow declaring a driver binding or mixin capability absent from the candidate binding
- **WHEN** placement evaluates that candidate binding
- **THEN** the daemon refuses placement with `CapabilityMissing` before running the flow

### Requirement: REQ-DAEMON-012 Layer 2 flow defaults and opt-in auto-selection

WHEN no explicit override is given for `flow_env`, an environment role, or an agent role, the daemon SHALL resolve the binding using flow soft defaults and auto-selection restricted exclusively to machines with `auto` set to `true` and default or opt-in nous.

#### Scenario: Auto-selecting an opt-in machine when role binding is omitted
- **GIVEN** a saved machine `machines.ssh.gpu-box` with `auto: true` that satisfies the flow's Layer 1 hard requirements
- **WHEN** `epic.start` omits `flow_env` or an environment role binding
- **THEN** the daemon selects an eligible opt-in machine matching the flow's soft defaults and hard requirements

#### Scenario: Excluding non-opt-in machines from auto-selection
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` or omitted `auto` and no other eligible machine
- **WHEN** `epic.start` omits `flow_env` or an environment role binding requiring that machine's resources
- **THEN** the daemon does not select `prod-box` and refuses placement with `ResourceUnmet`

### Requirement: REQ-DAEMON-013 Layer 3 explicit override precedence with Layer 1 enforcement

WHEN a caller supplies an explicit `flow_env`, `-e`, or `-a` override, the daemon SHALL give that override precedence over flow defaults and auto-selection while enforcing all Layer 1 hard requirements against the chosen binding.

#### Scenario: Explicit override selects a non-opt-in machine that satisfies Layer 1
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` that satisfies all Layer 1 hard requirements
- **WHEN** `epic.start` explicitly specifies `flow_env: "ssh@prod-box/srv/work"` or `envs: {"work": "ssh@prod-box/srv/work"}`
- **THEN** the daemon selects `prod-box` despite `auto: false`

#### Scenario: Explicit override failing Layer 1 is refused without fallback
- **GIVEN** an eligible `auto: true` machine exists and the caller explicitly passes `flow_env` pointing to a machine lacking required resources
- **WHEN** `epic.start` validates placement
- **THEN** the daemon refuses placement with `ResourceUnmet` or `CapabilityMissing` without falling back to auto-selection

### Requirement: REQ-DAEMON-014 Unified pure-protocol flow_env worker execution

WHEN a flow executes on a local or remote `flow_env`, the daemon SHALL launch the flow's `format = "1"` `[exec].command` worker with `HMZ_FLOW_CALLBACK` set to an ephemeral token and Unix socket, routing remote worker callbacks exclusively through `coganchor node --cap flow` and `coganchor controller` with zero direct connection back to `hmz-daemon`.

#### Scenario: Launching a local format-1 flow worker
- **GIVEN** an installed `format = "1"` flow whose resolved `flow_env` is local
- **WHEN** the epic starts
- **THEN** the runner spawns `[exec].command` with `HMZ_FLOW_CALLBACK=<token>:<socket>`, invokes `flow.run`, and serves bounded control callbacks over that Unix socket

#### Scenario: Launching a remote format-1 flow worker through coganchor
- **GIVEN** an installed `format = "1"` flow whose resolved `flow_env` is a reachable remote machine
- **WHEN** the epic starts
- **THEN** the daemon launches `[exec].command` via `coganchor node --cap flow` and receives control callbacks exclusively via `coganchor controller` `flows.callback`

#### Scenario: Failing cleanly when flow worker startup fails
- **GIVEN** a flow whose `[exec].command` executable is missing or exits non-zero before handshake
- **WHEN** the epic starts
- **THEN** the daemon aborts the epic start with a structured error without leaving an orphaned running flow worker

### Requirement: REQ-DAEMON-015 Standalone hmz-daemon CLI contract

WHEN `hmz-daemon` is invoked with `run`, `daemon`, `runner`, or `--version`, the executable SHALL conform to `protocol/daemon/hmz-daemon.1.scd` for flags, readiness signaling, socket ownership, and exit codes.

#### Scenario: Running foreground daemon with hmz-daemon run
- **GIVEN** an isolated machine directory with no running daemon
- **WHEN** `hmz-daemon run` starts in the foreground
- **THEN** it binds mode-0600 `daemon.sock` and `ingress.sock`, writes `daemon.json`, and serves `session.hello` and `rpc.discover`

#### Scenario: Starting detached daemon with readiness descriptor
- **GIVEN** a caller opens a readiness pipe write descriptor `N`
- **WHEN** `hmz-daemon daemon --ready-fd N` starts
- **THEN** the daemon detaches into a new session, writes a `listening` line to descriptor `N` once sockets accept connections, and exits `0` in the parent process

#### Scenario: Rejecting unknown CLI flags
- **GIVEN** an invalid flag passed to `hmz-daemon`
- **WHEN** `hmz-daemon --unknown-flag` executes
- **THEN** the process exits with status `2` without creating sockets or writing `daemon.json`

### Requirement: REQ-DAEMON-016 Pure-protocol format-1 plugin execution

WHEN the daemon invokes any `env-driver`, `harness-driver`, or `flow` package, the daemon SHALL spawn the standalone executable declared in `hmz.toml` `format = "1"` `[exec].command` and communicate exclusively via its declared wire protocol.

#### Scenario: Rejecting legacy format-0 in-process plugin manifest
- **GIVEN** a plugin directory whose `hmz.toml` declares `format = "0"` with `[driver] object`
- **WHEN** the daemon scans or installs the package
- **THEN** the daemon rejects the manifest with a validation error and spawns zero plugin processes

#### Scenario: Supervising a format-1 plugin process
- **GIVEN** an installed `format = "1"` plugin package declaring `[exec].command`
- **WHEN** the daemon invokes a driver or flow operation
- **THEN** the daemon spawns `[exec].command` in an isolated child process, exchanges NDJSON JSON-RPC 2.0 frames over its protocol channel, and terminates the child cleanly on cancellation or shutdown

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

### Invariant: INV-DAEMON-004 Opt-in machine auto-selection default
- **Category:** `integrity`
- **Verification:** `pbt`

The daemon SHALL evaluate any machine record whose `auto` field is omitted as `auto: false` and never opt a machine into auto-selection unless `auto` is explicitly boolean `true`.

### Invariant: INV-DAEMON-005 Non-opt-in machine auto-selection exclusion
- **Category:** `security`
- **Verification:** `pbt`

The daemon SHALL never auto-select any machine whose `auto` field is `false` or omitted for `flow_env` or any omitted environment role.

### Invariant: INV-DAEMON-006 Control-plane isolation of remote flow workers
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL accept remote `flow_env` worker control callbacks exclusively through `coganchor controller` and reject any direct connection from a remote flow worker.

### Invariant: INV-DAEMON-007 Zero in-process plugin code execution
- **Category:** `security`
- **Verification:** `contract`

The `hmz-daemon` executable SHALL never dynamically load or execute plugin code inside the daemon or runner address space and SHALL interact with plugins solely across OS process boundaries via declared wire protocols.
