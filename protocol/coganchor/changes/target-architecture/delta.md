# Delta: target-architecture, unit coganchor

Every item is marked with the unit of the plan that applies it: "(unit 6)" or "(unit 29)". A unit applies exactly its items and takes them out of this file; the mark itself does not go into the live files. In a pair of blocks, `old` is the text now in the file and `new` is what takes its place.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** (unit 6) The protocols only grow: `info.version` of `openrpc.json` goes from `2.6.0` to `2.7.0` and that of `control.openrpc.json` from `3.7.0` to `3.8.0`, and a client that uses none of the new methods, parameters and `--home` keys changes nothing in its calls. It has to expect three things: `flows.stop` answers only once the flow's processes are gone or 5 seconds have passed since they were killed, its result may hold `left`, and a turn that is given up or whose session closes also ends what its program started in other sessions. (unit 29) A virtual home with a non-empty `merges` is refused: say with `own`, `copies` and `files` what the merger did. Paths of a CLI's own state are no longer known to the cog: name each with `--local-path`. `info.version` keeps its major version, so that a client of the same major version still gets past `session.hello`.

## Inbound Contract Diff

### protocol/coganchor/openrpc.json

#### Methods
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `Conflict` of `homes.close` -->

| Method | Direction | Params | Result | Errors |
| :--- | :--- | :--- | :--- | :--- |
| `turns.hold` (ADDED, after `turns.resize`) (unit 6) | client to controller | `turn`: Handle, required; `held`: boolean, required | name `hold`, `{}`, no other member | InvalidRequest, InvalidParams, InternalError, Cancelled, TooLarge, NotFound |
| `homes.open` (ADDED, after `callbacks.close`) (unit 6) | client to controller | none | name `open`, `{home: Handle, at: string}` | InvalidRequest, InvalidParams, InternalError, Cancelled |
| `homes.close` (ADDED, after `homes.open`) (unit 6) | client to controller | `home`: Handle, required | name `close`, `{}`, no other member | InvalidRequest, InvalidParams, InternalError, Cancelled, NotFound, Conflict |
| `turns.start` (MODIFIED) (unit 6) | client to controller | adds `home`: object, optional, after `fence` | unchanged | unchanged |
| `turns.signal` (MODIFIED) (unit 6) | client to controller | adds `tree`: boolean, optional, default false, after `sig` | unchanged | unchanged |
| `flows.start` (MODIFIED) (unit 6) | client to controller | `target`: string, required, in place of a reference to a schema that is not there | unchanged | `Refused` in place of `BadRequest`, a reference to an error that is not there |
| `flows.stop` (MODIFIED) (unit 6) | client to controller | unchanged | name `stopped`, `{left?: integer >= 1}`, other members allowed | unchanged |

- `info.version`: `2.6.0` becomes `2.7.0`. (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->
- `info.description` (unit 6)

```old
every turn, anchor handle, callbacks handle,
```

```new
every turn, flow, anchor handle, callbacks handle, home,
```

#### `turns.hold`, ADDED (unit 6)

```json
{
  "name": "turns.hold",
  "summary": "Stop, or resume, reading what a turn's program writes.",
  "paramStructure": "by-name",
  "params": [
    {"name": "turn", "required": true, "schema": {"$ref": "#/components/schemas/Handle"}},
    {"name": "held", "required": true, "schema": {"type": "boolean"}}
  ],
  "result": {
    "name": "hold",
    "schema": {"type": "object", "required": [], "properties": {}, "additionalProperties": false}
  },
  "errors": [
    {"$ref": "#/components/errors/InvalidRequest"},
    {"$ref": "#/components/errors/InvalidParams"},
    {"$ref": "#/components/errors/InternalError"},
    {"$ref": "#/components/errors/Cancelled"},
    {"$ref": "#/components/errors/TooLarge"},
    {"$ref": "#/components/errors/NotFound"}
  ],
  "description": "`held` true stops reading what the turn's program writes, so that it blocks once its pipe or terminal is full, until `held` false; answered once no more `turns.output` of the turn follows. `turns.exited` waits for `held` false. A turn already so is left as it is. Answered `{}` whether or not the program still runs; an unknown `turn` is 404 `There is no turn <turn>.`"
}
```

#### `homes.open`, ADDED (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "of this machine", and "As the session ends, its turns are ended first and then each of its homes is closed as `homes.close` does." -->

```json
{
  "name": "homes.open",
  "summary": "Open a home handle: a directory that turns build one virtual home in.",
  "paramStructure": "by-name",
  "params": [],
  "result": {
    "name": "open",
    "schema": {
      "type": "object",
      "required": ["home", "at"],
      "properties": {
        "home": {"$ref": "#/components/schemas/Handle"},
        "at": {"type": "string", "pattern": "^/"}
      },
      "additionalProperties": true
    }
  },
  "errors": [
    {"$ref": "#/components/errors/InvalidRequest"},
    {"$ref": "#/components/errors/InvalidParams"},
    {"$ref": "#/components/errors/InternalError"},
    {"$ref": "#/components/errors/Cancelled"}
  ],
  "description": "Answers a handle, the session's until `homes.close` or the session's end, and `at`, a directory of this machine for the key `at` of a turn's virtual home (coganchor.1, *--home*): the home is built there for the first turn that names it, and is the same for each later one. As the session ends, its turns are ended first and then each of its homes is closed as `homes.close` does."
}
```

#### `homes.close`, ADDED (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the error `Conflict`, "and is answered once it is", and "one where a turn still runs is 409 `The turn <turn> still runs.`, and that home stays." -->

```json
{
  "name": "homes.close",
  "summary": "End a home handle.",
  "paramStructure": "by-name",
  "params": [
    {"name": "home", "required": true, "schema": {"$ref": "#/components/schemas/Handle"}}
  ],
  "result": {
    "name": "close",
    "schema": {"type": "object", "required": [], "properties": {}, "additionalProperties": false}
  },
  "errors": [
    {"$ref": "#/components/errors/InvalidRequest"},
    {"$ref": "#/components/errors/InvalidParams"},
    {"$ref": "#/components/errors/InternalError"},
    {"$ref": "#/components/errors/Cancelled"},
    {"$ref": "#/components/errors/NotFound"},
    {"$ref": "#/components/errors/Conflict"}
  ],
  "description": "Has the home built at the handle's `at` written back and removed, and is answered once it is. A handle that is not this session's is 404 `There is no home <home>.`; one where a turn still runs is 409 `The turn <turn> still runs.`, and that home stays."
}
```

#### `turns.start`, MODIFIED (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "Refused with -32602 beside a non-empty `cog`, whose `home` says it." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "a file `cred` answers is copied into it from, and written back to, what answers it." -->

New parameter, after `fence`:

```json
{
  "name": "home",
  "required": false,
  "schema": {"type": "object"},
  "description": "Without `cog`: the turn option `home` (coganchor.1, *--home*), as an object. Refused with -32602 beside a non-empty `cog`, whose `home` says it."
}
```

In `description`:

```old
Without, the turn is a plain one on this machine's cog, and `cred` and `fence` are as `procs.run`.
```

```new
Without, the turn is a plain one on this machine's cog, `cred` and `fence` are as `procs.run`, and `home` is built for the program and taken away as the turn ends or, where it holds `at`, as `homes.close` is called or the session ends; a file `cred` answers is copied into it from, and written back to, what answers it.
```

#### `turns.start`, where `home` holds `at` (unit 6)

- Appended to `description`: `` Where the turn's virtual home holds `at`: a directory `homes.open` did not answer to this session, or one closed since, is 404 `There is no home at <at>.`; one where a turn still runs is 409 `The turn <turn> still runs.`; and a turn whose program runs on another machine takes no `at` and is refused with 400.`` (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->

#### `turns.signal`, MODIFIED (unit 6)

New parameter, after `sig`:

```json
{
  "name": "tree",
  "required": false,
  "schema": {"type": "boolean", "default": false}
}
```

In `description`:

```old
Sends `sig` to the turn's program.
```

```new
Sends `sig` to the turn's program or, with `tree` true, to it, its process group and every process that descends from it or whose environment holds the turn's `HMZ_CALLBACK`, whatever session they are in.
```

#### `flows.start`, MODIFIED (unit 6)

- The schema of `target`: `{"$ref": "#/components/schemas/Target"}` becomes `{"type": "string"}`. (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->
- In `errors`: `{"$ref": "#/components/errors/BadRequest"}` becomes `{"$ref": "#/components/errors/Refused"}`. (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->
- Appended to `description`: `` `env`, where given, is the whole environment of the worker but for `HMZ_FLOW_CALLBACK`; otherwise it is the node's. A `fence` of `{}` holds nothing. `target` may be `local`.`` (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: "`env`, where given, is the whole environment of the worker but for `HMZ_FLOW_CALLBACK`; otherwise it is the node's. A `fence` of `{}` holds nothing." -->

#### `flows.stop`, MODIFIED (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "A flow whose `flows.exited` was sent is 404." -->

New `description`:

```text
Kills the worker, its process group and, within its session, what descends from it or holds its `HMZ_FLOW_CALLBACK`; takes away its callback socket and its grants; sends the rest of `flows.output`, then `flows.exited`; and then answers. `left`: how many of those processes were still there 5 seconds after they were killed, absent where none was. A flow whose `flows.exited` was sent is 404.
```

The schema of `result`:

```json
{
  "type": "object",
  "required": [],
  "properties": {"left": {"type": "integer", "minimum": 1}},
  "additionalProperties": true
}
```

### protocol/coganchor/control.openrpc.json
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the row `home.close` -->

| Method | Direction | Params | Result | Errors |
| :--- | :--- | :--- | :--- | :--- |
| `turn.hold` (ADDED, after `turn.resize`) (unit 6) | controller to cog | `turn`: TurnName, required; `held`: boolean, required | name `ok`, object | InvalidRequest, InvalidParams, InternalError |
| `turn.signal` (MODIFIED) (unit 6) | controller to cog | adds `tree`: boolean, optional, default false, after `sig` | unchanged | unchanged |
| `turn.stop` (MODIFIED) (unit 6) | controller to cog | unchanged | unchanged | unchanged |
| `home.close` (ADDED, after `turn.stop`) (unit 6) | controller to cog | `at`: string `^/`, required | name `ok`, object | InvalidRequest, InvalidParams, InternalError |
| `flow.stop` (MODIFIED) (unit 6) | controller to node | unchanged | name `ok`, `{left?: integer >= 1}` | unchanged |

- `info.version`: `3.7.0` becomes `3.8.0`. (unit 6)
  <!-- beyond the plan; approved with pull request 1827 -->
- `TurnOptions` and `node.proto` do not change.

#### `turn.hold`, ADDED (unit 6)

```json
{
  "name": "turn.hold",
  "summary": "Stop, or resume, reading what the program of `turn` writes.",
  "description": "`held` true stops reading, so that the program blocks once its pipe or terminal is full; answered after the last `turn.output` before that. `turn.exited` waits for `held` false. Answered `{}` whether or not it runs.",
  "paramStructure": "by-name",
  "params": [
    {"name": "turn", "required": true, "schema": {"$ref": "#/components/schemas/TurnName"}},
    {"name": "held", "required": true, "schema": {"type": "boolean"}}
  ],
  "result": {"name": "ok", "schema": {"type": "object"}},
  "errors": [
    {"$ref": "#/components/errors/InvalidRequest"},
    {"$ref": "#/components/errors/InvalidParams"},
    {"$ref": "#/components/errors/InternalError"}
  ]
}
```

#### `turn.signal`, MODIFIED (unit 6)

New parameter, after `sig`: `{"name": "tree", "required": false, "schema": {"type": "boolean", "default": false}}`. New `description`:

```text
With `tree` true, `sig` goes to the program, its process group and every process that descends from it or whose environment holds the turn's `HMZ_CALLBACK`, whatever session they are in.
```

#### `turn.stop`, MODIFIED (unit 6)

In `description`:

```old
a program forked on the cog's machine is killed, now or as soon as it is forked;
```

```new
a program forked on the cog's machine is killed, now or as soon as it is forked, with every process `turn.signal` with `tree` true reaches;
```

#### `home.close`, ADDED (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

```json
{
  "name": "home.close",
  "summary": "On a cog, give back the virtual home that turns of this channel built at `at`, and remove it.",
  "description": "Writes the home back, a file only where the fence of every turn that ran with it lets it be written, and then removes the directory `at`. The controller calls it once no turn runs there. The end of the channel does the same, once its turns have ended. Answered `{}` once that is done, whether or not a home was built there.",
  "paramStructure": "by-name",
  "params": [
    {"name": "at", "required": true, "schema": {"type": "string", "pattern": "^/"}}
  ],
  "result": {"name": "ok", "schema": {"type": "object"}},
  "errors": [
    {"$ref": "#/components/errors/InvalidRequest"},
    {"$ref": "#/components/errors/InvalidParams"},
    {"$ref": "#/components/errors/InternalError"}
  ]
}
```

#### `flow.stop`, MODIFIED (unit 6)

New `description`:

```text
Answered after the flow's last `flow.output` and its `flow.exited`. What is killed, and `left`, are as `flows.stop` of openrpc.json says.
```

The schema of `result`: `{"type": "object", "properties": {"left": {"type": "integer", "minimum": 1}}}`.

### protocol/coganchor/coganchor.1.scd

#### `--home`, the keys (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "It is on the controller's machine and holds one turn at a time: a turn is refused while another runs there, and so is one whose program runs on another machine." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "*own*, *copies*, *scoped* and *files* are refused under *--native*." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "A home that cannot be built ends the turn with status 1 before the program runs." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "A path with *\** matches only directories that are no symbolic link."; and "a path of *made* with a */*, in a directory of *own*, is made in the user's where missing and then linked." -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "with the mode of the copy it replaces or else 0600" -->

The entry goes on with ` For a supervised turn it is built in a`, which the next item replaces.

```old
	The program's virtual config home: an object with exactly the string keys
	*variable*, *default*, *lodges*, *secures*, *flag*, *keeps*, the
	string-list keys *rewrites*, *private*, *made*, *kept*, the pair-list keys
	*outside*, *skills*, *merges* and the triple-list key *records*; the
	first seven are required.
```

```new
	The program's virtual config home: an object with the string keys
	*variable*, *default*, *lodges*, *secures*, *flag*, *keeps*, *at*, the
	string-list keys *rewrites*, *private*, *made*, *kept*, *copies*, the
	pair-list keys *outside*, *skills*, *own*, *scoped*, *files*, *merges* and
	the triple-list key *records*. *flag*, *keeps*, *at*, *own*, *copies*,
	*scoped*, *files*, *merges* and *records* may be left out, and are then
	empty.
	*at*: a directory *homes.open* (_openrpc.json_) answered. The home is
	built there for the first turn that names it, is the same for each later
	one, and is taken away as *homes.close* is called or the session ends;
	any other home is taken away as its turn ends. It is on the controller's
	machine and holds one turn at a time: a turn is refused while another
	runs there, and so is one whose program runs on another machine.
	A path in *own*, *copies* and *files* is relative to the home, without
	*..*; in *own* and *copies*, *\** matches any run of characters within one
	name. The directory a path is in is the home itself or one *own* names;
	for *files* it may also be one that *copies* brings, or one that neither
	home has, which is made. A home that breaks this, or that names one path
	in both *own* and *copies*, is refused; one with a path of *files* in a
	directory of the user's that *own* does not name cannot be built.
	*own*: pairs of a path and *back* or an empty string; only what is
	beneath a path with *back* is written back. Each path is a directory made
	the home's own, holding a link to every entry of the user's directory
	that no other key names, and empty where the user has none. A path with
	*\** matches only directories that are no symbolic link. *copies*: files
	and directories copied in, with their modes and times, in place of a
	link; a symbolic link beneath one is copied as a link, and what the
	program may not read is left out. A path of *private* with a */* is
	neither linked nor copied there, and a path of *made* with a */*, in a
	directory of *own*, is made in the user's where missing and then linked.
	*files*: each a path and its bytes in base64, written last, with the mode
	of the copy it replaces or else 0600. *scoped*: each a name directly in
	the home and an absolute directory, made where missing, that the name is
	a link to. What the program made or changed beneath a path of *own* with
	*back* is written back as the home is taken away, unless what is there is
	newer; what *files* gave or *copies* brought never is.
	A home that cannot be built ends the turn with status 1 before the
	program runs. *own*, *copies*, *scoped* and *files* are refused under
	*--native*.
```

#### `--home`, where it is built (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "each path judged where its links lead and then reached through none" -->

```old
For a supervised turn it is built in a
	directory of its own in _machine_*/homes* (see FILES), outside any fence,
	so a supervised turn takes *--home* or *--fence*, never both. Under
```

```new
For a plain or a supervised turn it is built in a
	directory of its own in _machine_*/homes* (see FILES), or in the one *at*
	names, which the turn's *--fence* lets the program read and write and no
	other fence does. What is copied in is only what that fence lets the
	program read, and what is written back only where it lets it write, each
	path judged where its links lead and then reached through none. Under
```

#### `--plain` under "turn options" (unit 6)

The mode `cog --plain` keeps its list.

```old
	A plain turn (see *cog* above); takes only *--fence*, *--sandbox*,
	*--map*, *--redirect* and *--stage*. Any other turn option is refused.
```

```new
	A plain turn (see *cog* above); takes only *--fence*, *--sandbox*,
	*--map*, *--redirect*, *--stage* and *--home*. Any other turn option is
	refused.
```

#### FILES, `_machine_*/homes/hmz.*_XXXXXXXX_*/*` (unit 6)

```old
	The directory a supervised turn's *--home* is built in, mode 0700, held
	with an exclusive flock(2) while the turn runs and removed with it. One
	left unlocked by a turn that was killed is removed as a later one is made.
```

```new
	The directory a plain or supervised turn's *--home* is built in, mode
	0700, held with an exclusive flock(2) while the turn runs and removed with
	it, or, where *homes.open* answered it, until *homes.close* is called or
	the session ends. One left unlocked by a turn that was killed is removed
	as a later one is made.
```

#### `--home` without `merges` (unit 29)

In the text that unit 6 wrote:

- `*own*, *scoped*, *files*, *merges* and` becomes `*own*, *scoped*, *files* and`. (unit 29)
- `*scoped*, *files*, *merges* and *records* may be left out,` becomes `*scoped*, *files* and *records* may be left out,`. (unit 29)
- Appended to the entry: `A non-empty *merges*, of an earlier release, is refused.` (unit 29)

#### DESCRIPTION, a turn with a target (unit 29)

What a CLI keeps as its state is named by `--local-path` from then on.

```old
Paths the agent names inside the workspace are
	answered from the target through a mirror directory; paths outside it,
	*--local-path* paths and the harness's own state are answered locally.
```

```new
Paths the agent names inside the workspace are
	answered from the target through a mirror directory; paths outside it and
	*--local-path* paths are answered locally.
```

## Outbound Effects Diff

`protocol/coganchor/effects.yaml`. Every line is given whole.

### The comment at the top (unit 6)

After `# {harness:linked-dir} the directory that file is in.`, two lines:

```new
# {home:made} and {home:scoped} are what `--home` names under those keys: a path under the
# harness's real home, and an absolute directory.
```

### `filesystem.read` (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

Before the line of `/proc/*/environ`:

```new
    - /proc/  # Linux: the process table, listed as a flow is stopped, and as a turn is ended
```

```old
    - /proc/*/environ  # `internal tools|hook|cli`, Linux: HMZ_CALLBACK of the nearest process above that has it
    - /proc/*/stat  # the same: each process's parent
```

```new
    - /proc/*/environ  # `internal tools|hook|cli`, Linux: HMZ_CALLBACK of the nearest process above that has it; and as a flow is stopped, whether HMZ_FLOW_CALLBACK of a process in the worker's session is that worker's; and as a turn is ended, the same of its processes
    - /proc/*/stat  # the same: each process's parent; and as a flow is stopped, its group, session, state and start; and as a turn is ended, the same of its processes
```

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/  # listed as a supervised turn's virtual home is made, for the directories of homes a killed turn left behind
```

```new
    - ${XDG_RUNTIME_DIR}/hmz/homes/  # listed as a plain or supervised turn's virtual home is made, for the directories of homes a killed turn left behind
```

```old
    - "{harness:home}/**"  # as a virtual home is made: what it is made of, and its databases, for paths of a home whose turn was killed; as its turn ends: whether each file its links led to is still older than what the harness wrote in its place
```

```new
    - "{harness:home}/**"  # as a virtual home is made: what it is made of, and its databases, for paths of a home whose turn was killed; as its turn ends: whether each file its links led to is still older than what the harness wrote in its place; what `--home`'s own and copies name is listed and read, as far as the program's fence lets it be
```

### `filesystem.write` and `filesystem.create` (unit 6)

The same line in both lists:

```old
    - "{harness:home}/**"  # within the agent's fence. As a virtual home is made: the directories its sessions are kept in, where missing, and its databases, the paths of a home whose turn was killed corrected in them. As its turn ends: a file the harness wrote in place of a link, put back where that link led, renamed over what is there unless that is newer; and its databases, the paths of this virtual home corrected in them
```

```new
    - "{harness:home}/**"  # within the agent's fence. As a virtual home is made: the directories its sessions are kept in, where missing, and its databases, the paths of a home whose turn was killed corrected in them. As its turn ends: a file the harness wrote in place of a link, put back where that link led, renamed over what is there unless that is newer; and its databases, the paths of this virtual home corrected in them; and as the home is taken away: each file made or changed beneath a path of `--home`'s own with back, unless what is there is newer
```

### `filesystem.create` (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/  # where a supervised turn's virtual home (`--home`) is built, mode 0700
```

```new
    - ${XDG_RUNTIME_DIR}/hmz/homes/  # where a plain or supervised turn's virtual home (`--home`) is built, mode 0700
```

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/**  # a directory of its own for it, locked while the turn runs, and the home in it
```

```new
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/**  # a directory of its own for it, locked while the turn runs or, where `homes.open` answered it, until it is closed, and the home in it
```

After the line of `{harness:home}/v2/sqlite/`:

```new
    - "{harness:home}/{home:made}/"  # the same: a directory `--home`'s made names, where missing in the harness's real home or where its sessions are kept
    - "{home:scoped}/"  # a directory `--home`'s scoped names, with each missing directory above it
```

### `filesystem.delete` (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/  # a supervised turn's virtual home and its directory, as the turn ends, or as a later one finds it left unlocked
```

```new
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/  # a plain or supervised turn's virtual home and its directory, as the turn ends or, where `homes.open` answered it, as it is closed, or as a later one finds it left unlocked
```

Before the line `    - "{arg:tell}/*"  # that file, as the turn ends`:

```new
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/**  # in a virtual home being built: a link or a copy that `--home`'s own, copies or files takes the place of
    - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/**
```

### `subprocess.ipc` (unit 6)

```old
    - "signal://{client:sig}"  # `turn.signal`, to a turn's program or its process group
```

```new
    - "signal://{client:sig}"  # `turn.signal`, to a turn's program or its process group, or, with `tree`, every process of the turn
```

```old
    - signal://SIGKILL  # to a turn's program and its process group as it is stopped (`turn.stop`) or its channel ends, what a plain turn left behind in its group, and the process group of the bubblewrap probing whether it holds a fence, once that bubblewrap has ended
```

```new
    - signal://SIGKILL  # to a turn's program and its process group as it is stopped (`turn.stop`) or its channel ends, what a plain turn left behind in its group, and the process group of the bubblewrap probing whether it holds a fence, once that bubblewrap has ended; and to a flow worker, its process group and what it started in its session, as it is stopped (`flow.stop`) or its channel ends; and as a turn is ended, the same of its processes
    - signal://SIGSTOP  # just before that, to the same: so that none starts another meanwhile
```

### `system.hardware` (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: `sysctl:kern.proc.all` -->

```old
    - sysctl:kern.procargs2  # `internal tools|hook|cli`, macOS: the environment of a process above it
```

```new
    - sysctl:kern.procargs2  # macOS: the environment of a process above it (`internal tools|hook|cli`), or of one in a stopped flow worker's session; and as a turn is ended, the same of its processes
    - sysctl:kern.proc.all  # macOS: the process table, as a flow is stopped, and as a turn is ended
```

### What the mergers did (unit 29)

Out of `filesystem.create` (unit 29):

```old
    - "{harness:home}/v2/sqlite/"  # the same: where its databases are, made where the home's v2 link led -- the harness's real home, or where its sessions are kept -- before that link is replaced
```

Out of `filesystem.delete` (unit 29):

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2  # a virtual home of MiniMax Code's: the link to the real home's runtime state, replaced by a directory of the home's own
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2/migration/migration.lock*  # the same: a migration lock copied in with the migrations
    - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2
    - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2/migration/migration.lock*
```

## ADDED Requirements

<!-- They go after REQ-COGANCHOR-015, before `## Invariants`, in the order of their numbers. -->

### Requirement: REQ-COGANCHOR-017 Output of a held turn (unit 6)

WHEN `turns.hold` with `held` true is answered for a turn, `coganchor controller` SHALL send no `turns.output` of that turn until `turns.hold` is called for it with `held` false.

#### Scenario: A held turn
- **GIVEN** a turn whose program writes without end
- **WHEN** a client calls `turns.hold` with `held` true and has its answer
- **THEN** no `turns.output` of that turn follows the answer

#### Scenario: Another turn on the same channel
- **GIVEN** two turns of one cog, one of them held
- **WHEN** the program of the other writes a line
- **THEN** that line comes as `turns.output`

#### Scenario: Held twice
- **GIVEN** a held turn
- **WHEN** a client calls `turns.hold` with `held` true again, and then once with `held` false
- **THEN** the turn is held no more

#### Scenario: A turn nobody has
- **GIVEN** a session without the turn that is named
- **WHEN** a client calls `turns.hold`
- **THEN** it is answered with error `404` `There is no turn <turn>.`

### Requirement: REQ-COGANCHOR-018 A held turn's program waits (unit 6)

WHILE a turn is held, the cog SHALL read nothing more of what the turn's program writes.

#### Scenario: A program that writes more than its pipe holds
- **GIVEN** a held turn whose program is to write 8388608 bytes to its standard output and then make a file
- **WHEN** 2 seconds have passed
- **THEN** that file is not there

#### Scenario: Input for a held turn
- **GIVEN** a held turn whose program reads its standard input
- **WHEN** a client calls `turns.stdin`
- **THEN** the program reads those bytes

### Requirement: REQ-COGANCHOR-019 A turn let go (unit 6)

WHEN `turns.hold` with `held` false is called for a held turn, `coganchor controller` SHALL send every byte the program wrote while the turn was held, in the order written.

#### Scenario: Nothing is lost
- **GIVEN** a held turn whose program writes 8388608 bytes and ends
- **WHEN** a client lets the turn go
- **THEN** the `data` of its `turns.output`, joined, is those 8388608 bytes

### Requirement: REQ-COGANCHOR-020 End of a held turn (unit 6)

WHILE a turn is held, `coganchor controller` SHALL withhold its `turns.exited`.

#### Scenario: A program that ends while its turn is held
- **GIVEN** a held turn whose program writes a line and exits with status 3
- **WHEN** a client lets the turn go
- **THEN** that line comes as `turns.output`, and then `turns.exited` with `exit_code` 3

#### Scenario: A session that closes
- **GIVEN** a held turn whose program runs
- **WHEN** the session of the turn closes
- **THEN** the program is killed as that of any turn is

### Requirement: REQ-COGANCHOR-021 A virtual home beside a fence (unit 6)

WHEN a turn whose program runs on its cog's machine is given both a virtual home and a fence, the cog SHALL build the home and let the program read and write that home inside the fence.

#### Scenario: A plain turn with both
- **GIVEN** `turns.start` without `cog`, with `home` and a `fence` that is not open
- **WHEN** the program writes a file into the directory the home's variable names
- **THEN** the write succeeds, and the directory is one in `homes` of the machine directory

#### Scenario: Work on another machine
- **GIVEN** `turns.start` whose `cog` has a `target` on another machine, `harness` `local`, `home` and `fence`
- **WHEN** the turn starts
- **THEN** the program runs held to that fence, with that home

#### Scenario: The home of another turn
- **GIVEN** two turns at once, each with a home and a fence
- **WHEN** the program of one lists the home of the other
- **THEN** the listing fails

#### Scenario: Said twice
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** `turns.start` with a non-empty `cog` and with `home`
- **WHEN** the call arrives
- **THEN** it is refused with `-32602`

### Requirement: REQ-COGANCHOR-022 What a fence keeps out of a virtual home (unit 6)

IF the fence of a turn keeps its program from reading a file of the user's that its virtual home would copy, THEN the cog SHALL leave that file out of the home.

#### Scenario: A link to a file the program may not read
- **GIVEN** a file of `rewrites` that is a symbolic link to a file the fence does not let the program read
- **WHEN** the home is built
- **THEN** the home holds no copy of it, and the turn runs

### Requirement: REQ-COGANCHOR-023 What a fence keeps from being written back (unit 6)

IF the fence of a turn keeps its program from writing where a file of its virtual home would be written back, THEN the cog SHALL leave what is there unchanged.

#### Scenario: A home the program may only read
- **GIVEN** a fence that lets the program read the user's own home of the CLI and not write it
- **WHEN** the program replaces a link of its virtual home by a file, and ends
- **THEN** the user's file has the bytes it had

### Requirement: REQ-COGANCHOR-024 Files given to a virtual home (unit 6)

WHEN a virtual home names `files`, the cog SHALL write each into the home before the program starts, over a copy of the same path.

#### Scenario: A file over a copy
- **GIVEN** a home whose `rewrites` and `files` both name `settings.json`
- **WHEN** the program reads it
- **THEN** it reads the bytes `files` gives

#### Scenario: The user's own file
- **GIVEN** a home whose `files` names `settings.json`
- **WHEN** the program changes that file and ends
- **THEN** `settings.json` of the user's own home has the bytes it had

#### Scenario: A file beneath a link
- **GIVEN** a home whose `files` names `agents/a.md`, `agents` being a directory of the user's that `own` does not name
- **WHEN** the turn is started
- **THEN** the program does not run, the turn ends with `exit_code` 1, and nothing is written in the user's `agents`

### Requirement: REQ-COGANCHOR-025 Directories a virtual home has of its own (unit 6)

WHEN a virtual home names a directory in `own`, the cog SHALL make it a directory of the home holding a link to each entry of the user's directory that `files`, `own`, `copies` and `private` do not name.

#### Scenario: A file beside the user's
- **GIVEN** a user's `rules` holding `mine.rules`, and a home with `own` `[["rules", ""]]` and a file `rules/hmz.rules`
- **WHEN** the program lists `rules` of its home
- **THEN** it finds `mine.rules`, a link to the user's, and `hmz.rules`, and the user's `rules` holds `mine.rules` alone

#### Scenario: Nothing of the user's there
- **GIVEN** a user without `rules`, and a home with `own` `[["rules", ""]]`
- **WHEN** the home is built
- **THEN** `rules` of it is an empty directory

#### Scenario: A pattern
- **GIVEN** a user's `s` holding directories `a` and `b` and a symbolic link `c` to a directory, and a home with `own` `[["s", ""], ["s/*", ""]]`
- **WHEN** the home is built
- **THEN** `s/a` and `s/b` of it are directories of its own, and `s/c` is not

#### Scenario: A directory the program may not read
- **GIVEN** a fence that keeps the program from reading a directory `own` names without `*`
- **WHEN** the turn is started
- **THEN** the program does not run, and the turn ends with `exit_code` 1

### Requirement: REQ-COGANCHOR-026 Copies in a virtual home (unit 6)

WHEN a virtual home names a path in `copies`, the cog SHALL put there a copy of the user's file or directory in place of a link to it.

#### Scenario: One session among many
- **GIVEN** a user's `s` holding directories `one` and `two`, and a home with `own` `[["s", ""]]` and `copies` `["s/one"]`
- **WHEN** the home is built
- **THEN** `s/one` of it is a directory with the files of the user's, and `s/two` a link

#### Scenario: A file left out
- **GIVEN** a home with `own` `[["v", ""]]`, `copies` `["v/m"]` and `private` `["v/m/lock"]`, and a user's `v/m` holding `lock` and `log`
- **WHEN** the home is built
- **THEN** `v/m` of it holds `log` and no `lock`

#### Scenario: Nothing to copy
- **GIVEN** a path of `copies` that the user's home does not have
- **WHEN** the home is built
- **THEN** the home has nothing there, and the program runs

### Requirement: REQ-COGANCHOR-027 What is written back out of own directories and copies (unit 6)

WHEN a virtual home is taken away, the cog SHALL write each file made or changed beneath a path of `own` whose `back` is set, other than what `files` gave or `copies` brought, back to where the user's home has it, unless what is there is newer.

#### Scenario: A session carried on
- **GIVEN** a home with `own` `[["s", "back"], ["s/one", "back"]]`
- **WHEN** the program appends to a file in `s/one` and ends
- **THEN** the user's file has the appended bytes by the time `turns.exited` is sent

#### Scenario: Changed meanwhile
- **GIVEN** a file beneath such an `own` that the program changed
- **WHEN** the user's own is changed after that, and then the program ends
- **THEN** the user's own is as the user left it

#### Scenario: A directory without back
- **GIVEN** a home with `own` `[["s", ""]]`
- **WHEN** the program makes a file in `s` and ends
- **THEN** the user's `s` does not hold it

#### Scenario: A copy the program changed
- **GIVEN** a home with `own` `[["s", "back"]]` and `copies` `["s/one"]`
- **WHEN** the program changes a file in `s/one` and ends
- **THEN** the user's own is unchanged

#### Scenario: A path that is only rewritten
- **GIVEN** a file `rewrites` names, and neither `own` nor `copies`
- **WHEN** the program changes it and ends
- **THEN** the user's own is unchanged

### Requirement: REQ-COGANCHOR-028 No merger by name (unit 29)

IF a virtual home holds a non-empty `merges`, THEN the cog SHALL refuse the turn with error `400` that names `merges`.

#### Scenario: A home written for an earlier release
- **GIVEN** a home whose `merges` holds one pair
- **WHEN** a client calls `turns.start` with it
- **THEN** it is refused with `400`, and no program runs

### Requirement: REQ-COGANCHOR-029 Processes of a stopped flow (unit 6)

WHEN `flows.stop` is called, the node SHALL kill the worker, every process of its process group and, within its session, every process that descends from it or whose environment holds its `HMZ_FLOW_CALLBACK`, before the call is answered.

#### Scenario: A command in a process group of its own
- **GIVEN** a worker that started a program in another process group of the same session
- **WHEN** `flows.stop` is answered
- **THEN** neither the worker nor that program runs

#### Scenario: A program in a session of its own
- **GIVEN** a worker that started a program in a new session
- **WHEN** `flows.stop` is answered
- **THEN** that program still runs

### Requirement: REQ-COGANCHOR-030 Output of a stopped flow (unit 6)

WHEN `flows.stop` is called, `coganchor controller` SHALL answer it only after every `flows.output` of what the worker wrote and then `flows.exited` were sent.

#### Scenario: A last line
- **GIVEN** a worker that wrote a line just before it is stopped
- **WHEN** a client calls `flows.stop`
- **THEN** it gets that line as `flows.output`, then `flows.exited`, then the answer, and nothing more of that flow

#### Scenario: Stopped once it was over
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a flow whose `flows.exited` was sent
- **WHEN** a client calls `flows.stop` for it
- **THEN** it is answered with error `404`

### Requirement: REQ-COGANCHOR-031 A flow whose processes do not go (unit 6)

IF a process of a stopped flow is still there 5 seconds after it was killed, THEN `coganchor controller` SHALL send `flows.exited` and answer `flows.stop` with `left`, the number of such processes.

#### Scenario: A process the system does not let go of
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "no later than 6 seconds" -->
- **GIVEN** a worker that waits in the kernel where no signal ends it
- **WHEN** a client calls `flows.stop`
- **THEN** `flows.exited` is sent, and the call is answered `{"left": 1}` no later than 6 seconds after it was made

### Requirement: REQ-COGANCHOR-032 A worker that ends by itself (unit 6)

WHEN a flow worker ends without `flows.stop`, the node SHALL send `flow.exited` no later than 1 second after it ended, whatever process it left holds its output open.

#### Scenario: A program left behind
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "within 2 seconds" -->
- **GIVEN** a worker that started a program which keeps the worker's standard output open for 60 seconds
- **WHEN** the worker exits with status 0
- **THEN** the client gets what the worker wrote, and `flows.exited` with `exit_code` 0, within 2 seconds

### Requirement: REQ-COGANCHOR-033 Flows of a session that closes (unit 6)

WHEN a session closes, `coganchor controller` SHALL stop every flow it started, as `flows.stop` does.

#### Scenario: A client that is killed
- **GIVEN** a flow worker that runs
- **WHEN** the client that started it is killed with `SIGKILL`
- **THEN** no process of that flow, as REQ-COGANCHOR-029 names them, runs 6 seconds later

### Requirement: REQ-COGANCHOR-034 A virtual home kept between turns (unit 6)

WHERE the `home` of `turns.start` holds `at`, a directory `homes.open` answered, the cog SHALL build the home there for the first such turn, give each later one the same home, and write it back and remove it as `homes.close` is called or the session ends.

#### Scenario: Two programs, one home
- **GIVEN** a directory `homes.open` answered, and a turn with a home at it that wrote `a.json` there and ended
- **WHEN** a second turn with the same `at` starts
- **THEN** its program reads `a.json`, and `homes.close` removes the directory

#### Scenario: A session that ends
- **GIVEN** a directory `homes.open` answered, and a turn with a home at it that ended
- **WHEN** the session that opened it ends without `homes.close`
- **THEN** the directory is removed

#### Scenario: A session that ends during a turn
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a turn that runs with a home at a directory `homes.open` answered, its `own` `[["s", "back"]]`, and a file its program made in `s`
- **WHEN** the session ends
- **THEN** the program is killed, the user's `s` has that file, and the directory is removed

#### Scenario: Closed during a turn
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a turn that runs with a home at a directory `homes.open` answered
- **WHEN** a client calls `homes.close` for it
- **THEN** it is answered with error `409`, the turn goes on, and `homes.close` succeeds once that turn has ended

### Requirement: REQ-COGANCHOR-035 Every process of a turn (unit 6)

WHEN `turns.signal` is called with `tree` true, or a turn is given up or its session closes, the cog SHALL send the signal, `SIGKILL` in the last two cases, to the turn's program, its process group and every process that descends from it or whose environment holds the turn's `HMZ_CALLBACK`, whatever session they are in.

#### Scenario: A child in a session of its own
- **GIVEN** a turn whose program started a child in a new session
- **WHEN** a client calls `turns.signal` with `tree` true and signal 9
- **THEN** neither the program nor that child runs

#### Scenario: A session that closes
- **GIVEN** a turn whose program started a child in a new session
- **WHEN** the session of the turn closes
- **THEN** neither the program nor that child runs

### Requirement: REQ-COGANCHOR-036 A kept home that a turn may not use (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

IF the `at` of a turn's virtual home was not answered to that session by `homes.open`, is closed, has another turn running at it, or is given for a turn whose program runs on another machine, THEN `coganchor controller` SHALL refuse `turns.start` and start nothing.

#### Scenario: A directory nobody answered
- **GIVEN** a directory that `homes.open` did not answer to this session
- **WHEN** a client calls `turns.start` with a home at it
- **THEN** it is answered with error `404`, and nothing is written in that directory

#### Scenario: Two turns at once
- **GIVEN** a turn that runs with a home at a directory `homes.open` answered
- **WHEN** a client calls `turns.start` with a home at the same directory
- **THEN** it is answered with error `409`, and the first turn goes on

#### Scenario: A program on another machine
- **GIVEN** a directory `homes.open` answered, and a harness on another machine
- **WHEN** a client calls `turns.start` with a `cog` whose `home` is at that directory
- **THEN** it is answered with error `400`, and no program runs

### Requirement: REQ-COGANCHOR-037 One fence for a kept home (unit 6)
<!-- beyond the plan; approved with pull request 1827 -->

IF a turn is given a virtual home at a directory `homes.open` answered with another fence than the first turn at it had, THEN `coganchor controller` SHALL refuse `turns.start` with error `409` and start nothing.

#### Scenario: A narrower fence later
- **GIVEN** a home at such a directory that a turn built whose fence lets `/a` be read, and that turn ended
- **WHEN** a client calls `turns.start` with a home at it and a fence that does not let `/a` be read
- **THEN** it is answered with error `409`, and no program runs

## MODIFIED Requirements

### Requirement: REQ-COGANCHOR-012 Controller flow lifecycle and scope grant RPCs (unit 6)

WHEN a daemon session invokes `flows.start`, `flows.stop`, or `flows.grant_scope` on `coganchor controller`, the controller SHALL carry the call out over the control channel of the target's `coganchor node`, the target `local` included, without exposing any network endpoint of `hmz-daemon`.

#### Scenario: Starting and stopping a remote flow worker through controller RPCs
- **GIVEN** a daemon session with an open `callbacks` handle and a reachable target node supporting `--cap flow`
- **WHEN** the daemon calls `flows.start` and subsequently calls `flows.stop` with the returned `flow` handle
- **THEN** `coganchor controller` relays `flow.start` and `flow.stop` over the pooled node control channel, the flow worker is stopped, and `flows.exited` is sent

#### Scenario: A flow worker on this machine
- **GIVEN** a daemon session with an open `callbacks` handle
- **WHEN** the daemon calls `flows.start` with the target `local`, the `fence` `{}` and an `env`
- **THEN** the worker runs on this machine with exactly that `env` and `HMZ_FLOW_CALLBACK`, held to no fence, and its lines come as `flows.callback`

#### Scenario: Stopping an unknown flow handle returns 404
- **GIVEN** an active controller session
- **WHEN** the client calls `flows.stop` with a handle not owned by the session
- **THEN** `coganchor controller` returns JSON-RPC error `404`
