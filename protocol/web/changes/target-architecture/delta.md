# Delta: target-architecture (web)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz-web` in place of `hmz web`, with the same options, installed as with `uv tool install hmz-web`. A flow that uses a package from the environment of `hmz` names it in `dependencies` of its `hmz.toml`, or the user sets `HMZ_PYTHON`.

## Outbound Effects Diff

### `protocol/web/effects.yaml`

#### `env`: no Python named to the daemon (unit 30)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of `HMZ_PYTHON` -->

```diff
@@
 env:
   read:
-    - HMZ_PYTHON  # where it is set already, handed on as it is
     - XDG_CONFIG_HOME
     - XDG_DATA_HOME
@@
   write:
     - TMPDIR  # on the daemon it starts
-    - HMZ_PYTHON_FOUND  # where this Python has hmz-flowrt and hmz-drivers and HMZ_PYTHON is not set
     - PATH  # on an ssh host or in a WSL distribution, for the probe, the install and the carrier: ~/.local/bin first
```

## REMOVED Requirements

### Requirement: REQ-WEB-005 Python of a daemon it starts (unit 30)

- **Reason:** The daemon keeps a Python environment of its own for drivers and for flows (REQ-DAEMON-018, REQ-DAEMON-017).
- **Migration:** Nobody has to name a Python. A flow that needs a package names it in `dependencies` of its `hmz.toml`; `HMZ_PYTHON` names a Python of the user's.
