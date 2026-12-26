# What coganchor cannot tell the Rust daemon of a flow on another machine

Nothing here is in force. Code is named by its path under `packages`.

## Compatibility

- **Level:** `additive`
- **Migration:** None. A side that does not know the notification ignores it, as both documents say of any, and then nothing changes from today. `info.version` of `control.openrpc.json` becomes 3.7.0, and of `openrpc.json` 2.6.0.

## Proposals

### C1 A flow on another machine that has hung up is told of at once

- **What:** When a flow worker on another machine closes the connection a call of its waits on, the node tells the controller, and the controller the daemon, that nobody waits for that call.
- **Where:** `hmz-coganchor/src/node/flow.rs:515-560` does not look at the connection while a call is out, and `controller/flows.rs:85-133` has no way to pass it on. The daemon is ready for it (`hmz-daemon/src/flow/remote.rs:300-309`, `hmz-wire/src/peer.rs:45`). The code in coganchor is still to be written.
- **Python daemon:** No. It ran no flow worker on another machine.
- **If refused:** An agent's turn whose flow no longer listens runs to its end, and goes on spending, where the worker drops the connection without exiting. A worker that exits is noticed as it is.
- **Advice:** Take it.

Not a matter of the contract: the controller sends no `flows.exited` after `flows.stop`, though REQ-COGANCHOR-012 says it does. That is a fault of the code.

## Inbound Contract Diff

`control.openrpc.json`, `x-notifications`:

```diff
+ {
+  "name": "session.cancel",
+  "summary": "Of a node with `--cap flow`: nobody waits for the answer of a `flow.callback` any more.",
+  "description": "Sent once where the worker closes the connection whose line is called for before that call is answered. The call is answered all the same, and its answer is dropped.",
+  "params": [{"name": "id", "required": true, "schema": {"type": ["string", "integer"]}, "description": "The `id` of that call of the node's."}]
+ }
```

`openrpc.json`, `x-notifications`, the counterpart of the `session.cancel` a client sends:

```diff
+ {
+  "name": "session.cancel",
+  "summary": "Nobody waits for the answer of a `flows.callback` any more.",
+  "description": "Relayed from the node's, to the session that was called. The call is answered all the same: with -32800, or with what it came to.",
+  "params": [{"name": "id", "required": true, "schema": {"type": ["string", "integer"]}, "description": "The `id` of that call of the controller's."}]
+ }
```

## Outbound Effects Diff

None.

## ADDED Requirements

### Requirement: REQ-COGANCHOR-015 Callback given up by its worker

WHEN a flow worker closes a callback connection whose line has not been answered, the node and the controller SHALL tell the daemon session that was called, by `session.cancel` with the id of that call.

#### Scenario: A worker hangs up while a turn runs
- **GIVEN** a flow worker on another machine that called for a turn, not answered yet
- **WHEN** the worker closes that connection and goes on running
- **THEN** the daemon session gets `session.cancel` with the id of that `flows.callback`

#### Scenario: Another connection of the same worker
- **GIVEN** two callback connections of one worker, each with a call that waits
- **WHEN** the worker closes one of them
- **THEN** only the call of that one is given up, and the other is answered

#### Scenario: Answered already
- **GIVEN** a callback connection whose every line was answered
- **WHEN** the worker closes it
- **THEN** no `session.cancel` is sent
