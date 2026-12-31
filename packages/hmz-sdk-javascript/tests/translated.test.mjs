// The words of the package's own messages: English, or whatever the function given to
// `translated` makes of it, while what a daemon or a carrier says stays as it was said. `translated`
// holds for the whole process, so what is said without it is tried first.

import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  bridge,
  connect,
  Dropped,
  encode,
  ERRORS,
  LineError,
  Lines,
  LONGEST,
  Peer,
  Pipe,
  PROTOCOL,
  race,
  registry,
  RpcError,
  tauri,
  translated,
} from '../src/index.js'

/** Resolves with the state a client fails in. */
const failure = (client) =>
  new Promise((resolve) => {
    client.watch((state) => state.state === 'failed' && resolve(state))
  })

/** The message a client of a route that is none fails with. */
async function nowhere() {
  const client = connect({ name: 'x', routes: ['nowhere'] }, [])
  try {
    return (await failure(client)).detail
  } finally {
    client.close()
  }
}

/** Two pipes, each carrying to the other. */
function duplex() {
  let left
  let right
  left = new Pipe((bytes) => queueMicrotask(() => right.feed(bytes)), () => queueMicrotask(() => right.end('gone')))
  right = new Pipe((bytes) => queueMicrotask(() => left.feed(bytes)), () => queueMicrotask(() => left.end('gone')))
  return [left, right]
}

/** What the other side of a pipe is answered to a line, which need be no request. */
async function answered(line, handlers) {
  const [here, there] = duplex()
  new Peer(there, handlers)
  const lines = new Lines()
  const answer = new Promise((resolve) => here.listen((bytes) => lines.push(bytes).forEach((one) => resolve(JSON.parse(new TextDecoder().decode(one)))), () => {}))
  here.send(typeof line === 'string' ? new TextEncoder().encode(`${line}\n`) : encode(line))
  return (await answer).error.message
}

const upper = (key) => key.toUpperCase()

test('REQ-SDKJS-006: with no function given, a message is in English with its values in place', async () => {
  assert.equal(await nowhere(), 'nowhere is not a route.')
})

test('REQ-SDKJS-006: with one given, a message is what it returns, called with the text and its values', async () => {
  const asked = []
  translated((key, vars) => {
    asked.push([key, vars])
    return upper(key)
  })
  const said = await nowhere()
  assert.equal(said, '{ROUTE} IS NOT A ROUTE.')
  assert.deepEqual(asked[0], ['{route} is not a route.', { route: 'nowhere' }])
})

test('REQ-SDKJS-006: what a daemon refuses a call with is left as the daemon said it', async () => {
  translated(upper)
  const provider = {
    opens: () => true,
    async open() {
      const [here, there] = duplex()
      new Peer(there, {
        call(method) {
          if (method === 'session.hello') return { protocol: PROTOCOL }
          throw new RpcError(ERRORS.NOT_FOUND, 'There is no epic e1.')
        },
      })
      return here
    },
  }
  const client = connect({ name: 'x', routes: ['unix:'] }, [provider])
  await assert.rejects(client.call('epic.get', { epic: 'e1' }), (error) => error instanceof RpcError && error.message === 'There is no epic e1.')
  client.close()
})

test('REQ-SDKJS-006: a function given later replaces the one before it', async () => {
  translated(upper)
  translated(() => 'later')
  assert.equal(await nowhere(), 'later')
})

test('REQ-SDKJS-006: every message of the package is asked of it, whichever part makes it', async () => {
  translated((key) => `<${key}>`)

  // A carrier that closed and said nothing: of the web server, of the desktop application.
  class Socket {
    readyState = 1
    constructor() {
      setTimeout(() => this.onclose({ reason: '' }))
    }
    close() {}
  }
  const options = { state: () => {}, signal: undefined, asked: async () => false }
  await assert.rejects(bridge({ base: 'ws://here', WebSocket: Socket }).open('ssh://box', '', options), { message: '<{route} closed.>' })
  const callbacks = []
  const listeners = {}
  const app = tauri({
    transformCallback: (callback) => callbacks.push(callback) - 1,
    async invoke(command, args) {
      if (command === 'plugin:event|listen') listeners[args.event] = callbacks[args.handler]
      if (command === 'pipe_open') setTimeout(() => listeners.pipe_closed({ payload: { pipe: 'p' } }))
      return { pipe: 'p' }
    },
  })
  await assert.rejects(app.open('ssh://box', '', options), { message: '<{route} closed.>' })
  // And what one said is not.
  class Telling extends Socket {
    constructor() {
      super()
      queueMicrotask(() => this.onclose({ reason: 'ssh: no such host' }))
    }
  }
  await assert.rejects(bridge({ base: 'ws://here', WebSocket: Telling }).open('ssh://box', '', options), { message: 'ssh: no such host' })

  // A session closed for no reason given, and a call given up.
  const [here] = duplex()
  const peer = new Peer(here)
  await assert.rejects(peer.call('a', {}, { signal: AbortSignal.abort() }), { message: '<The call was cancelled.>' })
  const pending = peer.call('a', {})
  peer.close()
  await assert.rejects(pending, (error) => error instanceof Dropped && error.message === '<closed>')
  const [ended] = duplex()
  ended.end('')
  assert.equal(await new Promise((resolve) => ended.listen(() => {}, resolve)), '<closed>')

  // What the package refuses the other side with is its own as well.
  const slow = { call: () => new Promise(() => {}) }
  assert.equal(await answered('{', {}), '<Send JSON.>')
  assert.equal(await answered([], {}), '<Send one request a line.>')
  assert.equal(await answered({ id: 1 }, {}), '<That is not a JSON-RPC 2.0 request.>')
  assert.equal(await answered({ jsonrpc: '2.0', id: 1, method: 'a' }, {}), '<There is no method {method}.>')
  assert.equal(await answered('{"jsonrpc":"2.0","id":1,"method":"a"}\n{"jsonrpc":"2.0","id":1,"method":"a"}', slow), '<That id is in use by another call.>')
  assert.equal(await answered('{"jsonrpc":"2.0","id":1,"method":"a"}\n{"jsonrpc":"2.0","method":"session.cancel","params":{"id":1}}', slow), '<The call was cancelled.>')
  const failing = { call: () => { throw new Error('oh') } }
  assert.equal(await answered({ jsonrpc: '2.0', id: 1, method: 'a' }, failing), '<Something went wrong here: {why}>')

  // A line that is too long, sent or read.
  assert.throws(() => encode('a'.repeat(LONGEST)), (error) => error instanceof LineError && error.message === '<A line of {count} bytes cannot be sent.>')
  const lines = new Lines()
  lines.push(new Uint8Array(LONGEST + 1))
  assert.equal(lines.broken, '<A line of more than {count} bytes is not read.>')

  await assert.rejects(race([], async () => {}, () => {}), { message: '<There is no route to try.>' })
  await assert.rejects(registry(/** @type {any} */ ({})).add({ name: 'local', routes: [] }), { message: "<local is Local's name.>" })
})
