import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  connect,
  Dropped,
  encode,
  ERRORS,
  idem,
  Lines,
  LONGEST,
  migrated,
  Peer,
  Pipe,
  PROTOCOL,
  race,
  routeKind,
  RpcError,
  trusted,
  WRITES,
} from '../src/index.js'

const decoder = new TextDecoder()

function duplex() {
  /** @type {Pipe} */
  let left
  /** @type {Pipe} */
  let right
  left = new Pipe(
    (bytes) => queueMicrotask(() => right.feed(bytes)),
    () => queueMicrotask(() => right.end('closed')),
  )
  right = new Pipe(
    (bytes) => queueMicrotask(() => left.feed(bytes)),
    () => queueMicrotask(() => left.end('closed')),
  )
  return [left, right]
}

test('Lines splits arbitrary chunks and encodes NDJSON', () => {
  const bytes = encode({ hello: 'world', n: 1 })
  assert.equal(bytes.at(-1), 0x0a)
  const lines = new Lines()
  const out = []
  for (let i = 0; i < bytes.length; i += 3) {
    out.push(...lines.push(bytes.subarray(i, i + 3)))
  }
  assert.equal(lines.broken, null)
  assert.equal(out.length, 1)
  assert.deepEqual(JSON.parse(decoder.decode(out[0])), { hello: 'world', n: 1 })
  assert.ok(LONGEST > 0)
})

test('routeKind and trusted classify all supported route schemes', () => {
  assert.equal(routeKind('unix:'), 'unix')
  assert.equal(routeKind('unix:/tmp/hmz.sock'), 'unix')
  assert.equal(routeKind('tcp://127.0.0.1:8080'), 'tcp')
  assert.equal(routeKind('ssh://alice@box.example:2222'), 'ssh')
  assert.equal(routeKind('wsl:Ubuntu'), 'wsl')
  assert.equal(routeKind('p2p'), 'p2p')
  assert.equal(routeKind('http://example.com'), null)

  assert.equal(trusted('unix:'), true)
  assert.equal(trusted('ssh://box'), true)
  assert.equal(trusted('wsl'), true)
  assert.equal(trusted('tcp://127.0.0.1:8080'), false)
  assert.equal(trusted('p2p'), false)
})

test('race returns the first succeeding route and discards late winners', async () => {
  const discarded = []
  const won = await race(
    ['tcp://slow:1', 'tcp://fast:1'],
    async (route) => {
      if (route.includes('slow')) {
        await new Promise((r) => setTimeout(r, 40))
        return route
      }
      return route
    },
    (late) => discarded.push(late),
  )
  assert.equal(won, 'tcp://slow:1')
  assert.deepEqual(discarded, [])
})

test('Peer performs JSON-RPC 2.0 calls, propagates RpcError, and drops on close', async () => {
  const [a, b] = duplex()
  const server = new Peer(b, {
    call(method, params) {
      if (method === 'ping') return { pong: params }
      if (method === 'fail') throw new RpcError(ERRORS.REFUSED, 'nope', { why: 'bad' })
      throw new RpcError(ERRORS.NO_METHOD, 'missing')
    },
  })
  const client = new Peer(a)

  assert.deepEqual(await client.call('ping', { ok: true }), { pong: { ok: true } })
  await assert.rejects(
    () => client.call('fail', {}),
    (err) => err instanceof RpcError && err.code === ERRORS.REFUSED && err.message === 'nope',
  )

  const [a2, b2] = duplex()
  const hung = new Peer(b2, { call: () => new Promise(() => {}) })
  const client2 = new Peer(a2)
  const pending = client2.call('slow', {})
  a2.close('gone')
  await assert.rejects(() => pending, (err) => err instanceof Dropped)
  server.close('done')
  client.close('done')
  hung.close('done')
})

test('Client connects, says session.hello, calls methods, and exposes exports', async () => {
  assert.equal(typeof PROTOCOL, 'string')
  assert.equal(typeof idem(), 'string')
  assert.ok(WRITES.size > 0)
  assert.equal(typeof migrated('unix:'), 'string')

  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      const [clientPipe, serverPipe] = duplex()
      new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          if (method === 'echo') return params
          throw new RpcError(ERRORS.NO_METHOD, method)
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider], {
    client: { name: 'sdk-test', kind: 'sdk' },
  })
  try {
    assert.deepEqual(await client.call('echo', { a: 42 }), { a: 42 })
    assert.equal(client.state.state, 'up')
  } finally {
    client.close()
  }
})

test('Client.attach asks again where its host has just closed, a few times and for no other refusal', async () => {
  for (const [why, data, refusals, tries] of [
    ['this host has closed', { lost: true }, 1, 2],
    ['this host has closed', undefined, 1, 2],
    ['this host has closed', { lost: true }, Infinity, 3],
    ['This epic has ended.', undefined, Infinity, 1],
  ]) {
    const attaches = []
    const provider = {
      opens: () => true,
      async open() {
        const [clientPipe, serverPipe] = duplex()
        new Peer(serverPipe, {
          call(method, params) {
            if (method === 'session.hello') return { protocol: PROTOCOL }
            attaches.push(params)
            if (attaches.length <= refusals) throw new RpcError(ERRORS.CONFLICT, why, data)
            return { sub: 's1', client: 'c', workspace: '/w', slot: '' }
          },
        })
        return clientPipe
      },
    }
    const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
    const attached = client.attach({ workspace: '/w', slot: '' }, () => {})
    if (refusals === 1) assert.equal((await attached).sub, 's1')
    else await assert.rejects(attached, { code: ERRORS.CONFLICT, message: why })
    assert.deepEqual(attaches, Array(tries).fill({ workspace: '/w', slot: '' }))
    client.close()
  }
})
