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

### S3 Helpers of `hmz` that are gone

- **What:** `effects.yaml` stops listing what `hmz.scratch()`, `hmz.former_homes()` and `hmz.cache()` do, and names the machine directory without `hmz.machine()`. The functions were removed in #1539, and `hmz/__init__.pyi` is empty.
- **Where:** `protocol/sdk/effects.yaml`. The SDK looks for the machine directory by a function of its own (`_internal/places.py`), so those lines stay.
- **Python daemon:** It did not have them any more either.
- **If refused:** The manifest allows the SDK more than it does, and refers to functions that are not there.
- **Advice:** Take it, with F4 of the flow's proposals.

## Inbound Contract Diff

None.

## Outbound Effects Diff

Header comments:

```diff
 S3
-# member or a function of `hmz`, {arg:at:ancestor} each directory above the one it passes
-# `hmz.scratch`, {flow:dir} the directory of a flow it passes or names, {route:...} a route of a
+# member, {flow:dir} the directory of a flow it passes or names, {route:...} a route of a
```

`filesystem` and `env.read`:

```diff
 S3, `filesystem.read`
-    - ${XDG_RUNTIME_DIR}/  # `hmz.machine()` and `hmz.location_environment()`: whether it is a directory of this user's
+    - ${XDG_RUNTIME_DIR}/  # whether it is a directory of this user's, as the machine directory is looked for
-    - ${XDG_RUNTIME_DIR}/hmz/  # `hmz.machine()`: whether the machine directory is a directory of this user's that nobody else can write
+    - ${XDG_RUNTIME_DIR}/hmz/  # whether the machine directory is a directory of this user's that nobody else can write
-    - "{arg:at}/"  # `hmz.scratch(at)`: whether it is there already
 S3, `filesystem.create`
-    - ${TMPDIR}/hmz.*/  # a directory `hmz.scratch()` makes, which its caller removes
-    - "{arg:at}/"  # `hmz.scratch(at)`: `at`, of mode 0700, where it is not there
-    - "{arg:at:ancestor}/"  # each directory missing above it, of the default mode, as mkdir -p makes them
-    - "{arg:at}/hmz.*/"  # `hmz.scratch(at)`, of mode 0700, in `at`
 S3, `env.read`
-    - HUMANIZE_HOME  # `hmz.former_homes()` and `hmz.location_environment()`
-    - XDG_CACHE_HOME
```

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
