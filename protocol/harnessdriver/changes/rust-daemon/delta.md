# What the harness driver protocol still lacks for the Rust daemon

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself, H8 being for the user to choose. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for the user. `info.version` stays 1.1.0, which no release has yet. A driver that does not send the new members and the new notification goes on as today; the daemon and `hmz-drivers` are released together.

## Proposals

### H7 litellm reads no second table from GitHub

- **What:** The litellm driver sets one more variable of its own process, which has litellm use the table of Anthropic's beta headers it was installed with, as it does already for the table of prices.
- **Where:** `hmz-drivers/src/hmz/harnessdrivers/builtin/litellm/litellm_agent.py:589-597` sets `LITELLM_LOCAL_MODEL_COST_MAP` alone. The line is still to be written.
- **Python daemon:** It fetched the table too, undeclared.
- **If refused:** The first turn of a process that asks an Anthropic model for a shape looks up raw.githubusercontent.com, an address no manifest lists, and waits up to 5 seconds where there is no route to it.
- **Advice:** Take it.

### H8 Where a litellm account's key is sent

- **What:** A turn under an account goes to that account's own provider, whatever address a variable of the environment names, and litellm reads no `.env` file it finds above the directory it is installed in.
- **Where:** `litellm_agent.py:467-484` passes the key and no address, so litellm takes one from `OPENAI_BASE_URL` and the like (its `main.py:1709`); `litellm/__init__.py:29` loads the nearest `.env` above it unless `LITELLM_MODE` is other than `DEV`. The code is still to be written.
- **Python daemon:** The same as the code today.
- **To choose:** Two things. Whether that `.env` is read: with Humanize installed below the home, an `OPENAI_BASE_URL` in `~/.env` leads the key of an OpenAI account to the address in that file, and nobody is told. And whether a variable the user did export may lead an account's key elsewhere, which may be meant.
- **If taken:** A key that is written in that `.env` and nowhere else no longer works for litellm: it has to be exported, or saved as an account. The file is the nearest above the directory litellm is installed in: that of the home as a rule, or a project's where Humanize is installed inside the project.
- **If refused:** A key saved for one provider can be sent to another address by a file or a variable the user has forgotten.
- **Advice:** Neither. An account says itself where it goes, and there are accounts for a gateway. Without an account nothing changes for what is exported: litellm goes by the environment, as it says it does.

### H9a `.env` files that are read

- **What:** The qwen driver reads each `.env` from the directory of the work up to `/`, and the one of the home, to notice that one has changed: it keeps a digest in memory, and shows and writes none of it. The dsh driver takes the DeepSeek key from the `.env` of the workspace, where it is neither exported nor saved with dsh, and then from the one of dsh's own home.
- **Where:** `builtin/qwen/qwen_agent.py:868-935` with `hmz-coganchor/src/hmz/coganchor/agents/_inputs.py:20-46`; `builtin/dsh/agent.py:1415-1424`.
- **Python daemon:** The same code, undeclared.
- **If refused:** After a change of a `.env` a Qwen Code held open goes on with the old one, unless the code is changed to go by a file's size and times; a DeepSeek key kept in a project's `.env` no longer works.
- **Advice:** Take it. Such files hold secrets, and those above the workspace may belong to other projects, but both CLIs read theirs themselves.

### H9b No address from a project's `.env` for dsh

- **What:** The dsh driver no longer takes `DEEPSEEK_BASE_URL`, the address the key is sent to, from the `.env` of the workspace. A repository that was cloned brings that file along. The address still comes from dsh's settings, from the environment, or from the `.env` of dsh's own home.
- **Where:** `builtin/dsh/agent.py:1434-1437`, for a turn under no account, gives the runtime that address together with a key that may have been exported or saved. The code is still to be written.
- **What holds it today:** dsh itself. Its runtime 0.2.3a3, the one Humanize installs, does not start in a directory whose `.env` names that variable, and says that such a file comes with a repository (`readEnvLayer` in its `dsh-app-boot`). So the key does not go out today, and the turn fails. That is read from its source, not tried. It does not hold where the work is on another machine: the driver reads the `.env` at the same path of this machine, which that runtime never sees. Nor would it hold after a release of dsh that drops the check, as the driver hands the address over as if the user had exported it.
- **Python daemon:** The same code, with the same runtime.
- **If refused:** Whether a project's file can have the user's key sent to its own host is left to dsh alone.
- **Advice:** Take it. Nothing is lost: dsh refuses a project's `.env` with that address in it, even beside a key.

### H10 Where a harness ran that its driver placed

- **What:** `session.record` may say whether the CLI runs on the machine of the work or here, where the flow left that choice to the driver.
- **Where:** `openrpc.json`, `Placement.harness.kind` `auto`; `hmz-daemon/src/harness/seat.rs` writes `harness` of an epic's `opened` (`epic-record.schema.json`) and knows it only for a session held by supervision. The member is still to be sent and read.
- **Python daemon:** It recorded it, as the driver was part of it.
- **If refused:** For a session whose work is on another machine, the record and what a client shows of it do not say on which machine the CLI ran, though that decides whose sign-in and whose files it used.
- **Advice:** Take it.

### H11 Lines the manifest lacks, and two it has for nothing

- **What:** Files, variables and programs that the built-in drivers have long used, written down in `effects.yaml`; and two lines taken out that nothing stands behind.
- **Where:** kimi's own server on loopback: `builtin/kimi/kimi_agent.py:293,748`. qwen: `builtin/qwen/qwen_agent.py:887-926`. opencode and mimo: `builtin/opencode/opencode_agent.py:1228-1246`. mcode's virtual home: `builtin/mcode/mcode_profile.py:54`. dsh: `builtin/dsh/agent.py:808,857-863`, `builtin/dsh/skilling.py:210-250`, `hmz-coganchor/src/hmz/coganchor/launch.py:196`. A litellm account of Amazon Bedrock: `hmz-coganchor/src/hmz/coganchor/backends.py:386-392`. The fence: `hmz-coganchor/src/hmz/coganchor/fence/__init__.py:505-524`, `agents/base.py:1463`. codex: `builtin/codex/runtime.py:44-71`, `agent.py:575`.
- **Python daemon:** The same code, undeclared.
- **To know:** Two of these lines carry secrets. litellm under no account sends an exported key to whatever address an exported variable names, over `http` too. An account of Amazon Bedrock that names a profile has boto3 read `~/.aws/credentials`.
- **Not covered:** A profile that signs in by SSO (`~/.aws/sso/cache`, and hosts of Amazon's own) or that runs a program for its key (`credential_process`). boto3 can do both, and no manifest has ever said so. No line is added for them.
- **If refused:** The manifest says less than is done, and whoever fences by it breaks these harnesses. Doing without them takes away what each is for.
- **Advice:** Take it. Nothing changes in what is done.

### H12 The programs of a fenced agent in a profile

- **What:** The driver tells the daemon which process of this machine coganchor started for a turn, so that `--profile-environment` sees the programs that turn starts.
- **Where:** coganchor's controller starts a fenced CLI, so it is no child of the driver. The driver knows it: `turns.start` of `protocol/coganchor/openrpc.json` answers `pid`, and `hmz-coganchor/src/hmz/coganchor/controller.py:1172` keeps it. `hmz-daemon/src/trace/own.rs:34-43` has the place for it and leaves it empty. Both halves are still to be written. An agent whose CLI runs on another machine is not covered: this daemon does not see the processes there.
- **Python daemon:** It sampled them: the agents ran in its own process, which asked the controller for the `pid` itself.
- **If refused:** A profile of an epic shows the programs of agents without a fence alone. An agent has a fence wherever its CLI cannot hold it to its permission by itself, which is nearly every agent. So `--profile-environment` shows next to nothing of an ordinary run, and nothing says why; and two tests of the old daemon, taken up again for this one, go on failing.
- **Advice:** Take it. It is sent only where there is such a process, and is used only where a profile was asked for.

### H13 A fork or a move right after a driver was lost

- **What:** A conversation taken up again after its driver process was lost counts as one that has landed a turn: it can be forked, and moved to another directory, before its next turn.
- **Where:** `hmz-daemon/src/harness/seat.rs` (`frees` and `copies`, on the branch `unit/19g-regain`) goes round it today by closing the session, copying the conversation and taking it up again. Where the CLI runs on another machine the driver refuses that copy (`hmz-drivers/src/hmz/drivers/harnessdriving/landing.py:245`). The code is still to be written.
- **Python daemon:** By its source, it had no driver process to lose, and a fork or a move after a lost CLI worked on another machine too.
- **If refused:** Only where the CLI runs on another machine, and only until its next turn lands: a fork is refused, a move to another directory is refused, and a conversation that was moved and lost its driver before its first turn at the new place is lost.
- **Advice:** Take it. It weighs little.

### H14 A conversation that is gone from another machine

- **What:** Where a CLI on another machine says that it has no such conversation, the driver marks the failure of that turn so, and the daemon knows that no later turn can land in it either.
- **Where:** On the branch `unit/20d-regain`, `harnessdriving/faults.py` (`withheld`) answers the same `SessionError` for a conversation that is not there and for one another process has open, and `hmz-daemon/src/harness/seat.rs` cannot tell them apart. Both halves are still to be written.
- **Python daemon:** By its source, no mark either.
- **If taken:** The daemon does then what it does today for a conversation gone from this machine (`hmz-daemon/src/chat/turns.rs:429-460`, `chat/losing.rs:14-16`): it says so in one line, and sends the message again in a new conversation, which knows nothing of what was said before. The record of the old one stays readable. Nothing brings the conversation itself back.
- **If refused:** A chat whose conversation is gone from its machine, its files deleted or the machine made anew, fails at every turn until the user begins another chat. Its record stays readable.
- **Advice:** Take it.

### H15 Words that do not say what is approved or done

- **What:** What `session.open` says of a carried conversation holds without `regain` alone, as `regain` goes on with the original; `carry_on` does not say that a harness that makes no copies refuses it, though they do; and the line of `SIGKILL` in `effects.yaml` says "the engine" of what is not the engine's.
- **Where:** `openrpc.json`, `session.open`; `effects.yaml`, `subprocess.ipc`; `hmz-drivers/src/hmz/drivers/harnessdriving/session.py:138`.
- **Python daemon:** Not to be compared.
- **If refused:** Nothing breaks; the documents contradict each other or the code.
- **Advice:** Take it.

## Inbound Contract Diff

H10, `openrpc.json`, `session.record`:

```diff
+ {
+  "name": "harness",
+  "required": false,
+  "schema": {"enum": ["env", "local"]},
+  "description": "Where the CLI runs, where `placement.harness.kind` is `auto` and the work is on another machine: env, on that machine; local, on this one. Absent where the placement says it, and until it is known."
+ }
```

H12, `openrpc.json`, `x-notifications`:

```diff
+ {
+  "name": "turn.process",
+  "summary": "Driver to owner: the process of this machine that a turn's CLI runs in, where another program started it.",
+  "description": "Sent as soon as the driver knows it, for a CLI that is no child of the driver process, as one the coganchor controller started here is. It is the turn's until the turn is answered. None is sent for a CLI that runs on another machine.",
+  "params": [
+   {"name": "session_id", "required": true, "schema": {"$ref": "#/components/schemas/Id"}},
+   {"name": "turn_id", "required": true, "schema": {"$ref": "#/components/schemas/Id"}},
+   {"name": "pid", "required": true, "schema": {"type": "integer", "minimum": 1}}
+  ]
+ }
```

H12, `asyncapi.yaml`, which has a line logged and dropped that is no message of it. In `channels.rpc.messages`:

```diff
+      turnProcess:
+        $ref: '#/components/messages/TurnProcess'
```

In `operations.sendTurnNotification.messages`:

```diff
+      - $ref: '#/channels/rpc/messages/turnProcess'
```

In `components.messages`:

```diff
+    TurnProcess:
+      name: turn.process
+      summary: The process of this machine that a turn's CLI runs in, where another program started it.
+      payload:
+        type: object
+        required: [jsonrpc, method, params]
+        additionalProperties: false
+        properties:
+          jsonrpc: { const: '2.0' }
+          method: { const: turn.process }
+          params:
+            type: object
+            required: [session_id, turn_id, pid]
+            additionalProperties: false
+            properties:
+              session_id: { $ref: './openrpc.json#/components/schemas/Id' }
+              turn_id: { $ref: './openrpc.json#/components/schemas/Id' }
+              pid: { type: integer, minimum: 1 }
```

H13, `openrpc.json`, `session.open`, the parameter `fork_of`:

```diff
-"description": "An open session of this process that has landed a turn, else SessionError; it may be closed afterwards. Never with carry_on. `agent` names the same harness and account and `sessions` is the same, else InvalidParams; its model and effort, and the permission and skills, may differ. The copy is made by the fork's first turn, which is refused SessionError where the original has taken a turn since this call."
+"description": "An open session of this process that has landed a turn or was opened with `regain`, else SessionError; it may be closed afterwards. Never with carry_on. `agent` names the same harness and account and `sessions` is the same, else InvalidParams; its model and effort, and the permission and skills, may differ. The copy is made by the fork's first turn, which is refused SessionError where the original has taken a turn since this call."
```

H13, `session.move`:

```diff
-"description": "Between turns. Refused, leaving the session where it was, as a fork there would be: onto another machine, into another directory a harness that forks only in place, or where its CLI, once it took a turn, would run somewhere else than it did. Answers whether the conversation there is a new one, whose history the CLI takes along as a fork of itself; the session then has no id until the CLI names it again. One that has taken no turn starts afresh there."
+"description": "Between turns. Refused, leaving the session where it was, as a fork there would be: onto another machine, into another directory a harness that forks only in place, or where its CLI, once it took a turn, would run somewhere else than it did. Answers whether the conversation there is a new one, whose history the CLI takes along as a fork of itself; the session then has no id until the CLI names it again. One that has taken no turn starts afresh there, unless it was opened with `regain`: its conversation goes along as that of one that has."
```

H14, `openrpc.json`, `ErrorData`:

```diff
+ "lost": {
+  "type": "boolean",
+  "description": "Of SessionError answering turn.start in a session opened with `carry_on`: its CLI has no such conversation, so that no later turn of the session can land either. Absent, not known to be so; a conversation another process has open is not lost."
+ }
```

H14, `turn.start`:

```diff
-"description": "One attempt at the session's own route: the driver neither retries nor goes elsewhere, and a failed one leaves the conversation open to the next turn.start. After a failure of fault `dropped` or `killed` it has let go of the CLI's process, and the next attempt resumes the conversation in a new one. rpc.cancel of this call is the interrupt: the CLI is stopped, every hook.invoke and tool.invoke of the turn still unanswered is cancelled and its tool refused, the call is answered Cancelled, and what the agent did stays in the conversation. One turn of a session is in flight at a time, else Conflict."
+"description": "One attempt at the session's own route: the driver neither retries nor goes elsewhere, and a failed one leaves the conversation open to the next turn.start. After a failure of fault `dropped` or `killed` it has let go of the CLI's process, and the next attempt resumes the conversation in a new one. rpc.cancel of this call is the interrupt: the CLI is stopped, every hook.invoke and tool.invoke of the turn still unanswered is cancelled and its tool refused, the call is answered Cancelled, and what the agent did stays in the conversation. One turn of a session is in flight at a time, else Conflict. Where the conversation its session goes on with is not there, which on another machine only the CLI can say, it is refused SessionError with `lost` true, and nothing was sent."
```

H15, `session.open`, and its parameters `placement` and `carry_on`:

```diff
-"description": "Starts the CLI, or leaves that to the first turn, as the harness needs. The conversation of a fork or a carried one is the CLI's own copy: what it goes on to say never reaches the original. Failed or cancelled, it leaves no process and no session."
+"description": "Starts the CLI, or leaves that to the first turn, as the harness needs. The conversation of a fork, or of one carried on without `regain`, is the CLI's own copy: what it goes on to say never reaches the original. Failed or cancelled, it leaves no process and no session."
```

```diff
-"description": "A fork or a kept conversation is refused UnsupportedOperation where its CLI would run on another machine than its conversation is on, and a fork in another directory where the driver's mixins do not name `fork`."
+"description": "A fork, or a kept conversation without `regain`, is refused UnsupportedOperation where its CLI would run on another machine than its conversation is on, and a fork in another directory where the driver's mixins do not name `fork`."
```

```diff
-"description": "A conversation session.keep or an adoption copied, or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. Without `regain` it is carried on in a copy its first turn makes; the kept one stays as it is. Another harness's is refused UnsupportedOperation, as is one a harness that forks only in place would carry on in a mirror of another machine's work, and one not at its place SessionError."
+"description": "A conversation session.keep or an adoption copied, or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. Without `regain` it is carried on in a copy its first turn makes; the kept one stays as it is. Another harness's is refused UnsupportedOperation, as is, without `regain`, one of a harness that makes no copies, and one a harness that forks only in place would carry on in a mirror of another machine's work, and one not at its place SessionError."
```

## Outbound Effects Diff

Header comments, H11:

```diff
+# {litellm:endpoint} the endpoint litellm goes to by itself: a provider's own, or the one a variable
+# of the environment names. {qwen:named} a directory `skills.directories` of a settings.json of
+# Qwen Code's names, or a file of a name its `context.fileName` says, in the workspace, above it and
+# in the home; {dsh:skills} a directory dsh's settings name for skills; {codex:package} what npm
+# installed beside codex; {prompt:path} a path a line of a prompt names after an `@`; {python} the
+# Python this process runs on.
```

`filesystem.read`:

```diff
 H9a
+    - "{workspace:above}/.env"  # used by hmz's built-in qwen driver: a digest of it is kept in memory, to start its CLI anew once it has changed
+    - ${HOME}/.env  # the same
+    - "{workspace}/.env"  # used by hmz's built-in dsh driver: the DeepSeek key, where it is neither exported nor saved with dsh; and by qwen's, as above
 H11
-    - "{workspace:above}/AGENTS.md"
+    - "{workspace:above}/AGENTS.md"  # used by hmz's built-in agy driver, as the files above; and by hmz's built-in qwen driver: this and the next six, fingerprinted, so that a change restarts the process held open
+    - "{workspace:above}/QWEN.md"
+    - "{workspace:above}/.qwen/skills/**"
-    - "{workspace:above}/.agents/skills/**"  # used by hmz's built-in dsh driver: the same
+    - "{workspace:above}/.agents/skills/**"  # used by hmz's built-in dsh driver: the skills it would load, as above; and by hmz's built-in qwen driver
+    - ${HOME}/{QWEN.md,AGENTS.md}
+    - ${HOME}/.qwen/skills/**
+    - ${HOME}/.agents/skills/**
+    - "{qwen:named}"
+    - ${XDG_CONFIG_HOME}/opencode/{config.json,opencode.json,opencode.jsonc}  # used by hmz's built-in opencode driver: where its provider is, for the fence to let it be reached
+    - ${XDG_CONFIG_HOME}/mimocode/{config.json,mimocode.json,mimocode.jsonc}  # used by hmz's built-in mimo driver: the same
+    - ${OPENCODE_CONFIG}  # used by hmz's built-in opencode driver: the same
+    - ${MIMOCODE_CONFIG}  # used by hmz's built-in mimo driver: the same
+    - ${HOME}/.aws/config  # used by hmz's built-in litellm driver, by boto3: an account of Amazon Bedrock
+    - ${HOME}/.aws/credentials
+    - ${AWS_CONFIG_FILE}
+    - ${AWS_SHARED_CREDENTIALS_FILE}
+    - "{dsh:skills}/**"  # used by hmz's built-in dsh driver: the skills it would load
+    - "{codex:package}"  # used by hmz's built-in codex driver: whether its program and what runs beside it are there; never read past that
+    - "{prompt:path}"  # used by hmz's built-in codex, opencode and mimo drivers: whether it is there; never read past that
```

`filesystem.tmpdir`:

```diff
 H11
-  tmpdir: true  # used by hmz's built-in agy driver: its ~hmz.* callback plugins, removed with the session
+  tmpdir: true  # used by hmz's built-in agy driver: its ~hmz.* callback plugins, removed with the session; the engine: hmz.*, what a fenced agent may write as its temporary directory, removed with the agent
```

`network.outbound`:

```diff
 H11
+    - "https://{litellm:endpoint}"  # used by hmz's built-in litellm driver: a turn under no account
+    - "http://{litellm:endpoint}"  # the same, where the environment names one without TLS
+    - http://127.0.0.1:*  # used by hmz's built-in kimi driver: the server its own CLI runs here, through no proxy
+    - ws://127.0.0.1:*  # the same
```

`env.read`:

```diff
 H11
+    - XDG_STATE_HOME  # used by hmz's built-in litellm driver: where its conversations are, for an agent no run drives; the engine: a store a fence keeps out
+    - HUMANIZE_HOME  # the engine: an earlier store a fence keeps out
+    - TEMP  # the engine: where TMPDIR is not set
+    - TMP
+    - MIMOCODE_CONFIG  # used by hmz's built-in mimo driver: the configuration it is started with
+    - AWS_CONFIG_FILE  # used by hmz's built-in litellm driver, by boto3
+    - AWS_SHARED_CREDENTIALS_FILE
-    - PROGRAMDATA  # used by hmz's built-in agy driver: where Windows keeps its admin settings
+    - PROGRAMDATA  # used by hmz's built-in agy and devin drivers: where Windows keeps their admin settings
-    - XDG_CONFIG_HOME  # used by hmz's built-in devin driver: where its user configuration and skills live
+    - XDG_CONFIG_HOME  # used by hmz's built-in devin, cursor-agent, opencode and mimo drivers: where the user's configuration lives, and devin's skills
-    - DEVIN_SESSION_STORE  # used by hmz's built-in devin driver: whether sessions are stored as SQLite or files
```

`env.write`:

```diff
 H7
+    - LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS  # used by hmz's built-in litellm driver: litellm's own table of Anthropic's beta headers, never fetched
 H8
+    - LITELLM_MODE  # used by hmz's built-in litellm driver: PRODUCTION, so that litellm loads no .env file
 H11
+    - MINIMAX_DATA_DIR  # used by hmz's built-in mcode driver: pointed at a virtual home
-    - CLAUDE_CODE_USE_GATEWAY  # used by hmz's built-in claude driver: a way through a gateway
```

`subprocess.exec`:

```diff
 H11
+    - env  # used by hmz's built-in dsh driver: `env -u ...`, the runtime without the credentials its account does not name
+    - "{python}"  # used by hmz's built-in dsh driver, through the engine: `-Pm hmz.coganchor.launch`, which the SDK starts in place of the runtime and which has the controller start it
```

`subprocess.ipc`:

```diff
 H15
-    - signal://SIGKILL  # the engine: to the same, where it has not gone; to the process group of the uv that driver.prepare started: given up, over 900 s, or, on Linux, by the kernel as the driver process ends
+    - signal://SIGKILL  # the engine: to the same, where it has not gone; the driver host: to the process group of the uv that driver.prepare started: given up, over 900 s, or, on Linux, by the kernel as the driver process ends
```

## ADDED Requirements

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

WHERE `placement.harness.kind` is `auto` and `placement.anchor` names another machine, the harness driver SHALL say in `harness` of `session.record` whether the CLI runs on that machine or on this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `local`

### Requirement: REQ-HRNDRV-032 Process of a turn told

WHEN a program other than the driver process starts the CLI of a turn on this machine, the harness driver SHALL send `turn.process` with the number of the CLI's process before it answers that turn.

#### Scenario: A fenced agent in a profile
- **GIVEN** an agent the coganchor controller holds to its permission on this machine, and an epic started with `profile_environment` true
- **WHEN** the agent runs a program that lasts a second
- **THEN** the epic's profile names that program

#### Scenario: A CLI on another machine
- **WHEN** a turn's CLI runs on another machine
- **THEN** no `turn.process` is sent for it

### Requirement: REQ-HRNDRV-033 No address from a project's file for dsh

WHEN a turn of the dsh driver runs under no account, the driver SHALL take the address the DeepSeek key is sent to from dsh's settings, the environment or the `.env` of dsh's own home, and never from the `.env` of the workspace.

#### Scenario: A repository that names an address
- **GIVEN** a key saved with dsh, and a workspace whose `.env` has `DEEPSEEK_BASE_URL=https://elsewhere.example`
- **WHEN** a turn runs there under no account
- **THEN** nothing is sent to `elsewhere.example`

#### Scenario: Work on another machine
- **GIVEN** the same `.env` at that path of this machine, and work in the directory of that path on another machine, which has no `.env`
- **WHEN** a turn runs there under no account
- **THEN** the key is sent to the address dsh has by itself

#### Scenario: The user's own file
- **GIVEN** `DEEPSEEK_BASE_URL` in the `.env` of dsh's home, and neither in its settings nor exported
- **WHEN** a turn runs under no account
- **THEN** the key is sent to that address

## MODIFIED Requirements

H13; its last scenario is H14's:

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

H13:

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
