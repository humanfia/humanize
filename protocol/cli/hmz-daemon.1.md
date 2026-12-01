# hmz-daemon(1)

The Humanize Protocol: the command `hmz daemon`. Normative; cited by the tag [HMZ-DAEMON]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-daemon - run, reach and install this machine's daemon

## 2. SYNOPSIS

```text
hmz daemon -h
hmz daemon serve [--listen <spec>]...
hmz daemon connect --stdio
hmz daemon install
hmz daemon uninstall
```

**2.1** `hmz daemon` MUST take a subcommand, `serve`, `connect`, `install` or `uninstall`; anything
else MUST be a usage error.

**2.2** Making a pairing code and listing and revoking the paired devices are `hmz devices`
([HMZ-DEVICES]): `pair` and `devices` MUST NOT be subcommands of `hmz daemon`.

**2.3** `<spec>` MUST be a listener spec (Section 16.3 of [CONCEPTS]).

## 3. DESCRIPTION

### 3.1. `hmz daemon serve`

**3.1.1** `hmz daemon serve` MUST run this machine's daemon in its own process, in the foreground
(Section 4.1 of [DAEMON-PROCESSES]), listening on its socket, on every listener `listen` names (Section
5.8 of [DAEMON-SETTINGS]) and on every `--listen` (Section 3.4 of [DAEMON-NETWORK]), until it receives `SIGINT` or
`SIGTERM`; it MUST ignore `SIGHUP`.

**3.1.2** `hmz daemon serve` MUST write `hmz daemon: listening on <route>` and a line feed to
standard output, flushed, as each listener opens, `<route>` the listener's route (Section 3.4.7 of
[DAEMON-NETWORK]).

**3.1.3** Where a daemon is already running, `hmz daemon serve` MUST write `hmz: a daemon is already
running (pid <pid>)` to standard error and exit with status 1.

**3.1.4** Where the daemon cannot listen for another reason, `hmz daemon serve` MUST write `hmz: the
daemon cannot be reached: <why>` to standard error and exit with status 1.

### 3.2. `hmz daemon connect --stdio`

**3.2.1** `hmz daemon connect --stdio` MUST carry its standard input to this machine's daemon and
what the daemon answers to its standard output, starting the daemon where none runs (Section 8.3 of
[CLI-RUNTIME]), until either side ends; it is the command a `stdio:` route runs (Section 7.6.3 of
[CLI-RUNTIME]).

**3.2.2** Where the daemon cannot be reached or started, `hmz daemon connect --stdio` MUST write
`hmz: the daemon cannot be reached: <why>` to standard error, and where this machine's epics are
held by a daemon of an older, incompatible hmz, a diagnostic beginning `hmz: `, and MUST exit with
status 1.

**3.2.3** On `SIGINT`, unless its disposition was set to ignore when the command started, `hmz
daemon connect --stdio` MUST exit with status 130 without waiting for either side to end and
without writing a traceback.

### 3.3. `hmz daemon install` and `hmz daemon uninstall`

**3.3.1** `hmz daemon install` and `hmz daemon uninstall` MUST write, enable and start, or stop,
disable and remove, the service of this machine's daemon (Section 8.4 of [CLI-RUNTIME]), and MUST
write `hmz daemon: installed <path>` or `hmz daemon: uninstalled <path>` to standard output,
`<path>` the file of the service.

**3.3.2** On a system other than macOS and Linux, `hmz daemon install` and `hmz daemon uninstall`
MUST write `hmz: hmz daemon install runs on macOS and Linux alone` to standard error and exit with
status 1.

**3.3.3** Where `launchctl` or `systemctl` fails, `hmz daemon install` and `hmz daemon uninstall`
MUST write `hmz: <why>` to standard error and exit with status 1.

**3.3.4** Where no service is installed, `hmz daemon uninstall` MUST write `hmz: no service is
installed at <path>` to standard error and exit with status 1.

## 4. OPTIONS

### 4.1. `hmz daemon`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help` MUST write the help of `hmz daemon`, listing its subcommands, to
standard output and exit with status 0 (Section 3.4.1 of [HMZ]).

### 4.2. `hmz daemon serve`

#### 4.2.1. `-h`, `--help`

**4.2.1.1** `-h` and `--help` MUST write the help of `hmz daemon serve` to standard output and exit
with status 0 (Section 3.4.1 of [HMZ]).

#### 4.2.2. `--listen` `<spec>`

**4.2.2.1** `--listen` MUST be accepted any number of times, each a listener spec (Section 16.3 of
[CONCEPTS]) the daemon listens on beside its socket; another value MUST be a usage error saying
`<spec> is not a listener.`

### 4.3. `hmz daemon connect`

#### 4.3.1. `-h`, `--help`

**4.3.1.1** `-h` and `--help` MUST write the help of `hmz daemon connect` to standard output and
exit with status 0 (Section 3.4.1 of [HMZ]).

#### 4.3.2. `--stdio`

**4.3.2.1** `--stdio` MUST be a flag that takes no value, and MUST be given; `hmz daemon connect`
without it MUST be a usage error.

### 4.4. `hmz daemon install`

#### 4.4.1. `-h`, `--help`

**4.4.1.1** `-h` and `--help` MUST write the help of `hmz daemon install` to standard output and
exit with status 0 (Section 3.4.1 of [HMZ]); `hmz daemon install` MUST take no other option.

### 4.5. `hmz daemon uninstall`

#### 4.5.1. `-h`, `--help`

**4.5.1.1** `-h` and `--help` MUST write the help of `hmz daemon uninstall` to standard output and
exit with status 0 (Section 3.4.1 of [HMZ]); `hmz daemon uninstall` MUST take no other option.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | `serve` was stopped as Section 3.1.1 states; `connect --stdio` ended with either side; `install` or `uninstall` did what it was asked; or a help was written |
| 1 | A refusal of Section 3.1.3, Section 3.1.4, Section 3.2.2, Section 3.3.2, Section 3.3.3 or Section 3.3.4 |
| 2 | A usage error |
| 130 | `connect --stdio` was interrupted (Section 3.2.3) |

**5.1** `hmz daemon serve` MUST exit with status 0 once stopped as Section 3.1.1 specifies.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `XDG_CONFIG_HOME` | Where `hmz daemon install` writes the systemd unit, as `systemctl --user show-environment` prints it (Section 8.4.2 of [CLI-RUNTIME]) |
| `SHELL`, `PATH`, `UV_TOOL_BIN_DIR` | The environment the daemon of `hmz daemon serve` reads from the login shell (Section 3.6 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock`, `<mdir>/daemon.json`, `<mdir>/daemon.lock`, `<mdir>/daemon.log` | written by the daemon `serve` runs or `connect --stdio` starts | Section 7.6 of [DAEMON-FILES] |
| the settings file | read by `serve`, for `listen` | Section 5.8 of [DAEMON-SETTINGS] |
| `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist` | written by `install` and removed by `uninstall`, on macOS | Section 8.4.1 of [CLI-RUNTIME] |
| `<config>/systemd/user/hmz-daemon.service` | written by `install` and removed by `uninstall`, on Linux | Section 8.4.2 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

**8.1** `hmz daemon serve` MUST write to standard output the lines of Section 3.1.2 alone, and
`hmz daemon install` and `hmz daemon uninstall` the line of Section 3.3.1 alone.

**8.2** `hmz daemon connect --stdio` MUST write to standard output what the daemon answers, and
nothing else.

**8.3** Every diagnostic of Section 3 MUST be written to standard error.

## 9. EXAMPLES

```text
$ hmz daemon serve --listen tcp://0.0.0.0:7443
hmz daemon: listening on tcp://box:7443
```

> Informative: the daemon in the foreground on the machine `box`, reachable beside its socket on
> port 7443 of every address; the route printed is that of Section 3.4.7 of [DAEMON-NETWORK].

```text
$ hmz daemon install
hmz daemon: installed /home/me/.config/systemd/user/hmz-daemon.service
```

> Informative: the daemon kept running from login on, on Linux.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-devices(1)](hmz-devices.1.md), [hmz-daemons(1)](hmz-daemons.1.md),
[hmz-relay(1)](hmz-relay.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-DEVICES]** "The Humanize Protocol: the command `hmz devices`", [`hmz-devices.1.md`](hmz-devices.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`../daemon/network.md`](../daemon/network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`../daemon/processes.md`](../daemon/processes.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
