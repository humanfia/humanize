---
title: Daemon and wire
description: Look up the routes, listeners, pairing rules and frames of the Humanize daemon.
---

# Daemon and wire

Every Humanize client connects to a daemon. This page lists the route syntax, listeners, pairing rules, and frames of the daemon. What travels inside the frames is internal to Humanize: use the `hmz` commands, the app, or the [SDK](/reference/sdk) instead.

![A session in layers: a carrier, its security layer, then frames that carry JSON-RPC](/diagrams/reference-daemon-1.svg)

*A carrier, its security layer, and the frames and methods shared across every carrier.*

For task guides, see [The daemon](/user/daemon), [Connect to other machines](/user/daemons), and [Relays and WebRTC](/user/relay).

## Routes

A route names one carrier to one daemon. Clients keep an ordered list of routes per daemon, and pairing codes carry a daemon's routes. Humanize supports nine route kinds:

| Route | Trusted | Carrier |
| --- | --- | --- |
| `unix:` | yes | The socket of this machine's daemon. Starts the daemon if none runs. |
| `unix:<path>` | yes | The Unix socket at an absolute path. Starts nothing. |
| `stdio:local` | yes | Standard input and output of `hmz daemon connect --stdio`, started on this machine through the login shell. |
| `stdio:ssh://[<user>@]<host>[:<port>][?<params>]` | yes | The same command run on the host through `ssh`. |
| `stdio:wsl[:<distro>]` | yes | The same command run in a WSL distribution through `wsl.exe`. Uses the default distribution when `<distro>` is omitted. |
| `tcp://<host>:<port>` | no | A TCP connection. |
| `ws://<host>[:<port>][/<path>]`, `wss://…` | no | A WebSocket carrying bytes in binary messages. |
| `easytier:<name>` | no | A TCP connection across the EasyTier network described by entry `<name>` in the `easytier` setting. |
| `relay:<ws-url>` | no | A byte splice through the relay at that WebSocket URL. |
| `webrtc:<ws-url>` | no | A WebRTC data channel signaled through the relay at that URL. Opened only by the page itself, in a browser or in Desktop. |

A trusted carrier sends frames directly and pairs the session from the start as the device `local`. An untrusted carrier wraps frames in mutual TLS 1.3 (ALPN `hmz`) pinned to the daemon ID, or in the DTLS data channel for `webrtc:`. Using `wss://` does not make a carrier trusted.

Grammar rules:

- A port is a number from 1 to 65535. A host is never empty. Wrap IPv6 addresses in brackets.
- Percent-encode parts as in a URL.
- `<name>` starts with a letter or digit, followed by letters, digits, `.`, `_`, or `-`.
- Invalid route text is refused whole: `<route> is not a route.`
- A valid route of a kind the client does not open is refused: `<route> cannot be reached from here.` A `stdio:ssh` route whose destination (`<user>@<host>`, or `<host>` with no user) starts with `-` or holds whitespace is refused the same way.
- An untrusted route without a pinned daemon ID is refused: `<route> needs the id of the daemon it reaches.`

### SSH route parameters

| Parameter | ssh option |
| --- | --- |
| `identity=<file>` | `IdentityFile` |
| `jump=<host>` | `ProxyJump` |
| `option=<Keyword>=<value>` | Any keyword of `ssh_config`, as in `option=ServerAliveInterval=30` |

Join parameters with `&`. They apply in the order given. If a host matches a `Host` entry in your SSH configuration, `ssh` resolves it on each connection. `ssh` always runs in batch mode: it never prompts for a password or accepts an unknown host key.

```text
unix:
stdio:ssh://alex@build.example.com:2222?identity=~%2F.ssh%2Fid_ed25519&jump=bastion
stdio:wsl:Ubuntu
tcp://studio.example.com:41817
wss://studio.example.com/hmz
easytier:home
relay:wss://relay.example.com
webrtc:wss://relay.example.com
```

### Supported routes by client

| Client | Routes it opens |
| --- | --- |
| `hmz` in a terminal, the SDK | Every kind except `webrtc:`. `stdio:wsl` only on Windows. |
| Humanize Desktop | The app opens `stdio:local` (not on Windows), `stdio:wsl` (Windows only), `stdio:ssh`, `tcp`, `ws`, `wss`, `easytier`, and `relay`. Its page opens `webrtc:`. |
| A browser page, directly | `webrtc:` |
| A browser page, through `hmz web` | This machine's daemon, and every kind except `unix:`, `stdio:local`, and `webrtc:` |

### Opening and reconnecting

| Rule | Value |
| --- | --- |
| Timeout to open a route, secure it, and greet the daemon | 30 seconds, then `<route> did not open within 30 seconds.` |
| Delay before starting the next route when racing several | 250 milliseconds after the previous route, or immediately if all earlier routes fail |
| Winning route | The first whose daemon ID matches the pinned one. All others close. |
| Reconnect backoff for a lost session | 1 second, doubling up to 60 seconds |
| First line of a `stdio:` carrier | `hmz-stdio/1`. Up to 65 536 bytes before it are discarded. |

## Listeners

Alongside its local socket, a daemon listens on the addresses configured in the `listen` key of [settings.toml](/reference/settings) or passed to repeatable `hmz daemon serve --listen SPEC` flags. Every listener is untrusted.

| Spec | Listens |
| --- | --- |
| `tcp://<address>:<port>` | On that TCP address. Port `0` picks any free port. |
| `ws://<address>:<port>` | As a plain `ws` WebSocket server at the root path. Port `0` picks any free port. Other requests get 404. |
| `relay:<ws-url>` | By registering at a relay for native clients. |
| `webrtc:<ws-url>` | By registering at a relay for pages, in a browser or in Desktop. Requires the `webrtc` extra of hmz. |
| `easytier:<name>` | By joining the EasyTier network of entry `<name>`. |

```toml
listen = [
  "tcp://0.0.0.0:41817",
  "relay:wss://relay.example.com",
  "webrtc:wss://relay.example.com",
]
```

- Any other spec, including `wss://` or a `ws://` spec with a path, is refused by `--listen`: `<spec> is not a listener.` In the `listen` setting it is skipped and logged to `daemon.log`.
- Listeners in the `listen` setting open and close live as the setting changes.
- A `relay:` and a `webrtc:` listener at the same relay share one registration.
- If a listener fails to open, the daemon logs the failure to `daemon.log` and retries after 1 second, doubling up to 60 seconds.
- A daemon with a listener, or started by `hmz daemon serve`, never exits when idle.
- A pairing code created with `hmz devices pair` includes the routes of all open listeners, unless `--route` names others.

## Devices and pairing

An untrusted session belongs to a device identified by its key fingerprint: 52 lowercase base32 characters. The daemon ID uses the same fingerprint format for the daemon's machine. A page over `webrtc:` is identified by `dtls:` followed by the fingerprint of its DTLS certificate.

| Session | Allowed |
| --- | --- |
| Over a trusted carrier | Everything, as the device `local` |
| Untrusted, device paired | Everything |
| Untrusted, device unpaired | Claiming a pairing code only |

Anything else from an unpaired session fails with `This device is not paired: claim a pairing code first.`

## Frames

Every byte of a session travels inside a frame.

| Part | Form |
| --- | --- |
| Length | Unsigned 32-bit integer, big-endian |
| Payload | One UTF-8 JSON object, from 1 to 33 554 432 bytes (32 MiB) |

A frame length of 0 or above 33 554 432 bytes closes the session.

## Versions

A daemon accepts clients of the same major protocol version and a minor version less than or equal to its own. This release uses protocol `3.0.0`. Other clients are refused:

| Client version | Message |
| --- | --- |
| Older than the daemon | ``held for frontends by a newer Humanize; `hmz` of it reads it`` |
| Newer than the daemon | `the runs on this machine are held by an older Humanize (pid <pid>); stop it with that version` |
