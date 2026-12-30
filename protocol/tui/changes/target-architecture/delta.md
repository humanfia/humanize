# Delta: target-architecture (tui)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz tui` comes with `hmz`, needs no extra, and never exits `4`. A flow that uses a package from the environment of `hmz` names it in `dependencies` of its `hmz.toml`, or the user sets `HMZ_PYTHON`.

## Inbound Contract Diff

### `protocol/tui/hmz-tui.1.scd`

#### Part of `hmz` (unit 16)

```diff
 The *tui* unit provides the interactive terminal interface launched by *hmz tui*
-(from the *hmz-tui* package). It connects to the daemon target named by *-t*
+(part of the *hmz* package). It connects to the daemon target named by *-t*
 (*local* by default, starting the local daemon on demand) and opens the
 workspace at *-w* (the current working directory by default). Visual layout,
```

#### Exit status 4 (unit 16)

```diff
 	The target daemon could not be reached or started.

-*4*
-	The *hmz-tui* package is not installed.
-
 *130*
 	Interrupted by signal.
```

## Outbound Effects Diff

### `protocol/tui/effects.yaml`

#### Header: `{pid}` (unit 16)

```diff
 # the one the packages of the Python this process runs on are installed in, and {python:stdlib}
 # the one of its standard library.
+# {pid} is the process that a daemon.json or the record of a runner (hosts/*.json) names.
 # The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
 version: 1
```

#### `read`, `create` and `delete`: the programs of its release (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of `${HOME}/.local/bin/` -->

```diff
@@
     - ${XDG_DATA_HOME}/hmz/flowverses/**
     - ${XDG_DATA_HOME}/hmz/flows/**
-    - ${XDG_DATA_HOME}/hmz/programs/*/hmz-daemon
+    - ${XDG_DATA_HOME}/hmz/programs/**
     - ${XDG_RUNTIME_DIR}/hmz/daemon.json
     - ${XDG_RUNTIME_DIR}/hmz/prices.json
@@
     - ${TMPDIR}/hmz-ssh-{uid}/  # the same
     - /tmp/hmz-ssh-{uid}/  # the same
-    - "{tls:ca}"  # by sentry-sdk, for a report
+    - "{tls:ca}"  # by sentry-sdk, for a report; and to fetch the programs of its release
     - ${CLIENT_CERT_FILE}  # the same
     - ${CLIENT_KEY_FILE}
+    - /proc/{pid}/exe  # which programs the daemon or a runner that runs was started from
+    - ${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run
+    - ${TMPDIR}/hmz-{uid}/hosts/*.json
+    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # which programs the login service names
+    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # whether each is a link to the programs of a release, or something of the user's
     - ssh:${XDG_RUNTIME_DIR}/hmz/daemon.json  # on the host of an ssh route, by its probe: whether a daemon runs there
     - ssh:{route:tmp}/hmz-{uid}/daemon.json
@@
     - ${XDG_CONFIG_HOME}/hmz/
     - ${XDG_DATA_HOME}/hmz/
+    - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
+    - ${HOME}/.local/bin/  # where there is none, for those links
     - ${XDG_STATE_HOME}/hmz/
     - ${XDG_RUNTIME_DIR}/hmz/
@@
     - ${TMPDIR}/hmz.*/**
     - ${XDG_DATA_HOME}/hmz/flowverses/**  # a flowverse or a flow removed
+    - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
   tmpdir: true
```

#### `outbound` and `env`: the archive, and the proxy to it (unit 16)

```diff
@@
     - ssh://{route:host}:*  # a route; a probe; an install
     - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, installing hmz there
-    - https://github.com:443/humanfia/humanize/releases/download/*  # fetched by the ssh host, installing hmz there
+    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
     - tcp://{route:host}:{route:port}  # TLS 1.3, the daemon's secret as external PSK
-    - "https://{proxy:url}"  # by sentry-sdk, for a report
+    - "https://{proxy:url}"  # by sentry-sdk, for a report; and to fetch the programs of its release
     - "http://{proxy:url}"
   listen: []
@@
     - VISUAL
     - EDITOR
-    - HTTP_PROXY  # by Python's urllib, for sentry-sdk: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
+    - HTTP_PROXY  # by Python's urllib, for sentry-sdk and to fetch the programs of its release: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
     - HTTPS_PROXY
     - ALL_PROXY
     - NO_PROXY
     - REQUEST_METHOD  # by Python's urllib, beside those
-    - SSL_CERT_FILE  # by sentry-sdk
+    - SSL_CERT_FILE  # by sentry-sdk, and to fetch the programs of its release
     - REQUESTS_CA_BUNDLE  # the same, where SSL_CERT_FILE is not set
     - CLIENT_CERT_FILE  # by sentry-sdk: a certificate of its own to show, and the key of it
```

#### `read`, `create` and `delete` on a machine it provisions (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of the directories themselves -->

```diff
@@
     - ssh:{route:tmp}/hmz-{uid}/daemon.json
     - ssh:{route:tmp}/humanize-{uid}/daemon.json
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # on the host of an ssh route or in a WSL distribution: which programs are there
+    - ssh:/proc/{pid}/exe  # there: which programs the daemon or a runner that runs was started from
+    - ssh:${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # there: which runners run
+    - ssh:{route:tmp}/hmz-{uid}/hosts/*.json
+    - ssh:${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # there: which programs the login service names
+    - ssh:${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
+    - "ssh:${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # there: to which programs such a link leads, where that service names it
   write:
     - ${XDG_CONFIG_HOME}/hmz/settings.toml  # under its lock
@@
     - ${XDG_DATA_HOME}/hmz/
     - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "ssh:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"  # there: the directories they go in, where there are none
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: the programs of its own release, first beside where they are put
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
     - ${HOME}/.local/bin/  # where there is none, for those links
     - ${XDG_STATE_HOME}/hmz/
@@
     - ${XDG_DATA_HOME}/hmz/flowverses/**  # a flowverse or a flow removed
     - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: those of earlier releases, and what an install that did not end well left
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
```

#### `outbound`: no installer of uv (unit 22)

```diff
     - "git+https://{flow:repository}"
     - ssh://{route:host}:*  # a route; a probe; an install
-    - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, installing hmz there
-    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
+    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the host of an ssh route or a WSL distribution
     - tcp://{route:host}:{route:port}  # TLS 1.3, the daemon's secret as external PSK
     - "https://{proxy:url}"  # by sentry-sdk, for a report; and to fetch the programs of its release
```

#### `env`: no install by uv (unit 22)

```diff
     - TMPDIR  # on the daemon it starts
     - HMZ_PYTHON_FOUND  # where this Python has hmz-flowrt and hmz-drivers and HMZ_PYTHON is not set
-    - UV_NO_MODIFY_PATH  # on the install of hmz on an ssh host
-    - PATH  # on an ssh host, for its probe and an install there: ~/.local/bin and ~/.cargo/bin first
+    - PATH  # on an ssh host or in a WSL distribution, for the probe, the install and the carrier: ~/.local/bin first

 subprocess:
```

#### `exec`: programs alone on the machine there (unit 22)

```diff
   exec:
     - hmz-daemon  # this machine's daemon, where none is present
-    - hmz-connector  # a `p2p` route; and `--version`
+    - hmz-connector  # a `p2p` route; `--version`; and on the host of an ssh route or in a WSL distribution: the probe, and the carrier
     - "{harness:sign-in}"  # making an account by a way that runs a command
     - ssh
     - wsl.exe
-    - /bin/sh  # on an ssh host: probing it, installing hmz with curl or wget and uv; there, or in a WSL distribution: the carrier of a route
+    - /bin/sh  # on the host of an ssh route or in a WSL distribution: probing it, installing the programs of this release, and the carrier of a route
     - git
     - ${VISUAL}
     - ${EDITOR}
     - vi
-    # What its own scripts start on the host of an ssh route, and the carrier there or in a WSL distribution:
-    - ${SHELL}  # in that carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
-    - curl  # the install: uv's installer, where that host has no uv
-    - env  # in that carrier: a clean shell, for csh and tcsh
-    - getconf  # the probe: a Mac's own temporary directory; in that carrier: the standard search path, for csh and tcsh
+    # What its own scripts start on the host of an ssh route or in a WSL distribution: the probe, the install of the programs of this release, and the carrier of a route:
+    - ${SHELL}  # the carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
+    - cat  # the install: an archive sent over the channel, where that host cannot fetch one
+    - chmod  # the install
+    - curl  # the install: the archive
+    - env  # the carrier: a clean shell, for csh and tcsh
+    - getconf  # the probe: a Mac's own temporary directory; the carrier: the standard search path, for csh and tcsh
+    - gzip  # the install: started by tar
     - head  # the probe
-    - hmz  # the probe: which version is there, and whether it has a connector; the install: whether the new one has, and `hmz update --programs`; in that carrier: `hmz connector stdio`
+    - hmz  # the probe: whether an earlier release alone is there; the carrier: `hmz connector stdio` of such a release
     - id  # the probe: who the user is there
-    - mktemp  # in that carrier: a private file, for csh and tcsh
-    - ps  # the probe: whether the daemon it found still runs
-    - rm  # in that carrier: that file
+    - ls  # the probe, and removing the programs of earlier releases
+    - mkdir  # the install: the programs directory
+    - mktemp  # the install: a directory to unpack in; the carrier: a private file, for csh and tcsh
+    - mv  # the install: that directory, put in its place whole
+    - ps  # the probe: whether the daemon it found still runs; there and here, what it was started from where there is no /proc
+    - readlink  # the probe: what the daemon there was started from
+    - rm  # the install: what is left of it, and the programs of earlier releases; the carrier: that file
     - sed  # the probe
-    - sh  # the probe and the install, by this name; and uv's installer, piped to it
+    - sh  # the probe and the install, by this name
+    - sha256sum  # the install: whether the archive is the release's
+    - shasum  # the same, on a Mac
     - tail  # the probe
-    - uv  # the install: `uv tool install`, and `uv tool uninstall` for a release too old to be reached
-    - wget  # the install: the same installer, where that host has no curl
+    - tar  # the install: the archive unpacked
+    - uname  # the probe: which build that machine takes
+    - wget  # the install: the archive, where that host has no curl
   ipc:
     - unix://${XDG_RUNTIME_DIR}/hmz/daemon.sock
```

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

## ADDED Requirements

### Requirement: REQ-TUI-007 Daemons through the SDK alone (unit 11)

The TUI SHALL dial, start, provision and register daemons through the public members of `hmz.sdk` alone.

#### Scenario: An SDK that reaches nothing
- **GIVEN** an `hmz.sdk` whose ways to a daemon raise `OSError`, and a running daemon
- **WHEN** `hmz tui` is started
- **THEN** it opens no connection to that daemon and exits with status `3`

## MODIFIED Requirements

### Requirement: REQ-TUI-001 Target and workspace attachment on launch (unit 16)

WHEN `hmz tui` starts with `-t <target>` and `-w <dir>`, the TUI SHALL connect to the specified daemon target (starting the local daemon on demand for `local`) and open the specified workspace without starting an epic.

#### Scenario: Launching TUI against local daemon
- **GIVEN** `hmz` installed with no extra, and a workspace directory that exists
- **WHEN** `hmz tui -w <dir>` is invoked and later closed by the user
- **THEN** the TUI attaches to the local daemon for `<dir>`, starts no epic on its own, and exits with status `0`

## REMOVED Requirements

### Requirement: REQ-TUI-003 Python of a daemon it starts (unit 30)

- **Reason:** The daemon keeps a Python environment of its own for drivers and for flows (REQ-DAEMON-018, REQ-DAEMON-017).
- **Migration:** Nobody has to name a Python. A flow that needs a package names it in `dependencies` of its `hmz.toml`; `HMZ_PYTHON` names a Python of the user's.
