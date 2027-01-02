---
title: Daemon and wire
description: Look up the routes, listeners, named secrets and NDJSON lines of the Humanize daemon.
---

# Daemon and wire

Every Humanize client connects to a daemon. This page lists the route syntax, listeners, named secrets, and lines of the daemon. Inside the lines travel JSON-RPC 2.0 calls and notifications. Their methods are stated in [`protocol/daemon/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/openrpc.json), which a daemon also answers to `rpc.discover`, and the session around them in [`protocol/daemon/asyncapi.yaml`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/asyncapi.yaml). From Python, use the [SDK](sdk.md) instead. To write a client in another language, see [Write a client in another language](../tutorials/custom-client.md).

![A session in layers: a carrier, its security layer, then NDJSON lines that carry JSON-RPC](/diagrams/reference-daemon-1.svg)

*A carrier, its security layer, and the lines and methods shared across every carrier.*

For task guides, see [The daemon](../user/daemon.md) and [Connect to other machines](../user/daemons.md).

## Routes

A route names one carrier to one daemon. Clients keep an ordered list of routes per daemon, and the secret that daemon accepts. Humanize supports five route kinds:

| Route | Trusted | Carrier |
| --- | --- | --- |
| `unix:` | yes | The socket of this machine's daemon. Starts the daemon if none runs. |
| `unix:<path>` | yes | The Unix socket at an absolute path. Starts nothing. |
| `ssh://[<user>@]<host>[:<port>][?<params>]` | yes | Standard input and output of [`hmz-connector stdio`](#over-ssh-and-wsl), run on the host through `ssh`. |
| `wsl[:<distro>]` | yes | The same command run in a WSL distribution through `wsl.exe`. Uses the default distribution when `<distro>` is omitted. |
| `tcp://<host>:<port>` | no | A TCP connection. |
| `p2p` | no | A WebRTC data channel labelled `hmz`, found through public signalling media. |

A trusted carrier sends lines directly, and its session is the device `local`. The daemon's socket, and an [Ai-chan](../user/ai-chan.md) conversation's scoped link, close a connection from a process of another user before reading anything from it; a client, for its part, refuses a socket whose listener is another user's at once, writing nothing to it, and starts no daemon because of it. An untrusted carrier wraps lines in TLS 1.3 with an external pre-shared key derived from a [named secret](#named-secrets). A client refuses an untrusted route it has no secret for: `<route> needs the secret of the daemon it reaches.`

Grammar rules:

- A port is a number from 1 to 65535. A host is never empty. Wrap IPv6 addresses in brackets.
- Percent-encode parts as in a URL.
- Invalid route text is refused whole: `<route> is not a route.`
- A valid route of a kind the client does not open is refused: `<route> cannot be reached from here.` An `ssh` route whose destination (`<user>@<host>`, or `<host>` with no user) starts with `-` or holds whitespace is refused the same way.

### SSH route parameters

| Parameter | ssh option |
| --- | --- |
| `identity=<file>` | `IdentityFile` |
| `jump=<host>` | `ProxyJump` |
| `option=<Keyword>=<value>` | Any keyword of `ssh_config`, as in `option=ServerAliveInterval=30` |

Join parameters with `&`. They apply in the order given. In an option that takes several words, such as `UserKnownHostsFile`, a word that holds a space goes in single quotes. If a host matches a `Host` entry in your SSH configuration, `ssh` resolves it on each connection. `ssh` always runs in batch mode: it never prompts for a password or accepts an unknown host key.

#### Over SSH and WSL {#over-ssh-and-wsl}

On the machine a route leads to, the first there is of these is run with `stdio`, `~/.local/share` being `XDG_DATA_HOME` as the login shell there sets it:

1. The `hmz-connector` of the client's own version in `~/.local/share/hmz/programs/<version>/`.
2. The first `hmz-connector` of that version on `PATH`.
3. The `hmz-connector` of the newest release in `~/.local/share/hmz/programs/`.
4. The first `hmz-connector` on `PATH`.

A client of a release puts the programs of its own version there first, beside the others, where they are missing: see [Connect to other machines](../user/daemons.md#choose-how-to-connect). `hmz-connector stdio --route` alone puts nothing anywhere.

The program is started with the destination's login environment and `~/.local/bin` first on its `PATH`. Sh-family shells run a non-interactive login command. Csh and tcsh read their rc file and `.login` with `prompt` set, including for coganchor's native target PATH probe. A csh or tcsh profile can leave system utilities off `PATH` because the connector uses the destination's standard search path for its own setup. The connector sends login profile output to standard error. The client skips any SSH banner before the stdio sync line.

```text
unix:
ssh://alex@build.example.com:2222?identity=~%2F.ssh%2Fid_ed25519&jump=bastion
wsl:Ubuntu
tcp://studio.example.com:41817
p2p
```

### p2p

A `p2p` route needs no address. Both ends derive a room from the secret, a new one each hour, and race every signalling medium at once: public MQTT brokers, the BitTorrent Mainline DHT (BEP 44), IPNS records over IPFS delegated routing, WebTorrent trackers and Nostr relays. Each offer and answer is sealed with ChaCha20-Poly1305 under a key derived from the secret, so the media see neither the secret nor the session. The first answer whose channel opens wins. ICE uses a built-in list of public STUN servers, plus the servers in the `ice_servers` setting.

### Supported routes by client

| Client | Routes it opens |
| --- | --- |
| `hmz` in a terminal, the SDK | Every kind. `wsl` only on Windows. |
| Humanize Desktop | `unix:` (not on Windows), `wsl` (Windows only), `ssh`, `tcp` and `p2p`. For `tcp` and `p2p` the app runs `hmz-connector stdio --route <route>` and hands it the secret. |
| A browser page, through `hmz-web` | This machine's daemon, and every kind except `unix:` |

### Opening and reconnecting

| Rule | Value |
| --- | --- |
| Timeout to open a route, secure it, and greet the daemon | 30 seconds, then `<route> did not open within 30 seconds.` |
| Delay before starting the next route when racing several | 250 milliseconds after the previous route, or immediately if all earlier routes fail |
| Winning route | The first whose session answers `session.hello`. All others close. |
| Reconnect backoff for a lost session | 1 second, doubling up to 60 seconds |
| First line of `hmz-connector stdio` | `{"hmz":"stdio/1"}`. Up to 65 536 bytes before it are discarded. |

## Listeners

The daemon itself listens only on its local sockets. `hmz-daemon serve`, which the installed service runs, starts a connector beside it for each listener: a process of the [`hmz-connector`](../user/install.md#install-the-connector) program, which listens on an address and carries each client to the daemon. The listeners are those of the `listen` key of [settings.toml](settings.md) and of the repeatable `hmz-daemon serve --listen SPEC`. A daemon started on demand, by any other command, runs no connector and listens on no network. Every listener is untrusted.

| Spec | Listens |
| --- | --- |
| `tcp://<address>:<port>` | On that TCP address. Port `0` picks any free port. |
| `p2p` | In the signalling rooms of every secret, for the previous, current and next hour. |

```toml
listen = ["tcp://0.0.0.0:41817", "p2p"]
```

- Any other spec is refused by `--listen`: `<spec> is not a listener.` In the `listen` setting it is skipped.
- Without `hmz-connector`, `hmz-daemon serve --listen` exits 4, and a listener of the `listen` setting is skipped and said on standard error.
- A listener opens once the daemon has at least one secret, and closes when it has none.
- `hmz-daemon serve` reads the `listen` setting as it starts.
- If a listener fails to open, its connector says so on standard error and retries after 1 second, doubling up to 60 seconds.
- As each listener opens, `hmz-daemon serve` writes `hmz-daemon serve: listening on <route>` to its standard output.
- A connector that ends by itself is started again after 1 second, doubling up to 60 seconds.
- A daemon started by `hmz-daemon serve` never exits when idle. If it ends by itself, `hmz-daemon serve` stops the connectors and exits 1.

## Named secrets

An untrusted session proves it holds one of the daemon's named secrets. Make them on the daemon's machine, one for each client or person, with `hmz secret`:

| Command | Does |
| --- | --- |
| `hmz secret list` | Lists every secret's name, when it was made and when it was last used. |
| `hmz secret create <name>` | Makes a secret and prints it once. Fails if the name is taken: `There is already a secret <name>; rotate it instead.` |
| `hmz secret rotate <name>` | Replaces the secret, prints the new one once, and closes the sessions that used the old one. |
| `hmz secret revoke <name>` | Deletes the secret and closes its sessions. |

| Rule | Value |
| --- | --- |
| Secret | 20 random bytes, written as 8 groups of 4 lowercase base32 characters joined by `-`. Spaces and `-` are ignored when it is typed, and case does not matter. |
| Name | A lowercase letter or digit, then up to 31 lowercase letters, digits or `-` |
| Where kept | `secrets.json` in the [data directory](files.md), mode 0600 |
| Managed over | A trusted session only. Elsewhere: `Secrets are managed over a trusted route.` |
| Unknown name | `There is no secret <name>.` |
| Bad name | `<name> is not a secret name.` |
| Unreadable `secrets.json` | No session is admitted, nothing is changed, and `hmz secret` fails and names the file |

### TLS with a secret

| Part | Value |
| --- | --- |
| Version | TLS 1.3 only |
| Key | External PSK: HKDF-SHA256 of the secret with info `hmz psk`, 32 bytes |
| Key exchange | `psk_dhe_ke`, so each session also has its own ephemeral key |
| Ciphers | `TLS_AES_128_GCM_SHA256`, `TLS_CHACHA20_POLY1305_SHA256` |
| ALPN | `hmz` |
| Resumption | None: no early data and no session ticket, so every session runs the whole handshake |
| Time | 30 seconds from the daemon taking the connection to a complete handshake, or it is closed |
| At once | At most 64 handshakes; a connection beyond them is closed |

A daemon that holds no matching secret refuses the handshake, and the client says `<name> did not accept this secret.` A session over a secret runs as the device named after that secret, and may do everything a session over a trusted carrier may, except manage secrets, and open or type into a terminal while `envs.paired_terminals` is not `true`.

## Lines

Every message of a session travels as one line of NDJSON.

| Part | Form |
| --- | --- |
| Line | One compact UTF-8 JSON object followed by `\n` |
| Longest line | 33 554 432 bytes (32 MiB) |

A line longer than 33 554 432 bytes closes the session. A line that is not JSON gets the JSON-RPC error `-32700`.

## Parsing options and loading flows

`flows.parse` reads `agents` and `envs` as lists of `-a` and `-e` values. It accepts an optional `workspace` for driver diagnostics. Project drivers require installation. The method loads no flow and rejects a `flow` or `name` parameter with `-32602`.

`flows.get`, `flows.check` and `flows.params` take `flow` as a path or an id, as [`hmz run -f`](cli.md#flow-references) does; a short name is refused. `flows.get` without `load` reads only the flow's `hmz.toml`, or for an id what the catalogue or a checkout already there says, and fetches and runs nothing. With `load`, and in `flows.check` and `flows.params`, the flow's code is fetched and run, in a process of its own on the machine of its flow env, as a start would. `catalog.list` lists a catalogue: see [Find and name flows](../user/flows.md#the-catalogue).

## Flows and drivers {#flows-and-drivers}

`hmz-daemon` loads no flow and no driver. A host runs each in a process of its own, and speaks JSON-RPC with it: with a flow over the socket its variable `HMZ_FLOW_CALLBACK` names, with a driver over its standard input and output.

| What | The process |
| --- | --- |
| A package of [format `"1"`](hmz-toml.md#the-two-formats) | The `command` of its `hmz.toml`, in any language |
| A flow of format `"0"` | A Python worker, on the machine and in the directory of the flow's [environment](environments.md) |
| A driver of format `"0"`, and each driver Humanize ships | A Python process on the daemon's machine |

A flow of format `"0"` runs in a virtual environment the daemon keeps under `~/.cache/hmz/flow-workers/`, on whichever machine it runs: it holds `hmz-flowrt` of the daemon's release and what the flow lists as [`dependencies`](hmz-toml.md#flow). The daemon makes it with [uv](https://docs.astral.sh/uv/), or with `venv` and `pip` of the first `python3` on `PATH` where there is no uv, the first time such a flow runs or is asked what it declares, which takes a network. On the daemon's machine, a Python you name with `HMZ_PYTHON` that has `hmz-flowrt` is used as it is instead, and nothing is installed.

The drivers Humanize ships are fetched from [its repository](https://github.com/humanfia/humanize), at the tag of the daemon's release, into `~/.local/share/hmz/drivers/<version>/`. The daemon fetches them in the background the first time it starts, with `git`, or as an archive where `git` cannot. It keeps them only where they have the SHA-256 it was built with, and gives up after 15 minutes. Those of the release before, and of any that still runs, are kept.

A Python driver, and so each that Humanize ships, runs in a virtual environment under `~/.local/share/hmz/python/`. The daemon makes it the first time a driver is used, with uv, or with `venv` and `pip` where there is no uv, from archives whose SHA-256 it knows. It stands on a Python of 3.13 or later, the first of:

1. The one `HMZ_PYTHON` names. Nothing is installed into it. It is yours to set: Humanize never does.
2. One that uv has, or downloads.
3. The first `python3` on `PATH`.

To have the drivers and both environments before the network is gone, run:

```sh
hmz-daemon fetch
```

It prints the directory of the drivers, or says what failed and exits with `1`. A flow with `dependencies` still needs a network the first time it runs.

Without a network or such a Python, the daemon starts all the same. It refuses only what needs a driver it could not fetch or run, and says why. A fetch that failed is tried again by the next call that needs a driver, once 10 seconds have passed.

Coding agents, terminals and `!` commands are told of a Python only where you set `HMZ_PYTHON`.

The worker of a flow on the daemon's machine, in any language, whether it runs the flow or is asked what the flow declares, is started by [`coganchor`](files.md) and has the environment variables of the daemon. If the host of a flow is killed, its worker is ended before the run is listed as failed. No worker outlives the daemon or the host it was started for.

## Versions

A client says its protocol version in `session.hello`, the first call of every session. A daemon accepts clients of the same major protocol version and a minor version less than or equal to its own. This release uses protocol `5.2.0`, and `rpc.discover` answers it as `info.version`. A client must ignore fields and notifications it does not know, so that a daemon of a newer minor version can add them. Other clients are refused with the JSON-RPC error `426`, whose `data` holds the daemon's own `protocol`:

| Client version | Message |
| --- | --- |
| Older than the daemon | ``held for frontends by a newer Humanize; `hmz` of it reads it`` |
| Newer than the daemon | `the runs on this machine are held by an older Humanize (pid <pid>); stop it with that version` |
