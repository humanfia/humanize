// The pipe provider of `hmz web` (Sections 4.7 to 4.9 of protocol/web/web.md): the WebSocket `/rpc` to
// the daemon of the server's machine for the route `unix:`, and `/dial?route=…` for the routes
// the server opens for the page, told first `{secret}` in text for an untrusted route, which tells
// the page `{state, detail}` in text until the carrier is up, and is told `{install}` in text where
// it asks whether to install hmz. From then on, binary messages carry the bytes each way.

import { t } from '../i18n.js'
import { Pipe, onAbort } from './pipe.js'
import { routeKind, trusted } from './routes.js'

/** The kinds of route `/dial` opens (Section 4.9.1 of protocol/web/web.md). */
const DIALED = new Set(['ssh', 'wsl', 'tcp', 'p2p'])

/**
 * @param {{base?: string, WebSocket?: typeof WebSocket}} [options] `base` the server's address,
 *   `ws://host:port`, by default the page's own.
 * @returns {import('./client.js').Provider}
 */
export function bridge({ base, WebSocket: Socket = globalThis.WebSocket } = {}) {
  const root = base ?? `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}`
  return {
    opens: (route) => route === 'unix:' || DIALED.has(routeKind(route) ?? ''),
    open(route, secret, { state, signal, asked }) {
      const dialed = route !== 'unix:'
      const url = dialed ? `${root}/dial?route=${encodeURIComponent(route)}` : `${root}/rpc`
      return new Promise((resolve, reject) => {
        const socket = new Socket(url)
        socket.binaryType = 'arraybuffer'
        /** @type {Pipe | null} */
        let pipe = null
        let said = ''
        const up = () => {
          pipe = new Pipe(
            (bytes) => socket.send(bytes),
            () => socket.close(1000),
          )
          stop()
          resolve(pipe)
        }
        const stop = onAbort(signal, () => {
          socket.close(1000)
          reject(new Error(t('Given up.')))
        })
        socket.onopen = () => {
          if (!dialed) up()
          // The secret goes in the first message, never in the address.
          else if (!trusted(route)) socket.send(JSON.stringify({ secret }))
        }
        socket.onmessage = (event) => {
          if (typeof event.data !== 'string') {
            pipe?.feed(new Uint8Array(event.data))
            return
          }
          if (pipe) {
            socket.close(1000)
            pipe.end(t('The server sent text.'))
            return
          }
          let told
          try {
            told = JSON.parse(event.data)
          } catch {
            told = {}
          }
          said = told.detail ?? said
          if (told.state === 'up') up()
          else if (told.state === 'connecting' || told.state === 'installing') state(told.state, said)
          else if (told.state === 'asking') {
            // No hmz is there: the server waits to be told whether to install it (Section 4.8.8).
            state(told.state, said)
            asked().then((install) => {
              if (!pipe && socket.readyState === 1) socket.send(JSON.stringify({ install }))
            })
          }
        }
        socket.onclose = (event) => {
          const why = event.reason || said || `${route} closed.`
          if (pipe) pipe.end(why)
          else {
            stop()
            reject(new Error(why))
          }
        }
      })
    },
  }
}
