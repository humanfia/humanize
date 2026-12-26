# Lines of the connector's contract that are not exact

Nothing here is in force. Each proposal can be taken or refused by itself. Code is named by its
path under `packages/hmz-connector/src`.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None.

## Proposals

### N1 A daemon's socket whose path is very long

- **What:** On Linux the connector reaches a socket whose path is over 107 bytes through its directory, held open.
- **Where:** `paths.rs:101-125`.
- **Before the migration:** The connector could not reach such a socket. The Python daemon served one there by changing its directory.
- **If refused:** Where the machine directory is very deep, the daemon runs and no connector reaches it.
- **Advice:** Take it.

### N2 `HUMANIZE_HOME` is not read

- **What:** The manifest and hmz-connector(1) say the connector reads `HUMANIZE_HOME`, which has only ever named an earlier home. It does not read it.
- **Where:** `paths.rs:26`; `effects.yaml:75`; `hmz-connector.1.scd:108`.
- **If refused:** Nothing breaks; the documents allow more than is done.
- **Advice:** Take it.

### N3 Proxy variables in small letters

- **What:** The connector goes by `http_proxy`, `https_proxy`, `all_proxy` and `no_proxy` too, where the same name in capitals is not set, for every way of finding the other side (nostr, WebTorrent, IPFS).
- **Where:** The IPFS medium does so already, by its library (`p2p/ipns.rs:35`, reqwest). nostr and WebTorrent read the capital names alone (`p2p/dialing.rs`, `proxy_for`, on the branch `unit/05e-p2p`) and are to be changed. `effects.yaml` and hmz-connector(1) name the capitals.
- **Before the migration:** IPFS as today; the other two went by no proxy.
- **If refused:** Where only the small names are set, as many systems do, nostr and WebTorrent go straight, which a network that needs a proxy blocks; and IPFS has to be made to ignore them.
- **Advice:** Take it.

## Inbound Contract Diff

N2, `hmz-connector.1.scd`:

```diff
-*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
+*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
```

N3, `hmz-connector.1.scd`:

```diff
 *HTTP_PROXY*, *HTTPS_PROXY*, *ALL_PROXY*, *NO_PROXY*
-	Proxy settings respected by signaling medium HTTP/WebSocket clients.
+	Proxy settings respected by signaling medium HTTP/WebSocket clients. The
+	same names in small letters are read where these are not set.
```

## Outbound Effects Diff

```diff
 N1, in `filesystem.read`
+    - /proc/self/fd/*  # Linux: a daemon's socket whose path is too long for the system, through its directory held open
 N2, in `env.read`
-    - HUMANIZE_HOME
 N3, in `env.read`
+    # http_proxy, https_proxy, all_proxy and no_proxy, which this file has no form for: each read where the same name in capitals is not set
```

## ADDED Requirements

### Requirement: REQ-CON-007 Sockets with long paths

WHERE the system is Linux, the connector SHALL reach a daemon's socket whatever the length of its path.

#### Scenario: A deep machine directory
- **GIVEN** a daemon whose socket has a path of 150 bytes
- **WHEN** `hmz-connector stdio` is started with the same environment
- **THEN** it reaches that daemon

### Requirement: REQ-CON-008 Proxies named in small letters

WHERE a proxy variable is set in small letters and not in capitals, the connector SHALL take it for every signaling medium as it takes the one in capitals.

#### Scenario: Only the small name is set
- **GIVEN** `https_proxy` naming a proxy, and none of the names in capitals set
- **WHEN** `hmz-connector` looks for the other side over nostr, WebTorrent and IPFS
- **THEN** each of its `https` and `wss` connections is asked of that proxy

#### Scenario: Both names are set
- **GIVEN** `HTTPS_PROXY` and `https_proxy` naming two proxies
- **WHEN** such a connection is made
- **THEN** it is asked of the one `HTTPS_PROXY` names
