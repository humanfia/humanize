---
title: Find and name flows
description: Name a flow by its path or its id, look through the catalogue, keep your own, and start one from a chat line.
---

# Find and name flows

Humanize ships with no flows, and installs none. You name a flow each time you start one: by a path to its folder, or by an id, the address of its folder in a git repository.

## Name a flow

| Form | What it names | Example |
| --- | --- | --- |
| A path | The folder of a flow on the machine it runs on. It begins with `./`, `../`, `/` or `~/`, or is `.` or `..`. | `./flows/review` |
| An id on GitHub | A folder of a repository on GitHub: owner, repository, then the folder. | `github.com/humanfia/basic-flows/goal` |
| An id elsewhere | A folder of a repository on another host: the repository, then `//` and the folder. | `git.example.com/team/flows//review` |

- Add `@<version>` to an id to pin a tag, a branch or a whole commit: `github.com/humanfia/basic-flows/goal@v1.0.0`. Without one, the repository's default branch is used.
- Add `:<entry>` to name an entry point other than `main`: `./flows/review:fix`, `github.com/humanfia/basic-flows/goal@v1.0.0:main`. Without one, the entry point is `main`.
- A short name, such as `goal`, names no flow. `hmz run -f goal` exits with status `2`, and says how an id is written. Where your folder holds a directory `goal` with an `hmz.toml`, it also says to write `./goal` to run that code instead.
- A flow named by an id is fetched with git over `https` on the machine its epic runs on, and kept there by commit. A flow named by a path is read where it is, each time it is loaded, and nothing of it is copied to another machine. See [Security](security.md#good-to-know).

The full rules are in the [command-line reference](../reference/cli.md#flow-references).

Chat requires no flow. See [Chat with an agent](chat.md).

## The catalogue

The catalogue lists flows to look at: each one's id, a line about it, and the tags of its repository. The public catalogue is the repository `github.com/humanfia/flowverse`; browse it at [humanfia.ai/flows](https://humanfia.ai/flows/). A catalogue is for looking alone: being listed in one is no review, and nothing it lists is fetched or run until you start it or press to load it.

```bash
hmz flow list                                   # the public catalogue
hmz flow list git.example.com/team/catalogue    # another one, by its id
```

## The Flows page

In the app, click **Flows** in the sidebar. In the terminal, press <kbd>ctrl+l</kbd>, or type `/flow`. The page lists the flows of the catalogue; you can also type a path or an id.

A flow you pick or type is shown from its `hmz.toml` alone: its name, its entry points and the line about each. No code of it is fetched or run until you press to load it, or to start an epic of it. Beside that button the page says where the flow is, the path, or the host, repository, folder and version, the machine it would run on, and that its code runs there as you, outside the sandbox. Once loaded, it shows the flow's agent roles, environments and params, and what was fetched.

## Keep your own flows

Keep a flow, a folder whose `hmz.toml` declares it, wherever you like, and name it by its path: `./flows/review` for one in your project, `~/flows/review` for one of your own. Humanize reads it from that path each time it is loaded, so your changes take effect on the next run. To build one, see [Write your first flow](../tutorials/first-flow.md) and [Anatomy of a flow](../builder/flow.md).

To change a published flow, clone its repository and name the copy by its path, or publish your own and name it by its id. See [Publish and version a flow](../builder/publishing.md).

## Start a flow from a chat line

Type `$`, a path or an id, and a task in the chat input to start an epic of that flow on that task. Type `$` by itself to complete the ids of the catalogue.

```text
$github.com/humanfia/basic-flows/ralph_loop Add a discount code to checkout
```

- Sending the line is the press that loads the flow: the epic starts with the folder's last setup for that flow, or the roles open first where it has none.
- A line where `$` is followed by neither a path nor an id, such as `$review`, goes to the coding agent: as its skill of that name where it has one, and as plain text otherwise. A price such as `$3.20/M` stays text. See [Commands, skills and files in a chat](chat-input.md).

## From the command line

Run `hmz run -f` with a path or an id. `hmz run` installs nothing: an id is fetched on the machine the epic runs on, and what was fetched is written to standard error.

```bash
hmz run -f github.com/humanfia/basic-flows/ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5 "Add a discount code"
hmz run -f ./flows/review -a coder=claude/claude-opus-5:high -p budget.cost=5 "Review the checkout"
```

For all `hmz run` flags, see [The command line](command-line.md).

### Look at a flow before you run it

```bash
hmz flow list                # the flows of the public catalogue
hmz flow show github.com/humanfia/basic-flows/ralph_loop   # roles, params, and an hmz run line to fill in
hmz flow backends            # every harness, account and model, written as -a takes it
hmz flow check ./flows/review -a coder=claude/claude-opus-5:high -p budget.cost=5
```

`hmz flow show` and `hmz flow check` read the flow's code where an epic of it would run, fetching an id first. `hmz flow setup` takes the same options as `check` and saves them for the folder, so a new epic of that flow opens with them filled in.

Every command takes `--json` and prints its full help with `-h`. See [Command-line reference](../reference/cli.md#hmz-flow).

### Manage folders

```bash
hmz workspace list              # every folder Humanize knows, the current one first
hmz workspace add ~/code/app    # add a folder before anything runs in it
hmz workspace forget ~/code/old # forget a folder's settings and flow set-ups
hmz workspace browse ~/code     # list folders on the daemon's machine
hmz workspace complete '~/co'   # complete a partly typed path
```

## Good to know

- Looking at a flow reads its `hmz.toml` alone. Loading it, checking an epic of it or starting one runs its code as you, outside the sandbox, on the machine its epic runs on. Use flows only from authors you trust, and pin a version to run the same code each time.
- A flow named by an id may name a set-up command. It runs once for each commit on the machine that fetched it, before the flow's code first runs there. A flow named by a path runs none.
- A flow named by a path is read where it is: with a flow environment on another machine, the path is read there, and a relative path from that environment's folder.
- While a flow is running in the terminal, `/flow` only opens that flow's roles, and `$` returns `hmz: A flow cannot be chosen while one is running.`.
- To publish your own flows or list them in a catalogue, see [Publish and version a flow](../builder/publishing.md).
