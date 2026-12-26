# How the SDK starts the Rust daemon

Nothing here is in force. Each proposal can be taken or refused by itself, and they are in the
order of their weight. Code is named by its path under `packages/hmz-sdk-python/src/hmz/sdk`.

## Compatibility

- **Level:** `additive`
- **Migration:** None.

## Proposals

### S1 The daemon it starts is told which Python to use

- **What:** Where the SDK starts this machine's daemon, it hands it, in `HMZ_PYTHON`, the Python the SDK itself runs on, which has the drivers installed beside it.
- **Where:** `_internal/reach/local.py:560-571` does not do so yet; the command line does (`hmz-cli/src/hmz/cli/__init__.py:614-624`). The code is still to be written.
- **Python daemon:** It ran on that Python itself.
- **If refused:** After `pip install --user`, a daemon first started by the SDK finds no Python, and refuses every flow written in Python and every built-in agent, to all its clients, until it is started again another way.
- **Advice:** Take it.

### S2 It starts `hmz-daemon` and `hmz-connector`

- **What:** The daemon is a program of its own now, `hmz-daemon`, and a route of kind `p2p` goes through the program `hmz-connector`.
- **Where:** `_internal/reach/local.py:560-561`; `_internal/reach/daemons.py:997-1002`; `_internal/reach/connector.py:92-93`, for its version. The manifest lists neither, only the Python that ran the old daemon.
- **Python daemon:** The daemon ran as `python -m`; `hmz-connector` was started as it is now, undeclared.
- **If refused:** The SDK can start no daemon at all, and reach none by a `p2p` route.
- **Advice:** Take it.

## Inbound Contract Diff

None.

## Outbound Effects Diff

`env.read` and `env.write`:

```diff
 S1, in `env.read`
+    - HMZ_PYTHON  # where it is set already, handed on as it is
 S1, in `env.write`
+    - HMZ_PYTHON  # on the daemon it starts, where that daemon is installed beside this Python and nothing set it
```

`subprocess.exec` and `subprocess.ipc`:

```diff
 S2, in `subprocess.exec`
-    - "{python}"  # this machine's daemon, where none is present; a sign-in's supervisor
+    - hmz-daemon  # this machine's daemon, where none is present
+    - hmz-connector  # a `p2p` route; and `--version`
 S2, in `subprocess.ipc`
-    - "stdio://{ssh,wsl.exe}"  # destination login and connect: protocol/daemon/effects.yaml
+    - "stdio://{ssh,wsl.exe,hmz-connector}"  # destination login and connect: protocol/daemon/effects.yaml; and a `p2p` route
```

## ADDED Requirements

### Requirement: REQ-SDK-007 Python of a daemon it starts

WHEN the SDK starts this machine's daemon, installed with the Python that the SDK runs on, and `HMZ_PYTHON` is not set, the SDK SHALL start it with `HMZ_PYTHON` naming that Python.

#### Scenario: Installed for one user
- **GIVEN** `hmz-daemon` and the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** a program connects to the local daemon through the SDK
- **THEN** a flow of format 0 can be run through that daemon

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** a program connects to the local daemon through the SDK
- **THEN** that daemon has `HMZ_PYTHON` as the user set it
