# hmz-runtimes(1)

The Humanize Protocol: the command `hmz runtimes`. Normative; cited by the tag
[HMZ-RUNTIMES]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-runtimes - list, write, check and remove the runtimes environments are put on

## 2. SYNOPSIS

```text
hmz runtimes list
hmz runtimes show <backend> [<name>]
hmz runtimes set <backend> <name> [--set <field=value>]... [--replace]
hmz runtimes remove <backend> <name>
hmz runtimes check <backend> <name>
hmz runtimes hosts
hmz runtimes import [<host>]... [--update]
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4); `hmz runtimes set` takes `--daemon <name>` more than once.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz runtimes` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list, write, check and remove the runtimes environments are put on`.

**3.1.2** `<backend>` MUST name the backend of a runtime and `<name>` the name the runtime is written
under (Section 9 of [DAEMON-SETTINGS]); a runtime is named by both.

### 3.2. `hmz runtimes list` and `hmz runtimes show`

**3.2.1** `hmz runtimes list` MUST read the daemon's own machine, every runtime written, and, for
each backend, the fields a runtime of it takes with their blank values (`blanks`).

**3.2.2** `hmz runtimes show <backend> <name>` MUST read the runtime `<name>` of `<backend>`, each
field `blanks` names for the backend taking the runtime's value where it has one and the blank's
otherwise. Without `<name>` it MUST read the blank's values.

**3.2.3** A `<backend>` that `blanks` does not name MUST be refused with code `400` and `<backend>
is not a runtime backend; the backends are <backends>.`, `<backends>` being the backends of
`blanks` separated by `, `; a runtime that is not written MUST be refused with code `404` and
`There is no <backend> runtime called <name>.`

### 3.3. `hmz runtimes set`

**3.3.1** `hmz runtimes set <backend> <name>` MUST write the runtime `<name>` of `<backend>` with
`fields`, made of each `--set` in order (Section 4.4.1) and of `--replace` (Section 4.4.2).

**3.3.2** `hmz runtimes set` MUST be a command that writes to more than one daemon (Section 3.9.14
of [HMZ]), `--replace` keeping on each daemon the fields that daemon has written.

### 3.4. `hmz runtimes remove` and `hmz runtimes import`

**3.4.1** `hmz runtimes remove <backend> <name>` MUST remove the runtime.

**3.4.2** `hmz runtimes import [<host>]...` MUST write a runtime for each `<host>` of the ssh config
of the daemon's machine, named by its `Host`.

### 3.5. `hmz runtimes check`

**3.5.1** `hmz runtimes check <backend> <name>` MUST have the daemon check the runtime, and MUST
exit with status 4 where what the check found has `reached` false, and 0 otherwise.

### 3.6. `hmz runtimes hosts`

**3.6.1** `hmz runtimes hosts` MUST read every host of the ssh config of the daemon's machine.

## 4. OPTIONS

### 4.1. `hmz runtimes`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz runtimes list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz runtimes show`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz runtimes set`

#### 4.4.1. `--set` `<field=value>`

**4.4.1.1** `--set` MUST be accepted any number of times. A value with no `=`, or with nothing
before its first `=`, MUST be a usage error, written `<value> is not FIELD=VALUE.`

**4.4.1.2** Each `--set <field>=<value>` MUST be read by the value `blanks` (Section 3.2.1) holds
for `<field>`:

- for a number, `<value>` as an integer, else as a decimal number;
- for a list, `<value>` added as one item, or the whole list where `<value>` is a JSON array;
- for an object, `<value>` as `<key>=<member>` added as one member, or the whole object where
  `<value>` is a JSON object;
- for a list or an object, an empty `<value>` as none;
- otherwise, and for a number that reads as neither, `<value>` as text.

#### 4.4.2. `--replace`

**4.4.2.1** With `--replace`, where a runtime of that backend and name is written, `fields` MUST
start from that runtime's fields, and a field a `--set` names MUST be what this command line says of
it alone. Without `--replace`, `fields` MUST hold the fields of the command line alone.

#### 4.4.3. `--json`

**4.4.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.4. `--daemon` `<name>`

**4.4.4.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.4.5. `--no-color`

**4.4.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.6. `-h`, `--help`

**4.4.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz runtimes remove`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--daemon` `<name>`

**4.5.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.3. `--no-color`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `-h`, `--help`

**4.5.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz runtimes check`

#### 4.6.1. `--json`

**4.6.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.3. `--no-color`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz runtimes hosts`

#### 4.7.1. `--json`

**4.7.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.2. `--daemon` `<name>`

**4.7.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.3. `--no-color`

**4.7.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.4. `-h`, `--help`

**4.7.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.8. `hmz runtimes import`

#### 4.8.1. `--update`

**4.8.1.1** With `--update`, `hmz runtimes import` MUST update a runtime already written for a
`<host>`, as that host stands in the ssh config.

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
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 4 | `hmz runtimes check` alone: the runtime did not answer. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz runtimes` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table; `hmz runtimes set` given `--daemon` more than once
MUST exit as Section 3.9.14 of [HMZ] states.

**5.2** `hmz runtimes check` MUST exit with status 4 where the runtime did not answer (Section
3.5.1); no other command of this page exits with status 4.

**5.3** A refusal of Section 3.2.3 MUST exit with status 1.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz runtimes list`

**8.1.1** `hmz runtimes list` MUST write a line for the daemon's own machine, `local` and its host
name, then one line per runtime in the daemon's order: its backend, its name and how it was made,
in columns.

**8.1.2** Its JSON document MUST be `{"local", "runtimes": [{"backend", "name", "made", "fields"}],
"blanks"}`, `fields` being every member of the runtime other than `backend`, `name` and `made`:

| Field | Type | Help |
| --- | --- | --- |
| `local` | object | `the daemon's own machine, where work runs that names no runtime: host, system, machine, cpus, and memory in bytes` |
| `runtimes` | list | `every runtime written down after this command, in the daemon's order` |
| `runtimes[].backend` | string | `the runtime's backend: ssh, docker, swarm, apple-container or slurm` |
| `runtimes[].name` | string | `the name the runtime is written down under` |
| `runtimes[].made` | string | `` how the runtime came to be written down: `typed`, or `imported` from the SSH config `` |
| `runtimes[].fields` | object | `` the runtime's other fields by name, as `--set` takes them `` |
| `blanks` | object | `for each backend, every field a runtime of it has, with the value the field has when it is not set` |

### 8.2. `hmz runtimes show`

**8.2.1** `hmz runtimes show` MUST write one line `<field>=<value>` for each field it read (Section
3.2.2); a value that is not text MUST be written as JSON.

**8.2.2** Its JSON document MUST be `{"backend", "name", "made", "fields"}`, `name` and `made` being
`null` without `<name>`:

| Field | Type | Help |
| --- | --- | --- |
| `backend` | string | `the runtime's backend: ssh, docker, swarm, apple-container or slurm` |
| `name` | string \| null | `the runtime's name, or null where only a backend was named` |
| `made` | string \| null | `` how the runtime was made, `typed` or `imported`, or null where only a backend was named `` |
| `fields` | object | `every field of the runtime by name, the ones it does not set at their defaults` |

### 8.3. `hmz runtimes set`

**8.3.1** `hmz runtimes set` MUST write `Saved`.

**8.3.2** Its JSON document MUST be `{"runtimes": [...]}`, every runtime written afterwards, as
`list` writes them:

| Field | Type | Help |
| --- | --- | --- |
| `runtimes` | list | `every runtime written down after this command, in the daemon's order` |
| `runtimes[].backend` | string | `the runtime's backend: ssh, docker, swarm, apple-container or slurm` |
| `runtimes[].name` | string | `the name the runtime is written down under` |
| `runtimes[].made` | string | `` how the runtime came to be written down: `typed`, or `imported` from the SSH config `` |
| `runtimes[].fields` | object | `` the runtime's other fields by name, as `--set` takes them `` |

### 8.4. `hmz runtimes remove`

**8.4.1** `hmz runtimes remove` MUST write `Removed`, and its JSON document MUST be that of Section
8.3.2:

| Field | Type | Help |
| --- | --- | --- |
| `runtimes` | list | `every runtime written down after this command, in the daemon's order` |
| `runtimes[].backend` | string | `the runtime's backend: ssh, docker, swarm, apple-container or slurm` |
| `runtimes[].name` | string | `the name the runtime is written down under` |
| `runtimes[].made` | string | `` how the runtime came to be written down: `typed`, or `imported` from the SSH config `` |
| `runtimes[].fields` | object | `` the runtime's other fields by name, as `--set` takes them `` |

### 8.5. `hmz runtimes check`

**8.5.1** `hmz runtimes check` MUST write one line per member of what the check found, its name and
its value in columns, text as it is and anything else as JSON.

**8.5.2** Its JSON document MUST hold those members:

| Field | Type | Help |
| --- | --- | --- |
| `reached` | boolean | `whether the runtime answered at all` |
| `said` | string | `why it did not answer, in its own words; empty where it did` |
| `home` | string | `the home directory of the login, for an ssh host` |
| `cpus` | number | `how many CPUs it has` |
| `memory` | integer | `its memory in bytes` |
| `gpus` | list | `its GPUs, by device id` |
| `usable` | list \| null | `the GPUs that answer, for a docker daemon whose host could be asked; null where it could not` |
| `gpu_memory` | integer | `the memory of its smallest GPU in bytes, or 0 where unknown` |
| `runtimes` | list | `the OCI runtimes a docker daemon offers, its default first` |
| `version` | string | `the version of the docker daemon, of Apple's container system, or of Slurm` |
| `short` | list | `what the runtime was written down as handing out that it has not got` |
| `nodes` | list | `the host names of a swarm's or a Slurm partition's nodes that can be given work` |

### 8.6. `hmz runtimes hosts`

**8.6.1** `hmz runtimes hosts` MUST write one line per host: its alias, the machine it reaches, its
user, its port, and `Saved` where `saved` is true, in columns.

**8.6.2** Its JSON document MUST hold those hosts:

| Field | Type | Help |
| --- | --- | --- |
| `hosts` | list | `every Host of ~/.ssh/config on the daemon's machine, as ssh resolves it` |
| `hosts[].alias` | string | `the name the SSH config gives the host` |
| `hosts[].host` | string | `the machine it reaches (HostName)` |
| `hosts[].user` | string | `the user it logs in as` |
| `hosts[].port` | integer | `the port it dials` |
| `hosts[].identity_files` | list | `the key files the SSH config names for it; empty where ssh picks its own` |
| `hosts[].proxy_jump` | string | `the host it is reached through, or empty` |
| `hosts[].saved` | boolean | `whether an ssh runtime of that name is already written down` |

### 8.7. `hmz runtimes import`

**8.7.1** `hmz runtimes import` MUST write `Imported`, and its JSON document MUST be that of
Section 8.3.2:

| Field | Type | Help |
| --- | --- | --- |
| `runtimes` | list | `every runtime written down after this command, in the daemon's order` |
| `runtimes[].backend` | string | `the runtime's backend: ssh, docker, swarm, apple-container or slurm` |
| `runtimes[].name` | string | `the name the runtime is written down under` |
| `runtimes[].made` | string | `` how the runtime came to be written down: `typed`, or `imported` from the SSH config `` |
| `runtimes[].fields` | object | `` the runtime's other fields by name, as `--set` takes them `` |

## 9. EXAMPLES

> Informative:

```text
# list the runtimes
hmz runtimes list
# print every field an ssh runtime has, with its default
hmz runtimes list --json | jq '.blanks.ssh'
# print the fields of the ssh runtime `gpu-box`
hmz runtimes show ssh gpu-box
# print every field a docker runtime takes, with its default
hmz runtimes show docker
# add the ssh host 10.0.0.7 as the runtime `gpu-box`, logging in as `me` on port 2222
hmz runtimes set ssh gpu-box --set host=10.0.0.7 --set user=me --set port=2222
# add a docker runtime `lab` on the daemon reached through the ssh runtime `gpu-box`, with a default image and GPUs 0 and 1
hmz runtimes set docker lab --set endpoint=ssh:gpu-box --set image=ubuntu:24.04 --set gpus=0 --set gpus=1
# change `gpu-box` to pass ssh the option `Compression=yes`, keeping its other fields
hmz runtimes set ssh gpu-box --replace --set options=Compression=yes
# add a Slurm runtime `cluster` on partition `gpu`, account `lab`, with a four-hour time limit
hmz runtimes set slurm cluster --set partition=gpu --set account=lab --set time=04:00:00
# change the docker runtime `lab`: clear its GPUs and give its run arguments as a JSON array
hmz runtimes set docker lab --replace --set gpus= --set 'run_args=["--shm-size", "8g"]'
# remove the ssh runtime `gpu-box`
hmz runtimes remove ssh gpu-box
# check that the ssh runtime `gpu-box` answers, and print what it has
hmz runtimes check ssh gpu-box
# print the GPUs the docker runtime `lab` reports
hmz runtimes check docker lab --json | jq .gpus
# list the hosts of the SSH config
hmz runtimes hosts
# print the hosts of the SSH config not yet saved as runtimes
hmz runtimes hosts --json | jq -r '.hosts[] | select(.saved | not) | .alias'
# import the hosts `gpu-box` and `build-box` of the SSH config as ssh runtimes
hmz runtimes import gpu-box build-box
# bring the runtime imported from `gpu-box` up to date with the SSH config
hmz runtimes import gpu-box --update
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-chat(1)](hmz-chat.1.md), [hmz-exec(1)](hmz-exec.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
