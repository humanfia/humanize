# The Humanize Protocol: Daemon RPC

## Abstract

This document specifies how a client reaches a daemon: the carriers that join them, the routes
that name a carrier, the peer-to-peer carrier and its signalling, the named secrets and the TLS-PSK
that secure a carrier that is not trusted, the lines of JSON carried over a carrier, and the
JSON-RPC 2.0 session whose methods [OPENRPC] lists and [METHODS] specifies.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [RPC].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Carriers and Routes](#3-carriers-and-routes)
  - [3.1. Scope](#31-scope)
  - [3.2. Terminology](#32-terminology)
  - [3.3. Routes](#33-routes)
  - [3.4. Carriers](#34-carriers)
  - [3.5. Trust](#35-trust)
  - [3.6. Racing and reconnecting](#36-racing-and-reconnecting)
  - [3.7. The daemon of this machine](#37-the-daemon-of-this-machine)
  - [3.8. Scoped links](#38-scoped-links)
  - [3.9. The p2p carrier](#39-the-p2p-carrier)
  - [3.10. Signalling media](#310-signalling-media)
- [4. Session Security](#4-session-security)
  - [4.1. Scope](#41-scope)
  - [4.2. Terminology](#42-terminology)
  - [4.3. TLS-PSK](#43-tls-psk)
  - [4.4. Named secrets](#44-named-secrets)
- [5. Lines and RPC](#5-lines-and-rpc)
  - [5.1. Scope](#51-scope)
  - [5.2. Terminology](#52-terminology)
  - [5.3. Lines](#53-lines)
  - [5.4. JSON-RPC](#54-json-rpc)
  - [5.5. `session.hello` and versions](#55-sessionhello-and-versions)
  - [5.6. Errors](#56-errors)
  - [5.7. Idempotency](#57-idempotency)
  - [5.8. Subscriptions](#58-subscriptions)
  - [5.9. Files](#59-files)
  - [5.10. Limits and backpressure](#510-limits-and-backpressure)
  - [5.11. The OpenRPC document](#511-the-openrpc-document)
- [6. What the Wire Shows](#6-what-the-wire-shows)
- [7. Security Considerations](#7-security-considerations)
- [8. References](#8-references)
  - [8.1. Normative References](#81-normative-references)

## 1. Introduction

Every interface of hmz -- the terminal interface, the command line, the web page, the desktop
application and a program using the software development kit -- is a client of a daemon, and no
client holds an epic in its own process. A client reaches a daemon through four layers:

- L0, a carrier: a Unix socket, ssh, WSL, a TCP connection, or a WebRTC data channel signalled over
  public networks (Section 3).
- L1, security, on a carrier that is not trusted alone: TLS-PSK under a named secret of the daemon
  (Section 4).
- L2, lines: one JSON object followed by a line feed (Section 5.3).
- L3, a JSON-RPC 2.0 session whose methods [OPENRPC] lists and [METHODS] specifies (Section 5.4).

The following are out of scope of this document and are specified where cited:

- What each method does, the methods `secrets.*` among them, and the messages an epic subscription
  carries: [METHODS].
- The files the named secrets and the daemon's socket are kept in, and the settings `listen` and
  `ice_servers`: [DAEMON-FILES] and [DAEMON-SETTINGS].
- The listeners a daemon opens and the destinations it connects to, as the machine sees them:
  [DAEMON-NETWORK].
- Where a client keeps the routes and the secret of each daemon, and the command lines that manage
  named secrets and run `hmz daemon connect --stdio`: the documents of each client.

This document is organised as follows:

- Section 3: Carriers and Routes.
- Section 4: Session Security.
- Section 5: Lines and RPC.
- Section 6: What the Wire Shows.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** A **client** is a process that speaks to a daemon over a session: an interface of hmz, a
program using the software development kit, `hmz daemon connect --stdio` carrying for one, a
process that carries the sessions of a web page to a daemon, or the scoped session of an Ai-chan
conversation (Section 3.8).

**2.2** A **session** is one carrier between one client and one daemon, from the moment it is
opened until either side closes it, together with the state the daemon keeps of it.

**2.3** **Base32** is the encoding of Section 6 of [RFC4648], written in lowercase letters and
without padding.

**2.4** **Base64url** is the encoding of Section 5 of [RFC4648] without padding, and **base64** the
encoding of Section 4 of [RFC4648] with padding.

**2.5** The **daemon of this machine** is the one daemon of the user on the machine the client
runs on; a **remote daemon** is the daemon of another machine, or of another WSL distribution,
reached over a route.

## 3. Carriers and Routes

### 3.1. Scope

Section 3 specifies the carriers a client reaches a daemon over, the text that names one, which
carriers are trusted, how a client chooses among the routes of one daemon and reconnects, how a
client finds the daemon of its own machine, the scoped links of Ai-chan conversations, and the
peer-to-peer carrier and the media that signal it.

Installing hmz on the machine of an `ssh://` route is out of scope: Section 4.4 of [DAEMON].

### 3.2. Terminology

**3.2.1** A **carrier** is an ordered, reliable stream of bytes in each direction between a client
and a daemon, which either side MAY close.

**3.2.2** A **route** is the text, of the grammar of Section 16.2 of [CONCEPTS], that names one
carrier to one daemon.

**3.2.3** A carrier is **trusted** where reaching its daemon end already proves that the client acts
as the daemon's user, and **untrusted** otherwise (Section 3.5).

**3.2.4** A **listener** is a carrier end a daemon offers to clients beside its socket, named by a
listener spec (Section 16.3 of [CONCEPTS]).

**3.2.5** The **hmz a login shell finds** on a machine is the `hmz` found on the `PATH` that
`"$SHELL" -lc` of the user there gives, `/bin/sh` standing for `$SHELL` where it is not set.

**3.2.6** The **socket** of a daemon is the Unix-domain stream socket `<mdir>/daemon.sock` it
listens on (Section 3.3 of [DAEMON-NETWORK]), `<mdir>` the machine directory of Section 7.2.2 of
[DAEMON-FILES]; its **daemon record** is the file `<mdir>/daemon.json` (Section 7.6.2 of
[DAEMON-FILES]).

**3.2.7** A **stdio carrier** is an `ssh://` or `wsl` carrier: the standard input and output of
`hmz daemon connect --stdio` run on the far machine.

**3.2.8** A **named secret**, a **secret**, its **text**, its **identity**, its **PSK**, its
**signal key**, its **seeds** and its **rooms** are those of Section 16.4 of [CONCEPTS].

### 3.3. Routes

**3.3.1** A route MUST match `route` of the grammar of Section 16.2 of [CONCEPTS].

**3.3.2** A client MUST refuse a route that does not match the grammar with `<route> is not a
route.`, and MUST refuse a route whose carrier it does not offer with `<route> cannot be reached
from here.`

**3.3.3** The parameters of an `ssh://` route MUST be read after percent-decoding: `identity` the
identity file, `jump` the proxy jump, and each `option` one ssh option `<Keyword>=<value>`, in the
order given; a host that is the alias of a `Host` of the ssh configuration MUST be resolved by `ssh`
itself each time the route is opened.

**3.3.4** `port` MUST be a decimal number from 1 to 65535 and `host` MUST NOT be empty, in every
route that holds them; a route that breaks either MUST be refused as one the grammar does not
match.

**3.3.5** An `ssh://` route whose destination -- `<user>@<host>` after percent-decoding, or
`<host>` where it names no user -- starts with `-`, or holds a space, a tab, a carriage return, a
line feed or a NUL, MUST be refused with `<route> cannot be reached from here.`, so that `ssh` reads
no destination as an option or as more than one.

### 3.4. Carriers

**3.4.1** `unix:` MUST be a connection to the socket of the daemon of this machine (Section 3.7),
which the client starts where none runs (Section 3.2 of [DAEMON]); `unix:<path>` MUST be a
connection to the Unix stream socket at `<path>`, started nowhere.

**3.4.2** `ssh://…` MUST be the standard input and output of `hmz daemon connect --stdio` run on the
host the route names through `ssh` with the user, port, identity file, proxy jump and options it
names, after the hmz there is found and, where needed, installed as Section 4.4 of [DAEMON] states;
`ssh` MUST be run in batch mode, so that it asks for no password and accepts no unknown host key.

**3.4.3** `wsl[:<distro>]` MUST be the standard input and output of `wsl.exe [-d <distro>] --exec`
running `hmz daemon connect --stdio` in that distribution; without `<distro>` it MUST be the
default distribution.

**3.4.4** `tcp://<host>:<port>` MUST be a TCP connection to that host and port.

**3.4.5** `p2p` MUST be the data channel of a WebRTC connection between the client and the daemon
that holds the client's secret, signalled as Section 3.9 and Section 3.10 state.

**3.4.6** A client that opens a carrier MUST give up on it unless, within 30 seconds of starting it,
the carrier has opened, its security of Section 4, if any, is established and `session.hello`
(Section 5.5) over it is answered, and MUST then report `<route> did not open within 30 seconds.`;
a stdio carrier opens when its process starts and says nothing but the sync line (Section 3.4.8)
until it is spoken to, so that its 30 seconds are those of its handshake. The time the user is asked
whether to install hmz over an `ssh://` carrier (Section 4.4.7 of [DAEMON]) and the time hmz is
installed over it MUST NOT count, and the 30 seconds MUST start afresh once the user has answered
and once it is installed.

**3.4.7** A carrier MUST NOT be half-closed: a side that stops reading or writing it MUST close it
both ways, and whatever splices a carrier to another carrier or to standard streams --
`hmz daemon connect --stdio`, and every process that carries a carrier for a client -- MUST close
both once either direction ends.

**3.4.8** The **sync line** is `{"hmz":"stdio/1"}` followed by a line feed. `hmz daemon connect
--stdio` MUST write it to its standard output before any byte of the daemon's, and a stdio carrier
MUST be what its client reads after the first such line, every byte up to and including that line
being discarded: what a shell that `ssh` or WSL starts prints before the command runs. A client MUST
give up on a stdio carrier whose first 65 536 bytes hold no such line, with `No hmz stdio line came
within the first 65536 bytes.`

**3.4.9** `hmz daemon connect --stdio` MUST reach the daemon over the route its `--route` names,
and, where it names none, the socket of the daemon of its own machine as `unix:` does (Section
3.4.1), starting the daemon where none runs. Its byte stream MUST be that of the following table:

| Route it reaches | Standard input | Standard output |
| --- | --- | --- |
| none, or a trusted route | every byte the client sends, carried to the daemon unchanged and in order | the sync line, then every byte the daemon sends |
| an untrusted route | first one line holding the JSON object `{"secret": <text>}`, `<text>` the text of the daemon's secret, then every byte the client sends, carried inside TLS-PSK under that secret | the sync line once TLS-PSK is established, then every byte the daemon sends inside it |

It MUST end, closing both, once either side ends (Section 3.4.7); where the first line it reads for
an untrusted route is not such an object, or its `secret` is not the text of a secret (Section
16.4.3 of [CONCEPTS]), it MUST end with the refusal on its standard error and no byte on its
standard output.

**3.4.10** Over `ssh://` and `wsl`, the command run on the far machine MUST be the following, as the
one remote command of the `ssh` and as the words after `wsl.exe [-d <distro>] --exec` respectively:

```text
/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc <q> 3<&0 4>&1 </dev/null >&2'
```

where `<q>` is the shell-quoted `exec /bin/sh -c <r>`, and `<r>` the shell-quoted text that puts
`$HOME/.local/bin` in front of `PATH` and then runs `exec hmz daemon connect --stdio <&3 >&4 3<&-
4>&-`: the carrier reaches `hmz daemon connect --stdio` as descriptors 3 and 4, and what the login
shell's profile prints goes to standard error and reads nothing of the carrier.

### 3.5. Trust

**3.5.1** `unix:`, `ssh://` and `wsl` carriers MUST be trusted: the operating system, `ssh` or WSL
has already admitted the client as the daemon's user.

**3.5.2** `tcp://` and `p2p` carriers MUST be untrusted.

**3.5.3** Lines (Section 5.3) MUST be carried directly on a trusted carrier, and MUST be carried on
an untrusted carrier only inside the TLS-PSK of Section 4.3.

**3.5.4** A session over a trusted carrier MUST be admitted from its start, its device being
`local` (Section 4.2.2).

**3.5.5** A client MUST refuse to open an untrusted route of a daemon for which it holds no secret,
before it opens the carrier, with `<route> needs the secret of the daemon it reaches.`

### 3.6. Racing and reconnecting

**3.6.1** A client MUST open a route to a remote daemon when the client first needs that daemon or
the user asks to connect to it, and not before.

**3.6.2** A client that knows the routes of one daemon MUST start them in the order kept, each 250
milliseconds after the one before it started, or immediately where every route started before it
has failed.

**3.6.3** The client MUST keep the first session whose `session.hello` (Section 5.5) is answered,
and MUST close every other attempt.

**3.6.4** A client MUST read a daemon as unreachable once every route has failed, with the failure
of the last route to fail, and a daemon that has no route with `There is no route to try.`

**3.6.5** A session that drops or fails MUST be tried again after 1 second, the wait doubling after
each further failure up to at most 60 seconds, and starting again at 1 second once a session is up,
but where Section 4.4.9 of [DAEMON] states otherwise.

**3.6.6** A client that reconnects MUST attach again to every subscription it held, with `since`
(Section 5.8.4).

### 3.7. The daemon of this machine

**3.7.1** A client on this machine MUST read a daemon as present only where the daemon record
parses as a JSON object whose `pid` is an integer naming an existing process, and the socket
accepts a connection within 1 second.

**3.7.2** A client MUST count a process that exists but that it cannot signal as existing.

**3.7.3** A client MUST NOT read a daemon as present on the strength of the socket file alone.

**3.7.4** The daemon record MUST hold `pid`, the daemon's process id, and `protocol`, its protocol
version (Section 5.5.1), beside what Section 7.6.2 of [DAEMON-FILES] leaves unspecified.

**3.7.5** Where the daemon record's `protocol` is absent, is not text, or names another major
version than the client's, the client MUST NOT connect to the socket, MUST NOT start a daemon
beside it, and MUST refuse as Section 3.5.4 of [DAEMON] states.

**3.7.6** A client that starts the daemon MUST wait at most 10 seconds for it to come up, and MUST
report a failure the started process reports when it is reported, without waiting out
the 10 seconds.

**3.7.7** Where two clients start the daemon concurrently, exactly one daemon MUST come up, and both
clients MUST use it.

**3.7.8** Where the full path of the socket exceeds 100 bytes, a client MUST still connect to the
socket, and MUST have the current directory it had before once it has connected.

**3.7.9** A process on the machine MUST be able to connect to the socket only where the operating
system lets it open a file of mode `0600` owned by the user; the daemon MUST NOT check anything
further of a process connecting over it.

### 3.8. Scoped links

**3.8.1** A **scoped link** is the Unix-domain stream socket `<mdir>/ai-<hex>.sock` (Section 7.6.9 of [DAEMON-FILES]) on which the daemon admits the session of one Ai-chan conversation (Section 20 of
[DAEMON-AGENTS]); it is a listener of the daemon, reached as `unix:<path>`.

**3.8.2** The daemon MUST listen on the scoped link of a conversation before it starts the host of
that conversation, MUST name that socket to that host alone, in `HUMANIZE_AICHAN_LINK` (Section
4.3.1 of [DAEMON-ENVIRONMENT]), and MUST admit each session over it as one over a trusted carrier is
admitted (Section 3.5.4), holding it to the conversation's reach (Section 17 of [METHODS]).

**3.8.3** On a scoped link, a `session.hello` whose kind is not `ai-chan` MUST be refused 403,
`This link is Ai-chan's.`; over any other carrier, a `session.hello` whose kind is `ai-chan` MUST be
refused 403, `Only Ai-chan says hello as ai-chan.`

**3.8.4** A session over a scoped link MUST be served only the methods whose `x-hmz-reach` scope
(Section 17.2 of [METHODS]) the reach of its conversation reaches, and MUST be answered the lists of
Section 17.4 of [METHODS] cut to that reach.

**3.8.5** The daemon MUST stop listening on a scoped link, remove its socket, and close every
session over it, when the host of its conversation goes and when the daemon exits.

### 3.9. The p2p carrier

**3.9.1** A `p2p` carrier MUST be one WebRTC connection [RFC8831] in which the client is the offerer
and the daemon the answerer, signalled by the sealed signals of Section 3.9.4 over the media of
Section 3.10 alone; hmz MUST NOT run a signalling server of its own.

**3.9.2** The offer MUST open exactly one data channel, labelled `hmz`, ordered and reliable, whose
binary messages carry consecutive bytes of the carrier, each at most 16 384 bytes; a text message on
it MUST close it.

**3.9.3** Each description MUST carry every ICE [RFC8445] candidate its side gathered, gathering
being complete before the description is sealed, and a candidate MUST NOT be signalled apart from a
description.

**3.9.4** A **signal** MUST be the UTF-8 JSON object `{"v": 1, "type": <type>, "sdp": <sdp>}`,
`<type>` `offer` or `answer` and `<sdp>` the session description as text, with exactly those keys.
Its **sealed blob** MUST be a nonce of 12 random bytes followed by the ChaCha20-Poly1305 [RFC8439]
encryption of the signal under the signal key of the secret, with that nonce, its 16-byte tag
included, and as associated data the room's 20 bytes for an offer and the offer id's 16 bytes
(Section 3.9.6) for an answer.

**3.9.5** A blob that does not open under the signal key with the associated data of the room it
was read in, or of the offer it was read for, or that opens to anything but a signal of the type
expected there, MUST be dropped and answered with nothing.

**3.9.6** The **offer id** of an offer is the first 16 bytes of the SHA-256 [FIPS180-4] of its
sealed blob; its **text** is those bytes in lowercase hexadecimal.

**3.9.7** The **room text** of a room is its 20 bytes in lowercase hexadecimal. A client MUST put
its offer in the room of the hour its clock reads when it starts the route; a daemon with a `p2p`
listener open (Section 3.4 of [DAEMON-NETWORK]) MUST watch, for every named secret it holds, the
rooms of the hour its clock reads, of the hour before and of the hour after, on every medium of
Section 3.10.

**3.9.8** A client MUST put one sealed offer on every medium of Section 3.10 together, and MUST keep
the first blob, from any medium, that opens to an answer; it MUST then stop every medium, and MUST
stop them all also once the carrier is given up (Section 3.4.6).

**3.9.9** A daemon MUST answer each distinct sealed offer once, on the medium it first read it from,
and MUST drop the same blob read again from any medium for as long as it watches the room the blob
was read in.

**3.9.10** A medium none of whose providers can be reached MUST fail alone, and the carrier MUST
be given up only as Section 3.4.6 states.

**3.9.11** The STUN and TURN servers of each side MUST be those of the following table, and beside
them, on the daemon's side, those of the setting `ice_servers` (Section 5.9 of [DAEMON-SETTINGS]),
and on the client's side those its own document states; hmz MUST NOT serve STUN or TURN of its own:

| Built-in STUN server |
| --- |
| `stun:stun.l.google.com:19302` |
| `stun:stun1.l.google.com:19302` |
| `stun:stun.cloudflare.com:3478` |
| `stun:global.stun.twilio.com:3478` |

**3.9.12** A daemon MUST close a WebRTC connection whose data channel has not opened within 30
seconds of its answer, and MUST answer on a `p2p` carrier only where the optional dependency `p2p`
of hmz is installed.

### 3.10. Signalling media

**3.10.1** The **signalling media** MUST be exactly those of the following table, and the
**providers** of each exactly those its row names:

| Medium | Providers | Transport |
| --- | --- | --- |
| `mqtt` | `broker.emqx.io:8883`, `broker.hivemq.com:8883`, `test.mosquitto.org:8886`, `broker-cn.emqx.io:8883` | MQTT 3.1.1 [MQTT] over TLS |
| `mainline` | the BitTorrent Mainline DHT, entered through `router.bittorrent.com:6881`, `dht.transmissionbt.com:6881`, `router.utorrent.com:6881` and `dht.libtorrent.org:25401` | KRPC over UDP [BEP5], mutable items [BEP44] |
| `ipfs` | `https://delegated-ipfs.dev/routing/v1` | IPNS records [IPNS] over delegated routing [ROUTING-V1], HTTPS |
| `webtorrent` | `wss://tracker.openwebtorrent.com`, `wss://tracker.webtorrent.dev`, `wss://tracker.novage.com.ua`, `wss://tracker.peerweb.site` | the WebTorrent tracker protocol [WEBTORRENT] over WebSocket [RFC6455] |
| `nostr` | `wss://relay.damus.io`, `wss://nos.lol`, `wss://relay.primal.net`, `wss://nostr.mom`, `wss://relay.snort.social`, `wss://offchain.pub`, `wss://relay.nostr.net`, `wss://relay.nos.social`, `wss://relay.coinos.io` | Nostr [NIP-01] over WebSocket [RFC6455] |

**3.10.2** Each medium MUST place an offer and its answer as the following table states, `<room>`
being the room text, `<id>` the offer id's text, and every value carried being the sealed blob as
its bytes where the medium carries bytes and in base64 where it carries text:

| Medium | Offer | Answer |
| --- | --- | --- |
| `mqtt` | published, not retained, at QoS 1, to the topic `hmz/<room>` | published, not retained, at QoS 1, to the topic `hmz/<room>/<id>` |
| `mainline` | the mutable item of the key of the seed `dht`, salted with the room's 20 bytes | the mutable item of that key, salted with the offer id's 16 bytes |
| `ipfs` | the IPNS record of the key of the seed `ipns <room>` | the IPNS record of the key of the seed `ipns <id>` |
| `webtorrent` | an `announce` to the swarm whose `info_hash` is the room's 20 bytes, offering `{"type": "offer", "sdp": <blob>}` | the answer to that offer's `offer_id`, `{"type": "answer", "sdp": <blob>}` |
| `nostr` | an event of kind 29333 tagged `["t", "<room>"]` | an event of kind 29333 tagged `["t", "<room>"]` and `["e", <the offer event's id>]` |

**3.10.3** The key of a seed MUST be the Ed25519 [RFC8032] key whose private key is that seed for
`mainline` and `ipfs`, and the secp256k1 key whose secret key is that seed for `nostr`, the event
signed as [NIP-01] states with the key of the seed `nostr`.

**3.10.4** A `mainline` item MUST carry the Unix millisecond it was put as its `seq`, and a blob
whose bencoding exceeds the 1 000 bytes [BEP44] allows MUST NOT be put there, that offer or answer
then going by the other media alone.

**3.10.5** An `ipfs` record MUST carry the Unix millisecond it was made as its sequence, a validity
of 1 hour from then, and as its value `/ipfs/` followed by the CIDv1 [CID] of the blob in base32
whose codec is `raw` and whose multihash is `identity`; it MUST be put with an HTTP `PUT` and read
with an HTTP `GET` of `<provider>/ipns/<name>`, `<name>` the IPNS name of the key.

**3.10.6** A daemon MUST read the offers of each watched room on `mqtt`, `webtorrent` and `nostr` by
staying subscribed to them, and on `mainline` and `ipfs` by reading each room every 10 seconds; a
client MUST read its answer on `mqtt` and `nostr` by subscribing before it puts its offer, on
`webtorrent` by the tracker passing it, and on `mainline` and `ipfs` by reading every 2 seconds.

**3.10.7** The `peer_id` a side announces to a WebTorrent tracker MUST be 20 random bytes, and the
`offer_id` 20 random bytes for each offer; a daemon MUST announce each watched room again each time
the tracker's `interval` has passed since it last did.

## 4. Session Security

### 4.1. Scope

Section 4 specifies the TLS-PSK that secures an untrusted carrier and the named secrets it is
keyed by: how a daemon admits a session under one, and how a secret is made, rotated and revoked.
The methods `secrets.*` are specified in Section 11 of [METHODS].

### 4.2. Terminology

**4.2.1** A session is **admitted under** a named secret where its TLS-PSK handshake (Section 4.3)
completed under that secret.

**4.2.2** The **device** of a session is the name of the secret it is admitted under, and `local`
for a session over a trusted carrier.

### 4.3. TLS-PSK

**4.3.1** On an untrusted carrier the client MUST open TLS-PSK (Section 16.5 of [CONCEPTS]) as the
TLS client, offering the identity and the PSK of the secret it holds for that daemon alone, and the
daemon MUST answer as the TLS server; neither MUST accept another version, cipher suite, key
exchange mode or ALPN protocol than TLS-PSK names, nor present or accept a certificate.

**4.3.2** The daemon MUST complete a handshake only under the named secret whose identity the client
offers, and MUST refuse it where it holds no such secret; it MUST read nothing on an untrusted
carrier but the handshake before the handshake completes.

**4.3.3** A client whose handshake is refused or fails MUST close the carrier, having sent no line,
and MUST report `<name> did not accept this secret.`, `<name>` being the client's name for the
daemon (Section 4.2 of [DAEMON]), or the route where whatever opens TLS-PSK is given no name.

**4.3.4** A session admitted under a named secret MUST be served as a session over a trusted carrier
is, but for Section 4.4.3.

### 4.4. Named secrets

**4.4.1** A daemon MUST keep its named secrets, each with the moment it was made and the moment a
session was last admitted under it, in a file readable and writable by the user alone, as
[DAEMON-FILES] states, and MUST hold any number of them,
none included; holding none, it admits no session over an untrusted carrier.

**4.4.2** A secret MUST be made only by `secrets.generate`, replaced by a new one under the same
name only by `secrets.rotate`, and removed only by `secrets.revoke` (Section 11 of [METHODS]).

**4.4.3** `secrets.list`, `secrets.generate`, `secrets.rotate` and `secrets.revoke` MUST be served
only over a trusted carrier, and MUST be refused over every other session with 403, `Secrets are
managed over a trusted route.`

**4.4.4** The text of a secret MUST leave the daemon only in the answer to the `secrets.generate` or
`secrets.rotate` that made it; no other answer, no notice and no log MUST hold it.

**4.4.5** `secrets.rotate` and `secrets.revoke` MUST answer the call, and MUST then close every
session of the daemon admitted under the secret they replace or remove, without waiting on any of
them; every other session, one admitted under the rotated secret's new one included, MUST stay
open.

**4.4.6** A client MUST NOT put the text of a secret on a command line, and MUST send it only as
the first line of `hmz daemon connect --stdio` (Section 3.4.9) and as the document of that client
states; TLS-PSK carries no part of it but its identity (Section 16.5 of [CONCEPTS]).

## 5. Lines and RPC

### 5.1. Scope

Section 5 specifies the lines carried over a session, the JSON-RPC 2.0 messages they carry, the
handshake and its version rule, the errors, idempotent writes, subscriptions, file transfer in
chunks, the limits a session is held to, and the OpenRPC document that lists every method. What
each method does, and the messages an epic subscription carries, are specified in [METHODS].

### 5.2. Terminology

**5.2.1** A **line** is one message carried over a session, as Section 5.3 defines it.

**5.2.2** A **call** is a JSON-RPC request that carries `id`; a **notification** is one without.

**5.2.3** A **write** is a method whose parameters in [OPENRPC] include `idem`.

**5.2.4** A **subscription** is a stream of notifications the daemon sends a session under a `sub`
named by the call that opened it.

**5.2.5** A **handle** is a text naming one file a session reads or writes in chunks.

### 5.3. Lines

**5.3.1** Every byte a session carries after its L1, if any, and on a stdio carrier after the sync
line (Section 3.4.8), MUST belong to a line: one JSON object [RFC8259] in UTF-8 followed by a line
feed (0x0A), the object holding no line feed of its own.

**5.3.2** A reader MUST accept a line of up to 33 554 432 bytes (32 MiB) before its line feed, and
MUST close the session on a longer one.

**5.3.3** A writer MUST encode each object with no white space between its tokens, without
escaping non-ASCII characters, and MUST encode every value that is not JSON-native as its text.

**5.3.4** A reader MUST hand out each whole line exactly once, in the order received.

**5.3.5** A line that is not JSON, or holds `NaN`, `Infinity` or `-Infinity`, MUST be answered as
Section 5.6.2 states for -32700.

### 5.4. JSON-RPC

**5.4.1** Every line MUST carry one JSON-RPC 2.0 request, notification or response [JSONRPC]; a
batch MUST be answered with the error -32600, `Send one request a line.`, and `id` `null`. A line
that is JSON but neither a batch nor a request, notification or response of JSON-RPC 2.0 MUST be
answered with -32600, `That is not a JSON-RPC 2.0 request.`, its `id` that of the call where it is a
call whose `id` is a text or an integer, and `null` otherwise; a notification whose `method` is not
a text or whose `params` is not an object, and a response that answers no call of the session still
unanswered, MUST be dropped.

**5.4.2** A client MUST send calls and the notification `session.cancel`; the daemon MUST send
responses and notifications, and MUST NOT send a call; a call a client is sent MUST be answered
with -32601.

**5.4.3** Every call MUST carry `id`, a text or an integer not in use by another call of the session
still unanswered, and `params` as an object, or none for no parameters; a call whose `id` is that of
such a call MUST be refused with -32600, `That id is in use by another call.`, and `id` `null`, so
that the refusal answers neither call.

**5.4.4** The daemon MUST answer every call exactly once on the session it came in on, and MAY
answer calls in another order than they were made, but for Section 5.4.5.

**5.4.5** The daemon MUST carry out the calls of one session that name one subscription in the order
sent, except `epic.aside` and the calls to an environment (Section 20 of [METHODS]), which MUST be
carried out apart so that no other call waits on them.

**5.4.6** A call of one session MUST NOT delay the calls or notifications of another.

**5.4.7** `session.cancel` with `id` MUST ask the daemon to give up a call of that session; the
daemon MAY carry it on, and MUST answer a call it gives up with the error -32800. Every call still
being carried out when its session closes MUST be read as cancelled.

**5.4.8** A client MUST ignore a notification whose method it does not know, and a field of a result
or of a notification it does not know.

### 5.5. `session.hello` and versions

**5.5.1** The protocol version this document defines MUST be `4.0.0`, a version of [SEMVER].

**5.5.2** The first call of a session MUST be `session.hello`; any other first call MUST be refused
with -32600, `A client says session.hello first.`, and `session.hello` called again with -32600,
`This session has already said hello.`

**5.5.3** `session.hello` MUST take `protocol`, the client's protocol version, and `client`, `{name,
kind}`: `name` the user's name for the client (Section 5.1.5 of [METHODS]) and `kind` one of `tui`,
`web`, `desktop`, `cli`, `sdk`, `bridge` and `ai-chan`, the last only as Section 3.8.3 permits;
`bridge` is a process that carries the sessions of a web page to a daemon. A `protocol` that is not
a version of [SEMVER] MUST be refused with -32602, `session.hello takes protocol as a version.`

**5.5.4** `session.hello` MUST be answered with `version` (the daemon's hmz version), `protocol`
(the daemon's protocol version), `machine` (the daemon's host name up to its first `.`), `wsl` (the
WSL distribution it runs in, as `WSL_DISTRO_NAME` names it, or `null`), `newer` (a newer release of
hmz, as Section 10 of [DAEMON] defines it, or `""`) and `device` (the session's device, Section
4.2.2).

**5.5.5** The daemon MUST accept a client whose protocol has its own major version and a minor
version no greater than its own, and MUST refuse every other with 426, its `data` holding the
daemon's `protocol`.

**5.5.6** The message of that refusal MUST be ``held for frontends by a newer Humanize; `hmz` of it
reads it`` where the client's protocol is older than the daemon's, and `the runs on this machine are
held by an older Humanize (pid <pid>); stop it with that version` where it is newer.

**5.5.7** A client refused with 426 MUST NOT call anything more on that session, MUST NOT start a
daemon beside the one that refused, and MUST report the refusal's message.

**5.5.8** The daemon MUST write its protocol version in its daemon record (Section 3.7.4), and a
host MUST send it in `welcome` (Section 7.1.3 of [METHODS]).

### 5.6. Errors

**5.6.1** An error MUST carry `code`, `message` -- one sentence saying why, in the words this
protocol gives -- and, where a method states further fields, `data`, an object holding them.

**5.6.2** The codes MUST be those of the following table.

| Code | Meaning |
| --- | --- |
| -32700 | The line does not hold JSON: `Send JSON.` |
| -32600 | Not a JSON-RPC 2.0 request, a batch, or a call before `session.hello` |
| -32601 | No such method: `There is no method <method>.` |
| -32602 | Parameters not as [OPENRPC] states (Section 5.6.3) |
| -32603 | A failure the method does not anticipate: `Something went wrong here: <why>` |
| -32800 | The call was given up: `The call was cancelled.` |
| 400 | A value the method refuses |
| 403 | Refused to this session: secrets managed off a trusted carrier (Section 4.4.3), or out of a session's reach (Section 17 of [METHODS]) |
| 404 | What the call names does not exist |
| 409 | Refused in the state things are in, a host's refusal included |
| 410 | No such subscription: `There is no subscription <sub>.` |
| 413 | More than a call or an answer here can carry |
| 426 | Another protocol version (Section 5.5.5) |
| 502 | A program or service the daemon asked did not answer |
| 503 | What the call needs cannot be reached now |

**5.6.3** Parameters MUST be refused -32602 with `<method> takes no <names>.` for a parameter the
method does not take, `<method> takes <name> as <type>.` for one of another type, and `<method>
needs <name>.` for a required one absent.

**5.6.4** A host's refusal (Section 5.2 of [METHODS]) MUST be answered 409 with the host's `why` as
the message.

**5.6.5** An unanticipated failure MUST be written with its traceback to `daemon.log` (Section 7.6.5 of [DAEMON-FILES]), not into the answer.

### 5.7. Idempotency

**5.7.1** A write MAY carry `idem`, a text of 1 to 64 characters the client chooses afresh for each
write it means once.

**5.7.2** The daemon MUST keep, per device (Section 4.2.2), the answer of each write that carried
`idem`, for 600 seconds, and at most the latest 1 024 of them.

**5.7.3** A write whose `idem` the daemon keeps for the same method MUST be answered with the answer
kept, result or error, without being carried out again; one whose first call is still being carried
out MUST be answered once that call is answered.

**5.7.4** A write whose `idem` the daemon keeps for another method MUST be refused 409, `That idem
key was used for another method.`

### 5.8. Subscriptions

**5.8.1** `epic.attach` and `notices.subscribe` MUST each open a subscription and answer with its
`sub`, a text unique within the session.

**5.8.2** The daemon MUST send each message of an epic subscription as the notification `epic.event`
`{sub, message}`, `message` a message of Section 7 of [METHODS], and each notice of a notices
subscription as `notices.event` `{sub, notice}`, in the order they happen.

**5.8.3** A subscription MUST end with `epic.detach` or `notices.unsubscribe`, when an epic
subscription is sent `gone`, and when its session closes; a call naming a `sub` that is not open on
the session MUST be refused 410.

**5.8.4** `epic.attach` with `since` `{epoch, seq}` MUST send, in place of the whole history, the
history records after `seq`, where `epoch` is the host's current `epoch` (Section 7.1.3 of
[METHODS]) and every record after `seq` is still kept; otherwise it MUST send every record kept, as
`replay` `true` does.

**5.8.5** `notices.subscribe` with `after` MUST send every notice kept after that id before any new
one.

### 5.9. Files

**5.9.1** A read handle MUST be made by a method that answers one (`runs.bundle`, Section 13.4 of
[METHODS]); a write handle MUST be made by `files.create` `{name, size}`, `name` the file's name and
`size` its length in bytes, at most 2 147 483 648.

**5.9.2** `files.read` `{handle, offset, length}` MUST answer `data`, the base64 of the bytes of the
file from `offset`, at most `length` and at most 1 048 576 of them, and `eof`, whether they reach
its end.

**5.9.3** `files.write` `{handle, offset, data}` MUST append the base64-decoded `data`, at most
1 048 576 bytes, where `offset` is the length written so far, and answer `size`, the length written;
another `offset` MUST be refused 409, `Write at <size>.`, and bytes past the `size` declared 413.

**5.9.4** A handle MUST belong to the session that made it, MUST end with that session, with
`files.close` `{handle}`, after 600 seconds unused, or once the method it was given to has taken it,
and MUST then be removed from this machine with what it held.

**5.9.5** A handle that is not open on the session MUST be refused 404, `There is no file
<handle>.`

### 5.10. Limits and backpressure

**5.10.1** The daemon MUST NOT wait on a session that does not read: it MUST keep one queue of the
lines it sends each session, responses and notifications alike, in the order sent, and where more
than 64 MiB wait in it, it MUST drop the notifications among them, keeping every response, and MUST
end every epic subscription of the session with `gone` `too far behind; attach again` and every
notices subscription with `notices.event` `{sub, gone: "too far behind; subscribe again"}`, sent
after the line in progress.

**5.10.2** A result or notification whose line would exceed Section 5.3.2 MUST NOT be sent: a
result MUST be replaced by the error 413, `That is more than an answer here may carry.`, and a
notification MUST be dropped and written to `daemon.log`.

**5.10.3** A call whose line exceeds Section 5.3.2 MUST close the session; a client MUST NOT send
one, and MUST instead refuse it itself, sending nothing, with 413, `That is more than a call here
may carry.`

### 5.11. The OpenRPC document

**5.11.1** [OPENRPC], the file `openrpc.json` beside this document, MUST be an OpenRPC 1.3 document
[OPENRPC-SPEC] listing every method the daemon serves, each with `paramStructure` `by-name`, the
JSON Schema of each parameter and of its result, and the errors it answers; a method it does not
list MUST NOT be served. It is normative.

**5.11.2** OpenRPC has no object for a notification the server sends; [OPENRPC] MUST list each under
the extension `x-notifications` of its root, an array of objects holding `name`, `summary` and
`params` as a method object holds them, and no `result`: `epic.event` and `notices.event`. A
notification the client sends, `session.cancel`, MUST be listed among the methods with the
extension `x-notification` `true`, and no `result` and no `errors`, since it is never answered.

**5.11.3** Every method but `session.cancel` MUST list, beside its own errors, -32600, -32602,
-32603, -32800 and 413.

**5.11.4** `rpc.discover` MUST answer [OPENRPC] as the daemon serves it, its `info.version` the
daemon's protocol version.

**5.11.5** Where [OPENRPC] and a document of the protocol disagree on a method's parameters or
result, the document of the protocol MUST state the intended behaviour.

**5.11.6** Every method of [OPENRPC] MUST carry the extensions `x-hmz-reach` and `x-hmz-writes`, as
Section 17.2 of [METHODS] defines them.

**5.11.7** A parameter or a member of a result that [OPENRPC] marks `deprecated` is one no document
of the protocol states: a client MUST NOT send it and MUST NOT read it, and a daemon MAY take it
and MAY answer it.

## 6. What the Wire Shows

**6.1** Over `tcp://` routes, and on the `tcp` listeners of Section 3.4 of [DAEMON-NETWORK], the
bytes between a client and a daemon MUST be the TLS-PSK of Section 4.3 carrying the lines of Section
5.3: a third party sees the identity of the secret, which is the same for every session under that
secret, the ALPN protocol `hmz`, and the length and timing of what is sent.

**6.2** Over a `p2p` route, each provider of Section 3.10 and whoever reads what it carries sees the
room, which changes each hour, the offer id, the keys of the seeds of Section 3.10.3, the length and
timing of each sealed blob, and the address the provider is reached from; it sees nothing of the
descriptions, which the blob seals. Each STUN or TURN server sees the addresses of the side that asks
it. The data channel is DTLS and SCTP [RFC8831] between the two ends, carrying TLS-PSK, which carries
the lines of Section 5.3.

**6.3** Over `unix:` and `wsl`, the bytes MUST NOT leave the machine; over `ssh://` they are inside
ssh's own encryption.

## 7. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Trusted carriers.** A Unix socket, `ssh` and WSL already admit the client as the daemon's user,
  so lines go directly over them (Section 3.5.1 and Section 3.5.3). Every other carrier carries lines
  only inside TLS-PSK (Section 3.5.2 and Section 3.5.3).
- **The socket.** Only the user of the machine reaches the daemon's socket, by its file mode
  (Section 3.7.9); a client reads a daemon as present only where the daemon record names an
  existing process and the socket answers, never on the strength of the socket file alone
  (Section 3.7.1 and Section 3.7.3).
- **Named secrets.** A TLS-PSK handshake completes only where both sides hold the same secret, so
  each side knows the other is the one the secret was given to; no certificate, name or authority is
  trusted (Section 4.3 and Section 16.5 of [CONCEPTS]). A secret holds 160 random bits, and the
  (EC)DHE of `psk_dhe_ke` keeps a session's keys from being found from the secret afterwards.
  Whoever holds the text of a secret is the daemon's user over every untrusted route, as a client
  over the socket is; giving a secret is equivalent to giving the daemon's user's account on that
  machine.
- **Managing secrets.** Secrets are made, rotated and revoked over a trusted carrier alone (Section
  4.4.3); a session admitted under a secret cannot make another. The text of a secret leaves the
  daemon once (Section 4.4.4) and is never on a command line (Section 4.4.6).
- **Revocation.** Rotating or revoking a secret closes the live sessions admitted under it without
  waiting on them (Section 4.4.5).
- **Scoped links.** A session over the scoped link of an Ai-chan conversation is admitted as one
  over a trusted carrier, but is held to that conversation's reach and is not whole; no other
  session can say it is Ai-chan, and hers cannot say it is another (Section 3.8).
- **Signalling.** The media of Section 3.10 are public services hmz does not run, and are not
  trusted: they carry sealed blobs that disclose no description (Section 3.9.4 and Section 6.2), and
  a signal is bound to its room or to its offer (Section 3.9.4), so that one replayed elsewhere
  does not open, and a forged one at most opens a data channel in which TLS-PSK then fails (Section
  4.3.2). Whoever holds the secret can also read the signals of that daemon. A provider can withhold
  a signal; racing every medium together (Section 3.9.8) is what keeps one provider from stopping a
  `p2p` carrier.
- **Limits.** Lines, chunks and queued notifications are bounded (Section 5.3.2, Section 5.9 and
  Section 5.10.1), so that one peer cannot hold up the daemon or another session (Section 5.4.6).

## 8. References

### 8.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RFC8032]** Josefsson, S. and I. Liusvaara, "Edwards-Curve Digital Signature Algorithm
  (EdDSA)", RFC 8032, January 2017, <https://www.rfc-editor.org/info/rfc8032>.
- **[RFC8439]** Nir, Y. and A. Langley, "ChaCha20 and Poly1305 for IETF Protocols", RFC 8439, June
  2018, <https://www.rfc-editor.org/info/rfc8439>.
- **[RFC8259]** Bray, T., Ed., "The JavaScript Object Notation (JSON) Data Interchange Format", STD
  90, RFC 8259, December 2017, <https://www.rfc-editor.org/info/rfc8259>.
- **[RFC8445]** Keranen, A., Holmberg, C., and J. Rosenberg, "Interactive Connectivity
  Establishment (ICE): A Protocol for Network Address Translator (NAT) Traversal", RFC 8445, July
  2018, <https://www.rfc-editor.org/info/rfc8445>.
- **[RFC8446]** Rescorla, E., "The Transport Layer Security (TLS) Protocol Version 1.3", RFC 8446,
  August 2018, <https://www.rfc-editor.org/info/rfc8446>.
- **[RFC8831]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channels", RFC 8831, January
  2021, <https://www.rfc-editor.org/info/rfc8831>.
- **[FIPS180-4]** National Institute of Standards and Technology, "Secure Hash Standard (SHS)",
  FIPS 180-4, August 2015, <https://doi.org/10.6028/NIST.FIPS.180-4>.
- **[MQTT]** OASIS, "MQTT Version 3.1.1", OASIS Standard, October 2014,
  <https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/mqtt-v3.1.1.html>.
- **[BEP5]** Loewenstern, A. and A. Norberg, "DHT Protocol", BitTorrent Enhancement Proposal 5,
  <https://www.bittorrent.org/beps/bep_0005.html>.
- **[BEP44]** Norberg, A. and S. Siloti, "Storing arbitrary data in the DHT", BitTorrent
  Enhancement Proposal 44, <https://www.bittorrent.org/beps/bep_0044.html>.
- **[IPNS]** IPFS, "IPNS Record and Protocol", <https://specs.ipfs.tech/ipns/ipns-record/>.
- **[ROUTING-V1]** IPFS, "Delegated Routing V1 HTTP API",
  <https://specs.ipfs.tech/routing/http-routing-v1/>.
- **[CID]** Multiformats, "CID (Content IDentifier) Specification",
  <https://github.com/multiformats/cid>.
- **[WEBTORRENT]** WebTorrent, "bittorrent-tracker: WebSocket tracker protocol",
  <https://github.com/webtorrent/bittorrent-tracker>.
- **[NIP-01]** Nostr, "NIP-01: Basic protocol flow description",
  <https://github.com/nostr-protocol/nips/blob/master/01.md>.
- **[JSONRPC]** JSON-RPC Working Group, "JSON-RPC 2.0 Specification", January 2013,
  <https://www.jsonrpc.org/specification>.
- **[SEMVER]** Preston-Werner, T., "Semantic Versioning 2.0.0",
  <https://semver.org/spec/v2.0.0.html>.
- **[OPENRPC-SPEC]** OpenRPC, "OpenRPC Specification 1.3.2", <https://spec.open-rpc.org/>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[OPENRPC]** "The Humanize Protocol: OpenRPC Document", [`openrpc.json`](openrpc.json).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`methods.md`](methods.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`network.md`](network.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`settings.md`](settings.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`agents.md`](agents.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`environment.md`](environment.md).
