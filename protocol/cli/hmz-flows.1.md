# hmz-flows(1)

The Humanize Protocol: the command `hmz flows`. Normative; cited by the tag [HMZ-FLOWS]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-flows - list flows, show what one declares, check and set up an epic

## 2. SYNOPSIS

```text
hmz flows list [-w <dir>]
hmz flows show <name> [-w <dir>]
hmz flows backends
hmz flows check <flow> [-a <role=agent>]... [-e <role=env>]... [-p <key=value>]...
                [--profile-flow] [--profile-environment] [--backup <name>]... [--resume]
                [-w <dir>]
hmz flows setup <flow> [-a <role=agent>]... [-e <role=env>]... [-p <key=value>]...
                [--profile-flow] [--profile-environment] [--backup <name>]... [-w <dir>]
hmz flows fork <flow> [-w <dir>]
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

**2.2** `-a` and `--agents`, `-e` and `--envs`, and `-p` and `--params` MUST each be the same
option, each accepted any number of times.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz flows` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`list flows, show what one declares, check and set up an epic`.

**3.1.2** A `<flow>` of `hmz flows check` that begins with `./` or `../` MUST be sent to the daemon
whole, taken from the current directory; any other `<flow>` MUST be sent as it is written.

### 3.2. `hmz flows list`

**3.2.1** `hmz flows list` MUST read every flow on offer in the workspace, in the daemon's order.

### 3.3. `hmz flows show`

**3.3.1** `hmz flows show <name>` MUST read what the flow `<name>` declares and what the workspace
last set it up with.

### 3.4. `hmz flows backends`

**3.4.1** `hmz flows backends` MUST read the harnesses, their accounts and models, and the envs on
offer.

### 3.5. `hmz flows check`

**3.5.1** `hmz flows check <flow>` MUST have the daemon check, in the workspace, an epic of `<flow>`
set up as the line sets it up (Section 3.7), resumed with `--resume`, refusing as the daemon would
refuse to start it. It MUST NOT start an epic.

### 3.6. `hmz flows setup`

**3.6.1** `hmz flows setup <flow>` MUST have the workspace remember, for `<flow>`, the set-up the
line gives (Section 3.7).

**3.6.2** The line of `hmz flows setup` MUST be the whole set-up: no agent, env or param where the
line gives none, and no profiling where the line does not ask for it, so that nothing the workspace
kept for the flow before outlasts a line that does not say it. The backup targets kept MUST be left
as they are without `--backup`.

**3.6.3** `hmz flows setup` MUST first read the flow's params, and MUST keep a param whose schema
lets it be a boolean, an integer or a number as that, where its text is `true` or `false` in any
case, a whole number, or a number; every other param MUST be kept as its text.

### 3.7. Reading a set-up

**3.7.1** `hmz flows check` and `hmz flows setup` MUST read `-a`, `-e`, `-p`, `--profile-flow`,
`--profile-environment` and `--backup` as `hmz exec` reads them ([HMZ-EXEC]): items as that page
splits them, an `-a` or `-e` item split at its first `=` into the role and what is given to it,
params and a budget as that page reads them, and backups as that page reads them. Each agent and
env MUST be given to its role as it was written, each param as text, and the budget as a `Budget`
([FLOWS]). An agent and an environment MUST be passed on unread: whether each names one is the
daemon's to say.

**3.7.2** Each of the following MUST be a usage error (Section 3.9.9 of [HMZ]), and MUST ask nothing
of the daemon:

1. an `-a` or `-e` item with no `=`, an empty role or nothing after the `=`, written
   `` <flag> <item>: expected `ROLE=VALUE` ``;
2. a role given twice to one option, written `<flag>: the role <role> is given twice`;
3. a `-p` that `hmz exec` reads as a usage error (Section 3.6 of [HMZ-EXEC]);
4. `--backup none` beside another target, written
   `` `--backup none` cannot be given with another backup target ``.

### 3.8. `hmz flows fork`

**3.8.1** `hmz flows fork <flow>` MUST fork the flow `<flow>` into the workspace.

## 4. OPTIONS

### 4.1. `hmz flows`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz flows list`

#### 4.2.1. `-w`, `--workspace` `<dir>`

**4.2.1.1** `-w` and `--workspace` MUST be the same option. It MUST name the workspace the command
is about, sent as Section 3.9.12 of [HMZ] states of `--workspace`, the current directory where it is
absent.

#### 4.2.2. `--json`

**4.2.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.3. `--daemon` `<name>`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `--no-color`

**4.2.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.5. `-h`, `--help`

**4.2.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz flows show`

#### 4.3.1. `-w`, `--workspace` `<dir>`

**4.3.1.1** As Section 4.2.1 states.

#### 4.3.2. `--json`

**4.3.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.3. `--daemon` `<name>`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `--no-color`

**4.3.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.5. `-h`, `--help`

**4.3.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz flows backends`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz flows check`

#### 4.5.1. `-a`, `--agents` `<role=agent>`

**4.5.1.1** `-a <role=agent>` MUST give an agent to an agent role, as an `-a` of `hmz exec` gives
one (Section 3.4 of [HMZ-EXEC]), read as Section 3.7 states.

#### 4.5.2. `-e`, `--envs` `<role=env>`

**4.5.2.1** `-e <role=env>` MUST give an environment to an environment role, as an `-e` of
`hmz exec` gives one (Section 3.5 of [HMZ-EXEC]), read as Section 3.7 states.

#### 4.5.3. `-p`, `--params` `<key=value>`

**4.5.3.1** `-p <key=value>` MUST give one param of the flow, or one limit of the budget, as a `-p`
of `hmz exec` gives one (Section 3.6 of [HMZ-EXEC]), read as Section 3.7 states.

#### 4.5.4. `--profile-flow`

**4.5.4.1** `--profile-flow` MUST set the epic up to profile the flow's own code, as the option of
`hmz exec` of that name (Section 3.10 of [HMZ-EXEC]).

#### 4.5.5. `--profile-environment`

**4.5.5.1** `--profile-environment` MUST set the epic up to profile the programs its agents start,
as the option of `hmz exec` of that name (Section 3.10 of [HMZ-EXEC]).

#### 4.5.6. `--backup` `<name>`

**4.5.6.1** `--backup <name>`, accepted any number of times, MUST name a backup target of the epic,
as the option of `hmz exec` of that name (Section 3.11 of [HMZ-EXEC]); `none` MUST name no target.
Where it is absent, the default targets MUST be checked.

#### 4.5.7. `--resume`

**4.5.7.1** `--resume` MUST check resuming the newest epic of the flow in the workspace in place of
starting a new one.

#### 4.5.8. `-w`, `--workspace` `<dir>`

**4.5.8.1** As Section 4.2.1 states.

#### 4.5.9. `--json`

**4.5.9.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.10. `--daemon` `<name>`

**4.5.10.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.11. `--no-color`

**4.5.11.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.12. `-h`, `--help`

**4.5.12.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz flows setup`

#### 4.6.1. `-a`, `--agents` `<role=agent>`

**4.6.1.1** As Section 4.5.1 states, and as Section 3.6.2 states of a role it does not give.

#### 4.6.2. `-e`, `--envs` `<role=env>`

**4.6.2.1** As Section 4.5.2 states, and as Section 3.6.2 states of a role it does not give.

#### 4.6.3. `-p`, `--params` `<key=value>`

**4.6.3.1** As Section 4.5.3 states, each param kept as Section 3.6.3 states.

#### 4.6.4. `--profile-flow`

**4.6.4.1** As Section 4.5.4 states; where it is absent, the workspace MUST keep no profiling of
the flow's code.

#### 4.6.5. `--profile-environment`

**4.6.5.1** As Section 4.5.5 states; where it is absent, the workspace MUST keep no profiling of
the programs.

#### 4.6.6. `--backup` `<name>`

**4.6.6.1** As Section 4.5.6 states, but that where it is absent the backup targets kept MUST be
left as they are (Section 3.6.2).

#### 4.6.7. `-w`, `--workspace` `<dir>`

**4.6.7.1** As Section 4.2.1 states.

#### 4.6.8. `--json`

**4.6.8.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.9. `--daemon` `<name>`

**4.6.9.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.10. `--no-color`

**4.6.10.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.11. `-h`, `--help`

**4.6.11.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz flows fork`

#### 4.7.1. `-w`, `--workspace` `<dir>`

**4.7.1.1** As Section 4.2.1 states; it names the workspace the flow is forked into.

#### 4.7.2. `--json`

**4.7.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.3. `--daemon` `<name>`

**4.7.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.4. `--no-color`

**4.7.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.5. `-h`, `--help`

**4.7.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request. |
| 2 | The command line cannot be read, the cases of Section 3.7.2 among them. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz flows` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table. `hmz flows check` MUST exit with status 1 where the
daemon would refuse to start the epic.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz flows list`

**8.1.1** `hmz flows list` MUST write one line per flow, in the daemon's order: its name, whose it
is and what it is about, in columns.

**8.1.2** Where there is no flow and no `--json`, it MUST write nothing to standard output and
`No flows installed yet. A flow is what an epic runs. Install one from a flowverse.` to standard
error.

**8.1.3** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `flows` | list | `the flows on offer` |
| `flows[].name` | string | `the name the flow is started by` |
| `flows[].whose` | string | `` where the flow came from: `local` for the workspace's own, `user` for yours, or the name of a flowverse `` |
| `flows[].about` | string | `what the flow does, in one line` |
| `flow` | string | `the flow last set up in the workspace, or empty` |
| `running` | list | `the flows running in the workspace now` |
| `running[].ref` | string | `the ref of the running flow` |
| `running[].name` | string | `the name of the running flow` |
| `running[].depth` | integer | `how many flows called it; 0 for the flow the epic started with` |
| `running[].since` | string | `when it began, ISO 8601` |
| `running[].task` | string | `the task it was given` |

### 8.2. `hmz flows show`

**8.2.1** Without `--json`, `hmz flows show` MUST write, in this order: the flow's name; its
description, where it has one; its `ref`; whether it is resumable; under `agents`, each agent role;
under `environments`, each environment role; under `params`, each param; under `What this folder was
last set up with`, what the workspace last set it up with, where it has; and under `Start the
flow`, a line that starts it. A heading with nothing under it MUST be followed by `none`.

**8.2.2** For an agent role `hmz flows show` MUST write, where the role is `auto`, `<role> (a person,
answering here)` and nothing more; otherwise its name, whether it is required, the
harnesses of `clis` or `No harness installed here can fill it.` where there are none, what its
`permission` lets it touch, and its skills. For an environment role it MUST write, where the role is
`auto`, `<role> (the folder the epic runs in)` and nothing more; otherwise its name, whether it is
required and each of `cpu`, `memory`, `gpu` and `image` it asks for, and for a pool each of
`max_cpu`, `total_cpu`, `max_memory`, `total_memory`, `max_gpu`, `total_gpu` and `max_gpu_memory`
it caps, as `<name>=<value>`. For a param it MUST write its key as `-p` takes it, its type, its default as JSON
or that it is required, and its title and description.

**8.2.3** What the workspace last set the flow up with MUST be written as the options of `hmz exec`
that say it again: an `-a` for each agent, an `-e` for each environment, a `-p` for each param and
for each limit of the budget, `--profile-flow`, `--profile-environment`, and a `--backup` for each
target, `--backup none` for no target. A param kept as `null` MUST be left out.

**8.2.4** The line that starts the flow MUST be `hmz exec -f <name>`, then `-a <role>=HARNESS/MODEL`
for each required agent role that is not `auto`, `-e <role>=ENV` for each required environment role
that is not `auto`, `-p <key>=VALUE` for each required param, `-p budget.cost=USD` and `TASK`.

**8.2.5** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `the name of the flow` |
| `ref` | string | `where the flow is loaded from` |
| `description` | string | `what the flow says it does` |
| `resumable` | boolean | `whether an epic of the flow can be resumed` |
| `resumes` | boolean | `whether the workspace has an epic of the flow to resume now` |
| `agents` | list | `the agent roles the flow declares` |
| `agents[].name` | string | `` the role, as `-a ROLE=` names it `` |
| `agents[].required` | boolean | `whether the role must be given an agent` |
| `agents[].auto` | boolean | `whether the role is a person answering, which takes no agent` |
| `agents[].harness` | string | `the only harness that can fill the role, or empty for any` |
| `agents[].permission` | object | `` what the role's agent may touch: `preset`, `network`, and `granular` as a list of `path` and `access` `` |
| `agents[].skills` | list | `the skills the role's agent is given` |
| `agents[].clis` | list | `the harnesses installed on the daemon's machine that can fill the role` |
| `envs` | list | `the environment roles the flow declares` |
| `envs[].name` | string | `` the role, as `-e ROLE=` names it `` |
| `envs[].required` | boolean | `whether the role must be given an environment` |
| `envs[].auto` | boolean | `whether the role is the folder the epic runs in, which takes no environment` |
| `envs[].cpu` | number \| null | `how many CPUs the role asks for, or null` |
| `envs[].memory` | string \| null | `how much memory the role asks for, or null` |
| `envs[].gpu` | number \| null | `how many GPUs the role asks for, or null` |
| `envs[].image` | string \| null | `the image the role asks for, or null` |
| `envs[].backend` | string | `the only backend that can fill the role, or empty for any` |
| `envs[].pool` | boolean | `whether the role is a pool the flow acquires environments from as it goes` |
| `envs[].max_cpu` | number \| null | `for a pool, the most CPUs one acquire may ask for, or null` |
| `envs[].total_cpu` | number \| null | `for a pool, the most CPUs its environments may ask for together, or null` |
| `envs[].max_memory` | number \| null | `for a pool, the most memory one acquire may ask for, or null` |
| `envs[].total_memory` | number \| null | `for a pool, the most memory its environments may ask for together, or null` |
| `envs[].max_gpu` | number \| null | `for a pool, the most GPUs one acquire may ask for, or null` |
| `envs[].total_gpu` | number \| null | `for a pool, the most GPUs its environments may ask for together, or null` |
| `envs[].max_gpu_memory` | number \| null | `for a pool, the most memory per GPU one acquire may ask for, or null` |
| `params` | object | `` the flow's params as a JSON schema; each key of `properties` is a `-p KEY=VALUE` `` |
| `remembered` | object | `` what the workspace last set the flow up with: `agents`, `envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `backup` `` |

### 8.3. `hmz flows backends`

**8.3.1** Without `--json`, `hmz flows backends` MUST write, under the heading `Installed`, for each
harness installed, each of its accounts and each model of that account, one line of the agent as
`-a` takes it after `<role>=` (Section 3.4 of [HMZ-EXEC]), `<harness>/<model>` for the account named
`""` and `<harness>@<account>/<model>` for any other, and the efforts of the model; an account with
no model as its harness, or `<harness>@<account>`, and `No models listed`; and
`No harness is installed on this daemon.` where no harness is. It MUST then write, under the heading
`Not installed`, the same for each harness that can be installed, where there is one; then, under
the heading `environments`, each of `envs`.

**8.3.2** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `clis` | object | `the installed harnesses, by name` |
| `clis.<harness>.accounts` | list | `the accounts the harness runs as, this machine's own sign-in first` |
| `clis.<harness>.accounts[].name` | string | `the account's name; empty for this machine's own sign-in` |
| `clis.<harness>.accounts[].models` | list | `` the models the harness runs as that account, each `name` and `efforts` `` |
| `clis.<harness>.accounts[].asked` | string | `when the harness was last asked for its models, or empty if never` |
| `installable` | object | `` the harnesses that can be installed, by name, each a list of models with `name` and `efforts` `` |
| `envs` | list | `` the backends an environment can be put on, as `-e` writes each `` |

### 8.4. `hmz flows check`

**8.4.1** Without `--json`, `hmz flows check` MUST write `An epic set up like this can start.`, then
in columns its `ref`, under `agents` the agent of each role as `<role>=<agent>`, under `budget` the
`-p` options that write the budget, and under `Backup` the backup targets, each `none` where there
is none; and then `unreadable`, where it is not empty.

**8.4.2** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `flow` | string | `the flow, as it was named` |
| `ref` | string | `where the flow is loaded from` |
| `declared` | object | `` what the flow declares, with the fields `hmz flows show --json` prints `` |
| `names` | object | `the name of the agent filling each agent role, by role` |
| `budget` | object \| null | `` the budget the epic would run under: `duration`, `cost`, `output_tokens` and `graceful` `` |
| `backup` | list | `the backup targets the epic would go to` |
| `unreadable` | string | `every limit of the budget that nothing the epic runs can enforce, in words, or empty` |

### 8.5. `hmz flows setup`

**8.5.1** `hmz flows setup` MUST write `The set-up of the flow <flow> was saved for the folder
<folder>.`, `<folder>` being the workspace as it was sent.

**8.5.2** Its JSON document MUST be the daemon's answer, with the fields of Section 8.2.5, the flow
as it then stands.

### 8.6. `hmz flows fork`

**8.6.1** `hmz flows fork` MUST write what the daemon said of the fork.

**8.6.2** Its JSON document MUST be `{"said", "at"}`:

| Field | Type | Help |
| --- | --- | --- |
| `said` | string | `what was done, in words` |
| `at` | string | `the path of the copy` |

## 9. EXAMPLES

> Informative:

```text
# list the flows on offer in the current directory
hmz flows list
# print the names of the flows on offer in the folder ~/code/app, with jq
hmz flows list -w ~/code/app --json | jq -r '.flows[].name'
# show what the flow `ralph_loop` declares
hmz flows show ralph_loop
# print the names of the agent roles of `ralph_loop` that need an agent, with jq
hmz flows show ralph_loop --json | jq -r '.agents[] | select(.required and (.auto | not)) | .name'
# list every harness, account and model that can fill an agent role
hmz flows backends
# print the names of the installed harnesses, with jq
hmz flows backends --json | jq -r '.clis | keys[]'
# check an epic of `ralph_loop` with one agent and a cost limit of five dollars
hmz flows check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
# check resuming the newest epic of `ralph_loop` and print the agent filling each role as JSON
hmz flows check ralph_loop --resume -p budget.cost=5 --json | jq .names
# save that `ralph_loop` runs in this folder with one agent and a cost limit of five dollars
hmz flows setup ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
# save the set-up of `ralph_loop` for the folder ~/code/app, with a time limit and no backup
hmz flows setup ralph_loop -w ~/code/app -a coder=codex/gpt-5 -p budget.duration=2h --backup none
# copy the flow `ralph_loop` into the current directory
hmz flows fork ralph_loop
# copy `ralph_loop` into the folder ~/code/app and print where the copy is, with jq
hmz flows fork ralph_loop -w ~/code/app --json | jq -r .at
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-flowverses(1)](hmz-flowverses.1.md),
[hmz-workspaces(1)](hmz-workspaces.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`../flow/flows.md`](../flow/flows.md).
