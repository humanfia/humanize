---
title: Worktrees, clones and scratch
description: Give a flow more places to work than the one directory it was handed, undo a turn that went wrong, and know what is left on disk afterwards.
---

# Worktrees, clones and scratch

A flow gets one working directory per environment role. From that directory, you can derive a git worktree, a throwaway copy, or an empty scratch directory on the same machine. You can also snapshot the directory and rewind it later.

![From one workdir a flow derives a git worktree, a temporary copy and a scratch directory, and snapshots the workdir to rewind it later](/diagrams/builder-worktrees-1.svg)

## Choose a directory type

Declare the mixin for each capability on the role's type. See [Environment roles](environments.md) for how roles and mixins work.

| You want | Declare | Call | Removed |
| --- | --- | --- | --- |
| A new git worktree at any ref | `GitWorktreeEnvMixin` | `derive_worktree(ref=, dir=)` | Never |
| A copy of the workdir as it is now | `TemporaryClonedDirEnvMixin` | `derive_temp_clone(id)` | When the flow ends |
| An empty directory of the flow's own | `ScratchDirEnvMixin` | `derive_scratch(id)` | When the flow ends |
| The workdir put back as it was | `GitEnvMixin` | `snapshot(name)`, `rewind(ref)` | Never |

```python
class Workspace(
    LocalEnv,
    FilesEnvMixin,
    GitWorktreeEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
):
    """The project, and what the flow may derive from it."""
```

Every `derive_…` call returns a new environment on the same machine, with the same role and mixins as the original. Enter it with `with tree:` to have the agents' turns work there. Calling a method without declaring its mixin raises `CapabilityNotGranted`.

The examples below use `workspace = envs["workspace"]` and `coder = agents["coder"]`.

## Derive a git worktree

```python
tree = await workspace.derive_worktree()
```

This adds a git worktree to the repository and returns an environment at the new path. Git's hooks and file system monitor are turned off while the worktree is added. Use this when several agents work on the same repository at once and must not touch each other's files. See [Fan out agents across git worktrees](../tutorials/parallel-worktrees.md) for a full example.

| Argument | Default | Meaning |
| --- | --- | --- |
| `ref` | `None` | What to check out, detached: a branch, a tag, a commit. `None` is what the workdir has checked out. |
| `dir` | `None` | Where to put it: relative to the workdir, absolute, or `~/…` on the machine. `None` is a fresh directory Humanize picks. |

A worktree holds only committed files at `ref`, excluding uncommitted changes from the workdir. The call raises `WorktreeError` if the workdir is not in a repository, git does not know the ref, or `dir` is already taken. It also refuses a `ref` that is empty or starts with `-`.

## Make a temporary clone

```python
with await workspace.derive_temp_clone("try-1"):
    said = await coder.run(task, session=await coder.spawn())
```

This copies the workdir as it is now, including uncommitted and untracked files, and returns an environment at the copy. Use it for an attempt that must leave the project untouched, or when the workdir is not a git repository.

Pass an id to name the copy. Requesting the same id from the same environment returns the existing copy, while requesting it from another environment of the epic raises `TempCloneBusy`. Another epic that uses the same id gets a copy of its own. Call `await workspace.destroy_temp_clone("try-1")` to remove the copy early and free the id; removing a missing copy does nothing. A failed copy raises `EnvError`.

## Make a scratch directory

```python
notes = await workspace.derive_scratch("notes")
await notes.write("try-1.md", said.encode())
```

This returns an environment at an empty directory outside the repository on the same machine. Use it for files the flow keeps for itself, such as notes between rounds. Passing the same id returns the same directory. Declare `FilesEnvMixin` on the role to write files.

Call `await workspace.destroy_scratch("notes")` to remove the directory early. If the directory cannot be created or removed, it raises `ScratchError`.

## Inspect derived environments

Open the running epic in Humanize Desktop and click **Open its 4 environments** to see every derived environment beside the role's own. Each environment shows its own files, terminal, and changes.

![The Environments view of a running epic in Humanize Desktop: the workspace and the worktree, temporary clone and scratch directory derived from it, with the clone selected](/shots/builder-worktrees-app.svg)

*The agent's turn is working in `workspace#temp_clone(try-1)`.*

## Snapshot and rewind

Declare `GitEnvMixin` to snapshot and rewind the workdir using git:

| Call | What it does |
| --- | --- |
| `snapshot(name=None)` | Records the whole worktree as a commit under `refs/hmz/snapshots/<epic>/<name>` and returns that ref. Nothing checked out moves and no file changes. `<epic>` is the name of the epic, or of the first one of its line where it was resumed. A name the line already used is replaced; that of another epic is not. Without a name, Humanize picks one from the UTC time. |
| `rewind(ref)` | Puts the worktree back as the ref has it. Takes what `snapshot()` returned, or any ref git knows, such as `HEAD~1`, a branch or a tag. |
| `snapshots()` | Lists the snapshot refs kept in the repository, oldest first, those of other epics too. Every worktree of the repository shares them. |

This flow snapshots the project, runs the agent, and rewinds if the tests fail.

::: code-group

```python [.hmz/flows/guarded/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    GitEnvMixin,
    LocalEnv,
    ShellEnvMixin,
    flow,
)

CHECK = ["python3", "-m", "pytest", "-q"]


class Agents(AgentCollection):
    coder: Agent


class Workspace(LocalEnv, ShellEnvMixin, GitEnvMixin):
    """The project. The flow may run programs in it and put it back."""


class Envs(EnvCollection):
    workspace: Workspace


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def guarded(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> bool:
    """Try the task, and put everything back if the check fails."""
    coder, workspace = agents["coder"], envs["workspace"]
    before = await workspace.snapshot("before-task")
    await coder.run(task, session=await coder.spawn())
    status, _, _ = await workspace.exec(CHECK)
    if status == 0:
        print("check passed: change kept")
        return True
    await workspace.rewind(before)
    print(f"check failed: rewound to {before}")
    return False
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

Run the flow on a task where the agent's edit breaks a test:

```sh
hmz run -f @local/guarded -a coder=claude/claude-haiku-4-5 -p budget.duration=30m "Add a discount code to checkout"
```

![hmz run running the guarded flow: the agent edits shop/cart.py and writes NOTES.md, then the flow prints that the check failed and which snapshot it rewound to](/shots/builder-worktrees-rewound.svg)

The rewind removes both the edit and the new file:

![git status after the run: on branch main, nothing to commit, working tree clean](/shots/builder-worktrees-clean.svg)

Rewinding restores the checked-out commit, the index, and every file, returning untracked files as untracked. It moves the checked-out branch to that commit, losing any commits made after the snapshot. It also removes files not in the snapshot (including nested repositories) and abandons any in-progress merge, cherry-pick, or revert. It never records, writes or removes files that git ignores at that moment, nor any `.hmz/` directory of the working tree, whether git tracks it or not: a snapshot has of one only what the index has, and after a rewind `git status` shows where a tracked one differs. `git checkout <ref> -- <directory>/.hmz` puts that one back, and `git clean -fd -- <directory>/.hmz` removes what git does not track there. A link of that name is recorded like any other link, and a rewind leaves it alone while it leads to a directory. A plain file named `.hmz` is recorded, written and removed like any other file, except at the top of the repository and in the workdir itself, where it is left alone too, as is a link there that leads nowhere, unless the snapshot has a link of that name. Where the snapshot has such a file and there is a `.hmz/` directory now, the directory stays and the file is not written. What a merge stashed for itself (`--autostash`) goes to the stash list.

A snapshot also records edits to files git was told not to look at (`git update-index --assume-unchanged` or `--skip-worktree`) and files that are there although a sparse checkout leaves them out. Rewinding to a commit that is no snapshot leaves such marked edits alone, since they are recorded nowhere.

`snapshot`, `rewind`, and `snapshots` raise `RewindError` when the workdir is not in a git worktree, the snapshot name is not a valid git ref name, or git does not recognize the ref. `rewind` raises it, before it changes anything, where it could not leave an ignored file alone or could not remove a directory, and names which. It also does so for a file that may be yours or left by an earlier rewind that nobody saw end, as when the machine went down: remove the file, or `touch` it (for a symbolic link `touch -h` it, or make it anew) to keep it, and rewind again. Where that machine lost its own list of what to leave alone, the error names the list: copy elsewhere what is yours and in no commit, remove the list, and rewind again. A tracked file to change in a directory you may not write to ends a rewind half way: make the directory writable, and rewind again. An ignored socket or pipe may be replaced where the commit has a file or directory by its name. `rewind` also refuses a ref that is empty or starts with `-`.

While a session of another epic or chat has a turn open in the worktree, `rewind` changes nothing and raises `RewindError`, which names that epic or chat. A turn in a worktree of its own elsewhere does not count, nor does one of an agent of your own epic: end that yourself before you rewind. A turn that another epic or chat is to begin on the same machine meanwhile waits until the rewind is over. `rewind` also raises where Humanize cannot tell who is working there, as when a host does not answer.

You can also rewind to these snapshots manually while the flow runs. See [Snapshots and rewind](../user/snapshots.md).

## Storage and cleanup

Humanize stores derived directories under `envs/` in its state directory, `~/.local/state/hmz` (or `hmz` in `XDG_STATE_HOME` when set), on the environment's machine.

| Kind | Directory under `envs/<workdir name>-<digest>/` | Removed |
| --- | --- | --- |
| Worktree without `dir` | `worktrees/<ref>-<random>/` | Never. Remove it with `git worktree remove`. |
| Temporary clone | `clones/<id>-<epic>-<digest>/` | When the flow call that made it ends |
| Scratch directory | `scratch/<id>-<epic>-<digest>/` | When the flow call that made it ends |
| Snapshot | A ref in the repository, not a directory | Never. Remove it with `git update-ref -d`. |

While the flow runs, all three directories exist on disk:

![find lists three directories under envs in the state directory while the flow runs: a clone try-1, a scratch directory notes and a worktree](/shots/builder-worktrees-kept-running.svg)

`<epic>` is the first epic of the line, as in a snapshot's ref. A long name is cut off before the digest.

When the flow ends, only the worktree remains:

![find lists one directory under envs in the state directory after the flow ended: the worktree](/shots/builder-worktrees-kept-after.svg)

Clones and scratch directories stay until the flow call that created them and all child flows finish, or until you stop the epic. The flow waits up to 30 seconds for this cleanup; a slower one finishes in the background.

A [resumable flow](resumable.md) keeps its clones and scratch directories when the epic ends. A resumed run that asks for the same id gets the same directory, and a run that is not resumed makes its own, so destroy unneeded directories yourself: Humanize does not remove those that no run resumes.

## Test it

Put what the flow does with the directories in a function that takes the environment, and call it with a stand-in whose `derive_worktree` returns another stand-in: [Fan out agents across git worktrees](../tutorials/parallel-worktrees.md#_4-test-it-without-an-agent) tests one that way, without git. What Humanize derives is real only in an epic: to test that, run the flow in a copy of the project you can throw away. See [Test a flow](testing.md).

## Good to know

- `GitWorktreeEnvMixin` and `GitEnvMixin` require `git` on the machine's PATH and an existing git repository in the workdir. Humanize does not initialize repositories, and refuses the flow with `CapabilityMissing` before running if `git` is missing.
- A temporary clone requires only `sh` and `cp`, unless the workdir is a linked git worktree, which also requires `git`.
- Deriving a worktree does not move existing agent sessions into it. Take the next turn inside `with` the worktree, and see [Machines and moving sessions](machines.md) for which agents can move conversations across directories.
- Worktrees are not cleaned up automatically, so deriving one per round leaves one per round on disk. Pass a fixed `dir` and remove it yourself, or use a temporary clone.
- In a container that Humanize starts for the environment, derived directories live inside the container and are removed with it.
- Type code that only snapshots and rewinds against `RewindableEnvMixin`, the interface `GitEnvMixin` implements, while still declaring `GitEnvMixin` on the role.
- To use a plain subdirectory under the workdir, with `SubdirEnvMixin` alone, call `derive_subdir` as shown in [Environment roles](environments.md).
