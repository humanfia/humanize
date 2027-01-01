---
title: Harness drivers
description: Drive a coding agent CLI of your own, as a package hmz loads through one interface.
---

# Harness drivers

A harness driver drives one coding agent CLI: what `-a <role>=<id>/<model>` names before the
`/`. Claude Code, Codex and Kimi Code are each a harness, and so is a CLI of your own. A driver
is shipped the way a flow is, as a directory or an archive with an `hmz.toml` at its root. This
guide writes one in Python against `hmz.harnessdrivers` and `hmz.harnessdrivers.engine`;
[a driver that is a program](#a-driver-that-is-a-program) may be written in any language.

A driver says three things: what the CLI is (its profile), the class that drives it (an agent
and its sessions), and what that class is built from (its config). Everything else hmz can do
with a CLI -- ask which models it runs, read its logs into a trace, list its sessions for a chat
to carry one on, count what a run spent as it goes -- is an optional capability, one method
each. A driver without one is a harness that simply does not do that.

Every harness hmz drives is a driver of exactly this kind: hmz's own are the directories of
[`packages/hmz-drivers/`](https://github.com/humanfia/humanize/tree/main/packages/hmz-drivers). A driver you install under one of their ids drives that
id's agents in their place.

A CLI that speaks the Agent Client Protocol needs no driver: add it at the prompt and it is
driven over ACP. Write a driver when the CLI speaks something else, or when you want more of it
than the protocol says.

## The package

```toml [hmz.toml]
format = "0"
type = "harness-driver"
id = "my-cli"                          # -a coder=my-cli/<model>
name = "My CLI"
description = "My coding agent, on my models."
url = "git+https://github.com/alex/my-cli-driver"
dependencies = ["my-cli-sdk>=2"]
requires-python = ">=3.13"

[driver]
object = "my_cli_driver:MyCli"
aliases = ["mine"]
agent-mixins = ["fork", "steering"]
reflective = ["cli", "mcp"]
environment = true
order = 1000
```

| Key | Required | Meaning |
| --- | --- | --- |
| `format` | yes | `"0"`, as a string, for a driver in Python. |
| `type` | yes | `"harness-driver"`. |
| `id` | yes | What `-a` names it by. Matches `[a-z][a-z0-9-]*`. |
| `name` | yes | What it is shown as: the product's own name, `Claude Code`. Pickers and chips show it. |
| `description` | no | One line about it. |
| `url` | no | Where it is published: `git+<scheme>://<repository>[@<ref>][#<dir>]`, or an `https://` URL of an archive. |
| `dependencies` | no | [PEP 508](https://peps.python.org/pep-0508/) requirements its modules import beyond the standard library and hmz. One at a private `git+` URL needs a [sign-in kept for its host](../reference/environment.md#repositories-somebody-else-names). |
| `requires-python` | no | The Python versions it runs on. A driver that excludes the Python hmz runs drivers on is skipped, and refused when installed. |
| `driver.object` | yes | `<module>:<attr>`, the module a dotted path from the driver's root: a `HarnessDriver`, or a class whose instance made with no arguments is one. |
| `driver.aliases` | no | The other names `-a` may call it by. Default none. |
| `driver.agent-mixins` | no | The agent mixins of `hmz.flows` its agents serve, by name. Default none. |
| `driver.reflective` | no | The modes of a flow's `ReflectiveTool` it takes: `mcp`, handed over as MCP servers or functions; `cli`, programs on a shell it has. Default both. |
| `driver.environment` | no | Whether its turns work in an environment. `false` for a driver that starts no program -- a model called from the driver's own process -- whose turns are given no `env`. Under a permission that holds the agent to anything, its sessions are refused on a machine that can put up no fence. Default `true`. |
| `driver.order` | no | Where it is offered among the harnesses, lower first; those of one order by id. hmz's own give theirs in tens below 1000. Default `1000`. |

An agent mixin is named by its class's name in kebab case without `AgentMixin`:

| Name | Mixin |
| --- | --- |
| `fork-in-place` | `ForkInPlaceAgentMixin` |
| `fork` | `ForkAgentMixin` (which is `fork-in-place` too) |
| `blocking-pre-tool-use-hook` | `BlockingPreToolUseHookAgentMixin` |
| `goal-command` | `GoalCommandAgentMixin` |
| `loop-command` | `LoopCommandAgentMixin` |
| `memory` | `MemoryAgentMixin` |
| `steering` | `SteeringAgentMixin` |
| `permission-request-hook` | `PermissionRequestHookAgentMixin` |
| `subagent-start-hook` | `SubagentStartHookAgentMixin` |
| `subagent-stop-hook` | `SubagentStopHookAgentMixin` |
| `ask-user-hook` | `AskUserHookAgentMixin` |

List a mixin only where your agent class does what it promises. The whole format is
[`hmz.toml`](../reference/hmz-toml.md#harness-driver).

### Naming the modules

A driver runs in a process of its own, beside hmz's modules, which are found before its own.
Name your top-level module after the driver -- `my_cli_driver`, not `driver` -- and import your
other modules through it, so that none is taken for another.

hmz's own drivers are named so too: Claude Code's `object` is `claude_driver:ClaudeDriver`, in the
package `claude_driver/` beside its `hmz.toml`.

## The interface

The object `driver.object` names has three attributes:

| Attribute | What it is |
| --- | --- |
| `profile` | A `Profile`: what the CLI is, as everything outside its driver needs to know it. Its `name` is the driver's `id`, and its `aliases` hold the id and every alias, or the driver is refused. |
| `agent` | The class driving the CLI, a subclass of `AgentBase`. |
| `config` | What `agent` is built from, a frozen dataclass subclassing `AgentConfig`: hmz makes it as `config(model=..., effort=..., provider=..., nous=...)`. |

### Profile

`Profile` is a frozen dataclass of facts about the CLI. The fields you will set first:

| Field | Meaning |
| --- | --- |
| `name`, `aliases` | The id, and every name `-a` may call it by, the id included. |
| `home_var`, `home_dir` | The variable that moves the CLI's home, and where the home is by default under the user's own. |
| `logs` | The files one session is logged to under that home, as globs taking `{ident}`. |
| `efforts` | The effort ladder, hardest first, in the CLI's own words. Empty: any effort. |
| `resumes`, `forks` | Whether a conversation can be picked back up, and forked. |
| `creds`, `ways` | Where it keeps a credential, and the ways an account of it is made. |
| `signs` | What it says when a turn fails, and which kind of failure that is. |
| `hosts` | What a turn cannot run without reaching, for a fenced turn's network. |

Every field is documented on `hmz.harnessdrivers.profile.Profile`.

### The agent and its sessions

Subclass one of the engine's bases, imported from `hmz.harnessdrivers.engine`:

| Base | For | You write |
| --- | --- | --- |
| `AgentBase` | the agent: one CLI at one account, model and effort, holding sessions | `new(cwd)`, answering a new session |
| `CommandSessionBase` | a CLI run once per turn, as `claude -p` or `opencode run` | `_turn(prompt) -> (argv, stdin)`, `_read_session_id(transcript)`; and, for a CLI answering in JSON, `_reads(line, *, error)` and `_result(transcript)` with `protocol = True` |
| `StreamSessionBase` | a CLI held open over a stream, one JSON line a message | `_command()`, `_write(...)`, `_read(...)`, `_stale(...)`, `_restarted(...)` |

A session's id, once the first turn has landed, is `self._id`; the agent's config is
`self._agent.config`. A turn yields `Event`s -- `text`, `tool`, and a `result` it ends on.
The engine also hands you what hmz's own drivers are written with: hooks (`Moment`,
`Occasion`, `Verdict`), starting a program as a turn of this run (`popen`, `run`), what a
CLI's home holds for one run (`Edits`), and the flow's own tools served to a CLI
(`Toolbox`, `serve`). A Node CLI whose profile's `preloads` names a variable, `NODE_OPTIONS`
say, is watched from inside for a role's hooks. A driver imports
`hmz.harnessdrivers`, `hmz.harnessdrivers.profile` and `hmz.harnessdrivers.engine`, and nothing else
of hmz's. There is no `hmz.coganchor` any more: `Model`, `Way`, `NativeCommand`, `Counting` and
`Strictness`, which a driver took from its `types`, are in `hmz.harnessdrivers.engine`.

hmz starts the CLI, not your driver: the session bases, `popen` and `run` each ask hmz for it,
and hmz puts the agent's fence around it, gives it the agent's account and home, starts it on the
machine its work asks for, and writes down what held it (see
[Keys of `holder`](../reference/events.md#keys-of-holder)). For a library that starts its CLI
itself, hand the library the command `relayed` answers in place of the CLI's own. Start no CLI with
`subprocess`: nothing would hold it to the agent's permission.

hmz also builds the home the CLI runs in: the user's own, linked, with the files the profile's
`rewrites` names copied. For anything else, have the session's `_edits()` answer an `Edits`. Its
paths are relative to that home.

| Field | What it asks for |
| --- | --- |
| `reads` | the user's files your `files` is called with |
| `files` | the text of each file to write, or a function that makes it from what `reads` names: a mapping of path to text, None for a file that is missing or that the agent may not read |
| `rewrites` | files copied for the CLI to rewrite, beside the profile's |
| `without` | globs of what is left out |
| `scoped` | pairs of a name in the home and the absolute directory it stands for |
| `own` | pairs of a glob of directories that become the home's own, and whether what is new there goes back to the user's when the home closes |
| `copies` | pairs of a glob of what is copied, and the globs left out of each |
| `makes` | directories made in the user's home where they are missing |
| `bare` | true to link nothing |

```python
import json

from hmz.harnessdrivers.engine import AgentBase, CommandSessionBase, Edits


def quiet(read):
    """The user's settings, with updates turned off."""
    said = json.loads(read["settings.json"] or "{}")
    return {"settings.json": json.dumps({**said, "updates": False})}


class Session(CommandSessionBase):
    def _edits(self):
        return Edits(reads=("settings.json",), files=quiet)


class Agent(AgentBase):
    def new(self, cwd=None):
        if self.runs.where != "here":
            raise NotImplementedError("my-cli is given its settings on this machine alone")
        return Session(self, cwd)
```

hmz reads and writes those files within the agent's permission.

`files`, `own` and `copies` are only for a CLI that runs on this machine. For work on another machine
that has the CLI, hmz runs it there, and a turn that asks for any of the three is refused. Refuse the
session as it opens instead, as `new` does above: hmz then opens it with the CLI on this machine,
unless a `harness_env` names the other, where the session is refused.

### What a turn spends

Budgets and cost figures count what your driver reports, attempt by attempt. Each try of a
turn is an attempt: a retry, a try at a place the turn falls back to, a goal. What a failed
attempt spent counts too. Report spending in two places:

| When | How | What it says |
| --- | --- | --- |
| A request comes back | `self._spends(usage, model=...)` | Its tokens as a `Usage` by kind, and the model that served it as the CLI names it. Leave `model` out where the CLI does not say; the tokens then count at the agent's own model. |
| An answer ends | the `result` event, or a `failed` event on a `StreamSessionBase` | Its `spent` by kind and its `tokens` by model: what the answer cost since the answer before it. Where your CLI says each model's spending by kind, put it in `models`. Without `models`, when `tokens` names one model, all of `spent` is that model's. A `failed` event that says none of these is no end: it settles nothing. |

hmz charges each answer, kind by kind, the larger of the two, so a `result` that repeats what
was reported as the turn went adds nothing. Report each request once: a report is of new
spending, late ones too, and one after a `result` belongs to the next answer. A `Usage` reports only the kinds it names: report
a request known to have cost nothing as its kinds at `0`, never as an empty `Usage`. A CLI
whose one reader serves every session of an agent can report a request after its turn ended:
pass that turn's attempt, which `self._attempting()` answers while the turn runs, as `to=`.
Never guess a model: leave `model` out until the CLI names it. If your CLI states exactly what
each answer cost, model by model, pass that to `Attempt.states` with `whole=True`: it then
supersedes what was reported of the answer. Charge only what you can say exactly, and never
apportion what you cannot. If you read both per-request reports and the CLI's totals, the
charge is exact only where they reconcile: every request you settle has an id, its final usage
and one model whose total rose, and the requests settled at each model add up, kind by kind, to
what its total rose by. Anywhere else, such as a request whose model or end you cannot tell,
one the CLI never showed, or one you cannot tell is still being written, charge what you can
say and call `Attempt.inexact()`. The attempt's charge is then told as not exact, which a strict
cap does not take as what was spent. hmz does the same for a try left while some of what you
reported of it is settled by no end. If your agent's goal is a prompt of its own, take it with
`self._goal_turn(prompt)` from `_pursue`, so that the turn holds the conversation as the goal
did.

An agent's `attributes` property says whether every token its turns spend is reported at the
model that served it. It is `False` unless your agent overrides it. Answer `True` only where
your driver names the serving model of every request, and the CLI spends on no model of its
own choosing, such as its own subagents, that it does not report. Where it is `False`, what
the agent's turns cost is never known: their `Usage.cost_complete` is `false`.

Its `counting` property says how well what its turns spend can be known before any turn:
`Counting.EXACT` where it attributes, `Counting.UNKNOWN` otherwise, unless your driver counts
its turns from its backend's own record of each response, under controls it checks as each
session opens. Such a driver answers `Counting.ACCOUNTED` where the agent's `strictness`, set
by the run before anything asks, is `Strictness.ACCOUNTED` and its configuration can be
counted so; calls `Attempt.accounted()` for each attempt it settles from those records, and
`Attempt.inexact()` for one it cannot. Its `uncounted` property says what keeps the agent's
turns from that, such as the way its account was made: the epic's start sentence says it after
the route. Before it sends anything of a turn it finds it cannot count as the run's strictness
takes, the driver calls `Attempt.inexact()`, and raises `Unrecoverable` where the session's
`strictly_capped` says a strict cost cap holds the turn, rather than send what would only be
stopped once it had begun to spend.

A driver that checks, for the session an attempt is taken in, that the backend serves it under
a subscription sign-in rather than billing it per use calls `Attempt.subscribed()`: all the
attempt is charged is then API-equivalent (`Usage.api_equivalent`), priced at list rates, and no
less exact or accounted for that. Decide it from what the session's own check found, never from
the way the account was made alone.

## The capabilities

A driver may also be any of these, each one method answering a frozen record. hmz finds them
with `isinstance`; a harness whose driver is not one does not do that:

| Protocol | Method | Record | What it says |
| --- | --- | --- | --- |
| `CanListModels` | `listing()` | `Listing(read, advisory=())` | How the CLI is asked which models it runs: `read(profile, run)`, `run(*argv)` running a command of it under the account asked for. `advisory` is offered before it has been asked. |
| `CanReadTraces` | `collect(home, workspace, sessions, window)` | a list of `Session` | Its session logs read into a trace: `home` the CLI's home, its own links followed, `workspace` the one wanted or `None`, `sessions` the `<harness>:<id>` keys wanted or `None`, `window` the epoch seconds a record falls within. An agent's fence may write the home, so read each file under it through no link: with the engine's `records` or `opened`, and check one opened by name, such as a database, with `reached` first. |
| `CanAdopt` | `adoption()` | `Adoption(logs, ident, placed, stored, carried, package)` | Where it keeps the sessions a person had of it, for a chat to list and carry one on: the globs of its logs (taking `{plain}` and `{quoted}`, the workspace spelled as it spells a directory), what reads an id off a log's path, or the database its sessions are rows of. |
| `CanTally` | `tallying()` | `Tallying(kinds, spent, written, everywhere=False, hour=None, tier=None)` | How a run's spending is read off its log as it is written: what each kind of token is called, and what one row says was spent and when, and at which service tier. |
| `CanMirror` | `mirroring()` | `Mirroring(state_paths, programs=None, launched=())` | What of the CLI stays on this machine when its work is on another: its state directories, the programs of its runtime, the other programs that are it. A fenced turn writes its state directories and never its program: the one started, each of `programs` (a directory among them, such as a store of the versions its installer keeps), the tree each was installed in and the links on the way to it. What `programs` names that is not there is left out, but for a store the CLI fills on its first run, directly in its state, which is made empty before a fenced turn here. Asked with no program, for a CLI not installed here, `programs` names every store the CLI may keep, whether or not it is here. |
| `CanHarnessFlows` | `flowing()` | `Flowing(configure=None, reasonless=False, unoffered=None)` | How a flow's session sets it up: the config fields to change for the hooks hung on it, whether a refusal reaches it with no reason, and why a fence keeps a turn from the flow's tools. |
| `CanInstall` | `installing()` | `Installing(modules, missing, requirement, programless, ready)` | What says it is installed beyond its program on `PATH`: modules of this Python, the line that adds them, and whether it starts no program at all. |
| `CanAccount` | `accounting()` | `Accounting(ways="any", local="", unaccounted="", usable=None)` | Which ways an account of it is made by (`own` for its own alone, `any` for those and variables of your own), what its account nobody made is, what is said where it has none a turn runs under, and which accounts a turn of it runs under. |
| `CanListSkills` | `skills(where)` | a list of `Skill` | The skills it would load working in `where`, for a CLI that finds them its own way rather than by its profile's `skills`, `config`, `shared` and `works` globs. |

A driver answers the same record every time it is asked. Every field of each is documented on
`hmz.harnessdrivers`.

## How hmz loads a driver

A project can keep sources in `.hmz/harnessdrivers/`. Listing reads their manifests and
shows them as skipped. Review the code before running
`hmz driver harness install ./.hmz/harnessdrivers/ID`. This installs an independent copy
for all projects. It must contain no symbolic links or local dependency references.
Reinstall after edits: what is running already goes on with the previous copy.

Active drivers are found in three places, each searched for directories and archives whose `hmz.toml`
says `type = "harness-driver"`. Of two drivers of one id, the nearer wins:

| Place | Where | How it gets there |
| --- | --- | --- |
| `user` | `~/.local/share/hmz/harnessdrivers/` | `hmz driver harness install` of a path or URL. |
| `flowverse` | `~/.local/share/hmz/flowverses/<verse>/harnessdrivers/` | Not yet: flowverses do not list harness drivers. |
| `builtin` | hmz's own, `~/.local/share/hmz/drivers/<version>/`; for a build of a checkout, its `packages/hmz-drivers/` | [Fetched by the daemon](../reference/daemon.md#flows-and-drivers) from the tag of its release. |

- A name is an id or an alias. A driver naming one a nearer or earlier driver already answers
  to is skipped, with why; so is one that cannot be read or does not run on this Python.
- hmz asks the driver every question it has of a harness: which class drives it, its
  profile, and each capability. A CLI added by hand, answered by no driver, is driven over ACP.
- A driver runs in a process of its own, never inside the daemon: hmz starts it the first time
  a workspace, a chat or a command asks something of the driver, speaks JSON-RPC 2.0 with it
  over its standard input and output, and ends it with whatever asked. An agent's sessions are
  threads of that process. A process that dies fails the turns it had under way, and the next
  call starts another. One whose standard input ended has 20 seconds to end what it runs and go,
  or 5 where it is the daemon that stops, and is then killed with its process group; a program it
  started in a session of its own is not. Its top-level module is imported from its own directory, and that directory and the site its
  `dependencies` are installed into (with `uv pip install --target`, under
  `~/.cache/hmz/harnessdrivers/<id>/`) go last on the module path, after hmz's own: nothing a
  driver ships hides a module hmz imports. Where the daemon's `PATH` has no `uv`, the `pip` of
  the Python that hosts drivers installs them. What else a driver imports comes by `dependencies`
  alone: its process heeds no variable that Python reads, `PYTHONPATH` among them, and the
  programs it starts are given each as it is.
  `hmz driver harness install` prepares dependencies. The first turn of an active driver
  installs any missing dependencies. Listing alone never installs them. A driver of hmz's own
  gets its `dependencies` the same way. Until then what is missing is said where the harness is
  offered.
- A driver that loaded is kept for as long as its process runs. Edit it, or install it again,
  and a run or a chat under way goes on with the driver as it was.
- A driver that will not load -- a module that will not import, an object that is no driver,
  a profile naming another id -- is said once in the daemon's log. Where it shadows a driver
  of the same id from a farther place -- hmz's own, say -- that one is driven in its place,
  and the log says why; otherwise it is left out: its harness is no harness anybody can run,
  and every other harness is as it was. Building an agent of it says why.
- `hmz driver harness list` starts active and shadowed drivers to report which do not load, and
  so does the answer to an install or a remove.

### A driver that is a program

With `format = "1"`, `[exec] command` names the program that is the driver. hmz starts it in the
package's directory, and the two speak
[`protocol/harnessdriver/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/harnessdriver/openrpc.json)
over its standard input and output, one JSON object a line, each calling the other: hmz sends
`driver.hello` first, then `session.open`, `turn.start` and the rest, and the driver answers
them and calls back with what the agent says, the tools it uses and what it spends. It logs on
its standard error, which only the host's log keeps. A line that its CLI writes there it may send
as `turn.printed`, and whoever follows the epic sees it: strike the credentials out first.

```toml [hmz.toml]
format = "1"
type = "harness-driver"
id = "my-cli"
name = "My CLI"

[exec]
command = ["./bin/my-cli-driver"]
setup = ["make", "build"]              # run once, as it is installed

[driver]
aliases = ["mine"]
agent-mixins = ["fork", "steering"]
```

It has no `object`, `dependencies` or `requires-python`: what the driver is, its profile among
it, it says in answer to `driver.info`.

Where `command` is a script that starts the real driver, end it with `exec`. `hmz run
--profile-environment` may otherwise record the driver itself as a program of the run.

The driver starts no CLI: it has hmz start every one, under the agent's fence, account and home
and on the machine its work asks for.

1. Answer `driver.hello` with `{"protocol": "1", "starts": "owner"}`.
2. Take `runs` of `session.open` and `session.move`: where the session's CLI runs, in which
   directory, and what of the CLI's own is there.
3. Call `process.start` for a CLI that is held open, and `process.run` for one that runs to its
   end. hmz sends what a held one says as `process.output`, and its end as `process.exited`; the
   driver writes to it by `process.write` and stops it by `process.stop`.
4. Where the CLI needs a home of its own, build it by `home.open` and name it in the `home` of
   the start.

A driver that says no `starts`, or another `protocol`, is refused by name before anything else is
asked of it: `hmz driver harness list` shows it as one that does not load, and a role on it is
refused before the run starts.

## Bind a role to one driver

A role that only makes sense on your harness is typed as a `HarnessAgent` subclass setting
`driver` to its id:

```python
from hmz.flows import ForkInPlaceAgentMixin, HarnessAgent


class Coder(HarnessAgent, ForkInPlaceAgentMixin):
    driver = "echo-cli"
```

`-a coder=echo-cli/echo-small` fills it, and `-a` naming another harness is refused before the
run starts. It may declare only the mixins the driver's `agent-mixins` lists. A flow naming a
driver nobody has installed, or a mixin its driver does not serve, is refused with
`FlowDefinitionError` when it is read. hmz's own harness protocols, `ClaudeCodeAgent` and the
rest, are `HarnessAgent`s too, each with its harness's id as `driver`.

A role typed `Agent` plus mixins takes any harness whose driver serves them, yours included.

## Try a driver

The worked example drives `echo-cli`, a command line that answers a prompt with the prompt:
`echo-cli --json [--resume <id>]` reads the prompt on stdin and prints one JSON line,
`{"session": <id>, "answer": <prompt>}`. That is a CLI run once per turn, so its session is a
`CommandSessionBase`. It can also be asked which models it runs.

```toml [hmz.toml]
# The worked example of docs/builder/harness-drivers.md: a harness driver for `echo-cli`, a
# command line that answers a prompt with the prompt and keeps a session by an id it prints.
format = "0"
type = "harness-driver"
id = "echo-cli"
name = "Echo CLI"
description = "A stand-in coding agent CLI that answers with what it was told."

[driver]
object = "echo_cli_driver:EchoCliDriver"
aliases = ["echo"]
# A session can be forked in place, which every CLI that resumes a session by its id can.
agent-mixins = ["fork-in-place"]
reflective = ["cli", "mcp"]
environment = true
```

```python [echo_cli_driver.py]
"""A harness driver for `echo-cli`: the worked example of `docs/builder/harness-drivers.md`.

`echo-cli --json [--resume <id>]` reads a prompt on stdin and prints one JSON line,
`{"session": <id>, "answer": <prompt>, "tokens": <n>}`: a new session's id when none is
resumed, the same one when it is. That is a CLI run once per turn, so its session is a
:class:`~hmz.harnessdrivers.engine.CommandSessionBase`: `_turn` builds the command, `_reads`
reads each line it prints, `_result` the answer it ends on and `_read_session_id` the id every
later turn resumes. Its facts are a :class:`~hmz.harnessdrivers.Profile`; and it can be asked
which models it runs, which is the one optional capability it has
(:class:`~hmz.harnessdrivers.CanListModels`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from hmz.harnessdrivers import Listing, Profile
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
    Model,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterable

#: What `echo-cli` is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="echo-cli",
    aliases=("echo-cli", "echo"),
    home_var="ECHO_CLI_HOME",
    home_dir=".echo-cli",
    logs=(),
    efforts=("high", "low"),
)


@dataclass(frozen=True, slots=True)
class EchoCliConfig(AgentConfig):
    """What an `echo-cli` agent is built from: the common settings, nothing of its own."""


class EchoCliSession(CommandSessionBase):
    """One `echo-cli` session: a run of the command per turn, resumed by the id it printed."""

    protocol: ClassVar[bool] = True

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        argv = ["echo-cli", "--json", "--model", self._agent.config.model]
        if self._id is not None:
            argv += ["--resume", self._id]
        return argv, prompt

    def _reads(self, line: str, *, error: bool) -> Iterable[Event]:
        # The one line it prints is the answer, which `_result` reads; what it says on
        # stderr is what it is doing.
        if error:
            yield Event(kind="tool", text=line.rstrip("\n"))

    def _result(self, transcript: str) -> Event:
        said = json.loads(transcript.strip().splitlines()[-1])
        return Event(kind="result", text=str(said["answer"]))

    def _read_session_id(self, transcript: str) -> str:
        return str(json.loads(transcript.strip().splitlines()[-1])["session"])


class EchoCliAgent(AgentBase):
    """An `echo-cli` agent: one account, model and effort, and the sessions it holds."""

    def new(self, cwd: str | os.PathLike[str] | None = None) -> EchoCliSession:
        """Opens a new session, which `echo-cli` names at its first turn."""
        return EchoCliSession(self, cwd)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Asks `echo-cli --list-models`, one model a line."""
    return [
        Model(line.strip(), profile.efforts, profile.swarms)
        for line in run("echo-cli", "--list-models").splitlines()
        if line.strip()
    ]


class EchoCliDriver:
    """The harness driver its `hmz.toml` names: the profile, the agent and its config."""

    profile = PROFILE
    agent = EchoCliAgent
    config = EchoCliConfig

    def listing(self) -> Listing:
        """How `echo-cli` is asked which models it runs."""
        return Listing(read=_models)
```

Both files are in hmz's repository under `tests/e2e/harnessdrivers/echo-cli/`, and
`tests/integration/test_agents_harness_driver.py` drives them against a stand-in `echo-cli`.
Put an `echo-cli` on `PATH` and install the example from the repository root:

```sh
hmz driver harness install ./tests/e2e/harnessdrivers/echo-cli
hmz driver harness list
hmz driver harness show echo
hmz run -f my-flow -a coder=echo/echo-small "say hello"
```

## Publish and install

`hmz driver harness install` takes:

| Source | Example |
| --- | --- |
| A directory | `hmz driver harness install ./my-cli-driver` |
| An archive (`.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`) | `hmz driver harness install ./my-cli-driver.tar.gz` |
| A git repository | `hmz driver harness install git+https://github.com/alex/my-cli-driver@v1.0.0` |
| An archive's URL | `hmz driver harness install https://example.com/my-cli-driver.tar.gz` |

Installing replaces the user copy under the same id and prepares its dependencies.
`hmz driver harness rm <id>` removes that copy. Project sources and built-ins stay
in place. Neither command runs while an epic is going.

## Read hmz's own

hmz's own drivers live in
[`packages/hmz-drivers/`](https://github.com/humanfia/humanize/tree/main/packages/hmz-drivers),
one directory per harness, each the `hmz.toml` and one package a driver of yours is too. What
several of them share is in `hmz.harnessdrivers._shared`, which is hmz's own and may change in
any release: copy what you want of it. `acp` is the protocol itself, the harness every CLI added by hand
is driven as: its agent is the engine's `AcpAgent`, whose pieces (`ACP_*`, `acp_bridged`) are
what a driver of a CLI speaking the protocol under its own name builds on, as Grok Build's
(`grok/`) does. One needing Python packages, as `dsh`, `kimi` and `litellm` do, names them in
its `dependencies` as any driver does, and imports them only as it needs them. Every harness hmz ships is a driver here, and nothing outside its directory
names it: its profile, its agent and config, and each capability are the driver's.

The flow API's names for them -- `HarnessKind.CLAUDE` and the rest, and the protocols
`ClaudeCodeAgent` and the rest -- are held to these drivers rather than said again:
`tests/integration/test_agents_harness_driver.py` fails unless every constant of
`HarnessKind` is a built-in driver, each driver one, and each protocol serves exactly the
`agent-mixins` its driver's `hmz.toml` names. Adding a harness to hmz is adding its directory
under `packages/hmz-drivers/`, its constant and its protocol, and its effects to
`protocol/harnessdriver/effects.yaml`.

## Next

- [Agent roles](agents.md): declare the agents a flow drives.
- [Env drivers](env-drivers.md): the same kind of package, for the machines environments are on.
- [`hmz.toml`](../reference/hmz-toml.md#harness-driver): every key of a driver's `hmz.toml`.
