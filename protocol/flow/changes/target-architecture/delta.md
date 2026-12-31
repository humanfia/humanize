# Delta: target-architecture, unit flow

Every item is marked with the unit of the plan that applies it: "(unit 15)" or "(unit 21)". A unit applies exactly its items and takes them out of this file; the mark itself does not go into the live files. In a pair of blocks, `old` is the text now in the file and `new` is what takes its place.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** (unit 15, unit 21) Nothing for a flow to do: its worker takes the same lines over the socket `HMZ_FLOW_CALLBACK` names.

## Inbound Contract Diff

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

### `subprocess.ipc` (unit 21)

```old
    - unix://{env:HMZ_FLOW_CALLBACK}  # the daemon, or coganchor's node on another machine: all a worker says or is told
```

```new
    - unix://{env:HMZ_FLOW_CALLBACK}  # coganchor's node of the worker's machine: all a worker says or is told
```

## MODIFIED Requirements

<!-- The sentence and every scenario without a mark are unchanged. -->

### Requirement: REQ-FLOW-013 Flow worker process and its one channel (unit 15)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHEN the daemon describes or runs a flow, it SHALL do so through a flow worker process that speaks `protocol/flow/openrpc.json` only over the socket named by `HMZ_FLOW_CALLBACK`: hmz's Python worker for `format = "0"`, `[exec].command` for `format = "1"`.

#### Scenario: Format 0 flow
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
