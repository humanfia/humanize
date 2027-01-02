---
title: Connect to other machines
description: Add another machine's daemon to the app or the terminal, switch between machines, and manage the secrets other machines reach yours with.
---

# Connect to other machines

Every machine running Humanize has its own [daemon](daemon.md). Add another machine's daemon to manage its chats, epics, and settings from your current app or terminal.

![The app adds a machine called devbox, and its line turns to up](/shots/user-daemons-add.svg)

## Choose how to connect

| Way | The other machine needs | Use it when |
| --- | --- | --- |
| SSH | [The daemon's programs](install.md#programs), which Humanize puts there. Your `ssh` keys must already work. | You can `ssh` to it. |
| WSL | The same. | The daemon runs in a WSL distribution on this Windows machine. |
| TCP | A `tcp://` listener and a named secret. | You can reach a port on it, such as [over Tailscale](#over-tailscale). |
| P2P | A `p2p` listener and a named secret. | Neither machine can reach a port on the other, and there is no SSH. |

Over SSH and WSL, Humanize starts the remote daemon itself and needs no secret: whoever can log in there can already run `hmz`. TCP and P2P carry TLS 1.3 keyed by a secret you make on the other machine and type into this one.

Over SSH, if the remote machine has nothing of Humanize, a dialog asks `hmz is not installed on <name>. Install it?`: click **Install** to put [the daemon's programs](install.md#programs) there, or **Not now** to leave the machine `failed` until you click **Connect** again. After you click **Install** for a machine, Humanize does not ask about it again until you reload the page or change the machine's routes. If the machine has another version of Humanize, or an `hmz` of any version without the daemon's programs, the programs of this one are put beside it without asking, except by Humanize Desktop, [which asks](desktop.md#what-the-app-adds). Nothing is taken away from a daemon that is running there: it goes on with the programs it was started from. `hmz doctor -t NAME` puts nothing there, and says which version is there. Humanize never asks for a password.

The programs go into `~/.local/share/hmz/programs/<version>/` there, or below the `XDG_DATA_HOME` of your login shell on that machine. It downloads them from GitHub itself. Where it cannot, your machine downloads them and sends them over the connection. Either way they are checked against the SHA-256 this Humanize was released with before anything is unpacked. The machine needs `tar`, `gzip` and no Python. [Flows and the drivers of coding agents do need one](install.md#flows-need-python): have uv there, or a `python3` of 3.13 or later, to run chats and epics on it.

## Make a secret

On the machine you want to reach, start the daemon with a listener, then make a named secret from another terminal there:

```sh
hmz-daemon serve --listen tcp://0.0.0.0:41817
```

```sh
hmz secret create laptop
```

`create` prints the secret once, as 8 groups of 4 letters and digits joined by `-`, such as `k3vq-7m2a-…`. Copy it now: Humanize never shows it again. Make one secret for each machine or browser you let in, named for it, so that you can take one away without the others. Whoever holds a secret can do on that machine what you can: see [Security](security.md#other-machines).

| Command | What it does |
| --- | --- |
| `hmz secret list` | Lists the secrets by name, with when each was made and last used. Never prints a secret. |
| `hmz secret create NAME` | Makes a secret called `NAME` and prints it once. Refused if `NAME` exists; rotate it instead. |
| `hmz secret rotate NAME` | Replaces the secret called `NAME`, prints the new one once, and closes the sessions opened with the old one. |
| `hmz secret revoke NAME` | Deletes the secret called `NAME` and closes the sessions opened with it. |

A name is up to 32 lowercase letters, digits and `-`, starting with a letter or digit. Secrets are managed only from the machine itself, or over SSH or WSL: a session opened with a secret cannot list or change them.

A `tcp` or `p2p` listener needs the [`hmz-connector`](install.md#install-the-connector) program, and opens only while at least one secret exists. Only `hmz-daemon serve` opens listeners: a daemon another command starts on demand opens none, so keep `hmz-daemon serve` running there, or install it as a service with `hmz-daemon service install`. If a daemon is already running there, `hmz-daemon serve` opens the listeners for that one. Set the `listen` key in [settings.toml](../reference/settings.md) to open the same listeners every time `hmz-daemon serve` starts:

```toml
listen = ["tcp://0.0.0.0:41817", "p2p"]
```

## Over Tailscale

A `tcp` route reaches the daemon of another machine on your tailnet by that machine's Tailscale
name or address, as long as the tailnet's access rules and the machine's firewall let the port
through. On the machine you want to reach, listen on its Tailscale address rather than on every
address it has: start the daemon as above, but with this command in place of the `serve` there, then
make the secret from another terminal. Put that address, which `tailscale ip -4` prints and the
Tailscale app's menu shows, in place of `100.101.102.103` below:

```sh
hmz-daemon serve --listen tcp://100.101.102.103:41817
```

The `listen` key takes the same `tcp://` address. If the daemon starts before Tailscale is up,
the listener keeps trying until the address is there. On Windows, `hmz` runs in WSL 2, which by
default has an address of its own rather than the Windows machine's Tailscale address, so a
daemon there cannot listen on that address.

On your own machine, add it by its MagicDNS name, or by its Tailscale address where MagicDNS is
off, and type the secret when asked:

```sh
hmz remote add studio tcp://studio.tailnet-name.ts.net:41817
```

Write the port: a `tcp` route has no default one. The secret is still needed: Tailscale decides
which devices can reach the port, and the secret decides whom the daemon lets in. In the app,
add a **TCP** machine with `studio.tailnet-name.ts.net:41817` as its **Address**.

## In the app

Open **Settings** > **Daemons**, or click the daemon bar at the bottom of the sidebar and select **Daemon** > **Manage**.

### Add a machine

Under **New daemon**, select a connection kind, fill in the fields, and click **Add**.

| Kind | What to fill |
| --- | --- |
| **SSH** | **Name** and a **Host** from `~/.ssh/config`. Or select **Custom** and fill **Host**, **User**, **Port**, **Identity file**, **Proxy jump**, and **SSH options**. |
| **TCP** | **Name**, **Address** (`host:port`), and **Secret**. |
| **P2P** | **Name** and **Secret**. |

![The New daemon form on SSH, with the host gpu-box picked from the ssh config](/shots/user-daemons-ssh.svg)

Clicking **Add** connects immediately. Humanize saves the machine only if the other daemon accepts the secret; otherwise it says `<name> did not accept this secret.`

### View machine status

![The Daemons list: Local and devbox, both up](/shots/user-daemons-list.svg)

Each row displays **Name**, **Kind**, **Address** (the routes), and **State**. Click **Connect** when a machine is not up. Click **Remove** and confirm to forget the machine locally without changing anything on the remote host. For a daemon running inside WSL, the `Local` row, the **Daemon** menu, and the daemon bar's tooltip show the distribution name followed by `(WSL)`, such as `Ubuntu (WSL)`, instead of the host name. The daemon bar itself shows only the daemon's name; point at it to see the host.

| State | Meaning |
| --- | --- |
| `idle` | Not requested yet. |
| `connecting` | Trying routes. |
| `asking` | The SSH machine has nothing of Humanize, or, in the app, not its version, and the dialog is waiting for **Install** or **Not now**. |
| `installing` | Putting the daemon's programs there over SSH. |
| `up` | Connected. |
| `failed` | Connection failed. Displays the reason. |

### Edit routes

Click **Edit** on a machine row to rename it or change its routes. Under **Routes** (or **More routes** for SSH), use **Add**, **Move up**, and **Remove** to order the routes, then click **Save**. Humanize tries routes in the listed order. A machine needs at least one route (`A daemon needs at least one route.`).

While you edit a TCP or P2P machine, leave **Secret** empty to keep the current one; it is never shown again.

### Manage secrets

Under `Local`, **Secrets** lists the secrets of this machine's daemon by name, with when each was made and last used. Type a name, click **New secret**, and copy the secret from the dialog: it is shown once. **Rotate** replaces a secret and shows the new one once; **Revoke** deletes it. Either closes the sessions opened with that secret at once, and the machine or browser that used it needs the new secret to come back.

### Switch machines

The app displays one machine at a time. Click the daemon bar, open **Daemon**, and select a machine. You can also open **Settings > Daemons**, where the machine shown is marked **Current**, and click **Switch** on another; Settings stays open, now on that machine.

Those are the only two places a machine is chosen. Everything else, including a new epic, a new chat, Search, Flows, and the pages of Settings under **Daemon**, is of the machine shown.

![The daemon bar opens, devbox is picked, and the sidebar turns to devbox](/shots/user-daemons-switch.svg)

The bar displays the machine's name, its host, and its state. A connected machine shows `idle` or `{n} live`, the count of live epics. Otherwise, the bar shows `connecting`, `asking`, `installing`, `failed`, or `not connected`; point at the bar to see the reason. In the **Daemon** submenu, each machine shows its host and state, and **Connect** under a failed remote machine retries its routes.

### Edit and copy machine settings

In [Settings](settings.md), the pages under **Daemon** edit the machine shown, named in a line at the top of each. To edit another machine's settings, switch to it first. To copy settings to other machines, click **Batch apply** on the **General**, **Nous**, **Runtimes**, or **Backup** page, select the target machines (or **All**), and click **Apply**. Humanize never copies accounts.

![The Batch apply dialog, with devbox ticked and marked Applied](/shots/user-daemons-batch.svg)

## In the terminal

Run `/settings daemons`.

![The terminal adds devbox, then connects it from its menu](/shots/user-daemons-terminal.svg)

| Action | What it does |
| --- | --- |
| `New daemon` | Opens a form with a `Name` and a `Mode`: `SSH Config` (a host from your ssh config), `Custom` (host, user, port, identity file, proxy jump, options), or `Routes` (comma-separated routes in order, and a `Secret` for a `tcp` or `p2p` route, shown as bullets). |
| `Import…` | Adds hosts from your ssh config, with one toggle per host. |
| `Batch apply…` | Copies this machine's `general`, `nous`, `runtimes`, and `backup` settings to the selected machines. |

Press <kbd>enter</kbd> or <kbd>m</kbd> on a machine to open its menu: `Connect`, `Edit`, `Remove`, or `Copy name`. The menu of `Local` has `Secrets` instead, which lists this machine's secrets and generates, rotates, or revokes one; a new secret is shown once in a popup.

Run `/epics @devbox` to list another machine's epics. Select a running epic to follow it live. See [History and search](history.md).

## From the command line

Run `hmz secret` on the machine you want to reach, as in [Make a secret](#make-a-secret). Run these commands on your own machine, to keep the list of machines and to ask one of them.

| Command | What it does |
| --- | --- |
| `hmz remote list` | Lists this machine's daemon as `local`, then each machine you added. |
| `hmz remote add NAME ROUTE...` | Adds a machine by its routes, tried in order. If any route is `tcp` or `p2p`, asks for the secret: typed unseen at a terminal, or read as one line from standard input. |
| `hmz remote show NAME --connect` | Prints the machine's routes, connects, and prints its hmz version. Exits with status 3 if it cannot be reached. |
| `hmz remote rm NAME` | Forgets the machine. Nothing on it changes. |

```sh
hmz remote add devbox ssh://devbox
hmz remote add server tcp://server.example:41817 p2p
hmz machine list --target devbox
```

A secret is never taken on the command line, where other users of the machine could read it. Add `--target NAME`, or `-t NAME`, to a command that asks a daemon, such as `hmz machine`, to ask that machine's daemon instead of the local one. The command connects over the machine's routes. It puts nothing on a machine that has nothing of Humanize: connect to such an SSH machine once from the app or the terminal interface first. See the [CLI reference](../reference/cli.md#hmz-remote).

The commands that write settings take `--target` more than once, which is **Batch apply** from the command line: `hmz config set …`, `hmz config forget`, `hmz agent set`, `hmz machine add` and `hmz machine import` write the same thing to each machine named, in order, and keep going past one that refuses or cannot be reached. Each machine gets a line saying `Saved.` or why it failed; with `--json`, one `targets` list holds an entry per machine. The command exits with 3 if any machine could not be reached, else 2 if the line could not be read, else 1 if any refused.

```sh
hmz config set details on --target local --target devbox
```

## How routes connect

A route specifies one path to a daemon: `unix:` for this machine's socket, `ssh://devbox`, `wsl:Ubuntu`, `tcp://devbox:41817`, or `p2p`. See the [daemon reference](../reference/daemon.md) for the full route grammar.

![Three routes are tried in order; the second connects first and wins](/diagrams/user-daemons-1.svg)

Humanize tries each route 0.25 s after the previous one, or immediately if all earlier routes fail. The first route whose daemon answers wins. If a connection drops, Humanize retries forever, starting at 1 s and doubling the wait up to 60 s. Click **Connect** to retry immediately.

A `p2p` route needs no address. Your machine and the daemon find each other through public signalling services, using a meeting point derived from the secret, then talk directly over a WebRTC data channel. The signalling services see only sealed messages, and the channel carries TLS keyed by the same secret.

## Good to know

- The desktop app, each browser, and the terminal each keep a separate machine list. The terminal stores its list under the `daemons` key in `settings.toml`; `hmz remote` and `--target` use that same list.
- Machine names must start with a letter or digit, followed by letters, digits, `.`, `_`, or `-`. The name `local` is reserved.
- SSH connections never prompt. Hosts that require a password or have an unknown host key fail.
- A route that is `tcp` or `p2p` and has no secret is refused: `<route> needs the secret of the daemon it reaches.`
- See [Security](security.md) for details on secrets and permissions.
