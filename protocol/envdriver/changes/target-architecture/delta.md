# Delta: target architecture, envdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. -->

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** a format 0 env driver that takes `EnvError`, `EnvUnavailable`, `EnvConnectionError` or `ResourceUnmet` from `hmz.flows` is to import them from `hmz.envdrivers` (unit 5). A driver that imports nothing of Humanize's but `hmz.envdrivers`, and every format 1 driver, needs no change.

## Inbound Contract Diff

### `protocol/envdriver/openrpc.json`

- `driver.prepare`, `description` (unit 5)

  ```diff
  - where `uv` is missing or cannot install them
  + where neither `uv` nor `pip` of the host's Python can install them
  ```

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

- Module docstring (unit 5)

  ```diff
  - Importing `hmz.envdrivers`
  - imports no hmz module but `hmz.flows`; the four errors are `hmz.flows`'s own classes.
  + Importing it imports no
  + other module of hmz's; the four errors are its own, and the owner raises to a flow the class
  + of `hmz.flows` of the same name.
  ```

- The imports of the four errors (unit 5)

  ```diff
  - from hmz.flows import (
  -     EnvConnectionError as EnvConnectionError,
  - )
  - from hmz.flows import (
  -     EnvError as EnvError,
  - )
  - from hmz.flows import (
  -     EnvUnavailable as EnvUnavailable,
  - )
  - from hmz.flows import (
  -     ResourceUnmet as ResourceUnmet,
  - )
  ```

- Insert after `__all__`, which stays as it is, and before `NEEDS` (unit 5)

  ```diff
  + class EnvError(Exception):
  +     """An environment failed; itself for any failure no subclass names."""
  +
  + class EnvUnavailable(EnvError):
  +     """The machine is gone, or the workdir does not exist."""
  +
  + class EnvConnectionError(EnvError, ConnectionError):
  +     """The machine, or the platform it is on, cannot be reached."""
  +
  + class ResourceUnmet(Exception):
  +     """The machine has not left what was asked of it. No `EnvError`."""
  ```

### `protocol/envdriver/sdk/hmz/envdrivers/sharing.pyi`

- Module docstring (unit 5)

  ```diff
  - Importing it imports no hmz module but `hmz.flows`.
  + Importing it imports no hmz module but `hmz.envdrivers`.
  ```

- `share`, `Raises` (unit 5)

  ```diff
  - hmz.flows.ResourceUnmet: When
  + hmz.envdrivers.ResourceUnmet: When
  ```

`protocol/envdriver/schemas/env-driver.schema.json` and `protocol/envdriver/hmz-envdriver-bridge.1.scd` stay as they are.

## Outbound Effects Diff

### `protocol/envdriver/effects.yaml`

- The comment at the head of the file (unit 5)

  ```diff
  - and {python:stdlib} the one of
  - # its standard library.
  + and {python:stdlib} the one of
  + # its standard library, and {python} the Python this process runs on.
  ```

- The comment at the head of the file, `{uv:index}`: replace `uv's own configuration (uv.toml, UV_INDEX_URL) names` by `uv's or pip's own configuration (uv.toml, pip.conf, UV_INDEX_URL, PIP_INDEX_URL) names` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `filesystem.read`, insert after `${XDG_CONFIG_HOME}/uv/uv.toml` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - ${XDG_CONFIG_HOME}/pip/pip.conf  # by `pip`, the same where there is no `uv`
  + - ${HOME}/.pip/pip.conf  # the same
  + - ${HOME}/Library/Application Support/pip/pip.conf  # the same, on a Mac
  + - /etc/pip.conf  # the same
  ```

- `network.outbound`, in the comment of `https://{uv:index}`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `env.read`, insert after `UV_INDEX_URL` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + # dynamic env var pattern: PIP_{option} # by `pip`: an option of its own configuration
  ```

- `filesystem.write`, in the comment of `${XDG_CACHE_HOME}/hmz/envdrivers/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
- `filesystem.create`, in the comment of `${XDG_CACHE_HOME}/hmz/envdrivers/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
- `network.outbound`, in the comment of `https://pypi.org:443/simple/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
- `network.outbound`, in the comment of `https://files.pythonhosted.org:443/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
- `network.outbound`, in the comment of `git+https://{driver:dependency}`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
- `env.write`, in the comment of `GIT_ASKPASS`: replace `` the git that `uv` starts `` by `` the git that `uv` or `pip` starts `` (unit 5)
- `env.write`, in the comment of `GIT_CONFIG_COUNT`: replace `` the git that `uv` starts `` by `` the git that `uv` or `pip` starts `` (unit 5)
- `subprocess.ipc`, in the comment of `signal://SIGKILL`: replace `the uv that driver.prepare started` by `the installer that driver.prepare started` (unit 5)

- `filesystem.tmpdir`, its comment (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - for each machine, made and removed with it
  + for each machine, made and removed with it; and `pip`, installing a driver's dependencies
  ```

- `subprocess.exec`, insert after `uv` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: `--no-cache-dir` -->

  ```diff
  + - "{python}"  # `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv`
  ```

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

### Requirement: REQ-ENVDRV-026 The env driver API alone (unit 5)

WHEN a driver imports `hmz.envdrivers`, the package SHALL import no other module of Humanize's.

#### Scenario: Without the flow library
- **GIVEN** a Python with `pydantic` and without `hmz-flowrt`
- **WHEN** `hmz.envdrivers` and `hmz.envdrivers.sharing` are imported
- **THEN** both are imported, and `EnvError` is defined in `hmz.envdrivers`

## MODIFIED Requirements

### Requirement: REQ-ENVDRV-008 Python host for format 0 drivers (unit 5)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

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

### Requirement: REQ-ENVDRV-009 Dependencies installed without importing the driver (unit 5)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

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
