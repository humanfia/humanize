# Delta: target-architecture (desktop)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** The app no longer installs `uv` or `hmz` on a machine: it puts `hmz-daemon`, `hmz-connector` and `coganchor` there. Who wants the command `hmz` there as well installs it, as with `uv tool install hmz`.

## Inbound Contract Diff

### `protocol/desktop/behavior.md`

#### Purpose (unit 22)

```diff
 ## Purpose

-Host Humanize Desktop (`hmz-desktop`) on macOS and Windows, bridging the embedded `hmz-web` frontend to local, SSH, and WSL daemons through `hmz connector stdio` pipes and enforcing single-instance handoff on macOS while keeping window chrome and visual UI inside the black box.
+Host Humanize Desktop (`hmz-desktop`) on macOS and Windows, bridging the embedded `hmz-web` frontend to local, SSH, and WSL daemons through `hmz-connector stdio` pipes and enforcing single-instance handoff on macOS while keeping window chrome and visual UI inside the black box.

 ## Out of Scope
```

### `protocol/desktop/hmz-desktop.1.scd`

#### The program it starts (unit 22)

```diff
 Humanize Desktop (*hmz-desktop*) is the native macOS and Windows desktop shell
 that hosts the *hmz-web* frontend and bridges daemon sessions by spawning
-*hmz connector stdio* (locally, over SSH, or inside WSL). Visual layout,
+*hmz-connector stdio* (locally, over SSH, or inside WSL). Visual layout,
 window chrome, menus, and copy are inside the black box and are not part of
 the external protocol.
```

#### The login environment (unit 22)

```diff
 # ENVIRONMENT

-*SHELL*, *HOME*, *PATH*, *UV_TOOL_BIN_DIR*
-	Used on macOS to query the user's login environment and locate *hmz*
-	and *uv*.
+*SHELL*, *HOME*, *PATH*, *XDG_DATA_HOME*
+	Used on macOS to query the user's login environment, which
+	*hmz-connector* is found and run in.

 *APPDATA*, *LOCALAPPDATA*, *PROGRAMDATA*, *TMPDIR*, *TEMP*
```

## Outbound Effects Diff

### `protocol/desktop/effects.yaml`

#### Header (unit 22)

```diff
 # ${NAME} is an environment variable, read from the app's own environment or, where marked, the
 # login environment its login shell gives. {source:name} is a value known only at run time:
-# {route:...} a route the page opens a pipe over, {arch} WSL's architecture.
+# {route:...} a route the page opens a pipe over, {pid} the process that
+# a daemon.json or the record of a runner (hosts/*.json) names.
 # The data directory is ~/Library/Application Support/ai.humanfia.hmz on macOS and
 # ${APPDATA}\ai.humanfia.hmz on Windows; the log directory ~/Library/Logs/ai.humanfia.hmz and
 # ${LOCALAPPDATA}\ai.humanfia.hmz\logs.
-# The connections of a `tcp` or `p2p` pipe are opened by the `hmz` the app runs for it: protocol/cli/effects.yaml.
+# The connections of a `tcp` or `p2p` pipe are opened by the `hmz-connector` the app runs for it: protocol/connector/effects.yaml.
 version: 1
 unit: desktop
```

#### `read`, `write`, `create` and `delete`: programs, and no uv (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of the directories themselves -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the reads of the links, of `daemon.json`, `hosts/*.json` and `/proc`, and of the login service -->

```diff
@@
     - ${ProgramData}\ai.humanfia.hmz\logo.png
     - "{file:hmzepic}"  # a .hmzepic opened with the app
-    - wsl:${HOME}/.local/share/uv/tools/hmz/uv-receipt.toml
+    - ${XDG_DATA_HOME}/hmz/programs/**  # macOS
+    - wsl:${XDG_DATA_HOME}/hmz/programs/**
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**
+    - wsl:/proc/{pid}/exe  # which programs the daemon or a runner that runs there was started from
+    - ssh:/proc/{pid}/exe
+    - ${XDG_RUNTIME_DIR}/hmz/{daemon.json,hosts/*.json}  # macOS: which daemon and which runners run
+    - ${TMPDIR}/hmz-{uid}/{daemon.json,hosts/*.json}
+    - wsl:${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run there
+    - wsl:${TMPDIR}/hmz-{uid}/hosts/*.json
+    - ssh:${XDG_RUNTIME_DIR}/hmz/hosts/*.json
+    - ssh:${TMPDIR}/hmz-{uid}/hosts/*.json
+    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist  # macOS: which programs the login service names
+    - wsl:${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service
+    - ssh:${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service
+    - ssh:${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # macOS: to which programs such a link leads, where that service names it
+    - "wsl:${HOME}/.local/bin/{hmz-daemon,hmz-connector}"
+    - "ssh:${HOME}/.local/bin/{hmz-daemon,hmz-connector}"
     - wsl:${XDG_RUNTIME_DIR}/hmz/daemon.json
     - wsl:${TMPDIR}/hmz-{uid}/daemon.json
@@
     - ${ProgramData}\ai.humanfia.hmz\logo.png
     - "{webview:data}/**"  # the web view's data stores
-    - wsl:${HOME}/.local/bin/uv
   create:
     - ${HOME}/Library/Application Support/ai.humanfia.hmz/
@@
     - ${TMPDIR}/tauri_updated_app*
     - ${TEMP}\*  # an update's installer, Windows
-    - wsl:${HOME}/.local/bin/uv
+    - ${XDG_DATA_HOME}/hmz/programs/**  # macOS: the programs of its release, first beside where they are put
+    - wsl:${XDG_DATA_HOME}/hmz/programs/**
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**
+    - "${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"  # macOS: the directories they go in, where there are none
+    - "wsl:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"
+    - "ssh:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"
   delete:
     - /tmp/ai_humanfia_hmz_si.sock
     - ${TMPDIR}/tauri_current_app*
     - ${TMPDIR}/tauri_updated_app*
+    - ${XDG_DATA_HOME}/hmz/programs/**  # macOS: those of earlier releases, and what an install that did not end well left
+    - wsl:${XDG_DATA_HOME}/hmz/programs/**
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**
   tmpdir: true
```

#### `outbound`: the archive alone (unit 22)

```diff
   outbound:
     - https://api.github.com:443/repos/humanfia/humanize/releases?per_page=30
-    - https://github.com:443/humanfia/humanize/releases/download/*  # latest.json and the update it names, and where GitHub redirects them; also fetched in WSL and by the ssh host, installing hmz there
-    - https://github.com:443/astral-sh/uv/releases/download/0.13.17/uv-{arch}-unknown-linux-gnu.tar.gz
+    - https://github.com:443/humanfia/humanize/releases/download/*  # latest.json and the update it names, the programs of its release, and where GitHub redirects them; also fetched in WSL and by the ssh host
     - ssh://{route:host}:*  # through `ssh`
-    - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, installing hmz there
   listen:
     - unix:///tmp/ai_humanfia_hmz_si.sock  # macOS: a second copy hands over to the first
```

#### `env` (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `XDG_CONFIG_HOME` -->

```diff
@@
     - HOME  # the login environment
     - PATH  # the login environment
-    - UV_TOOL_BIN_DIR  # the login environment
+    - XDG_DATA_HOME  # the login environment; and in WSL and on an ssh host, where the programs go
+    - XDG_CONFIG_HOME  # in WSL and on an ssh host, where the login service there is looked for
     - PROGRAMDATA
     - APPDATA
@@
     - TMP  # the same
     - XDG_RUNTIME_DIR  # in WSL and on an ssh host, where the daemon there is looked for
-    - HTTPS_PROXY  # the login environment, or `https_proxy`: what uv is downloaded through
+    - HTTPS_PROXY  # the login environment, or `https_proxy`: what the programs are downloaded through
     - ALL_PROXY  # the same, or `all_proxy`, where neither of those is set
   write:
     - WSL_UTF8  # on `wsl.exe` asked whether WSL is there
-    - UV_NO_MODIFY_PATH  # on the script installing hmz on an ssh host
-    - PATH  # $HOME/.local/bin and $HOME/.cargo/bin in front, on that script
+    - PATH  # $HOME/.local/bin in front, on its scripts in WSL and on an ssh host

 subprocess:
```

#### `exec` and `ipc`: `hmz-connector`, and no uv (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the `hmz` line of `exec` -->

```diff
 subprocess:
   exec:
-    - ${SHELL}  # -ilc once per launch; -lc for `hmz daemon connect --stdio`
+    - ${SHELL}  # -ilc once per launch; -lc for `hmz-connector stdio`
     - /bin/sh  # the app's own scripts, here and in WSL; and the shell of a user whose SHELL is not set
     - wsl.exe
     - /usr/bin/env  # `env -i`, in WSL
-    - hmz  # in WSL, and on the host of an ssh route, the install: `hmz update --programs`
-    - uv
+    - hmz-connector  # here, in WSL and on the host of an ssh route: `--version`, and `stdio`
     - ssh
     - /usr/bin/open
     - "{update:installer}"  # Windows
-    # What those scripts start, in WSL and on the host of an ssh route:
-    - cat  # in WSL: a downloaded uv written, the record of a daemon and the receipt of `uv tool` read
-    - chmod  # in WSL: that uv
-    - curl  # on the host of an ssh route, the install: uv's installer, where that host has no uv
-    - dirname  # in WSL: where that receipt is
+    # What those scripts start, here, in WSL and on the host of an ssh route:
+    - cat  # the install: an archive sent over the channel, where that machine cannot fetch one; in WSL: the record of a daemon read
+    - chmod  # the install
+    - curl  # the install: the archive
     - env  # `env -0`, by the login shell asked for its environment once per launch
-    - getconf  # on the host of an ssh route, the probe: a Mac's own temporary directory
-    - head  # on the host of an ssh route, the probe
-    - id  # in WSL, and on the host of an ssh route: who the user is there
-    - mkdir  # in WSL: where that uv goes
-    - mktemp  # in WSL: a file for what uv says
-    - mv  # in WSL: that uv, put in its place
-    - ps  # on the host of an ssh route, the probe: whether the daemon it found still runs
-    - readlink  # in WSL: where `hmz` leads
-    - rm  # in WSL: that file, and a uv half written
-    - sed  # on the host of an ssh route, the probe
-    - sh  # on the host of an ssh route: the probe and the install, by this name; and uv's installer, piped to it
-    - sha256sum  # in WSL: whether that uv is the one meant
-    - sleep  # in WSL: 3 s for uv to stop in, as the app quits
-    - tail  # in WSL: what uv says, as it says it; on the host of an ssh route, the probe
-    - wget  # on the host of an ssh route, the install: the same installer, where that host has no curl
+    - getconf  # the probe: a Mac's own temporary directory
+    - gzip  # the install: started by tar
+    - head  # the probe
+    - hmz  # the probe: whether an earlier release alone is there; the carrier: `hmz connector stdio` of such a release
+    - id  # the probe: who the user is there
+    - ls  # the probe, and removing the programs of earlier releases
+    - mkdir  # the install: the programs directory
+    - mktemp  # the install: a directory to unpack in
+    - mv  # the install: that directory, put in its place whole
+    - ps  # the probe: whether the daemon it found still runs, and what it was started from where there is no /proc
+    - readlink  # the probe: what the daemon there was started from
+    - rm  # the install: what is left of it, and the programs of earlier releases
+    - sed  # the probe
+    - sh  # the probe and the install, by this name
+    - sha256sum  # the install: whether the archive is the release's
+    - shasum  # the same, on a Mac
+    - tail  # the probe
+    - tar  # the install: the archive unpacked
+    - uname  # the probe: which build that machine takes
+    - wget  # the install: the archive, where that machine has no curl
   ipc:
-    - stdio://hmz  # `hmz daemon connect --stdio [--route <route>]`
+    - stdio://hmz-connector  # `hmz-connector stdio [--route <route>]`
     - "stdio://{ssh,wsl.exe}"
```

## ADDED Requirements

### Requirement: REQ-DESKTOP-003 Programs of its release (unit 22)

WHEN a released app is to open a pipe on this Mac, in WSL or, once the user agreed, on the host of an SSH route, and finds no `hmz-connector` of its version there, the desktop shell SHALL put the programs of its version into `${XDG_DATA_HOME}/hmz/programs/<version>/` of that machine.

#### Scenario: WSL with neither Python nor uv
- **GIVEN** a WSL distribution without Python, uv or any program of Humanize
- **WHEN** the released app opens a pipe there
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory
- **AND** neither uv nor a Python package was installed

#### Scenario: Epics that another version runs
- **GIVEN** a daemon of another version in WSL with an epic going on
- **WHEN** the app puts its programs there
- **THEN** that daemon and its programs stay, and the epic goes on

#### Scenario: The user declines
- **GIVEN** the host of an SSH route without any program of Humanize
- **WHEN** the user declines the install
- **THEN** nothing is written on that host

### Requirement: REQ-DESKTOP-004 An archive that is not the release's (unit 22)

IF the SHA-256 of an archive of programs is not the one the app was built with, THEN the desktop shell SHALL unpack nothing of it and leave the programs directory of that machine as it was.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** the app puts its programs in WSL
- **THEN** no directory of that version exists there, and the app says that the install failed

## MODIFIED Requirements

### Requirement: REQ-DESKTOP-002 Stdio pipe bridging to daemons (unit 22)

WHEN the desktop frontend opens a daemon connection, the desktop shell SHALL spawn `hmz-connector stdio` (directly, over SSH, or inside WSL) and relay NDJSON frames over the Tauri pipe IPC channel until closed.

#### Scenario: Opening and closing a local daemon pipe
- **GIVEN** the programs of the app's release on this machine, and no `hmz` on `PATH`
- **WHEN** the frontend opens a pipe to the local daemon and later closes it
- **THEN** the desktop shell spawns `hmz-connector stdio`, relays frames bidirectionally, and terminates the child process on close
