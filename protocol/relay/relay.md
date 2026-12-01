# The Humanize Protocol: Relay

## Abstract

This document specifies the relay, the server of `hmz relay serve`, as its peers see it: the
WebSocket messages a daemon registers with, those a client joins with, the byte splice of a native
join, the signals of a WebRTC join, its limits, and what it learns of the connections it carries.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [RELAY].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Connections and Messages](#3-connections-and-messages)
- [4. Registering a Daemon](#4-registering-a-daemon)
- [5. Joining a Client](#5-joining-a-client)
  - [5.1. Common to both kinds](#51-common-to-both-kinds)
  - [5.2. A native join](#52-a-native-join)
  - [5.3. A WebRTC join](#53-a-webrtc-join)
- [6. Limits](#6-limits)
- [7. What the Relay Sees](#7-what-the-relay-sees)
- [8. Security Considerations](#8-security-considerations)
- [9. References](#9-references)
  - [9.1. Normative References](#91-normative-references)

## 1. Introduction

The relay is where a daemon that cannot be dialled and a client that wants to reach it both dial
out to. It keeps a room per registered daemon and joins clients to it: by a byte splice for a
native client, and by passing WebRTC signals for a browser. It holds no key that can read what it
carries.

In scope: every message a peer of the relay sends or receives, the states of a room and of a join,
the relay's limits and what it observes. Out of scope: the command line `hmz relay serve` that runs
it; the listener, environment, files and processes of the relay ([RELAY-RUNTIME]); the TLS and the
DTLS carried inside a join, which the relay does not read.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** The **relay** is one process serving this document's interface.

**2.2** The **daemon id** and the **device certificate** carry the meanings of Section 16.1.5 of
[CONCEPTS]: the daemon id is the SHA-256 of the DER `SubjectPublicKeyInfo` of the device
certificate, in lowercase base32 [RFC4648] without padding.

**2.3** A **room** is what the relay keeps for one daemon id while a daemon is registered under
it. A **control connection** is the WebSocket a daemon registers over.

**2.4** A **join** is one client's request to reach a registered daemon, named by a **conn**: a
text the relay makes of 16 random bytes in base64url [RFC4648] without padding. A join is
**native** or **webrtc**.

**2.5** An **accepting connection** is the WebSocket a daemon opens to answer one native join. A
**splice** is a native join from `joined` on, carrying binary messages between the client's
connection and the accepting connection.

**2.6** `error <why>` stands for the text message `{"t":"error","why":"<why>"}` followed by the
relay closing that connection.

## 3. Connections and Messages

**3.1** Every connection to the relay MUST be a WebSocket [RFC6455] opened on any path.

**3.2** A control message MUST be a text message holding one JSON object whose `t`, a string,
names its kind; a binary message MUST carry bytes of a splice alone. The relay MUST write its own
control messages as compact JSON.

**3.3** The first message of a connection MUST decide its role: `register` a control connection,
`join` a client, `accept` an accepting connection; any other kind MUST be answered `error A <t> is
not expected here.`

**3.4** The relay MUST answer `error <why>`, with `<why>` exactly:

| Condition | `<why>` |
| --- | --- |
| a text message that is not a JSON object whose `t` is a string; a `signal` whose `data` is not an object | `That message cannot be read.` |
| a binary message where a control message is expected | `A binary message is not expected here.` |
| a control message of a kind `<t>` not expected in the connection's state | `A <t> is not expected here.` |
| no first message within 10 seconds of opening; no `prove` within 10 seconds of `challenge` | `Nothing was said in time.` |

**3.5** A missing or non-string field the relay reads as text MUST be read as the empty string.

## 4. Registering a Daemon

**4.1** A control connection MUST pass through the states of the following table:

| State | Sender | Message | Next |
| --- | --- | --- | --- |
| opened | daemon | `{"t":"register","id":<daemon id>}` | challenged |
| challenged | relay | `{"t":"challenge","nonce":<32 random bytes in base64url without padding>}` | proving |
| proving | daemon | `{"t":"prove","cert":<device certificate, base64 of DER>,"sig":<base64url of the 64-byte signature>}` | registered, or `error That daemon id is not proven.` |
| registered | relay | `{"t":"registered"}` | holding the room |
| holding the room | relay | `{"t":"join","conn":<conn>,"kind":"native" \| "webrtc"}` for each join of the room | holding the room |
| holding the room | daemon | `{"t":"signal","conn":<conn>,"data":<object>}` | holding the room |
| holding the room | daemon | `{"t":"refuse","conn":<conn>,"why":<text>}` | holding the room |

**4.2** `sig` MUST be the 32-byte `r` followed by the 32-byte `s` of an ECDSA P-256 SHA-256
signature [FIPS186-5], by the key of `cert`, over the UTF-8 text `hmz-relay/1`, a line feed and the
nonce as the base64url text it was sent as.

**4.3** The relay MUST answer `registered` where `cert` is a DER X.509 certificate with a P-256
public key whose SPKI fingerprint is `id` and `sig` verifies under it, and MUST answer `error That
daemon id is not proven.` otherwise, a certificate or signature it cannot read included; it MUST
check nothing else of the certificate.

**4.4** A daemon registered under an id already held MUST take the room, and the relay MUST close
the earlier control connection.

**4.5** The relay MUST drop a room when its control connection closes, and MUST then close every
join of that room that is not yet a splice.

**4.6** On a control connection holding the room, any kind but `signal` and `refuse` MUST be
answered `error A <t> is not expected here.`

## 5. Joining a Client

### 5.1. Common to both kinds

**5.1.1** A client MUST send `{"t":"join","id":<daemon id>,"kind":"native" | "webrtc"}` first. The
relay MUST answer `error A join of kind <kind> cannot be made.` where `kind` is neither, else
`error No daemon <id> is here.` where no room has that id, and otherwise MUST make a conn and send
the daemon `{"t":"join","conn":<conn>,"kind":<kind>}` on its control connection.

**5.1.2** A join MUST end when the client's connection closes, and its conn MUST then name nothing.

### 5.2. A native join

**5.2.1** A native join MUST pass through the states of the following table:

| State | Event | Next |
| --- | --- | --- |
| waiting | the daemon opens a WebSocket whose first message is `{"t":"accept","conn":<conn>}` | relay sends the client `{"t":"joined"}`; spliced |
| waiting | the daemon sends `{"t":"refuse","conn":<conn>,"why":<why>}` on its control connection | `error <why>` to the client; ended |
| waiting | the client sends any message | `error A native join sends nothing before it is joined.` to the client; ended |
| waiting | the client's connection closes | ended |
| waiting | 10 seconds pass since the client's `join` | `error The daemon did not answer.` to the client; ended |
| spliced | a binary message on either connection | the same message on the other, unchanged and in order |
| spliced | a text message on either connection | `error A splice carries binary messages alone.` to its sender; both closed; ended |
| spliced | either connection closes | the other closed; ended |

**5.2.2** An `accept` whose conn names no native join still waiting for its answer MUST be answered
`error No join <conn> is waiting.`

**5.2.3** The relay MUST drop, unanswered, a `refuse` of a native join already answered, and a
`signal` whose conn names a native join.

### 5.3. A WebRTC join

**5.3.1** For a WebRTC join, the relay MUST send the client `{"t":"joined"}` once the daemon has
been told, and then MUST pass each `{"t":"signal","data":<object>}` the client sends to the daemon
as `{"t":"signal","conn":<conn>,"data":<object>}`, and each `signal` of the daemon naming that conn
to the client as `{"t":"signal","data":<object>}`, `data` unchanged.

**5.3.2** A client of a WebRTC join MUST send nothing but `signal`; any other kind MUST be answered
`error A <t> is not expected here.` The client MAY close its connection once its data channel is
open.

**5.3.3** A `refuse` of the daemon for a WebRTC join not yet refused MUST be answered by sending the
client `error <why>`, `<why>` the refusal's.

**5.3.4** The relay MUST drop, unanswered, a `signal` or a `refuse` of a daemon whose conn names no
join of its room still open.

## 6. Limits

**6.1** The relay MUST close, without an `error`, a connection that sends a text message over
65 536 bytes or any message over 1 048 576 bytes.

**6.2** The relay MUST ping every connection every 30 seconds, and MUST close one that has not
answered a ping with a pong within 60 seconds of it.

**6.3** The relay MUST admit any peer, and MUST keep nothing on disk; a room, a join and a splice
MUST NOT outlive the connections they belong to.

## 7. What the Relay Sees

**7.1** The relay MUST NOT read, keep or log the bytes of a splice.

**7.2** The relay sees, of each connection, which daemon id registers, the addresses that join it,
when, and the number of bytes that pass; over a splice it carries pinned mutual TLS, and over a
WebRTC join it passes the signals that set up DTLS end to end between the browser and the daemon,
and it sees nothing of what either holds.

## 8. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Untrusted by design.** The relay admits anyone (Section 6.3). It proves only that a registering
  daemon holds the key of its id, so that nobody else takes its room (Section 4.3); it never holds a
  key that can read or alter a session, which is TLS or DTLS end to end (Section 7.2).
- **Signals.** WebRTC signals cross the relay unread but not trusted: a client checks what they say
  against the daemon id it pins, which the relay cannot forge (Section 5.3.1).
- **What it learns.** Daemon ids, joining addresses, times and byte counts, none of which it keeps
  (Section 6.3 and Section 7).
- **Limits.** Message sizes, a deadline for the first message and for a proof, and pings bound what
  one peer can hold of the relay (Section 3.4 and Section 6).
- **Plain WebSockets.** The relay's own connections are not encrypted; what they carry is TLS or
  DTLS, or signals and ids that are not secrets.

## 9. References

### 9.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[FIPS186-5]** National Institute of Standards and Technology, "Digital Signature Standard
  (DSS)", FIPS 186-5, February 2023, <https://doi.org/10.6028/NIST.FIPS.186-5>.
- **[RELAY-RUNTIME]** "The Humanize Protocol: Relay Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
