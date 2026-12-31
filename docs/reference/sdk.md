---
title: SDK
description: Look up every public name of hmz.sdk, with its signature, what it returns and what it raises.
---

# SDK

Import `hmz.sdk` to drive Humanize from Python. The module exports sixteen names. A daemon runs every epic you start, so epics outlive the calling process.

```python
from hmz.sdk import Hmz, Run, Ask, Refused
```

For a walkthrough, read [The Python SDK](../builder/sdk.md) or [Drive Humanize from Python](../tutorials/drive-from-python.md).

## Exported names

| Name | Kind | What it is |
| --- | --- | --- |
| `Hmz` | class | One workspace and everything you can do in it. |
| `Run` | class | One epic held by a daemon and followed. |
| `Ask` | frozen dataclass | One question put to an `Outworlder` role. |
| `Refused` | exception | A run or request refused before anything ran, or an epic its flow refused as it ran. |
| `Flows` | class | Available flows. `Hmz().flows`. |
| `Flowverses` | class | Flow sources and installed flows. `Hmz().verses`. |
| `Accounts` | class | Accounts that agents run as. `Hmz().accounts`. |
| `Machines` | class | Saved machines. `Hmz().machines`. |
| `Runtimes` | class | What `Machines` was called before, with the same members. `Hmz().runtimes`. |
| `EnvDrivers` | class | Env drivers and installing them. `Hmz().env_drivers`. |
| `HarnessDrivers` | class | Harness drivers and installing them. `Hmz().harness_drivers`. |
| `NousBook` | class | Every nous. `Hmz().nous`. |
| `Epics` | class | Past and running epics in a workspace. `Hmz().epics`. |
| `Client` | class | One session with one daemon, for any call of its protocol. |
| `Remotes` | class | Sessions with the daemons of other machines. `Hmz().daemons.remotes()`. |
| `Route` | frozen dataclass | One way to reach a daemon. |

Module rules:

- `import hmz.sdk` loads nothing else. Each name is imported from its layer on first access.
- Every name is the underlying layer object, not a wrapper.
- Unknown names raise `AttributeError`.
- It holds no scripted agents, environments or people. See [Test a flow](../builder/testing.md).
- Unlisted return types are internal. See [Returned types](#returned-types) for their fields.

## Hmz {#hmz}

```python
class Hmz:
    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None
```

`workspace` is the project directory. `None` uses the current directory, re-read on each access. The constructor loads nothing.

| Property | Type | Value |
| --- | --- | --- |
| `workspace` | `Path` | The project directory. |
| `settings` | `Settings` | Settings of this workspace and machine, as this machine's daemon keeps them: `get()` and `set(**settings)` return the dict `settings.get` answers, `forget()` returns whether the workspace had a setup to forget. `set` takes `chat`, `prefer`, `details`, `harness_sessions`, `reports`, `backup`, `listen`, and `ice_servers`; it raises `Refused` for a value the daemon refuses and writes nothing. Internal type; see [settings.toml](settings.md) for keys. |
| `flows` | `Flows` | [Flows](#flows). |
| `verses` | `Flowverses` | [Flowverses](#flowverses). Same object as `flows.verses`. |
| `accounts` | `Accounts` | [Accounts](#accounts). |
| `machines` | `Machines` | [Machines](#machines). |
| `runtimes` | `Runtimes` | The same, by its earlier name. |
| `env_drivers` | `EnvDrivers` | [EnvDrivers](#envdrivers). |
| `harness_drivers` | `HarnessDrivers` | [HarnessDrivers](#harnessdrivers). |
| `nous` | `NousBook` | [NousBook](#nousbook). |
| `epics` | `Epics` | [Epics](#epics) of this workspace. |
| `backups` | `Backups` | [Backup targets](#backups). Internal type. |
| `daemons` | `Registry` | Recorded remote daemons: `all()`, `find(name)`, `write(name, fields, replace=False)`, `remove(name)`, `offered()`, `imported(wanted)`, and `remotes(*, install=False, update=True, kind="sdk")`, which returns [`Remotes`](#remotes). Internal type. |

`workspace` and `home` are computed on each access. The remaining properties are created on first access and cached.

| Method | Returns | What it does |
| --- | --- | --- |
| `run(flow, task, *, ...)` | `Run` | Has the daemon check an epic without starting it. See [Hmz.run](#hmz-run). |
| `runner(flow, *, ...)` | `Runner` | Runs the same check without `task` and `outworlder`. Returns a `Runner`, whose contents are internal. |
| `read(argv)` | `Line` | Parses an `hmz run` argument list (without `run`). Loads no flow. The daemon reads `-a` and `-e` for this workspace, and is started if none runs; a line with neither reaches no daemon. Raises `SystemExit(2)` if argparse rejects the line or an `-a`, `-e` or `-p` value cannot be read, and `OSError` if the daemon cannot be reached. |
| `exec(argv)` | what the flow returned | Calls `read(argv)`, `run(...)`, then `Run.run()`. Draws nothing and installs no signal handlers. |
| `installed()` | dict of name to tuple of `Model` | Backends installed on the daemon's machine, mapped to the models they last reported for its own sign-in: an empty tuple for a backend never queried. |
| `installable()` | dict of name to tuple of `Model` | Backends whose Python packages the daemon has yet to install on its machine, which it does as an agent of one is first driven. |
| `adding(backend)` | `str` | What the daemon's machine is missing for a backend or, where the daemon does not install it itself, how to install its CLI. Raises `ValueError` for a backend Humanize does not drive. |
| `ready_to_open(backend)` | `bool` | Whether a backend installed on the daemon's machine can be auto-selected: never `litellm`, and `dsh` only once its account there is configured. |
| `reports()` | `bool` | Starts error reporting if previously enabled. Returns whether reporting is active. Never prompts. |

### Hmz.run {#hmz-run}

```python
def run(
    self,
    flow: str | os.PathLike[str] | Flow | ModuleType,
    task: str,
    *,
    agents: Mapping[str, str | Sequence[str]] | Iterable[AgentSpec] = (),
    envs: Mapping[str, str] | Iterable[EnvSpec] = (),
    flow_env: str | None = None,
    params: Mapping[str, Any] | FlowParams | None = None,
    budget: Budget | Mapping[str, Any] | None = None,
    profile_flow: bool = False,
    profile_environment: bool = False,
    resume: bool | str | os.PathLike[str] = False,
    outworlder: OutworlderDriver | None = None,
    backup: Iterable[str] | None = None,
) -> Run
```

This machine's daemon holds the epic, starting first if needed. Every role is given as a spec, never as an object.

| Parameter | Accepts |
| --- | --- |
| `flow` | A name as `-f` takes it, a path, or a ref. Or a `Flow` (what `@flow` and `load` return) or the module that holds one, sent to the daemon as the flow it was imported out of: `<where>:<key>` for a `Flow`, `<where>` for a module, where `<where>` is the nearest directory above the module's file that holds an `hmz.toml`, and `<key>` the entry point that `hmz.toml` declares the `Flow` as. A `Flow` your program got from `hmz.flows.load` is sent as the ref it was loaded by, a path in it made absolute. The object itself is never sent, so the epic still outlives your program. |
| `task` | The task text. |
| `agents` | Mapping of role to an `-a` spec without `<role>=` (such as `"claude/claude-haiku-4-5:low"`), or to a sequence of them for a role that takes several, or the `AgentSpec` tuple of a `Line`. |
| `envs` | Mapping of role to an `-e` spec without `<role>=`, or an `EnvSpec` iterable. |
| `flow_env` | Where the flow itself runs, as a `DRIVER[@MACHINE][/WORKDIR]` spec. `None` runs it on this machine. |
| `params` | Mapping or instance of the flow's `FlowParams`. `None` uses the defaults. |
| `budget` | `Budget` or valid mapping: `{"cost": 5}`, `{"output_tokens": 20000}`, `{"duration": 3600}`, `{"duration": "PT1H"}`. `"1h"` is rejected. `None` is refused because every epic requires a budget. |
| `profile_flow` | Sample the flow's Python code while running, like `--profile-flow`. |
| `profile_environment` | Profile programs started by agents, like `--profile-environment`. |
| `resume` | `False` starts fresh. `True` resumes the newest epic of this flow here that no epic resumed yet, saved progress and is not running. An epic's name, or its directory, resumes that specific epic. An epic is resumed once: the epic that resumes it claims it as it begins, and a run that finds it resumed already ends refused. Under a finite cost, what the epic's line spent counts against `budget.cost` (`Run.budget`). |
| `outworlder` | [Driver](#ask) that answers `Outworlder` roles. `None` marks all such roles away, as in `hmz run`. |
| `backup` | Backup target names for the epic. Empty means none. `None` uses the settings defaults. |

Raises `OSError` if the daemon is unreachable. Raises `Refused` with the same message as `hmz run` for pre-start refusals, plus:

| Condition | Message |
| --- | --- |
| A role given twice | `<flow>: duplicate agent role '<role>'` |
| A budget mapping that does not validate | `the budget is invalid: <why>` |
| No budget | `<flow> requires a budget: ...` |
| A `Flow` or module of `__main__`, one with no file (a notebook, the REPL), or a `Flow` made inside a function | `<name> is not imported from a file a daemon can load` |
| Any other object as `flow` | `<repr> is not a flow` |

```python
from hmz.sdk import Hmz

run = Hmz().run(
    "goal",
    "add a discount code to checkout",
    agents={"worker": "claude/claude-haiku-4-5"},
    budget={"output_tokens": 20000},
)
print(run.run())
```

## Run {#run}

```python
class Run:
    def __init__(self, runner: Runner, task: str, *,
                 outworlder: OutworlderDriver | None = None) -> None
```

Returned by `Hmz.run`. The constructor starts nothing. Once started, a new exec slot in the workspace holds the epic while the run follows it.

| Property | Type | Value |
| --- | --- | --- |
| `flow` | `str` | The flow name as given. |
| `ref` | `str` | Canonical ref, such as `goal:goal`. |
| `task` | `str` | The task. |
| `declaration` | `dict` | Flow declaration from the daemon's check. |
| `budget` | `Budget` | Allowed spend for the epic: once it runs, as the daemon holds it to. A resumed epic's finite cost is less what its line spent before it. |
| `profile_flow`, `profile_environment` | `bool` | Profiling switches. |
| `backup` | tuple of `str` | Backup targets for the epic. |
| `usage` | `Usage` | Spend so far (`duration`, `cost`, `output_tokens`, `cost_complete`, `cost_accounted`, `api_equivalent`). Live during the run. |
| `agents` | tuple of `Opened` | Open sessions, oldest first. |
| `names` | `dict` | Agent name filling each role, keyed by role. |
| `attempt` | `str` | What this start is called, made with the `Run` before anything is sent and reserved as `start()` attaches: `<daemon>_<rest>`, naming the daemon that checked the run (its machine, store and directory), which alone takes it. The epic says it, the flow reads it as `ctx.attempt`, and `Epics.attempt` finds the start by it. |
| `epic` | `str` or `None` | The epic's name once the daemon assigns one. |
| `running` | `bool` | True from `start()` until the epic ends. |
| `raised` | exception or `None` | Exception set when the epic ends. See the endings table below. |
| `result` | any | JSON return value of the flow once ended. |
| `strict_cost_caps` | `StrictCostCaps` or `None` | Whether [strict cost caps](../user/budgets.md#strict) hold the epic, as the daemon's check read them: `on` (`bool`); `accounted` (`bool`), whether they also hold spending that is accounted rather than exact, `False` from a daemon too old to say; and `by` (`str`), the layer of the settings that decided it, `"settings"` where `settings.toml` sets `strict_cost_caps` and `"default"` where it does not. A distribution of hmz may name a layer of its own in `by`. `None` where no check answered, as for a `git+` flow. The start reads the setting again. |
| `holders` | `dict` of tuples of `Predicted`, or `None` | What would hold each agent role's agent, by role, as the daemon's check predicts it under the permission the role declares: each route a turn of it can be taken at, its own first, as `Predicted(route, holder, why)`. `holder` is `"none"` (the permission holds nothing wherever the role works), `"native"` (the agent taking the turn runs nothing a fence could hold: a built-in harness whose turns work nowhere), `"refused"` (the CLI refuses the permission wherever it runs; `why` says why), or what the check cannot tell: `"placement"`, where the session may work on a machine the epic may hand it (unless every runtime there says its machines cannot fence, which leaves it to this machine: `"start"`), or `"start"`, where this machine decides, which the check asks nothing. The start may refuse the role already; what remains is found as the session is placed and opens, or as its route is first used. `None` where no check answered, as for a `git+` flow. A check refused for such a role raises `Refused`, whose `data["holders"]` holds the same. |

| Method | Returns | What it does |
| --- | --- | --- |
| `run()` | the result | Calls `start()`, then `wait()`. Returns `result` or raises `raised`. |
| `start()` | `None` | Attaches to a new exec slot, marks `Outworlder` roles away or claims them for the driver, and starts the epic. Returns once the daemon has loaded the flow and accepted the start, without waiting for the epic. Raises `Refused` if refused before it was carried out, `ConnectionError` if the answer was lost (the daemon's session or its host's link went first: the start may have been carried out, so ask `Epics.attempt`), `OSError` if the daemon is unreachable, `RuntimeError` if already started. A resume refused because the epic's run saved no progress carries `data` `{"unsaved": True}`, which no other refusal has: a run started afresh is not stood in the way of by it. |
| `wait(timeout=None)` | `bool` | Blocks until the epic ends or `timeout` seconds pass. Returns whether it ended. |
| `stop()` | `None` | Requests a stop without waiting for the epic to unwind. Thread-safe. |
| `close()` | `None` | Calls `stop()`, forces the epic if still running, and disconnects from the daemon. |
| `unreadable()` | `str` | The budget limits that nothing the epic drives can enforce, in words, else `""`. Under strict cost caps, while the price list is missing or out of date it reads `the price list needs refreshing before cost=<cost> can be checked`: the start fetches the list and decides. |
| `watch(listener)` | `None` | Calls `listener(agent, session, record)` for every session event. See [Events and records](events.md) for `record`. |
| `opened(callback)` | `None` | Calls `callback(role, opened)` when each session opens, before its events. |
| `noticed(callback)` | `None` | Calls `callback(text)` for each epic notice. |
| `printed(callback)` | `None` | Calls `callback(text)` for each line that the flow prints, or a coding agent's CLI writes to its standard error, during the epic. Credentials in the latter read `[redacted]`. |

Register callbacks before `start()`. They run on a background thread.

How the epic ends determines `raised`:

| Ending | `raised` |
| --- | --- |
| Done | `None` |
| Stopped | `asyncio.CancelledError` |
| Budget spent | The limit's class: `hmz.flows.DurationExceeded`, `CostExceeded` or `OutputTokensExceeded` |
| Refused by the host, or by the flow as it ran | `Refused`, code 409; its `__cause__` the class of `hmz.flows` outside `BudgetExceeded` the refusal was raised from, where the ending names one: `CostUnknown` where, under strict cost caps, a turn spent what could not be counted |
| Failed with an exception of `hmz.flows` | That class, such as `HarnessThrottled` or `HarnessContended`; a flow's own exception as the class of `hmz.flows` it derives from |
| Failed otherwise, or crashed | `RuntimeError` with the reason |
| The daemon was lost | `RuntimeError("the daemon went away")` |

The exception carries the reason as its message, and `own` (of a spent budget) and `returncode` (of an `EnvCommandFailed`) as the flow's exception had them; a command's `stdout` and `stderr` are not carried. The epic's record keeps the class's name (`Ran.error`). An ending of an older runner names none: a spent budget then raises `BudgetExceeded`. Catch `hmz.flows.FlowException` before `OSError`: some of its classes are `OSError`s too, as `DurationExceeded` is a `TimeoutError`.

A start the daemon refuses, or that cannot reach the daemon, ends the run at once: `running` is `False`, and `raised` is what `start()` raised. Where the epic's end came before the answer to its start did, that end stands and `start()` returns.

Behavior notes:

- If the session drops before the epic ends, the run reconnects and resumes following.
- After the epic ends, the run stays attached for up to 60 seconds while queued backups finish.
- Flows given by `git+` ref are checked only after fetch, when the epic starts. For such a run `declaration` stays `{}` and `unreadable()` stays `""`, and `ref` is `""` until the epic starts.

## Ask and the outworlder driver {#ask}

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Ask:
    prompt: str
    schema: dict[str, Any] | None
    model: type[pydantic.BaseModel] | None = None
    context: tuple[dict[str, Any], ...] = ()
    face: str = ""
    session: str = ""
    errors: tuple[dict[str, Any], ...] = ()


class OutworlderDriver(Protocol):
    def away_for(self, role: str) -> bool: ...
    async def run(self, ask: Ask, role: str) -> str | pydantic.BaseModel | Mapping[str, Any]: ...
```

Pass any object with these two methods as `outworlder=` to `Hmz.run`. It receives questions just like a human frontend. The protocol class itself is not exported.

| `Ask` field | Value |
| --- | --- |
| `prompt` | The question text. |
| `schema` | JSON Schema for the answer, or `None` for plain text. |
| `model` | Always `None` in the SDK (only the schema is available). |
| `context` | Context blocks shown before the prompt, as JSON. |
| `face` | Face hash of the session, or `""`. |
| `session` | `<role>/<n>`, shared across all questions in one outworlder session. |
| `errors` | Empty on the first attempt. On retry, lists validation failures as `{"path": [...], "message": ...}`. |

| Member | What it does |
| --- | --- |
| `away_for(role)` | Returns whether the role is away. Away roles are not asked. |
| `run(ask, role)` | Returns the answer: a `str` for text questions, or a mapping or Pydantic model for schema questions. Returning `""` or raising treats the role as away for this question. |
| `show(context, session, role)` | Optional. Receives context pushed to the role. Return value is ignored. |

Answers that fail schema validation are refused and `run` is retried with `errors` populated, up to three total attempts. After three failures, the question resolves as if the role were away.

```python
from typing import Any

from hmz.sdk import Ask


class Approver:
    def away_for(self, role: str) -> bool:
        return False

    async def run(self, ask: Ask, role: str) -> str | dict[str, Any]:
        if ask.schema is None:
            return "looks good"
        return {"action": "ship", "notes": ""}
```

For the flow side, see [The person as an agent](../builder/outworlder.md).

## Refused {#refused}

```python
class Refused(ValueError):
    def __init__(self, message: str, *, code: int = 0, data: dict[str, Any] | None = None) -> None
    code: int
    data: dict[str, Any]
```

Raised when a run or a daemon/host request is refused before execution, and when an epic's flow raises it as it runs, after work of the epic was done. `str(error)` matches the `hmz run` message. `code` is 0 for a refusal made in this process, else the daemon's error code: 400 for a request that is wrong (such as a missing budget), 409 for host refusals, and 503 where what is needed cannot be reached now. `data` holds any extra error fields, or `{}`.

## Flows {#flows}

Access via `Hmz().flows` or `Flows(workspace=None)`. Every call asks this machine's daemon (starting it if none runs) through `flows.*`, and raises `OSError` if it cannot be reached. `named` is a flow as `all()` names it.

| Member | Returns | What it does |
| --- | --- | --- |
| `verses` | `Flowverses` | Property. |
| `all()` | list of `Offer` | Every runnable flow, named as `-f` takes it. |
| `about(named)` | `str` | One-line description, or `""` if the flow has none or is not on offer. |
| `declared(named)` | `Declared` | The flow's roles, params as a JSON Schema, and what the workspace last set it up with. Raises `Refused` (404) if the flow is not on offer or will not load. |
| `resumes(named)` | `bool` | Whether the flow is resumable: `declared(named).resumable`. |
| `fork(named)` | `str` | Copies a flow, its local imports and its skills into the project's `.hmz/flows/` as `@local/<id>` (or `@user/<id>` if `.hmz` was a Humanize home). Returns the directory path. Raises `Refused` if not a flow, already present, or the copy fails. |
| `running()` | tuple of `LiveCall` | Active flow calls in the daemon, oldest first. |

```python
from hmz.sdk import Hmz

for offer in Hmz().flows.all():
    print(offer.name, "·", offer.about)
```

## Flowverses {#flowverses}

Access via `Hmz().verses`. Pass flow names as offered: `<id>` for `official`, or `@<flowverse>/<id>` for others. Every call but `plain` and `whence` asks this machine's daemon through `flowverses.*`, and raises `OSError` if it cannot be reached; what the daemon refuses raises `Refused`, a `ValueError`.

| Method | Returns | What it does |
| --- | --- | --- |
| `all()` | list of `Flowverse` | Lists `official`, then flowverses named by a ref, then those without a ref, then `local` and `user`. Each of the two middle groups is sorted by flowverse name. |
| `nearest()` | list of `Flowverse` | Bare names follow the order from `all()` with `user` moved to the front and `local` omitted. |
| `find(name)` | `Flowverse` or `None` | Flowverse with that name. |
| `add(url, name="")` | `Flowverse` | Writes a ref to the flowverse at `url` (`git+<url>[@<ref>][#<dir>]`, an `https://` archive URL, or an absolute path to a directory or archive) into the daemon's user flows and fetches it, installing nothing. `""` names it after the end of `url`. Raises `Refused` for another `url`, taken, reserved, or invalid names, a failed fetch, or no `hmz.toml` of type `flowverse` at its root. |
| `fetch(name)` | `Flowverse` | Refreshes the clone or archive and the refs' tags. Different Git sources, including different pins or subdirectories, have separate clones. Raises `Refused` for unknown or unfetchable flowverses, or if the fetch fails. |
| `remove(name)` | `bool` | Deletes its ref, what was fetched, and all flows installed from it. Raises `Refused` for `official`, `local`, `user`, and (409) while an epic runs. |
| `index(name)` | `Index` | Its flows and every version of each, as last fetched, or empty if unfetched or unknown. |
| `install(flow, version="")` | list of `Installed` | Installs a version, or switches to it if installed. `""` selects the newest `v<semver>` tag that is not a prerelease, else the newest prerelease, else the one version there is. Returns the one flow. Uninstall before changing sources, including a Git pin or subdirectory. Raises `Refused` for missing flows or versions, a version holding no flow of that id, or a failed fetch or copy, and (409) while an epic runs. |
| `uninstall(flow)` | `bool` | Removes an installed flow. Raises (409) while an epic runs. |
| `installed()` | list of `Installed` | Installed flows and their versions. |
| `updates()` | list of `Update` | Installed flows at a `v<semver>` tag with a newer version from the same source. |
| `holds(one)` | list of `Offer` | The flows on offer from that flowverse. |
| `edited(one)` | `bool` | Whether the clone has local changes that a fetch would overwrite. |
| `plain(url)` | `str` | URL with credentials stripped. |
| `whence(one, nowhere="-")` | `str` | Sanitized source URL, or for `local` and `user` where their flows are, safe to display. |

## EnvDrivers {#envdrivers}

Access via `Hmz().env_drivers`, or `EnvDrivers(workspace)`. An env driver is a directory or
archive whose `hmz.toml` says `type = "env-driver"` (see
[env-driver](hmz-toml.md#env-driver)). The daemon looks up an id in user drivers,
then flowverse drivers, then built-ins. Call `install` with an absolute path to use a
project source from `.hmz/envdrivers`. Reinstall after edits. Every call asks this machine's
daemon through `envdrivers.*` and raises `OSError` if it cannot be reached. A refusal
raises `Refused`.

| Method | Returns | What it does |
| --- | --- | --- |
| `all()` | list of `EnvDriverRecord` | The driver each id is answered by, by id. |
| `find(id)` | `EnvDriverRecord` or `None` | The driver `id` is answered by. |
| `install(source, version="")` | `EnvDriverRecord` | Installs `@<verse>/<id>` out of a fetched flowverse at `version` (`""` for the default), or a directory or archive given by an absolute path, a `git+` URL or an `https://` archive URL, and the Python packages its `dependencies` name. Raises `Refused` for no env driver there, a `version` with a source that is no flowverse's, a `requires-python` excluding the daemon's Python, `uv` and `pip` both missing, or a failed fetch or install, and (409) while an epic runs. |
| `remove(id)` | `bool` | Removes the nearest installed copy of `id`, or `@<verse>/<id>`'s. Raises `Refused` for a project source, a driver without an install record, or an active epic (409). |

An `EnvDriverRecord` has `id`, `name`, `description`, `origin` (`user`, `flowverse` or
`builtin`), `verse`, `at`, `object`, `env_mixins`, `pool`, `here_default`, `dependencies`,
`requires_python`, `url`, `installed` (`None`, or `version`, `commit`, `url` and `path`), `site`
(where its dependencies are installed, `""` for none) and `ready`.

## HarnessDrivers {#harnessdrivers}

Access via `Hmz().harness_drivers`, or `HarnessDrivers(workspace)`. A harness driver drives one
coding agent CLI. A harness driver package is a directory or archive whose `hmz.toml` says
`type = "harness-driver"` (see [harness-driver](hmz-toml.md#harness-driver)); a name,
its id or an alias, resolves to the user driver, then a flowverse driver, then a built-in.
Call `install` to use a project source from `.hmz/harnessdrivers`. Reinstall after edits.
Listing and the responses to installation and removal can import active and shadowed
drivers on the daemon's machine. Every call
asks this machine's daemon through `harnessdrivers.*`, and raises `OSError` if it cannot be
reached; what the daemon refuses raises `Refused`.

| Method | Returns | What it does |
| --- | --- | --- |
| `all()` | list of `HarnessDriverPackage` | The package each id is answered by, by id. |
| `find(id)` | `HarnessDriverPackage` or `None` | The driver `id`, its id or an alias, is answered by. |
| `install(source)` | `HarnessDriverPackage` | Installs a directory or archive given by an absolute path, a `git+` URL or an `https://` archive URL, and the Python packages its `dependencies` name. Raises `Refused` for no harness driver there, `@<verse>/<id>`, a `requires-python` excluding the daemon's Python, `uv` and `pip` both missing, or a failed fetch or install, and (409) while an epic runs. |
| `remove(id)` | `bool` | Removes the user's installed copy of `id`. Raises `Refused` for a project source, a driver without an install record, or an active epic (409). |

A `HarnessDriverPackage` has `id`, `name` (the product it drives), `description`, `origin`
(`user`, `flowverse` or `builtin`), `verse`, `at`, `object`, `aliases`,
`agent_mixins`, `reflective`, `environment`, `dependencies`, `requires_python`, `url`,
`installed` (`None`, or `version`, `commit`, `url` and `path`), `site`, `ready`, `loads`
(whether its object imports and is a harness driver) and `error` (why not, `""` where it does).

## Accounts {#accounts}

Access via `Hmz().accounts`. Every member asks this machine's daemon, starting it if none runs, except `asks` and `env`, which compute locally. `cli` is a backend's name. The account name `""` refers to the default login of the daemon's machine. No member returns the value of an account's variable: a `Provider` names the variables it sets.

| Member | Returns | What it does |
| --- | --- | --- |
| `all(cli="")` | list of `Provider` | All accounts, or those for one backend, sorted by backend then name. |
| `find(cli, name)` | `Provider` or `None` | Looks up one account. `name=""` finds the default login of any backend the daemon drives. |
| `ways(cli)` | tuple of `Way` | Sign-in methods for the backend, in offer order. |
| `way(cli, name)` | `Way` or `None` | Looks up one sign-in method. |
| `asks(way, given)` | list of `str` | Variables still required by `way`. |
| `make(cli, name, way, answers=None)` | `Provider` | Creates an account from a sign-in method, or its name, and its answers. Raises `Refused` (code 400) for an unknown method, one with `terminal` set, an unanswered variable or an invalid name, and (code 409) for a name taken. |
| `correct(cli, name, answers=None)` | `Provider` | Rewrites an account with new answers; variables not answered keep their values. Raises `Refused` (code 404) for no such account. |
| `sign_in(provider, way, answers=None)` | `int` | Signs an account in by the backend's own sign-in on this process's terminal: the daemon makes the account if needed and says what the sign-in runs (`accounts.login`), which runs here. Returns its exit status, or `0` for a way that is not `terminal`. Raises `Refused` for an unknown way, a missing answer, an invalid name (code 400) or a name taken by another way (409). |
| `serves(one)` | tuple of `str` | Other backends compatible with this account's credentials. |
| `copies(one, cli)` | `Provider` | Copies the account, under the same name, to another compatible backend. Raises `Refused` if incompatible. |
| `remove(cli, name)` | `bool` | Deletes an account and its credentials. Raises `Refused` for `""`. |
| `env(said)` | `dict` | Parses `NAME=VALUE` lines. |
| `models(cli, provider="")` | tuple of `Model` | Models last reported for this account, or empty if never queried. |
| `asked(cli, provider="")` | `str` | Timestamp of the last model query, or `""`. |
| `stale(cli, provider="")` | `bool` | True if never queried or queried over seven days ago. |
| `ask(cli, provider="", seconds=None)` | tuple of `Model` | Has the daemon query the backend for its models and keep the result. Empty if the backend does not answer within `seconds`. |

A sign-in method with `terminal` set runs the backend's own sign-in, which needs a terminal: use `/settings` in `hmz` for it. See [Agents and harnesses](agents.md) for each CLI's sign-in methods.

## Machines {#machines}

Access via `Hmz().machines`. `Hmz().runtimes`, `Runtimes`, `Runtime` and `RuntimeDriver` are earlier names of `Hmz().machines`, `Machines`, `MachineRecord` and `MachineDriver`. Every member asks this machine's daemon, starting it if none runs: what a driver finds and every runtime reached are the daemon machine's. `driver` is the id of any env driver but `local`: `ssh`, `docker`, `swarm`, `apple-container`, `slurm`, or one installed as a package. Every runtime is the same record: its `config`, which the driver's own `Config` checks, and its `workdir`, `fallback` and `auto`. See [Environments and runtimes](environments.md) for runtime fields.

| Method | Returns | What it does |
| --- | --- | --- |
| `kinds()` | list of `str` | Environment drivers as spelled in `-e`, with `local` first. |
| `drivers()` | list of `MachineDriver` | The drivers a runtime may be saved for, each with the JSON Schema of its `Config`. |
| `list(driver="")`, `all(driver="")` | list of `MachineRecord` | Saved runtimes, sorted by driver then name. |
| `find(driver, name)` | `MachineRecord` or `None` | Looks up one runtime. |
| `new(driver, name, config=None, *, workdir="", fallback=(), auto=False)` | `MachineRecord` | Constructs a runtime without saving; fields of `config` not given take the `Config`'s defaults. Raises `ValueError` for a driver no runtime may be saved for, or a field its schema has not got. The driver checks values when the runtime is saved or checked. |
| `add(machine)` | `MachineRecord` | Saves a new runtime. Raises `Refused` (code 409) if the name is taken, (code 400) for an invalid value, with the `Config`'s message. |
| `write(machine)`, `set(machine, *, replace=True)` | `MachineRecord` | Saves a runtime, overwriting any existing entry with the same name; `set` with `replace=False` refuses a name that is taken, as `add` does. |
| `remove(driver, name)` | `bool` | Deletes a runtime and returns whether it existed. |
| `discover(driver, source=None)` | list of `Discovered` | The runtimes a driver finds set up on the daemon's machine, such as the hosts of the SSH config for `ssh` (`source` another config file). Save one with `add(new(driver, found.name, found.config))`. Raises `OSError` if the driver cannot look. |
| `check(machine, seconds=30.0)` | `Checked` | Has the daemon check the runtime as given, saved or not, through its driver. Reports a runtime that does not answer, or is invalid, as unreached rather than raising. |

## NousBook {#nousbook}

Access via `Hmz().nous`. A nous is either concrete (`<cli>[@<account>]/<model>[:<effort>]`) or virtual (a named graph). See [Nous: models, retries and fallback](../user/nous.md).

Nous are stored by this machine's daemon. Each member that reads or writes them opens its own daemon session and calls `nous.list`, `nous.set`, `nous.rename`, or `nous.clear`. `spec`, `reads`, `graph`, and `shown` work locally without contacting the daemon. A refusal from the daemon raises `Refused`, a subclass of `ValueError`.

| Member | Returns | What it does |
| --- | --- | --- |
| `default` | `str` | Property. Default wait policy: `"exponential-jitter"`. |
| `policies()` | tuple of `Policy` | `none`, `constant`, `linear`, `exponential`, `exponential-jitter`, `fibonacci`. |
| `named(policy)` | `Policy` or `None` | Looks up one policy. |
| `strategies()` | tuple of `Strategy` | Strategies the daemon's balance nodes can use: `shuffle`, `round-robin`, `least-busy`, `latency`, `usage`, `cost`. |
| `faults()` | tuple of `str` | Valid edge names: every fault class, then `*`. |
| `spec(backend, model, provider="", effort="")` | `str` | Formats a spec: `spec("codex", "gpt-5.6-sol", "work", "high")` returns `"codex@work/gpt-5.6-sol:high"`. |
| `reads(said)` | `str` | Canonical spelling of a nous, or `""`. Parsed from the text alone: `:auto` is dropped, but CLI aliases are not resolved and the CLI is not checked. |
| `all()` | list of `Nous` | Saved nous entries in order. |
| `rule(said)` | `Nous` | Entry for `said`, or an empty `Nous` if unset. |
| `graph(said)` | `Graph` or `None` | Parses a nous name, a list of nous to try in order, or a `start`/`nodes` mapping. Raises `TypeError` for other types. |
| `shown(graph)` | `dict` or `None` | Serializes a graph for daemon calls. |
| `write(name, *, tries=0, policy="", timeout=0.0, graph=None, then=None)` | `Nous` | Writes a complete nous entry. Raises `ValueError` or `TypeError` if invalid. |
| `put(nous)` | `Nous` | Writes a `Nous` instance. |
| `check(nous, among=None)` | `Nous` | Validates what `put` would write without saving. |
| `checked(name, graph)` | `Graph` | Validates a single graph without saving. |
| `then(said, to)` | `Nous` | Sets fallback after retries are exhausted: a graph, a list of nous, or `None`. |
| `retrying(said, tries, policy, timeout)` | `Nous` | Sets extra retries, wait policy, and timeout in seconds. |
| `renamed(said, name)` | `Nous` | Renames a virtual nous and updates all graphs referencing it. |
| `entry(said)` | `str` | First concrete nous reached when walking `said`. |
| `clear(said)` | `bool` | Removes a nous. Raises `ValueError` if another nous references it. |

## Epics {#epics}

Access via `Hmz().epics` or `Epics(workspace=None)`. Epics are identified by name. Every call asks this machine's daemon, starting it if needed; the SDK reads no epic files itself. Every method except `read` raises `Refused` (code 404) for an unknown name, and every method raises `OSError` if the daemon is unreachable. For an epic whose record is there but cannot be read now, `read`, `standing` and `picks_up` raise `OSError`, `going` returns `True`, and the others raise `Refused` (code 503).

| Method | Returns | What it does |
| --- | --- | --- |
| `all()` | list of `str` | Names of the epics in this workspace, oldest first, including any whose record cannot be read now (kept where this workspace's epics are): `read` raises `OSError` for those. Raises `Refused` (code 503) if the folder holding this workspace's epics cannot be listed, and `OSError` if the epics keep changing while they are listed or the daemon does not say which it cannot read. |
| `every()` | list of `str` | Names of the epics in all workspaces the daemon holds, including any whose record cannot be read now. Raises `OSError` if the epics keep changing while they are listed or the daemon does not say which it cannot read. |
| `read(epic)` | `Ran` or `None` | The epic's record, or `None` if no epic has that name. |
| `ending(epic)` | `str` | `done`, `failed`, `stopped`, `running`, or `unfinished` if abandoned. |
| `going(epic)` | `bool` | Whether the epic may still be running in any process: its `standing`'s `liveness` is not `stopped`, or its record cannot be read now. |
| `sessions(epic)` | list of `Session` | Sessions opened by the epic. |
| `opened(epic)` | `dict` | Session IDs grouped by agent name. |
| `tree(epic)` | tuple of `Called` | Call tree of flows invoked during the epic. |
| `resumed(flow)` | `str` or `None` | Name of the epic that `--resume` would select, as the daemon chooses it for a flow on offer. Raises `Refused` (404) for a flow not on offer. |
| `attempt(attempt)` | `(str, str)` | Where a start of this workspace is, by its `Run.attempt`: `("present", epic)`, `("pending", "")` while its starter is attached or a host's run of it has not put its epic in place, `("absent", "")` where neither is so and no epic of the workspace says it, `("unknown", "")` where a host does not answer, an epic cannot be read, more than one epic says it, or the attempt names another daemon (on another machine, store or directory), though the one epic in place that says it is `present` all the same. |
| `standing(epic)` | `Standing` | From one reading of the epic: `picks_up`, whether it can be resumed now; `barred`, why not, or `""`, which it also is for an epic that saved no progress (`picks_up` tells the two apart); `line`, the epics of its line, oldest first, each resumed by the next, the last the one to resume; `liveness`, `running` while its lock is held, `stopped` once it is free, `unknown` where nothing can say, never read as ended. Raises `OSError` if its record cannot be read now. |
| `picks_up(epic)` | `bool` | Whether the epic can be resumed now: `standing(epic).picks_up`. |
| `foreign(epic)` | `str` | Reason an imported run cannot be resumed here, or `""`. |
| `state(epic)` | `dict` | Saved `ctx.state` of the epic's own flow, `{}` for none. Raises `OSError` if it cannot be told: the journal cannot be read whole, or is missing for a flow that keeps one. |
| `traced(epic, *, output=None, start=None, end=None)` | `(Path, dict)` | Gathers a Chrome trace of the run and returns its path and content. Written to `output` if given; otherwise the daemon writes it into the epic's `traces/` directory and the path is on the daemon's machine. |
| `transcripts(epic)` | list of `dict` | Transcripts for each session (`key`, `agent`, `actions`). Slow; writes nothing. |
| `timeline(epic)` | `Timeline` | Exomyth timeline: `document`, and `span(id)` for one span whole. Writes nothing. |
| `artifacts(epic)` | list of `dict` | The files registered for the epic, and whether the bytes of each are there. |
| `artifact(epic, digest)` | `bytes` | The bytes of one of them, checked against their digest. |
| `bundled(epic, *, output, artifacts=False)` | `(Path, dict)` | Writes a `.hmzepic` archive with credentials redacted to `output`: a file, or a directory that exists or ends in a separator. `artifacts=True` adds the bytes of the registered files. Returns the archive path and manifest. |
| `imported(archive)` | `str` | Sends a `.hmzepic` archive to the daemon, which imports it into its original workspace. Returns the epic's name. Raises `Refused` if invalid (400) or already present (409). |

`Ran` has `at` (the epic's directory on the daemon's machine), `name`, `flow`, `task`, `workspace`, `began`, `ended`, `how`, `agents`, `sessions`, `called`, `resumable`, `ref`, `envs`, `params`, `budget`, `picked_up`, `profile_flow`, `profile_environment`, `spent`, `backup`, `backed`, `error` (the exception class of `hmz.flows` it ended with, or `""`), `spent_before` (what its line spent before it, in US dollars: `0.0` for an epic that resumed none, `None` for one that resumed one without counting it) and `unread` (why not every session it opened can be read, such as a record that cannot be read whole, or a daemon that does not say, or `""`; `sessions` then holds only those that could be read). `ended`, `how` and `error` are `""` while the epic runs.

See [Trace formats](tracing.md) and [Export and import a run](../user/export.md).

### Backups {#backups}

Access via `Hmz().backups`. The daemon does every backup and fetch. See [Back up to git](../user/backups.md).

| Method | Returns | What it does |
| --- | --- | --- |
| `targets()` | tuple of `Target` | Configured backup targets: `name`, `url`, `branch`, `policies`, `every`, `default`. |
| `defaults()` | tuple of `str` | Default target names for new epics. |
| `push(epic, names=None)` | tuple of `str` | Has the daemon queue a backup of the epic and returns immediately; `()` if there is no target. Raises `Refused` for unknown targets. |
| `wait(seconds=None)` | `bool` | Waits for the backups `push` queued on this object to finish. |
| `state(epic)` | `dict` | Status of the last backup per target: `at`, `ok`, `error`, `why`. |
| `listed(name)` | list of `Stored` | Has the daemon fetch a target and list every epic and chat it holds, oldest first. Blocks. Raises `OSError` if the target is unreachable. |
| `pulled(name, key)` | `str` | Has the daemon download a stored epic, and returns its name. |

## Client {#client}

One session with one daemon, for any call of [the daemon's protocol](daemon.md). Use it as a context manager, or call `close()`.

```python
from hmz.sdk import Client

with Client.local() as client:
    print(client.version, client.call("hosts.list"))
```

| Constructor | What it does |
| --- | --- |
| `Client.local(*, name="", kind="sdk", newest=False, start=True, seconds=10.0)` | Opens a session with this machine's daemon, and starts it if none runs, unless `start` is `False`. `seconds` is how long it is given to answer. `newest=True` has the daemon learn the newest release first. Raises `OSError` if the daemon cannot be reached or started. |
| `Client.named(name, *, kind="sdk", install=False, update=True)` | Opens a session with a [recorded daemon](../user/daemons.md). `install` and `update` are as for [`Remotes`](#remotes). Waits until the daemon is reached or has failed. Raises `LookupError` for an unknown name and `OSError` if it cannot be reached. |

| Member | What it is |
| --- | --- |
| `call(method, params=None, *, idem=None, seconds=None)` | Makes one call and returns its result. `idem` is the key a write is made once under. Raises `Refused` with the daemon's error, or with code 503 if the session has ended, and `TimeoutError` after `seconds`. |
| `heard(listener)` | Calls `listener(method, params)` with every notification, in order, on a thread. A client takes one listener. |
| `wait(timeout=None)` | Waits for the session to end, and returns whether it has. |
| `close()` | Ends the session. Every epic goes on. |
| `version`, `protocol`, `newer`, `device`, `daemon` | The daemon's version and protocol version, a newer release it knows of or `""`, the name of the secret the session was let in by (`local` on a trusted route), and which daemon it is. |
| `standing` | Why what `named` reached is not of this version, or `""`. |

The other attributes group calls for Humanize's own clients and may change in any release. Use `call`.

## Remotes {#remotes}

`Remotes(*, install=False, update=True, kind="sdk")` holds one session with each [recorded daemon](../user/daemons.md). It reaches a daemon when you first ask for it, and again if the session is lost.

`install` says what to do on a machine without Humanize: `False` puts nothing there, `True` installs it, and `None` waits for `answer`. `update` says whether to put the programs of this release beside those of another version there, and use them. A client from a checkout has none to put anywhere, and uses what is there. What it puts there it puts as [`Programs`](../builder/sdk.md#fetch-the-programs) does.

| Method | What it does |
| --- | --- |
| `client(name)` | Returns a [`Client`](#client) of the daemon's session. Closing it keeps the session. Raises `LookupError` for an unknown name, and `RuntimeError` if the daemon is not up within 30 seconds, is `asking`, or failed. |
| `state(name)` | Returns `state`, `detail` and `version`. `state` is `idle`, `connecting`, `asking`, `installing`, `up` or `failed`. |
| `connect(name)` | Starts reaching a daemon, at once if it had failed. Returns its state. |
| `answer(name, install)` | Answers a daemon that is `asking`. Returns its state. |
| `close()` | Ends every session, and every process started for one. |

## Route {#route}

`Route.parse(text)` reads a [route](daemon.md), and raises `ValueError` for text that is none. `str(route)` writes it back. A route has `kind` (`unix`, `tcp`, `ssh`, `wsl` or `p2p`), `host`, `port`, `user`, `path`, `name` and `options`, each empty where the route has none. `trusted` is whether it needs no secret: `unix`, `ssh` and `wsl`.

## Returned types {#returned-types}

Internal types returned by SDK methods, with fields listed in order. These types may change between releases.

| Type | Fields |
| --- | --- |
| `Line` | `flow`, `task`, `agents`, `envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `resume`, `as_json`, `backup` |
| `AgentSpec` | `role`, `harness`, `provider`, `model`, `effort`, `cli`, `nous` |
| `EnvSpec` | `role`, `driver`, `provider`, `workdir` |
| `Opened` | `key` (`<agent>/<n>`), `role`, `agent`, `cli`, `model`, `person`, `env`, `harness` |
| `Offer` | `whose`, `name`, `about` |
| `Declared` | `name`, `ref`, `description`, `resumable`, `resumes`, `agents` (`DeclaredAgent`), `envs` (`DeclaredEnv`, pools included), `params` (a JSON Schema), `remembered` |
| `DeclaredAgent` | `name`, `required`, `auto`, `harness`, `permission`, `skills`, `clis` |
| `DeclaredEnv` | `name`, `required`, `auto`, `cpu`, `memory`, `gpu`, `image`, `pool`, `max_cpu`, `total_cpu`, `max_memory`, `total_memory`, `max_gpu`, `total_gpu`, `max_gpu_memory`, `driver` |
| `LiveCall` | `ref`, `name`, `depth`, `since` (the daemon's monotonic seconds), `id`, `parent`, `task`, `resumable` |
| `Flowverse` | `name`, `url`, `fetched`, `fixed`, `error` (why it lists nothing, `""` for none) |
| `Index` | `verse`, `flows` (`Listed`), `skipped`, `error`; method `find(id)` |
| `Listed` | `id`, `kind` (`flow` or `ref`), `name`, `description`, `url`, `path`, `versions` (`Version`), `chosen`; methods `version(name)`, `default()` |
| `Version` | `version` (a tag, a ref, or `current`), `semver`, `prerelease`, `ref`, `commit` |
| `Installed` | `verse`, `id`, `version`, `commit`, `url`, `path`, `skills`, `called` |
| `Update` | `installed`, `version` |
| `Provider` | `cli`, `name`, `way`, `sets` (variable names, never values), `made`, `models` (model names), `asked`, `serves`, `usable` (whether a turn of its harness runs under it, as the harness's driver says) |
| `Way` | `name`, `about`, `terminal`, `asks` |
| `Asked` | `env`, `about`, `secret`, `fixed` |
| `Model` | `name`, `efforts` |
| `MachineRecord` | `driver`, `name`, `config`, `workdir`, `fallback`, `auto`; property `made` (the config's `made`, or `""`) |
| `MachineDriver` | `id`, `name`, `description`, `source`, `schema`, `discovers`, `said` |
| `Discovered` | `name`, `config`, `saved` |
| `Checked` | `reached`, `said`, `home`, `cpus`, `memory`, `gpus`, `usable`, `gpu_memory`, `runtimes`, `version`, `short`, `nodes` |
| `Nous` | `name`, `tries`, `policy`, `timeout`, `graph`, `then`; property `virtual` |
| `Graph` | `start`, `nodes`; methods `node(id)`, `names()`, `chained()` |
| `Node` | `id`, `use`, `balance`, `among`, `spread`, `on` |
| `Policy`, `Strategy` | `name`, `about` |
| `Ran` | `at`, `flow`, `task`, `workspace`, `began`, `ended`, `how`, `agents`, `sessions`, `called`, `resumable`, `ref`, `envs`, `used`, `params`, `budget`, `picked_up`, `reopened`, `profile_flow`, `profile_environment`, `spent`, `backup`, `backed`, `kind`, `prefer`, `permission`, `title`, `archived`, `workdir`, `env`, `forked`, `adopted`, `updated`, `error`, `spent_before`, `unread`; properties `name`, `chat` |
| `Drove` | `agent`, `backend`, `model`, `effort`, `provider`, `name`; property `spec` |
| `Called` | `flow`, `task`, `record`, `began`, `ended`, `how`, `calls` |
| `Session` | `agent`, `backend`, `provider`, `ident`, `name`, `at`, `flow`, `parent`, `record`, `where`, `harness` |
| `Target` | `name`, `url`, `branch`, `policies`, `every` |
| `Stored` | `key`, `machine`, `workspace`, `epic`, `flow`, `task`, `began`, `ended`, `how`, `head`, `chat` |

See the [Flow API](flows.md) for `Budget` and `Usage`.
