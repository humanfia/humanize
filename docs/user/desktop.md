---
title: Humanize Desktop
description: Know what the desktop app adds to the page, how its window, menus, files and notifications behave, and what to do when it does not start.
---

# Humanize Desktop

Humanize Desktop runs the `hmz-web` page in its own window on macOS and Windows. It works the same way as [the browser page](web.md); this guide covers only what the app adds. To install or update it, see [Install and update](install.md).

![Humanize Desktop on macOS: a chat is open, and the window's close, minimize and full-screen lights sit in the page's top row beside the sidebar buttons](/shots/user-desktop-window.svg)

## What the app adds

The app bundles the page from its release. It runs no `hmz-web` server and holds no epics itself.

![Humanize Desktop reaches the Local daemon by running hmz-connector stdio, and daemons on other machines over ssh, wsl, tcp or p2p; quitting the app leaves the daemons and their epics running](/diagrams/user-desktop-1.svg)

**Local** is this machine's daemon. The app connects to it by running `hmz-connector stdio`, which starts the daemon if needed. That is one of [the daemon's programs](install.md#programs), which the app puts on your machine itself, in its own version: on a Mac when it first connects, on Windows in the default WSL distribution as it starts. An `hmz` you installed stays as it is, and a daemon that is running goes on.

The app connects to daemons on other machines without `hmz-web` in between: over ssh or wsl directly, and over `tcp` or `p2p` by running `hmz-connector stdio --route` with the secret you typed for that daemon. See [Connect to other machines](daemons.md).

When an SSH machine does not have the programs of the app's version, the app installs nothing there until you agree. Where the machine has nothing of Humanize, it asks `hmz is not installed on <name>. Install it?`: **Install** puts the programs there and connects, and **Not now** leaves the machine untouched and the daemon `failed` until you click **Connect** again. Where another release is there, it says which, and asks whether to install this one beside it: that release stays either way, **Not now** connects through it, and the app does not ask about the machine again until you restart it. The same goes for an `hmz` of the app's own version that has not fetched its programs yet: **Install** puts them there, and after **Not now** that `hmz` has to fetch them itself. Of an `hmz` too old to be reached it says that, and **Not now** leaves the daemon `failed`.

On Windows, the app reaches an SSH daemon with the `ssh` inside the default WSL distribution. The **Host** list under **Settings → Daemons → New daemon** comes from WSL's `~/.ssh/config`, and keys, `known_hosts`, and any **Identity file** are WSL paths; the app does not read `%UserProfile%\.ssh`.

The app stores your preferences and daemon list in its own storage, separate from any browser. Its menus, launch window, and update windows are always in English, regardless of the page language.

## Manage the window

The window has no title bar; the page extends to the top edge.

| | macOS | Windows |
| --- | --- | --- |
| Window controls | Three lights at the top left of the page | **Minimize**, **Maximize** (or **Restore Down**), and **Close** at the top right |
| Move the window | Drag an empty part of the top row | Same |
| Zoom or maximize | Double-click an empty part of the top row | Same |
| Close | The red light or <kbd>⌘W</kbd> hides the window; the app stays in the Dock | Hides the window; the app stays in the tray |
| Reopen | Click the Dock icon or open the app again | Click the tray icon or open the app again |

Only one instance and one window run at a time. Opening the app again brings the existing window forward. Closing the window stops nothing: the app, its connections, and all epics keep running. In full screen, the window controls are hidden.

The app remembers its size, position, and maximized state between launches. It first opens at 1280 by 820, and its minimum size is 640 by 480. While loading, the window matches your system's light or dark appearance; once loaded, the page's theme applies. See [Themes and language](themes.md).

## Use the menus

### macOS menu bar

| Menu | Items |
| --- | --- |
| **Humanize** | **About Humanize**, **Check for Updates…**, **Hide Humanize**, **Hide Others**, **Show All**, **Quit Humanize** |
| **Edit** | **Undo**, **Redo**, **Cut**, **Copy**, **Paste**, **Select All** |
| **View** | **Reload**, **Actual Size**, **Zoom In**, **Zoom Out**, full screen |
| **Window** | **Minimize**, **Zoom**, **Close Window** |
| **Help** | **Documentation** |

The menus do not capture page shortcuts, so keys like <kbd>⌘K</kbd> go straight to the page.

### Windows tray icon

Windows has no menu bar. Left-click the tray icon to show the window, or right-click it for the menu:

| Item | Action |
| --- | --- |
| **Show Humanize Desktop** | Brings the window forward |
| **Check for Updates…** | Checks for a newer release (see [Install and update](install.md)) |
| **Documentation** | Opens the documentation in your browser |
| **Quit** | Quits the app |

## Reload and zoom the page

On macOS, use the **View** menu:

| Item | Key | Action |
| --- | --- | --- |
| **Reload** | <kbd>⌘R</kbd> | Reloads the page, closing and reconnecting all connections |
| **Zoom In** | <kbd>⌘=</kbd> | Scales the page by 1.1x, up to 300% |
| **Zoom Out** | <kbd>⌘-</kbd> | Scales the page down by 1.1x, down to 50% |
| **Actual Size** | <kbd>⌘0</kbd> | Resets zoom to 100% |

Zoom resets when you quit. On Windows, use the standard WebView2 shortcuts: <kbd>ctrl+r</kbd> or <kbd>F5</kbd> to reload, and <kbd>ctrl+=</kbd>, <kbd>ctrl+-</kbd>, and <kbd>ctrl+0</kbd> to zoom.

## Open links, files, and downloads

A link that leads outside the page opens in your default browser, and only if it is an `http`, `https`, or `mailto` link.

Double-click a `.hmzepic` file, choose **Open With**, or drop it onto the window to import and open it in the current daemon. If you open multiple files at once, the app imports only the last one. Opening a file does not modify it. See [Export and import a run](export.md).

Files you download from the page, such as exported epics, save to your Downloads folder and are then shown in Finder or File Explorer. Downloads never overwrite existing files: `epic.hmzepic` becomes `epic (1).hmzepic`.

## Receive notifications

Notifications appear as native macOS notifications or Windows toasts. Click a notification to bring the window forward to that chat or epic.

macOS asks once for permission to show notifications. Choose which events notify you in **Settings → Notifications**, where the page displays `Shown by macOS.` or `Shown by Windows.` See [Notifications](notifications.md).

![Settings, Notifications in Humanize Desktop: the kinds Done, Failed, Stopped, Questions and Waiting, and under System the switch On with the line Shown by macOS](/shots/user-desktop-notifications.svg)

## Quit the app

| | How |
| --- | --- |
| macOS | **Humanize → Quit Humanize**, or <kbd>⌘Q</kbd> |
| Windows | Right-click the tray icon, then click **Quit** |

Quitting closes all connections and stops any processes the app started, killing any that remain after 3 seconds. Epics keep running in their daemons. See [Leave it running and come back](leaving.md).

::: warning
On Windows, epics run in WSL. After you quit the app, WSL may shut down an idle distribution and stop your epics. To keep the distribution running, set `instanceIdleTimeout` to `-1` under `[general]` in `%UserProfile%\.wslconfig`.
:::

## Start the app

The window opens showing `Starting`. On macOS, the page loads right away, and the first connection to Local fetches the daemon's programs where they are not there yet.

On Windows, the app checks the default WSL distribution for the programs of its own version and puts them there where they are missing. The window shows `Installing Humanize` and how far that is, such as `Fetching hmz 0.6.0`, before opening the page. It installs neither `hmz` nor Python in WSL: see [what flows and drivers need](install.md#flows-need-python).

## Troubleshooting {#troubleshooting}

### Launch errors on Windows

Every error screen includes a **Documentation** button that opens this page.

| Heading | Cause | Fix |
| --- | --- | --- |
| `WSL missing` | WSL or a Linux distribution is not installed, or WSL did not start within 60 seconds. | Run `wsl --install` in PowerShell, then click **Retry**. |
| `Install failed` | The daemon's programs could not be put in WSL. The window shows why. | Check your connection and click **Retry**. If another release of Humanize is in WSL already, click **Continue** to use it. |
| `Not found` | A development build installs nothing, and found no `hmz-connector` and no `hmz` to run in WSL. | Install [the daemon's programs](install.md#programs) in WSL, or set `hmz` in the app's `config.json` to one that exists, then click **Retry**. |

![The launch window saying WSL missing, with the installer's reason and the buttons Retry and Documentation](/shots/user-desktop-wsl-missing.svg)

### Local cannot be reached on macOS

The app puts the daemon's programs in `~/.local/share/hmz/programs` when it first connects to Local. Where it cannot fetch them, Local is `failed` and says why, such as that GitHub cannot be reached. Check the connection, or [put the programs there yourself](install.md#offline), then click **Connect**.

### Read the log

Open `Humanize Desktop.log` to see connection events, installs, and update checks. The log contains no secrets and resets when it exceeds 40,000 bytes.

macOS:

```sh
open ~/Library/Logs/ai.humanfia.hmz/"Humanize Desktop.log"
```

Windows (PowerShell):

```powershell
notepad "$env:LOCALAPPDATA\ai.humanfia.hmz\logs\Humanize Desktop.log"
```

### Use a custom `hmz` binary {#use-a-custom-hmz-binary}

Name an `hmz-connector`, or an `hmz`, for Local as the key `hmz` of `config.json` in the app's data directory. The app then runs that one, looks for no other, and installs nothing for Local. On Windows, provide a path inside WSL. Quit the app, write the file, then open the app again.

macOS:

```sh
mkdir -p ~/Library/"Application Support"/ai.humanfia.hmz
echo '{"hmz": "/Users/you/src/humanize/.venv/bin/hmz"}' > ~/Library/"Application Support"/ai.humanfia.hmz/config.json
```

Windows (PowerShell):

```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\ai.humanfia.hmz" | Out-Null
Set-Content "$env:APPDATA\ai.humanfia.hmz\config.json" '{"hmz": "/home/you/src/humanize/.venv/bin/hmz"}'
```

Delete the file, or empty its `hmz`, to go back to the `hmz` the app finds or installs.

For more fixes, see [Troubleshooting](troubleshooting.md).

## Good to know

- On Windows, clicking a notification opens its chat or epic only if it arrived since the app started. On macOS, older notifications work too.
- The app suppresses notifications for the chat or epic currently shown in a focused window.
- If you open a `.hmzepic` file before the page finishes loading, the app imports it once the page is ready.
- On Windows, store your repositories inside the WSL Linux home directory, not under `/mnt/c`.
- For file paths, commands, and environment variables, see the [Desktop app reference](../reference/desktop.md).
