---
title: Publish a flow
description: Put a flow in its own repository, tag a version, run it by its id, and list it in a catalogue.
---

# Publish a flow

Put a flow in a repository, tag a version, and list it in a catalogue of your own. Anyone can then run it by its id, `github.com/alex/review-flow/review`, and find it in your catalogue.

A flow's id is the address of its directory in its repository. A catalogue is a directory of a repository, with an `hmz.toml` at its root, that lists flows by their ids so people can find them; it is for looking alone.

## What you need

- Humanize with one coding agent signed in. See [Finish your first task in the terminal](first-task-terminal.md).
- `git` and a GitHub account with two empty repositories: `review-flow` and `flowverse`, both public.
- Replace the example GitHub user `alex` with your own username.

## 1. Put the flow in its own repository

Create a repository with a subdirectory named after the flow:

```sh
mkdir -p review-flow/review
cd review-flow
```

Save this flow with one `reviewer` agent as `review/review.py`:

```python
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    reviewer: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def review(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Review the current diff and write the findings to REVIEW.md."""
    reviewer = agents["reviewer"]
    session = await reviewer.spawn()
    await reviewer.run(
        f"Write what is wrong with the diff to REVIEW.md.\n\n{task}",
        session=session,
    )
```

Declare it in `review/hmz.toml`:

```toml
format = "0"
type = "flow"
name = "Review"
description = "Review the current diff and write the findings to REVIEW.md."

[entries.main]
function = "review:review"
```

The flow is the `review` directory alone, so you can keep tests and a README alongside it. Its entry point is `main`, which an id without `:ENTRY` runs. To write your own flow, see [Write your first flow](first-flow.md).

## 2. Tag a version

Commit the code, push it, and tag a version:

```sh
git init -b main
git add -A
git commit -m "review 0.1.0"
git remote add origin git@github.com:alex/review-flow.git
git push -u origin main
git tag v0.1.0
git push origin v0.1.0
```

Run that version by its id from any project:

```sh
hmz run -f github.com/alex/review-flow/review@v0.1.0 -a reviewer=claude/claude-haiku-4-5 -p budget.output_tokens=20000 'the checkout module'
```

Humanize fetches the repository at `v0.1.0` on the machine the epic runs on, says which commit it is, and, the first time, that the flow's code runs there as you, outside the sandbox.

::: warning
Flows are Python code that runs as you, outside the sandbox, when you load, check or run one. Run flows only from repositories you trust, and pin a version to run the same code each time.
:::

## 3. List the flow in a catalogue

Create the catalogue's repository beside the flow's, not inside it:

```sh
cd ..
mkdir -p flowverse/verse/review
cd flowverse
```

Save this as `hmz.toml`, which says the repository is a catalogue and where its entries are:

```toml
format = "0"
type = "flowverse"
name = "Alex's flows"
flows = "verse"
```

Save this as `verse/review/hmz.toml`, a ref to the flow by its id:

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
id = "github.com/alex/review-flow/review"
description = "Review the current diff and write the findings to REVIEW.md."
```

Push the catalogue:

```sh
git init -b main
git add -A
git commit -m "review"
git remote add origin git@github.com:alex/flowverse.git
git push -u origin main
```

List it:

```sh
hmz flow list github.com/alex/flowverse
```

It prints `github.com/alex/review-flow/review`, its line, and its version `v0.1.0`. Nothing of the flow is fetched to list it. See [Publish and version a flow](../builder/publishing.md) for tags of a repository of several flows and for the public catalogue.

## 4. Publish an update

Edit the flow, commit, and tag `v0.2.0` as in step 2. The catalogue needs no change.

- `github.com/alex/review-flow/review` runs the repository's default branch, asked for at each start.
- `github.com/alex/review-flow/review@v0.2.0` runs the new version; `@v0.1.0` still runs the old one.

An epic records the commit it used, and goes on with that commit when it is resumed.

## What you did

- Packaged a flow in a git repository and tagged a version.
- Ran the version by its id.
- Wrote a catalogue's `hmz.toml` and a ref to the flow, and listed it.
- Tagged `v0.2.0` and chose between the versions by the id.

## Next

- [Publish and version a flow](../builder/publishing.md): ids, versions, and the public catalogue.
- [Find and name flows](../user/flows.md): the Flows page, `/flow`, and the forms of a flow reference.
- [Test a flow](../builder/testing.md): verify a flow before tagging a release.
- [The catalogue of official flows](https://humanfia.ai/flows/).
