// Black-box acceptance tests for Client.machines, Client.runtimes, and WRITES.
// Covers REQ-SDKJS-003, REQ-SDKJS-004, REQ-SDKJS-005, INV-SDKJS-002.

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

test('REQ-SDKJS-003: Client.machines sends machines.* RPC methods with named params', async () => {
  const seen = []
  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      const [clientPipe, serverPipe] = duplex()
      new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          seen.push({ method, params })
          return { ok: true, method, params }
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
  try {
    assert.ok(client.machines, 'Client.machines must be exposed')

    await client.machines.set({
      driver: 'ssh',
      name: 'gpu-box',
      config: { host: 'gpu-box' },
      auto: true,
    })
    await client.machines.list({ driver: 'ssh' })
    await client.machines.drivers()
    await client.machines.check({ driver: 'ssh', name: 'gpu-box' })
    await client.machines.discover({ driver: 'ssh', source: '/tmp/ssh_cfg' })
    await client.machines.remove({ driver: 'ssh', name: 'gpu-box' })

    assert.deepEqual(
      seen.map((entry) => entry.method),
      [
        'machines.set',
        'machines.list',
        'machines.drivers',
        'machines.check',
        'machines.discover',
        'machines.remove',
      ],
    )
    assert.equal(seen[0].params.auto, true)
    assert.equal(typeof seen[0].params.idem, 'string')
    assert.equal(typeof seen[5].params.idem, 'string')
  } finally {
    client.close()
  }
})

test('REQ-SDKJS-004: Client.runtimes is a backward-compatible alias for machine operations', async () => {
  const seen = []
  const provider = {
    opens: (route) => routeKind(route) === 'unix',
    async open() {
      const [clientPipe, serverPipe] = duplex()
      new Peer(serverPipe, {
        call(method, params) {
          if (method === 'session.hello') return { protocol: PROTOCOL, daemon: { id: 'd1' } }
          seen.push({ method, params })
          return { ok: true, method }
        },
      })
      return clientPipe
    },
  }

  const client = connect({ name: 'local', routes: ['unix:'] }, [provider])
  try {
    assert.ok(client.runtimes, 'Client.runtimes must be exposed')
    await client.runtimes.list()
    await client.runtimes.set({ driver: 'ssh', name: 'box', config: { host: 'box' } })
    await client.runtimes.remove({ driver: 'ssh', name: 'box' })
    assert.equal(seen.length, 3)
  } finally {
    client.close()
  }
})

test('REQ-SDKJS-005 & INV-SDKJS-002: WRITES includes machines.set and machines.remove alongside runtimes.*', async () => {
  assert.ok(WRITES.has('machines.set'), 'WRITES must include machines.set')
  assert.ok(WRITES.has('machines.remove'), 'WRITES must include machines.remove')
  assert.ok(WRITES.has('runtimes.set'), 'WRITES must retain runtimes.set')
  assert.ok(WRITES.has('runtimes.remove'), 'WRITES must retain runtimes.remove')

  // Verify retry on Dropped preserves the same idem key for machines.set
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
          if (method === 'machines.set') {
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
    const res = await client.machines.set({ driver: 'ssh', name: 'retry-box', config: {} })
    assert.deepEqual(res, { saved: true })
    assert.equal(idems.length, 2)
    assert.equal(idems[0], idems[1])
  } finally {
    client.close()
  }
})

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
