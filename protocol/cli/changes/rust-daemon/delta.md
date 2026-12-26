# What the command line does that the contract does not say

Nothing here is in force. Each proposal can be taken or refused by itself, and they are in the
order of their weight. Code is named by its path under `packages/hmz-cli/src/hmz/cli`.

## Compatibility

- **Level:** `additive`
- **Migration:** None.

## Proposals

### L1 It starts `hmz-daemon`

- **What:** The daemon is a program of its own now, `hmz-daemon`, which `hmz serve`, `hmz ctl` and any command that needs a daemon start.
- **Where:** `serve.py:252-267`; `ctl.py:56`; `_internal/reach/local.py:560`. The manifest lists only the Python that ran the old daemon.
- **Python daemon:** The daemon ran as `python -m`.
- **If refused:** The command line can start no daemon at all.
- **Advice:** Take it.

### L2 The daemon it starts is told which Python to use

- **What:** Where `HMZ_PYTHON` is not set, the daemon and the connectors are told in it which Python the command line runs on. The manifest lists that it is written, not that it is read first.
- **Where:** `__init__.py:614-624`; `serve.py:240`; `connector.py:109`.
- **Python daemon:** It ran on that Python itself.
- **If refused:** Either a Python the user chose is overridden, or, after `pip install --user`, the daemon finds none and refuses every flow written in Python and every built-in agent.
- **Advice:** Take it.

### L3 Connectors end with the `hmz serve` that started them

- **What:** On Linux the kernel is asked to end a connector as soon as its `hmz serve` is gone, however that ended.
- **Where:** `serve.py:101-109`.
- **Python daemon:** No. A connector was left behind.
- **If refused:** After `hmz serve` is killed, its connector keeps the port, and the next `hmz serve` cannot listen.
- **Advice:** Take it.

### L4 Whose login shell is asked

- **What:** hmz-serve(1) says `hmz serve` finds the environment of the user's login shell for the daemon and its connectors. It is the daemon it starts that does, for itself; the connectors have the environment of `hmz serve`.
- **Where:** `hmz-serve.1.scd:42-46,82-83`; `hmz-daemon/src/reach/login.rs`.
- **Python daemon:** `hmz serve` was the daemon then.
- **If refused:** Nothing breaks; the page stays inexact.

Not asked for: an install from PyPI has no `hmz-connector`, as before, so `hmz connector` and `p2p` routes say where to get it and exit with 4. To ship it with the package is a decision about the product, and this migration does not need it.

## Inbound Contract Diff

L4, `hmz-serve.1.scd`:

```diff
-Without a terminal, *hmz serve* resolves the caller's login shell environment
-(including *PATH*) for the controller and its children, dropping empty and
-relative *PATH* entries and preserving explicit XDG storage variables (and
-unsets).
+Without a terminal, the controller that *hmz serve* starts resolves the caller's
+login shell environment (including *PATH*) for itself and its children, dropping
+empty and relative *PATH* entries and preserving explicit XDG storage variables
+(and unsets): see *hmz-daemon*(1). Connectors keep the environment of *hmz serve*.
```

```diff
 *SHELL*, *PATH*, *UV_TOOL_BIN_DIR*
-	Used to resolve the login shell environment when started without a terminal.
+	Used by the controller to resolve the login shell environment when started
+	without a terminal.
```

## Outbound Effects Diff

`env.read`:

```diff
 L2
+    - HMZ_PYTHON  # where it is set already, handed on as it is
```

`subprocess.exec`:

```diff
 L1
-    - "{python}"  # starting local controller on demand, supervising connectors via `hmz serve`, and `hmz update`
+    - "{python}"  # `hmz update`; and, on Linux, what a connector of `hmz serve` is started through, so that it ends with it
+    - hmz-daemon  # the local controller, on demand, by `hmz ctl` and by `hmz serve`
```

`subprocess.ipc`:

```diff
 L3
-    - signal://SIGTERM  # stopping supervised processes or ssh carriers
+    - signal://SIGTERM  # stopping supervised processes or ssh carriers; and, on Linux, by the kernel to a connector whose `hmz serve` is gone
```

## ADDED Requirements

### Requirement: REQ-CLI-011 Python of a daemon it starts

WHEN a command starts this machine's daemon, installed with the Python that the command runs on, and `HMZ_PYTHON` is not set, the CLI SHALL start it with `HMZ_PYTHON` naming that Python.

#### Scenario: Installed for one user
- **GIVEN** `hmz-daemon` and the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** `hmz run` is given a flow of format 0
- **THEN** the flow runs

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** a command starts the daemon
- **THEN** that daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-CLI-012 Connectors end with hmz serve

WHERE the system is Linux, the connectors that `hmz serve` started SHALL end when that `hmz serve` ends, by whatever cause.

#### Scenario: hmz serve is killed
- **GIVEN** `hmz serve` with a `tcp` connector listening on a port
- **WHEN** `hmz serve` is sent `SIGKILL`
- **THEN** the connector ends, and another `hmz serve` can listen on that port
