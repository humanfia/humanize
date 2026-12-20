hmz-connector-tcp(1)

# NAME

hmz-connector-tcp - standalone TCP and TLS 1.3 PSK connector for hmz ctl

# SYNOPSIS

*hmz connector tcp* _ADDR:PORT_

# DESCRIPTION

*hmz connector tcp* is a standalone network connector that exposes this
machine's *hmz ctl* over TCP with TLS 1.3 External PSK (see
*protocol/connector-tcp/asyncapi.yaml* and *protocol/daemon/asyncapi.yaml*).

It binds _ADDR:PORT_ (port *0* selects any free ephemeral port) only while
_DATA_/secrets.json holds at least one valid secret: it opens the listener when
a secret appears and closes it when none remain. As the listener opens, it
writes *tcp://* _ADDR:PORT_ to standard output; reasons a listener is not open
(such as no secret yet or a bind failure, retried with exponential backoff from
1 second up to 60 seconds) are written to standard error.

For each accepted TCP connection, *hmz connector tcp* reads _DATA_/secrets.json
afresh (read-only) and completes the TLS 1.3 External PSK handshake itself
(RFC 8446, *psk_dhe_ke*, ALPN *hmz*, no certificates, no early data, no session
tickets). Upon authenticating the peer to a named secret _NAME_, it connects to
_MDIR_/ingress.sock (verifying that the socket's peer user id matches its own),
writes the first-line JSON downgrade preamble
*{"trusted": false, "device": "*_NAME_*"}* followed by LF, and splices NDJSON
bytes bidirectionally until either side closes.

*hmz connector tcp* never writes _DATA_/secrets.json, never starts *hmz ctl*,
and survives *hmz ctl* restarts: if _MDIR_/ingress.sock is unavailable when a
client connects, it closes that client's TCP connection while continuing to
listen. When a secret is rotated or revoked, *hmz ctl* closes the downgraded
sessions for that device, which closes the spliced TCP carriers.

Runs in the foreground until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

# OPTIONS

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Stopped cleanly on *SIGINT* or *SIGTERM*, or help was written.

*1*
	Fatal runtime failure.

*2*
	Usage error (missing or invalid _ADDR:PORT_).

*130*
	Interrupted by *SIGINT* during startup before entering the serve loop.

# ENVIRONMENT

*HUMANIZE_HOME*, *XDG_DATA_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's data directory _DATA_ and machine directory _MDIR_.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ when *XDG_RUNTIME_DIR* is unset or not an
	absolute directory owned by the caller.

*HOME*
	Base directory for default XDG paths when unset.

*SSLKEYLOGFILE*
	Where set, Python's *ssl* module appends TLS key material.

# FILES

_DATA_/secrets.json
	Named secrets read afresh for every TLS 1.3 External PSK handshake
	(read-only, never written by this connector).

_MDIR_/ingress.sock
	Local mode-0600 Unix socket of *hmz ctl* where authenticated peers are
	forwarded after the downgrade preamble.

# EXAMPLES

Listen on port 7443 on all interfaces:

```
hmz connector tcp 0.0.0.0:7443
```

Listen on an ephemeral loopback port:

```
hmz connector tcp 127.0.0.1:0
```
