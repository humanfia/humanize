---
title: Install and update
description: Install Humanize Desktop or the hmz command, keep them up to date, and remove them cleanly.
---

# Install and update

Humanize comes as **Humanize Desktop** (macOS and Windows) and as the `hmz` command (macOS, Linux, and Windows inside WSL). The app connects to the daemon that `hmz` runs, so it requires `hmz` too.

![What you install on macOS and Linux, and what the app installs for you in WSL on Windows](/diagrams/user-install-1.svg)

Humanize drives a coding agent CLI that you install and sign in to yourself. See [Coding agents](agents.md).

## Install Humanize Desktop

Download the installer from the [latest release](https://github.com/humanfia/humanize/releases/latest).

### macOS

Requires macOS 11 or later on Apple silicon or Intel.

1. Open `humanize-<version>-macos-universal.dmg` and drag **Humanize Desktop** to **Applications**.
2. Open the app from Applications. If macOS blocks it on first launch, click **Done**, open **System Settings → Privacy & Security**, and click **Open Anyway**. Or run this once:

   ```sh
   xattr -dr com.apple.quarantine "/Applications/Humanize Desktop.app"
   ```

3. Install [uv](https://docs.astral.sh/uv/), which [flows and drivers need](#flows-need-python).

When it first connects, the app fetches [the daemon's programs](#programs) of its own version, [the connector](#install-the-connector) among them, where they are not there yet.

### Windows

Requires Windows 10 or later with WSL 2. Humanize, your repositories, and your coding agent CLIs all live in WSL.

1. If you do not have WSL, run this in PowerShell and restart:

   ```powershell
   wsl --install
   ```

2. Run `humanize-<version>-windows-x64-setup.exe`. It installs for your user account without requiring administrator rights.
3. Open **Humanize Desktop** from the Start menu.

The installer adds Humanize Desktop to the Start menu and registers `.hmzepic` files to open with the app. If Windows lacks the WebView2 runtime, the installer downloads it automatically.

Check the box on the final page to add a desktop shortcut; it starts unchecked. Silent and passive installs skip the desktop shortcut, and updates preserve your current shortcut choice.

On first launch, the app puts [the daemon's programs](#programs) of its own version in your default WSL distribution. You install neither the CLI nor [the connector](#install-the-connector) by hand to open the app.

### What flows and drivers need {#flows-need-python}

Flows, and the drivers of coding agents, are written in Python, and the app installs no Python. **Before you start a chat or an epic, install [uv](https://docs.astral.sh/uv/) in WSL**, by which the daemon gets a Python, or have a `python3` of 3.13 or later on your `PATH` there: the daemon makes [environments of its own](../reference/daemon.md#flows-and-drivers) with either, or on the Python that [`HMZ_PYTHON`](../reference/environment.md) names. The same holds for a Mac, and for a machine that you reach over SSH.

## Install the CLI

Run this in a terminal on macOS or Linux, or in a WSL terminal on Windows:

```sh
uv tool install --python '>=3.13' hmz
```

If you need uv, install it first with `curl -LsSf https://astral.sh/uv/install.sh | sh`. `--python '>=3.13'` makes uv use, or fetch, a Python that `hmz` runs on. Without it, uv can pick an older Python and install the newest release that Python supports, which may lack recent security fixes.

Other ways to install or run it:

| Command | What it does |
| --- | --- |
| `pipx install hmz` | Installs `hmz` in an isolated environment, like `uv tool`. |
| `pip install hmz` | Installs into the active Python environment. |
| `uvx --python '>=3.13' hmz run --help` | Runs a command of `hmz` without installing it. The browser page: `uvx --python '>=3.13' hmz-web`. |

With `pipx` or `pip`, use Python 3.13 or newer; on an older Python they install the newest release that Python supports.

`hmz` is the command line, [the terminal interface](terminal.md) and the Python SDK. The first command that needs the daemon fetches [the daemon's programs](#programs).

Install the `[tui]` extra for the colours of code: syntax highlighting where the terminal interface edits a file, e.g. `uv tool install --python '>=3.13' 'hmz[tui]'`. Without it, the file is edited in one colour. What it needs has no ready-made package for Alpine on ARM64. Updates keep the extras you installed.

What the agents packaged in Python need takes no extra: Humanize [installs it itself](agents.md).

Verify the installation:

```sh
hmz version
```

![The command hmz --version printing the installed version](/shots/user-install-version.svg)

If the shell says `hmz: command not found`, run `uv tool update-shell` (or `pipx ensurepath`) and open a new shell.

## Install the browser page

[The browser page](web.md) is a program of its own, `hmz-web`, which needs no `hmz`:

```sh
uv tool install --python '>=3.13' hmz-web
```

`pipx install hmz-web` and `pip install hmz-web` work as well. Update it as you installed it, such as with `uv tool upgrade hmz-web`, when you update `hmz`: `hmz update` leaves it alone.

## The daemon's programs {#programs}

The daemon, `hmz-daemon`, `hmz-connector`, which carries clients to it from outside its machine, and `coganchor`, which runs the agents, are ready-made programs. The first command that needs one of them fetches them all, some tens of megabytes, from the GitHub release of the same version as `hmz`, or as `hmz-web` or Humanize Desktop where that is what needs it. It checks them against the SHA-256 that it was released with, and keeps them in `~/.local/share/hmz/programs/<version>/`. The programs of the two releases fetched last are kept, with those that a daemon, a running flow or the login service still uses, and older ones removed. On a machine reached over SSH or in WSL, the release that `~/.local/bin/hmz-daemon` or `~/.local/bin/hmz-connector` there leads to stays too. On Linux, a shell without `XDG_RUNTIME_DIR`, such as that of a cron job, looks for them in `/run/user/<uid>` as well, and removes none where that is not there.

`hmz-daemon` and `hmz-connector` are also linked into `~/.local/bin`, unless something else of yours is there by that name.

There are programs for:

- Linux on x86-64 and ARM64, whichever the distribution
- macOS 11 or later on Apple silicon and Intel

On anything else, `hmz` installs, but says that no daemon is built for the machine.

### Fetch them ahead of time

```sh
hmz update --programs
```

This fetches the programs of the installed `hmz` where they are not there yet, and updates nothing. Run it:

- while you build a container image, or to fill a CI cache of `~/.local/share/hmz/programs`
- before you go offline
- before a Python program uses Humanize, since the Python SDK fetches nothing [unless the program asks it to](../builder/sdk.md#fetch-the-programs)
- when something says that there is no `hmz-daemon`, as in a Python project that pins an older `hmz`, whose programs were removed since

The download goes through the proxy that `HTTPS_PROXY` names. It trusts the public certificate authorities, not the ones added to your system. **Where your network's proxy re-signs TLS**, set `SSL_CERT_FILE` to a PEM file that holds the proxy's certificate authority.

### Without a connection to GitHub {#offline}

Where a machine is offline, or reaches only a mirror of PyPI, bring the programs from one that reaches GitHub. Set `version` to the version of `hmz` on the machine they are for, and `platform` to `linux-x86_64`, `linux-aarch64`, `darwin-x86_64` (Intel) or `darwin-aarch64` (Apple silicon). Download the archive:

```sh
version=0.6.0 platform=linux-x86_64
curl -fLO "https://github.com/humanfia/humanize/releases/download/v$version/hmz-daemon-$version-$platform.tar.gz"
```

Copy it to the machine, and unpack it there:

```sh
version=0.6.0 platform=linux-x86_64
(umask 077 && mkdir -p ~/.local/share/hmz/programs/$version)
tar -xzf "hmz-daemon-$version-$platform.tar.gz" -C ~/.local/share/hmz/programs/$version
```

The `umask` keeps `~/.local/share/hmz`, which also holds your epics and chats, to you alone where this makes it. `hmz` uses the programs it finds there as they are, and fetches nothing. Do this for each version of `hmz` you install. Write a pre-release as the [release](https://github.com/humanfia/humanize/releases) does: `0.6.0-beta.1` where `hmz version` prints `0.6.0b1`, and `0.6.0-alpha.1` where it prints `0.6.0a1`. If you set `XDG_DATA_HOME`, the directory is `hmz/programs/<version>/` in that one.

## Install the connector

`hmz-connector` carries clients to the daemon from outside the machine it runs on. It comes with [the daemon's programs](#programs): `hmz` fetches it where it is not there yet, and there is nothing to do. It is used on a machine that:

- runs Humanize Desktop, on Windows in WSL
- is reached over SSH or WSL
- listens for TCP or P2P routes, with `hmz-daemon serve --listen`

Check that `hmz` finds it:

```sh
hmz doctor
```

Its line `connectors` says which one it found.

`hmz` runs the one of its own version: among the programs it fetched, or else on your `PATH`. To run another, set [`connector`](../reference/settings.md) to its path. It is also on the [releases](https://github.com/humanfia/humanize/releases) page by itself, as `hmz-connector-<version>-<platform>.tar.gz`, for a machine that is to have nothing else of Humanize.

The login service looks on the `PATH` of the shell where you ran `hmz-daemon service install`, after the programs `hmz` fetched. If the program is only in a directory that was not on it, set `connector`, or uninstall and install the service again.

**A service installed by 0.5.0-beta.1 or earlier recorded no `PATH`**, on Linux and macOS, and skips its listeners after you upgrade even if your shell finds the program. [Install it again](daemon.md#run-it-at-login).

A command that needs it and does not find it says where to get it. `hmz update` leaves one that you put there yourself alone: download it again when you update `hmz`.

## Update

### In the app

Humanize Desktop checks for a new release a few seconds after launch and every 6 hours after that. It downloads updates in the background and then prompts you once:

- **Restart** installs the update and reopens the app.
- **Later** installs it when you quit.

To check manually, choose **Check for Updates…** from the **Humanize** menu on macOS, or from the tray icon menu on Windows. A progress window opens and then offers the update, confirms you are up to date, or explains why the check failed.

![The Software Update window says Checking for Updates, then shows the download filling a bar](/shots/user-install-check-for-updates.svg)

The updated app puts the daemon's programs of its new version beside the earlier ones, on a Mac and in WSL. A daemon that is running, and its epics, go on with those they were started from until it stops. The app never modifies an `hmz` you installed: update that from the command line.

### From the command line

```sh
hmz update
```

This asks the daemon, which checks PyPI at most once a day, for the newest release and updates `hmz` using the tool that installed it: `uv tool`, `pipx`, or `pip`. Then it fetches [the programs](#programs) of the new release. If you are already current, it reports that, and fetches the programs only where they are missing. The `hmz update` of 0.5 or earlier does not fetch them: the next command that needs the daemon does, or run `hmz update --programs`.

A `uv tool` installation made on an older Python stays on the newest release that Python supports, and `hmz update` cannot move it. Reinstall it on Python 3.13 or newer with `uv tool install --force --python '>=3.13' hmz`, adding the extras you used, such as `'hmz[all]'`. For `pipx` or `pip`, uninstall it and install again with Python 3.13 or newer.

After upgrading from 0.4.5 or earlier with `pip`, or with a `pipx` that uses `pip`, install Humanize once more. `hmz` prints the command that does it. `pip` removes the old package after it installs the new ones, and with it the files that moved from one package to another. `uv` does not need this.

After upgrading from 0.5 with `pip`, its packages `hmz-cli`, `hmz-tui`, `hmz-daemon`, `hmz-core` and `hmz-coganchor` stay behind. Nothing uses them any more. Removing them also removes files that `hmz` and `hmz-flowrt` have now, so put those back at once, with the version that `pip show hmz` prints:

```sh
python -m pip uninstall hmz-cli hmz-tui hmz-daemon hmz-core hmz-coganchor
python -m pip install --force-reinstall --no-deps hmz==<version> hmz-flowrt==<version>
```

If you removed them and forgot the second line, `hmz` prints the command that puts the files back. With a `pipx` that uses `pip`, run `pipx reinstall hmz` instead. `uv tool` removes the old packages itself.

0.6 has fewer commands than 0.5. These are unknown commands now, and exit 2. Change the scripts and services that run them:

| Was | Now |
| --- | --- |
| `hmz web` | `hmz-web`, which [`uv tool install hmz-web`](#install-the-browser-page) installs |
| `hmz serve` | `hmz-daemon serve`; for the login service, run [`hmz-daemon service install`](daemon.md#update-while-a-daemon-is-running) once |
| `hmz ctl run`, `status`, `stop` | `hmz-daemon run`, `status`, `stop` |
| `hmz ctl runners` | `hmz remote runners` |
| `hmz service install`, `uninstall`, `status` | `hmz-daemon service install`, `uninstall`, `status` |
| `hmz connector stdio`, `tcp`, `p2p` | `hmz-connector stdio`, `tcp`, `p2p` |
| `hmz connector list` | `hmz doctor`, whose line `connectors` says it |

The `hmz` and the app of 0.5 run `hmz connector stdio` on the machines they reach over SSH, and so cannot reach one that has 0.6 alone: update them too. 0.6 reaches a machine that has 0.5: see [Connect to other machines](daemons.md#choose-how-to-connect).

If the `config.json` of Humanize Desktop names an `hmz`, name an `hmz-connector` there instead, or remove the key: the app connects to Local by no `hmz` any more. See [Desktop app](../reference/desktop.md#the-hmz-connector-to-run).

![The command hmz update saying the installed version is the newest release](/shots/user-install-update.svg)

The terminal interface and the web page sidebar both notify you when a newer `hmz` is out; the daemon bar's menu gains an **Update** item that copies `hmz update`. With `uvx`, run `uvx --python '>=3.13' hmz@latest` instead.

## Shell completion

`hmz help completions bash`, `zsh` or `fish` prints a completion script for that shell: see [Complete commands with Tab](command-line.md#complete-commands-with-tab). In a chat, the input box completes commands, skills and files of its own: see [Commands, skills and files in a chat](chat-input.md).

## Uninstall

Removing the app leaves `hmz` and your epics intact, and removing `hmz` leaves the app intact.

| To remove | Do this | What stays until you delete it |
| --- | --- | --- |
| The app, macOS | Quit it, then move it from Applications to the Trash. | `~/Library/Application Support/ai.humanfia.hmz`, and the folders of the same name under `~/Library/WebKit`, `~/Library/Caches` and `~/Library/Logs` |
| The app, Windows | **Quit** from the tray icon, then **Settings → Apps → Installed apps**. | `%APPDATA%\ai.humanfia.hmz`, `%LOCALAPPDATA%\ai.humanfia.hmz` and `%ProgramData%\ai.humanfia.hmz` |
| The CLI, the browser page | `uv tool uninstall hmz`, `pipx uninstall hmz` or `pip uninstall hmz` (in WSL on Windows); the same with `hmz-web` | `~/.config/hmz`, `~/.local/share/hmz`, `~/.local/state/hmz` and `~/.cache/hmz` (or `hmz` in the folders `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` name), and `.hmz/` in each project where you keep flows |

If you ever ran `hmz-daemon service install`, or `hmz service install` of an earlier release, run `hmz-daemon service uninstall` before you remove the CLI.

To erase your epics, chats, accounts, installed flows and [the daemon's programs](#programs), delete `~/.local/share/hmz`. To remove only the programs, delete `~/.local/share/hmz/programs`: `hmz` fetches them again when it next needs the daemon. See [Files on disk](../reference/files.md) for the full list of files.

## Good to know

- After `hmz update`, running epics and chats keep the old release until they end, and `hmz update` tells you so. The daemon moves to the new release once it restarts, without stopping them, except under a Linux login service that 0.5.0-beta.1 or earlier installed and when upgrading from a release before 0.4.0: see [The daemon](daemon.md#update-while-a-daemon-is-running).
- `hmz update` refuses to update an installation made from a checkout or URL. Update those at their source.
- `hmz update` only installs full releases, never pre-releases. The app updates to a beta only if it is already a pre-release, and to an alpha only if it is already an alpha.
- The app cannot update itself while running from the disk image. Move it to Applications first.
- Deleting the app's data folder forgets its daemons and the secrets you typed for them, so you must add each remote daemon again. See [Connect to other machines](daemons.md).
- Apps of 0.5 and earlier installed `hmz` in WSL with uv, and downloaded uv to `~/.local/bin/uv` where there was none. Both stay, but flows and drivers no longer run on the Python of that `hmz`: the daemon makes environments of its own for them, the drivers' under `~/.local/share/hmz/python/`. It makes them with uv, or on the first `python3` on your `PATH`, which has to be 3.13 or later. A Python you name with `HMZ_PYTHON` comes first: the drivers' environment is made on it, and flows run on it where it has `hmz-flowrt`. See [Flows and drivers](../reference/daemon.md#flows-and-drivers). Update that `hmz` with `hmz update`.
- Installing, updating, or uninstalling Humanize never touches your coding agent CLIs or their logins.
- The app's native menus and update windows always appear in English, regardless of the page language.
