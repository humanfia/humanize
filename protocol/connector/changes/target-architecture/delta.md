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

## Outbound Effects Diff

### `protocol/connector/effects.yaml`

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
