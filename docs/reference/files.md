---
title: Files on disk
description: Find every file and directory Humanize keeps, what each one holds, and which ones you can delete.
---

# Files on disk

Every file and directory Humanize writes: the home, the machine directory, a workspace, an epic's directory, a chat's directory, and a backup target.

![The four places Humanize keeps files: the home, the machine directory, a workspace, and a backup target](/diagrams/reference-files-1.svg)

## Roots

| Root | Path | Holds |
| --- | --- | --- |
| Config directory | `${XDG_CONFIG_HOME:-~/.config}/hmz/` | Settings. |
| Data directory | `${XDG_DATA_HOME:-~/.local/share}/hmz/` | Accounts, flowverses and installed flows and env drivers, your own flows, env drivers and harness drivers, epics, chats, the secrets this machine's daemon accepts, Ai-chan, the daemon's programs. |
| State directory | `${XDG_STATE_HOME:-~/.local/state}/hmz/` | Prompt history, the last web port, directories derived from a working directory, folderless workspaces, mirror records, LiteLLM sessions, sessions a flow stored for an epic with no resume journal, and the sessions of side questions. |
| Cache directory | `${XDG_CACHE_HOME:-~/.cache}/hmz/` | What can be made again: flows and env drivers that came as archives, unpacked, what env drivers and harness drivers depend on, archives and traces on their way to or from a client, copies of files open in your editor, and the faces the terminal interface opened in your browser. See [The cache directory](#the-cache-directory). |
| Workspace directory | `<workspace>/.hmz/` | Flows of the flowverse `local`. |
| Machine directory | `$XDG_RUNTIME_DIR/hmz/`, else `<tmp>/hmz-<uid>/` | The daemon's socket and log, caches, locks. `$XDG_RUNTIME_DIR` counts only when it names an absolute path to a directory you own. `<tmp>` is the temporary directory: the first of `$TMPDIR`, `$TEMP`, `$TMP` that exists and is writable, else the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is. `<uid>` is your numeric user id. |

The config, data, state and cache directories are the home. A variable that is empty or not an absolute path counts as unset. Humanize normally creates each directory when it first writes a file there; the daemon as it starts, and `hmz` as it fetches [the daemon's programs](../user/install.md#programs), create a missing data directory with mode `0700`. It never removes these directories.

To set up a [bubblewrap fence](../user/sandbox.md#how-exclusions-affect-directories), Humanize creates any missing config, data, state and cache directories that a broader grant would expose, unless neither Humanize nor the fenced program could create one, which it then skips. To set up a Seatbelt fence, it creates each of these directories, the earlier homes, the old caches and the desktop app's directories that is missing where the fenced program could create it. It creates them empty, with mode `0700`, and gives any missing parents it creates the same mode.

Placeholders on this page:

| Name | Meaning |
| --- | --- |
| `<config>`, `<data>`, `<state>`, `<cache>` | The config, data, state and cache directories. |
| `<mdir>` | The machine directory. |
| `<tmp>` | The temporary directory. |
| `<ws>` | The workspace key: the workspace's absolute path, symbolic links resolved, with every character outside `[A-Za-z0-9]` replaced by `-`. `/home/alex/shop` becomes `-home-alex-shop`. |
| `<stamp>-<hex6>` | The name of an epic or a chat: its start in UTC as `YYYYMMDDTHHMMSS.mmmZ`, then six random hexadecimal digits. |
| `<machine>` | In the home: `/etc/machine-id` on Linux, the `IOPlatformUUID` on macOS, else the host name up to its first `.`. |

Timestamps inside files are UTC (`YYYY-MM-DDTHH:MM:SS.mmmZ`) unless a row says otherwise. A killed writer leaves a file named `.<name>.<16 hex digits>.new` beside its target. You can delete it.

### Migrating from an earlier release {#moving-from-hmz}

Run `hmz migrate` in a terminal to review earlier files, start or resume copying, or clean up after a completed copy. Automatic checks offer migration before opening the terminal interface or a browser, or leave a notice on standard error or in the daemon log, when the plan includes a copy, conversion or cleanup. If you decline, Humanize tells you how to start later and stops offering automatically. Daemons, flows and other non-interactive invocations use current locations. A negative automatic check remembers which earlier homes it checked and checks again when a newly named home exists. Run `hmz migrate` explicitly to recheck the same home.

The plan lists earlier paths and destinations, with bytes and file counts for eligible copies and cleanup. Runs are listed together by their source and destination. Answer yes to stage, verify, and publish the copies. If interrupted, run `hmz migrate` again. The same goes for when another program holds `settings.toml` for more than 30 seconds, which stops the migration before the converted settings are put in place. The terminal interface, which would write settings of its own there, does not open until `hmz migrate` has gone on, nor while another migration of earlier settings is running. With `CI` set it does not either; run `hmz migrate` in a terminal with `CI` unset. Humanize preserves file modes and leaves existing destinations in place. Sources that cannot be copied are set aside. A source with skipped links or special files stays in place. So does one that cannot be deleted, as it holds or is in a directory you may not write in: cleanup leaves it whole and names that directory. Delete it by hand; or, where it is only in such a directory, make that one writable and run `hmz migrate` again. An earlier daemon service that cannot be removed is left for good: delete it by hand.

| Earlier path | Action |
| --- | --- |
| `$HUMANIZE_HOME` and `~/.hmz` | Copies accounts, flows, flowverses, identity and Ai-chan data to `<data>`, and prompt history and web port to `<state>`. A relative `HUMANIZE_HOME` is read from the working directory. Unknown files and project-only flows stay. Linked earlier homes and homes that overlap the current roots stay in place. |
| `settings.yaml` in the earlier home or `<config>` | Converts it to `<config>/settings.toml` if the destination is free. |
| Epics and chats in the earlier home, and chats previously stored as epics in `<data>` | Copies them into the current histories. Copied flow runs are available as history because their earlier environments stay in place. Copied chats can be continued when their working directories are outside retained earlier storage. |
| `envs/` in an earlier home, locally or on another host | Leaves it where it is. It may contain working files and Git worktrees that the earlier release still uses. Hosts use their current state directory. |
| `~/.cache/humanize/litellm/` | Copies its sessions to `<state>/litellm` when the destination is free. |
| `~/.cache/humanize/shadows/` | Eligible for cleanup. New turns build their own mirror records. |
| Earlier desktop folders | On macOS, copies Application Support data to the current app directory when free. Web-view storage, logs and caches stay. Windows desktop folders stay in place. |
| Earlier systemd user unit | The default-path unit is eligible for cleanup with its activation link when the systemd user manager looks elsewhere. Stop the earlier service before cleanup. Service commands still use the manager's current path. |
| Earlier folderless workspaces under the temporary directory | Leaves them where they are. One-directory temporary workspaces are identified from run records. |

A second prompt lists the eligible originals and asks whether to remove them. Earlier directories emptied by cleanup are removed too. Stop the earlier release on every machine sharing those paths before agreeing. Cleanup removes its data from those machines and prevents rolling back. If you decline cleanup, run `hmz migrate` later to review it again. A changed original or a missing destination is left in place. The current release can update a copy without preventing cleanup of its unchanged original. If `settings.toml` no longer has some of the settings converted into it, the prompt names them, and if it has none of them, cannot be read, or loses more of them before you answer, the original stays in place. The status identifies removed originals. If removal stopped partway through an original directory, the remaining files stay in place and the status directs you to remove them by hand.

`<state>/migration.json` records the initial check, decision, copy progress, and cleanup status. The record is shared by the machines using that state directory. See [Desktop app](desktop.md) for desktop-specific paths.

## The home

```text
<config>/
├── settings.toml
└── .settings.toml.lock
<data>/
├── providers/<cli>/<name>/
├── flowverses/<verse>/
│   ├── clones/<digest>/
│   ├── tags.json
│   ├── downloads/
│   ├── installed/<id>/
│   └── envdrivers/<id>/
├── envdrivers/<id>/
├── harnessdrivers/<id>/
├── flows/
│   └── <verse>/hmz.toml
├── secrets.json
├── drivers/<version>/
├── python/<digest>/
├── programs/<version>/
│   ├── hmz-daemon
│   ├── hmz-connector
│   └── bin/<platform>/coganchor
├── ai/<machine>/
├── chats/<ws>/<stamp>-<hex6>/
└── epics/<ws>/<stamp>-<hex6>/
<state>/
├── history.jsonl
├── navigator.json
├── web-port
├── notices.last
├── machine-id
├── envs/
├── nofolder/<random>/
├── sessions/hmz.<random>/
├── asides/hmz.<random>/
└── migration.json
```

| Path | Holds | Mode | If you delete it |
| --- | --- | --- | --- |
| `<config>/settings.toml` | Every setting. See [settings.toml](settings.md). | `0600` | Every setting takes its default. |
| `<config>/.settings.toml.lock` | An empty file each writer of `settings.toml` locks. | `0600` | Made again. |
| `<state>/migration.json` | Migration decisions, progress and cleanup status for earlier storage. | `0600` | Humanize loses the record of which copies it can resume or clean up. |
| `<state>/history.jsonl` | Lines you submitted at the prompt of `hmz`. One JSON object a line: `at` (`YYYY-MM-DDTHH:MM:SS.ffffffZ`), `workdir`, `text`. Appended, never trimmed. | umask | Prompt history is empty. |
| `<state>/navigator.json` | How the terminal interface lists epics and chats, and Ai-chan's conversations: the grouping, and the rows pinned, unread and folded. | umask | The lists are grouped as at first, with nothing pinned. |
| `<state>/web-port` | The port the last `hmz-web` listened on, as digits. | umask | `hmz-web` has no remembered port. |
| `<state>/notices.last` | The number of the last [notification](../user/notifications.md) the daemon made, as 20 digits. Made with the first. | `0600` | Made again with the next notification. |
| `<state>/machine-id` | A UUID made at random, by which two nodes of `coganchor` tell whether they are on one machine. | `0600` | Made again. |
| `<data>/providers/<cli>/<name>/` | One account. See [The account directory](#account-directory). | `0700` | The account no longer exists. |
| `<data>/flowverses/<verse>/clones/<digest>/` | A shallow Git clone keyed by the complete source, including any ref and subdirectory, excluding login details. Local flowverses are read in place. | `0700` | The flowverse is fetched again on its next fetch; until then it lists nothing. |
| `<data>/flowverses/<verse>/tags.json` | What the repositories its refs to flows name were tagged when it was last listed after a fetch, and the commits found to hold no flow. A fetch deletes it. | `0600` | The tags are asked again. |
| `<data>/flowverses/<verse>/downloads/` | Flowverse and flow archives from HTTPS, grouped by a hash of the URL without login details. | umask | Downloaded again on the next fetch or install. |
| `<data>/flowverses/<verse>/installed/<id>/` | One installed flow: the version's files, the skills it names by URL under `skills/<skill>/`, and `.installed.json`. | `0700` | The flow is no longer installed. |
| `<data>/flowverses/<verse>/envdrivers/<id>/` | One env driver installed out of the flowverse with `hmz driver env install @<verse>/<id>`: its files and `.installed.json`. | `0700` | The driver is no longer installed. |
| `<data>/envdrivers/` | Your own env drivers, found in any folder under it. `hmz driver env install` puts one given by a path or a URL in `<id>/`, with `.installed.json`. See [env-driver](hmz-toml.md#env-driver). | umask; `0700` for each `<id>/` installed | Your env drivers are gone. |
| `<data>/harnessdrivers/` | Your own harness drivers, found in any folder under it. `hmz driver harness install` puts one given by a path or a URL in `<id>/`, with `.installed.json`. See [harness-driver](hmz-toml.md#harness-driver). | umask; `0700` for each `<id>/` installed | Your harness drivers are gone; a harness one of them answered is driven by Humanize's own driver again, if Humanize has one. |
| `<data>/flows/` | Your own flows, of the flowverse `user`, found in any folder under it. Humanize writes here when you copy a flow in by name, and when you add a flowverse. | umask | Your flows and the flowverses you added are gone. |
| `<data>/flows/<verse>/hmz.toml` | A ref to a flowverse: `format = "0"`, `type = "ref"` and a `[ref]` of `of = "flowverse"` and the flowverse's `url`. `hmz flow source add` writes it and `hmz flow source rm` deletes it. A ref to a flowverse anywhere under `<data>/flows/` or `<workspace>/.hmz/flows/` adds the flowverse under its folder's name, unless the name is taken. | umask, in a directory of mode `0700` | The flowverse is no longer listed. |
| `<state>/envs/` | Directories derived from a working directory. See [Environment state](#environment-state). | umask | Copies, scratch and worktrees are gone. |
| `<state>/nofolder/<random>/` | The working directory of an epic or a chat started in no folder. See [Folderless workspaces](#folderless-workspaces). | `0700` | The epic or chat has no files left in its folder. |
| `<state>/sessions/hmz.<random>/` | Sessions a flow stored in its state, for an epic with no resume journal, laid out as an epic's `sessions/`. Removed when the epic ends. | `0700` | The epic cannot carry those sessions on. |
| `<state>/asides/hmz.<random>/` | The sessions of one side question, except a fork of a session still held by its host, which is kept with that session. Removed when the side question closes. | `0700` | The side question cannot go on. |
| `<data>/secrets.json` | The named secrets this machine's daemon accepts. See [Secrets](#secrets). | `0600` | Every secret is revoked: no client reaches the daemon over `tcp` or `p2p` until you make new ones. |
| `<data>/drivers/<version>/` | [The drivers Humanize ships](daemon.md#flows-and-drivers), as its repository has them at the tag of one release. The daemon keeps its own release's, those fetched before them, and those a running daemon or host uses. | `0700` | Fetched again when the daemon starts, or a call needs a driver. |
| `<data>/python/<digest>/` | The Python environment that Python drivers run in, one for each lock file of a release and Python it is made on. The daemon removes it with the last release that uses it. | umask | Made again when a driver next runs, which takes a network. |
| `<data>/programs/<version>/` | [The daemon's programs](../user/install.md#programs) of one release: `hmz-daemon` and `hmz-connector` for this machine, and `coganchor` for each platform (`linux-x86_64`, `linux-aarch64`, `darwin-x86_64`, `darwin-aarch64`). `hmz` fetches them from that release on GitHub, or uses an archive of the release you unpacked here. Fetching those of a release keeps those of the release fetched before it and any still in use, and removes older ones. | `0755`; for the directories, less the umask | Fetched again when `hmz` next starts the daemon. |
| `<data>/ai/<machine>/` | Ai-chan conversations. See [Ai-chan](#ai-chan). | `0700` | Every conversation is forgotten. Each one's chat stays, as an ordinary chat. |
| `<data>/chats/<ws>/<stamp>-<hex6>/` | One chat. See [A chat's directory](#chat-directory). | umask | The chat no longer exists. |
| `<data>/epics/<ws>/<stamp>-<hex6>/` | One epic. See [An epic's directory](#epic-directory). | umask | The epic no longer exists. |
| `<data>/epics/<ws>/.picking` | An empty file locked while an epic of `<ws>` is resumed, from the checks to the new epic in place and its `.taken` made, and while an imported epic that goes on from one there is put in place. | `0600` | Made again. |

Stop every `hmz` process and the daemon before deleting entries in the home. You can delete `history.jsonl` and `web-port` at any time.

`.installed.json` is a JSON object with keys `verse`, `id`, `version` (a tag, the ref a ref to a flow names, or `current`), `commit` (empty for what is no repository), `url` (the ref's, or the flowverse's), `path` (the folder it was copied out of) and `skills`. A directory is not an installed flow if `.installed.json` is missing or its `verse` or `id` does not match the path.

You can delete `~/.hmz/local/` and `~/.hmz/server.json` if present; Humanize ignores them.

### The account directory {#account-directory}

`<data>/providers/<cli>/<name>/` holds one [account](../user/accounts.md). `<name>` matches `[A-Za-z0-9][A-Za-z0-9._-]*`.

| Entry | Holds |
| --- | --- |
| `provider.json` | Mode `0600`. Keys: `cli`, `name`, `way` (the sign-in way, default `env`), `env` (variables every turn runs with), `args` (extra arguments), `made` (`YYYY-MM-DDTHH:MM:SSZ`). The directory names win over `cli` and `name`. |
| `home/<path>` | A credential file the CLI writes at `<path>` under its own home. |
| `user/<path>` | One it writes at `<path>` under `~`. |
| `config/<path>` | One it writes at `<path>` under `${XDG_CONFIG_HOME:-~/.config}`. |

Each CLI writes its own credential files when running under the account:

| CLI | Credential files |
| --- | --- |
| `claude` | `home/.credentials.json`, `home/.claude.json`, `user/.claude.json`, `config/anthropic` |
| `codex` | `home/auth.json` |
| `agy` | `home/antigravity-oauth-token` |
| `grok` | `home/auth.json`, `home/mcp_credentials.json` |
| `kimi` | `home/credentials`, `home/oauth` |
| `pi` | `home/auth.json`, `home/auth.json.lock` |
| `opencode`, `mimo` | `home/auth.json`, `home/mcp-auth.json` |
| `cursor-agent` | `home/cli-config.json`, `config/cursor/auth.json`, `user/.cursor/auth.json`, `user/.grok/auth.json`, `user/.grok/mcp_credentials.json` |
| `mcode` | `home/config.yaml`, `home/auth` |
| `devin` | `home/credentials.toml` |
| `dsh`, `omp`, `qwen`, `litellm` | None |

Removing the account deletes its directory.

### Secrets {#secrets}

`<data>/secrets.json` has mode `0600`. Only the daemon writes to it: through `hmz secret`, and `used` as it admits a session under a secret, at most once a minute and where it can. It is one JSON object, keyed by each secret's name:

| Key | Holds |
| --- | --- |
| `secret` | The secret: 8 groups of 4 lowercase base32 characters joined by `-`. |
| `created` | When it was made or last rotated, in UTC to the second: `YYYY-MM-DDTHH:MM:SSZ`. |
| `used` | When a session last opened with it, written as `created` is, or null if never. |

An entry not in this form, an entry named `local`, and a secret two entries hold admit no session. The schema is [`protocol/daemon/schemas/secrets.schema.json`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/schemas/secrets.schema.json).

An `identity/` directory, a `devices.yaml` or an `easytier/` directory an earlier release wrote is left where it is and never read.

### Ai-chan {#ai-chan}

`<data>/ai/<machine>/` has mode `0700`. Only the daemon writes to it.

| Entry | Holds |
| --- | --- |
| `conversations.yaml` | A YAML list, one entry per conversation: `id`, `title`, `scope`, `workspace`, `epic`, `nous`, `preset`, `slot`, `record` (the name of the conversation's chat), `created`, `latest`, `updated`. Mode `0600`. |
| `forgotten.yaml` | A YAML list of the `record` of each forgotten conversation. Mode `0600`. |
| `<id>/` | The scratch directory of conversation `<id>`. Mode `0700`. Removed when the conversation is forgotten. |

The first `began` event of an Ai-chan's run says `"ai": true`, and the daemon leaves such a run out of the lists of runs and of workspaces from that event, even before `conversations.yaml` names it. A conversation's `record`, and the epic a live Ai-chan host holds, name the same runs for records written without the marker.

### Folderless workspaces {#folderless-workspaces}

An epic or a chat started without a folder works in `<state>/nofolder/<random>/`, a directory of its own, which is removed once no chat or epic that used it remains. A workspace that 0.3 made at `<tmp>/humanize-<uid>/nofolder/<random>/`, or 0.2 at `<tmp>/hmz-<random>`, still counts as folderless in history. Only workspaces under the current state directory are eligible for automatic removal or recreation.

### Environment state {#environment-state}

`<state>/envs/` holds data derived from an environment's working directory on this machine. `<name>` is the last component of the working directory, truncated to 32 characters.

| Path | Holds | Removed |
| --- | --- | --- |
| `envs/<name>-<digest>/` | Everything derived from one working directory. | Never |
| `…/clones/<id>-<epic>-<digest>/` | A temporary copy a flow asked for. | When the flow destroys it or the call that made it ends. That of a resumable flow is kept past the end of its epic, for the one that resumes it, until a flow destroys it. |
| `…/clones/<id>-<epic>-<digest>.lock` | A lock the process holding the copy keeps. | With the copy |
| `…/scratch/<id>-<epic>-<digest>/` | A scratch directory a flow asked for. | As a temporary copy |
| `…/worktrees/<ref>-<hex8>/` | A `git` worktree a flow added without naming a directory. `<ref>` is the reference checked out, or `head`. | Never |
| `envs/mirrors/<unit>/<digest>/` | The local mirror of the working directory of an environment in a container, a swarm service or a Slurm job, or on a machine whose working directory may be this machine's own at the same path. `<unit>` is its name. | With the container, service or job, or when its environment is closed |

A directory ending in `….part.<pid>` is a copy in progress; `….part.gone.<random>.<pid>` is a removal in progress. You can delete `envs/` when no epic is using it.

## An epic's directory {#epic-directory}

`<data>/epics/<ws>/<stamp>-<hex6>/` holds one epic. The directory name is the epic's name. A directory is an epic only if it contains `epic.jsonl`.

```text
<data>/epics/<ws>/<stamp>-<hex6>/
├── epic.jsonl
├── epic.<flow>_<hex6>.jsonl
├── resume.jsonl
├── profile.jsonl
├── flow-profile.jsonl
├── .held
├── .taken
├── resume.lost
├── host.log
├── artifacts/<sha256>
├── sessions/<cli>/
└── traces/
```

| File | Present | Holds |
| --- | --- | --- |
| `artifacts/<sha256>` | When a flow registered files | The bytes of a file the run registered, kept once per distinct content. |
| `epic.jsonl` | Always | The epic record: one JSON event a line, each with `event` and `at`. Appended as things happen, never rewritten. See [Events and records](events.md). |
| `epic.<flow>_<hex6>.jsonl` | One per call of a flow by a flow | The call record, in the same format. Its first event names the record it was called under. A flow called twice has two. |
| `resume.jsonl` | Resumable flows only, from the moment the epic is made | The resume journal: one compact JSON object a line, starting with `{"t":"journal","v":1}`. An epic that resumes another starts from a copy of that epic's journal. An epic of a resumable flow without it cannot be resumed: what it saved is not known. |
| `profile.jsonl` | When the environment was profiled | One JSON object a line for each process seen. |
| `flow-profile.jsonl` | When the flow was profiled | One JSON object a line: `t`, `dt`, `stack`. Written when the epic ends. |
| `.held` | Where its run could hold its lock | Empty, mode `0600`. The process running the epic holds an exclusive lock on it until the epic ends. Whatever writes to the epic's record from outside the run holds it shared for that moment. An exclusively locked `.held` means the epic is running. The record's `began` says which file it is (`held`): a `.held` that is not that file, as in a copy of the epic made while it ran, says nothing of whether the epic is running. On a file system that gives no file handles it is told by its inode number alone, which a copy that keeps inode numbers, as some snapshots do, is not told apart by. |
| `.taken` | Once an epic resumed it | Mode `0600`: the name of the epic that resumed this one, or of one imported beside it that goes on from it, and a newline. Made once and whole, once that epic is in place, so that this one stays resumed when that epic is deleted: delete `.taken` too to resume this one again. |
| `resume.lost` | Where a run could not write all it had to into its journal | `resume.jsonl`, put aside: what it holds is not all the run kept, and the epic cannot be resumed. |
| `host.log` | Epics a daemon holds | What the daemon's host process and the CLIs it started wrote to standard error. Mode `0600`. Appended, never rotated. |
| `sessions/<cli>/` | When sessions were kept | The sessions of that CLI, laid out as the CLI lays them out under its own home. This is the only copy. A file copied here from another machine while a turn runs has mode `0600`. |
| `sessions/<cli>/.kept/<id>/` | When a flow stored a session in its state | A copy of that session. |
| `traces/<YYYYMMDDTHHMMSSZ>.trace.json` | After a trace was asked for with no output named | A Chrome trace of the epic. See [Trace formats](tracing.md). |
| `traces/export.trace.json` | After an export from the terminal interface of an earlier Humanize | A Chrome trace. Humanize no longer writes it. |
| `manifest.json`, `transcript.md` | Imported epics only | Copies of those members of the `.hmzepic` archive. |

Humanize never deletes an epic's directory or its files. You can delete the directory when the epic is not running.

Whether an epic is running, and whether it was resumed already, is known across machines only where the file system carries `flock` locks and exclusive file creation between them and shows each machine what another made at once. Elsewhere an epic running on another machine can read as stopped here, and be resumed from both.

A new epic is made in a directory `.<epic name>.<8 hex digits>/` beside the others and moved into place once its first lines are written. One left by a process that was killed while making it holds no epic: you can delete it.

An exported epic is one file, `<epic name>.hmzepic` by default: a gzip-compressed tar archive of mode `0600`, written where you choose.

Importing an epic writes to `<data>/epics/<ws>/<epic name>/`, using `<ws>` from the recorded workspace. The import fails if that directory already exists. An archive of a chat goes to `<data>/chats/<ws>/` instead, with `chat.jsonl`. See [Export and import a run](../user/export.md).

## A chat's directory {#chat-directory}

`<data>/chats/<ws>/<stamp>-<hex6>/` holds one chat. The directory name is the chat's id. A directory is a chat only if it contains `chat.jsonl`. Chats and epics never share a name.

| File | Holds |
| --- | --- |
| `chat.jsonl` | The chat record: one JSON event a line, appended, never rewritten. |
| `.held` | As an epic's. Locked exclusively while the chat is going. |
| `sessions/<cli>/` | The conversation, laid out as the CLI lays it out. This is the only copy. |
| `host.log` | As an epic's. |
| `manifest.json` | Only in a chat downloaded from a backup target. |

Events in `chat.jsonl`:

| `event` | Written when | Keys |
| --- | --- | --- |
| `began` | The chat begins. Once, first. | `task` (the first message), `workspace`, `agents` (one entry, whose `agent` is `assistant`). Where they apply: `backup`, `prefer` (`native` or `flow`), `permission` (`read-only` or `danger-full-access`), `workdir` (the worktree it works in), `env` (the environment it began in, in place of `workdir`), `title`, `forked` (the chat it is a fork of), `adopted` (`<harness>:<id>`, the CLI session it was made from). |
| `set` | The preference, agent, permission, environment or title changes, a title is generated, or the chat is archived or put back. | Any of `prefer`, `agents`, `permission`, `env`, `title`, `auto_title` (the title its agent wrote from the first message), `archived`. |
| `opened` | A session's CLI gave it an id. | As in an epic record. |
| `held` | What holds a session to its permission changed after its `opened`. | As in an epic record. |
| `reopened` | You send a message to a chat that had ended. | `task`, that message. |
| `usage` | The chat ends, or is made from another's conversation, which spent nothing. | As in an epic record. What a chat spent is the sum of its `usage` events: not known where one lacks `cost`, or a time it was opened has none. |
| `backed` | A backup of the chat finished or failed. | As in an epic record. |
| `ended` | The chat ends. | `how`: `stopped` or `failed`. |
| `imported` | The chat was downloaded from a backup target. | `from`, `head`. |

Take `prefer`, `agents`, `permission`, `env`, `title`, and `archived` from the last event that sets them, including `began`. `permission` defaults to `workspace-write`. Where no event gives `title`, the title is the last `auto_title`, and else the first line of `task`; a `title` always wins over an `auto_title`, whichever came later. A chat is ended only when an `ended` event follows its last `reopened` event.

Forking a chat creates a new directory with a copy of `sessions/`. Adopting a CLI session copies its files into `sessions/<harness>/` in a new directory without modifying the CLI's original files.

Deleting a chat removes its directory, or you can delete the directory directly when the chat is not running. Deleting a chat never removes the worktree in `workdir`.

For chats that an earlier release recorded under `<data>/epics/`, `hmz migrate` can copy the record into the current chat history.

## The machine directory

Humanize creates `<mdir>`, and `homes/` and `reported/` in it, with mode `0700`. Each must be owned by you, must not be writable by anyone else, and must not be a symbolic link; Humanize refuses one that is not. A cleaner of temporary files, or the end of your last login session where `<mdir>` is in `$XDG_RUNTIME_DIR`, may empty `<mdir>`; Humanize recreates files as needed. A non-open fence excludes it from its grants, but for its turn's own directory in `tmp/` or `native/` and what the rows below give its agent in `homes/` ([What the fence holds](../user/sandbox.md#what-the-fence-holds)).

| Path | Holds | Removed |
| --- | --- | --- |
| `daemon.sock` | The socket the daemon accepts frontends on. Mode `0600`. | When the daemon closes |
| `ingress.sock` | The socket the network connector carries each remote client to. The connector completes the TLS of a secret and names that secret; the daemon admits the client only while it holds it, as a session that is never trusted. Mode `0600`. | When the daemon closes |
| `daemon.json` | `pid`, `started`, `kind` (`daemon`), `protocol`. Mode `0600`. | When the daemon closes |
| `daemon.lock` | Empty, mode `0600`. The daemon holds a lock on it for its whole life. | Never |
| `daemon.log` | Standard output and standard error of the daemon, and of a host process that holds no epic. Mode `0600`. Appended, never rotated. | Never |
| `ai-<hex>.sock` | The socket of one Ai-chan conversation. Mode `0600`. | When that conversation's host goes |
| `name` | A name made at random for this machine directory, by which a client tells this daemon from any other. Mode `0600`. | Never |
| `hosts/<key>.json`, `hosts/<key>.json.lock` | The record of one host's flow runner: `pid`, `started`, `workspace`, `slot`, `state` (`running`, `ended`), `status`; and its lock, held while the runner runs. The runner connects to `daemon.sock` itself. Mode `0600`, in a directory of mode `0700`. | The record, once a daemon has found the runner gone and settled what it left; the lock, never |
| `coganchor.sock` | The socket of this machine's `coganchor controller`, the one way the daemon and its hosts reach cogs and anchors. Mode `0600`. | When the controller exits, after it has served no client and no node for a while |
| `coganchor.json`, `coganchor.json.lock` | The record of the `coganchor controller` and its lock, held while it runs. Whichever `hmz` process first needs the controller starts it; it outlives the daemon. Mode `0600`. | The record, when the controller exits; the lock, never |
| `anchor.sock` | The socket of this machine's shared `coganchor anchor`, which every controller that reaches this machine as a target keeps one control channel on, one connection each, carrying all of that controller's turns and sessions here. Mode `0600`. On a target, this is the machine directory of the user the target logs in as. | When the anchor stops listening: after no channel has been open for ten minutes, or when an anchor of another build takes its place |
| `anchor.json`, `anchor.json.lock` | The record of the shared anchor (`pid`, `started`, `socket`, `version`, `protocol`, `digest`, the build it runs) and its lock, held while it listens. `coganchor attach anchor` starts the anchor where none of its own build listens. Mode `0600`. | Never |
| `anchor.log` | Standard output and standard error of the shared anchor. Mode `0600`. Appended, never rotated. | Never |
| `cog.sock` | The socket of this machine's shared `coganchor cog`, which runs every agent turn of this machine: every controller whose turns run here keeps one control channel on it, one connection each, carrying all of that controller's turns here. Mode `0600`. On another machine an agent runs on, this is the machine directory of the user that machine is reached as. | When the cog stops listening: after no channel has been open for ten minutes, or when a cog of another build takes its place |
| `cog.json`, `cog.json.lock` | The record of the shared cog (`pid`, `started`, `socket`, `version`, `protocol`, `digest`, the build it runs) and its lock, held while it listens. `coganchor attach cog` starts the cog where none of its own build listens. Mode `0600`. | Never |
| `cog.log` | Standard output and standard error of the shared cog. Mode `0600`. Appended, never rotated. | Never |
| `node.sock`, `node.json`, `node.json.lock`, `node.log` | As the four of `anchor` and of `cog`, for the shared `coganchor node` that runs the flows whose [environment](environments.md) is this machine, reached from another. `coganchor attach node` starts it. Mode `0600`. | As those of `anchor` |
| `edge-<hex>.sock` | The socket a cog and an anchor of this machine are joined over. Mode `0600`. | Once they are joined, or could not be |
| `native/hmz.<random>/` | On a machine whose own CLI a turn runs natively: what the turn carries there for the CLI, its account's credential files and its configuration home. Mode `0700`, in a `native/` of mode `0700`. The CLI's sandbox may write it; other sandboxes on that machine are kept out of it as out of the rest of the machine directory. | When the turn ends; one a turn cut off before its end left behind stays |
| `tmp/<random>/` | The directory one turn that reaches back to its flow is given by its cog, first on its `PATH`: `coganchor`, a program per command line of the flow's, the preload of a Node CLI, and `s`, the socket the cog serves that turn's callbacks on. Mode `0700`, in a `tmp/` of mode `0700`. Made on the machine the turn runs on. | When the turn ends; one left behind by a cog or relay that was killed, once it is 60 seconds old, as the next turn's is made |
| `prices.json` | The price list, fetched from the source the setting [`prices`](settings.md) names when older than 24 hours. | Never |
| `releases.json` | `{"latest": "<version>"}`, the newest release of `hmz`. | Never |
| `models/<cli>/<account>.json`, `models/<cli>/_local.json` | The model catalogue of one account, and of the CLI's own sign-in. | An account's, with the account |
| `pinned/<url-digest>/<commit>/` | A `git` checkout for a flow reference pinned to a commit, or for a version being installed. | Never |
| `skills/<owner>-<repo>-<digest>/` | A clone of a skill repository that a flow not installed names by URL. | Never |
| `backup/<target>/`, `backup/<target>.lock` | The `git` clone of one backup target, and its lock. | Never |
| `compiled/pi/`, `compiled/qwen/` | Node compile caches of those CLIs. | Never |
| `docker-ssh/<digest>/ssh` | A script that runs `ssh` with the options of a Docker runtime reached over ssh. Mode `0700`. | Never |
| `tokens/<digest>` | One secret, for a command line that names a secret by file. Mode `0600`. | With the Slurm job it belongs to; any other, never |
| `harness/` | An empty directory mounted as the working directory of a CLI placed in a container. | Never |
| `homes/hmz.<random>/hmz.<random>/` | The configuration home one CLI process of one agent runs with in place of its own: copies of the CLI's configuration files, links to the rest of its real home, and what the CLI writes there. Each agent's homes are in a directory of its own, mode `0700`. A CLI process's sandbox reaches its own home and no other, except where `sandbox.native` runs Codex outside Humanize's sandbox (see [The sandbox](../user/sandbox.md)). On a harness machine, the home of a turn supervised there is built in `homes/` too, as is one the controller is asked for, which it can keep for several turns. | Each home when its process exits, or, where it was kept for several turns, as it is closed or its session ends; the directory with its agent, or, where the agent's process was killed, as a later agent's is made |
| `homes/hmz.<random>/given/` | What is written for one agent's CLI to load: a pi session's extension registering the flow's tools (`hmz.<random>/tools.cjs`), the isolated configuration of a Devin agent (`hmz.devin.<random>/config.json`), and a dsh runtime's patch with the skills beside it (`hmz.<random>/`). Mode `0700`. That agent's sandbox may read it, and no other agent's reaches it. | The extension and the patch with their session, the configuration with its agent; the directory with its agent |
| `homes/hmz.<random>/staged/hmz.<pid>-<16 hex digits>-<8 hex digits>/` | Linux only. Copies of an account's credential files staged for one sandboxed CLI process of the agent whose directory it is in. Mode `0700`. That agent's sandbox may write it, and no other agent's reaches it. | When that process ends; with the agent's directory |
| `staged/hmz.<pid>-<16 hex digits>-<8 hex digits>/` | Linux only. Copies of an account's credential files staged for one CLI process that no sandbox holds, or for a sign-in. Mode `0700`. | When that process ends, or as a later one finds the process that made it gone |
| `homes/hmz.<random>/unpacked/` | What a dsh runtime of one agent's unpacks to load: its native modules. Mode `0700`. That agent's sandbox may write it, and no other agent's reaches it. | With the agent's directory |
| `told/hmz.<random>/` | A file for each running turn of one agent that runs the target's own CLI, naming where that turn put the CLI's home on the target. Mode `0700`. | Each file when its turn ends; the directory with its agent |
| `reported/hmz.<random>` | What the turn of a process another program spawns for an agent (a dsh runtime) said of its fence, a JSON line each: the backend of the turn's start, then each fence put up for it on another machine. Made for that process before it starts and read through the file held open where it was made; the process opens it by its name only where that is still the file made, never through a link. Mode `0600`. | As that process opens it; one no process opened, when the session it was made for lets go of it, or, where Humanize was killed before that, when the temporary directory is cleaned |
| `.<kind>.<runtime>.lock` | A lock for one runtime. `<kind>` is `docker`, `swarm`, `slurm` or `apple-container`. | Never |
| `web-<port>.html` | A page that redirects to `hmz-web`, with its key. Mode `0600`. | When `hmz-web` stops |

Virtual homes, and everything a CLI writes into its own, take up space in the machine directory, and on a machine whose own CLI a turn runs natively, the directory that turn carries there. Where that is in `$XDG_RUNTIME_DIR`, it is often a file system held in memory: small, and shared with the daemon's sockets and records, so large homes can fill it. `hmz` logs a warning when it makes an agent's directory under `homes/` where less than 256 MiB, and less than 10% of that file system, is free; `coganchor` makes a home without that check.

Never delete `daemon.sock`, `ingress.sock`, `daemon.json`, or `daemon.lock` while the daemon runs, nor `hosts/` while a host runs, nor `coganchor.*` while the controller runs, nor `anchor.*` while the anchor runs. Stop all `hmz` processes and the daemon before deleting other files in `<mdir>`, except `daemon.log`, which you can delete at any time.

`hmz` processes with different machine directories connect to different daemons: with a different `XDG_RUNTIME_DIR`, or, where that names none, a different temporary directory. See [Daemon and wire](daemon.md) and [Environment variables](environment.md).

### Other temporary files

Every directory Humanize makes for one process alone in the temporary directory is named `hmz.<random>/` and has mode `0700`. Each holds one of these:

| Holds | Removed |
| --- | --- |
| The temporary directory of one sandboxed agent process. | When the agent ends |
| The container id and a mirror for one container, service or job of an environment. | With the container, service or job |

| Path | Holds | Removed |
| --- | --- | --- |
| `${XDG_RUNTIME_DIR:-<tmp>}/hmz-ssh-<uid>/` | Shared ssh connections. Mode `0700`. Under `/tmp` when the path would be too long for a socket. Excluded from every non-open bubblewrap or Seatbelt fence, which makes each of the three, `$XDG_RUNTIME_DIR`'s, `<tmp>`'s and `/tmp`'s, where it can, to exclude it: bubblewrap hides it, Seatbelt carves it out. A Landlock fence hides all three from a flow's worker, and makes them for that, where it can mount over them. Each keeps out those that are already in `/run/user/<uid>` and in the other places named by the environment of the worker or of Humanize too; see [The fence of a flow's worker](cli.md#the-fence-of-a-flow-s-worker). | Each socket, 120 seconds after its last use |
| `<scratch>/hmz.<pid>-<16 hex digits>-<8 hex digits>/` | Linux only. Copies of an account's credential files staged for one CLI process by a `coganchor` given a sandbox that names no directory for them, in that sandbox's own temporary directory. Mode `0700`. | When that process ends |

## A workspace

Aside from files created by agents and flows, Humanize writes only these entries in a workspace:

| Path | Holds |
| --- | --- |
| `<workspace>/.hmz/flows/**/hmz.toml` | Flows of the flowverse `local`, and refs to flowverses. Humanize writes here only when you copy a flow into the workspace. It never removes anything here. When this project directory is also an earlier Humanize home, copies go to the user flows instead. |
| `refs/hmz/snapshots/<epic>/<name>` in the repository | One snapshot of an environment: a commit by `humanize <humanize@localhost>`. `<epic>` is the first epic of the line that took it. The default `<name>` is `YYYYMMDDTHHMMSS.ffffffZ-<hex4>`. Never removed. |
| `<index>.hmz-snapshot.<pid>*` beside the repository's index | A temporary index and lists of names while a snapshot is taken. |
| `<index>.hmz-rewind.<6 characters>*` beside the repository's index | Temporary indexes and lists of names while an environment is rewound. A rewind that was killed leaves them, and the next one removes them. The one ending in `.kept` names the files that a rewind which ended half way was to leave alone, and the git tree it was writing. Later rewinds leave those files alone too, and write or remove what it wrote as if git did not ignore it, but not a file somebody has put there since. Where nobody saw that rewind end, as when the machine went down, a file it may have written can also be somebody's: the next rewind then changes nothing and names the file, until you remove it or `touch` it (for a symbolic link `touch -h` it, or make it anew). A name in double quotes is written as `git status` writes it. A list that was itself cut short, as where the power went before all of it was on the disk, stops every rewind until you remove it: first copy elsewhere what is yours there and in no commit. The first to finish removes the list. The one ending in `.moving` names the git locks a rewind has while it moves the branch, for the next to remove where a rewind was killed at that. |
| `<index>.lock` beside the repository's index | `hmz-rewind <pid> <6 characters> <host> <pid namespace>`, while an environment is rewound, so that no other git changes the index meanwhile. Humanize removes one that a killed rewind left as it gives that rewind up, or else as the next rewind begins. One whose host or namespace is another is removed once it is an hour old. |
| `.<hex12>.hmz-tmp` beside a file | A file a flow is writing through its environment, before it is renamed into place. |

Humanize never adds `.hmz/` to `.gitignore`. Snapshots record of a `.hmz/`, in whichever directory of the working tree, only what the index has, and rewinds leave every one untouched, whether git tracks it or not. A link of that name is recorded like any other. A plain file named `.hmz` is left so only at the top of the repository and of the workspace.

Humanize never writes CLI skills, hooks, commands, or instruction files into a workspace—including anything under `.claude/`, `.agents/`, `.cursor/`, `.codex/`, `.gemini/`, `.qwen/`, or `.grok/`, and any `AGENTS.md`, `CLAUDE.md`, or `.mcp.json`. It never writes epic records, sessions, traces, or archives there unless you specify that path as the destination.

## The state directory

| Path | Holds |
| --- | --- |
| `<state>/shadows/<sha16>.json` | `{"shadow": "<path>", "target": "<machine>"}`: one mirror on this machine and the machine it mirrors. |
| `<state>/shadows/<sha16>.journal`, `<sha16>.live` | What the CLI processes using that mirror know of its files, and a marker that it is in use. Mode `0600`. |
| `<state>/litellm/sessions/<id>.jsonl` | A session of the `litellm` agent that is not kept in an epic. |

`<state>` is the state directory. Humanize never removes these files. You can delete them when no `hmz` process or daemon is running.

Releases up to 0.3.0 kept these under `~/.cache/humanize/`. Run `hmz migrate` to review copying LiteLLM sessions and cleaning up the old mirror registry.

## The cache directory

| Path | Holds | Removed |
| --- | --- | --- |
| `<cache>/archives/<sha256>/` | A flow that came as a `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` archive, unpacked, named by the SHA-256 of the archive. Unpacked once per content and loaded from here. | Never; you can delete it, and it is unpacked again when next needed |
| `<cache>/archives/.<hex32>/` | An archive being unpacked, renamed to its `<sha256>/` when done. | When the unpacking ends |
| `<cache>/envdrivers/<id>/<digest>/site/` | The Python packages an env driver's `dependencies` name, installed by `uv pip install --target` for the Python Humanize runs on; `<digest>` is of the requirements and that Python. | Never; you can delete it, and it is installed again when next needed |
| `<cache>/envdrivers/<id>/.<digest>.<hex32>/` | Dependencies being installed, renamed to `<digest>/` when done. | When the install ends |
| `<cache>/envdrivers/.downloads/<hash>/` | An env driver archive `hmz driver env install` downloaded from an `https://` URL. | When the next one of that URL is downloaded |
| `<cache>/flow-workers/<digest>/` | The Python environment a Python flow runs in, with the [`dependencies`](hmz-toml.md#flow) it lists: one for each release of Humanize, version of Python and list of them. None where `HMZ_PYTHON` names a Python that has `hmz-flowrt`. | Never; you can delete it while no flow runs, and it is made again when next needed |
| `<cache>/harnessdrivers/<id>/<digest>/site/` | The Python packages a harness driver's `dependencies` name, installed as an env driver's are. | Never; you can delete it, and it is installed again when next needed |
| `<cache>/harnessdrivers/<id>/.<digest>.<hex32>/` | Dependencies being installed, renamed to `<digest>/` when done. | When the install ends |
| `<cache>/files/hmz.<random>/` | A file carried over a client's session: an archive being imported or exported, or a trace being sent to a client. Mode `0700`. | When the client closes its handle, when the handle has gone unused for 600 seconds and Humanize next makes or looks up a handle, or when the client's session ends; for an archive sent to be imported, once the import has taken it |
| `<cache>/edits/hmz.<random>/` | A copy of a file of an environment while your editor has it open from the terminal interface. Mode `0700`. | When the editor closes |
| `<cache>/faces/hmz.<random>/<hash>.html` | A face the terminal interface opened in your browser. Each terminal interface writes its faces in a directory of its own, mode `0700`. | Never; you can delete it once the page is closed |

## A backup target

A backup target is a `git` repository that stores epics and chats from every machine and workspace as plain files. See [Back up to git](../user/backups.md).

```text
<machine>/<workspace>/<epic>/
├── epic.jsonl
├── epic.<flow>_<hex6>.jsonl
├── resume.jsonl
├── profile.jsonl
├── flow-profile.jsonl
├── traces/<name>
├── sessions/<session name>/<path>
└── manifest.json
```

| Part | Value |
| --- | --- |
| `<machine>` | The host name up to its first `.`, with every run of characters outside `[A-Za-z0-9._-]` replaced by one `-`. |
| `<workspace>` | The workspace key, `<ws>`. |
| `<epic>` | The epic's name, or the chat's id. |
| Files | The members of a `.hmzepic` archive of the epic, with every credential replaced by `[redacted]` and every `backed` event left out. A chat has `chat.jsonl` in place of `epic.jsonl`. |
| Commit | One per backup, with the message `Back up epic <epic> (<why>)`. `<why>` is `session`, `interval`, `end` or `manual`. |
| Author | Your `git` identity. `hmz <hmz@localhost>` where `git` has none. |
| Branch | The target's branch, `main` by default. Created when the remote has none. |

Humanize skips committing if only the manifest changed since the last backup. The local clone is at `<mdir>/backup/<target>/`.

`hmz backup pull` writes epics to `<data>/epics/<ws>/<epic>/` and chats to `<data>/chats/<ws>/<chat>/`, failing if the destination directory already exists.

## On other machines

Humanize creates only the following files on remote machines running an environment or CLI:

| Path | Holds | Removed |
| --- | --- | --- |
| `${XDG_STATE_HOME:-$HOME/.local/state}/hmz/envs/` | As [Environment state](#environment-state), for environments on that machine. A relative `XDG_STATE_HOME` is ignored. | As there |
| `${XDG_CACHE_HOME:-$HOME/.cache}/hmz/coganchor-<digest16>` | The `coganchor` binary for that machine. Mode `0700`, written first to `coganchor-<digest16>.hmz-<random>` beside it. `/tmp/hmz/coganchor-<digest16>` in a container, `/tmp/hmz-<user>/coganchor-<digest16>` in a Docker container run as a named user; there Humanize makes a new directory with mode `0700`, installs only into one that the user it runs as owns and nobody else may write, and refuses any other. Replace a cache another user could write at some time with an empty directory owned by the user Humanize runs as, mode `0700`, before other users get access. | By a later install, once unused for 14 days |
| `~/.cache/hmz/flow-workers/<digest>/` | The Python environment a Python flow runs in, when its flow environment is that machine: one for each release of Humanize, version of Python and list of [`dependencies`](hmz-toml.md#flow) there. | Never |
| `${XDG_CACHE_HOME:-$HOME/.cache}/hmz-mirrors/<sha16>/` | A CLI's mirror of the workspace, when the CLI runs on another machine than the environment. `/tmp/hmz-mirrors/<sha16>/` in a container, `/tmp/hmz-mirrors-<user>/<sha16>/` in a Docker container run as a named user. | Never |
| `/tmp/hmz-slurm-<job id>.out` | Output of a Slurm job reached over TCP, on its node. | Never |
| `${TMPDIR:-/tmp}/hmz.<random>/` | An account's credential files for one turn of a CLI running there. Mode `0700`, files `0600`. | When the turn ends |
| `<file>.hmz-<pid>-<n>.tmp` beside a file | A file being written, before it is renamed into place. | On rename |
| The directories of a CLI process, in that machine's temporary directory | As [Other temporary files](#other-temporary-files). | As there, except a sandboxed agent's temporary directory, which is never removed |
| `shadows/` in that machine's state directory | The records of the mirrors on that machine, as [The state directory](#the-state-directory). | Never |

Each variable is read from the environment Humanize's commands run with on that machine. On a Slurm node that environment has only `HOME` and `USER`. A host probe uses the current state path and leaves earlier `envs/` directories alone.

Containers, swarm services, and Slurm jobs are named `humanize-<runtime>-<role>-<hex8>`, or `<name_prefix>-<role>-<hex8>` if the runtime sets `name_prefix`. Each has the labels `humanize=<uid>`, `humanize.provider`, `humanize.role`, `humanize.host`, and `humanize.pid`, and is removed when the environment closes. See [Environments and runtimes](environments.md).

## Never removed for you

Humanize never prunes these paths; delete them manually when you no longer need them:

- `<data>/epics/` and `<data>/chats/`
- `refs/hmz/snapshots/` in your repositories
- `<mdir>/daemon.log`, `<mdir>/pinned/`, `<mdir>/skills/` and `<mdir>/backup/`
- the state directory

Humanize reads `~/.ssh/config` and its included files, and never writes to them.

`hmz-daemon service install` writes one file outside these places: `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist` on macOS, or `$XDG_CONFIG_HOME/systemd/user/hmz-daemon.service` on Linux, with the `XDG_CONFIG_HOME` of your systemd user manager (`~/.config/systemd/user/hmz-daemon.service` when it is unset or relative). A new one has mode `0600`; one already there keeps its own. `hmz-daemon service uninstall` removes it. See [Daemon and wire](daemon.md).
