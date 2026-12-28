---
title: Events and records
description: Look up every event of the hmz run --json stream, every message of an attached epic, every event of an epic's and a chat's record on disk, and every notice the daemon raises.
---

# Events and records

Read a run in four places: the `hmz run --json` stream while an epic runs, the messages of an attached epic, the record on disk, and the notices the daemon raises when a run ends or asks for input.

## The event stream

`hmz run --json` writes NDJSON to standard output, flushing one JSON object per event as it happens. See [The command line](../user/command-line.md) for usage and [CLI](cli.md#hmz-run-flow) for flags.

![The kind, agent and first words of each event of one run, printed by jq](/shots/reference-events-kinds.svg)

### Keys

Every object carries these ten keys.

| Key | Type | Value |
| --- | --- | --- |
| `at` | number | Unix time the event was recorded. |
| `agent` | string | The agent's own name, never the role it fills. |
| `cli` | string | The harness. |
| `model` | string | The model the agent was configured with. |
| `session` | string | The harness's own id for the session. `""` before it has one, and for an event not about one session. |
| `kind` | string | One of the kinds below. |
| `text` | string | The event's words. |
| `whose` | string | For `subagent` and `subagent-ends`, the harness's id for the subagent. Otherwise `""`. |
| `tokens` | object | On `result`, tokens by model, where the harness reports them. Otherwise `{}`. |
| `spent` | object | On `result`, tokens by kind, where the harness reports them. Otherwise `{}`. |

![One result event with all ten keys, printed by jq](/shots/reference-events-result.svg)

### Kinds

| `kind` | When | `text` |
| --- | --- | --- |
| `begins` | A turn opens. | The prompt. |
| `text` | The agent says something. | What it said. |
| `reasoning` | The agent thinks aloud. | The thinking. |
| `tool` | The agent uses a tool. | The tool's name, a space, then its arguments. |
| `subagent` | The agent starts an agent of its own. | The subagent's name, a space, then what it was asked to do. |
| `subagent-ends` | That subagent ends. | The same. |
| `asks` | The agent or the flow asks its person a question. | The question. |
| `took` | Words put into a running turn are now in front of the agent. | Those words. |
| `notice` | Humanize acts on the turn: it waits out a rate limit, carries on under another account, or cuts the turn off. | What it is doing. |
| `result` | The turn ends with an answer. Exactly one closes a turn. | The answer. |
| `failed` | The turn ends without an answer. | What went wrong. |
| `ends` | The turn closes. | `""` |

The keys of `spent` are `input`, `output`, `cache_read`, `cache_write` and `reasoning`. A harness omits any kind it does not count.

### Rules

- Nothing else reaches standard output. What the flow prints goes to standard error.
- The stream has no object for the end of the epic. The exit status says how it ended.
- Nobody is at the prompt: a question is answered at once, and its `asks` event is still written.
- This stream is `hmz run --json`. `hmz chat start` and `hmz chat say` print one document with `--json`, and the host's history records with `--events`: see the [CLI reference](cli.md#hmz-chat).

## Messages of an attached epic

An interface attached to an epic's host is told these messages. `hmz run attach --json`, `hmz run claim --json` and `hmz run start --follow --json` print them one a line: see the [CLI reference](cli.md#hmz-run). Every message is a JSON object with a `type` key. Readers must ignore unknown types and keys.

### Order

The host sends these messages in order with nothing between them:

1. `welcome`.
2. Every kept history record, oldest first. With `--no-replay`, none.
3. One snapshot of each kind, in order: `clients`, `claims`, `away`, `run`, `sessions`, `calls`, `waiting`, `pending`, `usage`, `board`, `envs`.
4. `live`.

After `live`, each history record and changed snapshot arrives as it happens. `gone` is the last message of a subscription.

| `type` | Keys |
| --- | --- |
| `welcome` | `client`, `name`, `kind`, `workspace`, `slot`, `pid` (the host's process), `protocol`, `epoch` (a text naming this life of the host). |
| `live` | `seq`, that of the last history record, and `elided`, the number of records dropped from the front. |
| `figures` | Only to the app's page, which asks for them: after `live`, then at most once a second while it changes. `run`, `elapsed`, `lasting`, `ended`, `agents`, `sessions`, `handovers`, `latest`, `spending`, `reckoning`, `tally`. |
| `gone` | `why`: `let go`, `the host was closed`, `too far behind; attach again`, `the host went away`, or, to an Ai-chan who may no longer read the epic, `out of Ai-chan's scope`. |
| `term`, `term_exit` | The output of a terminal (`term`, `data`) and its end (`term`, `status`), sent only to the frontends that view it. They carry no `seq` and are not replayed. |

### History records

Every history record has `seq`, an integer that increases by one with each record. Every record except `printed` has `run`, the number of its epic. A host keeps up to 32 MiB of records for the current or last epic. It drops the oldest records first and counts them in `elided` on `live`.

| `type` | Keys |
| --- | --- |
| `started` | `kind` (`flow` or `chat`), `flow`, `ref`, `attempt` (what a flow's start is called), `task`, `by`, `client`, `roles`, `names`, `outworlders`, `agents`, `envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `backup`, `resume`, `began`, `at`. |
| `opened` | `role`, `key` (`<agent>/<n>`), `agent`, `cli`, `model`, `counts`, `forks`, `person`, `kept`, `env`, `harness`, `mono`, `wall`. |
| `event` | `key`, `mono`, the keys of [the event stream](#the-event-stream), except that the harness's id for the session is `ident`, and `session` is `key`, or `""` for an event not about one session; and, on `result`, `cost`, the US dollars its tokens came to (`null` where not every token could be priced), and `money`, the same as a line shows it. |
| `asked` | `question` (`q<n>`), `role`, `text`, `options`, `mode` (`ask` or `listen`), `key`, `schema` (a JSON Schema, or `null` for text), `context`, `face`, `session`. |
| `answered` | `question`, `role`, `by`, `client`, `text`. |
| `withdrawn` | `question`, `why`: `away` or `over`. |
| `shown` | `role`, `session`, `context`: blocks shown to a person with no question. |
| `said` | `text`, `key`, `by`, `client`. |
| `unsaid` | `id`, `text`, `to`, `by`, `client`: a waiting line withdrawn before a turn took it. |
| `refused` | `agent`, `text`, `because`. |
| `unheld` | `agent`, `texts`. |
| `dropped` | `given`, `queued`, `because`: `stopped` or `ended`. |
| `shell` | `key`, `command`, `out`, `err`, `status`: a `!` command a chat ran. |
| `printed` | `text`: one line that the flow printed, or that a coding agent's CLI wrote to its standard error. Credentials in the latter read `[redacted]`. |
| `notice` | `text`. |
| `stopping` | `by`, `client`. |
| `ended` | `how` (`done`, `stopped`, `budget`, `refused`, `failed` or `crashed`), `why`, `error` and `fields` (see below), `mono`, `result` (what the flow returned for `done`, otherwise `null`). |
| `env_used` | `env`, `by` (the frontend's name), `what`, and `path` where one was named. |

`how` is `done` where the flow returned, and otherwise the first of these the exception that ended it is: `stopped` (cancelled, interrupted or stopped from outside), `refused`, `budget`, `failed` (any other exception of `hmz.flows`) and `crashed` (anything else).

`error` names the exception class of `hmz.flows` the epic ended with, the most derived one of its branch the exception is an instance of, a flow's own exception named as the class it derives from: for `budget`, the limit that ran out (`DurationExceeded`, `CostExceeded` or `OutputTokensExceeded`); for `failed`, any other class, such as `HarnessThrottled` or `HarnessContended`; for `refused`, the class outside `BudgetExceeded` the refusal was raised from, where it was one: what refused the epic before its flow was called, what the flow refused it for, or `CostUnknown` where, under [strict cost caps](../user/budgets.md#strict), a turn spent what could not be counted. It is `""` for `done`, `stopped` and `crashed`. `fields` holds what that class adds to its message, each of exactly the type the class gives it: `own` of a spent budget, `returncode` of a command that failed; `{}` for none. A field that a flow's own exception hides, or gives another type, is left out. The two keys come together: a runner of an earlier Humanize, still going after its daemon was upgraded, sends neither, read as `""` and `{}`.

In `env_used`, `what` is `wrote`, `made`, `renamed`, `removed`, `opened a terminal`, `staged`, `unstaged`, `discarded`, `committed` or `rewound`. The host writes one record for each change a frontend makes from the Files, Terminal and Changes panels.

### Snapshots

The host keeps the latest snapshot of each kind and sends a new one whenever it changes.

| `type` | Keys |
| --- | --- |
| `clients` | `clients`: one `{client, name, kind}` per attached frontend. |
| `claims` | `claims`: `{role: client}`. |
| `away` | `all` (a boolean) and `of` (`{role: boolean}`). |
| `run` | `state` (`idle` at first), the keys of `started` for the epic going or the last, `stopping`, `epic`, `chat`, `slot`, and for a chat `turn`. |
| `sessions` | `run`, `open` (the keys still open), `working` (the keys with a turn open). |
| `calls` | `calls`: one `{ref, name, depth, since, id, parent, done, total}` per flow call going, `done` and `total` how far along it reports it is (`null` where it reports nothing). |
| `waiting` | `queued` and `given`: lines said and not yet taken. |
| `pending` | `pending`: the questions not yet answered, each with the keys of its `asked`, `run` and `owner`. |
| `usage` | `run`, `usage`, `budget`, and three that are `null` with `usage`: `cost_complete`, whether `usage.cost` is all the epic has spent; `cost_accounted`, whether it is where [accounted](../user/budgets.md#accounted-codex) spending counts too; `api_equivalent`, what of it was spent under a subscription, at list prices. Sent at most once a second. |
| `board` | `items`: one `{key, value, about, whose, by, at}` each, or `null` for an epic with no board. |
| `envs` | `envs`: the environments of the epic. |

## Records on disk

Each epic and chat keeps an append-only JSON Lines record on disk. See [Files on disk](files.md) for the rest of the directory.

| File | Record of |
| --- | --- |
| `epic.jsonl` | One epic. |
| `epic.<flow>_<id>.jsonl` | One call of a flow by a flow inside the epic. `<id>` is six hex digits. A flow called twice has two. |
| `chat.jsonl` | One chat. |

Every line is a JSON object with `event` (the event name), `at` (the UTC time it was written, as in `2026-11-21T05:13:22.007Z`), and that event's keys. The file is UTF-8 with non-ASCII characters escaped. Readers must ignore unknown keys and events. The lines of an epic record and of a call record are stated in [`protocol/daemon/schemas/epic-record.schema.json`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/schemas/epic-record.schema.json).

![The events of a short epic's record, printed by jq](/shots/reference-events-record.svg)

### Events of an epic record

| `event` | Written when | Keys |
| --- | --- | --- |
| `began` | The epic begins. Always first. | See below. |
| `opened` | A session's harness first states the session's id. | See below. |
| `held` | What holds a session to its permission changes after its `opened`: a later turn runs on a process held otherwise, or a supervised session's commands are fenced by a backend not yet said. | `name` (the session's, as its `opened` gives it) and `holder`, as in `opened`. |
| `called` | The flow calls a flow. | `flow` (the called flow's reference), `task`, `epic` (the file name of the call record). |
| `returned` | That call ends, however it ends. | `flow` and `epic`, equal to those of its `called`. |
| `spending` | As the epic begins, as one of its turns begins while no other is under way, and each time one of its turns ends. | As `usage`: what the budget had counted so far. |
| `usage` | Just before each `ended`. | `cost` (US dollars, never below 0; left out where a turn was under way, where something the epic spent could not be priced, or where it is not a finite number), `accounted_cost` in its place where what was spent is known only as accounted, `output_tokens`, `seconds`: what the budget counted since the record began or was last reopened. |
| `ended` | The flow stops. | `how`: `done`, `failed` or `stopped`. `error`: the exception class of `hmz.flows` it ended with, named as in the `ended` message above. Only where one ended it. |
| `artifact` | The flow registers a file it made. | `name`, `size` (bytes) and `digest`, its SHA-256 in hex, which its bytes are kept under in the epic's `artifacts/`. |
| `backed` | Each time the epic is backed up. | `to` (the target), `ok`, `error` (`""` when `ok`), `why`: `session`, `interval`, `end` or `manual`. |
| `imported` | The epic is imported or downloaded from a backup. | `from` (the archive's file name, or the backup it came from), `head` (the workspace commit the archive states, or `""`). |

`how` is `stopped` when the flow was stopped from outside or ran out of budget, `failed` when it raised any other exception, and `done` otherwise.

### Keys of `began`

| Key | Value |
| --- | --- |
| `kind` | `flow`. |
| `flow` | The flow as it was named. |
| `task` | The task. |
| `workspace` | The absolute path of the workspace. |
| `ai` | `true` only for an Ai-chan conversation. Omitted otherwise. |
| `pid` | The process that writes the epic. The daemon ends as `failed` only an epic whose process it saw go. |
| `resumable` | Whether the flow can be picked up. |
| `attempt` | What the start that made the epic is called: as its starter reserved it with `epic.attach`, or one the runner made. A resume is a start of its own. |
| `ref` | The flow's canonical reference. Only where known. |
| `picked_up` | The name of the epic this one resumes, an epic beside it of the same workspace. Only for an epic that resumes another. |
| `spent_before` | What the epics this one goes on from spent, in US dollars, as their records counted it when this one began; `null` where that could not be counted. Only for an epic that resumes another. |
| `spent_before_accounted` | Beside a `spent_before` of `null`: the same where some of it was accounted rather than exact. |
| `held` | Which file the epic's `.held`, the lock its run holds, is: `ino`, its inode number, and `handle`, the file system's handle for it where the platform gives one. A `.held` that is not that file, as in a copy of the epic made while it ran, says nothing of whether the run is going. Only where the run could hold its lock. |
| `cost_accounting` | `4`: every `cost` the epic writes is all it had spent, every token priced as itself at the service tier and the place that served it, and no web search among it, exactly, or apart as accounted where some of it was counted from the backend's own per-response records; and so is `spent_before`, which the epics it goes on from wrote under the same rule, marked the same way. `3` was the rule before a Claude Code turn was exact only on a plan that includes its use, `2` before accounted costs were kept, `1` before service tiers and web searches were counted. Absent from an epic written before any rule and from one that resumes a line not all written under the rule in force: a `cost` there may leave out what could not be priced, or price it short. |
| `agents` | One object per role: `agent` (the role), `name` (the agent filling it), `backend` (the harness), `model`, `effort`, `provider` (the account, `""` for none). |
| `envs` | The env specs given, one per env. |
| `used` | Where each env was placed. Only where it differs from `envs`. |
| `params` | The params given to the flow. |
| `budget` | `duration` (seconds), `cost` (US dollars), `output_tokens` and `graceful`. A limit that is not set is `null`; `cost` may also read `"Infinity"`. `graceful` is a boolean, or an object with one boolean per limit. |
| `profile_flow` | `true`. Only where the flow's Python is profiled. |
| `profile_environment` | `true`. Only where the epic's processes are profiled. |
| `backup` | The names of the epic's backup targets. Only where there are any. |
| `spelling` | `2`, the spelling `envs` and `used` follow. |

### Keys of `opened`

| Key | Value |
| --- | --- |
| `agent` | The agent's name, never its role. |
| `backend` | The harness. |
| `provider` | The account, or `local` for none. |
| `session` | The id the harness gave the session. The same value as `session` in the event stream. |
| `name` | `<agent>-<backend>@<provider>-<session>`. |
| `where` | The directory that holds the session's files: `sessions/<cli>` inside the epic directory, or an absolute path. |
| `parent` | The session this one was forked from. Only for a fork. |
| `harness` | Where the harness ran: `local` for Humanize's own on this machine, `env` for the CLI installed in the env, or `<driver>[@<provider>]` of the machine Humanize carried its own to. Only where the env is on another machine. |
| `holder` | What held the session to its permission as its id was stated: see below. Absent where that is not known -- as for a session whose process its harness driver started itself, outside the session bases the engine provides -- and in records written before it was said. |

A session whose harness never stated an id has no `opened`. Its holder is that of its last `held`, else its `opened`'s.

### Keys of `holder`

| Key | Value |
| --- | --- |
| `kind` | `none`: the permission held nothing, or the fence drawn where its CLI ran held nothing. `native`: the CLI's own sandbox held all of it (`sandbox.native`), or its turns run nothing a fence could hold. `fence`: a fence around the CLI where it ran, on this machine or the one it ran on. `supervised`: the CLI ran here, walled in here, and the commands it ran on another machine were fenced there. |
| `backend` | What put the fence up around the CLI, or walled in a supervised CLI here: `landlock`, `bwrap` or `seatbelt`, as `coganchor` said it. Absent where it was not said. |
| `there` | Of a supervised session: what fenced each command it ran on the other machine, each once, in the order first said; `open` where that machine's drawing of the fence held nothing. For sessions that share one server (Codex's app server, Kimi's daemon), what fenced the commands of that server's turns. |
| `limitations` | What the holder leaves within the agent's reach, each `{code, where}`: `where` is `here` (this machine) or `there` (the machine the work is on). See below. |

| `code` | What stays within reach | Listed for |
| --- | --- | --- |
| `local-endpoints` | Endpoints other processes on that machine serve, such as Unix-domain sockets and, on a Mac, its services, where the agent can reach them, short of what the backend keeps out: Seatbelt refuses connections beneath Humanize's machine directory, save the turn's own callback socket, and beneath the ssh control directories named to it; Landlock from ABI 6 keeps out abstract Unix sockets of processes outside the fence; bubblewrap shows only the paths it mounts. | `fence` and `supervised`, on each machine whose fence holds something |
| `host-network` | That machine's network: what listens on its loopback, and under bubblewrap its abstract Unix sockets. | The same, where the network is left on |
| `cli-sandbox` | What the CLI's own sandbox does not hold: the CLI itself, what it starts besides the commands it runs (MCP servers, hooks), and what anything reads. Humanize's exclusions of its own stores do not apply. | `native`, of a CLI that starts a program |

### Events of a call record

A call record holds only `began`, `opened`, `held`, `called`, `returned`, `artifact` and `ended`. Its `began` has `flow`, `task`, `workspace`, `resumable` and `under` (the file name of the calling flow's record). Nested calls write to the called flow's record. Match each `returned` to its `called` by `epic` to reconstruct the call tree.

### Events of a chat record

| `event` | Written when | Keys |
| --- | --- | --- |
| `began` | The chat begins. Always first, and written once. | `task` (the first message), `workspace`, `pid` (as in an epic record), `agents` (one object, whose `agent` is `assistant`), and where they apply `backup`, `prefer`, `permission`, `workdir`, `env`, `title`, `adopted`, `forked`. |
| `set` | The chat's preference, agent, permission, env or title changes, or it is archived or put back. | Any of `prefer`, `agents`, `permission` (here also `workspace-write`), `env`, `title`, `archived` (a boolean). |
| `opened` | As in an epic record. | As in an epic record. |
| `held` | As in an epic record. | As in an epic record. |
| `reopened` | The chat is carried on. | `task`, the message that carried it on, and `pid`, the process carrying it on. |
| `usage` | Just before each `ended`. | As in an epic record. |
| `ended` | The chat folds away. | `how`: `stopped` or `failed`. |
| `backed` | As in an epic record. | As in an epic record. |
| `imported` | The chat is downloaded from a backup. | As in an epic record. |

| Key of `began` | Value |
| --- | --- |
| `prefer` | `native` or `flow`. Only where the chat overrides the preference. |
| `permission` | `read-only` or `danger-full-access`. Absent means `workspace-write`. |
| `workdir` | The absolute path of the worktree the assistant works in. |
| `env` | The env the chat began in, written as `-e` writes one after the role. In place of `workdir`. |
| `title` | The title. Only for a fork and for a chat made from a harness session. |
| `adopted` | `<harness>:<id>`, the harness session the chat was made from. |
| `forked` | The name of the chat this one is a fork of. |

Read `prefer`, `agents`, `permission`, `env`, `title` and `archived` from the last event that sets them, including `began`. Without `title`, the title is the first line of `task`.

### Reading a record

- An absent `ai` reads as `false`. A run is also hers where a conversation's `record` names it ([Ai-chan's files](files.md#ai-chan)).
- A record has ended when an `ended` follows its last `reopened`. An epic record never has `reopened`.
- Every line ends in a newline. A last line without one is what a process was writing as it went: it is no line. An empty line is no line either.
- Every other line is a JSON object, and the first is `began`. A record that breaks either cannot be read: neither what its epic was nor what it spent is known, and the daemon answers `503` with data `{unreadable: true}` for it rather than read part of it.
- Whether a record's run is going is what its lock, `.held` in its directory, says: running while a shared lock on it cannot be taken, stopped once one can. Where the lock cannot be asked, nothing can hold it, and a record that ended is stopped and any other is unknown; where there is no lock, a record that ended or was imported is stopped and any other is unknown. Unknown is never read as ended. A chat is carried on only by a process that holds its lock.
- To append to a record from outside its run, take a shared lock on `.held` without waiting, then an exclusive lock on the record itself. Where the shared lock cannot be taken, as while a run holds the epic, cut nothing: start your line on a line of its own. Where it can be taken, cut off a last line without its newline before you append.
- A record with no `ended` after its last `reopened` whose run is stopped is unfinished.
- What an epic or chat spent is, for each time it was opened, its `usage` where it has one, otherwise its last `spending`: what an epic whose process went had spent as its last turn began or ended. A figure has `cost` exactly where it is all the epic had spent: no turn under way, and every token priced at the price list the epic read when it started. Where it has none, what the epic spent is not known; so is a sum over figures any of which has none, or over the times an epic was opened any of which says no figure.
- `backed` and `imported` may follow the last `ended`.
- Ignore `backup` on `began` and every `backed` before the last `imported`.
- Side questions are never recorded.

## Notices

The daemon raises a notice when an epic or chat changes state. `hmz notice list` and `hmz notice follow` print them: see the [CLI reference](cli.md#hmz-notice). [Notifications](../user/notifications.md) describes how each interface displays them.

### Kinds

| `kind` | Raised when |
| --- | --- |
| `done` | An epic ended done, or a chat finished a turn. |
| `failed` | An epic or a chat failed or crashed, an epic ran out of budget, or an epic was refused after an interface asked to start it. |
| `stopped` | An epic was stopped or forced. |
| `asked` | A flow asked a person a question. |
| `listening` | A flow waits for the next thing a person says. |

A chat never raises `stopped` or `listening`. An epic that runs out of budget raises `failed` here, even though its record says `stopped`.

### Keys

| Key | Value |
| --- | --- |
| `id` | An integer, greater than every id this machine raised before, across restarts of the daemon. |
| `kind` | One of the kinds above. |
| `workspace` | The workspace. |
| `slot` | The host slot that holds the run. |
| `epic` | The epic's name. `""` for a chat. |
| `chat` | The chat's name. `""` for an epic. |
| `flow` | The flow. `chat` for a chat. |
| `task` | The task. |
| `role` | The role a question concerns. Otherwise `""`. |
| `text` | One line: the question, or the last line of why the run ended. May be `""`. |
| `at` | Unix seconds when it was raised. |

### Rules

- The daemon keeps the latest 200 notices. Pass the last `id` you saw to `--after` to resume from there.
- `hmz notice follow` that falls too far behind follows again from the last notice it printed.
- State from before the daemon started is not noticed, and each question is noticed once.
- The daemon does not filter by kind. Each interface chooses which kinds to show.
