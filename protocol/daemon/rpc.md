# The Humanize Protocol: Daemon RPC

## Abstract

This document specifies how a client reaches a daemon: the carriers that join them, the routes
that name a carrier, the device identities, mutual TLS, pairing and WebRTC that secure a carrier
that is not trusted, the frames carried over a carrier, and the JSON-RPC 2.0 session whose methods
[OPENRPC] lists and [METHODS] specifies.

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
- [4. Session Security](#4-session-security)
  - [4.1. Scope](#41-scope)
  - [4.2. Terminology](#42-terminology)
  - [4.3. Device identity](#43-device-identity)
  - [4.4. Mutual TLS](#44-mutual-tls)
  - [4.5. Pairing](#45-pairing)
  - [4.6. Paired devices and revocation](#46-paired-devices-and-revocation)
  - [4.7. WebRTC](#47-webrtc)
- [5. Frames and RPC](#5-frames-and-rpc)
  - [5.1. Scope](#51-scope)
  - [5.2. Terminology](#52-terminology)
  - [5.3. Frames](#53-frames)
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

- L0, a carrier: any byte pipe between the client and the daemon (Section 3).
- L1, security, on a carrier that is not trusted alone: mutual TLS between pinned device
  certificates, or, from a browser, WebRTC with pinned DTLS fingerprints (Section 4).
- L2, frames: a length followed by one JSON object (Section 5.3).
- L3, a JSON-RPC 2.0 session whose methods [OPENRPC] lists and [METHODS] specifies (Section 5.4).

The following are out of scope of this document and are specified where cited:

- What each method does, and the messages an epic subscription carries: [METHODS].
- The relay a `relay:` or `webrtc:` route goes through, as its peers see it: [RELAY].
- The files the device identity, the paired devices and the daemon's socket are kept in, and the
  settings `listen`, `ice_servers` and `easytier`: [DAEMON-FILES] and [DAEMON-SETTINGS].
- The listeners a daemon opens, as the machine sees them: [DAEMON-NETWORK].
- Where a client keeps the routes of each daemon, and the command lines that pair, revoke and run
  `hmz daemon connect --stdio`: the documents of each client.

This document is organised as follows:

- Section 3: Carriers and Routes.
- Section 4: Session Security.
- Section 5: Frames and RPC.
- Section 6: What the Wire Shows.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** A **client** is a process that speaks to a daemon over a session: an interface of hmz, a
program using the software development kit, `hmz daemon connect --stdio` relaying for one, a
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
client finds the daemon of its own machine, and the scoped links of Ai-chan conversations.

Installing hmz on the machine of a `stdio:ssh` route is out of scope: Section 4.4 of
[DAEMON].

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

### 3.3. Routes

**3.3.1** A route MUST match `route` of the grammar of Section 16.2 of [CONCEPTS].

**3.3.2** A client MUST refuse a route that does not match the grammar with `<route> is not a
route.`, and MUST refuse a route whose carrier it does not offer with `<route> cannot be reached
from here.`

**3.3.3** The parameters of a `stdio:ssh` route MUST be read after percent-decoding: `identity` the
identity file, `jump` the proxy jump, and each `option` one ssh option `<Keyword>=<value>`, in the
order given; a host that is the alias of a `Host` of the ssh configuration MUST be resolved by `ssh`
itself each time the route is opened.

**3.3.4** `port` MUST be a decimal number from 1 to 65535 and `host` MUST NOT be empty, in every
route that holds them; a route that breaks either MUST be refused as one the grammar does not
match.

**3.3.5** A `stdio:ssh` route whose destination -- `<user>@<host>` after percent-decoding, or
`<host>` where it names no user -- starts with `-`, or holds a space, a tab, a carriage return, a
line feed or a NUL, MUST be refused with `<route> cannot be reached from here.`, so that `ssh` reads
no destination as an option or as more than one.

### 3.4. Carriers

**3.4.1** `unix:` MUST be a connection to the socket of the daemon of this machine (Section 3.7),
which the client starts where none runs (Section 3.2 of [DAEMON]); `unix:<path>` MUST be a
connection to the Unix stream socket at `<path>`, started nowhere.

**3.4.2** `stdio:local` MUST be the standard input and output of `hmz daemon connect --stdio`,
started on this machine with the hmz a login shell finds (Section 3.2.5), `$HOME/.local/bin` added
behind that `PATH` where it lacks it.

**3.4.3** `stdio:ssh://…` MUST be the standard input and output of `hmz daemon connect --stdio` run
on the host the route names through `ssh` with the user, port, identity file, proxy jump and options
it names, after the hmz there is found and, where needed, installed as Section 4.4 of [DAEMON]
states; `ssh` MUST be run in batch mode, so that it asks for no password and accepts no unknown host
key. The command MUST be run by the shell `ssh` starts there, which MAY run it through a login
shell, with `$HOME/.local/bin` put in front of `PATH`.

**3.4.4** `stdio:wsl[:<distro>]` MUST be the standard input and output of `wsl.exe [-d <distro>]
--exec`, running `"$SHELL" -lc` there as Section 3.2.5 states, which runs `hmz daemon connect
--stdio` with `$HOME/.local/bin` put in front of `PATH`; without `<distro>` it MUST be the default
distribution.

**3.4.5** `tcp://<host>:<port>` MUST be a TCP connection to that host and port.

**3.4.6** `ws://…` and `wss://…` MUST be a WebSocket [RFC6455] opened on that URL, whose binary
messages carry consecutive bytes of the carrier, each at most 1 048 576 bytes; a text message on it
MUST close it.

**3.4.7** `easytier:<name>` MUST be a TCP connection, through a port of this machine's loopback, to
the daemon port of the EasyTier network the EasyTier entry `<name>` of the dialing side names,
joined as Section 4.6 of [DAEMON] states.

**3.4.8** `relay:<url>` MUST be the byte splice of a native join through the relay at `<url>`
([RELAY]), and `webrtc:<url>` the data channel of a WebRTC connection signalled through the relay
at `<url>` (Section 4.7).

**3.4.9** A client that opens a carrier MUST give up on it unless, within 30 seconds of starting it,
the carrier has opened, its security of Section 4, if any, is established and `session.hello`
(Section 5.5) over it is answered, and MUST then report `<route> did not open within 30 seconds.`;
a `stdio:` carrier opens when its process starts and says nothing but the line of Section
3.4.11 until it is spoken to, so that its 30 seconds are those of its handshake. The time the user
is asked whether to install hmz over a `stdio:ssh` carrier (Section 4.4.7 of [DAEMON]) and the
time hmz is installed over it MUST NOT count, and the 30 seconds MUST start afresh once the user has
answered and once it is installed.

**3.4.10** A carrier MUST NOT be half-closed: a side that stops reading or writing it MUST close it
both ways, and whatever splices a carrier to another carrier or to standard streams --
`hmz daemon connect --stdio`, the relay ([RELAY]), and every process that carries a carrier for a
client -- MUST close both once either direction ends.

**3.4.11** `hmz daemon connect --stdio` MUST write `hmz-stdio/1` and a line feed to its standard
output before any byte of the daemon's, and a `stdio:` carrier MUST be what its client reads after
the first such line, every byte up to and including that line being discarded: what a shell that
`ssh` or WSL starts prints before the command runs. A client MUST give up on a `stdio:` carrier
whose first 65 536 bytes hold no such line, with `No hmz-stdio/1 line came within the first 65536
bytes.`

**3.4.12** The byte stream of `hmz daemon connect --stdio` MUST be: on its standard output, the line
of Section 3.4.11 followed by every byte the daemon's socket sends; on its standard input, every
byte the client sends, carried to the daemon's socket unchanged and in order. It MUST reach the
socket of the daemon of its own machine as `unix:` does (Section 3.4.1), starting the daemon where
none runs, and MUST end, closing both, once either side ends (Section 3.4.10).

**3.4.13** For `stdio:local`, a client MUST run:

```text
/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc <q> 3<&0 4>&1 </dev/null >&2'
```

where `<q>` is the shell-quoted `exec /bin/sh -c <r>`, and `<r>` the shell-quoted text that adds
`$HOME/.local/bin` behind `PATH` where `PATH` lacks it and then runs `exec hmz daemon connect
--stdio <&3 >&4 3<&- 4>&-`: the carrier reaches `hmz daemon connect --stdio` as descriptors 3 and 4,
and what the login shell's profile prints goes to standard error and reads nothing of the carrier.

**3.4.14** For `stdio:ssh` and `stdio:wsl`, the command run on the far machine MUST be that of
Section 3.4.13, but that `<r>` puts `$HOME/.local/bin` in front of `PATH`; over `stdio:ssh` it MUST
be the one remote command of the `ssh`, and over `stdio:wsl` the words after `wsl.exe [-d <distro>]
--exec`.

### 3.5. Trust

**3.5.1** `unix:`, `stdio:local`, `stdio:ssh` and `stdio:wsl` carriers MUST be trusted: the
operating system, `ssh` or WSL has already admitted the client as the daemon's user.

**3.5.2** `tcp`, `ws`, `wss`, `easytier`, `relay` and `webrtc` carriers MUST be untrusted.

**3.5.3** Frames (Section 5.3) MUST be carried directly on a trusted carrier, and MUST be carried on
an untrusted carrier only inside the mutual TLS of Section 4.4, or, for `webrtc`, inside the data
channel of Section 4.7.

**3.5.4** A session over a trusted carrier MUST be paired from its start, as the device `local`.

**3.5.5** `wss` and the TLS a user puts in front of a relay MUST NOT make a carrier trusted.

**3.5.6** A client MUST refuse to open an untrusted route of a daemon whose id it does not pin,
before it opens the carrier, with `<route> needs the id of the daemon it reaches.`

### 3.6. Racing and reconnecting

**3.6.1** A client MUST open a route to a remote daemon when the client first needs that daemon or
the user asks to connect to it, and not before.

**3.6.2** A client that knows the routes of one daemon MUST start them in the order kept, each 250
milliseconds after the one before it started, or immediately where every route started before it
has failed.

**3.6.3** The client MUST keep the first session whose `session.hello` (Section 5.5) is answered
with a result whose `daemon_id` is the one the client pins, and MUST close every other attempt.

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

## 4. Session Security

### 4.1. Scope

Section 4 specifies the identity of a device, the mutual TLS that secures an untrusted native
carrier, how a client is paired with a daemon, how a pairing is revoked, and how a browser secures
a WebRTC carrier. The methods `pair.*` and `devices.*` are specified in Section 11 of [METHODS].

### 4.2. Terminology

**4.2.1** A **device** is one machine's installation of hmz, one desktop application, or one
browser profile, as a party to sessions.

**4.2.2** A **device certificate** is the self-signed X.509 certificate [RFC5280] of a native device
(Section 4.3).

**4.2.3** The **SPKI fingerprint** of a certificate is the SHA-256 of the DER encoding of its
`SubjectPublicKeyInfo`, written in base32 (52 characters).

**4.2.4** The **daemon id** of a daemon is the SPKI fingerprint of the device certificate of its
machine.

**4.2.5** The **device fingerprint** of a client is the SPKI fingerprint of its device certificate,
or, for a browser over WebRTC, `dtls:` followed by the SHA-256 of the DER encoding of its DTLS
certificate in base32.

**4.2.6** A **pairing code** is the text of Section 16.4 of [CONCEPTS] that admits one device to a
daemon once.

**4.2.7** A session is **paired** where its client's device fingerprint is among the daemon's paired
devices, or its carrier is trusted, and **unpaired** otherwise.

### 4.3. Device identity

**4.3.1** Each native device MUST hold one key pair on the curve P-256 [FIPS186-5] and one device
certificate for it, made the first time hmz needs either and kept as Section 4.14 of [DAEMON-FILES]
states.

**4.3.2** A device certificate MUST be X.509 version 3, self-signed with ECDSA and SHA-256, with a
serial number of 16 random bytes, the subject and issuer common name `hmz <host>` (`<host>` this
machine's host name up to its first `.`, cut to its first 60 characters, so that the common name
is at most the 64 characters X.509 allows), a `notBefore` of the moment it was made and a `notAfter`
of `99991231235959Z`.

**4.3.3** The daemon of a machine and every client on that machine MUST use that machine's one
device certificate; its daemon id is therefore also that machine's device fingerprint as a client.

**4.3.4** A device MUST NOT reveal its private key, MUST NOT put it on a command line, and MUST NOT
make a new key pair while it holds one.

**4.3.5** A desktop application MUST hold a device certificate of its own, made and kept as
Section 4.3.1 to Section 4.3.4 state, and a browser MUST hold a persistent DTLS certificate of its
own (Section 4.7.2).

### 4.4. Mutual TLS

**4.4.1** On an untrusted native carrier the client MUST open TLS 1.3 [RFC8446] as the TLS client
and the daemon MUST answer as the TLS server; neither MUST accept another version of TLS.

**4.4.2** Each side MUST present its device certificate, and the daemon MUST request the client's.

**4.4.3** Each side MUST NOT refuse a certificate for its chain, its names or its validity period,
and MUST instead check the other's certificate as Section 4.4.4 and Section 4.4.5 state.

**4.4.4** The client MUST close the carrier, sending no frame, where the SPKI fingerprint of the
daemon's certificate is not the daemon id it pins, and MUST report `<name> is not the daemon it was
paired with.`, `<name>` being the client's name for the daemon (Section 4.2 of [DAEMON]), or
the route where whatever opens TLS is given no name.

**4.4.5** The daemon MUST admit every client certificate whose self-signature verifies under the
public key that certificate holds, and MUST read the session as paired or unpaired by the client's
SPKI fingerprint.

**4.4.6** Both sides MUST offer the ALPN [RFC7301] protocol `hmz`, and MUST close a handshake that
agrees on another.

**4.4.7** The client MUST pin the daemon id given by a pairing code (Section 4.5), or, where the
daemon was first reached over a trusted carrier, the `daemon_id` that carrier's `session.hello`
answered, and MUST NOT pin one learned over an untrusted carrier alone.

### 4.5. Pairing

**4.5.1** A daemon MUST make a pairing code when `pair.create` is called on a paired session
(Section 11.2 of [METHODS]).

**4.5.2** A pairing code MUST be the text `hmz-pair:` followed by the base64url of the UTF-8 JSON
object `{"v": 1, "id": <daemon id>, "routes": [<route>, ...], "token": <token>, "expires": <Unix
seconds>}`, with exactly those keys.

**4.5.3** `token` MUST be 32 random bytes in base64url, made afresh for each code.

**4.5.4** `expires` MUST be the moment the code stops admitting, 600 seconds after it was made
unless `pair.create` asked for another lifetime of 60 to 86 400 seconds.

**4.5.5** `routes` MUST be the routes `pair.create` was given, else those of the daemon's listeners
(Section 3.4.7 of [DAEMON-NETWORK]).

**4.5.6** A daemon MUST keep the tokens of the codes it made in its memory alone, at most 16 of
them, dropping the oldest, and MUST forget each once it is claimed or expired.

**4.5.7** A client given a pairing code MUST reach the daemon over the code's routes, pinning the
code's `id`, and MUST call `pair.claim` with the code's `token` and the name of its device; it MUST
then keep the daemon's id and routes as the document of that client states.

**4.5.8** `pair.claim` MUST admit the session's device fingerprint where the token is one the daemon
holds and has not expired, MUST then forget the token, and MUST make the session paired
immediately; on a session paired already it MUST admit nothing more (Section 11.2.3 of [METHODS]).

**4.5.9** A token MUST be compared in constant time, and a token not held, claimed or expired MUST
be refused 403, `That pairing code is not valid: ask for a new one.`

**4.5.10** An unpaired session MUST be refused every method but `session.hello`, `pair.claim` and
`rpc.discover`, with 401, `This device is not paired: claim a pairing code first.`

### 4.6. Paired devices and revocation

**4.6.1** A daemon MUST keep each paired device as its name, its device fingerprint, when it was
added and when a session of it was last seen, as Section 4.14 of [DAEMON-FILES] states.

**4.6.2** The name of a paired device MUST be the name `pair.claim` gave, made unique by `#2`, `#3`
and on; a device MUST be renamed by revoking it and pairing it again.

**4.6.3** Revoking a device (`devices.revoke`, Section 11.3 of [METHODS]) MUST remove its entry,
MUST answer the call, and MUST then close every session of the daemon whose device fingerprint is
that device's, the one that called included, without waiting on any of them.

**4.6.4** `local` MUST NOT be revocable: revoking it MUST be refused with `local cannot be
revoked.`

### 4.7. WebRTC

**4.7.1** A browser MUST reach a daemon's `webrtc:<url>` route by WebRTC [RFC8831] [RFC8832], as the
offerer, signalled through the relay at `<url>` ([RELAY]), with the daemon as the answerer.

**4.7.2** A browser MUST make its DTLS certificate with `RTCPeerConnection.generateCertificate` on
ECDSA P-256 with the longest lifetime the browser allows, asked as 100 years (`expires` 3 153 600
000 000 milliseconds) and cut to its own longest by the browser, MUST keep it in its IndexedDB, and
MUST use it for every connection until it expires; a browser whose certificate expired or was lost
is a new device and MUST be paired again.

**4.7.3** The offer MUST open exactly one data channel, labelled `hmz`, ordered and reliable, whose
binary messages carry consecutive bytes of the carrier, each at most 16 384 bytes; a text message on
it MUST close it.

**4.7.4** Each signal carried by the relay MUST be `{"type": "offer", "sdp"}` from the browser,
`{"type": "answer", "sdp", "cert", "sig"}` from the daemon, or `{"type": "candidate", "candidate",
"sdpMid", "sdpMLineIndex"}` from either; a side MAY gather every candidate into its description and
send no `candidate`.

**4.7.5** In `answer`, `cert` MUST be the daemon's device certificate in base64 of its DER encoding,
and `sig` the base64url of the ECDSA P-256 SHA-256 signature, as the 64 bytes of `r` and `s`, by the
daemon's device key over the UTF-8 text `hmz-webrtc/1`, a line feed, the `sha-256` fingerprint of
the offer's SDP as written there, a line feed, and the `sha-256` fingerprint of the answer's SDP as
written there (Section 4.7.12).

**4.7.6** The browser MUST close the connection, before it carries any frame, where the SPKI
fingerprint of `cert` is not the daemon id it pins, where `sig` does not verify under the key of
`cert`, or where the offer fingerprint signed is not that of its own offer.

**4.7.7** The daemon MUST read the device fingerprint of the session as `dtls:` followed by the
base32 of the bytes of the offer's `sha-256` fingerprint, which DTLS has held the browser to.

**4.7.8** STUN and TURN servers MUST be those of the setting `ice_servers` (Section 5.9 of
[DAEMON-SETTINGS]) on the daemon's side, and those the page keeps for that daemon on the browser's
side; hmz MUST NOT serve STUN or TURN of its own.

**4.7.9** A daemon MUST answer WebRTC only where its `listen` names a `webrtc:` listener and the
optional dependency `webrtc` is installed, and MUST say `webrtc` among its capabilities (Section
5.5.4) then alone.

**4.7.10** A daemon that will not answer a WebRTC join -- one that cannot answer WebRTC (Section
4.7.9), an offer refused by Section 4.7.13, or a data channel other than that of Section 4.7.3 --
MUST send `refuse` with its `why` for that join's `conn` on its control connection to the relay
([RELAY]), which the relay passes to the browser, so that the browser need not wait out Section
3.4.9.

**4.7.11** WebRTC MUST be offered by a browser alone: a native WebRTC stack makes a new DTLS
certificate for each connection, so that its device fingerprint would change each time and would
never be paired. A native client MUST reach a daemon through a relay by its `relay:` route, and MUST
refuse a `webrtc:` route as Section 3.3.2 states.

**4.7.12** The `sha-256` fingerprint of a description MUST be the value that follows `sha-256` and
its spaces on an `a=fingerprint:` line of it, the algorithm's name read in any case: 32 bytes in
hexadecimal, a colon between each, signed with the case of its letters kept as written.

**4.7.13** A description MUST carry exactly one distinct `sha-256` value, which it MAY repeat in
each media section and beside fingerprints of other algorithms; a description that carries none or
two MUST be refused with `A description must say exactly one sha-256 fingerprint.`, and one whose
value is not of the form of Section 4.7.12 with `<value> is not a sha-256 fingerprint.`

## 5. Frames and RPC

### 5.1. Scope

Section 5 specifies the frames carried over a session, the JSON-RPC 2.0 messages they carry, the
handshake and its version rule, the errors, idempotent writes, subscriptions, file transfer in
chunks, the limits a session is held to, and the OpenRPC document that lists every method. What
each method does, and the messages an epic subscription carries, are specified in [METHODS].

### 5.2. Terminology

**5.2.1** A **frame** is one unit carried over a session, as Section 5.3 defines it.

**5.2.2** A **call** is a JSON-RPC request that carries `id`; a **notification** is one without.

**5.2.3** A **write** is a method whose parameters in [OPENRPC] include `idem`.

**5.2.4** A **subscription** is a stream of notifications the daemon sends a session under a `sub`
named by the call that opened it.

**5.2.5** A **handle** is a text naming one file a session reads or writes in chunks.

### 5.3. Frames

**5.3.1** Every byte a session carries after its L1, if any, and on a `stdio:` carrier after the
line of Section 3.4.11, MUST belong to a frame: the length of its payload as an unsigned 32-bit
big-endian integer, then the payload, one JSON object in UTF-8.

**5.3.2** A reader MUST accept a payload of 1 to 33 554 432 bytes (32 MiB), and MUST close the
session on a length of 0 or above it.

**5.3.3** A writer MUST encode JSON without escaping non-ASCII characters and MUST encode every
value that is not JSON-native as its text.

**5.3.4** A reader MUST hand out each whole frame exactly once, in the order received.

**5.3.5** A payload that is not JSON, or holds `NaN`, `Infinity` or `-Infinity`, MUST be answered
as Section 5.6.2 states for -32700.

### 5.4. JSON-RPC

**5.4.1** Every frame MUST carry one JSON-RPC 2.0 request, notification or response [JSONRPC]; a
batch MUST be answered with the error -32600, `Send one request a frame.`, and `id` `null`. A frame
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

**5.5.1** The protocol version this document defines MUST be `3.0.0`, a version of [SEMVER].

**5.5.2** The first call of a session MUST be `session.hello`; any other first call MUST be refused
with -32600, `A client says session.hello first.`, and `session.hello` called again with -32600,
`This session has already said hello.`

**5.5.3** `session.hello` MUST take `protocol`, the client's protocol version, and `client`, `{name,
kind}`: `name` the user's name for the client (Section 5.1.5 of [METHODS]) and `kind` one of `tui`,
`web`, `desktop`, `cli`, `sdk`, `bridge` and `ai-chan`, the last only as Section 3.8.3 permits;
`bridge` is a process that carries the sessions of a web page to a daemon. A `protocol` that is not
a version of [SEMVER] MUST be refused with -32602, `session.hello takes protocol as a version.`

**5.5.4** `session.hello` MUST be answered with `daemon_id`, `version` (the daemon's hmz version),
`protocol` (the daemon's protocol version), `capabilities` (a list of text naming optional features
the daemon offers; this version defines `webrtc`), `machine` (the daemon's host name up to its first
`.`), `wsl` (the WSL distribution it runs in, as `WSL_DISTRO_NAME` names it, or `null`), `newer` (a
newer release of hmz, as Section 10 of [DAEMON] defines it, or `""`), `paired` (whether the
session is paired) and `device` (the name of the client's paired device, `local` over a trusted
carrier, `""` where unpaired).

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
| -32700 | The frame does not hold JSON: `Send JSON.` |
| -32600 | Not a JSON-RPC 2.0 request, a batch, or a call before `session.hello` |
| -32601 | No such method: `There is no method <method>.` |
| -32602 | Parameters not as [OPENRPC] states (Section 5.6.3) |
| -32603 | A failure the method does not anticipate: `Something went wrong here: <why>` |
| -32800 | The call was given up: `The call was cancelled.` |
| 400 | A value the method refuses |
| 401 | The session is unpaired (Section 4.5.10) |
| 403 | Refused to this device, a pairing code not valid included, or out of a session's reach (Section 17 of [METHODS]) |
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

**5.7.2** The daemon MUST keep, per device fingerprint, the answer of each write that carried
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
frames it sends each session, responses and notifications alike, in the order sent, and where more
than 64 MiB wait in it, it MUST drop the notifications among them, keeping every response, and MUST
end every epic subscription of the session with `gone` `too far behind; attach again` and every
notices subscription with `notices.event` `{sub, gone: "too far behind; subscribe again"}`, sent
after the frame in progress.

**5.10.2** A result or notification whose frame would exceed Section 5.3.2 MUST NOT be sent: a
result MUST be replaced by the error 413, `That is more than an answer here may carry.`, and a
notification MUST be dropped and written to `daemon.log`.

**5.10.3** A call whose frame exceeds Section 5.3.2 MUST close the session; a client MUST NOT send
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
-32603, -32800 and 413, and, but for `session.hello`, `pair.claim` and `rpc.discover`, 401.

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

**6.1** Over `tcp://`, `ws://`, `wss://`, `easytier:` and `relay:` routes, and on the listeners of
Section 3.4.2 to Section 3.4.4 of [DAEMON-NETWORK], the bytes between a client and a daemon MUST be the
pinned mutual TLS 1.3 of Section 4.4, with self-signed ECDSA P-256 certificates, carrying the frames
of Section 5.3.

**6.2** Over `ws://` and `wss://` this TLS MUST be carried in the binary messages of one WebSocket;
a text message MUST close it. Over `wss://` the WebSocket is itself inside the TLS of the server
the URL names, which MUST NOT be taken for the daemon's.

**6.3** Over a `webrtc:` route, the bytes between a browser and a daemon MUST be one WebRTC data
channel [RFC8831] over DTLS (Section 4.7), the daemon proving its device certificate to the browser
through the relay, carrying the frames of Section 5.3.

**6.4** Over `unix:`, `stdio:local` and `stdio:wsl`, the bytes MUST NOT leave the machine; over
`stdio:ssh` they are inside ssh's own encryption.

## 7. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Trusted carriers.** A Unix socket, `ssh` and WSL already admit the client as the daemon's user,
  so frames go directly over them (Section 3.5.1 and Section 3.5.3). Every other carrier, `wss` and
  a relay behind TLS included, carries frames only inside mutual TLS or a pinned WebRTC data channel
  (Section 3.5.2, Section 3.5.3 and Section 3.5.5).
- **The socket.** Only the user of the machine reaches the daemon's socket, by its file mode
  (Section 3.7.9); a client reads a daemon as present only where the daemon record names an
  existing process and the socket answers, never on the strength of the socket file alone
  (Section 3.7.1 and Section 3.7.3).
- **Pinning.** A client checks that the daemon's certificate has the SPKI fingerprint it pins, and
  pins only an id a pairing code or a trusted carrier gave it (Section 4.4.4 and Section 4.4.7). No
  certificate authority, name or validity period is trusted (Section 4.4.3). A daemon identifies a
  client by its certificate's fingerprint alone (Section 4.4.5).
- **Pairing.** A pairing code carries 256 random bits, lives 600 seconds unless asked otherwise and
  is claimed once; the token is held only in the daemon's memory and compared in constant time
  (Section 4.5.3, Section 4.5.4, Section 4.5.6 and Section 4.5.9). Whoever holds a code before it is
  claimed can pair; the code is therefore a secret until claimed. An unpaired session can call only
  `session.hello`, `pair.claim` and `rpc.discover` (Section 4.5.10). A paired device is whole, as a
  client over the socket is; pairing a device is equivalent to giving it the daemon's user's
  account on that machine.
- **Revocation.** Revoking a device closes its live sessions without waiting on them (Section
  4.6.3).
- **Scoped links.** A session over the scoped link of an Ai-chan conversation is admitted as one
  over a trusted carrier, but is held to that conversation's reach and is not whole; no other
  session can say it is Ai-chan, and hers cannot say it is another (Section 3.8).
- **WebRTC.** Signalling crosses the relay and is not trusted: the daemon signs both DTLS
  fingerprints with its device key, and the browser checks that signature against the daemon id it
  pins before any frame (Section 4.7.5 and Section 4.7.6); the daemon identifies the browser by the
  DTLS fingerprint DTLS holds it to (Section 4.7.7).
- **The relay.** What the relay splices is TLS or DTLS end to end (Section 6.1 and Section 6.3);
  it never holds a key that can read or alter a session ([RELAY]).
- **Limits.** Frames, chunks and queued notifications are bounded (Section 5.3.2, Section 5.9 and
  Section 5.10.1), so that one peer cannot hold up the daemon or another session (Section 5.4.6).
- **Keys.** A device's private key never leaves it and is never on a command line (Section 4.3.4);
  its files are readable by the user alone (Section 4.14 of [DAEMON-FILES]).

## 8. References

### 8.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC5280]** Cooper, D., et al., "Internet X.509 Public Key Infrastructure Certificate and
  Certificate Revocation List (CRL) Profile", RFC 5280, May 2008,
  <https://www.rfc-editor.org/info/rfc5280>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RFC7301]** Friedl, S., et al., "Transport Layer Security (TLS) Application-Layer Protocol
  Negotiation Extension", RFC 7301, July 2014, <https://www.rfc-editor.org/info/rfc7301>.
- **[RFC8446]** Rescorla, E., "The Transport Layer Security (TLS) Protocol Version 1.3", RFC 8446,
  August 2018, <https://www.rfc-editor.org/info/rfc8446>.
- **[RFC8831]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channels", RFC 8831, January
  2021, <https://www.rfc-editor.org/info/rfc8831>.
- **[RFC8832]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channel Establishment Protocol",
  RFC 8832, January 2021, <https://www.rfc-editor.org/info/rfc8832>.
- **[FIPS186-5]** National Institute of Standards and Technology, "Digital Signature Standard
  (DSS)", FIPS 186-5, February 2023, <https://doi.org/10.6028/NIST.FIPS.186-5>.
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
- **[RELAY]** "The Humanize Protocol: Relay", [`relay.md`](../relay/relay.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`agents.md`](agents.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`environment.md`](environment.md).
