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

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/engine.pyi`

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

A comment above a group goes with the last line of it.

- `subprocess.exec`, the comment of `{python}` (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - - "{python}"  # dsh: what has the controller start its runtime; `pip`, where there is no `uv`
  + - "{python}"  # dsh: what has the controller start its runtime; its relay; `pip`, where there is no `uv`
  ```

- `network.listen`, where nothing is now (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  -   listen: []
  +   listen:
  +     - "unix://{rpc:given}/relay-*.sock"  # dsh: its relay, mode 0600
  ```

- `subprocess.ipc`, insert at the end (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "unix://{rpc:given}/relay-*.sock"  # dsh: its relay
  ```

- The comment at the head of the file (unit 29)

  Gone are `{dsh:runtime}`, `{settings:acp}`, `{harness:state}`, `{sdk:original-tmpdir}` and `{target:argv}`, each where no line has it any more, and that the engine starts a CLI. What is new: every CLI is started by the owner, through coganchor (process.start of openrpc.json).

- `filesystem.read`, delete each of these lines whole, with the comment beside or above it (unit 29)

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

- `filesystem.write`, delete each of these lines whole, with the comment beside or above it (unit 29)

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

- `filesystem.create`, delete each of these lines whole, with the comment beside or above it (unit 29)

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

- `filesystem.delete`, delete each of these lines whole, with the comment beside or above it (unit 29)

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
  -   tmpdir: true  # agy: ~hmz.*, removed with the session; engine: hmz.*, a fenced agent's own, removed with it; `pip`
  +   tmpdir: true  # `pip`
  ```

- `env.write`, delete each of these lines whole, with the comment beside or above it (unit 29)

  ```diff
  - # dynamic env var pattern: {account:variables}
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

- `env.write`, the comment of `DSH_HOME` (unit 29)

  ```diff
  -     # each driver's own: a virtual home
  - - DSH_HOME
  + - DSH_HOME  # dsh: runs.kept
  ```

- `subprocess.exec`, delete each of these lines whole, with the comment beside or above it (unit 29)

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

- `subprocess.exec`, the comment of `{python}` (unit 29)

  ```diff
  - - "{python}"  # dsh: what has the controller start its runtime; its relay; `pip`, where there is no `uv`
  + - "{python}"  # dsh: its relay; `pip`, where there is no `uv`
  ```

- `subprocess.ipc`, delete each of these lines whole, with the comment beside or above it (unit 29)

  ```diff
  - - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
  - - unix://${TMPDIR}/hmz-{uid}/coganchor.sock
  - - signal://0
  - - signal://SIGTERM
  ```

- `subprocess.ipc`, the comment of `signal://SIGKILL` (unit 29)

  ```diff
  -     # engine: a CLI it started and its process group; 0 sends nothing
  - - signal://SIGKILL  # also the installer driver.prepare started
  + - signal://SIGKILL  # the installer driver.prepare started
  ```
