# Proxies the connector takes in small letters

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None.

## Proposals

### N3 Proxy variables in small letters

- **What:** The connector goes by `http_proxy`, `https_proxy`, `all_proxy` and `no_proxy` too, where the same name in capitals is not set, for every way of finding the other side (nostr, WebTorrent, IPFS). One of the small names that names a proxy of a kind the connector has no way to use, a socks one as a rule, is left aside with one line of warning, and the connection goes straight as it does today. The same in capitals is refused, as it is today. D20 of the daemon's proposals asks the same for it.
- **Where:** The IPFS medium takes either spelling already, by its library (`hmz-connector/src/p2p/ipns.rs:35`, reqwest), but a proxy of another kind differently: built without socks, that library asks a socks proxy, in capitals or small, as if it were an http one, and the look-up fails with no word of why. So it is to be changed too, to leave aside or refuse as said above. nostr and WebTorrent read the capital names alone (`hmz-connector/src/p2p/dialing.rs`, `proxy_for`) and are to be changed. `effects.yaml` and hmz-connector(1) name the capitals.
- **Before the migration:** IPFS as today; the other two went by no proxy.
- **If refused:** Where only the small names are set, as many systems do, nostr and WebTorrent go straight, which a network that needs a proxy blocks; and IPFS has to be made to ignore them.
- **Advice:** Take it. Without the exception it would break what works: many systems set `all_proxy=socks5://...` in small letters, and nostr and WebTorrent would then find nobody; over IPFS nothing is found that way today.

## Inbound Contract Diff

N3, `hmz-connector.1.scd`:

```diff
 *HTTP_PROXY*, *HTTPS_PROXY*, *ALL_PROXY*, *NO_PROXY*
-	Proxy settings respected by signaling medium HTTP/WebSocket clients.
+	Proxy settings respected by signaling medium HTTP/WebSocket clients. The
+	same names in small letters are read where these are not set; one of those
+	that names neither an http nor an https proxy is left aside with a warning.
```

## Outbound Effects Diff

```diff
 N3, in `env.read`
+    # http_proxy, https_proxy, all_proxy and no_proxy, which this file has no form for: each read where the same name in capitals is not set
```

## ADDED Requirements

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
