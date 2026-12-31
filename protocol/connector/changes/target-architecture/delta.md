# Delta: target-architecture (connector)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz-connector stdio` starts `hmz-daemon` itself, no longer through `hmz` or a Python that `HMZ_PYTHON` names: have the `hmz-daemon` of its release beside it, in `${XDG_DATA_HOME}/hmz/programs/<version>/`, where `hmz update --programs` puts it, or on `PATH`.

## Inbound Contract Diff

### `protocol/connector/hmz-connector.1.scd`

#### The name of the daemon (unit 16)

```diff
@@
 # NAME

-hmz-connector - standalone transport connector (stdio, tcp, p2p) for hmz ctl
+hmz-connector - standalone transport connector (stdio, tcp, p2p) for hmz-daemon

 # SYNOPSIS
@@
 *hmz-connector* is a standalone Rust binary that bridges external clients and
-remote routes to a machine's local Unix-socket-only controller (*hmz ctl*),
+remote routes to a machine's local Unix-socket-only controller (*hmz-daemon*),
 combining the *stdio*, *tcp*, and *p2p* transport connectors in one executable
 (see *protocol/connector/asyncapi.yaml* and *protocol/daemon/asyncapi.yaml*).
@@
 *tcp*
-	Exposes this machine's *hmz ctl* over TCP with TLS 1.3 External PSK. Binds
+	Exposes this machine's *hmz-daemon* over TCP with TLS 1.3 External PSK. Binds
 	_ADDR:PORT_ (port *0* selects any free ephemeral port) only while
 	_DATA_/secrets.json holds at least one valid secret: opens the listener when
@@
 *p2p*
-	Exposes this machine's *hmz ctl* over WebRTC data channels with
+	Exposes this machine's *hmz-daemon* over WebRTC data channels with
 	decentralized signaling and TLS 1.3 External PSK. Watches
 	_DATA_/secrets.json (read-only) for active secrets and _CONFIG_/settings.toml
@@
 	until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

-Neither *tcp* nor *p2p* ever writes _DATA_/secrets.json or starts *hmz ctl*,
-and both survive *hmz ctl* restarts.
+Neither *tcp* nor *p2p* ever writes _DATA_/secrets.json or starts *hmz-daemon*,
+and both survive *hmz-daemon* restarts.

 # OPTIONS
@@
 _MDIR_/ingress.sock
-	Local mode-0600 Unix socket of *hmz ctl* where authenticated *tcp* and *p2p*
+	Local mode-0600 Unix socket of *hmz-daemon* where authenticated *tcp* and *p2p*
 	peers are forwarded after the downgrade preamble.
```

#### The far side of an `ssh` or `wsl` route (unit 22)

```diff
 	standard input and standard output to the daemon session until either side
 	closes. With *--route* _ROUTE_, connects to the daemon reached by _ROUTE_.
+	Over *ssh* and in WSL it runs there the first there is of: the
+	*hmz-connector* of its own version in _DATA_/programs/_VERSION_/, the first of
+	its own version on *PATH*, the one of the newest release in _DATA_/programs/,
+	the first *hmz-connector* on *PATH*, and *hmz connector*, each with *stdio*;
+	_DATA_ and *PATH* are those of the user's login shell there.
 	For an untrusted route (*tcp://* or *p2p*), reads one first line
 	*{"secret": "*_SECRET_*"}* from standard input (never forwarded to the
```

### `protocol/connector/behavior.md`

#### Purpose (unit 16)

```diff
 ## Purpose

-Provide the unified standalone transport connector (`hmz-connector`) that bridges `stdio` sessions to a local or remote `hmz ctl` daemon and exposes `hmz ctl` over TLS 1.3 External PSK authenticated `tcp` and WebRTC `p2p` transports, forwarding remote streams to `ingress.sock` with the mandatory identity-downgrade preamble.
+Provide the unified standalone transport connector (`hmz-connector`) that bridges `stdio` sessions to a local or remote `hmz-daemon` and exposes `hmz-daemon` over TLS 1.3 External PSK authenticated `tcp` and WebRTC `p2p` transports, forwarding remote streams to `ingress.sock` with the mandatory identity-downgrade preamble.

 ## Out of Scope
```

### `protocol/connector/asyncapi.yaml`

#### The name of the daemon (unit 16)

```diff
@@
       `ssh://`, `wsl`, `p2p` routes), emitting `{"hmz":"stdio/1"}\n` once ready.
     - `tcp`: listens on TCP while `secrets.json` holds at least one secret, terminates TLS 1.3
-      External PSK against read-only `secrets.json`, connects to `hmz ctl`'s local mode-0600
+      External PSK against read-only `secrets.json`, connects to `hmz-daemon`'s local mode-0600
       `ingress.sock`, writes the downgrade preamble `{"trusted":false,"device":"<secret_name>"}`,
       and splices NDJSON session lines bidirectionally.
@@
       the downgrade preamble, and splices NDJSON session lines bidirectionally.

-    Neither `tcp` nor `p2p` ever writes `secrets.json` or starts `hmz ctl`, and both survive
-    `hmz ctl` restarts. Carriers are never half-closed: when either side ends, both directions
+    Neither `tcp` nor `p2p` ever writes `secrets.json` or starts `hmz-daemon`, and both survive
+    `hmz-daemon` restarts. Carriers are never half-closed: when either side ends, both directions
     close.
   license:
@@
     protocol: unix
     description: |
-      Outbound connection to `hmz ctl`'s local mode-0600 `ingress.sock` (peer UID verified before
+      Outbound connection to `hmz-daemon`'s local mode-0600 `ingress.sock` (peer UID verified before
       sending any bytes). Writes the downgrade preamble
       `{"trusted":false,"device":"<secret_name>"}` as the first line, then splices NDJSON
```

## Outbound Effects Diff

### `protocol/connector/effects.yaml`

#### `ipc`: the name of the daemon (unit 16)

```diff
     - unix://${TMPDIR}/hmz-{uid}/daemon.sock
     - unix://{route:unix}  # stdio: explicit `unix:<path>` route
-    - unix://${XDG_RUNTIME_DIR}/hmz/ingress.sock  # tcp/p2p: hmz ctl's downgraded ingress socket
+    - unix://${XDG_RUNTIME_DIR}/hmz/ingress.sock  # tcp/p2p: hmz-daemon's downgraded ingress socket
     - unix://${TMPDIR}/hmz-{uid}/ingress.sock
     - pipe://ssh
```

#### `read`: the programs of the machine there (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->

```diff
     - /etc/passwd  # the user's home, where HOME is unset
     - ${HOME}/.ssh/config  # stdio: when `--route ssh://...` is given
+    - ssh:${XDG_DATA_HOME}/hmz/programs/*/hmz-connector  # stdio: on the host of an ssh route or in a WSL distribution
     - "{tls:ca}"  # OpenSSL / rustls system CA store or SSL_CERT_FILE / SSL_CERT_DIR for signaling media
   write:
```

#### `exec`: what finds and runs the connector there (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `/bin/sh` and `hmz-connector` -->

```diff
   exec:
     - hmz-daemon  # stdio: this machine's daemon, on demand, when no `--route` is given; and `--version`
-    - hmz  # stdio: on the host of an ssh route or in a WSL distribution, `hmz connector stdio`
     - ssh  # stdio: when `--route ssh://...`
     - wsl.exe  # stdio: when `--route wsl[:<distro>]`
+    - /bin/sh  # stdio: on the host of an ssh route or in a WSL distribution, what finds the connector there
+    - ${SHELL}  # stdio: there, the login shell, for its XDG_DATA_HOME and PATH
+    - ls  # stdio: there, which releases are in the programs directory
+    - hmz-connector  # stdio: there, `hmz-connector stdio`; and `--version`
+    - hmz  # stdio: there, `hmz connector stdio` of an earlier release
   ipc:
     - unix://${XDG_RUNTIME_DIR}/hmz/daemon.sock  # stdio: local trusted daemon socket
```

## ADDED Requirements

### Requirement: REQ-CON-011 The far side of an ssh or wsl route (unit 22)

WHEN given an `ssh` or `wsl` route, `hmz-connector stdio` SHALL run there the first there is of: the `hmz-connector` of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the first of its own version on `PATH`, the one of the newest release in `${XDG_DATA_HOME}/hmz/programs/`, the first `hmz-connector` on `PATH`, and `hmz connector`, each with `stdio`, and both variables as the user's login shell there has them.

#### Scenario: A host with programs alone
- **GIVEN** a host with the programs of the connector's version in that directory, and nothing of Humanize on `PATH`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: A data directory set in the login profile
- **GIVEN** a host whose login shell sets `XDG_DATA_HOME` to `/srv/data`, and the programs of the connector's version in `/srv/data/hmz/programs/<version>/` alone
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: Another version first on PATH
- **GIVEN** a host with nothing in that directory, and on `PATH` an `hmz-connector` of another version before one of the connector's own
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the one of its own version runs there

#### Scenario: A host provisioned by another release
- **GIVEN** a host with the programs of two other releases alone, and nothing of Humanize on `PATH`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the `hmz-connector` of the newer of the two runs there, and the daemon of that host answers

#### Scenario: A host of an earlier release
- **GIVEN** a host with an earlier `hmz` on `PATH` and no `hmz-connector`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: A host with none
- **GIVEN** a host with nothing of Humanize
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** it says so on `stderr`, writes nothing to `stdout`, installs nothing there, and exits with status `1`
