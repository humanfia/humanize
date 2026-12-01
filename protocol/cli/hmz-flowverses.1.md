# hmz-flowverses(1)

The Humanize Protocol: the command `hmz flowverses`. Normative; cited by the tag
[HMZ-FLOWVERSES]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-flowverses - add flowverses and install, update and uninstall their flows

## 2. SYNOPSIS

```text
hmz flowverses list
hmz flowverses show <name>
hmz flowverses add <url> [--name <name>]
hmz flowverses fetch <name>
hmz flowverses remove <name> [-y]
hmz flowverses install <flow> [--version <version>]
hmz flowverses uninstall <flow> [-y]
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz flowverses` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `add flowverses and install, update and uninstall their flows`.

**3.1.2** A `<url>` of `hmz flowverses add` that begins with `./` or `../` MUST be sent to the
daemon whole, taken from the current directory; any other `<url>` MUST be sent as it is written.

### 3.2. `hmz flowverses list` and `hmz flowverses show`

**3.2.1** `hmz flowverses list` MUST read the flowverses and the flows installed out of them.

**3.2.2** `hmz flowverses show <name>` MUST read the flowverse `<name>`.

### 3.3. Changes

**3.3.1** `hmz flowverses add <url>` MUST add the flowverse at `<url>`, named `--name` where it is
given; `hmz flowverses fetch <name>` MUST fetch its index; `hmz flowverses remove <name>` MUST
remove it; `hmz flowverses install <flow>` MUST install `<flow>`, at `--version` where it is given;
and `hmz flowverses uninstall <flow>` MUST uninstall it.

> Informative: `hmz flowverses install <flow>` on a flow already installed updates it to the newest
> release, and with `--version` switches it to that one.

**3.3.2** `hmz flowverses remove` and `hmz flowverses uninstall` MUST first ask as Section 3.9.11 of
[HMZ] states of a declared command that removes what cannot be brought back, in the words the web
interface asks in: `Remove <name> and every flow installed out of it?` and `Uninstall <flow>?`. Each
MUST remove or uninstall only where the answer is yes.

**3.3.3** Where nobody can be asked, `hmz flowverses remove` and `hmz flowverses uninstall` MUST
change nothing, and MUST exit with status 1 as Section 3.9.11 of [HMZ] states.

## 4. OPTIONS

### 4.1. `hmz flowverses`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz flowverses list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz flowverses show`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz flowverses add`

#### 4.4.1. `--name` `<name>`

**4.4.1.1** `--name <name>` MUST name the flowverse added. Where it is absent, the daemon MUST name
it from its URL.

#### 4.4.2. `--json`

**4.4.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.3. `--daemon` `<name>`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `--no-color`

**4.4.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.5. `-h`, `--help`

**4.4.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz flowverses fetch`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--daemon` `<name>`

**4.5.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.3. `--no-color`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `-h`, `--help`

**4.5.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz flowverses remove`

#### 4.6.1. `-y`, `--yes`

**4.6.1.1** `-y` and `--yes` MUST be the same flag. With it, `hmz flowverses remove` MUST NOT ask
and MUST go on as though answered yes, as Section 3.9.11 of [HMZ] states.

#### 4.6.2. `--json`

**4.6.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.3. `--daemon` `<name>`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `--no-color`

**4.6.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.5. `-h`, `--help`

**4.6.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz flowverses install`

#### 4.7.1. `--version` `<version>`

**4.7.1.1** `--version <version>` MUST name the release to install. Where it is absent, the newest
release MUST be installed.

#### 4.7.2. `--json`

**4.7.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.3. `--daemon` `<name>`

**4.7.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.4. `--no-color`

**4.7.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.5. `-h`, `--help`

**4.7.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.8. `hmz flowverses uninstall`

#### 4.8.1. `-y`, `--yes`

**4.8.1.1** `-y` and `--yes` MUST be the same flag. With it, `hmz flowverses uninstall` MUST NOT ask
and MUST go on as though answered yes, as Section 3.9.11 of [HMZ] states.

#### 4.8.2. `--json`

**4.8.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.8.3. `--daemon` `<name>`

**4.8.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.8.4. `--no-color`

**4.8.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.8.5. `-h`, `--help`

**4.8.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the answer to the question of Section 3.3.2 was not yes, or nobody can be asked. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz flowverses` MUST exit as Section 3.9.8 of [HMZ] states of every
declared command, with no status but those of the table.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz flowverses list`

**8.1.1** `hmz flowverses list` MUST write, under the heading `Flowverses`, one line per flowverse:
its name, its URL or `local` where it has none, the count of flows installed out of it, and `Not
fetched yet.` where it is not fetched; and, under the heading `Installed`, one line per installed
flow: its name, its version, its flowverse, and `<version> out` where `updates` holds a newer
version of it. Where no flow is installed, the line under `Installed` MUST be `No flows installed
yet.`.

**8.1.2** Its JSON document MUST hold the flowverses and the installed flows, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `verses` | list | `the flowverses` |
| `verses[].name` | string | `the name of the flowverse` |
| `verses[].url` | string | `where it is fetched from, without credentials; empty for a local one` |
| `verses[].fetched` | boolean | `whether its index has been fetched` |
| `verses[].fixed` | boolean | `whether it is built in and cannot be removed` |
| `verses[].edited` | boolean | `whether something is written into its index, which fetching resets` |
| `verses[].installed` | integer | `how many flows are installed from it` |
| `installed` | list | `the installed flows` |
| `installed[].flow` | string | `` the name the flow is started by, and the name `hmz flowverses install` and `uninstall` take `` |
| `installed[].verse` | string | `the flowverse it was installed from` |
| `installed[].listed` | string | `the name its flowverse lists it under` |
| `installed[].version` | string | `the release installed` |
| `installed[].repo` | string | `the repository the release came from` |
| `installed[].ref` | string | `the git ref of the release` |
| `updates` | list | `the installed flows that have a newer release` |
| `updates[].flow` | string | `the name of the flow` |
| `updates[].from` | string | `the release installed` |
| `updates[].to` | string | `the newest release` |

### 8.2. `hmz flowverses show`

**8.2.1** `hmz flowverses show` MUST write the flowverse's name and its URL, or `local` where it has
none; then, where something is written into its index, `Something is written into it: fetching
resets it to what its repository says.`; then one line per release, flows in the daemon's order
and releases newest first: the flow as `hmz flowverses install` takes it, the version, as
`<version> (pre)` where it is a prerelease, `Installed` where it is the one installed and `-`
otherwise, and its description. Where there is no release it MUST write `This flowverse lists no
flow.` where the flowverse is fetched and `Not fetched yet.` otherwise. Where `skipped` is not
empty it MUST then write `<n> skipped` and, under it, one line per entry of `skipped`: where it is
and why.

**8.2.2** Its JSON document MUST hold the flowverse, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name of the flowverse` |
| `url` | string | `where it is fetched from, without credentials; empty for a local one` |
| `fetched` | boolean | `whether its index has been fetched` |
| `fixed` | boolean | `whether it is built in and cannot be removed` |
| `edited` | boolean | `whether something is written into its index, which fetching resets` |
| `flows` | list | `the flows its index lists` |
| `flows[].listed` | string | `the name the flowverse lists the flow under` |
| `flows[].flow` | string | `` the name `hmz flowverses install` takes for it `` |
| `flows[].installed` | string | `the release installed, or empty` |
| `flows[].releases` | list | `` every release, newest first, each `version`, `description`, `prerelease`, `license`, `repo` and `dependencies` `` |
| `skipped` | list | `` what in the index could not be read, each `at` and `why` `` |

### 8.3. Changes

**8.3.1** `hmz flowverses add`, `fetch`, `remove`, `install` and `uninstall` MUST each write what
the daemon said of the change, or `Done.` where it said nothing.

**8.3.2** The JSON document of each MUST hold `said`, a string, what was done in words, and every
field of Section 8.1.2, as the flowverses and the installed flows stand after the change.

## 9. EXAMPLES

> Informative:

```text
# list the flowverses and the installed flows
hmz flowverses list
# print each installed flow that has a newer release and that release, with jq
hmz flowverses list --json | jq -r '.updates[] | "\(.flow) \(.to)"'
# show the flows and releases the flowverse `official` lists
hmz flowverses show official
# print the flows of `official` that are not installed, with jq
hmz flowverses show official --json | jq -r '.flows[] | select(.installed == "") | .flow'
# add the flowverse kept in the GitHub repository `acme/flows`
hmz flowverses add acme/flows
# add a flowverse from a git URL and keep it under the name `team`
hmz flowverses add https://git.example.com/team/flows.git --name team
# fetch the index of the flowverse `official`
hmz flowverses fetch official
# fetch `official` and print the flows that now have a newer release, with jq
hmz flowverses fetch official --json | jq -r '.updates[].flow'
# remove the flowverse `team` after confirming
hmz flowverses remove team
# remove the flowverse `team` without asking
hmz flowverses remove team -y
# install the newest release of `ralph_loop`, or update it to that release
hmz flowverses install ralph_loop
# install release 1.2.0 of the flow `review` from the flowverse `team`
hmz flowverses install @team/review --version 1.2.0
# uninstall the flow `ralph_loop` after confirming
hmz flowverses uninstall ralph_loop
# uninstall the flow `review` of the flowverse `team` without asking
hmz flowverses uninstall @team/review -y
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-flows(1)](hmz-flows.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
