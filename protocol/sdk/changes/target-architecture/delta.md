# Delta: target architecture, `sdk`

Every clause and every item ends with the number of the unit that applies it: 17, 22 or 30, in that order. An item quotes the text it replaces as the units before it left it. A scenario with a number of its own is applied, and tested, with that unit.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** Every name that `hmz.sdk` offers today stays. A machine that the SDK provisions gets `hmz-daemon`, `hmz-connector` and `coganchor` and no `hmz` (unit 22): whoever types `hmz` there installs it there. A daemon that the SDK starts is no longer told of the caller's Python by `HMZ_PYTHON_FOUND` (unit 30): a flow that needs packages beside `hmz-flowrt` states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names a Python that has them, which reaches the daemon as the rest of the caller's environment does. `hmz.sdk.frontend` may change in any release and is for `hmz` and `hmz-web` of the same version alone.

## Inbound Contract Diff

### `protocol/sdk/sdk/hmz/sdk/__init__.pyi` (unit 17)

What `flows.backends` of the daemon answers from that unit on.

- Replace, in `Hmz.adding` (unit 17)
  <!-- beyond the plan; approved with pull request 1827 -->

```python
        """What the daemon's machine is missing for `backend`, and the command that adds it.

        Raises:
```

  by

```python
        """What the daemon's machine is missing for `backend`, and how to install its CLI.

        It never names a command that changes the daemon's own Python environment, and says
        no way to install what the daemon installs itself.

        Raises:
```

### `protocol/sdk/sdk/hmz/sdk/__init__.pyi` (unit 22)

The text stays. Until that unit, `Programs` takes `local` alone and raises `ValueError` for anything else.

## Outbound Effects Diff

All of it is of `protocol/sdk/effects.yaml`.

### Programs on other machines (unit 22)

- Replace (unit 22)

```yaml
# member, {flow:dir} the directory of a flow it passes or names, {route:...} a route of a
# daemon of `daemons` that `Client.named` reaches, {route:tmp} each temporary directory the host
```

  by

```yaml
# member, {flow:dir} the directory of a flow it passes or names, {route:...} a route of a
# daemon of `daemons` that `Client.named` reaches, or the one `Programs` is given, {route:tmp}
# each temporary directory the host
```

- After (unit 22)

```yaml
# {pid} is the process that a daemon.json or the record of a runner (hosts/*.json) names.
```

  insert

```yaml
# A path that begins with ssh: is on a machine other than this one, whether ssh, WSL or a caller's
# Channel reaches it.
```

- After (unit 22)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: `ssh:${HOME}/.local/bin/{hmz-daemon,hmz-connector}` -->

```yaml
    - ssh:{route:tmp}/humanize-{uid}/daemon.json
```

  insert

```yaml
    - "ssh:${XDG_DATA_HOME}/hmz/programs/**"  # which programs are there
    - ssh:/proc/{pid}/exe  # which programs the daemon or a runner that runs there was started from
    - ssh:${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run there
    - ssh:{route:tmp}/hmz-{uid}/hosts/*.json
    - ssh:${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # which programs the login service there names
    - ssh:${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
    - ssh:${HOME}/.local/bin/{hmz-daemon,hmz-connector}  # to which programs such a link leads, where that service names it
```

- After, in `create` (unit 22)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: the line of the directories themselves -->

```yaml
    - "${XDG_DATA_HOME}/hmz/programs/**"  # Programs.provision: the programs of its own release, first beside where they are put
```

  insert

```yaml
    - "ssh:${XDG_DATA_HOME}/hmz/programs/**"  # the same, on a machine provisioned
    - "ssh:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"  # the directories they go in there, where there are none
```

- After, in `delete` (unit 22)

```yaml
    - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
```

  insert

```yaml
    - "ssh:${XDG_DATA_HOME}/hmz/programs/**"  # the same, on a machine provisioned
```

- Replace (unit 22)

```yaml
    - ssh://{route:host}:*  # a route; a probe; a replacement
```

  by

```yaml
    - ssh://{route:host}:*  # a route; a probe; provisioning
```

- Remove (unit 22)

```yaml
    - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host, replacing an hmz of another version there
```

- Replace (unit 22)

```yaml
    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
```

  by

```yaml
    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them: fetched by this machine, or by the one provisioned
```

- Replace (unit 22)

```yaml
    - SHELL  # on the far side of a stdio carrier: the login shell its profile is read by
```

  by

```yaml
    - SHELL  # on the far side of a stdio carrier, and of the probe and provisioning: the login shell its profile is read by
```

- Remove (unit 22)

```yaml
    - UV_NO_MODIFY_PATH  # on the replacement of an hmz of another version on an ssh host
```

- Replace (unit 22)

```yaml
    - PATH  # on an ssh host, for its probe and a replacement there: ~/.local/bin and ~/.cargo/bin first
```

  by

```yaml
    - PATH  # on an ssh host or in a WSL distribution, for its probe and the carrier: ~/.local/bin first
```

- Replace (unit 22)

```yaml
    - hmz-connector  # a `p2p` route; and `--version`
```

  by

```yaml
    - hmz-connector  # a `p2p` route; `--version`; and on the machine of an `ssh` or `wsl` route: the probe, and the carrier, by `stdio`
```

- Replace (unit 22)

```yaml
    - /bin/sh  # Accounts.sign_in: a key a sign-in reads off its standard input, piped; on an ssh host: probing it, replacing an hmz of another version with curl or wget and uv; there, or in a WSL distribution: the carrier of a route
```

  by

```yaml
    - /bin/sh  # Accounts.sign_in: a key a sign-in reads off its standard input, piped; on a machine reached by ssh, WSL or a Channel: probing it, provisioning it, and the carrier of a route
```

- Replace the last part of `exec` (unit 22)

```yaml
    # What its own scripts start on the host of an ssh route, and the carrier there or in a WSL distribution:
    - ${SHELL}  # in that carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
    - curl  # the install: uv's installer, where that host has no uv
    - env  # in that carrier: a clean shell, for csh and tcsh
    - getconf  # the probe: a Mac's own temporary directory; in that carrier: the standard search path, for csh and tcsh
    - head  # the probe
    - hmz  # the probe: which version is there, and whether it has a connector; the install: whether the new one has, and `hmz update --programs`; in that carrier: `hmz connector stdio`
    - id  # the probe: who the user is there
    - mktemp  # in that carrier: a private file, for csh and tcsh
    - ps  # the probe: whether the daemon it found still runs; and here, where there is no /proc, what the daemon or a runner was started from
    - rm  # in that carrier: that file
    - sed  # the probe
    - sh  # the probe and the install, by this name; and uv's installer, piped to it
    - tail  # the probe
    - uv  # the install: `uv tool install`, and `uv tool uninstall` for a release too old to be reached
    - wget  # the install: the same installer, where that host has no curl
```

  by

```yaml
    # What its own scripts start on a machine reached by ssh, WSL or a Channel: the probe, provisioning, and the carrier of a route:
    - ${SHELL}  # in that carrier, the probe and provisioning: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
    - cat  # provisioning: an archive sent over the channel, written down
    - chmod  # provisioning
    - curl  # provisioning: the archive
    - env  # in that carrier: a clean shell, for csh and tcsh
    - getconf  # the probe: a Mac's own temporary directory; in that carrier: the standard search path, for csh and tcsh
    - gzip  # provisioning: started by tar
    - head  # the probe
    - hmz  # the probe: which version of an earlier release is there; in the carrier: its `hmz connector stdio`
    - id  # the probe: who the user is there
    - ls  # the probe, and removing the programs of earlier releases
    - mkdir  # provisioning
    - mktemp  # in that carrier: a private file, for csh and tcsh; provisioning: a directory beside where the programs are put
    - mv  # provisioning
    - ps  # the probe: whether the daemon it found still runs; there and here, what the daemon or a runner was started from, where there is no /proc
    - readlink  # the same, where there is /proc
    - rm  # in that carrier: that file; provisioning: what is left over, and the programs of earlier releases
    - sed  # the probe
    - sh  # the probe and provisioning, by this name
    - sha256sum  # provisioning: the archive
    - shasum  # the same, where there is no sha256sum
    - tail  # the probe
    - tar  # provisioning: the archive
    - uname  # the probe: the system and the architecture
    - wget  # provisioning: the archive, where there is no curl
```

- Replace (unit 22)
  <!-- beyond the plan; approved with pull request 1827 -->

```yaml
    - hmz-daemon  # this machine's daemon, where none is present; and `--version`: whether the one of its release runs here
```

  by

```yaml
    - hmz-daemon  # this machine's daemon, where none is present; and `--version`: whether the one of its release runs on the machine it is on
```

- Replace (unit 22)

```yaml
    - signal://0  # whether a daemon's process is alive, nothing sent: the one this machine's daemon.json names; the same of a runner its record names; on an ssh host, by its probe, the one there
```

  by

```yaml
    - signal://0  # whether a daemon's process is alive, nothing sent: the one this machine's daemon.json names; the same of a runner its record names; on an ssh host, by its probe, the ones there
```

- Replace (unit 22)

```yaml
    - signal://SIGTERM  # to an ssh carrier, probe or replacement it lets go of, on POSIX
```

  by

```yaml
    - signal://SIGTERM  # to an ssh carrier, probe or provisioning it lets go of, on POSIX
```

- Replace (unit 22)

```yaml
    - signal://SIGKILL  # to the same where it is not gone after that, and at once to a probe or replacement that outlived its time
```

  by

```yaml
    - signal://SIGKILL  # to the same where it is not gone after that, and at once to a probe or provisioning that outlived its time
```

### The Python of the caller (unit 30)

- Remove (unit 30)
  <!-- beyond the plan; approved with pull request 1827 -->

```yaml
    - HMZ_PYTHON  # where it is set already, handed on as it is
```

- Remove (unit 30)

```yaml
    - HMZ_PYTHON_FOUND  # where this Python has hmz-flowrt and hmz-drivers and HMZ_PYTHON is not set
```

## ADDED Requirements

### Requirement: REQ-SDK-012 What a route runs on the machine there (unit 22)

WHEN it opens an `ssh` or `wsl` route, the SDK SHALL run on the machine there the `hmz-connector` of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/` or, where there is none, the first of its own version on `PATH`, both variables as the user's login shell there has them.

#### Scenario: Programs that are not on PATH
- **GIVEN** a machine with the programs of the SDK's version, and neither `hmz` nor `hmz-connector` on its `PATH`
- **WHEN** a program opens a client on its `ssh` route
- **THEN** the daemon there answers

#### Scenario: A data directory set in the login profile
- **GIVEN** a login profile there that sets `XDG_DATA_HOME`
- **WHEN** a caller provisions that machine and then opens its `ssh` route
- **THEN** the programs are in the directory that the profile names, and the connector there runs

### Requirement: REQ-SDK-013 A machine left at another version (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- unit 22. The third choice, `hmz connector stdio`, goes in the minor release after the one that brings this clause. -->

WHERE a machine that an `ssh` or `wsl` route leads to has no `hmz-connector` of the SDK's version and none was put there, the SDK SHALL run the first there is of: the `hmz-connector` of the newest release in its programs directory, the `hmz-connector` on its `PATH`, and `hmz connector stdio`.

#### Scenario: Only an earlier release's hmz
- **GIVEN** a machine whose `hmz` is of an earlier release with `hmz connector stdio`, and a caller that passes `update=False`
- **WHEN** a client is opened on its `ssh` route
- **THEN** `hmz connector stdio` carries it
- **AND** `standing` names the version there

#### Scenario: An update that fails
- **GIVEN** a machine with the programs of an earlier release, and an update of it that fails
- **WHEN** a client is opened on its `ssh` route
- **THEN** the earlier `hmz-connector` carries it
- **AND** `standing` says why the update failed

### Requirement: REQ-SDK-014 A machine that has none (unit 22)

IF a machine that an `ssh` or `wsl` route leads to has neither an `hmz-connector` nor an `hmz`, and the caller has not said to install, THEN the SDK SHALL put nothing there and fail the route with `hmz is not installed on <name>.`

#### Scenario: Nobody said to install
- **GIVEN** a machine with no program of Humanize
- **WHEN** a program calls `Client.named` with `install` left out
- **THEN** it raises `OSError` with that sentence
- **AND** the machine has no `programs` directory

#### Scenario: Asked and told to
- **GIVEN** `Remotes` made with `install=None`, and a daemon on such a machine in the state `asking`
- **WHEN** the caller answers `True`
- **THEN** the machine is provisioned, and the daemon's state becomes `up`

### Requirement: REQ-SDK-015 A machine of another release (unit 22)

WHERE the SDK is of a release and a machine that an `ssh` or `wsl` route leads to has programs or an `hmz` of another release and none of the SDK's, the SDK SHALL provision it without asking, unless the caller passed `update=False`.

#### Scenario: An earlier release there
- **GIVEN** a released `hmz-sdk`, and a machine with the programs of an earlier release
- **WHEN** a program calls `Client.named` with its name
- **THEN** the programs of the SDK's version are there beside the earlier ones

#### Scenario: Told not to
- **GIVEN** the same machine
- **WHEN** a program calls `Client.named` with `update=False`
- **THEN** nothing is put there

#### Scenario: From a checkout
- **GIVEN** `hmz-sdk` of version `0.0.0` and the same machine
- **WHEN** a program calls `Client.named` with its name
- **THEN** nothing is put there, and the `hmz-connector` there carries it

### Requirement: REQ-SDK-025 A machine that cannot download (unit 22)

IF a machine other than this one cannot download the archive or cannot compute its SHA-256, and `source` is `auto`, THEN the SDK SHALL download and check the archive on this machine and send it over the channel.

#### Scenario: No way out
- **GIVEN** a machine reached by `ssh` that has no route to GitHub
- **WHEN** a caller provisions it
- **THEN** the programs are there, and the answer's `how` is `pushed`

#### Scenario: Told to fetch alone
- **GIVEN** the same machine
- **WHEN** a caller provisions it with `source="fetch"`
- **THEN** `Unfetched` is raised, and nothing is sent

### Requirement: REQ-SDK-026 A channel of the caller's (unit 22)

WHERE a caller gives `Programs` a `Channel`, the SDK SHALL do everything that it does on that machine through `Channel.run`.

#### Scenario: A container
- **GIVEN** a `Channel` that runs each command by `docker exec` in a container
- **WHEN** a caller calls `provision` on it
- **THEN** the programs are in the container
- **AND** the SDK itself starts neither `ssh` nor `docker`

## MODIFIED Requirements

### Requirement: REQ-SDK-017 Nothing of Python on a machine it provisions (unit 22)

The SDK SHALL put no Python, no Python package and no `uv` on a machine that it provisions.

#### Scenario: This machine
- **GIVEN** a released `hmz-sdk`, and this machine without programs
- **WHEN** a caller calls `Programs.provision`
- **THEN** the programs are there, and no Python, no Python package and no `uv` is on it that was not there before

#### Scenario: A machine without Python (unit 22)
- **GIVEN** a machine with neither Python nor `uv`
- **WHEN** a caller provisions it
- **THEN** the programs are there, and it still has neither Python nor `uv`

### Requirement: REQ-SDK-019 Programs whole or not there (unit 22)

WHILE it puts programs on a machine, the SDK SHALL leave `${XDG_DATA_HOME}/hmz/programs/<version>/` absent until every one of them is written, and then make it by one rename.

#### Scenario: Two callers at once
- **GIVEN** a machine without programs
- **WHEN** two callers provision it at the same time
- **THEN** both succeed, and one whole set of the programs is there

#### Scenario: Cut off halfway (unit 22)
- **GIVEN** a caller provisioning a machine
- **WHEN** the connection to it ends before the archive is unpacked
- **THEN** the directory of that version does not exist
- **AND** provisioning it again succeeds

## REMOVED Requirements

### Requirement: REQ-SDK-007 Python of a daemon it starts (unit 30)
- **Reason:** the daemon makes its own Python. `HMZ_PYTHON` still reaches it, as the rest of the caller's environment does.
- **Migration:** none for a program that calls the SDK. A flow that used other packages of the caller's Python states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names that Python.
