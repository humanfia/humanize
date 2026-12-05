# hmz-daemon(1)

The Humanize Protocol: the command `hmz daemon`. Normative; cited by the tag [HMZ-DAEMON]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-daemon - run, reach and install this machine's daemon, and keep its secrets

## 2. SYNOPSIS

```text
hmz daemon -h
hmz daemon serve [--listen <spec>]...
hmz daemon connect --stdio [--route <route>]
hmz daemon install
hmz daemon uninstall
hmz daemon secrets list [<common>]
hmz daemon secrets generate <name> [<common>]
hmz daemon secrets rotate <name> [<common>]
hmz daemon secrets revoke <name> [<common>]
```

**2.1** `hmz daemon` MUST take a subcommand, `serve`, `connect`, `install`, `uninstall` or
`secrets`; anything else MUST be a usage error.

**2.2** `hmz daemon` MUST have no subcommand `pair` and no subcommand `devices`.

**2.3** `<spec>` MUST be a listener spec (Section 16.3 of [CONCEPTS]), `<route>` a route (Section
16.2 of [CONCEPTS]), and `<name>` a secret name (Section 16.4 of [CONCEPTS]).

**2.4** `<common>` MUST stand for the options every declared command takes, `--json`, `--daemon
<name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]); `hmz daemon secrets`
and every command under it are declared commands, though `hmz daemon` is not.

## 3. DESCRIPTION

### 3.1. `hmz daemon serve`

**3.1.1** `hmz daemon serve` MUST run this machine's daemon in its own process, in the foreground
(Section 4.1 of [DAEMON-PROCESSES]), listening on its socket, on every listener `listen` names (Section
5.8 of [DAEMON-SETTINGS]) and on every `--listen` (Section 3.4 of [DAEMON-NETWORK]), until it receives `SIGINT` or
`SIGTERM`; it MUST ignore `SIGHUP`.

**3.1.2** `hmz daemon serve` MUST write `hmz daemon: listening on <route>` and a line feed to
standard output, flushed, as each listener opens, `<route>` the listener's route (Section 3.4.4 of
[DAEMON-NETWORK]).

**3.1.3** Where a daemon is already running, `hmz daemon serve` MUST write `hmz: a daemon is already
running (pid <pid>)` to standard error and exit with status 1.

**3.1.4** Where the daemon cannot listen for another reason, `hmz daemon serve` MUST write `hmz: the
daemon cannot be reached: <why>` to standard error and exit with status 1.

### 3.2. `hmz daemon connect --stdio`

**3.2.1** `hmz daemon connect --stdio` MUST carry its standard input to this machine's daemon and
what the daemon answers to its standard output, after the line `{"hmz":"stdio/1"}`, starting the
daemon where none runs, until either side ends; it is the command an `ssh` or a `wsl` route runs
(Section 6.3.1 and Section 8.3 of [CLI-RUNTIME]).

**3.2.2** Where the daemon cannot be reached or started, `hmz daemon connect --stdio` MUST write
`hmz: the daemon cannot be reached: <why>` to standard error, and where this machine's epics are
held by a daemon of an older, incompatible hmz, a diagnostic beginning `hmz: `, and MUST exit with
status 1.

**3.2.3** On `SIGINT`, unless its disposition was set to ignore when the command started, `hmz
daemon connect --stdio` MUST exit with status 130 without waiting for either side to end and
without writing a traceback.

**3.2.4** `hmz daemon connect --stdio --route <route>` MUST carry its standard input and output in
the same way to the daemon `<route>` reaches, speaking the TLS of an untrusted route itself, so that
its standard streams carry the session in plain lines (Section 6.3.2 of [CLI-RUNTIME]). For an
untrusted `<route>`, the first line of its standard input MUST be `{"secret": "<secret>"}` and is
not carried; without it the command MUST write `hmz: <route> needs the secret of the daemon it
reaches.` to standard error and exit with status 1, and where the daemon refuses the secret it MUST
write `hmz: <route> did not accept this secret.` and exit with status 1.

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

### 3.4. `hmz daemon secrets`

**3.4.1** `hmz daemon secrets` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with
the summary `list, generate, rotate and revoke the secrets that admit clients`, holding `list`,
`generate`, `rotate` and `revoke` in this order, each asking the daemon `--daemon` names the method
of the same name of `secrets` ([METHODS]).

**3.4.2** `hmz daemon secrets list` MUST write one line per secret of the daemon, in the daemon's
order: its name, when it was made and when it last admitted a session, in columns, the last `-` for
a secret never used.

**3.4.3** `hmz daemon secrets generate <name>` MUST make the secret `<name>`, and `hmz daemon
secrets rotate <name>` MUST replace the secret `<name>` with a new one, closing every session the
old one admitted; each MUST write the new secret once, as Section 8.3 states, and no command MUST
show it again.

**3.4.4** `hmz daemon secrets revoke <name>` MUST remove the secret `<name>`, closing every session
it admitted.

**3.4.5** The daemon refuses each of them over an untrusted route; the command MUST then fail with
code `403` and `Secrets are managed over a trusted route.`, as Section 3.9.8 of [HMZ] states of a
refusal. A name already kept MUST be refused by `generate` with code `409` and `There is already a
secret <name>; rotate it instead.`, a name not kept by `rotate` and `revoke` with code `404` and
`There is no secret <name>.`, and a name of the wrong form with code `400` and `<name> is not a
secret name.`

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

#### 4.3.3. `--route` `<route>`

**4.3.3.1** `--route` MUST name the route of the daemon to carry the standard streams to (Section
3.2.4); without it, the daemon of this machine. A value that is not a route MUST be a usage error
saying `<route> is not a route.`

### 4.4. `hmz daemon install`

#### 4.4.1. `-h`, `--help`

**4.4.1.1** `-h` and `--help` MUST write the help of `hmz daemon install` to standard output and
exit with status 0 (Section 3.4.1 of [HMZ]); `hmz daemon install` MUST take no other option.

### 4.5. `hmz daemon uninstall`

#### 4.5.1. `-h`, `--help`

**4.5.1.1** `-h` and `--help` MUST write the help of `hmz daemon uninstall` to standard output and
exit with status 0 (Section 3.4.1 of [HMZ]); `hmz daemon uninstall` MUST take no other option.

### 4.6. `hmz daemon secrets`

#### 4.6.1. `-h`, `--help`

**4.6.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

#### 4.6.2. `list`, `generate`, `rotate` and `revoke`

**4.6.2.1** `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help` MUST act on each of them as
Section 3.9.3, Section 3.9.5 and Section 3.9.6 of [HMZ] state of every declared command; none of
them MUST take another option.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | `serve` was stopped as Section 3.1.1 states; `connect --stdio` ended with either side; `install`, `uninstall` or a command of `secrets` did what it was asked; or a help was written |
| 1 | A refusal of Section 3.1.3, Section 3.1.4, Section 3.2.2, Section 3.2.4, Section 3.3.2, Section 3.3.3, Section 3.3.4 or Section 3.4.5 |
| 2 | A usage error |
| 3 | A command of `secrets` whose daemon cannot be reached, did not answer in time, or went away under a call |
| 130 | `connect --stdio` was interrupted (Section 3.2.3) |

**5.1** `hmz daemon serve` MUST exit with status 0 once stopped as Section 3.1.1 specifies.

**5.2** Every command of `hmz daemon secrets` MUST exit as Section 3.9.8 of [HMZ] states for every
declared command.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `XDG_CONFIG_HOME` | Where `hmz daemon install` writes the systemd unit, as `systemctl --user show-environment` prints it (Section 8.4.2 of [CLI-RUNTIME]) |
| `SHELL`, `PATH`, `UV_TOOL_BIN_DIR` | The environment the daemon of `hmz daemon serve` reads from the login shell (Section 3.6 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock`, `<mdir>/daemon.json`, `<mdir>/daemon.lock`, `<mdir>/daemon.log` | written by the daemon `serve` runs or `connect --stdio` starts | Section 7.6 of [DAEMON-FILES] |
| the settings file | read by `serve`, for `listen`, and by `connect --stdio --route`, for `daemons` and `ice_servers` | Section 5.8 of [DAEMON-SETTINGS], Section 4 of [CLI-RUNTIME] |
| `<data>/secrets.json` | written by the daemon a command of `secrets` asks | [DAEMON-FILES] |
| `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist` | written by `install` and removed by `uninstall`, on macOS | Section 8.4.1 of [CLI-RUNTIME] |
| `<config>/systemd/user/hmz-daemon.service` | written by `install` and removed by `uninstall`, on Linux | Section 8.4.2 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

**8.1** `hmz daemon serve` MUST write to standard output the lines of Section 3.1.2 alone, and
`hmz daemon install` and `hmz daemon uninstall` the line of Section 3.3.1 alone.

**8.2** `hmz daemon connect --stdio` MUST write to standard output, once its session to the daemon
is established, the line `{"hmz":"stdio/1"}` and then what the daemon answers, and nothing else;
refused as Section 3.2.2 or Section 3.2.4 states, it MUST write nothing to standard output.

**8.3** Without `--json`, `hmz daemon secrets generate` and `hmz daemon secrets rotate` MUST write
the secret alone and a line feed to standard output, written as Section 16.4 of [CONCEPTS] writes a
secret, and then `Type this secret into the client now; it is not shown again.` to standard error;
`hmz daemon secrets revoke` MUST write `Revoked.`

**8.4** Under `--json` each command of `hmz daemon secrets` MUST write one document, with the fields
of the following tables.

`hmz daemon secrets list`:

| Field | Type | Holds |
| --- | --- | --- |
| `secrets` | list | the secrets of the daemon |
| `secrets[].name` | string | the name of the secret |
| `secrets[].created` | string | when it was made or last rotated, ISO 8601 |
| `secrets[].used` | string \| null | when it last admitted a session, ISO 8601, or `null` for a secret never used |

`hmz daemon secrets generate` and `hmz daemon secrets rotate`:

| Field | Type | Holds |
| --- | --- | --- |
| `name` | string | the name of the secret |
| `secret` | string | the secret, shown this once |

`hmz daemon secrets revoke`:

| Field | Type | Holds |
| --- | --- | --- |
| `name` | string | the name of the secret revoked |

**8.5** Every diagnostic of Section 3 MUST be written to standard error.

## 9. EXAMPLES

```text
$ hmz daemon serve --listen tcp://0.0.0.0:7443
hmz daemon: listening on tcp://box:7443
```

> Informative: the daemon in the foreground on the machine `box`, reachable beside its socket on
> port 7443 of every address; the route printed is that of Section 3.4.4 of [DAEMON-NETWORK].

```text
$ hmz daemon install
hmz daemon: installed /home/me/.config/systemd/user/hmz-daemon.service
```

> Informative: the daemon kept running from login on, on Linux.

```text
$ hmz daemon secrets generate laptop
mfrg-gzdf-mztw-q2lk-nnwx-ezlo-obyx-e3dt
Type this secret into the client now; it is not shown again.
```

> Informative: a secret named `laptop`, to type into `hmz daemons add` on the laptop.

```text
$ printf '{"secret": "%s"}\n' "$SECRET" | hmz daemon connect --stdio --route tcp://box:7443
```

> Informative: a plain session with the daemon of `box`, its TLS ended by this process.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemons(1)](hmz-daemons.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`../daemon/network.md`](../daemon/network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`../daemon/processes.md`](../daemon/processes.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`../daemon/methods.md`](../daemon/methods.md).
