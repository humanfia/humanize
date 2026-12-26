# What a coding agent writes to its standard error, shown to who follows an epic

Nothing here is in force, and no code of it is written. It is the daemon's half of S1, which
`protocol/harnessdriver/changes/cli-stderr/delta.md` tells in full: neither half is of use without
the other.

## Compatibility

- **Level:** `additive`
- **Migration:** None. `info.version` stays 4.16.0, which no release has yet. No message and no member is new: `printed` is what a client is told already for a line a flow prints, and `hmz run`, `hmz chat`, the interface in the terminal (with details on) and the SDK show it as they do that.

## Proposals

### S1 The standard error of a CLI, shown as it is written

- **What:** The daemon tells each line a driver sends as `turn.printed` to every client attached to the epic, as a `printed` record. It says neither which agent nor which turn wrote it, as the Python daemon did not. It strikes out credentials once more, as a driver of somebody else's may not have. Nothing of it is written to the epic's directory.
- **Where:** `hmz-daemon/src/host/bus.rs` tells `printed` today for what a flow prints; `hmz-daemon/src/plugins/drivers` drops what it does not know. Both are still to be changed.
- **Python daemon:** The same, with no credential struck out.
- **What it costs:** These records take their place in the 32 MiB kept of an epic for clients that attach later, so a CLI that writes a great deal pushes out what was told first. It was so with the Python daemon too.
- **If refused:** `printed` holds what flows print alone, and a warning of a CLI is in the host's log.
- **Advice:** Take it, together with the other half.

## Inbound Contract Diff

`openrpc.json`, `components.schemas.Message`, the description:

```diff
-shell, printed, notice,
+shell, printed (text, one line: what a flow printed, or a CLI wrote to its standard error, credentials struck out of the latter), notice,
```

## Outbound Effects Diff

None.

## ADDED Requirements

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
