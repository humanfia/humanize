# Delta: target-architecture (web)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz-web` in place of `hmz web`, with the same options, installed as with `uv tool install hmz-web`. A flow that uses a package from the environment of `hmz` names it in `dependencies` of its `hmz.toml`, or the user sets `HMZ_PYTHON`.

## Inbound Contract Diff

### `protocol/web/hmz-web.1.scd`

#### ADDED, from the page of `hmz web` (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "Before anything else, it sets its core size limit as *hmz*(1) does." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: exit status 4 is removed ("The *hmz-web* package is not installed."): it cannot be -->

A copy of `protocol/cli/hmz-web.1.scd`, which stays until unit 16 takes `hmz web` away, with these changes.

```diff
@@
 # SYNOPSIS

-*hmz web* [*--host* _ADDR_] [*--port* _PORT_] [*--origin* _ORIGIN_]
+*hmz-web* [*--host* _ADDR_] [*--port* _PORT_] [*--origin* _ORIGIN_]
 \[*--allow-host* _HOST_] [*--no-open*] [*--attached*] [*-w* _DIR_]
 \[*-t* *local*] [*--no-color*] [*-q* | *-v*]
@@
 # DESCRIPTION

-*hmz web* serves the web interface of *hmz* from its own HTTP/WebSocket bridge
+*hmz-web* serves the web interface of *hmz* from its own HTTP/WebSocket bridge
 process until stopped, offering *-w*/*--workspace* (the current directory by
 default) first for a new epic. It reaches this machine's controller, starting
@@
 other machines are added in the page.

-*hmz web* is provided by the *hmz-web* package (installed via the *web* extra).
-Where *hmz-web* is not installed, *hmz web* writes an actionable install hint
-(such as *uv tool install 'hmz[web]'*) to standard error and exits 4 before
-contacting any controller.
+*hmz-web* is a program of its own, installed from the package of that name (such
+as with *uv tool install hmz-web*), and needs no *hmz*.
+
+Before anything else, it sets its core size limit as *hmz*(1) does.

 By default (when *--host* is omitted), it listens on *127.0.0.1* and, where
@@
 Whenever *--host* names a non-loopback address, or *--allow-host* or *--origin*
-is given, *hmz web* writes a prominent security warning to standard error
+is given, *hmz-web* writes a prominent security warning to standard error
 stating that exposing the server beyond loopback or behind a reverse proxy is
 at the operator's own risk and that securing access is the operator's
@@
 *--port* _PORT_
 	The port to listen on, 0 to 65535; 0 is any free port. Default: the port
-	the last *hmz web* listened on, or any free port where that one cannot
+	the last *hmz-web* listened on, or any free port where that one cannot
 	be bound.
@@
 *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
-	As every command takes them (see *hmz*(1)).
+	As the commands of *hmz* take them (see *hmz*(1)).

 *-h*, *--help*
@@
 	This machine's controller could not be reached or started.

-*4*
-	The *hmz-web* package is not installed.
-
 *130*
 	Interrupted.
@@
 _STATE_/web-port
-	The port the last *hmz web* listened on.
+	The port the last *hmz-web* listened on.

 _MDIR_/web-_PORT_.html
@@
-hmz web --port 8080 --origin https://hmz.example.com --no-open
+hmz-web --port 8080 --origin https://hmz.example.com --no-open
@@
-hmz web --host 0.0.0.0 --port 8080 --allow-host hmz.example.com --no-open
+hmz-web --host 0.0.0.0 --port 8080 --allow-host hmz.example.com --no-open
```

#### The programs of its release (unit 16)

```diff
@@
 *hmz-web* is a program of its own, installed from the package of that name (such
-as with *uv tool install hmz-web*), and needs no *hmz*.
+as with *uv tool install hmz-web*), and needs no *hmz*. Where there is no
+*hmz-daemon* of its release, it fetches the programs of that release as
+*hmz update --programs* does.

 Before anything else, it sets its core size limit as *hmz*(1) does.
@@
 *3*
-	This machine's controller could not be reached or started.
+	This machine's controller could not be reached or started, as where there is
+	no *hmz-daemon* of this release and it could not be fetched.

 *130*
@@
 	The page a browser is opened on while serving.

+_DATA_/programs/_VERSION_/
+	The programs of its release.
+
 # EXAMPLES
```

### `protocol/web/behavior.md`

#### Purpose (unit 9)

```diff
 ## Purpose

-Serve the `hmz web` local HTTP and WebSocket interface specified in `protocol/web/openapi.yaml`, enforcing loopback origin checks, optional `Host` allowlists, per-start session key authentication, and strict Content-Security-Policy headers.
+Serve the `hmz-web` local HTTP and WebSocket interface specified in `protocol/web/openapi.yaml`, enforcing loopback origin checks, optional `Host` allowlists, per-start session key authentication, and strict Content-Security-Policy headers.

 ## Out of Scope
```

### `protocol/web/openapi.yaml`

#### The name of the program (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->

The refusals that are served change with it. `.github/scripts/protocol_versions.py` finds the version by the title, so it changes in the same commit.

```diff
@@
 openapi: 3.1.0
 info:
-  title: hmz web
+  title: hmz-web
   version: 4.16.0
-  summary: The HTTP server `hmz web` runs for its page.
+  summary: The HTTP server `hmz-web` runs for its page.
   description: |
     By default the server listens on `127.0.0.1` and, where the machine has IPv6, on `::1`, on
@@
     Every request is checked in this order, the first failed check answering its refusal:
     1. when bound to loopback (the default, or a loopback `--host`), a connection not from a
-       loopback address: 403 `Open the address hmz web printed, on the machine it runs on.`;
+       loopback address: 403 `Open the address hmz-web printed, on the machine it runs on.`;
     2. when `--allow-host` is given, a `Host` header that does not match an allowed host: 403
-       `This Host header is not allowed by hmz web.`;
+       `This Host header is not allowed by hmz-web.`;
     3. `GET /?key=`: 303 or 403, as that operation states;
     4. `/here`, `/rpc`, `/dial`, and `/artifacts/{name}/{digest}` alone: security scheme `admission`, 401 or 403;
@@
             application/json; charset=utf-8:
               schema: { $ref: "#/components/schemas/Refusal" }
-              example: { error: "That key is not this server's: open the address hmz web printed." }
+              example: { error: "That key is not this server's: open the address hmz-web printed." }
         default: { $ref: "#/components/responses/Refused" }
   /here:
@@
       description: |
         The cookie `GET /?key=` sets, `<port>` the server's port; without it, 401
-        `Open the address hmz web printed to let this browser in.` The request MUST also come from
+        `Open the address hmz-web printed to let this browser in.` The request MUST also come from
         the page, else 403 `Use this server's own page to make this request.`: it carries
         `Sec-Fetch-Site: same-origin`; or, without `Sec-Fetch-Site`, no `Origin`, or an `Origin`
-        that is the origin given to `hmz web --origin`, or whose scheme is `http` or `https` and
-        whose host and port match an entry of `hmz web --allow-host` or those of `Host`, an absent
+        that is the origin given to `hmz-web --origin`, or whose scheme is `http` or `https` and
+        whose host and port match an entry of `hmz-web --allow-host` or those of `Host`, an absent
         port being the scheme's default. No other header is read for the origin or the host.
   parameters:
@@
         application/json; charset=utf-8:
           schema: { $ref: "#/components/schemas/Refusal" }
-          example: { error: Open the address hmz web printed to let this browser in. }
+          example: { error: Open the address hmz-web printed to let this browser in. }
     NotFromThePage:
       description: Not made by the server's own page.
```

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

#### Header: the name of the program (unit 9)

```diff
 # ($HOME/.config, $HOME/.local/share, $HOME/.local/state, $HOME/.cache; /tmp) where unset.
 # {source:name} is a value known only at run time: {settings:<key>} a key of settings.toml,
-# {route:...} a route the page dials, {arg:...} what `hmz web` is given.
+# {route:...} a route the page dials, {arg:...} what `hmz-web` is given.
 # Dialling a route: {route:tmp} each temporary directory the host of an ssh route may name
 # (TMPDIR, TEMP, TMP, macOS's DARWIN_USER_TEMP_DIR, /tmp, /var/tmp). A p2p route is dialled by
```

#### Header: `{proxy:url}`, `{tls:ca}` and `{pid}` (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `{proxy:url}` and `{tls:ca}` -->

```diff
 # (TMPDIR, TEMP, TMP, macOS's DARWIN_USER_TEMP_DIR, /tmp, /var/tmp). A p2p route is dialled by
 # hmz-connector, whose effects are in protocol/connector/effects.yaml.
+# {proxy:url} is the proxy a proxy variable or, on macOS, the system's settings name; {tls:ca}
+# certifi's certificates, or those SSL_CERT_FILE or REQUESTS_CA_BUNDLE names.
 # {python:hmz} is each directory Humanize's own Python packages are imported from, {python:site}
 # the one the packages of the Python this process runs on are installed in, and {python:stdlib}
 # the one of its standard library.
+# {pid} is the process that a daemon.json or the record of a runner (hosts/*.json) names.
 # The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
 version: 1
```

#### `read`, `create` and `delete`: the programs of its release (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `{tls:ca}` -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of `${HOME}/.local/bin/` -->

```diff
@@
     - ${XDG_CONFIG_HOME}/hmz/settings.toml  # `ssh_reuse` and `connector` alone
     - ${XDG_STATE_HOME}/hmz/web-port
-    - ${XDG_DATA_HOME}/hmz/programs/*/hmz-daemon
+    - ${XDG_DATA_HOME}/hmz/programs/**
     - ${XDG_RUNTIME_DIR}/hmz/daemon.json
     - ${TMPDIR}/hmz-{uid}/daemon.json
@@
     - ssh:{route:tmp}/hmz-{uid}/daemon.json
     - ssh:{route:tmp}/humanize-{uid}/daemon.json
+    - "{tls:ca}"  # to fetch the programs of its release
+    - /proc/{pid}/exe  # which programs the daemon or a runner that runs was started from
+    - ${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run
+    - ${TMPDIR}/hmz-{uid}/hosts/*.json
+    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # which programs the login service names
+    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # whether each is a link to the programs of a release, or something of the user's
   write:
     - ${XDG_STATE_HOME}/hmz/web-port
@@
   create:
     - ${XDG_STATE_HOME}/hmz/
+    - "${XDG_DATA_HOME}{,/hmz}/"
+    - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
+    - ${HOME}/.local/bin/  # where there is none, for those links
     - ${XDG_RUNTIME_DIR}/hmz/
     - ${TMPDIR}/hmz-{uid}/
@@
     - ${XDG_RUNTIME_DIR}/hmz/web-*.html
     - ${TMPDIR}/hmz-{uid}/web-*.html
+    - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
   tmpdir: true  # the effective temporary directory, where an ssh control directory may go
```

#### `outbound` and `env`: the archive, and the proxy to it (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the lines of `{proxy:url}`, of the proxy variables and of the certificates -->

```diff
@@
     - ssh://{route:host}:*
     - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, installing hmz there
-    - https://github.com:443/humanfia/humanize/releases/download/*  # fetched by the ssh host, installing hmz there
+    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
+    - "https://{proxy:url}"  # to fetch the programs of its release
+    - "http://{proxy:url}"
   listen:
     - tcp://127.0.0.1:{arg:port}  # HTTP/1.1 and WebSocket, no TLS; else the kept port, else any
@@
     - WEBSOCKETS_USER_AGENT
     - WEBSOCKETS_SERVER
+    - HTTP_PROXY  # by Python's urllib, to fetch the programs of its release: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
+    - HTTPS_PROXY
+    - ALL_PROXY
+    - NO_PROXY
+    - REQUEST_METHOD  # by Python's urllib, beside those
+    - SSL_CERT_FILE  # to fetch the programs of its release
+    - REQUESTS_CA_BUNDLE  # the same, where SSL_CERT_FILE is not set
   write:
     - TMPDIR  # on the daemon it starts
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

## ADDED Requirements

### Requirement: REQ-WEB-008 This machine's controller alone (unit 9)

IF `-t` names another controller than `local`, THEN `hmz-web` SHALL name it on `stderr`, serve nothing, and exit with status `1`.

#### Scenario: Another controller named
- **WHEN** the user runs `hmz-web -t nosuch`
- **THEN** it exits with status `1`, and `stderr` names `nosuch`
- **AND** nothing is served

### Requirement: REQ-WEB-009 The options its page names (unit 9)

The options that `hmz-web` takes SHALL be those that the synopsis of `protocol/web/hmz-web.1.scd` names, and `-h` and `--help`.

#### Scenario: An option of the synopsis
- **WHEN** `hmz-web` is given each option its synopsis names
- **THEN** none is refused as an unrecognized argument

#### Scenario: Any other option
- **WHEN** `hmz-web --unknown-flag` is executed
- **THEN** it writes a usage diagnostic to `stderr`, serves nothing, and exits with status `2`

### Requirement: REQ-WEB-010 Programs of its release (unit 16)

WHEN a released `hmz-web` is to start this machine's daemon and finds no `hmz-daemon` of its version, `hmz-web` SHALL fetch the archive for this machine from that version's GitHub release into `${XDG_DATA_HOME}/hmz/programs/<version>/`.

#### Scenario: Installed without hmz
- **GIVEN** a released `hmz-web`, no `hmz`, no programs, and no daemon running
- **WHEN** `hmz-web --no-open` is executed
- **THEN** the `hmz-daemon` of its version runs, and the page is served

#### Scenario: It cannot be fetched
- **GIVEN** the same, and no way to GitHub
- **WHEN** `hmz-web --no-open` is executed
- **THEN** nothing is served, and it exits with status `3`

### Requirement: REQ-WEB-011 Daemons through the SDK alone (unit 9)

The `hmz-web` program SHALL dial, start and provision daemons through the public members of `hmz.sdk` alone.

#### Scenario: Installed with the SDK alone
- **GIVEN** a Python environment with `hmz-web`, `hmz-sdk` and what those need from elsewhere, no other package of Humanize, and a running daemon
- **WHEN** the page opens `/rpc`
- **THEN** the daemon answers over it

## MODIFIED Requirements

### Requirement: REQ-WEB-001 Loopback client restriction (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHILE bound to a loopback address (`127.0.0.1` or `::1`), the web server SHALL reject any request originating from a non-loopback client IP with HTTP status `403`.

#### Scenario: Non-loopback client rejected
- **GIVEN** `hmz-web` is bound to loopback addresses
- **WHEN** a request arrives from a non-loopback client address
- **THEN** the server responds with HTTP `403` and the refusal message declared in `protocol/web/openapi.yaml`

### Requirement: REQ-WEB-002 Allowed Host header enforcement (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHERE `--allow-host` is configured, the web server SHALL reject any HTTP request whose `Host` header does not match an allowed host with HTTP status `403`.

#### Scenario: Disallowed Host header
- **GIVEN** `hmz-web` was started with `--allow-host example.internal`
- **WHEN** a request arrives with `Host: evil.invalid`
- **THEN** the server responds with HTTP `403` before checking session cookies or routes

### Requirement: REQ-WEB-003 Per-start cryptographic session key (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `hmz web` becomes `hmz-web` in the live sentence and its scenarios -->

WHEN `hmz-web` starts, the web server SHALL generate a fresh 32-byte random URL-safe base64 key and require that key via query bootstrap or authenticated session cookie before granting access to protected endpoints.

#### Scenario: Missing key on protected endpoint
- **GIVEN** a running `hmz-web` server
- **WHEN** a client requests a protected route or WebSocket without a valid key or session cookie
- **THEN** the server denies access with the unauthorized status declared in `protocol/web/openapi.yaml`

### Requirement: REQ-WEB-006 Routes of kind p2p through the connector (unit 9)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `hmz web` becomes `hmz-web` in the live sentence and its scenarios -->

WHEN a route of kind `p2p` is dialled, `hmz-web` SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** the page opens that daemon
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s

## REMOVED Requirements

### Requirement: REQ-WEB-005 Python of a daemon it starts (unit 30)

- **Reason:** The daemon keeps a Python environment of its own for drivers and for flows (REQ-DAEMON-018, REQ-DAEMON-017).
- **Migration:** Nobody has to name a Python. A flow that needs a package names it in `dependencies` of its `hmz.toml`; `HMZ_PYTHON` names a Python of the user's.

## ADDED Invariants

### Invariant: INV-WEB-005 Exit code contract compliance (unit 9)

- **Category:** `boundary`
- **Verification:** `contract`

The `hmz-web` program SHALL terminate exclusively with exit status codes documented in `protocol/web/hmz-web.1.scd`.
