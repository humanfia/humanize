# Delta: target architecture, `sdk`

Every clause and every item ends with the number of the unit that applies it: 12, 17, 22 or 30, in that order. An item quotes the text it replaces as the units before it left it. A scenario with a number of its own is applied, and tested, with that unit.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** Every name that `hmz.sdk` offers today stays. A machine that the SDK provisions gets `hmz-daemon`, `hmz-connector` and `coganchor` and no `hmz` (unit 22): whoever types `hmz` there installs it there. A daemon that the SDK starts is no longer told of the caller's Python by `HMZ_PYTHON_FOUND` (unit 30): a flow that needs packages beside `hmz-flowrt` states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names a Python that has them, which reaches the daemon as the rest of the caller's environment does. `hmz.sdk.frontend` may change in any release and is for `hmz` and `hmz-web` of the same version alone.

## Inbound Contract Diff

### `protocol/sdk/behavior.md`, `## Purpose` (unit 12)
<!-- beyond the plan; approved with pull request 1827 -->

Replace the paragraph by

> Provide the thin Python RPC client SDK (`hmz.sdk`) declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`, connecting to local or remote daemons over Unix sockets, SSH, WSL, or TLS 1.3 PSK TCP routes, exposing every daemon RPC family without embedding an in-process daemon, and putting `hmz-daemon` and `hmz-connector` on this machine or on one reached over a channel that the caller controls.

### `protocol/sdk/sdk/hmz/sdk/__init__.pyi` (unit 12)

`Channel`, `Programs` and its errors. Until unit 22, `Programs` takes `local` alone and raises `ValueError` for anything else.

- Replace (unit 12)

```python
from typing import Any, ClassVar, Literal, NamedTuple, Protocol, Self, type_check_only
```

  by

```python
from typing import (
    IO,
    Any,
    ClassVar,
    Literal,
    NamedTuple,
    Protocol,
    Self,
    type_check_only,
)
```

- After, in `__all__` (unit 12)

```python
    "Ask",
```

  insert

```python
    "Channel",
```

- After, in `__all__` (unit 12)

```python
    "NousBook",
```

  insert

```python
    "Programs",
    "ProvisionError",
```

- After, in `__all__` (unit 12)

```python
    "Runtimes",
```

  insert

```python
    "Unfetched",
    "Unreachable",
    "Unsupported",
    "Untrusted",
```

- Before, after `class Remotes` (unit 12)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: "or did not answer in 60 seconds", and "or 900 seconds passed" -->
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: "Or its directory of this release holds the programs of another platform.", and the same under `provision` -->

```python
# Returned types: not offered names, and not importable from here.
```

  insert

```python
class Channel(Protocol):
    """A way to run commands on one machine, as a caller of `Programs` has it."""

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        """Run `argv` there, read by no shell on the way, and return its exit status.

        `stdin` is what the command reads, nothing for `None`. `heard` is given each line it
        writes to standard output and standard error, without its line end.

        Raises:
            OSError: The machine cannot be reached.
        """

class Programs:
    """The programs of Humanize on one machine: `hmz-daemon`, `hmz-connector`, `coganchor`.

    `at` is `local`, an `ssh://` or `wsl` route as `Route` reads it, or a `Channel`.
    Constructing it reaches nothing.

    Raises:
        ValueError: `at` is none of these.
    """

    def __init__(self, at: str | Channel = "local") -> None: ...
    def probe(self) -> Probed:
        """What is on the machine; changes nothing there.

        Raises:
            Unreachable: The machine cannot be reached, or did not answer in 60 seconds.
        """

    def provision(
        self,
        *,
        source: Literal["auto", "fetch", "push"] = "auto",
        heard: Callable[[Progress], None] | None = None,
    ) -> Provisioned:
        """Have the programs of this SDK's release there.

        `fetch` has the machine download the archive, `push` downloads it here and sends it,
        and `auto` is `fetch`, then `push` where the machine cannot. All three are the same
        for `local`. `heard` is called on the calling thread. It installs no signal handler
        and writes to no stream.

        Raises:
            Unfetched: The archive could not be downloaded, or this SDK is of no release.
            Untrusted: The archive is not the one of this release.
            Unsupported: No build is for the machine, it lacks `sh`, `tar` or another
                program this needs, which the message names, or the directory of this
                release there holds the programs of another platform.
            Unreachable: The machine cannot be reached, or 900 seconds passed.
            ProvisionError: The programs could not be written there.
        """

    def remove(self, *, keep: int = 2) -> list[str]:
        """Remove the programs of all but `keep` releases; return the versions removed.

        This SDK's own release is kept first, then those put there last. The programs that a
        running daemon or flow runner was started from, or that the login service names, are
        kept too, and are not counted.

        Raises:
            ValueError: `keep` is under 1.
            Unreachable: As for `probe`.
            ProvisionError: Some could not be removed.
        """

class ProvisionError(OSError):
    """A machine could not be given the programs; its message is one sentence why."""

class Unfetched(ProvisionError):  # noqa: N818
    """The archive could not be downloaded; the message names it, never a proxy's address."""

class Untrusted(ProvisionError):  # noqa: N818
    """The archive's SHA-256 is not the one this SDK states."""

class Unsupported(ProvisionError):  # noqa: N818
    """No build is for the machine, or it lacks a program that this needs.

    Or its directory of this release holds the programs of another platform.
    """

class Unreachable(ProvisionError):  # noqa: N818
    """The machine could not be reached, or did not answer in time."""
```

- After (unit 12)

```python
# Returned types: not offered names, and not importable from here.
```

  insert

```python
@type_check_only
@dataclass(frozen=True, slots=True)
class Probed:
    """What `Programs.probe` found.

    `system` is `linux`, `darwin` or as `uname -s` says it in small letters; `arch` is
    `x86_64`, `aarch64` or as `uname -m` says it. `versions` are the releases whose programs
    are there, the one put there last first; `ready` whether this SDK's is among them.
    `earlier` is the version of an `hmz` on `PATH` there, or `""`. `daemon` is whether one
    runs there.
    """

    system: str
    arch: str
    versions: tuple[str, ...]
    ready: bool
    earlier: str
    daemon: Literal["none", "running", "unknown"]

@type_check_only
@dataclass(frozen=True, slots=True)
class Provisioned:
    """`version` of the programs, their directory `at` on that machine, and `how` they came."""

    version: str
    at: str
    how: Literal["there", "fetched", "pushed"]

@type_check_only
@dataclass(frozen=True, slots=True)
class Progress:
    """One step of `Programs.provision`; `done` of `size` bytes, `size` 0 where not known."""

    step: Literal["probing", "fetching", "sending", "unpacking"]
    done: int
    size: int
```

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

## Outbound Effects Diff

All of it is of `protocol/sdk/effects.yaml`.

### Programs on this machine (unit 12)

- After (unit 12)

```yaml
# The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
```

  insert

```yaml
# {pid} is the process that a daemon.json or the record of a runner (hosts/*.json) names.
```

- Replace (unit 12)

```yaml
    - ${XDG_DATA_HOME}/hmz/programs/*/hmz-daemon
```

  by

```yaml
    - "${XDG_DATA_HOME}/hmz/programs/**"  # which programs are there
    - /proc/{pid}/exe  # which programs the daemon or a runner that runs was started from
    - ${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run
    - ${TMPDIR}/hmz-{uid}/hosts/*.json
    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # which programs the login service names
    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
    - ${HOME}/.local/bin/{hmz-daemon,hmz-connector}  # whether each is a link into the programs directory, and to which programs
```

- Replace (unit 12)

```yaml
    - "{tls:ca}"  # by sentry-sdk, for a report
    - ${CLIENT_CERT_FILE}  # the same
```

  by

```yaml
    - "{tls:ca}"  # by sentry-sdk, for a report; and to fetch the programs of its release
    - ${CLIENT_CERT_FILE}  # by sentry-sdk, for a report
```

- After (unit 12)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: the line of `${HOME}/.local/bin/` -->

```yaml
  create:
    - ${XDG_CONFIG_HOME}/hmz/
    - ${XDG_DATA_HOME}/hmz/
```

  insert

```yaml
    - "${XDG_DATA_HOME}/hmz/programs/**"  # Programs.provision: the programs of its own release, first beside where they are put
    - ${HOME}/.local/bin/{hmz-daemon,hmz-connector}  # links to them, where nothing else is by that name
    - ${HOME}/.local/bin/  # where there is none, for those links
```

- After (unit 12)

```yaml
    - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
```

  insert

```yaml
    - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
    - ${HOME}/.local/bin/{hmz-daemon,hmz-connector}  # such a link alone, as one to other programs takes its place
```

- Replace (unit 12)

```yaml
    - https://github.com:443/humanfia/humanize/releases/download/*  # fetched by the ssh host, installing hmz there
```

  by

```yaml
    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host, installing hmz there
```

- Replace (unit 12)

```yaml
    - "https://{proxy:url}"  # by sentry-sdk, for a report
```

  by

```yaml
    - "https://{proxy:url}"  # by sentry-sdk, for a report; and to fetch the programs of its release
```

- Replace (unit 12)

```yaml
    - HTTP_PROXY  # by Python's urllib, for sentry-sdk: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
```

  by

```yaml
    - HTTP_PROXY  # by Python's urllib, for sentry-sdk and to fetch the programs of its release: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
```

- Replace (unit 12)

```yaml
    - SSL_CERT_FILE  # by sentry-sdk
```

  by

```yaml
    - SSL_CERT_FILE  # by sentry-sdk, and to fetch the programs of its release
```

- Replace (unit 12)
  <!-- beyond the plan; approved with pull request 1827 -->

```yaml
    - hmz-daemon  # this machine's daemon, where none is present
```

  by

```yaml
    - hmz-daemon  # this machine's daemon, where none is present; and `--version`: whether the one of its release runs here
```

- Replace (unit 12)

```yaml
    - ps  # the probe: whether the daemon it found still runs
```

  by

```yaml
    - ps  # the probe: whether the daemon it found still runs; and here, where there is no /proc, what the daemon or a runner was started from
```

- Replace (unit 12)
  <!-- beyond the plan; approved with pull request 1827 -->

```yaml
    - signal://0  # whether a daemon's process is alive, nothing sent: the one this machine's daemon.json names; on an ssh host, by its probe, the one there
```

  by

```yaml
    - signal://0  # whether a daemon's process is alive, nothing sent: the one this machine's daemon.json names; the same of a runner its record names; on an ssh host, by its probe, the one there
```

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

### Requirement: REQ-SDK-011 The connector it runs (unit 12)

WHEN the SDK runs `hmz-connector` on this machine, the SDK SHALL run the file that the setting `connector` names or, where it names none, the first `hmz-connector` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-connector` of another version on `PATH`, one of the SDK's version in its programs directory, and no setting `connector`
- **WHEN** a program dials a `p2p` route
- **THEN** the one in the programs directory runs

#### Scenario: Named by the user
- **GIVEN** the setting `connector` naming a file
- **WHEN** a program dials a `p2p` route
- **THEN** that file runs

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

### Requirement: REQ-SDK-016 What provisioning puts on a machine (unit 12)

WHEN a caller provisions a machine, the SDK SHALL put the `hmz-daemon`, the `hmz-connector` and the four `coganchor` builds of its own release in `${XDG_DATA_HOME}/hmz/programs/<version>/` of that machine.

#### Scenario: Nothing there yet
- **GIVEN** a released `hmz-sdk` and a machine without programs
- **WHEN** a caller calls `Programs.provision`
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory, each executable
- **AND** the answer's `how` is `fetched` or `pushed`

#### Scenario: There already
- **GIVEN** those programs on the machine
- **WHEN** a caller calls `Programs.provision` again
- **THEN** nothing is downloaded, and the answer's `how` is `there`

### Requirement: REQ-SDK-017 Nothing of Python on a machine it provisions (unit 12)

The SDK SHALL put no Python, no Python package and no `uv` on a machine that it provisions.

#### Scenario: This machine
- **GIVEN** a released `hmz-sdk`, and this machine without programs
- **WHEN** a caller calls `Programs.provision`
- **THEN** the programs are there, and no Python, no Python package and no `uv` is on it that was not there before

#### Scenario: A machine without Python (unit 22)
- **GIVEN** a machine with neither Python nor `uv`
- **WHEN** a caller provisions it
- **THEN** the programs are there, and it still has neither Python nor `uv`

### Requirement: REQ-SDK-018 An archive that is not the release's (unit 12)

IF the SHA-256 of an archive is not the one that the installed `hmz-sdk` states for it, THEN the SDK SHALL unpack nothing of it, leave the programs directory as it was, and raise `Untrusted`.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** a caller provisions a machine with it
- **THEN** `Untrusted` is raised
- **AND** the machine has no directory of that version

### Requirement: REQ-SDK-019 Programs whole or not there (unit 12)

WHILE it puts programs on a machine, the SDK SHALL leave `${XDG_DATA_HOME}/hmz/programs/<version>/` absent until every one of them is written, and then make it by one rename.

#### Scenario: Cut off halfway (unit 22)
- **GIVEN** a caller provisioning a machine
- **WHEN** the connection to it ends before the archive is unpacked
- **THEN** the directory of that version does not exist
- **AND** provisioning it again succeeds

#### Scenario: Two callers at once
- **GIVEN** a machine without programs
- **WHEN** two callers provision it at the same time
- **THEN** both succeed, and one whole set of the programs is there

### Requirement: REQ-SDK-020 A daemon that runs is left alone (unit 12)

WHILE a daemon runs on a machine, the SDK SHALL neither stop it nor change or remove the programs that it was started from.

#### Scenario: A daemon of an earlier release
- **GIVEN** a daemon started from the programs of an earlier release
- **WHEN** a caller provisions that machine, and then calls `Programs.remove` with `keep=1`
- **THEN** the daemon still runs, and its programs are still there

### Requirement: REQ-SDK-021 Programs of earlier releases (unit 12)

WHEN it has put the programs of its release on a machine, the SDK SHALL remove those of every other release there but the one put there last before it and those that a running daemon, a running flow runner or the user's login service was started from or names.

#### Scenario: The third release
- **GIVEN** the programs of releases A and B, put there in that order, no daemon and no flow runner running, and no login service
- **WHEN** a caller puts those of C there
- **THEN** those of B and C are there, and those of A are not

#### Scenario: A runner that outlived its daemon
- **GIVEN** a flow runner that was started from the programs of release A and still runs, and no daemon running
- **WHEN** a caller puts the programs of releases B and C on that machine
- **THEN** those of A are still there

#### Scenario: An installed service
- **GIVEN** a login service that names the `hmz-daemon` of release A
- **WHEN** a caller puts the programs of releases B and C on that machine
- **THEN** those of A are still there

### Requirement: REQ-SDK-022 No download unasked (unit 12)

The SDK SHALL download programs only as a caller provisions a machine or as it reaches one under `REQ-SDK-014` or `REQ-SDK-015`.

#### Scenario: No daemon to start
- **GIVEN** a released `hmz-sdk`, no `hmz-daemon` of its version on this machine, and no daemon running
- **WHEN** a program calls `Client.local`
- **THEN** it raises `OSError`, whose message names the archive and the directory it belongs in
- **AND** nothing is downloaded

### Requirement: REQ-SDK-023 A machine no build is for (unit 12)

IF its release has no build for the system and architecture of a machine, THEN the SDK SHALL raise `Unsupported`, naming both, and change nothing on that machine.

#### Scenario: Another architecture
- **GIVEN** a Linux machine of architecture `riscv64`
- **WHEN** a caller provisions it
- **THEN** `Unsupported` is raised, and its message holds `linux` and `riscv64`

### Requirement: REQ-SDK-024 An SDK of no release (unit 12)

IF the SDK runs from a checkout, THEN `Programs.provision` SHALL raise `Unfetched` and change nothing.

#### Scenario: Provisioning from a checkout
- **GIVEN** `hmz-sdk` of version `0.0.0`
- **WHEN** a caller calls `Programs.provision`
- **THEN** `Unfetched` is raised, and nothing is downloaded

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

### Requirement: REQ-SDK-028 Programs of another platform (unit 12)

IF the `hmz-daemon` of its version is on a machine and does not run there, THEN the SDK SHALL leave it as it is and raise `Unsupported`, saying that the directory holds the programs of another platform.

#### Scenario: A home on two architectures
- **GIVEN** a home directory shared by an `x86_64` and an `aarch64` machine, provisioned from the first
- **WHEN** a caller provisions the second
- **THEN** `Unsupported` is raised, and the first machine's programs are unchanged

## REMOVED Requirements

### Requirement: REQ-SDK-007 Python of a daemon it starts (unit 30)
- **Reason:** the daemon makes its own Python. `HMZ_PYTHON` still reaches it, as the rest of the caller's environment does.
- **Migration:** none for a program that calls the SDK. A flow that used other packages of the caller's Python states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names that Python.

## ADDED Invariants

### Invariant: INV-SDK-004 Nothing downloaded runs unchecked (unit 12)
- **Category:** `security`
- **Verification:** `contract`

The SDK SHALL download programs over `https` alone, redirects included, and have nothing of what was downloaded run, on whichever machine, before its SHA-256 was found to be the one that the installed `hmz-sdk` states.
