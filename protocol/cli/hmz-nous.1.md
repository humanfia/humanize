# hmz-nous(1)

The Humanize Protocol: the command `hmz nous`. Normative; cited by the tag
[HMZ-NOUS]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-nous - list, scan and write nous: models, tries and fallbacks

## 2. SYNOPSIS

```text
hmz nous list [--concrete]
hmz nous scan
hmz nous set <name> [--tries <n>] [--policy <policy>] [--timeout <seconds>] [--graph <graph>]...
             [--then <graph>]... [--no-then]
hmz nous rename <name> <to>
hmz nous clear <name>
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4); `hmz nous set` takes `--daemon <name>` more than once.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz nous` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`list, scan and write nous: models, tries and fallbacks`. A nous is that of Section 4 of [CONCEPTS],
written as Section 7 of [DAEMON-SETTINGS] states.

**3.1.2** A command of this page that finds, after its line was parsed, that the line cannot be read
MUST end as the usage error that Section 3.9.9 of [HMZ] states, and MUST NOT have written anything
to the daemon.

### 3.2. `hmz nous list` and `hmz nous scan`

**3.2.1** `hmz nous list` MUST read every nous written and every concrete nous.

**3.2.2** `hmz nous scan` MUST have the daemon scan the harnesses for concrete nous. A harness that
would not answer MUST NOT change the exit status.

### 3.3. `hmz nous set`

**3.3.1** `hmz nous set <name>` MUST write the nous `<name>` with, for each of `tries`, `policy`,
`timeout`, `graph` and `then`, what its option gave or, where the option is absent, what was
written of it, so that what the line does not say stays as it was written.

**3.3.2** `--graph` and `--then` MUST each be read as a graph: given once with a value that begins
with `{`, `[` or `"`, that value read as JSON; otherwise the nous given, one alone as that nous and
two or more, in the order given or separated by commas, as a list of nous. A value that is to be
read as JSON and is not JSON MUST be a usage error (3.1.2).

**3.3.3** `hmz nous set` MUST be a command that writes to more than one daemon (Section 3.9.14 of
[HMZ]), what stays as it was written (3.3.1) being what each daemon has written of the nous.

### 3.4. `hmz nous rename` and `hmz nous clear`

**3.4.1** `hmz nous rename <name> <to>` MUST rename the nous `<name>` to `<to>`.

**3.4.2** `hmz nous clear <name>` MUST remove what is written of the nous `<name>`.

## 4. OPTIONS

### 4.1. `hmz nous`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz nous list`

#### 4.2.1. `--concrete`

**4.2.1.1** `--concrete` MUST write, in place of the lines of Section 8.1.1, each concrete nous,
one a line.

#### 4.2.2. `--json`

**4.2.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.3. `--daemon` `<name>`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `--no-color`

**4.2.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.5. `-h`, `--help`

**4.2.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz nous scan`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz nous set`

#### 4.4.1. `--tries` `<n>`

**4.4.1.1** `--tries <n>` MUST set `tries` to the integer `<n>`; a `<n>` that is not an integer
MUST be a usage error.

#### 4.4.2. `--policy` `<policy>`

**4.4.2.1** `--policy <policy>` MUST set `policy` to `<policy>`.

#### 4.4.3. `--timeout` `<seconds>`

**4.4.3.1** `--timeout <seconds>` MUST set `timeout` to the number `<seconds>`, `0` being no
limit; a `<seconds>` that is not a number MUST be a usage error.

#### 4.4.4. `--graph` `<graph>`

**4.4.4.1** `--graph <graph>` MUST set `graph` to the graph Section 3.3.2 reads, and MAY be
given more than once.

#### 4.4.5. `--then` `<graph>`

**4.4.5.1** `--then <graph>` MUST set `then` to the graph Section 3.3.2 reads, and MAY be given
more than once.

#### 4.4.6. `--no-then`

**4.4.6.1** `--no-then` MUST write no `then`, whatever `--then` gives.

#### 4.4.7. `--json`

**4.4.7.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.8. `--daemon` `<name>`

**4.4.8.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.4.9. `--no-color`

**4.4.9.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.10. `-h`, `--help`

**4.4.10.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz nous rename`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--daemon` `<name>`

**4.5.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.3. `--no-color`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `-h`, `--help`

**4.5.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz nous clear`

#### 4.6.1. `--json`

**4.6.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.3. `--no-color`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz nous` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table; `hmz nous set` given `--daemon` more than once MUST
exit as Section 3.9.14 of [HMZ] states.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz nous list`

**8.1.1** `hmz nous list` MUST write one line per nous written, in the daemon's order, in
columns: its name; `Virtual` or `Concrete`; its tries and policy as `<tries> more goes, <policy>`;
its limit as `at most <timeout>s`, or `no limit` where it has none; its graph, or `-` where it has
none; and its `then`, or `nowhere` where it has none.

**8.1.2** A graph in which every node uses one nous and goes on, for any fault, to the next MUST be
written as those nous separated by commas, and any other graph as JSON.

**8.1.3** The JSON document of every command of `hmz nous` MUST hold every nous written and
`concrete`, the concrete nous, as they then stand, and `failed` where the command is `hmz nous
scan`. Its fields are these:

| Field | Type | Help |
| --- | --- | --- |
| `nous` | list | `every nous that has something written of it` |
| `nous[].name` | string | `` the nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one `` |
| `nous[].virtual` | boolean | `whether it is a virtual nous, a name for a graph of other nous` |
| `nous[].tries` | integer | `how many more goes a turn that fails there is given` |
| `nous[].policy` | string | `` how long is waited between tries, one of `policies` `` |
| `nous[].timeout` | number | `the limit of a turn in seconds, 0 for no limit` |
| `nous[].graph` | object \| null | `the graph a virtual nous stands for, null for a concrete nous` |
| `nous[].graph.start` | string | `id of the node a turn starts at` |
| `nous[].graph.nodes` | list | `` the nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other) `` |
| `nous[].then` | object \| null | `the graph a turn goes to once its tries are spent, in the same shape, or null for nowhere` |
| `policies` | list | `` the ways of waiting between tries, each `name` and `about` `` |
| `default` | string | `the policy used where none is given` |
| `strategies` | list | `` the ways a balance node picks among its members, each `name` and `about` `` |
| `faults` | list | `` every fault an edge of a graph can be for, and `*` for any other `` |
| `concrete` | list | `every concrete nous the installed harnesses and the accounts run, without an effort` |
| `scanning` | boolean | `whether a scan of the harnesses is going on` |

### 8.2. `hmz nous scan`

**8.2.1** `hmz nous scan` MUST write `<n> concrete nous of <m> harnesses.` to standard output,
`<n>` being the count of concrete nous and `<m>` the count of harnesses they are of.

**8.2.2** Without `--json`, it MUST write to standard error, for each harness that would not
answer, the line `<harness> would not answer: <why>`, `<harness>` being `<cli>@<account>` where it
was asked as an account and `<cli>` otherwise.

**8.2.3** Its JSON document MUST be that of Section 8.1.3, with `failed` besides:

| Field | Type | Help |
| --- | --- | --- |
| `failed` | list | `the harnesses that would not answer` |
| `failed[].cli` | string | `the harness` |
| `failed[].account` | string | `the account it was asked as, empty for the machine's own sign-in` |
| `failed[].why` | string | `why it would not answer` |

### 8.3. `hmz nous set`

**8.3.1** `hmz nous set` MUST write `Saved.`.

**8.3.2** Its JSON document MUST be that of Section 8.1.3.

### 8.4. `hmz nous rename`

**8.4.1** `hmz nous rename` MUST write `Renamed`.

**8.4.2** Its JSON document MUST be that of Section 8.1.3.

### 8.5. `hmz nous clear`

**8.5.1** `hmz nous clear` MUST write `Removed`.

**8.5.2** Its JSON document MUST be that of Section 8.1.3.

## 9. EXAMPLES

> Informative:

```text
# list every nous that has tries, a limit or a graph written
hmz nous list
# list every model an agent can be given
hmz nous list --concrete
# print the names of the ways of waiting with jq
hmz nous list --json | jq -r '.policies[].name'
# ask every harness what it runs and print how many concrete nous were found
hmz nous scan
# print the harnesses that would not answer, with jq
hmz nous scan --json | jq '.failed'
# give turns on that model three more goes and ten minutes each
hmz nous set claude/claude-opus-4-1 --tries 3 --timeout 600
# make the virtual nous `careful`, which tries one model and then the other
hmz nous set careful --graph claude/claude-opus-4-1 --graph codex/gpt-6-sol --tries 1
# send a turn to `careful` once its tries on that model are spent
hmz nous set claude/claude-haiku-4-5 --then careful
# make the virtual nous `fast`, which balances turns between two models
hmz nous set fast --graph '{"start": "a", "nodes": [{"id": "a", "balance": "round-robin", "among": [{"nous": "claude/claude-haiku-4-5", "weight": 1}, {"nous": "codex/gpt-6-luna", "weight": 1}]}]}'
# rename the virtual nous `careful` to `slow`
hmz nous rename careful slow
# remove the virtual nous `careful`
hmz nous clear careful
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-accounts(1)](hmz-accounts.1.md), [hmz-exec(1)](hmz-exec.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
