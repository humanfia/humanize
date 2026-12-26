// Black-box acceptance tests for Client.machines and Client.runtimes.
// Covers REQ-SDKJS-003, REQ-SDKJS-004, REQ-SDKJS-005.

import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  connect,
  ERRORS,
  Peer,
  Pipe,
  PROTOCOL,
  routeKind,
  RpcError,
  WRITES,
} from '../src/index.js'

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

/** Every method, what it is given and what the daemon is to hear of it but the key. */
const CALLED = [
  ['set', { driver: 'ssh', name: 'gpu-box', config: { host: 'gpu-box' }, auto: true }],
  ['list', { driver: 'ssh' }],
  ['drivers', undefined],
  ['check', { driver: 'ssh', name: 'gpu-box' }],
  ['discover', { driver: 'ssh', source: '/tmp/ssh_cfg' }],
  ['remove', { driver: 'ssh', name: 'gpu-box' }],
]

/** That each method of a family goes as `machines.*` with its params, and answers what the daemon did. */
const eachMethod = (family) => async () => {
  const seen = []
  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      const [clientPipe, serverPipe] = duplex()
      new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          seen.push([method, params])
          return { answers: seen.length }
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
  try {
    const keys = []
    for (const [index, [method, given]] of CALLED.entries()) {
      const answered = given ? await client[family][method](given) : await client[family][method]()
      assert.deepEqual(answered, { answers: index + 1 })
      const [heard, { idem, ...params }] = seen[index]
      assert.equal(heard, `machines.${method}`)
      assert.deepEqual(params, given ?? {})
      if (method === 'set' || method === 'remove') keys.push(idem)
      else assert.equal(idem, undefined)
    }
    assert.equal(seen.length, CALLED.length)
    assert.ok(keys.every((one) => typeof one === 'string' && one))
    assert.notEqual(keys[0], keys[1])
  } finally {
    client.close()
  }
}

test('REQ-SDKJS-003: Client.machines sends the matching method with the params given', eachMethod('machines'))
test('REQ-SDKJS-004: Client.runtimes does what Client.machines does', eachMethod('runtimes'))

/** That a write whose session drops is made once more, under the key it had. */
const madeAgain = (written) => async () => {
  assert.ok(WRITES.has('machines.set'), 'WRITES must include machines.set')
  assert.ok(WRITES.has('machines.remove'), 'WRITES must include machines.remove')
  assert.ok(WRITES.has('runtimes.set'), 'WRITES must retain runtimes.set')
  assert.ok(WRITES.has('runtimes.remove'), 'WRITES must retain runtimes.remove')

  let opens = 0
  const idems = []
  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      opens += 1
      const [clientPipe, serverPipe] = duplex()
      const peer = new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          if (method === `machines.${written}`) {
            idems.push(params.idem)
            if (opens === 1) {
              peer.close('dropped')
              return new Promise(() => {})
            }
            return { saved: true }
          }
          throw new RpcError(ERRORS.NO_METHOD, method)
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
  try {
    const res = await client.machines[written]({ driver: 'ssh', name: 'retry-box' })
    assert.deepEqual(res, { saved: true })
    assert.equal(idems.length, 2)
    assert.equal(idems[0], idems[1])
  } finally {
    client.close()
  }
}

test('REQ-SDKJS-005: machines.set is a write, made again under its own key', madeAgain('set'))
test('REQ-SDKJS-005: machines.remove is a write, made again under its own key', madeAgain('remove'))

test('epic.start and flows.check forward flow_env and LocalEnv overrides', async () => {
  const seen = []
  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      const [clientPipe, serverPipe] = duplex()
      new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          seen.push({ method, params })
          return { ok: true }
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
  try {
    await client.call('flows.check', {
      workspace: '/tmp/ws',
      flow: 'demo',
      flow_env: 'ssh@gpu-box/srv/work',
      envs: { local: 'ssh@[user@host:2222]/srv/repo' },
    })
    await client.call('epic.start', {
      sub: 's1',
      flow: 'demo',
      task: 'run task',
      flow_env: 'ssh@gpu-box/srv/work',
      envs: { local: 'ssh@[user@host:2222]/srv/repo' },
    })
    assert.equal(seen[0].method, 'flows.check')
    assert.equal(seen[0].params.flow_env, 'ssh@gpu-box/srv/work')
    assert.deepEqual(seen[0].params.envs, { local: 'ssh@[user@host:2222]/srv/repo' })
    assert.equal(seen[1].method, 'epic.start')
    assert.equal(seen[1].params.flow_env, 'ssh@gpu-box/srv/work')
    assert.deepEqual(seen[1].params.envs, { local: 'ssh@[user@host:2222]/srv/repo' })
    assert.equal(typeof seen[1].params.idem, 'string')
  } finally {
    client.close()
  }
})
