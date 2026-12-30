# Delta: target architecture, `sdk-js`

Every clause and every item ends with the number of the unit that applies it, which is 3 for all.

## Compatibility

- **Level:** `additive`
- **Migration:** none required.

## Inbound Contract Diff

### `protocol/sdk-js/sdk/index.d.ts` (unit 3)

- Replace (unit 3)

```ts
 * - {@link bridge} / {@link tauri}: pipe providers for `hmz web` WebSockets and Tauri desktop IPC
```

  by

```ts
 * - {@link bridge} / {@link tauri}: pipe providers for `hmz-web` WebSockets and Tauri desktop IPC
```

- Replace (unit 3)

```ts
  /** Resolves with whether to install `hmz` on a remote host after reporting `asking`. */
```

  by

```ts
  /** Resolves with whether to put the programs of Humanize on a remote host after reporting `asking`. */
```

- Replace (unit 3)

```ts
  /** If `true`, automatically answers `asking` routes to install `hmz` without prompting. */
```

  by

```ts
  /** If `true`, automatically answers `asking` routes to put the programs of Humanize there without prompting. */
```

- Replace (unit 3)

```ts
   * Answers pending `asking` routes on whether to install `hmz` on the remote host.
```

  by

```ts
   * Answers pending `asking` routes on whether to put the programs of Humanize on the remote host.
```

- Replace (unit 3)

```ts
 * Creates a {@link Provider} for `hmz web` WebSockets (`/rpc` for `unix:`, `/dial` for
```

  by

```ts
 * Creates a {@link Provider} for `hmz-web` WebSockets (`/rpc` for `unix:`, `/dial` for
```

- After (unit 3)

```ts
export function trusted(route: string): boolean;
```

  insert

```ts
/**
 * Has every message this package makes from now on said by `fn`, in place of English.
 *
 * `fn` is given the English text, `{name}` where a value goes and, after `@@`, a note that tells
 * two equal texts apart and is not to be shown; and the values by name. What it returns is used
 * as it is. What a daemon or a carrier says is not given to it. A later call replaces `fn`.
 */
export function translated(
  fn: (key: string, vars?: Record<string, unknown>) => string,
): void;

/** Encodes bytes as base64 with padding (RFC 4648, section 4). */
export function toBase64(bytes: Uint8Array): string;

/**
 * Decodes base64 or base64url, with or without padding.
 *
 * @throws When `text` is neither.
 */
export function fromBase64(text: string): Uint8Array;
```

## Outbound Effects Diff

`protocol/sdk-js/effects.yaml`: no change.

## ADDED Requirements

### Requirement: REQ-SDKJS-006 Messages in the program's own words (unit 3)

WHERE a program gave `translated` a function, the `@humanfia/hmz-sdk` package SHALL take the text of every message it makes itself from that function, called with the English text and its values.

#### Scenario: A translator given
- **GIVEN** `translated((key) => key.toUpperCase())` was called
- **WHEN** a client is connected with the route `nowhere`
- **THEN** the message of its failure is in capitals

#### Scenario: None given
- **GIVEN** `translated` was not called
- **WHEN** the same client is connected
- **THEN** its message is `nowhere is not a route.`

#### Scenario: What a daemon said
- **GIVEN** the same translator
- **WHEN** a daemon refuses a call
- **THEN** the `message` of the `RpcError` is the daemon's, unchanged

### Requirement: REQ-SDKJS-007 Base64 as it comes (unit 3)

WHEN `fromBase64` is given base64 or base64url, with or without padding, the `@humanfia/hmz-sdk` package SHALL return the bytes that it encodes.

#### Scenario: Base64url without padding
- **WHEN** `fromBase64('-_8')` is called
- **THEN** it returns the bytes `251` and `255`

#### Scenario: No base64
- **WHEN** `fromBase64('*')` is called
- **THEN** it throws

### Requirement: REQ-SDKJS-008 Modules that a browser loads as they are (unit 3)

The modules that the `@humanfia/hmz-sdk` package publishes SHALL import nothing but one another, each by a relative path that ends in `.js`.

#### Scenario: Copied into a page
- **GIVEN** the files of `src/` copied unchanged into a directory that a web server serves
- **WHEN** a page imports `index.js` from it with no bundler and no import map
- **THEN** every export declared in `protocol/sdk-js/sdk/index.d.ts` is there

## ADDED Invariants

### Invariant: INV-SDKJS-003 Base64 round trip (unit 3)
- **Category:** `integrity`
- **Verification:** `pbt`

The `@humanfia/hmz-sdk` package SHALL return from `fromBase64(toBase64(bytes))` the same bytes for every `Uint8Array`.
