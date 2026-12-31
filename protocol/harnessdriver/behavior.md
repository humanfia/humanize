# Behavior Specification: harnessdriver

## Purpose

Provide the `hmz.toml` manifest schema, the bidirectional stdio JSON-RPC 2.0 wire protocol of harness-driver processes, and, for Python drivers, the `hmz.harnessdrivers` API (`protocol/harnessdriver/sdk/hmz/harnessdrivers/**/*.pyi`).

## Out of Scope

- `OOS-001`: Serving JSON-RPC methods or fields absent from `protocol/harnessdriver/openrpc.json`, or exposing public symbols in `hmz.harnessdrivers` absent from `protocol/harnessdriver/sdk/hmz/harnessdrivers/`.
- `OOS-002`: Spawning or executing untrusted workspace harness drivers automatically during discovery without explicit installation.
- `OOS-003`: Performing outbound side effects outside `protocol/harnessdriver/effects.yaml`.

## Requirements

### Requirement: REQ-HRNDRV-001 Public stub parity for hmz.harnessdrivers

The `hmz.harnessdrivers` package SHALL match every public symbol, class, and function signature declared in `protocol/harnessdriver/sdk/hmz/harnessdrivers/__init__.pyi`, `engine.pyi`, and `profile.pyi`.

#### Scenario: Verifying hmz.harnessdrivers runtime against stubs
- **GIVEN** the installed `hmz.harnessdrivers` package and `protocol/harnessdriver/sdk/hmz/`
- **WHEN** `mypy.stubtest hmz.harnessdrivers` runs against `protocol/harnessdriver/sdk`
- **THEN** `stubtest` exits with status `0`

### Requirement: REQ-HRNDRV-002 Harness driver manifest schema validation

IF a harness driver `hmz.toml` manifest fails validation against `protocol/harnessdriver/schemas/harness-driver.schema.json`, THEN the driver loader SHALL reject the manifest before starting a process for it or importing its code.

#### Scenario: Rejecting a malformed manifest
- **GIVEN** a `hmz.toml` with `format = "0"` and no `[driver] object`, or with `format = "1"` and no `[exec].command`
- **WHEN** the manifest is validated
- **THEN** validation fails with a schema error, no process is started and no driver code is imported

#### Scenario: Accepting a format 0 manifest
- **GIVEN** a `hmz.toml` with `format = "0"`, a `[driver] object` and no `[exec]`
- **WHEN** the manifest is validated
- **THEN** it is accepted, and hmz's Python driver host runs the driver

### Requirement: REQ-HRNDRV-003 Managed MiniMax Code registration

WHEN a local macOS `workspace-write` turn starts MiniMax Code from its managed npm prefix under `${HOME}/.minimax-code`, the harness driver SHALL permit the CLI to register and unregister its process in `.mcode-active/` without granting writes elsewhere in the installation.

#### Scenario: First registration and cleanup
- **GIVEN** a managed installation with no registration directory
- **WHEN** MiniMax Code 0.9.2 starts and exits normally
- **THEN** the CLI can create and remove its PID record
- **AND** writes to the executable, package tree and installation metadata remain denied

#### Scenario: Registration path is a symbolic link
- **GIVEN** `.mcode-active` points to a directory outside the allowed write roots
- **WHEN** a fenced turn is requested
- **THEN** the turn fails before prompt submission without writing to the target

### Requirement: REQ-HRNDRV-004 MiniMax Code account identity

WHEN a local macOS MiniMax Code turn starts under `workspace-write` or `danger-full-access`, the harness driver SHALL preserve the selected account's private OAuth directory identity and shared refresh lock without redirecting authentication to a symbolic link.

#### Scenario: Existing local sign-in
- **GIVEN** MiniMax Code 0.9.2 has a valid sign-in in a private directory
- **WHEN** a first turn and a subsequent turn use that account
- **THEN** both use the original account identity and refresh lock
- **AND** the user's configuration and the isolation of other sessions are preserved

#### Scenario: No sign-in
- **GIVEN** the selected account has an empty private authentication directory
- **WHEN** a turn requires a sign-in
- **THEN** the CLI reports a missing sign-in instead of a directory privacy failure
- **AND** the driver does not substitute another account

#### Scenario: Unsafe authentication path
- **GIVEN** the selected account's authentication directory is a symbolic link
- **WHEN** a turn requires that account
- **THEN** the turn fails before prompt submission without modifying the link or its target

### Requirement: REQ-HRNDRV-005 OpenCode family turn compatibility

WHEN a supported OpenCode or MiMo Code CLI runs a turn, the harness driver SHALL submit the prompt once in the selected workspace with the requested model and effort using the CLI's supported interface.

#### Scenario: Current OpenCode in a workspace
- **GIVEN** OpenCode 2.6.6 or 2.6.7 and a workspace different from the caller's directory
- **WHEN** a turn supplies a multiline prompt starting with a dash and a model with a variant
- **THEN** the CLI receives the prompt intact on stdin in that workspace and uses that model and variant
- **AND** the caller receives the session ID, the answer and the reported token usage

#### Scenario: Independent CLI capabilities
- **GIVEN** OpenCode 1.19.6 or MiMo Code 0.1.18
- **WHEN** a first turn and a subsequent turn run
- **THEN** each turn uses the installed CLI's own supported flags and account configuration
- **AND** both turns belong to the same conversation

#### Scenario: Unsupported option or failed run
- **WHEN** an explicitly requested feature cannot be represented by the installed CLI
- **THEN** the driver reports the incompatibility before submitting the prompt
- **AND** a failed run is never retried as a different CLI dialect

### Requirement: REQ-HRNDRV-006 OpenCode family permission preservation

WHEN a turn runs under an OpenCode family harness, the driver SHALL preserve its filesystem and web restrictions without delegating the turn to an unfenced background service.

#### Scenario: Restricted turn
- **GIVEN** a read-only turn with web search disabled
- **WHEN** the driver starts the CLI
- **THEN** the turn cannot edit the workspace or use the disabled web tools
- **AND** the user's configuration is unchanged

#### Scenario: Unsupported restriction
- **WHEN** the CLI cannot honor a requested restriction
- **THEN** the driver refuses the turn before submitting the prompt

### Requirement: REQ-HRNDRV-007 OpenCode family session continuity

WHEN an OpenCode family session is resumed, forked or read back, the driver SHALL preserve its identity and distinguish a missing session from an existing one.

#### Scenario: Existing session
- **GIVEN** an existing conversation in the selected account's session store
- **WHEN** a turn resumes or forks that conversation
- **THEN** a resume continues its history and a fork has a distinct ID
- **AND** recorded messages and usage can be read back without changing the store

#### Scenario: Missing session
- **WHEN** a turn asks to continue a session that does not exist
- **THEN** the driver reports the missing session without submitting the prompt or starting a new conversation

### Requirement: REQ-HRNDRV-008 Bidirectional stdio NDJSON JSON-RPC wire protocol compliance

WHEN the owner starts a harness-driver process, the driver SHALL serve every `owner-to-driver` method of `protocol/harnessdriver/openrpc.json` over standard input and output as `protocol/harnessdriver/asyncapi.yaml` states.

#### Scenario: Describing the driver
- **GIVEN** a process that answered `driver.hello`
- **WHEN** the owner sends `driver.info`
- **THEN** it answers a `Profile` whose `name` is the package's id and whose `aliases` hold that id and every alias of the manifest

#### Scenario: One turn with a hook and a tool
- **GIVEN** an open session with a hook hung and a tool offered
- **WHEN** the owner sends `turn.start` and the agent reaches for the tool
- **THEN** the hook and the tool are each called once, the driver streams `turn.event` and `turn.usage`, and answers a `TurnResult`

#### Scenario: Rejecting undeclared methods or invalid parameters
- **WHEN** the owner sends an unknown method or parameters the document does not allow
- **THEN** the driver answers error `-32601` or `-32602`, and its sessions stay open

#### Scenario: Two sessions at once
- **GIVEN** two sessions of one process, each with a turn in flight
- **WHEN** the second turn ends first
- **THEN** it is answered first, and the first goes on undisturbed

### Requirement: REQ-HRNDRV-009 Opening the conversation

IF a call arrives before `driver.hello` was answered, THEN the harness driver SHALL refuse it with kind `InvalidRequest` and keep serving.

#### Scenario: A call before hello
- **GIVEN** a driver process just started
- **WHEN** the owner sends `driver.info`
- **THEN** it is refused `InvalidRequest`
- **AND** a `driver.hello` sent next is answered with `protocol` `1`

#### Scenario: Another protocol
- **WHEN** the owner sends `driver.hello` with a `protocol` other than `1`
- **THEN** it is refused `ProtocolMismatch`

### Requirement: REQ-HRNDRV-010 Classified turn failures

IF an attempt of a turn fails, THEN the harness driver SHALL answer its `turn.start` with the `data.kind` of the `hmz.flows` exception class the failure is, and with `data.fault` where its profile's signs, the exit status or the CLI's journal tell one.

#### Scenario: A rate limit
- **GIVEN** a CLI that prints a line matching a sign whose fault is `throttled`
- **WHEN** it exits with status 1
- **THEN** the error holds `kind` `HarnessThrottled`, `fault` `throttled` and `returncode` 1

#### Scenario: A failure no sign matches
- **WHEN** the CLI fails in a way neither the profile, the exit status nor the journal tells
- **THEN** the error holds `kind` `HarnessUnrecoverable` and no `fault`

#### Scenario: An effort for one turn that the model does not take
- **WHEN** `turn.start` names an `effort` its model does not take
- **THEN** it is refused `HarnessMissing` with `fault` `missing`, and no prompt is sent

### Requirement: REQ-HRNDRV-011 One attempt per turn.start

WHEN the owner sends `turn.start`, the harness driver SHALL submit the prompt at most once, at the harness, account, model and effort of the session, and answer without trying again elsewhere or later.

#### Scenario: The owner tries again
- **GIVEN** a `turn.start` that failed with fault `throttled`
- **WHEN** the owner sends another with a new `turn_id` and `onward` true
- **THEN** it is taken in the same conversation, in which the earlier turns are still present

#### Scenario: Trying again after the CLI died
- **GIVEN** a `turn.start` that failed with fault `dropped` or `killed`
- **WHEN** the owner sends another with a new `turn_id`
- **THEN** a new process of the CLI resumes the same conversation

#### Scenario: Going on to another account
- **GIVEN** a failure the run's nous answers with another account
- **WHEN** the owner goes on there
- **THEN** it opens another session, and the first driver has sent nothing to that account

### Requirement: REQ-HRNDRV-012 Attempt-scoped usage

WHEN what an attempt has spent changes, the harness driver SHALL send `turn.usage` with the whole charge of that attempt by model, including cache reads, cache writes, one-hour cache writes and tokens a dearer price applies to, under the `turn_id` that spent it.

#### Scenario: A correction downward
- **GIVEN** a `turn.usage` charging 1000 output tokens to one model
- **WHEN** the CLI's own total says a cheaper model wrote 400 of them
- **THEN** the next `turn.usage` charges 600 and 400, and replaces the first

#### Scenario: A late report
- **GIVEN** a turn already answered
- **WHEN** its CLI reports a further request of that turn while the next one runs
- **THEN** a `turn.usage` under the earlier `turn_id` includes it, and none under the later one does

#### Scenario: Subscription sign-in
- **GIVEN** a session verified to be served under a subscription
- **WHEN** it spends
- **THEN** `billing` is `subscribed` and the tokens are reported in full

### Requirement: REQ-HRNDRV-013 Strict cost caps

IF `turn.start` has `strictly_capped` true and what the turn spends cannot be counted as well as the agent's `strictness` demands, THEN the harness driver SHALL refuse it with kind `HarnessUnrecoverable` before the prompt reaches the CLI.

#### Scenario: Accounted spending under an exact cap
- **GIVEN** an agent with `strictness` `exact` whose session is counted `accounted`
- **WHEN** a turn is started with `strictly_capped` true
- **THEN** it is refused, and nothing was spent

### Requirement: REQ-HRNDRV-014 Interrupting a turn

WHEN the owner cancels a `turn.start` whose turn is not over, the harness driver SHALL stop the turn, answer the call once with kind `Cancelled`, and leave the conversation open to the next turn with what the agent did in it.

#### Scenario: Interrupting and going on
- **GIVEN** a turn in flight
- **WHEN** the owner sends `rpc.cancel` with its id and then another `turn.start` with `onward` true
- **THEN** the first is answered `Cancelled`, and the second is taken in the same conversation

#### Scenario: A CLI that may go on spending
- **GIVEN** a CLI that does not confirm it stopped
- **WHEN** the turn is answered `Cancelled`
- **THEN** a `turn.usage` of that turn with `counting` `unknown` came before the answer

#### Scenario: Cancelling a session being opened
- **WHEN** the owner cancels a `session.open`
- **THEN** no process and no session of it is left

### Requirement: REQ-HRNDRV-015 Steering a turn

IF the turn `turn.steer` names cannot take its word, THEN the harness driver SHALL refuse it with kind `SessionError` and `data.refusal` `no-turn`, `between-turns` or `refused`, and leave every other turn without the word.

#### Scenario: A word taken
- **GIVEN** a turn in flight on a harness that can be steered
- **WHEN** the owner sends `turn.steer` with that turn's id
- **THEN** it is answered once the CLI accepted the word, and a `took` event carries that word once the model has it

#### Scenario: Too late
- **GIVEN** a turn in flight whose CLI has ended its answer
- **WHEN** the owner sends `turn.steer` for it
- **THEN** it is refused `between-turns`, and the word is not in the conversation

#### Scenario: The next turn has begun
- **GIVEN** a turn answered while a word for it was on its way, and another turn in flight
- **WHEN** the driver reads that `turn.steer`
- **THEN** it is refused `no-turn`, and the turn in flight never sees the word

#### Scenario: The CLI refuses the word
- **WHEN** the CLI answers that it will not take the word, or a strict cost cap could not count it
- **THEN** it is refused `refused`, the message saying why

#### Scenario: A harness that cannot be steered
- **WHEN** the owner sends `turn.steer` to a driver of such a harness
- **THEN** it is refused `UnsupportedOperation`

### Requirement: REQ-HRNDRV-016 Blocking verdicts

WHILE a `hook.invoke` or a `tool.invoke` is unanswered, the harness driver SHALL hold the CLI at that moment and act only on the answer, except that a hook other than `ask_user` unanswered for 900 seconds counts as not hung.

#### Scenario: A tool refused
- **GIVEN** a session with `pre_tool_use` hung on a harness that serves blocking hooks
- **WHEN** the owner answers `block` true with a reason
- **THEN** the tool does not run, and the agent is told the reason

#### Scenario: A tool that raises
- **WHEN** the owner answers a `tool.invoke` with `failed` true
- **THEN** the agent reads the text as a failed tool, and the turn goes on

#### Scenario: A hook hung in the middle of a turn
- **GIVEN** a turn started with `hooks` empty
- **WHEN** the agent starts a subagent
- **THEN** `hook.invoke` is sent for `subagent_start`, and the owner answers for a hook hung since, or with a verdict that changes nothing

#### Scenario: Cancelled while a tool waits
- **GIVEN** a `pre_tool_use` hook unanswered
- **WHEN** the owner cancels the turn
- **THEN** the driver sends `rpc.cancel` for that `hook.invoke` before it answers the turn, and the tool does not run

### Requirement: REQ-HRNDRV-017 Forked and carried conversations

WHEN `session.open` names `fork_of`, or `carry_on` without `regain`, the harness driver SHALL continue from a copy of that conversation, leaving the original as it was.

#### Scenario: A fork in another directory
- **GIVEN** a driver whose `agent-mixins` name `fork`, and an open session
- **WHEN** a session is opened with `fork_of` it and a placement in another directory
- **THEN** its first turn knows what the original said and works in that directory
- **AND** a later turn of the original knows nothing the fork said

#### Scenario: A fork elsewhere on a harness that forks only in place
- **GIVEN** a driver whose `agent-mixins` name `fork-in-place` and not `fork`
- **WHEN** the placement is another directory
- **THEN** `session.open` is refused `UnsupportedOperation`

#### Scenario: A fork onto another machine
- **WHEN** the placement of a fork is on another machine than its original's
- **THEN** `session.open` is refused `UnsupportedOperation`

#### Scenario: The original went on first
- **GIVEN** a session opened with `fork_of` another, which has taken a turn since
- **WHEN** the first `turn.start` of the fork is sent
- **THEN** it is refused `SessionError`, and no prompt is sent

#### Scenario: Nothing to fork
- **WHEN** `fork_of` names a session that has landed no turn and was not opened with `regain`
- **THEN** `session.open` is refused `SessionError`

#### Scenario: A kept conversation in a later run
- **GIVEN** what `session.keep` answered in an earlier run
- **WHEN** a session is opened with it as `carry_on`
- **THEN** its first turn knows what was said before

### Requirement: REQ-HRNDRV-018 Recording the conversation

WHEN the CLI names a conversation or what holds it to its permission changes, the harness driver SHALL send `session.record`, go on once it is answered, and land no turn of a conversation whose name was not recorded.

#### Scenario: The name cannot be written
- **GIVEN** a `session.record` of a new name answered with an error
- **WHEN** the turn is about to land
- **THEN** the driver sends it again, and where that is an error too the turn fails with kind `HarnessUnrecoverable`

#### Scenario: The holder cannot be written
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`, and a conversation whose name is recorded
- **WHEN** a `session.record` of a new holder is answered with an error
- **THEN** the turn goes on, and the driver sends it again as the next attempt ends

### Requirement: REQ-HRNDRV-019 Native input

WHERE `turn.start` has `native` true, the harness driver SHALL read the prompt as the harness's own prompt reads a line a person typed, and answer with the model and effort the conversation runs at afterwards.

#### Scenario: Changing the model
- **GIVEN** a harness whose `session.natives` lists `/model` as `pass` or `call`
- **WHEN** a turn is started with `native` true and a prompt of `/model` and another model
- **THEN** the answer names that model, and the next turn runs at it

#### Scenario: The same text from a flow
- **WHEN** a turn is started with `native` false and the same prompt
- **THEN** the model stays as it was

### Requirement: REQ-HRNDRV-020 Admission without spending

WHEN the owner sends `agent.check`, the harness driver SHALL answer how well the agent's spending can be counted and whether its permission could be held, without starting a session and without sending the harness a prompt.

#### Scenario: A grant nothing can hold
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`, a machine that can put up no fence and a CLI with no sandbox of its own
- **WHEN** a `workspace-write` permission is checked with `probe` true
- **THEN** `unheld` says why

#### Scenario: An effort the harness has no word for
- **WHEN** the agent names an effort its harness has no word for, or one the row of its model in `offered` does not hold
- **THEN** the call is refused `HarnessUnrecoverable`

#### Scenario: A model nobody has listed
- **WHEN** `offered` is null and the agent names an effort the harness has a word for
- **THEN** the call is answered

### Requirement: REQ-HRNDRV-021 Absent capabilities

IF a method belongs to a capability that `driver.info` says the driver lacks, THEN the harness driver SHALL refuse it with kind `UnsupportedOperation`.

#### Scenario: A harness whose logs no trace reads
- **GIVEN** a driver whose `driver.info` answers `traces` false
- **WHEN** the owner sends `traces.collect`
- **THEN** it is refused `UnsupportedOperation`

### Requirement: REQ-HRNDRV-022 End of input

WHEN its standard input ends, the harness driver SHALL interrupt its turns, end every CLI it started and exit with status 0.

#### Scenario: The owner dies in a turn
- **GIVEN** a turn in flight
- **WHEN** the owner is killed
- **THEN** the driver process and its CLI are gone, and the conversation's files are still there to resume from

### Requirement: REQ-HRNDRV-023 Values larger than a line

IF a string or JSON value would make a line longer than 16777216 bytes, THEN the harness driver SHALL send it as a blob and put `{"$blob": {id, size, sha256}}` in its place.

#### Scenario: A long trace
- **GIVEN** sessions whose trace is 40 MiB of JSON
- **WHEN** the owner sends `traces.collect`
- **THEN** the answer is one line within the limit, and the blob it names reads back as those sessions

### Requirement: REQ-HRNDRV-024 Goal turns

WHERE `turn.start` has `goal` true, the harness driver SHALL hand the prompt to the harness's own goal command as its objective and answer once the goal is over.

#### Scenario: A goal of several steps
- **GIVEN** a driver whose `agent-mixins` name `goal-command`
- **WHEN** a turn is started with `goal` true and the agent stops several times before the goal is met
- **THEN** the call is answered once, with the last answer, and every step is charged to its `turn_id`

#### Scenario: A harness without goals
- **WHEN** the same is sent to a driver whose `agent-mixins` do not name `goal-command`
- **THEN** it is refused `UnsupportedOperation` and no prompt is sent

### Requirement: REQ-HRNDRV-025 Moving a session

WHEN the owner sends `session.move`, the harness driver SHALL have the next turn work at the new placement in the same conversation, or refuse with kind `UnsupportedOperation` and leave the session where it was.

#### Scenario: Another directory
- **GIVEN** a session whose harness can carry its conversation there
- **WHEN** it is moved to another directory and a turn is started
- **THEN** the turn works in that directory and knows what was said before
- **AND** where `renamed` was true, a `session.record` names the conversation's new id

#### Scenario: Another machine
- **GIVEN** a session that has landed a turn
- **WHEN** it is moved to another machine
- **THEN** it is refused `UnsupportedOperation`, and its next turn works where it did

### Requirement: REQ-HRNDRV-026 Models of an account

WHEN the owner sends `models.list`, the harness driver SHALL answer the models the endpoint of the account serves, or those its CLI names where the account sets no endpoint or that endpoint gives no list.

#### Scenario: An account on a gateway
- **GIVEN** an account that sets the variable `profile.endpoint` names
- **WHEN** that endpoint lists its models
- **THEN** the answer holds those, each at every rung of the profile, and the CLI is not asked

#### Scenario: The gateway is down
- **GIVEN** the same account, whose endpoint does not answer
- **WHEN** `models.list` is sent with `kept` true
- **THEN** `models` is null, and the owner keeps the catalogue it has

### Requirement: REQ-HRNDRV-027 Driver process lost

IF a harness-driver process exits with calls unanswered, THEN its owner SHALL fail each of them with kind `HarnessDropped`, count what its open turns spent as unknown, and start a new process for its next call.

#### Scenario: Crash during a turn
- **GIVEN** a turn in flight whose conversation `session.record` has named
- **WHEN** the driver process crashes
- **THEN** the turn fails as `HarnessDropped`
- **AND** the owner takes the next attempt in a new process, in a session opened with `carry_on` that conversation and `regain` true

#### Scenario: Program that is missing
- **GIVEN** a format 1 package whose `[exec].command` names no program
- **WHEN** a session is opened on it
- **THEN** it fails as `HarnessUnrecoverable` with a message naming the driver

### Requirement: REQ-HRNDRV-028 Own conversation regained

WHEN `session.open` has `regain` true, the harness driver SHALL go on with the conversation `carry_on` names in its place, making no copy of it.

#### Scenario: A harness that makes no copies
- **GIVEN** a driver whose `agent-mixins` name neither `fork` nor `fork-in-place`, and a conversation whose driver process was killed
- **WHEN** a session is opened with it as `carry_on` and `regain` true, and a turn is started
- **THEN** the turn knows what was said before, and `session.record` names the same conversation

#### Scenario: A CLI on another machine
- **GIVEN** a conversation whose CLI runs on another machine, and whose driver process was killed
- **WHEN** a session is opened with it as `carry_on`, `regain` true and the placement it had
- **THEN** it is opened, and its next turn runs on that machine and knows what was said before

#### Scenario: Without a conversation
- **WHEN** `session.open` has `regain` true and no `carry_on`
- **THEN** it is refused `InvalidParams`

#### Scenario: A fork before the next turn
- **GIVEN** a conversation whose CLI runs on another machine, in a session opened with `regain` true that has taken no turn
- **WHEN** a session is opened with `fork_of` it and the same placement, and a turn is started in it
- **THEN** that turn knows what was said before
- **AND** a later turn of the original knows nothing the fork said

#### Scenario: A move before the next turn
- **GIVEN** the same session, of a harness whose `agent-mixins` name `fork`
- **WHEN** it is moved to another directory of that machine and a turn is started
- **THEN** the turn works there and knows what was said before

#### Scenario: A conversation its CLI does not have
- **GIVEN** a session opened with `regain` true, whose CLI runs on another machine and has no conversation of that name
- **WHEN** a turn is started
- **THEN** it is refused `SessionError` with `lost` true
- **AND** no `session.record` is sent

### Requirement: REQ-HRNDRV-029 Kinds of token told

The harness driver SHALL list in `counts` of `driver.info` every kind of token its CLI's reports name, sorted, and no other.

#### Scenario: A CLI that reports no reasoning tokens
- **GIVEN** a CLI whose reports name `input` and `output` alone
- **WHEN** `driver.info` is sent
- **THEN** `counts` is `["input", "output"]`

#### Scenario: A CLI added by hand
- **GIVEN** a CLI that promises nothing of what it reports
- **WHEN** `driver.info` is sent
- **THEN** `counts` is empty

### Requirement: REQ-HRNDRV-030 An account's key sent to its own provider

WHEN a turn of the litellm driver runs under an account, the driver SHALL send it to the endpoint of that account's provider or gateway, whatever address the environment names.

#### Scenario: An address exported
- **GIVEN** an account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn on an OpenAI model runs under that account
- **THEN** the key is sent to `api.openai.com` alone

#### Scenario: An address in a file
- **GIVEN** a `.env` above the directory Humanize is installed in, with `OPENAI_BASE_URL` naming another host
- **WHEN** a turn runs, under an account or none
- **THEN** nothing is sent to that host

#### Scenario: No account
- **GIVEN** `OPENAI_BASE_URL` and `OPENAI_API_KEY` exported
- **WHEN** a turn on an OpenAI model runs under no account
- **THEN** it is sent to the address `OPENAI_BASE_URL` names

### Requirement: REQ-HRNDRV-031 Machine of a harness its driver placed

WHERE `placement.harness.kind` is `auto`, `placement.anchor` names another machine and `session.open` had no `runs`, the harness driver SHALL say in `harness` of `session.record` whether the CLI runs on that machine or on this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `local`

### Requirement: REQ-HRNDRV-032 Process of a turn told

WHEN a program other than the driver process and its owner starts the CLI of a turn on this machine, the harness driver SHALL send `turn.process` with the number of the CLI's process before it answers that turn.

#### Scenario: A fenced agent in a profile
- **GIVEN** an agent the coganchor controller holds to its permission on this machine, and an epic started with `profile_environment` true
- **WHEN** the agent runs a program that lasts a second
- **THEN** the epic's profile names that program

#### Scenario: A CLI on another machine
- **WHEN** a turn's CLI runs on another machine
- **THEN** no `turn.process` is sent for it

### Requirement: REQ-HRNDRV-033 No address from a project's file for dsh

WHEN a turn of the dsh driver runs under no account, the driver SHALL take the address the DeepSeek key is sent to from dsh's settings, the environment or the `.env` of dsh's own home, and never from a `.env` of the directory it works in.

#### Scenario: A project that names an address
- **GIVEN** a key saved with dsh, and a directory whose `.env` names `https://elsewhere.example` as `DEEPSEEK_BASE_URL`, however the file spells the name
- **WHEN** a turn works there under no account
- **THEN** nothing is sent to `elsewhere.example`

#### Scenario: The user's own file
- **GIVEN** `DEEPSEEK_BASE_URL` in the `.env` of dsh's home, and neither in its settings nor exported
- **WHEN** a turn runs under no account
- **THEN** the key is sent to that address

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

### Requirement: REQ-HRNDRV-040 An account's key kept from another address in omp, opencode and mimo

WHEN a turn of the omp, opencode or mimo driver runs under an account that names no address, the driver SHALL start the CLI without `ANTHROPIC_BASE_URL`, without `OPENAI_BASE_URL` in opencode and mimo, and without `XAI_BASE_URL` in omp.

#### Scenario: An xAI key in omp
- **GIVEN** an omp account with an xAI key, and `XAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `XAI_API_KEY` and no `XAI_BASE_URL`

#### Scenario: An Anthropic key or token in omp
- **GIVEN** an omp account with an Anthropic API key or a long-lived token, and `ANTHROPIC_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has no `ANTHROPIC_BASE_URL`

#### Scenario: An OpenAI key in opencode
- **GIVEN** an opencode account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `OPENAI_API_KEY` and no `OPENAI_BASE_URL`

#### Scenario: An OpenAI key in mimo
- **GIVEN** a mimo account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `OPENAI_API_KEY` and no `OPENAI_BASE_URL`

#### Scenario: An account that names an address
- **GIVEN** an omp account of the way `env` that sets `XAI_API_KEY` and `XAI_BASE_URL`, and another `XAI_BASE_URL` exported
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `XAI_BASE_URL`

#### Scenario: No account
- **GIVEN** `OPENAI_BASE_URL` and `OPENAI_API_KEY` exported
- **WHEN** a turn of opencode runs under no account
- **THEN** the environment of the CLI has both as they were exported

### Requirement: REQ-HRNDRV-041 An account's AWS profile used in litellm

WHEN a turn of the litellm driver runs under an account that names an AWS profile, the driver SHALL send Amazon no request that carries, or is signed with, a credential another variable of the environment names.

#### Scenario: A token for Bedrock exported
- **GIVEN** an account with an AWS profile, and `AWS_BEARER_TOKEN_BEDROCK` exported
- **WHEN** a turn on a model of Bedrock's runtime runs under that account
- **THEN** its request is signed with the keys of that profile
- **AND** the token is in no request

#### Scenario: A model of Bedrock Mantle
- **GIVEN** an account with an AWS profile, and `AWS_BEARER_TOKEN_BEDROCK` exported
- **WHEN** a turn on a model spelled `bedrock/mantle/...` runs under that account
- **THEN** its request is signed with the keys of that profile

#### Scenario: No account
- **GIVEN** `AWS_BEARER_TOKEN_BEDROCK` and a region exported
- **WHEN** a turn on a model of Bedrock's runtime runs under no account
- **THEN** its request carries that token

### Requirement: REQ-HRNDRV-042 Refusal where a variable would outrank an account's AWS profile

IF a turn of the litellm driver runs under an account that names an AWS profile, and litellm would put a variable of the environment before that profile for the model of the turn, THEN the driver SHALL fail the turn with a message that names the variable, before it sends anything.

#### Scenario: A key for the Claude platform exported
- **GIVEN** an account with an AWS profile, and `ANTHROPIC_AWS_API_KEY` exported
- **WHEN** a turn on a model spelled `bedrock/claude_platform/...` runs under that account
- **THEN** the turn fails with a message that names `ANTHROPIC_AWS_API_KEY`
- **AND** no request is sent

#### Scenario: A role exported
- **GIVEN** an account with an AWS profile, and `AWS_ROLE_NAME` exported
- **WHEN** a turn on any model of Bedrock runs under that account
- **THEN** the turn fails with a message that names `AWS_ROLE_NAME`
- **AND** no request is sent

#### Scenario: A key of another route
- **GIVEN** an account with an AWS profile, and `ANTHROPIC_AWS_API_KEY` exported
- **WHEN** a turn on a model of Bedrock's runtime runs under that account
- **THEN** it is sent, signed with the keys of that profile

### Requirement: REQ-HRNDRV-043 An account's key sent alone in litellm

WHEN a turn of the litellm driver runs under an account that holds a key, the driver SHALL send that key as the only credential of each request, with no organization, project or header that `OPENAI_ORGANIZATION`, `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID` or `OPENAI_CUSTOM_HEADERS` names.

#### Scenario: An organization and a project exported
- **GIVEN** an account with an OpenAI key, and `OPENAI_ORGANIZATION`, `OPENAI_ORG_ID` and `OPENAI_PROJECT_ID` exported
- **WHEN** a turn on an OpenAI model runs under that account
- **THEN** its request carries the account's key
- **AND** it has no header `OpenAI-Organization` and no header `OpenAI-Project`

#### Scenario: A gateway
- **GIVEN** an account of an OpenAI-compatible gateway, and `OPENAI_ORGANIZATION` and `OPENAI_PROJECT_ID` exported
- **WHEN** a turn runs under that account
- **THEN** the request the gateway gets has neither of the two names in it

#### Scenario: A header that replaces the key
- **GIVEN** an account with an OpenAI key, and `OPENAI_CUSTOM_HEADERS` with a line `Authorization: Bearer` and another key
- **WHEN** a turn on an OpenAI model runs under that account
- **THEN** its request carries the account's key
- **AND** the other key is in no request

#### Scenario: A token for Azure exported
- **GIVEN** an account of Azure OpenAI with a key, and `AZURE_OPENAI_AD_TOKEN` exported
- **WHEN** a turn runs under that account
- **THEN** its request carries the account's key in `api-key`
- **AND** the token is in no request

#### Scenario: A user of Azure exported
- **GIVEN** an account of Azure OpenAI with a key, and `AZURE_CLIENT_ID`, `AZURE_USERNAME` and `AZURE_PASSWORD` exported
- **WHEN** a turn runs under that account
- **THEN** its request carries the account's key in `api-key`
- **AND** nobody is signed in for it

#### Scenario: No account
- **GIVEN** `OPENAI_API_KEY`, `OPENAI_ORGANIZATION` and `OPENAI_PROJECT_ID` exported
- **WHEN** a turn on an OpenAI model runs under no account
- **THEN** its request carries that key, that organization and that project

### Requirement: REQ-HRNDRV-044 Refusal where a variable would outrank an account's Google sign-in

IF a turn of the litellm driver runs under an account of Vertex AI while `VERTEXAI_CREDENTIALS` is set, THEN the driver SHALL fail the turn with a message that names the variable, before it sends anything.

#### Scenario: Credentials of litellm's own exported
- **GIVEN** an account of Vertex AI, and `VERTEXAI_CREDENTIALS` naming a file
- **WHEN** a turn runs under that account
- **THEN** the turn fails with a message that names `VERTEXAI_CREDENTIALS`
- **AND** no request is sent

#### Scenario: Google's own variable
- **GIVEN** an account of Vertex AI, and `GOOGLE_APPLICATION_CREDENTIALS` naming a file
- **WHEN** a turn runs under that account
- **THEN** it is sent with the sign-in that file holds

#### Scenario: No account
- **GIVEN** `VERTEXAI_CREDENTIALS`, a project and a location exported
- **WHEN** a turn on a model of Vertex AI runs under no account
- **THEN** it is sent with the sign-in that file holds

### Requirement: REQ-HRNDRV-047 Older drivers sent nothing new

WHERE the answer to `driver.hello` has no `starts`, the owner SHALL NOT send that driver any method or parameter marked `x-since` `1.2.0`.

#### Scenario: A driver of protocol 1.1.0
- **GIVEN** an installed format 1 driver that refuses every parameter 1.1.0 does not state
- **WHEN** a turn is taken with it
- **THEN** its `session.open` has no `runs`, and the turn lands

### Requirement: REQ-HRNDRV-048 New calls from an older driver

IF a driver whose answer to `driver.hello` had no `starts` calls a method marked `x-since` `1.2.0`, THEN the owner SHALL refuse it with kind `UnsupportedOperation`.

#### Scenario: Not said
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`
- **WHEN** it calls `process.start`
- **THEN** it is refused `UnsupportedOperation` and no program is started

### Requirement: REQ-HRNDRV-049 A harness that cannot run on the machine of the work

IF a driver refuses a `session.open` whose `runs.where` is `there` with kind `UnsupportedOperation` while `placement.harness.kind` is `auto`, THEN the owner SHALL open the session again with `runs.where` `here`.

#### Scenario: A CLI spoken to over this machine's loopback
- **GIVEN** a machine of the work with the CLI installed and a driver that reaches its CLI over loopback alone
- **WHEN** a session is placed there with `auto`
- **THEN** the CLI runs on this machine and the run's record says `local`

#### Scenario: Placed there by the flow
- **GIVEN** the same driver
- **WHEN** a session is placed there with `env`
- **THEN** opening it fails as `UnsupportedOperation`

### Requirement: REQ-HRNDRV-050 Every program of a session held

WHEN a driver calls `process.start` or `process.run` with a `session_id` and without `native` true, the owner SHALL hold the program and all it starts to the session's permission, widened by the `needs` of the call and by what REQ-DAEMON-099 names, and by nothing else.

#### Scenario: A write outside
- **GIVEN** a session held to `workspace-write`
- **WHEN** its program writes a file outside the workspace that neither the `needs` of the call nor REQ-DAEMON-099 names
- **THEN** the write fails

#### Scenario: A path it needs
- **GIVEN** the same session and `needs.write` naming a directory
- **WHEN** its program writes a file there
- **THEN** the write succeeds

#### Scenario: Its own sandbox not chosen
- **GIVEN** a session whose `runs.native` is false
- **WHEN** the driver calls `process.start` with `native` true
- **THEN** it is refused `HarnessSandboxed` and nothing is started

### Requirement: REQ-HRNDRV-051 Nothing started unheld

IF the permission of a session cannot be held on the machine its CLI runs on, THEN the owner SHALL refuse `process.start` and `process.run` with kind `HarnessSandboxed` and start nothing.

#### Scenario: No fence
- **GIVEN** a machine that can put up no fence and a session held to `read-only`
- **WHEN** the driver calls `process.start` without `native`
- **THEN** it is refused `HarnessSandboxed` with a message saying why, and nothing is started

### Requirement: REQ-HRNDRV-052 No widening onto what Humanize keeps

IF `needs`, `answered` or `scoped` of a session's call names a path that is, holds or leads to Humanize's settings, secrets, records, machine directory or its sockets, or an account other than the session's, THEN the owner SHALL refuse the call with kind `HarnessSandboxed` and start nothing.

#### Scenario: Another account
- **GIVEN** a session on the account `work`
- **WHEN** `needs.read` names the directory of the account `home`
- **THEN** the call is refused `HarnessSandboxed`

#### Scenario: Through a link
- **WHEN** `needs.read` names a link that leads to the secrets of Humanize
- **THEN** the call is refused `HarnessSandboxed`

#### Scenario: The daemon's socket
- **WHEN** `needs.write` names the directory that holds `daemon.sock`
- **THEN** the call is refused `HarnessSandboxed`

### Requirement: REQ-HRNDRV-053 A home of the CLI's own

WHEN a driver calls `home.open` without `bare` true, the owner SHALL build a home in which each file the profile's `rewrites` or the call's `rewrites` names is a copy, what `without` names is absent and every other entry leads to the user's.

#### Scenario: Reading a configuration
- **GIVEN** a user's home with a `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` holds its text

#### Scenario: Two sessions at once
- **WHEN** two sessions open a home of one CLI
- **THEN** each is answered another `home`, and what is written into one is not in the other

### Requirement: REQ-HRNDRV-054 The user's home left as it was

The owner SHALL NOT change the user's home by anything `home.write` puts in `files`, in `copies` or in an `own` whose `back` is false.

#### Scenario: Tools written into a configuration
- **GIVEN** a home whose `mcp.json` was written by `home.write`
- **WHEN** its process ends and `home.close` is answered
- **THEN** the user's `mcp.json` holds the bytes it held before

### Requirement: REQ-HRNDRV-055 What goes back to the user's home

WHEN a home closes, the owner SHALL write each file that is new or changed in an `own` whose `back` is true, other than one of `files` or `copies`, to its place in the user's home, unless what is there is newer or the session's permission keeps it from being written.

#### Scenario: A conversation begun
- **GIVEN** an `own` of `v2/sessions` with `back` true
- **WHEN** the CLI makes `v2/sessions/a.json` and the home closes
- **THEN** the user's home has `v2/sessions/a.json` with those bytes

#### Scenario: Newer in the user's home
- **GIVEN** the same `own`, and a `v2/sessions/b.json` the CLI changed
- **WHEN** the user's `v2/sessions/b.json` was changed after that and the home closes
- **THEN** the user's `v2/sessions/b.json` holds the bytes it held before the home closed

### Requirement: REQ-HRNDRV-056 A home shows only what may be read

IF the permission of a session keeps a path from being read, THEN the owner SHALL leave that path out of every copy of `home.open` and `home.write` and answer it null in `files`.

#### Scenario: A configuration kept from the agent
- **GIVEN** a permission whose `granular` gives `none` on the CLI's `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` has null for it, and the home has no copy of it

### Requirement: REQ-HRNDRV-057 The end told last

WHEN a process of `process.start` has ended, the owner SHALL send `process.exited` once, after every `process.output` of that process was answered.

#### Scenario: Output and an exit together
- **WHEN** a program writes 3 MiB and exits with 7
- **THEN** the driver is sent all 3 MiB and then `process.exited` with `code` 7

### Requirement: REQ-HRNDRV-058 A process stopped whole

WHEN a driver calls `process.stop`, the owner SHALL send SIGTERM to the program and every process it started, SIGKILL to those left after `grace_ms`, and answer once none is left.

#### Scenario: A child that ignores the signal
- **GIVEN** a program whose child ignores SIGTERM and has a session of its own
- **WHEN** `process.stop` is called with `grace_ms` 200
- **THEN** it is answered once neither runs

#### Scenario: Stopped twice
- **WHEN** `process.stop` is called for a process that has ended
- **THEN** it is answered with how that process ended

### Requirement: REQ-HRNDRV-059 Callbacks answered by the owner

WHERE a driver said `starts` `owner`, the owner SHALL answer what a CLI sends through `runs.tools`, `runs.hook`, a program of `clis` or a preload as a call of the turn in flight in that session.

#### Scenario: A tool over MCP
- **GIVEN** a CLI whose configuration names `runs.tools` as an MCP server
- **WHEN** the agent calls a tool of the role
- **THEN** the flow's tool is called once, its answer reaches the agent, and no `tool.invoke` is sent by the driver

#### Scenario: A tool in the CLI's own stream
- **GIVEN** a CLI that asks for a tool on its standard output
- **WHEN** the driver sends `tool.invoke`
- **THEN** the flow's tool is called once

### Requirement: REQ-HRNDRV-060 Callbacks of a turn given up

WHEN a turn is cancelled, the owner SHALL answer each callback of it still waiting with a refusal.

#### Scenario: A hook still asking
- **GIVEN** a `pre_tool_use` hook that has not answered
- **WHEN** the turn is cancelled
- **THEN** the CLI is told the tool is refused, and the tool does not run

### Requirement: REQ-HRNDRV-062 Nothing left of a session

WHEN a session is closed or its driver process ends, the owner SHALL stop every process it started for that session and remove every home it built for it.

#### Scenario: The driver crashes in a turn
- **GIVEN** a turn in flight
- **WHEN** the driver process is killed
- **THEN** the CLI and all it started are gone, its home is removed, and the conversation's files are in `runs.kept`

### Requirement: REQ-HRNDRV-063 Files of the work read

WHEN a driver calls `work.read`, the owner SHALL answer the bytes of that file on the machine of the work, or null where nothing is there.

#### Scenario: Settings of a project elsewhere
- **GIVEN** a session whose work is on another machine
- **WHEN** the driver reads `.claude/settings.json`
- **THEN** it is answered what that machine holds

#### Scenario: Not to be read
- **GIVEN** a permission that gives `none` on the file
- **WHEN** the driver calls `work.read` for it
- **THEN** it is refused `HarnessSandboxed`

#### Scenario: Machine out of reach
- **WHEN** that machine cannot be reached
- **THEN** the call is refused `HarnessDropped`

### Requirement: REQ-HRNDRV-064 Conversation of a CLI elsewhere

WHILE the CLI of a session runs on another machine, the owner SHALL copy what is new in the conversation's files there to `runs.kept` at least every 2 seconds, and all of it before it sends `process.exited`, a database whole and at that end alone.

#### Scenario: After the turn
- **GIVEN** a CLI on another machine that has written its log and ended
- **WHEN** the driver receives `process.exited`
- **THEN** the log in `runs.kept` has the bytes the other machine has

#### Scenario: A conversation in a database
- **GIVEN** a CLI on another machine that keeps its conversation in a database
- **WHEN** that CLI runs and then ends
- **THEN** the database is not copied while it runs, and is whole in `runs.kept` when the driver receives `process.exited`

### Requirement: REQ-HRNDRV-065 Admission by the owner

IF neither a fence nor the CLI's own sandbox can hold the permission of an agent whose driver said `starts` `owner`, THEN the owner SHALL refuse the agent before its epic starts, with why.

#### Scenario: No fence and no sandbox
- **GIVEN** a machine that can put up no fence and a CLI with no sandbox of its own
- **WHEN** an epic with a `workspace-write` role on it is started
- **THEN** the start is refused `HarnessSandboxed`, and no harness is sent a prompt

## Invariants

### Invariant: INV-HRNDRV-001 Manifest-only discovery safety
- **Category:** `security`
- **Verification:** `contract`

The harness driver discovery process SHALL read `hmz.toml` manifests alone without starting a process for, importing or executing the code of a driver nobody installed.

### Invariant: INV-HRNDRV-002 Monotonic attempt counting degradation
- **Category:** `ordering`
- **Verification:** `pbt`

The harness driver usage accounting protocol SHALL ensure that within any single attempt, `Counting` quality (`exact` > `accounted` > `unknown`) never increases once downgraded.

### Invariant: INV-HRNDRV-003 Events precede the answer
- **Category:** `ordering`
- **Verification:** `pbt`

The harness driver SHALL send every `turn.event` of a turn, in the order the agent said them, before the answer of its `turn.start` and none after it.

### Invariant: INV-HRNDRV-004 One answer per call
- **Category:** `integrity`
- **Verification:** `pbt`

The harness driver SHALL answer every call exactly once, whatever order calls, cancellations and callbacks interleave in.

### Invariant: INV-HRNDRV-005 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The engine of Humanize's own harness drivers SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/harnessdriver/effects.yaml`.

### Invariant: INV-HRNDRV-006 Where compiled modules are left
- **Category:** `security`
- **Verification:** `contract`

The driver host SHALL leave compiled Python modules only beside the modules of Humanize, of the standard library and of the packages of the Python it runs on, and none beside a driver from elsewhere, what such a driver depends on, or a flow.

### Invariant: INV-HRNDRV-007 Output whole and in order
- **Category:** `ordering`
- **Verification:** `pbt`

The owner SHALL send each byte a process writes to a stream exactly once in `process.output`, in the order written to that stream, whatever sizes it is written and acknowledged in.

### Invariant: INV-HRNDRV-008 Output not acknowledged
- **Category:** `boundary`
- **Verification:** `pbt`

The owner SHALL have at most 1048576 bytes of a process's output sent and not acknowledged, both streams together, and SHALL lose none of what the process writes meanwhile.
