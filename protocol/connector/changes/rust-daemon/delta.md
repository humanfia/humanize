# Two lines of the connector's contract that are not exact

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

## Inbound Contract Diff

N2, `hmz-connector.1.scd`:

```diff
-*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
+*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
```

## Outbound Effects Diff

```diff
 N1, in `filesystem.read`
+    - /proc/self/fd/*  # Linux: a daemon's socket whose path is too long for the system, through its directory held open
 N2, in `env.read`
-    - HUMANIZE_HOME
```

## ADDED Requirements

### Requirement: REQ-CON-007 Sockets with long paths

WHERE the system is Linux, the connector SHALL reach a daemon's socket whatever the length of its path.

#### Scenario: A deep machine directory
- **GIVEN** a daemon whose socket has a path of 150 bytes
- **WHEN** `hmz-connector stdio` is started with the same environment
- **THEN** it reaches that daemon
