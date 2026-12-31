# Delta: target architecture, envdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. -->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** a format 0 env driver that takes `EnvError`, `EnvUnavailable`, `EnvConnectionError` or `ResourceUnmet` from `hmz.flows` is to import them from `hmz.envdrivers` (unit 5). A driver that imports nothing of Humanize's but `hmz.envdrivers`, and every format 1 driver, needs no change.

## Inbound Contract Diff

### `protocol/envdriver/openrpc.json`

- `info.version` (unit 23)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - 1.0.0
  + 1.0.1
  ```

- `env.open`, `description`, append after a space (unit 23)

  ```diff
  + It answers what the platform brought up, not having reached it through coganchor: its owner does, and closes a managed machine that it cannot reach or that lacks the working directory.
  ```

`protocol/envdriver/schemas/env-driver.schema.json` and `protocol/envdriver/hmz-envdriver-bridge.1.scd` stay as they are.

## Outbound Effects Diff

### `protocol/envdriver/effects.yaml`

- `filesystem.read`, in the comment of `${XDG_CONFIG_HOME}/hmz/settings.toml`: `saved ssh machines, ssh_reuse and coganchor` becomes `saved ssh machines and ssh_reuse` (unit 23)

- `filesystem.read`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - ${XDG_DATA_HOME}/hmz/programs/*/bin/*/coganchor
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `filesystem.write`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `filesystem.create`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  ```

- `env.read`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - XDG_DATA_HOME
  ```

- `subprocess.exec`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - coganchor
  ```

- `subprocess.ipc`, delete each of these lines whole, with the comment beside or above it (unit 23)

  ```diff
  - - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
  - - unix://${TMPDIR}/hmz-{uid}/coganchor.sock
  ```
