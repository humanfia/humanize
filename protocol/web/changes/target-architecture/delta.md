# Delta: target-architecture (web)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz-web` in place of `hmz web`, with the same options, installed as with `uv tool install hmz-web`. A flow that uses a package from the environment of `hmz` names it in `dependencies` of its `hmz.toml`, or the user sets `HMZ_PYTHON`.

## Inbound Contract Diff

### `protocol/web/openapi.yaml`

#### What `/dial` runs and installs (unit 22)

```diff
         refusing the secret closes with 1008 `<route> did not accept this secret.`; any other
         failure to open closes with 1011 and its reason. An `ssh` route is open once `ssh` runs
-        `hmz` there, before the daemon has answered: where that daemon cannot be started, the
+        `hmz-connector` there, before the daemon has answered: where that daemon cannot be started, the
         WebSocket closes with 1000 and the last line `ssh` said.

         Until the connection is open the server sends text messages
         `{"state": "connecting"|"asking"|"installing"|"up"|"failed", "detail": "<text>"}`.
-        `asking` means no hmz is on the machine of an `ssh` route: the server installs it there on
-        the page's text message `{"install": true}` alone, never after `{"install": false}`, asks
-        so on every such `/dial`, and remembers no answer.
+        `asking` means no program of Humanize is on the machine of an `ssh` route: the server puts
+        those of its release there on the page's text message `{"install": true}` alone, never after
+        `{"install": false}`, asks so on every such `/dial`, and remembers no answer.

         Once open, binary messages carry the plain lines of the daemon's session
```

## Outbound Effects Diff

### `protocol/web/effects.yaml`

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
     - "{tls:ca}"  # to fetch the programs of its release
     - /proc/{pid}/exe  # which programs the daemon or a runner that runs was started from
@@
     - "${XDG_DATA_HOME}{,/hmz}/"
     - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "ssh:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"  # there: the directories they go in, where there are none
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: the programs of its own release, first beside where they are put
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
     - ${HOME}/.local/bin/  # where there is none, for those links
     - ${XDG_RUNTIME_DIR}/hmz/
@@
     - ${TMPDIR}/hmz-{uid}/web-*.html
     - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: those of earlier releases, and what an install that did not end well left
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
   tmpdir: true  # the effective temporary directory, where an ssh control directory may go
```

#### `outbound`: no installer of uv (unit 22)

```diff
     - tcp://{route:host}:{route:port}  # TLS 1.3, the daemon's secret as external PSK
     - ssh://{route:host}:*
-    - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, installing hmz there
-    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
+    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the host of an ssh route or a WSL distribution
     - "https://{proxy:url}"  # to fetch the programs of its release
     - "http://{proxy:url}"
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
     - "{browser}"  # the one Python's webbrowser module chooses
     - ssh
     - wsl.exe
-    - /bin/sh  # on an ssh host: probing it, installing hmz with curl or wget and uv; there, or in a WSL distribution: the carrier of a route
-    # What its own scripts start on the host of an ssh route, and the carrier there or in a WSL distribution:
-    - ${SHELL}  # in that carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
-    - curl  # the install: uv's installer, where that host has no uv
-    - env  # in that carrier: a clean shell, for csh and tcsh
-    - getconf  # the probe: a Mac's own temporary directory; in that carrier: the standard search path, for csh and tcsh
+    - /bin/sh  # on the host of an ssh route or in a WSL distribution: probing it, installing the programs of this release, and the carrier of a route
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

## REMOVED Requirements

### Requirement: REQ-WEB-005 Python of a daemon it starts (unit 30)

- **Reason:** The daemon keeps a Python environment of its own for drivers and for flows (REQ-DAEMON-018, REQ-DAEMON-017).
- **Migration:** Nobody has to name a Python. A flow that needs a package names it in `dependencies` of its `hmz.toml`; `HMZ_PYTHON` names a Python of the user's.
