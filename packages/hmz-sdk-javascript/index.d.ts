/**
 * `@humanfia/hmz-sdk`: JavaScript / TypeScript JSON-RPC 2.0 and transport client for Humanize daemons.
 *
 * Layers, bottom up:
 * - {@link Pipe}: ordered byte carrier abstraction
 * - {@link Lines} / {@link encode}: NDJSON framing (up to {@link LONGEST} bytes per line)
 * - {@link Peer}: bidirectional JSON-RPC 2.0 session with cancellation and error mapping
 * - {@link Client} / {@link connect} / {@link reach}: route racing, reconnect backoff,
 *   idempotent write retries ({@link WRITES}), and resumable subscriptions
 * - {@link bridge} / {@link tauri}: pipe providers for `hmz-web` WebSockets and Tauri desktop IPC
 * - {@link local} / {@link registry} / {@link migrated}: local entry and IndexedDB daemon registry
 *
 * @packageDocumentation
 */

/** The JSON-RPC protocol version this client speaks (`session.hello`). */
export const PROTOCOL: string;

/** The longest NDJSON line, line feed aside, in bytes (32 MiB). */
export const LONGEST: 33554432;

/** The JSON-RPC and daemon error codes returned in {@link RpcError.code}. */
export const ERRORS: Readonly<{
  PARSE: -32700;
  INVALID_REQUEST: -32600;
  NO_METHOD: -32601;
  INVALID_PARAMS: -32602;
  INTERNAL: -32603;
  CANCELLED: -32800;
  REFUSED: 400;
  NOT_PAIRED: 401;
  FORBIDDEN: 403;
  NOT_FOUND: 404;
  CONFLICT: 409;
  NO_SUBSCRIPTION: 410;
  TOO_LARGE: 413;
  PROTOCOL: 426;
  UPSTREAM: 502;
  UNAVAILABLE: 503;
}>;

/**
 * Every daemon RPC method whose parameters accept an `idem` idempotency key.
 * {@link Client.call} attaches a fresh {@link idem} and retries once on {@link Dropped}, under
 * the same key.
 */
export const WRITES: Set<string>;

/** The recognized carrier route kinds. */
export type RouteKind = "unix" | "tcp" | "ssh" | "wsl" | "p2p";

/** Lifecycle states of a {@link Client} connection. */
export type ClientStateKind =
  | "idle"
  | "connecting"
  | "asking"
  | "installing"
  | "up"
  | "failed";

/** Current state and last status detail of a {@link Client}. */
export interface ClientState {
  state: ClientStateKind;
  detail: string;
}

/** A daemon entry stored by the client or {@link registry}. */
export interface DaemonEntry {
  /** Daemon name (`local` for the local daemon, or a remote name). */
  name: string;
  /** Carrier routes in the order they are tried. */
  routes: string[];
  /** Shared secret for untrusted (`tcp`, `p2p`) routes; omitted when not needed. */
  secret?: string;
}

/** Client identity sent in `session.hello`. */
export interface ClientInfo {
  name: string;
  kind: string;
}

/** Options passed to {@link Provider.open}. */
export interface ProviderOpenOptions {
  /** Reports intermediate carrier states (`connecting`, `asking`, `installing`). */
  state: (state: ClientStateKind, detail: string) => void;
  /** Resolves with whether to put the programs of Humanize on a remote host after reporting `asking`. */
  asked: () => Promise<boolean>;
  /** Aborts opening and closes the carrier. */
  signal: AbortSignal;
}

/** A transport provider capable of opening {@link Pipe} carriers for one or more route kinds. */
export interface Provider {
  /** Returns whether this provider can open `route`. */
  opens(route: string): boolean;
  /** Opens a carrier for `route`, passing `secret` (`""` if none) for untrusted routes. */
  open(route: string, secret: string, options: ProviderOpenOptions): Promise<Pipe>;
}

/** Inbound request and notification handlers for a {@link Peer}. */
export interface PeerHandlers {
  /** Handles an inbound JSON-RPC call; throw {@link RpcError} to refuse. */
  call?: (
    method: string,
    params: Record<string, unknown>,
    signal: AbortSignal,
  ) => unknown;
  /** Handles an inbound JSON-RPC notification (other than `session.cancel`). */
  notified?: (method: string, params: Record<string, unknown>) => void;
}

/** An established JSON-RPC session after `session.hello`. */
export interface Session {
  peer: Peer;
  /** The `session.hello` result object. */
  hello: Record<string, unknown>;
  /** The winning route that established this session. */
  route: string;
  handlers: PeerHandlers;
}

/** Per-call cancellation and timeout options. */
export interface CallOptions {
  /** Timeout in milliseconds before sending `session.cancel` and rejecting with `ERRORS.CANCELLED`. */
  timeout?: number;
  /** External abort signal. */
  signal?: AbortSignal;
}

/** Options for {@link reach}. */
export interface ReachOptions {
  client?: ClientInfo;
  state?: (state: ClientStateKind, detail: string) => void;
  handlers?: PeerHandlers;
  /** Called when an `ssh` route finds no program of Humanize; `gone` aborts if that route fails on its own. */
  asked?: (gone: AbortSignal) => Promise<boolean>;
  signal?: AbortSignal;
}

/** Options for {@link connect} and {@link Client}. */
export interface ConnectOptions {
  client?: ClientInfo;
  /** If `true`, automatically answers `asking` routes to put the programs of Humanize there without prompting. */
  install?: boolean;
}

/** Availability status of a registered epic artifact on the daemon. */
export type ArtifactStatus = "present" | "omitted" | "missing" | "damaged";

/** One registered artifact returned by {@link Client.artifacts} (`runs.artifacts`). */
export interface ArtifactEntry {
  name: string;
  size: number;
  digest: string;
  available: boolean;
  status: ArtifactStatus;
  type: string;
  reason?: string;
}

/** Verified artifact metadata and bytes returned by {@link Client.artifact}. */
export interface ArtifactContent {
  name: string;
  names: string[];
  digest: string;
  size: number;
  type: string;
  bytes: Uint8Array;
}

/** A saved execution machine record returned by `machines.list`. */
export interface MachineRecord {
  driver: string;
  name: string;
  config: Record<string, unknown>;
  workdir?: string;
  fallback?: string[];
  auto?: boolean;
  made?: string;
}

/** An env driver descriptor returned by `machines.drivers`. */
export interface MachineDriver {
  id: string;
  name: string;
  description: string;
  source: string;
  schema: Record<string, unknown> | null;
  discovers: boolean;
  [key: string]: unknown;
}

/** Parameters accepted by `machines.set`. */
export interface MachineSetParams {
  driver: string;
  name: string;
  config?: Record<string, unknown>;
  workdir?: string;
  fallback?: string[];
  auto?: boolean;
  replace?: boolean;
  workspace?: string;
}

/** Parameters accepted by `machines.remove`. */
export interface MachineRemoveParams {
  driver: string;
  name: string;
}

/** Parameters accepted by `machines.check`. */
export interface MachineCheckParams {
  driver: string;
  name?: string;
  config?: Record<string, unknown>;
  workdir?: string;
  fallback?: string[];
  workspace?: string;
}

/** Parameters accepted by `machines.discover`. */
export interface MachineDiscoverParams {
  driver: string;
  source?: string;
  workspace?: string;
}

/** Typed client family for the daemon `machines.*` RPC methods. */
export interface MachinesClient {
  list(
    params?: { driver?: string; workspace?: string },
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
  drivers(
    params?: { workspace?: string },
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
  set(
    params: MachineSetParams,
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
  remove(
    params: MachineRemoveParams,
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
  check(
    params: MachineCheckParams,
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
  discover(
    params: MachineDiscoverParams,
    options?: CallOptions,
  ): Promise<Record<string, unknown>>;
}

/** A resumable daemon subscription returned by {@link Client.attach} or {@link Client.notices}. */
export interface Subscription {
  /** Current subscription id on the active session, or `null` when detached. */
  readonly sub: string | null;
  /** Detaches (`epic.detach`) or unsubscribes (`notices.unsubscribe`). */
  close(): Promise<void>;
}

/** Options for {@link bridge}. */
export interface BridgeOptions {
  /** WebSocket origin (e.g. `ws://127.0.0.1:8080`); defaults to the current page origin. */
  base?: string;
  /** Custom `WebSocket` constructor; defaults to `globalThis.WebSocket`. */
  WebSocket?: typeof WebSocket;
}

/** Minimal Tauri runtime bridge (`window.__TAURI_INTERNALS__`) consumed by {@link tauri}. */
export interface TauriInternals {
  invoke(command: string, args?: Record<string, unknown>): Promise<unknown>;
  transformCallback(callback: (event: { payload: unknown }) => void): number;
}

/** Environment where the page is hosted, used by {@link local}. */
export type LocalPlatform = "web" | "macos" | "windows";

/** Persistent remote daemon registry backed by IndexedDB. */
export interface DaemonRegistry {
  /** Returns every stored remote daemon entry. */
  list(): Promise<DaemonEntry[]>;
  /** Adds a new remote daemon entry; rejects if `entry.name` is invalid, `local`, or taken. */
  add(entry: DaemonEntry): Promise<unknown>;
  /** Updates routes, secret, or name of an existing remote daemon entry. */
  update(
    name: string,
    changes: { name?: string; routes?: string[]; secret?: string },
  ): Promise<unknown>;
  /** Removes a stored remote daemon entry by name. */
  remove(name: string): Promise<unknown>;
}

/**
 * Ordered byte carrier abstraction between a {@link Provider} and a {@link Peer}.
 * Buffers bytes arriving before {@link Pipe.listen} is attached.
 */
export class Pipe {
  constructor(send: (bytes: Uint8Array) => void, close: () => void);
  /** Whether the pipe has ended. */
  readonly ended: boolean;
  /** Sends bytes to the remote peer if the pipe has not ended. */
  send(bytes: Uint8Array): void;
  /** Ends the pipe with `why` (default `"closed"`) and closes the underlying carrier. */
  close(why?: string): void;
  /** Subscribes to inbound byte chunks (replaying buffered chunks first) and closure. */
  listen(
    ondata: (bytes: Uint8Array) => void,
    onclose: (why: string) => void,
  ): void;
  /** Provider hook: feeds bytes received from the carrier. */
  feed(bytes: Uint8Array): void;
  /** Provider hook: marks the carrier as closed for `why`. */
  end(why: string): void;
}

/** Thrown by {@link encode} when a serialized JSON line exceeds {@link LONGEST} bytes. */
export class LineError extends Error {}

/**
 * Encodes a JSON value as a single UTF-8 NDJSON line terminated by `\n`.
 *
 * @throws {LineError} When the UTF-8 payload (excluding `\n`) exceeds {@link LONGEST} bytes.
 */
export function encode(value: object): Uint8Array;

/** Incremental NDJSON line splitter over arbitrary byte chunks. */
export class Lines {
  /** Non-null failure reason once a line exceeding {@link LONGEST} bytes is observed. */
  broken: string | null;
  /** Appends `bytes` and returns all complete lines (without trailing `\n`). */
  push(bytes: Uint8Array): Uint8Array[];
}

/** A JSON-RPC 2.0 error returned by the daemon or synthesized by the session. */
export class RpcError extends Error {
  code: number;
  data: Record<string, unknown> | undefined;
  constructor(code: number, message: string, data?: Record<string, unknown>);
}

/** Rejects pending calls when the underlying session closes before a response arrives. */
export class Dropped extends Error {}

/** Bidirectional JSON-RPC 2.0 session over a {@link Pipe}. */
export class Peer {
  /** Resolves with the closure reason once the session ends. */
  readonly closed: Promise<string>;
  /** Whether the session is still open. */
  readonly open: boolean;
  constructor(pipe: Pipe, handlers?: PeerHandlers);
  /**
   * Sends a JSON-RPC request and resolves with its `result`.
   * Rejects with {@link RpcError} or {@link Dropped}.
   */
  call(
    method: string,
    params?: Record<string, unknown>,
    options?: CallOptions,
  ): Promise<unknown>;
  /** Sends a JSON-RPC notification (no response expected). */
  notify(method: string, params?: Record<string, unknown>): void;
  /** Closes the session and its underlying pipe. */
  close(why?: string): void;
}

/**
 * Persistent daemon client that races routes, maintains a {@link Session} with exponential
 * reconnect backoff (1 s to 60 s), retries idempotent writes, and resumes subscriptions.
 */
export class Client {
  constructor(
    entry: DaemonEntry,
    providers: Provider[],
    options?: ConnectOptions,
  );
  /** Current connection state and last detail message. */
  readonly state: ClientState;
  /** The `session.hello` payload of the active session, or `null` when not `up`. */
  readonly hello: Record<string, unknown> | null;
  /** The routes configured for this daemon. */
  readonly routes: string[];
  /** Machine management RPC family (`machines.*`). */
  readonly machines: MachinesClient;
  /** Backward-compatible alias for {@link Client.machines}. */
  readonly runtimes: MachinesClient;
  /** Subscribes to state transitions; returns an unsubscribe function. */
  watch(fn: (state: ClientState) => void): () => void;
  /**
   * Calls `method` once the session is up. Methods in {@link WRITES} automatically receive
   * a fresh {@link idem} key and are retried once, under the same key, if the session drops
   * mid-flight.
   */
  call(
    method: string,
    params?: Record<string, unknown>,
    options?: CallOptions,
  ): Promise<unknown>;
  /**
   * Lists the files an epic registered (`runs.artifacts`), with verified availability status.
   */
  artifacts(name: string, options?: CallOptions): Promise<ArtifactEntry[]>;
  /**
   * Opens and reads one verified artifact blob (`runs.artifact` + chunked `files.read`).
   */
  artifact(
    name: string,
    digest: string,
    options?: CallOptions,
  ): Promise<ArtifactContent>;
  /**
   * Attaches to an epic (`epic.attach`), delivering `epic.event` messages to `told` and
   * automatically re-attaching with `since` across reconnections or lag.
   */
  attach(
    params: Record<string, unknown>,
    told: (message: Record<string, unknown>) => void,
    ended?: (why: string) => void,
  ): Promise<Subscription>;
  /**
   * Subscribes to daemon notices (`notices.subscribe`), delivering each notice to `told`
   * and resuming after the last received notice id across reconnections.
   */
  notices(
    told: (notice: Record<string, unknown>) => void,
    params?: { after?: number },
  ): Promise<Subscription>;
  /**
   * Answers pending `asking` routes on whether to put the programs of Humanize on the remote host.
   * Returns `true` if the client was asking.
   */
  answer(install: boolean): boolean;
  /** Closes the active session, rejects waiters, and stops reconnecting. */
  close(): void;
}

/** Generates a fresh 16-byte random base64url idempotency key. */
export function idem(): string;

/**
 * Races `entry.routes` once (250 ms stagger) and resolves with the first {@link Session}
 * whose `session.hello` succeeds, discarding all other routes.
 */
export function reach(
  entry: DaemonEntry,
  providers: Provider[],
  options?: ReachOptions,
): Promise<Session>;

/** Creates and starts a reconnecting {@link Client} for `entry`. */
export function connect(
  entry: DaemonEntry,
  providers: Provider[],
  options?: ConnectOptions,
): Client;

/**
 * Creates a {@link Provider} for `hmz-web` WebSockets (`/rpc` for `unix:`, `/dial` for
 * `ssh`, `wsl`, `tcp`, and `p2p`).
 */
export function bridge(options?: BridgeOptions): Provider;

/**
 * Creates a {@link Provider} backed by the desktop application's Tauri IPC commands
 * (`pipe_open`, `pipe_send`, `pipe_answer`, `pipe_close`) and events.
 */
export function tauri(internals?: TauriInternals): Provider;

/** Returns the {@link DaemonEntry} for the local daemon (`unix:` on web/macOS, `wsl` on Windows). */
export function local(where?: LocalPlatform): DaemonEntry;

/**
 * Migrates a legacy route string (stripping `stdio:` from `stdio:ssh:` / `stdio:wsl`),
 * returning `null` for removed route kinds.
 */
export function migrated(route: string): string | null;

/** Opens the browser IndexedDB registry (`hmz-daemons`) of remote daemons. */
export function registry(indexedDB?: IDBFactory): DaemonRegistry;

/** Parses the {@link RouteKind} of `route`, or returns `null` if invalid. */
export function routeKind(route: string): RouteKind | null;

/** Returns whether `route` uses an inherently trusted carrier (`unix`, `ssh`, `wsl`). */
export function trusted(route: string): boolean;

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

/**
 * Races `attempt` across `routes` staggered 250 ms apart (or immediately when all started
 * attempts fail), resolving with the first success and calling `discard` on late winners.
 */
export function race<T>(
  routes: string[],
  attempt: (route: string, signal: AbortSignal) => Promise<T>,
  discard: (won: T) => void,
): Promise<T>;
