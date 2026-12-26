# Two endings of an epic a flow worker cannot tell the daemon

Nothing here is in force. Code is named by its path under `packages`.

## Compatibility

- **Level:** `additive`
- **Migration:** None. A daemon reads an error without the new field as it does today, so a worker that does not send it goes on working. `info.version` of `openrpc.json` becomes 1.1.0. A daemon of 1.0.0 refuses a field it does not know, as `ErrorData` is closed; no release has one, and hmz's worker and daemon come together.

## Proposals

### F1 An epic ended by a flow's own refusal

- **What:** A worker says of the exception that ended a flow whether it is a refusal (`hmz.sdk.Refused`, or a class derived from it), and which class of `hmz.flows` it was raised from.
- **Why:** `Ending` of `protocol/daemon/openrpc.json` asks for both, and `ErrorData` has no word for either. A class that is both `Refused` and `CostExceeded` is to end its epic as `refused`, and ends it as `budget`. `raise Refused("try again later") from HarnessThrottled(...)` is to name `HarnessThrottled`, and names nothing.
- **Where:** `hmz-flowrt/src/hmz/flows/_internal/faults.py` (`fault_of`), `hmz-wire/src/flow.rs` (`ErrorData`) and `hmz-daemon/src/run/ending.rs`. The code is still to be written.
- **Python daemon:** Yes, both. It ran the flow itself and looked at the exception.
- **If refused:** These two rare endings are told differently from the Python daemon: the first as out of budget, the second without the cause. The epic ends either way, and its message is the same. `Ending` then promises more than is done.
- **Advice:** Take it.

## Inbound Contract Diff

`openrpc.json`, `ErrorData`:

```diff
+ "refused": {
+  "type": "string",
+  "description": "Of flow.run failing by an exception that is an hmz.sdk.Refused, whatever its kind: the class of hmz.flows outside BudgetExceeded it was raised from (its __cause__), named as ErrorKind names one, or `` where it was raised from none. Absent of any other exception."
+ }
  "returncode": {
   "type": "integer",
-  "description": "Of EnvCommandFailed."
+  "description": "Of EnvCommandFailed. Where refused is EnvCommandFailed, that of the exception refused names."
  }
```

`info.version`: `1.0.0` becomes `1.1.0`. `protocol` of `worker.take` stays `"1"`.

## Outbound Effects Diff

None.

## ADDED Requirements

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
