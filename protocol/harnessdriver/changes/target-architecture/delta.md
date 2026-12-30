# Delta: target architecture, harnessdriver

<!-- "(unit N)" names the unit of the approved plan that applies the item. A unit applies exactly
its own items, in the order they stand here, and drops them from this file in the same pull request.
In a diff, a line that begins with "-" goes and one that begins with "+" comes; what stands
before and after it in the file stays. "A driver that says starts" is one whose answer to
driver.hello has `starts` `owner`. -->

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** breaking
- **Migration:** a format 0 harness driver that imports a name removed from `hmz.harnessdrivers.engine` no longer loads (unit 29). Use `Edits` for `Home` and `Virtual`, `Permit` for `Fence`, and `popen` or `run`, which the owner now places, for `anchored` and `elsewhere`. The wire protocol only grows: a driver of protocol 1.1.0 is sent nothing new and works as it did (unit 14).

## Inbound Contract Diff

### `protocol/harnessdriver/openrpc.json`

- `driver.prepare`, `description` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - where `uv` is missing or cannot install them
  + where neither `uv` nor `pip` of the host's Python can install them
  ```

- `info.version` (unit 14)

  ```diff
  - 1.1.0
  + 1.2.0
  ```

- `info.description` (unit 14)

  ```diff
  - The driver starts the CLI itself through the coganchor controller (protocol/coganchor/openrpc.json).
  + A driver whose answer to driver.hello says starts "owner" has its owner start every CLI, by process.start and process.run; one that does not say it starts the CLI itself through the coganchor controller (protocol/coganchor/openrpc.json), as in 1.1.0. What is marked x-since 1.2.0 passes only between an owner and a driver that says it.
  ```

- `driver.hello`, `result.schema.properties`, insert a member that is not required (unit 14)

  ```diff
  + "starts": {
  +   "enum": ["owner"],
  +   "description": "Since 1.2.0: the driver has its owner start every CLI. Absent: it starts them itself, through coganchor.",
  +   "x-since": "1.2.0"
  + }
  ```

- `session.open`, `params`, append (unit 14)

  ```diff
  + {
  +   "name": "runs",
  +   "required": false,
  +   "schema": { "$ref": "#/components/schemas/Runs" },
  +   "description": "Always sent to a driver that says starts, and to no other.",
  +   "x-since": "1.2.0"
  + }
  ```

- `session.move`, `params`, append (unit 14)

  ```diff
  + {
  +   "name": "runs",
  +   "required": false,
  +   "schema": { "$ref": "#/components/schemas/Runs" },
  +   "description": "Always sent to a driver that says starts, and to no other.",
  +   "x-since": "1.2.0"
  + }
  ```

- `session.open`, `params.permission.description` (unit 14)

  ```diff
  - Drawn by the driver into the fence it hands coganchor, or held by the CLI's own sandbox.
  + What the session is held to. Drawn into a fence by whoever starts the CLI, or held by the CLI's own sandbox.
  ```

- `session.move`, `description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + A home built and a process started for the session before stay as they were until they are closed.
  ```

- `session.fence`: add `"deprecated": true`, and to `errors` `{"$ref": "#/components/errors/UnsupportedOperation"}` (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: the error `UnsupportedOperation` -->

- `session.fence`, `description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + For a driver that says no starts; one that says it refuses it UnsupportedOperation, its owner knowing the fence.
  ```

- `session.close`, `description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + The owner then stops what it still runs for the session and removes its homes.
  ```

- `session.record`, `params.holder.description` (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - Null while it cannot be said.
  + Null while it cannot be said, and always from a driver that says starts: its owner knows it.
  ```

- `session.record`, `params.harness.description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + Absent from a driver that says starts.
  ```

- `agent.check`, `params.probe.description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + Always false for a driver that says starts.
  ```

- `agent.check`, `result.schema.properties.prediction.description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + From a driver that says starts, the holder only where the CLI's own sandbox would be it, else null.
  ```

- `components.schemas.Placement.properties.anchor`: add `"deprecated": true` (unit 14)

- `components.schemas.Placement.properties.anchor.description` (unit 14)

  ```diff
  - Null for this machine.
  + Null for this machine. Deprecated: for a driver that says no starts; runs says what any other needs of it.
  ```

- `components.schemas.Agent.properties.fence_backend`: add `"deprecated": true` (unit 14)

- `components.schemas.Agent.properties.fence_backend.description`, append after a space (unit 14)

  ```diff
  + For a driver that says no starts.
  ```

- `x-notifications`, `turn.process`, `description`, append after a space (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + Never sent by a driver that says starts.
  ```

- `components.schemas.Plugin.properties.object.description` (unit 17)

  ```diff
  - as hmz.toml says it: a module under root, or for one of Humanize's own drivers a module of hmz named whole. Sent for format 0 alone.
  + as hmz.toml says it: a module under root. Sent for format 0 alone.
  ```

### `protocol/harnessdriver/openrpc.json`: new schemas and methods (unit 14)

Each schema below is a closed object (`additionalProperties` false) of `components.schemas` with `x-since` `1.2.0`. A field that is required is so marked under "Req.".

`Runs`: "Where and how the owner runs the session's CLI." The owner removes `given`, `unpacked` and `skills` with the session.

| Field | Type | Req. | Meaning |
| :--- | :--- | :--- | :--- |
| `where` | enum `here`, `there`, `apart` | yes | this machine; the machine of the work; a third one |
| `cwd` | string | yes | the directory the CLI works in, as its machine names it, a mirror included |
| `home` | string or null | yes | the CLI's own home on that machine; null where it has none |
| `kept` | string `^/` or null | yes | the directory of this machine the conversation's files are in; null where the CLI keeps none |
| `given` | string `^/` or null | yes | a directory of this machine the driver writes and the CLI only reads; null unless `where` is `here` |
| `unpacked` | string or null | yes | a directory on the CLI's machine, of the session's own, that the CLI may write |
| `skills` | string or null | yes | a directory on the CLI's machine holding `<name>/SKILL.md` of each skill the permission lets be read |
| `answers` | boolean | yes | whether `process.start` takes `answered` there |
| `fenced` | boolean | yes | whether the permission holds the CLI to anything there |
| `native` | boolean | yes | whether the CLI's own sandbox was chosen to hold it |
| `tools` | string[], minItems 1 | yes | the command that is the MCP server of the session's tools |
| `hook` | string[], minItems 1 | yes | the command a CLI's hook table runs |

`Needs`: "What the program reaches beyond the session's permission."

| Field | Type | Req. | Meaning |
| :--- | :--- | :--- | :--- |
| `read` | string[], default [] | no | absolute paths it may read |
| `write` | string[], default [] | no | absolute paths it may write |
| `listen` | integer[] 1–65535, default [] | no | loopback ports it may bind |
| `hosts` | string[], default [] | no | hosts it may reach, as `hosts` of `Profile` spells them |

`Start`, the params shared by `process.start` and `process.run`:

| Field | Type | Req. | Meaning |
| :--- | :--- | :--- | :--- |
| `session_id` | Id | no | without: a program of this machine, held to nothing, with no callbacks |
| `account` | Account or null | without `session_id` | with a session, its agent's is taken and this is refused InvalidParams |
| `argv` | string[], minItems 1 | yes | the CLI's command; the owner resolves the program and adds the account's arguments and the home's flag |
| `cwd` | string | no | default `runs.cwd`, or the owner's directory without a session |
| `env` | object of string | no | default {}; set after the account's and before the home's |
| `unset` | string[] | no | default []; removed last |
| `home` | Id | no | a home of `home.open`; one process at a time |
| `needs` | Needs | no | default {} |
| `answered` | [string, string][] | no | default []; absolute path pairs: what the program opens at the first is served from the second |
| `native` | boolean | no | default false; true: no fence, the CLI's own sandbox holding it |
| `callbacks` | boolean | no | default true with a session: tools, `clis`, hooks and preload reach the owner |

**New methods** (`x-since: "1.2.0"`; each also has the five errors every method has)

| Method | Direction | Params | Result | Further errors |
| :--- | :--- | :--- | :--- | :--- |
| `home.open` | driver-to-owner | `session_id`: Id, optional. `account`: Account or null, required without `session_id`. `reads`: string[], default [], files under the home to answer. `rewrites`: string[], default [], files copied beside the profile's `rewrites`. `without`: string[], default [], globs neither linked nor made. `scoped`: [string, string][], default [], a name under the home and the absolute directory it is. `bare`: boolean, default false: nothing linked, the home variable still naming the user's. `lodges`: boolean, default true: the session's skills are put in it. | `home`: Id. `at`: string or null, its path; null where it is built as its process starts on another machine. `files`: object of string or null, per `reads`; null where missing or not readable under the permission. | NotFound 404, UnsupportedOperation 409 (the CLI has no such home), HarnessSandboxed 409, HarnessDropped 502, HarnessUnrecoverable 502 |
| `home.write` | driver-to-owner | `home`: Id, required. `files`: {`path`: string, `text`: string}[], default []. `own`: {`path`: glob, `back`: boolean, default false}[], default []: a linked directory becomes the home's own, a link per entry; `back`: what is new or changed goes back as the home closes. `copies`: {`path`: glob, `less`: globs, default []}[], default []. `makes`: string[], default []: directories made in the user's home where missing and writable under the permission. Applied in the order `makes`, `own`, `copies`, `files`; every path relative to the home. | Nothing | NotFound 404, Conflict 409 (its process was started), HarnessSandboxed 409, HarnessUnrecoverable 502 |
| `home.close` | driver-to-owner | `home`: Id, required | Nothing; idempotent | Conflict 409 (its process runs), HarnessUnrecoverable 502 |
| `process.start` | driver-to-owner | `Start`, and `input`: boolean, default true; false: standard input ends at once | `process`: Id. `pid`: integer or null, on this machine. `holder`: Holder or null. | NotFound 404, Conflict 409 (`home` in use), HarnessNotInstalled 502, HarnessSandboxed 409, HarnessDropped 502, HarnessUnrecoverable 502, UnsupportedOperation 409 (`answered` where `runs.answers` is false) |
| `process.run` | driver-to-owner | `Start`, and `stdin`: base64 string, optional; `timeout_ms`: integer ≥ 1, optional | `code`: integer or null. `signal`: integer or null. `out`, `err`: base64 string. `timed_out`: boolean. A cancel stops the program. | as `process.start` |
| `process.write` | driver-to-owner | `process`: Id, required. `data`: base64 string of at most 8388608 bytes, optional. `eof`: boolean, default false: input ends after `data`. Answered once the program's pipe took it. | `open`: boolean; false: the program has ended, as far as the owner was told. Input a running program no longer reads is dropped unsaid. | NotFound 404 |
| `process.signal` | driver-to-owner | `process`: Id, required. `signal`: integer 1–64, required. `to`: enum `program`, `tree`, default `program`. `pids`: integer[], optional, of those `process.look` answers, in place of `to`. | Nothing; one that ended is no error | NotFound 404, UnsupportedOperation 409 (`pids` of another machine) |
| `process.stop` | driver-to-owner | `process`: Id, required. `grace_ms`: integer 0–15000, default 5000 | `code`: integer or null. `signal`: integer or null. Idempotent. | NotFound 404 |
| `process.look` | driver-to-owner | `process`: Id, required | `running`: boolean. `waiting`: integer ≥ 0, callbacks of it the owner has not answered. `tree`: {`pid`, `parent`: integer; `started`: number, seconds since the epoch; `cpu_ms`: integer}[] or null; null on another machine; zombies left out. | NotFound 404 |
| `work.read` | driver-to-owner | `session_id`: Id, required. `path`: string, required, absolute or relative to `runs.cwd` | `data`: base64 string or null; null: nothing is there | NotFound 404, HarnessSandboxed 409, HarnessDropped 502, HarnessUnrecoverable 502 |
| `process.output` | owner-to-driver | `process`: Id, required. `stream`: enum `stdout`, `stderr`, required. `data`: base64 string of 1 to 262144 bytes, required | Nothing; the answer is the acknowledgement | NotFound 404 |
| `process.exited` | owner-to-driver | `process`: Id, required. `code`: integer or null, required. `signal`: integer or null, required | Nothing | NotFound 404 |

A process id stays known until `process.exited` is answered and, after it, for `process.stop` and `process.look` until its session or the driver process ends.
### `protocol/harnessdriver/asyncapi.yaml`

- `info.version` (unit 14)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  -   version: 1.0.0
  +   version: 1.1.0
  ```

- `info.description`, "Lifetime" (unit 14)

  ```diff
  - End of standard input tells it to interrupt
  -     every turn, end every CLI it runs, and exit 0.
  + End of standard input tells it to interrupt
  +     every turn, end every CLI it started itself, and exit 0; its owner ends those it started
  +     for it.
  ```

- `components.messages.TurnProcess.summary` (unit 14)

  ```diff
  - where another program started it.
  + where a program other than the driver and its owner started it.
  ```

- `servers.stdio.description` (unit 17)

  ```diff
  - the package's directory; for a format 0 package, and for each of Humanize's own drivers,
  -       `<python> -Pm hmz.drivers`, <python> being the interpreter hmz-drivers is installed for,
  -       started in its owner's working directory.
  + the package's directory; for a format 0 package, `<python> -Pm hmz.drivers`, <python>
  +       being the one the daemon keeps for driver hosts, started in its owner's working directory.
  ```

The new calls are of the message `Call`; no message is added.
### `protocol/harnessdriver/schemas/harness-driver.schema.json`

- `id`, `description` (unit 17)

  ```diff
  - over hmz's own (hmz.harnessdrivers.builtin).
  + over hmz's own.
  ```

- `[driver] object`, `description`, delete (unit 17)

  ```diff
  -  (hmz's own: from hmz's, as hmz.harnessdrivers.builtin.<pkg>.<pkg>_driver:<Name>Driver, <pkg> the id with - written _)
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/engine.pyi`

- Docstring, "Starting a CLI" (unit 20)

  ```diff
  -   `supervises` (whether a turn can be supervised on this machine at all).
  +   `supervises` (whether a turn can be supervised on this machine at all). Of a driver that says
  +   `starts` in its answer to driver.hello, `popen` (one held open, a `Process`), `run` (one run
  +   to its end) and `signalled` have the owner start or signal it (process.start, process.run and
  +   process.signal of protocol/harnessdriver/openrpc.json), and never this process; `Runs` is
  +   where and how it runs, as session.open says it; and `relayed` the command a library that
  +   starts its CLI itself is given in place of the CLI, which has the owner start it.
  ```

- Docstring, "Asking a CLI what it runs" (unit 20)

  ```diff
  -   closed with every property required, as a strict structured output takes it).
  +   closed with every property required, as a strict structured output takes it); and `Model` (one
  +   model at the rungs it takes) and `Way` (one way an account is made).
  ```

- Docstring, "Its home and the machine it works on" (unit 20)

  ```diff
  -   fence holds nothing on any machine it is drawn on, rather than on this one alone.
  +   fence holds nothing on any machine it is drawn on, rather than on this one alone. Of a driver
  +   that says `starts`:
  +   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  +   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  +   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  +   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  +   machine of the work, or None where nothing is there).
  ```

- `__all__`, add, each in its place in the order of the list (unit 20)

  ```diff
  + "Edits",
  + "Model",
  + "Permit",
  + "Process",
  + "Runs",
  + "Way",
  + "relayed",
  + "work_file",
  ```

- Docstring, "Settings" (unit 29)

  ```diff
  - `Unfenced`, `Unserved`,
  -   `anchored`.
  + `Unfenced`, `Unserved`.
  ```

- Docstring, the whole item "Starting a CLI" (unit 29)

  ```diff
  - - Starting a CLI: `popen`, `run`, `signalled`, `spawnable`, `program`, `elsewhere`,
  -   `runs_elsewhere`, `named`, `NativeCommand`, `Watchdog`, `BackgroundWait`,
  -   `BACKGROUND_WAIT`, `BACKGROUND_CLEANUP`, `snapshot`, and
  -   `supervises` (whether a turn can be supervised on this machine at all). Of a driver that says
  -   `starts` in its answer to driver.hello, `popen` (one held open, a `Process`), `run` (one run
  -   to its end) and `signalled` have the owner start or signal it (process.start, process.run and
  -   process.signal of protocol/harnessdriver/openrpc.json), and never this process; `Runs` is
  -   where and how it runs, as session.open says it; and `relayed` the command a library that
  -   starts its CLI itself is given in place of the CLI, which has the owner start it.
  + - Starting a CLI: `popen` (one held open, a `Process`), `run` (one run to its end) and
  +   `signalled`, each started by the owner (process.start, process.run and process.signal of
  +   protocol/harnessdriver/openrpc.json) and never by this process; `Runs`, where and how it
  +   runs, as session.open says it; `relayed`, the command a library that starts its CLI itself
  +   is given in place of the CLI, which has the owner start it; `program`, `named`,
  +   `NativeCommand`, `Watchdog`, `BackgroundWait`, `BACKGROUND_WAIT`, `BACKGROUND_CLEANUP`,
  +   and `snapshot`.
  ```

- Docstring, the whole item "Its home and the machine it works on" (unit 29)

  ```diff
  - - Its home and the machine it works on: `Home`, `Virtual`, `merged`, `merger`, `Fence`,
  -   `inside`, `natives`, `AnchorConfig`, `AnchoredConfig`, and `fetched` (one file of the
  -   machine an anchor reaches, as that machine has it, or None where nothing is there). A
  -   merger is called with the home, what `merged` was given, and the agent's `readable` and
  -   `writable` judges, and copies the user's files only through `copied` (a directory copied
  -   for an agent through no link, of it what a judge lets the agent read), and makes a
  -   directory among them only through `unlinked` (a directory reached from `/` through no
  -   link, one missing on the way made where a judge lets it). `open_everywhere` says whether a
  -   fence holds nothing on any machine it is drawn on, rather than on this one alone. Of a driver
  -   that says `starts`:
  -   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  -   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  -   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  -   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  -   machine of the work, or None where nothing is there).
  + - Its home and the machine it works on:
  +   `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  +   protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  +   `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  +   `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  +   machine of the work, or None where nothing is there).
  ```

- Docstring, "Whole modules" (unit 29)

  ```diff
  - `models`, `prices`, `providers`,
  -   `settings`.
  + `models`, `prices`, `settings`.
  ```

- `__all__`, remove; the other 96 names of 1.1.0 and the 8 above stay (unit 29)

  ```diff
  - "AnchorConfig",
  - "AnchoredConfig",
  - "Fence",
  - "Home",
  - "Virtual",
  - "anchored",
  - "copied",
  - "elsewhere",
  - "fetched",
  - "inside",
  - "merged",
  - "merger",
  - "natives",
  - "open_everywhere",
  - "providers",
  - "runs_elsewhere",
  - "spawnable",
  - "supervises",
  - "unlinked",
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/__init__.pyi`

- The comment of `_Model` (unit 20)

  ```diff
  - #: `hmz.model.accounts.Model`: one model
  + #: `hmz.harnessdrivers.engine.Model`: one model
  ```

- The comment of `_Provider` (unit 20)

  ```diff
  - #: `hmz.model.accounts.Provider`: one account of a CLI's.
  + #: The account asked about: its name, way, variables, arguments and directory.
  ```

- `Listing`, `read` (unit 20)

  ```diff
  - :class:`~hmz.model.accounts.Model`
  + :class:`~hmz.harnessdrivers.engine.Model`
  ```

- `Adoption`, `stored` (unit 20)

  ```diff
  - into
  -         :class:`hmz.runtime.doing.adopting.Found`; None
  + into
  +         one record per session, of its id, directory, title and time; None
  ```

- `_AgentConfig` and `_Fence` (unit 29)

  ```diff
  - #: `hmz.harnessdrivers.engine.AgentConfig`, `hmz.harnessdrivers.engine.Fence`.
  - type _AgentConfig = Any
  - type _Fence = Any
  + #: `hmz.harnessdrivers.engine.AgentConfig`, `hmz.harnessdrivers.engine.Permit`.
  + type _AgentConfig = Any
  + type _Permit = Any
  ```

- `unoffered`, what is said of it (unit 29)

  ```diff
  - Why a turn under a fence may not be offered the flow's own tools, as
  -         `unoffered(fence)`, or None
  + Why a turn held to a permission may not be offered the flow's own tools, as
  +         `unoffered(permit)`, or None
  ```

- `unoffered`, its type (unit 29)

  ```diff
  - Callable[[_Fence | None], str | None]
  + Callable[[_Permit | None], str | None]
  ```

### `protocol/harnessdriver/sdk/hmz/harnessdrivers/profile.pyi`

- Module docstring (unit 20)

  ```diff
  - the rest each
  - field states (`hmz/src/hmz/harnessdrivers/profile.py` documents every field). `Sign`,
  + the rest each
  + field states. `Sign`,
  ```

- Module docstring (unit 20)

  ```diff
  - is `hmz.model.accounts.Way`, one way
  + is `hmz.harnessdrivers.engine.Way`, one way
  ```

- `Launcher` (unit 29)

  ```diff
  - :mod:`hmz.coganchor.crossing` checks these settings
  -     when the CLI runs apart from its work.
  + These settings are checked before a CLI
  +     is run apart from its work.
  ```

- `rewrites` (unit 29)

  ```diff
  - in a virtual home instead (:mod:`hmz.coganchor.homes`), where
  + in a virtual home instead, where
  ```

- `records` (unit 29)

  ```diff
  - with its links followed (:meth:`hmz.coganchor.homes.Home.drop`).
  + with its links followed.
  ```

- `endpoint` (unit 29)

  ```diff
  -  :mod:`hmz.coganchor.models` is what reads it.
  ```

## Outbound Effects Diff

### `protocol/harnessdriver/effects.yaml`

- The comment at the head of the file, `{uv:index}`: replace `uv's own configuration (uv.toml, UV_INDEX_URL) names` by `uv's or pip's own configuration (uv.toml, pip.conf, UV_INDEX_URL, PIP_INDEX_URL) names` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `filesystem.read`, insert after `${XDG_CONFIG_HOME}/uv/uv.toml` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - ${XDG_CONFIG_HOME}/pip/pip.conf  # by `pip`, the same where there is no `uv`
  + - ${HOME}/.pip/pip.conf  # the same
  + - ${HOME}/Library/Application Support/pip/pip.conf  # the same, on a Mac
  + - /etc/pip.conf  # the same
  ```

- `network.outbound`, in the comment of `https://{uv:index}`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `env.read`, insert after `UV_INDEX_URL` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + # dynamic env var pattern: PIP_{option} # by `pip`: an option of its own configuration
  ```

- `filesystem.write`, in the comment of `${XDG_CACHE_HOME}/hmz/harnessdrivers/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `filesystem.create`, in the comment of `${XDG_CACHE_HOME}/hmz/harnessdrivers/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `network.outbound`, in the comment of `https://pypi.org:443/simple/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `network.outbound`, in the comment of `https://files.pythonhosted.org:443/**`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `network.outbound`, in the comment of `git+https://{driver:dependency}`: replace `` by `uv` `` by `` by `uv` or `pip` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `env.write`, in the comment of `GIT_ASKPASS`: replace `` the git that `uv` starts `` by `` the git that `uv` or `pip` starts `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `env.write`, in the comment of `GIT_CONFIG_COUNT`: replace `` the git that `uv` starts `` by `` the git that `uv` or `pip` starts `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `subprocess.ipc`, in the comment of `signal://SIGKILL`: replace `the uv that driver.prepare started` by `the installer that driver.prepare started` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `subprocess.exec`, in the comment of `{python}`: replace `which the SDK starts in place of the runtime and which has the controller start it` by `` which the SDK starts in place of the runtime and which has the controller start it; and `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv` `` (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->
- `filesystem.tmpdir`, its comment (unit 5)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  - removed with the agent
  + removed with the agent; and `pip`, installing a driver's dependencies
  ```

- The comment at the head of the file (unit 17)

  ```diff
  - or hmz's own harnessdrivers/builtin)
  + or ${XDG_DATA_HOME}/hmz/drivers/<version>/<id>)
  ```

- The comment at the head of the file (unit 20)

  ```diff
  - {rpc:sessions} the directory a
  - # run keeps its sessions in, {rpc:account}
  + {rpc:sessions} the directory a
  + # run keeps its sessions in, {rpc:given} the directory runs.given names, {rpc:home} the path
  + # home.open answers, {rpc:account}
  ```

- `filesystem.read`, insert after `{rpc:skill}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:home}/**"  # used by hmz's built-in claude, codex and mcode drivers: what the CLI wrote in the home it was started in
  ```

- `filesystem.write`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # used by hmz's built-in agy, devin, dsh and pi drivers: what each writes for its CLI to load
  ```

- `filesystem.create`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # the same
  ```

- `filesystem.delete`, insert after `{rpc:sessions}/**` (unit 20)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "{rpc:given}/**"  # the same, a file written again
  ```

- `subprocess.exec`, in the comment of `{python}`: replace `` ; and `-m pip install --no-cache-dir --target` `` by `` ; its relay, which the SDK starts in place of the runtime and which has the owner start it; and `-m pip install --no-cache-dir --target` `` (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

- `network.listen`, where nothing is now (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  -   listen: []
  +   listen:
  +     - "unix://{rpc:given}/relay-*.sock"  # used by hmz's built-in dsh driver: mode 0600, where its relay hands on the standard input, output and error of the runtime
  ```

- `subprocess.ipc`, insert at the end (unit 28)
  <!-- beyond the plan; approved with pull request 1827 -->

  ```diff
  + - "unix://{rpc:given}/relay-*.sock"  # used by hmz's built-in dsh driver: its relay dials it
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - , {dsh:runtime} the runtime the
  - # DeepSeek Harness SDK bundles, {settings:acp} the command of a CLI added by hand,
  - # {account:provider}
  + ,
  + # {account:provider}
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - litellm account names, {account:endpoint} the base URL an
  - # account sets in the variable its harness's profile names as `endpoint`, and {sdk:original-tmpdir} the
  - # temporary directory of a program running an SDK's private daemon, as it was before that
  - # daemon moved TMPDIR.
  + litellm account names, and {account:endpoint} the base URL an
  + # account sets in the variable its harness's profile names as `endpoint`.
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - re-exports: starting a CLI, its home, its hooks, an account's variables. The daemon
  + re-exports: reading a CLI's stream, its logs and its configuration. Every CLI is started by the
  + # owner, through coganchor (process.start of openrpc.json). The daemon
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - is
  - # in no manifest of hmz's. What the coganchor controller does for a CLI is stated in
  - # protocol/coganchor/effects.yaml. {rpc:...}
  + is
  + # in no manifest of hmz's. {rpc:...}
  ```

- The comment at the head of the file (unit 29)

  ```diff
  - names of its home as its sessions, {harness:state} each directory it keeps its state in, and
  + names of its home as its sessions, and
  ```

- `filesystem.read`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_DATA_HOME}/hmz/programs/*/bin/*/coganchor
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - /proc/
  - - /proc/*/stat
  - - /proc/stat
  - - ${XDG_RUNTIME_DIR}/hmz/reported/
  - - ${TMPDIR}/hmz-{uid}/reported/
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.write`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - "{rpc:account}/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/**"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.create`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/**
  - - ${TMPDIR}/hmz-{uid}/**
  - - "{rpc:account}/**"
  - - "{harness:state}/"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/**"
  - - "{harness:home}/v2/sqlite/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/
  - - ${TMPDIR}/hmz-{uid}/reported/
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.delete`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - ${XDG_RUNTIME_DIR}/hmz/homes/**
  - - ${TMPDIR}/hmz-{uid}/homes/**
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/given/**
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/given/**
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/given/**
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/given/**"
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/agents
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/rules
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/mcp.json
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2
  - - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/agents
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/rules
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/mcp.json
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2
  - - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/agents
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/rules
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/mcp.json
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/v2
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/homes/hmz.*/hmz.*/v2/migration/migration.lock*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/agents"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/rules"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/mcp.json"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/v2"
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/homes/hmz.*/hmz.*/v2/migration/migration.lock*"
  - - ${XDG_RUNTIME_DIR}/hmz/reported/hmz.*
  - - ${TMPDIR}/hmz-{uid}/reported/hmz.*
  - - ${XDG_RUNTIME_DIR}/hmz/sdk/hmz.*/reported/hmz.*
  - - "{sdk:original-tmpdir}/hmz-{uid}/sdk/hmz.*/reported/hmz.*"
  ```

- `filesystem.tmpdir` (unit 29)

  ```diff
  -   tmpdir: true  # used by hmz's built-in agy driver: its ~hmz.* callback plugins, removed with the session; the engine: hmz.*, what a fenced agent may write as its temporary directory, removed with the agent; and `pip`, installing a driver's dependencies
  +   tmpdir: true  # by `pip`, installing a driver's dependencies
  ```

- `env.read`, in the comment of `PATH`: replace `where a CLI, coganchor and uv are` by `where a CLI and uv are` (unit 29)
- `env.read`, in the comment of `TMPDIR`: replace `used by hmz's built-in agy driver: where its ~hmz.* directories are made` by `` by `pip`: where it makes its temporary directory `` (unit 29)
- `env.write`, in the comment of `DSH_HOME`: replace `used by hmz's built-in dsh driver: the same` by `used by hmz's built-in dsh driver: runs.kept` (unit 29)

- `env.write`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - # dynamic env var pattern: {account:variables} # the engine: set in a CLI from its account; every other of its kind removed
  - - CLAUDE_CONFIG_DIR
  - - CLAUDE_SECURESTORAGE_CONFIG_DIR
  - - CODEX_HOME
  - - CURSOR_CONFIG_DIR
  - - GROK_HOME
  - - KIMI_CODE_HOME
  - - PI_CODING_AGENT_DIR
  - - QWEN_HOME
  - - XDG_DATA_HOME
  - - MINIMAX_DATA_DIR
  ```

- `subprocess.exec`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - coganchor
  - - claude
  - - codex
  - - cursor-agent
  - - kimi
  - - opencode
  - - mimo
  - - omp
  - - pi
  - - mcode
  - - grok
  - - qwen
  - - agy
  - - devin
  - - "{dsh:runtime}"
  - - "{settings:acp}"
  - - env
  - - ssh
  - - docker
  - - container
  - - srun
  - - "{target:argv}"
  - - /bin/sh
  - - dirname
  - - find
  - - head
  - - stat
  - - tail
  ```
  The two comments that stand between them, "What the engine starts to follow the sessions a CLI logs on another machine, ..." and "And what its scripts start there:", go with them.

- `subprocess.exec`, replace (unit 29)

  ```diff
  - - "{python}"  # used by hmz's built-in dsh driver, through the engine: `-Pm hmz.coganchor.launch`, which the SDK starts in place of the runtime and which has the controller start it; its relay, which the SDK starts in place of the runtime and which has the owner start it; and `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv`
  + - "{python}"  # `-m pip install --no-cache-dir --target`, for a driver's dependencies, where there is no `uv`; used by hmz's built-in dsh driver: its relay, which the SDK starts in place of the runtime and which has the owner start it
  ```

- `subprocess.ipc`, delete each of these lines whole, its comment with it (unit 29)

  ```diff
  - - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
  - - unix://${TMPDIR}/hmz-{uid}/coganchor.sock
  - - signal://0
  - - signal://SIGTERM
  ```

- `subprocess.ipc`, in the comment of `signal://SIGKILL`: replace `the engine: to the same, where it has not gone; the driver host` by `the driver host` (unit 29)

- `system.clock`, its comment (unit 29)

  ```diff
  - how long a CLI has been silent, a hook has waited, and an end is waited for
  + how long a CLI has been silent, and an end is waited for
  ```

- `system.random`, its comment (unit 29)

  ```diff
  - the names of homes, sessions and tickets;
  + the names of sessions;
  ```

## ADDED Requirements

### Requirement: REQ-HRNDRV-045 CLIs started by the owner (unit 20)

WHERE its answer to `driver.hello` has `starts` `owner`, the harness driver SHALL start every program of its harness through `process.start` or `process.run`.

#### Scenario: A turn
- **GIVEN** a driver that said `starts` `owner` and an open session
- **WHEN** the owner sends `turn.start`
- **THEN** the CLI is started by a `process.start` of the driver, and no CLI is a child of the driver process

#### Scenario: Asking for models
- **WHEN** the owner sends `models.list` to a driver that said `starts` `owner` and has to ask its CLI
- **THEN** the CLI is run by a `process.run` with no `session_id`

### Requirement: REQ-HRNDRV-046 No driver at the controller (unit 29)

The harness drivers of Humanize's own SHALL NOT connect to coganchor or start it.

#### Scenario: No controller
- **GIVEN** a machine with no coganchor program and no controller running
- **WHEN** a harness driver of Humanize's own answers `driver.hello`, `driver.info` and `session.open`
- **THEN** no connection to a controller is tried and none is started

### Requirement: REQ-HRNDRV-047 Older drivers sent nothing new (unit 14)

WHERE the answer to `driver.hello` has no `starts`, the owner SHALL NOT send that driver any method or parameter marked `x-since` `1.2.0`.

#### Scenario: A driver of protocol 1.1.0
- **GIVEN** an installed format 1 driver that refuses every parameter 1.1.0 does not state
- **WHEN** a turn is taken with it
- **THEN** its `session.open` has no `runs`, and the turn lands

### Requirement: REQ-HRNDRV-048 New calls from an older driver (unit 14)

IF a driver whose answer to `driver.hello` had no `starts` calls a method marked `x-since` `1.2.0`, THEN the owner SHALL refuse it with kind `UnsupportedOperation`.

#### Scenario: Not said
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`
- **WHEN** it calls `process.start`
- **THEN** it is refused `UnsupportedOperation` and no program is started

### Requirement: REQ-HRNDRV-049 A harness that cannot run on the machine of the work (unit 18)

IF a driver refuses a `session.open` whose `runs.where` is `there` with kind `UnsupportedOperation` while `placement.harness.kind` is `auto`, THEN the owner SHALL open the session again with `runs.where` `here`.

#### Scenario: A CLI spoken to over this machine's loopback
- **GIVEN** a machine of the work with the CLI installed and a driver that reaches its CLI over loopback alone
- **WHEN** a session is placed there with `auto`
- **THEN** the CLI runs on this machine and the run's record says `local`

#### Scenario: Placed there by the flow
- **GIVEN** the same driver
- **WHEN** a session is placed there with `env`
- **THEN** opening it fails as `UnsupportedOperation`

### Requirement: REQ-HRNDRV-050 Every program of a session held (unit 18)

WHEN a driver calls `process.start` or `process.run` with a `session_id` and without `native` true, the owner SHALL hold the program and all it starts to the session's permission, widened by the `needs` of the call and by what REQ-DAEMON-099 names, and by nothing else.

#### Scenario: A write outside
- **GIVEN** a session held to `workspace-write`
- **WHEN** its program writes a file outside the workspace that neither the `needs` of the call nor REQ-DAEMON-099 names
- **THEN** the write fails

#### Scenario: A path it needs
- **GIVEN** the same session and `needs.write` naming a directory
- **WHEN** its program writes a file there
- **THEN** the write succeeds

#### Scenario: Its own sandbox not chosen
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a session whose `runs.native` is false
- **WHEN** the driver calls `process.start` with `native` true
- **THEN** it is refused `HarnessSandboxed` and nothing is started

### Requirement: REQ-HRNDRV-051 Nothing started unheld (unit 18)

IF the permission of a session cannot be held on the machine its CLI runs on, THEN the owner SHALL refuse `process.start` and `process.run` with kind `HarnessSandboxed` and start nothing.

#### Scenario: No fence
- **GIVEN** a machine that can put up no fence and a session held to `read-only`
- **WHEN** the driver calls `process.start` without `native`
- **THEN** it is refused `HarnessSandboxed` with a message saying why, and nothing is started

### Requirement: REQ-HRNDRV-052 No widening onto what Humanize keeps (unit 18)

IF `needs`, `answered` or `scoped` of a session's call names a path that is, holds or leads to Humanize's settings, secrets, records, machine directory or its sockets, or an account other than the session's, THEN the owner SHALL refuse the call with kind `HarnessSandboxed` and start nothing.

#### Scenario: Another account
- **GIVEN** a session on the account `work`
- **WHEN** `needs.read` names the directory of the account `home`
- **THEN** the call is refused `HarnessSandboxed`

#### Scenario: Through a link
- **WHEN** `needs.read` names a link that leads to the secrets of Humanize
- **THEN** the call is refused `HarnessSandboxed`

#### Scenario: The daemon's socket
- **WHEN** `needs.write` names the directory that holds `daemon.sock`
- **THEN** the call is refused `HarnessSandboxed`

### Requirement: REQ-HRNDRV-053 A home of the CLI's own (unit 14)

WHEN a driver calls `home.open` without `bare` true, the owner SHALL build a home in which each file the profile's `rewrites` or the call's `rewrites` names is a copy, what `without` names is absent and every other entry leads to the user's.

#### Scenario: Reading a configuration
- **GIVEN** a user's home with a `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` holds its text

#### Scenario: Two sessions at once
- **WHEN** two sessions open a home of one CLI
- **THEN** each is answered another `home`, and what is written into one is not in the other

### Requirement: REQ-HRNDRV-054 The user's home left as it was (unit 14)

The owner SHALL NOT change the user's home by anything `home.write` puts in `files`, in `copies` or in an `own` whose `back` is false.

#### Scenario: Tools written into a configuration
- **GIVEN** a home whose `mcp.json` was written by `home.write`
- **WHEN** its process ends and `home.close` is answered
- **THEN** the user's `mcp.json` holds the bytes it held before

### Requirement: REQ-HRNDRV-055 What goes back to the user's home (unit 14)

WHEN a home closes, the owner SHALL write each file that is new or changed in an `own` whose `back` is true, other than one of `files` or `copies`, to its place in the user's home, unless what is there is newer or the session's permission keeps it from being written.

#### Scenario: A conversation begun
- **GIVEN** an `own` of `v2/sessions` with `back` true
- **WHEN** the CLI makes `v2/sessions/a.json` and the home closes
- **THEN** the user's home has `v2/sessions/a.json` with those bytes

#### Scenario: Newer in the user's home
- **GIVEN** the same `own`, and a `v2/sessions/b.json` the CLI changed
- **WHEN** the user's `v2/sessions/b.json` was changed after that and the home closes
- **THEN** the user's `v2/sessions/b.json` holds the bytes it held before the home closed

### Requirement: REQ-HRNDRV-056 A home shows only what may be read (unit 18)

IF the permission of a session keeps a path from being read, THEN the owner SHALL leave that path out of every copy of `home.open` and `home.write` and answer it null in `files`.

#### Scenario: A configuration kept from the agent
- **GIVEN** a permission whose `granular` gives `none` on the CLI's `config.toml`
- **WHEN** `home.open` names it in `reads`
- **THEN** `files` has null for it, and the home has no copy of it

### Requirement: REQ-HRNDRV-057 The end told last (unit 14)

WHEN a process of `process.start` has ended, the owner SHALL send `process.exited` once, after every `process.output` of that process was answered.

#### Scenario: Output and an exit together
- **WHEN** a program writes 3 MiB and exits with 7
- **THEN** the driver is sent all 3 MiB and then `process.exited` with `code` 7

### Requirement: REQ-HRNDRV-058 A process stopped whole (unit 14)

WHEN a driver calls `process.stop`, the owner SHALL send SIGTERM to the program and every process it started, SIGKILL to those left after `grace_ms`, and answer once none is left.

#### Scenario: A child that ignores the signal
- **GIVEN** a program whose child ignores SIGTERM and has a session of its own
- **WHEN** `process.stop` is called with `grace_ms` 200
- **THEN** it is answered once neither runs

#### Scenario: Stopped twice
- **WHEN** `process.stop` is called for a process that has ended
- **THEN** it is answered with how that process ended

### Requirement: REQ-HRNDRV-059 Callbacks answered by the owner (unit 19)

WHERE a driver said `starts` `owner`, the owner SHALL answer what a CLI sends through `runs.tools`, `runs.hook`, a program of `clis` or a preload as a call of the turn in flight in that session.

#### Scenario: A tool over MCP
- **GIVEN** a CLI whose configuration names `runs.tools` as an MCP server
- **WHEN** the agent calls a tool of the role
- **THEN** the flow's tool is called once, its answer reaches the agent, and no `tool.invoke` is sent by the driver

#### Scenario: A tool in the CLI's own stream
- **GIVEN** a CLI that asks for a tool on its standard output
- **WHEN** the driver sends `tool.invoke`
- **THEN** the flow's tool is called once

### Requirement: REQ-HRNDRV-060 Callbacks of a turn given up (unit 19)

WHEN a turn is cancelled, the owner SHALL answer each callback of it still waiting with a refusal.

#### Scenario: A hook still asking
- **GIVEN** a `pre_tool_use` hook that has not answered
- **WHEN** the turn is cancelled
- **THEN** the CLI is told the tool is refused, and the tool does not run

### Requirement: REQ-HRNDRV-061 No silence while the owner is asked (unit 20)

WHILE `process.look` answers `waiting` above 0, the harness driver SHALL count none of that time toward the silence after which it takes its CLI for stuck.

#### Scenario: A slow tool
- **GIVEN** a harness whose `silence` is 5 seconds
- **WHEN** a tool of the flow takes 8 seconds over MCP
- **THEN** the turn goes on

### Requirement: REQ-HRNDRV-062 Nothing left of a session (unit 14)

WHEN a session is closed or its driver process ends, the owner SHALL stop every process it started for that session and remove every home it built for it.

#### Scenario: The driver crashes in a turn
- **GIVEN** a turn in flight
- **WHEN** the driver process is killed
- **THEN** the CLI and all it started are gone, its home is removed, and the conversation's files are in `runs.kept`

### Requirement: REQ-HRNDRV-063 Files of the work read (unit 14)

WHEN a driver calls `work.read`, the owner SHALL answer the bytes of that file on the machine of the work, or null where nothing is there.

#### Scenario: Settings of a project elsewhere
- **GIVEN** a session whose work is on another machine
- **WHEN** the driver reads `.claude/settings.json`
- **THEN** it is answered what that machine holds

#### Scenario: Not to be read
- **GIVEN** a permission that gives `none` on the file
- **WHEN** the driver calls `work.read` for it
- **THEN** it is refused `HarnessSandboxed`

#### Scenario: Machine out of reach
- **WHEN** that machine cannot be reached
- **THEN** the call is refused `HarnessDropped`

### Requirement: REQ-HRNDRV-064 Conversation of a CLI elsewhere (unit 19)

WHILE the CLI of a session runs on another machine, the owner SHALL copy what is new in the conversation's files there to `runs.kept` at least every 2 seconds, and all of it before it sends `process.exited`, a database whole and at that end alone.

#### Scenario: After the turn
- **GIVEN** a CLI on another machine that has written its log and ended
- **WHEN** the driver receives `process.exited`
- **THEN** the log in `runs.kept` has the bytes the other machine has

#### Scenario: A conversation in a database
- **GIVEN** a CLI on another machine that keeps its conversation in a database
- **WHEN** that CLI runs and then ends
- **THEN** the database is not copied while it runs, and is whole in `runs.kept` when the driver receives `process.exited`

### Requirement: REQ-HRNDRV-065 Admission by the owner (unit 18)

IF neither a fence nor the CLI's own sandbox can hold the permission of an agent whose driver said `starts` `owner`, THEN the owner SHALL refuse the agent before its epic starts, with why.

#### Scenario: No fence and no sandbox
- **GIVEN** a machine that can put up no fence and a CLI with no sandbox of its own
- **WHEN** an epic with a `workspace-write` role on it is started
- **THEN** the start is refused `HarnessSandboxed`, and no harness is sent a prompt

## MODIFIED Requirements

### Requirement: REQ-HRNDRV-008 Bidirectional stdio NDJSON JSON-RPC wire protocol compliance (unit 14)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHEN the owner starts a harness-driver process, the driver SHALL serve every `owner-to-driver` method of `protocol/harnessdriver/openrpc.json` over standard input and output as `protocol/harnessdriver/asyncapi.yaml` states.

#### Scenario: Describing the driver
- **GIVEN** a process that answered `driver.hello`
- **WHEN** the owner sends `driver.info`
- **THEN** it answers a `Profile` whose `name` is the package's id and whose `aliases` hold that id and every alias of the manifest

#### Scenario: One turn with a hook and a tool
- **GIVEN** an open session with a hook hung and a tool offered
- **WHEN** the owner sends `turn.start` and the agent reaches for the tool
- **THEN** the hook and the tool are each called once, the driver streams `turn.event` and `turn.usage`, and answers a `TurnResult`

#### Scenario: Rejecting undeclared methods or invalid parameters
- **WHEN** the owner sends an unknown method or parameters the document does not allow
- **THEN** the driver answers error `-32601` or `-32602`, and its sessions stay open

#### Scenario: Two sessions at once
- **GIVEN** two sessions of one process, each with a turn in flight
- **WHEN** the second turn ends first
- **THEN** it is answered first, and the first goes on undisturbed

### Requirement: REQ-HRNDRV-009 Opening the conversation (unit 14)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

IF a call arrives before `driver.hello` was answered, THEN the harness driver SHALL refuse it with kind `InvalidRequest` and keep serving.

#### Scenario: A call before hello
- **GIVEN** a driver process just started
- **WHEN** the owner sends `driver.info`
- **THEN** it is refused `InvalidRequest`
- **AND** a `driver.hello` sent next is answered with `protocol` `1`

#### Scenario: Another protocol
- **WHEN** the owner sends `driver.hello` with a `protocol` other than `1`
- **THEN** it is refused `ProtocolMismatch`

### Requirement: REQ-HRNDRV-018 Recording the conversation (unit 14)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHEN the CLI names a conversation or what holds it to its permission changes, the harness driver SHALL send `session.record`, go on once it is answered, and land no turn of a conversation whose name was not recorded.

#### Scenario: The name cannot be written
- **GIVEN** a `session.record` of a new name answered with an error
- **WHEN** the turn is about to land
- **THEN** the driver sends it again, and where that is an error too the turn fails with kind `HarnessUnrecoverable`

#### Scenario: The holder cannot be written
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`, and a conversation whose name is recorded
- **WHEN** a `session.record` of a new holder is answered with an error
- **THEN** the turn goes on, and the driver sends it again as the next attempt ends

### Requirement: REQ-HRNDRV-020 Admission without spending (unit 14)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the scenarios; the sentence is the live one -->

WHEN the owner sends `agent.check`, the harness driver SHALL answer how well the agent's spending can be counted and whether its permission could be held, without starting a session and without sending the harness a prompt.

#### Scenario: A grant nothing can hold
- **GIVEN** a driver whose answer to `driver.hello` had no `starts`, a machine that can put up no fence and a CLI with no sandbox of its own
- **WHEN** a `workspace-write` permission is checked with `probe` true
- **THEN** `unheld` says why

#### Scenario: An effort the harness has no word for
- **WHEN** the agent names an effort its harness has no word for, or one the row of its model in `offered` does not hold
- **THEN** the call is refused `HarnessUnrecoverable`

#### Scenario: A model nobody has listed
- **WHEN** `offered` is null and the agent names an effort the harness has a word for
- **THEN** the call is answered

### Requirement: REQ-HRNDRV-031 Machine of a harness its driver placed (unit 14)

WHERE `placement.harness.kind` is `auto`, `placement.anchor` names another machine and `session.open` had no `runs`, the harness driver SHALL say in `harness` of `session.record` whether the CLI runs on that machine or on this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** `session.record` has `harness` `local`

### Requirement: REQ-HRNDRV-032 Process of a turn told (unit 14)

WHEN a program other than the driver process and its owner starts the CLI of a turn on this machine, the harness driver SHALL send `turn.process` with the number of the CLI's process before it answers that turn.

#### Scenario: A fenced agent in a profile
- **GIVEN** an agent the coganchor controller holds to its permission on this machine, and an epic started with `profile_environment` true
- **WHEN** the agent runs a program that lasts a second
- **THEN** the epic's profile names that program

#### Scenario: A CLI on another machine
- **WHEN** a turn's CLI runs on another machine
- **THEN** no `turn.process` is sent for it

## ADDED Invariants

### Invariant: INV-HRNDRV-007 Output whole and in order (unit 14)
- **Category:** `ordering`
- **Verification:** `pbt`

The owner SHALL send each byte a process writes to a stream exactly once in `process.output`, in the order written to that stream, whatever sizes it is written and acknowledged in.

### Invariant: INV-HRNDRV-008 Output not acknowledged (unit 14)
- **Category:** `boundary`
- **Verification:** `pbt`

The owner SHALL have at most 1048576 bytes of a process's output sent and not acknowledged, both streams together, and SHALL lose none of what the process writes meanwhile.

## MODIFIED Invariants

### Invariant: INV-HRNDRV-006 Where compiled modules are left (unit 17)
- **Category:** `security`
- **Verification:** `contract`

The driver host SHALL leave compiled Python modules only beside the modules of Humanize, of the standard library and of the packages of the Python it runs on, and none beside a driver, what a driver depends on, or a flow.

## REMOVED Invariants

### Invariant: INV-HRNDRV-005 Programs its scripts start (unit 29)
- **Reason:** the engine has no shell scripts left. The owner reads another machine through coganchor, whose manifest states those programs.
- **Migration:** none; no caller depends on it.
