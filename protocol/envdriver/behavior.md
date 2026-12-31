# Behavior Specification: envdriver

## Purpose

Provide the `hmz.toml` manifest schema, the stdio JSON-RPC 2.0 wire protocol of env-driver processes, and, for Python drivers, the `hmz.envdrivers` API (`protocol/envdriver/sdk/hmz/envdrivers/**/*.pyi`) and the `hmz-envdriver-bridge` CLI contract.

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or schema fields absent from `protocol/envdriver/openrpc.json`, or exposing public symbols in `hmz.envdrivers` absent from `protocol/envdriver/sdk/hmz/envdrivers/`.
- `OOS-002`: Spawning or executing untrusted workspace env drivers automatically during discovery without explicit user installation.
- `OOS-003`: Performing outbound side effects outside `protocol/envdriver/effects.yaml`.

## Requirements

### Requirement: REQ-ENVDRV-001 Public stub parity for hmz.envdrivers

The `hmz.envdrivers` package SHALL match every public symbol, class, and function signature declared in `protocol/envdriver/sdk/hmz/envdrivers/__init__.pyi` and `sharing.pyi`.

#### Scenario: Verifying hmz.envdrivers runtime against stubs
- **GIVEN** the installed `hmz.envdrivers` package and `protocol/envdriver/sdk/hmz/`
- **WHEN** `mypy.stubtest hmz.envdrivers` runs against `protocol/envdriver/sdk`
- **THEN** `stubtest` exits with status `0`

### Requirement: REQ-ENVDRV-002 Env driver manifest schema validation

IF an env driver `hmz.toml` manifest fails validation against `protocol/envdriver/schemas/env-driver.schema.json`, THEN the driver loader SHALL reject the manifest before starting any driver process.

#### Scenario: Rejecting a malformed manifest
- **GIVEN** an env driver directory whose `hmz.toml` has `format = "1"` without `[exec].command`, or `format = "0"` without `[driver] object`
- **WHEN** the driver manifest is validated
- **THEN** validation fails with a schema error and zero processes are started

#### Scenario: Accepting a format 0 manifest
- **GIVEN** an `hmz.toml` with `format = "0"`, `[driver] object` and no `[exec]`
- **WHEN** the driver manifest is validated
- **THEN** validation succeeds

### Requirement: REQ-ENVDRV-003 OpenRequest machine field with runtime input alias

The `env.open` `OpenRequest` wire schema and the `hmz.envdrivers.OpenRequest` model SHALL expose `machine` as a string, accept either `machine` or the legacy `runtime` alias during construction and JSON validation, and serialize the field as `machine`.

#### Scenario: Validating OpenRequest with machine field
- **GIVEN** a valid `env.open` request payload specifying `"machine": "gpu-box"`
- **WHEN** the payload is validated against `protocol/envdriver/openrpc.json`
- **THEN** validation succeeds with `machine` equal to `"gpu-box"`

#### Scenario: Accepting legacy runtime alias in OpenRequest
- **GIVEN** a legacy `OpenRequest` JSON object supplying `"runtime": "gpu-box"` without `"machine"`
- **WHEN** the env-driver normalizes the request
- **THEN** `machine` resolves to `"gpu-box"` and re-serialized output contains `"machine"` without `"runtime"`

#### Scenario: Rejecting OpenRequest missing both machine and runtime
- **GIVEN** an `OpenRequest` JSON object omitting both `"machine"` and `"runtime"`
- **WHEN** the env-driver validates the payload
- **THEN** the driver rejects the call with JSON-RPC error code `-32602`

#### Scenario: Constructing and serializing the Python model
- **GIVEN** valid `OpenRequest` field values specifying `machine="gpu-box"`, or `runtime="gpu-box"` in its place
- **WHEN** `hmz.envdrivers.OpenRequest` is constructed or validated from them and serialized via `model_dump_json()`
- **THEN** `machine` equals `"gpu-box"` and the serialized JSON contains `"machine"` without `"runtime"`

#### Scenario: Rejecting a Python model missing both
- **GIVEN** an `OpenRequest` payload omitting both `"machine"` and `"runtime"`
- **WHEN** `OpenRequest.model_validate` validates the payload
- **THEN** validation raises `pydantic.ValidationError`

### Requirement: REQ-ENVDRV-004 Removal of Sandbox.placement_harness

The `Sandbox` wire schema in `protocol/envdriver/openrpc.json` and the `hmz.envdrivers.Sandbox` model SHALL NOT declare `placement_harness` in their properties or serialized output.

#### Scenario: Inspecting Sandbox schema and wire response
- **GIVEN** `protocol/envdriver/openrpc.json` and a serialized `env.open` response
- **WHEN** the `Sandbox` schema properties and response JSON object are inspected
- **THEN** `"placement_harness"` is absent from both

#### Scenario: Inspecting the Python model
- **GIVEN** the `hmz.envdrivers.Sandbox` model class and a valid instance of it
- **WHEN** `Sandbox.model_fields`, `Sandbox.model_json_schema()["properties"]` and `model_dump_json()` of the instance are inspected
- **THEN** `"placement_harness"` is absent from each

### Requirement: REQ-ENVDRV-005 Stdio NDJSON JSON-RPC wire protocol compliance

WHEN an env-driver process is started, it SHALL serve the methods of `protocol/envdriver/openrpc.json` over standard input and output as `protocol/envdriver/asyncapi.yaml` states.

#### Scenario: Querying driver metadata and config schema
- **GIVEN** an env-driver process that answered `driver.hello`
- **WHEN** the daemon calls `driver.info`
- **THEN** the driver replies with its `id`, JSON Schema `config_schema` carrying the form hints of its fields, and `capabilities`, without writing non-JSON bytes to its standard output

#### Scenario: Streaming progress notifications during env.open
- **GIVEN** an env-driver bringing up a sandbox in response to `env.open`
- **WHEN** progress updates occur before the sandbox is ready
- **THEN** the driver emits `env.progress` notifications with the request id and concludes with a valid `Sandbox` response

#### Scenario: Serving calls while one waits
- **GIVEN** an `env.open` waiting in a job queue
- **WHEN** `env.check` is called on the same process
- **THEN** `env.check` is answered while `env.open` still waits

#### Scenario: Returning structured errors for unknown methods or invalid parameters
- **GIVEN** an env-driver process that answered `driver.hello`
- **WHEN** the daemon sends a method absent from `protocol/envdriver/openrpc.json` or malformed parameters
- **THEN** the driver responds with error -32601 or -32602 and serves the next call

#### Scenario: Line over the limit
- **GIVEN** an env-driver process that answered `driver.hello`
- **WHEN** a line longer than 16777216 bytes arrives
- **THEN** the driver responds with error 413 and id `null` and serves the next call

### Requirement: REQ-ENVDRV-006 Standalone exec command for CanExec drivers

WHERE a format 1 env driver returns `Sandbox.target` equal to `"exec"`, the driver SHALL declare `[exec].exec-command` in `hmz.toml` and propagate stdin, stdout, stderr, and exit status verbatim when invoked for a sandbox handle.

#### Scenario: Executing a command via exec-command
- **GIVEN** an env-driver declaring `[exec].exec-command` that returned `target: "exec"` and a sandbox `handle`
- **WHEN** `coganchor` invokes `[exec].exec-command` with the sandbox handle and command arguments
- **THEN** the command's stdin, stdout, stderr, and exit code pass through verbatim

### Requirement: REQ-ENVDRV-007 driver.hello opens the conversation

WHEN the daemon or a flow runner starts an env-driver process, it SHALL send `driver.hello` as the first call, with its own pid and start time as `owner`.

#### Scenario: Naming the owner
- **GIVEN** a flow runner with pid 4242
- **WHEN** it starts the process of an env driver
- **THEN** the first line on that process's standard input is a `driver.hello` whose `owner.pid` is 4242
- **AND** the driver answers `{"protocol": "1"}`

#### Scenario: Refusing a call before driver.hello
- **GIVEN** an env-driver process that has received nothing
- **WHEN** `env.check` is sent as the first call
- **THEN** it is answered with error -32600 and `data.kind` `InvalidRequest`

#### Scenario: Refusing another protocol
- **WHEN** `driver.hello` carries `protocol` `"2"`
- **THEN** it is answered with error 426 and `data.kind` `ProtocolMismatch`

### Requirement: REQ-ENVDRV-008 Python host for format 0 drivers

WHERE an env driver's manifest has `format = "0"`, the daemon and its flow runners SHALL run the driver only in a separate Python driver host process speaking `protocol/envdriver/openrpc.json`.

#### Scenario: Running an existing format 0 package unchanged
- **GIVEN** an installed format 0 package that worked with hmz at 3c92922b0 and imports nothing of Humanize's but `hmz.envdrivers`
- **WHEN** a run opens an environment on it
- **THEN** its `open` runs in a Python driver host process and the environment is brought up

#### Scenario: Driver that prints
- **GIVEN** a format 0 driver whose `open` calls `print("hello")`
- **WHEN** `env.open` is called
- **THEN** `hello` appears on the host's standard error and every line of its standard output is a JSON-RPC object

#### Scenario: Package that will not load
- **GIVEN** a format 0 package whose module raises `ImportError`
- **WHEN** `driver.info` is called
- **THEN** it is answered with `data.kind` `EnvUnavailable` and a message starting `the env driver <id> cannot be loaded:`

#### Scenario: Driver whose command reads input
- **GIVEN** a format 0 driver whose `open` runs `cat` and does not say what its standard input is
- **WHEN** `env.open` is called, and `env.check` while it runs
- **THEN** `cat` reads the end of input at once and `env.check` is answered

### Requirement: REQ-ENVDRV-009 Dependencies installed without importing the driver

WHEN `driver.prepare` is called, the driver host SHALL install what the package's `dependencies` name into the driver's site directory and import none of the driver's code.

#### Scenario: Installing dependencies
- **GIVEN** a package naming one dependency that is not installed yet
- **WHEN** `driver.prepare` is called
- **THEN** the dependency is installed in the `site` directory `driver.prepare` in `protocol/envdriver/openrpc.json` names, and no module of the package is imported
- **AND** `envdrivers.list` answers that directory as `site`, with `ready` true

#### Scenario: uv is missing
- **GIVEN** a package naming a dependency that is not installed, no `uv` on `PATH`, and a host's Python that has `pip`
- **WHEN** `driver.prepare` is called
- **THEN** the dependency is installed in the same `site` directory

#### Scenario: Nothing to install with
- **GIVEN** the same package, no `uv` on `PATH` and a host's Python without `pip`
- **WHEN** `driver.prepare` is called
- **THEN** it is answered with `data.kind` `EnvUnavailable`, and no site directory is left behind

### Requirement: REQ-ENVDRV-010 Errors carry their kind

IF a call to an env driver fails, THEN the driver SHALL answer an error whose `data.kind` is one of `ErrorKind` in `protocol/envdriver/openrpc.json`.

#### Scenario: Not enough left
- **GIVEN** a machine with one GPU, held by another sandbox
- **WHEN** `env.open` asks for one GPU
- **THEN** it is answered with error 409, `data.kind` `ResourceUnmet`, and a message naming the shortage and the sandbox holding the GPU

#### Scenario: Subclass of a public error
- **GIVEN** a format 0 driver whose `open` raises a subclass of `EnvConnectionError`
- **WHEN** `env.open` is called
- **THEN** it is answered with `data.kind` `EnvConnectionError` and the exception's message

#### Scenario: Any other exception
- **GIVEN** a format 0 driver whose `open` raises `KeyError("zone")`
- **WHEN** `env.open` is called
- **THEN** it is answered with `data.kind` `EnvError` and the message `KeyError: 'zone'`

### Requirement: REQ-ENVDRV-011 Refusals move an environment down the fallback list

IF bringing up an environment on a machine fails with any error kind but `Cancelled`, THEN the daemon SHALL try the next machine the environment may move to, in the order of the first machine's fallback list.

#### Scenario: Falling back
- **GIVEN** a machine `docker:a` whose fallback list is `docker:b`
- **WHEN** `env.open` on `docker:a` answers `ResourceUnmet`
- **THEN** `env.open` is called on `docker:b` and the environment is opened there

#### Scenario: Nothing holds it
- **GIVEN** the same machines, `docker:a` answering `ResourceUnmet` and `docker:b` answering `EnvConnectionError`
- **WHEN** the environment is brought up
- **THEN** it fails as `EnvConnectionError` with a message naming both machines and why each refused

#### Scenario: Role of one driver
- **GIVEN** a machine `docker:a` whose fallback list is `ssh:b`, and a role typed as the docker driver's own
- **WHEN** `env.open` on `docker:a` answers `ResourceUnmet`
- **THEN** the environment fails as `ResourceUnmet` with that message, and nothing is opened on `ssh:b`

### Requirement: REQ-ENVDRV-012 Cancelled calls

WHEN `rpc.cancel` names a call not yet answered, the driver SHALL stop its work and answer that id once, with error -32800 or, where the work of any call but `env.open` was done already, with its result.

#### Scenario: Cancelling an open
- **GIVEN** an `env.open` still bringing a sandbox up, on a platform that takes one down when asked
- **WHEN** `rpc.cancel` names its id
- **THEN** it is answered once, with error -32800
- **AND** no sandbox of that request name is running once it is answered

#### Scenario: Cancelling an open on a platform that does not remove
- **GIVEN** an `env.open` still bringing a sandbox up, on a platform that refuses to remove it
- **WHEN** `rpc.cancel` names its id
- **THEN** it is answered once, with error -32800, and the driver's standard error names the sandbox that may still run
- **AND** the driver asks for its removal again until it is down or the driver process ends

#### Scenario: Driver that does not stop
- **GIVEN** a format 0 driver whose `open` ignores its cancellation and answers a managed sandbox
- **WHEN** `rpc.cancel` names that `env.open`
- **THEN** the driver host closes the sandbox and then answers error -32800, never the sandbox

#### Scenario: Cancelling what is already answered
- **GIVEN** a call that was answered
- **WHEN** `rpc.cancel` names its id
- **THEN** the driver sends nothing and serves the next call

### Requirement: REQ-ENVDRV-013 Sandbox answered after its caller gave up

IF `env.open` answers a managed sandbox after its caller sent `rpc.cancel` for it, THEN the caller SHALL call `env.close` with that sandbox.

#### Scenario: Answer and cancel crossing
- **GIVEN** an `env.open` whose successful answer is on its way
- **WHEN** the caller sends `rpc.cancel` and then reads that answer
- **THEN** it calls `env.close` with the sandbox and no environment is left on it

### Requirement: REQ-ENVDRV-014 Sandboxes are marked with their owner

WHEN a Python driver calls `sharing.labels` in the driver host, `sharing.labels` SHALL return the `owner.pid` of `driver.hello` as the `humanize.pid` label.

#### Scenario: Label of a new sandbox
- **GIVEN** a driver host with pid 5001 started by a flow runner with pid 4242
- **WHEN** the docker driver brings a container up
- **THEN** the container's `humanize.pid` label is `4242`

#### Scenario: Sandbox of a host that crashed
- **GIVEN** that container, and its driver host killed while the flow runner lives
- **WHEN** another run calls `env.sweep` on the same machine
- **THEN** the container is still running

### Requirement: REQ-ENVDRV-015 Sweeping before opening

WHEN the daemon or a flow runner brings a sandbox up on a driver with the `sweep` capability, it SHALL call `env.sweep` with the same config before `env.open`.

#### Scenario: Container left by a dead run
- **GIVEN** a container whose `humanize.pid` label names a process of this host that is gone
- **WHEN** a new run opens an environment on the same docker machine
- **THEN** the old container is removed before the new one is started

### Requirement: REQ-ENVDRV-016 Runs share one machine

WHILE several driver processes on one host open sandboxes on one machine of the `docker`, `swarm`, `slurm` or `apple-container` driver, each process SHALL hold the lock of `sharing.held` for that driver and machine from reading what is taken until its own sandbox is marked or given up.

#### Scenario: Two runs asking for the last GPU
- **GIVEN** a docker machine with one GPU
- **WHEN** two flow runners call `env.open` for one GPU each at the same moment
- **THEN** one is answered with a sandbox and the other with `ResourceUnmet` naming the first one's container and pid

### Requirement: REQ-ENVDRV-017 Amounts a driver does not say

WHERE `Sandbox.resources` leaves an amount out, the daemon SHALL use the amount the reached machine reports.

#### Scenario: Container with no CPU limit
- **GIVEN** a container started with no CPU limit on a host with 16 CPUs
- **WHEN** `env.open` answers `resources` without `cpu_count`
- **THEN** the environment has 16 CPUs

#### Scenario: Amount said to be zero
- **WHEN** `env.open` answers `resources` with `gpu_count` 0
- **THEN** the environment has no GPU, whatever the reached machine reports

### Requirement: REQ-ENVDRV-018 Asking about fences brings nothing up

WHEN `env.unfenced` is called, the driver SHALL answer from the config alone, with `null` where the driver is not loaded and its dependencies are not installed.

#### Scenario: Dependencies not installed
- **GIVEN** a package whose dependencies are not installed
- **WHEN** `env.unfenced` is called
- **THEN** it answers `{"unfenced": null}` and nothing is installed

#### Scenario: Config that is refused
- **WHEN** `env.unfenced` is called with a config the driver's `Config` refuses
- **THEN** it answers `{"unfenced": null}`

#### Scenario: Driver declaring nothing
- **GIVEN** a driver without the `unfenced` capability
- **WHEN** `env.unfenced` is called
- **THEN** it answers `{"unfenced": null}`

### Requirement: REQ-ENVDRV-019 Settings read by the driver's Config

IF a call other than `env.unfenced` carries a `config` the driver's `Config` refuses, THEN the driver SHALL answer an error of kind `EnvUnavailable` whose message says why, before reaching anything.

#### Scenario: Saving a machine with a bad setting
- **GIVEN** a docker config listing the same GPU twice
- **WHEN** `env.validate` is called with it
- **THEN** it is answered with `EnvUnavailable` and a message holding `duplicate GPU specified`

#### Scenario: Setting no field declares
- **WHEN** `env.open` is called with a config holding an undeclared key
- **THEN** it is answered with `EnvUnavailable` naming that key, and no sandbox is brought up

### Requirement: REQ-ENVDRV-020 End of input

WHEN its standard input ends, an env-driver process SHALL cancel its open calls, close each managed sandbox it opened and has not closed, and exit.

#### Scenario: Owner killed
- **GIVEN** a flow runner with one running container opened through a driver process
- **WHEN** the flow runner is killed with `SIGKILL`
- **THEN** the driver process removes the container and exits with status 0

#### Scenario: Interrupt at the owner's terminal
- **GIVEN** the same container, and the flow runner in the foreground of a terminal
- **WHEN** `SIGINT` is sent to the flow runner's process group and the flow runner ends
- **THEN** the driver process gets no signal, removes the container and exits with status 0

### Requirement: REQ-ENVDRV-021 Driver process lost

IF an env-driver process cannot be started, or exits with calls unanswered, THEN its owner SHALL fail each of those calls with kind `EnvUnavailable`, read `env.unfenced` as null, and start a new process for its next call.

#### Scenario: Program that is missing
- **GIVEN** a format 1 package whose `[exec].command` names no program
- **WHEN** an environment is opened on it
- **THEN** it fails as `EnvUnavailable` with a message naming the driver

#### Scenario: Crash during an open
- **GIVEN** a driver host that crashed after it started a container and before it answered `env.open`
- **WHEN** its owner has ended and another run sweeps the same machine
- **THEN** the container is removed

#### Scenario: Closing after a crash
- **GIVEN** a sandbox opened through a driver process that has since crashed
- **WHEN** the owner closes the environment
- **THEN** a new driver process takes `env.close` with the same sandbox and takes it down

### Requirement: REQ-ENVDRV-022 Exec bridge of format 0 drivers

WHEN the `open` of a format 0 driver answers a sandbox with target `exec`, the driver host SHALL answer `env.open` with the `exec://` target that runs `hmz-envdriver-bridge` for that sandbox.

#### Scenario: Running a command through the bridge
- **GIVEN** a format 0 driver with an `exec` method whose `open` answered target `exec`
- **WHEN** coganchor runs a command on the `exec://` target `env.open` answered
- **THEN** the command's input, output, error output and exit status are those of the driver's `exec`, as `protocol/envdriver/hmz-envdriver-bridge.1.scd` states

#### Scenario: Driver without exec
- **GIVEN** a format 0 driver without an `exec` method
- **WHEN** its `open` answers target `exec`
- **THEN** `env.open` is answered with `data.kind` `EnvError`

### Requirement: REQ-ENVDRV-026 The env driver API alone

WHEN a driver imports `hmz.envdrivers`, the package SHALL import no other module of Humanize's.

#### Scenario: Without the flow library
- **GIVEN** a Python with `pydantic` and without `hmz-flowrt`
- **WHEN** `hmz.envdrivers` and `hmz.envdrivers.sharing` are imported
- **THEN** both are imported, and `EnvError` is defined in `hmz.envdrivers`

## Invariants

### Invariant: INV-ENVDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The env driver discovery process SHALL read `hmz.toml` manifests alone without spawning or executing untrusted workspace driver executables.

### Invariant: INV-ENVDRV-002 OpenRequest alias normalization and JSON round-trip
- **Category:** `idempotency`
- **Verification:** `pbt`

The `OpenRequest` JSON normalizer SHALL map any valid `machine` or `runtime` alias payload into an equivalent canonical JSON representation whose round-trip serialization preserves `machine` identically.

### Invariant: INV-ENVDRV-003 One answer per call
- **Category:** `ordering`
- **Verification:** `pbt`

The env-driver process SHALL answer each request id exactly once, and SHALL NOT send an `env.progress` for an id it has answered, for any interleaving of calls and `rpc.cancel`.

### Invariant: INV-ENVDRV-004 Living runs keep their sandboxes
- **Category:** `integrity`
- **Verification:** `pbt`

The `env.sweep` method SHALL NOT take down a sandbox whose labels name another user, another host, or a process that exists.

### Invariant: INV-ENVDRV-005 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The env drivers of Humanize's own SHALL start through their own shell scripts, on whichever machine a script runs, only programs declared in `protocol/envdriver/effects.yaml`.

### Invariant: INV-ENVDRV-006 Where compiled modules are left
- **Category:** `security`
- **Verification:** `contract`

The driver host SHALL leave compiled Python modules only beside the modules of Humanize, of the standard library and of the packages of the Python it runs on, and none beside a driver from elsewhere, what such a driver depends on, or a flow.
