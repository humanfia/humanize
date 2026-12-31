# Behavior Specification: daemon

## Purpose

Serve Humanize's Unix-domain-socket JSON-RPC 2.0 control plane (`hmz-daemon`) for workspaces, epics, runs, flows, accounts, environments, and harnesses, persisting versioned records and enforcing session identity, idempotency, and reach boundaries without opening public network listeners directly.

## Out of Scope

- `OOS-001`: Binding TCP, HTTP, or WebRTC listeners directly; remote network transport is delegated exclusively to connector units.
- `OOS-002`: Rendering terminal, web, or desktop user interfaces.
- `OOS-003`: Serving JSON-RPC methods absent from `protocol/daemon/openrpc.json`.
- `OOS-004`: Holding a session admitted by a secret to less than the user of the daemon may do, but for what REQ-DAEMON-075 names; a secret gives its holder that user's rights.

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

WHEN a connector connects to `ingress.sock`, the daemon SHALL require a valid identity-downgrade preamble before accepting JSON-RPC frames.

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

IF the binding given or selected for `flow_env`, an environment role, or an agent role fails a flow's declared driver, mixin, or resource hard requirements, THEN the daemon SHALL refuse the start with a message naming the role and what is lacking, or, where bringing the environment up is what tells it, end the epic `refused`, with the `error` `ResourceUnmet` or `CapabilityMissing`, before its flow is called.

#### Scenario: Refusing a machine that fails resource requirements
- **GIVEN** a flow whose environment role `train` declares `GPUEnvMixin` with `gpu_count = 2`, and a machine with `0` GPUs given for it
- **WHEN** the epic brings that environment up
- **THEN** the epic ends `refused` before its flow is called, with `error` `ResourceUnmet` and a message that names `train`, the `2` GPUs it needs and the `0` there are

#### Scenario: Refusing an agent missing a declared capability
- **GIVEN** a flow whose agent role `worker` declares a mixin that the harness given for it does not support
- **WHEN** a client calls `epic.start`
- **THEN** it is answered with error `409` whose message names `worker`, the mixin and the harness, and no epic is made

#### Scenario: Refusing an environment on another driver
- **GIVEN** a flow whose environment role `box` is typed as the `docker` driver's own
- **WHEN** a client calls `epic.start` with `envs: {"box": "ssh@lab/srv"}`
- **THEN** it is answered with error `409` whose message names `box`, `docker` and `ssh`, and no epic is made

#### Scenario: Refusing a machine missing a declared capability
- **GIVEN** a flow whose environment role `box` declares a mixin that the machine given for it cannot serve
- **WHEN** the epic brings that environment up
- **THEN** the epic ends `refused` before its flow is called, with `error` `CapabilityMissing` and a message that names `box` and the mixin

### Requirement: REQ-DAEMON-012 Layer 2 flow defaults and opt-in auto-selection

WHEN no explicit override is given for `flow_env` or an environment role, the daemon SHALL resolve the binding using flow soft defaults and auto-selection restricted exclusively to machines with `auto` set to `true`, and to the daemon's own machine for a `flow_env` that none of them will do for. No default fills an agent role: a start that leaves a required one unfilled is refused, naming the role.

#### Scenario: Auto-selecting an opt-in machine when role binding is omitted
- **GIVEN** a saved machine `machines.ssh.gpu-box` with `auto: true` that satisfies the flow's Layer 1 hard requirements
- **WHEN** `epic.start` omits `flow_env` or an environment role binding
- **THEN** the daemon selects an eligible opt-in machine matching the flow's soft defaults and hard requirements

#### Scenario: Excluding non-opt-in machines from auto-selection
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` or omitted `auto` and no other saved machine
- **WHEN** `epic.start` omits the binding of a required environment role
- **THEN** the daemon does not select `prod-box` and answers `409` with a message that names the role

#### Scenario: No opted-in machine for the flow itself
- **GIVEN** a flow that declares what its `flow_env` needs, which the daemon's own machine has, and no saved machine with `auto: true` that will do
- **WHEN** `epic.start` omits `flow_env`
- **THEN** the flow runs on the daemon's own machine

#### Scenario: Nor the daemon's own machine
- **GIVEN** a flow whose `flow_env` declares `gpu_count = 1`, no saved machine with `auto: true`, and a daemon's own machine with `0` GPUs
- **WHEN** `epic.start` omits `flow_env`
- **THEN** the epic ends `refused` before its flow is called, with `error` `ResourceUnmet`

#### Scenario: An agent role nobody filled
- **GIVEN** a flow whose required role `coder` declares `default_agent` `claude/opus:high`
- **WHEN** `epic.start` gives no agent for `coder`
- **THEN** the daemon answers `409` naming `coder` and the flow's `claude/opus:high`, and no agent is started

### Requirement: REQ-DAEMON-013 Layer 3 explicit override precedence with Layer 1 enforcement

WHEN a caller supplies an explicit `flow_env`, `-e`, or `-a` override, the daemon SHALL give that override precedence over flow defaults and auto-selection while enforcing all Layer 1 hard requirements against the chosen binding.

#### Scenario: Explicit override selects a non-opt-in machine that satisfies Layer 1
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` that satisfies all Layer 1 hard requirements
- **WHEN** `epic.start` explicitly specifies `flow_env: "ssh@prod-box/srv/work"` or `envs: {"work": "ssh@prod-box/srv/work"}`
- **THEN** the daemon selects `prod-box` despite `auto: false`

#### Scenario: Explicit override failing Layer 1 is refused without fallback
- **GIVEN** an eligible `auto: true` machine exists and the caller explicitly passes a machine lacking required resources
- **WHEN** the epic brings that machine up
- **THEN** the epic ends as REQ-DAEMON-011 says, with `error` `ResourceUnmet`, and no environment is brought up on the `auto: true` machine

### Requirement: REQ-DAEMON-014 Flow worker execution

WHEN an epic starts, or a call needs what only a flow's code says, the daemon SHALL start a worker process for the flow through the coganchor controller alone, the `[exec].command` of a format 1 flow or the `hmz-flowrt` worker of a format 0 flow, on the resolved `flow_env` for an epic and on this machine otherwise, and exchange every message of `protocol/flow/openrpc.json` with it over the socket and token `HMZ_FLOW_CALLBACK` names.

#### Scenario: Running a format 0 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "0"` and has no `[exec]`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** `hmz.flows.worker` is started by `flows.start` of the coganchor controller with the target `local`, on the Python of REQ-DAEMON-017 or REQ-DAEMON-093
- **AND** the epic runs to its end as one of a format 1 flow does

#### Scenario: Running a format 1 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "1"`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** its `[exec].command` is started in the same way

#### Scenario: What a worker on this machine may reach
- **GIVEN** a flow on this machine that reads a variable of the daemon's environment and a file of the user's
- **WHEN** it runs
- **THEN** it reads both, being held to no fence

#### Scenario: Asking what a flow declares
- **GIVEN** an installed flow and no epic going
- **WHEN** a client calls `flows.get`
- **THEN** a worker on this machine answers `flow.describe` for the entry asked for, the call is answered from it, and that worker is ended

#### Scenario: Running a flow on another machine
- **GIVEN** a flow whose resolved `flow_env` is a reachable remote machine
- **WHEN** the epic starts
- **THEN** the flow's files are put on that machine, in the directory `flow.resolve` answers there
- **AND** the worker is started there by `flows.start`, and its calls reach the runner through `flows.callback` alone

#### Scenario: Worker startup fails
- **GIVEN** a flow whose worker cannot be started or exits before its first call
- **WHEN** the epic starts
- **THEN** the start is aborted with a structured error saying why, and no worker is left running

#### Scenario: Ending a worker
- **GIVEN** a worker waiting in `worker.take`
- **WHEN** its epic has ended or its runner closes
- **THEN** that `worker.take` is answered `stop` true once no call handed out is unanswered, and a worker still there 20 seconds after that answer is killed

#### Scenario: Closing during a flow
- **GIVEN** a flow under way
- **WHEN** its runner closes
- **THEN** `worker.take` hands out `rpc.cancel` for its `flow.run`, and `stop` once that is answered
- **AND** the time `hosts.stop` allows the runner (REQ-DAEMON-026) goes on meanwhile

### Requirement: REQ-DAEMON-015 Standalone hmz-daemon CLI contract

WHEN `hmz-daemon` is invoked, the executable SHALL take the commands and options that the synopsis of `protocol/daemon/hmz-daemon.1.scd` names, and conform to that page for output, readiness signaling, socket ownership and exit codes.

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

### Requirement: REQ-DAEMON-016 Out-of-process driver execution

WHEN the daemon uses an env driver or a harness driver, the daemon SHALL reach it through a child process speaking `protocol/envdriver/openrpc.json` or `protocol/harnessdriver/openrpc.json`, which is the `[exec].command` of a format 1 package and Humanize's Python driver host for a format 0 package, Humanize's own drivers among them.

#### Scenario: Using a format 0 driver
- **GIVEN** an installed driver whose `hmz.toml` says `format = "0"` and names a `[driver] object`
- **WHEN** an environment or a session of that driver is opened
- **THEN** a Python host is started for it and told `format` `0`, its directory and its `object` in `driver.hello`
- **AND** the driver behaves as it did when it was imported

#### Scenario: Using a format 1 driver
- **GIVEN** an installed driver whose `hmz.toml` says `format = "1"`
- **WHEN** an environment or a session of that driver is opened
- **THEN** its `[exec].command` is started and spoken to over its standard input and output

#### Scenario: Naming the owner
- **GIVEN** a runner holding an epic
- **WHEN** it starts a driver process
- **THEN** `driver.hello` names the pid and the start of that runner as `owner`, not of the driver process

#### Scenario: Drivers found in a workspace
- **GIVEN** a driver in a workspace's `.hmz/envdrivers/` that is not installed
- **WHEN** a client calls `envdrivers.list` with that workspace
- **THEN** it is among `skipped`, with the command that installs it, and no process is started for it

#### Scenario: Listing harness drivers
- **GIVEN** an installed harness driver whose code raises as it is loaded
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** a driver process tries to load it, and it is listed with `loads` false and why in `error`
- **AND** every other driver is listed all the same

#### Scenario: Listing a format 1 driver
- **GIVEN** an installed format 1 driver
- **WHEN** a client calls `envdrivers.list` or `harnessdrivers.list`
- **THEN** its `object`, `requires_python` and `site` are empty, its `dependencies` hold nothing and `ready` is true

#### Scenario: A driver that does not answer
- **GIVEN** an env driver that has not answered `driver.info` for 30 seconds
- **WHEN** `machines.drivers` waits for it
- **THEN** that call is cancelled, and the driver is listed with `schema` null and why in `error`

#### Scenario: A driver process dies
- **GIVEN** a driver process with a call waiting
- **WHEN** that process ends unasked
- **THEN** the waiting call fails with an error naming the driver, of kind `EnvUnavailable` for an env driver and `HarnessDropped` for a harness driver
- **AND** the daemon and the runner keep serving, and the next call starts a new process

#### Scenario: Ending a driver process
- **GIVEN** a driver process holding an open environment
- **WHEN** its runner closes
- **THEN** its standard input is closed, and the runner waits for it to take down what it opened and exit, within the time `hosts.stop` allows (REQ-DAEMON-026)

#### Scenario: Opening races closing
- **GIVEN** an `env.open` a driver process has not answered
- **WHEN** its epic is stopped
- **THEN** the call is cancelled, and a sandbox it had opened already is closed

#### Scenario: Listing Humanize's own drivers
- **GIVEN** the drivers of the daemon's release fetched
- **WHEN** a client calls `envdrivers.list` and `harnessdrivers.list`
- **THEN** each of them is listed once, by the call of its type, with `origin` `builtin`, and the other call has it neither listed nor `skipped`

#### Scenario: One of the user's by the same id
- **GIVEN** an installed harness driver of the user's with the id `claude`
- **WHEN** a client calls `harnessdrivers.get` with `claude`
- **THEN** the user's is answered, and Humanize's own is among `shadowed`

### Requirement: REQ-DAEMON-017 Flow worker environment provisioning

WHEN the daemon starts the worker of a format 0 flow, the daemon SHALL run it in a Python virtual environment kept on the worker's machine under `~/.cache/hmz/flow-workers/<digest>/`, holding `hmz-flowrt` of the daemon's release and what the `dependencies` of the flow's `hmz.toml` name, where `<digest>` is derived from the Python version, that release and those `dependencies`.

#### Scenario: First use of a machine
- **GIVEN** a `flow_env`, this machine or a reachable remote one, with no such environment
- **WHEN** the epic starts
- **THEN** the environment is made there with `uv`, or with `python3 -m venv` where that machine has no `uv`, and the worker runs in it

#### Scenario: Reusing an environment
- **GIVEN** a complete environment of the same digest on that machine
- **WHEN** another epic starts there
- **THEN** the worker runs in it and nothing is installed

#### Scenario: A flow with dependencies
- **GIVEN** a flow whose `dependencies` hold `hmz-sdk`, and another flow without `dependencies`
- **WHEN** an epic of each starts on one machine
- **THEN** each runs in an environment of its own, and only the first can import `hmz.sdk`

#### Scenario: Two epics at once
- **GIVEN** a machine with no environment of a digest
- **WHEN** two epics of that digest start there at the same time
- **THEN** each worker runs in a complete environment, and neither install damages the other's

#### Scenario: Provisioning fails
- **GIVEN** a machine on which `hmz-flowrt` or a dependency cannot be installed
- **WHEN** the epic starts
- **THEN** the start is aborted with a structured error saying why, no worker is left running, and the incomplete environment is not taken for a complete one later

### Requirement: REQ-DAEMON-018 Python environment for driver hosts

The daemon SHALL run every driver host of a format 0 driver in a Python virtual environment it keeps under `${XDG_DATA_HOME}/hmz/python/<digest>/`, holding what the lock file of its release's drivers names, on a base Python of version 3.13 or later: the one `HMZ_PYTHON` names or, where it is unset, the one `uv` answers or, where there is no `uv`, the first `python3` on `PATH`.

#### Scenario: A machine with uv alone
- **GIVEN** `uv` on `PATH`, no Python of 3.13 or later, and `HMZ_PYTHON` unset
- **WHEN** a driver of format 0 is used
- **THEN** `uv` fetches a Python, the environment is made on it, and the driver's host runs in it

#### Scenario: A machine without uv
- **GIVEN** no `uv`, and a `python3` of 3.13 on `PATH`
- **WHEN** a driver of format 0 is used
- **THEN** the environment is made with `python3 -m venv` and its `pip`, and the driver's host runs in it

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` naming a Python of 3.13 that has none of Humanize's packages
- **WHEN** a driver of format 0 is used
- **THEN** its host runs in an environment made on that Python, and nothing is installed into that Python itself

#### Scenario: Made already
- **GIVEN** a complete environment of the same digest
- **WHEN** a daemon starts and a driver is used
- **THEN** nothing is installed

#### Scenario: Two at once
- **WHEN** a daemon and a runner make the environment at the same time
- **THEN** both use one complete environment

#### Scenario: No usable Python
- **GIVEN** no `uv`, and no Python of 3.13 or later
- **WHEN** a client completes `session.hello` and calls `machines.drivers`
- **THEN** both are answered, each format 0 driver with `schema` null and an `error` saying which Pythons were tried
- **AND** `machines.discover` for one of them is refused `503`

#### Scenario: A driver for another Python
- **GIVEN** a format 0 driver whose `requires-python` excludes that environment's Python
- **WHEN** a client calls `envdrivers.list`
- **THEN** it is among `skipped` with why

### Requirement: REQ-DAEMON-019 Attach order and replay

WHEN a client calls `epic.attach`, the daemon SHALL answer it with `sub` first and then send, in this order, the welcome, the kept records asked for, every snapshot, `live`, and each later message in the order it happened.

#### Scenario: Attaching for the first time
- **GIVEN** a running epic with kept records
- **WHEN** a client attaches without `since`
- **THEN** every kept record arrives before `live` and none arrives twice

#### Scenario: Attaching again after a cut
- **GIVEN** a client that saw records up to `seq` of an epoch
- **WHEN** it attaches with `since` naming both
- **THEN** only records after `seq` are replayed

#### Scenario: The place asked for is gone
- **GIVEN** `since` names another epoch, or records no longer kept
- **WHEN** the client attaches
- **THEN** every kept record is replayed

#### Scenario: Asking for no history
- **GIVEN** a running epic with kept records
- **WHEN** a client attaches with `replay` false
- **THEN** it gets the welcome, the snapshots and `live`, and no earlier record

### Requirement: REQ-DAEMON-020 Session fallen behind

IF more than 64 MiB wait to be sent to one session, THEN the daemon SHALL drop its waiting notifications, keep every response, and end each of its subscriptions with a message saying that it fell too far behind.

#### Scenario: A client that stops reading
- **GIVEN** two clients attached to one epic, one of which reads nothing
- **WHEN** more than 64 MiB wait for that one
- **THEN** its subscription ends `gone` with `too far behind; attach again`, and its responses still arrive once it reads
- **AND** the other client misses no message

### Requirement: REQ-DAEMON-021 Session opening

WHILE no `session.hello` has arrived on a session, the daemon SHALL refuse every other call on it with error `-32600`.

#### Scenario: Calling before hello
- **GIVEN** a new connection to `daemon.sock`
- **WHEN** its first call is not `session.hello`
- **THEN** the daemon answers `-32600` and carries out nothing

#### Scenario: Not waiting for the answer
- **GIVEN** a new connection
- **WHEN** a client sends `session.hello` and another call right behind it
- **THEN** both are answered

#### Scenario: A protocol the daemon does not speak
- **GIVEN** a client of another major version, or of a later minor one
- **WHEN** it calls `session.hello`
- **THEN** the daemon answers `426` with its own version in `data.protocol`

#### Scenario: A second hello
- **GIVEN** a session that completed `session.hello`
- **WHEN** it calls it again
- **THEN** the daemon answers `-32600` and the session stays as it was

### Requirement: REQ-DAEMON-022 Cancelling a call

WHEN a client sends `session.cancel` for a call still running, the daemon SHALL answer that call exactly once, with error `-32800` where it was given up and with its own answer where it was carried on or had finished.

#### Scenario: Cancelling a call that runs
- **GIVEN** a call not yet answered
- **WHEN** the client sends `session.cancel` with its id
- **THEN** that id is answered once, `-32800` or its own result, and the notification itself gets no answer

#### Scenario: Cancelling too late
- **GIVEN** a call already answered, or an id never used
- **WHEN** the client sends `session.cancel` with that id
- **THEN** nothing is sent

#### Scenario: Closing the connection
- **GIVEN** a session with calls running
- **WHEN** its connection closes
- **THEN** those calls are cancelled

### Requirement: REQ-DAEMON-023 Ingress admission by a held secret

WHEN a connection to `ingress.sock` opens with its preamble, the daemon SHALL serve it only while the `device` it names is a secret the daemon holds, as an untrusted session of that device.

#### Scenario: A device unknown
- **GIVEN** a preamble naming no held secret, or naming `local`
- **WHEN** the connection opens
- **THEN** it is closed and nothing is written to it

#### Scenario: Revoking a secret in use
- **GIVEN** a session admitted by a secret
- **WHEN** `secrets.revoke` or `secrets.rotate` names that secret
- **THEN** that session is closed before the call is answered

#### Scenario: Managing secrets from an untrusted session
- **GIVEN** a session admitted through `ingress.sock`
- **WHEN** it calls a method of `secrets.*`
- **THEN** the daemon answers `403`

### Requirement: REQ-DAEMON-024 Unreadable settings and secrets kept

IF `settings.toml` or `secrets.json` is there but cannot be read or parsed, THEN the daemon SHALL refuse with an error every call that would write that file and leave its bytes unchanged.

#### Scenario: Broken settings
- **GIVEN** a `settings.toml` that is not TOML
- **WHEN** a client calls a method that changes settings
- **THEN** the call fails with an error naming the file, and the file is byte for byte what it was

#### Scenario: Broken secrets
- **GIVEN** a `secrets.json` that is not JSON
- **WHEN** a client calls `secrets.generate`
- **THEN** the call fails, the file is byte for byte what it was, and no device is admitted through `ingress.sock`

### Requirement: REQ-DAEMON-025 Runners outlive the daemon

WHEN the daemon ends while runners are running, the daemon SHALL leave them and what they hold running for the next daemon of this machine to take over.

#### Scenario: Restarting the daemon during an epic
- **GIVEN** an epic with a turn open
- **WHEN** the daemon ends and another starts
- **THEN** `hosts.list` shows the same host with the same pid, and the turn goes on
- **AND** a client attaching with `since` of the same epoch gets only what it missed

#### Scenario: A second runner for one host
- **GIVEN** a runner holding a workspace's host
- **WHEN** another runner says `runners.hello` for it
- **THEN** the daemon answers `409` and the first keeps it

#### Scenario: A runner of an earlier release
- **GIVEN** a runner started by an earlier release
- **WHEN** a client attaches to its epic, and then asks for a new epic on that host
- **THEN** the attach works and the `epic.start` is refused `409`

### Requirement: REQ-DAEMON-026 Dead runner settled

IF a runner ends without having closed what it held, THEN the daemon SHALL end what is left of its process group, wait until no flow worker and no CLI it had started on this machine is left, 10 seconds at most, then write each epic and chat it left without an end as ended `failed`, with a line saying so in that one's `host.log`, and then remove the runner's record.

#### Scenario: A runner is killed
- **GIVEN** a runner with an epic running
- **WHEN** it is killed
- **THEN** the epic is listed as ended `failed` and its clients are told
- **AND** `epic.start` with `resume` can carry it on where it saved progress

#### Scenario: What a killed runner had started
- **GIVEN** a runner with a flow worker, a CLI in a turn, and a driver process holding a container
- **WHEN** the runner is killed
- **THEN** the flow worker and the CLI are gone before the epic is listed as ended
- **AND** the driver process, in a session of its own, is not killed: it takes the container down as its standard input ends

#### Scenario: It died while no daemon ran
- **GIVEN** a runner killed after the daemon ended
- **WHEN** the next daemon starts
- **THEN** it settles that runner's epics in the same way

#### Scenario: A runner that does not close
- **GIVEN** `hosts.stop` was called on a runner that is still there 20 seconds later
- **WHEN** that time is over
- **THEN** its process group is sent `SIGTERM`, and `SIGKILL` 20 seconds after that

### Requirement: REQ-DAEMON-027 Idle exit

WHILE a detached daemon has no session and no runner, the daemon SHALL exit 2 seconds after the last of them went, or 60 seconds after it started where none ever came.

#### Scenario: The last client leaves
- **GIVEN** a daemon started by `hmz-daemon daemon`, with no runner
- **WHEN** its last session closes and 2 seconds pass
- **THEN** it exits with status `0` and removes its sockets and `daemon.json`

#### Scenario: Run in the foreground
- **GIVEN** a daemon started by `hmz-daemon run`
- **WHEN** it has no session and no runner
- **THEN** it keeps running

#### Scenario: A later release was installed
- **GIVEN** a detached daemon with runners, none of an `ai:` slot, and no session for 2 seconds
- **WHEN** `${XDG_DATA_HOME}/hmz/programs/` holds an `hmz-daemon` in the directory of a later version than its own
- **THEN** it exits and leaves its runners running

### Requirement: REQ-DAEMON-028 Epic endings

WHEN an epic ends, the daemon SHALL send each attached client one `ended` message whose `how` is `done`, `stopped`, `budget`, `refused`, `failed` or `crashed`, and write in the epic's record `done` for `done`, `stopped` for `stopped` and `budget`, and `failed` for the others.

#### Scenario: The flow returns
- **GIVEN** a running epic
- **WHEN** its flow returns
- **THEN** each client gets `ended` with `how` `done`

#### Scenario: Stopping
- **GIVEN** a running epic with a turn open
- **WHEN** a client calls `epic.stop`
- **THEN** the turn is interrupted, clients are told the epic is stopping, and `ended` with `how` `stopped` follows once its flow has unwound

#### Scenario: Forcing
- **GIVEN** an epic that is stopping with a turn still open
- **WHEN** a client calls `epic.force`
- **THEN** the sessions with a turn open are closed and the answer says how many in `closed`

#### Scenario: The budget is used up
- **GIVEN** an epic with a budget
- **WHEN** its use reaches it
- **THEN** each client gets `ended` with `how` `budget`

#### Scenario: The flow raises an error
- **GIVEN** a running epic
- **WHEN** its flow raises an error of `hmz.flows`
- **THEN** each client gets `ended` with `how` `failed` and the class of the error

#### Scenario: The flow raises any other error
- **GIVEN** a running epic
- **WHEN** its flow raises an error that is not of `hmz.flows`
- **THEN** each client gets `ended` with `how` `crashed`, and the record says `failed`

#### Scenario: Returning as it is stopped
- **GIVEN** an epic that is stopping
- **WHEN** its flow catches the interruption and returns
- **THEN** each client gets one `ended`, with `how` `done`

### Requirement: REQ-DAEMON-029 Resuming an epic once

WHEN clients call `epic.start` with `resume` naming one ended epic, the daemon SHALL let exactly one of them carry it on, whatever number ask and in whatever order.

#### Scenario: Two clients at once
- **GIVEN** an ended epic with saved progress
- **WHEN** two clients resume it at the same time
- **THEN** one epic goes on from it, and the other start is refused `409` or its epic ends with `how` `refused`

#### Scenario: Nothing was saved
- **GIVEN** an ended epic that saved no progress
- **WHEN** a client resumes it
- **THEN** the daemon answers `409` with `data.unsaved` true and the epic is left as it was

#### Scenario: Its record cannot be read
- **GIVEN** an ended epic whose record, `epic.jsonl`, cannot be read whole
- **WHEN** a client resumes it
- **THEN** the daemon answers `503` with `data.unreadable` true and the files are left as they were

#### Scenario: Its saved progress cannot be read
- **GIVEN** an ended epic whose record can be read and whose saved progress, `resume.jsonl`, is damaged
- **WHEN** a client resumes it
- **THEN** the daemon answers `409` saying that its saved progress cannot be read, with neither `data.unreadable` nor `data.unsaved`, and the files are left as they were

### Requirement: REQ-DAEMON-030 Line queue and steering

WHEN a client sends a line with `epic.say`, the daemon SHALL give it to one waiting `listen` question or to one turn of its addressee, holding it until there is one, and record once what became of it: `answered`, `said`, `unheld`, `unsaid` or `dropped`.

#### Scenario: Steering an open turn
- **GIVEN** a turn whose harness takes lines while it runs
- **WHEN** a client says a line to that agent
- **THEN** the turn gets it and `said` is recorded

#### Scenario: Nobody is working
- **GIVEN** an addressee with no turn open
- **WHEN** a client says a line to it
- **THEN** every client sees it queued until its next turn takes it

#### Scenario: Taking a line back
- **GIVEN** a line still queued
- **WHEN** a client calls `epic.unsay` with its id
- **THEN** its text is answered, `unsaid` is recorded and no turn gets it
- **AND** the same call for a line a turn already took is refused `409`

#### Scenario: The turn ends as a line is handed over
- **GIVEN** a line taken from the queue for an open turn
- **WHEN** the turn ends before anything of the line was written
- **THEN** the line is first in the queue again, for the next turn
- **AND** one that was written, and that the turn had not taken as it ended, is recorded `unheld` and given to no other turn

#### Scenario: A harness that refuses a line
- **GIVEN** an open turn whose harness has nowhere to put a line
- **WHEN** a client says a line to that agent
- **THEN** `refused` is recorded with why, and the line is first in the queue again

#### Scenario: The epic ends first
- **GIVEN** a line still queued
- **WHEN** the epic stops or ends
- **THEN** it is recorded `dropped`

### Requirement: REQ-DAEMON-031 Answering a question

WHEN clients answer a question of an epic, the daemon SHALL accept the first answer that fits the question's form and refuse every later one with `409`.

#### Scenario: An answer that does not fit
- **GIVEN** an open question with a form
- **WHEN** a client answers with a value the form does not allow
- **THEN** the daemon answers `400` with `data.errors` and the question stays open

#### Scenario: A role somebody else has claimed
- **GIVEN** a question to a role one client has claimed
- **WHEN** another client answers it
- **THEN** the daemon answers `409` and the question stays open

#### Scenario: The person is away
- **GIVEN** an open question to a role
- **WHEN** `epic.afk` sets that role away
- **THEN** the question is `withdrawn` with the reason `away`

#### Scenario: A secret field
- **GIVEN** a question whose form has a secret field
- **WHEN** a client answers it
- **THEN** the flow gets the value, and the `answered` message every client gets shows `***` in its place

### Requirement: REQ-DAEMON-032 Chats folding away

WHEN a chat has been between turns with no client attached for 60 seconds, the daemon SHALL fold it away and keep its record and its harness session, so that it can be carried on.

#### Scenario: Carrying on
- **GIVEN** a folded chat
- **WHEN** a client calls `chat.start` with `resume` naming it
- **THEN** the chat goes on with what was said before

#### Scenario: Speaking to a folded chat
- **GIVEN** a chat this daemon saw fold away
- **WHEN** a client calls `chat.say` on it
- **THEN** the daemon answers `409` saying to carry it on with `chat.start`

#### Scenario: Speaking during a turn
- **GIVEN** a chat with a turn open
- **WHEN** a client says a line
- **THEN** the turn gets it where its harness takes lines while it runs, and the next turn gets it otherwise

### Requirement: REQ-DAEMON-033 Terminals outlive their viewers

WHEN the last client looking at a terminal leaves, the daemon SHALL keep its program running and the last 256 KiB of its output for the next client to open it, until nobody has looked at it for 600 seconds or its environment or host closes.

#### Scenario: Coming back
- **GIVEN** a terminal whose client left while its program was printing
- **WHEN** a client calls `env.term.open` with its `term`
- **THEN** it gets the output kept and then the new output

#### Scenario: Nobody comes back
- **GIVEN** a terminal whose last client left
- **WHEN** 600 seconds pass
- **THEN** its program is ended, and `env.term.open` with its `term` is refused

#### Scenario: A client that reads slowly
- **GIVEN** a client that acknowledges no output
- **WHEN** 1 MiB has been sent to it
- **THEN** it is sent no more until it acknowledges some

#### Scenario: A paired device
- **GIVEN** a session admitted by a secret, and the setting `envs.paired_terminals` not true
- **WHEN** it calls `env.term.open`
- **THEN** the daemon answers `409` and starts nothing

### Requirement: REQ-DAEMON-034 Git rewind guard

WHILE a session working in an environment has a turn open, the daemon SHALL refuse `env.git.rewind` there with `409` and leave its commit, index and files unchanged.

#### Scenario: Rewinding under a working agent
- **GIVEN** an agent with a turn open in a workspace
- **WHEN** a client calls `env.git.rewind` there
- **THEN** the daemon answers `409` and nothing there has changed

#### Scenario: Rewinding when nobody works
- **GIVEN** no turn open there, and an ignored file and a `.hmz/` directory
- **WHEN** a client calls `env.git.rewind`
- **THEN** its commit, index and files are those of the snapshot, and the ignored file and `.hmz/` are untouched

### Requirement: REQ-DAEMON-035 File handles

The daemon SHALL let only the session that opened a file handle use it, and end the handle with that session, with `files.close`, after 600 seconds unused, or once a method has taken its file.

#### Scenario: A handle of another session
- **GIVEN** a handle one session opened
- **WHEN** another session reads or writes it
- **THEN** the daemon answers `404`

#### Scenario: Writing out of order
- **GIVEN** a handle opened to write with a declared size
- **WHEN** the client writes at another offset than the end
- **THEN** the daemon answers `409` naming the offset to write at
- **AND** a write past the declared size is refused `413`

### Requirement: REQ-DAEMON-036 Bundles without credentials

WHEN the daemon writes a `.hmzepic` bundle, the daemon SHALL replace with `[redacted]`, in every file of it but the artifacts, each text shaped as a known credential and each account value of 8 or more characters that is not the name of the flow, harness, model, effort or account that ran.

#### Scenario: A key in an agent's log
- **GIVEN** an epic whose session log holds the API key of its account
- **WHEN** a client calls `runs.bundle` for it
- **THEN** no file of the bundle holds that key, its manifest included

#### Scenario: Asking for artifacts
- **GIVEN** an epic with published artifacts
- **WHEN** a client calls `runs.bundle` with `artifacts` true
- **THEN** the artifacts are carried byte for byte

#### Scenario: Importing a damaged bundle
- **GIVEN** a file that is no bundle, or a damaged one
- **WHEN** a client calls `runs.import` with it
- **THEN** the daemon answers `400` and has written nothing

#### Scenario: Importing an epic already here
- **GIVEN** a bundle of an epic this machine has
- **WHEN** a client calls `runs.import` with it
- **THEN** the daemon answers `409` with its name in `data.name` and leaves the epic as it was

### Requirement: REQ-DAEMON-037 Backups

WHEN a backup of an epic is due, by the policy of a target or by a call of `runs.backup`, the daemon SHALL queue a push of the files its bundle would hold, never an artifact's bytes, to each target, under `<machine>/<workspace>/<epic>/`, and record for each target whether it worked.

#### Scenario: A target that cannot be reached
- **GIVEN** an epic with two targets to back up to at its end, one unreachable
- **WHEN** it ends
- **THEN** its own ending is unaffected, one `backed` record says `ok` and the other says `error`

#### Scenario: Backing up by hand
- **GIVEN** an ended epic and a target
- **WHEN** a client calls `runs.backup`
- **THEN** it is answered without waiting for the push

#### Scenario: No target
- **GIVEN** no backup target is set
- **WHEN** a client calls `runs.backup`
- **THEN** the daemon answers `409`

### Requirement: REQ-DAEMON-038 Traces

WHEN a client calls `runs.traced`, the daemon SHALL answer a file handle to the trace of the time asked for, and write that trace under `traces/` of the epic only where `keep` is true.

#### Scenario: Looking without keeping
- **GIVEN** an epic with turns
- **WHEN** a client calls `runs.traced` with `keep` false
- **THEN** the handle reads the trace, `at` is empty, and the epic's directory is unchanged

#### Scenario: Keeping one
- **GIVEN** the same epic
- **WHEN** a client calls `runs.traced` with `keep` true
- **THEN** the trace is also in `traces/`, and `at` says where

#### Scenario: A time that cannot be read
- **GIVEN** the same epic
- **WHEN** a client asks for the time `sometime`
- **THEN** the daemon answers `400` with `Cannot parse time: sometime.`

### Requirement: REQ-DAEMON-039 Notices

WHEN an epic or a turn of a chat ends, or a question starts waiting for a person, the daemon SHALL send every `notices.subscribe` client a notice with an id higher than every earlier one, restarts of the daemon included, and keep the latest 200.

#### Scenario: Coming back
- **GIVEN** a client that saw notices up to an id
- **WHEN** it subscribes with `after` naming that id
- **THEN** it gets the kept notices after it first, and then new ones

#### Scenario: Starting a daemon
- **GIVEN** a question that was open before the daemon started
- **WHEN** the daemon starts
- **THEN** no notice is made of it

### Requirement: REQ-DAEMON-040 Accounts kept

WHEN `accounts.login` or `accounts.create` succeeds, the daemon SHALL keep the account under its data directory in a directory of mode `0700`, for this and every later daemon of the machine.

#### Scenario: Restarting
- **GIVEN** an account just made
- **WHEN** the daemon ends and another starts
- **THEN** `accounts.list` lists it and a turn can use it

#### Scenario: Listing accounts
- **GIVEN** an account with an API key
- **WHEN** a client calls `accounts.list`
- **THEN** the answer names the key's variable and not its value, as every answer but that of `accounts.login` does

#### Scenario: A name that is taken
- **GIVEN** an account of a CLI
- **WHEN** a client calls `accounts.create` with that CLI and name, or `accounts.login` with them and another way in
- **THEN** the daemon answers `409` and the first is unchanged

### Requirement: REQ-DAEMON-041 Virtual nous kept

WHEN `nous.set` is called with a valid virtual nous, the daemon SHALL write it whole to `settings.toml`, for this and every later daemon of the machine.

#### Scenario: An invalid one
- **GIVEN** a virtual nous naming one that does not exist, or leading back to itself
- **WHEN** a client calls `nous.set` with it
- **THEN** the daemon answers `400` and `settings.toml` is unchanged

#### Scenario: Clearing one in use
- **GIVEN** a virtual nous another one names
- **WHEN** a client calls `nous.clear` for it
- **THEN** the daemon answers `400` and `settings.toml` is unchanged

### Requirement: REQ-DAEMON-042 Installing flows and drivers

WHEN a flow or a driver is installed or updated, the daemon SHALL put it in place by one rename, after its files are complete and a driver's dependencies are installed, so that a failed install leaves what was there before.

#### Scenario: Updating fails
- **GIVEN** an installed driver of one version
- **WHEN** an update to another fails to install its dependencies
- **THEN** the call fails saying why, and the first version is still installed and usable

#### Scenario: An epic is going
- **GIVEN** an epic going on this machine
- **WHEN** a client installs, updates or removes a flow or a driver
- **THEN** the daemon answers `409` and changes nothing

#### Scenario: No version is named
- **GIVEN** a flowverse offering a flow whose repository has the tags `v1.2.0`, `v1.10.0` and `v2.0.0-rc.1`
- **WHEN** a client calls `flowverses.install` with `version` empty
- **THEN** `v1.10.0` is installed

#### Scenario: Installing a format 0 driver
- **GIVEN** a driver package whose `hmz.toml` says `format = "0"`
- **WHEN** a client installs it
- **THEN** it is installed and listed, and the daemon has loaded none of its code

#### Scenario: A driver holding symbolic links
- **GIVEN** a driver package with a symbolic link in it
- **WHEN** a client installs it
- **THEN** the daemon answers `400` and installs nothing

### Requirement: REQ-DAEMON-043 Failed attempts of a turn

WHEN an attempt of a turn fails, the daemon SHALL take the turn again as the nous of its agent says for the `data.fault` of that failure, at the same route or in a session at the next one, and fail the turn with the last failure once that nous has nowhere left.

#### Scenario: Trying again
- **GIVEN** an agent whose nous has `tries` 2, and a flow awaiting `agent.run`
- **WHEN** its `turn.start` fails with fault `throttled`
- **THEN** after a wait another `turn.start` goes to the same session, and clients are told of the wait and why
- **AND** `agent.run` is answered once, with what the second attempt said

#### Scenario: Going on elsewhere
- **GIVEN** a virtual nous whose edge for `refused` leads to another account
- **WHEN** the first account's attempt fails with fault `refused`
- **THEN** the turn is taken in a new conversation of that account

#### Scenario: Another attempt cannot help
- **WHEN** an attempt fails with `data.final` true
- **THEN** the turn fails with that failure, and no other attempt is made

#### Scenario: Cut off
- **GIVEN** a turn waiting to be tried again
- **WHEN** its epic is stopped or a limit over it stops it
- **THEN** no other attempt is made

### Requirement: REQ-DAEMON-044 Spending counted and limited

WHEN a harness driver sends `turn.usage`, the daemon SHALL price it by the epic's price list, count it in place of the attempt's last one on the turn, its flow call and every call around it, and cancel the turn at once where a limit that is not graceful is reached, on the turn or on any call around it, whatever a tighter graceful limit has left.

#### Scenario: A limit reached in a turn
- **GIVEN** a flow call with a `cost` limit that is not graceful
- **WHEN** a `turn.usage` brings what it spent to that limit
- **THEN** the turn's `turn.start` is cancelled and `agent.run` is answered with `data.kind` `CostExceeded`

#### Scenario: A graceful limit
- **GIVEN** the same limit, graceful
- **WHEN** it is reached during a turn
- **THEN** that turn ends as it would have, and the next `agent.run` under the limit is answered with `CostExceeded` before anything is sent to a harness

#### Scenario: Strict cost caps
- **GIVEN** the setting `strict_cost_caps` on, and a turn under a finite `cost` limit
- **WHEN** a `turn.usage` holds spending that cannot be counted or priced as that setting takes it
- **THEN** the turn's `turn.start` is cancelled and `agent.run` is answered with `CostUnknown`, graceful or not

#### Scenario: A report after the turn
- **GIVEN** a turn already answered
- **WHEN** a `turn.usage` under its `turn_id` arrives
- **THEN** it counts on that turn and the calls it was taken under

#### Scenario: Spending nobody can tell
- **GIVEN** a turn whose driver process died
- **WHEN** the flow reads the usage of its session
- **THEN** `cost_complete` is false

#### Scenario: A hard limit around a tighter graceful one
- **GIVEN** an epic with a `cost` limit of 5 that is not graceful, and in it a flow call with a graceful `cost` limit of 1
- **WHEN** one turn in that call brings what the epic spent to 5
- **THEN** that turn's `turn.start` is cancelled and `agent.run` is answered with `CostExceeded`

### Requirement: REQ-DAEMON-045 Lists fetched as the daemon starts

WHEN the daemon has started to serve, the daemon SHALL fetch every flowverse nobody has edited and, unless `scan_harnesses` is `false`, ask every installed harness not asked before for its models, once, while it answers calls as it does otherwise.

#### Scenario: A flow has a newer version
- **GIVEN** an installed flow of a flowverse that has offered a newer version since it was last fetched
- **WHEN** the daemon starts and the flowverse can be reached
- **THEN** `flowverses.list` tells of the newer version, with no client having called `flowverses.fetch`

#### Scenario: No network
- **GIVEN** a flowverse that cannot be reached
- **WHEN** the daemon starts
- **THEN** it answers calls without waiting for the fetch
- **AND** `flowverses.list` answers what was fetched last

#### Scenario: A flowverse somebody edited
- **GIVEN** a fetched flowverse whose files a person has changed
- **WHEN** the daemon starts
- **THEN** its files are as that person left them

#### Scenario: The scan is turned off
- **GIVEN** `scan_harnesses = false` in `settings.toml`, and an installed harness nobody has asked for its models
- **WHEN** the daemon starts
- **THEN** that harness is not asked

### Requirement: REQ-DAEMON-046 Setup command of a package

WHEN a format 1 package with an `[exec].setup` is installed or updated, the daemon SHALL run that command once in the copy to be installed, before the rename of REQ-DAEMON-042.

#### Scenario: A package that is built
- **GIVEN** a format 1 flow whose `[exec].setup` writes a program into its directory
- **WHEN** a client installs it
- **THEN** the installed flow holds that program

#### Scenario: Setup fails
- **GIVEN** an installed version of a package, and an update whose `[exec].setup` exits with status 1
- **WHEN** a client updates it
- **THEN** the daemon answers `400` with what the command wrote last, and the installed version is as it was

#### Scenario: What it leaves cannot be moved
- **GIVEN** an `[exec].setup` that writes a script whose first line names the directory it ran in
- **WHEN** a client installs the package
- **THEN** the daemon answers `400` naming that file, and installs nothing

#### Scenario: What it is told
- **GIVEN** a daemon whose environment holds `ANTHROPIC_API_KEY`
- **WHEN** an `[exec].setup` runs
- **THEN** its environment does not hold that variable

#### Scenario: A driver whose setup leaves a link
- **GIVEN** a driver package whose `[exec].setup` leaves a symbolic link in its directory
- **WHEN** a client installs it
- **THEN** the daemon answers `400` and installs nothing

### Requirement: REQ-DAEMON-047 Repositories over protected connections only

IF a flowverse, a flow or a driver is named by a `git+` URL, or a skill to be fetched by a URL, whose scheme is not `https`, `ssh` or `file`, THEN the daemon SHALL refuse it, naming the scheme, and start no `git`. A skill named as `<user>@<host>:<path>` is of the scheme `ssh`, and one named by a path of the scheme `file`.

#### Scenario: Plain http
- **WHEN** a client calls `envdrivers.install` with the source `git+http://example.com/driver`
- **THEN** the daemon answers `400` naming `http`, and installs nothing

#### Scenario: Over ssh with a key an agent holds
- **GIVEN** a repository that only a key held by the user's ssh agent can read
- **WHEN** a client calls `envdrivers.install` with its `git+ssh://` URL
- **THEN** the driver is installed

#### Scenario: A skill over plain http
- **GIVEN** a flow with a role that names the skill `http://example.com/skills#one`
- **WHEN** a client installs that flow, or starts an epic of it where it is not installed
- **THEN** it is refused naming `http`, and no `git` is started for it

#### Scenario: A flow installed before with such a skill
- **GIVEN** an installed flow that names the skill `http://example.com/skills#one` and holds it since it was installed
- **WHEN** a client starts an epic of it
- **THEN** the agent of that role has the skill, and no `git` is started for it

#### Scenario: A skill of a repository on this machine
- **GIVEN** a role that names the skill `/srv/skills#one`, `/srv/skills` being a repository that holds `skills/one`
- **WHEN** an epic of that flow starts
- **THEN** the agent of that role has the skill

#### Scenario: A skill of a private repository
- **GIVEN** a role that names a skill by an `ssh://` URL or as `git@<host>:<path>#<skill>`, of a repository that only a key held by the user's ssh agent can read
- **WHEN** an epic of that flow starts
- **THEN** the agent of that role has the skill

### Requirement: REQ-DAEMON-048 Hooks of a backed up tree

WHEN the daemon pushes a backup, the daemon SHALL run no git hook that is held inside the tree backed up, whatever the user's git configuration names.

#### Scenario: Hooks among the files of the repository
- **GIVEN** a user whose `core.hooksPath` is a relative path, and a backup repository holding a `pre-push` at that path
- **WHEN** a backup is pushed
- **THEN** that `pre-push` is not run

#### Scenario: A target that keeps large files by Git LFS
- **GIVEN** a target whose `.gitattributes` has files kept by Git LFS, and `git-lfs` installed for the user
- **WHEN** a backup with such a file is pushed and its `backed` record says `ok`
- **THEN** the bytes of that file are on the server

### Requirement: REQ-DAEMON-049 A dead runner's group killed once

IF the record of a runner that died says `group_killed`, THEN the daemon SHALL send no signal to the process group of its number.

#### Scenario: The daemon ended while it settled a runner
- **GIVEN** a runner that died, whose record says `group_killed` true, and another program that has its number since
- **WHEN** the next daemon starts
- **THEN** it settles that runner's epics, and the other program runs on

### Requirement: REQ-DAEMON-050 A backup given up leaves nothing at work

IF the `git` of a backup is out of time or given up, THEN the daemon SHALL kill it and each descendant of it that is in its process group or in that of the epic's process.

#### Scenario: A hook that never ends
- **GIVEN** a backup target whose push runs a hook that starts a program and never ends
- **WHEN** the time of that backup is over
- **THEN** the epic's record says that the backup failed, and neither the hook nor that program is running

#### Scenario: A hook that starts one program after another
- **GIVEN** a backup target whose push runs a hook that starts one program after another, each of which runs on, and never ends
- **WHEN** the time of that backup is over
- **THEN** none of those programs is running

### Requirement: REQ-DAEMON-051 Proxies named in small letters

WHERE a proxy variable is set in small letters and not in capitals, the daemon SHALL take it as it takes the one in capitals for every `git` it starts, for the price list and for the news of releases.

#### Scenario: Only the small name is set
- **GIVEN** `https_proxy` naming a proxy, and none of the names in capitals set
- **WHEN** a client calls `flowverses.fetch` for a `git+https://` flowverse
- **THEN** the connection is asked of that proxy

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

#### Scenario: What is no part of a sign-in
- **GIVEN** a daemon with `AWS_SECRET_ACCESS_KEY` and `OPENAI_API_KEY` in its environment
- **WHEN** it starts `git` for a backup
- **THEN** that `git` has neither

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

### Requirement: REQ-DAEMON-054 Standard error of a CLI told

WHEN a harness driver sends a `turn.printed` for a session of an epic, the daemon SHALL tell its `text` to every client attached to that epic as one `printed` record, in the order they came.

#### Scenario: A warning of a CLI
- **GIVEN** a client attached to an epic
- **WHEN** a driver sends `turn.printed` with `text` `warn: no such setting` for a session of it
- **THEN** the client is told one `printed` record whose `text` is `warn: no such setting`

#### Scenario: A line outside a turn
- **GIVEN** a client attached to an epic
- **WHEN** a driver sends `turn.printed` with `turn_id` null for a session of it
- **THEN** the client is told it as it is told a line of a turn

#### Scenario: A client that attaches later
- **GIVEN** an epic in which a line of a CLI was told
- **WHEN** a client attaches and that record is still kept
- **THEN** the client is told it among the history records

#### Scenario: A driver that sends none
- **GIVEN** a driver that never sends `turn.printed`
- **WHEN** an epic runs on it
- **THEN** the epic ends as it does without that notification, and no `printed` record tells what its CLI wrote

#### Scenario: A session nobody has
- **GIVEN** a driver that sends `turn.printed` for a session of no epic
- **WHEN** the daemon reads it
- **THEN** no client is told it, and the driver goes on

### Requirement: REQ-DAEMON-055 No credential in what a CLI wrote

IF the `text` of a `turn.printed` holds a text shaped as a known credential, or a line of 8 or more characters of a value of the `env` of the session's account, THEN the daemon SHALL put `[redacted]` in its place before it tells or keeps that text.

#### Scenario: A driver that struck out nothing
- **GIVEN** a driver that sends `turn.printed` with a value of the `env` of the session's account in `text`
- **WHEN** a client attached to the epic is told it
- **THEN** the `printed` record holds `[redacted]` in its place

#### Scenario: A client that attaches later
- **GIVEN** an epic in which such a line was told
- **WHEN** a client attaches
- **THEN** no history record holds that value

### Requirement: REQ-DAEMON-065 Project flows of every workspace of a repository

WHEN a client or a flow rewinds an environment in a git repository, the daemon SHALL leave every file below a directory named `.hmz` of that working tree unchanged, be it tracked by git or not.

#### Scenario: Rewinding beside another workspace
- **GIVEN** a repository with the workspaces `a` and `b`, and a snapshot taken in `a` before `b/.hmz/flows/` was written
- **WHEN** a client calls `env.git.rewind` in `a` with that snapshot
- **THEN** `b/.hmz/flows/` is as it was before the call

#### Scenario: Rewinding a tracked flow of another workspace
- **GIVEN** a file below `b/.hmz/` that git tracks and that differs from the one of an earlier commit
- **WHEN** a flow calls `env.rewind` in `a` with that commit
- **THEN** the file is as it was before the call
- **AND** the index has the one of that commit

### Requirement: REQ-DAEMON-066 Project flows in a snapshot

WHEN a flow snapshots an environment in a git repository, the daemon SHALL record of a directory named `.hmz` of that working tree nothing that the index has not.

#### Scenario: A snapshot beside another workspace
- **GIVEN** a repository with the workspaces `a` and `b`, and an untracked file below `b/.hmz/`
- **WHEN** a flow calls `env.snapshot` in `a`
- **THEN** the commit of the snapshot has no file of that name

### Requirement: REQ-DAEMON-058 A mirror of the user's own

WHERE the user's own git configuration has `git` ask another URL instead of that of a flowverse, a flow, a driver or a skill, the daemon SHALL fetch it from there, whatever the scheme of that URL. REQ-DAEMON-047 is of the URL it is named by.

#### Scenario: A mirror over plain http
- **GIVEN** a user whose git configuration has `url.http://mirror.example/.insteadOf` set to `https://github.com/`
- **WHEN** a client calls `flowverses.add` with `git+https://github.com/me/flows`
- **THEN** it is fetched from `mirror.example` and added

#### Scenario: A skill behind the mirror
- **GIVEN** the same user, and a flow with a role that names the skill `https://github.com/me/skills#one`
- **WHEN** a client installs that flow
- **THEN** it is installed with that skill, fetched from `mirror.example`

### Requirement: REQ-DAEMON-059 No plain http by a redirect

IF a server that `git` asks over `https` sends it on to another scheme, THEN the daemon SHALL fetch nothing from there, whatever the user's git configuration allows.

#### Scenario: A server that sends git on to plain http
- **GIVEN** a server that answers `https://example.com/flows` with a redirect to `http://example.com/flows`
- **WHEN** a client calls `flowverses.add` with `git+https://example.com/flows`
- **THEN** the daemon answers `400`, and nothing is asked of `example.com` over `http`

### Requirement: REQ-DAEMON-062 One writer of the settings at a time

WHEN it writes `settings.toml`, the daemon SHALL hold an exclusive lock on `.settings.toml.lock` beside it, for which it waits at most 30 seconds, from reading the file to replacing it as a whole.

#### Scenario: Two programs write at once
- **GIVEN** another program that holds the lock and is about to write a key of its own
- **WHEN** a client calls `settings.set` with `details` set to `true`
- **THEN** `settings.toml` holds both changes once both are done

#### Scenario: A home nothing was written in yet
- **GIVEN** no `settings.toml` and no `.settings.toml.lock`
- **WHEN** a client calls `settings.set` with `details` set to `true`
- **THEN** `settings.toml` and an empty `.settings.toml.lock` are there, each of mode 0600, and nothing else is left beside them

### Requirement: REQ-DAEMON-063 A glob brings back no ignored file

WHERE the workdir is in a git repository, the daemon SHALL answer `env.search` with matches in none but the files `git ls-files -co --exclude-standard` lists, whether a `glob` is given or not.

#### Scenario: A glob that fits an ignored file
- **GIVEN** a git repository whose `.gitignore` has `dist/`, and the word `needle` in `src/a.js` and in `dist/a.js`
- **WHEN** a client calls `env.search` with the query `needle` and the glob `*.js`
- **THEN** the matches name `src/a.js` and not `dist/a.js`

#### Scenario: The name of an ignored file is not UTF-8
- **GIVEN** a git repository that ignores a file whose name is not UTF-8 and ends with `.js`, with the word `needle` in it alone
- **WHEN** a client calls `env.search` with the query `needle` and the glob `*.js`
- **THEN** there are no matches

### Requirement: REQ-DAEMON-056 No harness driver left by a daemon that stops

IF a harness driver is still there 5 seconds after a daemon that stops has closed its standard input, THEN the daemon SHALL kill the process group of that driver and wait for its end before it exits.

#### Scenario: A driver that hangs as it ends
- **GIVEN** a harness driver the daemon asked for its models, which ignores the end of its standard input and `SIGTERM`
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** once the daemon has exited, that driver process is not running

#### Scenario: A driver that is still answering
- **GIVEN** a harness driver that never answers the call the daemon made of it, and ignores the end of its standard input
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** once the daemon has exited, that driver process is not running

#### Scenario: An env driver that takes its time
- **GIVEN** an env driver that takes 30 seconds to take down what it opened once its standard input ended
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** the daemon exits without killing it, and it takes down what it opened

### Requirement: REQ-DAEMON-060 Nothing fetched for a panel

IF what a client asks of a repository in an environment needs something that a partial clone left out, THEN the daemon SHALL have `git` fetch none of it, a rewind or a discard being refused with `409`, naming the files, before anything there has changed.

#### Scenario: Rewinding a partial clone from its panel
- **GIVEN** a partial clone that left out what a file was at an earlier commit
- **WHEN** a client calls `env.git.rewind` with that commit
- **THEN** the daemon answers `409` naming that file, nothing there has changed, and the server of that clone was asked nothing

### Requirement: REQ-DAEMON-061 A flow's own rewind and worktree in a partial clone

WHEN a flow rewinds an environment in a partial clone, or derives a worktree of it, the daemon SHALL let `git` fetch what that clone left out from the server its configuration names.

#### Scenario: A flow goes back to an earlier commit
- **GIVEN** a partial clone that left out what a file was at an earlier commit, and its server answering
- **WHEN** a flow calls `env.rewind` with that commit
- **THEN** that file is what it was at that commit

### Requirement: REQ-DAEMON-064 One started as another is going

WHILE another daemon of this machine holds `daemon.lock` and takes no connection on `daemon.sock`, a daemon that is started SHALL wait for it, at most 30 seconds, or 8 elsewhere than on Linux, and take its place once it has gone.

#### Scenario: The other one goes
- **GIVEN** a daemon that was sent `SIGTERM` and still waits for a driver to end
- **WHEN** `hmz-daemon daemon --ready-fd N` starts
- **THEN** it writes `listening` to descriptor `N` once the first has gone, and answers whoever connects

#### Scenario: The other one takes connections
- **GIVEN** a daemon that serves this machine
- **WHEN** `hmz-daemon run` starts
- **THEN** it writes the pid of the first to standard error and exits with status `1` without waiting, and the first serves on

#### Scenario: The other one stays
- **GIVEN** a process that holds `daemon.lock`, says it is its own and never listens
- **WHEN** `hmz-daemon run` starts
- **THEN** it writes the pid of that process to standard error and exits with status `1` once the time is over

### Requirement: REQ-DAEMON-057 Python named by the user alone

The daemon SHALL start no process with an `HMZ_PYTHON` that neither whoever started the daemon nor the user's login shell set.

#### Scenario: A coding agent, no Python named by the user
- **GIVEN** a daemon started with `HMZ_PYTHON` unset
- **WHEN** a turn starts a coding agent's CLI
- **THEN** its environment holds no `HMZ_PYTHON`, and its `PATH` names no directory of the daemon's Python environment

#### Scenario: A Python named by the user
- **GIVEN** a daemon started with `HMZ_PYTHON` set
- **WHEN** a turn starts a coding agent's CLI under an account that sets no such variable
- **THEN** its environment holds `HMZ_PYTHON` as the daemon was started with it

#### Scenario: What a user runs beside the agent
- **GIVEN** a daemon started with `HMZ_PYTHON` unset
- **WHEN** a client opens a terminal on this machine, or runs a `!` command in a chat
- **THEN** the environment of that program holds no `HMZ_PYTHON`

### Requirement: REQ-DAEMON-067 Users of a directory service

WHEN the daemon on Linux needs the home, the name or the login shell of a user that `/etc/passwd` does not have, the daemon SHALL take them from the entry `getent passwd` gives for that name or user number.

#### Scenario: A home by a user's name
- **GIVEN** a user `dana` that `getent passwd dana` knows, with the home `/home/dana`, and `/etc/passwd` does not
- **WHEN** a client calls `paths.list` with `at` `~dana/project`
- **THEN** the answer's `whole` is `/home/dana/project`

#### Scenario: A workspace by a user's name
- **GIVEN** the same user, and a directory `/home/dana/project`
- **WHEN** a client calls `hosts.open` with `workspace` `~dana/project`
- **THEN** the host is one of `/home/dana/project`

#### Scenario: No HOME
- **GIVEN** a daemon started by that user with `HOME` and every XDG variable unset
- **WHEN** a client asks it for the directory `~`
- **THEN** the answer's `whole` is `/home/dana`

#### Scenario: No SHELL
- **GIVEN** a daemon started by that user with `SHELL` unset, and an entry whose shell is `/bin/bash`
- **WHEN** the daemon asks the login shell for its environment
- **THEN** it asks `/bin/bash`

#### Scenario: No name in the environment
- **GIVEN** a daemon started by that user with `LOGNAME` and `USER` unset, and no `name` in `settings.toml`
- **WHEN** a client of kind `cli` that gives no name attaches to an epic
- **THEN** it is called `dana@cli`

#### Scenario: A user of /etc/passwd
- **GIVEN** a user that `/etc/passwd` has
- **WHEN** a client calls `paths.list` with that user's `~name`
- **THEN** the answer is that user's home
- **AND** `getent` is not started

#### Scenario: Everything set
- **GIVEN** `HOME`, `SHELL` and `USER` set
- **WHEN** the daemon starts and a client asks it for `~`
- **THEN** `getent` is not started

### Requirement: REQ-DAEMON-068 Users a directory service does not give

IF `getent` is not there, fails, gives no entry of the name or number asked for, or does not end within 5 seconds, THEN the daemon SHALL end it and go on as for a user nobody knows.

#### Scenario: No getent
- **GIVEN** a system without `getent`
- **WHEN** a client calls `paths.list` with `at` `~dana`, a user `/etc/passwd` does not have
- **THEN** it is refused with the code 404 and `~dana cannot be read: Could not determine home directory.`

#### Scenario: A name nobody has
- **GIVEN** a `getent` that ends with the status 2
- **WHEN** a client calls `hosts.open` with `workspace` `~nobodyknown/project`
- **THEN** it is refused with the code 400 and `Could not determine home directory.`

#### Scenario: A service that does not answer
- **GIVEN** a `getent` that does not end
- **WHEN** a client calls `paths.list` with `at` `~dana`, and another client calls `runs.list`
- **THEN** the second is answered while the first waits
- **AND** the first is refused with the code 404 within 6 seconds
- **AND** that `getent` no longer runs

#### Scenario: A number for a name
- **GIVEN** a user with the number 20500, and none with the name `20500`
- **WHEN** a client calls `paths.list` with `at` `~20500`
- **THEN** it is refused with the code 404, though `getent passwd 20500` gives an entry

#### Scenario: A name that reads as an option
- **GIVEN** any system
- **WHEN** a client calls `paths.list` with `at` `~--help`
- **THEN** it is refused with the code 404
- **AND** `getent` is not started

#### Scenario: No home at all
- **GIVEN** a user no entry is found of, with `HOME` and every XDG variable unset
- **WHEN** that user runs `hmz-daemon run`
- **THEN** it ends with `Could not determine home directory.` and a status other than 0
- **AND** no directory is made

### Requirement: REQ-DAEMON-069 The home it found for what it starts

WHERE `HOME` is unset or empty, WHEN the daemon starts a process, the daemon SHALL set `HOME` there to the home it found of its own user.

#### Scenario: A fenced turn
- **GIVEN** a user of a directory service with the home `/home/dana`, and a daemon that user started with `HOME` unset
- **WHEN** an epic runs an agent under a fence
- **THEN** the environment of `coganchor` has `HOME` as `/home/dana`

#### Scenario: HOME set
- **GIVEN** a daemon started with `HOME` as `/srv/other`
- **WHEN** it starts a runner
- **THEN** the environment of the runner has `HOME` as `/srv/other`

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

### Requirement: REQ-DAEMON-072 Flow worker started ahead

WHERE a flow worker of `hmz-flowrt` was started ahead of any call on this machine, the daemon SHALL hand it the calls of one question or of one epic alone, and only where the interpreter, its installed packages, the arguments and the working directory are those it was started with.

#### Scenario: Asking again
- **GIVEN** a flow whose worker answered `flow.describe`, and a further worker waiting in `worker.take`
- **WHEN** a client calls `flows.check` for that flow
- **THEN** that worker loads the flow as its files are now and answers `flow.describe` and `flow.params`
- **AND** it is ended and answers no other question

#### Scenario: The installation changed
- **GIVEN** a worker started ahead, and a package installed for its interpreter since
- **WHEN** a client calls `flows.get`
- **THEN** that worker is ended with no call handed to it, and another is started and answers

### Requirement: REQ-DAEMON-073 Bounds of a flow worker started ahead

WHILE no call has been handed to a flow worker started ahead, the daemon SHALL keep it for at most 60 seconds, as the only such one of its process, and exit as REQ-DAEMON-027 says though it is there.

#### Scenario: Nobody asks
- **GIVEN** a worker started ahead
- **WHEN** 60 seconds pass with no question
- **THEN** its `worker.take` is answered `stop` true

#### Scenario: The last client leaves
- **GIVEN** a detached daemon with a worker started ahead and no runner
- **WHEN** its last session closes and 2 seconds pass
- **THEN** the daemon ends that worker and exits with status `0`

### Requirement: REQ-DAEMON-074 Backups over protected connections only

IF the `url` of a backup target is of a scheme other than `https`, `ssh` or `file`, THEN the daemon SHALL start no `git` for that target and record its backup as failed, naming the scheme. A `url` written `<user>@<host>:<path>` is of the scheme `ssh`, and a path of the scheme `file`.

#### Scenario: Plain http
- **GIVEN** a backup target with the url `http://example.com/epics`
- **WHEN** a client calls `runs.backup`
- **THEN** the epic's record says that the backup to it failed, naming `http`, and nothing is asked of `example.com`

#### Scenario: A mirror of the user's own
- **GIVEN** a target `https://example.com/epics`, and a git configuration with `url.http://mirror.example/.insteadOf` set to `https://example.com/`
- **WHEN** a client calls `runs.backup`
- **THEN** it is pushed to `mirror.example`

### Requirement: REQ-DAEMON-075 Rights of a session admitted by a secret

WHILE a session is one admitted through `ingress.sock`, the daemon SHALL carry out its calls with the rights of the user it runs as, refusing for that admission alone every method of `secrets.*`, `runners.hello`, a `session.hello` of kind `runner`, and, where the setting `envs.paired_terminals` is not true, `env.term.open` and `env.term.input`.

#### Scenario: Acting as the user
- **GIVEN** a session admitted by a secret
- **WHEN** it calls a method that is not one of those
- **THEN** the daemon answers as it answers a session on `daemon.sock`

#### Scenario: A runner's hello
- **GIVEN** a session admitted by a secret
- **WHEN** it calls `runners.hello`
- **THEN** the daemon answers `403`

### Requirement: REQ-DAEMON-076 Unreadable secrets are said

IF `secrets.json` exists and cannot be read or parsed, THEN the daemon SHALL refuse `secrets.list` with `-32603` and a message that names the file.

#### Scenario: Secrets that are not JSON
- **GIVEN** a `secrets.json` that is not JSON
- **WHEN** a client calls `secrets.list`
- **THEN** it is refused with `-32603`
- **AND** the file's bytes are unchanged

### Requirement: REQ-DAEMON-077 Unreadable Ai-chan conversations are said

IF the kept Ai-chan conversations exist and cannot be read or parsed, THEN the daemon SHALL refuse `aichan.list`, `aichan.rename` and `aichan.forget` with `-32603` and a message that gives the reason.

#### Scenario: Conversations that cannot be parsed
- **GIVEN** kept Ai-chan conversations that cannot be parsed
- **WHEN** a client calls `aichan.list`
- **THEN** it is refused with `-32603`

### Requirement: REQ-DAEMON-078 Status of the daemon told

WHEN `hmz-daemon status` is run, `hmz-daemon` SHALL write whether a daemon of this machine runs, and exit `0` where one does and `3` where none does.

#### Scenario: One runs
- **GIVEN** a running daemon with two runners, one of them with an epic going
- **WHEN** `hmz-daemon status --json` is run
- **THEN** it writes one JSON object with `running` true, its `pid` and `version`, `runners` 2 and `active` 1, and exits with status `0`

#### Scenario: None runs
- **GIVEN** no daemon
- **WHEN** `hmz-daemon status --json` is run
- **THEN** it writes one JSON object with `running` false and `pid` null, exits with status `3`, and starts no daemon

#### Scenario: One that does not answer
- **GIVEN** a daemon that takes a connection and answers nothing
- **WHEN** `hmz-daemon status` is run
- **THEN** it says so on standard error within 11 seconds and exits with status `3`

### Requirement: REQ-DAEMON-079 Stopping the daemon

WHEN `hmz-daemon stop` is run, `hmz-daemon` SHALL send `SIGTERM` to the daemon of this machine and exit with status `0` once it takes no more connections.

#### Scenario: One with a runner
- **GIVEN** a daemon with an epic going
- **WHEN** `hmz-daemon stop` is run
- **THEN** it exits with status `0`, the daemon is gone, and the runner of that epic goes on

#### Scenario: None runs
- **GIVEN** no daemon
- **WHEN** `hmz-daemon stop` is run
- **THEN** it says so on standard error and exits with status `1`

#### Scenario: One that does not stop
- **GIVEN** a daemon that still takes connections 5 seconds after the signal
- **WHEN** that time is over
- **THEN** `hmz-daemon stop` says so on standard error and exits with status `3`

### Requirement: REQ-DAEMON-080 Daemon and connectors served together

WHILE `hmz-daemon serve` runs, `hmz-daemon` SHALL keep a daemon of this machine running and one `hmz-connector` for each listener that `--listen` or the setting `listen` names.

#### Scenario: A listener named on the command line
- **GIVEN** no daemon and an `hmz-connector`
- **WHEN** `hmz-daemon serve --listen tcp://127.0.0.1:0` is run
- **THEN** a daemon answers on `daemon.sock`, and `hmz-daemon serve: listening on <route>` is written to standard output once the listener is open

#### Scenario: A daemon that runs already
- **GIVEN** a daemon somebody else started
- **WHEN** `hmz-daemon serve` is run, and that daemon ends later
- **THEN** no second one is started while the first runs, and one is started once it has ended

#### Scenario: A connector that exits
- **GIVEN** a connector that exits each time it is started
- **WHEN** `hmz-daemon serve` runs
- **THEN** it is started again after 1 second, and each time after twice the wait before, at most 60 seconds

#### Scenario: Its own daemon exits
- **GIVEN** the daemon that `hmz-daemon serve` started
- **WHEN** it exits unasked
- **THEN** the connectors are ended and `hmz-daemon serve` exits with status `1`

#### Scenario: Stopping it
- **WHEN** `hmz-daemon serve` is sent `SIGTERM`
- **THEN** the daemon and the connectors it started end, the runners go on, and it exits with status `0`

### Requirement: REQ-DAEMON-081 A listener without a connector

IF `--listen` names a listener and there is no `hmz-connector`, THEN `hmz-daemon serve` SHALL start nothing, say how to install one on standard error, and exit with status `4`.

#### Scenario: Named on the command line
- **GIVEN** no `hmz-connector`
- **WHEN** `hmz-daemon serve --listen p2p` is run
- **THEN** it exits with status `4` and no daemon was started

#### Scenario: Named in the settings alone
- **GIVEN** no `hmz-connector`, and `listen = ["p2p"]` in `settings.toml`
- **WHEN** `hmz-daemon serve` is run
- **THEN** it names that listener as skipped on standard error, and the daemon runs

### Requirement: REQ-DAEMON-082 Connectors end with hmz-daemon serve

WHERE the system is Linux, the connectors that `hmz-daemon serve` started SHALL end when that `hmz-daemon serve` ends, by whatever cause.

#### Scenario: hmz-daemon serve is killed
- **GIVEN** `hmz-daemon serve` with a `tcp` connector listening on a port
- **WHEN** `hmz-daemon serve` is sent `SIGKILL`
- **THEN** the connector ends, and another `hmz-daemon serve` can listen on that port

### Requirement: REQ-DAEMON-083 Installing the login service

WHEN `hmz-daemon service install` is run, `hmz-daemon` SHALL write, enable and start a login service of the user's that runs `serve` of that same program with the storage locations and the `PATH` of its caller.

#### Scenario: Installing on Linux
- **GIVEN** a user with a systemd user manager and `XDG_DATA_HOME` as `/srv/data`
- **WHEN** `hmz-daemon service install` is run
- **THEN** `hmz-daemon.service` is enabled and active, its daemon keeps its data in `/srv/data/hmz`, and `hmz-daemon service: installed <path>` is written to standard output

#### Scenario: Another service is there
- **GIVEN** an active service, installed by an `hmz-daemon` in another place, with an epic going
- **WHEN** `hmz-daemon service install` is run
- **THEN** the service runs `serve` of the program that was run, and that epic goes on

#### Scenario: A location that cannot be written down
- **GIVEN** a control character in `XDG_DATA_HOME`, on Linux
- **WHEN** `hmz-daemon service install` is run
- **THEN** it exits with status `1` naming that variable, and no service is written

#### Scenario: Another system
- **GIVEN** a system that is neither Linux nor macOS
- **WHEN** `hmz-daemon service install` is run
- **THEN** it exits with status `1`

### Requirement: REQ-DAEMON-084 Removing the login service

WHEN `hmz-daemon service uninstall` is run, `hmz-daemon` SHALL stop, disable and remove the login service, whichever release installed it.

#### Scenario: One that runs
- **GIVEN** an active login service with an epic going
- **WHEN** `hmz-daemon service uninstall` is run
- **THEN** its file is gone, `hmz-daemon service: uninstalled <path>` is written to standard output, and that epic goes on

#### Scenario: None installed
- **GIVEN** no login service
- **WHEN** `hmz-daemon service uninstall` is run
- **THEN** it says so on standard error and exits with status `1`

### Requirement: REQ-DAEMON-085 Humanize's own drivers fetched

WHEN the daemon starts, and when a call needs a driver of Humanize's own, the daemon SHALL fetch `packages/hmz-drivers/` of `https://github.com/humanfia/humanize` at the tag `v<version>` of its own version into `${XDG_DATA_HOME}/hmz/drivers/<version>/`, where that directory is not there, and put it in place by one rename.

#### Scenario: The first start
- **GIVEN** a released daemon and no `drivers/` directory
- **WHEN** it starts
- **THEN** it answers `session.hello` without waiting, and `drivers/<version>/claude/hmz.toml` is there once the fetch is over

#### Scenario: A call while it is fetched
- **GIVEN** a fetch under way
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** it is answered once the fetch is over, with Humanize's own drivers

#### Scenario: Fetched already
- **GIVEN** `drivers/<version>/` in place
- **WHEN** the daemon starts
- **THEN** nothing is asked of `github.com` for it

#### Scenario: Two at once
- **WHEN** two processes of one release fetch at the same time
- **THEN** both find one complete directory, and nothing half fetched is left

#### Scenario: Killed half way
- **GIVEN** a daemon killed during a fetch
- **WHEN** the next one starts
- **THEN** it takes nothing half fetched for complete, and fetches again

#### Scenario: No sign-in handed on
- **GIVEN** a daemon with `GIT_ASKPASS` and `GH_TOKEN` in its environment
- **WHEN** it starts `git` for this fetch
- **THEN** that `git` has neither

### Requirement: REQ-DAEMON-086 Drivers that are not the release's

IF the names, modes and bytes of the files fetched do not have the SHA-256 that the daemon was built with, THEN the daemon SHALL put none of them in place and run none of them.

#### Scenario: A tag that was moved
- **GIVEN** a tag `v<version>` that names another tree than the one released
- **WHEN** a call needs a driver of Humanize's own
- **THEN** it is refused with a message that says the drivers fetched are not those of the release, and `drivers/<version>/` is not there

### Requirement: REQ-DAEMON-087 Drivers fetched without git

IF there is no `git` or it cannot fetch the drivers, THEN the daemon SHALL download `https://codeload.github.com/humanfia/humanize/tar.gz/refs/tags/v<version>` and take `packages/hmz-drivers/` out of it.

#### Scenario: A machine without git
- **GIVEN** no `git` on `PATH`
- **WHEN** a call needs a driver of Humanize's own
- **THEN** the drivers are in place, checked as REQ-DAEMON-086 says, and nothing else of the archive is kept

### Requirement: REQ-DAEMON-088 Drivers that cannot be fetched

IF Humanize's own drivers cannot be fetched, THEN the daemon SHALL go on serving and refuse only what needs one of them or Humanize's Python driver host, saying why.

#### Scenario: No network
- **GIVEN** no `drivers/<version>/` and no network
- **WHEN** a client calls `machines.drivers`
- **THEN** it is answered with each of Humanize's own env drivers but `local`, `schema` null and why in `error`
- **AND** `machines.discover` for one of them is refused `503`

#### Scenario: A format 1 driver
- **GIVEN** the same machine and an installed format 1 harness driver
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** that driver has `loads` true

#### Scenario: The network is back
- **GIVEN** a fetch that failed more than 10 seconds ago
- **WHEN** a call needs a driver of Humanize's own
- **THEN** it is fetched again

### Requirement: REQ-DAEMON-089 Drivers of a checkout

WHERE the version of the daemon is `0.0.0`, the daemon SHALL use `packages/hmz-drivers/` of the checkout its program lies in the `target` of, unless another user than its own and root may write there, or, where there is none, of the checkout it was built in, and fetch no drivers.

#### Scenario: A driver edited in the checkout
- **GIVEN** a daemon built in a checkout
- **WHEN** the manifest of a driver there is changed and a client calls `harnessdrivers.get` for it
- **THEN** the answer has the change, and nothing was asked of `github.com` for it

#### Scenario: A program in the `target` of another checkout
- **GIVEN** a program built in checkout A that lies in `target/debug/` of checkout B
- **WHEN** `hmz-daemon fetch` of that program is run, with `HMZ_PYTHON` naming the Python of B's environment
- **THEN** it writes `packages/hmz-drivers` of B and exits with status `0`

#### Scenario: A program in the `target` of none
- **GIVEN** a program built in checkout A that lies in a directory outside the `target` of every checkout
- **WHEN** `hmz-daemon fetch` of that program is run, with `HMZ_PYTHON` naming the Python of A's environment
- **THEN** it writes `packages/hmz-drivers` of A and exits with status `0`

#### Scenario: A checkout another user may write in
- **GIVEN** a program built in checkout A that lies in `target/debug/` of checkout B, whose `packages/hmz-drivers` every user may write in
- **WHEN** `hmz-daemon fetch` of that program is run, with `HMZ_PYTHON` naming the Python of A's environment
- **THEN** it writes `packages/hmz-drivers` of A and exits with status `0`

### Requirement: REQ-DAEMON-090 Drivers of earlier releases

WHEN the daemon has put the drivers of its release in place, the daemon SHALL remove those of every other release but the one fetched last before it and those that a running daemon or runner of that release uses.

#### Scenario: The third release
- **GIVEN** the drivers of releases A and B, fetched in that order, and no runner of A
- **WHEN** those of C are fetched
- **THEN** those of B and C are there and those of A are not

#### Scenario: A runner of an earlier release
- **GIVEN** the same, and a runner of A with an epic going
- **WHEN** those of C are fetched
- **THEN** those of A are there as well

### Requirement: REQ-DAEMON-091 Fetching on demand

WHEN `hmz-daemon fetch` is run, `hmz-daemon` SHALL bring Humanize's own drivers, the Python environment of REQ-DAEMON-018 and that of a flow without `dependencies` where they are not there, and write the directory of the drivers to standard output.

#### Scenario: Before the network is gone
- **GIVEN** `hmz-daemon fetch` exited with status `0`
- **WHEN** the machine has no network and a client calls `machines.drivers`
- **THEN** each of Humanize's own env drivers without dependencies has a `schema`
- **AND** an epic of a format 0 flow without `dependencies` starts on this machine

#### Scenario: It fails
- **GIVEN** no network and no `drivers/<version>/`
- **WHEN** `hmz-daemon fetch` is run
- **THEN** it says why on standard error and exits with status `1`

#### Scenario: In a checkout
- **GIVEN** a daemon built in a checkout, and `HMZ_PYTHON` naming the Python of the checkout's environment
- **WHEN** `hmz-daemon fetch` is run
- **THEN** it writes the checkout's `packages/hmz-drivers` and exits with status `0`

### Requirement: REQ-DAEMON-092 Python environments of earlier releases

WHEN the daemon has removed drivers as REQ-DAEMON-090 says, the daemon SHALL remove every environment under `${XDG_DATA_HOME}/hmz/python/` that was made from the lock file of no drivers left there.

#### Scenario: An environment two releases share
- **GIVEN** releases A, B and C, of which A and C have the same lock file
- **WHEN** the drivers of A are removed as those of C are fetched
- **THEN** the environment that A and C share is there

### Requirement: REQ-DAEMON-093 A Python of the user's for flows

WHERE `HMZ_PYTHON` names an interpreter that has `hmz-flowrt`, the daemon SHALL run each worker of a format 0 flow on this machine on that interpreter as it is, and install nothing for it.

#### Scenario: A checkout
- **GIVEN** `HMZ_PYTHON` naming the Python of a checkout's environment
- **WHEN** an epic of a format 0 flow starts on this machine
- **THEN** its worker runs on that Python, and no directory is made under `flow-workers/`

#### Scenario: One without the package
- **GIVEN** `HMZ_PYTHON` naming an interpreter without `hmz-flowrt`
- **WHEN** an epic of a format 0 flow starts on this machine
- **THEN** its worker runs in the environment of REQ-DAEMON-017, made on that interpreter

### Requirement: REQ-DAEMON-094 Dependencies a flow may not name

IF an entry of the `dependencies` of a flow is no PEP 508 requirement, or has a URL that holds `$` or whose scheme is neither `https` nor `git+https`, THEN the daemon SHALL refuse the flow, naming that entry, and ask no host for any of them.

#### Scenario: Installing such a flow
- **GIVEN** a flow with the dependency `dep @ https://elsewhere.example/${HOME}/dep-1-py3-none-any.whl`
- **WHEN** a client installs it
- **THEN** the daemon answers `400` naming that dependency, installs nothing, and `elsewhere.example` is asked for nothing

#### Scenario: Starting a flow given by its path
- **GIVEN** a directory with such a flow
- **WHEN** a client starts an epic of it
- **THEN** the start is refused naming that dependency, and no worker is started

#### Scenario: A URL of another scheme
- **GIVEN** a flow with the dependency `dep @ git+ssh://git@elsewhere.example/dep`
- **WHEN** a client installs it
- **THEN** the daemon answers `400` naming that dependency, installs nothing, and `elsewhere.example` is asked for nothing

### Requirement: REQ-DAEMON-095 No sign-in for what a flow depends on

WHEN the daemon installs the `dependencies` of a flow, the daemon SHALL start the `uv` or `pip` that does it with what REQ-DAEMON-053 hands on for the hosts their `git+` URLs name.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a flow with the dependency `dep @ git+https://elsewhere.example/dep`, whose server asks for a password
- **WHEN** an epic of it starts
- **THEN** the start is aborted saying why, and that server got no token

### Requirement: REQ-DAEMON-098 Programs of a harness driver started by the daemon

WHEN a harness driver calls `process.start` or `process.run`, the daemon SHALL start that program through the coganchor controller, where the session it names is placed or, where it names none, on this machine.

#### Scenario: A turn on this machine
- **GIVEN** a session placed on this machine, and an epic started with `profile_environment` true
- **WHEN** its driver asks for the CLI and the CLI runs a program that lasts a second
- **THEN** the CLI runs in the session's working directory, and the epic's profile names that program

#### Scenario: Asking for models
- **GIVEN** no session
- **WHEN** a driver answers `models.list` by running its CLI
- **THEN** the CLI runs on this machine under the account the call named

#### Scenario: A program that is missing
- **WHEN** a driver asks for a program that is not there
- **THEN** its call is refused `HarnessNotInstalled` naming the program

#### Scenario: A driver that dials coganchor itself
- **GIVEN** a format 1 harness driver written for protocol 1.1.0
- **WHEN** a session is opened on it
- **THEN** its `placement.anchor` is given as before, and its turns run

### Requirement: REQ-DAEMON-099 Permission of a session held by the daemon

WHEN it starts a program a harness driver asked for in a session, the daemon SHALL hold it to the session's permission, widened by nothing but the state directories, programs and hosts the harness's profile names, the files of the session's account, the skills and tools the session was opened with, the directory of the run's sessions, the home of the call, and what `needs` of the call names within REQ-HRNDRV-052.

#### Scenario: A write outside the workspace
- **GIVEN** a session whose permission is `workspace-write`
- **WHEN** its CLI writes a file in the user's home outside its own state
- **THEN** the write fails

#### Scenario: A sign-in refreshed in a turn
- **GIVEN** a session under an account whose token the CLI refreshes
- **WHEN** the turn ends
- **THEN** the account holds the new token

#### Scenario: Nothing can hold it
- **GIVEN** a machine on which no fence can be put up
- **WHEN** a driver asks for the CLI of a session held to a permission there
- **THEN** its call is refused `HarnessSandboxed` saying why, and nothing was started

#### Scenario: Held by the CLI's own sandbox
- **GIVEN** a harness that the setting `sandbox.native` names, and a permission that its own sandbox holds
- **WHEN** its CLI is started
- **THEN** the epic's record names the holder `native`

### Requirement: REQ-DAEMON-100 Machine of a CLI recorded

WHERE a session's work is on another machine and no `harness_env` was given, the daemon SHALL decide by REQ-FLOW-004 and REQ-HRNDRV-049 on which machine its CLI runs before it starts the first program of that session, and write in the epic's record whether that is the machine of the work or this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `local`

### Requirement: REQ-DAEMON-101 Project settings that would act elsewhere

IF the CLI of a session is to run on another machine than its work, and a file of the project sets what the `launchers` of the harness's profile name, THEN the daemon SHALL start nothing and refuse the session, naming each such file and setting.

#### Scenario: A hook in the project's settings
- **GIVEN** a project on another machine whose settings give the CLI a hook, and that CLI installed on this machine alone
- **WHEN** a session is opened on it
- **THEN** it is refused `UnsupportedOperation` naming that file and `hooks`, and the hook ran nowhere

### Requirement: REQ-DAEMON-102 Account of a CLI set by the daemon

WHEN it starts a program under an account, the daemon SHALL give it the variables of that account, and out of its own environment none of the other variables that the ways in of that harness name.

#### Scenario: Another key in the daemon's environment
- **GIVEN** a daemon with `ANTHROPIC_API_KEY` set, and an account of `claude` that signs in by a token
- **WHEN** a turn runs under that account
- **THEN** the environment of its CLI has that token and no `ANTHROPIC_API_KEY`

#### Scenario: No account
- **GIVEN** the same daemon and an agent on no account
- **WHEN** a turn runs
- **THEN** the environment of its CLI has `ANTHROPIC_API_KEY` as the daemon has it

### Requirement: REQ-DAEMON-103 Home of an agent's CLI

WHEN a harness driver calls `home.open`, the daemon SHALL have a home made for that agent's CLI alone, laid over the harness's real home, and remove it once `home.close` is called or its session or the driver process has ended.

#### Scenario: A file written for the CLI
- **GIVEN** a home opened for a session, and a file written into it by `home.write`
- **WHEN** the CLI is started with that home
- **THEN** the CLI reads that file, and the harness's real home has no such file

#### Scenario: The driver dies
- **GIVEN** a driver process with an open home
- **WHEN** it is killed
- **THEN** that home is removed, and the real home is as it was

### Requirement: REQ-DAEMON-104 Callbacks of a CLI

WHEN a program that a CLI runs calls a tool, a command or a hook that its session was opened with, the daemon SHALL have that call answered for the session the CLI was started for, and for no other.

#### Scenario: Two sessions at once
- **GIVEN** two sessions of one driver, each with a tool `note` of its own flow role
- **WHEN** the CLI of the first calls `note`
- **THEN** the flow gets the call for the first session, and its answer reaches that CLI

#### Scenario: A CLI that has ended
- **GIVEN** a program left behind by a CLI whose session was closed
- **WHEN** it calls a tool
- **THEN** its connection is closed without an answer, and the flow gets no call

### Requirement: REQ-DAEMON-105 Sessions kept on another machine

WHILE the CLI of a session runs on another machine than this, the daemon SHALL copy the files that CLI keeps the session in to the run's sessions on this machine, through the coganchor controller alone.

#### Scenario: A log of lines
- **GIVEN** a CLI on another machine that appends lines to its session's log
- **WHEN** its turn goes on
- **THEN** the copy here grows by whole lines before the turn ends

#### Scenario: A database
- **GIVEN** a CLI that keeps its session in a database
- **WHEN** that CLI ends
- **THEN** the copy here is that database, copied whole

#### Scenario: A link in the way
- **GIVEN** a CLI that put a symbolic link in the place of its log or of a directory on the way to it from its home
- **WHEN** the daemon copies
- **THEN** nothing is read through that link

#### Scenario: The machine is gone
- **GIVEN** a machine that cannot be reached any more
- **WHEN** the daemon copies
- **THEN** the epic's `host.log` says so once, and no turn fails for it

### Requirement: REQ-DAEMON-106 Packages that are not the lock file's

WHEN it makes the environment of REQ-DAEMON-018, the daemon SHALL install only archives whose SHA-256 is one the lock file states for that package, whether `uv` or `pip` installs them, and build none from source.

#### Scenario: An index with another archive
- **GIVEN** an index that serves another archive for a locked version
- **WHEN** the environment is made
- **THEN** making it fails naming that package, and no environment of that digest is there

### Requirement: REQ-DAEMON-134 Snapshots of a line

WHEN a flow snapshots an environment under a name, the daemon SHALL keep it as `refs/hmz/snapshots/<first epic of the line>/<name>`, so that no epic of another line replaces it.

#### Scenario: One name in two epics
- **GIVEN** a git repository in which an epic took the snapshot `before`
- **WHEN** another epic, resumed from none, snapshots the same directory as `before`
- **THEN** `env.snapshot` answers `refs/hmz/snapshots/<that other epic>/before`
- **AND** the ref the first epic was answered leads to the commit it led to

#### Scenario: A line of three epics
- **GIVEN** an epic that took the snapshot `before`, one resumed from it, and a third resumed from that
- **WHEN** the third snapshots the same directory as `before`
- **THEN** `env.snapshot` answers the ref the first epic was answered, which leads to the new commit

#### Scenario: Snapshots of others and of the earlier form
- **GIVEN** a repository with a snapshot of another epic, and one kept as `refs/hmz/snapshots/<name>`
- **WHEN** a flow calls `env.snapshots`, or a client `env.git.snapshots`
- **THEN** both refs are answered
- **AND** a rewind to either puts the working tree back as that snapshot has it

#### Scenario: The epic's name taken by a snapshot of the earlier form
- **GIVEN** a snapshot kept as `refs/hmz/snapshots/<first epic of the line>`, where git keeps no ref below that name
- **WHEN** a flow of that line calls `env.snapshot`
- **THEN** it fails with `RewindError` naming that ref, and the snapshot kept there is unchanged

### Requirement: REQ-DAEMON-135 Copies of a line

The daemon SHALL give an epic only those temporary copies and scratch directories that epics of its own line made, and remove no other line's.

#### Scenario: One id in two epics at once
- **GIVEN** an epic that holds the temporary copy `try` of a directory
- **WHEN** another epic, resumed from none, derives the temporary copy `try` of the same directory, and ends
- **THEN** it was given a copy of its own, and the first epic's copy is as it was

#### Scenario: An epic that is resumed
- **GIVEN** an epic of a resumable flow that ended with the temporary copy `try` and the scratch directory `notes`
- **AND** a later epic of the same directory, resumed from none, that made and removed both ids
- **WHEN** the first epic is resumed and derives both ids
- **THEN** it is given what the first epic left in them

## Invariants

### Invariant: INV-DAEMON-001 Default-deny outbound effects
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL restrict all filesystem, network, environment, subprocess, and observability interactions to resources declared in `protocol/daemon/effects.yaml`, the programs that its own shell scripts start included, on whichever machine a script runs.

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

### Invariant: INV-DAEMON-006 Control-plane isolation of flow workers
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL accept the calls of a flow worker, on whichever machine it runs, exclusively through `coganchor controller` and reject any direct connection from a flow worker.

### Invariant: INV-DAEMON-007 Zero in-process plugin code execution
- **Category:** `security`
- **Verification:** `contract`

The `hmz-daemon` executable SHALL never load or execute the code of a flow or a driver, whatever `format` its manifest says, in the address space of the daemon or a runner.
