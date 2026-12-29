---
title: Find and install flows
description: Install flows from a flowverse, keep them up to date, add your own, and start one from a chat line.
---

# Find and install flows

Humanize ships with no flows. Install flows from a flowverse (a directory or archive, usually a git repository, whose `hmz.toml` lists flows and where they are) or keep your own in a local folder.

![Where flows come from and what each is called](/diagrams/user-flows-1.svg)

## Where flows come from

| Source | What it is | Name of a flow in it |
| --- | --- | --- |
| `official` | The official flowverse, `humanfia/flowverse`. Always listed and cannot be removed. Browse its catalogue at [humanfia.ai/flows](https://humanfia.ai/flows/). | `goal` |
| A flowverse you add | Any other flowverse, under a name you choose. Adding one writes a ref to a flowverse, `<name>/hmz.toml`, into your home's flows folder; a ref to a flowverse you put in `.hmz/flows` or in your home's flows folder yourself adds the flowverse under its folder's name. | `@team/review` |
| `local` | Flows in `.hmz/flows/` of the project. | `@local/review` |
| `user` | Flows in `~/.local/share/hmz/flows/`. | `@user/review` |

For a bare name like `review`, Humanize checks your user flows first, then flows installed from `official`. It then checks installed flows from the other flowverses in two groups. Flowverses named by a ref come first, followed by those no longer named by a ref. Humanize searches each group in flowverse name order.

To run a project flow, use `@local/review` or its path. If only the project has that id, Humanize refuses `review` and shows the full name.

Chat requires no flow. See [Chat with an agent](chat.md).

## In the app

Click **Flows** in the sidebar to see the **Installed** and **Flowverses** tabs.

### Install a flow

1. Open the **Flowverses** tab. It opens on the **Official** flowverse.
2. Pick a version next to the flow. The list puts the `v<semver>` tags under **Releases**, newest first, and any other tags under **Other tags**. It marks pre-releases with `(pre)` and preselects the one marked `(default)`, the newest stable release. A flow the flowverse holds itself (tagged **held here**) has one version, `current`; a flow it points at with a ref to a flow (tagged **ref to a flow**) shows the repository it points at. Where no version is the default, pick one first.
3. Click **Install**. Humanize installs that version, then shows it on the row with the flow's entry points.

Before a flow is installed, its row already names the entry points its `hmz.toml` declares, as `<flow>:<key>`: always for a flow the flowverse holds, and for a ref to a flow once its default version has been fetched. A ref to a flow into a repository that holds several flows, such as `git+https://github.com/owner/flows#review`, lists only its own tags (`review-v1.2.0`), plain `v<semver>` tags and other tags, never another flow's (`goal-v2.0.0`).

![The Flowverses tab: Install is clicked on rlar, which then shows on the Installed tab](/shots/user-flows-install.svg)

Installed flows appear as cards on the **Installed** tab, one per entry point: `demo` for a flow with one, `demo:x` and `demo:y` for a flow with two. Click a card to view its description, ref, the flow's other entry points, where it was installed from, resumability, agent roles, environments, and params. Click **New epic** to run it; see [Start an epic](epics.md). The **Flow** menu of a new epic lists the same entry points.

When no flows are installed, the tab shows `No flows installed yet.` with a **Browse Flowverses** button. If a folder under your flows holds an `hmz.toml` that cannot be read, expand the `skipped` line under the cards to see where and why.

### Update, switch version or uninstall

Humanize offers updates only from the installed flow's source. For Git, the source includes the repository, the optional `@<ref>` pin and the `#<dir>` subdirectory. Login details and host name capitalization do not change the source. Humanize recognizes GitHub URLs with or without the `.git` suffix. On other hosts and local disks, `repo` and `repo.git` may be different repositories.

Changing a pin from `@v1.0.0` to `@v1.1.0` changes the source. This also applies to a flow held directly in a flowverse when you change the flowverse's pin. Humanize shows the installed and proposed sources. Check the new source, uninstall the old flow, then install it again. For regular updates, use a flow published with [version tags](../builder/publishing.md#version-with-tags) and no pin.

Each flowverse name keeps separate Git clones for different sources. Fetching another branch in a second workspace leaves the first workspace's clone alone. After upgrading, fetch the flowverse again if it shows as unfetched. Humanize leaves installed flows in place and ignores older indexes cached by name alone.

If an install record has an unreadable URL or only a relative path without the original workspace, Humanize skips updates for that flow. Other updates remain available. Verify the source, then uninstall and reinstall the affected flow to record its source again.

When a flowverse lists a newer `v<semver>` version for an installed flow, the sidebar **Flows** item shows a badge, the page shows `1 update`, and the flow's cards and its row on the **Flowverses** tab show `v0.2.0 out`. Other tags, and `current`, are never offered as updates.

![The Installed tab with a flow open and the Update button](/shots/user-flows-installed.svg)

| To | Do this |
| --- | --- |
| Update | Open the card and click **Update to v0.2.0**, or right-click the card and select it from the menu. On the **Flowverses** tab, the newer version is preselected and the button says **Update**. |
| Switch to another version | On the **Flowverses** tab, select the version next to the flow and click **Switch**. A `✓` marks the installed version. |
| Uninstall | Click **Uninstall** on the open card or on the **Flowverses** tab, then confirm. |
| Copy a flow's name | Right-click the card and select **Copy name**. The menu also offers **New epic** and **Show**. |
| Copy a flow into a folder | Click **New epic**, pick the folder with the **Folder** chip under the message box, open the **Flow** menu beside it, and select **Copy here**. The form switches to the copy in `.hmz/flows/`, named `@local/<id>`. If `.hmz` is a former Humanize home, the copy goes to your user flows as `@user/<id>`. The **Flows** page belongs to no folder, so it has no **Copy here**. |

![A flowverse's tab: the version list with the newer version picked, Update, Uninstall, Fetch and Remove](/shots/user-flows-flowverse.svg)

### Add, fetch or remove a flowverse

1. On the **Flowverses** tab, click **Add flowverse** (the plus icon next to the tabs).
2. Enter where the flowverse is in **URL**: `git+https://github.com/owner/repo` (optionally `@<ref>` and `#<folder>`), the `https://` URL of an archive, or a folder or archive on the daemon's machine. Leave **Name** blank to use the name the URL ends in, or type your own.
3. Click **Add**. A new tab appears listing the flowverse's flows.

![A flowverse is added by its repository and lists its flow](/shots/user-flows-add.svg)

Click **Fetch** (the round arrow next to the flowverse name) to fetch the flowverse again and check for new versions. The daemon does so by itself once each time it starts, for every flowverse whose fetched files nobody changed; one it cannot reach stays as it was. Click **Remove** and confirm to delete the flowverse and uninstall all flows from it. Right-click a flowverse tab for **Open**, **Fetch**, and **Copy URL**.

Under its address, a flowverse says whether it is a git repository, an archive, or on the daemon's machine, and who named it: Humanize's own, a ref to a flowverse in this workspace's `.hmz/flows` (`named in this workspace`), or one in your own flows, written by **Add flowverse** or by hand (`named in your flows`). If your user flows and the workspace both name a flowverse, your ref wins. The `skipped` line under the tabs explains why Humanize passed over the other ref. An unfetched flowverse displays `Not fetched yet.` with a **Fetch** button. One with no `hmz.toml` of type `flowverse` at its root says why instead of listing flows, and its tab is underlined; point at the tab to read why. If it contains invalid entries or refs to flows whose repository cannot be reached, expand the `skipped` line to see each entry and why it failed.

## In the terminal

Type `/flow` and press <kbd>enter</kbd>. The menu opens on **Installed**, grouping ready-to-run flows by source and marking available updates with `↑`. Press <kbd>enter</kbd> to open a row, <kbd>tab</kbd> to focus buttons, <kbd>/</kbd> to search, <kbd>m</kbd> to open the row menu (**Open**, **Update**, **Uninstall**, **Copy here** and **Copy name** for a flow; **Open**, **Fetch**, **Remove** and **Copy URL** for a flowverse), and <kbd>esc</kbd> to go back.

### Install a flow

1. Press <kbd>tab</kbd>, then press <kbd>enter</kbd> on **Browse Flowverses** to list flowverses.
2. Press <kbd>enter</kbd> on a flowverse, then on a flow. `v<semver>` tags appear newest first, then other tags, each with its ref and commit; the default version, prereleases and the installed version are marked. A flowverse that lists nothing says why, and entries it skipped are listed under its flows with the reason.
3. Press <kbd>enter</kbd> on a version to install it immediately.

![The terminal: /flow, Browse Flowverses, the official flowverse, rlar's releases, installed](/shots/user-flows-terminal.svg)

Press <kbd>enter</kbd> on a different version of an installed flow to switch to it.

### Update, uninstall or copy

Select a flow on the **Installed** screen and use the action buttons.

| Button | What it does |
| --- | --- |
| **Browse Flowverses** | Opens the flowverse list. |
| **Update** | Installs the newest available version, if one exists. |
| **Uninstall** | Removes the installed flow. |
| **Copy here** | Copies the flow into the project's `.hmz/flows/` folder for editing. Disabled for project flows, and refused if the project already has a flow of that name. |
| **Search** | Filters the list. |

![The Installed page in the terminal with a newer release marked](/shots/user-flows-terminal-installed.svg)

Use **Copy here** to customize an installed flow without losing your changes on the next update. Run the copy as `@local/rlar` for a flow with id `rlar`.

**After upgrading**, a bare name no longer runs the workspace copy. Commands such as `hmz run -f rlar`, chat lines starting with `$rlar`, and saved setups under `rlar` can now select a user or installed flow instead. To keep using your copy, select `@local/rlar` and update your scripts and CI jobs. Review the copy before running it. `--resume` can still pick up progress from another copy with the same id and entry key. Start a fresh run if you need to keep their progress separate.

![rlar copied into the project and listed as @local/rlar](/shots/user-flows-terminal-copied.svg)

### Add, fetch or remove a flowverse

Open **Browse Flowverses** to manage flowverses. **Add flowverse** prompts for `URL` and `Name`. **Fetch** fetches the selected flowverse again. **Remove** prompts `Remove <name> and every flow installed out of it?` and deletes the flowverse along with any flows installed from it.

All flow and flowverse actions take effect immediately. **Save** only saves the role configuration for the flow you are setting up to run. **Save setup**, on a flow's roles, saves that configuration for the folder without choosing the flow or starting an epic, as `hmz flow setup` does.

### The Flows page

Press <kbd>ctrl+l</kbd> for the same flows on one page with two tabs, as in the app.

- **Installed** lists every flow you can run. A flow with a newer version is first, marked `↑` with that version, and counted above the list. Press <kbd>enter</kbd> to open a flow and read its agents, environments and params, <kbd>n</kbd> to start a new epic of it, <kbd>u</kbd> to update it, <kbd>s</kbd> to switch to another version and <kbd>x</kbd> to uninstall it.
- **Flowverses** (press <kbd>tab</kbd>) lists each flowverse with when it was fetched. Press <kbd>a</kbd> to add one, <kbd>f</kbd> to fetch it, <kbd>x</kbd> to remove it and <kbd>enter</kbd> to list its flows. On a flow, <kbd>i</kbd> installs the default version and <kbd>enter</kbd> lists every version.

Uninstalling a flow and removing a flowverse ask first and name what goes. While an epic is going, the page says `An epic is going; flows are installed, updated and uninstalled once it ends.` and installs nothing.

## Add your own flows

Place a flow, a folder or archive whose `hmz.toml` declares it, anywhere under `.hmz/flows/` to use it in the current project, or under `~/.local/share/hmz/flows/` to use it everywhere. Humanize loads these flows directly and reloads them whenever you save changes. To build one, see [Write your first flow](../tutorials/first-flow.md) and [Anatomy of a flow](../builder/flow.md).

In the app, the **Flows** page lists installed flows and those in `~/.local/share/hmz/flows/`, but not a project's. Select project flows from the **New epic** page.

## Start a flow from a chat line

Type `$` followed by a flow name and a task in the chat input to start a flow. Type `$` by itself to autocomplete flow names.

```text
$ralph_loop Add a discount code to checkout
```

![The app's message box offering flows after $r](/shots/user-flows-dollar.svg)

![The terminal prompt offering flows after $r](/shots/user-flows-terminal-dollar.svg)

- In the terminal, the flow starts immediately if it is already configured for this folder. Otherwise, `/flow` opens on its roles and starts the epic when you save. If you omit the task, nothing starts: the flow is set up and the terminal tells you to give it a task with `/flow <name> <task>`.
- In the app, the flow starts using the folder's last setup for that flow. If you omit the task, the **New epic** page opens with the flow selected.
- Typing `/flow ralph_loop` followed by a task works the same way in both interfaces.

If a skill shares a name with a flow, the chat preference determines which one `$` runs. See [Commands, skills and files in a chat](chat-input.md).

## From the command line

Run `hmz run -f` to execute an installed flow by name. `hmz run` never installs flows; if a flow is available in a flowverse but not installed, the command fails and tells you which flowverse provides it. `-f` also takes a path to a flow's folder or archive, starting with `.`, `/` or `~`.

![hmz run refuses rlar because it is not installed](/shots/user-flows-exec-refused.svg)

Install flows using the app, the terminal, `hmz flow install`, or [The Python SDK](../builder/sdk.md). For all `hmz run` flags, see [The command line](command-line.md).

### Manage flows and flowverses

`hmz flow` and `hmz flow source` do what the **Flows** page does.

```bash
hmz flow source list                          # flowverses, installed flows, newer versions
hmz flow source add git+https://github.com/acme/flows --name team   # add a flowverse
hmz flow source show team                     # its flows and every version
hmz flow install @team/review          # install, or update to the newest version
hmz flow install @team/review --version v1.2.0  # switch version
hmz flow rm @team/review        # asks first; -y skips the question
hmz flow source sync team                    # check for new versions
hmz flow source rm team                   # asks first; -y skips the question
```

To start a flow, read what it needs, then check the line before you run it:

```bash
hmz flow list                # the flows on offer in this folder
hmz flow show ralph_loop     # roles, params, and an hmz run line to fill in
hmz flow backends            # every harness, account and model, written as -a takes it
hmz flow check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
```

`hmz flow setup` takes the same options as `check` and saves them for the folder, so a new epic of that flow opens with them filled in. `hmz flow fork ralph_loop` copies a flow into `.hmz/flows/` of the folder so you can edit it. Use `@local/ralph_loop` to run the copy.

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

- Listing flows reads their manifests. Showing, checking or running a flow can import its Python code. Use flows only from sources you trust.
- Installing or updating a flow can run a set-up command that it names, as you and outside the sandbox.
- Never add a repository that a sandboxed agent can write as a flowverse, or install a flow from one: with a git that lacks the fix for CVE-2024-32004, cloning it can run commands the repository names. See [Security](security.md#good-to-know).
- Fetching updates the list of available versions without changing your installed flows, and overwrites any local changes in the clone of a git flowverse.
- You cannot uninstall a flow while another installed flow depends on it. Uninstall the dependent flow first.
- In the app and from `hmz flow install`, `hmz flow rm` and `hmz flow source rm`, installing, switching and uninstalling a flow, and removing a flowverse, are refused while an epic is running on the machine: `An epic is running: flows change once none is.`
- A flowverse name starts with a letter or digit, uses letters, digits, `.`, `-` and `_`, and cannot be `official`, `local` or `user`.
- While a flow is running in the terminal, `/flow` only opens that flow's roles, and `$` returns `hmz: A flow cannot be chosen while one is running.`.
- Opening the terminal fetches all flowverses in the background without installing updates, skipping any clone you have edited or added files to by hand. When updates are available, the status line shows `1 flow update`.
- Flows that fail to load appear in red in the terminal along with the error message.
- To publish your own flows or host a flowverse, see [Publish and version a flow](../builder/publishing.md).
