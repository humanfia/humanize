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

- **What:** The header names the default of `XDG_CACHE_HOME`, which no line uses any more; `SSLKEYLOGFILE` is said to be for a `tcp` route, while only sentry-sdk goes by it; and the proxies and certificates that sentry-sdk goes by, for the reports a program turned on, are not listed though the TUI's manifest lists them.
- **Where:** `hmz-sdk-python/src/hmz/sdk/_internal/telemetry.py:234`; `hmz-sdk-python/src/hmz/sdk/_internal/trust/psk.py:255-263` makes a TLS context that goes by no `SSLKEYLOGFILE`; in sentry-sdk 2.71.0, `transport.py:570,582-600`; in urllib3 2.8.0, `util/ssl_.py:321`.
- **Python daemon:** Not to be compared.
- **If refused:** The manifest says less than is done: a fence drawn by it keeps the reports of a machine behind a proxy from leaving.
- **Advice:** Take it. Nothing changes in what is done.

## Inbound Contract Diff

None.

## Outbound Effects Diff

Header comments:

```diff
-# $HOME/.local/share, $HOME/.local/state, $HOME/.cache) where unset, and ${TMPDIR} for the
+# $HOME/.local/share, $HOME/.local/state) where unset, and ${TMPDIR} for the
-# The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
+# {proxy:url} is the proxy a proxy variable or, on macOS, the system's settings name; {tls:ca}
+# certifi's certificates, or those SSL_CERT_FILE names.
+# The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
```

`filesystem.read`:

```diff
+    - "{tls:ca}"  # by sentry-sdk, for a report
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
-    - SSLKEYLOGFILE  # by Python's ssl
+    - SSLKEYLOGFILE  # by urllib3, under sentry-sdk
```

## ADDED Requirements

### Requirement: REQ-SDK-008 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the SDK SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** a program opens a client on it
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s
