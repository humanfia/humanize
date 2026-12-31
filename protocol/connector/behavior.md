# Behavior Specification: connector

## Purpose

Provide the unified standalone transport connector (`hmz-connector`) that bridges `stdio` sessions to a local or remote `hmz-daemon` and exposes `hmz-daemon` over TLS 1.3 External PSK authenticated `tcp` and WebRTC `p2p` transports, forwarding remote streams to `ingress.sock` with the mandatory identity-downgrade preamble.

## Out of Scope

- `OOS-001`: Accepting plaintext TCP connections, TLS versions earlier than TLS 1.3, or unauthenticated WebRTC data channel bytes on `ingress.sock`.
- `OOS-002`: Connecting `tcp` or `p2p` listeners directly to `daemon.sock`, bypassing the `ingress.sock` downgrade preamble, or writing `secrets.json`.
- `OOS-003`: Writing diagnostic logs or non-protocol bytes to `stdout` in `stdio` mode, or communicating with endpoints outside `protocol/connector/effects.yaml`.

## Requirements

### Requirement: REQ-CON-001 Bidirectional stdio NDJSON forwarding

WHEN `hmz-connector stdio` connects to a target daemon route, the connector SHALL write `{"hmz":"stdio/1"}\n` to `stdout` and forward NDJSON bytes bidirectionally between `stdin`/`stdout` and the target transport until either side closes.

#### Scenario: Forwarding a JSON-RPC request and response over local unix route
- **GIVEN** a daemon socket is listening at `unix:<path>` owned by the current user
- **WHEN** `hmz-connector stdio --route unix:<path>` receives an NDJSON line on `stdin`
- **THEN** `stdout` first emits `{"hmz":"stdio/1"}\n`, the connector forwards the line to the socket, relays the daemon's response verbatim to `stdout`, and exits with status `0` on EOF

#### Scenario: Untrusted route secret line consumed before forwarding
- **GIVEN** a TCP connector is listening with a valid secret in `secrets.json`
- **WHEN** `hmz-connector stdio --route tcp://<host>:<port>` receives `{"secret":"<SECRET>"}\n` followed by an NDJSON line on `stdin`
- **THEN** the connector completes TLS 1.3 External PSK using `<SECRET>`, emits `{"hmz":"stdio/1"}\n`, and forwards only the subsequent NDJSON line without forwarding the secret line

### Requirement: REQ-CON-002 Stdio refusal and error exit codes

IF the target daemon cannot be reached, the peer UID mismatches, or an untrusted route secret is missing, malformed, or refused, THEN `hmz-connector stdio` SHALL write a diagnostic message to `stderr`, write zero bytes to `stdout`, and exit with status `1`.

#### Scenario: Missing or malformed secret on untrusted route
- **GIVEN** `hmz-connector stdio --route tcp://127.0.0.1:7443` is invoked
- **WHEN** `stdin` provides a non-JSON or empty secret line
- **THEN** `stdout` receives zero bytes, `stderr` receives an error message, and the process exits with status `1`

#### Scenario: Usage error exits with status 2
- **GIVEN** `hmz-connector` is invoked with an invalid route or unknown flag
- **WHEN** arguments are parsed
- **THEN** `stderr` receives a usage error and the process exits with status `2`

### Requirement: REQ-CON-003 TCP TLS 1.3 PSK authentication and ingress forwarding

WHEN a remote client connects to `hmz-connector tcp <ADDR:PORT>`, the connector SHALL authenticate the connection using TLS 1.3 External PSK verified against `secrets.json` before opening `ingress.sock`, emitting the downgrade preamble, and relaying NDJSON frames bidirectionally.

#### Scenario: Authenticated TCP client session forwarded
- **GIVEN** `secrets.json` contains a valid named secret `device-a`
- **WHEN** a client completes a TLS 1.3 External PSK handshake with `device-a`
- **THEN** the connector connects to `ingress.sock`, writes `{"trusted":false,"device":"device-a"}\n` first, and relays NDJSON frames bidirectionally

#### Scenario: Invalid PSK rejected before touching ingress
- **GIVEN** `secrets.json` does not match the client's presented PSK
- **WHEN** the client attempts a TLS handshake
- **THEN** the connector aborts the handshake and opens zero connections to `ingress.sock`

### Requirement: REQ-CON-004 Secret-gated TCP listener lifecycle and SIGHUP handling

WHILE `secrets.json` holds at least one valid secret, `hmz-connector tcp` SHALL bind `<ADDR:PORT>`, announce `tcp://<addr>:<port>\n` on `stdout`, ignore `SIGHUP`, and reload `secrets.json` afresh for each handshake without dropping active sessions.

#### Scenario: Listener opens only when a secret exists and closes when revoked
- **GIVEN** `hmz-connector tcp 127.0.0.1:0` starts with an empty `secrets.json`
- **WHEN** a valid secret is written to `secrets.json`
- **THEN** the connector binds an ephemeral port, announces `tcp://127.0.0.1:<port>\n` on `stdout`, and closes the listener if all secrets are later removed

#### Scenario: Live secret addition without dropping active sessions
- **GIVEN** `hmz-connector tcp` is serving an active session and receives `SIGHUP` after a new secret is added to `secrets.json`
- **WHEN** a new client connects with the newly added secret
- **THEN** the new handshake succeeds while the existing session remains connected

### Requirement: REQ-CON-005 Authenticated WebRTC P2P data channel bridge

WHEN a remote peer establishes an ordered, reliable `hmz` WebRTC data channel via any of the five signaling media and completes TLS 1.3 External PSK authentication against `secrets.json`, `hmz-connector p2p` SHALL send the downgrade preamble to `ingress.sock` and relay NDJSON frames bidirectionally.

#### Scenario: Valid P2P peer session
- **GIVEN** `secrets.json` contains a valid named secret `peer-1`
- **WHEN** `peer-1` exchanges sealed SDP signals, opens the `hmz` data channel, and succeeds in TLS 1.3 External PSK authentication
- **THEN** the connector writes `{"trusted":false,"device":"peer-1"}\n` to `ingress.sock` and relays frames until either side closes

#### Scenario: Unauthenticated P2P peer rejected
- **GIVEN** a peer opens the `hmz` data channel with an unknown or invalid PSK
- **WHEN** TLS 1.3 External PSK authentication fails
- **THEN** the connector closes the data channel and writes zero bytes to `ingress.sock`

### Requirement: REQ-CON-006 Clean shutdown on termination signals

WHEN `hmz-connector tcp` or `hmz-connector p2p` receives `SIGINT` or `SIGTERM`, the connector SHALL stop accepting new peers, close active carriers, and exit with status `0`.

#### Scenario: Graceful termination on SIGTERM
- **GIVEN** `hmz-connector tcp` or `hmz-connector p2p` is running in the foreground
- **WHEN** `SIGTERM` is delivered to the process
- **THEN** the connector closes its listeners and active carriers and exits with status `0`

### Requirement: REQ-CON-007 Sockets with long paths

WHERE the system is Linux, the connector SHALL reach a daemon's socket whatever the length of its path.

#### Scenario: A deep machine directory
- **GIVEN** a daemon whose socket has a path of 150 bytes
- **WHEN** `hmz-connector stdio` is started with the same environment
- **THEN** it reaches that daemon

### Requirement: REQ-CON-008 Proxies named in small letters

WHERE a proxy variable is set in small letters and not in capitals, the connector SHALL take it for every signaling medium as it takes the one in capitals, but leave aside, with one line of warning, one that names neither an `http` nor an `https` proxy.

#### Scenario: Only the small name is set
- **GIVEN** `https_proxy` naming a proxy, and none of the names in capitals set
- **WHEN** `hmz-connector` looks for the other side over nostr, WebTorrent and IPFS
- **THEN** each of its `https` and `wss` connections is asked of that proxy

#### Scenario: Both names are set
- **GIVEN** `HTTPS_PROXY` and `https_proxy` naming two proxies
- **WHEN** such a connection is made
- **THEN** it is asked of the one `HTTPS_PROXY` names

#### Scenario: A small name of a socks proxy
- **GIVEN** `all_proxy=socks5://127.0.0.1:1080` and no other proxy variable set
- **WHEN** `hmz-connector` looks for the other side over nostr, WebTorrent and IPFS
- **THEN** its connections go straight, and its log has one line of warning that names `all_proxy` and not its value

#### Scenario: A socks proxy named in capitals
- **GIVEN** `ALL_PROXY=socks5://127.0.0.1:1080` and no other proxy variable set
- **WHEN** a connection of nostr, WebTorrent or IPFS is to be made
- **THEN** it is refused, saying that only http and https proxies are supported, and none goes straight

### Requirement: REQ-CON-009 The daemon it starts

WHEN `hmz-connector stdio` starts this machine's daemon, the connector SHALL start the first there is of: the `hmz-daemon` in the directory its own executable is in, links followed, the one of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/`, and the first of its own version on `PATH`.

#### Scenario: One beside it
- **GIVEN** an `hmz-daemon` beside `hmz-connector`, another on `PATH`, no Python on `PATH`, and no daemon running
- **WHEN** `hmz-connector stdio` is started
- **THEN** the one beside it runs, and the session opens

#### Scenario: One in the programs directory
- **GIVEN** no `hmz-daemon` beside `hmz-connector`, one of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/`, another of that version on `PATH`, and no daemon running
- **WHEN** `hmz-connector stdio` is started
- **THEN** the one in that directory runs

#### Scenario: One of another version on PATH
- **GIVEN** no `hmz-daemon` beside `hmz-connector` nor in that directory, on `PATH` one of another version before one of its own, and no daemon running
- **WHEN** `hmz-connector stdio` is started
- **THEN** the one of its own version runs

#### Scenario: None
- **GIVEN** no `hmz-daemon` beside it, in that directory nor on `PATH`, an `hmz` on `PATH`, and no daemon running
- **WHEN** `hmz-connector stdio` is started
- **THEN** it starts no `hmz`, names `hmz-daemon` on `stderr`, writes nothing to `stdout`, and exits with status `1`

#### Scenario: A Python the user named
- **GIVEN** `HMZ_PYTHON` set, and no daemon running
- **WHEN** `hmz-connector stdio` is started
- **THEN** the daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-CON-010 The home where HOME is unset

WHERE `HOME` is unset, WHEN `hmz-connector` looks for its configuration or data directory in the home, `hmz-connector` SHALL take the home that `/etc/passwd` has of the user it runs as.

#### Scenario: A listener without HOME
- **GIVEN** a user whose home in `/etc/passwd` is `/home/dana`, and a secret in `/home/dana/.local/share/hmz/secrets.json`
- **WHEN** that user starts `hmz-connector tcp 127.0.0.1:0` with `HOME` and every XDG variable unset
- **THEN** the connector binds a port and announces it on `stdout`

#### Scenario: HOME set
- **GIVEN** the same user, and a secret in `/srv/other/.local/share/hmz/secrets.json` alone
- **WHEN** that user starts `hmz-connector tcp 127.0.0.1:0` with `HOME` as `/srv/other` and every XDG variable unset
- **THEN** the connector binds a port and announces it on `stdout`

#### Scenario: An empty home
- **GIVEN** a user whose home in `/etc/passwd` is empty, or `HOME` set but empty
- **WHEN** `hmz-connector` looks for `secrets.json` with `XDG_DATA_HOME` unset
- **THEN** it reads `/.local/share/hmz/secrets.json`

#### Scenario: A user without an entry
- **GIVEN** a user number that `/etc/passwd` does not have, and `HOME` unset
- **WHEN** `hmz-connector` looks for `secrets.json` with `XDG_DATA_HOME` unset
- **THEN** it reads `/.local/share/hmz/secrets.json`

### Requirement: REQ-CON-011 The far side of an ssh or wsl route

WHEN given an `ssh` or `wsl` route, `hmz-connector stdio` SHALL run there the first there is of: the `hmz-connector` of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the first of its own version on `PATH`, the one of the newest release in `${XDG_DATA_HOME}/hmz/programs/`, the first `hmz-connector` on `PATH`, and `hmz connector`, each with `stdio`, and both variables as the user's login shell there has them.

#### Scenario: A host with programs alone
- **GIVEN** a host with the programs of the connector's version in that directory, and nothing of Humanize on `PATH`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: A data directory set in the login profile
- **GIVEN** a host whose login shell sets `XDG_DATA_HOME` to `/srv/data`, and the programs of the connector's version in `/srv/data/hmz/programs/<version>/` alone
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: Another version first on PATH
- **GIVEN** a host with nothing in that directory, and on `PATH` an `hmz-connector` of another version before one of the connector's own
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the one of its own version runs there

#### Scenario: A host provisioned by another release
- **GIVEN** a host with the programs of two other releases alone, and nothing of Humanize on `PATH`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the `hmz-connector` of the newer of the two runs there, and the daemon of that host answers

#### Scenario: A host of an earlier release
- **GIVEN** a host with an earlier `hmz` on `PATH` and no `hmz-connector`
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** the daemon of that host answers

#### Scenario: A host with none
- **GIVEN** a host with nothing of Humanize
- **WHEN** `hmz-connector stdio --route ssh://<host>` is started
- **THEN** it says so on `stderr`, writes nothing to `stdout`, installs nothing there, and exits with status `1`

## Invariants

### Invariant: INV-CON-001 Stdout framing integrity
- **Category:** `integrity`
- **Verification:** `contract`

WHERE `stdio` mode is active, the connector SHALL write zero non-protocol bytes to `stdout` for the entire lifetime of the process.

### Invariant: INV-CON-002 Preamble before payload
- **Category:** `security`
- **Verification:** `contract`

WHERE `tcp` or `p2p` mode is active, the connector SHALL emit the `protocol/connector/asyncapi.yaml` downgrade preamble as the first line on `ingress.sock` before forwarding any bytes from a remote peer.

### Invariant: INV-CON-003 Signal sealing and secret derivation integrity
- **Category:** `security`
- **Verification:** `pbt`

The connector SHALL seal SDP signals with ChaCha20-Poly1305 under the derived signal key and associated data so that unsealing succeeds exclusively with the matching key and associated data and rejects any tampered ciphertext or mismatched associated data.
