---
title: Plug in your own coding agent CLI
description: Write a small harness driver for a coding agent CLI of your own, install it, and run a flow's turns through it.
---

# Plug in your own coding agent CLI

You write a harness driver: a small Python package that teaches Humanize to drive a coding
agent CLI it does not know. You give it a pretend CLI called `parrot`, put the driver in your
project, install it, and run a flow whose agent role only `parrot` can fill.
The same steps work for a real CLI: only the command the driver builds changes.

A CLI that speaks the Agent Client Protocol needs no driver at all: add it as in
[Add a CLI that speaks ACP](../user/gateways.md#add-a-cli-that-speaks-acp) and Humanize drives it
over the protocol. Write a driver when the CLI speaks something else.

## What you need

- `hmz` installed. If you need to set it up, do
  [Finish your first task in the terminal](first-task-terminal.md) first.
- A project folder, such as `~/shop`. An empty folder works.
- Python 3, to run the pretend CLI.
- Enough Python to read a class with a few methods. Writing a flow is covered in
  [Write your first flow](first-flow.md); this tutorial gives you the whole flow it
  uses.

## 1. Make a CLI to drive

A coding agent CLI that runs once per turn reads a prompt, answers it, and says which session
it was so the next turn can carry the conversation on. `parrot` does exactly that and nothing
else: it reads the prompt on stdin, prints `session <id>` on stderr, and repeats the prompt on
stdout. Given `--resume <id>`, it keeps that id.

Save this as `parrot` in a directory on your `PATH`, such as `~/.local/bin`:

```python [~/.local/bin/parrot]
#!/usr/bin/env python3
"""parrot: a pretend coding agent that repeats what it is told."""

import sys
import uuid

args = sys.argv[1:]
session = args[args.index("--resume") + 1] if "--resume" in args else uuid.uuid4().hex[:8]
prompt = sys.stdin.read().strip()
print(f"session {session}", file=sys.stderr)
print(f"Squawk! {prompt}")
```

Make it runnable and try it:

```sh
chmod +x ~/.local/bin/parrot
echo "hello" | parrot
```

```text
session 9766d101
Squawk! hello
```

The id is random, so yours differs.

## 2. Describe the driver

A harness driver is a directory with an `hmz.toml` at its root. Keep its source under
`.hmz/harnessdrivers/`. You will install a copy after writing the driver.

```sh
cd ~/shop
mkdir -p .hmz/harnessdrivers/parrot
```

Create `.hmz/harnessdrivers/parrot/hmz.toml`:

```toml [.hmz/harnessdrivers/parrot/hmz.toml]
format = "0"
type = "harness-driver"
id = "parrot"
name = "Parrot"
description = "A pretend coding agent that repeats what it is told."

[driver]
object = "parrot_driver:ParrotDriver"
```

| Key | Meaning |
| --- | --- |
| `type` | `"harness-driver"`: this package drives a coding agent CLI. |
| `id` | What you name the CLI by after `-a`, as in `-a coder=parrot/<model>`. |
| `name` | What Humanize shows it as. |
| `driver.object` | `<module>:<attribute>`: the class in `parrot_driver.py` that is the driver. |

Name the module after the driver, `parrot_driver`, not a plain `driver`: every driver's modules
share one namespace.

## 3. Write the driver

The object `driver.object` names has three attributes:

- `profile`: what the CLI is. Its `name` is the driver's `id`.
- `agent`: the class that drives the CLI, holding its sessions.
- `config`: what that class is built from, a frozen dataclass.

Humanize does the rest: it starts the command, feeds it the prompt, reads what it prints and
ends it. For a CLI run once per turn, you subclass `CommandSessionBase` and write two methods:
`_turn`, which builds the command for one turn, and `_read_session_id`, which finds the
session's id in what the first turn printed. A CLI held open over a stream instead subclasses
`StreamSessionBase`; see
[Harness drivers](../builder/harness-drivers.md#the-agent-and-its-sessions).

Create `.hmz/harnessdrivers/parrot/parrot_driver.py`:

```python [.hmz/harnessdrivers/parrot/parrot_driver.py]
from dataclasses import dataclass

from hmz.harnessdrivers import Profile
from hmz.harnessdrivers.engine import AgentBase, AgentConfig, CommandSessionBase


@dataclass(frozen=True, slots=True)
class ParrotConfig(AgentConfig):
    """What a parrot agent is built from: the common settings, nothing more."""


class ParrotSession(CommandSessionBase):
    """One parrot conversation: the command runs once per turn."""

    def _turn(self, prompt):
        argv = ["parrot"]
        if self._id is not None:
            argv += ["--resume", self._id]
        return argv, prompt

    def _read_session_id(self, transcript):
        for line in transcript.splitlines():
            if line.startswith("session "):
                return line.removeprefix("session ")
        raise ValueError("parrot printed no session id")


class ParrotAgent(AgentBase):
    """A parrot agent, holding its sessions."""

    def new(self, cwd=None):
        return ParrotSession(self, cwd)


class ParrotDriver:
    profile = Profile(
        name="parrot",
        aliases=("parrot",),
        home_var="PARROT_HOME",
        home_dir=".parrot",
        logs=(),
        efforts=(),
    )
    agent = ParrotAgent
    config = ParrotConfig
```

| Part | Meaning |
| --- | --- |
| `_turn(prompt)` | Returns the command and the text to write to its stdin. `self._id` is the session's id once the first turn has landed, so every later turn adds `--resume`. |
| `_read_session_id(transcript)` | Reads the id out of everything the first turn printed, stdout and stderr. |
| `ParrotAgent.new(cwd)` | Opens a new session. |
| `Profile(...)` | The facts about the CLI: its id and every name `-a` may call it by, the variable and directory of its home, its log files and its effort levels. `parrot` keeps no logs and takes no effort. |

## 4. Install and check the driver

Review the code before installing it. Humanize can import it when returning the install
result. The following output shows the active drivers.

```sh
hmz driver harness install ./.hmz/harnessdrivers/parrot
hmz driver harness list
```

```text
Harness drivers
  acp           Agent Client Protocol  builtin
  agy           Antigravity            builtin
  claude        Claude Code            builtin
  codex         Codex                  builtin
  cursor-agent  Cursor CLI             builtin
  devin         Devin CLI              builtin
  dsh           DeepSeek Harness       builtin
  grok          Grok Build             builtin
  kimi          Kimi Code              builtin
  litellm       LiteLLM                builtin
  mcode         MiniMax Code           builtin
  mimo          MiMo Code              builtin
  omp           Oh My Pi               builtin
  opencode      OpenCode               builtin
  parrot        Parrot                 user     current
  pi            Pi                     builtin
  qwen          Qwen Code              builtin
```

The installed `parrot` has origin `user`. The project source appears separately under
skipped entries. Show the active driver with this command.

```sh
hmz driver harness show parrot
```

```text
parrot  Parrot  user
A pretend coding agent that repeats what it is told.
Folder            /Users/alex/.local/share/hmz/harnessdrivers/parrot
Object            parrot_driver:ParrotDriver
Aliases           -
Agent mixins      -
Reflective tools  cli, mcp
Environment       Yes
Dependencies      -
Installed         current /Users/alex/shop/.hmz/harnessdrivers/parrot
```

## 5. Run a flow through it

Write a flow whose `coder` role only `parrot` can fill. A role typed as a `HarnessAgent`
subclass with `driver = "parrot"` takes that harness and no other:

```sh
mkdir -p .hmz/flows/ask-parrot
```

```python [.hmz/flows/ask-parrot/__init__.py]
from hmz.flows import (
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    HarnessAgent,
    LocalEnv,
    flow,
)


class Parrot(HarnessAgent):
    driver = "parrot"


class Agents(AgentCollection):
    coder: Parrot


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def ask_parrot(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Tell the parrot the task, twice in one session."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    await coder.run("Again!", session=session)
```

```toml [.hmz/flows/ask-parrot/hmz.toml]
format = "0"
type = "flow"
id = "ask-parrot"
name = "Ask the parrot"
description = "Tell the parrot the task, twice in one session."

[entries.ask-parrot]
function = "__init__:ask_parrot"
```

Run it, filling `coder` with `parrot`. `parrot` has no real models, so any name after the `/`
works:

```sh
hmz run -f @local/ask-parrot -a coder=parrot/parrot-small -p budget.duration=5m \
    "Add a discount code to checkout"
```

```text
⏺ Nammou320 is working
⏺ Squawk! Add a discount code to checkout
⏺ session(31a5c6e3)
Squawk! Add a discount code to checkout
✻ Worked for 1s · Nammou320
⏺ Nammou320 is working
⏺ session(31a5c6e3)
⏺ Squawk! Again!
Squawk! Again!
✻ Worked for 0s · Nammou320
```

Each turn is one run of `parrot`. What it prints comes through as the agent's lines -- stdout as
what it says, stderr as what it is doing -- and the turn ends on its answer. `hmz run` writes the
answers on standard output and the rest on standard error, and the lines just as `parrot` printed
them are in the epic's `host.log`. The second turn carries the same session id: the driver read
it from the first turn and passed it back with `--resume`.

The role is bound to `parrot`, so naming another harness is refused before anything starts:

```sh
hmz run -f @local/ask-parrot -a coder=codex/gpt-5 -p budget.duration=5m "hi"
```

```text
hmz run: error: ask-parrot: 'coder' requires parrot, but got codex
```

A role typed plain `Agent` takes any harness, `parrot` included.

After editing `parrot_driver.py`, run `hmz driver harness install ./.hmz/harnessdrivers/parrot`
again. A chat or an epic under way goes on with the copy it started with.

## What you did

- Made a stand-in coding agent CLI that answers a prompt and keeps a session by its id.
- Described a harness driver for it in `.hmz/harnessdrivers/parrot/hmz.toml`.
- Wrote the driver: a profile, an agent, a config, and a session that builds one command per
  turn and reads the session's id back.
- Checked with `hmz driver harness list` and `show` that Humanize finds it.
- Ran a flow whose role only `parrot` can fill, two turns in one session.

## Next

- [Harness drivers](../builder/harness-drivers.md): every key of the package, the bases for a CLI
  that answers in JSON or stays open, and optional capabilities such as listing models,
  reading logs into a trace and counting what a run spent.
- [Add a CLI that speaks ACP](../user/gateways.md#add-a-cli-that-speaks-acp): drive a CLI with no
  driver at all.
- [`hmz.toml`](../reference/hmz-toml.md#harness-driver): every key of a driver's `hmz.toml`.
- [Write your first flow](first-flow.md): more on the flow this tutorial uses.
