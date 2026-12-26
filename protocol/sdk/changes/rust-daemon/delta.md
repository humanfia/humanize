# Lines of the SDK's manifest that say the wrong thing, and some it lacks

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None.

## Proposals

### S4 Lines that say the wrong thing, and some that are missing

- **What:** The header names the default of `XDG_CACHE_HOME`, which no line uses any more; `SSLKEYLOGFILE` is said to be for a `tcp` route, while only sentry-sdk goes by it; and the proxies and certificates that sentry-sdk goes by, for the reports a program turned on, are not listed though the TUI's manifest lists most of them. And sentry-sdk writes to standard error where `SENTRY_DEBUG` or `SENTRY_PRINT_ENVELOPES` is set, which the manifest denies.
- **Where:** `hmz-sdk-python/src/hmz/sdk/_internal/telemetry.py:234`; `hmz-sdk-python/src/hmz/sdk/_internal/trust/psk.py:255-263` makes a TLS context that goes by no `SSLKEYLOGFILE`; in sentry-sdk 2.71.0, `transport.py:570,582-600,769-781,1250`, `client.py:331-378`, `scope.py:531-550` and `spotlight.py:243`; in urllib3 2.8.0, `util/ssl_.py:321`.
- **Python daemon:** Not to be compared.
- **If refused:** The manifest says less than is done: a fence drawn by it keeps the reports of a machine behind a proxy from leaving.
- **Advice:** Take it. Nothing changes in what is done.

## Inbound Contract Diff

F7 of the flow's proposals, to be taken with it, `sdk/hmz/sdk/__init__.pyi`, `Hmz.run`:

```diff
-        point it declares the `Flow` as (by the function's name where the `Flow` was not
-        loaded as one). The object is never sent and nothing is imported here. `agents`
+        point it declares the `Flow` as (by the function's name where the `Flow` was not
+        loaded as one). A `Flow` that `hmz.flows.load` answered outside a flow worker is
+        sent as the ref it holds, which is read as `-f` reads it. The object is never sent
+        and nothing is imported here. `agents`
```

## Outbound Effects Diff

Header comments:

```diff
-# $HOME/.local/share, $HOME/.local/state, $HOME/.cache) where unset, and ${TMPDIR} for the
+# $HOME/.local/share, $HOME/.local/state) where unset, and ${TMPDIR} for the
-# The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
+# {proxy:url} is the proxy a proxy variable or, on macOS, the system's settings name; {tls:ca}
+# certifi's certificates, or those SSL_CERT_FILE or REQUESTS_CA_BUNDLE names.
+# The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
```

`filesystem.read`:

```diff
+    - "{tls:ca}"  # by sentry-sdk, for a report
+    - ${CLIENT_CERT_FILE}  # the same
+    - ${CLIENT_KEY_FILE}
```

`filesystem.write`:

```diff
-    - ${SSLKEYLOGFILE}  # where it is set: the TLS secrets of a `tcp` route, appended by Python's ssl
+    - ${SSLKEYLOGFILE}  # where it is set: the TLS secrets of a report, appended by urllib3 under sentry-sdk
```

`network.outbound`:

```diff
+    - "https://{proxy:url}"  # by sentry-sdk, for a report
+    - "http://{proxy:url}"
```

`env.read`:

```diff
+    - HTTP_PROXY  # by Python's urllib, for sentry-sdk: every variable whose name ends in _proxy, in any case; on macOS also the system's proxy settings
+    - HTTPS_PROXY
+    - ALL_PROXY
+    - NO_PROXY
+    - REQUEST_METHOD  # by Python's urllib, beside those
+    - SSL_CERT_FILE  # by sentry-sdk
+    - REQUESTS_CA_BUNDLE  # the same, where SSL_CERT_FILE is not set
+    - CLIENT_CERT_FILE  # by sentry-sdk: a certificate of its own to show, and the key of it
+    - CLIENT_KEY_FILE
+    - SENTRY_ENVIRONMENT  # by sentry-sdk: what a report says it comes from
+    - SENTRY_DEBUG  # by sentry-sdk, as the next six; this one and SENTRY_PRINT_ENVELOPES have it write to standard error
+    - SENTRY_KEEP_ALIVE
+    - SENTRY_PRINT_ENVELOPES
+    - SENTRY_USE_ENVIRONMENT
+    - SENTRY_TRACE
+    - SENTRY_BAGGAGE
+    - SENTRY_SPOTLIGHT  # looked at and not gone by: a report goes to one address alone
-    - SSLKEYLOGFILE  # by Python's ssl
+    - SSLKEYLOGFILE  # by urllib3, under sentry-sdk
```

`observability.stderr`:

```diff
-  stderr: false
+  stderr: true  # by sentry-sdk, where SENTRY_DEBUG or SENTRY_PRINT_ENVELOPES is set
```

## ADDED Requirements

### Requirement: REQ-SDK-008 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the SDK SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** a program opens a client on it
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s
