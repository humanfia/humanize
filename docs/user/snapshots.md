---
title: Snapshots and rewind
description: Put an environment's files back as they were at a snapshot a flow took, from the app, the terminal or with git.
---

# Snapshots and rewind

A snapshot records every file of an environment's git worktree at one moment. Flows take snapshots as they run, such as before each round, and rewinding restores the environment to a snapshot.

![A timeline of a run with three snapshots; a rewind goes from now back to the second one, and what came after it is lost](/diagrams/user-snapshots-1.svg)

## What a snapshot holds

Snapshots require git on the environment's machine, and the environment must be inside a git repository.

A flow takes a snapshot only where its code says so. A chat never takes one, and nothing takes them on a timer.

Each snapshot is a git commit stored under `refs/hmz/snapshots/<epic>/<name>`. Taking one moves no branch and changes no file. It captures the whole worktree: tracked files, untracked files, staged changes, and the checked-out commit. It excludes git-ignored files, files in the folder of a submodule that was never initialized, and every `.hmz/` folder, that of another workspace in the same repository too, and a rewind leaves them untouched. Of a `.hmz/` folder that git tracks, a snapshot has what is staged; a rewind restores that to the index and not to the files, so `git status` may show them as changed. `git checkout <ref> -- <folder>/.hmz` brings those files back too. A link of that name is captured like any other link, and a rewind leaves it alone while it leads to a folder. A plain file named `.hmz` is a file like any other, except at the top of the repository and of the workspace, where it is left alone too, as is a link there that leads nowhere, unless the snapshot has a link of that name. Where the snapshot has such a file and there is a `.hmz/` folder now, the folder stays and the file is not brought back. It includes files git was told not to look at, with `git update-index --assume-unchanged` or `--skip-worktree`. Ignored means ignored when you rewind: a file that a newer `.gitignore` covers stays even when the snapshot has an older one, or has its own version of that file. The exception is an ignored pipe or socket: where the snapshot has a file or folder of that name, a rewind may replace it.

A rewind that cannot change a tracked file because its folder is read-only stops half way with an error; make the folder writable and rewind again.

The flow names the snapshot, or defaults to a timestamp such as `20260314T091500.120000Z-a1f3`. `<epic>` is the name of the epic that took it; where that epic was resumed from others, it is the first of them. So reusing a name replaces an earlier snapshot of the same epic, or of one it was resumed from, and never that of another epic. Earlier versions of Humanize kept snapshots as `refs/hmz/snapshots/<name>`: they are still listed, and you can rewind to them.

## In the app

1. Open the environment: in an epic, click **Open its environment** under **Environments** in the Epic panel (with several, the link says how many, and you then pick one in the list); in a chat, click **Changes**.
2. Select the **Changes** tab.
3. Open **Snapshots** at the bottom of the list to see snapshots ordered oldest first.
4. Click **Rewind** next to a snapshot, then click **OK**.

![The Changes tab of an epic's environment in Humanize Desktop, with the Snapshots section open and a Rewind button beside each of three snapshots](/shots/user-snapshots-app.svg)

*Drag the list wider or hover over a cut-off name to read the full name.*

The change list updates to show the worktree as the snapshot had it.

![Rewinding in the app: Rewind is clicked, the page asks first, and afterwards the file the second round added is gone from the changes](/shots/user-snapshots-app-rewind.svg)

Above **Snapshots**, **Commits** shows the branch's last 50 commits (short hash, subject, author, and age) for reference; you can only rewind to snapshots.

With no snapshots, the section says `No snapshots yet.`; if a rewind is refused, it shows the reason. Once the environment has closed, the **Rewind** buttons are disabled. The section is hidden if the environment's machine has no git. For the rest of the tab, see [Files, changes and terminal](environment-panels.md).

## In the terminal

1. Type `/env` and press <kbd>enter</kbd> on an environment, or type `/env workspace` to open the `workspace` role's environment directly.
2. Press <kbd>shift+tab</kbd> until the top line ends in `snapshots` (<kbd>tab</kbd> cycles the other way through the Terminal page, which hands the terminal to a shell).
3. Select a snapshot and press <kbd>enter</kbd>.
4. The page asks `Rewind this environment to <ref>?`, `<ref>` being the snapshot's, and says that every change made since is lost. Choose `Rewind`, or choose `Cancel` to keep everything as it is.

![The Snapshots page of an environment in the terminal interface: three snapshots listed, the first selected](/shots/user-snapshots-terminal.svg)

The page closes and the transcript prints `Rewound the environment to <ref>.`; press <kbd>esc</kbd> to get back to it. If there are no snapshots, the page shows `No snapshots yet.`; a refused rewind prints its reason under the list. An environment without git has no Snapshots page.

![Rewinding in the terminal: a snapshot is chosen, a box asks first, and the transcript says the environment was rewound](/shots/user-snapshots-terminal-rewind.svg)

## From the command line

While a chat or an epic is going in the folder, `hmz env git` lists its snapshots and rewinds to one:

```sh
hmz env git snapshots
hmz env git rewind refs/hmz/snapshots/20260314T091500.120Z-a1b2c3/round-1
```

`rewind` asks before it acts, because a rewind cannot be undone; `--yes` skips the question. It is refused while an agent has an open turn in the environment. Use `--env` to pick an environment other than the first.

Because each snapshot is a git ref in the repository, git reads them at any time:

```sh
git for-each-ref refs/hmz/snapshots
```

![The output of git for-each-ref in the project: one commit for each of the three snapshots](/shots/user-snapshots-cli.svg)

With the ref of a snapshot as listed there:

| To | Run |
| --- | --- |
| See what changed since a snapshot | `git diff <ref>` |
| Take one file back from a snapshot | `git restore --source <ref> -- shop/checkout.py` |
| Delete a snapshot | `git update-ref -d <ref>` |

## From Python

Take and rewind snapshots in a flow through an environment whose role declares `GitEnvMixin`:

```python
with envs["workspace"] as repo:
    ref = await repo.snapshot("before")
    said = await coder.run(task, session=session)
    if "failed" in said:
        await repo.rewind(ref)
```

See [Worktrees, clones and scratch](../builder/worktrees.md).

## Good to know

::: warning
A rewind cannot be undone. Every committed or uncommitted change since the snapshot is lost: the branch resets to the snapshot's checked-out commit, and files added after the snapshot are deleted.
:::

Rewinding is refused while an agent has an open turn in that environment. The error names the role and says `stop it first`; wait for the turn to end or [stop the run](stopping.md).

A rewind changes files only and records an entry in the run's history. Agents keep their sessions and still remember what they did.

Snapshots belong to the repository, not to a single environment, so every environment and worktree in the repository lists the same snapshots. You can rewind an epic's environments only while the epic runs, but the snapshots stay in the repository afterwards: open a chat in the same folder and rewind from its **Changes** tab. Humanize never deletes snapshots; delete the ones you no longer need with git.
