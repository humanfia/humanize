# What a coding agent writes to its standard error

Nothing here is in force, and no code of it is written. It is one proposal, S1, in two halves: a
driver sends the lines (here), and the daemon shows them (`protocol/daemon/changes/cli-stderr/delta.md`).
Neither half is of use without the other. Code is named by its path under `packages`; "the Python
daemon" is the one the Rust daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None. `info.version` of `openrpc.json` stays 1.1.0, which no release has yet. A driver may never send the notification: format 0 packages whose driver starts its CLI by itself, and drivers of others, go on as they are. An owner that does not know it logs it and drops it, as `asyncapi.yaml` has it for every message it does not know.

## Proposals

### S1 The standard error of a CLI, shown as it is written

- **What:** A driver sends its owner each line a CLI writes to its standard error, as one notification, `turn.printed`. It names the session, and the turn that was running, or null where none was. The driver strikes out credentials first, cuts a line at 65536 characters, and lets no more than 1024 lines, or 1048576 characters, of a session wait.
- **Where:** The CLI's lines are read by `hmz-coganchor/src/hmz/coganchor/agents/session_process.py` (`_tee`, called at 333 and 880), which writes them to the driver host's standard error, and so into the host's log. `turn.event` cannot carry them: its kinds are what the agent said, and `notice` is the driver speaking. Both halves are still to be written.
- **Python daemon:** It showed each such line to everyone who followed the epic. It struck nothing out and cut only what is over 262144 characters.
- **Not the log itself:** The host's log also holds what the drivers log, their tracebacks and what other programs they start print. The Python daemon showed none of the drivers' own log, and nothing in the log tells one from the other.
- **Not covered:** A sign-in that is kept in a file of the account, has none of the known shapes and is printed by the CLI itself is not recognized. The Python daemon recognized nothing at all.
- **If refused:** A warning of a CLI, such as one of a setting it does not know or of a server it cannot reach, is in the host's log alone. A turn that fails still quotes the last of these lines as its reason.
- **Advice:** Take it. It is what users had. The striking out is new, and is wanted because clients keep these lines and a side conversation hands them to a model.

## Inbound Contract Diff

`openrpc.json`, `x-notifications`:

```diff
+ {
+  "name": "turn.printed",
+  "summary": "Driver to owner: a line a session's CLI wrote to its standard error.",
+  "description": "Whole lines, in the order written, after credentials were struck out. A driver may send none. A CLI's answer and its protocol are never sent so, nor is what the driver logs, nor what a CLI writes that was started for no session, as for models.list. A line of a CLI that serves several sessions is sent once, for the one it was started for. What the driver writes to its own standard error is unchanged.",
+  "params": [
+   {"name": "session_id", "required": true, "schema": {"$ref": "#/components/schemas/Id"}},
+   {"name": "turn_id", "required": true, "schema": {"oneOf": [{"$ref": "#/components/schemas/Id"}, {"type": "null"}]}, "description": "The turn the session was running as the line was read; null where it ran none, as while the CLI starts before a turn or stays open after one."},
+   {"name": "text", "required": true, "schema": {"type": "string", "maxLength": 65600}, "description": "One line without its LF or CR LF, bytes that are no UTF-8 replaced by U+FFFD; it may be empty. At most 65536 characters of the line, then `... (<n> more characters)` where it was cut; or `... (<n> lines left out)`, in place of lines that waited too long."}
+  ]
+ }
```

`openrpc.json`, `components.schemas`:

```diff
+ "Printed": {
+  "type": "object",
+  "description": "A line a session's CLI wrote to its standard error.",
+  "required": ["session_id", "turn_id", "text"],
+  "additionalProperties": false,
+  "properties": {
+   "session_id": {"$ref": "#/components/schemas/Id"},
+   "turn_id": {"oneOf": [{"$ref": "#/components/schemas/Id"}, {"type": "null"}]},
+   "text": {"type": "string", "maxLength": 65600}
+  }
+ }
```

`asyncapi.yaml`:

```diff
 channels.rpc.messages:
+      turnPrinted:
+        $ref: '#/components/messages/TurnPrinted'
 operations.sendTurnNotification.messages:
+      - $ref: '#/channels/rpc/messages/turnPrinted'
 components.messages:
+    TurnPrinted:
+      name: turn.printed
+      summary: A line a session's CLI wrote to its standard error; none of a turn follows its turn's response.
+      payload:
+        type: object
+        required: [jsonrpc, method, params]
+        additionalProperties: false
+        properties:
+          jsonrpc: { const: '2.0' }
+          method: { const: turn.printed }
+          params:
+            $ref: './openrpc.json#/components/schemas/Printed'
```

"Standard error is a log and carries nothing of the protocol" stays as it is: it speaks of the
driver's own standard error, not of the CLI's.

## Outbound Effects Diff

None.

## ADDED Requirements

### Requirement: REQ-HRNDRV-034 Standard error of a CLI told

WHERE a harness driver tells its owner what the CLI of a session writes to its standard error, the harness driver SHALL send each line of it as one `turn.printed`, in the order written, with `turn_id` the turn that session was running as the line was read, and null where it was running none.

#### Scenario: A warning in the middle of a turn
- **GIVEN** a session whose CLI writes `warn: no such setting` to its standard error in turn `t1`
- **WHEN** the driver reads that line
- **THEN** the owner is sent one `turn.printed` with `turn_id` `t1` and `text` `warn: no such setting`

#### Scenario: A line between two turns
- **GIVEN** a session whose CLI stays open after its turn was answered
- **WHEN** the CLI writes a line to its standard error before the next `turn.start`
- **THEN** the owner is sent one `turn.printed` with `turn_id` null

#### Scenario: A last line without its end
- **GIVEN** a CLI that writes `gone` with no LF and exits
- **WHEN** its standard error ends
- **THEN** the owner is sent one `turn.printed` with `text` `gone`

#### Scenario: A driver that tells none
- **GIVEN** a package whose driver never sends `turn.printed`
- **WHEN** a turn of it runs and its CLI writes to its standard error
- **THEN** the turn is answered as it is without that notification

#### Scenario: The driver's own log
- **GIVEN** a driver that logs a line of its own while a turn runs
- **WHEN** the turn is answered
- **THEN** no `turn.printed` held that line

### Requirement: REQ-HRNDRV-035 Lines of a turn before its answer

The harness driver SHALL send every `turn.printed` that names a turn before the answer of its `turn.start`, and none after it.

#### Scenario: Lines that still wait as the turn ends
- **GIVEN** a turn three lines of which wait to be sent
- **WHEN** the turn is answered
- **THEN** the three lines stand before that answer on the pipe

#### Scenario: A line read after the answer
- **GIVEN** a turn that was answered
- **WHEN** its CLI writes one more line
- **THEN** that line is sent with `turn_id` null

### Requirement: REQ-HRNDRV-036 No credential in a line told

IF a line a CLI wrote to its standard error holds a text shaped as a known credential, or a line of 8 or more characters of a value of the `env` of the session's account, THEN the harness driver SHALL put `[redacted]` in its place before it cuts or sends that line.

#### Scenario: The key of the account
- **GIVEN** a session on an account whose `env` has the value `my-own-gateway-key`
- **WHEN** its CLI writes `401 for my-own-gateway-key` to its standard error
- **THEN** the owner is sent `text` `401 for [redacted]`

#### Scenario: A key of nobody's account
- **GIVEN** a session on no account
- **WHEN** its CLI writes `using ghp_` followed by 36 letters
- **THEN** the owner is sent `text` `using [redacted]`

#### Scenario: A credential where the line is cut
- **GIVEN** a line of 70000 characters in which a value of the account's `env` begins at character 65530
- **WHEN** the driver sends that line
- **THEN** its `text` holds no part of that value

### Requirement: REQ-HRNDRV-037 Long lines cut

IF a line has more than 65536 characters once credentials are struck out, THEN the harness driver SHALL send its first 65536 characters followed by `... (<n> more characters)`, <n> being how many it left out.

#### Scenario: A line longer than the bound
- **GIVEN** a CLI that writes a line of 70000 times `x` to its standard error
- **WHEN** the driver sends that line
- **THEN** one `turn.printed` is sent, of 65536 times `x` followed by `... (4464 more characters)`

#### Scenario: A line as long as the bound
- **GIVEN** a CLI that writes a line of 65536 times `x` to its standard error
- **WHEN** the driver sends that line
- **THEN** its `text` is that line and nothing more

### Requirement: REQ-HRNDRV-038 Lines that wait for the owner

IF more than 1024 lines, or lines of more than 1048576 characters in all, of one session wait to be sent, THEN the harness driver SHALL let go of the oldest of them until neither is exceeded, and send one `... (<n> lines left out)` in their place.

#### Scenario: An owner that is slow to read
- **GIVEN** an owner that reads nothing while a CLI writes 1500 short lines in one turn, none of which was sent
- **WHEN** the owner reads again
- **THEN** it is sent `... (476 lines left out)` and then the last 1024 lines in their order

### Requirement: REQ-HRNDRV-039 Standard error read to its end

WHILE a CLI of a session has its standard error open, the harness driver SHALL go on reading it, whether or not its owner reads what is sent.

#### Scenario: A CLI that writes more than a pipe holds
- **GIVEN** an owner that reads nothing for a while
- **WHEN** a CLI writes 10485760 bytes to its standard error and then its answer
- **THEN** the CLI is never kept waiting, and its turn is answered once the owner reads again
