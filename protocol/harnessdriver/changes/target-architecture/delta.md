# Delta: target architecture, harnessdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. "A driver that says starts" is one whose answer to
driver.hello has `starts` `owner`. -->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** non-breaking
- **Migration:** none: what is left takes away what the process of a driver does no more.

## Inbound Contract Diff

None is left.

## Outbound Effects Diff

### `protocol/harnessdriver/effects.yaml`

A comment above a group goes with the last line of it.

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
