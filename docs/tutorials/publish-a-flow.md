---
title: Publish a flow to a flowverse
description: Put a flow in its own repository, tag a version, point a flowverse at it, then add that flowverse and install, update and switch versions of the flow.
---

# Publish a flow to a flowverse

Put a flow in a repository, tag a version, and point your own flowverse at it. Anyone who adds your flowverse can install and run the flow by name.

![A flowverse holds a ref to a flow repository; adding the flowverse and installing the flow copies its newest v-semver tag onto your machine](/diagrams/tutorials-publish-a-flow-1.svg)

A flowverse is a directory with an `hmz.toml` at its root, here a git repository. It lists flows: ones it holds, and refs to flows pointing at flows kept elsewhere. A ref's versions are the tags of the repository it points at.

## What you need

- Humanize with one coding agent signed in. See [Finish your first task in the terminal](first-task-terminal.md).
- `git` and a GitHub account with two empty repositories: `review-flow` and `flowverse`.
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
id = "review"
name = "Review"
description = "Review the current diff and write the findings to REVIEW.md."

[entries.main]
function = "review:review"
```

Humanize installs only the `review` directory, so you can keep tests and a README alongside it. To write your own flow, see [Write your first flow](first-flow.md).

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

A tag `v<semver>` is a version in order: the newest one is what an install picks and what an update offers.

Run the version directly by URL from any project without installing it:

```sh
hmz run -f 'git+https://github.com/alex/review-flow@v0.1.0#review' -a reviewer=claude/claude-haiku-4-5 -p budget.output_tokens=20000 'the checkout module'
```

![hmz run running the release by its URL: the reviewer runs git diff and writes REVIEW.md](/shots/tutorials-publish-a-flow-exec.svg)

## 3. Point a flowverse at the flow

Create the flowverse repository beside the flow's, not inside it:

```sh
cd ..
mkdir -p flowverse/flows/review
cd flowverse
```

Save this as `hmz.toml`, which says the repository is a flowverse and where its flows are:

```toml
format = "0"
type = "flowverse"
name = "Alex's flows"
flows = "flows"
```

Save this as `flows/review/hmz.toml`, a ref to the flow's directory in its repository:

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
url = "git+https://github.com/alex/review-flow#review"
```

The flow is listed as `review`, the last part of `#review`. Its versions are the repository's tags. Push the flowverse:

```sh
git init -b main
git add -A
git commit -m "review"
git remote add origin git@github.com:alex/flowverse.git
git push -u origin main
```

Your flow is now published. See [Publish and version a flow](../builder/publishing.md) for flows a flowverse holds itself, tags of a repository of several flows, and the official flowverse.

## 4. Add the flowverse and install the flow

Open Humanize Desktop or the `hmz web` page:

1. Click **Flows** in the sidebar, then select the **Flowverses** tab.
2. Click **+** (**Add flowverse**).
3. Enter `git+https://github.com/alex/flowverse` in **URL** and `team` in **Name** (leave **Name** blank to default to the repository name).
4. Click **Add**. A `team` tab appears and lists `review`.
5. Click **Install**.

![The Flows page: the Flowverses tab, Add flowverse, the URL and name typed, Add, then Install on review](/shots/tutorials-publish-a-flow-add.svg)

Adding a flowverse writes a ref to it into your own flows and clones it, without running code. Installing copies the flow at its newest tag onto your machine.

::: warning
Flows are Python code that Humanize imports when it shows, checks or runs one. Install flows only from repositories you trust.
:::

Open the **Installed** tab to see `@team/review`. Click the card to view its declarations, and click **New epic** to start it.

![The Installed tab with the card @team/review v0.1.0 open: its description, its agent reviewer and its environment workspace](/shots/tutorials-publish-a-flow-installed.svg)

Run the installed flow by name from the command line:

```sh
hmz run -f @team/review -a reviewer=claude/claude-haiku-4-5 -p budget.output_tokens=20000 'the checkout module'
```

## 5. Publish an update

Edit the flow, commit, and tag `v0.2.0` as in step 2. The flowverse needs no change.

In the app, go to **Flows** > **Flowverses** > `team` and click the **Fetch** arrow beside the name. The page shows `1 update`, and the card on the **Installed** tab shows `v0.2.0 out`. Open the card and click **Update to v0.2.0**.

![The Installed tab after a fetch: a banner says 1 update, the card says v0.2.0 out, and the pointer is on Update to v0.2.0](/shots/tutorials-publish-a-flow-update.svg)

Fetching asks the flow's repository for its tags again. Your installed flow stays at its version until you click update.

## 6. Switch versions

Open the **Flowverses** tab, select `team`, pick `v0.1.0` in the version list next to `review`, and click **Switch**.

![The team flowverse: review has v0.2.0 installed, v0.1.0 is picked in the release list, and the pointer is on Switch](/shots/tutorials-publish-a-flow-switch.svg)

## 7. Manage flows in the terminal

In `hmz tui`, run `/flow` and press <kbd>enter</kbd>.

1. Press <kbd>tab</kbd> to reach the buttons, then press <kbd>enter</kbd> on **Browse Flowverses**.
2. Press <kbd>tab</kbd> and press <kbd>enter</kbd> on **Add flowverse…**.
3. Type the flowverse's URL, press <kbd>enter</kbd>, type the name, and press <kbd>enter</kbd> twice.

![The Add a flowverse form in the terminal: repository alex/flowverse, name team, and a Done button](/shots/tutorials-publish-a-flow-terminal-add.svg)

To install, update, or switch versions, press <kbd>enter</kbd> on the flowverse, the flow, and the target version. A tick marks the installed version.

Or from the command line:

```sh
hmz flow source add git+https://github.com/alex/flowverse --name team
hmz flow install @team/review --version v0.1.0
```

![In the terminal: /flow lists @team/review at v0.1.0 with v0.2.0 available; Browse Flowverses opens the flowverses, then team, then the releases of review, and enter on v0.2.0 installs it](/shots/tutorials-publish-a-flow-terminal.svg)

## What you did

- Packaged a flow in a git repository and tagged a version.
- Ran the version directly from its git URL.
- Wrote a flowverse's `hmz.toml` and a ref to a flow, and pushed the flowverse.
- Added the flowverse and installed `@team/review`.
- Tagged `v0.2.0`, updated the flow, and rolled back to `v0.1.0`.

## Next

- [Publish and version a flow](../builder/publishing.md): every key of a flowverse's `hmz.toml`, how tags are versions, and the official flowverse.
- [Find and install flows](../user/flows.md): full reference for the Flows page and `/flow`.
- [Test a flow](../builder/testing.md): verify a flow before tagging a release.
- [The catalogue of official flows](https://humanfia.ai/flows/).
