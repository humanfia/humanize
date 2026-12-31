# Delta: target architecture, envdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. -->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** a format 0 env driver that takes `EnvError`, `EnvUnavailable`, `EnvConnectionError` or `ResourceUnmet` from `hmz.flows` is to import them from `hmz.envdrivers` (unit 5). A driver that imports nothing of Humanize's but `hmz.envdrivers`, and every format 1 driver, needs no change.

## Inbound Contract Diff

### `protocol/envdriver/openrpc.json`

- `components.schemas.Plugin.properties.object.description` (unit 17)

  ```diff
  - as hmz.toml says it: a module under root, or for one of Humanize's own drivers a module of hmz named whole. Sent for format 0 alone.
  + as hmz.toml says it: a module under root. Sent for format 0 alone.
  ```

- `info.version` (unit 23)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - 1.0.0
  + 1.0.1
  ```

- `env.open`, `description`, append after a space (unit 23)

  ```diff
  + It answers what the platform brought up, not having reached it through coganchor: its owner does, and closes a managed machine it cannot reach.
  ```

### `protocol/envdriver/asyncapi.yaml`

- `servers.stdio.description` (unit 17)

  ```diff
  - the package's directory; for a format 0 package, and for each of Humanize's own drivers,
  -       `<python> -Pm hmz.drivers`, <python> being the interpreter hmz-drivers is installed for,
  -       started in its owner's working directory.
  + the package's directory; for a format 0 package, `<python> -Pm hmz.drivers`, <python>
  +       being the one the daemon keeps for driver hosts, started in its owner's working directory.
  ```

### `protocol/envdriver/sdk/hmz/envdrivers/__init__.pyi`

### `protocol/envdriver/sdk/hmz/envdrivers/sharing.pyi`

`protocol/envdriver/schemas/env-driver.schema.json` and `protocol/envdriver/hmz-envdriver-bridge.1.scd` stay as they are.

## Outbound Effects Diff

### `protocol/envdriver/effects.yaml`

- `filesystem.read`, in the comment of `${XDG_CONFIG_HOME}/hmz/settings.toml`: delete `; used by the docker, swarm, slurm and apple-container drivers: the setting coganchor` (unit 23)

- `filesystem.read`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - ${XDG_DATA_HOME}/hmz/programs/*/bin/*/coganchor
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `filesystem.write`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `filesystem.create`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `env.read`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - XDG_DATA_HOME
  ```

- `subprocess.exec`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - coganchor
  ```

- `subprocess.ipc`, delete each of these lines whole, its comment with it (unit 23)

  ```diff
  - - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
  - - unix://${TMPDIR}/hmz-{uid}/coganchor.sock
  ```

## ADDED Requirements

### Requirement: REQ-ENVDRV-023 No env driver at the controller (unit 23)

The env drivers of Humanize's own SHALL NOT connect to the coganchor controller or start it.

#### Scenario: No controller
- **GIVEN** a machine with no coganchor program and no controller running
- **WHEN** `env.open` is called on the docker driver
- **THEN** it is answered a `Sandbox`, and no controller is running

### Requirement: REQ-ENVDRV-024 A sandbox checked before it is used (unit 23)

WHEN `env.open` answers a sandbox whose `target` is not `local`, the daemon SHALL reach the machine and its workdir through coganchor before anything of the run is started there.

#### Scenario: Workdir that is not there
- **GIVEN** a machine without the workdir the sandbox names
- **WHEN** the environment is brought up
- **THEN** that machine fails as `EnvUnavailable` with a message naming it and the workdir

#### Scenario: Machine out of reach
- **WHEN** the machine cannot be reached
- **THEN** that machine fails as `EnvConnectionError` with a message naming it

### Requirement: REQ-ENVDRV-025 A sandbox out of reach closed (unit 23)

IF a sandbox that `env.open` answered cannot be reached or lacks its working directory, THEN the daemon SHALL take that machine as having refused, with `EnvConnectionError` or `EnvUnavailable`, once it has called `env.close` with the sandbox where its `managed` is true.

#### Scenario: A container that answers nothing
- **GIVEN** a docker machine whose container cannot be reached
- **WHEN** the environment is brought up
- **THEN** `env.close` is called with that sandbox once, and no container of the run is left

#### Scenario: A machine nobody brought up
- **GIVEN** a sandbox whose `managed` is false
- **WHEN** it cannot be reached
- **THEN** `env.close` is not called

#### Scenario: Stopped meanwhile
- **GIVEN** a sandbox whose `managed` is true being checked
- **WHEN** its epic is stopped
- **THEN** the check is given up and the sandbox is closed

## MODIFIED Requirements

### Requirement: REQ-ENVDRV-011 Refusals move an environment down the fallback list (unit 23)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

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

#### Scenario: Brought up and out of reach
- **GIVEN** a machine `docker:a` whose fallback list is `docker:b`
- **WHEN** `env.open` on `docker:a` answers a sandbox the daemon cannot reach
- **THEN** `env.open` is called on `docker:b` and the environment is opened there

## MODIFIED Invariants

### Invariant: INV-ENVDRV-006 Where compiled modules are left (unit 17)
<!-- beyond the plan; approved with pull request 1827 -->
- **Category:** `security`
- **Verification:** `contract`

The driver host SHALL leave compiled Python modules only beside the modules of Humanize, of the standard library and of the packages of the Python it runs on, and none beside a driver, what a driver depends on, or a flow.
