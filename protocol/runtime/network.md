# The Humanize Protocol: Network

## Abstract

This document specifies the network behaviour of hmz as the machines it runs on observe it: every
socket an hmz process listens on, every destination an hmz process connects to, what triggers each
connection and what turns it off, what a third party sees of each connection on the wire, and the
grammars of the addresses a user types.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [NETWORK].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Listening Sockets](#3-listening-sockets)
  - [3.1. Scope](#31-scope)
  - [3.2. The listeners](#32-the-listeners)
  - [3.3. The daemon's socket](#33-the-daemons-socket)
  - [3.4. The daemon's listeners](#34-the-daemons-listeners)
  - [3.5. EasyTier](#35-easytier)
  - [3.6. `hmz web`](#36-hmz-web)
  - [3.7. `hmz relay serve`](#37-hmz-relay-serve)
  - [3.8. The desktop application](#38-the-desktop-application)
  - [3.9. Sockets held for a harness](#39-sockets-held-for-a-harness)
  - [3.10. Listeners of `coganchor` processes](#310-listeners-of-coganchor-processes)
  - [3.11. ssh connection sharing](#311-ssh-connection-sharing)
- [4. Outbound Connections](#4-outbound-connections)
  - [4.1. Scope](#41-scope)
  - [4.2. The destinations](#42-the-destinations)
  - [4.3. Releases of hmz](#43-releases-of-hmz)
  - [4.4. Flowverses and flows](#44-flowverses-and-flows)
  - [4.5. The price list](#45-the-price-list)
  - [4.6. Error reports](#46-error-reports)
  - [4.7. EasyTier](#47-easytier)
  - [4.8. WebRTC, STUN and TURN](#48-webrtc-stun-and-turn)
  - [4.9. Relays](#49-relays)
  - [4.10. Remote daemons](#410-remote-daemons)
  - [4.11. ssh](#411-ssh)
  - [4.12. Backups](#412-backups)
  - [4.13. Harnesses, models and LiteLLM](#413-harnesses-models-and-litellm)
  - [4.14. Environments](#414-environments)
  - [4.15. The desktop application](#415-the-desktop-application)
- [5. What the Wire Shows](#5-what-the-wire-shows)
- [6. Grammars a User Types](#6-grammars-a-user-types)
  - [6.1. Routes](#61-routes)
  - [6.2. Listener specs](#62-listener-specs)
  - [6.3. Pairing codes](#63-pairing-codes)
  - [6.4. EasyTier nodes](#64-easytier-nodes)
- [7. Security Considerations](#7-security-considerations)
- [8. References](#8-references)
  - [8.1. Normative References](#81-normative-references)

## 1. Introduction

This document specifies the sockets hmz opens and the traffic it sends, as the operating system and
the network see them. It states for each listening socket who opens it, where, over which transport,
under which security and whom it admits; and for each outbound connection its destination, its
port, its protocol, what triggers it, what it carries and how it is turned off.

The following are out of scope of this document and are specified where cited:

- The payload of any connection between two hmz processes, which this protocol does not specify.
- The programs that open these sockets, their arguments and environment ([PROCESSES]).
- The files these sockets and their keys are kept in (Section 4 and Section 7 of [FILES]).
- The settings `listen`, `ice_servers`, `easytier` and `backup` that configure them ([SETTINGS]).
- What the page served by `hmz web` shows (Section 3 of [WEB]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** **Machine directory** (`<mdir>`) and **temporary directory** (`<tmp>`) carry the meanings of
Section 7.2 of [FILES].

**2.2** A **listener** is a socket an hmz process, or a program hmz starts, binds and accepts
connections on.

**2.3** A **destination** is a host, URL or socket an hmz process, or a program hmz starts,
connects to.

**2.4** A **route** is the text, of the grammar of Section 6.1, that names one way to reach the
daemon of a machine. A **listener spec** is the text, of the grammar of Section 6.2, that names one
listener of a daemon.

**2.5** A route is **trusted** where reaching its end already admits the client as the daemon's
user: `unix:`, `stdio:local`, `stdio:ssh` and `stdio:wsl`. Every other route is **untrusted**.

**2.6** The **device certificate** of a machine is the self-signed X.509 certificate on the curve
P-256 that hmz makes once per machine and keeps as Section 4.14 of [FILES] states. The **daemon id**
of a daemon is the SHA-256 of the DER encoding of the `SubjectPublicKeyInfo` of its machine's device
certificate, in base32.

**2.7** **Pinned mutual TLS** is TLS 1.3 [RFC8446], and no other version, in which each side
presents a self-signed certificate, neither side checks a chain, a name or a validity period, and
each side accepts the other only by the SHA-256 of its certificate's `SubjectPublicKeyInfo`: the
client only the daemon id it pins, the daemon any client, admitting it as a paired device only
where that fingerprint is one it paired.

**2.8** **Loopback** is `127.0.0.1` and, where named, `::1`.

## 3. Listening Sockets

### 3.1. Scope

Section 3 specifies every listener of hmz. A listener this section does not name MUST NOT be
opened by an hmz process.

### 3.2. The listeners

**3.2.1** hmz MUST open exactly the listeners of the following table, each under the conditions of
the clause the last column names:

| # | Opened by | Address | Port or path | Transport | Security | Admitted | Unix mode | Default; how to change | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1 | the daemon | Unix domain | `<mdir>/daemon.sock` | stream | none | the user (file mode) | socket `0600`, directory `0700` | always; `TMPDIR` moves `<tmp>` | 3.3 |
| L2 | the daemon | the address of the spec | the port of the spec, `0` any free port | TCP | pinned mutual TLS | any client; a paired device to act | — | none; `listen`, `hmz daemon serve --listen tcp://…` | 3.4.2 |
| L3 | the daemon | the address of the spec | the port of the spec, `0` any free port | TCP, HTTP/1.1 WebSocket [RFC6455] | pinned mutual TLS in binary messages | any client; a paired device to act | — | none; `listen`, `--listen ws://…` | 3.4.3 |
| L4 | the daemon | `127.0.0.1` | `41817` | TCP | pinned mutual TLS | members of the EasyTier network | — | none; `listen`, `--listen easytier:<name>` | 3.4.4 |
| L5 | the daemon | every interface | any free UDP port per interface | UDP (ICE, DTLS, SCTP) | DTLS of WebRTC | a browser that pins the daemon id | — | none; `listen`, `--listen webrtc:<url>` | 3.4.5 |
| L6 | `easytier-core` beside a daemon or a client | `0.0.0.0` | one free TCP port and one free UDP port | TCP, UDP | EasyTier's | peers proving the network | — | none; an `easytier:` listener or route | 3.5 |
| L7 | `easytier-core` of a client | `127.0.0.1` | one free TCP port | TCP | none (carries L4's TLS) | local processes | — | none; an `easytier:` route | 3.5.4 |
| L8 | `hmz web` | `127.0.0.1` and `::1` | `--port`, else the port kept, else any free port | TCP, HTTP/1.1, WebSocket | none | loopback connections holding the key | — | while `hmz web` runs; `--port` | 3.6 |
| L9 | `hmz relay serve` | the host of `--listen` | the port of `--listen` | TCP, WebSocket | none | anyone | — | `127.0.0.1:8765`; `--listen` | 3.7 |
| L10 | the desktop application, macOS | Unix domain | `/tmp/ai_humanfia_humanize_si.sock` | stream | none | file mode | — | while it runs | 3.8 |
| L11 | the daemon | Unix domain | `<mdir>/ai-<hex>.sock` | stream | none | the user (file mode) | `0600` | while an Ai-chan host runs | 3.9.2 |
| L12 | a host | Unix domain | `<tmp>/humanize-hook-<random>/hook.sock` | stream | none | the user (file mode) | directory `0700` | while a hooked agent runs | 3.9.3 |
| L13 | a host | Unix domain | `<tmp>/humanize-tools-<random>/tools.sock` | stream | none | the user (file mode) | directory `0700` | while an agent with fake tools runs | 3.9.3 |
| L14 | a host | Unix domain | `<tmp>/humanize-preload-<random>/said.sock` | stream | none | the user (file mode) | directory `0700` | while a Node harness with a pre-tool-use hook runs | 3.9.3 |
| L15 | `coganchor internal fence` | `127.0.0.1` | any free port | TCP, HTTP proxy | none | the confined harness | — | while a grant with `network` false holds | 3.9.4 |
| L16 | `coganchor internal fence --relay` | the network namespace's loopback; Unix domain | the proxy's port and each port a harness listens on; `<dir>/in-<port>.sock` | TCP; stream | none | the confined harness; the user | directory `0700` | under bubblewrap with the network cut | 3.9.5 |
| L17 | the LiteLLM gateway | `127.0.0.1` | any free port | TCP, HTTP/1.1 | none; a key of its own | holders of the gateway's key | — | while a routed account's agent runs | 3.9.6 |
| L18 | `kimi web` | loopback | any free port, or the port configured | TCP, HTTP/1.1, WebSocket | Kimi Code's bearer token | holders of the token | — | while a `kimi` agent runs | 3.9.7 |
| L19 | `coganchor cog` | loopback | one free port per destination | TCP | none | the harness | — | while a mirrored session runs | 3.9.8 |
| L20 | `coganchor anchor` in a Slurm job | `0.0.0.0` | any free port | TCP | TLS 1.3, server certificate only, token proof | holders of the token | — | while a `slurm` env with way in `tcp` is open | 3.10.1 |
| L21 | `coganchor broker` | `0.0.0.0` | `HUMANIZE_RENDEZVOUS_PORT`, else any free port | TCP | none | any TCP client | — | while a harness runtime is used | 3.10.2 |
| L22 | `ssh` | Unix domain | `<dir>/humanize-ssh-<uid>/<hash>` | stream | none | the user (file mode) | directory `0700` | on; `HUMANIZE_SSH_REUSE=off` | 3.11 |

### 3.3. The daemon's socket

**3.3.1** The daemon MUST listen on the Unix-domain stream socket `<mdir>/daemon.sock` for as long
as it runs, with mode `0600`, in a directory of mode `0700` owned by the user, as Section 7.3 and
Section 7.6 of [FILES] state.

**3.3.2** A process on the machine MUST be able to connect to the socket only where the operating
system lets it open a file of mode `0600` owned by the user; the daemon MUST NOT check anything
further of a process connecting over it.

**3.3.3** Where the full path of the socket exceeds 103 bytes, a client MUST still connect to it,
through a link in a directory of its own under `/tmp`.

**3.3.4** A client on the machine MUST read a daemon as present only where `<mdir>/daemon.json`
names a running process and the socket accepts a connection within 1 second, and MUST NOT read one
as present on the strength of the socket file alone.

### 3.4. The daemon's listeners

**3.4.1** The daemon MUST open a listener for each listener spec of the setting `listen` (Section
5.8 of [SETTINGS]) and each `--listen` of `hmz daemon serve` ([HMZ-DAEMON]), and no other
beside its socket and the sockets of Section 3.9.2. With neither, the daemon MUST listen on its
socket alone.

**3.4.2** `tcp://<address>:<port>` MUST bind a TCP listener at that address and port, `0` meaning
any free port, and MUST speak pinned mutual TLS on every connection accepted there before any other
byte.

**3.4.3** `ws://<address>:<port>` MUST bind a TCP listener at that address and port, MUST accept
WebSocket upgrades on it, MUST carry pinned mutual TLS inside the binary messages of each
WebSocket, and MUST answer every request that is not a WebSocket upgrade with status 404. The daemon
MUST NOT serve TLS on the HTTP of this listener; a user who wants `wss:` MUST put a TLS terminator of
their own in front of it.

**3.4.4** `easytier:<name>` MUST bind a TCP listener at `127.0.0.1:41817`, speaking pinned mutual
TLS as `tcp` does, and MUST start the `easytier-core` of Section 3.5 that makes this port, and this
port alone, reachable from the EasyTier network at the virtual address `10.144.144.1`.

**3.4.5** `webrtc:<url>` MUST open no listener of its own until a browser joins through the relay
at `<url>` (Section 4.9); for each join it MUST then gather ICE candidates [RFC8445] by binding UDP
sockets at any free port on its interfaces, and MUST close them when that connection closes. It
MUST answer WebRTC only where the optional dependency `webrtc` of hmz is installed.

**3.4.6** `relay:<url>` MUST open no listener; it is an outbound connection (Section 4.9).

**3.4.7** The route of a listener, as `hmz daemon serve` prints it and a pairing code carries it,
MUST be its spec with an unspecified address (`0.0.0.0` or `::`) replaced by the machine's host
name and a port `0` by the port taken.

**3.4.8** A listener that cannot be opened MUST be written to `<mdir>/daemon.log` and tried again
after 1 second, the wait doubling after each failure up to 60 seconds, and MUST NOT keep the daemon
from serving its socket and its other listeners.

**3.4.9** A daemon with any listener, or started by `hmz daemon serve` or its service, MUST keep its
listeners open until it receives `SIGTERM`.

**3.4.10** On every listener of Section 3.4.2 to Section 3.4.5, a connection whose client is not a
paired device MUST be able to do nothing but claim a pairing code; a pairing code is made only by a
paired device, `hmz devices pair` over the socket among them.

### 3.5. EasyTier

**3.5.1** The `easytier-core` hmz starts, beside a daemon or beside a client, MUST listen on
`tcp://0.0.0.0:0` and `udp://0.0.0.0:0`, a free TCP port and a free UDP port on every interface,
so that two ends that can reach each other connect directly.

**3.5.2** It MUST run without a TUN device and without root, and MUST create no network interface.

**3.5.3** Beside a daemon, it MUST take the virtual address `10.144.144.1` and MUST let through,
from the network to the machine's loopback, TCP to port 41817 alone and no UDP.

**3.5.4** Beside a client, it MUST take a virtual address by DHCP, MUST let through no TCP and no
UDP from the network, and MUST forward a free TCP port of `127.0.0.1` to `10.144.144.1:41817`.

**3.5.5** Each MUST join the network whose name is the lowercase hexadecimal SHA-256 of
`hmz-easytier-name`, a NUL and the user's secret, and whose network secret is that of
`hmz-easytier-secret`, a NUL and the secret, as Section 5.10 of [SETTINGS] keeps it; the user's
secret MUST NOT leave the machine, and the derived secret MUST reach `easytier-core` in its
environment alone ([PROCESSES]).

**3.5.6** Removing an `easytier:` listener MUST stop its `easytier-core`, and closing an `easytier:`
route MUST stop the one started for it.

### 3.6. `hmz web`

**3.6.1** `hmz web` MUST listen on `127.0.0.1` and, where the machine has IPv6, on `::1`, on one
port, and on no other address ([HMZ-WEB]).

**3.6.2** The port MUST be `--port`, else the port `<state>/web-port` keeps (Section 4.15 of
[FILES]), else any port free on both addresses; where the port kept cannot be listened on, any free
port.

**3.6.3** The server MUST speak HTTP/1.1 without TLS, MUST refuse with status 403 a connection whose
peer address is not a loopback address, and MUST admit as Section 4.4 of [WEB] states.

**3.6.4** The server MUST serve exactly the paths Section 4.5 to Section 4.8 of [WEB] list: the
page's files, `/here`, and the WebSockets `/rpc` and `/dial`.

**3.6.5** `/rpc` MUST connect to the daemon's socket of Section 3.3, starting the daemon where none
runs; `/dial` MUST open the outbound carrier its route names, as Section 4.10 states, and MUST stop
the `ssh`, `wsl.exe` and `easytier-core` processes it started once its WebSocket has closed and no
other `/dial` of the same route is open.

**3.6.6** The server MUST close an HTTP connection that sends nothing for 60 seconds, and MUST NOT
close a WebSocket of `/rpc` or `/dial` for being quiet.

### 3.7. `hmz relay serve`

**3.7.1** `hmz relay serve` MUST listen on the host and port `--listen` names, `127.0.0.1:8765`
where it names none, and MUST accept a WebSocket upgrade on any path ([HMZ-RELAY]).

**3.7.2** The relay MUST serve plain WebSockets without TLS; a user who wants `wss:` MUST put a TLS
terminator of their own in front of it.

**3.7.3** The relay MUST admit any peer, MUST NOT read the settings file, the home or the identity
of the machine, MUST NOT start or reach a daemon, and MUST NOT keep anything on disk.

**3.7.4** The relay MUST close a connection that sends a text message over 65 536 bytes or a binary
message over 1 048 576 bytes, MUST ping every connection every 30 seconds and close one that has not
answered with a pong within 60 seconds, and MUST close a connection whose first message has not
come within 10 seconds of its opening.

**3.7.5** The relay MUST NOT read, keep or log the bytes it carries between a daemon and a client.

### 3.8. The desktop application

**3.8.1** On macOS, the desktop application MUST hold, while it runs, the Unix-domain socket
`/tmp/ai_humanfia_humanize_si.sock`, through which a second copy hands over to the first (Section
4.5.1 of [DESKTOP]); on Windows it MUST use objects of the Windows session and no socket.

**3.8.2** The desktop application MUST open no other listener: it MUST serve the page to its own
web view without a socket, and MUST NOT start `hmz web` (Section 3.5.4 of [DESKTOP]).

### 3.9. Sockets held for a harness

**3.9.1** Every Unix-domain socket of Section 3.9 MUST be made in a directory of mode `0700` that
the process making it creates, under `<tmp>`, or under `/tmp` where the path under `<tmp>` would
exceed 103 bytes, and MUST be removed with that directory when the agent or host it serves ends.

**3.9.2** The daemon MUST make `<mdir>/ai-<hex>.sock`, mode `0600`, before it starts the host of
an Ai-chan conversation, MUST name it to that host alone in `HUMANIZE_AICHAN_LINK`, and MUST remove
it when that host exits and when the daemon exits (Section 7.6.9 of [FILES]).

**3.9.3** A host MUST make `hook.sock` while an agent whose flow hangs a hook runs, `tools.sock`
while an agent offered fake tools or fake command lines runs, and `said.sock` while a Node harness
(`mimo`, `pi`, `qwen`) with a pre-tool-use hook runs on this machine outside `coganchor anchor`; the
programs the harness starts reach them as [PROCESSES] states.

**3.9.4** Where a grant's `network` is false, `coganchor internal fence` MUST listen on
`127.0.0.1` at a free port as an HTTP proxy that answers `CONNECT <host>:<port>` and absolute
`http://` requests, MUST connect only to the hosts the harness and its account need for its model
and its sign-in (Section 4.6.4.5 of [CONCEPTS]), the hosts an ACP harness declares and the LiteLLM
gateway of Section 3.9.6, and MUST pass each connection on through the `HTTPS_PROXY`, `HTTP_PROXY`
or `ALL_PROXY` of its own environment where one is set and `NO_PROXY` does not exempt the host.

**3.9.5** Under bubblewrap with the network cut, the confined side MUST reach the proxy of Section
3.9.4 at the same port on its namespace's loopback, and each port the harness listens on for hmz
MUST be reachable at the same port on the harness machine's loopback, carried through Unix-domain
sockets `out-<port>.sock` and `in-<port>.sock` in a directory of mode `0700`.

**3.9.6** The LiteLLM gateway MUST listen on `127.0.0.1` at a free port, one gateway per agent, and
MUST admit only requests carrying its own key, of the form `sk-<random>`, which no command line
holds (Section 4.13.2 of [CONCEPTS]).

**3.9.7** For a `kimi` agent, `kimi web` MUST listen on a loopback port: a free port it picks, or,
where the confinement cuts the network, a port hmz finds free by binding `127.0.0.1:0` and releasing
it, which the confinement then lets the harness listen on.

**3.9.8** In a mirrored session, `coganchor cog` MUST, for each destination the harness process
itself connects to other than a loopback, link-local or unspecified address or a host the session
lets through, listen on a free loopback port and carry each connection accepted there to that
destination from the env machine.

### 3.10. Listeners of `coganchor` processes

**3.10.1** For a `slurm` env whose way in is `tcp` (Section 7.10 of [CONCEPTS]), the job MUST run
`coganchor anchor --listen 0.0.0.0:0`, listening on every interface of its node at a free port,
which it MUST say on its standard error; the job MUST be given its token in its environment and on
no command line, and the listener MUST admit only a client that holds that token.

**3.10.2** Where a harness runs on a harness runtime, the hmz process running the epic MUST start
one `coganchor broker --listen 0.0.0.0:<port>`, listening on every interface at the port
`HUMANIZE_RENDEZVOUS_PORT` names, any free port where it names none, and MUST stop it when that
process exits. The `coganchor anchor` on the harness runtime MUST connect to it at the address
`HUMANIZE_RENDEZVOUS` names, else at this machine's address that faces outward.

**3.10.3** `coganchor anchor --listen` on an address other than `127.0.0.1`, `::1` and `localhost`
without a token MUST refuse to listen.

### 3.11. ssh connection sharing

**3.11.1** Unless `HUMANIZE_SSH_REUSE` is `off`, `0`, `no`, `false` or set and empty, every `ssh`
hmz runs to an env machine or a harness runtime MUST share one master connection per destination
and options, kept for 120 seconds after its last use, whose control socket is in a directory
`humanize-ssh-<uid>` of mode `0700` owned by the user, under `XDG_RUNTIME_DIR` where set, else under
`<tmp>`, else under `/tmp` where the path would exceed 103 bytes.

**3.11.2** Where that directory is not a directory owned by the user with no permission for group
or others, `ssh` MUST be run without sharing.

## 4. Outbound Connections

### 4.1. Scope

Section 4 specifies every destination an hmz process, or a program hmz starts, connects to. A
destination this section does not name MUST NOT be connected to by an hmz process. What a harness
program connects to on its own account is the harness's, and is stated in Section 4.13.

### 4.2. The destinations

**4.2.1** hmz MUST connect to exactly the destinations of the following table, each under the
conditions of the clause the last column names. A URI template is that of [RFC6570].

| # | Destination | Port | Protocol | Trigger | Data sent | Turned off by | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| O1 | `https://pypi.org/pypi/hmz/json`, or the URL `HUMANIZE_RELEASES` names | 443 | HTTPS GET | the terminal interface starting, the daemon starting and every 24 hours, `hmz update`; each where the kept release is older than 24 hours, `hmz update` always | the request alone, `User-Agent: humanize` | `HUMANIZE_RELEASES=off` | 4.3 |
| O2 | the index PyPI serves to `uv`, `pipx` or `pip` | 443 | HTTPS | `hmz update` | what that installer sends | not running `hmz update` | 4.3.4 |
| O3 | `https://github.com/humanfia/flowverse` and the URL of each added flowverse | 443, or 22 for an ssh URL | git over HTTPS or ssh | the daemon starting; the terminal interface starting; a fetch the user asks for | git's requests for the head at depth 1 | cannot be turned off | 4.4 |
| O4 | the repository of a flow, `https://github.com/{owner}/{repo}` or the URL its index names | 443, or 22 | git over HTTPS or ssh | installing or updating a flow | git's requests | not installing flows | 4.4.4 |
| O5 | `https://openllmprices.com/data/prices.json`, or the URL `HUMANIZE_PRICES` names | 443 | HTTPS GET | the first turn of an epic or a chat where the cached list is older than 24 hours | the request alone, `User-Agent: humanize` | `HUMANIZE_PRICES=off` | 4.5 |
| O6 | `https://o4511914126344192.ingest.us.sentry.io` | 443 | HTTPS POST | a crash report or a halt report | Section 12.4 of [CONCEPTS] | `enable_sentry` not true, or `HUMANIZE_SENTRY=off`; off until the user says yes | 4.6 |
| O7 | `https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip` | 443 | HTTPS GET | the first `easytier:` listener or route where the binary is not kept | the request alone | `HUMANIZE_EASYTIER` naming a binary | 4.7.1 |
| O8 | `https://easytier.gd.nkbpal.cn/api/status-page/easytier` and `…/api/status-page/heartbeat/easytier`, or those of the server `HUMANIZE_EASYTIER_NODES` names | 443 | HTTPS GET | an interface asking for the shared EasyTier nodes | the request alone, `User-Agent: humanize` | cannot be turned off; `HUMANIZE_EASYTIER_NODES` moves it | 4.7.2 |
| O9 | each node URL of the EasyTier entry, and the other end of the network | the node's; any | `tcp`, `udp`, `ws`, `wss`, `quic` or `wg` of EasyTier | an `easytier:` listener or route | EasyTier's protocol, the derived network name, pinned mutual TLS inside | removing the listener or the route | 4.7.3 |
| O10 | each STUN or TURN server of `ice_servers`, or of the page's own list | the server's | STUN, TURN [RFC8445] | a WebRTC join | ICE's requests | an empty list, the default | 4.8 |
| O11 | the `{ws-url}` of a `relay:` or `webrtc:` listener or route | the URL's | WebSocket, `ws` or `wss` | the listener open; a route opened | registration, joins, the carrier's bytes | removing the listener or the route | 4.9 |
| O12 | `tcp://{host}:{port}`, `ws://…`, `wss://…` of a route | the route's | TCP; WebSocket | a route opened | pinned mutual TLS | removing the route | 4.10 |
| O13 | the host of a `stdio:ssh` route, an `ssh` runtime or target, a docker `ssh` endpoint, a swarm node | 22, or the port given | ssh | a route opened; an env opened | ssh's | not naming the host | 4.11 |
| O14 | `https://astral.sh/uv/0.12.24/install.sh`, and what it and `uv` download, from the remote machine | 443 | HTTPS | installing hmz on a `stdio:ssh` host the user said yes to | the requests alone | answering no | 4.11.4 |
| O15 | the URL of each backup target | the URL's | git over HTTPS or ssh | a backup by policy or by hand; listing; downloading | the epic's backup | no backup target | 4.12 |
| O16 | a model provider, from the LiteLLM process or the `litellm` harness | 443 | HTTPS | a `litellm` turn; a turn under a routed account | the turn | not using `litellm` or a routed account | 4.13 |
| O17 | the docker endpoint of a runtime: `tcp://{host}:{port}`, `ssh://…`, a context, a Unix socket | the endpoint's | docker's | a `docker` or `swarm` env opened | docker's | not using those runtimes | 4.14 |
| O18 | `tcp://{host}:{port}` and `peer://{ticket}@{host}:{port}` targets | the target's | TCP | a session on such a target | TLS 1.3 of Section 5.4 | not using those targets | 4.14.3 |
| O19 | `https://api.github.com/repos/humanfia/humanize/releases?per_page=30`, the `latest.json` of the newest release and the update it names | 443 | HTTPS GET | the desktop application, 5 seconds after start and every 6 hours | the request alone | a development build | 4.15.1 |
| O20 | `https://github.com/astral-sh/uv/releases/download/0.12.24/uv-{arch}-unknown-linux-gnu.tar.gz`, then what `uv` downloads | 443 | HTTPS GET | the desktop application on Windows installing hmz in a WSL with no `uv` | the request alone | `HUMANIZE_HMZ`, or a development build | 4.15.2 |

### 4.3. Releases of hmz

**4.3.1** hmz MUST ask the release source for the newest release as Section 13.3 of [CONCEPTS] states:
an HTTP GET with `Accept: application/json` and `User-Agent: humanize`, given up after 10 seconds,
sending nothing about the user, the machine or any workspace beyond what that request requires.

**4.3.2** The terminal interface MUST ask when it starts, and the daemon when it starts and every
24 hours while it runs, each only where the kept release is absent or older than 24 hours.

**4.3.3** `HUMANIZE_RELEASES` set to `off`, `0`, `no`, `none` or the empty string MUST stop every
such request; set to a URL it MUST replace the destination, and set to a path it MUST make hmz read
that file and connect to nothing.

**4.3.4** `hmz update` MUST ask the release source whatever the kept release, and MUST then run the
installer that installed hmz ([HMZ-UPDATE]), which connects to its package index as that
installer does.

### 4.4. Flowverses and flows

**4.4.1** The daemon MUST, as it starts, fetch the index of every flowverse that has one, `official`
included whether or not it was fetched before, except a clone the user has changed; the terminal
interface MUST do the same as it starts, for every flowverse with a URL.

**4.4.2** A fetch MUST be `git clone --depth 1` of the index's URL where none is kept, and `git
fetch --depth 1 origin HEAD` otherwise, run with this machine's `git`, its credentials and its
configuration, given up after 60 seconds.

**4.4.3** The index of `official` MUST be `https://github.com/humanfia/flowverse`; every other index
MUST be the URL the user added, `{owner}/{repo}` standing for `https://github.com/{owner}/{repo}`.

**4.4.4** Installing or updating a flow MUST clone the repository the index names for it with this
machine's `git`.

### 4.5. The price list

**4.5.1** hmz MUST fetch the price list from `https://openllmprices.com/data/prices.json`, or the
URL `HUMANIZE_PRICES` names, with `Accept: application/json` and `User-Agent: humanize`, given up
after 20 seconds, as Section 4.8.2 of [CONCEPTS] states.

**4.5.2** It MUST fetch once per epic and once per chat, before or beside its first turn, and only
where the cached list is absent or older than 24 hours.

**4.5.3** `HUMANIZE_PRICES` set to `off`, `0`, `no`, `none` or the empty string MUST stop every
fetch; set to a path it MUST make hmz read that file and connect to nothing.

### 4.6. Error reports

**4.6.1** hmz MUST send error reports to the Sentry project of the hmz maintainers at
`o4511914126344192.ingest.us.sentry.io` alone, over HTTPS, and only where the effective answer of
Section 12.3.1 of [CONCEPTS] is yes.

**4.6.2** No setting MUST change the destination; `enable_sentry` (Section 5.1 of [SETTINGS]) and
`HUMANIZE_SENTRY` MUST only switch reporting on and off.

**4.6.3** A report MUST hold what Section 12.4 of [CONCEPTS] lists and nothing that section forbids; the
address it is sent from MUST NOT be attached to it by hmz.

### 4.7. EasyTier

**4.7.1** hmz MUST download EasyTier 2.6.4 from
`https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip`,
`{asset}` one of `macos-aarch64`, `macos-x86_64`, `linux-x86_64`, `linux-aarch64` and
`windows-x86_64`, MUST check the zip against the SHA-256 it pins for that asset, and MUST keep it
as Section 4.13 of [FILES] states; it MUST NOT download a binary it keeps, and MUST download none
where `HUMANIZE_EASYTIER` names an existing binary. The desktop application MUST download the same
file, checked the same way, into its own data directory.

**4.7.2** To offer the shared nodes of EasyTier's community, hmz MUST read
`{base}/api/status-page/easytier` and `{base}/api/status-page/heartbeat/easytier`, `{base}` being
`https://easytier.gd.nkbpal.cn` or the server `HUMANIZE_EASYTIER_NODES` names, each with
`User-Agent: humanize`, given up after 10 seconds and at most 4 194 304 bytes read; it MUST offer
`tcp://public.easytier.top:11010` and `tcp://easytier.public.kkrainbow.top:11010` besides, without
connecting to them.

**4.7.3** `easytier-core` MUST connect to each node the EasyTier entry names, and to the other end
of the network directly where it can, and MUST NOT connect to a node of hmz's own: hmz names none.

### 4.8. WebRTC, STUN and TURN

**4.8.1** The daemon MUST use as STUN and TURN servers exactly those of the setting `ice_servers`
(Section 5.9 of [SETTINGS]), and the page exactly those it keeps for that daemon (Section 3.13 of
[WEB]); hmz MUST name no STUN or TURN server of its own, and MUST serve none.

**4.8.2** With no server named, which is the default, a WebRTC connection MUST gather host
candidates alone and MUST connect to no STUN or TURN server.

**4.8.3** WebRTC MUST be offered by a browser alone: a native client MUST NOT open a `webrtc:`
route.

### 4.9. Relays

**4.9.1** A daemon with a `relay:` or `webrtc:` listener MUST keep one WebSocket open to the relay
at its URL, opened again after 1 second where it drops, the wait doubling after each failure up to
60 seconds, and MUST open one more WebSocket to it for each native join it accepts.

**4.9.2** A client opening a `relay:` route MUST open one WebSocket to the relay at its URL; the page
opening a `webrtc:` route MUST open one to the relay for signalling and MAY close it once its data
channel is open.

**4.9.3** Over the relay, the bytes of a native join MUST be pinned mutual TLS end to end, and those
of a WebRTC join DTLS end to end between the browser and the daemon (Section 5).

### 4.10. Remote daemons

**4.10.1** A client MUST open a route to a remote daemon when an interface first asks for it or the
user asks to connect to it, trying every route it holds for that daemon in their order, starting each
250 milliseconds after the one before it, and keeping the first that opens to the daemon id it pins.

**4.10.2** A client MUST give up on a route that has not opened within 30 seconds, the time a user
takes to answer whether to install hmz, and the time hmz takes to install, not counted.

**4.10.3** A client MUST NOT open an untrusted route of a daemon whose id it does not pin.

**4.10.4** `tcp://{host}:{port}` MUST be a TCP connection to that host and port; `ws://…` and
`wss://…` a WebSocket [RFC6455] on that URL, its binary messages each at most 1 048 576 bytes;
`easytier:<name>` a TCP connection to the port of Section 3.5.4.

**4.10.5** A session that drops MUST be tried again after 1 second, the wait doubling after each
further failure up to 60 seconds, and starting again at 1 second once a session is up.

### 4.11. ssh

**4.11.1** hmz MUST reach another machine by ssh only with the system `ssh` program, the user's own
keys and the user's ssh configuration ([PROCESSES]).

**4.11.2** An `ssh` opening a `stdio:ssh` route, probing a host or installing hmz there MUST be run
in batch mode, asking for no password and accepting no unknown host key; one that would need either
MUST fail with what `ssh` said.

**4.11.3** Over a `stdio:ssh` route, the connection to the daemon MUST be the standard streams of
`hmz daemon connect --stdio` run there; the daemon there MUST NOT be reached over any other socket.

**4.11.4** Where the user has said to install hmz on a `stdio:ssh` host, the remote machine MUST
fetch `https://astral.sh/uv/0.12.24/install.sh` with `curl`, else `wget`, only where it has no
`uv`, and MUST then run `uv tool install`, which fetches hmz from PyPI and a Python of 3.12 or later
where it has none. Nothing MUST be installed on the machine of any other route.

### 4.12. Backups

**4.12.1** hmz MUST reach a backup target only with this machine's `git`, the credentials `git`
already uses, `GIT_TERMINAL_PROMPT=0`, and, where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set,
`ssh -o BatchMode=yes -o ConnectTimeout=20`, each command given up after 120 seconds (Section
11.3.5.6 of [CONCEPTS]).

**4.12.2** A backup MUST fetch the target's branch and push one commit to it, trying once more where
the push is refused; listing and downloading MUST fetch the target's branch alone.

**4.12.3** A backup carries the epic's files as Section 11.3.5 of [CONCEPTS] states, credentials scrubbed
as a bundle's are.

### 4.13. Harnesses, models and LiteLLM

**4.13.1** A harness program (Section 4.3 of [CONCEPTS]) MUST contact its own model provider and
sign-in service itself, from the harness machine (Section 6.5.2 of [CONCEPTS]); hmz MUST NOT carry that
traffic, but where the network is cut (Section 3.9.4), and MUST NOT add a destination to it.

**4.13.2** The scan a daemon makes of its installed harnesses as it starts (Section 5.3 of
[PROCESSES]) MUST run each harness's own listing command, which MAY contact that harness's
provider; `HUMANIZE_SCAN=off` MUST turn the scan off.

**4.13.3** A `litellm` turn MUST be made by the hmz process itself: one streamed chat completion
over HTTPS to the provider the model names, with the credentials of the process's environment or of
the account (Section 4.13.1 of [CONCEPTS]).

**4.13.4** A turn under a routed account MUST be sent by the harness to the LiteLLM gateway of
Section 3.9.6, and the gateway MUST contact the provider; the harness MUST be given the gateway's
URL and key and none of the account's variables.

**4.13.5** A `dsh` turn MUST be carried by the runtime the DeepSeek Harness SDK starts, which
contacts the provider at `DEEPSEEK_BASE_URL`, else DeepSeek's own.

**4.13.6** The commands an agent runs MUST connect from the machine they run on (Section 6.5.2 of
[CONCEPTS]); in a mirrored session the harness's own connections MUST leave from the harness machine
but where Section 3.9.8 carries them to the env machine.

### 4.14. Environments

**4.14.1** A `docker` or `swarm` env MUST reach its daemon through the `docker` program with the
endpoint its runtime names, on its command line, and with `DOCKER_HOST`, `DOCKER_CONTEXT`,
`DOCKER_TLS`, `DOCKER_TLS_VERIFY` and `DOCKER_CERT_PATH` removed for any endpoint other than the
default (Section 6.9 of [CONCEPTS]).

**4.14.2** A `swarm` env MUST reach a task's container through the daemon the runtime names for
that node, else through the manager, else over ssh to the node's address (Section 7.8.10 of
[CONCEPTS]).

**4.14.3** A session on a `tcp://{host}:{port}` target MUST open a TCP connection to that address,
and one on a `peer://{ticket}@{host}:{port}` target a TCP connection to the `coganchor broker`
there, and then, where the two `coganchor` processes can, a direct TCP connection between them
opened from both sides at one moment, `coganchor broker` carrying the bytes where they cannot.

### 4.15. The desktop application

**4.15.1** Except in a development build, the desktop application MUST read
`https://api.github.com/repos/humanfia/humanize/releases?per_page=30` 5 seconds after it starts and
every 6 hours after by the wall clock, MUST then read the `latest.json` of the newest release
Section 3.11 of [DESKTOP] lets it take, and MUST download the update that file names only where it is
newer than its own version and can be installed.

**4.15.2** On Windows, where WSL has no `uv`, the desktop application MUST download
`https://github.com/astral-sh/uv/releases/download/0.12.24/uv-{arch}-unknown-linux-gnu.tar.gz`,
`{arch}` WSL's architecture, at most 67 108 864 bytes, MUST refuse it unless its SHA-256 is the one
it pins, and MUST then run `uv tool install` in WSL, which fetches hmz from PyPI and a Python of
3.12 or later where WSL has none (Section 14.5 of [PROCESSES]).

**4.15.3** The desktop application MUST reach remote daemons as Section 4.10 and Section 4.11
state, through its own `ssh`, `wsl.exe` and `easytier-core`, and MUST download EasyTier as Section
4.7.1 states.

## 5. What the Wire Shows

**5.1** Over `tcp://`, `ws://`, `wss://`, `easytier:` and `relay:` routes, and on the listeners of
Section 3.4.2 to Section 3.4.4, the bytes between a client and a daemon MUST be pinned mutual TLS
1.3 with self-signed ECDSA P-256 certificates; the payload inside is not specified by this
protocol.

**5.2** Over `ws://` and `wss://` this TLS MUST be carried in the binary messages of one WebSocket;
a text message MUST close it. Over `wss://` the WebSocket is itself inside the TLS of the server
the URL names, which MUST NOT be taken for the daemon's.

**5.3** Over a `webrtc:` route, the bytes between a browser and a daemon MUST be one WebRTC data
channel [RFC8831] over DTLS, the daemon proving its device certificate to the browser through the
relay; the payload inside is not specified by this protocol.

**5.4** Over TCP, the bytes between `coganchor cog` and `coganchor anchor` MUST be TLS 1.3 and no
earlier version, `coganchor anchor` presenting a self-signed ECDSA P-256 certificate it makes at
each start and keeps nowhere, `coganchor cog` presenting none; the payload inside is not specified
by this protocol. Over the standard streams of `ssh`, `docker exec`, `container exec` or `srun`,
the bytes between them MUST NOT be inside TLS.

**5.6** The relay MUST see, of each connection, which daemon id registers, the addresses that join
it, when, and the number of bytes that pass, and nothing of what the TLS or DTLS it carries holds.

**5.7** `hmz web` MUST speak plain HTTP/1.1 on loopback; its key travels in the query of the address
it prints and in the cookie `hmz-<port>`.

**5.8** Over `unix:`, `stdio:local` and `stdio:wsl`, the bytes MUST NOT leave the machine; over
`stdio:ssh` they are inside ssh's own encryption.

**5.9** A node of an EasyTier network MUST see the derived network name of Section 3.5.5, a proof
of the derived secret and the addresses of the ends, and nothing of the TLS it carries.

## 6. Grammars a User Types

### 6.1. Routes

**6.1.1** A route MUST match `route` of the following grammar [RFC5234], in which `host`, `port`,
`userinfo`, `path-abempty`, `unreserved` and `pct-encoded` are those of [RFC3986]:

```abnf
route          = unix-route / local-route / ssh-route / wsl-route / tcp-route / ws-route
               / easytier-route / relay-route / webrtc-route
unix-route     = "unix:" [ abs-path ]
local-route    = "stdio:local"
ssh-route      = "stdio:ssh://" [ userinfo "@" ] host [ ":" port ] [ "?" ssh-param
                 *( "&" ssh-param ) ]
ssh-param      = ( "identity=" / "jump=" / "option=" ) 1*( unreserved / pct-encoded / "=" )
wsl-route      = "stdio:wsl" [ ":" distro ]
distro         = 1*( unreserved / pct-encoded )
tcp-route      = "tcp://" host ":" port
ws-route       = ws-url
ws-url         = ( "ws://" / "wss://" ) host [ ":" port ] path-abempty
easytier-route = "easytier:" name
relay-route    = "relay:" ws-url
webrtc-route   = "webrtc:" ws-url
name           = ( ALPHA / DIGIT ) *( ALPHA / DIGIT / "." / "_" / "-" )
abs-path       = "/" *( unreserved / pct-encoded / "/" )
```

**6.1.2** `port` MUST be a decimal number from 1 to 65535 and `host` MUST NOT be empty, in every
route that holds them.

**6.1.3** The parameters of a `stdio:ssh` route MUST be read after percent-decoding: `identity` the
identity file, `jump` the proxy jump, and each `option` one ssh option `<Keyword>=<value>`, in the
order given.

**6.1.4** A `stdio:ssh` route whose destination, after percent-decoding, starts with `-` or holds a
space, a tab, a carriage return, a line feed or a NUL MUST be refused with `<route> cannot be
reached from here.`

**6.1.5** A route that does not match MUST be refused with `<route> is not a route.`

### 6.2. Listener specs

**6.2.1** A listener spec MUST match `listener` of the following grammar, the rules not defined
here being those of Section 6.1, but that `port` MAY be `0`, meaning any free port:

```abnf
listener       = tcp-listener / ws-listener / relay-route / webrtc-route / easytier-route
tcp-listener   = "tcp://" host ":" port
ws-listener    = "ws://" host ":" port
```

**6.2.2** A listener spec that does not match MUST be refused with `<spec> is not a listener.`

### 6.3. Pairing codes

**6.3.1** A pairing code MUST match `pairing-code` of the following grammar, surrounding white
space removed:

```abnf
pairing-code   = "hmz-pair:" 1*b64url
b64url         = ALPHA / DIGIT / "-" / "_"
```

**6.3.2** The `b64url` characters MUST be the unpadded base64url [RFC4648] of a UTF-8 JSON object
holding exactly `v` (the number 1), `id` (the daemon id), `routes` (a list of routes of Section
6.1), `token` (32 random bytes in base64url) and `expires` (the Unix second the code stops
admitting: 600 seconds after it was made unless 60 to 86 400 seconds were asked for).

**6.3.3** A pairing code MUST admit one device, once, until it expires; a text that does not match
MUST be refused with `That is not a pairing code: one begins with hmz-pair:.`

### 6.4. EasyTier nodes

**6.4.1** An EasyTier node MUST match `node` of the following grammar:

```abnf
node           = node-scheme "://" host ":" port
node-scheme    = "tcp" / "udp" / "ws" / "wss" / "quic" / "wg"
```

**6.4.2** An EasyTier entry MUST name at least one node, and its secret MUST be at least 16 bytes
in UTF-8 (Section 5.10 of [SETTINGS]).

## 7. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Who reaches the daemon.** Over its socket only the user of the machine (Section 3.3). Over a
  listener, only a client that completes pinned mutual TLS, and only a paired device can act
  (Section 3.4.10); pairing a device is equivalent to giving it the daemon's user's account on that
  machine. A daemon listens beyond its socket only where `listen` or `hmz daemon serve` says so
  (Section 3.4.1), and `hmz daemon install` keeps every such listener open from login on.
- **Pinning.** A client accepts a daemon only by the daemon id it pins, learned from a pairing code
  or a trusted route, never from an untrusted route alone (Section 2.7 and Section 4.10.3). No
  certificate authority, name or validity period is trusted. A pairing code carries 256 random bits
  and is a secret until it is claimed (Section 6.3).
- **What is exposed.** `hmz web` listens on loopback alone and refuses other peers, but admits
  whatever forwards a port to it from this machine; the key then guards it (Section 3.6). The relay
  admits anyone and is untrusted by design: it carries TLS or DTLS it cannot read (Section 5.6).
  EasyTier opens a TCP and a UDP port on every interface, and exposes to the network the daemon's
  port 41817 and nothing else (Section 3.5). A Slurm job with way in `tcp`, and `coganchor broker`, listen
  on every interface; the job admits only its token's holder (Section 3.10).
- **Plain text.** `hmz web`, the relay's own listener, the daemon's `ws://` listener's HTTP and
  the listener of `coganchor broker` are not encrypted; what they carry is either a key on loopback or TLS that is.
  A user who exposes the relay or a `ws://` listener beyond a trusted network puts TLS in front of
  it (Section 3.4.3 and Section 3.7.2).
- **Egress.** With no backup target, no remote daemon, no EasyTier entry, no STUN or TURN server,
  `HUMANIZE_RELEASES=off`, `HUMANIZE_PRICES=off`, `HUMANIZE_SCAN=off` and reporting off, hmz itself
  still fetches flowverse indexes as the daemon and the terminal interface start (Section 4.4.1); every other
  connection is the harnesses' own (Section 4.13.1).
- **Confinement.** A grant whose `network` is false cuts the harness's network but for a proxy on
  loopback that reaches only the hosts its model and sign-in need (Section 3.9.4).
- **Secrets on the network.** The EasyTier secret never leaves the machine; a node learns a derived
  name and proof alone (Section 3.5.5 and Section 5.9). An error report holds nothing Section 12.4.2 of [CONCEPTS] forbids (Section 4.6.3).
- **Downloads.** EasyTier and the desktop application's `uv` are checked against pinned SHA-256
  digests (Section 4.7.1 and Section 4.15.2); the `uv` installer hmz runs on a remote machine is
  fetched over HTTPS at a pinned version and is not checked further (Section 4.11.4).

## 8. References

### 8.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC3986]** Berners-Lee, T., Fielding, R., and L. Masinter, "Uniform Resource Identifier (URI):
  Generic Syntax", STD 66, RFC 3986, January 2005, <https://www.rfc-editor.org/info/rfc3986>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC5234]** Crocker, D., Ed., and P. Overell, "Augmented BNF for Syntax Specifications: ABNF",
  STD 68, RFC 5234, January 2008, <https://www.rfc-editor.org/info/rfc5234>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RFC6570]** Gregorio, J., et al., "URI Template", RFC 6570, March 2012,
  <https://www.rfc-editor.org/info/rfc6570>.
- **[RFC8445]** Keranen, A., Holmberg, C., and J. Rosenberg, "Interactive Connectivity
  Establishment (ICE): A Protocol for Network Address Translator (NAT) Traversal", RFC 8445, July
  2018, <https://www.rfc-editor.org/info/rfc8445>.
- **[RFC8446]** Rescorla, E., "The Transport Layer Security (TLS) Protocol Version 1.3", RFC 8446,
  August 2018, <https://www.rfc-editor.org/info/rfc8446>.
- **[RFC8831]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channels", RFC 8831, January
  2021, <https://www.rfc-editor.org/info/rfc8831>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[HMZ-DAEMON]** "The Humanize Protocol: the command `hmz daemon`",
  [`../cli/hmz-daemon.1.md`](../cli/hmz-daemon.1.md).
- **[HMZ-RELAY]** "The Humanize Protocol: the command `hmz relay`",
  [`../cli/hmz-relay.1.md`](../cli/hmz-relay.1.md).
- **[HMZ-UPDATE]** "The Humanize Protocol: the command `hmz update`",
  [`../cli/hmz-update.1.md`](../cli/hmz-update.1.md).
- **[HMZ-WEB]** "The Humanize Protocol: the command `hmz web`",
  [`../cli/hmz-web.1.md`](../cli/hmz-web.1.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`web/web.md`](../web/web.md).
- **[DESKTOP]** "The Humanize Protocol: Desktop Application", [`desktop/desktop.md`](../desktop/desktop.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](files.md).
- **[PROCESSES]** "The Humanize Protocol: Processes", [`processes.md`](processes.md).
