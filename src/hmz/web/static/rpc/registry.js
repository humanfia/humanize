// The remote daemons the page keeps (Section 3.13 of protocol/web/web.md), in the browser's IndexedDB:
// each its name, its routes in order and, for its `tcp` and `p2p` routes, the secret of the
// daemon they reach.

import { t } from '../i18n.js'
import { routeKind, trusted } from './routes.js'

/** A daemon's name (Section 3.13.3 of protocol/web/web.md). */
const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]*$/

/**
 * Refuses a remote daemon's name that is not one (Section 3.13.2 and 3.13.3 of protocol/web/web.md).
 *
 * @param {string} name
 */
function named(name) {
  if (typeof name !== 'string' || !NAME.test(name)) throw new Error(t('{name} is not a daemon\'s name: start with a letter or a digit, then letters, digits, ., _ and -.', { name }))
  if (name === 'local') throw new Error(t('local is Local\'s name.'))
}

/** Refuses an entry whose routes are not routes. */
function routed(routes) {
  if (!Array.isArray(routes)) throw new Error(t('A daemon\'s routes are a list.'))
  for (const route of routes) if (typeof route !== 'string' || !routeKind(route)) throw new Error(t('{route} is not a route.', { route }))
}

/** Refuses a secret that is not text. */
function secreted(secret) {
  if (secret !== undefined && typeof secret !== 'string') throw new Error(t('A daemon\'s secret is text.'))
}

/** An entry as it is kept: its secret only where it has one and a route of it is untrusted. */
function entered({ secret, ...rest }) {
  return secret && !rest.routes.every(trusted) ? { ...rest, secret } : rest
}

/**
 * A route as an earlier version of the page kept it, as it is now (Section 3.13.1 of
 * protocol/web/web.md): a `stdio:ssh` or `stdio:wsl` one without its prefix; null for one of a
 * kind there is no more, `stdio:local`, `ws`, `wss`, `easytier`, `relay` or `webrtc`.
 *
 * @param {string} route
 * @returns {string | null}
 */
export function migrated(route) {
  const now = route.replace(/^stdio:(?=ssh:|wsl)/, '')
  return routeKind(now) ? now : null
}

/** Local's one route, by where the page is shown (Section 4.9.1 and 4.9.2 of protocol/web/web.md). */
const LOCAL = /** @type {const} */ ({ web: 'unix:', macos: 'unix:', windows: 'wsl' })

/**
 * Where the page is shown: `web`, served by `hmz web`, or the desktop application on `macos` or
 * `windows`.
 *
 * @returns {keyof typeof LOCAL}
 */
function shown() {
  if (!(/** @type {any} */ (globalThis).__TAURI_INTERNALS__)) return 'web'
  return /^Win/.test(globalThis.navigator?.platform ?? '') ? 'windows' : 'macos'
}

/**
 * Local, the daemon of the machine the page is served from or shown on, as the page keeps it:
 * reached over `unix:`, through `/rpc` in `hmz web` and through the app on macOS, and over `wsl`
 * on Windows in the desktop application (Section 3.5 of protocol/desktop/desktop.md).
 *
 * @param {keyof typeof LOCAL} [where] Where the page is shown; found out where not given.
 * @returns {import('./client.js').DaemonEntry}
 */
export function local(where = shown()) {
  return { name: 'local', routes: [LOCAL[where]] }
}

/**
 * The page's keeping of remote daemons.
 *
 * @param {IDBFactory} [indexedDB]
 */
export function registry(indexedDB = globalThis.indexedDB) {
  /** @type {Promise<IDBDatabase> | null} */
  let base = null
  /**
   * Does `act` in one transaction, resolving with what it hands `done`, or rejecting with what it
   * hands `refuse`, which undoes the transaction.
   *
   * @param {IDBTransactionMode} mode
   * @param {(store: IDBObjectStore, done: (value: unknown) => void, refuse: (error: Error) => void) => void} act
   */
  function kept(mode, act) {
    base ||= new Promise((resolve, reject) => {
      const asked = indexedDB.open('hmz-daemons', 3)
      /** Whether whoever asked was already told it could not be opened. */
      let refused = false
      asked.onupgradeneeded = (event) => {
        const db = asked.result
        if (event.oldVersion < 1) {
          db.createObjectStore('daemons', { keyPath: 'name' })
          return
        }
        // Up to version 2 an entry pinned a daemon id and kept STUN and TURN servers, beside the
        // browser's certificate in `keys`: none is kept now, and each route is written as now,
        // one of a kind there is no more dropped, and an entry left with none with it.
        if (db.objectStoreNames.contains('keys')) db.deleteObjectStore('keys')
        const daemons = /** @type {IDBTransaction} */ (asked.transaction).objectStore('daemons')
        const all = daemons.getAll()
        all.onsuccess = () => {
          for (const { name, routes = [] } of all.result) {
            const now = routes.map(migrated).filter((one) => one !== null)
            if (now.length) daemons.put({ name, routes: now })
            else daemons.delete(name)
          }
        }
      }
      // Another tab holds it as an earlier version kept it, and does not let go: said, where it
      // would otherwise be waited for with nothing shown, and asked for again by whoever asks next.
      asked.onblocked = () => {
        refused = true
        base = null
        reject(new Error(t('Another tab of this page is open on an earlier version: close or reload it.')))
      }
      asked.onsuccess = () => {
        const db = asked.result
        // Opened after all, once that tab went: nobody waits for this one any more.
        if (refused) return db.close()
        // A later version asks for it from another tab: let go, and opened again by the next use.
        db.onversionchange = () => {
          db.close()
          base = null
        }
        resolve(db)
      }
      asked.onerror = () => reject(asked.error)
    })
    return base.then(
      (db) =>
        new Promise((resolve, reject) => {
          const doing = db.transaction('daemons', mode)
          let value
          let refused = null
          act(
            doing.objectStore('daemons'),
            (got) => (value = got),
            (error) => {
              refused = error
              doing.abort()
            },
          )
          doing.oncomplete = () => resolve(value)
          doing.onabort = () => reject(refused ?? doing.error)
        }),
    )
  }
  /** What one request answered, handed to `then`. */
  const asked = (request, then) => (request.onsuccess = () => then(request.result))

  return {
    /** Every remote daemon, by name. @returns {Promise<import('./client.js').DaemonEntry[]>} */
    list: () => kept('readonly', (store, done) => asked(store.getAll(), done)),

    /** Keeps a new remote daemon, refusing a name already kept. @param {import('./client.js').DaemonEntry} entry */
    async add({ name, routes, secret }) {
      named(name)
      routed(routes)
      secreted(secret)
      return kept('readwrite', (store, done, refuse) =>
        asked(store.get(name), (got) => {
          if (got) refuse(new Error(t('There is already a daemon {name}.', { name })))
          else asked(store.add(entered({ name, routes: [...routes], secret })), done)
        }),
      )
    },

    /**
     * Changes a remote daemon: its routes, its secret, or its name.
     *
     * @param {string} name
     * @param {{name?: string, routes?: string[], secret?: string}} changes
     */
    async update(name, changes) {
      if (changes.name !== undefined) named(changes.name)
      if (changes.routes !== undefined) routed(changes.routes)
      secreted(changes.secret)
      return kept('readwrite', (store, done, refuse) =>
        asked(store.get(name), (got) => {
          if (!got) return refuse(new Error(t('There is no daemon {name}.', { name })))
          const now = entered({ ...got, ...changes })
          const put = () => {
            if (now.name !== name) store.delete(name)
            asked(store.put(now), done)
          }
          if (now.name === name) put()
          else asked(store.get(now.name), (taken) => (taken ? refuse(new Error(t('There is already a daemon {name}.', { name: now.name }))) : put()))
        }),
      )
    },

    /** Forgets how to reach a remote daemon. @param {string} name */
    remove: (name) => kept('readwrite', (store, done) => asked(store.delete(name), done)),
  }
}
