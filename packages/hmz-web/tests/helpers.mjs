// Fakes the RPC client's tests share: an in-memory duplex of two pipes, a daemon that answers a
// few methods over one, a provider that opens pipes to it, the desktop app's internals that open
// its pipes to it, and an IndexedDB held in memory.

import { after } from 'node:test'

import { Peer, Pipe, RpcError } from '../src/hmz/web/static/rpc/index.js'
import { toBase64 } from '../src/hmz/web/static/rpc/pipe.js'

/** Two pipes, each carrying to the other, as a carrier would: asynchronously and in order. */
export function duplex() {
  /** @type {Pipe} */
  let a
  /** @type {Pipe} */
  let b
  a = new Pipe(
    (bytes) => queueMicrotask(() => b.feed(bytes.slice())),
    () => queueMicrotask(() => b.end('The other side closed.')),
  )
  b = new Pipe(
    (bytes) => queueMicrotask(() => a.feed(bytes.slice())),
    () => queueMicrotask(() => a.end('The other side closed.')),
  )
  return [a, b]
}

/** Resolves after `ms` milliseconds. */
export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

/**
 * Ends the process of a test file whose page goes on reading, which keeps node up: once the runner
 * has said how the tests went, for one ended before that is taken to have passed.
 */
export const ends = () => after(() => void setTimeout(() => process.exit(), 200))

/** Resolves once `check` holds, looking every few milliseconds, or rejects after `ms`. */
export async function until(check, ms = 5000) {
  const end = Date.now() + ms
  while (!check()) {
    if (Date.now() > end) throw new Error('Waited too long.')
    await sleep(5)
  }
}

/**
 * A daemon with one epic and its notices, kept across sessions: every call it is made is in
 * `calls`, every session it served in `sessions`. `methods` adds or replaces methods.
 *
 * @param {{machine?: string, methods?: Record<string, (params: object, peer: Peer) => unknown>}} [options]
 */
export function daemon({ machine = 'here', methods = {} } = {}) {
  const state = {
    machine,
    epoch: 'e1',
    records: [],
    notices: [],
    /** @type {{method: string, params: object}[]} */
    calls: [],
    /** @type {{peer: Peer, subs: Map<string, string>}[]} */
    sessions: [],
    /** Adds a history record and sends it to every attached session. */
    record(text) {
      const record = { type: 'said', seq: state.records.length + 1, run: 1, text }
      state.records.push(record)
      for (const { peer, subs } of state.sessions)
        for (const [sub, kind] of subs) if (kind === 'epic' && peer.open) peer.notify('epic.event', { sub, message: record })
    },
    /** Adds a notice and sends it to every subscribed session. */
    notice(text) {
      const notice = { id: state.notices.length + 1, kind: 'done', text }
      state.notices.push(notice)
      for (const { peer, subs } of state.sessions)
        for (const [sub, kind] of subs) if (kind === 'notices' && peer.open) peer.notify('notices.event', { sub, notice })
    },
    /** Serves one session over `pipe`. */
    serve(pipe) {
      const subs = new Map()
      let next = 0
      const session = { peer: /** @type {Peer} */ (/** @type {unknown} */ (null)), subs }
      const own = {
        'session.hello': (params) => {
          if (params.protocol.split('.')[0] !== '4') throw new RpcError(426, 'held for frontends by a newer Humanize; `hmz` of it reads it', { protocol: '3.0.0' })
          return { version: '0.0.0', protocol: '4.0.0', machine: state.machine, wsl: null, newer: '', device: 'local' }
        },
        echo: (params) => params,
        'epic.attach': (params, peer) => {
          const sub = `s${++next}`
          subs.set(sub, 'epic')
          setTimeout(() => {
            const since = params.since
            const from = since && since.epoch === state.epoch ? since.seq : 0
            const send = (message) => peer.notify('epic.event', { sub, message })
            send({ type: 'welcome', epoch: state.epoch, client: 'c', workspace: '/w', slot: '' })
            for (const record of state.records.slice(from)) send(record)
            send({ type: 'live', seq: state.records.length, elided: 0 })
          })
          return { sub, client: 'c', workspace: '/w', slot: '' }
        },
        'epic.detach': ({ sub }) => (subs.delete(sub), {}),
        'notices.subscribe': (params, peer) => {
          const sub = `s${++next}`
          subs.set(sub, 'notices')
          if (params.after !== undefined)
            setTimeout(() => {
              for (const notice of state.notices.slice(params.after)) peer.notify('notices.event', { sub, notice })
            })
          return { sub, last: state.notices.length }
        },
        'notices.unsubscribe': ({ sub }) => (subs.delete(sub), {}),
        ...methods,
      }
      session.peer = new Peer(pipe, {
        call: (method, params) => {
          state.calls.push({ method, params })
          const fn = own[method]
          if (!fn) throw new RpcError(-32601, `There is no method ${method}.`)
          return fn(params, session.peer)
        },
      })
      state.sessions.push(session)
      return session.peer
    },
  }
  return state
}

/**
 * A provider opening every route as a pipe to `served`, telling `opened` each route it opens and
 * `secrets` the secret it was given to open it with.
 */
export function provider(served, opened = [], secrets = []) {
  return {
    opens: () => true,
    async open(route, secret) {
      opened.push(route)
      secrets.push(secret)
      const [mine, theirs] = duplex()
      served.serve(theirs)
      return mine
    },
  }
}

/** Tauri's internals as a page sees them, with an app that opens pipes to `served`, asking first where `asks`. */
export function fakeTauri(served, { asks = false } = {}) {
  const callbacks = new Map()
  const listeners = new Map()
  const app = new Map()
  const invoked = []
  let next = 0
  const emit = (event, payload) => listeners.get(event)?.({ event, id: 1, payload })
  return {
    invoked,
    emit,
    internals: {
      transformCallback: (fn) => {
        callbacks.set(++next, fn)
        return next
      },
      async invoke(command, args) {
        invoked.push([command, args])
        await sleep(1)
        if (command === 'plugin:event|listen') {
          listeners.set(args.event, callbacks.get(args.handler))
          return args.handler
        }
        if (command === 'pipe_open') {
          const pipe = `p${app.size + 1}`
          const [mine, theirs] = duplex()
          served.serve(theirs)
          app.set(pipe, mine)
          mine.listen(
            (bytes) => emit('pipe_data', { pipe, data: toBase64(bytes) }),
            (why) => emit('pipe_closed', { pipe, why }),
          )
          // The app tells the state before it answers, as it may.
          emit('pipe_state', { pipe, state: 'connecting', detail: 'dialing' })
          if (asks) emit('pipe_state', { pipe, state: 'asking', detail: 'hmz is not installed on box.' })
          else setTimeout(() => emit('pipe_state', { pipe, state: 'up', detail: '' }), 5)
          return { pipe }
        }
        if (command === 'pipe_answer') {
          if (args.install) {
            emit('pipe_state', { pipe: args.pipe, state: 'installing', detail: 'hmz 1.2.3' })
            emit('pipe_state', { pipe: args.pipe, state: 'up', detail: '' })
          } else {
            emit('pipe_state', { pipe: args.pipe, state: 'failed', detail: 'hmz is not installed on box.' })
            emit('pipe_closed', { pipe: args.pipe, why: 'hmz is not installed on box.' })
          }
          return null
        }
        if (command === 'pipe_send') return app.get(args.pipe).send(Uint8Array.from(atob(args.data), (c) => c.charCodeAt(0)))
        if (command === 'pipe_close') return app.get(args.pipe).close('closed by the page')
        throw new Error(`no command ${command}`)
      },
    },
  }
}

/**
 * An IndexedDB held in memory: as much of it as the registry uses. A base opened at a version
 * above the one it is at is upgraded first, in a transaction over every store of it, and is open
 * once that is over.
 */
export function fakeIndexedDB() {
  const bases = new Map()
  return {
    open(name, version = 1) {
      const asked = /** @type {any} */ ({})
      setTimeout(() => {
        const base = bases.get(name) ?? new FakeBase()
        bases.set(name, base)
        asked.result = base
        const opened = () => {
          asked.transaction = null
          asked.onsuccess?.()
        }
        if (base.version >= version) return opened()
        const oldVersion = base.version
        base.version = version
        asked.transaction = new FakeTransaction(base)
        asked.transaction.oncomplete = opened
        asked.onupgradeneeded?.({ oldVersion, newVersion: version })
      })
      return asked
    },
  }
}

class FakeBase {
  version = 0
  stores = new Map()
  createObjectStore(name, { keyPath } = {}) {
    this.stores.set(name, { keyPath, data: new Map() })
  }
  deleteObjectStore(name) {
    this.stores.delete(name)
  }
  get objectStoreNames() {
    // A DOMStringList: a list that also says whether it holds a name.
    return Object.assign([...this.stores.keys()], { contains: (name) => this.stores.has(name) })
  }
  transaction() {
    return new FakeTransaction(this)
  }
}

class FakeTransaction {
  #base
  /** What each store it touched held before, to put back where it is aborted. */
  #before = new Map()
  #pending = 0
  #over = false
  error = null
  constructor(base) {
    this.#base = base
    this.#settle()
  }
  objectStore(name) {
    const store = this.#base.stores.get(name)
    if (!this.#before.has(store)) this.#before.set(store, new Map(store.data))
    const ask = (work) => {
      const asked = /** @type {any} */ ({})
      this.#pending++
      setTimeout(() => {
        this.#pending--
        if (this.#over) return
        asked.result = work()
        asked.onsuccess?.()
        this.#settle()
      })
      return asked
    }
    const key = (value, given) => (store.keyPath ? value[store.keyPath] : given)
    return {
      get: (k) => ask(() => structuredClone(store.data.get(k))),
      getAll: () => ask(() => [...store.data.keys()].sort().map((k) => structuredClone(store.data.get(k)))),
      put: (value, given) => ask(() => (store.data.set(key(value, given), structuredClone(value)), key(value, given))),
      add: (value, given) =>
        ask(() => {
          if (store.data.has(key(value, given))) throw new Error('ConstraintError')
          store.data.set(key(value, given), structuredClone(value))
          return key(value, given)
        }),
      delete: (k) => ask(() => void store.data.delete(k)),
    }
  }
  abort() {
    if (this.#over) return
    this.#over = true
    for (const [store, data] of this.#before) store.data = data
    setTimeout(() => this.onabort?.())
  }
  #settle() {
    setTimeout(() => {
      if (this.#over || this.#pending) return
      this.#over = true
      this.oncomplete?.()
    })
  }
}
