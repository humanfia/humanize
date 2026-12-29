// One daemon as the page reaches it: its routes raced
// through the pipe providers the page has, the first session to answer `session.hello` kept, the
// session tried again with backoff whenever it drops or fails, every
// subscription attached again with `since` once it is back, and every write given an `idem`.

import { t } from './i18n.js'
import { Dropped, ERRORS, Peer, RpcError } from './peer.js'
import { onAbort, toBase64url } from './pipe.js'
import { race, routeKind, trusted } from './routes.js'
import { WRITES } from './writes.js'

/** The protocol version this client speaks. */
export const PROTOCOL = '4.16.0'

/**
 * How long a carrier and its `session.hello` may take, but while hmz is asked about or installed.
 */
const OPENING = 30000

/**
 * The first wait before trying a daemon again, and the longest.
 */
const FIRST = 1000
const LONGEST = 60000

/** Why an epic subscription that fell behind ended. */
const BEHIND = 'too far behind; attach again'

/**
 * What an attach is refused with, 409, where its host closed as it was attached to; how many times
 * it is asked for then, and the wait between: a host on its way out is gone the next time.
 */
const CLOSED = 'this host has closed'
const ATTACHES = 3
const AGAIN = 500

/**
 * @typedef {object} DaemonEntry A daemon as the page keeps it.
 * @property {string} name
 * @property {string[]} routes In the order they are tried.
 * @property {string} [secret] The secret of the daemon, which its `tcp` and `p2p` routes are
 *   opened with; none where absent.
 *
 * @typedef {object} Provider What opens carriers of some routes for the page.
 * @property {(route: string) => boolean} opens Whether it opens this route.
 * @property {(route: string, secret: string, options: {state: (state: string, detail: string) => void,
 *   asked: () => Promise<boolean>, signal: AbortSignal}) =>
 *   Promise<import('./pipe.js').Pipe>} open
 *   Opens one, telling `state` `connecting`, `asking` or `installing` and what was said last until
 *   it is open; closes it and rejects once `signal` aborts. Having told `asking` -- no hmz is on
 *   the route's machine -- it gives its carrier what
 *   `asked` resolves with: whether to install it. `secret` is the daemon's, '' where it has none,
 *   which an untrusted route is opened with.
 *
 * @typedef {object} Session
 * @property {Peer} peer
 * @property {object} hello What `session.hello` answered.
 * @property {string} route The route it is over.
 * @property {{notified?: (method: string, params: object) => void}} handlers
 */

/** A fresh `idem`: 16 random bytes in base64url. */
export function idem() {
  return toBase64url(crypto.getRandomValues(new Uint8Array(16)))
}

/**
 * Races a daemon's routes once and resolves with the first session whose `session.hello` answers,
 * or rejects with the failure of
 * the last route to fail.
 *
 * @param {DaemonEntry} entry
 * @param {Provider[]} providers
 * @param {{client?: {name: string, kind: string}, state?: (state: string, detail: string) => void,
 *   handlers?: Session['handlers'], asked?: (gone: AbortSignal) => Promise<boolean>,
 *   signal?: AbortSignal}} [options] `asked`, whether to install hmz on a machine that has none:
 *   no, where there is nobody to ask; `gone` aborts once the route that asked has failed by
 *   itself, and waits on no answer. `signal` gives every route up once it aborts.
 * @returns {Promise<Session>}
 */
export function reach(entry, providers, { client = { name: '', kind: 'web' }, state = () => {}, handlers, asked = async () => false, signal: closed } = {}) {
  return race(entry.routes, attempt, (session) => session.peer.close(t('Another route was reached first.')))

  /** @param {string} route @param {AbortSignal} signal */
  async function attempt(route, signal) {
    if (closed?.aborted) throw new Error(t('Given up.'))
    if (!routeKind(route)) throw new Error(t('{route} is not a route.', { route }))
    const provider = providers.find((one) => one.opens(route))
    if (!provider) throw new Error(t('{route} cannot be reached from here.', { route }))
    // An untrusted carrier is opened with the daemon's secret alone.
    if (!entry.secret && !trusted(route)) throw new Error(t('{route} needs the secret of the daemon it reaches.', { route }))
    const late = new AbortController()
    let timer
    const arm = () => {
      clearTimeout(timer)
      timer = setTimeout(() => late.abort(), OPENING)
    }
    arm()
    const given = AbortSignal.any([signal, late.signal, ...(closed ? [closed] : [])])
    const gone = new AbortController()
    let held = false
    let stop = () => {}
    /** @type {Peer | null} */
    let peer = null
    try {
      const pipe = await provider.open(route, entry.secret ?? '', {
        signal: given,
        // A route given up says nothing more, and nobody is asked about it.
        asked: () => (given.aborted ? new Promise(() => {}) : asked(gone.signal)),
        state: (now, detail) => {
          if (given.aborted) return
          // The 30 seconds wait while hmz is asked about and installed, and start afresh after.
          const holds = now === 'asking' || now === 'installing'
          if (holds) clearTimeout(timer)
          else if (held) arm()
          held = holds
          state(now, detail)
        },
      })
      peer = new Peer(pipe, handlers ?? {})
      const opened = peer
      stop = onAbort(given, () => opened.close(t('Given up.')))
      if (held) arm()
      const hello = await peer.call('session.hello', { protocol: PROTOCOL, client })
      return { peer, hello, route, handlers: handlers ?? {} }
    } catch (error) {
      peer?.close(t('Not reached.'))
      // Failed by itself, it waits on no answer any more.
      if (!given.aborted) gone.abort()
      if (late.signal.aborted) throw new Error(t('{route} did not open within 30 seconds.', { route }))
      throw error
    } finally {
      clearTimeout(timer)
      stop()
    }
  }
}

/**
 * Reaches a daemon, and keeps reaching it until closed.
 *
 * @param {DaemonEntry} entry
 * @param {Provider[]} providers
 * @param {{client?: {name: string, kind: string}, install?: boolean}} [options]
 *   `client` as `session.hello` says it; `install`, true where the user has said
 *   already to install hmz on this daemon's machine, which is then not asked again.
 */
export function connect(entry, providers, options = {}) {
  return new Client(entry, providers, options)
}

/**
 * @typedef {object} Subscription
 * @property {string | null} sub Its `sub` on the session it is open on now.
 * @property {() => Promise<void>} close Detaches or unsubscribes.
 */

export class Client {
  #entry
  #providers
  #options
  /** @type {Session | null} */
  #session = null
  #state = { state: 'idle', detail: '' }
  /** @type {Set<(state: {state: string, detail: string}) => void>} */
  #watchers = new Set()
  /** @type {Set<{resolve: (session: Session) => void, reject: (error: Error) => void}>} */
  #waiting = new Set()
  /** @type {Set<object>} Every subscription held. */
  #subs = new Set()
  #closed = false
  #wake = () => {}
  /** Whether the user has said to install hmz on the daemon's machine. */
  #install
  /** Each route waiting to be told whether to. */
  #asks = new Set()
  /** What the route that asked last said. */
  #asked = ''
  /** Whether the user said not to, in the reach going. */
  #declined = false
  /** Aborted once this is closed: every route being opened is given up. */
  #gone = new AbortController()
  /** Cached machine management RPC family (`machines.*`). */
  #machines

  /**
   * @param {DaemonEntry} entry
   * @param {Provider[]} providers
   * @param {{client?: {name: string, kind: string}, install?: boolean}} options
   */
  constructor(entry, providers, options) {
    this.#entry = { ...entry }
    this.#providers = providers
    this.#options = options
    this.#install = options.install === true
    this.#machines = Object.freeze({
      list: (params = {}, callOptions) => this.call('machines.list', params, callOptions),
      drivers: (params = {}, callOptions) => this.call('machines.drivers', params, callOptions),
      set: (params, callOptions) => this.call('machines.set', params, callOptions),
      remove: (params, callOptions) => this.call('machines.remove', params, callOptions),
      check: (params, callOptions) => this.call('machines.check', params, callOptions),
      discover: (params, callOptions) => this.call('machines.discover', params, callOptions),
    })
    this.#run()
  }

  /** Machine management RPC family (`machines.*`). */
  get machines() {
    return this.#machines
  }

  /** Backward-compatible alias for {@link Client.machines}. */
  get runtimes() {
    return this.#machines
  }

  /** The daemon's state and what was said last. */
  get state() {
    return this.#state
  }

  /** What `session.hello` answered on the session up now, or null. */
  get hello() {
    return this.#session?.hello ?? null
  }

  /** The routes it is reached over. */
  get routes() {
    return this.#entry.routes
  }

  /**
   * Tells `fn` the state each time it changes, until what it returns is called.
   *
   * @param {(state: {state: string, detail: string}) => void} fn
   */
  watch(fn) {
    this.#watchers.add(fn)
    return () => this.#watchers.delete(fn)
  }

  /**
   * Calls a method once the session is up. A write is given a fresh `idem` unless it carries one,
   * and is sent again with it, once, on the next session where the session drops under it.
   * Rejects with 503 at once where the daemon is `failed`.
   *
   * @param {string} method
   * @param {object} [params]
   * @param {{timeout?: number, signal?: AbortSignal}} [options]
   */
  async call(method, params, { timeout, signal } = {}) {
    if (WRITES.has(method) && params?.idem === undefined) params = { ...params, idem: idem() }
    const signals = [signal, timeout === undefined ? undefined : AbortSignal.timeout(timeout)].filter((one) => one !== undefined)
    const until = signals.length ? AbortSignal.any(signals) : undefined
    for (let retried = false; ; retried = true) {
      const session = await this.#ready(until)
      try {
        return await session.peer.call(method, params, { signal: until })
      } catch (error) {
        if (!(error instanceof Dropped) || retried || params?.idem === undefined) throw error
      }
    }
  }

  /**
   * Lists the files an epic registered (`runs.artifacts`), with verified availability status.
   *
   * @param {string} name
   * @param {{timeout?: number, signal?: AbortSignal}} [options]
   */
  async artifacts(name, options = {}) {
    const result = await this.call('runs.artifacts', { name }, options)
    return Array.isArray(result?.artifacts) ? result.artifacts : []
  }

  /**
   * Opens and reads one verified artifact blob (`runs.artifact` + chunked `files.read`).
   *
   * @param {string} name
   * @param {string} digest
   * @param {{timeout?: number, signal?: AbortSignal}} [options]
   */
  async artifact(name, digest, options = {}) {
    const CHUNK = 1 << 20
    const meta = await this.call('runs.artifact', { name, digest }, options)
    const handle = String(meta.handle)
    const size = Number(meta.size) || 0
    const parts = []
    let offset = 0
    try {
      while (offset < size) {
        const part = await this.call('files.read', { handle, offset, length: CHUNK }, options)
        const raw = atob(String(part.data || ''))
        const chunk = new Uint8Array(raw.length)
        for (let i = 0; i < raw.length; i += 1) chunk[i] = raw.charCodeAt(i)
        if (!chunk.length) break
        parts.push(chunk)
        offset += chunk.length
        if (part.eof) break
      }
    } finally {
      this.call('files.close', { handle }).catch(() => {})
    }
    const bytes = new Uint8Array(offset)
    let pos = 0
    for (const chunk of parts) {
      bytes.set(chunk, pos)
      pos += chunk.length
    }
    return {
      name: String(meta.name || digest),
      names: Array.isArray(meta.names) ? meta.names.map(String) : [],
      digest: String(meta.digest || digest),
      size,
      type: String(meta.type || 'application/octet-stream'),
      bytes,
    }
  }

  /**
   * Attaches to an epic (`epic.attach`), telling `told` each
   * message of it, and attaches again with `since` after each reconnection. Asked again, a few
   * times, where its host has just closed.
   *
   * @param {object} params Those of `epic.attach`.
   * @param {(message: object) => void} told
   * @param {(why: string) => void} [ended] Told where the subscription ended on its own: `gone`, or
   *   an attach again refused.
   * @returns {Promise<Subscription>}
   */
  attach(params, told, ended) {
    return this.#subscribe({ kind: 'epic', params, told, ended, epoch: null, seq: null })
  }

  /**
   * Follows the daemon's notices (`notices.subscribe`),
   * telling `told` each, and subscribes again after the last heard after each reconnection, and
   * where it fell behind.
   *
   * @param {(notice: object) => void} told
   * @param {{after?: number}} [params]
   * @returns {Promise<Subscription>}
   */
  notices(told, params = {}) {
    return this.#subscribe({ kind: 'notices', params, told, ended: undefined, last: params.after ?? null })
  }

  /**
   * Answers a daemon that is `asking`, every route of it that waits: yes is kept for as long as
   * this client is; no fails those routes, and every route that finds no hmz in the reach going,
   * and is not kept. Does nothing where it is not asking.
   *
   * @param {boolean} install
   * @returns {boolean} Whether it was asking.
   */
  answer(install) {
    if (!this.#asks.size) return false
    if (install) this.#install = true
    else this.#declined = true
    const asks = [...this.#asks]
    this.#asks.clear()
    this.#set('connecting', this.#state.detail)
    for (const told of asks) told(install)
    return true
  }

  /** Closes the session and stops reaching the daemon. */
  close() {
    if (this.#closed) return
    this.#closed = true
    this.#gone.abort()
    this.#asks.clear()
    this.#wake()
    this.#session?.peer.close(t('Closed.'))
    this.#session = null
    for (const waiter of this.#waiting) waiter.reject(new Dropped(t('Closed.')))
    this.#waiting.clear()
    this.#subs.clear()
    this.#set('idle', '')
  }

  async #run() {
    let wait = FIRST
    while (!this.#closed) {
      this.#declined = false
      this.#set('connecting', this.#state.detail)
      /** @type {Session['handlers'] & {subs: Map<string, object>, early: Map<string, object[]>}} */
      const handlers = { subs: new Map(), early: new Map() }
      handlers.notified = (method, params) => this.#notified(handlers, method, params)
      try {
        const session = await reach(this.#entry, this.#providers, {
          client: this.#options.client,
          signal: this.#gone.signal,
          // While a route asks, the daemon is `asking`, whatever its other routes say meanwhile.
          state: (state, detail) => {
            if (state === 'asking') this.#asked = detail
            else if (!this.#asks.size) this.#set(state, detail)
          },
          asked: (gone) => {
            if (this.#install) return Promise.resolve(true)
            // A no stands for the reach it was said in: its other routes are not asked about.
            if (this.#declined) return Promise.resolve(false)
            this.#set('asking', this.#asked)
            return new Promise((resolve) => {
              this.#asks.add(resolve)
              // The route that asked failed by itself: nothing waits on its question.
              onAbort(gone, () => {
                if (this.#asks.delete(resolve) && !this.#asks.size) this.#set('connecting', '')
              })
            })
          },
          handlers,
        })
        // Reached over another route, nothing is asked any more.
        this.#asks.clear()
        if (this.#closed) {
          session.peer.close(t('Closed.'))
          return
        }
        wait = FIRST
        this.#session = session
        this.#set('up', '')
        for (const waiter of this.#waiting) waiter.resolve(session)
        this.#waiting.clear()
        await Promise.all([...this.#subs].map((one) => this.#resume(one, session)))
        const why = await session.peer.closed
        this.#session = null
        if (this.#closed) return
        this.#set('connecting', why)
      } catch (error) {
        if (this.#closed) return
        this.#asks.clear()
        this.#set('failed', error.message)
        const refused = new RpcError(ERRORS.UNAVAILABLE, error.message)
        for (const waiter of this.#waiting) waiter.reject(refused)
        this.#waiting.clear()
        // A client refused for its version calls nothing more.
        if (error instanceof RpcError && error.code === ERRORS.PROTOCOL) return
        // Nor is a daemon whose machine the user said not to install hmz on reached again by
        // itself.
        if (this.#declined) return
      }
      await new Promise((resolve) => {
        const timer = setTimeout(resolve, wait)
        this.#wake = () => (clearTimeout(timer), resolve(undefined))
      })
      wait = Math.min(wait * 2, LONGEST)
    }
  }

  /** @param {AbortSignal} [signal] @returns {Promise<Session>} */
  #ready(signal) {
    if (this.#closed) return Promise.reject(new Dropped(t('Closed.')))
    if (this.#session?.peer.open) return Promise.resolve(this.#session)
    if (this.#state.state === 'failed') return Promise.reject(new RpcError(ERRORS.UNAVAILABLE, this.#state.detail))
    return new Promise((resolve, reject) => {
      const waiter = {
        resolve: (session) => (stop(), resolve(session)),
        reject: (error) => (stop(), reject(error)),
      }
      const stop = onAbort(signal, () => {
        this.#waiting.delete(waiter)
        reject(new RpcError(ERRORS.CANCELLED, t('The call was cancelled.')))
      })
      this.#waiting.add(waiter)
    })
  }

  async #subscribe(one) {
    const session = await this.#ready()
    await this.#open(one, session)
    this.#subs.add(one)
    return {
      get sub() {
        return one.sub
      },
      close: async () => {
        if (!this.#subs.delete(one)) return
        const now = this.#session
        if (!now || now !== one.session || !now.peer.open) return
        now.handlers.subs.set(one.sub, null)
        await now.peer.call(one.kind === 'epic' ? 'epic.detach' : 'notices.unsubscribe', { sub: one.sub }).catch(() => {})
      },
    }
  }

  /**
   * Opens a subscription on a session, resuming where it left off.
   */
  async #open(one, session) {
    let params = one.params
    if (one.kind === 'epic' && one.epoch !== null && one.seq !== null) params = { ...params, since: { epoch: one.epoch, seq: one.seq } }
    if (one.kind === 'notices' && one.last !== null) params = { after: one.last }
    const result = /** @type {{sub: string, last?: number}} */ (
      await (one.kind === 'epic' ? this.#attached(one, session, params) : session.peer.call('notices.subscribe', params))
    )
    if (one.kind === 'notices' && one.last === null) one.last = result.last ?? null
    if (one.kind === 'epic') {
      // Attached again, it is to the slot attached to, not to a new slot or scratch directory.
      const { scratch, since, ...kept } = one.params
      one.params = { ...kept, workspace: result.workspace, slot: result.slot }
    }
    one.sub = result.sub
    one.session = session
    const handlers = /** @type {any} */ (session.handlers)
    handlers.subs.set(result.sub, one)
    const early = handlers.early.get(result.sub) ?? []
    handlers.early.delete(result.sub)
    for (const params of early) this.#deliver(handlers, one, params)
  }

  /**
   * Asks for an attach, and again where its host has just closed: that one took nobody on, and the
   * daemon starts another where one is needed. Not for a subscription closed meanwhile.
   */
  async #attached(one, session, params) {
    const resumed = this.#subs.has(one)
    for (let tried = 1; ; tried += 1) {
      try {
        return await session.peer.call('epic.attach', params)
      } catch (error) {
        if (tried === ATTACHES || error.code !== ERRORS.CONFLICT || error.message !== CLOSED) throw error
        await new Promise((resolve) => setTimeout(resolve, AGAIN))
        if (resumed && !this.#subs.has(one)) throw error
      }
    }
  }

  async #resume(one, session) {
    try {
      await this.#open(one, session)
    } catch (error) {
      if (error instanceof Dropped || !this.#subs.delete(one)) return
      one.ended?.(error.message)
    }
  }

  /** Tells each event to its subscription; an event of a `sub` not yet answered waits for it. */
  #notified(handlers, method, params) {
    if (method !== 'epic.event' && method !== 'notices.event') return
    if (handlers.subs.has(params.sub)) {
      const one = handlers.subs.get(params.sub)
      if (one) this.#deliver(handlers, one, params)
    } else if (handlers.early.has(params.sub)) handlers.early.get(params.sub).push(params)
    else handlers.early.set(params.sub, [params])
  }

  #deliver(handlers, one, params) {
    const behind = one.kind === 'epic' ? params.message.type === 'gone' && params.message.why === BEHIND : params.gone !== undefined
    if (behind) {
      // Fallen behind: attached again with `since`, or subscribed again after the last heard.
      handlers.subs.set(params.sub, null)
      if (this.#session) this.#resume(one, this.#session)
      return
    }
    if (one.kind === 'epic') {
      const message = params.message
      if (message.type === 'welcome') one.epoch = message.epoch
      if (typeof message.seq === 'number') one.seq = message.seq
      one.told(message)
      if (message.type === 'gone') {
        handlers.subs.set(params.sub, null)
        if (this.#subs.delete(one)) one.ended?.(message.why)
      }
      return
    }
    if (typeof params.notice?.id === 'number') one.last = params.notice.id
    one.told(params.notice)
  }

  #set(state, detail) {
    if (this.#state.state === state && this.#state.detail === detail) return
    this.#state = { state, detail }
    for (const fn of this.#watchers) fn(this.#state)
  }
}
