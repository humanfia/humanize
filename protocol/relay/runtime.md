# The Humanize Protocol: Relay Runtime

## Abstract

This document specifies the relay as the machine it runs on observes it: the socket it listens
on, and the environment variables, files, outbound connections and programs it does not use.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [RELAY-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Listener](#3-the-listener)
- [4. Environment, Files, Connections and Programs](#4-environment-files-connections-and-programs)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document states every effect of the relay ([RELAY]) on the machine it runs on. The command
line that starts it, `hmz relay serve`, is out of scope; this document states the listener that
command line opens.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** The terms of Section 2 of [RELAY] carry their meanings here.

## 3. The Listener

**3.1** The relay MUST listen on exactly one TCP listener:

| Address | Port | Transport | Security | Admitted | Default |
| --- | --- | --- | --- | --- | --- |
| the host it is given | the port it is given, `0` any free port | TCP, HTTP/1.1 upgraded to WebSocket [RFC6455] | none | anyone | `127.0.0.1:8765` |

**3.2** The relay MUST accept a WebSocket upgrade on any path.

**3.3** The relay MUST serve plain WebSockets without TLS; a `wss:` relay is this listener behind a
TLS terminator the user puts in front of it, which the relay neither needs nor knows.

## 4. Environment, Files, Connections and Programs

**4.1** The relay MUST NOT read an environment variable of its own, the settings file, the home or
the identity of the machine.

**4.2** The relay MUST NOT create, write or keep any file.

**4.3** The relay MUST NOT open an outbound connection, and MUST NOT start or reach a daemon.

**4.4** The relay MUST NOT start a program.

## 5. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Exposure.** By default the relay listens on loopback alone (Section 3.1); a relay meant for
  other machines listens where it is told, unencrypted, and admits anyone. A user who exposes it
  beyond a trusted network puts TLS in front of it (Section 3.3).
- **Nothing kept.** The relay reads nothing of the machine and writes nothing to it (Section 4).

## 6. References

### 6.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RELAY]** "The Humanize Protocol: Relay", [`relay.md`](relay.md).
