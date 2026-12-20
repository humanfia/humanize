hmz-connector-p2p(1)

# NAME

hmz-connector-p2p - standalone WebRTC and TLS 1.3 PSK connector for hmz ctl

# SYNOPSIS

*hmz connector p2p*

# DESCRIPTION

*hmz connector p2p* is a standalone network connector that exposes this
machine's *hmz ctl* over WebRTC data channels with decentralized signaling and
TLS 1.3 External PSK (see *protocol/connector-p2p/asyncapi.yaml* and
*protocol/daemon/asyncapi.yaml*).

It watches _DATA_/secrets.json (read-only) for active secrets and
_CONFIG_/settings.toml for *ice_servers*. Only while _DATA_/secrets.json holds
at least one valid secret does it open signaling watchers for the rooms of the
previous, current, and next hour of each secret across five signaling media:
*mqtt*, *mainline* (BEP 44 DHT), *ipfs* (IPNS), *webtorrent*, and *nostr*. When
secrets are added, rotated, or revoked, watched rooms are refreshed without
restarting the process.

Each distinct sealed WebRTC offer is answered once on the medium it arrived by,
opening an ordered, reliable binary data channel labelled *hmz* (RFC 8831); a
connection whose channel does not open within 30 seconds of the answer is
closed. Inside the data channel, *hmz connector p2p* reads _DATA_/secrets.json
afresh (read-only) and completes TLS 1.3 External PSK itself (RFC 8446,
*psk_dhe_ke*, ALPN *hmz*, no certificates, no early data, no session tickets).
Upon authenticating the peer to a named secret _NAME_, it connects to
_MDIR_/ingress.sock (verifying that the socket's peer user id matches its own),
writes the first-line JSON downgrade preamble
*{"trusted": false, "device": "*_NAME_*"}* followed by LF, and splices NDJSON
bytes bidirectionally until either side closes.

*hmz connector p2p* never writes _DATA_/secrets.json, never starts *hmz ctl*,
and survives *hmz ctl* restarts: if _MDIR_/ingress.sock is unavailable when a
peer connects, it closes that peer's WebRTC carrier while continuing to watch
signaling rooms. When a secret is rotated or revoked, *hmz ctl* closes the
downgraded sessions for that device, which closes the spliced WebRTC carriers.

Runs in the foreground until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

# OPTIONS

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Stopped cleanly on *SIGINT* or *SIGTERM*, or help was written.

*1*
	Fatal runtime failure (including missing P2P optional dependencies).

*2*
	Usage error.

*130*
	Interrupted by *SIGINT* during startup before entering the serve loop.

# ENVIRONMENT

*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's configuration directory _CONFIG_, data directory
	_DATA_, and machine directory _MDIR_.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ when *XDG_RUNTIME_DIR* is unset or not an
	absolute directory owned by the caller, and temporary directory used by
	*ctypes.util* when locating the C library.

*HOME*
	Base directory for default XDG paths when unset.

*SSL_CERT_FILE*, *SSL_CERT_DIR*, *SSLKEYLOGFILE*
	Certificate trust store and optional TLS key log for signaling media and
	session TLS.

*http_proxy*, *https_proxy*, *all_proxy*, *mqtt_proxy*, *no_proxy*
	Proxy settings respected by signaling medium clients (*httpx*,
	*websockets*, *paho-mqtt*).

# FILES

_DATA_/secrets.json
	Named secrets read afresh for room derivation, offer unsealing, and
	TLS 1.3 External PSK verification (read-only, never written).

_CONFIG_/settings.toml
	Read for *ice_servers* (STUN/TURN servers), reloaded as it changes.

_MDIR_/ingress.sock
	Local mode-0600 Unix socket of *hmz ctl* where authenticated peers are
	forwarded after the downgrade preamble.

# EXAMPLES

Start the standalone P2P connector in the foreground:

```
hmz connector p2p
```
