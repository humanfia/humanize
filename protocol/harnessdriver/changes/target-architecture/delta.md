# Delta: target architecture, harnessdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. "A driver that says starts" is one whose answer to
driver.hello has `starts` `owner`. -->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** a format 0 harness driver that imports a name removed from `hmz.harnessdrivers.engine` no longer loads (unit 29). Use `Edits` for `Home` and `Virtual`, `Permit` for `Fence`, and `popen` or `run`, which the owner now places, for `anchored` and `elsewhere`. The wire protocol only grows: a driver of protocol 1.1.0 is sent nothing new and works as it did.

## Inbound Contract Diff

### `protocol/harnessdriver/openrpc.json`

- `components.schemas.Plugin.properties.object.description` (unit 17)

  ```diff
  - as hmz.toml says it: a module under root, or for one of Humanize's own drivers a module of hmz named whole. Sent for format 0 alone.
  + as hmz.toml says it: a module under root. Sent for format 0 alone.
  ```

- `process.write`, `description`, insert before its first sentence, with a space after (unit 18)

  ```diff
  + Answered once the program's pipe took it.
  ```

### `protocol/harnessdriver/asyncapi.yaml`

- `servers.stdio.description` (unit 17)

  ```diff
  - the package's directory; for a format 0 package, and for each of Humanize's own drivers,
  -       `<python> -Pm hmz.drivers`, <python> being the interpreter hmz-drivers is installed for,
  -       started in its owner's working directory.
  + the package's directory; for a format 0 package, `<python> -Pm hmz.drivers`, <python>
  +       being the one the daemon keeps for driver hosts, started in its owner's working directory.
  ```

### `protocol/harnessdriver/schemas/harness-driver.schema.json`

- `id`, `description` (unit 17)

  ```diff
  - over hmz's own (hmz.harnessdrivers.builtin).
  + over hmz's own.
  ```

- `[driver] object`, `description`, delete (unit 17)

  ```diff
  -  (hmz's own: from hmz's, as hmz.harnessdrivers.builtin.<pkg>.<pkg>_driver:<Name>Driver, <pkg> the id with - written _)
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/engine.pyi`

- Docstring, "Starting a CLI" (unit 20)

  ```diff
  -   `supervises` (whether a turn can be supervised on this machine at all).
  +   `supervises` (whether a turn can be supervised on this machine at all). Of a driver that says
  +   `starts` in its answer to driver.hello, `popen` (one held open, a `Process`), `run` (one run
  +   to its end) and `signalled` have the owner start or signal it (process.start, process.run and
  +   process.signal of protocol/harnessdriver/openrpc.json), and never this process; `Runs` is
  +   where and how it runs, as session.open says it; and `relayed` the command a library that
  +   starts its CLI itself is given in place of the CLI, which has the owner start it.
  ```

- Docstring, "Asking a CLI what it runs" (unit 20)

  ```diff
  -   closed with every property required, as a strict structured output takes it).
  +   closed with every property required, as a strict structured output takes it); and `Model` (one
  +   model at the rungs it takes) and `Way` (one way an account is made).
  ```

- Docstring, "Its home and the machine it works on" (unit 20)

  ```diff
  -   fence holds nothing on any machine it is drawn on, rather than on this one alone.
  +   fence holds nothing on any machine it is drawn on, rather than on this one alone. Of a driver
  +   that says `starts`:
  +   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  +   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  +   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  +   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  +   machine of the work, or None where nothing is there).
  ```

- `__all__`, add, each in its place in the order of the list (unit 20)

  ```diff
  + "Edits",
  + "Model",
  + "Permit",
  + "Process",
  + "Runs",
  + "Way",
  + "relayed",
  + "work_file",
  ```

- Docstring, "Settings" (unit 29)

  ```diff
  - `Unfenced`, `Unserved`,
  -   `anchored`.
  + `Unfenced`, `Unserved`.
  ```

- Docstring, the whole item "Starting a CLI" (unit 29)

  ```diff
  - - Starting a CLI: `popen`, `run`, `signalled`, `spawnable`, `program`, `elsewhere`,
  -   `runs_elsewhere`, `named`, `NativeCommand`, `Watchdog`, `BackgroundWait`,
  -   `BACKGROUND_WAIT`, `BACKGROUND_CLEANUP`, `snapshot`, and
  -   `supervises` (whether a turn can be supervised on this machine at all). Of a driver that says
  -   `starts` in its answer to driver.hello, `popen` (one held open, a `Process`), `run` (one run
  -   to its end) and `signalled` have the owner start or signal it (process.start, process.run and
  -   process.signal of protocol/harnessdriver/openrpc.json), and never this process; `Runs` is
  -   where and how it runs, as session.open says it; and `relayed` the command a library that
  -   starts its CLI itself is given in place of the CLI, which has the owner start it.
  + - Starting a CLI: `popen` (one held open, a `Process`), `run` (one run to its end) and
  +   `signalled`, each started by the owner (process.start, process.run and process.signal of
  +   protocol/harnessdriver/openrpc.json) and never by this process; `Runs`, where and how it
  +   runs, as session.open says it; `relayed`, the command a library that starts its CLI itself
  +   is given in place of the CLI, which has the owner start it; `program`, `named`,
  +   `NativeCommand`, `Watchdog`, `BackgroundWait`, `BACKGROUND_WAIT`, `BACKGROUND_CLEANUP`,
  +   and `snapshot`.
  ```

- Docstring, the whole item "Its home and the machine it works on" (unit 29)

  ```diff
  - - Its home and the machine it works on: `Home`, `Virtual`, `merged`, `merger`, `Fence`,
  -   `inside`, `natives`, `AnchorConfig`, `AnchoredConfig`, and `fetched` (one file of the
  -   machine an anchor reaches, as that machine has it, or None where nothing is there). A
  -   merger is called with the home, what `merged` was given, and the agent's `readable` and
  -   `writable` judges, and copies the user's files only through `copied` (a directory copied
  -   for an agent through no link, of it what a judge lets the agent read), and makes a
  -   directory among them only through `unlinked` (a directory reached from `/` through no
  -   link, one missing on the way made where a judge lets it). `open_everywhere` says whether a
  -   fence holds nothing on any machine it is drawn on, rather than on this one alone. Of a driver
  -   that says `starts`:
  -   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  -   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  -   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  -   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  -   machine of the work, or None where nothing is there).
  + - Its home and the machine it works on:
  +   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  +   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  +   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  +   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  +   machine of the work, or None where nothing is there).
  ```

- Docstring, "Whole modules" (unit 29)

  ```diff
  - `models`, `prices`, `providers`,
  -   `settings`.
  + `models`, `prices`, `settings`.
  ```

- `__all__`, remove; the other 96 names of 1.1.0 and the 8 above stay (unit 29)

  ```diff
  - "AnchorConfig",
  - "AnchoredConfig",
  - "Fence",
  - "Home",
  - "Virtual",
  - "anchored",
  - "copied",
  - "elsewhere",
  - "fetched",
  - "inside",
  - "merged",
  - "merger",
  - "natives",
  - "open_everywhere",
  - "providers",
  - "runs_elsewhere",
  - "spawnable",
  - "supervises",
  - "unlinked",
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/__init__.pyi`

- The comment of `_Model` (unit 20)

  ```diff
  - #: `hmz.model.accounts.Model`: one model
  + #: `hmz.harnessdrivers.engine.Model`: one model
  ```

- The comment of `_Provider` (unit 20)

  ```diff
  - #: `hmz.model.accounts.Provider`: one account of a CLI's.
  + #: The account asked about: its name, way, variables, arguments and directory.
  ```

- `Listing`, `read` (unit 20)

  ```diff
  - :class:`~hmz.model.accounts.Model`
  + :class:`~hmz.harnessdrivers.engine.Model`
  ```

- `Adoption`, `stored` (unit 20)

  ```diff
  - into
  -         :class:`hmz.runtime.doing.adopting.Found`; None
  + into
  +         one record per session, of its id, directory, title and time; None
  ```

- `_AgentConfig` and `_Fence` (unit 29)

  ```diff
  - #: `hmz.harnessdrivers.engine.AgentConfig`, `hmz.harnessdrivers.engine.Fence`.
  - type _AgentConfig = Any
  - type _Fence = Any
  + #: `hmz.harnessdrivers.engine.AgentConfig`, `hmz.harnessdrivers.engine.Permit`.
  + type _AgentConfig = Any
  + type _Permit = Any
  ```

- `unoffered`, what is said of it (unit 29)

  ```diff
  - Why a turn under a fence may not be offered the flow's own tools, as
  -         `unoffered(fence)`, or None
  + Why a turn held to a permission may not be offered the flow's own tools, as
  +         `unoffered(permit)`, or None
  ```

- `unoffered`, its type (unit 29)

  ```diff
  - Callable[[_Fence | None], str | None]
  + Callable[[_Permit | None], str | None]
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/profile.pyi`

- Module docstring (unit 20)

  ```diff
  - the rest each
  - field states (`hmz/src/hmz/harnessdrivers/profile.py` documents every field). `Sign`,
  + the rest each
  + field states. `Sign`,
  ```

- Module docstring (unit 20)

  ```diff
  - is `hmz.model.accounts.Way`, one way
  + is `hmz.harnessdrivers.engine.Way`, one way
  ```

- `Launcher` (unit 29)

  ```diff
  - :mod:`hmz.coganchor.crossing` checks these settings
  -     when the CLI runs apart from its work.
  + These settings are checked before a CLI
  +     is run apart from its work.
  ```

- `rewrites` (unit 29)

  ```diff
  - in a virtual home instead (:mod:`hmz.coganchor.homes`), where
  + in a virtual home instead, where
  ```

- `records` (unit 29)

  ```diff
  - with its links followed (:meth:`hmz.coganchor.homes.Home.drop`).
  + with its links followed.
  ```

- `endpoint` (unit 29)

  ```diff
  -  :mod:`hmz.coganchor.models` is what reads it.
  ```

## Outbound Effects Diff

### `protocol/harnessdriver/effects.yaml`

- The comment at the head of the file (unit 17)

  ```diff
  - or hmz's own harnessdrivers/builtin)
  + or ${XDG_DATA_HOME}/hmz/drivers/<version>/<id>)
  ```

- The comment at the head of the file (unit 20)

  ```diff
  - {rpc:sessions} the directory a
  - # run keeps its sessions in, {rpc:account}
  + {rpc:sessions} the directory a
  + # run keeps its sessions in, {rpc:given} the directory runs.given names, {rpc:home} the path
  + # home.open answers, {rpc:account}
  ```

- `filesystem.read`, insert after `{rpc:skill}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:home}/**"  # used by hmz's built-in claude, codex and mcode drivers: what the CLI wrote in the home it was started in
  ```

- `filesystem.write`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # used by hmz's built-in agy, devin, dsh and pi drivers: what each writes for its CLI to load
  ```

- `filesystem.create`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # the same
  ```

- `filesystem.delete`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # the same, a file written again
  ```

- `subprocess.exec`, in the comment of `{python}`: replace `` ; and `-m pip install --no-cache-dir --target` `` by `` ; its relay, which the SDK starts in place of the runtime and which has the owner start it; and `-m pip install --no-cache-dir --target` `` (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

- `network.listen`, where nothing is now (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  -   listen: []
  +   listen:
  +     - "unix://{rpc:given}/relay-*.sock"  # used by hmz's built-in dsh driver: mode 0600, where its relay hands on the standard input, output and error of the runtime
  ```

- `subprocess.ipc`, insert at the end (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "unix://{rpc:given}/relay-*.sock"  # used by hmz's built-in dsh driver: its relay dials it
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - , {dsh:runtime} the runtime the
  - # DeepSeek Harness SDK bundles, {settings:acp} the command of a CLI added by hand,
  - # {account:provider}
  + ,
  + # {account:provider}
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - litellm account names, {account:endpoint} the base URL an
  - # account sets in the variable its harness's profile names as `endpoint`, and {sdk:original-tmpdir} the
  - # temporary directory of a program running an SDK's private daemon, as it was before that
  - # daemon moved TMPDIR.
  + litellm account names, and {account:endpoint} the base URL an
  + # account sets in the variable its harness's profile names as `endpoint`.
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - re-exports: starting a CLI, its home, its hooks, an account's variables. The daemon
  + re-exports: reading a CLI's stream, its logs and its configuration. Every CLI is started by the
  + # owner, through coganchor (process.start of openrpc.json). The daemon
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - is
  - # in no manifest of hmz's. What the coganchor controller does for a CLI is stated in
  - # protocol/coganchor/effects.yaml. {rpc:...}
  + is
  + # in no manifest of hmz's. {rpc:...}
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - names of its home as its sessions, {harness:state} each directory it keeps its state in, and
  + names of its home as its sessions, and
  ```

- `filesystem.read`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_DATA_HOME}/hmz/programs/*/bin/*/coganchor
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - /proc/
  - - /proc/*/stat
  - - /proc/stat
  - - ${XDG_RUNTIME_DIR}/hmz/reported/
  - - ${TMPDIR}/hmz-{uid}/reported/
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.write`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - "{rpc:account}/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/**"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.create`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - "{rpc:account}/**"
  - - "{harness:state}/"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/**"
  - - "{harness:home}/v2/sqlite/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/
  - - ${TMPDIR}/hmz-{uid}/reported/
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.delete`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/homes/**
  - - ${TMPDIR}/hmz-{uid}/homes/**
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/agents
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/rules
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/mcp.json
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/agents
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/rules
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/mcp.json
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/agents
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/rules
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/mcp.json
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/v2
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/agents"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/rules"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/mcp.json"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/v2"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/v2/migration/migration.lock*"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.tmpdir` (unit 29)

  ```diff
  -   tmpdir: true  # used by hmz's built-in agy driver: its ~hmz.* callback plugins, removed with the session; the engine: hmz.*, what a fenced agent may write as its temporary directory, removed with the agent; and `pip`, installing a driver's dependencies
  +   tmpdir: true  # by `pip`, installing a driver's dependencies
  ```

- `env.read`, in the comment of `PATH`: replace `where a CLI, coganchor and uv are` by `where a CLI and uv are` (unit 29)
- `env.read`, in the comment of `TMPDIR`: replace `used by hmz's built-in agy driver: where its ~hmz.* directories are made` by `` by `pip`: where it makes its temporary directory `` (unit 29)
- `env.write`, in the comment of `DSH_HOME`: replace `used by hmz's built-in dsh driver: the same` by `used by hmz's built-in dsh driver: runs.kept` (unit 29)

- `env.write`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - # dynamic env var pattern: {account:variables} # the engine: set in a CLI from its account; every other of its kind removed
  - - CLAUDE_CONFIG_DIR
  - - CLAUDE_SECURESTORAGE_CONFIG_DIR
  - - CODEX_HOME
  - - CURSOR_CONFIG_DIR
  - - GROK_HOME
  - - KIMI_CODE_HOME
  - - PI_CODING_AGENT_DIR
  - - QWEN_HOME
  - - XDG_DATA_HOME
  - - MINIMAX_DATA_DIR
  ```

- `subprocess.exec`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - coganchor
  - - claude
  - - codex
  - - cursor-agent
  - - kimi
  - - opencode
  - - mimo
  - - omp
  - - pi
  - - mcode
  - - grok
  - - qwen
  - - agy
  - - devin
  - - "{dsh:runtime}"
  - - "{settings:acp}"
  - - env
  - - ssh
  - - docker
  - - container
  - - srun
  - - "{target:argv}"
  - - /bin/sh
  - - dirname
  - - find
  - - head
  - - stat
  - - tail
  ```
  The two comments that stand between them, "What the engine starts to follow the sessions a CLI logs on another machine, ..." and "And what its scripts start there:", go with them.

- `subprocess.exec`, replace (unit 29)

  ```diff
  - - "{python}"  # used by hmz's built-in dsh driver, through the engine: `-Pm hmz.coganchor.launch`, which the SDK starts in place of the runtime and which has the controller start it; its relay, which the SDK starts in place of the runtime and which has the owner start it; and `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv`
  + - "{python}"  # `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv`; used by hmz's built-in dsh driver: its relay, which the SDK starts in place of the runtime and which has the owner start it
  ```

- `subprocess.ipc`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
  - - unix://${TMPDIR}/hmz-{uid}/coganchor.sock
  - - signal://0
  - - signal://SIGTERM
  ```

- `subprocess.ipc`, in the comment of `signal://SIGKILL`: replace `the engine: to the same, where it has not gone; the driver host` by `the driver host` (unit 29)

- `system.clock`, its comment (unit 29)

  ```diff
  - how long a CLI has been silent, a hook has waited, and an end is waited for
  + how long a CLI has been silent, and an end is waited for
  ```

- `system.random`, its comment (unit 29)

  ```diff
  - the names of homes, sessions and tickets;
  + the names of sessions;
  ```

## ADDED Requirements

### Requirement: REQ-HRNDRV-045 CLIs started by the owner (unit 20)

WHERE its answer to `driver.hello` has `starts` `owner`, the harness driver SHALL start every program of its harness through `process.start` or `process.run`.

#### Scenario: A turn
- **GIVEN** a driver that said `starts` `owner` and an open session
- **WHEN** the owner sends `turn.start`
- **THEN** the CLI is started by a `process.start` of the driver, and no CLI is a child of the driver process

#### Scenario: Asking for models
- **WHEN** the owner sends `models.list` to a driver that said `starts` `owner` and has to ask its CLI
- **THEN** the CLI is run by a `process.run` with no `session_id`

### Requirement: REQ-HRNDRV-046 No driver at the controller (unit 29)

The harness drivers of Humanize's own SHALL NOT connect to coganchor or start it.

#### Scenario: No controller
- **GIVEN** a machine with no coganchor program and no controller running
- **WHEN** a harness driver of Humanize's own answers `driver.hello`, `driver.info` and `session.open`
- **THEN** no connection to a controller is tried and none is started

### Requirement: REQ-HRNDRV-049 A harness that cannot run on the machine of the work (unit 18)

IF a driver refuses a `session.open` whose `runs.where` is `there` with kind `UnsupportedOperation` while `placement.harness.kind` is `auto`, THEN the owner SHALL open the session again with `runs.where` `here`.

#### Scenario: A CLI spoken to over this machine's loopback
- **GIVEN** a machine of the work with the CLI installed and a driver that reaches its CLI over loopback alone
- **WHEN** a session is placed there with `auto`
- **THEN** the CLI runs on this machine and the run's record says `local`

#### Scenario: Placed there by the flow
- **GIVEN** the same driver
- **WHEN** a session is placed there with `env`
- **THEN** opening it fails as `UnsupportedOperation`

### Requirement: REQ-HRNDRV-050 Every program of a session held (unit 18)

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
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a session whose `runs.native` is false
- **WHEN** the driver calls `process.start` with `native` true
- **THEN** it is refused `HarnessSandboxed` and nothing is started

### Requirement: REQ-HRNDRV-051 Nothing started unheld (unit 18)

IF the permission of a session cannot be held on the machine its CLI runs on, THEN the owner SHALL refuse `process.start` and `process.run` with kind `HarnessSandboxed` and start nothing.

#### Scenario: No fence
- **GIVEN** a machine that can put up no fence and a session held to `read-only`
- **WHEN** the driver calls `process.start` without `native`
- **THEN** it is refused `HarnessSandboxed` with a message saying why, and nothing is started

### Requirement: REQ-HRNDRV-052 No widening onto what Humanize keeps (unit 18)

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

### Requirement: REQ-HRNDRV-056 A home shows only what may be read (unit 18)

IF the permission of a session keeps a path from being read, THEN the owner SHALL leave that path out of every copy of `home.open` and `home.write` and answer it null in `files`.

#### Scenario: A configuration kept from the agent
- **GIVEN** a permission whose `granular` gives `none` on the CLI's `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` has null for it, and the home has no copy of it

### Requirement: REQ-HRNDRV-059 Callbacks answered by the owner (unit 19)

WHERE a driver said `starts` `owner`, the owner SHALL answer what a CLI sends through `runs.tools`, `runs.hook`, a program of `clis` or a preload as a call of the turn in flight in that session.

#### Scenario: A tool over MCP
- **GIVEN** a CLI whose configuration names `runs.tools` as an MCP server
- **WHEN** the agent calls a tool of the role
- **THEN** the flow's tool is called once, its answer reaches the agent, and no `tool.invoke` is sent by the driver

#### Scenario: A tool in the CLI's own stream
- **GIVEN** a CLI that asks for a tool on its standard output
- **WHEN** the driver sends `tool.invoke`
- **THEN** the flow's tool is called once

### Requirement: REQ-HRNDRV-060 Callbacks of a turn given up (unit 19)

WHEN a turn is cancelled, the owner SHALL answer each callback of it still waiting with a refusal.

#### Scenario: A hook still asking
- **GIVEN** a `pre_tool_use` hook that has not answered
- **WHEN** the turn is cancelled
- **THEN** the CLI is told the tool is refused, and the tool does not run

### Requirement: REQ-HRNDRV-061 No silence while the owner is asked (unit 20)

WHILE `process.look` answers `waiting` above 0, the harness driver SHALL count none of that time toward the silence after which it takes its CLI for stuck.

#### Scenario: A slow tool
- **GIVEN** a harness whose `silence` is 5 seconds
- **WHEN** a tool of the flow takes 8 seconds over MCP
- **THEN** the turn goes on

### Requirement: REQ-HRNDRV-062 Nothing left of a session (unit 18)

WHEN a session is closed or its driver process ends, the owner SHALL stop every process it started for that session and remove every home it built for it.

#### Scenario: The driver crashes in a turn
- **GIVEN** a turn in flight
- **WHEN** the driver process is killed
- **THEN** the CLI and all it started are gone, its home is removed, and the conversation's files are in `runs.kept`

### Requirement: REQ-HRNDRV-063 Files of the work read (unit 18)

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

### Requirement: REQ-HRNDRV-064 Conversation of a CLI elsewhere (unit 19)

WHILE the CLI of a session runs on another machine, the owner SHALL copy what is new in the conversation's files there to `runs.kept` at least every 2 seconds, and all of it before it sends `process.exited`, a database whole and at that end alone.

#### Scenario: After the turn
- **GIVEN** a CLI on another machine that has written its log and ended
- **WHEN** the driver receives `process.exited`
- **THEN** the log in `runs.kept` has the bytes the other machine has

#### Scenario: A conversation in a database
- **GIVEN** a CLI on another machine that keeps its conversation in a database
- **WHEN** that CLI runs and then ends
- **THEN** the database is not copied while it runs, and is whole in `runs.kept` when the driver receives `process.exited`

### Requirement: REQ-HRNDRV-065 Admission by the owner (unit 18)

IF neither a fence nor the CLI's own sandbox can hold the permission of an agent whose driver said `starts` `owner`, THEN the owner SHALL refuse the agent before its epic starts, with why.

#### Scenario: No fence and no sandbox
- **GIVEN** a machine that can put up no fence and a CLI with no sandbox of its own
- **WHEN** an epic with a `workspace-write` role on it is started
- **THEN** the start is refused `HarnessSandboxed`, and no harness is sent a prompt

## MODIFIED Requirements

### Requirement: REQ-HRNDRV-053 A home of the CLI's own (unit 18)
<!-- the part: the scenario "Two sessions at once" -->

WHEN a driver calls `home.open` without `bare` true, the owner SHALL build a home in which each file the profile's `rewrites` or the call's `rewrites` names is a copy, what `without` names is absent and every other entry leads to the user's.

#### Scenario: Reading a configuration
- **GIVEN** a user's home with a `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` holds its text

#### Scenario: Two sessions at once
- **WHEN** two sessions open a home of one CLI
- **THEN** each is answered another `home`, and what is written into one is not in the other

## MODIFIED Invariants

### Invariant: INV-HRNDRV-006 Where compiled modules are left (unit 17)
- **Category:** `security`
- **Verification:** `contract`

The driver host SHALL leave compiled Python modules only beside the modules of Humanize, of the standard library and of the packages of the Python it runs on, and none beside a driver, what a driver depends on, or a flow.

## REMOVED Invariants

### Invariant: INV-HRNDRV-005 Programs its scripts start (unit 29)
- **Reason:** the engine has no shell scripts left. The owner reads another machine through coganchor, whose manifest states those programs.
- **Migration:** none; no caller depends on it.
