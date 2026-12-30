// The RPC client: how a program speaks JSON-RPC to a daemon, whichever pipe
// provider carries it. Layers, bottom up: a pipe (`pipe.js`), lines (`lines.js`), a JSON-RPC 2.0
// session (`peer.js`), and a daemon reached and kept reached (`client.js`).
//
// Reaching a daemon:
//
//   import { bridge, connect, local, registry, tauri } from '@humanfia/hmz-sdk'
//
//   const store = registry()
//   const providers = window.__TAURI_INTERNALS__ ? [tauri()] : [bridge()]
//   const here = connect(local(), providers, { client: { name: '', kind: 'web' } })
//   const remote = connect((await store.list())[0], providers, { client: { name: '', kind: 'web' } })
//
// `connect(entry, providers, {client, install})` returns a `Client` at once and reaches the daemon
// in the background: it races `entry.routes` 250 ms apart through the first provider that opens
// each, an untrusted one with `entry.secret`, says `session.hello`, keeps the first session
// answering, and tries again after 1 s, doubling to 60 s, whenever the session drops or every
// route fails. Where an `ssh` route finds no hmz on its machine the client is `asking` until answered, unless
// `install` said yes beforehand; answered no, it is `failed` and tries no more.
//
//   client.state                          {state, detail}: idle, connecting, asking, installing,
//                                         up, failed
//   client.answer(install)                answers a client that is asking: true installs hmz, and
//                                         is kept; false fails the routes that asked
//   client.watch(fn)                      tells fn each change of state; returns what stops it
//   client.hello                          what session.hello answered, while up
//   await client.call(method, params, {timeout, signal})
//                                         waits for the session, then calls; a write gets an idem
//                                         and is sent again once with it where the session drops
//   const sub = await client.attach({workspace, slot, …}, onMessage, onEnded)
//                                         epic.attach: each epic.event message to onMessage,
//                                         attached again with `since` after each reconnection
//   const sub = await client.notices(onNotice, {after})
//                                         notices.subscribe, subscribed again after the last heard
//   await sub.close()                     epic.detach or notices.unsubscribe
//   client.close()
//
// A call is refused with an `RpcError` carrying `code` (one of `ERRORS`), `message` and `data`,
// or rejected with `Dropped` where the session closed before it was answered.
//
// Pipe providers: `bridge()` for `hmz web` (`unix:` over `/rpc`, `ssh`, `wsl`, `tcp` and `p2p`
// over `/dial`), and `tauri()` for the desktop application's pipes.
//
// The daemons the page keeps: `local()`, Local's entry -- `unix:` in `hmz web` and on macOS, and
// `wsl` on Windows in the desktop application -- and `registry()` -- `list()`, `add(entry)`,
// `update(name, changes)` and `remove(name)`, an entry its `name`, `routes` and, where it has one,
// `secret`; `migrated(route)` writes a route an earlier version kept as it is now.
//
// What the package itself says -- why a route failed, that a call was given up -- is in English,
// unless `translated(fn)` was given a program's own words for it. `toBase64` and `fromBase64` are
// for the methods that carry bytes, such as `files.read`.

export { bridge } from './bridge.js'
export { Client, connect, idem, PROTOCOL, reach } from './client.js'
export { translated } from './i18n.js'
export { encode, LineError, Lines, LONGEST } from './lines.js'
export { Dropped, ERRORS, Peer, RpcError } from './peer.js'
export { fromBase64, Pipe, toBase64 } from './pipe.js'
export { local, migrated, registry } from './registry.js'
export { race, routeKind, trusted } from './routes.js'
export { tauri } from './tauri.js'
export { WRITES } from './writes.js'
