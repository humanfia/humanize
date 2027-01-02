---
title: Back up to git
description: Keep a copy of every epic and chat in a git repository of your own, pick which repositories an epic goes to, and download an epic or chat back onto any machine.
---

# Back up to git

A backup target is a git repository of your own where Humanize copies epics and chats. One repository can hold epics from every machine and project, so losing a machine or a container does not lose your runs.

![Two machines push their epics to one git repository, each epic in a directory named by machine, workspace and epic](/diagrams/user-backups-1.svg)

Humanize pushes using your machine's `git` and its configured credentials, such as an SSH key. It never prompts for a password, so the repository must accept pushes without asking. An empty repository works: the first backup creates the branch.

## Target settings

Targets belong to your home directory, not to a workspace.

| Field | What it is | Default |
| --- | --- | --- |
| Name | Up to 32 letters, digits, `-`, and `_`, starting with a letter or digit. Epics reference targets by name, and the app does not let you change it later. | |
| Repository | The git repository: an `https://`, `ssh://` or `file://` URL, `<user>@<host>:<path>`, or a path on the machine the daemon runs on. A backup to any other URL, such as an `http://` one, fails. | |
| Branch | The branch epics are committed to. | `main` |
| When | The automatic backup policies below. If none are ticked, the target backs up only on demand. | none |
| Default | Send new epics to this target unless you pick others. Chats always go to the default targets. | off |

Policies trigger backups automatically:

| Policy | In the settings file | Backs up |
| --- | --- | --- |
| **On session close** | `session` | Each time one of the epic's sessions closes. |
| **Every N minutes** | `interval` | Every N minutes while the epic runs. N is at least 1 and defaults to 30. |
| **On epic end** | `end` | Once when the epic finishes, fails, or stops. |

Backups run in the background without slowing the epic down. If a backup fails, the epic records the failure and does not fail itself.

## In the app

### Add a target

1. Open **Settings**, then **Backup**.
2. Under **New target**, fill in **Name** and **Repository**. Change **Branch** if needed.
3. Under **When**, tick the policies you want.
4. Click **Save**. The target appears in the **Targets** table.
5. Tick **Default** on its row to send new epics there automatically.

![Adding a target in Humanize Desktop: the name lab and a repository are typed, On epic end is ticked, Save adds the row, and Default is ticked](/shots/user-backups-add.svg)

Click **Edit** on a row to load the target into the form. Click **Remove**, then confirm, to delete it. Click **Batch apply** to copy your targets to your other daemons.

![Settings, Backup in Humanize Desktop: the targets lab, backed up to on epic end and a default, and offsite, manual](/shots/user-backups-settings.svg)

### Choose where an epic goes

On the **New epic** page, the **Backup** section shows a checkbox for each configured target. Default targets start ticked. Untick all of them to skip backing up the epic. Humanize remembers your choice for that flow in that folder.

![The New epic page with a Backup group: lab is ticked and offsite is not](/shots/user-backups-new-epic.svg)

### Back up now

Open the menu beside an epic's title and choose **Upload**, or choose **Upload** from the menu of an epic or chat in the sidebar. The page shows `Uploading to lab` and returns immediately. The upload goes to the epic's assigned targets, or to the default targets if none were assigned. Hover over **Upload** to see the status of the last backup to each target.

![Upload is chosen from the menu beside an epic's title, and the page says Uploading to lab](/shots/user-backups-upload.svg)

### Download from a target

1. Open **Settings**, then **Backup**, and click **Download**.
2. If you have multiple targets, pick one from the list at the top of the dialog.
3. The dialog lists every epic and chat in the target, grouped by machine and folder, newest first. Items already on this machine are marked **Here** with an **Open** button.
4. Click **Download** on a row to copy the epic or chat to this machine and open it.

![Download is opened from Settings, Backup; it lists an epic of studio marked Here and one of gpu-box; Download brings that one here and opens it](/shots/user-backups-download.svg)

## In the terminal

Type `/settings backup` to list each target with its URL, branch, and policies. A `✔` marks a default target. Press <kbd>enter</kbd> on a target to edit it, or choose **Add target**. On the form, **Every N minutes** offers 5, 10, 15, 30, 60, or 120 minutes, and **Remove** deletes the target. Choose **Done** on the form, then **Save** on the page to write your changes.

![/settings backup in the terminal interface lists lab and offsite; enter on lab opens its form with Name, URL, Branch, the three policies and Default](/shots/user-backups-tui.svg)

To choose targets for a flow, type `/flow`, press <kbd>enter</kbd> on the flow, and press <kbd>enter</kbd> on the `Backup` row. A sheet opens with a switch for each target.

![The Backup sheet of the flow goal in the terminal interface: a switch per target, lab on and offsite off](/shots/user-backups-tui-flow.svg)

To back up an epic now, open `/epics`, press <kbd>enter</kbd> on the epic, and choose `Upload`, which is listed once a target exists. For a chat, type `/resume` inside a chat, press <kbd>m</kbd> on the chat, and choose `Upload`.

To download, choose **Download…** on `/settings backup`, then press <kbd>enter</kbd> on an epic or chat. Choose **Fetch** to re-read the repository, **Target** to switch targets, or **Search** to filter by flow, task, directory, or machine.

![Download from lab in the terminal interface: an epic of studio marked here, and one of gpu-box under /srv/shop](/shots/user-backups-tui-download.svg)

### The Download page

The Download page lists what a target holds, by machine and folder, newest first, with what is already here marked `Here`. Press <kbd>enter</kbd> to download the epic or chat under the cursor, <kbd>f</kbd> to fetch the target again and <kbd>t</kbd> to turn to the next target. A download goes on when you close the page with <kbd>esc</kbd>; open the page again to see where it landed.

## From the command line

Pass `--backup` when starting an epic to pick its targets. Repeat `--backup` for multiple targets, or pass `--backup none` alone to disable backups. Without the flag, the epic uses the default targets.

```console
$ hmz run -f github.com/humanfia/basic-flows/goal -a worker=claude/claude-haiku-4-5 -p budget.cost=1 --backup lab --backup offsite "add a discount code to checkout"
```

Use `hmz backup` to back up, list, and download runs. The daemon does the uploading and downloading.

| Command | What it does |
| --- | --- |
| `hmz backup run EPIC` | Backs up one epic now and waits to say how each target went. `EPIC` is an epic's name, as `hmz run list` prints it. |
| `hmz backup run EPIC --to NAME` | Backs it up to this target instead. Repeatable. |
| `hmz backup list` | Lists the targets: name, URL, branch, policies, and `default` for a default target. |
| `hmz backup list --from NAME` | Lists the epics and chats the target holds, from every machine: key, status, flow, `here` if this machine holds it, and task. |
| `hmz backup pull KEY --from NAME` | Downloads an epic or chat from the target and prints its name. `KEY` is `<machine>/<workspace>/<epic>`, or the name alone. |

![hmz backup run with an epic name answers lab: uploaded and when; list --from shows two epics and a chat by key, ending, flow and task; pull prints the name of the downloaded epic](/shots/user-backups-cli.svg)

Without `--to`, `hmz backup run EPIC` uses the targets the epic started with, or the defaults. Pass `--no-wait` to return as soon as the daemon has queued the uploads. If two machines backed up an epic with the same name, `pull` by name lists both keys. Specify the one you want as `<machine>/<workspace>/<epic>`.

Add `--json` to any of them for one JSON document, and run `hmz backup COMMAND --help` for its fields.

| Exit status | Meaning |
| --- | --- |
| 0 | Every target succeeded, or the download finished. |
| 1 | A target failed, there is no such epic or target, no target is configured, or the epic to download is already on this machine. |
| 2 | The command line could not be read. |
| 3 | The daemon could not be reached, or the uploads did not finish within `--timeout` seconds. They carry on in the daemon. |

You can also configure targets in `~/.config/hmz/settings.toml`. See [settings.toml](../reference/settings.md) for all keys.

```toml
[backup]
defaults = ["lab"]

[[backup.targets]]
name = "lab"
url = "git@github.com:you/epics.git"
branch = "main"
policies = ["end"]
every = 30
```

## Repository layout

Each epic is stored as plain files at `<machine>/<workspace>/<epic>/` on the target's branch. `<machine>` is the short hostname, and `<workspace>` is the flattened path of the folder where the epic ran. The directory contains the same files as an [exported run](export.md): `epic.jsonl`, `manifest.json`, and `sessions/`. A chat is stored the same way under its chat id, with `chat.jsonl` as its record.

Each backup creates one commit naming the epic and the trigger: `session`, `interval`, `end`, or `manual`. If the epic has not changed since the last backup, Humanize skips the commit. If git has no author identity configured, Humanize commits as `hmz <hmz@localhost>`.

Humanize replaces secrets with `[redacted]` before committing, matching the behavior of an export. See [Security](security.md).

## Good to know

- A downloaded epic is treated as an import. It lands under the folder path where it originally ran, and its record notes which target it came from. You can [resume](resuming.md) it only if that folder exists at the same path on this machine and, for a git repository, holds the commit the epic was on.
- Downloading an epic that already exists locally fails with `is already here`.
- A downloaded chat lands in this machine's chat list. Continue it with `/resume` in a chat.
- Starting an epic with an unknown target name fails immediately before the epic runs.
- Never name a repository that a sandboxed agent can write as a target, or download from one: pushing to it runs its hooks, and cloning or fetching from it with a git that lacks the fix for CVE-2024-32004 can run commands it names. See [Security](security.md#good-to-know).
- A backup to an `http://` or `git://` URL, or to one of a git remote helper, fails and says so, because nothing protects it on the way. For a server on your own network that only speaks `http`, name the target by `https` and have your own git lead it there: `git config --global url.http://git.example.lan/.insteadOf https://git.example.lan/`. A server asked over `https` that redirects to `http` is not followed. Files that Git LFS keeps go to the LFS server your repository or your git configuration names.
- Every git command times out after 120 seconds and never prompts. An error like `Permission denied (publickey)` means git could not authenticate; check that `git ls-remote` succeeds on the URL without prompting.
- If a backup is still running as an epic is left, `hmz run` waits for it for up to 60 seconds, and the daemon for up to 15. Run `hmz backup run EPIC` to retry an interrupted backup.
