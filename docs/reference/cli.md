---
title: CLI
description: Look up every command, subcommand and flag of hmz, what each prints, and what each exit status means.
---

# CLI

Look up every `hmz` command, flag, and exit status. To script them, see [The command line](../user/command-line.md).

## hmz

```text
hmz
hmz -V | --version
hmz --help
hmz [OPTIONS] COMMAND [ARGS...]
python -m hmz ...
```

| Line | What it does |
| --- | --- |
| `hmz` | Prints a short help, and exits 0. It starts no daemon. `hmz tui` opens [the terminal interface](../user/terminal.md). |
| `hmz --version`, `hmz -V` | Prints `hmz <version>` and exits 0. Takes the options of `hmz version`, before it, and nothing after it. |
| `hmz version` | The same. `-q` prints the bare version; `-v` adds the installed `hmz-` packages, Python and the platform; `--json` prints `version`, `python`, `platform` and `packages`. |
| `hmz --help`, `hmz -h` | Prints what `hmz` is, every command under what it is about, the options and exit statuses commands share, and what to run next. The same page as `hmz help`. |
| `hmz OPTIONS COMMAND` | `--json`, `-t`/`--target NAME`, `-w`/`--workspace DIR`, `-y`/`--yes`, `--no-color`, `-q`/`--quiet` and `-v`/`--verbose` may stand before the command. Each means there what it means after it: `hmz --json chat list` is `hmz chat list --json`, and one the command does not take is a usage error. Given in both places, the one after the command counts, and a command that writes to several targets writes to all of them. |
| `hmz COMMAND --help` | Prints the help of one command. |
| `hmz help --json` | Prints every command as one JSON document. See [hmz help](#hmz-help). |

<!-- command list: written by packages/hmz/scripts/cli_reference.py from the commands there are; do not edit by hand -->

| About | Command | What it does |
| --- | --- | --- |
| Meta and launcher | `help` | Show the help of hmz or of one command. |
|  | `version` | Print version and installed plugin information. |
|  | `doctor` | Diagnose local installation, sockets, connectors, and controller. |
|  | `update` | Update hmz to its newest release. |
|  | `migrate` | Copy data from earlier Humanize releases and report migration status. |
| Interactive frontends | `tui` | Open the interactive terminal interface. |
| Domain resources | `run` | Run, follow, and manage flows. |
|  | `chat` | Start chats with an agent, send messages, and manage them. |
|  | `workspace` | List, add and forget workspaces, and browse the daemon's folders. |
|  | `env` | Work in the environments of a chat or an epic: their files, git and terminals. |
|  | `notice` | List and follow what this daemon tells you about your epics and chats. |
|  | `ai` | Talk to Ai-chan, who operates hmz for you. |
|  | `flow` | List flows, show what one declares, check and set up an epic, and install flows. |
|  | `driver` | List, install and remove env drivers and harness drivers. |
|  | `skill` | Install, list and remove the hmz skill for using the CLI. |
|  | `backup` | Back epics up to git repositories, and download them again. |
|  | `config` | Read and write the settings this controller keeps. |
|  | `machine` | List, write, check and remove saved execution machines. |
|  | `runtime` | Deprecated compatibility alias for `hmz machine`. |
|  | `account` | List, add and remove the accounts agents run as. |
|  | `agent` | List, scan and write agents (nous): models, tries and fallbacks. |
|  | `secret` | List, create, rotate and revoke the secrets that admit clients. |
|  | `remote` | List, add and remove the daemons of other machines. |

<!-- command list: end -->

`hmz help completions bash`, `zsh` or `fish` prints a completion script for that shell; see [hmz help](#hmz-help). No option has an environment-variable equivalent; the setting [`releases`](settings.md) changes where `hmz update` looks.

`tui`, `run`, `update` and every [declared command](#declared-commands) that asks this machine's daemon start the daemon if none runs. The first of them on a machine fetches `hmz-daemon` before that, as [`hmz update --programs`](#hmz-update) does, and ends as where the daemon cannot be reached if it cannot be fetched. `migrate` and `help` do not start one, nor does `skill` where it asks no daemon (see [Declared commands](#declared-commands)), and neither does a command given `--target <name>` for another machine's daemon.

When the terminal interface closes, it waits up to 15 seconds for queued backups.

## Exit statuses

| Status | Meaning |
| --- | --- |
| `0` | The command succeeded. For `run`, the flow returned or spent its budget. |
| `1` | Execution failed: the daemon refused, or is incompatible with `tui` or `run`, the flow or chat turn failed, a backup target failed, the update did not complete, or a delete was not confirmed. |
| `2` | Usage error, or a refusal before start. `run` and `chat` write `hmz run: error: <reason>` or `hmz chat: error: <reason>`. Also a [command that moved](#commands-that-moved). |
| `3` | `tui`, `run` or a [declared command](#declared-commands) could not reach the daemon, or got no answer in time. |
| `4` | `hmz connector stdio` and `hmz serve` alone: [the program they run](#commands-that-moved) is not there and could not be fetched. |
| `126` | `coganchor internal fence` could not put the fence up. |
| `127` | A turn under `--native` found no such harness on the target, or `coganchor internal fence` could not start its program. |
| `129` | `run` or `chat` ended on SIGHUP. |
| `130` | `run` or `chat` ended on SIGINT, or a [declared command](#declared-commands) was interrupted with Ctrl+C. |
| `143` | `run` or `chat` ended on SIGTERM. |

A declared command's help lists any status of its own, such as the `1` of `hmz machine
check` for a machine that did not answer and the `5` of `hmz env exec`.

## Output streams

| Stream | What goes there |
| --- | --- |
| stdout | Machine-readable output: help, version, turn answers, the NDJSON stream, listing lines, addresses, secrets, paths. |
| stderr | Progress, spinners and diagnostics. Diagnostics start with `hmz: ` or the command's name, such as `hmz run: `. |

Two stdout lines contain secrets: the address that [`hmz-web`](#hmz-web) prints, which carries the page key, and the secret `hmz secret create` or `rotate` prints. Every other printed URL has its credentials removed. No command takes a secret on its command line: `hmz remote add` asks for one on a terminal, and otherwise reads it as one line of standard input.

The first matching rule sets colour per stream:

| Rule | Escapes |
| --- | --- |
| `NO_COLOR` is set and not empty | No |
| `TERM=dumb` | No |
| `FORCE_COLOR` is set, not empty and not `0` | Yes |
| Otherwise | Only if the stream is a terminal |

Spinners and the live clock require both a terminal and escapes. `FORCE_COLOR` does not enable them.

## hmz run {#hmz-run-flow}

Run one flow in the current directory as a new epic, to completion, with no interface. The command answers any flow question immediately with nothing or with its defaults.

```text
hmz run -f FLOW [-a ROLE=SPEC[,...]]... [-e ROLE=SPEC[,...]]... [-p KEY=VALUE[,...]]...
         [--profile-flow] [--profile-environment] [--resume] [--json]
         [--backup NAME]... [--] TASK
```

Pass `-f`, a budget, and a single `TASK` argument. Put options in any order, before or after the task.

| Option | Value | What it does |
| --- | --- | --- |
| `-f`, `--flow` | `FLOW` | The flow to run. Required. The last one wins. |
| `-a`, `--agents` | `ROLE=SPEC[,...]` | What an agent role runs. Repeatable. |
| `-e`, `--envs` | `ROLE=SPEC[,...]` | Where an environment role works. Repeatable. |
| `-p`, `--params` | `KEY=VALUE[,...]` | A flow param, or a budget limit. Repeatable. |
| `--profile-flow` | | Samples the flow's own Python into the run's trace. |
| `--profile-environment` | | Samples the programs the agents start into the run's trace. |
| `--resume` | | Resumes the newest epic of this flow here that no epic resumed, passing over one that is running and one that saved no progress. Where anything else stands in that epic's way, the run is refused rather than started from an older epic. Under a finite `budget.cost`, what the epics it goes on from spent counts against that cost. |
| `--json` | | Writes the run to stdout as NDJSON. |
| `--backup` | `NAME` | A backup target from settings. Repeatable for named targets. Use `none` alone to disable backups; it cannot be combined with named targets. Omitting this option uses the default targets. |

Choose either no backups or named backup targets:

```text
hmz run -f FLOW --backup none TASK
hmz run -f FLOW --backup lab --backup home TASK
```

### Flow names

| Form | Meaning |
| --- | --- |
| `ID` | Looked up in user flows, then flows installed from `official`, then flows installed from other flowverses. `ID` is the `id` in a flow's `hmz.toml`. The flow must declare one entry point. |
| `ID:KEY` | The entry point `KEY` of that flow, `[entries.KEY]` in its `hmz.toml`. |
| `@VERSE/ID[:KEY]` | A flow of one flowverse. |
| `@local/ID[:KEY]` | A flow in `.hmz/flows` of the workspace, at any depth. |
| `@user/ID[:KEY]` | A flow in `~/.local/share/hmz/flows`, at any depth. |
| `./PATH[:KEY]`, `/PATH[:KEY]`, `~/PATH[:KEY]` | A flow directory, or a `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` archive of one, loaded from disk. Relative paths must start with `./`. |
| `git+URL[@REV][#SUBDIR][:KEY]` | A flow loaded from a git repository. |

`hmz run` never installs a flow. Use `@local/ID` or a path for a workspace flow, even when it is the only match. Trust project flows, paths and git references as you would a Python program. See [Find and install flows](../user/flows.md).

### Agent specs

```text
-a ROLE=CLI[@ACCOUNT]/MODEL[:EFFORT]
-a ROLE=NOUS
```

| Part | Rule |
| --- | --- |
| `ROLE` | A role the flow declares. Specify each role once. |
| `CLI` | A harness, such as `claude` or `codex`. |
| `@ACCOUNT` | A saved account. Defaults to the machine's own login. |
| `MODEL` | Passed to the harness unchecked. May contain `/` and `:`, and `,` inside `[...]`, as in `cursor-agent/gemini-4-carbon[context=1m,reasoning_effort=high]`. |
| `:EFFORT` | The text after the last `:`, if it is an effort word. Empty or `auto` uses the harness default. |
| `NOUS` | A value with no `/` names a virtual nous from settings. |

See [Agents and harnesses](agents.md).

### Environment specs

```text
-e ROLE=DRIVER[@PROVIDER][/WORKDIR]
```

| Part | Rule |
| --- | --- |
| `DRIVER` | `local`, `ssh`, `docker`, `swarm`, `apple-container` or `slurm`. |
| `@PROVIDER` | A runtime saved in settings. For `ssh` alone, a host in brackets: `ssh@[me@box:22]/srv`. `local` takes none. `ssh` requires one. Others default to this machine. |
| `/WORKDIR` | The working directory. Optional only if the saved runtime sets one. `/~/...` is relative to the target's home directory. |

See [Environments and runtimes](environments.md).

### Params and the budget

`-p KEY=VALUE` parses as the param's declared type, or as JSON. Items split only at commas outside `[...]` followed by another `KEY=`, so `-p tags=a,b,c` is one item. Specify each key once.

Keys starting with `budget.` set the budget. At least one of the first three is required.

| Key | Value |
| --- | --- |
| `budget.duration` | Seconds, units `w` `d` `h` `m` `s` (each at most once) such as `2h30m`, an ISO 8601 duration, or `HH:MM:SS`. |
| `budget.cost` | US dollars, with an optional `$`. `inf` means no limit. |
| `budget.output_tokens` | A whole number, or a decimal with `k` or `m`, such as `1.5m`. |
| `budget.graceful` | `true` or `false` (also `1`, `yes`, `on`, `0`, `no`, `off`): whether limits stop the run gracefully. |
| `budget.graceful.<limit>` | The same, for one limit: `budget.graceful.cost=off`. |

When a budget stops a run, `hmz run` prints `hmz run: stopped -- <reason>` to stderr and exits 0. See [Budgets](../user/budgets.md).

### Output

Without `--json`, stderr shows progress and stdout receives each turn's answer and any lines the flow prints. If stdout and stderr share a terminal, the answer is not repeated on stdout.

With `--json`, stdout receives only NDJSON, one object per event, and flow output goes to stderr. Every object has these keys:

| Key | Value |
| --- | --- |
| `at` | Unix time. |
| `agent` | The agent's own name, not its role. |
| `cli` | The harness. |
| `model` | The model as configured. |
| `session` | The harness's session id, or `""` before it has one. |
| `kind` | `begins`, `ends`, `text`, `reasoning`, `tool`, `subagent`, `subagent-ends`, `asks`, `took`, `notice`, `failed` or `result`. |
| `text` | The event's text. |
| `whose` | The subagent's id on subagent events, else `""`. |
| `tokens` | On `result`, tokens by model. Else `{}`. |
| `spent` | On `result`, tokens by kind. Else `{}`. |

See [Events and records](events.md).

### Signals and exit

| Event | What happens | Exit |
| --- | --- | --- |
| The flow returns | | `0` |
| The budget is spent | Prints one line on stderr. | `0` |
| The flow fails or crashes | Prints the exception or traceback on stderr. | `1` |
| The daemon cannot be reached | `hmz run: the daemon cannot be reached: <why>` | `3` |
| The line is refused before start | `hmz run: error: <reason>` | `2` |
| The epic ends refused: under [strict cost caps](../user/budgets.md#strict), a turn spent what cannot be counted | `hmz run: error: <reason>` | `2` |
| SIGINT, SIGTERM or SIGHUP | Stops and unwinds the epic, waiting for completion. | `130`, `143`, `129` |
| A second SIGINT | Forces the epic, closes open turns, and exits immediately. | `130` |

A second SIGTERM or SIGHUP is ignored. Signals ignored at startup (such as SIGHUP under `nohup`) stay ignored. If the process ends any other way, the epic continues in the daemon.

After the epic ends, the command waits up to 60 seconds for backups, unless stopped by a signal.

## Commands that moved {#commands-that-moved}

`hmz` 0.5 had commands that are programs of their own now. Each of these prints the line that does the same now on standard error, starts nothing, and exits 2. With `--json`, it prints that as an `error` document on standard output.

| Was | Now |
| --- | --- |
| `hmz web` | `hmz-web`, which [`uv tool install hmz-web`](../user/install.md#install-the-browser-page) installs |
| `hmz ctl run`, `hmz ctl status`, `hmz ctl stop` | `hmz-daemon run`, `hmz-daemon status`, `hmz-daemon stop` |
| `hmz ctl runners` | [`hmz remote runners`](#hmz-remote-runners) |
| `hmz service install`, `uninstall`, `status` | `hmz-daemon service install`, `uninstall`, `status` |
| `hmz connector list` | `hmz doctor`, whose line `connectors` says it |
| `hmz connector tcp`, `hmz connector p2p` | `hmz-connector tcp`, `hmz-connector p2p` |

`hmz-daemon` and `hmz-connector` are links in `~/.local/bin`, made as `hmz` [fetches](#hmz-update) the programs. Where a program is not on your `PATH`, the line names it by its whole path.

Two commands go on for this minor release, for clients and login services of earlier ones. The next has them no more:

| Line | What it does |
| --- | --- |
| `hmz connector stdio` | Becomes [`hmz-connector stdio`](#hmz-connector), without `--no-color`, `-q`, `--quiet`, `-v` and `--verbose`, which that does not take. |
| `hmz serve` | Becomes [`hmz-daemon serve`](#hmz-daemon). |

Each says so in one line on standard error first, fetches the program where it is not there, and exits 4 where it cannot. Then the program has its process, and the exit status is the program's.

## hmz migrate

```text
hmz migrate
```

In a terminal, review the earlier paths and their sizes, approve copying, then decide whether to remove the eligible originals. Run the same command after an interruption or to review cleanup later. With input or standard error redirected, or with a nonempty `CI`, the command reports status without asking for consent.

See [Migrating from an earlier release](files.md#moving-from-hmz).

## hmz update

Update this installation to the newest PyPI release using its original installer (`uv tool`, `pipx`, or `pip`).

```text
hmz update [--json]
hmz update --programs [--json]
```

After an update, and where `hmz` already is the newest release, it also fetches the programs of the installed release where they are not there: `hmz-daemon`, `hmz-connector`, and the builds of `coganchor` they use. They come from that release on GitHub, are checked against the SHA-256 that `hmz` was released with, and are put in `~/.local/share/hmz/programs/<version>/` (under `$XDG_DATA_HOME` where it is set). Those of every other release are removed then, but the one fetched last before and those that a daemon, a running flow or the login service still uses. `~/.local/bin/hmz-daemon` and `~/.local/bin/hmz-connector` are made links to the ones fetched, unless something else is there by that name. An archive of the release that you unpack there yourself is used as it is.

`--programs` does that alone: it updates nothing and asks no daemon.

How far the download is goes to stderr, unless `-q` or `--json` is given: a clock on a terminal, and elsewhere a line for each tenth of it. Interrupting it leaves nothing behind. On a network whose proxy signs TLS again with its own certificate, set `SSL_CERT_FILE` to a file that holds the authority of that proxy: the certificates of the system are not read.

| Result | Output | Exit |
| --- | --- | --- |
| Already current | `hmz <version> is the newest release` | `0` |
| Updated | `Updated hmz to <new>` | `0` |
| `--programs`, with the programs there or fetched | `The programs of hmz <version> are in <folder>` | `0` |
| The programs could not be fetched, or there are none for this machine or for a source checkout | A line starting `hmz update: ` on stderr, which names the archive and the folder to unpack it into. | `1` |
| Run from source, installed from a URL, installer missing or failed, files missing afterwards | A line starting `hmz update: ` on stderr. | `1` |
| Daemon not reached | A line starting `hmz update: ` on stderr. | `3` |

With `--json`, an update and an install already current are each one object:

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `previous` | string | The release that ran the command. |
| `current` | string | The release installed now: `previous` where nothing changed. |
| `updated` | boolean | Whether a newer release was installed. |
| `installer` | string | What installs `hmz` here: `uv tool`, `pipx`, `pip` or `uv pip`. |

and `--programs --json` is this one:

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `version` | string | The release the programs are of, as its tag says it: `0.6.0-beta.1`. |
| `path` | string | The folder they are in. |
| `fetched` | boolean | Whether they were fetched now, rather than there already. |

The newest release is the one this machine's daemon has learned, which it starts where none runs: the daemon asks PyPI, or the URL or file the setting [`releases`](settings.md) names, at most once a day, and before it answers where it never learned one. If that setting is `false` or empty, the daemon knows of no newer release and the command changes nothing.

Running daemons continue on the old release until restarted. See [Install and update](../user/install.md).

## Declared commands {#declared-commands}

Every command but `version`, `doctor`, `run`, `tui`, `migrate` and `update` is written as one declaration. Every such command prints the same kind of help and takes the same options. All but `hmz help` and `hmz skill` are clients of the daemon; a command that asks no daemon to do anything takes no `--target`, exits 1 when it refuses, and never exits 3. `hmz skill add`, `list` and `rm` ask this machine's daemon, starting it where none runs, only where each harness keeps its skills, and not at all where the line gives `--dir` and no `--for`; they write the skill themselves.

| Option | What it does |
| --- | --- |
| `--json` | Prints one JSON document on standard output instead of text, or one object a line where the command's help says so, and nothing on standard error but where its help says otherwise. |
| `-t`, `--target NAME` | Asks the daemon kept under `NAME` instead of this machine's. The commands of `hmz remote` take it too and do nothing with it: the names they keep are this machine's. |
| `--no-color` | Prints without terminal colours. |
| `-h`, `--help` | Prints everything about the command: usage, arguments, options, examples, the text and JSON it prints, exit statuses, and the daemon methods it calls. |

A group named alone, such as `hmz remote`, lists its commands.

Help wraps to the terminal's width, up to 100 columns, and to 80 columns when standard output is not a terminal. Headings are bold where [colour](#output-streams) is allowed and `--no-color` is absent.

| Status | Meaning |
| --- | --- |
| `0` | The command did what was asked. |
| `1` | The daemon refused the request, or a question the command asked was not answered yes. |
| `2` | The command line could not be read. |
| `3` | The daemon could not be reached, did not answer in time, or went away while the command ran. |
| `130` | The command was interrupted with Ctrl+C. Nothing more is printed, and whatever the daemon holds goes on. |

A declared command's help lists any status of its own, such as the `1` of `hmz machine
check` for a machine that did not answer and the `5` of `hmz env exec`.

A command that removes something asks first and takes `-y`/`--yes` to skip the question. It asks on standard error and only at a terminal: with `--json`, or when standard input is not a terminal, it exits 1 without `--yes`, as it does for any answer but `y` or `yes`. Nothing is changed in either case.

A relative `-w`/`--workspace` path is read from the directory the command is typed in. A path beginning `~` is expanded by the daemon, on its own machine.

When it is refused, cannot reach the daemon or finds its line wrong once read, a declared
command writes `hmz <command>: <message>` to standard error. With `--json` it prints `{"error":
{"code": <code>, "message": <message>}}` on standard output instead, unless its help says
otherwise, and so does `hmz chat` under `--events` for a refusal or a daemon not reached:
`code` is the daemon's error code, `503` if the daemon is unreachable, `504` if it did not
answer in time, `400` for a line found wrong once read, and `0` where the command refused with
no code of its own. A command that writes to several daemons, given more than one `--target`,
answers for each in `targets` instead. A line the parser refuses is a usage error on standard
error, under `--json` too.

The sections from here to `coganchor` are written from the declarations by `packages/hmz/scripts/cli_reference.py`.

<!-- declared commands: written by packages/hmz/scripts/cli_reference.py from packages/hmz/src/hmz/cli/commands; do not edit by hand -->

## hmz account

An account is a named set of credentials for one harness, kept apart from the harness's own sign-in. An agent is given one as `-a` spells it: `HARNESS@ACCOUNT/MODEL`. No command prints a credential, and a credential is never taken from the command line.

```text
hmz account list
hmz account ways [CLI]
hmz account add CLI NAME --way WAY [options]
hmz account correct CLI NAME [options]
hmz account rm CLI NAME
hmz account models CLI [NAME]
hmz account copy CLI NAME INTO
hmz account login CLI [NAME] [options]
```

### hmz account list

List the accounts.

```text
hmz account list
```

| Example | What it does |
| --- | --- |
| `hmz account list` | List the accounts. |
| `hmz account list --json \| jq -r '.accounts[] \| "\(.cli)@\(.name)"'` | Print each account as `HARNESS@ACCOUNT` with jq. |

One line per account: harness, name (`Local` for the machine's own sign-in), sign-in method, the variables it sets, how many models it runs.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `accounts` | `list` | Every account, the machine's own sign-in listed with an empty name. |
| `accounts[].cli` | `string` | The harness the account is for. |
| `accounts[].name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `accounts[].way` | `string` | The sign-in method it was made by. |
| `accounts[].sets` | `list` | Names of the environment variables it sets, never their values. |
| `accounts[].made` | `string` | When it was made, ISO 8601, or empty for the machine's own sign-in. |
| `accounts[].models` | `list` | The models its harness last said it runs as this account. |
| `accounts[].asked` | `string` | When the harness was last asked for its models, ISO 8601, or empty if never. |
| `accounts[].serves` | `list` | The other harnesses the account can be copied to. |
| `accounts[].usable` | `boolean` | Whether a turn of its harness runs under it, as the harness's driver says. |

### hmz account ways

Lists how an account can be made for each harness. A method marked `(at a terminal)` runs the harness's own sign-in and can only be used from `/settings` in `hmz`; any other is made by `hmz account add` from the answers it asks for.

```text
hmz account ways [CLI]
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | List the sign-in methods of this harness only. |

| Example | What it does |
| --- | --- |
| `hmz account ways claude` | List the sign-in methods of `claude` and the variables each asks for. |
| `hmz account ways --json \| jq '.backends[].ways[] \| select(.terminal \| not) \| .name'` | Print the sign-in methods `hmz account add` can use with jq. |

One line per sign-in method: harness, method, what it is. Under it, indented, one line per answer it asks for: the variable and what it is.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `backends` | `list` | Every harness of the daemon. |
| `backends[].cli` | `string` | Name of the harness. |
| `backends[].ways` | `list` | Its sign-in methods. |
| `backends[].ways[].name` | `string` | Name of the sign-in method, as `--way` takes it. |
| `backends[].ways[].about` | `string` | What the sign-in method is. |
| `backends[].ways[].terminal` | `boolean` | Whether it needs a terminal and so cannot be used by `hmz account add`. |
| `backends[].ways[].asks` | `list` | The answers it asks for. |
| `backends[].ways[].asks[].env` | `string` | The variable the answer is given as. |
| `backends[].ways[].asks[].about` | `string` | What the answer is. |
| `backends[].ways[].asks[].secret` | `boolean` | Whether the answer is a credential, taken by `--env` or `--stdin` only. |
| `backends[].ways[].asks[].fixed` | `string` | Its value where left unanswered, or empty where it must be answered. |
| `backends[].accounting.local` | `string` | What the machine's own sign-in is where it is not one made outside Humanize, or empty. |
| `backends[].accounting.unaccounted` | `string` | What is said where it has no account a turn runs under, or empty. |

### hmz account add

Makes an account for a harness. `hmz account ways CLI` lists the sign-in methods and the answers each asks for. Give an answer that is a credential with `--env` or `--stdin`; `--set` refuses one, and no answer is ever printed.

```text
hmz account add CLI NAME --way WAY [options]
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name for the new account, such as `work`. |
| `--way WAY` | The sign-in method, as `hmz account ways` names it. |
| `--set NAME=VALUE` | An answer that is not a credential, as NAME=VALUE, NAME being the variable the way asks for. May be given more than once. |
| `--env NAME[=VAR]` | Take the answer NAME from the environment variable of the same name, or from VAR where written NAME=VAR; for credentials. May be given more than once. |
| `--stdin NAME` | Read the answer NAME from standard input, without its trailing line feed; for a credential. |

| Example | What it does |
| --- | --- |
| `hmz account add claude work --way key --env ANTHROPIC_API_KEY` | Make `claude@work` from the API key in the environment variable `ANTHROPIC_API_KEY`. |
| `pass show anthropic \| hmz account add claude work --way key --stdin ANTHROPIC_API_KEY` | Read the API key from standard input instead. |
| `hmz account add claude proxy --way anthropic-gateway --set ANTHROPIC_BASE_URL=https://llm.example.org --env ANTHROPIC_AUTH_TOKEN=PROXY_TOKEN` | Give a URL on the command line and a credential from the environment variable `PROXY_TOKEN`. |

The line `Made HARNESS@ACCOUNT.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `accounts` | `list` | Every account, the machine's own sign-in listed with an empty name. |
| `accounts[].cli` | `string` | The harness the account is for. |
| `accounts[].name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `accounts[].way` | `string` | The sign-in method it was made by. |
| `accounts[].sets` | `list` | Names of the environment variables it sets, never their values. |
| `accounts[].made` | `string` | When it was made, ISO 8601, or empty for the machine's own sign-in. |
| `accounts[].models` | `list` | The models its harness last said it runs as this account. |
| `accounts[].asked` | `string` | When the harness was last asked for its models, ISO 8601, or empty if never. |
| `accounts[].serves` | `list` | The other harnesses the account can be copied to. |
| `accounts[].usable` | `boolean` | Whether a turn of its harness runs under it, as the harness's driver says. |

### hmz account correct

Changes the answers an account was made from. An answer not given stays as it was. Give a credential with `--env` or `--stdin`.

```text
hmz account correct CLI NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name of the account, as `hmz account list` prints it. |
| `--set NAME=VALUE` | An answer that is not a credential, as NAME=VALUE, NAME being the variable the way asks for. May be given more than once. |
| `--env NAME[=VAR]` | Take the answer NAME from the environment variable of the same name, or from VAR where written NAME=VAR; for credentials. May be given more than once. |
| `--stdin NAME` | Read the answer NAME from standard input, without its trailing line feed; for a credential. |

| Example | What it does |
| --- | --- |
| `hmz account correct claude work --env ANTHROPIC_API_KEY` | Replace the API key of `claude@work` with the one in the environment. |
| `hmz account correct claude proxy --set ANTHROPIC_BASE_URL=https://llm2.example.org` | Change the URL of `claude@proxy` and keep its credential. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `accounts` | `list` | Every account, the machine's own sign-in listed with an empty name. |
| `accounts[].cli` | `string` | The harness the account is for. |
| `accounts[].name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `accounts[].way` | `string` | The sign-in method it was made by. |
| `accounts[].sets` | `list` | Names of the environment variables it sets, never their values. |
| `accounts[].made` | `string` | When it was made, ISO 8601, or empty for the machine's own sign-in. |
| `accounts[].models` | `list` | The models its harness last said it runs as this account. |
| `accounts[].asked` | `string` | When the harness was last asked for its models, ISO 8601, or empty if never. |
| `accounts[].serves` | `list` | The other harnesses the account can be copied to. |
| `accounts[].usable` | `boolean` | Whether a turn of its harness runs under it, as the harness's driver says. |

### hmz account rm

Remove an account, credentials and all.

```text
hmz account rm CLI NAME
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name of the account, as `hmz account list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz account rm claude work` | Remove the account `claude@work`. |

The line `Removed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `accounts` | `list` | Every account, the machine's own sign-in listed with an empty name. |
| `accounts[].cli` | `string` | The harness the account is for. |
| `accounts[].name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `accounts[].way` | `string` | The sign-in method it was made by. |
| `accounts[].sets` | `list` | Names of the environment variables it sets, never their values. |
| `accounts[].made` | `string` | When it was made, ISO 8601, or empty for the machine's own sign-in. |
| `accounts[].models` | `list` | The models its harness last said it runs as this account. |
| `accounts[].asked` | `string` | When the harness was last asked for its models, ISO 8601, or empty if never. |
| `accounts[].serves` | `list` | The other harnesses the account can be copied to. |
| `accounts[].usable` | `boolean` | Whether a turn of its harness runs under it, as the harness's driver says. |

### hmz account models

Asks the harness which models it runs as the account, and keeps the answer: it is what `hmz account list` and `hmz agent list` show from then on.

```text
hmz account models CLI [NAME]
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name of the account; the machine's own sign-in where not given. |

| Example | What it does |
| --- | --- |
| `hmz account models claude work` | Ask `claude` which models it runs as the account `work`. |
| `hmz account models codex` | Ask `codex` which models it runs as the machine's own sign-in. |

One model per line, or `No models listed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `cli` | `string` | The harness that was asked. |
| `name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `models` | `list` | The models the harness runs as the account. |
| `asked` | `string` | When the harness was asked, ISO 8601, or empty where the daemon does not say. |

### hmz account copy

Writes an account down again for another harness its credentials can run. The `serves` field of `hmz account list --json` names the harnesses an account can be copied to.

```text
hmz account copy CLI NAME INTO
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name of the account, as `hmz account list` prints it. |
| `INTO` | The harness to copy it to. |

| Example | What it does |
| --- | --- |
| `hmz account copy claude work pi` | Copy the account `claude@work` to the harness `pi`. |

The line `Copied to HARNESS`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `accounts` | `list` | Every account, the machine's own sign-in listed with an empty name. |
| `accounts[].cli` | `string` | The harness the account is for. |
| `accounts[].name` | `string` | Name of the account, empty for the machine's own sign-in. |
| `accounts[].way` | `string` | The sign-in method it was made by. |
| `accounts[].sets` | `list` | Names of the environment variables it sets, never their values. |
| `accounts[].made` | `string` | When it was made, ISO 8601, or empty for the machine's own sign-in. |
| `accounts[].models` | `list` | The models its harness last said it runs as this account. |
| `accounts[].asked` | `string` | When the harness was last asked for its models, ISO 8601, or empty if never. |
| `accounts[].serves` | `list` | The other harnesses the account can be copied to. |
| `accounts[].usable` | `boolean` | Whether a turn of its harness runs under it, as the harness's driver says. |

### hmz account login

Run a harness's interactive terminal login for an account.

```text
hmz account login CLI [NAME] [options]
```

| Argument or option | What it is |
| --- | --- |
| `CLI` | The harness the account is for, such as `claude` or `codex`. |
| `NAME` | Name for the account (optional). |
| `--way WAY` | Terminal sign-in method to use. |

| Example | What it does |
| --- | --- |
| `hmz account login claude work` | Run interactive login for `claude@work`. |

Runs the harness login command interactively, or prints argv/cwd under `--json`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `argv` | `list` | Command arguments to execute. |
| `cwd` | `string` | Working directory for the login command. |

## hmz agent

A concrete nous is a model of a harness, written `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`. A virtual nous is a name for a graph of other nous: a turn that fails there is tried again, on the same model or on another. An agent is given either with `-a`.

```text
hmz agent list [options]
hmz agent scan
hmz agent set NAME [options]
hmz agent rename NAME TO
hmz agent rm NAME
```

### hmz agent list

List the nous written, or every concrete nous.

```text
hmz agent list [options]
```

| Argument or option | What it is |
| --- | --- |
| `--concrete` | Print every concrete nous the harnesses run instead, one per line. |

| Example | What it does |
| --- | --- |
| `hmz agent list` | List every nous that has tries, a limit or a graph written. |
| `hmz agent list --concrete` | List every model an agent can be given. |
| `hmz agent list --json \| jq -r '.policies[].name'` | Print the names of the ways of waiting with jq. |

One line per nous written: name, `Virtual` or `Concrete`, tries and policy, limit, graph, and where a turn goes once its tries are spent. A graph that is a chain is printed as its nous separated by commas, any other as JSON.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `nous` | `list` | Every nous that has something written of it. |
| `nous[].name` | `string` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one. |
| `nous[].virtual` | `boolean` | Whether it is a virtual nous, a name for a graph of other nous. |
| `nous[].tries` | `integer` | How many more goes a turn that fails there is given. |
| `nous[].policy` | `string` | How long is waited between tries, one of `policies`. |
| `nous[].timeout` | `number` | The limit of a turn in seconds, 0 for no limit. |
| `nous[].graph` | `object\|null` | The graph a virtual nous stands for, null for a concrete nous. |
| `nous[].graph.start` | `string` | Id of the node a turn starts at. |
| `nous[].graph.nodes` | `list` | The nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other). |
| `nous[].then` | `object\|null` | The graph a turn goes to once its tries are spent, in the same shape, or null for nowhere. |
| `policies` | `list` | The ways of waiting between tries, each `name` and `about`. |
| `default` | `string` | The policy used where none is given. |
| `strategies` | `list` | The ways a balance node picks among its members, each `name` and `about`. |
| `faults` | `list` | Every fault an edge of a graph can be for, and `*` for any other. |
| `concrete` | `list` | Every concrete nous the installed harnesses and the accounts run, without an effort. |
| `scanning` | `boolean` | Whether a scan of the harnesses is going on. |

### hmz agent scan

Asks every harness installed on the daemon's machine which models it runs, as the machine's own sign-in and as each account. This starts each harness and can take a minute. A harness that does not answer is reported and does not fail the command.

```text
hmz agent scan
```

| Example | What it does |
| --- | --- |
| `hmz agent scan` | Ask every harness what it runs and print how many concrete nous were found. |
| `hmz agent scan --json \| jq '.failed'` | Print the harnesses that would not answer, with jq. |

How many concrete nous were found, on standard output; one line per harness that would not answer, on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `nous` | `list` | Every nous that has something written of it. |
| `nous[].name` | `string` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one. |
| `nous[].virtual` | `boolean` | Whether it is a virtual nous, a name for a graph of other nous. |
| `nous[].tries` | `integer` | How many more goes a turn that fails there is given. |
| `nous[].policy` | `string` | How long is waited between tries, one of `policies`. |
| `nous[].timeout` | `number` | The limit of a turn in seconds, 0 for no limit. |
| `nous[].graph` | `object\|null` | The graph a virtual nous stands for, null for a concrete nous. |
| `nous[].graph.start` | `string` | Id of the node a turn starts at. |
| `nous[].graph.nodes` | `list` | The nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other). |
| `nous[].then` | `object\|null` | The graph a turn goes to once its tries are spent, in the same shape, or null for nowhere. |
| `policies` | `list` | The ways of waiting between tries, each `name` and `about`. |
| `default` | `string` | The policy used where none is given. |
| `strategies` | `list` | The ways a balance node picks among its members, each `name` and `about`. |
| `faults` | `list` | Every fault an edge of a graph can be for, and `*` for any other. |
| `concrete` | `list` | Every concrete nous the installed harnesses and the accounts run, without an effort. |
| `scanning` | `boolean` | Whether a scan of the harnesses is going on. |
| `failed` | `list` | The harnesses that would not answer. |
| `failed[].cli` | `string` | The harness. |
| `failed[].account` | `string` | The account it was asked as, empty for the machine's own sign-in. |
| `failed[].why` | `string` | Why it would not answer. |

### hmz agent set

Writes what is kept of one nous. What is not given stays as it was written. A name with no `/` is a virtual nous and needs `--graph`. A graph is one or more nous tried in turn, or one JSON object of `start` and `nodes` as `hmz agent list --json` prints one.

```text
hmz agent set NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, any other name for a virtual one. |
| `--tries N` | How many more goes a turn that fails there is given. |
| `--policy POLICY` | How long is waited between tries: one of the `policies` of `hmz agent list --json`, such as `exponential-jitter` or `constant`. |
| `--timeout SECONDS` | The limit of a turn in seconds, 0 for no limit. |
| `--graph GRAPH` | What a virtual nous stands for: a nous, or a JSON graph; given more than once, the nous are tried in turn. May be given more than once. |
| `--then GRAPH` | Where a turn goes once its tries are spent: a nous, or a JSON graph; given more than once, the nous are tried in turn. May be given more than once. |
| `--no-then` | Send a turn nowhere once its tries are spent, so that it fails. |

| Example | What it does |
| --- | --- |
| `hmz agent set claude/claude-opus-4-1 --tries 3 --timeout 600` | Give turns on that model three more goes and ten minutes each. |
| `hmz agent set careful --graph claude/claude-opus-4-1 --graph codex/gpt-6-sol --tries 1` | Make the virtual nous `careful`, which tries one model and then the other. |
| `hmz agent set claude/claude-haiku-4-5 --then careful` | Send a turn to `careful` once its tries on that model are spent. |
| `hmz agent set fast --graph '{"start": "a", "nodes": [{"id": "a", "balance": "round-robin", "among": [{"nous": "claude/claude-haiku-4-5", "weight": 1}, {"nous": "codex/gpt-6-luna", "weight": 1}]}]}'` | Make the virtual nous `fast`, which balances turns between two models. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `nous` | `list` | Every nous that has something written of it. |
| `nous[].name` | `string` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one. |
| `nous[].virtual` | `boolean` | Whether it is a virtual nous, a name for a graph of other nous. |
| `nous[].tries` | `integer` | How many more goes a turn that fails there is given. |
| `nous[].policy` | `string` | How long is waited between tries, one of `policies`. |
| `nous[].timeout` | `number` | The limit of a turn in seconds, 0 for no limit. |
| `nous[].graph` | `object\|null` | The graph a virtual nous stands for, null for a concrete nous. |
| `nous[].graph.start` | `string` | Id of the node a turn starts at. |
| `nous[].graph.nodes` | `list` | The nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other). |
| `nous[].then` | `object\|null` | The graph a turn goes to once its tries are spent, in the same shape, or null for nowhere. |
| `policies` | `list` | The ways of waiting between tries, each `name` and `about`. |
| `default` | `string` | The policy used where none is given. |
| `strategies` | `list` | The ways a balance node picks among its members, each `name` and `about`. |
| `faults` | `list` | Every fault an edge of a graph can be for, and `*` for any other. |
| `concrete` | `list` | Every concrete nous the installed harnesses and the accounts run, without an effort. |
| `scanning` | `boolean` | Whether a scan of the harnesses is going on. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz agent rename

Gives a virtual nous another name, in every graph that names it too.

```text
hmz agent rename NAME TO
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The virtual nous to rename. |
| `TO` | Its new name. |

| Example | What it does |
| --- | --- |
| `hmz agent rename careful slow` | Rename the virtual nous `careful` to `slow`. |

The line `Renamed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `nous` | `list` | Every nous that has something written of it. |
| `nous[].name` | `string` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one. |
| `nous[].virtual` | `boolean` | Whether it is a virtual nous, a name for a graph of other nous. |
| `nous[].tries` | `integer` | How many more goes a turn that fails there is given. |
| `nous[].policy` | `string` | How long is waited between tries, one of `policies`. |
| `nous[].timeout` | `number` | The limit of a turn in seconds, 0 for no limit. |
| `nous[].graph` | `object\|null` | The graph a virtual nous stands for, null for a concrete nous. |
| `nous[].graph.start` | `string` | Id of the node a turn starts at. |
| `nous[].graph.nodes` | `list` | The nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other). |
| `nous[].then` | `object\|null` | The graph a turn goes to once its tries are spent, in the same shape, or null for nowhere. |
| `policies` | `list` | The ways of waiting between tries, each `name` and `about`. |
| `default` | `string` | The policy used where none is given. |
| `strategies` | `list` | The ways a balance node picks among its members, each `name` and `about`. |
| `faults` | `list` | Every fault an edge of a graph can be for, and `*` for any other. |
| `concrete` | `list` | Every concrete nous the installed harnesses and the accounts run, without an effort. |
| `scanning` | `boolean` | Whether a scan of the harnesses is going on. |

### hmz agent rm

Removes the tries, limit and graph written of a nous; a virtual nous is removed whole. A nous that another nous names in its graph is refused.

```text
hmz agent rm NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The nous, as `hmz agent list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz agent rm careful` | Remove the virtual nous `careful`. |

The line `Removed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `nous` | `list` | Every nous that has something written of it. |
| `nous[].name` | `string` | The nous: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` for a concrete one, a name for a virtual one. |
| `nous[].virtual` | `boolean` | Whether it is a virtual nous, a name for a graph of other nous. |
| `nous[].tries` | `integer` | How many more goes a turn that fails there is given. |
| `nous[].policy` | `string` | How long is waited between tries, one of `policies`. |
| `nous[].timeout` | `number` | The limit of a turn in seconds, 0 for no limit. |
| `nous[].graph` | `object\|null` | The graph a virtual nous stands for, null for a concrete nous. |
| `nous[].graph.start` | `string` | Id of the node a turn starts at. |
| `nous[].graph.nodes` | `list` | The nodes, each `id`, `use` (a nous) or `balance` (a strategy) with `among` (each `nous` and `weight`) and `spread`, and `on` (fault to node id, `*` for any other). |
| `nous[].then` | `object\|null` | The graph a turn goes to once its tries are spent, in the same shape, or null for nowhere. |
| `policies` | `list` | The ways of waiting between tries, each `name` and `about`. |
| `default` | `string` | The policy used where none is given. |
| `strategies` | `list` | The ways a balance node picks among its members, each `name` and `about`. |
| `faults` | `list` | Every fault an edge of a graph can be for, and `*` for any other. |
| `concrete` | `list` | Every concrete nous the installed harnesses and the accounts run, without an effort. |
| `scanning` | `boolean` | Whether a scan of the harnesses is going on. |

## hmz ai

Ai-chan is an agent that operates hmz for you within a scope: this daemon, one workspace or one epic. Each conversation with her has a number. These commands start a conversation, say the next line in one, and list, rename and delete conversations.

```text
hmz ai start TASK [options]
hmz ai list
hmz ai rename ID TITLE
hmz ai rm ID [options]
hmz ai say ID TEXT [options]
hmz ai wait ID [options]
hmz ai stop ID
```

### hmz ai start

Starts a conversation whose first message is TASK and prints its number. Without `--scope`, the scope is the epic where `--epic` is given, else the workspace where `--workspace` is given, else the daemon. With `--wait` it also waits for Ai-chan's answer and prints it.

```text
hmz ai start TASK [options]
```

| Argument or option | What it is |
| --- | --- |
| `TASK` | The first thing to tell Ai-chan; its first line becomes the conversation's title. |
| `--scope {daemon,workspace,epic}` | What Ai-chan reaches: every workspace and epic of this daemon, one workspace, or one epic. One of `daemon`, `workspace`, `epic`. |
| `-w, --workspace PATH` | The workspace of a workspace or epic scope, as an absolute path; when not given, the folder the command runs in. |
| `--epic NAME` | The epic of an epic scope, by its name. |
| `--nous NOUS` | The nous Ai-chan thinks with; when not given, the one the last conversation was started with. |
| `--preset {read-only,danger-full-access}` | What Ai-chan may do: read-only reads and changes nothing, danger-full-access changes what her scope reaches; read-only when not given. One of `read-only`, `danger-full-access`. |
| `--wait` | Also wait for Ai-chan's answer and print it. |
| `--timeout SECONDS` | How many seconds to wait for Ai-chan's answer before giving up. Default `600`. |

| Example | What it does |
| --- | --- |
| `hmz ai start "Which epics failed today?" --wait` | Starts a conversation scoped to this daemon and prints Ai-chan's answer. |
| `hmz ai start "Summarise this epic" --epic 20261117T100000.000Z-ab12cd --nous claude/claude-sonnet-4-5` | Starts a conversation scoped to one epic of this folder, with the nous named. |
| `id=$(hmz ai start "Tidy the worktrees" -w ~/project --preset danger-full-access --json \| jq .id)` | Starts a conversation that may change the workspace ~/project and keeps its number in a shell variable. |

Prints the conversation's number on the first line; with `--wait`, Ai-chan's answer after it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |
| `workspace` | `string` | The workspace of the conversation's host. |
| `slot` | `string` | The slot of the conversation's host. |
| `answer` | `string\|null` | What Ai-chan said, with `--wait`; null without it. |
| `mode` | `string\|null` | With `--wait`, `listen` when her turn is over, anything else when she asks a question mid-turn; null without `--wait`. |

### hmz ai list

List the conversations with Ai-chan, newest first.

```text
hmz ai list
```

| Example | What it does |
| --- | --- |
| `hmz ai list` | Lists the conversations with Ai-chan. |
| `hmz ai list --json \| jq '.conversations[] \| select(.state == "running") \| .id'` | Prints the numbers of the conversations Ai-chan is answering in. |

Prints one line per conversation, newest first: its number, state, scope, preset, nous and title.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `conversations` | `list` | The conversations, newest first. |
| `conversations[].id` | `integer` | The conversation's number. |
| `conversations[].title` | `string` | Its title. |
| `conversations[].scope` | `string` | What Ai-chan reaches in it: `daemon`, `workspace` or `epic`. |
| `conversations[].workspace` | `string` | The workspace of its host. |
| `conversations[].epic` | `string` | The epic of an epic scope, else empty. |
| `conversations[].nous` | `string` | The nous Ai-chan thinks with in it. |
| `conversations[].preset` | `string` | What she may do: `read-only` or `danger-full-access`. |
| `conversations[].slot` | `string` | The slot of the conversation's host. |
| `conversations[].state` | `string` | `running` while Ai-chan answers, `waiting` between turns, `folded` when no host holds it. |
| `conversations[].created` | `string` | When it was started, ISO 8601 in UTC. |
| `conversations[].latest` | `string` | The start of what was last said in it. |
| `conversations[].updated` | `string` | When that was said, ISO 8601 in UTC. |

### hmz ai rename

Change the title of a conversation with Ai-chan.

```text
hmz ai rename ID TITLE
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The conversation's number, as `hmz ai list` prints it. |
| `TITLE` | The new title, 1 to 240 characters. |

| Example | What it does |
| --- | --- |
| `hmz ai rename 3 "Failed epics, Tuesday"` | Gives conversation 3 a new title. |

Prints that the conversation was renamed.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |
| `title` | `string` | The title given. |

### hmz ai rm

Deletes the conversation and closes its host; it cannot be brought back. Asks first on standard error unless `--yes` is given; where nobody is at a terminal, or with `--json`, `--yes` is needed.

```text
hmz ai rm ID [options]
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The conversation's number, as `hmz ai list` prints it. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz ai rm 3` | Asks, then deletes conversation 3. |
| `hmz ai rm 3 --yes` | Deletes conversation 3 without asking. |

Prints that the conversation was deleted.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz ai say

The line answers what Ai-chan waits on, or is said into her turn while she is answering; a conversation that was folded away is carried on first. Waits for her answer and prints it, unless `--no-wait` is given.

```text
hmz ai say ID TEXT [options]
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The conversation's number, as `hmz ai list` prints it. |
| `TEXT` | The line to say to Ai-chan. |
| `--no-wait` | Return once the line is taken, without waiting for Ai-chan's answer. |
| `--timeout SECONDS` | How many seconds to wait for Ai-chan's answer before giving up. Default `600`. |

| Example | What it does |
| --- | --- |
| `hmz ai say 3 "And yesterday?"` | Says the next line in conversation 3 and prints Ai-chan's answer. |
| `hmz ai say 3 "Stop the oldest one" --no-wait && hmz ai wait 3 --json` | Says a line without waiting, then waits for the answer as JSON. |

Prints what Ai-chan said, or nothing with `--no-wait`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |
| `answer` | `string\|null` | What Ai-chan said, or null with `--no-wait`. |
| `mode` | `string\|null` | `listen` when her turn is over, anything else when she asks a question mid-turn, or null with `--no-wait`. |

### hmz ai wait

Waits while Ai-chan's turn is open, then prints what she waits on you with: her last answer, or a question she asks mid-turn. A conversation that was folded away is carried on first.

```text
hmz ai wait ID [options]
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The conversation's number, as `hmz ai list` prints it. |
| `--timeout SECONDS` | How many seconds to wait for Ai-chan's answer before giving up. Default `600`. |

| Example | What it does |
| --- | --- |
| `hmz ai wait 3` | Waits for Ai-chan's answer in conversation 3 and prints it. |
| `hmz ai wait 3 --timeout 60 --json` | Waits at most a minute, and prints the answer as JSON. |

Prints what Ai-chan said.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |
| `answer` | `string` | What Ai-chan said. |
| `mode` | `string` | `listen` when her turn is over, anything else when she asks a question mid-turn. |

### hmz ai stop

Stop Ai-chan's open turn, leaving the conversation between turns.

```text
hmz ai stop ID
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The conversation's number, as `hmz ai list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz ai stop 3` | Stops what Ai-chan is doing in conversation 3. |

Prints that it was stopped.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The conversation's number. |

## hmz backup

A backup target is a git repository set in Settings > Backup. These commands upload an epic to targets, list targets and what one holds, and download from one.

```text
hmz backup run EPIC [options]
hmz backup list [options]
hmz backup pull KEY --from NAME
```

### hmz backup run

Uploads the epic to the targets it was started with, else the default targets, and waits to say how each went. Interrupting this command does not stop the upload.

```text
hmz backup run EPIC [options]
```

| Argument or option | What it is |
| --- | --- |
| `EPIC` | The epic's name, as `hmz run list` prints it. |
| `--to NAME` | A backup target to upload to, as `hmz backup list` prints it; when not given, the targets the epic was started with, else the default targets. May be given more than once. |
| `--no-wait` | Return once the daemon has queued the uploads, without waiting to hear how they went. |
| `--timeout SECONDS` | How many seconds to wait for the uploads to finish. Default `600`. |

| Example | What it does |
| --- | --- |
| `hmz backup run 20261012T091500.123Z-1a2b3c` | Uploads the epic to its own targets, or the default ones, and waits for the result. |
| `hmz backup run NAME --to lab --to home` | Uploads the epic to the targets `lab` and `home`. |
| `hmz backup run NAME --no-wait --json` | Queues the uploads and prints the targets queued, as JSON. |

Prints one line per target that took the epic. A target that did not is reported as the command's error, and the command exits `1`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `queued` | `list` | Names of the targets the upload was queued for. |
| `backed` | `object` | How each upload went, by target name, with `at`, `ok`, `error` and `why`; empty with `--no-wait`. |

### hmz backup list

Without `--from` it lists the backup targets set up on this controller. With `--from` it fetches that repository and lists every run and chat it holds, from every machine.

```text
hmz backup list [options]
```

| Argument or option | What it is |
| --- | --- |
| `--from NAME` | The backup target whose runs and chats to list; the targets themselves are listed when not given. |

| Example | What it does |
| --- | --- |
| `hmz backup list` | Lists the backup targets. |
| `hmz backup list --from lab` | Lists the runs and chats the target lab holds. |
| `hmz backup list --from lab --json \| jq -r '.epics[] \| select(.here \| not) \| .key'` | Prints the key of every run lab holds that this machine does not. |

Line per target: name, URL, branch, policies, `default` where it is one. With `--from`, line per run or chat: key, status, flow or `chat`, `here` if held here, task.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `targets` | `list` | Without `--target`: the backup targets, each with `name`, `url`, `branch`, `policies` and `every`. |
| `defaults` | `list` | Without `--target`: names of the targets an epic is backed up to when it names none. |
| `epics` | `list` | With `--target`: the epics and chats the target holds, newest first. |
| `epics[].key` | `string` | What `hmz backup pull` takes: `&lt;machine>/&lt;workspace>/&lt;epic>`. |
| `epics[].machine` | `string` | The machine the epic ran on. |
| `epics[].workspace` | `string` | The workspace the epic ran in. |
| `epics[].epic` | `string` | The epic's name, or the chat's. |
| `epics[].flow` | `string` | The flow the epic ran, or an empty string for a chat. |
| `epics[].task` | `string` | The epic's task, or the chat's first message. |
| `epics[].began` | `string` | When it began, ISO 8601. |
| `epics[].ended` | `string` | When it ended, ISO 8601, or an empty string. |
| `epics[].how` | `string` | How it ended, or an empty string where it had not when backed up. |
| `epics[].head` | `string` | The commit of the target that holds it. |
| `epics[].chat` | `boolean` | Whether it is a chat rather than an epic. |
| `epics[].here` | `boolean` | Whether this machine already holds it. |

### hmz backup pull

Fetches the target and writes the run down on this controller as an import does; a chat goes among the chats. One this machine already holds is refused.

```text
hmz backup pull KEY --from NAME
```

| Argument or option | What it is |
| --- | --- |
| `KEY` | The run or chat, as `&lt;machine>/&lt;workspace>/&lt;run>` or, where only one in the target has it, its name alone; `hmz backup list --from` prints both. |
| `--from NAME` | The backup target to download from, as `hmz backup list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz backup pull laptop/project/20261012T091500.123Z-1a2b3c --from lab` | Downloads that run of the machine laptop from the target lab. |
| `hmz backup pull 20261012T091500.123Z-1a2b3c --from lab --json` | Downloads the one run of that name lab holds and prints its name as JSON. |

The name of the epic or chat downloaded.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | Name of the epic or chat downloaded. |

## hmz chat

A chat is one conversation with one agent in a folder, kept by the daemon under an id. `hmz chat start` and `hmz chat say` each print the agent's answer.

```text
hmz chat start MESSAGE [options]
hmz chat say CHAT MESSAGE [options]
hmz chat list [options]
hmz chat show CHAT [options]
hmz chat rename CHAT TITLE
hmz chat fork CHAT
hmz chat archive CHAT
hmz chat unarchive CHAT
hmz chat rm CHAT [options]
hmz chat stop CHAT
hmz chat set CHAT [options]
hmz chat move CHAT ENV
hmz chat agent CHAT AGENT
hmz chat commands CHAT
hmz chat backup CHAT [options]
hmz chat harness list [options]
hmz chat harness show HARNESS SESSION [options]
hmz chat harness adopt HARNESS SESSION [options]
hmz chat aside ask QUESTION [options]
hmz chat aside sessions [options]
hmz chat aside list [options]
hmz chat aside show ASIDE [options]
hmz chat aside leave [ASIDE] [options]
```

### hmz chat start

Starts a chat in the current folder, sends MESSAGE and waits for the answer. A failed turn exits with status 1; a signal leaves the chat going in the daemon.

```text
hmz chat start MESSAGE [options]
```

| Argument or option | What it is |
| --- | --- |
| `MESSAGE` | The chat's first message; put `--` before a message that starts with a dash. |
| `-a, --agent AGENT` | The agent to talk to, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]; when not given, the agent remembered for the folder. |
| `-e, --env ENV` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]; when not given, the folder itself. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--no-folder` | Start the chat in no folder; the daemon makes a directory for this chat alone. |
| `--worktree` | A new git worktree of the folder, which the folder itself is left out of. |
| `--permission {read-only,workspace-write,danger-full-access}` | What the agent may change; `workspace-write` when not given. One of `read-only`, `workspace-write`, `danger-full-access`. |
| `--prefer {native,flow}` | Which one a `$name` line runs when both a skill of the harness (`native`) and a flow (`flow`) have that name. One of `native`, `flow`. |
| `--remember` | Remember the agent for this folder, so that the next chat started here without `-a` uses it. |
| `--detach` | Return as soon as the message is sent, without waiting for the answer; read the answer later with `hmz chat show`. |
| `--events` | Print each record of the turn as one JSON object per line while it happens, and the final JSON document as the last line. |

| Example | What it does |
| --- | --- |
| `hmz chat start -a claude/claude-haiku-4-5 "What does charge() do?"` | Start a chat in this folder and print the agent's answer. |
| `id=$(hmz chat start --json -a codex/gpt-5.2:high "Fix the failing test" \| jq -r .chat)` | Start a chat from a script and keep its id for `hmz chat say`. |
| `hmz chat start --worktree --permission read-only "Review the parser"` | Start a chat in a new git worktree of the folder, with an agent that may only read. |
| `hmz chat start --detach "Run the whole test suite"` | Start a chat without waiting, and print its id. |

Prints the agent's answer on standard output, and the chat's id and the turn as it goes on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The chat's id, which the other `hmz chat` commands take; also present beside `error` when the turn failed. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `slot` | `string` | The slot of the host that holds the chat. |
| `answer` | `string` | What the agent answered; empty with `--detach`. |
| `notes` | `list` | What the chat said beside the answer, such as why it refused the message. |
| `detached` | `boolean` | Whether the command returned without waiting for the answer. |

| Status | Meaning |
| --- | --- |
| `129` | A hangup (SIGHUP) ended the command; the chat goes on in the daemon. |
| `130` | An interrupt (ctrl+c, SIGINT) ended the command; the chat goes on in the daemon. |
| `143` | A termination signal (SIGTERM) ended the command; the chat goes on in the daemon. |

### hmz chat say

Sends MESSAGE as the chat's next turn and waits until the agent has answered. A chat that is resting is carried on first; a failed turn exits with status 1.

```text
hmz chat say CHAT MESSAGE [options]
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `MESSAGE` | The next message; put `--` before a message that starts with a dash. |
| `--detach` | Return as soon as the message is sent, without waiting for the answer; read the answer later with `hmz chat show`. |
| `--events` | Print each record of the turn as one JSON object per line while it happens, and the final JSON document as the last line. |

| Example | What it does |
| --- | --- |
| `hmz chat say 20261117T100000.000Z-ab12cd "And how is it tested?"` | Send the next message to a chat and print the answer. |
| `hmz chat say --json "$id" "Now run the linter" \| jq -r .answer` | Send a message from a script and read the answer out of the JSON document with jq. |
| `hmz chat say --events "$id" "Now run the linter"` | Follow the turn as JSON lines, one record per line. |

Prints the agent's answer on standard output, and the chat's id and the turn as it goes on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The chat's id, which the other `hmz chat` commands take; also present beside `error` when the turn failed. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `slot` | `string` | The slot of the host that holds the chat. |
| `answer` | `string` | What the agent answered; empty with `--detach`. |
| `notes` | `list` | What the chat said beside the answer, such as why it refused the message. |
| `detached` | `boolean` | Whether the command returned without waiting for the answer. |

| Status | Meaning |
| --- | --- |
| `129` | A hangup (SIGHUP) ended the command; the chat goes on in the daemon. |
| `130` | An interrupt (ctrl+c, SIGINT) ended the command; the chat goes on in the daemon. |
| `143` | A termination signal (SIGTERM) ended the command; the chat goes on in the daemon. |

### hmz chat list

List the chats of this folder, newest first.

```text
hmz chat list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The folder whose chats are listed; by default, the current directory. |
| `--all` | List the chats of every folder. |
| `--archived` | List the archived chats instead of the others. |
| `--search TEXT` | Only the chats whose title, first message or id contains this text. |
| `--limit N` | How many to list at most, up to 200. |
| `--offset N` | How many of the newest to skip. |

| Example | What it does |
| --- | --- |
| `hmz chat list` | List the chats of this folder. |
| `hmz chat list --all --json \| jq -r '.chats[] \| select(.state == "turn") \| .id'` | Print the ids of the chats of every folder whose turn is open, with jq. |
| `hmz chat list --archived --search parser` | Find archived chats by a word in their title. |

One line per chat: id, state, title.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chats` | `list` | The chats, newest first. |
| `total` | `integer` | How many there are in all, beyond this page too. |
| `offset` | `integer` | How many were skipped. |
| `limit` | `integer` | How many were listed at most. |
| `chats[].id` | `string` | The chat's id. |
| `chats[].title` | `string` | The chat's title. |
| `chats[].state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `chats[].agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `chats[].model` | `string` | The model the agent runs. |
| `chats[].permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `chats[].env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `chats[].workdir` | `string` | The directory the agent works in. |
| `chats[].workspace` | `string` | The folder the chat is of, as an absolute path. |
| `chats[].folderless` | `boolean` | Whether the chat is of no folder. |
| `chats[].slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `chats[].asking` | `list` | The questions the agent asked and waits on. |
| `chats[].began` | `string` | When the chat started, ISO 8601. |
| `chats[].updated` | `string` | When the chat was last written, ISO 8601. |
| `chats[].archived` | `boolean` | Whether the chat is archived. |
| `chats[].spent` | `object` | What the chat has used: tokens, and cost where priced. |

### hmz chat show

Print one chat, its state and what was said.

```text
hmz chat show CHAT [options]
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `--trace` | Also print what was said and done in the chat, read from its logs. |

| Example | What it does |
| --- | --- |
| `hmz chat show 20261117T100000.000Z-ab12cd` | Print one chat. |
| `until [ "$(hmz chat show "$id" --json \| jq -r .state)" != turn ]; do sleep 2; done` | Wait for a detached chat's turn to finish by reading its state with jq. |

One line per field, name then value; with `--trace`, what each harness session said and did after them.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The chat's id. |
| `title` | `string` | The chat's title. |
| `state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `model` | `string` | The model the agent runs. |
| `permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `workdir` | `string` | The directory the agent works in. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `folderless` | `boolean` | Whether the chat is of no folder. |
| `slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `asking` | `list` | The questions the agent asked and waits on. |
| `began` | `string` | When the chat started, ISO 8601. |
| `updated` | `string` | When the chat was last written, ISO 8601. |
| `archived` | `boolean` | Whether the chat is archived. |
| `spent` | `object` | What the chat has used: tokens, and cost where priced. |
| `at` | `string` | The directory the chat is written down in. |
| `task` | `string` | The chat's first message, whole. |
| `prefer` | `string` | What the chat set a `$name` to run, `native` or `flow`, empty when it follows the settings. |
| `forked` | `string` | The id of the chat this one was forked from, empty for none. |
| `adopted` | `string` | The harness session this chat continues, as HARNESS:ID, empty for none. |
| `agents` | `list` | The agents of the chat. |
| `sessions` | `list` | The harness sessions the chat opened. |
| `earlier` | `integer` | How many of its harness sessions were opened before the chat was last carried on. |
| `backup` | `list` | The backup targets the chat was started with. |
| `backed` | `object` | How each backup of the chat went, by target. |
| `trace` | `list` | With `--trace`, what each harness session said and did, read from its logs. |

### hmz chat rename

Change a chat's title.

```text
hmz chat rename CHAT TITLE
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `TITLE` | The new title, at most 240 characters. |

| Example | What it does |
| --- | --- |
| `hmz chat rename 20261117T100000.000Z-ab12cd "Discount codes"` | Give a chat a title. |

The chat's line, as `hmz chat list` prints it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The chat's id. |
| `title` | `string` | The chat's title. |
| `state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `model` | `string` | The model the agent runs. |
| `permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `workdir` | `string` | The directory the agent works in. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `folderless` | `boolean` | Whether the chat is of no folder. |
| `slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `asking` | `list` | The questions the agent asked and waits on. |
| `began` | `string` | When the chat started, ISO 8601. |
| `updated` | `string` | When the chat was last written, ISO 8601. |
| `archived` | `boolean` | Whether the chat is archived. |
| `spent` | `object` | What the chat has used: tokens, and cost where priced. |

### hmz chat fork

Make a new chat that goes on from this one's turns.

```text
hmz chat fork CHAT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz chat fork 20261117T100000.000Z-ab12cd` | Fork a chat and print the new chat's id. |
| `hmz chat say $(hmz chat fork "$id") "Try it the other way"` | Fork a chat and send the fork a message. |

Prints the new chat's id.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The new chat's id. |

### hmz chat archive

Archive a chat, hiding it from the list.

```text
hmz chat archive CHAT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz chat archive 20261117T100000.000Z-ab12cd` | Archive a chat. |

The chat's line, as `hmz chat list` prints it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The chat's id. |
| `title` | `string` | The chat's title. |
| `state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `model` | `string` | The model the agent runs. |
| `permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `workdir` | `string` | The directory the agent works in. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `folderless` | `boolean` | Whether the chat is of no folder. |
| `slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `asking` | `list` | The questions the agent asked and waits on. |
| `began` | `string` | When the chat started, ISO 8601. |
| `updated` | `string` | When the chat was last written, ISO 8601. |
| `archived` | `boolean` | Whether the chat is archived. |
| `spent` | `object` | What the chat has used: tokens, and cost where priced. |

### hmz chat unarchive

Put an archived chat back in the list.

```text
hmz chat unarchive CHAT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz chat unarchive 20261117T100000.000Z-ab12cd` | Put an archived chat back in the list. |

The chat's line, as `hmz chat list` prints it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The chat's id. |
| `title` | `string` | The chat's title. |
| `state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `model` | `string` | The model the agent runs. |
| `permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `workdir` | `string` | The directory the agent works in. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `folderless` | `boolean` | Whether the chat is of no folder. |
| `slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `asking` | `list` | The questions the agent asked and waits on. |
| `began` | `string` | When the chat started, ISO 8601. |
| `updated` | `string` | When the chat was last written, ISO 8601. |
| `archived` | `boolean` | Whether the chat is archived. |
| `spent` | `object` | What the chat has used: tokens, and cost where priced. |

### hmz chat rm

Asks before deleting unless `--yes` is given; without a terminal on standard input it deletes nothing without `--yes`. A deleted chat cannot be brought back.

```text
hmz chat rm CHAT [options]
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz chat rm 20261117T100000.000Z-ab12cd` | Delete a chat after confirming at the terminal. |
| `hmz chat rm --yes "$id"` | Delete a chat from a script without being asked. |

Prints nothing on standard output, and asks the question on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `deleted` | `string` | The id of the chat that was deleted. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz chat stop

Stop a chat's open turn, leaving it between turns.

```text
hmz chat stop CHAT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz chat stop 20261117T100000.000Z-ab12cd` | Stop the turn a chat is taking. |

Prints `Stopped`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `stopped` | `string` | The id of the chat whose turn was stopped. |

### hmz chat set

Sets either or both. A permission holds from the chat's next turn; a resting chat is carried on first, with nothing said.

```text
hmz chat set CHAT [options]
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `--permission {read-only,workspace-write,danger-full-access}` | What the agent may change, from the next turn. One of `read-only`, `workspace-write`, `danger-full-access`. |
| `--prefer {native,flow}` | Which one a `$name` line runs when both a skill of the harness (`native`) and a flow (`flow`) have that name. One of `native`, `flow`. |

| Example | What it does |
| --- | --- |
| `hmz chat set 20261117T100000.000Z-ab12cd --permission read-only` | Let a chat's agent only read from its next turn. |
| `hmz chat set "$id" --prefer flow` | Have `$name` lines of a chat run flows rather than the harness's skills. |

Prints the chat's permission and preference as they then are, one per line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The chat's id. |
| `permission` | `string\|null` | What the agent may change, or null for an Ai-chan chat. |
| `prefer` | `string` | What a `$name` both a skill and a flow answer to runs: `native` or `flow`. |
| `prefer_from` | `string` | `chat` where the chat sets it itself, `settings` where it follows the settings. |

### hmz chat move

Move a chat to another environment between turns.

```text
hmz chat move CHAT ENV
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `ENV` | The environment to move to, written DRIVER[@RUNTIME][/DIRECTORY]. |

| Example | What it does |
| --- | --- |
| `hmz chat move 20261117T100000.000Z-ab12cd ssh@gpu-box/srv/repo` | Move a chat to a folder on a runtime reached over ssh. |
| `hmz chat move "$id" local/~/shop` | Move a chat back to a folder of this machine. |

Prints the environment the chat works in from then on.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The chat's id. |
| `env` | `string` | The environment the chat works in from then on. |

### hmz chat agent

Carry a chat on with another model or effort.

```text
hmz chat agent CHAT AGENT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `AGENT` | The agent to go on with, written HARNESS[@ACCOUNT]/MODEL[:EFFORT], of the chat's own harness and account. |

| Example | What it does |
| --- | --- |
| `hmz chat agent 20261117T100000.000Z-ab12cd claude/claude-opus-5:high` | Carry a chat on with another model at high effort. |

The chat's line, as `hmz chat list` prints it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The chat's id. |
| `title` | `string` | The chat's title. |
| `state` | `string` | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting`. |
| `agent` | `string` | The chat's agent, written HARNESS[@ACCOUNT]/MODEL[:EFFORT]. |
| `model` | `string` | The model the agent runs. |
| `permission` | `string` | What the agent may change: `read-only`, `workspace-write` or `danger-full-access`. |
| `env` | `string` | The environment the agent works in, written DRIVER[@RUNTIME][/DIRECTORY]. |
| `workdir` | `string` | The directory the agent works in. |
| `workspace` | `string` | The folder the chat is of, as an absolute path. |
| `folderless` | `boolean` | Whether the chat is of no folder. |
| `slot` | `string` | The slot of the host that holds the chat, empty when none does. |
| `asking` | `list` | The questions the agent asked and waits on. |
| `began` | `string` | When the chat started, ISO 8601. |
| `updated` | `string` | When the chat was last written, ISO 8601. |
| `archived` | `boolean` | Whether the chat is archived. |
| `spent` | `object` | What the chat has used: tokens, and cost where priced. |

### hmz chat commands

List what a chat's lines can start with.

```text
hmz chat commands CHAT
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz chat commands 20261117T100000.000Z-ab12cd` | List what a chat's lines can start with. |
| `hmz chat commands "$id" --json \| jq -r '.entries[] \| select(.source == "flow") \| .name'` | Print the names of the flows a chat can start, with jq. |

Prints one line per entry: sigil and name, where it comes from, and what it does.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `entries` | `list` | What a line can start with. |
| `entries[].sigil` | `string` | `/`, `$`, `!` or `@`. |
| `entries[].name` | `string` | The name after the sigil. |
| `entries[].about` | `string` | What it does. |
| `entries[].how` | `string` | How hmz serves an entry of the harness: `pass`, `call`, `emulate` or `refuse`; empty for the others. |
| `entries[].source` | `string` | `native` for the harness's own, `hmz` for a command of hmz, `flow` for a flow. |
| `prefer` | `string` | What a `$name` both a skill and a flow answer to runs: `native` or `flow`. |
| `prefer_from` | `string` | `chat` where the chat sets it itself, `settings` where it follows the settings. |
| `permission` | `string\|null` | What the agent may change, or null for an Ai-chan chat. |
| `listed` | `boolean` | Whether the list is everything the harness lists, which it is once the chat has taken a turn. |

### hmz chat backup

Back a chat up to its backup targets, or those named.

```text
hmz chat backup CHAT [options]
```

| Argument or option | What it is |
| --- | --- |
| `CHAT` | The chat's id, as `hmz chat list` prints it. |
| `--to TARGET` | A backup target to back up to; when not given, the targets the chat was started with. May be given more than once. |

| Example | What it does |
| --- | --- |
| `hmz chat backup 20261117T100000.000Z-ab12cd` | Back a chat up to its targets. |
| `hmz chat backup "$id" --to lab` | Back a chat up to the target named `lab`. |

Prints the targets the backup was queued for, a line each; it does not wait for the backup.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `queued` | `list` | The targets the backup was queued for. |

### hmz chat harness

A harness session is a conversation a harness such as Claude Code or Codex had on its own in a folder, outside hmz. These commands list, read, and continue them.

### hmz chat harness list

List the harness sessions of this folder, last written first.

```text
hmz chat harness list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The folder the harness sessions worked in; when not given, the current folder. |
| `--limit N` | How many to list at most, up to 200. |
| `--offset N` | How many of the newest to skip. |

| Example | What it does |
| --- | --- |
| `hmz chat harness list` | List the harness sessions of this folder. |
| `hmz chat harness list --json \| jq -r '.sessions[] \| select(.continuable) \| .id'` | Print the ids of the harness sessions that can be continued, with jq. |

Prints one line per harness session: harness, id, when it was last written, and title.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `sessions` | `list` | The harness sessions, last written first. |
| `total` | `integer` | How many there are in all, beyond this page too. |
| `offset` | `integer` | How many were skipped. |
| `limit` | `integer` | How many were listed at most. |
| `sessions[].id` | `string` | The id the harness gave the session. |
| `sessions[].harness` | `string` | The harness that ran it. |
| `sessions[].title` | `string` | The first line the person said in it. |
| `sessions[].workspace` | `string` | The folder it worked in. |
| `sessions[].model` | `string` | The model it last ran on, empty where its log gives none. |
| `sessions[].began` | `string` | When it started, in ISO 8601. |
| `sessions[].updated` | `string` | When its log was last written, in ISO 8601. |
| `sessions[].continuable` | `boolean` | Whether `hmz chat harness adopt` can continue it in a chat. |

### hmz chat harness show

Print one harness session, and what was said in it.

```text
hmz chat harness show HARNESS SESSION [options]
```

| Argument or option | What it is |
| --- | --- |
| `HARNESS` | The harness that ran the session, as `hmz chat harness list` prints it. |
| `SESSION` | The harness session's id, as `hmz chat harness list` prints it. |
| `-w, --workspace DIR` | The folder the harness sessions worked in; when not given, the current folder. |
| `--trace` | Also print what was said and done in the harness session, read from its logs. |

| Example | What it does |
| --- | --- |
| `hmz chat harness show claude 7c1d0f5e` | Print one harness session of Claude Code. |
| `hmz chat harness show claude 7c1d0f5e --trace --json \| jq .trace` | Read what was said in a harness session as JSON. |

One line per field, name then value; with `--trace`, what each harness session said and did after them.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The id the harness gave the session. |
| `harness` | `string` | The harness that ran it. |
| `title` | `string` | The first line the person said in it. |
| `workspace` | `string` | The folder it worked in. |
| `model` | `string` | The model it last ran on, empty where its log gives none. |
| `began` | `string` | When it started, in ISO 8601. |
| `updated` | `string` | When its log was last written, in ISO 8601. |
| `continuable` | `boolean` | Whether `hmz chat harness adopt` can continue it in a chat. |
| `trace` | `list` | With `--trace`, what was said and done in the harness session. |

### hmz chat harness adopt

Copies the harness session into a new chat of the folder and prints the chat's id; the session stays as it is. Send a message with `hmz chat say`.

```text
hmz chat harness adopt HARNESS SESSION [options]
```

| Argument or option | What it is |
| --- | --- |
| `HARNESS` | The harness that ran the session, as `hmz chat harness list` prints it. |
| `SESSION` | The harness session's id, as `hmz chat harness list` prints it. |
| `-w, --workspace DIR` | The folder the harness sessions worked in; when not given, the current folder. |
| `-a, --agent AGENT` | An agent of the same harness to continue with, as HARNESS[@ACCOUNT]/MODEL[:EFFORT]; by default, the session's own model. |

| Example | What it does |
| --- | --- |
| `hmz chat harness adopt claude 7c1d0f5e` | Continue a harness session of Claude Code in a new chat. |
| `hmz chat say $(hmz chat harness adopt codex 019a2b -a codex/gpt-5.2:high) "Carry on"` | Continue a harness session of Codex with another model, and send the new chat a message. |

Prints the new chat's id.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `chat` | `string` | The new chat's id. |

### hmz chat aside

Ask a read-only copy of one session about itself without affecting the run or chat.

### hmz chat aside ask

Opens a side conversation on the first question and prints its name on stderr; pass `--aside NAME` to continue in it.

```text
hmz chat aside ask QUESTION [options]
```

| Argument or option | What it is |
| --- | --- |
| `QUESTION` | The question to ask. |
| `--to SESSION` | The session to ask, written `&lt;agent>/&lt;n>` as `hmz chat aside sessions` prints it; with `--chat` and no `--to`, the chat's newest session is asked. |
| `--aside NAME` | The side conversation to go on in, by its name; when not given, a new side conversation is opened. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--epic NAME` | The epic the side questions are about, by its name; when not given, the epic in view in the workspace. |
| `--chat NAME` | The chat the side questions are about, by its name, in place of `--epic`. |

| Example | What it does |
| --- | --- |
| `hmz chat aside ask "What are you changing right now?" --to Ada/1` | Asks session Ada/1 of the epic in view in this folder a side question. |
| `hmz chat aside ask "Why did the tests fail?" --chat 20261117T100000-ab12cd` | Asks the newest session of that chat a side question. |
| `hmz chat aside ask "And after that?" --to Ada/1 --aside 3f9c2a1b` | Asks the next question in the side conversation named 3f9c2a1b. |

Prints the answer on standard output, and the name of a side conversation it opened on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `aside` | `string` | The name of the side conversation it was asked in. |
| `to` | `string` | The session that was asked, as `&lt;agent>/&lt;n>`. |
| `question` | `string` | The question that was asked. |
| `answer` | `string` | The answer the session's copy gave. |

### hmz chat aside sessions

List the sessions of an epic or a chat.

```text
hmz chat aside sessions [options]
```

| Argument or option | What it is |
| --- | --- |
| `--epic NAME` | The epic whose sessions are listed, by its name. |
| `--chat NAME` | The chat whose sessions are listed, by its name. |

| Example | What it does |
| --- | --- |
| `hmz chat aside sessions --epic 20261117T100000.000Z-ab12cd` | Lists the sessions of that epic, oldest first. |
| `hmz chat aside sessions --chat 20261117T100000-ab12cd --json \| jq -r '.sessions[-1].session'` | Prints the newest session of that chat. |

Prints one line per session, oldest first: the session as `--to` takes it, and its harness.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `sessions` | `list` | The sessions, oldest first. |
| `sessions[].session` | `string` | The session as `--to` takes it, `&lt;agent>/&lt;n>`. |
| `sessions[].agent` | `string` | The name of the agent whose session it is. |
| `sessions[].harness` | `string` | The harness that ran the session. |

### hmz chat aside list

List the side conversations open about an epic or chat.

```text
hmz chat aside list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--epic NAME` | The epic the side questions are about, by its name; when not given, the epic in view in the workspace. |
| `--chat NAME` | The chat the side questions are about, by its name, in place of `--epic`. |

| Example | What it does |
| --- | --- |
| `hmz chat aside list` | Lists the side conversations open about the epic in view in this folder. |
| `hmz chat aside list --chat 20261117T100000-ab12cd --json` | Lists the side conversations open about that chat, as JSON. |

Prints one line per side conversation, in the order opened: its name, the session it asks, how many questions it has answered, and the question it is answering now.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `asides` | `list` | The side conversations open, in the order opened. |
| `asides[].aside` | `string` | The name of the side conversation. |
| `asides[].to` | `string` | The session it asks. |
| `asides[].question` | `string` | The question it is answering now, empty when it is answering none. |
| `asides[].said` | `list` | The questions it has answered, oldest first, each with `question` and `answer`. |

### hmz chat aside show

Print the questions and answers of one side conversation.

```text
hmz chat aside show ASIDE [options]
```

| Argument or option | What it is |
| --- | --- |
| `ASIDE` | The name of the side conversation, as `hmz chat aside list` prints it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--epic NAME` | The epic the side questions are about, by its name; when not given, the epic in view in the workspace. |
| `--chat NAME` | The chat the side questions are about, by its name, in place of `--epic`. |

| Example | What it does |
| --- | --- |
| `hmz chat aside show 3f9c2a1b` | Prints every side question asked in side conversation 3f9c2a1b and its answer. |
| `hmz chat aside show 3f9c2a1b --json \| jq -r '.said[-1].answer'` | Prints the latest answer of side conversation 3f9c2a1b. |

Prints each question on a line starting with `>`, followed by its answer, oldest first.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `aside` | `string` | The name of the side conversation. |
| `to` | `string` | The session it asks. |
| `question` | `string` | The question it is answering now, empty when it is answering none. |
| `said` | `list` | The questions answered in it, oldest first. |
| `said[].question` | `string` | One question that was asked. |
| `said[].answer` | `string` | The answer to that question. |

### hmz chat aside leave

Close one side conversation, or every one in the workspace.

```text
hmz chat aside leave [ASIDE] [options]
```

| Argument or option | What it is |
| --- | --- |
| `ASIDE` | The name of the side conversation to close; left out with `--all`. |
| `--all` | Close every side conversation of the workspace. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz chat aside leave 3f9c2a1b` | Closes the side conversation named 3f9c2a1b. |
| `hmz chat aside leave --all -w ~/project` | Closes every side conversation of the workspace ~/project. |

Prints that it was closed.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `aside` | `string\|null` | The name of the side conversation closed, or null when every one was closed. |

## hmz config

The settings a daemon keeps for its machine (details, error reports, harness sessions, what `$NAME` means in a chat, backup targets, listeners, STUN and TURN servers) and for one workspace (its chat agent and the flows set up there).

```text
hmz config get [KEY] [options]
hmz config set details VALUE
hmz config set reports VALUE
hmz config set harness_sessions VALUE
hmz config set chat AGENT [options]
hmz config set prefer VALUE
hmz config set listen [SPEC...]
hmz config set ice_servers [SERVER...]
hmz config set backup VALUE
hmz config set backup.target NAME [options]
hmz config set backup.defaults [NAME...]
hmz config forget --workspace PATH
```

### hmz config get

Print the settings, or one of them.

```text
hmz config get [KEY] [options]
```

| Argument or option | What it is |
| --- | --- |
| `KEY` | The one setting to print, a field of the JSON document such as `details` or `backup`; every setting where not given. |
| `-w, --workspace PATH` | The workspace folder, as a path; the home folder where not given. |

| Example | What it does |
| --- | --- |
| `hmz config get` | Print every setting of this machine and of the home folder. |
| `hmz config get chat -w ~/project` | Print the chat agent remembered for the workspace `~/project`. |
| `hmz config get backup --json \| jq -r '.backup.targets[].name'` | Print the names of the backup targets with jq. |

One line per setting: its name and its value, text as it is and anything else as JSON. With KEY, the value alone.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |

### hmz config set

Writes one setting and prints `Saved.`; with `--json`, prints every setting as it is afterwards. Each setting is a command of its own: run `hmz config set COMMAND --help` for the values it takes.

### hmz config set details

Show or hide tool calls and thinking.

```text
hmz config set details VALUE
```

| Argument or option | What it is |
| --- | --- |
| `VALUE` | `on` or `off`; `true` and `false` are taken too. One of `on`, `true`, `off`, `false`. |

| Example | What it does |
| --- | --- |
| `hmz config set details on` | Show tool calls and thinking. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set reports

Whether Humanize sends a report of its own crashes. Nothing anybody typed, no file and no credential is ever sent.

```text
hmz config set reports VALUE
```

| Argument or option | What it is |
| --- | --- |
| `VALUE` | `on` or `off`; `true` and `false` are taken too. One of `on`, `true`, `off`, `false`. |

| Example | What it does |
| --- | --- |
| `hmz config set reports off` | Stop Humanize reporting its own failures. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set harness_sessions

The sessions each harness had of its own in a folder, which Humanize did not run, listed after its chats. They are only read: continuing one copies it into a chat, and the harness’s own files are never changed.

```text
hmz config set harness_sessions VALUE
```

| Argument or option | What it is |
| --- | --- |
| `VALUE` | `on` or `off`; `true` and `false` are taken too. One of `on`, `true`, `off`, `false`. |

| Example | What it does |
| --- | --- |
| `hmz config set harness_sessions on` | List harness sessions after the chats of a folder. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set chat

Set the chat agent remembered for a workspace.

```text
hmz config set chat AGENT [options]
```

| Argument or option | What it is |
| --- | --- |
| `AGENT` | The agent, as `-a` spells one: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` or the name of a nous. |
| `-w, --workspace PATH` | The workspace folder, as a path; the home folder where not given. |

| Example | What it does |
| --- | --- |
| `hmz config set chat claude/claude-opus-4-1` | Make new chats in the home folder start with that agent. |
| `hmz config set chat codex@work/gpt-6-sol:high -w ~/project` | Set the chat agent of the workspace `~/project`, with an account and an effort. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set prefer

Sets the preference of every chat of this machine: whether `$NAME` typed in a chat runs the harness's own skill of that name or the flow of that name, where both exist. One chat can override it with `/prefer`.

```text
hmz config set prefer VALUE
```

| Argument or option | What it is |
| --- | --- |
| `VALUE` | `native` for the harness's own skill, `flow` for the flow. One of `native`, `flow`. |

| Example | What it does |
| --- | --- |
| `hmz config set prefer flow` | Make `$NAME` in a chat run the flow where a skill has the same name. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set listen

Writes every listener the daemon opens, replacing the ones written; listeners open and close at once, and only while a secret exists. Give none to listen nowhere.

```text
hmz config set listen [SPEC...]
```

| Argument or option | What it is |
| --- | --- |
| `SPEC` | A listener spec, `tcp://ADDRESS:PORT` or `p2p`; or one JSON list of them. |

| Example | What it does |
| --- | --- |
| `hmz config set listen tcp://0.0.0.0:7000 p2p` | Listen on a TCP port and peer to peer. |
| `hmz config set listen` | Close every listener. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set ice_servers

Writes every STUN and TURN server, replacing the ones written. They are only used where this daemon is reached over a `p2p` route, beside built-in STUN servers. A TURN server's credential is read from JSON on standard input, never from the command line; `"credential": true` keeps the one written.

```text
hmz config set ice_servers [SERVER...]
```

| Argument or option | What it is |
| --- | --- |
| `SERVER` | A server's URL such as `stun:stun.example.org:3478`, a JSON object of `urls`, `username` and `credential`, one JSON list of them, or `-` to read that list from standard input. |

| Example | What it does |
| --- | --- |
| `hmz config set ice_servers stun:stun.example.org:3478` | Use one STUN server. |
| `hmz config set ice_servers - &lt; servers.json` | Read the servers, credentials included, from a JSON file. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set backup

Writes the whole `backup` setting, replacing every target and the defaults. A target whose `url` is the one `hmz config get backup` printed keeps the URL written, credentials included.

```text
hmz config set backup VALUE
```

| Argument or option | What it is |
| --- | --- |
| `VALUE` | A JSON object of `targets` and `defaults`, as `hmz config get backup --json` prints under `backup`; `-` reads it from standard input. |

| Example | What it does |
| --- | --- |
| `hmz config set backup '{"targets": [], "defaults": []}'` | Remove every backup target. |
| `hmz config set backup - &lt; backup.json` | Write the backup targets from a JSON file. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set backup.target

Adds a backup target, or changes the one of that name; what is not given stays as it was, and a new target starts on the branch `main`, backed up by hand only. The other targets are kept.

```text
hmz config set backup.target NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | Name of the backup target. |
| `--url URL` | The git repository, as a URL git pushes to; needed for a new target. |
| `--branch BRANCH` | The branch pushed to. |
| `--policy POLICY` | When it is backed up to unasked: `session` on session close, `interval` every N minutes, `end` on epic end, or `manual` for by hand only. One of `session`, `interval`, `end`, `manual`. May be given more than once. |
| `--every N` | Minutes between backups under the `interval` policy. |
| `--default` | Back new epics up to it unless they say otherwise. |
| `--no-default` | Stop backing new epics up to it by default. |
| `--remove` | Remove the target instead. |

| Example | What it does |
| --- | --- |
| `hmz config set backup.target lab --url git@github.com:you/epics.git --policy session --policy end --default` | Add the target `lab`, backed up to on session close and on epic end, as a default. |
| `hmz config set backup.target lab --policy interval --every 30` | Back `lab` up every 30 minutes instead. |
| `hmz config set backup.target lab --remove` | Remove the target `lab`. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config set backup.defaults

Set the backup targets a new epic goes to.

```text
hmz config set backup.defaults [NAME...]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | Name of a backup target; none given means a new epic is backed up nowhere by default. |

| Example | What it does |
| --- | --- |
| `hmz config set backup.defaults lab` | Back new epics up to the target `lab`. |
| `hmz config set backup.defaults` | Back new epics up to no target by default. |

The line `Saved.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz config forget

Forgets the flow a workspace opens on and how every flow was set up there. Where no epic ran there, the workspace also stops being offered.

```text
hmz config forget --workspace PATH
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace PATH` | The workspace folder, as a path. |

| Example | What it does |
| --- | --- |
| `hmz config forget -w ~/project` | Forget how the flows of `~/project` were set up. |

`Forgotten.`, or `Nothing to forget.` where nothing was set up there.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `forgot` | `boolean` | Whether there was anything to forget. |
| `workspace` | `string` | The workspace these settings are of, the home folder where none was named. |
| `flow` | `string` | The flow the workspace was last set up to run, or empty. |
| `flows` | `list` | Names of the flows set up in the workspace. |
| `chat` | `string` | The chat agent remembered for the workspace, as `-a` spells one, or empty. |
| `prefer` | `string` | What `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow`. |
| `ai_chan` | `string` | The nous the last Ai-chan conversation was made with, or empty. |
| `details` | `boolean` | Whether tool calls and thinking are shown. |
| `harness_sessions` | `boolean` | Whether harness sessions are listed in the sidebar. |
| `reports` | `boolean\|null` | Whether Humanize reports its own failures, or null if never answered. |
| `backup` | `object` | The backup targets and the defaults. |
| `backup.targets` | `list` | The git repositories epics are backed up to. |
| `backup.targets[].name` | `string` | Name of the backup target. |
| `backup.targets[].url` | `string` | URL of the repository, with its credentials removed. |
| `backup.targets[].branch` | `string` | The branch pushed to. |
| `backup.targets[].policies` | `list` | When it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only. |
| `backup.targets[].every` | `integer` | Minutes between backups under the `interval` policy. |
| `backup.defaults` | `list` | Names of the targets a new epic is backed up to. |
| `listen` | `list` | The listener specs the daemon opens. |
| `ice_servers` | `list` | The STUN and TURN servers. |
| `ice_servers[].urls` | `string\|list` | URL or URLs of the server. |
| `ice_servers[].username` | `string` | Username of a TURN server, where it has one. |
| `ice_servers[].credential` | `boolean` | `true` where a credential is kept; its value is never printed. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

## hmz driver

An env driver opens the environments of one kind, the `docker` of `-e ROLE=docker@NAME/PATH`; a harness driver drives one coding agent CLI, the `claude` of `-a ROLE=claude/MODEL`. `env` and `harness` list, show, install and remove each kind.

```text
hmz driver env list
hmz driver env show ID
hmz driver env install SOURCE [options]
hmz driver env rm ID [options]
hmz driver harness list
hmz driver harness show ID
hmz driver harness install SOURCE
hmz driver harness rm ID [options]
```

### hmz driver env

An env driver opens the environments of one kind, the `docker` of `-e ROLE=docker@NAME/PATH`. Each is a folder or archive whose hmz.toml says `type = "env-driver"`. Your own take precedence over those installed from a flowverse and then Humanize's own. Install project drivers before use. These commands list them, show one, install one with the Python packages it depends on, and remove one. Env drivers cannot be installed or removed while an epic is running.

### hmz driver env list

List the env drivers.

```text
hmz driver env list
```

| Example | What it does |
| --- | --- |
| `hmz driver env list` | List the env drivers. |
| `hmz driver env list --json \| jq -r '.skipped[].why'` | Print why each skipped env driver was skipped, with jq. |

Under Env drivers, one line per env driver: its id, where it was found, the version installed, and whether its dependencies still have to be installed; then the ones a nearer place hides, and what was skipped and why.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `env_drivers` | `list` | The env driver each id is answered by. |
| `env_drivers[].id` | `string` | The id of the env driver, as `-e` names it. |
| `env_drivers[].name` | `string` | The name it is shown as. |
| `env_drivers[].description` | `string` | One line about it. |
| `env_drivers[].origin` | `string` | Where it was found: `user`, `flowverse` or `builtin`. |
| `env_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `env_drivers[].at` | `string` | Its folder or archive. |
| `env_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `env_drivers[].env_mixins` | `list` | The env mixins it can grant. |
| `env_drivers[].pool` | `string` | The env pool it offers: `accelerated`, `compute` or `none`. |
| `env_drivers[].here_default` | `boolean` | Whether it may open an env no `-e` names. |
| `env_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `env_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `env_drivers[].url` | `string` | Where it is published, without credentials. |
| `env_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `env_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `env_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `shadowed` | `list` | The env drivers a nearer place hides, as `env_drivers`. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

### hmz driver env show

Show one env driver.

```text
hmz driver env show ID
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The id of the env driver. |

| Example | What it does |
| --- | --- |
| `hmz driver env show docker` | Show the env driver `docker`. |

Prints the env driver's id, name and place, then its folder, object, env mixins, pool, dependencies, site and what it was installed from, and the ones of its id a nearer place hides.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The id of the env driver, as `-e` names it. |
| `name` | `string` | The name it is shown as. |
| `description` | `string` | One line about it. |
| `origin` | `string` | Where it was found: `user`, `flowverse` or `builtin`. |
| `verse` | `string` | The flowverse it was installed from, or empty. |
| `at` | `string` | Its folder or archive. |
| `object` | `string` | The object that implements it, `module:attr`. |
| `env_mixins` | `list` | The env mixins it can grant. |
| `pool` | `string` | The env pool it offers: `accelerated`, `compute` or `none`. |
| `here_default` | `boolean` | Whether it may open an env no `-e` names. |
| `dependencies` | `list` | The Python packages it depends on. |
| `requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `url` | `string` | Where it is published, without credentials. |
| `installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `ready` | `boolean` | Whether its dependencies are installed. |
| `shadowed` | `list` | The env drivers of this id a nearer place hides. |

### hmz driver env install

Copies the env driver into your own, or, for `@FLOWVERSE/ID`, into that flowverse's, and installs the Python packages it depends on with uv. An installed one of the same id is replaced. Refused while an epic is running. A package may run a command of its own as it is installed or updated, with all your rights and outside the sandbox. Install only what you trust.

```text
hmz driver env install SOURCE [options]
```

| Argument or option | What it is |
| --- | --- |
| `SOURCE` | Where the env driver is: a folder or archive, `git+URL[@REF][#DIR]`, an https:// URL of an archive, or `@FLOWVERSE/ID`. |
| `--version VERSION` | For `@FLOWVERSE/ID`, the version to install; the newest `v&lt;semver>` when not given. |

| Example | What it does |
| --- | --- |
| `hmz driver env install ./e2b-driver` | Install the env driver in the folder `e2b-driver`. |
| `hmz driver env install @team/e2b --version v1.0.0` | Install version v1.0.0 of the env driver `e2b` from the flowverse `team`. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `touched` | `object` | The env driver installed, as `env_drivers` lists it. |
| `env_drivers` | `list` | The env driver each id is answered by. |
| `env_drivers[].id` | `string` | The id of the env driver, as `-e` names it. |
| `env_drivers[].name` | `string` | The name it is shown as. |
| `env_drivers[].description` | `string` | One line about it. |
| `env_drivers[].origin` | `string` | Where it was found: `user`, `flowverse` or `builtin`. |
| `env_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `env_drivers[].at` | `string` | Its folder or archive. |
| `env_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `env_drivers[].env_mixins` | `list` | The env mixins it can grant. |
| `env_drivers[].pool` | `string` | The env pool it offers: `accelerated`, `compute` or `none`. |
| `env_drivers[].here_default` | `boolean` | Whether it may open an env no `-e` names. |
| `env_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `env_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `env_drivers[].url` | `string` | Where it is published, without credentials. |
| `env_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `env_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `env_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `shadowed` | `list` | The env drivers a nearer place hides, as `env_drivers`. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

### hmz driver env rm

Removes the nearest installed copy of the env driver, or with `@FLOWVERSE/ID` the one installed from that flowverse. Asks first unless `-y` is given; any answer other than yes changes nothing and exits with status 1. Refused while an epic is running.

```text
hmz driver env rm ID [options]
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The installed env driver: its id, or `@FLOWVERSE/ID`. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz driver env rm e2b` | Remove the env driver `e2b` after confirming. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `removed` | `boolean` | Whether there was one to remove. |
| `env_drivers` | `list` | The env driver each id is answered by. |
| `env_drivers[].id` | `string` | The id of the env driver, as `-e` names it. |
| `env_drivers[].name` | `string` | The name it is shown as. |
| `env_drivers[].description` | `string` | One line about it. |
| `env_drivers[].origin` | `string` | Where it was found: `user`, `flowverse` or `builtin`. |
| `env_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `env_drivers[].at` | `string` | Its folder or archive. |
| `env_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `env_drivers[].env_mixins` | `list` | The env mixins it can grant. |
| `env_drivers[].pool` | `string` | The env pool it offers: `accelerated`, `compute` or `none`. |
| `env_drivers[].here_default` | `boolean` | Whether it may open an env no `-e` names. |
| `env_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `env_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `env_drivers[].url` | `string` | Where it is published, without credentials. |
| `env_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `env_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `env_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `shadowed` | `list` | The env drivers a nearer place hides, as `env_drivers`. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz driver harness

A harness driver drives one coding agent CLI, the `claude` of `-a ROLE=claude/MODEL`. A harness driver package is a folder or archive whose hmz.toml says `type = "harness-driver"`. Your own take precedence over those installed from a flowverse and then Humanize's own. Install project drivers before use. Listing imports active and shadowed packages. These commands list them, show one, install a package with the Python packages it depends on, and remove one. Harness drivers cannot be installed or removed while an epic is running.

### hmz driver harness list

List the harness drivers.

```text
hmz driver harness list
```

| Example | What it does |
| --- | --- |
| `hmz driver harness list` | List the harness drivers. |
| `hmz driver harness list --json \| jq -r '.harness_drivers[].name'` | Print the product each harness driver drives, with jq. |

Under Harness drivers, one line per driver: its id, the product it drives, where it was found, the version installed, and whether it does not load or its dependencies still have to be installed; then the packages a nearer place hides, and what was skipped and why.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `harness_drivers` | `list` | Every harness driver, the nearest package of each id first. |
| `harness_drivers[].id` | `string` | The id of the harness driver, as `-a` names it. |
| `harness_drivers[].name` | `string` | The product it drives. |
| `harness_drivers[].description` | `string` | One line about it. |
| `harness_drivers[].origin` | `string` | Where it was found: `user`, `flowverse`, or `builtin` for one of Humanize's own. |
| `harness_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `harness_drivers[].at` | `string` | Its folder or archive. |
| `harness_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `harness_drivers[].aliases` | `list` | The other names `-a` may call it by. |
| `harness_drivers[].agent_mixins` | `list` | The agent mixins it serves. |
| `harness_drivers[].reflective` | `list` | The modes of reflective tool it takes, `cli` and `mcp`. |
| `harness_drivers[].environment` | `boolean` | Whether its turns work in an environment. |
| `harness_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `harness_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `harness_drivers[].url` | `string` | Where it is published, without credentials. |
| `harness_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `harness_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `harness_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `harness_drivers[].loads` | `boolean` | Whether its object imports and is a harness driver. |
| `harness_drivers[].error` | `string` | Why it does not load, or empty. |
| `shadowed` | `list` | The harness driver packages a nearer place hides. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

### hmz driver harness show

Show one harness driver.

```text
hmz driver harness show ID
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The id of the harness driver, or any name it answers to. |

| Example | What it does |
| --- | --- |
| `hmz driver harness show claude` | Show the harness driver `claude`. |

Prints the driver's id, product and place, then its folder, object, aliases, agent mixins, reflective tools, environment, dependencies, site and what it was installed from, and the packages of its id a nearer place hides.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `string` | The id of the harness driver, as `-a` names it. |
| `name` | `string` | The product it drives. |
| `description` | `string` | One line about it. |
| `origin` | `string` | Where it was found: `user`, `flowverse`, or `builtin` for one of Humanize's own. |
| `verse` | `string` | The flowverse it was installed from, or empty. |
| `at` | `string` | Its folder or archive. |
| `object` | `string` | The object that implements it, `module:attr`. |
| `aliases` | `list` | The other names `-a` may call it by. |
| `agent_mixins` | `list` | The agent mixins it serves. |
| `reflective` | `list` | The modes of reflective tool it takes, `cli` and `mcp`. |
| `environment` | `boolean` | Whether its turns work in an environment. |
| `dependencies` | `list` | The Python packages it depends on. |
| `requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `url` | `string` | Where it is published, without credentials. |
| `installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `ready` | `boolean` | Whether its dependencies are installed. |
| `loads` | `boolean` | Whether its object imports and is a harness driver. |
| `error` | `string` | Why it does not load, or empty. |
| `shadowed` | `list` | The harness driver packages of this id a nearer place hides. |

### hmz driver harness install

Copies the harness driver package into your own and installs the Python packages it depends on with uv. An installed one of the same id is replaced. The response loads the installed driver. Refused while an epic is running. A package may run a command of its own as it is installed or updated, with all your rights and outside the sandbox. Install only what you trust.

```text
hmz driver harness install SOURCE
```

| Argument or option | What it is |
| --- | --- |
| `SOURCE` | Where the harness driver package is: a folder or archive, `git+URL[@REF][#DIR]`, or an https:// URL of an archive. |

| Example | What it does |
| --- | --- |
| `hmz driver harness install ./my-driver` | Install the harness driver package in the folder `my-driver`. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `touched` | `object` | The harness driver installed, as `harness_drivers` lists it. |
| `harness_drivers` | `list` | Every harness driver, the nearest package of each id first. |
| `harness_drivers[].id` | `string` | The id of the harness driver, as `-a` names it. |
| `harness_drivers[].name` | `string` | The product it drives. |
| `harness_drivers[].description` | `string` | One line about it. |
| `harness_drivers[].origin` | `string` | Where it was found: `user`, `flowverse`, or `builtin` for one of Humanize's own. |
| `harness_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `harness_drivers[].at` | `string` | Its folder or archive. |
| `harness_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `harness_drivers[].aliases` | `list` | The other names `-a` may call it by. |
| `harness_drivers[].agent_mixins` | `list` | The agent mixins it serves. |
| `harness_drivers[].reflective` | `list` | The modes of reflective tool it takes, `cli` and `mcp`. |
| `harness_drivers[].environment` | `boolean` | Whether its turns work in an environment. |
| `harness_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `harness_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `harness_drivers[].url` | `string` | Where it is published, without credentials. |
| `harness_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `harness_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `harness_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `harness_drivers[].loads` | `boolean` | Whether its object imports and is a harness driver. |
| `harness_drivers[].error` | `string` | Why it does not load, or empty. |
| `shadowed` | `list` | The harness driver packages a nearer place hides. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

### hmz driver harness rm

Removes your installed copy of the harness driver package. Asks first unless `-y` is given; any answer other than yes changes nothing and exits with status 1. Refused while an epic is running.

```text
hmz driver harness rm ID [options]
```

| Argument or option | What it is |
| --- | --- |
| `ID` | The installed harness driver package's id. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz driver harness rm my-driver` | Remove the harness driver package `my-driver` after confirming. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `removed` | `boolean` | Whether there was one to remove. |
| `harness_drivers` | `list` | Every harness driver, the nearest package of each id first. |
| `harness_drivers[].id` | `string` | The id of the harness driver, as `-a` names it. |
| `harness_drivers[].name` | `string` | The product it drives. |
| `harness_drivers[].description` | `string` | One line about it. |
| `harness_drivers[].origin` | `string` | Where it was found: `user`, `flowverse`, or `builtin` for one of Humanize's own. |
| `harness_drivers[].verse` | `string` | The flowverse it was installed from, or empty. |
| `harness_drivers[].at` | `string` | Its folder or archive. |
| `harness_drivers[].object` | `string` | The object that implements it, `module:attr`. |
| `harness_drivers[].aliases` | `list` | The other names `-a` may call it by. |
| `harness_drivers[].agent_mixins` | `list` | The agent mixins it serves. |
| `harness_drivers[].reflective` | `list` | The modes of reflective tool it takes, `cli` and `mcp`. |
| `harness_drivers[].environment` | `boolean` | Whether its turns work in an environment. |
| `harness_drivers[].dependencies` | `list` | The Python packages it depends on. |
| `harness_drivers[].requires_python` | `string` | The Python versions it runs on, or empty for any. |
| `harness_drivers[].url` | `string` | Where it is published, without credentials. |
| `harness_drivers[].installed` | `object` | What it was installed from, `version`, `commit`, `url` and `path`; null for one not installed. |
| `harness_drivers[].site` | `string` | The folder its dependencies are installed in, or empty for none. |
| `harness_drivers[].ready` | `boolean` | Whether its dependencies are installed. |
| `harness_drivers[].loads` | `boolean` | Whether its object imports and is a harness driver. |
| `harness_drivers[].error` | `string` | Why it does not load, or empty. |
| `shadowed` | `list` | The harness driver packages a nearer place hides. |
| `skipped` | `list` | What could not be taken, each `at` and `why`. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

## hmz env

An environment is where the agents of a chat or an epic work, a folder on this machine, in a container or on another host. These commands do there what the Environments view of the web page does: browse, read, write and search files, stage and commit changes, rewind to a snapshot, run a command and open a terminal. The host is named with `--workspace` and `--slot`, or with `--chat`; an environment is open only while its chat or epic is going.

```text
hmz env list [options]
hmz env ls [PATH] [options]
hmz env stat PATH [options]
hmz env read PATH [options]
hmz env find [NAME] [options]
hmz env search QUERY [options]
hmz env write PATH [options]
hmz env mkdir PATH [options]
hmz env mv PATH TO [options]
hmz env rm PATH [options]
hmz env exec [ARGV...] [options]
hmz env git status [options]
hmz env git diff [PATHS...] [options]
hmz env git log [options]
hmz env git stage [PATHS...] [options]
hmz env git unstage [PATHS...] [options]
hmz env git discard [PATHS...] [options]
hmz env git commit --message TEXT [options]
hmz env git snapshots [options]
hmz env git rewind REF [options]
hmz env term open [options]
hmz env term list [options]
hmz env term close TERM [options]
```

### hmz env list

Lists the environments of the chat or epic going on a host, or of its last one. An environment derived from another, such as a worktree or a clone, is listed after the one it came from. The id, chain or role printed here is what `--env` takes in the other commands.

```text
hmz env list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |

| Example | What it does |
| --- | --- |
| `hmz env list` | List the environments of the epic going in the current folder. |
| `hmz env list -w ~/project --json \| jq -r '.envs[].id'` | Print the ids of the environments of another folder's epic. |
| `hmz env list --chat 20261124-fix-login` | List the environments of a chat. |

One line per environment: id, chain, driver, working directory, what it serves, and `closed` or `unavailable` where it is.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The folder of the host that was asked, as the daemon names it. |
| `slot` | `string` | The slot of the host that was asked, an empty string for the folder's own host. |
| `envs` | `list` | The environments, each root environment in the order of its roles and each derived one after the one it came from. |
| `envs[].id` | `string` | The id the host knows the environment by, which `--env` takes. |
| `envs[].role` | `string` | The environment role it fills in the flow. |
| `envs[].chain` | `string` | Its label: its role followed by each derivation that made it. |
| `envs[].parent` | `string\|null` | The id of the environment it was derived from, or null for a root environment. |
| `envs[].run` | `integer` | The number of the epic it belongs to. |
| `envs[].driver` | `string` | Its kind, such as `local`, `docker` or `ssh`. |
| `envs[].provider` | `string` | The runtime it is on. |
| `envs[].workdir` | `string` | Its working directory, on its own machine. |
| `envs[].available` | `boolean` | Whether it can be reached at all. |
| `envs[].open` | `boolean` | Whether it is open; a closed one is listed and refuses every command. |
| `envs[].caps` | `list` | What it serves, of `files`, `shell`, `bash`, `git`, `git_worktree`, `rewind`, `scratch` and `temp_clone`; a command needs `files`, `git` or `shell`. |
| `envs[].declared` | `list` | What its role declares in the flow, of the same names as `caps`. |
| `envs[].facts` | `object` | `cpu`, `memory`, `gpu_count` and `gpu_memory` as found on its machine, each null where not found. |

### hmz env ls

List a directory of an environment.

```text
hmz env ls [PATH] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | The directory to list, relative to the environment's working directory, or absolute. Default `.`. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env ls` | List the working directory of the first open environment. |
| `hmz env ls src --env coder --json` | List the directory `src` of the environment `coder` as JSON. |

One line per entry, directories first: its kind (`d` directory, `-` file, `l` link, `?` other), size in bytes, when it was last changed, and name.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |
| `entries` | `list` | The entries of the directory, directories first and then by name. |
| `entries[].name` | `string` | The entry's file name. |
| `entries[].kind` | `string` | What the entry is: `file`, `dir`, `link` or `other`. |
| `entries[].size` | `integer` | Its size in bytes. |
| `entries[].mtime` | `number` | When it was last changed, in seconds since the Unix epoch. |
| `entries[].target` | `string\|null` | Where a link points, or null if not a link. |

### hmz env stat

Show what one path of an environment is.

```text
hmz env stat PATH [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env stat src/app.py --json` | Print the kind, size and time of one file as JSON. |

One line, as `hmz env ls` prints an entry, with the absolute path in place of the name.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as an absolute path on the environment's machine. |
| `name` | `string` | The entry's file name. |
| `kind` | `string` | What the entry is: `file`, `dir`, `link` or `other`. |
| `size` | `integer` | Its size in bytes. |
| `mtime` | `number` | When it was last changed, in seconds since the Unix epoch. |
| `target` | `string\|null` | Where a link points, or null if not a link. |

### hmz env read

Prints the whole file, however long, unless `--offset` or `--length` asks for a piece of it. With `--json` it also gives the file's `etag`, which `hmz env write --if-match` takes so a write does not overwrite a change made since the file was read.

```text
hmz env read PATH [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `--offset N` | The byte to start reading at. |
| `--length N` | How many bytes to read, at most 1048576. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env read README.md` | Print a file. |
| `hmz env read README.md --json \| jq -r .etag` | Print the etag of a file, to write it back with `--if-match`. |
| `hmz env read build.log --offset 0 --length 4096` | Print the first 4096 bytes of a file. |

The bytes of the file, exactly as they are.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |
| `text` | `string` | What was read, as UTF-8 text; any byte that is not UTF-8 becomes U+FFFD. |
| `size` | `integer` | The size of the whole file in bytes. |
| `mtime` | `number` | When the file was last changed, as seconds since the Unix epoch. |
| `etag` | `string` | The SHA-256 of the whole file, which `hmz env write --if-match` takes. |
| `eof` | `boolean` | Whether what was read reaches the end of the file. |

### hmz env find

Lists the files under the environment's working directory, relative to it. In a git repository these are the files git tracks or does not ignore; elsewhere every file outside `.git` and `node_modules`.

```text
hmz env find [NAME] [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | Print only the paths that contain this text, whatever its case; when not given, every path. |
| `--limit N` | The most files the environment lists; 20000 when not given. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env find` | List every file of the environment. |
| `hmz env find test_ --json` | List the files whose path contains `test_` as JSON. |

One path per line, relative to the working directory.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `paths` | `list` | The paths found, relative to the working directory. |
| `truncated` | `boolean` | Whether the environment has more files than `--limit` let it list. |

### hmz env search

Search the files of an environment for text.

```text
hmz env search QUERY [options]
```

| Argument or option | What it is |
| --- | --- |
| `QUERY` | The text to look for, or with `--regex` a regular expression. |
| `--regex` | Read QUERY as a regular expression instead of literal text. |
| `--case` | Match case; without it `a` also finds `A`. |
| `--glob GLOB` | Search only the files whose path matches this glob, such as `*.py`. |
| `--limit N` | The most matches to print; 2000 when not given. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env search TODO` | Find every line that contains `TODO`. |
| `hmz env search 'def \w+_test' --regex --glob '*.py' --json` | Search the Python files with a regular expression and print the matches as JSON. |

One line per match, as `path:line:column:text`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `matches` | `list` | The matches found. |
| `matches[].path` | `string` | The file, relative to the working directory. |
| `matches[].line` | `integer` | The line number, counting from 1. |
| `matches[].column` | `integer` | The column the match starts at, counting from 1. |
| `matches[].text` | `string` | The line that matched. |
| `truncated` | `boolean` | Whether there were more matches than `--limit`. |

### hmz env write

Makes the file hold what is read from standard input, or from the local file `--from` names. With `--if-match` it writes only if the file is still as it was read, and is refused, leaving the file alone, if it changed since.

```text
hmz env write PATH [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `--from FILE` | A file of this machine to read what is written from; when not given, standard input. |
| `--if-match ETAG` | Write only if the file's etag is still this one, as `hmz env read --json` printed it; an empty value, `--if-match ''`, writes only if there is no file yet. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `echo hello \| hmz env write notes/hello.txt` | Write standard input to a file, making it or replacing what it holds. |
| `hmz env write src/app.py --from app.py` | Write a local file into the environment. |
| `hmz env write README.md --from README.md --if-match "$ETAG"` | Write only if the file has not changed since its etag was read. |
| `hmz env write new.txt --from new.txt --if-match ''` | Write a new file, and refuse if one is already there. |

`Saved.`

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |
| `etag` | `string` | The file's new etag, for the next `--if-match`. |
| `size` | `integer` | How many bytes the file now holds. |
| `mtime` | `number` | When it was written, as seconds since the Unix epoch. |

### hmz env mkdir

Make a directory in an environment, with the directories above it.

```text
hmz env mkdir PATH [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env mkdir docs/guides` | Make the directory `docs/guides`, and `docs` if it is missing. |

Prints `Created`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |

### hmz env mv

Move or rename a path of an environment.

```text
hmz env mv PATH TO [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `TO` | The path to move it to. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env mv notes.txt docs/notes.md` | Move a file and rename it. |

Prints `Renamed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |
| `to` | `string` | The path it was moved to, as it was given. |

### hmz env rm

Deletes the path and everything under it; this cannot be undone. It asks first; `--yes` skips the question, and is needed where nobody can be asked: with `--json`, or when standard input is not a terminal.

```text
hmz env rm PATH [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | A path in the environment, relative to its working directory, or absolute. |
| `-y, --yes` | Do it without asking first. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env rm build` | Delete the folder `build` after asking. |
| `hmz env rm build --yes --json` | Delete it without asking, and answer as JSON. |

Prints the question on standard error, and then `Deleted`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | The path as given on the command line. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz env exec

Runs the command in the working directory of an environment of the epic or chat that is going, as its flow would, waits for it to end, and prints its output. Put `--` before the command so that its own options are not read as options of hmz. For an interactive shell use `hmz env term open`.

```text
hmz env exec [ARGV...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `ARGV` | The command and its arguments, after `--`. |
| `--seconds N` | How long the command may run before it is stopped, from 1 to 3600 seconds; 120 when not given. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ROLE` | The role of the environment to run in, as `hmz env list` prints it; when not given, the first role of the flow. |

| Example | What it does |
| --- | --- |
| `hmz env exec -- git log --oneline -5` | Run a command in the environment of the current folder's epic. |
| `hmz env exec --env coder --seconds 600 --json -- make test` | Run the tests in the environment `coder` for up to ten minutes and answer as JSON. |

What the command wrote to standard output, on standard output, and what it wrote to standard error, on standard error; the last 1048576 bytes of each.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `code` | `integer\|null` | The command's exit status, or null if it was stopped at its time limit. |
| `stdout` | `string` | The last 1048576 bytes the command wrote to standard output, as text. |
| `stderr` | `string` | The last 1048576 bytes the command wrote to standard error, as text. |

| Status | Meaning |
| --- | --- |
| `5` | The command ran and exited with a status other than 0, or was stopped at its time limit. |

### hmz env git

These commands work the git repository the environment's working directory is in, as the Changes panel of the web page does: status, diff and log; stage, unstage, discard and commit; and the snapshots hmz took, with rewinding to one. They are refused in an environment that has no git.

### hmz env git status

Show the branch and the changed files of an environment.

```text
hmz env git status [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git status` | Show the branch and what has changed. |
| `hmz env git status --json \| jq -r '.files[].path'` | Print the path of every changed file. |

Prints the branch, then how far it is ahead of and behind its upstream, then one line per changed file: two characters for the index and the working tree, as `git status --short` writes them with `.` for unchanged, and the path.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `root` | `string` | The top directory of the repository. |
| `branch` | `string\|null` | The branch checked out, or null when none is. |
| `head` | `string\|null` | The commit checked out, or null before the first commit. |
| `upstream` | `string\|null` | The branch's upstream, or null when it has none. |
| `ahead` | `integer` | How many commits the branch is ahead of its upstream. |
| `behind` | `integer` | How many commits the branch is behind its upstream. |
| `files` | `list` | The changed files. |
| `files[].path` | `string` | The file, relative to the top of the repository. |
| `files[].orig` | `string` | The path it was renamed or copied from; present only where it was. |
| `files[].index` | `string` | One character for its change in the index: `M` modified, `A` added, `D` deleted, `R` renamed, `.` unchanged, `?` untracked. |
| `files[].worktree` | `string` | One character for its change in the working tree, read as `index` is. |
| `files[].state` | `string` | `conflict` for an unmerged file, `untracked` for an untracked one, `changed` otherwise. |

### hmz env git diff

Prints a unified diff of what is not yet staged, the working tree against the index. With `--staged` it prints what is staged, the index against the commit checked out. Without paths it covers every changed file.

```text
hmz env git diff [PATHS...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATHS` | The files to show, relative to the top of the repository; when none is given, every changed file. |
| `--staged` | Show what is staged instead of what is not. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git diff` | Show every change that is not staged. |
| `hmz env git diff src/app.py --staged` | Show what is staged of one file. |

Prints a unified diff, file after file; a binary file is named in one line instead.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `staged` | `boolean` | Whether this is the diff of what is staged. |
| `files` | `list` | One entry per file, in the order asked for. |
| `files[].path` | `string` | The file, relative to the top of the repository. |
| `files[].binary` | `boolean` | Whether git reads the file as binary, in which case there is no diff text. |
| `files[].diff` | `string` | The unified diff of the file, an empty string where nothing changed or the file is binary. |

### hmz env git log

List the latest commits of an environment.

```text
hmz env git log [options]
```

| Argument or option | What it is |
| --- | --- |
| `--limit N` | The most commits to list; 50 when not given. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git log --limit 10` | List the ten latest commits. |
| `hmz env git log --json \| jq -r '.commits[0].hash'` | Print the hash of the commit checked out. |

One line per commit, newest first: short hash, date, author and subject.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `commits` | `list` | The commits, from the one checked out, newest first. |
| `commits[].hash` | `string` | The commit's full hash. |
| `commits[].parents` | `list` | The hashes of its parent commits. |
| `commits[].author` | `string` | Who wrote it. |
| `commits[].date` | `string` | When it was written, ISO 8601. |
| `commits[].subject` | `string` | The first line of its message. |

### hmz env git stage

Stage changes for the next commit.

```text
hmz env git stage [PATHS...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATHS` | The paths to act on, relative to the top of the repository as `hmz env git status` prints them. |
| `-A, --all` | Act on every changed path instead of naming paths. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git stage src/app.py README.md` | Stage the changes to two files. |
| `hmz env git stage --all` | Stage every change, untracked files included. |

The paths acted on, one per line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `paths` | `list` | The paths that were acted on. |

### hmz env git unstage

Take staged changes out of the next commit, keeping them in the files.

```text
hmz env git unstage [PATHS...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATHS` | The paths to act on, relative to the top of the repository as `hmz env git status` prints them. |
| `-A, --all` | Act on every changed path instead of naming paths. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git unstage README.md` | Unstage the changes to one file. |
| `hmz env git unstage --all` | Unstage everything that is staged. |

The paths acted on, one per line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `paths` | `list` | The paths that were acted on. |

### hmz env git discard

Puts each file back as the index has it and deletes the untracked files named; this cannot be undone. It asks first; `--yes` skips the question, and is needed where nobody can be asked: with `--json`, or when standard input is not a terminal.

```text
hmz env git discard [PATHS...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATHS` | The paths to act on, relative to the top of the repository as `hmz env git status` prints them. |
| `-A, --all` | Act on every changed path instead of naming paths. |
| `-y, --yes` | Do it without asking first. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git discard src/app.py` | Discard the changes to one file after asking. |
| `hmz env git discard --all --yes` | Discard every change that is not staged, without asking. |

The paths acted on, one per line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `paths` | `list` | The paths that were acted on. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz env git commit

Commit what is staged.

```text
hmz env git commit --message TEXT [options]
```

| Argument or option | What it is |
| --- | --- |
| `-m, --message TEXT` | The commit message. |
| `--amend` | Amend the commit checked out instead of adding a new one. |
| `-a, --all` | Stage every change first, untracked files included, then commit. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git commit -m 'fix: handle empty input'` | Commit the staged changes. |
| `hmz env git commit --all -m 'docs: update'` | Stage every change and commit it. |
| `hmz env git commit --amend -m 'fix: handle no input'` | Replace the last commit with what is staged and a new message. |

The hash of the new commit.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `head` | `string` | The hash of the new commit. |

### hmz env git snapshots

A snapshot is the whole working tree as it was at one moment, kept by hmz as a git ref without touching the branch. The list is oldest first; `hmz env git rewind` takes one of these refs.

```text
hmz env git snapshots [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git snapshots` | List the snapshot refs, oldest first. |
| `hmz env git snapshots --json \| jq -r '.snapshots[-1]'` | Print the latest snapshot ref. |

One snapshot ref per line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `snapshots` | `list` | The snapshot refs, each a ref `hmz env git rewind` takes. |

### hmz env git rewind

Resets the working tree to the snapshot; every change made since, committed or not, is lost. It is refused while an agent is working in the environment: stop it first. It asks first; `--yes` skips the question, and is needed with `--json` or when standard input is not a terminal.

```text
hmz env git rewind REF [options]
```

| Argument or option | What it is |
| --- | --- |
| `REF` | The snapshot to rewind to, a ref as `hmz env git snapshots` prints it. |
| `-y, --yes` | Do it without asking first. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env git rewind refs/hmz/snapshots/20260314T091500.120Z-a1b2c3/before` | Rewind to a snapshot after asking. |
| `hmz env git rewind refs/hmz/snapshots/20260314T091500.120Z-a1b2c3/before --yes --json` | Rewind without asking, and answer as JSON. |

Prints the question on standard error, and then that the environment was rewound.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `ref` | `string` | The snapshot the environment was rewound to. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz env term

A terminal is a shell that runs in an environment. It keeps running when nobody is attached to it, on the web page or here, until it exits or is closed; several people can be attached to one at once.

### hmz env term open

Starts a shell in the environment's working directory, or comes back to a running one with `--term`, and attaches this terminal to it until the shell exits. Typing `~.` at the start of a line detaches and leaves it running. When standard input is not a terminal, it is typed into the shell and its output is printed until the shell exits. With `--json` it does not attach: it starts the terminal, prints its id and leaves it running.

```text
hmz env term open [options]
```

| Argument or option | What it is |
| --- | --- |
| `--term ID` | A running terminal to come back to, by its id as `hmz env term list` prints it; when not given, a new terminal is started. |
| `--cols N` | How many columns wide the terminal is; when not given, the width of this terminal. |
| `--rows N` | How many rows high the terminal is; when not given, the height of this terminal. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env term open` | Open a shell in the first open environment. |
| `hmz env term open --term t3` | Come back to a terminal that was left running. |
| `printf 'make test\nexit\n' \| hmz env term open` | Type two lines into a new shell and print its output until it exits. |
| `hmz env term open --json` | Start a terminal without attaching, and print its id. |

Prints what the terminal prints, as it prints it, and when it ends a line on standard error saying how.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `term` | `string` | The terminal's id, which `--term` and `hmz env term close` take. |
| `shell` | `list\|null` | The command the terminal runs, as a list of words, or null for the environment's login shell. |
| `replay` | `string` | What a terminal come back to with `--term` had already printed, as text; an empty string for a new one. |

### hmz env term list

List the terminals of an environment.

```text
hmz env term list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env term list` | List the terminals of the first open environment. |
| `hmz env term list --json \| jq -r '.terms[] \| select(.alive) \| .term'` | Print the ids of the terminals still running. |

Prints one line per terminal: id, title, size as columns x rows, and `[exited]` once it has ended.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `terms` | `list` | The terminals that are running, or that somebody still has open. |
| `terms[].term` | `string` | The terminal's id. |
| `terms[].env` | `string` | The id of the environment it runs in. |
| `terms[].title` | `string` | Its name, as the page shows it. |
| `terms[].cols` | `integer` | How many columns wide it is. |
| `terms[].rows` | `integer` | How many rows high it is. |
| `terms[].alive` | `boolean` | Whether it is still running. |

### hmz env term close

Close a terminal, which ends the shell running in it.

```text
hmz env term close TERM [options]
```

| Argument or option | What it is |
| --- | --- |
| `TERM` | The terminal's id, as `hmz env term list` prints it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | Which host of the folder to ask: `chat:&lt;id>` for a chat or `exec:&lt;id>` for an `hmz run` epic; when not given, the folder's own host, where its epics run. |
| `--chat ID` | A chat's id as `hmz chat list` prints it; asks that chat's host instead of `--workspace` and `--slot`. |
| `--env ENV` | Which environment of the host to work in, by id, chain or role as `hmz env list` prints them; when not given, the first open environment. |

| Example | What it does |
| --- | --- |
| `hmz env term close t3` | Close one terminal and end its shell. |

Prints `Closed.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `term` | `string` | The id of the terminal that was closed. |

## hmz flow

A flow is what an epic runs. These commands list the flows on offer in a workspace, show what one declares, list the harnesses that can fill its roles, check an epic before it starts, save a workspace's set-up of a flow, copy a flow into a workspace to change it, and install and remove flows out of the flowverses `hmz flow source` lists. Flows cannot be installed or removed while an epic is running.

```text
hmz flow list [options]
hmz flow show NAME [options]
hmz flow backends
hmz flow check FLOW [options]
hmz flow setup FLOW [options]
hmz flow fork FLOW [options]
hmz flow install FLOW [options]
hmz flow rm FLOW [options]
hmz flow source list
hmz flow source show NAME
hmz flow source add URL [options]
hmz flow source sync NAME
hmz flow source rm NAME [options]
```

### hmz flow list

List the flows on offer in a workspace.

```text
hmz flow list [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow list` | List the flows on offer in the current directory. |
| `hmz flow list -w ~/code/app --json \| jq -r '.flows[].name'` | Print the names of the flows on offer in the folder ~/code/app, with jq. |

One line per flow: its name, where it came from, and what it does.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `flows` | `list` | The flows on offer. |
| `flows[].name` | `string` | The name the flow is started by. |
| `flows[].whose` | `string` | Where the flow came from: `local` for the workspace's own, `user` for yours, or the name of a flowverse. |
| `flows[].about` | `string` | What the flow does, in one line. |
| `flow` | `string` | The flow last set up in the workspace, or empty. |
| `running` | `list` | The flows running in the workspace now. |
| `running[].ref` | `string` | The ref of the running flow. |
| `running[].name` | `string` | The name of the running flow. |
| `running[].depth` | `integer` | How many flows deep it is; 1 for the flow the epic started with. |
| `running[].since` | `number` | When it began, in the daemon's monotonic seconds. |
| `running[].id` | `integer` | Its id in the epic's journal, or 0 for none. |
| `running[].parent` | `integer` | Where the call that made it is in `running`, or null for none. |
| `running[].task` | `string` | The task it was given. |
| `running[].resumable` | `boolean` | Whether its flow can be picked up again. |

### hmz flow show

Prints what is needed to start an epic of the flow. Each agent role takes `-a ROLE=HARNESS/MODEL`, each environment role `-e ROLE=ENV`, each param `-p KEY=VALUE`, and the budget at least one of `-p budget.cost=USD`, `-p budget.duration=TIME` and `-p budget.output_tokens=N`. `hmz flow backends` lists the harnesses and models.

```text
hmz flow show NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name of the flow, as `hmz flow list` prints it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow show ralph_loop` | Show what the flow `ralph_loop` declares. |
| `hmz flow show ralph_loop --json \| jq -r '.agents[] \| select(.required and (.auto \| not)) \| .name'` | Print the names of the agent roles of `ralph_loop` that need an agent, with jq. |

The flow's name and description, its ref, whether it is resumable, each agent role with the harnesses installed that can fill it and what it may touch, each environment role, each param with its type, default and description, the options this folder last set it up with, and an `hmz run` line to fill in.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the flow. |
| `ref` | `string` | Where the flow is loaded from. |
| `description` | `string` | What the flow says it does. |
| `resumable` | `boolean` | Whether an epic of the flow can be resumed. |
| `resumes` | `boolean` | Whether the workspace has an epic of the flow to resume now. |
| `resumed` | `string` | The epic `--resume` resumes, by name, or an empty string for none. |
| `agents` | `list` | The agent roles the flow declares. |
| `agents[].name` | `string` | The role, as `-a ROLE=` names it. |
| `agents[].required` | `boolean` | Whether the role must be given an agent. |
| `agents[].auto` | `boolean` | Whether the role is a person answering, which takes no agent. |
| `agents[].harness` | `string` | The only harness that can fill the role, or empty for any. |
| `agents[].permission` | `object` | What the role's agent may touch: `preset`, `network`, and `granular` as a list of `path` and `access`. |
| `agents[].skills` | `list` | The skills the role's agent is given. |
| `agents[].clis` | `list` | The harnesses installed on the daemon's machine that can fill the role. |
| `envs` | `list` | The environment roles the flow declares. |
| `envs[].name` | `string` | The role, as `-e ROLE=` names it. |
| `envs[].required` | `boolean` | Whether the role must be given an environment. |
| `envs[].auto` | `boolean` | Whether the role is the folder the epic runs in unless given an environment. |
| `envs[].cpu` | `number\|null` | How many CPUs the role asks for, or null. |
| `envs[].memory` | `string\|null` | How much memory the role asks for, or null. |
| `envs[].gpu` | `number\|null` | How many GPUs the role asks for, or null. |
| `envs[].image` | `string\|null` | The image the role asks for, or null. |
| `envs[].driver` | `string` | The only env driver that can fill the role, or empty for any. |
| `envs[].pool` | `boolean` | Whether the role is a pool the flow acquires environments from as it goes. |
| `envs[].max_cpu` | `number\|null` | For a pool, the most CPUs one acquire may ask for, or null. |
| `envs[].total_cpu` | `number\|null` | For a pool, the most CPUs its environments may ask for together, or null. |
| `envs[].max_memory` | `number\|null` | For a pool, the most memory one acquire may ask for, or null. |
| `envs[].total_memory` | `number\|null` | For a pool, the most memory its environments may ask for together, or null. |
| `envs[].max_gpu` | `number\|null` | For a pool, the most GPUs one acquire may ask for, or null. |
| `envs[].total_gpu` | `number\|null` | For a pool, the most GPUs its environments may ask for together, or null. |
| `envs[].max_gpu_memory` | `number\|null` | For a pool, the most memory per GPU one acquire may ask for, or null. |
| `params` | `object` | The flow's params as a JSON schema; each key of `properties` is a `-p KEY=VALUE`. |
| `remembered` | `object` | What the workspace last set the flow up with: `agents`, `envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `backup`. |

### hmz flow backends

Lists what can fill an agent role on the daemon's machine, each written as `-a ROLE=` takes it: `HARNESS/MODEL` for this machine's own sign-in, `HARNESS@ACCOUNT/MODEL` for an account; an effort goes after the model as `:EFFORT`. Also lists the harnesses not installed and the env drivers an environment can be put on.

```text
hmz flow backends
```

| Example | What it does |
| --- | --- |
| `hmz flow backends` | List every harness, account and model that can fill an agent role. |
| `hmz flow backends --json \| jq -r '.clis \| keys[]'` | Print the names of the installed harnesses, with jq. |

Under Installed, one line per harness, account and model, written as `-a` takes it, then the efforts the model takes; under Not installed, the same for harnesses that can be installed; under environments, the env drivers `-e` takes.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `clis` | `object` | The installed harnesses, by name. |
| `clis.&lt;harness>.accounts` | `list` | The accounts the harness runs as, this machine's own sign-in first. |
| `clis.&lt;harness>.accounts[].name` | `string` | The account's name; empty for this machine's own sign-in. |
| `clis.&lt;harness>.accounts[].models` | `list` | The models the harness runs as that account, each `name` and `efforts`. |
| `clis.&lt;harness>.accounts[].asked` | `string` | When the harness was last asked for its models, or empty if never. |
| `clis.&lt;harness>.ready` | `boolean` | Whether the harness may be picked to fall back on without anyone picking it. |
| `installable` | `object` | The harnesses that can be installed, by name, each a list of models with `name` and `efforts`. |
| `adding` | `object` | Every harness hmz drives, by name, to what is missing for it and, where the daemon does not install it itself, how to install the CLI. |
| `envs` | `list` | The env drivers an environment can be put on, as `-e` writes each. |
| `swarms` | `list` | The harnesses, installed or not, whose turns can run wide, as a fleet. |

### hmz flow check

Takes the options `hmz run` takes and checks everything `hmz run` checks before an epic starts: the flow, each role and what fills it, the params, the budget, the epic to resume and the backup targets. Starts no agent and no environment, and does not check whether an environment can be reached.

```text
hmz flow check FLOW [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The flow: a name `hmz flow list` prints, or a path or ref as `hmz run -f` takes one. |
| `-a, --agents ROLE=AGENT` | The agent for one agent role, as `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` or the name of a nous. May be given more than once. |
| `-e, --envs ROLE=ENV` | The environment for one environment role, as `hmz run -e` writes one, for example `local` or `ssh@NAME/DIRECTORY`. May be given more than once. |
| `-p, --params KEY=VALUE` | One param of the flow, or one limit of the budget as `budget.cost=5`, `budget.duration=1h` or `budget.output_tokens=200k`. May be given more than once. |
| `--profile-flow` | Profile the flow's own Python code during the epic. |
| `--profile-environment` | Profile the programs the epic's agents start. |
| `--backup NAME` | A backup target the epic is backed up to; `none` for no backup; the default targets when not given. May be given more than once. |
| `--resume` | Check resuming the epic `hmz run --resume` would pick up instead of starting a new one. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5` | Check an epic of `ralph_loop` with one agent and a cost limit of five dollars. |
| `hmz flow check stateful_ralph --resume -p budget.cost=5 --json \| jq .names` | Check resuming `stateful_ralph` as `hmz run --resume` would, and print the agent filling each role as JSON. |

A line saying the epic can start, then the flow's ref, the agent filling each role, the budget and the backup targets, and any limit of the budget that cannot be enforced.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `flow` | `string` | The flow, as it was named. |
| `ref` | `string` | Where the flow is loaded from. |
| `declared` | `object` | What the flow declares, with the fields `hmz flow show --json` prints. |
| `names` | `object` | The name of the agent filling each agent role, by role. |
| `budget` | `object\|null` | The budget the epic would run under: `duration`, `cost`, `output_tokens` and `graceful`. |
| `backup` | `list` | The backup targets the epic would go to. |
| `unreadable` | `string` | Every limit of the budget that nothing the epic runs can enforce, in words, or empty. |
| `strict_cost_caps` | `object` | Whether strict cost caps hold the epic, and which layer of the settings decided it. |
| `strict_cost_caps.on` | `boolean` | Whether a cost limit the epic cannot hold refuses it, rather than being warned of. |
| `strict_cost_caps.by` | `string` | The layer that decided it: `settings`, `default`, or one a distribution of hmz names. |
| `strict_cost_caps.accounted` | `boolean` | Whether a cost limit also holds what is accounted rather than exact. |
| `holders` | `object` | What would hold each agent role's agent, by role: its routes, own first, each with `route`, `holder` (`none`, `native`, `refused`, `placement` or `start`) and, if refused, `why`. |

### hmz flow setup

Saves the agents, environments, params, budget, profiling and backup targets a workspace runs a flow with. A new epic of that flow in the workspace opens with them filled in, on the web page and in the terminal interface. Every required agent role needs an agent and the budget needs at least one limit.

```text
hmz flow setup FLOW [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The name of the flow, as `hmz flow list` prints it. |
| `-a, --agents ROLE=AGENT` | The agent for one agent role, as `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` or the name of a nous. May be given more than once. |
| `-e, --envs ROLE=ENV` | The environment for one environment role, as `hmz run -e` writes one, for example `local` or `ssh@NAME/DIRECTORY`. May be given more than once. |
| `-p, --params KEY=VALUE` | One param of the flow, or one limit of the budget as `budget.cost=5`, `budget.duration=1h` or `budget.output_tokens=200k`. May be given more than once. |
| `--profile-flow` | Profile the flow's own Python code during the epic. |
| `--profile-environment` | Profile the programs the epic's agents start. |
| `--backup NAME` | A backup target the epic is backed up to; `none` for no backup; the default targets when not given. May be given more than once. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow setup ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5` | Save that `ralph_loop` runs in this folder with one agent and a cost limit of five dollars. |
| `hmz flow setup ralph_loop -w ~/code/app -a coder=codex/gpt-5 -p budget.duration=2h --backup none` | Save the set-up of `ralph_loop` for the folder ~/code/app, with a time limit and no backup. |

One line saying the set-up was saved.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the flow. |
| `ref` | `string` | Where the flow is loaded from. |
| `description` | `string` | What the flow says it does. |
| `resumable` | `boolean` | Whether an epic of the flow can be resumed. |
| `resumes` | `boolean` | Whether the workspace has an epic of the flow to resume now. |
| `resumed` | `string` | The epic `--resume` resumes, by name, or an empty string for none. |
| `agents` | `list` | The agent roles the flow declares. |
| `agents[].name` | `string` | The role, as `-a ROLE=` names it. |
| `agents[].required` | `boolean` | Whether the role must be given an agent. |
| `agents[].auto` | `boolean` | Whether the role is a person answering, which takes no agent. |
| `agents[].harness` | `string` | The only harness that can fill the role, or empty for any. |
| `agents[].permission` | `object` | What the role's agent may touch: `preset`, `network`, and `granular` as a list of `path` and `access`. |
| `agents[].skills` | `list` | The skills the role's agent is given. |
| `agents[].clis` | `list` | The harnesses installed on the daemon's machine that can fill the role. |
| `envs` | `list` | The environment roles the flow declares. |
| `envs[].name` | `string` | The role, as `-e ROLE=` names it. |
| `envs[].required` | `boolean` | Whether the role must be given an environment. |
| `envs[].auto` | `boolean` | Whether the role is the folder the epic runs in unless given an environment. |
| `envs[].cpu` | `number\|null` | How many CPUs the role asks for, or null. |
| `envs[].memory` | `string\|null` | How much memory the role asks for, or null. |
| `envs[].gpu` | `number\|null` | How many GPUs the role asks for, or null. |
| `envs[].image` | `string\|null` | The image the role asks for, or null. |
| `envs[].driver` | `string` | The only env driver that can fill the role, or empty for any. |
| `envs[].pool` | `boolean` | Whether the role is a pool the flow acquires environments from as it goes. |
| `envs[].max_cpu` | `number\|null` | For a pool, the most CPUs one acquire may ask for, or null. |
| `envs[].total_cpu` | `number\|null` | For a pool, the most CPUs its environments may ask for together, or null. |
| `envs[].max_memory` | `number\|null` | For a pool, the most memory one acquire may ask for, or null. |
| `envs[].total_memory` | `number\|null` | For a pool, the most memory its environments may ask for together, or null. |
| `envs[].max_gpu` | `number\|null` | For a pool, the most GPUs one acquire may ask for, or null. |
| `envs[].total_gpu` | `number\|null` | For a pool, the most GPUs its environments may ask for together, or null. |
| `envs[].max_gpu_memory` | `number\|null` | For a pool, the most memory per GPU one acquire may ask for, or null. |
| `params` | `object` | The flow's params as a JSON schema; each key of `properties` is a `-p KEY=VALUE`. |
| `remembered` | `object` | What the workspace last set the flow up with: `agents`, `envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `backup`. |

### hmz flow fork

Copies a flow into the workspace's own flows, where it can be edited. Use `@local/ID` to run the copy.

```text
hmz flow fork FLOW [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The name of the flow to copy, as `hmz flow list` prints it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow fork ralph_loop` | Copy the flow `ralph_loop` into the current directory. |
| `hmz flow fork ralph_loop -w ~/code/app --json \| jq -r .at` | Copy `ralph_loop` into the folder ~/code/app and print where the copy is, with jq. |

What was copied and where to.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `at` | `string` | The path of the copy. |

### hmz flow install

Installs the newest `v&lt;semver>` version of a flow that is not a prerelease, or the version `--version` names: a tag, or `current` for a flow the flowverse holds. For a flow already installed this updates it or switches its version. Refused while an epic is running. A package may run a command of its own as it is installed or updated, with all your rights and outside the sandbox. Install only what you trust.

```text
hmz flow install FLOW [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The flow, as `hmz flow source show` prints it: bare for the official flowverse, `@FLOWVERSE/FLOW` for another. |
| `--version VERSION` | The version to install; the newest `v&lt;semver>` when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow install ralph_loop` | Install the newest version of `ralph_loop`, or update it to that version. |
| `hmz flow install @team/review --version v1.2.0` | Install version v1.2.0 of the flow `review` from the flowverse `team`. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `touched` | `list` | The flow installed, as `installed` lists it. |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

### hmz flow rm

Uninstalls a flow installed from a flowverse. Asks first unless `-y` is given; any answer other than yes changes nothing and exits with status 1. Refused while an epic is running.

```text
hmz flow rm FLOW [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The installed flow, as `hmz flow source list` prints it. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz flow rm ralph_loop` | Uninstall the flow `ralph_loop` after confirming. |
| `hmz flow rm @team/review -y` | Uninstall the flow `review` of the flowverse `team` without asking. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

### hmz flow source

A flowverse is a directory or archive, often a git repository, whose hmz.toml lists flows it holds and flows it points at. These commands list the flowverses and the flows installed from them, show the flows and versions one lists, and add, fetch and remove a flowverse; `hmz flow install` installs a flow out of one. A flowverse cannot be removed while an epic is running.

### hmz flow source list

List the flowverses, the installed flows and their newer versions.

```text
hmz flow source list
```

| Example | What it does |
| --- | --- |
| `hmz flow source list` | List the flowverses and the installed flows. |
| `hmz flow source list --json \| jq -r '.updates[] \| "\(.flow) \(.to)"'` | Print each installed flow that has a newer version and that version, with jq. |

Under Flowverses, one line per flowverse: its name, who named it, its URL, how many flows are installed from it; under Installed, one line per installed flow: its name, its version, its flowverse, and the newer version where there is one; then the refs to flowverses passed over and why.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

### hmz flow source show

Show the flows one flowverse lists and every version of each.

```text
hmz flow source show NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name of the flowverse, as `hmz flow source list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz flow source show official` | Show the flows and versions the flowverse `official` lists. |
| `hmz flow source show official --json \| jq -r '.flows[] \| select(.installed == "") \| .flow'` | Print the flows of `official` that are not installed, with jq. |

Prints the flowverse's name, URL and who named it, or why it lists nothing, then one line per version under each flow, the `v&lt;semver>` ones newest first and the rest marked `*`: the flow as `hmz flow install` takes it, the version, whether it is installed, and its description; then each entry point, and what it skipped and why.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the flowverse. |
| `url` | `string` | Where it is fetched from, without credentials; empty for a local one. |
| `source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `fetched` | `boolean` | Whether it has been fetched. |
| `fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `flows` | `list` | The flows it lists. |
| `flows[].id` | `string` | The id of the flow. |
| `flows[].flow` | `string` | The name `hmz flow install` takes for it. |
| `flows[].kind` | `string` | `flow` for one the flowverse holds, `ref` for one it points at. |
| `flows[].name` | `string` | The name it is shown as. |
| `flows[].description` | `string` | One line about it. |
| `flows[].url` | `string` | Where it is, without credentials: the ref's URL, or the flowverse's. |
| `flows[].path` | `string` | The folder of the flowverse it is in; empty for a ref to a flow. |
| `flows[].installed` | `string` | The version installed, or empty. |
| `flows[].default` | `string` | The version installed when none is named, or empty where one must be. |
| `flows[].versions` | `list` | Every version, the `v&lt;semver>` ones newest first and the rest after, each `version`, `semver`, `prerelease`, `ref` and `commit`. |
| `flows[].entries` | `list` | Its entry points, each `key`, `name` and `description`; empty for a ref to a flow whose default version is not fetched yet. |
| `skipped` | `list` | What it could not list, each `at` and `why`. |

### hmz flow source add

Add a flowverse by where it is.

```text
hmz flow source add URL [options]
```

| Argument or option | What it is |
| --- | --- |
| `URL` | Where the flowverse is: `git+URL[@REF][#DIR]`, an https:// URL of an archive, or a directory or archive on this machine. |
| `--name NAME` | The name to keep the flowverse under; the name its URL ends in when not given. |

| Example | What it does |
| --- | --- |
| `hmz flow source add git+https://github.com/acme/flows` | Add the flowverse kept in the GitHub repository `acme/flows`. |
| `hmz flow source add ./team-flows.tar.gz --name team` | Add a flowverse from an archive on this machine and keep it under the name `team`. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

### hmz flow source sync

Fetches the flowverse again -- a repository pulled, an archive downloaded -- and asks its refs' repositories for their tags again, so that `hmz flow source list` shows the newer versions. Fetching resets anything written into a clone.

```text
hmz flow source sync NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name of the flowverse, as `hmz flow source list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz flow source sync official` | Fetch the flowverse `official` again. |
| `hmz flow source sync official --json \| jq -r '.updates[].flow'` | Fetch `official` and print the flows that now have a newer version, with jq. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

### hmz flow source rm

Removes the ref naming the flowverse and what was fetched of it, and uninstalls every flow installed from it. Asks first unless `-y` is given; any answer other than yes changes nothing and exits with status 1. Refused while an epic is running.

```text
hmz flow source rm NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name of the flowverse, as `hmz flow source list` prints it. |
| `-y, --yes` | Do it without asking first. |

| Example | What it does |
| --- | --- |
| `hmz flow source rm team` | Remove the flowverse `team` after confirming. |
| `hmz flow source rm team -y` | Remove the flowverse `team` without asking. |

Prints what was done, in one line.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `said` | `string` | What was done, in words. |
| `verses` | `list` | The flowverses. |
| `verses[].name` | `string` | The name of the flowverse. |
| `verses[].url` | `string` | Where it is, without credentials; empty for one nothing names any more. |
| `verses[].source` | `string` | Where it comes from: `git`, `archive` or `local`; empty for one nothing names any more. |
| `verses[].origin` | `string` | Who named it: `builtin` for official, `workspace` for the workspace's refs to flowverses, `user` for any other. |
| `verses[].fetched` | `boolean` | Whether it has been fetched. |
| `verses[].fixed` | `boolean` | Whether it is built in and cannot be removed. |
| `verses[].edited` | `boolean` | Whether something is written into its clone, which fetching resets. |
| `verses[].installed` | `integer` | How many flows are installed from it. |
| `verses[].error` | `string` | Why it lists no flow: no or no valid hmz.toml at its root; empty for none. |
| `installed` | `list` | The installed flows. |
| `installed[].flow` | `string` | The name the flow is started by, and the name `hmz flow install` and `rm` take. |
| `installed[].verse` | `string` | The flowverse it was installed from. |
| `installed[].id` | `string` | The id of the flow. |
| `installed[].version` | `string` | The version installed: a tag, a ref, or `current`. |
| `installed[].commit` | `string` | The commit it was installed at, or empty where it came from no repository. |
| `installed[].url` | `string` | Where it came from, without credentials. |
| `installed[].path` | `string` | The folder of the repository or flowverse it was copied out of. |
| `installed[].skills` | `object` | Each skill URL its roles name, to the skills fetched from it. |
| `updates` | `list` | The installed flows that have a newer `v&lt;semver>` version. |
| `updates[].flow` | `string` | The name of the flow. |
| `updates[].from` | `string` | The version installed. |
| `updates[].to` | `string` | The newest version. |
| `skipped` | `list` | The refs to flowverses passed over because their name is taken, each `at` and `why`. |

| Status | Meaning |
| --- | --- |
| `1` | The controller refused it, or you did not answer yes. |

## hmz help

Prints the help of hmz, or of the command named. Prints every command at once as text or JSON, and shell completion scripts.

```text
hmz help [COMMAND...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `COMMAND` | The command to read about, as its words after `hmz`; or `completions` and a shell. |
| `--all` | Print the full help of every command, one after another. |

Asks no daemon to do anything, and takes no `--target`, `-t`.

| Example | What it does |
| --- | --- |
| `hmz help` | Show the commands of hmz, grouped by what they are about. |
| `hmz help remote add` | Show everything about `hmz remote add`. |
| `hmz help --all` | Print the full help of every command. |
| `hmz help --json` | Print every command as one JSON document, for an agent to load. |
| `hmz help --json remote` | Print `hmz remote` and the commands under it as one JSON document. |
| `hmz help completions bash > ~/.local/share/bash-completion/completions/hmz` | Write the bash completion script to where bash loads completions from. |
| `hmz help completions zsh > ~/.zfunc/_hmz` | Write the zsh completion script to a directory of zsh's `fpath`. |
| `hmz help completions fish > ~/.config/fish/completions/hmz.fish` | Write the fish completion script to where fish loads completions from. |

Prints the help text, or the completion script.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `version` | `string` | The version of hmz. |
| `usage` | `string` | The line hmz itself takes. |
| `description` | `string` | What hmz is, in a sentence or two. |
| `conventions` | `object` | What commands share unless their own help says otherwise. |
| `conventions.options` | `list` | The options commands share, each as an entry of `commands[].arguments`. |
| `conventions.exit_status` | `object` | What each shared exit code means, by code. |
| `conventions.json` | `string` | What a command prints with `--json`, when it does what was asked and when it fails. |
| `groups` | `list` | The commands grouped by what they are about, in the order `hmz --help` lists them. |
| `groups[].title` | `string` | The heading of the group. |
| `groups[].commands` | `list` | The names of the commands in the group. |
| `commands` | `list` | Every command, or only the one named, each holding the commands under it. |
| `commands[].command` | `string` | The command as it is typed, starting with `hmz`. |
| `commands[].summary` | `string` | What the command does, in a line. |
| `commands[].description` | `string` | What the command does, in a paragraph. |
| `commands[].usage` | `string` | The line the command takes. |
| `commands[].help` | `string` | The line that prints the command's own help, for a command not described further here. |
| `commands[].commands` | `list` | The commands under a group, each shaped like this one. |
| `commands[].arguments` | `list` | What the command takes, positional arguments and options. |
| `commands[].arguments[].name` | `string` | The argument or option as its help shows it. |
| `commands[].arguments[].flags` | `list` | The spellings of an option, or the name of a positional argument. |
| `commands[].arguments[].description` | `string` | What the argument or option is. |
| `commands[].arguments[].positional` | `boolean` | Whether it is given by position rather than by name. |
| `commands[].arguments[].required` | `boolean` | Whether it must be given. |
| `commands[].arguments[].repeatable` | `boolean` | Whether it may be given more than once. |
| `commands[].arguments[].takes_value` | `boolean` | Whether an option is followed by a value. |
| `commands[].arguments[].choices` | `list` | The only values it takes, or an empty list for any. |
| `commands[].arguments[].default` | `any` | Its value when it is not given, or null. |
| `commands[].examples` | `list` | Command lines to type, each with its `line` and what it `does`. |
| `commands[].prints` | `string` | What the command prints without `--json`. |
| `commands[].json` | `list` | The fields of the command's `--json` document, each with `field`, `type` and `description`. |
| `commands[].exit_status` | `object` | What each exit code of the command means, by code. |
| `commands[].see_also` | `list` | Other commands worth reading beside it. |
| `shell` | `string` | With `completions`, the shell the script is for. |
| `script` | `string` | With `completions`, the completion script. |

## hmz machine

Manage saved execution machines across env drivers. `-e` names them as `&lt;driver>@&lt;name>`.

```text
hmz machine list
hmz machine drivers
hmz machine show DRIVER [NAME]
hmz machine add DRIVER NAME [FIELD=VALUE...] [options]
hmz machine rm DRIVER NAME
hmz machine check DRIVER NAME
hmz machine discover DRIVER [options]
hmz machine import DRIVER [NAME...] [options]
```

### hmz machine list

List saved machines and this machine.

```text
hmz machine list
```

| Example | What it does |
| --- | --- |
| `hmz machine list` | List saved machines. |
| `hmz machine list --json` | Print local machine and saved machines as JSON. |

Local machine first, then one line per saved machine.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `local` | `object` | Daemon machine host, cpus, and memory. |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |

### hmz machine drivers

Every env driver except `local`, with its config JSON Schema.

```text
hmz machine drivers
```

| Example | What it does |
| --- | --- |
| `hmz machine drivers` | List available env drivers. |
| `hmz machine drivers --json` | Print driver schemas as JSON. |

One line per driver: id, source, description, and discovers.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `env_drivers` | `list` | Available env drivers. |
| `env_drivers[].id` | `string` | Driver id. |
| `env_drivers[].source` | `string` | Builtin, user, or flowverse. |
| `env_drivers[].schema` | `object\|null` | Driver config JSON Schema. |
| `env_drivers[].discovers` | `boolean` | Whether discover is supported. |

### hmz machine show

Prints fields as `field=value` lines. Omit NAME for driver defaults.

```text
hmz machine show DRIVER [NAME]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Machine to show; omit for driver defaults. |

| Example | What it does |
| --- | --- |
| `hmz machine show ssh gpu-box` | Show ssh machine `gpu-box`. |
| `hmz machine show docker` | Show default fields for docker. |

One `field=value` line per field.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `driver` | `string` | Env driver id. |
| `name` | `string\|null` | Machine name or null. |
| `fields` | `object` | Machine fields with defaults. |

### hmz machine add

Save a machine with typed fields, `workdir=...`, `fallback=...`, and `auto=true\|false`.

```text
hmz machine add DRIVER NAME [FIELD=VALUE...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |
| `FIELD=VALUE` | Typed config field, `workdir=...`, `fallback=...`, or `auto=true\|false`. |
| `--replace` | Update an existing machine, keeping unspecified fields. |

| Example | What it does |
| --- | --- |
| `hmz machine add ssh gpu-box host=gpu-box auto=true` | Add ssh machine `gpu-box` with auto-selection enabled. |
| `hmz machine add ssh gpu-box --replace workdir=/srv/repo` | Update `gpu-box` workdir while keeping other fields. |

The word `Saved`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz machine rm

Remove a saved machine.

```text
hmz machine rm DRIVER NAME
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz machine rm ssh gpu-box` | Remove ssh machine `gpu-box`. |

The word `Removed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |

### hmz machine check

Verify reachability and readiness through the machine's driver.

```text
hmz machine check DRIVER NAME
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz machine check ssh gpu-box` | Check ssh machine `gpu-box`. |
| `hmz machine check docker lab --json` | Check docker machine as JSON. |

One line per field of the check result.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `reached` | `boolean` | Whether the machine answered. |
| `said` | `string` | Driver check message. |
| `home` | `string` | Remote login home directory. |
| `cpus` | `number` | CPU count. |
| `memory` | `integer` | Memory in bytes. |
| `gpus` | `list` | GPU device ids. |
| `usable` | `list\|null` | Usable GPUs or null. |
| `gpu_memory` | `integer` | Smallest GPU memory in bytes. |
| `runtimes` | `list` | Available OCI runtimes. |
| `version` | `string` | Driver-reported version. |
| `short` | `list` | Missing declared capabilities. |
| `nodes` | `list` | Cluster node hostnames. |

| Status | Meaning |
| --- | --- |
| `1` | Machine check failed or unreachable. |

### hmz machine discover

Ask the driver for machines already configured on the daemon host.

```text
hmz machine discover DRIVER [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `--source PATH` | Path on the daemon machine (for ssh, an alternate SSH config). |

| Example | What it does |
| --- | --- |
| `hmz machine discover ssh` | Discover SSH config hosts. |
| `hmz machine discover ssh --source ~/lab/ssh_config` | Discover hosts from an alternate SSH config. |

One line per discovered machine.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `found` | `list` | Discovered machines. |
| `found[].name` | `string` | Machine name. |
| `found[].config` | `object` | Discovered config. |
| `found[].saved` | `boolean` | Whether already saved. |

### hmz machine import

Import discovered machines.

```text
hmz machine import DRIVER [NAME...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Machines to import by name or alias; omit for all. |
| `--source PATH` | Path on the daemon machine (for ssh, an alternate SSH config). |
| `--update` | Refresh previously imported machines, keeping workdir, fallback, and auto. |

| Example | What it does |
| --- | --- |
| `hmz machine import ssh gpu-box` | Import `gpu-box` from SSH config. |
| `hmz machine import ssh --update` | Refresh imported SSH machines. |

The word `Imported`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

## hmz notice

The daemon makes a notice when an epic or a chat is done, fails, is stopped, asks you a question, or waits for what to say next. Each notice has a number greater than every earlier one. These commands list the notices kept and follow new ones as they arrive.

```text
hmz notice list [options]
hmz notice follow [options]
```

### hmz notice list

List the notices the daemon keeps, oldest first.

```text
hmz notice list [options]
```

| Argument or option | What it is |
| --- | --- |
| `--after ID` | List only the notices after the one with this number. |
| `--kind KIND` | Print only notices of this kind. One of `done`, `failed`, `stopped`, `asked`, `listening`. May be given more than once. |

| Example | What it does |
| --- | --- |
| `hmz notice list` | Lists the latest notices, oldest first. |
| `hmz notice list --after 41 --kind failed --kind asked --json` | Lists, as JSON, what failed or asked a question since notice 41. |

Prints one line per notice, oldest first: its number, the local time, its kind, the chat or epic it is about, and what it says.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `notices` | `list` | The notices, oldest first, at most the latest 200. |
| `notices[].id` | `integer` | Its number, greater than that of every earlier notice. |
| `notices[].kind` | `string` | `done`, `failed`, `stopped`, `asked` or `listening`. |
| `notices[].workspace` | `string` | The workspace of the host it is about. |
| `notices[].slot` | `string` | The slot of that host. |
| `notices[].epic` | `string` | The name of the epic it is about, empty for a chat. |
| `notices[].chat` | `string` | The name of the chat it is about, empty for an epic. |
| `notices[].flow` | `string` | The epic's flow, `chat` for a chat. |
| `notices[].task` | `string` | The epic's task, or the chat's first message. |
| `notices[].role` | `string` | The role a question is asked of, else empty. |
| `notices[].text` | `string` | What it says: the question, the reply, or why it failed. |
| `notices[].at` | `number` | When it was made, seconds since the Unix epoch. |
| `last` | `integer` | The number of the newest notice the daemon has made, 0 when there is none; `hmz notice follow --after` takes it. |

### hmz notice follow

Prints one line for each notice as the daemon makes it and runs until you press ctrl+c. With `--after` it first prints the notices kept after that number. With `--json` each notice is one JSON object on a line of its own.

```text
hmz notice follow [options]
```

| Argument or option | What it is |
| --- | --- |
| `--after ID` | First print the notices kept after the one with this number; when not given, only notices made from now on are printed. |
| `--kind KIND` | Print only notices of this kind. One of `done`, `failed`, `stopped`, `asked`, `listening`. May be given more than once. |

| Example | What it does |
| --- | --- |
| `hmz notice follow` | Prints each notice as it arrives. |
| `hmz notice follow --kind asked --json \| jq -r .text` | Prints each question an epic asks you, as it is asked. |
| `hmz notice follow --after "$(hmz notice list --json \| jq .last)"` | Follows on from the newest notice, missing none made in between. |

Prints one line per notice as it arrives: its number, the local time, its kind, the chat or epic it is about, and what it says. With `--json`, prints one object per line instead.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | Its number, greater than that of every earlier notice. |
| `kind` | `string` | `done`, `failed`, `stopped`, `asked` or `listening`. |
| `workspace` | `string` | The workspace of the host it is about. |
| `slot` | `string` | The slot of that host. |
| `epic` | `string` | The name of the epic it is about, empty for a chat. |
| `chat` | `string` | The name of the chat it is about, empty for an epic. |
| `flow` | `string` | The epic's flow, `chat` for a chat. |
| `task` | `string` | The epic's task, or the chat's first message. |
| `role` | `string` | The role a question is asked of, else empty. |
| `text` | `string` | What it says: the question, the reply, or why it failed. |
| `at` | `number` | When it was made, seconds since the Unix epoch. |

## hmz remote

The daemons of other machines this machine can reach, each kept under a name with its routes. A command that takes `--target` asks the daemon it names.

```text
hmz remote list
hmz remote add NAME [ROUTE...] [options]
hmz remote rm NAME
hmz remote show NAME [options]
hmz remote ping NAME
hmz remote runners [options]
```

### hmz remote list

List this machine's daemon and the daemons of other machines.

```text
hmz remote list
```

| Example | What it does |
| --- | --- |
| `hmz remote list` | List the daemons. |
| `hmz remote list --json \| jq -r '.daemons[].name'` | Print the names `--target` takes. |

One line per daemon: its name, `secret` where a secret is kept for it and `-` where none is, and its routes.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `daemons` | `list` | This machine's daemon as `local` first, then every daemon kept, in order. |
| `daemons[].name` | `string` | The name the daemon is kept under. |
| `daemons[].routes` | `list` | Its routes, in the order they are tried. |
| `daemons[].secret` | `boolean` | Whether a secret is kept for it. |

### hmz remote add

Keeps a daemon under a name with its routes. A TCP or p2p route needs its secret, asked for at a terminal or read from standard input.

```text
hmz remote add NAME [ROUTE...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name the daemon is kept under: letters, digits, ., _ and -; it is what `--target` takes. |
| `ROUTE` | A route, tried in the order given: `ssh://[user@]host[:port]`, `wsl[:distro]`, `tcp://host:port`, `p2p` or `unix:[path]`. |
| `--replace` | Write over the daemon already kept under this name. |

| Example | What it does |
| --- | --- |
| `hmz remote add gpu ssh://gpu-box` | Add the host `gpu-box` of your SSH config as the daemon `gpu`. |
| `hmz remote add gpu ssh://me@10.0.0.7:2222 tcp://10.0.0.7:41817` | Add a daemon reached over ssh first, then over a TCP port, typing its secret at the prompt. |
| `ssh gpu-box hmz secret create laptop \| hmz remote add far p2p` | Add a daemon reached peer to peer, its secret made on its machine over ssh. |
| `hmz remote add wsl wsl` | Add the default WSL distribution as the daemon `wsl`. |

The one word `Added`, or `Saved` with `--replace`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name the daemon is kept under. |
| `routes` | `list` | Its routes, in the order they are tried. |
| `secret` | `boolean` | Whether a secret is kept for it. |

### hmz remote rm

Forget how to reach one daemon.

```text
hmz remote rm NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name the daemon is kept under: letters, digits, ., _ and -; it is what `--target` takes. |

| Example | What it does |
| --- | --- |
| `hmz remote rm gpu` | Remove the daemon `gpu` from the list; nothing on its machine changes. |

The one word `Removed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the daemon that was removed. |

### hmz remote show

Print one daemon's routes, and with `--connect` reach it.

```text
hmz remote show NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name the daemon is kept under: letters, digits, ., _ and -; it is what `--target` takes. |
| `--connect` | Reach the daemon over its routes and print its state and hmz version; exits with status 3 where it cannot be reached. |

| Example | What it does |
| --- | --- |
| `hmz remote show gpu` | Print the routes kept for the daemon `gpu`. |
| `hmz remote show gpu --connect` | Check that the daemon `gpu` can be reached, and print its version. |

One line per field: the field's name, then its value.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name the daemon is kept under. |
| `routes` | `list` | Its routes, in the order they are tried. |
| `secret` | `boolean` | Whether a secret is kept for it. |
| `state` | `string\|null` | `up` once reached with `--connect`; null where it was not asked. |
| `version` | `string\|null` | The hmz version the daemon runs, where it was reached with `--connect`; null otherwise. |

### hmz remote ping

Check reachability and latency of a remote controller target.

```text
hmz remote ping NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The name the daemon is kept under: letters, digits, ., _ and -; it is what `--target` takes. |

| Example | What it does |
| --- | --- |
| `hmz remote ping gpu` | Connect to target `gpu` and print its version and latency. |

One line with target name, version, and round-trip latency.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | Target name. |
| `ok` | `boolean` | Whether the target responded. |
| `version` | `string` | Hmz version of the target controller. |
| `latency_ms` | `number` | Round-trip connect latency in ms. |

### hmz remote runners

List the runners of a daemon, which hold its epics and chats.

```text
hmz remote runners [options]
```

| Argument or option | What it is |
| --- | --- |
| `--running` | List only the runners with an epic, a chat or a command going on. |

| Example | What it does |
| --- | --- |
| `hmz remote runners` | List the runners of this machine's daemon. |
| `hmz remote runners -t gpu --running` | List what is going on at the daemon `gpu`. |

One line per runner: its workspace, slot, state, flow and task.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `runners` | `list` | Each runner of the daemon. |
| `runners[].workspace` | `string` | The workspace the runner serves, a directory of the daemon's machine. |
| `runners[].slot` | `string` | Which runner of the workspace it is; empty for the workspace's own. |
| `runners[].pid` | `integer` | Its process ID. |
| `runners[].started` | `string` | When it started. |
| `runners[].state` | `string` | What it is doing, or `idle` where nothing is going on. |
| `runners[].kind` | `string` | The kind of what is going on; empty where nothing is. |
| `runners[].flow` | `string` | The flow of the epic going on; empty where there is none. |
| `runners[].run` | `string` | The epic going on; empty where there is none. |
| `runners[].chat` | `string` | The chat going on; empty where there is none. |
| `runners[].task` | `string` | What it was asked to do. |
| `runners[].asking` | `list` | The questions that wait for an answer. |

## hmz run

An epic is one run of a flow, held by the daemon on a host of its workspace. `start` to `status` act on one host, which `-w` and `--slot` name, the current directory's own without them; `list` to `usage` act on the epics the daemon wrote down.

```text
hmz run start FLOW [TASK] [options]
hmz run attach [options]
hmz run say TEXT [options]
hmz run answer [TEXT] [options]
hmz run face QUESTION [options]
hmz run stop [options]
hmz run quit [options]
hmz run board [KEY] [VALUE] [options]
hmz run claim [ROLE...] [options]
hmz run release ROLE [options]
hmz run afk [ROLE] [options]
hmz run status [options]
hmz run list [options]
hmz run show NAME
hmz run trace NAME
hmz run timeline NAME [options]
hmz run span NAME ID [options]
hmz run export NAME [options]
hmz run import FILE [options]
hmz run usage [options]
```

### hmz run start

Starts a flow as a new epic held by the daemon, and returns as soon as it has started; the epic runs on without this command. Roles, environments, params and the budget are written as `hmz run` takes them. Questions the epic asks wait for `hmz run answer`, unless `--away` is given. `--slot exec:` gives it a host of its own, beside any other epic of the workspace. `--follow` stays and writes the epic as `hmz run attach` does, and exits with status 1 where the epic failed.

```text
hmz run start FLOW [TASK] [options]
```

| Argument or option | What it is |
| --- | --- |
| `FLOW` | The flow to run: an installed flow's name, a path or a ref. |
| `TASK` | What the epic is to do. |
| `-a, --agents ROLE=SPEC` | What an agent role runs, as `&lt;harness>[@&lt;account>]/&lt;model>[:&lt;effort>]` or a nous name. May be given more than once. |
| `-e, --envs ROLE=SPEC` | Environment role binding (including LocalEnv override): DRIVER[@MACHINE][/WORKDIR] or DRIVER@[ADDRESS]/WORKDIR. May be given more than once. |
| `--flow-env SPEC` | Flow execution environment: DRIVER[@MACHINE][/WORKDIR] or DRIVER@[ADDRESS]/WORKDIR. |
| `-p, --params KEY=VALUE` | A param of the flow, or a limit of the budget as `budget.cost=5`, `budget.duration=30m` or `budget.output_tokens=200k`. May be given more than once. |
| `--resume` | Pick up the epic `hmz run --resume` would: the newest of its line in the workspace. |
| `--resume-from EPIC` | Pick up this epic, named as `hmz run list` prints it. |
| `--backup NAME` | A backup target the epic goes to, in place of the defaults. May be given more than once. |
| `--no-backup` | Back the epic up to no target. |
| `--profile-flow` | Sample the flow's own Python as it runs. |
| `--profile-environment` | Profile the programs the agents start. |
| `--remember` | Keep these roles, params and budget as the workspace's set-up of the flow. |
| `--scratch` | Run in a new folderless workspace instead of `--workspace`. |
| `--away` | Set every role away first, so that no question waits on a person. |
| `--follow` | Stay attached and write the epic until it ends. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run start goal 'fix the failing test' -a worker=claude/claude-haiku-4-5:low -p budget.cost=2` | Start the flow `goal` in the current directory and return. |
| `hmz run start goal 'fix it' -p budget.cost=2 --slot exec: --away --follow --json` | Start it on a new slot beside other epics, with nobody to ask, and write its messages as JSON lines until it ends. |
| `hmz run start stateful_ralph --resume -p budget.duration=1h` | Resume `stateful_ralph` here as `hmz run --resume` would, with an hour more. |

One line naming the epic's number, workspace and slot. With `--follow`, that line and then what `hmz run attach` prints.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `run` | `integer` | The epic's number on its host. |
| `slot` | `string` | The slot of the host that holds it, to pass as `--slot`. |
| `workspace` | `string` | The workspace it runs in, to pass as `--workspace`. |

| Status | Meaning |
| --- | --- |
| `130` | Interrupted while following; the epic goes on. |

### hmz run attach

Writes what the epic has done so far and then what it does, until it ends. Leaving with Ctrl-C does not stop the epic. Exits with status 1 where the epic failed. With `--json`, writes one JSON object a line, each a message of the host told apart by its `type`.

```text
hmz run attach [options]
```

| Argument or option | What it is |
| --- | --- |
| `--no-replay` | Write only what happens from now on, not what the epic has done. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run attach` | Follow the epic of this directory. |
| `hmz run attach --slot exec:1f2e --no-replay --json \| jq -c 'select(.type == "asked")'` | Print each question an epic on another slot asks from now on. |

What each agent does on standard error and each answer on standard output, as `hmz run` prints them, with the questions asked and how the epic ended.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `type` | `string` | What the message is: `welcome`, `live`, `gone`, a history record such as `started`, `event`, `asked`, `answered` or `ended`, or a snapshot such as `run`, `pending` or `board`. |
| `seq` | `integer` | Of a history record, its place in the host's history. |
| `run` | `integer` | Of a history record, the epic's number. |
| `question` | `string` | Of `asked`, the id to answer it by with `hmz run answer`. |
| `how` | `string` | Of `ended`: `done`, `stopped`, `budget`, `refused`, `failed` or `crashed`. |

| Status | Meaning |
| --- | --- |
| `130` | Interrupted while following; the epic goes on. |

### hmz run say

Says a line to the epic that is going. Without `--to` it answers a question that is listening, or else goes to the first agent with a turn open; a line that cannot go in yet waits for the agent's next turn.

```text
hmz run say TEXT [options]
```

| Argument or option | What it is |
| --- | --- |
| `TEXT` | The line to say. |
| `--to WHO` | Who the line is for: an agent's name, a session as `&lt;agent>/&lt;n>`, or `outworlder:&lt;role>`. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run say 'use the staging database'` | Say a line to the agent working now. |
| `hmz run say --to NeiKos 'skip the migration'` | Say a line to the agent named NeiKos. |

One line once the daemon has taken it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `text` | `string` | The line said. |
| `to` | `string` | Who it was said to, or empty. |

### hmz run answer

Answers a question the epic asked a person. Without `--question` it answers the only one waiting. The answer is text, the number of an offered option, or for a question with a schema a JSON value given as `--value`; one that does not fit is refused and the question stays.

```text
hmz run answer [TEXT] [options]
```

| Argument or option | What it is |
| --- | --- |
| `TEXT` | The answer in words. |
| `--question ID` | The id of the question, as `hmz run status` prints it. |
| `--value JSON` | The answer as a JSON value of the question's schema, in place of the text. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run answer yes` | Answer the only question waiting. |
| `hmz run answer -q q3 --value '{"verdict": "approve"}'` | Answer question q3 with a value of its schema. |

One line once the answer is taken.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `question` | `string` | The id of the question answered. |

### hmz run face

A flow can give a question a face, a page of HTML of its own that the web page shows in place of the plain question. This command prints that HTML for one waiting question, to save to a file and open in a browser. A question with no face is refused. Nothing in the HTML is run.

```text
hmz run face QUESTION [options]
```

| Argument or option | What it is |
| --- | --- |
| `QUESTION` | The id of a waiting question, as `hmz run status` prints it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run face q3 > face.html` | Save the face of question q3 to a file to open in a browser. |
| `hmz run face q3 --json \| jq -r .title` | Print the title of the face of question q3. |

Prints the HTML of the face, as the flow wrote it.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `question` | `string` | The id of the question the face belongs to. |
| `title` | `string` | The title of the face. |
| `html` | `string` | The HTML of the face, as the flow wrote it. |

### hmz run stop

Stops the epic: the turn under way is interrupted and the flow unwinds. `--force` also closes every session still in a turn, for an epic that does not stop.

```text
hmz run stop [options]
```

| Argument or option | What it is |
| --- | --- |
| `--force` | Stop it and close every session that has a turn open. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run stop` | Stop the epic of this folder. |
| `hmz run stop --force --slot exec:1f2e` | Force an epic on another slot that is still stopping. |

One line; with `--force`, how many sessions were closed.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `forced` | `boolean` | Whether `--force` was given. |
| `closed` | `integer` | How many sessions `--force` closed. |

### hmz run quit

Attaches to the host as a frontend and tells it to close. The host withdraws every waiting question, drops every line waiting to be said, stops every epic it runs, lets every frontend go and closes every side question; its process exits within 15 seconds. The epic's record is kept. `hmz run stop` stops the epic, and the host stays only while a frontend is attached to it.

```text
hmz run quit [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run quit` | Close the host of the epic of this folder. |
| `hmz run quit -w ~/work/app --slot exec:1f2e` | Close the host of one epic of another workspace. |

Prints one line once the host has taken the request.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The workspace of the host closed. |
| `slot` | `string` | The slot of the host closed. |

### hmz run board

The board is the lines an epic keeps for its agents and its person. With no argument this prints it; with a key, that line; with a key and a value it writes the line as the person; `--remove` removes it.

```text
hmz run board [KEY] [VALUE] [options]
```

| Argument or option | What it is |
| --- | --- |
| `KEY` | The key of one line. |
| `VALUE` | What to write on that line. |
| `--remove` | Remove the line instead of writing it. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run board` | Print the board. |
| `hmz run board deadline 'ship by Friday'` | Write the line `deadline`. |
| `hmz run board deadline --remove` | Remove that line. |

One line per board line: key, value, whose it is and who wrote it. After writing or removing, one line saying so.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `items` | `list\|null` | When reading: the board's lines, or null where the epic has no board. |
| `items[].key` | `string` | The key of the line. |
| `items[].value` | `string` | What the line says. |
| `items[].about` | `string` | What the line is about. |
| `items[].whose` | `string` | Whose line it is: the person's or the flow's. |
| `items[].by` | `string` | Who last wrote it. |
| `items[].at` | `number` | When it was last written, seconds since the Unix epoch. |
| `key` | `string` | When writing: the key of the line. |
| `value` | `string` | When writing: what was written, empty where removed. |

### hmz run claim

Claims one or more roles for as long as this command runs, so that no other frontend answers for them, and follows the epic as `hmz run attach` does. Each line typed on standard input answers the oldest question waiting on those roles. The roles are released when the command ends.

```text
hmz run claim [ROLE...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `ROLE` | A role to claim. |
| `--take` | Take a role from the frontend that claims it now. |
| `--no-replay` | Write only what happens from now on, not what the epic has done. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run claim reviewer` | Answer for `reviewer` from this terminal until the epic ends. |
| `printf 'approve\n' \| hmz run claim reviewer --take --json` | Take `reviewer`, answer its next question with `approve`, and write the epic's messages as JSON lines. |

What `hmz run attach` prints.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `type` | `string` | What the message is, as `hmz run attach --json` writes it. |

| Status | Meaning |
| --- | --- |
| `130` | Interrupted while following; the epic goes on. |

### hmz run release

Takes a role from whichever frontend claims it and releases it, so that any frontend may answer its questions again.

```text
hmz run release ROLE [options]
```

| Argument or option | What it is |
| --- | --- |
| `ROLE` | The role to release. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run release reviewer` | Free `reviewer` from a window that was left open. |

One line naming the role released.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `role` | `string` | The role released. |

### hmz run afk

A role that is away is not asked: its questions are answered with nothing at once, so the epic does not wait on a person. Away stays set after this command ends, until `--back`.

```text
hmz run afk [ROLE] [options]
```

| Argument or option | What it is |
| --- | --- |
| `ROLE` | The role, or every role. |
| `--back` | Set it back instead of away. |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run afk` | Set every role away. |
| `hmz run afk reviewer --back` | Set `reviewer` back. |

One line: away or back.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `away` | `boolean` | Whether it was set away. |
| `role` | `string` | The role, or empty for every role. |

### hmz run status

Reads the status of the host without attaching to it: whether an epic is running, stopping or idle, which flow and task, and every question waiting on a person.

```text
hmz run status [options]
```

| Argument or option | What it is |
| --- | --- |
| `-w, --workspace DIR` | The workspace, a folder on the target's machine; the current directory when not given. |
| `--slot SLOT` | The slot of the host that holds the epic, as `hmz remote runners` prints it, or the workspace's own host. |

| Example | What it does |
| --- | --- |
| `hmz run status` | Show the epic of this folder. |
| `hmz run status --json \| jq -r '.pending[].question'` | Print the ids of the questions waiting. |

One line with the state, flow, epic and task, then one line per waiting question: its id, role and text.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `workspace` | `string` | The host's workspace. |
| `slot` | `string` | The host's slot. |
| `pid` | `integer` | The host's process id. |
| `started` | `string` | When the host started, ISO 8601. |
| `state` | `string` | `running`, `stopping` or `idle`. |
| `run` | `integer` | The number of the epic going, else of the last, or 0. |
| `epic_kind` | `string` | `flow` for an epic, `chat` for a chat, or empty for none. |
| `flow` | `string` | The epic's flow, as it was named. |
| `epic` | `string` | The name the epic is recorded under. |
| `chat` | `string` | The chat's name, on a chat's host. |
| `task` | `string` | The epic's task. |
| `pending` | `list` | The questions waiting on a person. |
| `pending[].question` | `string` | The question's id. |
| `pending[].role` | `string` | The role it is asked of. |
| `pending[].text` | `string` | What is asked. |
| `pending[].mode` | `string` | `ask` for a question, `listen` for one any line answers. |
| `ended` | `object\|null` | How the last epic on this host ended, with `how` and `why`, or null. |
| `attached` | `integer` | How many frontends are attached. |
| `clients` | `list` | The frontends attached, each with `client`, `name` and `kind`. |
| `budget` | `object\|null` | The budget of the epic going, or null. |
| `usage` | `object\|null` | What the epic going has spent, or null. |
| `cost_complete` | `boolean\|null` | Whether `usage.cost` is all it has spent, or null with `usage`. |
| `cost_accounted` | `boolean\|null` | Whether `usage.cost` is all it has spent where what is accounted counts too, or null with `usage`. |
| `api_equivalent` | `number\|string\|null` | What of `usage.cost` was spent under a subscription sign-in, priced at list rates, `Infinity` where `usage.cost` is, or null with `usage`. |
| `flows` | `list` | The refs of the flow calls in progress. |
| `calls` | `list` | The flow calls in progress, oldest first. |
| `calls[].done` | `number\|string\|null` | How much of its work the call reports done, in units its flow picks, as text where it is not finite, or null where it reports nothing. |
| `calls[].total` | `number\|string\|null` | How much work the call reports there is, as text where it is not finite, or null where it reports none. |

### hmz run list

List the epics written down, newest first.

```text
hmz run list [options]
```

| Argument or option | What it is |
| --- | --- |
| `--workspace PATH` | List only the epics of the workspace at this folder path; every workspace when not given. |
| `--status STATUS` | List only the epics with this status. One of `running`, `done`, `failed`, `stopped`, `unfinished`. |
| `--flow NAME` | List only the epics of this flow. |
| `--search TEXT` | List only the runs whose task, flow or name contains this text. |
| `--offset N` | How many of the newest matching epics to skip. |
| `--limit N` | The most epics to list, from 1 to 200. Default `50`. |

| Example | What it does |
| --- | --- |
| `hmz run list` | Lists the newest 50 epics of every workspace. |
| `hmz run list --status failed --flow ralph_loop --search parser` | Lists the failed epics of the flow ralph_loop whose task mentions parser. |
| `hmz run list --json \| jq -r '.runs[].name'` | Lists the epics as JSON and prints their names with jq. |

One line per epic, newest first: name, status, flow, when it began, first line of its task. Where more match than were listed, standard error says so.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `runs` | `list` | The epics listed, newest first. |
| `runs[].name` | `string` | The epic's name. |
| `runs[].workspace` | `string` | Path of the workspace folder the epic ran in. |
| `runs[].folderless` | `boolean` | Whether that workspace has no folder of its own. |
| `runs[].kind` | `string` | Always `flow`. |
| `runs[].flow` | `string` | The flow the epic ran. |
| `runs[].task` | `string` | The first line of the epic's task, cut at 240 characters. |
| `runs[].began` | `string` | When the epic began, ISO 8601. |
| `runs[].ended` | `string` | When the epic ended, ISO 8601, or an empty string while it has not. |
| `runs[].how` | `string` | Its status: `running`, `done`, `failed`, `stopped` or `unfinished`. |
| `runs[].agents` | `list` | The epic's agents, each with `name`, `role` and `runs` (what it was started as). |
| `runs[].sessions` | `integer` | How many sessions the epic opened. |
| `runs[].resumable` | `boolean` | Whether the epic's flow can be resumed. |
| `runs[].spent` | `object\|null` | What the epic spent (cost, tokens, seconds, and each as text), or null where nothing was counted; no cost where what it spent is not known. |
| `runs[].held` | `boolean` | Whether a host of this daemon is running the epic now. |
| `runs[].slot` | `string` | The slot of the host running the epic, or an empty string. |
| `runs[].asking` | `list` | The questions the running epic waits on, each as `&lt;run>:&lt;question>`. |
| `runs[].backup` | `list` | Names of the backup targets the epic was started with. |
| `runs[].backed` | `object` | The last backup to each target, by target name, each with `at`, `ok`, `error` and `why`. |
| `runs[].error` | `string` | The exception class of `hmz.flows` the epic ended with, or an empty string. |
| `total` | `integer` | How many epics match the filters. |
| `offset` | `integer` | How many matching epics were skipped. |
| `limit` | `integer` | The most epics this answer lists. |
| `counts` | `object` | How many epics there are of each status, over every epic, by status. |
| `flows` | `list` | The name of every flow an epic ran, sorted. |

### hmz run show

Read back an epic's task, agents, sessions, spend and backups.

```text
hmz run show NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The epic's name, as `hmz run list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz run show 20261012T091500.123Z-1a2b3c` | Prints what was written down of that epic. |
| `hmz run show NAME --json \| jq .backed` | Prints how the last backup of the epic to each target went. |

Prints one line per field, the field's name and then its value, with the whole task last.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The epic's name. |
| `workspace` | `string` | Path of the workspace folder the epic ran in. |
| `folderless` | `boolean` | Whether that workspace has no folder of its own. |
| `kind` | `string` | Always `flow`. |
| `flow` | `string` | The flow the epic ran. |
| `task` | `string` | The epic's whole task. |
| `began` | `string` | When the epic began, ISO 8601. |
| `ended` | `string` | When the epic ended, ISO 8601, or an empty string while it has not. |
| `how` | `string` | Its status: `running`, `done`, `failed`, `stopped` or `unfinished`. |
| `agents` | `list` | The epic's agents, each with `name`, `role`, `runs`, `backend`, `model`, `effort` and `provider`. |
| `sessions` | `list` | The sessions the epic opened, each with `agent`, `backend`, `provider`, `ident`, `name`, `at`, `flow`, `parent` and `harness`. |
| `resumable` | `boolean` | Whether the epic's flow can be resumed. |
| `spent` | `object\|null` | What the epic spent (cost, tokens, seconds, and each as text), or null where nothing was counted; no cost where what it spent is not known. |
| `held` | `boolean` | Whether a host of this daemon is running the epic now. |
| `slot` | `string` | The slot of the host running the epic, or an empty string. |
| `asking` | `list` | The questions the running epic waits on, each as `&lt;run>:&lt;question>`. |
| `backup` | `list` | Names of the backup targets the epic was started with. |
| `backed` | `object` | The last backup to each target, by target name, each with `at`, `ok`, `error` and `why`. |
| `error` | `string` | The exception class of `hmz.flows` the epic ended with, or an empty string. |
| `at` | `string` | Path of the directory the epic is written down in, on the daemon's machine. |
| `ref` | `string` | The ref the epic's flow was started by. |
| `envs` | `list` | The environments the epic was started with. |
| `used` | `list` | The environments the epic used. |
| `params` | `object` | The params the epic was started with. |
| `budget` | `object\|null` | The budget the epic was started with, or null for none. |
| `picked_up` | `string` | Name of the epic this one resumed from, or an empty string. |
| `spent_before` | `number\|null` | US dollars its line spent before it, or null where that was not counted. |
| `profile_flow` | `boolean` | Whether the flow's own Python was profiled. |
| `profile_environment` | `boolean` | Whether the programs its agents ran were profiled. |
| `liveness` | `string` | Whether its run is going: `running`, `stopped`, or `unknown` where nothing can tell. |
| `line` | `list` | The epics of its line by name, oldest first; the newest is the one to resume. |
| `picks_up` | `boolean` | Whether a new epic can resume from this one. |
| `barred` | `string` | What stands in the way of resuming from it now, or an empty string. |
| `foreign` | `string` | Why an imported epic cannot be resumed on this machine, or an empty string. |
| `calls` | `list` | The tree of flows the epic called, each with `flow`, `task`, `began`, `ended`, `how` and `calls`. |
| `state` | `object\|null` | What the epic's own flow kept, or null where that cannot be read. |
| `unread` | `string` | Why not every session of the epic can be read, or an empty string. |

### hmz run trace

Reads the logs the epic's agents kept and prints every action of every harness session: turns, model calls, tool calls, what was said. Slow for a long epic.

```text
hmz run trace NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The epic's name, as `hmz run list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz run trace NAME` | Prints every session of the epic and its actions in order. |
| `hmz run trace NAME --json \| jq -r '.sessions[].actions[] \| select(.category == "tool") \| .name'` | Prints the name of every tool call of the epic. |

One line per harness session with its key and agent, then an indented line per action: when it started, seconds taken, category, name.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `sessions` | `list` | The sessions that did anything, in the order they started. |
| `sessions[].key` | `string` | The session, as `&lt;harness>:&lt;session id>`. |
| `sessions[].agent` | `string` | The agent the session belongs to. |
| `sessions[].actions` | `list` | What the session did, in order. |
| `sessions[].actions[].category` | `string` | The kind of action, such as `turn`, `llm` or `tool`. |
| `sessions[].actions[].name` | `string` | What the action was: the tool called, the model asked. |
| `sessions[].actions[].at` | `string` | When the action started, ISO 8601. |
| `sessions[].actions[].start` | `number` | When the action started, in seconds on the trace's clock. |
| `sessions[].actions[].seconds` | `number` | How long the action took, in seconds. |
| `sessions[].actions[].args` | `object` | Everything else the action carried, such as its input, its output and its tokens. |

### hmz run timeline

Lays the epic out as the Exomyth view draws it: a process for the flow, each harness session and each profiled program, each with tracks of spans.

```text
hmz run timeline NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The epic's name, as `hmz run list` prints it. |
| `--spans` | Also print every span under its track, with its id. |

| Example | What it does |
| --- | --- |
| `hmz run timeline NAME` | Prints the processes and tracks of the epic's timeline. |
| `hmz run timeline NAME --spans` | Also prints every span with the id `hmz run span` takes. |
| `hmz run timeline NAME --json \| jq .summary` | Prints the counts and time of the timeline by category. |

`hmz run timeline` prints a line per process, and under it a line per track; with `--spans`, it prints each span too.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `version` | `integer` | The version of the timeline document, 1. |
| `layout` | `string` | What identifies this laying out; span ids are good only with it. |
| `epic` | `string` | The epic's name. |
| `origin` | `number` | The earliest moment in the timeline, in seconds since the Unix epoch. |
| `live` | `boolean` | Whether the epic has not ended yet. |
| `strings` | `list` | Every text of the document once; other text fields are indexes into this list. |
| `processes` | `list` | The processes, each with `id`, `kind`, `name`, `label`, `start`, `end`, `parent` and `tracks`; times are microseconds from `origin`. |
| `tracks` | `list` | The tracks, each with `process`, `name`, `first`, `count`, `depths` and `spans`, the columns of its spans; a span's id is `first` plus its index. |
| `spawns` | `object` | Which span started which process, as two columns `span` and `process`. |
| `summary` | `object` | Start and end, process, track and span counts, and count, time and tokens by category. |

### hmz run span

Prints one span whole: a model call with its prompt and answer, a tool call with its input and output. Without `--layout`, the timeline is laid out first.

```text
hmz run span NAME ID [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The epic's name, as `hmz run list` prints it. |
| `ID` | The span's id, as `hmz run timeline --spans` prints it. |
| `--layout LAYOUT` | The `layout` of the timeline the id was read from; refused if the epic has been laid out again since. |

| Example | What it does |
| --- | --- |
| `hmz run span NAME 42` | Prints span 42 of the epic's timeline as it is laid out now. |
| `hmz run span NAME 42 --layout a1ed23f784909965 --json` | Prints span 42 as JSON, only if the timeline is still laid out as when the id was read. |

One line per field of the span, the field's name and then its value, and what it carried as indented JSON.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `id` | `integer` | The span's id. |
| `process` | `integer` | Id of the process the span belongs to. |
| `track` | `integer` | Index of the track the span is on. |
| `start` | `integer` | When the span started, in microseconds from the timeline's origin. |
| `dur` | `integer` | How long the span lasted, in microseconds. |
| `depth` | `integer` | How deeply the span is nested on its track. |
| `cat` | `string` | The span's category, such as `turn`, `llm` or `tool`. |
| `name` | `string` | The span's name. |
| `at` | `string` | When the span started, ISO 8601 UTC. |
| `args` | `object` | Everything the span carried, such as its input, its output and its tokens. |

### hmz run export

The daemon packs the epic into one `.hmzepic` archive, credentials struck out, written on the machine this command runs on. `hmz run import` reads it back.

```text
hmz run export NAME [options]
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The epic's name, as `hmz run list` prints it. |
| `-o, --output FILE` | The file to write, or a directory to write it into; `&lt;name>.hmzepic` in the current directory when not given; an existing file is replaced. |
| `--artifacts` | Carry the bytes of the files the run registered, not only the records of them. |

| Example | What it does |
| --- | --- |
| `hmz run export NAME` | Writes NAME.hmzepic in the current directory. |
| `hmz run export NAME -o ~/epics/` | Writes the archive into the directory ~/epics. |

Prints the path of the file written.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `path` | `string` | Absolute path of the file written. |
| `filename` | `string` | The name the daemon gave the archive, `&lt;name>.hmzepic`. |
| `size` | `integer` | The archive's size in bytes. |

### hmz run import

Sends the file to the daemon, which writes the epic down under the workspace it ran in. An epic already there is refused.

```text
hmz run import FILE [options]
```

| Argument or option | What it is |
| --- | --- |
| `FILE` | The `.hmzepic` file to import; with `--there`, its absolute path on the daemon's machine. |
| `--there` | Have the daemon read the file from that path on its own machine rather than sending it. |

| Example | What it does |
| --- | --- |
| `hmz run import NAME.hmzepic` | Sends the file to the daemon and imports the epic. |
| `hmz run import /srv/epics/NAME.hmzepic --there -t lab` | Has the daemon `lab` import a file already on its own machine. |

Prints the imported epic's name, and why it cannot be resumed here when it cannot.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | Name of the imported epic. |
| `workspace` | `string` | Path of the workspace folder the epic is kept under. |
| `resumable` | `boolean` | Whether the imported epic can be resumed on this daemon. |
| `why` | `string` | Why it cannot be resumed here, or an empty string. |

### hmz run usage

Total what chats and epics spent, by flow and by day.

```text
hmz run usage [options]
```

| Argument or option | What it is |
| --- | --- |
| `--days N` | How many days back to count, today included, from 1 to 365. Default `30`. |
| `--workspace PATH` | Count only the chats and epics of the workspace at this folder. |

| Example | What it does |
| --- | --- |
| `hmz run usage` | Totals what the last 30 days of chats and epics spent. |
| `hmz run usage --days 7 --workspace . --json \| jq .whole.cost` | Prints the dollars this workspace spent in the last seven days. |

A table of flows, costliest first, a table of the days something ran, then the total: epics, cost, output tokens, time working. Chats count as the flow `chat`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `days_back` | `integer` | How many days were counted. |
| `days` | `list` | One entry per UTC day, oldest first, each with `day` and the figures of `whole`. |
| `flows` | `list` | One entry per flow, costliest first, each with `flow` and the figures of `whole`. |
| `ended` | `object` | How many chats and epics ended each way, by status. |
| `whole` | `object` | The totals over everything counted. |
| `whole.runs` | `integer` | How many chats and epics were counted. |
| `whole.cost` | `number` | What the ones whose cost is known cost, in US dollars. |
| `whole.cost_complete` | `boolean` | Whether every one's cost is known; false makes `whole.cost` not exact. |
| `whole.output_tokens` | `integer` | How many output tokens they wrote. |
| `whole.seconds` | `number` | How many seconds their agents worked. |
| `whole.money` | `string` | The cost as text, such as `$1.25`, or `$1.25+` where it is not exact. |
| `whole.tokens` | `string` | The output tokens as text, such as `12.5k`. |
| `whole.worked` | `string` | The time working as text, such as `3m 20s`. |

## hmz runtime

Deprecated compatibility alias for `hmz machine`. Forwards every subcommand to `hmz machine` with a stderr warning.

```text
hmz runtime list
hmz runtime drivers
hmz runtime show DRIVER [NAME]
hmz runtime add DRIVER NAME [FIELD=VALUE...] [options]
hmz runtime rm DRIVER NAME
hmz runtime check DRIVER NAME
hmz runtime discover DRIVER [options]
hmz runtime import DRIVER [NAME...] [options]
```

### hmz runtime list

List saved machines and this machine.

```text
hmz runtime list
```

| Example | What it does |
| --- | --- |
| `hmz runtime list` | List saved machines. |
| `hmz runtime list --json` | Print local machine and saved machines as JSON. |

Local machine first, then one line per saved machine.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `local` | `object` | Daemon machine host, cpus, and memory. |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |

### hmz runtime drivers

Every env driver except `local`, with its config JSON Schema.

```text
hmz runtime drivers
```

| Example | What it does |
| --- | --- |
| `hmz runtime drivers` | List available env drivers. |
| `hmz runtime drivers --json` | Print driver schemas as JSON. |

One line per driver: id, source, description, and discovers.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `env_drivers` | `list` | Available env drivers. |
| `env_drivers[].id` | `string` | Driver id. |
| `env_drivers[].source` | `string` | Builtin, user, or flowverse. |
| `env_drivers[].schema` | `object\|null` | Driver config JSON Schema. |
| `env_drivers[].discovers` | `boolean` | Whether discover is supported. |

### hmz runtime show

Prints fields as `field=value` lines. Omit NAME for driver defaults.

```text
hmz runtime show DRIVER [NAME]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Machine to show; omit for driver defaults. |

| Example | What it does |
| --- | --- |
| `hmz runtime show ssh gpu-box` | Show ssh machine `gpu-box`. |
| `hmz runtime show docker` | Show default fields for docker. |

One `field=value` line per field.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `driver` | `string` | Env driver id. |
| `name` | `string\|null` | Machine name or null. |
| `fields` | `object` | Machine fields with defaults. |

### hmz runtime add

Save a machine with typed fields, `workdir=...`, `fallback=...`, and `auto=true\|false`.

```text
hmz runtime add DRIVER NAME [FIELD=VALUE...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |
| `FIELD=VALUE` | Typed config field, `workdir=...`, `fallback=...`, or `auto=true\|false`. |
| `--replace` | Update an existing machine, keeping unspecified fields. |

| Example | What it does |
| --- | --- |
| `hmz runtime add ssh gpu-box host=gpu-box auto=true` | Add ssh machine `gpu-box` with auto-selection enabled. |
| `hmz runtime add ssh gpu-box --replace workdir=/srv/repo` | Update `gpu-box` workdir while keeping other fields. |

The word `Saved`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

### hmz runtime rm

Remove a saved machine.

```text
hmz runtime rm DRIVER NAME
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz runtime rm ssh gpu-box` | Remove ssh machine `gpu-box`. |

The word `Removed`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |

### hmz runtime check

Verify reachability and readiness through the machine's driver.

```text
hmz runtime check DRIVER NAME
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Saved machine name, as `hmz machine list` prints it. |

| Example | What it does |
| --- | --- |
| `hmz runtime check ssh gpu-box` | Check ssh machine `gpu-box`. |
| `hmz runtime check docker lab --json` | Check docker machine as JSON. |

One line per field of the check result.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `reached` | `boolean` | Whether the machine answered. |
| `said` | `string` | Driver check message. |
| `home` | `string` | Remote login home directory. |
| `cpus` | `number` | CPU count. |
| `memory` | `integer` | Memory in bytes. |
| `gpus` | `list` | GPU device ids. |
| `usable` | `list\|null` | Usable GPUs or null. |
| `gpu_memory` | `integer` | Smallest GPU memory in bytes. |
| `runtimes` | `list` | Available OCI runtimes. |
| `version` | `string` | Driver-reported version. |
| `short` | `list` | Missing declared capabilities. |
| `nodes` | `list` | Cluster node hostnames. |

| Status | Meaning |
| --- | --- |
| `1` | Machine check failed or unreachable. |

### hmz runtime discover

Ask the driver for machines already configured on the daemon host.

```text
hmz runtime discover DRIVER [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `--source PATH` | Path on the daemon machine (for ssh, an alternate SSH config). |

| Example | What it does |
| --- | --- |
| `hmz runtime discover ssh` | Discover SSH config hosts. |
| `hmz runtime discover ssh --source ~/lab/ssh_config` | Discover hosts from an alternate SSH config. |

One line per discovered machine.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `found` | `list` | Discovered machines. |
| `found[].name` | `string` | Machine name. |
| `found[].config` | `object` | Discovered config. |
| `found[].saved` | `boolean` | Whether already saved. |

### hmz runtime import

Import discovered machines.

```text
hmz runtime import DRIVER [NAME...] [options]
```

| Argument or option | What it is |
| --- | --- |
| `DRIVER` | Env driver id, as `hmz machine drivers` lists them. |
| `NAME` | Machines to import by name or alias; omit for all. |
| `--source PATH` | Path on the daemon machine (for ssh, an alternate SSH config). |
| `--update` | Refresh previously imported machines, keeping workdir, fallback, and auto. |

| Example | What it does |
| --- | --- |
| `hmz runtime import ssh gpu-box` | Import `gpu-box` from SSH config. |
| `hmz runtime import ssh --update` | Refresh imported SSH machines. |

The word `Imported`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `machines` | `list` | Every saved machine after this command. |
| `machines[].driver` | `string` | Env driver id. |
| `machines[].name` | `string` | Saved machine name. |
| `machines[].config` | `object` | Driver config fields. |
| `machines[].workdir` | `string` | Default working directory, or empty. |
| `machines[].fallback` | `list` | Fallback machines as `&lt;driver>:&lt;name>`. |
| `machines[].auto` | `boolean` | Whether auto-selection may pick this machine. |
| `targets` | `list` | With `-t`/`--target` given more than once, one entry per target in the order named, in place of the fields above. |
| `targets[].target` | `string` | The target, as `-t`/`--target` named it. |
| `targets[].ok` | `boolean` | Whether it did what was asked; where it did, the fields above follow. |
| `targets[].error` | `object` | Where it did not, why: its `code` and `message`, as a refusal says them. |

| Status | Meaning |
| --- | --- |
| `1` | A target controller refused the request and its reason was printed. |
| `3` | A target controller could not be reached. |

## hmz secret

A client reaching this daemon over TCP or p2p is let in by a named secret made here and typed into the client. Managed over a trusted route only.

```text
hmz secret list
hmz secret create NAME
hmz secret rotate NAME
hmz secret revoke NAME
```

### hmz secret list

List the secrets, without their values.

```text
hmz secret list
```

| Example | What it does |
| --- | --- |
| `hmz secret list` | List the secrets. |
| `hmz secret list --json \| jq -r '.secrets[].name'` | Print the secrets' names. |

One line per secret: its name, when it was made, and when it last admitted a session, `-` for never.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `secrets` | `list` | The secrets of the daemon. |
| `secrets[].name` | `string` | The name of the secret. |
| `secrets[].created` | `string` | When it was made or last rotated, ISO 8601. |
| `secrets[].used` | `string\|null` | When it last admitted a session, ISO 8601, or `null` for a secret never used. |

### hmz secret create

Makes a new secret under a name and prints it once. Whoever holds a secret can do on this machine what you can.

```text
hmz secret create NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The secret's name: a lower-case letter or digit, then up to 31 lower-case letters, digits and -. |

| Example | What it does |
| --- | --- |
| `hmz secret create laptop` | Make the secret `laptop` and print it once. |
| `ssh gpu-box hmz secret create laptop \| hmz remote add gpu p2p` | Make a secret on `gpu-box` and keep its daemon as `gpu` here. |

The secret alone on standard output, and on standard error that it is not shown again.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the secret. |
| `secret` | `string` | The secret, shown this once. |

### hmz secret rotate

Replaces a secret with a new one, prints it once and closes the sessions of the old one. Whoever holds a secret can do on this machine what you can.

```text
hmz secret rotate NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The secret's name: a lower-case letter or digit, then up to 31 lower-case letters, digits and -. |

| Example | What it does |
| --- | --- |
| `hmz secret rotate laptop` | Replace the secret `laptop` and print the new one once. |

The secret alone on standard output, and on standard error that it is not shown again.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the secret. |
| `secret` | `string` | The secret, shown this once. |

### hmz secret revoke

Remove a secret and close its sessions.

```text
hmz secret revoke NAME
```

| Argument or option | What it is |
| --- | --- |
| `NAME` | The secret's name: a lower-case letter or digit, then up to 31 lower-case letters, digits and -. |

| Example | What it does |
| --- | --- |
| `hmz secret revoke laptop` | Stop letting in clients that use the secret `laptop`. |

The line `Revoked.`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The name of the secret revoked. |

## hmz skill

The hmz skill is a `SKILL.md` telling a harness how to use the `hmz` command line. `hmz` installs no other skill and changes none of yours.

```text
hmz skill add [options]
hmz skill list [options]
hmz skill rm [options]
hmz skill show
```

### hmz skill add

Writes the folder `hmz` into the user-level skills folder of every installed harness, or those named. Running it again replaces it, unless `hmz` did not write it.

```text
hmz skill add [options]
```

| Argument or option | What it is |
| --- | --- |
| `--for HARNESS` | Install for this harness only, by the name `hmz skill list` prints (such as claude or codex), whether or not it is installed. May be given more than once. |
| `--dir PATH` | A skills folder to use, besides the folders of the harnesses `--for` names; without `--for`, no harness's own is used; the skill is the folder `hmz` inside it. |

Asks no daemon to do anything, and takes no `--target`, `-t`.

| Example | What it does |
| --- | --- |
| `hmz skill add` | Install the skill for every harness installed on this machine. |
| `hmz skill add --for claude --for codex` | Install the skill for Claude Code and Codex only. |
| `hmz skill add --dir ~/.agents/skills` | Install the skill into the skills folder several harnesses share. |

One line per skill written, naming the harness and the path of its `SKILL.md`.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `version` | `string` | The version of hmz the skill is written by. |
| `written` | `list` | The skills written, one per folder. |
| `written[].harness` | `string\|null` | The harness whose own skills folder it is, or null for any other folder (one given with `--dir`, or one several harnesses share). |
| `written[].path` | `string` | The path of the `SKILL.md` written. |
| `written[].changed` | `boolean` | Whether the file was written, false where it already held the same text. |

### hmz skill list

Show each harness's skills folder and the hmz skill's state.

```text
hmz skill list [options]
```

| Argument or option | What it is |
| --- | --- |
| `--for HARNESS` | Only this harness, by the name `hmz skill list` prints. May be given more than once. |
| `--dir PATH` | A skills folder to use, besides the folders of the harnesses `--for` names; without `--for`, no harness's own is used; the skill is the folder `hmz` inside it. |

Asks no daemon to do anything, and takes no `--target`, `-t`.

| Example | What it does |
| --- | --- |
| `hmz skill list` | Show where each harness keeps its skills and whether the hmz skill is there. |
| `hmz skill list --json \| jq -r '.harnesses[] \| select(.state == "older") \| .harness'` | Print the harnesses whose hmz skill was written by another version of hmz. |

One line per harness: its name, its user-level skills folder, and whether the hmz skill there is current, older, not installed, or not written by hmz.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `version` | `string` | The version of hmz the skill is written by. |
| `harnesses` | `list` | Every harness that has a user-level skills folder. |
| `harnesses[].harness` | `string\|null` | The harness's name, as `--for` takes it, or null for a folder that is not one harness's own (one given with `--dir`, or one several harnesses share). |
| `harnesses[].installed` | `boolean` | Whether the harness itself is installed on this machine. |
| `harnesses[].directory` | `string` | The harness's user-level skills folder. |
| `harnesses[].path` | `string` | Where the hmz skill's `SKILL.md` is, or would be written. |
| `harnesses[].state` | `string` | One of `current` (written by this version of hmz), `older` (written by another version), `absent` (not installed), or `foreign` (a skill named hmz that hmz did not write). |
| `harnesses[].version` | `string\|null` | The version of hmz that wrote the installed skill, or null where there is none. |

### hmz skill rm

Removes the hmz skill from every folder `hmz skill list` lists, or the places named. Asks unless `--yes` is given; never removes a skill `hmz` did not write.

```text
hmz skill rm [options]
```

| Argument or option | What it is |
| --- | --- |
| `--for HARNESS` | Only this harness, by the name `hmz skill list` prints. May be given more than once. |
| `--dir PATH` | A skills folder to use, besides the folders of the harnesses `--for` names; without `--for`, no harness's own is used; the skill is the folder `hmz` inside it. |
| `-y, --yes` | Do it without asking first. |

Asks no daemon to do anything, and takes no `--target`, `-t`.

| Example | What it does |
| --- | --- |
| `hmz skill rm` | Remove the hmz skill from every harness, asking first. |
| `hmz skill rm --for codex --yes` | Remove the hmz skill from Codex without asking. |

One line per skill removed, with its path.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `removed` | `list` | The skills removed. |
| `removed[].harness` | `string\|null` | The harness whose own skills folder it is, or null for any other folder (one given with `--dir`, or one several harnesses share). |
| `removed[].path` | `string` | The path of the `SKILL.md` removed. |

### hmz skill show

Print the `SKILL.md` that `hmz skill add` would write.

```text
hmz skill show
```

Asks no daemon to do anything, and takes no `--target`, `-t`.

| Example | What it does |
| --- | --- |
| `hmz skill show` | Print the skill without installing it. |
| `hmz skill show --json \| jq -r '.files[].name'` | Print the names of the files the skill is made of. |

The text of `SKILL.md` as it would be written.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `name` | `string` | The skill's name, which is `hmz`. |
| `version` | `string` | The version of hmz the skill is written by. |
| `files` | `list` | The files the skill is made of, `SKILL.md` first. |
| `files[].name` | `string` | The file's name inside the skill's folder. |
| `files[].text` | `string` | The file's whole text. |

## hmz workspace

A workspace is a folder on the daemon's machine that epics run in and chats belong to. These commands list the workspaces, add a folder as one, forget one, and browse or complete folder paths on the daemon's machine to choose one.

```text
hmz workspace list
hmz workspace add PATH
hmz workspace forget PATH
hmz workspace browse [PATH] [options]
hmz workspace complete TYPED
```

### hmz workspace list

List the workspaces.

```text
hmz workspace list
```

| Example | What it does |
| --- | --- |
| `hmz workspace list` | List the workspaces. |
| `hmz workspace list --json \| jq -r '.workspaces[] \| select(.running) \| .path'` | Print the paths of the workspaces with an epic running, with jq. |

One line per workspace: its path, how many epics and how many chats it has, when the latest began, and whether it is running or its folder is missing; the current directory comes first, then the running ones, then the most recent.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `here` | `string` | The absolute path of the directory the command was run in. |
| `workspaces` | `list` | The workspaces. |
| `workspaces[].path` | `string` | The absolute path of the folder. |
| `workspaces[].name` | `string` | The name of the folder. |
| `workspaces[].epics` | `integer` | How many epics ran there. |
| `workspaces[].chats` | `integer` | How many chats it has. |
| `workspaces[].last` | `string` | When its latest epic or chat began, ISO 8601, or empty. |
| `workspaces[].running` | `boolean` | Whether an epic or chat is running there. |
| `workspaces[].here` | `boolean` | Whether it is the directory the command was run in. |
| `workspaces[].there` | `boolean` | Whether the folder still exists. |

### hmz workspace add

Add a folder on the daemon's machine as a workspace.

```text
hmz workspace add PATH
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | The folder, which must exist on the daemon's machine; a relative path is taken from the current directory. |

| Example | What it does |
| --- | --- |
| `hmz workspace add .` | Add the current directory as a workspace. |
| `hmz workspace add ~/code/app --json \| jq -r .kept` | Add the folder ~/code/app as a workspace and print its absolute path as JSON. |

The absolute path of the workspace added.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `kept` | `string` | The absolute path of the workspace added. |
| `here` | `string` | The absolute path of the directory the command was run in. |
| `workspaces` | `list` | The workspaces. |
| `workspaces[].path` | `string` | The absolute path of the folder. |
| `workspaces[].name` | `string` | The name of the folder. |
| `workspaces[].epics` | `integer` | How many epics ran there. |
| `workspaces[].chats` | `integer` | How many chats it has. |
| `workspaces[].last` | `string` | When its latest epic or chat began, ISO 8601, or empty. |
| `workspaces[].running` | `boolean` | Whether an epic or chat is running there. |
| `workspaces[].here` | `boolean` | Whether it is the directory the command was run in. |
| `workspaces[].there` | `boolean` | Whether the folder still exists. |

### hmz workspace forget

Forgets the settings kept for a workspace, the set-up of each flow included. A workspace nothing ran in leaves the list; its folder, epics and chats are not touched.

```text
hmz workspace forget PATH
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | The workspace, as `hmz workspace list` prints it; the folder need not exist any more. |

| Example | What it does |
| --- | --- |
| `hmz workspace forget ~/code/old` | Forget the workspace ~/code/old. |
| `hmz workspace forget . --json` | Forget the current directory's set-up and print the workspaces left as JSON. |

One word saying it was forgotten.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `here` | `string` | The absolute path of the directory the command was run in. |
| `workspaces` | `list` | The workspaces. |
| `workspaces[].path` | `string` | The absolute path of the folder. |
| `workspaces[].name` | `string` | The name of the folder. |
| `workspaces[].epics` | `integer` | How many epics ran there. |
| `workspaces[].chats` | `integer` | How many chats it has. |
| `workspaces[].last` | `string` | When its latest epic or chat began, ISO 8601, or empty. |
| `workspaces[].running` | `boolean` | Whether an epic or chat is running there. |
| `workspaces[].here` | `boolean` | Whether it is the directory the command was run in. |
| `workspaces[].there` | `boolean` | Whether the folder still exists. |

### hmz workspace browse

Lists one directory of the machine the daemon runs on, to find the folder to give `hmz workspace add` or `-w`. With `--env`, lists a directory of the machine a runtime is on.

```text
hmz workspace browse [PATH] [options]
```

| Argument or option | What it is |
| --- | --- |
| `PATH` | The directory to list, `~` being the home directory there; the home directory when not given. Default `~`. |
| `--files` | List files as well as folders. |
| `--hidden` | List names that start with a dot as well. |
| `--env ENV` | List the directory on the machine of a runtime, written as `-e` writes one with no directory, for example `ssh@NAME`. |

| Example | What it does |
| --- | --- |
| `hmz workspace browse` | List the folders in the home directory of the daemon's machine. |
| `hmz workspace browse ~/code --files --hidden` | List the folders and files in ~/code, hidden ones included. |
| `hmz workspace browse /srv --env ssh@box` | List the folders in /srv on the machine of the ssh runtime `box`. |

One absolute path per line, folders first and ending in `/`; at most 500, and how many were left out on standard error.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `at` | `string` | The folder listed, written from `~` where it is under the home directory. |
| `whole` | `string` | Its absolute path. |
| `up` | `string` | Its parent folder, or empty at the root. |
| `entries` | `list` | What is in it, folders first, at most 500. |
| `entries[].name` | `string` | The name of the entry. |
| `entries[].dir` | `boolean` | Whether the entry is a folder. |
| `more` | `integer` | How many entries were left out. |

### hmz workspace complete

Complete a partly typed folder path on the daemon's machine.

```text
hmz workspace complete TYPED
```

| Argument or option | What it is |
| --- | --- |
| `TYPED` | The start of a path, as far as it has been typed, such as `~/co`. |

| Example | What it does |
| --- | --- |
| `hmz workspace complete '~/co'` | List the folders whose path starts with `~/co`. |
| `hmz workspace complete /srv/ --json` | Print the completions of `/srv/` as one JSON document. |

Prints one folder per line that the typed text could become, written as it was typed and ending in `/`, at most 50.

| `--json` field | Type | What it holds |
| --- | --- | --- |
| `paths` | `list` | The folders the typed text could become, sorted, at most 50. |

<!-- declared commands: end -->

## hmz-web

A program of its own, in the package `hmz-web`: see [Install the browser page](../user/install.md#install-the-browser-page). The first time, it fetches `hmz-daemon` as `hmz` does.

Serve the browser interface for all workspaces until stopped. By default listens on `127.0.0.1` and, where the machine has it, on `::1` at the same port, and admits loopback connections only. Prints `hmz-web: http://<host>:<port>/?key=<key>` on stdout. Whenever `--host` is non-loopback or `--allow-host` / `--origin` is passed, prints a security warning to stderr stating that securing access is the operator's responsibility.

```text
hmz-web [--host ADDR] [--port PORT] [--origin ORIGIN] [--allow-host HOST] [--no-open] [--attached] [-w DIR] [-t local]
```

| Option | Value | What it does |
| --- | --- | --- |
| `--host` | IP address or `localhost` | The address to listen on (for example `127.0.0.1`, `::1`, `0.0.0.0`, `::`, or a LAN/VPN IP). Defaults to dual-stack loopback (`127.0.0.1` and `::1`). A non-loopback address relaxes loopback-only client IP enforcement and prints a security warning to stderr. |
| `--port` | `0` to `65535` | The port to listen on. `0` picks any free port. Defaults to the last port `hmz-web` used, or any free port if there is none or it is taken. |
| `--origin` | `http://HOST[:PORT]` or `https://HOST[:PORT]` | The public origin of a reverse proxy that rewrites `Host`. The page's requests are accepted from it too. Prints a security warning to stderr. Any other value is a usage error. See [The browser page](../user/web.md#behind-a-reverse-proxy). |
| `--allow-host` | `HOST[:PORT]` or `[IPV6][:PORT]` | An allowed `Host` header value (repeatable). When set, requests with any other `Host` header are refused with 403, and allowed hosts are also admitted alongside `--origin` and `Sec-Fetch-Site`. Prints a security warning to stderr. Any other value is a usage error. |
| `--no-open` | | Prints the address without opening a browser. |
| `--attached` | | Stops when standard input closes. |
| `-w`, `--workspace` | A folder | The folder the page offers first for something new. Defaults to the current folder. |
| `-t`, `--target` | `local` | This machine's daemon, as without the option. Any other name is refused with exit 1. |

A browser opens automatically on macOS, or when `DISPLAY` or `WAYLAND_DISPLAY` is set. SIGINT, SIGTERM or SIGHUP stops the server with exit 0 without stopping any epics. Exits 1 if the page cannot be served, and 3 if this machine's daemon cannot be reached. It serves this machine's daemon only; the page itself [reaches other daemons](../user/daemons.md). See [The browser page](../user/web.md).

## hmz-daemon

Run or inspect this machine's daemon, a program that comes with [the daemon's programs](../user/install.md#programs). It listens on Unix sockets of this machine alone, and opens no network port. See [The daemon](../user/daemon.md).

```text
hmz-daemon run
hmz-daemon status [--json]
hmz-daemon stop [--json]
hmz-daemon serve [--listen SPEC]...
hmz-daemon service install | uninstall | status [--json]
```

| Command | What it does |
| --- | --- |
| `run` | Runs the daemon in the foreground until SIGINT or SIGTERM. SIGHUP is ignored, so closing the terminal does not stop it. Exits 1 if a daemon already runs. |
| `status` | Prints `running (pid <pid>) at <socket>`, then the daemon's version, its other socket and how many hosts it has, and exits 0. Prints `not running (<socket>)` and exits 3 where none runs, and exits 3 with a line on stderr where one is there and does not answer. |
| `stop` | Asks the daemon to stop. The hosts it started go on, and the next daemon takes them over. Exits 1 where none runs, and 3 where it still runs after 5 seconds. |
| `serve` | Runs the daemon and the network connectors in the foreground, until SIGINT or SIGTERM. |
| `service` | Installs, uninstalls or inspects the login service that runs `hmz-daemon serve`: launchd on macOS, systemd on Linux. |

### hmz-daemon serve

Starts the daemon where none runs, or once the one that does ends, and one connector for each listener of the setting [`listen`](settings.md) and each `--listen`. As a listener opens, prints `hmz-daemon serve: listening on <route>`. SIGHUP is ignored. A connector that ends by itself is started again after 1 second, and after twice as long each time it does so again, up to 60 seconds. If the daemon it started ends, or a connector cannot be run, such as one downloaded for another platform, `hmz-daemon serve` stops the rest and exits 1.

| Listener spec | Meaning |
| --- | --- |
| `tcp://ADDRESS:PORT` | A TCP listener, under TLS 1.3 with a key from one of the daemon's secrets. |
| `p2p` | Answers p2p connections in the rooms of every secret of the daemon. |

Either listener opens only while the daemon has at least one secret, and needs the `hmz-connector` program. Without it, a `--listen` exits 4, and a listener of the settings is skipped with a line on stderr. See [Connect to other machines](../user/daemons.md) and [Daemon and wire](daemon.md).

### hmz-daemon service

| Command | What it does |
| --- | --- |
| `install` | Installs and starts the service, or on Linux restarts one that runs as an earlier unit had it. Prints `hmz-daemon service: installed <path>`. Exits 1 on any other system. |
| `uninstall` | Stops and removes the service at the manager's current path. Prints `hmz-daemon service: uninstalled <path>`. Exits 1 if none is installed there. An earlier systemd unit at a different path stays available for cleanup through `hmz migrate`. |
| `status` | Prints whether the service is installed, active and enabled, its process ID where it runs, and its file. Exits 1 where the service manager does not say. |

The service runs without `--listen`, using only the listeners of the settings. See [Run it at login](../user/daemon.md#run-it-at-login).

## hmz-connector

Run one transport connector, a process that carries clients to this machine's daemon. The program comes with [the daemon's programs](../user/install.md#programs). See [Install the connector](../user/install.md#install-the-connector).

```text
hmz-connector stdio [--route ROUTE]
hmz-connector tcp ADDR:PORT
hmz-connector p2p
```

| Command | What it does |
| --- | --- |
| `stdio` | Bridges standard input and output to this machine's daemon, or to the daemon at `--route`, writing the line `{"hmz":"stdio/1"}` first and then passing NDJSON lines through. For a `tcp` or `p2p` route, the first line of standard input is `{"secret": "…"}`, and the TLS 1.3 connection is made here. |
| `tcp` | Listens on `ADDR:PORT` under TLS 1.3 with a key from one of the daemon's secrets. |
| `p2p` | Answers p2p connections in the rooms of every secret of the daemon. |

`ROUTE` is one of `unix:[PATH]`, `tcp://HOST:PORT`, `ssh://…`, `wsl[:DISTRO]` or `p2p`. Humanize Desktop and `ssh` and `wsl` routes run this on [the machine they reach](daemon.md#over-ssh-and-wsl).

## coganchor


An agent turn, a fence and a turn run as an account are the bundled `coganchor` binary's, never a line of `hmz`. The daemon side reaches `coganchor controller` over a Unix socket, and the controller starts everything else: `coganchor cog` on the machine the agent runs on, `coganchor anchor` on the machine its work lands on. Every turn is a turn of its machine's shared cog, which runs every turn of every session at once: a turn with no target runs its program on this machine, held inside its own fence and answered its own credentials by the cog. A program `procs.run` runs inside a fence runs under `coganchor cog --plain`, a plain cog of its own. `coganchor internal fence` stays for the anchor, which fences each command a fenced agent runs on its machine. No option takes its default from an environment variable. Every mode also takes `--no-ssh-reuse`, before or after the mode, which runs every `ssh` on a connection of its own; Humanize passes it when the setting `ssh_reuse` is `false`.

| `coganchor ...` | What it does | Exit |
| --- | --- | --- |
| `cog --listen unix:PATH --record PATH` | This user's shared cog of the machine: runs the agent turns the controller gives it, each inside its own fence and with its own credentials. | `0` once listening apart from its starter. `1` if another cog holds the record. |
| `cog --plain` | Runs a program on this machine inside its fence, with credentials from an account. | The program's own. `1` where credentials are asked for off Linux, where nothing can supervise it. `126` if the fence fails. `127` if the program cannot be started. |
| `internal fence` | Runs a program restricted by its flow's policy. | The program's own. `126` if the fence fails. `127` if the program cannot be started. |

Beside these, the daemon, its hosts and a flow's runtime start `coganchor controller --socket PATH --record PATH` on this machine, the first of them to need it: one per user, held apart from whatever started it, ending once nothing has used it for ten minutes. It listens on that Unix-domain socket only, and is never reached from another machine; it starts every cog and anchor, on this machine or another, and carries what they do between them. It reaches an anchor by running `coganchor attach anchor` on the anchor's machine, which starts `coganchor anchor --listen unix:PATH --record PATH` there where none of the same build runs: one per user and machine, shared by every session and controller, held apart from whatever started it and ending once no session has used it for ten minutes. It reaches a cog the same way, by running `coganchor attach cog` on the machine the agent runs on, which starts `coganchor cog --listen unix:PATH --record PATH` there.

`coganchor --version` prints `coganchor <version>`. `coganchor internal able [--policy JSON|@PATH] [--sandbox BACKEND]` prints what this machine can fence, as `{"fs": bool, "net": bool}`; on Linux it also prints the probes behind them, each where `--sandbox` tries its backend (for Landlock, `landlock`: ABI, `network`, `scope`; `seccomp`: `filter`, `notify`; `loopback`: `pidfd_getfd`, `ptrace_scope`; for bubblewrap, `bubblewrap`: `fs` and `net`, each where it was tried) and `missing`, what each backend `--sandbox` tries lacks where the fence cannot be put up; with `--policy`, an `"unheld"` key says why it cannot hold what that policy carves out. A turn that makes callbacks -- the flow's own tools, command lines and hook table, and the preload of a Node CLI -- is started with `--callbacks`: its cog gives it a token of its own, puts a directory of the turn's own, in `tmp/` of the machine directory, first on its `PATH`, holding `coganchor`, a program per `--cli` and the socket `s` the cog serves that turn's callbacks on, and sets `HMZ_CALLBACK` to `<token>:<that socket>` on its program. `coganchor internal tools`, `coganchor internal hook` and `coganchor internal cli --name NAME -- WORDS...` run from there make a connection back to the cog with that token, and the cog hands each line to the flow through the controller. The cog's own socket takes no callbacks. They work the same wherever the cog runs the turn, on this machine or under a harness on another; for a turn of the target's own CLI (`--native`) the directory is made on the target by `coganchor internal relay`, which carries each connection there back to the cog.

### cog options

`coganchor cog` itself takes `--listen unix:PATH`, `--record PATH` and `--idle SECONDS` (default 600) as the shared cog, or `--plain` with `--fence`, `--sandbox`, `--map`, `--redirect` and `--seat FD` and a program, and `--log-level`. `--seat FD` hands the program's environment and working directory over on a pipe, in place of the cog's own, the cog taking what it reads of its own environment (`PATH`, `HOME`, `TMPDIR`, `TEMP`, `TMP` and `XDG_RUNTIME_DIR`) from it; `procs.run` starts its cog that way, from `/` and with no environment. The options below are those of each turn the shared cog runs, which the controller's `turns.start` takes as its `cog` object, each keyed by its name without the leading `--`, and hands the cog for the turn. The `cog` object also takes `token`, the secret of a `tcp://` target, which the controller reaches it with.

| Option | Value | What it does |
| --- | --- | --- |
| `--plain` | | Runs the program on this machine as it is, with no target or mirror. Takes only `--fence`, `--sandbox`, `--map`, `--redirect` and `--home`. The controller gives it, never the `cog` object. |
| `--target` | `URL` | Where the work lands. Default `local`. |
| `--harness` | `WHERE` | Where the harness runs: `local`, `same` (the target), or a target URL. The controller runs the turn on that machine's cog. |
| `--workspace` | `PATH` | The project directory on the target. Default: the turn's directory. |
| `--remote-path` | `PATH` | The directory standing in for the target's copy of the workspace. |
| `--shadow` | `PATH` | The mirror directory on the harness's machine. |
| `--local-path` | `PATH` | A path that stays on this machine. Repeatable. |
| `--local-exec` | `PATH` | A program that runs on this machine. Repeatable. |
| `--redirect` | `FROM=TO` | Redirects an absolute path to another, never through a copy. `FROM` accepts `*` within a name. Repeatable. |
| `--map` | `FROM=TO` | Like `--redirect`, but a read is answered from a private copy refreshed every second: a credential. Repeatable. |
| `--chdir` | `PATH` | Where the agent starts. |
| `--private` | `NAME` | An environment variable withheld from commands on the target. Repeatable. |
| `--net` | `local` or `remote` | Where the agent's own TCP connections go. Default `local`. |
| `--net-allow` | `HOST[:PORT]` | A host that stays local under `--net remote`. Repeatable. |
| `--force` | | Uses the mirror directory even if it holds something else. |
| `--native` | | Runs the CLI installed on the target. |
| `--hush` | `NAME` | A file in the CLI's home excluded from the target. Repeatable. |
| `--project` | `NAME=DIR` | A project directory to keep for the CLI. Each regular file in it is carried to the target through no link; a link in it is not carried, and a file over 1 MiB fails the turn. A refreshed sign-in is written back only where it is no larger than 1 MiB. Repeatable. |
| `--bring` | `NAME/PATH=DIR` | A file to retrieve from the target, unpacked beneath `DIR` (made where missing), each member reached from `DIR` through no link: a member whose way passes through a link is refused, and what was at a member's name stays as it was where the member cannot be made. Repeatable. |
| `--tell` | `DIR` | Where to tell the target's CLI its state is kept. |
| `--home` | `JSON` | The CLI's virtual home, as `coganchor(1)` says its keys. It is built and written back by what the turn's `--fence` lets the program reach, and that fence lets the program read and write it. Its `at` names a directory the controller's `homes.open` answered, whose home several turns have one after another. Under `--native`, it takes no `at`, `own`, `copies`, `scoped` or `files`, and the files of its skills are carried as those of `--project` are, whatever their size; a relative skill path is taken from the turn's directory. |
| `--installs` | `LINE` | The shell command to install CLI dependencies on the target. |
| `--fence` | `JSON` | The fence policy applied to the agent. |
| `--sandbox` | `auto`, `landlock` or `bwrap` | Under `--plain`, the Linux sandbox backend. The controller gives it, never the `cog` object. |
| `--path` | `DIR` | A directory put first on the agent's `PATH`, on the machine the agent runs on, behind only the turn's own directory under `--callbacks`. Repeatable, in the order given. |
| `--target-path` | `DIR` | Under `--native`, a directory put ahead of the target's resolved `PATH` (read-only under a fence). Accepts absolute or `~`/`~/...` paths. Repeatable. |
| `--callbacks` | | Gives the turn a callback token, `HMZ_CALLBACK` and a directory of its own first on its `PATH`, holding the socket its callbacks are served on; under `--native`, on the target, through a relay there. The controller gives it, never the `cog` object. |
| `--cli` | `NAME` | With `--callbacks`, a program of the turn's directory running one of the flow's command lines. Repeatable. The controller gives it. |
| `--preload` | `VARIABLE` | With `--callbacks`, the variable a Node.js CLI loads the turn's preload through. The controller gives it. |

`--target` accepts `ssh://[USER@]HOST[:PORT]`, `docker://CONTAINER[@ENDPOINT]`, `apple-container://NAME`, `slurm://JOBID`, `exec://NAME?argv=WORD&...`, `tcp://HOST:PORT` or `local[:DIR]`. See [Target spellings](environments.md#target-spellings).

### internal fence and cli options

| Option | Of | Value | What it does |
| --- | --- | --- | --- |
| `--policy` | `fence` | `JSON` or `@PATH` | The fence policy, or a file holding it. |
| `--relay` | `fence` | optional `DIR` | Runs as PID 1 in a bubblewrap fence, forwarding signals and reaping children, and does not start the program while it holds any capability. With `DIR`, also carries the fence's proxy out across the network namespace, through the socket in `DIR`. Requires `--report`. |
| `--report` | `fence` | `FD` | With `--relay`, a pipe the relay writes why it starts nothing to, for the wrapper outside to say, closed before the program starts. Not with `--policy`. |
| `--inward` | `fence` | `FD` | With `--relay`, a socket the wrapper outside hands the relay each connection to a port the program listens on over, naming the port; the relay passes it on to that port inside the network namespace. Kept from the program. Not with `--policy`. |
| `--ready` | `fence` | `FD` | With `--relay`, a pipe the relay writes one byte to once it is set up inside the fence, just before it starts the program: for the wrapper outside, the fence is up. Closed before the program starts. Not with `--policy`. |
| `--input` | `fence` | `FD` | With `--relay`, the program's standard input, handed by the wrapper outside where it is no terminal: no process of the fence but the program holds it, so that whoever writes to it hears once the program closed it. Not with `--policy`. |
| `--seat` | `fence` | `FD` | A pipe the program's environment and working directory are handed over on. With `--relay`, by the wrapper outside, `bwrap` itself starting from `/` with no environment; the relay starts the program with them, in that directory as bubblewrap would have gone to it. With `--policy`, by the node that starts a flow's worker: what puts the fence up takes only the `PATH` for itself, and finds what the fence keeps out by its own environment and the worker's. Kept from the program. |
| `--fenced-fd` | `fence` | `FD` | With `--policy`, a descriptor to say what put the fence up on, as one line, once the fence is up: `landlock`, `bwrap` or `seatbelt` (on a Mac, once `sandbox-exec` has started), or `open` where the fence holds nothing; nothing where no fence could be put up. A second line, `unhidden`, follows where Landlock holds a flow's worker and no mount hides the machine directory from it, so that it can connect to a socket there whose path it knows. Closed then, and never the program's. Not with `--relay`. |
| `--sandbox` | `fence` | `auto`, `landlock` or `bwrap` | The Linux sandbox backend. |
| `--name` | `cli` | `NAME` | The invoked command name. Required. |

### The fence of a flow's worker {#the-fence-of-a-flow-s-worker}

`coganchor node --cap flow` starts the worker of a flow in the fence its `flow.start` asks for, and as it is where that fence asks for nothing to be held. Humanize asks for none: see [The sandbox](../user/sandbox.md#good-to-know).

Where one is asked for, the worker connects to no socket of the node's machine directory but its own callback socket, and to none of Humanize's own [shared ssh connections](files.md), those in the user account's `hmz-ssh-<uid>` directories. No backend looks for one that `ssh` shares through a `ControlPath` of your ssh configuration or of a target's options: the worker may connect to that. Bubblewrap hides those directories and Seatbelt denies them. Landlock does not govern such connections, so there the fence hides the directories with mounts in a user namespace, which has these limits:

- Many containers, and Linux distributions that restrict user namespaces, let no such mount be made. There the worker runs nonetheless: it can neither list the machine directory nor read what is in it, but it can connect to a socket in any of these directories whose path it knows, the node's own included. The node says so once in its `node.log`, beside its socket. To close this, let the user account create user namespaces and mount in them.
- The worker holds no capability, not even as root, and files of other users show `nobody` as their owner, so `ssh` may refuse its system configuration.
- The worker of root is refused where the machine directory lies beneath a directory that only another user may enter. Set `XDG_RUNTIME_DIR` to one of root's own.
- A mount hides the directory that was there as the worker started. If that is removed or renamed and made again, the worker can connect to the sockets in the new one, so stop its flow first.

The machine directory is protected as every other store of Humanize's is, so a fence that writes the directory around it is held by bubblewrap, or loses that write or is refused where there is none.
