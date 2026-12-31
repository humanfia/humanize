---
title: The daemon
description: Know what the daemon is, when it starts and stops, how to keep it running as a login service, and where its files are.
---

# The daemon

The daemon is one background process per machine and user. It holds every epic and chat so they keep running when you close a window. The first interface that needs the daemon starts it automatically. It is a program of its own, `hmz-daemon`, which `hmz` and `hmz-web` [fetch](install.md#programs) the first time they need it.

![Humanize Desktop, hmz-web, hmz, hmz run, hmz chat and a Python program all reach one daemon, which keeps one host process per workspace, chat or command-line run](/diagrams/user-daemon-1.svg)

Every interface connects to that one daemon. The daemon starts a host process for each workspace, chat, and epic started by `hmz run`. A host runs each flow and each driver in a process of its own, so that one that crashes ends neither the host nor the daemon. If the daemon exits or restarts, its hosts keep running. Hosts and interfaces reconnect to the next daemon.

## When it starts and stops

You do not need to start or stop the daemon by hand.

| What happens | When |
| --- | --- |
| The daemon starts | The first time you run `hmz`, `hmz run`, `hmz chat` or `hmz-web`, or open Humanize Desktop, and none is running. A Python program that uses Humanize starts it the same way, but does not fetch `hmz-daemon` [unless it asks to](../builder/sdk.md#fetch-the-programs): run `hmz update --programs` before it. |
| A host closes | When no interface is attached to it and it holds no run. A host that no interface ever attached to waits 60 seconds after it started first. |
| A host stays | While it holds a run, and after a flow ended with nobody watching, until an interface opens that workspace to read the result. |
| A chat folds away | 60 seconds after its turn ended with nobody reading it. It carries on when you return to it. |
| The daemon exits | An on-demand daemon exits 2 seconds after its last host and client are gone, or after 60 seconds if nothing ever connected. After detecting an update, it can leave its hosts running and exit if it has gone 2 seconds without a connected interface and holds no Ai-chan conversation. |
| A host crashes | The daemon writes each epic or chat the host held as `failed`, and says why in that epic's `host.log`: at once, or as the next daemon starts if none was running. A host told to close that has not gone 20 seconds later is ended, with what it started, by force. |
| The daemon stays up | When you ran it with `hmz-daemon serve` or `hmz-daemon run`, or installed the service. `hmz-daemon serve` and the service also open its listeners for other machines. |

A reboot ends the daemon and every run it holds. See [Leave it running and come back](leaving.md) for what happens when you close a window, and [Resume a run](resuming.md) to pick a run up later.

## In the app

Open **Settings**, then **Daemons** in Humanize Desktop or the browser page. You see **Local** on the first row with the machine's name and the state **up**.

![Settings, Daemons in Humanize Desktop: one row, Local, on the machine studio, state up](/shots/user-daemon-app.svg)

When Humanize Desktop opens, it starts the daemon through your login shell using the `hmz` that shell finds. On Windows, Local is the daemon inside WSL. Quitting the app does not stop the daemon or its runs. See [Humanize Desktop](desktop.md).

To add daemons from other machines to this list, see [Connect to other machines](daemons.md).

## In the terminal

Run `hmz tui`. It shows `connecting to the runs held here` while it reaches or starts the daemon, then opens the interface.

Type `/settings daemons` to see the daemon list. This machine's daemon is the `Local` row.

![The Daemons page of /settings in the terminal: one row, Local, this machine](/shots/user-daemon-terminal.svg)

## From the command line

| Command | What it does |
| --- | --- |
| `hmz-daemon status` | Says whether the daemon runs, and its process ID. |
| `hmz-daemon stop` | Stops the daemon. Its hosts, and their runs, go on. |
| `hmz remote runners` | Lists its hosts and what each runs. |
| `hmz-daemon fetch` | Fetches the [drivers](../reference/daemon.md#flows-and-drivers) and makes the Python environments they and flows run in, for when there is no network. |
| `hmz-daemon serve` | Runs the daemon in the foreground, with listeners for other machines. |
| `hmz-daemon service install` | Runs `hmz-daemon serve` at every login. |

`hmz-daemon` is a link in `~/.local/bin`, which `hmz` makes as it fetches the program. If your shell says `hmz-daemon: command not found`, run `hmz update --programs`, and see that `~/.local/bin` is on your `PATH`.

The daemon itself listens only on Unix sockets that you alone can open, never on the network. Listeners for other machines are processes of their own, which `hmz-daemon serve` starts from the [`hmz-connector`](install.md#install-the-connector) program. Humanize Desktop and routes over SSH or WSL run `hmz-connector stdio` for you, and so can [a client you write](../tutorials/custom-client.md). To let other machines in, and to reach theirs, see [Connect to other machines](daemons.md).

### Run it in the foreground

```sh
hmz-daemon serve
```

Run `hmz-daemon serve` to keep the daemon and any configured listeners in your terminal until you press <kbd>ctrl+c</kbd>. It never exits when idle. Pressing <kbd>ctrl+c</kbd> leaves the hosts running. If a daemon already runs, `hmz-daemon serve` leaves it alone and runs only the listeners.

Pass `--listen` as many times as you need to open TCP or P2P listeners for other machines, which needs [`hmz-connector`](install.md#install-the-connector). Each prints one line when it opens:

```text
hmz-daemon serve: listening on tcp://0.0.0.0:41817
```

A listener opens only once this machine holds a secret. Make one with `hmz secret create <name>`.

See [Connect to other machines](daemons.md) for how listeners work, and the [daemon reference](../reference/daemon.md) for listener specs.

To run the daemon without listeners, use `hmz-daemon run`. If a daemon is already running, it refuses and exits with status 1:

```text
hmz-daemon: a daemon is already running (pid 48213)
```

A daemon that is stopping takes no more connections and does not count as running. The new one waits for it to go, up to 30 seconds (8 on macOS), and then takes its place. If the old one is still there after that, the new one refuses as above.

### Run it at login

```sh
hmz-daemon service install
```

Run `hmz-daemon service install` to write and start a user service. The service runs `hmz-daemon serve` at login and restarts it if it exits. If a daemon is running already, `hmz-daemon serve` leaves it alone and starts one when it ends. Use this on a machine that other machines need to reach before anyone opens Humanize on it. Check its state with `hmz-daemon service status`.

Hosts, and their runs, go on when the service restarts or you uninstall it, and the next daemon takes them over.

**On Linux, your last logout ends the service, its hosts and their runs**, unless your account lingers: systemd then ends everything it runs for you. On a machine that is to keep them while nobody is logged in, run `loginctl enable-linger`, which also starts the service at boot.

On Linux, if `hmz-daemon serve` is killed outright, its connectors end with it and leave their ports to the next one. **An `hmz-connector` with file capabilities is the exception**, such as one given `setcap cap_net_bind_service=+ep` to listen on a port below 1024, and so is one with a set-user-ID bit. End it yourself with `kill`, or it keeps its port.

**If 0.5.0-beta.1 or earlier installed the service, install it again**, on Linux and macOS. It recorded no `PATH`, so it may not find [`hmz-connector`](install.md#install-the-connector), and then opens no listener. On Linux, run `hmz-daemon service install` without uninstalling first: it writes the service anew and restarts it, and its hosts go on. Stopping the older service with `systemctl` ends them. On macOS, run `hmz-daemon service uninstall` first.

```sh
hmz-daemon service uninstall
```

Run `hmz-daemon service uninstall` to stop the service and remove its file.

| System | Service | File |
| --- | --- | --- |
| macOS | launchd agent | `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist` |
| Linux | systemd user unit | `$XDG_CONFIG_HOME/systemd/user/hmz-daemon.service`, or `~/.config/systemd/user/hmz-daemon.service` when `XDG_CONFIG_HOME` is unset or not an absolute path |

On Linux, the systemd user manager's `XDG_CONFIG_HOME` determines where the unit file goes. You can see it with `systemctl --user show-environment`. Inside the unit, `hmz-daemon service install` records the locations and the `PATH` from the shell where you ran the command. On macOS it records them in the launch agent.

Each command prints the file it wrote or removed: `hmz-daemon service: installed <path>` or `hmz-daemon service: uninstalled <path>`.

The service does not take `--listen`. It opens the listeners configured in the `listen` setting. See [settings.toml](../reference/settings.md).

### Set the environment for agents

Every host and agent inherits the daemon's environment. A daemon started on demand uses the environment of the command that started it.

The daemon keeps the caller's `HUMANIZE_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME`, and `XDG_RUNTIME_DIR`. Variables the caller left unset stay unset. If the runtime directory is unusable, the daemon and its children use the caller's effective temporary directory as `TMPDIR` so they can find the same socket.

For an installed service, the caller is the shell where you ran `hmz-daemon service install`. Install from the environment your clients use. To refresh what it recorded, install the service again from that environment, on macOS after `hmz-daemon service uninstall`. On Linux, installing it again restarts it where what is written changed.

Because the login service has no terminal, the daemon reads the environment of your login shell to find coding agent CLIs on your `PATH`. A csh or tcsh login reads its rc file and `.login` with `prompt` set, so interactive profile sections run. Sh-family shells export their environment directly, including exported Bash functions. If the shell fails or does not answer within 5 seconds, the daemon reports the failure on standard error and keeps its own environment. Either way, it appends missing directories to `PATH` in this order: `~/.local/bin`, `$UV_TOOL_BIN_DIR`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin`, and `/bin`.

After changing your shell profile, restart the daemon so new hosts see the update. Hosts that stay running keep their original environment. An installed service restarts the daemon automatically after `kill <pid>`. Find the `pid` in `daemon.json`, listed below.

## Find its files and log

Look in `hmz/` inside `$XDG_RUNTIME_DIR` where that is a directory of yours, and otherwise in `hmz-<uid>/` inside the system's temporary directory, where `<uid>` is your numeric user id. Only you can read that directory.

| File | What it is |
| --- | --- |
| `daemon.sock` | The socket every interface on this machine connects to. |
| `daemon.json` | The record of the running daemon: its `pid`, when it started, and its protocol version. |
| `daemon.lock` | The lock that keeps a second daemon from starting. |
| `daemon.log` | Output of a daemon started on demand and of hosts that hold no run. Read it when the daemon fails to start. |

A host that holds a run writes its output to `host.log` in that epic's directory instead. A daemon run with `hmz-daemon serve` writes its own output to its terminal, not to `daemon.log`. See [Files on disk](../reference/files.md).

## Update while a daemon is running

**Before upgrading from a release earlier than 0.4.0**, let all epics and chats finish, then stop the daemon using that release. Stopping it early ends its runs.

- If you installed a login service, run `hmz daemon uninstall` with that release. If you already upgraded, `hmz-daemon service uninstall` stops and removes the service where the login manager looks for it now, which is where that release installed it unless the Linux manager's configuration directory has changed since (see above). Killing the daemon alone brings it back. After upgrading, run `hmz-daemon service install`.
- If you started `hmz daemon serve` in a terminal, press <kbd>ctrl+c</kbd>. If an on-demand daemon is still running, stop it with `kill <pid>`. Releases before 0.4.0 keep its `pid` in `humanize-<uid>/daemon.json` in the system's temporary directory.

The new `hmz` looks for the daemon in a different directory. It leaves the data of such a release where it is, reads none of it, and starts a separate daemon, even while that one is still running. It cannot pick up those runs, and you won't see the protocol warning below for that daemon.

**When upgrading from a 0.4 release**, install the login service again if you use one. Its definition runs `hmz daemon serve`, which this release spells `hmz-daemon serve`: once your runs end, run `hmz-daemon service uninstall`, then `hmz-daemon service install`.

**When upgrading from 0.5**, install the login service again if you use one, with `hmz-daemon service install`. Its definition runs `hmz serve`, which this release does not have: until you install it again, the service starts no daemon. Its hosts and their runs go on.

**When upgrading from 0.4.0 or later**, `hmz update` leaves the daemon and its runs alone. If the daemon is running, a successful update prints this message.

```text
Epics running on this machine keep hmz <old> until they end; the daemon (pid <pid>) moves to hmz <new> once it restarts
```

**Restart a daemon or an `hmz-daemon serve` that still runs from an earlier release**: replacing the files of `hmz` changes neither. Until it restarts, the old daemon can still start new epics on its existing hosts. Only the new daemon checks each host's release before giving it new work.

- An on-demand daemon steps aside once no interface is connected and it holds no Ai-chan conversation.
- If you run `hmz-daemon serve` in a terminal, press <kbd>ctrl+c</kbd> and run it again. If it was watching a daemon that already ran, stop that one too, with `kill <pid>`. The hosts keep running.
- If you use the login service, run `hmz-daemon service uninstall` and `hmz-daemon service install`. This restarts `hmz-daemon serve` and the daemon it started. If the service was watching a daemon that already ran, that one goes on: the `pid` in `daemon.json` is the same as before. Stop it with `kill <pid>`, and the service starts the new one. The hosts keep running.
- If 0.5.0-beta.1 or earlier installed your login service, [install it again](#run-it-at-login). On Linux, do not stop it with `systemctl` while runs go on: that ends its hosts.

If the new `hmz` reaches a 0.4.0 daemon, the daemon refuses the newer protocol (error 426). `hmz tui` exits with status 1 and prints this message. Commands declared to exit with status 3 when the daemon cannot be reached, such as `hmz workspace list`, exit with status 3 and print it prefixed with their name; others exit with status 1.

```text
hmz: the runs on this machine are held by an older Humanize (pid <pid>); stop it with that version
```

**For a Linux login service that 0.4.0 installed, wait for runs to finish first.** On the daemon's machine, stop the 0.4.0 daemon with `kill <pid>`. The login service starts it again automatically. If you ran it in a terminal yourself, start it again with `hmz-daemon serve`. An on-demand daemon starts again with the next command that needs one.

The new daemon picks up any hosts still running from the earlier release. You can attach to their epics and chats. Further chat turns and side questions about sessions they hold still run on the earlier release. Even when an older host is idle, the new daemon won't start another epic or chat on it. It also refuses side questions that need a new agent on that host.

**Run the following commands on the daemon's machine**, even if you connected from another machine. `hmz remote runners` shows what each host is running. Wait for the host's runs to finish, since stopping it interrupts them. Then run the `hmz run quit` line that the 409 refusal gives, which closes that host, and try again. If `hmz remote runners --json` still shows the process ID from the refusal 15 seconds later, stop the host with `kill <pid>`.

**A host that 0.5 or earlier started speaks another protocol, and the new daemon cannot reach it.** It finishes what it runs and writes the record of its epic, but you cannot attach to it, `hmz remote runners` does not list it, and nothing else starts in its place:

```text
The host (pid <pid>) runs another version of hmz, which this daemon cannot reach. Once its runs end, stop that process on the daemon's machine (<machine>) and retry.
```

Once its epic has ended, stop it with `kill <pid>` on the daemon's machine, and try again.

The `coganchor controller`, through which Humanize runs every agent and reaches other machines, also outlives an update, until nothing has used it for ten minutes. If it speaks a protocol that the new `hmz` cannot use, agents fail to start with `This machine's coganchor controller (pid <pid>) speaks protocol ...`. Let the old runs finish, then stop it with `kill <pid>`. The next agent starts a new controller.

## Good to know

- Each user on a machine has one daemon. Two users on the same machine have separate daemons.
- `hmz-daemon service install` runs on macOS and Linux only.
- Humanize starts the first `hmz-daemon` of its own version that it finds: in `~/.local/share/hmz/programs/<version>/`, then in `target/` of the checkout `hmz` runs from, then on `PATH`. It never starts one of another version.
- The service records the path of the `hmz-daemon` that ran `hmz-daemon service install`, by the name you called it. Run as `hmz-daemon`, that is the link in `~/.local/bin`, which leads to the newest programs `hmz` fetched, so that the service moves to a new release as it restarts. Run by a path among [the programs](install.md#programs) of one version, the service stays at that version.
- Running `hmz-daemon service uninstall` when no service is installed prints `hmz-daemon service: no service is installed at <path>` and exits with status 1.
- `daemon.log` is never rotated or truncated.
- If a command cannot reach the daemon, it prints its name and `the daemon cannot be reached: <reason>` (`hmz tui` and `hmz-web` say `the controller`), and exits with status 3. See [Troubleshooting](troubleshooting.md).
