hmz-connector(1)

# NAME

hmz-connector - standalone transport connector (stdio, tcp, p2p) for hmz-daemon

# SYNOPSIS

*hmz-connector* *stdio* [*--route* _ROUTE_]

*hmz-connector* *tcp* _ADDR:PORT_

*hmz-connector* *p2p*

*hmz-connector* (*-V* | *--version*)

# DESCRIPTION

*hmz-connector* is a standalone Rust binary that bridges external clients and
remote routes to a machine's local Unix-socket-only controller (*hmz-daemon*),
combining the *stdio*, *tcp*, and *p2p* transport connectors in one executable
(see *protocol/connector/asyncapi.yaml* and *protocol/daemon/asyncapi.yaml*).

*stdio*
	Bridges standard input and standard output to an hmz daemon's JSON-RPC 2.0
	NDJSON session. With no *--route*, connects to this machine's local daemon
	over _MDIR_/daemon.sock (starting the daemon on demand where none runs, with
	the *hmz-daemon* beside it, else the one of its own version in
	_DATA_/programs/_VERSION_/, else the first of its own version on *PATH*;
	verifying that the socket's peer user id matches its own), writes the sync
	line *{"hmz":"stdio/1"}* followed by LF to standard output, and splices
	standard input and standard output to the daemon session until either side
	closes. With *--route* _ROUTE_, connects to the daemon reached by _ROUTE_.
	Over *ssh* and in WSL it runs there the first there is of: the
	*hmz-connector* of its own version in _DATA_/programs/_VERSION_/, the first of
	its own version on *PATH*, the one of the newest release in _DATA_/programs/,
	the first *hmz-connector* on *PATH*, and *hmz connector*, each with *stdio*;
	_DATA_ and *PATH* are those of the user's login shell there.
	For an untrusted route (*tcp://* or *p2p*), reads one first line
	*{"secret": "*_SECRET_*"}* from standard input (never forwarded to the
	daemon), completes TLS 1.3 External PSK with the remote connector, and
	writes the sync line *{"hmz":"stdio/1"}* followed by LF once TLS-PSK is up;
	a missing, malformed, or refused secret exits 1 without writing the sync
	line. Half-close is not used. Nothing other than the sync line and session
	NDJSON lines is ever written to standard output; diagnostics go to standard
	error. *SIGINT* exits 130 at once.

*tcp*
	Exposes this machine's *hmz-daemon* over TCP with TLS 1.3 External PSK. Binds
	_ADDR:PORT_ (port *0* selects any free ephemeral port) only while
	_DATA_/secrets.json holds at least one valid secret: opens the listener when
	a secret appears and closes it when none remain. As the listener opens,
	writes *tcp://* _ADDR:PORT_ to standard output; reasons a listener is not
	open (such as no secret yet or a bind failure, retried with exponential
	backoff from 1 second up to 60 seconds) are written to standard error. For
	each accepted TCP connection, reads _DATA_/secrets.json afresh (read-only),
	completes TLS 1.3 External PSK itself (RFC 8446, *psk_dhe_ke*, ALPN *hmz*,
	no certificates, no early data, no session tickets), connects to
	_MDIR_/ingress.sock (verifying peer user id), writes the first-line JSON
	downgrade preamble *{"trusted":false,"device":"*_NAME_*"}* followed by LF,
	and splices NDJSON bytes bidirectionally until either side closes. Runs in
	the foreground until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

*p2p*
	Exposes this machine's *hmz-daemon* over WebRTC data channels with
	decentralized signaling and TLS 1.3 External PSK. Watches
	_DATA_/secrets.json (read-only) for active secrets and _CONFIG_/settings.toml
	for *ice_servers*. Only while _DATA_/secrets.json holds at least one valid
	secret does it open signaling watchers for the rooms of the previous,
	current, and next hour of each secret across five signaling media: *mqtt*,
	*mainline* (BEP 44 DHT), *ipfs* (IPNS), *webtorrent*, and *nostr*. Each
	distinct sealed WebRTC offer is answered once on the medium it arrived by,
	opening an ordered, reliable binary data channel labelled *hmz* (RFC 8831);
	a connection whose channel does not open within 30 seconds of the answer is
	closed. Inside the data channel, reads _DATA_/secrets.json afresh
	(read-only), completes TLS 1.3 External PSK itself, connects to
	_MDIR_/ingress.sock (verifying peer user id), writes the downgrade preamble
	*{"trusted":false,"device":"*_NAME_*"}* followed by LF, and splices NDJSON
	bytes bidirectionally until either side closes. Runs in the foreground
	until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

Neither *tcp* nor *p2p* ever writes _DATA_/secrets.json or starts *hmz-daemon*,
and both survive *hmz-daemon* restarts.

# OPTIONS

*--route* _ROUTE_
	*stdio*: the daemon route to reach (*unix:*[_PATH_], *tcp://* _HOST_:*PORT*,
	*ssh://...*, *wsl*[:_DISTRO_], or *p2p*). Defaults to this machine's local
	*daemon.sock*.

*-V*, *--version*
	Print the *hmz-connector* version and exit 0.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Clean end of session, clean stop on *SIGINT*/*SIGTERM* (*tcp*/*p2p*), or
	help/version written.

*1*
	Refusal, transport failure, missing/rejected secret, or fatal runtime error.

*2*
	Usage error (invalid option, malformed route, or invalid _ADDR:PORT_).

*130*
	Interrupted by *SIGINT* (*stdio*, or *tcp*/*p2p* during startup).

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's configuration directory _CONFIG_, data directory
	_DATA_, and machine directory _MDIR_.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ when *XDG_RUNTIME_DIR* is unset or not an
	absolute directory owned by the caller.

*HOME*, *PATH*, *SHELL*, *WSL_DISTRO_NAME*
	Base directory for default XDG paths and locating *ssh*, *wsl.exe*, and
	*hmz-daemon* when starting the local daemon on demand.
	Where *HOME* is unset, the home of the user's entry in _/etc/passwd_
	counts; an empty one, and none, is _/_.

*SSL_CERT_FILE*, *SSL_CERT_DIR*, *SSLKEYLOGFILE*
	Certificate trust store and optional TLS key log for signaling media and
	session TLS 1.3 External PSK.

*HTTP_PROXY*, *HTTPS_PROXY*, *ALL_PROXY*, *NO_PROXY*
	Proxy settings respected by signaling medium HTTP/WebSocket clients. The
	same names in small letters are read where these are not set; one of those
	that names neither an http nor an https proxy is left aside with a warning,
	but one in capitals is refused: no connection it is for goes straight.

# FILES

_MDIR_/daemon.sock, _MDIR_/daemon.json, _MDIR_/daemon.lock
	The local daemon's Unix socket, presence record, and startup lock (*stdio*).

_MDIR_/ingress.sock
	Local mode-0600 Unix socket of *hmz-daemon* where authenticated *tcp* and *p2p*
	peers are forwarded after the downgrade preamble.

_DATA_/secrets.json
	Named secrets read afresh for room derivation, offer unsealing, and TLS 1.3
	External PSK verification (read-only, never written).

_CONFIG_/settings.toml
	Settings read for *ice_servers* (STUN/TURN servers), reloaded as it changes.

~/.ssh/config
	Read by *ssh* when *stdio --route* names an *ssh://* route.

# EXAMPLES

Bridge standard input and output to this machine's local daemon:

```
hmz-connector stdio
```

Open a stdio session to a remote TCP connector using a secret on stdin:

```
printf '{"secret": "%s"}\n' "$SECRET" | hmz-connector stdio --route tcp://box:7443
```

Listen on TCP port 7443 on all interfaces:

```
hmz-connector tcp 0.0.0.0:7443
```

Start the standalone P2P connector in the foreground:

```
hmz-connector p2p
```
