# Delta: target-architecture, unit flow

Every item is marked with the unit of the plan that applies it: "(unit 7)", "(unit 15)" or "(unit 21)". A unit applies exactly its items and takes them out of this file; the mark itself does not go into the live files. In a pair of blocks, `old` is the text now in the file and `new` is what takes its place.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** (unit 7) A flow that imports a third-party package, `hmz.sdk` among them, that it found only because its worker ran in the environment of hmz: list it in `dependencies` of its `hmz.toml` (`hmz-sdk` for `hmz.sdk`), or set `HMZ_PYTHON` to an interpreter that has it and `hmz-flowrt`. A flow that loads another lists what that one lists too, character for character. A manifest without `dependencies` stays valid, and an older hmz ignores the key. (unit 15, unit 21) Nothing for a flow to do: its worker takes the same lines over the socket `HMZ_FLOW_CALLBACK` names.

## Inbound Contract Diff

### protocol/flow/schemas/flow.schema.json (unit 7)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "Unused where another worker runs the flow, and where HMZ_PYTHON names the Python." -->

ADDED in `properties`, after `url`:

```json
"dependencies": {
  "type": "array",
  "items": {
    "type": "string",
    "pattern": "^[A-Za-z0-9][^@\\u0000-\\u001f]*(@ *(git\\+)?https://[^\\u0000-\\u001f$]*)?$",
    "description": "A PEP 508 requirement; a URL in it is https:// or git+https:// and holds no $."
  },
  "default": [],
  "description": "What the flow imports beyond the standard library, hmz.flows and what hmz-flowrt itself depends on. hmz installs it beside hmz-flowrt in the Python environment it makes for hmz's own worker. Unused where another worker runs the flow, and where HMZ_PYTHON names the Python. hmz.sdk is no part of that environment: a flow that imports it lists hmz-sdk."
}
```

### protocol/flow/openrpc.json (unit 7)

Appended to the `description` of `flow.resolve`: ` A flow whose dependencies the flow of this worker does not list is refused as FlowDefinitionError (REQ-FLOW-039).` No method, parameter, result or kind changes, and `info.version` stays `1.1.0`.

### protocol/flow/sdk/hmz/flows/__init__.pyi, `load` (unit 7)

After the sentence that ends in ``the `ref` of a flow so loaded is `id:KEY`.``, a paragraph:

```new
    A `dependencies` list in `hmz.toml` names, as PEP 508 requirements, what the flow imports
    beyond the standard library and `hmz.flows`. A flow runs in its caller's worker, so a
    caller lists what the flows it loads list.
```

Under `Raises:`:

```old
            invalid, an entry point names no `flow`, or its module raises.
```

```new
            invalid, an entry point names no `flow`, its module raises, or it lists a
            dependency its caller does not.
```

### protocol/flow/asyncapi.yaml, `info.description` (unit 21)

```old
    The daemon listens on that socket for a local worker; for a remote one coganchor's node
    listens, and relays each line and its answer (protocol/coganchor/openrpc.json,
    flows.callback). A worker cannot tell the two apart.
```

```new
    coganchor's node of the worker's machine listens on that socket, on the daemon's own machine
    as on any other, and relays each line and its answer (protocol/coganchor/openrpc.json,
    flows.callback).
```

## Outbound Effects Diff

`protocol/flow/effects.yaml`. Every line is given whole.

### `filesystem.read` (unit 7)
<!-- beyond the plan; approved with pull request 1827 -->

After the line of `{flow:dir}/**`:

```new
    - ${XDG_CACHE_HOME}/hmz/flow-workers/*/**  # the environment it runs in: hmz-flowrt and what `dependencies` names, imported
```

### `subprocess.ipc` (unit 21)

```old
    - unix://{env:HMZ_FLOW_CALLBACK}  # the daemon, or coganchor's node on another machine: all a worker says or is told
```

```new
    - unix://{env:HMZ_FLOW_CALLBACK}  # coganchor's node of the worker's machine: all a worker says or is told
```

## ADDED Requirements

<!-- They go after REQ-FLOW-037, before `## Invariants`. -->

### Requirement: REQ-FLOW-038 Dependencies of a flow (unit 7)

WHEN hmz's Python worker is started for a flow in an environment the daemon made, the worker SHALL be able to import what each entry of the manifest's `dependencies` installs.

#### Scenario: A flow that lists what it imports
- **GIVEN** a format 0 flow with `dependencies = ["httpx>=0.28"]` whose module imports `httpx`
- **WHEN** a worker takes `flow.describe` or `flow.run` for it
- **THEN** the module is imported and the call is answered

#### Scenario: A flow that lists the SDK
- **GIVEN** a flow with `dependencies = ["hmz-sdk"]` that raises `hmz.sdk.Refused`
- **WHEN** `flow.run` is answered
- **THEN** it is answered as REQ-FLOW-034 says

#### Scenario: A flow that does not list what it imports
- **GIVEN** a flow without `dependencies` whose module imports `hmz.sdk`
- **WHEN** a worker takes `flow.describe`
- **THEN** it answers an error of kind `FlowDefinitionError` whose message names `hmz.sdk`

### Requirement: REQ-FLOW-039 Dependencies of a loaded flow (unit 7)

IF a flow loads another whose `dependencies` hold an entry that the manifest of the flow its worker was started for does not hold, character for character, THEN the daemon SHALL answer `flow.resolve` with an error of kind `FlowDefinitionError` that names that entry.

#### Scenario: A caller that lists it too
- **GIVEN** a flow and one it loads, both with `dependencies = ["httpx>=0.28"]`
- **WHEN** the first calls the second
- **THEN** the second runs in the worker of the first

#### Scenario: A caller that does not
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "and saying to list it in the caller's `hmz.toml`" -->
- **GIVEN** a flow without `dependencies` that loads one with `dependencies = ["httpx>=0.28"]`
- **WHEN** `load` is called
- **THEN** `FlowDefinitionError` is raised, naming `httpx>=0.28` and saying to list it in the caller's `hmz.toml`, and no module of the loaded flow is imported

## MODIFIED Requirements

<!-- The sentence and the first five scenarios are unchanged. -->

### Requirement: REQ-FLOW-012 Flow manifest schema validation (unit 7)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

IF a `hmz.toml` with `type = "flow"` fails validation against `protocol/flow/schemas/flow.schema.json`, THEN the loader SHALL reject it before starting any worker process.

#### Scenario: Format 0 flow
- **GIVEN** a flow directory whose `hmz.toml` has `format = "0"`, `type`, `id`, `name`, one entry with a `function`, and no `[exec]`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Format 0 entry without a function
- **GIVEN** a `format = "0"` manifest whose only entry has no `function`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Format 1 flow without a command
- **GIVEN** a `format = "1"` manifest without `[exec].command`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Unknown format
- **GIVEN** a manifest with `format = "2"`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

#### Scenario: Unknown key
- **GIVEN** a valid manifest of either format with an additional key `later`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Dependencies (unit 7)
- **GIVEN** a valid manifest with `dependencies = ["httpx>=0.28", "dep @ git+https://example.com/dep@v1"]`
- **WHEN** the manifest is validated
- **THEN** it is accepted

#### Scenario: Dependency that is no requirement (unit 7)
- **GIVEN** a manifest whose `dependencies` hold `--index-url=https://example.com`, `./dep`, `dep @ file:///srv/dep` or `dep @ https://example.com/${HOME}/dep.whl`
- **WHEN** the manifest is validated
- **THEN** it is rejected and no worker process is started

<!-- The sentence and every scenario without a mark are unchanged. -->

### Requirement: REQ-FLOW-013 Flow worker process and its one channel (unit 7) (unit 15)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHEN the daemon describes or runs a flow, it SHALL do so through a flow worker process that speaks `protocol/flow/openrpc.json` only over the socket named by `HMZ_FLOW_CALLBACK`: hmz's Python worker for `format = "0"`, `[exec].command` for `format = "1"`.

#### Scenario: Format 0 flow (unit 7)
- **GIVEN** an installed format 0 flow that worked with hmz at 3c92922b0 and imports, beyond the standard library, only `hmz.flows` and what its `dependencies` name
- **WHEN** an epic of it starts
- **THEN** `python -Pm hmz.flows.worker` is started, takes `flow.run`, and no module of the flow is imported by the daemon

#### Scenario: Format 1 flow
- **GIVEN** an installed format 1 flow
- **WHEN** an epic of it starts
- **THEN** its `[exec].command` is started in the flow's directory and takes `flow.run`

#### Scenario: Worker on another machine (unit 15)
- **GIVEN** a flow whose `flow_env` is another machine
- **WHEN** an epic of it starts
- **THEN** the worker there exchanges its lines with a socket of coganchor's on that machine, and opens no connection to `hmz-daemon`

#### Scenario: Worker on this machine (unit 15)
- **GIVEN** a flow whose `flow_env` is the machine of the daemon
- **WHEN** an epic of it starts
- **THEN** the worker exchanges the same lines with a socket of coganchor's on this machine, and opens no connection to `hmz-daemon`

#### Scenario: Worker that prints
- **GIVEN** a flow that calls `print("hello")`
- **WHEN** it runs
- **THEN** `hello` is written to the worker's log and no message of the protocol is affected

#### Scenario: Describing a flow
- **WHEN** a worker takes `flow.describe` naming one entry
- **THEN** it answers the `FlowSpec` of that entry, with the JSON Schema of its params and all its roles

#### Scenario: Worker that dies
- **GIVEN** a flow under way
- **WHEN** its worker exits before answering `flow.run`
- **THEN** the epic ends as failed, its harnesses are stopped, and what its calls derived and acquired is released as `call.end` does
