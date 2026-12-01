# hmz-devices(1)

The Humanize Protocol: the command `hmz devices`. Normative; cited by the tag [HMZ-DEVICES]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-devices - list and revoke the devices paired with this daemon

## 2. SYNOPSIS

```text
hmz devices [-h | --help]
hmz devices list [<common>]
hmz devices revoke <name> [<common>]
hmz devices pair [--route <route>]... [--seconds <n>] [<common>]
```

**2.1** `<common>` MUST stand for the options every declared command takes, `--json`,
`--daemon <name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]).

**2.2** `<name>` MUST be the name of a paired device as `hmz devices list` writes it, and `<n>` a
decimal integer.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz devices` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list and revoke the devices paired with this daemon`, holding `list`, `revoke` and `pair`
in this order.

### 3.2. Listing

**3.2.1** `hmz devices list` MUST write one line per device paired with the daemon, in the daemon's
order: its name, its fingerprint, when it was added and when it was last seen, in columns, the last
empty for a device never seen.

### 3.3. Revoking

**3.3.1** `hmz devices revoke <name>` MUST revoke the device `<name>`, closing every connection of
it, and write the number of connections it closed.

### 3.4. Pairing

**3.4.1** `hmz devices pair` MUST make a pairing code ([NETWORK]) carrying each `--route`, where any
is given, and lasting `--seconds` seconds, where it is given; it MUST write the code and a line feed
to standard output, and to standard error when the code expires, in local time.

## 4. OPTIONS

### 4.1. `hmz devices`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz devices` with nothing after it, MUST make the group write
its help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz devices list`

#### 4.2.1. `--json`

**4.2.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.3. `--no-color`

**4.2.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz devices revoke`

#### 4.3.1. `--json`

**4.3.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.3.3. `--no-color`

**4.3.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.4. `hmz devices pair`

#### 4.4.1. `--route` `<route>`

**4.4.1.1** `--route` MAY be given more than once; each `<route>` MUST be carried by the code as a
route by which the device reaches the daemon. Without `--route` the code MUST carry the routes the
daemon listens on.

#### 4.4.2. `--seconds` `<n>`

**4.4.2.1** `--seconds` MUST be how long the code can be claimed for, in seconds; without it, the
daemon's default.

#### 4.4.3. `--json`

**4.4.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.4. `--daemon` `<name>`

**4.4.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.5. `--no-color`

**4.4.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.6. `-h`, `--help`

**4.4.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked |
| 1 | the daemon refused |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 130 | the command was interrupted |

**5.1** Every command of `hmz devices` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.6.1 of [ENVIRONMENT]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 7.6.1 of [FILES] |

## 8. STANDARD STREAMS

**8.1** Without `--json`, `hmz devices revoke` MUST write `Device revoked (<n> sessions closed).`,
`<n>` being the number of connections it closed.

**8.2** Without `--json`, `hmz devices pair` MUST write the code alone on standard output and then
`Claim this code on the device before <time>.` on standard error, `<time>` being when the code
expires in local time, written `<YYYY>-<MM>-<DD> <hh>:<mm>:<ss> <zone>`.

**8.3** Under `--json` each command MUST write one document, with the fields of the following
tables.

`hmz devices list`:

| Field | Type | Holds |
| --- | --- | --- |
| `devices` | list | the paired devices |
| `devices[].name` | string | the name the device was paired as |
| `devices[].fingerprint` | string | fingerprint of the device's certificate |
| `devices[].added` | string | when it was paired, ISO 8601 |
| `devices[].seen` | string \| null | when it last opened a session, ISO 8601, or `null` for a device never seen |

`hmz devices revoke`:

| Field | Type | Holds |
| --- | --- | --- |
| `dropped` | integer | the number of the device's open connections that were closed |

`hmz devices pair`:

| Field | Type | Holds |
| --- | --- | --- |
| `code` | string | the pairing code |
| `expires` | integer | when the code stops being claimable, in seconds since the Unix epoch |

## 9. EXAMPLES

```text
hmz devices list
hmz devices list --json | jq -r '.devices[].name'
hmz devices revoke phone
hmz devices pair --seconds 600
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemon(1)](hmz-daemon.1.md), [hmz-daemons(1)](hmz-daemons.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`../runtime/network.md`](../runtime/network.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment",
  [`../runtime/environment.md`](../runtime/environment.md).
- **[FILES]** "The Humanize Protocol: Files", [`../runtime/files.md`](../runtime/files.md).
