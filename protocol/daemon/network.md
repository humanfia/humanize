# The Humanize Protocol: Daemon Network

## Abstract

This document specifies the network behaviour of the daemon of hmz as the machines it runs on
observe it: every socket the daemon, or a program it starts, listens on, every destination the
daemon, or a program it starts, connects to, what triggers each connection and what turns it off,
and what a third party sees of each connection on the wire.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README of the protocol
lists. It is normative. It is cited by the tag [DAEMON-NETWORK].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Listening Sockets](#3-listening-sockets)
  - [3.2. The listeners](#32-the-listeners)
  - [3.3. The daemon's socket](#33-the-daemons-socket)
  - [3.4. The daemon's listeners](#34-the-daemons-listeners)
  - [3.9. Sockets held for a conversation or a harness](#39-sockets-held-for-a-conversation-or-a-harness)
  - [3.11. ssh connection sharing](#311-ssh-connection-sharing)
  - [3.12. Hosts](#312-hosts)
  - [3.13. The controller](#313-the-controller)
- [4. Outbound Connections](#4-outbound-connections)
  - [4.2. The destinations](#42-the-destinations)
  - [4.3. Releases of hmz](#43-releases-of-hmz)
  - [4.4. Flowverses and flows](#44-flowverses-and-flows)
  - [4.5. The price list](#45-the-price-list)
  - [4.6. Error reports](#46-error-reports)
  - [4.8. STUN and TURN](#48-stun-and-turn)
  - [4.10. Signalling media](#410-signalling-media)
  - [4.11. ssh](#411-ssh)
  - [4.12. Backups](#412-backups)
  - [4.13. Harnesses, models and LiteLLM](#413-harnesses-models-and-litellm)
  - [4.14. Environments](#414-environments)
- [5. What the Wire Shows](#5-what-the-wire-shows)
- [7. Security Considerations](#7-security-considerations)
- [8. References](#8-references)
  - [8.1. Normative References](#81-normative-references)

## 1. Introduction

This document specifies the sockets the daemon opens and the traffic it sends, as the operating
system and the network see them. It states for each listening socket who opens it, where, over
which transport, under which security and whom it admits; and for each outbound connection its
destination, its port, its protocol, what triggers it, what it carries and how it is turned off.
A listener is named `L<n>` and a destination `O<n>`, each one name across the documents of the
protocol; a listener, a destination, a section or a clause number this document skips is one of
another component or is retired, so that one number names one thing, and a retired listener or
destination number names nothing again.

The following are out of scope of this document and are specified where cited:

- The byte stream between a client and the daemon inside the security this document states:
  [RPC], and the methods it carries: [METHODS].
- The programs that open these sockets, their arguments and environment ([DAEMON-PROCESSES]).
- The files these sockets and their keys are kept in (Section 4 and Section 7 of [DAEMON-FILES]).
- The settings `listen`, `ice_servers` and `backup` that configure them ([DAEMON-SETTINGS]).
- The sockets and connections of `coganchor` processes, but for the socket of the controller
  ([COGANCHOR-CONTROLLER] and [COGANCHOR-RUNTIME]).
- The sockets and connections of a client of the daemon, which each client's own documents state.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the README of the protocol, and every term
of the shared glossary is that of [CONCEPTS].

## 2. Terminology

**2.1** **Machine directory** (`<mdir>`) and **temporary directory** (`<tmp>`) carry the meanings of
Section 7.2 of [DAEMON-FILES].

**2.2** The **daemon** and a **client** carry the meanings of Section 2.2 of [DAEMON-ENVIRONMENT].

**2.3** A **listener** is a socket the daemon, or a program the daemon starts, binds and accepts
connections on. A **destination** is a host, URL or socket the daemon, or a program the daemon
starts, connects to.

**2.4** **Route**, **listener spec**, **trusted route**, **named secret**, **room** and
**TLS-PSK** carry the meanings Section 16 of [CONCEPTS] gives them. **Loopback** is `127.0.0.1` and,
where named, `::1`.

**2.5** The **controller** carries the meaning of Section 6.2.2 of [DAEMON-PROCESSES].

## 3. Listening Sockets

### 3.2. The listeners

**3.2.1** The daemon MUST open exactly the listeners of the following table, each under the
conditions of the clause the last column names, and no other listener; a program the daemon starts
MUST open none of its own on the daemon's behalf but those the table names:

| # | Opened by | Address | Port or path | Transport | Security | Admitted | Unix mode | Default; how to change | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1 | the daemon | Unix domain | `<mdir>/daemon.sock` | stream | none | the user (file mode) | socket `0600`, directory `0700` | always; `XDG_RUNTIME_DIR` or `TMPDIR` moves `<mdir>` | 3.3 |
| L2 | the daemon | the address of the spec | the port of the spec, `0` any free port | TCP | TLS-PSK | a client holding one of the daemon's named secrets | — | none; `listen`, a `tcp://…` spec the daemon is started with, open only while a named secret exists | 3.4.2 |
| L24 | the daemon | every interface | any free UDP port per interface, per connection | UDP (ICE, DTLS, SCTP) | DTLS of WebRTC, TLS-PSK inside | a client holding one of the daemon's named secrets | — | none; `listen`, a `p2p` spec, open only while a named secret exists | 3.4.3 |
| L11 | the daemon | Unix domain | `<mdir>/ai-<hex>.sock` | stream | none | the user (file mode); the programs of one Ai-chan conversation | `0600` | while an Ai-chan conversation's agent runs | 3.9.2 |
| L17 | the LiteLLM gateway | `127.0.0.1` | any free port | TCP, HTTP/1.1 | none; a key of its own | holders of the gateway's key | — | while a routed account's agent runs | 3.9.6 |
| L18 | `kimi web` | loopback | any free port, or the port configured | TCP, HTTP/1.1, WebSocket | Kimi Code's bearer token | holders of the token | — | while a `kimi` agent runs | 3.9.7 |
| L22 | `ssh` | Unix domain | `<dir>/hmz-ssh-<uid>/<hash>` | stream | none | the user (file mode) | directory `0700` | on; the setting `ssh_reuse = false` | 3.11 |
| L23 | `coganchor host` | Unix domain | `<mdir>/hosts/<key>.sock` | stream | none | the user (file mode and peer's user id) | socket `0600`, directory `0700` | while a host's worker runs | 3.12 |
| L25 | `coganchor controller` | Unix domain | `<mdir>/coganchor.sock` | stream | none | the user (file mode and peer's user id) | socket `0600`, directory `0700` | while the controller runs | 3.13 |

### 3.3. The daemon's socket

**3.3.1** The daemon MUST listen on the Unix-domain stream socket `<mdir>/daemon.sock` for as long
as it runs, with mode `0600`, in a directory of mode `0700` owned by the user, as Section 7.3 and
Section 7.6 of [DAEMON-FILES] state; the socket is the `unix:` carrier of [RPC].

**3.3.2** A process on the machine MUST be able to connect to the socket only where the operating
system lets it open a file of mode `0600` owned by the user; the daemon MUST NOT check anything
further of a process connecting over it, and MUST admit it as the daemon's user.

**3.3.3** While the daemon runs, `<mdir>/daemon.json` MUST name its process and its protocol
version (Section 7.6.2 of [DAEMON-FILES]), and the socket MUST accept a connection within 1 second.

**3.3.4** Where the full path of the socket exceeds 100 bytes, the daemon MUST still bind the socket
at that path, binding it by its name relative to `<mdir>` as its current directory, and MUST have
the current directory it had before once it has bound it.

### 3.4. The daemon's listeners

**3.4.1** The daemon MUST open a listener for each listener spec of the setting `listen` (Section
5.8 of [DAEMON-SETTINGS]) and each listener spec it is started with, which `hmz daemon serve
--listen` gives it, and no other beside its socket and the sockets of Section 3.9. With neither,
the daemon MUST listen on its socket alone.

**3.4.2** `tcp://<address>:<port>` MUST bind a TCP listener at that address and port, `0` meaning
any free port, and MUST speak TLS-PSK on every connection accepted there before any other byte
(Section 4.3 of [RPC]).

**3.4.3** `p2p` MUST bind no UDP socket while no offer has been answered; it MUST watch the rooms of
every named secret on every signalling medium (Section 4.10), and for each offer it answers MUST
gather ICE candidates [RFC8445] by binding UDP sockets at any free port on its interfaces, held for
as long as that connection is open and closed with it, speaking TLS-PSK inside its data channel. It
MUST answer only where the optional dependency `p2p` of hmz is installed.

**3.4.4** The route of a listener, as the daemon reports it to a client, MUST be its spec with an
unspecified address (`0.0.0.0` or `::`) replaced by the machine's host name and a port `0` by the
port taken.

**3.4.5** A `tcp` or `p2p` listener MUST be open only while the daemon holds at least one named
secret (Section 4.4 of [RPC]), and its state MUST say why it is not open while the daemon holds
none.

**3.4.6** A listener that cannot be opened MUST be written to `<mdir>/daemon.log`, and MUST NOT keep
the daemon from serving its socket and its other listeners. Its state MUST follow the following
table, `<wait>` being 1 second after its first failure and doubling after each further failure up
to 60 seconds:

| State | Event | Next state |
| --- | --- | --- |
| waiting | a named secret is made | opening |
| opening, open, failed | the last named secret is revoked | waiting |
| failed | `<wait>` has passed since the last failure | opening |
| opening | the listener is bound, or for `p2p` it watches its rooms | open |
| opening | binding fails, or for `p2p` the optional dependency `p2p` is not installed | failed |
| waiting, opening, open, failed | its spec is removed from `listen` | closed |

A listener whose spec is in `listen` MUST be `waiting` while the daemon holds no named secret, and
`opening` otherwise, from the moment the daemon reads it.

**3.4.7** A daemon with any listener, or started by `hmz daemon serve` or its service, MUST keep
running, each listener in the states of Section 3.4.6, until it receives `SIGTERM`.

**3.4.8** On every listener of Section 3.4.2 and Section 3.4.3, a connection MUST be able to do
nothing before its TLS-PSK handshake completes under one of the daemon's named secrets (Section 4.3
of [RPC]); a named secret MUST be made, rotated and revoked only over the daemon's socket or another
trusted carrier (Section 4.4.3 of [RPC]).

### 3.9. Sockets held for a conversation or a harness

**3.9.2** The daemon MUST hold `<mdir>/ai-<hex>.sock`, mode `0600`, exactly while the agent of one
Ai-chan conversation runs, from before it starts that agent's programs, and MUST name it to those
programs alone in `HUMANIZE_AICHAN_LINK` (Section 4.3.1 of [DAEMON-ENVIRONMENT]); it MUST remove it
when that agent stops and when the daemon exits (Section 7.6.9 of [DAEMON-FILES]), and a daemon that
takes on the host of a conversation whose agent runs (Section 3.3.15 of [DAEMON]) MUST hold it again
before it serves its first call. A connection over
it is a carrier of [RPC] whose session says it is of kind `ai-chan`, and the daemon MUST let it
reach and change only what that conversation's scope and preset allow ([DAEMON-AGENTS]).

**3.9.6** The LiteLLM gateway MUST listen on `127.0.0.1` at a free port, one gateway per agent, and
MUST admit only requests carrying its own key, of the form `sk-<random>`, which no command line
holds (Section 13.2 of [DAEMON-AGENTS]).

**3.9.7** For a `kimi` agent, `kimi web` MUST listen on a loopback port: a free port it picks, or,
where the confinement cuts the network, a port the daemon finds free by binding `127.0.0.1:0` and
releasing it, which the confinement then lets the harness listen on.

### 3.11. ssh connection sharing

**3.11.1** Unless the setting `ssh_reuse` is `false` (Section 5.22 of [DAEMON-SETTINGS]), every `ssh`
the daemon or the controller runs to an env machine, a target or a harness runtime MUST share one master connection per
destination and options, kept for 120 seconds after its last use, whose control socket is in a
directory `hmz-ssh-<uid>` of mode `0700` owned by the user, under `XDG_RUNTIME_DIR` where set,
else under `<tmp>`, else under `/tmp` where the path would exceed 103 bytes.

**3.11.2** Where that directory is not a directory owned by the user with no permission for group
or others, `ssh` MUST be run without sharing.

### 3.12. Hosts

**3.12.1** The `coganchor host` of each host (Section 6.4 of [DAEMON-PROCESSES]) MUST listen on
`<mdir>/hosts/<key>.sock` while its worker runs, and every daemon that holds the host MUST reach it
through that socket alone, by a connection of its own.

### 3.13. The controller

**3.13.1** The controller (Section 6.2.2 of [DAEMON-PROCESSES]) MUST listen on the Unix-domain
stream socket `<mdir>/coganchor.sock`, of mode `0600`, while it runs, and MUST close every
connection whose peer's user id is not its own ([COGANCHOR-CONTROLLER]).

**3.13.2** The daemon and every worker MUST reach the controller through that socket alone, each by
connections of its own carrying the NDJSON and JSON-RPC 2.0 of [COGANCHOR-CONTROLLER]; the controller
MUST NOT be reached by the daemon or a worker over a route to another machine, a TCP port or any
other carrier.

**3.13.3** Over that socket the bytes MUST NOT leave the machine; what the controller and the
`coganchor` processes it starts send between machines is [COGANCHOR-CONTROLLER]'s and
[COGANCHOR-RUNTIME]'s, the setting `ice_servers` naming the STUN and TURN servers of their `p2p`
carriers beside those built into hmz (Section 5.9 of [DAEMON-SETTINGS]).

## 4. Outbound Connections

### 4.2. The destinations

**4.2.1** The daemon MUST connect to exactly the destinations of the following table, each under the
conditions of the clause the last column names, and to no other; what a harness program connects
to on its own account is the harness's, and is stated in Section 4.13. A URI template is that of
[RFC6570].

| # | Destination | Port | Protocol | Trigger | Data sent | Turned off by | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| O1 | `https://pypi.org/pypi/hmz/json`, or the URL the setting `releases` names | 443 | HTTPS GET | the daemon starting and every 24 hours, where the kept release is older than 24 hours | the request alone, `User-Agent: humanize` | the setting `releases = false` | 4.3 |
| O3 | `https://github.com/humanfia/flowverse` and the URL of each added flowverse | 443, or 22 for an ssh URL | git over HTTPS or ssh | the daemon starting; a fetch a client asks for | git's requests for the head at depth 1 | cannot be turned off | 4.4 |
| O4 | the repository of a flow, `https://github.com/{owner}/{repo}` or the URL its index names | 443, or 22 | git over HTTPS or ssh | installing or updating a flow | git's requests | not installing flows | 4.4.4 |
| O5 | `https://openllmprices.com/data/prices.json`, or the URL the setting `prices` names | 443 | HTTPS GET | the first turn of an epic or a chat where the cached list is older than 24 hours | the request alone, `User-Agent: humanize` | the setting `prices = false` | 4.5 |
| O6 | `https://o4511914126344192.ingest.us.sentry.io` | 443 | HTTPS POST | a crash report or a halt report | Section 9.4 of [DAEMON] | `enable_sentry` not true; off until the user says yes | 4.6 |
| O10 | each STUN server of Section 3.9.11 of [RPC], and each STUN or TURN server of `ice_servers` | the server's | STUN, TURN [RFC8445] | a `p2p` connection being answered | ICE's requests | removing the `p2p` listener | 4.8 |
| O13 | the host of an `ssh` runtime or target, a docker `ssh` endpoint, a swarm node | 22, or the port given | ssh | an env opened | ssh's | not naming the host | 4.11 |
| O15 | the URL of each backup target | the URL's | git over HTTPS or ssh | a backup by policy or by request; listing; downloading | the epic's backup | no backup target | 4.12 |
| O16 | a model provider, from the LiteLLM process or the `litellm` harness | 443 | HTTPS | a `litellm` turn; a turn under a routed account | the turn | not using `litellm` or a routed account | 4.13 |
| O17 | the docker endpoint of a runtime: `tcp://{host}:{port}`, `ssh://…`, a context, a Unix socket | the endpoint's | docker's | a `docker` or `swarm` env opened | docker's | not using those runtimes | 4.14 |
| O18 | the MQTT brokers of Section 3.10.1 of [RPC] | 8883, or 8886 for `test.mosquitto.org` | MQTT 3.1.1 over TLS | a `p2p` listener open | subscriptions to the rooms; sealed answers | removing the `p2p` listener | 4.10 |
| O19 | the BitTorrent Mainline DHT, entered through the bootstrap nodes of Section 3.10.1 of [RPC], and the DHT nodes they lead to | 6881, or 25401 for `dht.libtorrent.org`; the node's | KRPC over UDP | a `p2p` listener open | reads of the rooms' items every 10 seconds; sealed answers | removing the `p2p` listener | 4.10 |
| O20 | `https://delegated-ipfs.dev/routing/v1` | 443 | HTTPS GET and PUT of IPNS records | a `p2p` listener open | reads of the rooms' records every 10 seconds; sealed answers | removing the `p2p` listener | 4.10 |
| O21 | the WebTorrent trackers of Section 3.10.1 of [RPC] | 443 | WebSocket over TLS | a `p2p` listener open | announces of the rooms; sealed answers | removing the `p2p` listener | 4.10 |
| O22 | the Nostr relays of Section 3.10.1 of [RPC] | 443 | WebSocket over TLS | a `p2p` listener open | subscriptions to the rooms; signed events holding sealed answers | removing the `p2p` listener | 4.10 |

### 4.3. Releases of hmz

**4.3.1** The daemon MUST ask the release source for the newest release as Section 10.1 of
[DAEMON] states: an HTTP GET with `Accept: application/json` and `User-Agent: humanize`, given
up after 10 seconds, sending nothing about the user, the machine or any workspace beyond what that
request requires.

**4.3.2** The daemon MUST ask when it starts and every 24 hours while it runs, each only where the
kept release (Section 7.4.4 of [DAEMON-FILES]) is absent or older than 24 hours.

**4.3.3** The setting `releases` (Section 5.16 of [DAEMON-SETTINGS]) set to `false` or to the empty
string MUST stop every such request; set to a URL it MUST replace the destination, and set to a path it MUST make the
daemon read that file and connect to nothing.

### 4.4. Flowverses and flows

**4.4.1** The daemon MUST, as it starts, fetch the index of every flowverse that has one, `official`
included whether or not it was fetched before, except a clone the user has changed.

**4.4.2** A fetch MUST be `git clone --depth 1` of the index's URL where none is kept, and `git
fetch --depth 1 origin HEAD` otherwise, run with this machine's `git`, its credentials and its
configuration, given up after 60 seconds.

**4.4.3** The index of `official` MUST be `https://github.com/humanfia/flowverse`; every other index
MUST be the URL the user added, `{owner}/{repo}` standing for `https://github.com/{owner}/{repo}`.

**4.4.4** Installing or updating a flow MUST clone the repository the index names for it with this
machine's `git`.

### 4.5. The price list

**4.5.1** The daemon MUST fetch the price list from `https://openllmprices.com/data/prices.json`, or
the URL the setting `prices` names, with `Accept: application/json` and `User-Agent: humanize`, given
up after 20 seconds, as Section 8.3 of [DAEMON-AGENTS] states.

**4.5.2** It MUST fetch once per epic and once per chat, before or beside its first turn, and only
where the cached list is absent or older than 24 hours.

**4.5.3** The setting `prices` (Section 5.17 of [DAEMON-SETTINGS]) set to `false` or to the empty
string MUST stop every fetch; set to a path it MUST make the daemon read that file and connect to nothing.

### 4.6. Error reports

**4.6.1** The daemon MUST send error reports to the Sentry project of the hmz maintainers at
`o4511914126344192.ingest.us.sentry.io` alone, over HTTPS, and only where the effective answer of
Section 9.1 of [DAEMON] is yes.

**4.6.2** A setting MUST NOT change the destination; `enable_sentry` (Section 5.1 of
[DAEMON-SETTINGS]) MUST only switch reporting on and off.

**4.6.3** A report MUST hold what Section 9.4 of [DAEMON] lists and nothing that section
forbids; the address it is sent from MUST NOT be attached to it by the daemon.

### 4.8. STUN and TURN

**4.8.1** For each `p2p` connection it answers, the daemon MUST use as STUN servers those of Section
3.9.11 of [RPC], and beside them the STUN and TURN servers of the setting `ice_servers` (Section 5.9
of [DAEMON-SETTINGS]); it MUST serve none.

**4.8.2** With no `p2p` listener the daemon MUST connect to no STUN or TURN server.

### 4.10. Signalling media

**4.10.1** While a `p2p` listener is open, the daemon MUST stay connected to every provider of every
signalling medium of Section 3.10 of [RPC], and to no other, watching the rooms of every named secret
it holds as Section 3.9.7 and Section 3.10.6 of [RPC] state; a provider it cannot reach MUST be tried
again after 1 second, the wait doubling after each further failure up to 60 seconds.

**4.10.2** It MUST send a provider nothing but what Section 3.10 of [RPC] places there: rooms, offer
ids, keys of seeds, and sealed blobs, and no text of a secret.

### 4.11. ssh

**4.11.1** The daemon MUST reach another machine by ssh only with the system `ssh` program, the
user's own keys and the user's ssh configuration (Section 7 of [DAEMON-PROCESSES]).

### 4.12. Backups

**4.12.1** The daemon MUST reach a backup target only with this machine's `git`, the credentials
`git` already uses, `GIT_TERMINAL_PROMPT=0`, and, where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is
set, `ssh -o BatchMode=yes -o ConnectTimeout=20`, each command given up after 120 seconds (Section
8.5.6 of [DAEMON]).

**4.12.2** A backup MUST fetch the target's branch and push one commit to it, and where the push is
refused, fetch and push once more, and no more; listing and downloading MUST fetch the target's
branch alone.

**4.12.3** A backup carries the epic's files as Section 8.5 of [DAEMON] states, credentials
scrubbed as a bundle's are.

### 4.13. Harnesses, models and LiteLLM

**4.13.1** A harness program (Section 3 of [DAEMON-AGENTS]) MUST contact its own model provider and
sign-in service itself, from the harness machine (Section 8.2.6 of [COGANCHOR]); the daemon MUST
NOT carry that traffic, but where the network is cut and the fence the controller puts up carries it
([COGANCHOR]), and MUST NOT add a destination to it.

**4.13.2** The scan the daemon makes of its installed harnesses as it starts (Section 5.3 of
[DAEMON-PROCESSES]) MUST run each harness's own listing command, which MAY contact that harness's
provider; the setting `scan_harnesses = false` MUST turn the scan off.

**4.13.3** A `litellm` turn MUST be made by the daemon itself: one streamed chat completion over
HTTPS to the provider the model names, with the credentials of the daemon's environment or of the
account (Section 13.1 of [DAEMON-AGENTS]).

**4.13.4** A turn under a routed account MUST be sent by the harness to the LiteLLM gateway of
Section 3.9.6, and the gateway MUST contact the provider; the harness MUST be given the gateway's
URL and key and none of the account's variables.

**4.13.5** A `dsh` turn MUST be carried by the runtime the DeepSeek Harness SDK starts, which
contacts the provider at `DEEPSEEK_BASE_URL`, else DeepSeek's own.

**4.13.6** The commands an agent runs MUST connect from the machine they run on (Section 8.2.6 of
[COGANCHOR]); in a mirrored session the harness's own connections MUST leave from the harness
machine but where the cog the controller starts carries them to the env machine ([COGANCHOR]).

### 4.14. Environments

**4.14.1** A `docker` or `swarm` env MUST reach its daemon through the `docker` program with the
endpoint its runtime names, on its command line, and with `DOCKER_HOST`, `DOCKER_CONTEXT`,
`DOCKER_TLS`, `DOCKER_TLS_VERIFY` and `DOCKER_CERT_PATH` removed for any endpoint other than the
default (Section 6.11 of [DAEMON]).

**4.14.2** A `swarm` env MUST reach a task's container through the daemon the runtime names for
that node, else through the manager, else over ssh to the node's address (Section 7.9.10 of
[DAEMON]).

## 5. What the Wire Shows

**5.1** On the `tcp` listeners of Section 3.4.2, the bytes between a client and the daemon MUST be
TLS-PSK; a third party sees the identity of the named secret, the ALPN protocol `hmz`, and the
length and timing of what is sent. The byte stream inside is that of [RPC].

**5.2** For a `p2p` listener, each provider of a signalling medium sees the rooms, which change each
hour, the offer ids, the keys of the seeds, the length and timing of each sealed blob and the
daemon's address, and nothing of the descriptions the blobs seal; each STUN or TURN server sees the
daemon's addresses. The bytes between a client and the daemon MUST be one WebRTC data channel
[RFC8831] over DTLS, carrying TLS-PSK; the byte stream inside that is that of [RPC].

**5.8** Over its socket the bytes MUST NOT leave the machine.

## 7. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Who reaches the daemon.** Over its socket only the user of the machine (Section 3.3). Over a
  listener, only a client that completes TLS-PSK under one of the daemon's named secrets (Section
  3.4.8); giving a secret is equivalent to giving the daemon's user's account on that machine. A
  daemon listens beyond its socket only where `listen` or the specs it is started with say so
  (Section 3.4.1), and only while it holds a named secret (Section 3.4.5). The scoped socket of an
  Ai-chan conversation admits what that conversation reaches alone (Section 3.9.2).
- **What is exposed.** A `p2p` listener binds UDP ports for the connections it answers alone
  (Section 3.4.3). The controller listens on a Unix-domain socket alone, which admits the user
  alone (Section 3.13).
- **Egress.** With no backup target, no `p2p` listener, the settings `releases = false`, `prices =
  false` and `scan_harnesses = false`, and reporting off, the daemon itself still fetches flowverse
  indexes as it starts (Section 4.4.1); every other connection is the harnesses' own (Section
  4.13.1). A `p2p` listener stays connected to every provider of every signalling medium (Section
  4.10.1).
- **Secrets on the network.** The text of a named secret never leaves the machine; a provider of a
  signalling medium learns rooms, offer ids, keys of seeds and sealed blobs alone (Section 4.10.2 and
  Section 5.2). An error report holds nothing Section 9.5 of [DAEMON] forbids (Section 4.6.3).

## 8. References

### 8.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6570]** Gregorio, J., et al., "URI Template", RFC 6570, March 2012,
  <https://www.rfc-editor.org/info/rfc6570>.
- **[RFC8445]** Keranen, A., Holmberg, C., and J. Rosenberg, "Interactive Connectivity
  Establishment (ICE): A Protocol for Network Address Translator (NAT) Traversal", RFC 8445, July
  2018, <https://www.rfc-editor.org/info/rfc8445>.
- **[RFC8831]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channels", RFC 8831, January
  2021, <https://www.rfc-editor.org/info/rfc8831>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`rpc.md`](rpc.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`methods.md`](methods.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Daemon Agents", [`agents.md`](agents.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`settings.md`](settings.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`environment.md`](environment.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`processes.md`](processes.md).
- **[COGANCHOR]** "The Humanize Protocol: `coganchor`", [`../coganchor/coganchor.md`](../coganchor/coganchor.md).
- **[COGANCHOR-CONTROLLER]** "The Humanize Protocol: the `coganchor` controller",
  [`../coganchor/controller.md`](../coganchor/controller.md).
- **[COGANCHOR-RUNTIME]** "The Humanize Protocol: coganchor Runtime",
  [`../coganchor/runtime.md`](../coganchor/runtime.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
