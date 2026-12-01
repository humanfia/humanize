# hmz-daemons(1)

The Humanize Protocol: the command `hmz daemons`. Normative; cited by the tag
[HMZ-DAEMONS]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-daemons - list, add, pair and remove the daemons of other machines

## 2. SYNOPSIS

```text
hmz daemons list
hmz daemons add <name> [<route>]... [--id <id>] [--replace]
hmz daemons remove <name>
hmz daemons show <name> [--connect]
hmz daemons pair <name> <code> [--device <name>] [--replace]
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz daemons` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list, add, pair and remove the daemons of other machines`.

**3.1.2** `hmz daemons` MUST read and write, in the calling process, the registry: the `daemons` list
of Section 5.6 of [SETTINGS], which no daemon keeps. `list`, `add`, `remove` and `show` without
`--connect` MUST reach no daemon, and `--daemon` MUST change nothing any command of the group does.

**3.1.3** This machine's daemon MUST be named `local`, with no id and the one route `unix:`
([NETWORK]); it is never written to the registry.

### 3.2. `hmz daemons list`

**3.2.1** `hmz daemons list` MUST read this machine's daemon first, then each daemon of the registry
in order.

### 3.3. `hmz daemons add`

**3.3.1** `hmz daemons add <name> <route>...` MUST write the daemon to the registry with `id` `--id`,
`""` where absent, and the routes in the order given.

**3.3.2** It MUST refuse a name already kept, unless `--replace` is given, with code `409` and
`There is already a daemon <name>.`; no route with code `400` and `A daemon needs at least one
route.`; a daemon that cannot be one -- a name or a route of the wrong form, `local` among them --
with code `400` and a message saying why; and a registry that cannot be written with code `500`.

### 3.4. `hmz daemons remove`

**3.4.1** `hmz daemons remove <name>` MUST remove the daemon from the registry. A name not kept MUST
be refused with code `404` and `There is no daemon <name>.`, and `local` with code `400`.

### 3.5. `hmz daemons show`

**3.5.1** `hmz daemons show <name>` MUST read the daemon kept under `<name>`, `local` among them. A
name not kept MUST be refused with code `404` and `There is no daemon <name>.`

### 3.6. `hmz daemons pair`

**3.6.1** `hmz daemons pair <name> <code>` MUST claim the pairing code ([NETWORK]) and write the
daemon it pairs with to the registry under `<name>`. `<code>` given as `-` MUST be read from standard
input, less the white space around it.

**3.6.2** Without `--replace`, a name already kept, `local` among them, MUST be refused as Section
3.3.2 states before anything is claimed. A code that is not one MUST be refused with code `400`; a
claim the daemon refuses with the code and message of its refusal; a daemon claimed that cannot then
be written with code `500`; and where no route opens the command MUST fail as one whose daemon
cannot be reached (Section 3.9.8 of [HMZ]).

### 3.7. The registry's meaning of `--daemon`

**3.7.1** Absent, empty or `local`, the `--daemon` of any declared command MUST name this machine's
daemon, reached over its socket and started where none runs ([PROCESSES]).

**3.7.2** Any other `--daemon <name>` MUST name the daemon the registry keeps under `<name>`. The
command MUST ask that daemon in place of this machine's, reached over its routes ([NETWORK]), `hmz`
never installed on a machine that has none, and let go of as the command ends.

**3.7.3** Where the registry keeps no daemon under `<name>`, the command MUST be refused with code
`404` and `No daemon is kept under the name <name>.`, and exit with status 1. Where the daemon is
kept and cannot be reached, the command MUST fail as Section 3.9.8 of [HMZ] states of a daemon that
cannot be reached, saying how it stands.

## 4. OPTIONS

### 4.1. `hmz daemons`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz daemons list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz daemons add`

#### 4.3.1. `--id` `<id>`

**4.3.1.1** `--id <id>` MUST give the daemon id pinned for the daemon, `""` where absent. Whether
the daemon can be one without an id is the registry's to say (Section 5.6 of [SETTINGS]).

#### 4.3.2. `--replace`

**4.3.2.1** With `--replace`, `hmz daemons add` MUST write over the daemon already kept under
`<name>` and MUST write `Saved` in place of `Added`.

#### 4.3.3. `--json`

**4.3.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.4. `--daemon` `<name>`

**4.3.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.5. `--no-color`

**4.3.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.6. `-h`, `--help`

**4.3.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz daemons remove`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz daemons show`

#### 4.5.1. `--connect`

**4.5.1.1** With `--connect`, `hmz daemons show` MUST reach the daemon as Section 3.7 states;
`state` MUST then be `up`, `version` the version of hmz the daemon runs, and `id` the id kept, or
the daemon's own where none is kept, which is then pinned. Where the daemon cannot be reached it
MUST fail as Section 3.9.8 of [HMZ] states of a daemon that cannot be reached.

#### 4.5.2. `--json`

**4.5.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.3. `--daemon` `<name>`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `--no-color`

**4.5.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.5. `-h`, `--help`

**4.5.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz daemons pair`

#### 4.6.1. `--device` `<name>`

**4.6.1.1** `--device <name>` MUST give the name this machine is paired as on that daemon, this
machine's host name where absent.

#### 4.6.2. `--replace`

**4.6.2.1** With `--replace`, `hmz daemons pair` MUST NOT refuse a name already kept, and MUST
write over the daemon kept under it.

#### 4.6.3. `--json`

**4.6.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.4. `--daemon` `<name>`

**4.6.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.5. `--no-color`

**4.6.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.6. `-h`, `--help`

**4.6.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz daemons` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table. A refusal of Section 3 MUST exit with status 1.

**5.2** `hmz daemons show --connect` and `hmz daemons pair` MUST exit with status 3 where the daemon
they name cannot be reached; no other command of this page exits with status 3.

## 6. ENVIRONMENT

None.

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<config>/settings.toml` | read by every command of this page, and written by `add`, `remove`, `pair` and `show --connect` | Section 4.5 of [FILES], Section 5.6 of [SETTINGS] |

**7.1** The registry MUST be read and written in the process of the command, as Section 4.5 of
[FILES] states of every writer of the settings file.

## 8. STANDARD STREAMS

### 8.1. `hmz daemons list`

**8.1.1** `hmz daemons list` MUST write one line per daemon: its name, the id pinned for it and its
routes separated by spaces, in columns.

**8.1.2** Its JSON document MUST be `{"daemons": [{"name", "id", "routes"}]}`:

| Field | Type | Help |
| --- | --- | --- |
| `daemons` | list | `` this machine's daemon as `local` first, then every daemon kept, in order `` |
| `daemons[].name` | string | `the name the daemon is kept under` |
| `daemons[].id` | string | `the daemon id pinned for it, or empty until it is first reached over a trusted route` |
| `daemons[].routes` | list | `its routes, in the order they are tried` |

### 8.2. `hmz daemons add`

**8.2.1** `hmz daemons add` MUST write `Added`, or `Saved` with `--replace`.

**8.2.2** Its JSON document MUST be the daemon as written, `{"name", "id", "routes"}`:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name the daemon is kept under` |
| `id` | string | `the daemon id pinned for it, or empty until it is first reached over a trusted route` |
| `routes` | list | `its routes, in the order they are tried` |

### 8.3. `hmz daemons remove`

**8.3.1** `hmz daemons remove` MUST write `Removed`, and its JSON document MUST be `{"name":
<name>}`:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name of the daemon that was removed` |

### 8.4. `hmz daemons show`

**8.4.1** `hmz daemons show` MUST write one line per member it knows, its name and its value in
columns, the routes separated by spaces; a member that is `null` MUST be left out.

**8.4.2** Its JSON document MUST be `{"name", "id", "routes", "state", "version"}`, `state` and
`version` being `null` without `--connect`:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name the daemon is kept under` |
| `id` | string | `the daemon id pinned for it, or empty until it is first reached over a trusted route` |
| `routes` | list | `its routes, in the order they are tried` |
| `state` | string \| null | `` `up` once reached with `--connect`; null where it was not asked `` |
| `version` | string \| null | `` the hmz version the daemon runs, where it was reached with `--connect`; null otherwise `` |

### 8.5. `hmz daemons pair`

**8.5.1** `hmz daemons pair` MUST write `Added`, and its JSON document MUST be the daemon as
written:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name the daemon is kept under` |
| `id` | string | `the daemon id pinned for it, or empty until it is first reached over a trusted route` |
| `routes` | list | `its routes, in the order they are tried` |

## 9. EXAMPLES

> Informative:

```text
# list the daemons
hmz daemons list
# print the names `--daemon` takes
hmz daemons list --json | jq -r '.daemons[].name'
# add the host `gpu-box` of your SSH config as the daemon `gpu`
hmz daemons add gpu stdio:ssh://gpu-box
# add a daemon reached over ssh first, then over a TCP port
hmz daemons add gpu stdio:ssh://me@10.0.0.7:2222 tcp://10.0.0.7:41817
# add a daemon reached over the EasyTier entry `lab`, pinning its daemon id
hmz daemons add lab easytier:lab --id abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrst
# add a daemon reached through a relay, then over a WebSocket, pinning its daemon id
hmz daemons add far relay:wss://relay.example/hmz ws://far.example:8443 --id abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrst
# remove the daemon `gpu` from the list; nothing on its machine changes
hmz daemons remove gpu
# print the routes kept for the daemon `gpu`
hmz daemons show gpu
# check that the daemon `gpu` can be reached, and print its version
hmz daemons show gpu --connect
# claim a pairing code and keep its daemon as `gpu`
hmz daemons pair gpu hmz-pair:eyJ2IjoxLC…
# make a pairing code on `gpu-box` over ssh and claim it here, pairing this machine as `laptop`
ssh gpu-box hmz devices pair | hmz daemons pair gpu - --device laptop
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemon(1)](hmz-daemon.1.md), [hmz-devices(1)](hmz-devices.1.md),
[hmz-easytier(1)](hmz-easytier.1.md), [hmz-relay(1)](hmz-relay.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](../runtime/files.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](../runtime/network.md).
- **[PROCESSES]** "The Humanize Protocol: Processes", [`processes.md`](../runtime/processes.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](../runtime/settings.md).
