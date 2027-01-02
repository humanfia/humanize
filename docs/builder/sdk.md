---
title: The Python SDK
description: Run flows from a Python program, follow and stop their epics, answer their questions in code, and read back flows, accounts, epics and traces.
---

# The Python SDK

Use `hmz.sdk` to run flows, follow and stop epics, answer questions, and read back records from a Python program. It is included in the `hmz` package and requires Python 3.13 or newer. The SDK starts the daemon but does not fetch it unasked: run [`hmz update --programs`](../user/install.md#programs) after you install or update `hmz`, or [have your program fetch it](#fetch-the-programs). For a step-by-step script, see [Drive Humanize from Python](../tutorials/drive-from-python.md).

Your program starts and follows the epic. The machine's daemon holds it.

## Run a flow

```python
from hmz.sdk import Hmz

hmz = Hmz()
result = hmz.run(
    "github.com/humanfia/basic-flows/goal",
    "Add a coupon code to checkout",
    agents={"worker": "claude/claude-haiku-4-5"},
    budget={"output_tokens": 20000},
).run()
```

Create `Hmz()` to point at the current directory, or `Hmz("/path/to/project")` for another workspace. Creating it reads no files and starts nothing.

Call `hmz.run(flow, task, ...)` to have the machine's daemon check the epic, starting the daemon if needed. It returns an unstarted `Run`. Call `.run()` to start the epic, wait for it to finish, and get the flow's return value.

| Argument | What it takes |
| --- | --- |
| `flow` | Flow name, path, or ref; or a `Flow` object or the module that holds it, which is sent as the path it was imported from. |
| `task` | Task description. |
| `agents` | Mapping of agent roles to `-a` values (after `<role>=`). |
| `envs` | Mapping of environment roles to `-e` values (after `<role>=`). |
| `flow_env` | Where the flow itself runs, as `--flow-env` takes it. Defaults to this machine. |
| `params` | Flow parameters as a mapping or model. Defaults to the flow's defaults. |
| `budget` | Spending limit as a mapping or `Budget`. Required for every flow. |
| `resume` | `True` to resume the newest epic of this flow here that no epic resumed yet, or an epic's name or directory to resume that one. An epic is resumed once. |
| `outworlder` | Object that answers the flow's questions. Defaults to nobody answering. |
| `backup` | Names of backup targets for the epic. Defaults to the default targets. |
| `profile_flow` | `True` to sample the flow's Python code while it runs. |
| `profile_environment` | `True` to profile the programs the agents start. |

If the daemon refuses the epic, `run(...)` raises `Refused` with the message `hmz run` prints, `code`, and `data`. If the daemon is unreachable, it raises `OSError`.

You can also check or run flows in three other ways:

- `hmz.runner(flow, ...)` takes the same arguments except `task` and `outworlder`. It checks the epic and stores the daemon's response in `checked`.
- `hmz.exec(argv)` runs an `hmz run` argument list and returns the flow's result.
- `hmz.read(argv)` parses the argument list without running it.

```python
hmz.exec(
    ["-f", "github.com/humanfia/basic-flows/goal", "-a", "worker=claude/claude-haiku-4-5",
     "-p", "budget.output_tokens=20000", "Add a coupon code to checkout"]
)
```

## Follow and control a run

```python
from hmz.sdk import Hmz

hmz = Hmz()
run = hmz.run(
    "github.com/humanfia/basic-flows/goal",
    "Add a coupon code to checkout",
    agents={"worker": "claude/claude-haiku-4-5"},
    budget={"output_tokens": 20000},
)
run.opened(lambda role, session: print(f"[{role}] {session.cli} {session.model}"))
run.watch(lambda agent, key, event: print(f"  {event['kind']}: {event['text'][:60]}"))
run.start()
run.wait()
print("raised:", run.raised)
print("spent:", run.usage.output_tokens, "output tokens")
print("epic:", run.epic)
```

![A terminal runs python run.py, which prints the session that opened, each event of the turn, then what the run raised, what it spent and the epic's name](/shots/builder-sdk-run.svg)

Register callbacks before calling `start()`. Humanize invokes them from another thread.

| Callback | What it receives |
| --- | --- |
| `run.watch(fn)` | Every session event: agent name, session key, and event dictionary with `kind` and `text`. |
| `run.opened(fn)` | Every opened session before its events: role, and an object with `key`, `role`, `agent`, `cli`, `model`, `person`, `env`, and `harness`. |
| `run.noticed(fn)` | Every notice about the epic as text. |
| `run.printed(fn)` | Every line that the flow prints, or a coding agent's CLI writes to its standard error, as text. |

| Method | What it does |
| --- | --- |
| `run.run()` | Starts the epic, waits, and returns the result or raises. |
| `run.start()` | Starts the epic and returns immediately. A second call raises `RuntimeError`. |
| `run.wait(timeout=None)` | Waits for the epic to end and returns whether it finished. |
| `run.stop()` | Stops the epic without waiting. Safe from any thread. |
| `run.close()` | Stops the epic, forces it if still stopping, and disconnects from the daemon. |

| Property | What it holds |
| --- | --- |
| `flow`, `ref`, `task` | Flow name, canonical ref, and task. |
| `declaration` | Declared roles and parameters. |
| `budget`, `usage` | Allowed budget and current spending. |
| `backup`, `profile_flow`, `profile_environment` | Start options. |
| `names` | Agent name for each agent role. |
| `agents` | Open sessions, oldest first. |
| `attempt` | What this start is called, known before anything is sent. |
| `epic` | The epic's name, once it has one. |
| `running` | Whether the epic is between `start()` and completion. |
| `result`, `raised` | Return value or exception, once ended. |
| `unreadable()` | Budget limits that nothing in this epic can enforce, in words. |
| `strict_cost_caps` | Whether [strict cost caps](../user/budgets.md#strict) hold the epic (`on`), whether they also hold accounted spending (`accounted`), and which layer of the settings decided it (`by`), or `None` where no check answered. |
| `holders` | What would hold each agent role's agent at each of its routes, as the check predicts it (see [The sandbox](../user/sandbox.md#what-the-fence-holds)), or `None` where no check answered. |

A program that must not spend under a cost limit Humanize cannot hold checks `strict_cost_caps` before it calls `start()`:

```python
run = Hmz().run("github.com/humanfia/basic-flows/ralph_loop", task, agents={"coder": "claude/claude-opus-5"}, budget={"cost": 5})
caps = run.strict_cost_caps
if caps is None or not caps.on:
    raise SystemExit("this machine does not hold cost limits strictly")
run.run()
```

`run.run()` responds to how the epic ended:

| The epic | `run.run()` |
| --- | --- |
| finished | returns the flow's return value |
| was stopped | raises `asyncio.CancelledError` |
| ran out of budget | raises the limit's `BudgetExceeded`: `DurationExceeded`, `CostExceeded` or `OutputTokensExceeded` |
| was refused, at the start or as it ran | raises `Refused` with code 409; under strict cost caps, its `__cause__` is `CostUnknown` where a turn spent what could not be counted |
| failed with an exception of `hmz.flows` | raises one of the same name, such as `HarnessThrottled` |
| failed otherwise, crashed, or its daemon went away | raises `RuntimeError` |

The exceptions named after those of `hmz.flows` are classes of the SDK's own: `except hmz.flows.HarnessThrottled` does not catch one. Read `type(error).__name__`, or catch the built-in class it is too, such as `TimeoutError` for `DurationExceeded`.

Because the daemon holds the epic, the epic appears in the app and continues even if your program exits.

![Humanize Desktop shows the epic the script started: the task in the sidebar, the goal flow's worker in the graph, and the figures of what it spent](/shots/builder-sdk-app.svg)

## Answer the person's questions

Pass an `outworlder` object to `run(...)` to answer questions from the flow's `Outworlder` roles.

```python
from hmz.sdk import Ask, Hmz


class Reviewer:
    def away_for(self, role: str) -> bool:
        return False

    async def run(self, ask: Ask, role: str):
        print(f"[{role}] {ask.prompt}")
        if ask.schema is None:
            return "yes"
        return {"verdict": "approve"}


run = Hmz().run(
    "./flows/sign_off",
    "Add a coupon code to checkout",
    agents={"coder": "claude/claude-haiku-4-5"},
    budget={"output_tokens": 20000},
    outworlder=Reviewer(),
)
run.run()
```

Here `./flows/sign_off` is a project flow that asks for a `verdict`. `away_for(role)` returns whether the role is away. `run(ask, role)` receives a question and returns the answer as text, a mapping, or a Pydantic model.

| Field of `Ask` | What it holds |
| --- | --- |
| `prompt` | Question text. |
| `schema` | JSON Schema for the answer, or `None` for plain text. |
| `context` | Context blocks shown before the question, each as JSON. |
| `face` | Hash of the question's face, or `""`. |
| `session` | Asking session as `<role>/<n>`. |
| `errors` | Validation errors from the previous attempt, each as `{"path": [...], "message": ...}`. |
| `model` | Always `None` in an SDK run. |

- The daemon validates the answer against `schema`. Invalid answers are re-asked with `errors` populated, up to three tries total, before the role is treated as away for that question.
- Returning `""` or raising an exception also answers that question as an away role would.
- Define `show(context, session, role)` to receive context the flow displays without asking a question.
- If you omit `outworlder`, all `Outworlder` roles are away.

See [The person as an agent](outworlder.md) for how flows ask questions.

## Look up flows, accounts and nous

Use `Hmz` stores to read and write the settings shown in the app.

```python
from hmz.sdk import Hmz

hmz = Hmz()
for one in hmz.catalog.flows():
    print(f"{one.id:48} {one.description}")
print([role.name for role in hmz.flows.declared("github.com/humanfia/basic-flows/goal").agents])

key = hmz.accounts.way("claude", "key")
hmz.accounts.make("claude", "work", key, {"ANTHROPIC_API_KEY": "not-a-real-key"})
hmz.nous.write(
    "careful", graph=["claude/claude-opus-4-1", "claude/claude-haiku-4-5"], tries=2
)
print([one.name for one in hmz.accounts.all("claude")])
print([one.name for one in hmz.nous.all()])
```

| Store | What you can do |
| --- | --- |
| `hmz.flows` | Inspect a flow's entry points, roles and params, named by its path or its id (`declared`), check resumption support (`resumes`), and list the flow calls active in the daemon (`running`). |
| `hmz.catalog` | List the flows of the public catalogue, or of another by its id (`flows`): each one's id, line and versions. Nothing it lists is fetched. |
| `hmz.accounts` | List accounts (`all`, `find`), inspect sign-in methods and requirements (`ways`, `way`, `asks`), create, sign in or update accounts (`make`, `sign_in`, `correct`, `remove`), copy to compatible coding agents (`serves`, `copies`), parse `NAME=VALUE` lines (`env`), and read or refresh models (`models`, `asked`, `stale`, `ask`). The daemon holds every account; you get the names of an account's variables, never their values. |
| `hmz.nous` | Read nous definitions (`all`, `rule`, `reads`, `entry`, `spec`), write them (`write`, `put`, `retrying`, `then`, `renamed`, `clear`), validate without writing (`check`, `checked`, `graph`, `shown`), and list wait policies, balance strategies, and fault classes (`default`, `policies`, `named`, `strategies`, `faults`). Every read and write goes through this machine's daemon. |
| `hmz.machines` | List saved machines and the drivers they may be of (`kinds`, `drivers`, `all`, `find`), create or update them (`new`, `add`, `write`, `remove`), list what a driver finds on the daemon's machine (`discover`), and have the daemon test them (`check`). |
| `hmz.env_drivers`, `hmz.harness_drivers` | List, install and remove drivers. |
| `hmz.settings` | Read and write workspace and machine settings through the daemon (`get`, `set`, `forget`). `hmz.workspace` holds the project directory. |
| `hmz.installed()` | List the coding agents installed on the daemon's machine, with their models. `hmz.installable()` lists those whose Python packages Humanize has yet to install, `hmz.adding(backend)` says what one is missing or how to install it, and `hmz.ready_to_open(backend)` checks whether one can be picked as the default agent without setup. |
| `hmz.reports()` | Starts error reporting if consented, and returns whether reporting is active. |

See [Publish and version a flow](publishing.md), [Accounts](../user/accounts.md), and [Nous](../user/nous.md) for details.

## Read epics back

```python
from hmz.sdk import Hmz

epics = Hmz().epics
for name in epics.all():
    ran = epics.read(name)
    print(ran.began[:19], ran.flow, epics.ending(name), ran.task)

last = epics.all()[-1]
for session in epics.transcripts(last):
    for action in session["actions"]:
        print(" ", action["category"], action["name"][:56])
where, trace = epics.traced(last)
print("trace:", where.name, trace["otherData"]["slices"], "slices")
archive, manifest = epics.bundled(last, output=".")
print("archive:", archive.name)
```

![A terminal runs python read.py, which lists two epics with their flow, ending and task, then the actions of the last one's session, the trace file it wrote and the archive it wrote](/shots/builder-sdk-read.svg)

Use `hmz.epics` to inspect epics by name. This machine's daemon answers every call:

| Method | What it returns |
| --- | --- |
| `all()`, `every()` | Names of the epics in this workspace or across the machine, oldest first. |
| `read(epic)` | Epic record: flow, task, timestamps, ending, agents, sessions, params, budget, spend, and backups. |
| `ending(epic)`, `going(epic)` | Outcome (`running` if active), and whether the epic may still be running. |
| `tree(epic)`, `sessions(epic)`, `opened(epic)` | Called flows, sessions, and agent session IDs. |
| `resumed(flow)`, `standing(epic)`, `picks_up(epic)`, `foreign(epic)`, `state(epic)` | The epic `resume=True` picks up for a flow; from one reading, whether an epic can be resumed now and why not, the epics of its line and whether its run is going (`picks_up` alone is its first part); why an imported epic cannot be resumed here; and the state its flow saved. |
| `transcripts(epic)` | Everything each session said and did. Reads all logs, so it is slow. |
| `timeline(epic)` | Trace data for the app's Exomyth view, without writing files. |
| `traced(epic, output=None, start=None, end=None)` | Has the daemon gather a Chrome trace (into the epic's `traces/` by default, or to `output`) and returns its path and content. |
| `artifacts(epic)`, `artifact(epic, digest)` | The files the flow kept with `ctx.artifacts`, and the bytes of one. |
| `attempt(attempt)` | Whether the start of that `Run.attempt` made an epic, and its name. |
| `bundled(epic, output=..., artifacts=False)` | Writes a redacted `.hmzepic` archive, with the kept files' bytes where `artifacts` is `True`, and returns its path and manifest. |
| `imported(archive)` | Imports a `.hmzepic` archive and returns the epic's name. |

Use `hmz.backups` to manage git backup repositories. The daemon pushes and fetches:

| Method | What it does |
| --- | --- |
| `targets()`, `defaults()` | Lists configured backup targets and default target names. |
| `push(epic, names=None)` | Queues an epic backup and returns immediately. `wait(seconds=None)` waits for the backups it queued. |
| `state(epic)` | Returns the status of the last backup per target. |
| `listed(name)`, `pulled(name, key)` | Lists epics in a target repository, and downloads one to this machine. |

See [Trace a run](../user/tracing.md), [Export and import](../user/export.md), and [Backups](../user/backups.md).

## Remote daemons

`hmz.daemons` holds the daemons of other machines that this one knows: `all()`, `find(name)`, `write(name, fields, replace=False)`, `remove(name)`, `offered()` for the SSH hosts not yet written, and `imported(wanted)` to write some of them. See [Daemons](../user/daemons.md).

Use `Client.named(name)` for a session with one of them, and `Client.local()` for one with this machine's daemon. `client.call(method, params)` makes any call of [the daemon's protocol](../reference/daemon.md). To hold sessions with several daemons, use `hmz.daemons.remotes()`. See [Client](../reference/sdk.md#client).

## Fetch the programs

`Programs` puts [the daemon's programs](../user/install.md#programs) of the SDK's own release on this machine, checked against the SHA-256 it was released with, and nothing else of the SDK downloads any:

```python
from hmz.sdk import Programs, ProvisionError

try:
    done = Programs("local").provision()
except ProvisionError as why:
    raise SystemExit(f"No daemon: {why}")
print(done.how, done.at)  # "fetched" the first time, and "there" from then on
```

`provision(heard=...)` tells each step and how far the download is. `Programs().probe()` says what is on the machine and changes nothing, and `Programs().remove(keep=1)` removes the programs of all but this release, less those that a daemon, a running flow or the login service still uses and, on another machine, the one that `~/.local/bin/hmz-daemon` or `~/.local/bin/hmz-connector` leads to. An SDK that runs from a checkout has no release to fetch from, and raises `Unfetched`.

`Programs` takes other machines as well: an `ssh://` route, `wsl` or `wsl:<distro>` on Windows, or a `Channel` of your own, whose one method runs a command there. This puts the programs in a container:

```python
import subprocess
from collections.abc import Callable, Sequence
from typing import IO

from hmz.sdk import Programs


class Container:
    def __init__(self, name: str) -> None:
        self.name = name

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        with subprocess.Popen(
            ["docker", "exec", "-i", self.name, *argv],
            stdin=stdin or subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            errors="replace",
        ) as ran:
            for line in ran.stdout:
                if heard:
                    heard(line.rstrip("\n"))
        return ran.returncode


print(Programs(Container("builder")).provision().how)
```

That machine needs a POSIX shell, `tar` and `gzip`, and no Python. It downloads the archive itself; where it cannot, this machine does and sends it over the channel. `source="fetch"` or `source="push"` allows one of the two alone. The programs go where the login shell of the user there has its `XDG_DATA_HOME`.

## Run a project flow

Name a flow of your project by its path. This example runs the flow in
`flows/tidy/`, which has one role named `worker`. Pass the agent name for that role.

```python
from hmz.sdk import Hmz

run = Hmz().run(
    "./flows/tidy", "Add a coupon code to checkout",
    agents={"worker": "claude/claude-haiku-4-5"}, budget={"output_tokens": 20000},
)
print(run.run())
```

## Good to know

- A flow named by an id is fetched on the machine its epic runs on when the epic is checked. A path is sent as written, and taken on the machine of the flow environment: a `Flow` or module you pass is sent as its path on this machine.
- If the daemon connection drops, `Run` reconnects automatically.
- After an epic finishes, `Run` stays attached for up to 60 seconds while backups complete.
- See [SDK](../reference/sdk.md) for all public names and signatures.
