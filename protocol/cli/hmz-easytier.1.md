# hmz-easytier(1)

The Humanize Protocol: the command `hmz easytier`. Normative; cited by the tag
[HMZ-EASYTIER]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-easytier - list, write and remove this machine's EasyTier networks

## 2. SYNOPSIS

```text
hmz easytier list
hmz easytier set <name> [--node <url>]... [--secret-stdin] [--secret-env <var>]
hmz easytier remove <name>
hmz easytier nodes
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz easytier` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list, write and remove this machine's EasyTier networks`.

**3.1.2** `<name>` MUST name an EasyTier entry of the settings of the daemon's machine (Section 5.10
of [SETTINGS]).

### 3.2. `hmz easytier list`

**3.2.1** `hmz easytier list` MUST read every EasyTier entry, and MUST NOT write any secret.

### 3.3. `hmz easytier set`

**3.3.1** `hmz easytier set <name>` MUST write the entry `<name>` with its nodes and, where one is
given, its secret (Section 4.3).

**3.3.2** Where no `--node` is given, `hmz easytier set` MUST keep the nodes of the entry of that
name, none where there is no such entry.

**3.3.3** The secret MUST NOT be taken from the command line, and MUST NOT be written to either
stream.

**3.3.4** `--secret-stdin` and `--secret-env` given together MUST be refused with code `400` and
``Give `--secret-stdin` or `--secret-env`, not both.``; a variable `--secret-env` names that is not
set MUST be refused with code `400` and `The environment variable <name> is not set.` Either
refusal MUST come before the daemon is asked anything, and MUST write nothing.

### 3.4. `hmz easytier remove`

**3.4.1** `hmz easytier remove <name>` MUST remove the entry.

### 3.5. `hmz easytier nodes`

**3.5.1** `hmz easytier nodes` MUST read every shared EasyTier node ([NETWORK]).

## 4. OPTIONS

### 4.1. `hmz easytier`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz easytier list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz easytier set`

#### 4.3.1. `--node` `<url>`

**4.3.1.1** `--node` MUST be accepted any number of times, each naming a shared node the network
meets through, in the order given.

#### 4.3.2. `--secret-stdin`

**4.3.2.1** `--secret-stdin` MUST read the secret from standard input, less the carriage returns
and line feeds it ends with.

#### 4.3.3. `--secret-env` `<var>`

**4.3.3.1** `--secret-env <var>` MUST read the secret from the environment variable `<var>` of the
command's own process.

#### 4.3.4. `--json`

**4.3.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.5. `--daemon` `<name>`

**4.3.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.6. `--no-color`

**4.3.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.7. `-h`, `--help`

**4.3.7.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz easytier remove`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz easytier nodes`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--daemon` `<name>`

**4.5.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.3. `--no-color`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `-h`, `--help`

**4.5.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz easytier` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table; a refusal of Section 3.3.4 MUST exit with status 1.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| the variable `--secret-env` names | `hmz easytier set` reads the secret from it, in its own process (Section 4.3.3) |

**6.1** The variable `--secret-env` names is named on the command line, and is none of the variables
Section 3.3 of [ENVIRONMENT] lists.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz easytier list`

**8.1.1** `hmz easytier list` MUST write one line per entry: its name, `true` or `false` as a
secret is written, and its nodes separated by spaces, in columns.

**8.1.2** Its JSON document MUST be `{"networks": [{"name", "nodes", "keyed"}]}`, `keyed` a
boolean:

| Field | Type | Help |
| --- | --- | --- |
| `networks` | list | `every EasyTier entry after this command` |
| `networks[].name` | string | `the name of the EasyTier entry` |
| `networks[].nodes` | list | `the shared nodes the network meets through, each a URL such as tcp://host:port` |
| `networks[].keyed` | boolean | `whether a secret is written for the entry; the secret itself is never printed` |

### 8.2. `hmz easytier set`

**8.2.1** `hmz easytier set` MUST write `Saved`, and its JSON document MUST be that of Section
8.1.2, of the entries afterwards:

| Field | Type | Help |
| --- | --- | --- |
| `networks` | list | `every EasyTier entry after this command` |
| `networks[].name` | string | `the name of the EasyTier entry` |
| `networks[].nodes` | list | `the shared nodes the network meets through, each a URL such as tcp://host:port` |
| `networks[].keyed` | boolean | `whether a secret is written for the entry; the secret itself is never printed` |

### 8.3. `hmz easytier remove`

**8.3.1** `hmz easytier remove` MUST write `Removed`, and its JSON document MUST be that of
Section 8.1.2, of the entries afterwards:

| Field | Type | Help |
| --- | --- | --- |
| `networks` | list | `every EasyTier entry after this command` |
| `networks[].name` | string | `the name of the EasyTier entry` |
| `networks[].nodes` | list | `the shared nodes the network meets through, each a URL such as tcp://host:port` |
| `networks[].keyed` | boolean | `whether a secret is written for the entry; the secret itself is never printed` |

### 8.4. `hmz easytier nodes`

**8.4.1** `hmz easytier nodes` MUST write one line per node, in columns: its URL; `up` or `down`
where that is known, else nothing; `<share> up in 24h` where its share of the last 24 hours up is
known, `<share>` a whole percentage followed by `%`, else nothing; its version; and its name.

**8.4.2** Its JSON document MUST be `{"nodes": [{"url", "name", "version", "up", "uptime"}]}`:

| Field | Type | Help |
| --- | --- | --- |
| `nodes` | list | `the shared EasyTier nodes on offer` |
| `nodes[].url` | string | `` the URL to give `--node` `` |
| `nodes[].name` | string | `what the node's monitor calls it: where it is and who runs it` |
| `nodes[].version` | string | `the EasyTier version it runs, or empty where unknown` |
| `nodes[].up` | boolean \| null | `whether it answered last, or null where unknown` |
| `nodes[].uptime` | number \| null | `the share of the last 24 hours it was up, from 0 to 1, or null where unknown` |

## 9. EXAMPLES

> Informative:

```text
# list the EasyTier entries
hmz easytier list
# print the names of the EasyTier entries
hmz easytier list --json | jq -r '.networks[].name'
# add the entry `lab` with a new random secret read from standard input
openssl rand -hex 24 | hmz easytier set lab --node tcp://public.easytier.top:11010 --secret-stdin
# add the entry `lab` with the secret in the environment variable `LAB_SECRET`
hmz easytier set lab --node tcp://public.easytier.top:11010 --secret-env LAB_SECRET
# change the nodes of `lab`, keeping its secret
hmz easytier set lab --node tcp://a.example:11010 --node udp://b.example:11010
# remove the EasyTier entry `lab`
hmz easytier remove lab
# list the shared nodes and how each has stood
hmz easytier nodes
# print the URLs of the shared nodes that are up
hmz easytier nodes --json | jq -r '.nodes[] | select(.up) | .url'
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemons(1)](hmz-daemons.1.md), [hmz-settings(1)](hmz-settings.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment",
  [`environment.md`](../runtime/environment.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](../runtime/network.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](../runtime/settings.md).
