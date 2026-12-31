---
title: Skills and permissions
description: Give a role's agents skills that travel with your flow, and set what each role may read, change and reach on the network.
---

# Skills and permissions

Set `skills` and `permission` on a role class to give its sessions skills and control what they may touch. Every session of the role gets those skills and runs inside that permission fence.

![A role class declares a permission and skills; every session runs its coding agent inside a fence for that permission, with the role's skills in a temporary home; derive gives the same agent a narrower grant](/diagrams/builder-skills-1.svg)

## Declare skills and permissions on a role

In this flow, the coder can edit the project except `vendor/` and stays offline, while the reviewer is read-only and carries a flow skill.

::: code-group

```python [.hmz/flows/guarded/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    Permission,
    deny,
    flow,
    read_only,
)


class Coder(Agent):
    """Changes the project, but not what is vendored in it."""

    permission = Permission(
        preset="workspace-write",
        network=False,
        granular=(read_only("./vendor"), deny("~/.ssh")),
    )


class Reviewer(Agent):
    """Reads the change by the house style and changes nothing."""

    permission = Permission(preset="read-only")
    skills = ("house-style",)


class Agents(AgentCollection):
    coder: Coder
    reviewer: Reviewer


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def guarded(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A fenced coder does the task; a read-only reviewer checks it."""
    coder, reviewer = agents["coder"], agents["reviewer"]
    await coder.run(task, session=await coder.spawn())
    return await reviewer.run(
        "Review the change with the house-style skill.",
        session=await reviewer.spawn(),
    )
```

```toml [.hmz/flows/guarded/hmz.toml]
format = "0"
type = "flow"
id = "guarded"
name = "Guarded"

[entries.guarded]
function = "__init__:guarded"
```

:::

Place the skill directory beside the flow's code:

```text
.hmz/flows/guarded/
├── hmz.toml
├── __init__.py
└── skills/
    └── house-style/
        └── SKILL.md
```

```markdown
---
name: house-style
description: Review a change against this team's house style.
---

Check that every public function has a docstring and a test, and that no price is a float.
```

Run the flow:

```sh
hmz run -f @local/guarded -a coder=claude/claude-haiku-4-5 \
    -a reviewer=claude/claude-haiku-4-5 -p budget.output_tokens=20000 \
    "Add a discount code to checkout"
```

![The command's output: the coder writes shop/discounts.py, its write to vendor/pay.py is refused, then the reviewer lists its skills folder and finds house-style](/shots/builder-skills-exec.svg)

*The coder's write to `vendor/` is refused. The reviewer finds `house-style` in its skills folder.*

The person who runs the flow picks the agent for each role, but cannot change the role's permissions or skills. Point at a role's name on the **New epic** page to see its grants.

![The New epic page for @local/guarded: pointing at the reviewer role shows read-only, goes online, skills: house-style](/shots/builder-skills-role.svg)

## Bundle skills with a flow

Write each skill as a directory containing `SKILL.md`. Set `skills` on the role to a tuple of skill names or git URLs:

| Entry | What the role gets |
| --- | --- |
| `"house-style"` | The skill in the flow's own `skills/house-style/` |
| `"https://github.com/humanfia/flowverse#deep-research"` | The single skill `skills/deep-research` in that git repository |
| `"https://github.com/humanfia/flowverse"` | Every skill under that repository's `skills/` |

An entry with `#` or `://` is read as a git URL. Its scheme is `https`, `ssh` or `file`; `git@<host>:<path>` is `ssh`, and a path is a repository on this machine. A flow that names a skill by any other scheme, such as `http`, is not installed and does not start, but one installed before keeps its skills. A role without `skills` gets none of the flow's skills. One that sets `_skills` or `_permission`, their names before, is refused with `FlowDefinitionError`: write `skills` and `permission`.

hmz resolves a role's skills once per epic, before the role's first turn. If a skill is missing from the flow's `skills/`, a repository cannot be fetched, or a `#<skill>` is not in the repository, hmz raises `FlowDefinitionError` and nothing runs.

![hmz run refuses to start: reviewer names the skill house-style, and the flow's skills folder has none of it](/shots/builder-skills-missing.svg)

For installed flows, installing fetches every skill a role names by a URL written as a string literal into the flow's `skills/`, so runs need no network for skills. For uninstalled flows (in `.hmz/flows/` or from a git ref), hmz fetches URLs into a local cache when a run needs them. A private repository needs a sign-in kept for its host on each user's machine; see [Repositories somebody else names](../reference/environment.md#repositories-somebody-else-names). If the flow's `skills/` and a repository have a skill with the same name, the role gets the flow's copy.

Each session receives its skills in a temporary home directory alongside the user's own skills; `opencode` and `mimo` are pointed at the flow's skills through their configuration instead. Nothing is written to the workspace or the user's skills folders. Where names clash, a flow skill replaces the user's skill of that name, and a skill in the workspace replaces both. See [Skills](../user/skills.md).

## Set file and network permissions

Pass `preset`, `network` and `granular` to `Permission`:

| Field | Values | Default |
| --- | --- | --- |
| `preset` | `"read-only"`, `"workspace-write"`, `"danger-full-access"` | `"workspace-write"` |
| `network` | `True` or `False` | `True` |
| `granular` | a tuple of rules laid over the preset | `()` |

A role without `permission` gets `Permission()`: the agent can write to its workdir, read the rest of the machine, and use the network.

Each preset expands to base rules:

| Preset | Rules |
| --- | --- |
| `read-only` | `read_only("/")` |
| `workspace-write` | `read_only("/")`, `allow(".")` |
| `danger-full-access` | `allow("/")` |

Build `granular` rules with three functions. Each rule covers the path and everything under it:

| Rule | Access | The agent may |
| --- | --- | --- |
| `allow(path)` | `Access.WRITE` | read and write |
| `read_only(path)` | `Access.READ` | read, not write |
| `deny(path)` | `Access.NONE` | neither |

Preset rules run first, followed by `granular` rules in order. For any path, the last matching rule wins. Put wider rules before narrower ones: `(deny("./vendor"), allow("./vendor/ours"))` lets the agent write `./vendor/ours`, while the reverse denies it.

![The coder's four rules in order, the preset's first; each path is decided by the last rule that matches it: /etc/hosts read, ./shop/cart.py write, ./vendor/pay.py read, ~/.ssh/id_ed25519 none](/diagrams/builder-skills-2.svg)

Start every rule path with one of three anchors, which resolve when a session opens:

| Path starts with | Means |
| --- | --- |
| `/` | An absolute path |
| `~` | The home directory of the user the coding agent runs as |
| `.` | The workdir of the environment the turn works in |

A path without an anchor, with `..`, or with a glob (`*`, `?`, `[`) raises `ValueError` when the rule is created.

`network` is separate from the rules. `network=False` blocks network access, including the agent's built-in web search and fetch, even under `danger-full-access`. The agent can still reach its model.

Inspect a `Permission` object to check what it grants:

```python
held = Coder.permission
held.rules                         # the preset's rules, then granular
held.access("./vendor/pay.py")     # Access.READ
held.covers(Permission(preset="read-only", network=False))  # False: it could read ~/.ssh
```

`access(path)` returns the `Access` level for a path (`Access.NONE < Access.READ < Access.WRITE`). `covers(other)` returns true when this permission grants at least what `other` grants across all paths and the network.

See [Permissions](../user/permissions.md) and [The sandbox](../user/sandbox.md) for how limits are enforced.

## Narrow an agent for one job

Call `derive` to create a copy of an agent with a narrower grant. The original agent is unchanged.

```python
scout = coder.derive(
    permission=Permission(
        preset="read-only", network=False, granular=(deny("~/.ssh"),)
    )
)
plain = reviewer.derive(skills=())

await scout.run("List what checkout imports.", session=await scout.spawn())
```

| Argument | Meaning | Left out |
| --- | --- | --- |
| `permission` | What the derived agent may touch | The agent's own |
| `skills` | Which of the agent's `skills` entries it keeps, written as the role wrote them | All of them |

`derive` only narrows. Passing a permission that the agent's own permission does not cover, or a skill it was not granted, raises `CapabilityNotGranted`.

![hmz run stops with CapabilityNotGranted: workspace-write is wider than the read-only permission the reviewer was granted](/shots/builder-skills-widened.svg)

*The flow asked for `workspace-write` on a `read-only` reviewer.*

A derived agent shares the original's sessions, hooks, tools and command lines. Because a session always runs under the grant of the agent that spawned it, spawn the session from the derived agent.

## Test role permissions and skills

What a role grants is on its class, so test it without running anything.

```python
# tests/test_guarded.py
from guarded import Coder, Reviewer

from hmz.flows import Access, Permission


def test_each_role_is_held_to_its_own() -> None:
    held = Coder.permission
    assert held.network is False
    assert held.access("./vendor/pay.py") is Access.READ
    assert held.access("./shop/cart.py") is Access.WRITE
    assert Reviewer.permission == Permission(preset="read-only")
    assert Reviewer.skills == ("house-style",)
```

This tests what the role declares, not that an agent is held to it. Run the flow to see the fence at work. See [Test a flow](testing.md).

## Good to know

- Agents run with approvals bypassed and never ask before acting. Permissions and [hooks](hooks.md) are the only limits. Add `PermissionRequestHookAgentMixin` to a role to let your flow decide each tool request.
- hmz never runs a session wider than its permission. If neither the coding agent nor the machine it runs on can enforce the permission, the turn raises `HarnessSandboxed`. Where every environment of the epic is a directory of this machine, the epic is refused as it starts instead, for a role that nothing here could hold to its declared permission nor to any narrower one, even if the flow never opens a session of that role or catches the error.
- A role with workdir write access can also write `/tmp`, `/var/tmp` and `$TMPDIR`. `deny("/tmp")` does not remove this access, though `deny("/tmp/x")` blocks `/tmp/x`.
- Coding agents always keep access to their own state, sign-in and temporary files, regardless of rules. Their own program stays read-only, even inside their state, unless a rule grants it.
- `cursor-agent` and `mcode` cannot fill a role with `network=False` because their web search runs on vendor servers: the epic is refused before it starts, and `hmz flow check` refuses it. So is a custom CLI that declares no `hosts` (see [Gateways, LiteLLM and custom CLIs](../user/gateways.md)).
- `litellm`, `devin` and custom CLIs get none of the flow's skills: roles filled by them run without them. `dsh` gets them, except when its harness is on another machine (see [Where the harness runs](turns.md#where-the-harness-runs)).
- `skills/` is read from the flow's directory, the one holding its `hmz.toml`.
- A human (`Outworlder`) has no skills. Calling `derive` with a non-empty `skills` on an `Outworlder` raises `CapabilityNotGranted`.
- When calling a subflow, the agent you pass must hold at least the permission the callee's role declares, or the call raises `PermissionTooNarrow`. See [Call another flow](calling-flows.md).
- Copying a flow into a project copies its skills too. See [Publish and version a flow](publishing.md).
- See the [Flow API](../reference/flows.md) reference for full signatures.
