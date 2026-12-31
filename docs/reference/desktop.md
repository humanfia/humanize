---
title: Desktop app
description: Look up what Humanize Desktop ships as, which files it keeps, its menus, the environment variables it reads, and what the page inside it is allowed to do.
---

# Desktop app

Look up the files, menus, environment variables, commands and limits of Humanize Desktop. To use the app, see [Humanize Desktop](../user/desktop.md). To install or update it, see [Install and update](../user/install.md).

## Platforms and artefacts

Every release on [GitHub](https://github.com/humanfia/humanize/releases/latest) includes these files:

| File | For |
| --- | --- |
| `humanize-<version>-macos-universal.dmg` | macOS 11 or later, Apple silicon and Intel in one disk image |
| `humanize-<version>-windows-x64-setup.exe` | Windows 10 or later on x64, with WSL 2 |
| `humanize-<version>-macos-universal.app.tar.gz` | The signed macOS update the app downloads by itself |
| `humanize-<version>-windows-x64-setup.exe.sig` | The signature of the Windows update |
| `latest.json` | What the app reads to find an update, for `darwin-aarch64`, `darwin-x86_64` and `windows-x86_64` |

Only releases signed with the updater's key include the last three files. The app never offers an unsigned release as an update.

| Property | macOS | Windows |
| --- | --- | --- |
| Name | `Humanize Desktop` (menu bar: `Humanize`) | `Humanize Desktop` |
| Identifier | `ai.humanfia.hmz` | `ai.humanfia.hmz` |
| Installed as | `Humanize Desktop.app`, dragged to Applications | `%LOCALAPPDATA%\Humanize Desktop\humanize.exe`, for the current user only, no administrator |
| Signing | Apple Developer ID and notarized where the release has one, ad hoc otherwise | Not signed |
| Page address inside the window | `tauri://localhost/` | `http://tauri.localhost/` |
| User agent ends with | `humanize-desktop/<version>` | `humanize-desktop/<version>` |
| Local daemon route | `unix:` | `wsl` |
| Puts [the daemon's programs](../user/install.md#programs), of the app's version | On the Mac, when it first connects | In the default WSL distribution, at launch |

The app opens `.hmzepic` files (media type `application/vnd.hmz.epic+gzip`, macOS type identifier `ai.humanfia.hmz.epic`). The executable also takes a `.hmzepic` path as its argument, relative to the current directory. If the app is already running, the second launch hands the file to it: the running app imports the epic and comes forward.

```sh
"/Applications/Humanize Desktop.app/Contents/MacOS/humanize" run.hmzepic   # macOS
humanize.exe run.hmzepic                                                    # Windows
```

### What the app downloads

| What | Version | When | Where it goes |
| --- | --- | --- | --- |
| `hmz-daemon`, `hmz-connector` and the `coganchor` builds they use, in one archive of the GitHub release | The app's version | When it finds no `hmz-connector` of its version: on a Mac as it first connects, on Windows at launch, and on the host of an `ssh` route once you agreed | `~/.local/share/hmz/programs/<version>/` on that machine, in WSL on Windows. Where the login shell there sets `XDG_DATA_HOME`, `hmz/programs/<version>/` in that |
| The app's own update | Newer than the running version | 5 seconds after launch, then every 6 hours | Replaces the app |

The machine that gets the programs downloads them itself, with `curl` or GNU `wget`, over https alone. Where it cannot, the app downloads them and sends them to it. Either way the archive is checked against the SHA-256 that the app was built with before anything of it is unpacked, and refused where it is another. The app installs no `hmz`, no uv and no Python.

The programs go beside those of other versions. A daemon that is running, and its epics, go on with those they were started from. Those that nothing uses any more are removed, but for the version put there last before; where it cannot be told which are in use, none are.

The app accepts an app update only if signed with the updater's key, and offers a beta only to alpha and beta builds, and an alpha only to alpha builds.

## Files the app keeps

### Data directory

The data directory is `~/Library/Application Support/ai.humanfia.hmz/` on macOS and `%APPDATA%\ai.humanfia.hmz\` on Windows. The app stores only these entries in it, and reads one you write:

| Entry | Holds |
| --- | --- |
| `.window-state.json` | The window's size, position and whether it is maximized |
| `config.json` | Yours to write; the app never writes it. See [The `hmz` to run](#the-hmz-to-run) |

If you delete the data directory while the app is closed, your window placement and `config.json` are lost. The daemons the page keeps, and their secrets, are in the web view's stores, not here.

Earlier releases kept `identity/` and `easytier.json` here, and the downloaded EasyTier programs under `easytier/`. A later app leaves them in place and never reads them; you may delete them.

### Other files

| File | macOS | Windows |
| --- | --- | --- |
| Log, `Humanize Desktop.log` | `~/Library/Logs/ai.humanfia.hmz/` | `%LOCALAPPDATA%\ai.humanfia.hmz\logs\` |
| Web view stores (preferences, remote daemons and their secrets) | `~/Library/WebKit/ai.humanfia.hmz/` and `~/Library/Caches/ai.humanfia.hmz/` | `%LOCALAPPDATA%\ai.humanfia.hmz\EBWebView\` |
| Single-instance socket, while the app runs | `/tmp/ai_humanfia_hmz_si.sock` | None |
| Downloads from the page | `~/Downloads/` | The Downloads folder |
| Notification logo | None | `%ProgramData%\ai.humanfia.hmz\logo.png` |
| While an update installs | Temporary directories named `tauri_current_app…` and `tauri_updated_app…`, removed afterwards | The downloaded installer, in the Windows temporary directory |

The app empties the log when it exceeds 40,000 bytes. The log records installs, opened and closed connections, and update check results. It contains no secrets.

Downloads never overwrite existing files. If a name is taken, the app appends ` (1)`, ` (2)` and so on before the extension.

### The `hmz` to run

To make the app run a particular `hmz-connector`, or an `hmz` that has one, for Local, write `config.json` in the data directory:

```json
{"hmz": "/home/you/src/humanize/.venv/bin/hmz"}
```

The app then runs that program, looks for no other, and installs nothing for Local. A file named `hmz-connector` is run with `stdio`, any other with `connector stdio`. On Windows, give a path inside WSL. An empty value, a missing file, or a file that is not such an object names none, and the app runs the `hmz-connector` it finds or puts there; a file that cannot be read or is not JSON is also noted in the log. The app never writes this file.

### Files of release 0.3

Release 0.3 of the app used the identifier `ai.humanfia.humanize`. Desktop startup uses the current app's directories. On macOS, run `hmz migrate` from a terminal to review copying the earlier Application Support directory, including window placement and `config.json`. Earlier web-view data, caches and logs stay where they are. On Windows, earlier data under `%APPDATA%`, `%LOCALAPPDATA%` and `%ProgramData%` stays in place.

On Windows, an update also gives the Start menu and desktop shortcuts it keeps the new identifier, which notifications are shown under.

The app writes the daemon's programs into the data directory of `hmz`, and to the others only by running those. See [Files on disk](files.md).

## Menus

### macOS menu bar

| Menu | Item | Key | Does |
| --- | --- | --- | --- |
| **Humanize** | **About Humanize** | | Shows the app's name and version |
| | **Check for Updates…** | | Looks for an update now and says what it found |
| | **Hide Humanize**, **Hide Others**, **Show All** | | The standard macOS items |
| | **Quit Humanize** | | Quits the app. Epics keep running |
| **Edit** | **Undo**, **Redo**, **Cut**, **Copy**, **Paste**, **Select All** | | The standard macOS items |
| **View** | **Reload** | <kbd>⌘R</kbd> | Loads the page again. Every connection closes and opens again |
| | **Actual Size** | <kbd>⌘0</kbd> | Sets the zoom to 100% |
| | **Zoom In** | <kbd>⌘=</kbd> | Multiplies the zoom by 1.1, up to 300% |
| | **Zoom Out** | <kbd>⌘-</kbd> | Divides the zoom by 1.1, down to 50% |
| | Full screen | | The standard macOS item |
| **Window** | **Minimize**, **Zoom**, **Close Window** | | The standard macOS items. Closing hides the window |
| **Help** | **Documentation** | | Opens `https://humanfia.ai/humanize/` in the browser |

Standard items use the default macOS shortcuts. Zoom resets when you quit the app. **Check for Updates…** is disabled in development builds and reads **Checking for Updates…** during a check. Menus remain in English regardless of the page language.

### Windows tray menu

Windows has no menu bar. Left-click the tray icon to show the window, or right-click it to open this menu:

| Item | Does |
| --- | --- |
| **Show Humanize Desktop** | Shows the window |
| **Check for Updates…** | Looks for an update now and says what it found |
| **Documentation** | Opens `https://humanfia.ai/humanize/` in the browser |
| **Quit** | Quits the app. Epics keep running |

The top-right window buttons are **Minimize**, **Maximize** (**Restore Down** when maximized) and **Close**, each 46 by 32 pixels. **Close** hides the window. Use the standard WebView2 shortcuts to reload and zoom.

### Update dialogs

| Dialog | Buttons | Meaning |
| --- | --- | --- |
| `Humanize Desktop <version>` | **Restart**, **Later** | An update is downloaded. **Restart** installs it now. **Later** installs it when the app quits |
| `Humanize Desktop is up to date` | **OK** | A check by hand found nothing newer |
| `Update failed` | **OK** | A check by hand failed, with the reason |
| `Update failed`: `Humanize Desktop cannot replace itself where it is. Move it to Applications, and open it from there.` | **OK** | macOS: a check by hand where the app cannot replace itself |
| `Update failed`: `Humanize Desktop cannot replace itself where it is. Install it for yourself with its setup, and open it from there.` | **OK** | Windows: the same |

During a check by hand, a small `Software Update` window shows the check, then the download's progress. The app downloads no update where it cannot replace itself. On macOS that is an app run from the disk image, moved aside by Gatekeeper, or in a folder you cannot write; on Windows, one run from outside the folder its setup installed it in.

## Environment variables

At launch, the app queries your login shell (or the WSL login shell on Windows) for its environment. It waits 5 seconds before falling back to its own environment.

| Variable | Effect |
| --- | --- |
| `SHELL` | The login shell that is asked. `/bin/zsh` where it is not set on macOS |
| `PATH` | Where the coding agents are found, and an `hmz-connector` where the programs directory has none. The app adds `~/.local/bin`, `/opt/homebrew/bin` (macOS only), `/usr/local/bin`, `/usr/bin` and `/bin` where they are missing |
| `XDG_DATA_HOME` | Where the daemon's programs are: `hmz/programs/` in it, else in `~/.local/share` |
| `HTTPS_PROXY`, `https_proxy`, `ALL_PROXY`, `all_proxy` | The proxy for downloading the daemon's programs. Where the app downloads them itself, the first one set is used |

The app reads no `HUMANIZE_HMZ`: name the `hmz` to run in `config.json` instead (see [The `hmz` to run](#the-hmz-to-run)). For variables read by `hmz` itself, see [Environment variables](environment.md).

## Building from source

The app is a Tauri 2 project in `packages/hmz-desktop/`, built with pnpm. Run these in that directory:

| Command | Does |
| --- | --- |
| `pnpm dev` | Runs the app on the page in `packages/hmz-web/src/hmz/web/static/` |
| `pnpm build` | Builds the app and its disk image on macOS, the installer on Windows |
| `pnpm dmg-background` | Draws the disk image's backgrounds again. macOS only |
| `pnpm nsis-images` | Draws the Windows installer's pictures again |

A build from source has version `0.0.0`, which makes it a development build. Development builds install nothing anywhere, skip update checks, and run the program that `config.json` names or the first there is of: an `hmz-connector` of version `0.0.0`, that of the newest release in the programs directory, one on `PATH`, and an `hmz` that has one. A build whose version is a release's needs the `packages/hmz-sdk-python/src/hmz/sdk/programs.json` of that release, which holds the SHA-256 of its programs, and is refused without it by the release's build.

## Commands the page may call

The page inside the window can call only these app commands. Bytes pass as base64 in `data`.

| Command | Arguments | Answer | Does |
| --- | --- | --- | --- |
| `notify` | `{title, body, address}` | Nothing | Shows a system notification. A click opens `address` when it is a `#/` address of the page of at most 2048 characters |
| `file_read` | `{path, offset, length}` | `{data, eof}` | Reads a `.hmzepic` that was opened with the app or dropped on it, at most 1,048,576 bytes a call |
| `pipe_open` | `{route, secret}` | `{pipe}` | Opens a connection to one daemon. `secret` is the daemon's secret for a `tcp` or `p2p` route, and is left out for the others |
| `pipe_send` | `{pipe, data}` | Nothing | Sends bytes on a connection that is `up` |
| `pipe_close` | `{pipe}` | Nothing | Closes a connection |
| `pipe_answer` | `{pipe, install}` | Nothing | Answers a connection that is `asking`: `install` is `true` to put the daemon's programs on the remote machine, `false` to leave it. Does nothing for any other connection |

The app sends these events to the page:

| Event | Payload | Meaning |
| --- | --- | --- |
| `pipe_state` | `{pipe, state, detail}` | `state` is `connecting`, `asking`, `installing`, `up` or `failed`. `asking` waits, with no time limit, for `pipe_answer` |
| `pipe_data` | `{pipe, data}` | Bytes from the daemon |
| `pipe_closed` | `{pipe, why}` | The connection ended. `why` is `closed` when the page closed it, otherwise the reason |

The page can also drag and zoom the window by its top row, and minimize, maximize and close it on Windows. The app tells the page whether the window is full screen. The page has no other app privileges. Each face runs in an isolated frame and cannot call any commands.

The launch screen has its own commands: `status`, and on Windows `retry` and `keep` (for the **Retry** and **Continue** buttons). `status` returns `starting` or `running`, and on Windows also `installing`, `install-failed` or `missing`.

### Routes the app opens

| Route | Opened by |
| --- | --- |
| `unix:` | The app, on macOS only, by running `hmz-connector stdio` |
| `wsl` | The app, on Windows only |
| `ssh://`, `tcp://`, `p2p` | The app, on both |

The app keeps no TLS of its own. It opens a `tcp` or `p2p` route by running `hmz-connector stdio --route <route>`, through your login shell on macOS and inside WSL on Windows, and writes `{"secret": "…"}` as that process's first line; that process makes the TLS 1.3 connection with the secret's key and passes the NDJSON lines through in the clear. A `stdio` process answers with the line `{"hmz":"stdio/1"}` before any other. For the route grammar, see [Daemon and wire](daemon.md).

A connection that fails or ends gives its reason as a sentence. The most common are:

| Reason | Meaning |
| --- | --- |
| `<route> cannot be reached from here.` | The app opens no such route on this platform |
| `<route> needs the secret of the daemon it reaches.` | A `tcp` or `p2p` route was opened without a secret |
| `hmz is not installed on this machine.` | macOS: a development build found no `hmz-connector` and no `hmz` for `unix:`, `tcp` or `p2p` |
| `hmz is not installed on <host>.` | An `ssh` route found nothing of Humanize on the host. It is the detail of `asking`, and the reason the connection fails when the answer is no |
| `hmz <version> is there, and not hmz <version>.` | An `ssh` route found another release on the host. It is the detail of `asking`: a no connects through that release |
| `hmz <version> is there without its programs.` | An `ssh` route found the `hmz` of the app's own version on the host, and none of the programs it needs. It is the detail of `asking`: a no connects through that `hmz`, which has to fetch them itself |
| `hmz <version> is there, and is too old to be reached.` | An `ssh` route found an `hmz` with no `hmz connector stdio` on the host. It is the detail of `asking`: after a no the connection fails with the reason below |
| `<url> could not be fetched: <why>` | The programs could be downloaded neither by that machine nor by the app |
| `<url> is not the archive this app was released with: …` | The archive that came has another SHA-256 than the release's. Nothing of it was unpacked |
| `hmz <version> on <host> is too old to be reached: it has no daemon command.` | The `hmz` on the host has no `hmz connector stdio`, and nothing newer was put there |
| `<route> did not open within 30 seconds.` | The connection or its TLS took too long |
| `hmz: the daemon cannot be reached: the other end did not accept this secret` | The daemon has no such secret: it was mistyped, rotated or revoked. Ask for a new one with `hmz secret create` |
| `hmz: the daemon cannot be reached: <why>` | The connection, or its TLS, failed for another reason |
| `The daemon closed it.` | The daemon ended the connection without saying why. Otherwise the reason is the last line its process wrote to standard error |

### Limits

| Limit | Value |
| --- | --- |
| Opening a connection, TLS included | 30 seconds |
| Finding what an ssh host has | 60 seconds |
| Putting the programs on a machine | 900 seconds in all, sending them from the app included |
| Waiting for `pipe_answer` while `asking` | No limit |
| WSL starting | 60 seconds |
| An update check or download | 5 minutes |
| A process still running after quit | Killed after 3 seconds |
| First window size | 1280 by 820 |
| Smallest window size | 640 by 480 |

## Content security policy

Every page in the window follows this policy:

| Directive | Value |
| --- | --- |
| `default-src` | `'self'` |
| `connect-src` | `'self' ipc: http://ipc.localhost` |
| `script-src` | `'self' 'unsafe-inline'` |
| `style-src` | `'self' 'unsafe-inline'` |
| `img-src` | `'self' data: blob:` |
| `font-src` | `'self' data:` |
| `frame-src` | `'self'` |

The main page narrows the policy to `script-src 'self'`, blocking inline scripts; inline scripts run only inside face frames. `'self'` lets the page fetch its own files, such as its translations. `ipc:` and `http://ipc.localhost` handle app commands, and every connection to a daemon goes through them.

The window loads only the launch screen and the bundled page. Any `http`, `https` or `mailto` link opens in your default browser; all other addresses are blocked.
