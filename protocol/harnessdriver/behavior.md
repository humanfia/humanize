# Behavior Specification: harnessdriver

## Purpose

Provide the `hmz.toml` manifest schema, the bidirectional stdio JSON-RPC 2.0 wire protocol of harness-driver processes, and, for Python drivers, the `hmz.harnessdrivers` API (`protocol/harnessdriver/sdk/hmz/harnessdrivers/**/*.pyi`).

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or fields absent from `protocol/harnessdriver/openrpc.json`, or exposing public symbols in `hmz.harnessdrivers` absent from `protocol/harnessdriver/sdk/hmz/harnessdrivers/`.
- `OOS-002`: Spawning or executing untrusted workspace harness drivers automatically during discovery without explicit installation.
- `OOS-003`: Performing outbound side effects outside `protocol/harnessdriver/effects.yaml`.

## Requirements

### Requirement: REQ-HRNDRV-016 A tool the hook refused

WHERE the driver's mixins name `pre_tool_use`, the harness driver and the owner SHALL let no tool run that the hook refused, or had not answered when its turn was cancelled.

#### Scenario: A tool refused
- **GIVEN** a session with `pre_tool_use` hung on a harness that serves blocking hooks
- **WHEN** the owner answers `block` true with a reason
- **THEN** the tool does not run, and the agent is told the reason

#### Scenario: Cancelled while a tool waits
- **GIVEN** a `pre_tool_use` hook unanswered
- **WHEN** the owner cancels the turn
- **THEN** the driver sends `rpc.cancel` for that `hook.invoke` before it answers the turn, and the tool does not run

### Requirement: REQ-HRNDRV-030 An account's key sent to its own provider

WHEN a turn of the litellm driver runs under an account that holds a key, the driver SHALL send that key as the only credential of each request, and only to the endpoint of that account's provider or gateway, or refuse the turn before it sends anything.

#### Scenario: An address exported
- **GIVEN** an account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn on an OpenAI model runs under that account
- **THEN** the key is sent to `api.openai.com` alone

### Requirement: REQ-HRNDRV-050 Every program of a session held

WHEN a driver asks for a program in a session, the owner SHALL hold it and all it starts to the session's permission, or refuse the call and start nothing.

#### Scenario: A write outside
- **GIVEN** a session held to `workspace-write`
- **WHEN** its program writes a file outside the workspace that nothing of the call names
- **THEN** the write fails

#### Scenario: Its own sandbox not chosen
- **GIVEN** a session whose `runs.native` is false
- **WHEN** the driver calls `process.start` with `native` true
- **THEN** it is refused `HarnessSandboxed` and nothing is started

### Requirement: REQ-HRNDRV-052 No widening onto what Humanize keeps

IF a session's call names a path that leads to Humanize's settings, secrets, records or sockets, or to another account, THEN the owner SHALL refuse the call and start nothing.

#### Scenario: Another account
- **GIVEN** a session on the account `work`
- **WHEN** `needs.read` names the directory of the account `home`
- **THEN** the call is refused `HarnessSandboxed`

#### Scenario: Through a link
- **WHEN** `needs.read` names a link that leads to the secrets of Humanize
- **THEN** the call is refused `HarnessSandboxed`

### Requirement: REQ-HRNDRV-059 Callbacks answered by the owner

WHERE a driver said `starts` `owner`, the owner SHALL answer a call that a program of a CLI makes for the session that CLI was started for, in its turn in flight, and for no other session.

#### Scenario: A tool over MCP
- **GIVEN** a CLI whose configuration names `runs.tools` as an MCP server
- **WHEN** the agent calls a tool of the role
- **THEN** the flow's tool is called once, its answer reaches the agent, and no `tool.invoke` is sent by the driver

## Invariants

### Invariant: INV-HRNDRV-001 Drivers nobody installed

- **Category:** `security`
- **Verification:** `contract`

Humanize SHALL read only the `hmz.toml` of a harness driver nobody installed, and SHALL run no code of a driver whose `hmz.toml` does not fit the schema.

### Invariant: INV-HRNDRV-007 Output whole and in order

- **Category:** `ordering`
- **Verification:** `pbt`

The owner SHALL send each byte a process writes to a stream once and in order in `process.output`, and `process.exited` once, after all of it was answered.
