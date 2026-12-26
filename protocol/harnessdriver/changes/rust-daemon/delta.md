# What the harness driver protocol lacks for the Rust daemon

Nothing here is in force. Each proposal can be taken or refused by itself, and H1 to H6 are in the
order of their weight. H7 to H11 were found later and stand last, H8 and H9 being for the user to
choose. Code is named by its path under `packages`; "the Python daemon" is the one
this daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for the user. H1, H2 and H10 raise `info.version` to 1.1.0 while `protocol` in `driver.hello` stays `1`. The daemon and `hmz-drivers`, which hosts every driver there is today, are released together, and no format 1 driver has been released for.

## Proposals

### H1 A conversation goes on after its driver process is lost

- **What:** Where the driver process of a harness is lost, the next turn takes up the same conversation in its place, instead of asking for a copy of it. agy, devin, cursor-agent, dsh and mcode can make no copy.
- **Where:** `hmz-daemon/src/harness/seat.rs:171-172` always sends `carry_on`, and `openrpc.json` says that is always a copy. `hmz-drivers/src/hmz/drivers/harnessdriving/session.py:128-139` refuses it for those five harnesses, and `landing.py:245-257` for every CLI that runs on another machine. The code of the new marker is still to be written.
- **Python daemon:** Yes. It resumed the conversation in its place.
- **If refused:** One crash of a driver, or one turn that has to be killed, ends every conversation that harness has open: each later turn is refused `cannot fork a session`, though the CLI could go on.
- **Advice:** Take it.

### H2 Which tokens a CLI counts

- **What:** The driver says which kinds of token its CLI reports, so that a client can show that a figure is a lower bound.
- **Where:** `hmz-daemon/src/harness/driver.rs:179-180` leaves the list empty; `hosts/figures/mod.rs:50-55` uses it. The class of each built-in driver has it (`counts`): agy, claude, codex, cursor-agent, devin, dsh, grok, kimi, litellm, mcode, opencode with mimo, pi with omp, and qwen.
- **Python daemon:** Yes, from the harness's own class.
- **If refused:** Tokens and costs of a CLI that reports only some kinds are shown as though they were all.
- **Advice:** Take it.

### H3 `uv` is killed when an install is given up

- **What:** Installing what a driver depends on is ended when it is cancelled, takes over 900 seconds, or its driver process ends.
- **Where:** `hmz-drivers/src/hmz/drivers/envdriving/sites.py:155-162,203-211`, which env drivers and harness drivers share.
- **Python daemon:** Those out of time, yes, undeclared.
- **If refused:** An install that was cancelled goes on downloading with nobody to use it.
- **Advice:** Take it, as E3 of the env driver's proposals.

### H4 Whether Linux allows agy its sandbox

- **What:** The agy driver reads three settings of the kernel to learn whether agy's own sandbox can start here.
- **Where:** `hmz-drivers/src/hmz/harnessdrivers/builtin/agy/agy_agent.py:203-216`.
- **Python daemon:** The same code, undeclared.
- **If refused:** agy is started in a sandbox that cannot run on such a system, and its turns fail with a message of its own.
- **Advice:** Take it.

### H5 What the schema says of setup

- **What:** `[exec].setup` runs in the copy that is installed, before it is moved into place, and what it leaves has to be movable. It belongs to D1 of the daemon's proposals.
- **Where:** `hmz-daemon/src/catalog/installing.rs:246-274`; `schemas/harness-driver.schema.json`.
- **Python daemon:** No. Format 1 is new.
- **If refused:** Authors learn it only from the refusal of an install.
- **Advice:** Take it with D1.

### H6 Python keeps what it compiled of Humanize's own code

- **What:** The host of a harness driver may leave `__pycache__` beside Humanize's own Python packages, as Python does unless it is told not to. It writes none beside a driver installed from elsewhere, and none at all where the directory is not its user's to write.
- **Where:** `hmz-drivers/src/hmz/drivers/__main__.py:126`, which tells Python to write none, and would do so only once Humanize's own are imported.
- **Python daemon:** Yes, undeclared. It was a Python program and left Python's default alone.
- **If refused:** Every process of a built-in driver compiles the same modules again, about a third of the processor time it takes to start. The first list of a daemon starts all 17, so it is that much later on every machine whose installer compiled nothing, as `uv` does not by default. Nothing else changes.
- **Advice:** Take it.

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
- **If refused:** A key saved for one provider can be sent to another address by a file or a variable the user has forgotten.
- **Advice:** Neither. An account says itself where it goes, and there are accounts for a gateway. Without an account nothing changes for what is exported: litellm goes by the environment, as it says it does.

### H9 `.env` files that are read

- **What:** The qwen driver reads each `.env` from the directory of the work up to `/`, and the one of the home, to notice that one has changed: it keeps a digest in memory, and shows and writes none of it. The dsh driver reads the `.env` of the workspace and of its own home for the DeepSeek key.
- **Where:** `builtin/qwen/qwen_agent.py:868-935` with `hmz-coganchor/src/hmz/coganchor/agents/_inputs.py:20-46`; `builtin/dsh/agent.py:1415-1416`.
- **Python daemon:** The same code, undeclared.
- **To choose:** Such files hold secrets, and those above the workspace may belong to other projects. Both CLIs read theirs themselves. The other way for qwen is to go by a file's size and times alone, without its content; for dsh there is none, as a key kept there would not be found.
- **If refused:** After a change of a `.env` a Qwen Code held open goes on with the old one, unless the code goes by size and times; a DeepSeek key kept in a project's `.env` no longer works.
- **Advice:** Take it.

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
- **If refused:** The manifest says less than is done, and whoever fences by it breaks these harnesses. Doing without them takes away what each is for.
- **Advice:** Take it. Nothing changes in what is done.

## Inbound Contract Diff

H1, `openrpc.json`, `session.open`:

```diff
   "name": "carry_on",
-  "description": "... or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. It is carried on in a copy its first turn makes; the kept one stays as it is. ..."
+  "description": "... or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. Without `regain` it is carried on in a copy its first turn makes; the kept one stays as it is. ..."
+ },
+ {
+  "name": "regain",
+  "required": false,
+  "schema": {"type": "boolean", "default": false},
+  "description": "Only with carry_on, else InvalidParams: that conversation is this session's own, whose driver process is gone, and `placement` is the one it had. It is gone on with in its place, on whichever machine its CLI runs; no copy is made. SessionError where it is not at its place, or where the CLI of the lost process still has it open."
  }
```

H2, `openrpc.json`, `DriverInfo`:

```diff
   "properties": {
+   "counts": {
+    "type": "array",
+    "items": {"type": "string"},
+    "uniqueItems": true,
+    "description": "The kinds of token the CLI reports, sorted: what is not among them is in no figure of its usage. Empty or absent where that is not known."
+   },
```

H10, `openrpc.json`, `session.record`:

```diff
+ {
+  "name": "harness",
+  "required": false,
+  "schema": {"enum": ["env", "local"]},
+  "description": "Where the CLI runs, where `placement.harness.kind` is `auto` and the work is on another machine: env, on that machine; local, on this one. Absent where the placement says it, and until it is known."
+ }
```

H5, `schemas/harness-driver.schema.json`, `exec.setup`:

```diff
-"description": "Optional one-time install/build command executed during `hmz driver harness install`."
+"description": "Optional one-time install/build command executed during `hmz driver harness install`, in the copy to be installed, which is moved into place after it: nothing it leaves may name the directory it ran in or be a symbolic link."
```

## Outbound Effects Diff

An effect that several lines below name is one line in `effects.yaml`, which takes each once: what follows the `#` of those that are taken is joined there, by `; `.

`filesystem.read`:

```diff
 H4
+    - /proc/sys/kernel/apparmor_restrict_unprivileged_userns  # used by hmz's built-in agy driver, Linux: whether agy's own sandbox can start
+    - /proc/sys/kernel/unprivileged_userns_clone  # the same
+    - /proc/sys/user/max_user_namespaces  # the same
```

`filesystem`, where `{python:hmz}` is each directory Humanize's own Python packages are imported from:

```diff
 H6, write and create
+    - "{python:hmz}/**/__pycache__/**"  # what Python compiled of a module of Humanize's own, for the next process; never of a driver's from elsewhere
```

`subprocess.ipc`:

```diff
 H3
+    - signal://SIGKILL  # to the process group of the uv that driver.prepare started: given up, over 900 s, or, on Linux, by the kernel as the driver process ends
```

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
 H9
+    - "{workspace:above}/.env"  # used by hmz's built-in qwen driver: a digest of it is kept in memory, to start its CLI anew once it has changed
+    - ${HOME}/.env  # the same
+    - "{workspace}/.env"  # used by hmz's built-in dsh driver: the DeepSeek key, where no variable has it; and by qwen's, as above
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

## ADDED Requirements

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

WHERE `placement.harness.kind` is `auto` and `placement.anchor` names another machine, the harness driver SHALL say in `harness` of `session.record` whether the CLI runs on that machine or on this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `local`

## MODIFIED Requirements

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
- **WHEN** `fork_of` names a session that has landed no turn
- **THEN** `session.open` is refused `SessionError`

#### Scenario: A kept conversation in a later run
- **GIVEN** what `session.keep` answered in an earlier run
- **WHEN** a session is opened with it as `carry_on`
- **THEN** its first turn knows what was said before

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
