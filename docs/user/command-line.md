---
title: The command line
description: Run a flow or a chat from a script with hmz run and hmz chat, capture the answer, read the events as JSON, and act on the exit status.
---

# The command line

Run flows and chats from scripts, cron, and CI with two non-interactive commands. `hmz run` runs a flow to completion as a new epic. `hmz chat start` and `hmz chat say` send one message to an agent and print the answer. Both run in the current directory, start the daemon if needed, and never wait for you at a prompt during a run or a turn.

![A terminal: hmz run running the goal flow, the agent runs the tests, answers, and the turn's tokens and time are printed](/shots/user-command-line-exec.svg)

## Run a flow

```sh
hmz run -f goal -a worker=claude/claude-haiku-4-5 -p budget.output_tokens=20000 "Add a discount code to checkout"
```

Pass the flow, a budget, and the task. The task is a single argument; place it after `--` if it starts with a dash. Put options in any order, before or after the task. Repeat `-a`, `-e`, and `-p`, or pass comma-separated values.

| Option | What it sets | More |
| --- | --- | --- |
| `-f FLOW` | The flow: an installed name (`goal`, `@local/FLOW`), a path starting with `.`, `/` or `~`, or `git+URL#subdir`. `hmz run` never installs a flow. | [Find and install flows](/user/flows) |
| `-a ROLE=CLI[@ACCOUNT]/MODEL[:EFFORT]` | What each agent role runs. `ROLE=NAME` assigns a virtual nous. | [Start an epic](/user/epics) |
| `-e ROLE=DRIVER[@RUNTIME][/WORKDIR]` | Where each environment role the flow declares works. A required role left out refuses the run. The flow's own workspace is always the current directory and takes no `-e`. | [Environments](/user/environments) |
| `-p KEY=VALUE` | A flow param. | [Start an epic](/user/epics) |
| `-p budget.duration=`, `-p budget.cost=`, `-p budget.output_tokens=`, `-p budget.graceful=` | What the run may spend. At least one limit is required. | [Budgets](/user/budgets) |
| `--resume` | Pick up the newest run of this flow here instead of starting over. | [Resume a run](/user/resuming) |
| `--json` | Write events to stdout as NDJSON. | Below |
| `--backup NAME` | A backup target for the epic. Repeatable. `--backup none` disables backups and must be used alone. | [Back up to git](/user/backups) |
| `--profile-flow`, `--profile-environment` | Sample the flow's Python or the programs the agents start into the run's trace. | [Trace a run with Exomyth](/user/tracing) |

Invalid commands fail before any agent starts, printing the reason on one line to stderr and exiting with status 2.

![A terminal: hmz run with no budget is refused with "goal requires a budget" and the exit status is 2](/shots/user-command-line-refused.svg)

## Ask one question

```sh
hmz chat start -a claude/claude-haiku-4-5 "What does charge() do with an empty cart?"
```

`hmz chat start` starts a chat, runs one turn and exits. It takes no flow or budget. It prints `Chat <id>` as the first line on stderr so you can continue the chat later.

![A terminal: hmz chat start prints the chat's id, then the agent's answer, its tokens and its time](/shots/user-command-line-chat.svg)

Send the next message with `hmz chat say`:

```sh
hmz chat say 20261121T034814.744Z-299560 "And how is it tested?"
```

In a script, read the id and the answer from one JSON document:

```sh
id=$(hmz chat start --json -a claude/claude-haiku-4-5 "What does charge() do?" | jq -r .chat)
hmz chat say --json "$id" "And how is it tested?" | jq -r .answer
```

| Command | What it does |
| --- | --- |
| `hmz chat start [-a AGENT] MESSAGE` | Start a chat and print the answer. Without `-a`, uses the directory's saved agent, or fails if none is saved. |
| `hmz chat say CHAT MESSAGE` | Send the next message to a chat and print the answer. |
| `hmz chat list` | List this directory's chats, newest first: id, state, title. |
| `hmz chat show CHAT` | Print one chat. `--json` gives its `state` for a script to poll. |
| `hmz chat stop CHAT` | Stop the turn a chat is taking. |
| `hmz chat rename`, `fork`, `archive`, `unarchive`, `rm` | Manage a chat without taking a turn. See [Organise chats](/user/manage-chats). |

| Option of `start` and `say` | What it does |
| --- | --- |
| `--json` | Print one JSON document with `chat`, `answer` and `notes` instead of text. |
| `--events` | Print each record of the turn as one JSON object per line, then that document. |
| `--detach` | Return as soon as the message is sent, and print the chat's id. |
| `--worktree` (`start`) | Start the chat in a new git worktree of this directory. |
| `-e DRIVER[@RUNTIME][/DIRECTORY]` (`start`) | Where the agent works. Move a chat later with `hmz chat move`. |
| `--permission` (`start`) | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |

Run `hmz chat COMMAND --help` for every argument, example, JSON field and exit status of one command.

![A terminal: hmz chat list prints one line with the chat's id, its state and its title](/shots/user-command-line-chat-list.svg)

## Capture the answer

Redirect stdout and stderr to separate the answer from the logs in both commands.

![Diagram: hmz run writes answers or JSON events to stdout, progress and errors to stderr, and ends with an exit status](/diagrams/user-command-line-1.svg)

**stdout** receives each turn's answer and any flow output. **stderr** receives progress: active agents, tool calls, notices, errors, and each turn's tokens and time.

```sh
hmz run -f goal -a worker=claude/claude-haiku-4-5 -p budget.output_tokens=20000 "Add a discount code to checkout" > answer.txt 2> run.log
```

![A terminal: the run's stdout goes to answer.txt and its stderr to run.log; the exit status is 0 and answer.txt holds only the agent's answer](/shots/user-command-line-streams.svg)

When both streams go to the same terminal, Humanize prints the answer once, inline with the progress.

## Read the events as JSON

Pass `--json` to `hmz run` to stream one JSON object per event to stdout. Any flow output goes to stderr instead.

```sh
hmz run -f goal -a worker=claude/claude-haiku-4-5 -p budget.output_tokens=20000 --json "Add a discount code to checkout" > events.ndjson
jq -c '{kind, cli, text}' events.ndjson
```

![A terminal: jq prints the kind, cli and text of each event: begins, tool, text, result, ends](/shots/user-command-line-json.svg)

Every object has the keys `at`, `agent`, `cli`, `model`, `session`, `kind`, `text`, `whose`, `tokens`, and `spent`. See [Events and records](/reference/events) for event kinds and their meanings.

## Control colour output

Only the progress on stderr is ever coloured; stdout is always plain. These rules are checked in order and the first match wins:

1. `NO_COLOR` is set and not empty: no colour.
2. `TERM=dumb`: no colour.
3. `FORCE_COLOR` is set, not empty, and not `0`: colour.
4. stderr is a terminal: colour. Otherwise, no colour.

A redirected stderr is plain. Set `FORCE_COLOR=1` for CI logs that render colour. The live clock under a run appears only on a terminal with colour enabled.

## Handle prompts without a user

`hmz run` marks you as away for the entire run. If the flow asks a question, Humanize answers immediately with an empty response or the form's defaults, and the run continues. See [Answer a flow's questions](/user/questions).

`hmz chat start` and `hmz chat say` run one turn, keep the chat, and exit. Run `hmz chat say` to continue it.

## Start an epic and come back to it

`hmz run` stays until its epic ends. `hmz epic start` starts the same epic in the daemon and returns at once, so a script can start it, do something else, and steer it later:

```bash
hmz epic start goal 'fix the failing test' -a worker=claude/claude-haiku-4-5:low -p budget.cost=2
hmz epic status          # running, stopping or idle, and the questions waiting
hmz epic attach          # follow it; ctrl+c leaves it running
hmz epic say 'use the staging database'
hmz epic stop
```

Roles, params and the budget are written as for `hmz run`. Unlike `hmz run`, roles are not away: a question waits until you answer it with `hmz epic answer`, in the app or in the terminal. Pass `--away` to have nobody asked, and `--follow` to stay until the epic ends.

Each command reaches the epic of the current directory. Pass `-w DIR` for another workspace and `--slot SLOT` for an epic that is not on the workspace's own host, such as one started by `hmz run` or with `--slot exec:`. `hmz host list` prints every workspace and slot, and `hmz host stop` closes one.

| To | Run |
| --- | --- |
| Save the page a flow drew for a waiting question | `hmz epic face q3 > face.html` |
| Start a workspace's host without starting an epic | `hmz host open` |
| Let go every app, terminal and command following a host, leaving its epic running | `hmz host detach` |
| Close the host from one of its own frontends | `hmz epic quit` |

Every `hmz epic` and `hmz host` command takes `--json` and documents itself under `--help`. See [`hmz epic`](/reference/cli#hmz-epic).

## Stop a run with a signal

| Signal | `hmz run` | `hmz chat` |
| --- | --- | --- |
| <kbd>ctrl+c</kbd> (SIGINT), SIGTERM, SIGHUP | Stops the epic, waits for it to end, then exits. | Detaches from the chat, leaves it running in the daemon, and exits. |
| A second <kbd>ctrl+c</kbd> | Forces the stop: closes open turns and exits immediately. | |

Both commands exit with 128 plus the signal number: 130 for SIGINT, 143 for SIGTERM, and 129 for SIGHUP.

![A terminal: hmz run is sent SIGTERM while the agent works; it says the turn was cut off and the exit status is 143](/shots/user-command-line-signal.svg)

Signals already ignored at startup stay ignored, such as SIGHUP under `nohup`. If `hmz run` dies any other way, the epic keeps running in the daemon. See [Stop a run](/user/stopping).

## Check the exit status

| Status | `hmz run` | `hmz chat` |
| --- | --- | --- |
| 0 | The flow returned, or its budget ran out. | The turn finished. |
| 1 | The flow failed, or the daemon was unreachable. | The turn failed, the daemon refused the request, or a delete was not confirmed. |
| 2 | The command was refused before starting. | The command line could not be read. |
| 3 | | The daemon was unreachable. |
| 128 + N | Signal N stopped it. | Signal N ended it. |

Exhausting the budget is a normal exit. `hmz run` prints `hmz run: stopped -- <reason>` to stderr and exits 0.

## Let an agent use the command line

To teach your coding agents the `hmz` command line, install the hmz skill:

```sh
hmz skill add
```

It writes one skill, `hmz`, into the skills folder of each installed CLI. See [Teach an agent to use hmz](/user/skills#teach-an-agent-to-use-hmz).

## Find a command

`hmz --help` fits what `hmz` can do on one page: every command under what it is about, the options and exit statuses commands share, and what to run next. `hmz help` prints the same page.

```bash
hmz --help                  # every command, grouped
hmz remote add --help       # everything about one command
hmz help remote add         # the same
hmz help --all              # every command's help, one after another
```

The help of a command is enough to use it: its arguments and options, lines to type, what it prints, each field of its `--json`, and its exit statuses.

An agent can load the whole command line in one call. `hmz help --json` prints one JSON document with the version, the shared conventions, and every command with its arguments, examples, JSON fields and exit statuses. `hmz help --json remote` prints the same document for one command.

```bash
hmz help --json | jq -r '.commands[].command'
```

## Complete commands with Tab

`hmz help completions` prints a completion script for bash, zsh or fish. The script completes commands, subcommands, options and the values an option takes. Write it where your shell loads completions from, then start a new shell.

```bash
# bash, with bash-completion installed
hmz help completions bash > ~/.local/share/bash-completion/completions/hmz

# zsh, with ~/.zfunc in fpath before compinit runs
hmz help completions zsh > ~/.zfunc/_hmz

# fish
hmz help completions fish > ~/.config/fish/completions/hmz.fish
```

To try it in the current shell only, run `eval "$(hmz help completions bash)"` in bash or `source <(hmz help completions zsh)` in zsh. Write the script again after `hmz update`, since new commands change it.

## Commands renamed in this release

Several commands have new names. This release still takes each old spelling, with the same
arguments, and first prints one line on stderr naming the new spelling; a line with `--json`
or `--events` given as an option prints no such line. The next release takes none of them.

| Was | Is |
| --- | --- |
| `hmz exec` | `hmz run` |
| `hmz runs list` (and `show`, `trace`, `timeline`, `span`, `export`, `import`, `usage`) | `hmz epic list` (and the same) |
| `hmz hosts`, `btw`, `notices`, `workspaces`, `accounts`, `runtimes`, `skills` | `hmz host`, `aside`, `notice`, `workspace`, `account`, `runtime`, `skill` |
| `hmz daemons` | `hmz remote` |
| `hmz flows` | `hmz flow` |
| `hmz flowverses install`, `uninstall` | `hmz flow install`, `rm` |
| `hmz flowverses` (the rest), `remove` | `hmz flowverse`, `rm` |
| `hmz env-drivers`, `harness-drivers` | `hmz driver env`, `driver harness` |
| `hmz daemon secrets`, `generate` | `hmz secret`, `create` |
| `remove` under `accounts`, `runtimes`, `skills`, `daemons`, `env-drivers`, `harness-drivers` | `rm` |
| `hmz chat delete`, `hmz ai new`, `hmz ai forget`, `hmz env cat`, `hmz nous clear` | `hmz chat rm`, `hmz ai start`, `hmz ai rm`, `hmz env read`, `hmz nous rm` |

An old group named alone is its new group: `hmz runs` is `hmz epic`. Under an old group, only
the commands it had are taken, so `hmz runs start` is refused; type `hmz epic start`.
`hmz help` followed by an old spelling prints the help of the new one.

Scripts keep working until the next release; change them to the new spellings before then.
Run `hmz skill add` again, with the same `--for` and `--dir` you gave it before, so that your
agents learn the new names, and write your shell's completion script again (see
[Complete commands with Tab](#complete-commands-with-tab)).

## Good to know

No option of `hmz run` or `hmz chat` reads from an environment variable; pass everything on the command line. The coding agent's CLI must be installed and signed in on the machine; see [Coding agents](/user/agents).

After the epic ends, `hmz run` waits up to 60 seconds for backups to finish, then leaves a slow one and says so on stderr. Pass `--backup none` to skip them. A cost limit cannot stop a model with no listed price; `hmz run` warns on stderr and continues.

`hmz chat say` rejects messages that match Humanize's `/` commands or a `$` flow name; run flows with `hmz run`. The agent's own `/`, `$`, `!` and `@` lines work as in any chat; see [Commands, skills and files in a chat](/user/chat-input). For all flags, see the [CLI reference](/reference/cli). For a complete example, see [Run a flow every night in CI](/tutorials/nightly-in-ci).
