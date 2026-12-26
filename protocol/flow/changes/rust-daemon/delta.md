# Words of the flow protocol that contradict what is approved

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message changes its form.

## Proposals

### F5 Words that contradict what is approved

- **What:** `ErrorData` says that every field after `kind` belongs to that kind, while `refused` stands beside any kind, and `returncode` may be that of the exception `refused` names; and `[exec].setup` of a flow does not say, as that of a driver does, that it runs in a copy that is moved afterwards.
- **Where:** `openrpc.json`, `ErrorData`; `schemas/flow.schema.json`, `exec.setup`.
- **Python daemon:** Not to be compared.
- **If refused:** Nothing breaks; the documents contradict each other or the code.
- **Advice:** Take it.

## Inbound Contract Diff

`openrpc.json`, `ErrorData`:

```diff
-"description": "data of every error. The fields after kind are the class's own: one is there where the kind has it and the exception holds a value of the type stated."
+"description": "data of every error. The fields after kind are the class's own, but for refused, which stands beside any kind, and for the returncode of the exception it names: one is there where the kind has it and the exception holds a value of the type stated."
```

`schemas/flow.schema.json`, `exec.setup`:

```diff
-"description": "A command run once in the flow's directory when it is installed."
+"description": "A command run once in the flow's directory when it is installed, in the copy to be installed, which is moved into place after it: nothing it leaves may name the directory it ran in."
```

## Outbound Effects Diff

None.

## MODIFIED Requirements

### Requirement: REQ-FLOW-034 Refusal a flow ends by

IF a flow ends by an exception that is an `hmz.sdk.Refused`, THEN the flow worker SHALL answer `flow.run` with an error whose `data.refused` names the class of `hmz.flows` outside `BudgetExceeded` it was raised from, or is empty where there is none.

#### Scenario: A refusal that is a spent budget too
- **GIVEN** a flow raising its own `class Stop(Refused, CostExceeded)`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `CostExceeded` and `data.refused` is empty
- **AND** the epic ends `refused` with an empty `error`

#### Scenario: A refusal raised from a throttled harness
- **GIVEN** a flow that runs `raise Refused("try again later") from HarnessThrottled("busy")`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `Raised` and `data.refused` is `HarnessThrottled`
- **AND** the epic ends `refused` with the `error` `HarnessThrottled`

#### Scenario: A refusal raised from a spent budget
- **GIVEN** a flow that runs `raise Refused("declined") from CostExceeded("over")`
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is empty

#### Scenario: A worker that does not say it
- **GIVEN** a flow worker that answers `flow.run` with `data` `{"kind": "CostExceeded", "own": false}`
- **WHEN** the epic ends
- **THEN** it ends `budget` with the `error` `CostExceeded`, as it did before

#### Scenario: A refusal raised from a command that failed
- **GIVEN** a flow that runs `raise Refused("no tests") from failed`, `failed` being the `EnvCommandFailed` of a command that exited with 3
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is `EnvCommandFailed` and `data.returncode` is `3`
