---
title: Export and import a run
description: Pack an epic into one .hmzepic file with credentials removed, send it, and read it back in on any machine.
---

# Export and import a run

Export an epic to pack it into a single `.hmzepic` file for sharing. Import that file on any machine to read the epic back in.

![An epic is exported as one .hmzepic archive with secrets redacted, and imported as an epic on any machine](/diagrams/user-export-1.svg)

## What the archive contains

The `<epic name>.hmzepic` file is a gzip-compressed tar archive. It holds:

- `manifest.json`: the flow, task, outcome, agents, workspace path, git commit, Humanize version, and the version and SHA-256 of each coding agent CLI.
- `epic.jsonl`: the run record, plus one record for each flow it called.
- `sessions/<session>/`: every session log file, each a regular file reached through no link where the session was kept. In an epic from before Humanize kept sessions, each log is what its link leads to inside the epic or, for an epic of this machine's, inside the CLI's home.
- `traces/`: the epic's traces.
- The flow state of a resumable flow and any profiles.

The archive keeps prompts and agent output intact, and removes credentials.

### Files a flow produced

A flow can register files as results of a run — a report, a model, a plot.
Each registration is written into the epic's record: the name the flow gave
the file, its size and its SHA-256. The bytes are kept once per distinct
content, under `artifacts/<sha256>` inside the epic, so the same file
registered twice is one file on disk and two registrations.

A name is what a reader is shown, not a path: the bytes are found by digest.
`/` separates the parts the tool that made the file names (`plots/throughput.png`),
and control characters and direction overrides are refused. A run may register
at most 256 files, 64 MiB each, and 256 MiB of distinct bytes in all — bytes
registered twice count once.

An export always carries the records. The bytes are carried only when asked for:
`hmz run export NAME --artifacts`, or `artifacts=True` on `runs.bundle`,
`Runs.export`, and `Epics.bundled`. `manifest.json` says what the archive holds:

| Key | Carries |
| --- | --- |
| `artifacts.records` | every registration: `name`, `size`, `digest` |
| `artifacts.carried` | the blobs the archive holds: `digest`, `size`, `names` |
| `artifacts.omitted` | the blobs the export tried to carry and could not: `digest`, `reason` (`missing` or `damaged`), `names` |

A blob in neither list was left out on purpose, which is how a plain export
reads differently from an archive that lost bytes. Names are scrubbed like every
other line of the record; the bytes of a carried file are the one thing in an
archive that is not scrubbed — a flow's own output, sent as it was.

On import, members are judged by where they will land, not by how they are
spelled: a file under the epic's `artifacts` directory must be one of the blobs
`artifacts.carried` lists, once, at the size and SHA-256 the manifest and every
record give it. Anything else — an unlisted member, a duplicate, a size or hash
that does not match, a blob said to be carried but missing — refuses the archive
whole. A backup never carries artifact bytes and an import of one that holds
them is refused.

Registrations belong to the run that made them: a resumed run writes a new epic,
which starts with no registered files, and the epic it continues from keeps its
own — its record and manifest are where its files are found.

## What is scrubbed

Humanize scrubs every file in the archive and replaces recognized secrets with `[redacted]`.

| What | Examples |
| --- | --- |
| Account variable values 8 characters or longer | an API key, a private gateway address |
| Keys in vendor formats | `sk-`, `pk-`, `ghp_`, `github_pat_`, `glpat-`, `xai-`, `xoxb-`, `hf_`, `AIza` |
| JSON Web Tokens and bearer tokens | `Bearer` followed by a token |
| URL credentials | `https://user:password@host` |
| Secret field and query parameter values | `token`, `api_key`, `secret`, `password`, `credential`, `signature` |

Humanize never removes token counts, costs, or model names. `manifest.json` lists the kinds of credential that are scrubbed under `redacted`.

::: warning
Scrubbing removes credentials only. Your task, prompts, and agent output remain in the file. Read [Security](security.md) before attaching an export to a public issue.
:::

## Export an epic

### In the app

Open the epic, click the menu button beside its title, and choose **Export**. The app offers **Export** for any epic that is not running, and never for a chat.

![An ended epic in Humanize Desktop with its menu open and the pointer on Export](/shots/user-export-app.svg)

You can also right-click the epic's row in the sidebar or its title and choose **Export**.

![The menu of an epic's row in the sidebar, with Copy link, Export and Upload](/shots/user-export-menu.svg)

Humanize Desktop saves the file to your Downloads folder and reveals it in Finder or File Explorer. Re-exporting the same epic saves `<epic name> (1).hmzepic` without overwriting the existing file. In a browser, the archive downloads like any other file.

### In the terminal

1. Type `/epics` and press <kbd>enter</kbd>.
2. Select the epic and press <kbd>enter</kbd>.
3. Choose `Export`.
4. Enter a file or directory path, or keep the default `~/Downloads/`. Press <kbd>enter</kbd> to confirm the path, then press <kbd>enter</kbd> on `Done`.

![In hmz: /epics, an epic's menu with Export chosen, the form that asks where the archive goes, and the line that says where it was written](/shots/user-export-terminal.svg)

The terminal and **Export** in the app both have the daemon pack the epic with the traces it already has. The list shows the archive path, its size, and how many sessions it holds. Exporting to an existing archive path overwrites the file. Humanize sets the file permissions to mode `0600` (readable only by you).

To export an epic from a remote daemon, run `/epics @<daemon name>`, press <kbd>enter</kbd> on an epic that is not running, and choose `Export`. The same form asks where the archive goes, and Humanize downloads it to that path on your local machine.

## Import an epic

### In the app

Drag and drop a `.hmzepic` file anywhere onto the window. The app imports the epic into the current daemon and opens it: a browser opens the epic's page, and Humanize Desktop opens its trace in Exomyth.

![A .hmzepic file is dragged over the page in a browser, which outlines itself; once dropped, the epic is in the sidebar and open](/shots/user-export-drop.svg)

You can also import a file in three other ways:

- Click **Search**, select **Import** under **Actions**, and pick the file.
- Right-click empty space in the sidebar list and choose **Import**.
- Double-click a `.hmzepic` file or open it with Humanize Desktop from your file manager. The app imports the epic and opens its trace in Exomyth.

In a browser, you can import a file already on the daemon's machine by navigating to `#/epics/import?path=<file>` with its full path. Click **Import** at the prompt to confirm. The page then opens the epic's trace in Exomyth.

![The browser page at the import address: the path of the file, an Import button and Cancel](/shots/user-export-address.svg)

If the epic already exists on the machine, Humanize refuses the import, names the existing epic, and shows an **Open** link.

![The notice of a refused import: the epic is already here, with an Open link](/shots/user-export-already.svg)

### In the terminal

1. Type `/epics` and press <kbd>enter</kbd>.
2. Press <kbd>i</kbd> or choose `Import…`.
3. Enter the file path. The form starts at `~/Downloads/`. Press <kbd>tab</kbd> to complete paths, or drop a file into the terminal to paste its path. Press <kbd>enter</kbd> to keep the path, then press <kbd>enter</kbd> on `Done`.

![The Import epic form in hmz, with the path of a .hmzepic file in Downloads typed](/shots/user-export-terminal-import.svg)

The list selects the imported epic and displays its target directory. If the epic already exists on the machine, the list says so and selects the existing epic.

![The list of epics in hmz after an import: the imported epic is selected, and the line under the list says imported into ~/shop](/shots/user-export-terminal-imported.svg)

### The Export and Import pages

The terminal also has an Export page and an Import page, opened from an epic's row menu in the navigator. Export lists every epic recorded on this machine; press <kbd>enter</kbd> on one and say where the archive goes. Import asks for the `.hmzepic`; <kbd>tab</kbd> finishes the path. Both show a moving bar while the archive is written or read, and you can press <kbd>esc</kbd> to leave: the transfer goes on, and the page shows what came of it when you open it again.

## Use an imported epic

An imported epic works like any local epic. Humanize files it under its original workspace path, even if that directory does not exist on your machine. See [History and search](history.md) and [Trace a run with Exomyth](tracing.md) to inspect it.

You can resume an imported epic only if the workspace exists at the same path on your machine and, for a git repository, contains the original commit (it does not need to be checked out). Otherwise, the app shows `Imported · not resumable here:` with the reason. See [Resume a run](resuming.md).

## Copy a link to an epic

Click **Copy link** in an epic's bar or menu to copy its page address. The link contains no run data and works only for users who can reach the same daemon. A link copied in Humanize Desktop is the app's own address and does not open in a browser; copy it from the browser page to send it. Export the epic to share it with someone who cannot reach your daemon.

## From the command line

Run `hmz epic export NAME` to write `<name>.hmzepic` in the current directory, and `hmz epic import FILE` to import one. `NAME` is the epic's name, as `hmz epic list` prints it.

```console
$ hmz epic export 20261012T091500.123Z-1a2b3c -o ~/epics/
$ hmz epic import ~/epics/20261012T091500.123Z-1a2b3c.hmzepic
```

| Command | What it does |
| --- | --- |
| `hmz epic export NAME` | Has the daemon pack the epic and writes the archive on this machine. Prints its path. |
| `-o FILE` | The file to write, or a directory to write it into. An existing file is replaced. |
| `hmz epic import FILE` | Sends the file to the daemon and imports it. Prints `Imported <name>`, and why it cannot be resumed here if it cannot. |
| `--there` | `FILE` is an absolute path on the daemon's machine; the daemon reads it there. |

Importing an epic that is already there exits 1. See [The hmz command](../reference/cli.md#hmz-run).

## From Python

Call `Hmz().epics.bundled(epic, output=...)` to write an archive and return its path and manifest, and `Hmz().epics.imported(archive)` to import an archive and return the epic's name. See [The Python SDK](../builder/sdk.md).

## Good to know

- The web app uploads imports in chunks and refuses files over 2 GiB.
- Humanize refuses files that do not end in `.hmzepic`, archives containing multiple epics or symbolic links, and archives missing `manifest.json`.
- Importing an archive or pulling a backup checks the paths in every epic record before moving session files. Session IDs must be single path components without backslashes or the glob characters `*`, `?`, or `[`. An invalid path stops the import and the error names the record and field. Later exports and backups read the session logs an imported epic brought with it only from inside that epic.
- The harnesses `opencode`, `mimo` and `cursor-agent` keep their sessions in their own storage, so the archive holds no log files for their sessions. `manifest.json` says so for each such session.
- Imports are atomic: Humanize imports the entire epic or nothing, and never modifies the `.hmzepic` file.
- If you open or drop multiple files on Humanize Desktop at once, it imports only the last `.hmzepic` file.
- To store epics in a git repository instead of sending files, see [Back up to git](backups.md).
