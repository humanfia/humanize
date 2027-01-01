---
title: Tools the agent can call
description: Give an agent a tool or a command-line program whose every call runs a function of your flow, and test both without a real agent.
---

# Tools the agent can call

Reflective tools let an agent call back into your flow. When the agent invokes the tool or runs the program, a Python function in your flow answers.

![An agent calls a tool or runs a program, and a function in the flow's process answers it](/diagrams/builder-tools-1.svg)

A `ReflectiveTool` has one of two modes:

- `mcp` (the default): the agent calls the tool by name with typed arguments.
- `cli`: the agent finds a program on its `PATH` and runs it from its shell. Use it when a shell program is more natural, or when the harness cannot be given tools.

## Declare a tool and a command line

Declare reflective tools on the agent role. Save this flow as `.hmz/flows/triage/__init__.py` to give its `triager` an `owner` tool and a `tix` program:

```python
import pydantic

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    ReflectiveCommand,
    ReflectiveTool,
    flow,
)

OWNERS = {"shop/checkout.py": "payments", "shop/cart.py": "storefront"}


class File(pydantic.BaseModel):
    path: str = pydantic.Field(description="A file of this repository.")


def owner(asked: File) -> str:
    return OWNERS.get(asked.path, "nobody")


tickets: list[str] = []


class Ticket(pydantic.BaseModel):
    title: str = pydantic.Field(description="What the ticket says.")
    urgent: bool = pydantic.Field(False, description="Whether it jumps the queue.")


def file(ticket: Ticket) -> str:
    tickets.append(("urgent: " if ticket.urgent else "") + ticket.title)
    return f"filed #{len(tickets)}"


def listed() -> list[str]:
    return tickets


class Triager(Agent):
    tools = (
        ReflectiveTool("owner", "Says which team owns a file of this repository.", owner, File),
        ReflectiveTool(
            "tix",
            "Files and lists the tickets of this run.",
            mode="cli",
            commands=(
                ReflectiveCommand("file", "Files a ticket.", file, Ticket),
                ReflectiveCommand("list", "Lists the tickets filed so far.", listed),
            ),
        ),
    )


class Agents(AgentCollection):
    triager: Triager


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def triage(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> list[str]:
    """Find what is wrong and file a ticket for the team that owns it."""
    triager = agents["triager"]
    tickets.clear()
    prompt = (
        f"{task}\n\nCall the `owner` tool to find the team that owns a file. "
        "File each problem with `tix file`; `tix --help` says how."
    )
    await triager.run(prompt, session=await triager.spawn())
    return list(tickets)
```

Then describe it in `.hmz/flows/triage/hmz.toml`, beside it. Use the `id` with the project prefix to run it as `@local/triage`.

```toml
format = "0"
type = "flow"
id = "triage"
name = "Triage"

[entries.triage]
function = "__init__:triage"
```

Set `tools` to a tuple of `ReflectiveTool`, in either mode; no mixin is needed. Tell the agent in the prompt that the tool and program exist, and it decides when to call them.

Run the flow:

```sh
hmz run -f @local/triage -a triager=claude/claude-haiku-4-5 \
    -p budget.output_tokens=20000 "The build is red: find out why"
```

![The command's output: the agent runs pytest, calls mcp__humanize__owner, runs tix --help and tix file, then says it filed ticket 1 for payments](/shots/builder-tools-exec.svg)

*Claude Code names the tool `mcp__humanize__owner`. `tix` is a `Bash` command.*

Open the agent's session in the app to see each call and the flow's reply.

![The agent's transcript in the app: the owner tool answered payments, tix --help printed its usage, and after tix file the agent says it filed #1](/shots/builder-tools-app.svg)

*`payments` and the usage text came from the flow's functions.*

## Write a tool

`ReflectiveTool(name, about, call, takes)` makes an `mcp`-mode tool; `takes` is optional:

| Field | Meaning |
| --- | --- |
| `name` | Tool name. Each name is used once per role, across both modes. |
| `about` | One-sentence description. This is all the model sees about when to use the tool. |
| `call` | Your function (`def` or `async def`). It receives an instance of `takes`, or no arguments when `takes` is `None`. |
| `takes` | A pydantic model for the arguments, or `None`. The agent receives its JSON Schema: fields, types, required flags, and each `description`. |

The function runs on the flow's event loop while the agent's turn waits. It can do anything the flow can: read a file, run another agent, or call another flow.

The return value determines what the agent reads:

| The function | The agent reads |
| --- | --- |
| returns a `str` | the string |
| returns `None` | `done` |
| returns anything else | the value as JSON |
| raises | that the tool failed, with the error. The turn and the flow continue. |

## Write a command line

`mode="cli"` puts a program named `name` on the agent's `PATH`. It takes one of two shapes:

- A program of one command: `ReflectiveTool(name, about, call, takes, mode="cli")`. Its flags come from `takes`, and running it calls `call`.
- A program of subcommands: `ReflectiveTool(name, about, mode="cli", commands=(...))`. Each `ReflectiveCommand(name, about, call, takes)` defines one subcommand.

The agent inspects either with `--help`:

![A terminal running tix --help, tix file --help, tix file with no title, which prints the usage and an error, and tix file --title, which prints filed #1](/shots/builder-tools-cli.svg)

*Humanize generates the help text from the `Ticket` model.*

Each field of a `takes` model becomes a flag:

| Field in the model | Option |
| --- | --- |
| any field | `--name`; `max_items` becomes `--max-items`. Its `description` is the help text. |
| no default | required |
| a default | optional; the help shows the default |
| `bool` | `--urgent` and `--no-urgent` |
| `list[...]` | several words: `--labels a b` |
| `Literal` or an `Enum` | one of its values |

The model validates the input, so passing `--max-items abc` to an `int` field returns a usage error.

The program exits like a standard CLI:

| What happens | Output | Exit status |
| --- | --- | --- |
| `--help` | the help | 0 |
| unknown command, missing or invalid option | usage and the error, on stderr | 2 |
| the function returns a `str` | the string | 0 |
| the function returns `None` | nothing | 0 |
| the function returns anything else | the value as JSON | 0 |
| the function raises `SystemExit(n)` | nothing | `n` (a string instead of a number is printed on stderr, with status 1) |
| the function raises anything else | the error, on stderr | 1 |

Non-zero exits do not fail the turn. The agent reads the output and exit status and continues.

`ReflectiveTool(...)` raises `ValueError` when its parts do not fit its mode:

- Any mode: `mode` is neither `mcp` nor `cli`, or `call` is given but is not callable.
- `mcp`: the name is empty, `call` is missing, or `commands` is given.
- `cli`: the name is empty, starts with `.` or `-`, or contains characters other than letters, digits, `.`, `_`, and `-`; not exactly one of `call` and `commands` is given; `takes` is given with `commands`; or two commands share a name.

## Check which harnesses work

`hmz.flows.REFLECTIVE_MODES` maps each harness to the modes it takes. `mcp` mode works on every harness. `cli` mode works on every harness except `litellm`, which has no shell: a `LiteLLMAgent` role with a `cli`-mode tool fails to load, and `-a` refuses `litellm` for any other role with one.

| | Harness (`-a`) |
| --- | --- |
| `mcp` and `cli` | `claude`, `codex`, `cursor-agent`, `opencode`, `mimo`, `qwen`, `grok`, `pi`, `omp`, `agy`, `dsh`, `kimi`, `mcode`, `devin`, `acp` |
| `mcp` only | `litellm` |

On `litellm`, `mcp`-mode tools are offered as functions in the chat completion. When the model calls one, Humanize runs it in the flow, sends the answer back, and asks again; the turn ends on the first completion that calls no tool. Every completion counts toward the turn's tokens and budget. A turn whose 100th completion still calls tools fails.

On `cursor-agent`, `mcp`-mode tools reach the agent as an MCP server in its user-level `mcp.json`, written into a private copy of its home for each turn, so Cursor runs it without a per-project approval and does not approve the workspace's own `.cursor/mcp.json` servers with it. A turn in a fence runs with `--force`, so the model calls the tools without asking. An agent with no permission runs without `--force`, where Cursor's print mode declines each tool call, so offering it tools raises `Unserved`.

A custom ACP CLI that says in its handshake that it starts no MCP server over stdio fails the turn with `HarnessUnrecoverable` while the role offers `mcp`-mode tools.

A role typed as one harness's protocol with a mode that harness lacks raises `FlowDefinitionError` when the flow loads. Any other unsupported harness is rejected before the first turn. See [Agent roles](agents.md) for the harness protocols.

## Test without an agent

A tool's function is one of yours: call it. To run a `cli`-mode tool as the agent would, call `ReflectiveTool.run(argv)` with the arguments after the program name. It returns `(status, stdout, stderr)`, and its functions must be synchronous `def` functions.

```python
# tests/test_triage.py
from triage import File, Triager, owner, tickets

_, tix = Triager.tools


def test_the_owner_of_a_file() -> None:
    assert owner(File(path="shop/checkout.py")) == "payments"
    assert owner(File(path="README.md")) == "nobody"


def test_a_ticket_is_filed() -> None:
    tickets.clear()

    assert tix.run(["file", "--title", "total() ignores the coupon", "--urgent"]) == (
        0,
        "filed #1\n",
        "",
    )
    assert tickets == ["urgent: total() ignores the coupon"]


def test_a_ticket_needs_a_title() -> None:
    status, _, why = tix.run(["file"])

    assert status == 2
    assert "--title" in why
```

Call `ReflectiveTool.schema()` on an `mcp`-mode tool to inspect the JSON Schema given to the agent. Whether an agent reaches for a tool is up to the agent: run the flow to see. See [Test a flow](testing.md).

## Good to know

- Every session of a role gets its reflective tools, and an agent created with `derive` keeps them. When you pass the agent to a subflow, the subflow's role definition replaces them.
- Tool and command functions live at module scope, so state like `tickets` persists across runs in the same process. Clear module state at the start of the flow.
- Reusing a tool name on the same role raises `FlowDefinitionError` when the flow loads. So does setting `clis`, `_clis` or `_tools`, the names before `tools` took every reflective tool: put a command line in `tools` as `ReflectiveTool(..., mode="cli")`.
- Reflective tools of both modes work wherever the harness runs, including an SSH host or a container chosen with `harness_env`, but for the harnesses named below. The function still runs in the flow's process. Wherever the CLI runs, the agent reaches it through the `coganchor` program the turn's cog puts first on the CLI's `PATH`, beside one program per `cli`-mode tool, and the cog carries each call back to the flow. See [Where the harness runs](turns.md#where-the-harness-runs).
- On `grok`, a role with `mcp`-mode tools cannot run the first turn of a fork, a turn with the network off, or an agent set up with web search off or another setting only `grok -p` takes, because `grok -p` takes no MCP server. Each raises `HarnessUnrecoverable` naming which. A turn with an `output_schema` or a read-only permission runs with the tools: the schema is asked for in the prompt, and the fence holds the permission.
- On `agy`, `mcp`-mode tools reach the agent as a plugin in a directory that Humanize makes for the session, under `XDG_RUNTIME_DIR` or in the temporary directory. agy runs its commands in whichever of its directories comes first by name, so a turn with these tools raises `HarnessUnrecoverable` in a working directory that sorts after both, such as one under `/var` or `/workspace` where the temporary directory is `/tmp`.
- `mcp`-mode tools are offered to `agy` only where this machine starts it, and to `cursor-agent` anywhere but on the machine of the work. With no `harness_env`, Humanize runs them here for a session with such tools. A `harness_env` where they are not offered raises `UnsupportedOperation`: on any other machine for `agy`, and on the machine the turn works on, where that is not this one, for `cursor-agent`.
- To answer free-form questions the agent asks the user, use the `on_ask_user` hook instead of a reflective tool. See [Hooks](hooks.md).
