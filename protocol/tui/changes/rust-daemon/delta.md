# Lines of the TUI's manifest that nothing stands behind

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None.

## Proposals

### T3 Lines of a `p2p` route it no longer dials itself, and lines that say the wrong thing

- **What:** What only the libraries aiortc, aioice, paho-mqtt, httpx and websockets did, which dialled a `p2p` route before `hmz-connector` did, is taken out: its hosts, its variables, and the C compiler that a search for the C library started. The connector's own manifest lists what it does. What is left of the proxies and certificates is said to be what it is: used by sentry-sdk, for the reports the user agreed to. What else sentry-sdk goes by, its own variables among it, is added.
- **Where:** `hmz-tui/src/hmz/tui/_internal/reach/daemons.py:985-1002` starts `hmz-connector`; `hmz-tui/pyproject.toml:12-24` names none of the five libraries; `hmz-tui/src/hmz/tui/_internal/telemetry.py:234`.
- **Python daemon:** Not to be compared.
- **If refused:** The manifest allows more than is done, so that a fence drawn by it is wider than it has to be.
- **Advice:** Take it. Nothing changes in what is done.

## Inbound Contract Diff

None.

## Outbound Effects Diff

Header comments:

```diff
-# Dialling a route: {route:tmp} each temporary directory the host of an ssh route may name
-# (TMPDIR, TEMP, TMP, macOS's DARWIN_USER_TEMP_DIR, /tmp, /var/tmp); {ice:candidate} a
-# daemon's ICE candidate; {dht:node} a Mainline DHT node; {proxy:variable} and {proxy:url}
-# the proxy variables and the proxies they or the system name; {tls:ca} the certificates a
-# medium's TLS is verified against; {media:redirect} where a medium redirects;
-# {libc:candidate} a file the search for the C library looks at. A p2p route is dialled
-# through aiortc, aioice, paho-mqtt, httpx and websockets: what each of those does of its own
-# is declared here as this unit's, saying whose it is.
+# Dialling a route: {route:tmp} each temporary directory the host of an ssh route may name
+# (TMPDIR, TEMP, TMP, macOS's DARWIN_USER_TEMP_DIR, /tmp, /var/tmp). A p2p route is dialled by
+# hmz-connector, whose effects are in protocol/connector/effects.yaml. {proxy:url} is the proxy a
+# proxy variable or, on macOS, the system's settings name; {tls:ca} certifi's certificates, or
+# those SSL_CERT_FILE or REQUESTS_CA_BUNDLE names; {sentry:spotlight} the address
+# SENTRY_SPOTLIGHT names, localhost:8969/stream where it only says yes.
```

`filesystem.read`:

```diff
-    - "{tls:ca}"  # certifi's bundle (httpx), OpenSSL's default store, or what SSL_CERT_FILE and SSL_CERT_DIR name: a p2p route's media
+    - "{tls:ca}"  # by sentry-sdk, for a report
+    - ${CLIENT_CERT_FILE}  # the same
+    - ${CLIENT_KEY_FILE}
-    - "{libc:candidate}"  # by ctypes.util.find_library, as ifaddr (under aioice) finds the C library: on macOS the paths dyld searches, on Linux what ldconfig, gcc or ld report
```

`filesystem.write`:

```diff
-    - ${SSLKEYLOGFILE}  # where it is set: the TLS secrets of a p2p route's media, appended by Python's ssl
+    - ${SSLKEYLOGFILE}  # where it is set: the TLS secrets of a report, appended by urllib3 under sentry-sdk
```

`network.outbound`:

```diff
-    - stun://stun.l.google.com:19302
-    - stun://stun1.l.google.com:19302
-    - stun://stun.cloudflare.com:3478
-    - stun://global.stun.twilio.com:3478
-    - "stun://{settings:ice_servers}"  # STUN and TURN
-    - "turn://{settings:ice_servers}"  # TURN
-    - udp://{ice:candidate}:*  # the daemon's ICE candidates, WebRTC data channel
-    - mqtts://broker.emqx.io:8883
-    - mqtts://broker.hivemq.com:8883
-    - mqtts://test.mosquitto.org:8886
-    - mqtts://broker-cn.emqx.io:8883
-    - udp://router.bittorrent.com:6881
-    - udp://dht.transmissionbt.com:6881
-    - udp://router.utorrent.com:6881
-    - udp://dht.libtorrent.org:25401
-    - udp://{dht:node}:*
-    - https://delegated-ipfs.dev:443/routing/v1
-    - wss://tracker.openwebtorrent.com:443
-    - wss://tracker.webtorrent.dev:443
-    - wss://tracker.novage.com.ua:443
-    - wss://tracker.peerweb.site:443
-    - wss://relay.damus.io:443
-    - wss://nos.lol:443
-    - wss://relay.primal.net:443
-    - wss://nostr.mom:443
-    - wss://relay.snort.social:443
-    - wss://offchain.pub:443
-    - wss://relay.nostr.net:443
-    - wss://relay.nos.social:443
-    - wss://relay.coinos.io:443
-    - udp://224.0.0.251:5353  # mDNS, by aioice: a daemon's candidate named `<name>.local`, resolved
-    - "https://{media:redirect}"  # by websockets: where a tracker or relay redirects, wss alone, at most WEBSOCKETS_MAX_REDIRECTS times
-    - "https://{proxy:url}"  # by httpx, websockets and paho-mqtt: the proxy a proxy variable or, on macOS, the system's proxy settings name, for a medium not exempted
+    - "https://{proxy:url}"  # by sentry-sdk, for a report
+    - "http://{sentry:spotlight}"  # by sentry-sdk, where SENTRY_SPOTLIGHT is set: each report, sent there as well
+    - "https://{sentry:spotlight}"
```

`network.listen`:

```diff
-    - udp://*:*  # a p2p route: its signalling (the Mainline DHT) as it is dialled, then ICE, DTLS and SCTP for as long as its connection lasts; and 5353 for mDNS while aioice resolves a candidate
```

`env.read`:

```diff
-    - HTTP_PROXY  # by Python's urllib, for httpx, websockets and paho-mqtt: every variable whose name ends in _proxy, in any case (mqtt_proxy among them); on macOS also the system's proxy settings
+    - HTTP_PROXY  # by Python's urllib, for sentry-sdk: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
-    - SSL_CERT_FILE  # by httpx and OpenSSL
+    - SSL_CERT_FILE  # by sentry-sdk
+    - REQUESTS_CA_BUNDLE  # the same, where SSL_CERT_FILE is not set
+    - CLIENT_CERT_FILE  # by sentry-sdk: a certificate of its own to show, and the key of it
+    - CLIENT_KEY_FILE
+    - SENTRY_ENVIRONMENT  # by sentry-sdk: what a report says it comes from
+    - SENTRY_DEBUG  # by sentry-sdk, as the next six
+    - SENTRY_KEEP_ALIVE
+    - SENTRY_PRINT_ENVELOPES
+    - SENTRY_USE_ENVIRONMENT
+    - SENTRY_TRACE
+    - SENTRY_BAGGAGE
+    - SENTRY_SPOTLIGHT  # an address each report is sent to as well
-    - SSL_CERT_DIR
-    - SSLKEYLOGFILE  # by Python's ssl
+    - SSLKEYLOGFILE  # by urllib3, under sentry-sdk
-    - WEBSOCKETS_MAX_REDIRECTS  # by websockets, as it is imported, as are the rest of these
-    - WEBSOCKETS_MAX_NUM_HEADERS
-    - WEBSOCKETS_MAX_LINE_LENGTH
-    - WEBSOCKETS_MAX_BODY_SIZE
-    - WEBSOCKETS_MAX_LOG_SIZE
-    - WEBSOCKETS_MAX_FRAGMENTS
-    - WEBSOCKETS_BACKOFF_INITIAL_DELAY
-    - WEBSOCKETS_BACKOFF_MIN_DELAY
-    - WEBSOCKETS_BACKOFF_MAX_DELAY
-    - WEBSOCKETS_BACKOFF_FACTOR
-    - WEBSOCKETS_USER_AGENT
-    - WEBSOCKETS_SERVER
-    - LD_LIBRARY_PATH  # by ctypes.util, for ld, where ldconfig finds no C library
-    - DYLD_FRAMEWORK_PATH  # by ctypes.util on macOS, as dyld does, as are the rest of these
-    - DYLD_LIBRARY_PATH
-    - DYLD_FALLBACK_FRAMEWORK_PATH
-    - DYLD_FALLBACK_LIBRARY_PATH
-    - DYLD_IMAGE_SUFFIX
```

`env.write`:

```diff
-    - LC_ALL  # C, on the commands ctypes.util runs
-    - LANG
```

`subprocess.exec`:

```diff
-    - /sbin/ldconfig  # by ctypes.util.find_library on Linux, as ifaddr (under aioice) finds the C library: ldconfig -p
-    - gcc  # the same, where ldconfig finds none: gcc, else cc, then objdump, else ld
-    - cc
-    - objdump
-    - ld
```

`subprocess.ipc`:

```diff
-    - "pipe://{ldconfig,gcc,cc,objdump,ld}"  # their output, read
```

## ADDED Requirements

### Requirement: REQ-TUI-004 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the TUI SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** `hmz tui` shows the epics of that daemon
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s
