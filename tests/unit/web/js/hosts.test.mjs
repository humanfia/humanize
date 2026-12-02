import assert from 'node:assert/strict'
import { after, test } from 'node:test'

import { daemon, provider } from './helpers.mjs'
import { RpcError } from '../../../../src/hmz/web/static/rpc/index.js'
import { page } from './page.mjs'

page()

const LIST = {
  held: [
    { pid: 11, workspace: '/w/app', started: 1, slot: '' },
    { pid: 12, workspace: '/w/app', started: 2, slot: 'chat:c1' },
    { pid: 13, workspace: '/w/app', started: 3, slot: 'ai:a1' },
    { pid: 14, workspace: '/w/other', started: 4, slot: '' },
  ],
}
const served = daemon({
  methods: {
    'hosts.list': () => LIST,
    'hosts.detach': ({ workspace, slot }) => {
      if (workspace === '/w/gone') throw new RpcError(404, `no runs are held in ${workspace}`)
      if (workspace === '/w/broken') throw new RpcError(500, 'it broke')
      return { let_go: slot === '' ? 2 : 1 }
    },
    'hosts.stop': () => ({}),
  },
})
const api = await import('../../../../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, provider(served))
const { clientsOf, heldIn, holding, hostsOf, letGo, stopHosts } = await import('../../../../src/hmz/web/static/hosts.js')
const { WRITES } = await import('../../../../src/hmz/web/static/rpc/writes.js')

after(async () => (await api.client('local')).close())

test("a folder's hosts are those of its workspace, bar Ai-chan's", () => {
  assert.deepEqual(heldIn(LIST, '/w/app').map((one) => one.pid), [11, 12])
  assert.deepEqual(heldIn(LIST, '/w/none'), [])
  assert.deepEqual(heldIn(null, '/w/app'), [])
  assert.deepEqual(heldIn({}, '/w/app'), [])
  // No folder has no host, whatever a host of no workspace would be.
  assert.deepEqual(heldIn({ held: [{ pid: 1, workspace: '', slot: '' }] }, ''), [])
})

test("a folder's hosts are read as the daemon holds them now", async () => {
  assert.deepEqual((await hostsOf('/w/other')).map((one) => one.pid), [14])
})

test('what a host holds is said by the kind of what it runs', () => {
  assert.equal(holding({ epic_kind: 'flow', flow: 'ralph', state: 'running' }), 'an epic · ralph')
  assert.equal(holding({ epic_kind: 'chat', chat: 'c1', state: 'idle' }), 'a chat · c1')
  assert.equal(holding({ epic_kind: '' }), 'nothing')
  // A host that did not answer for its status holds nothing it said.
  assert.equal(holding({ pid: 1 }), 'nothing')
})

test("a host's clients are counted and named", () => {
  assert.equal(clientsOf({ attached: 0, clients: [] }), '0')
  assert.equal(clientsOf({ attached: 2, clients: [{ client: 'x', name: 'web', kind: 'web' }, { client: 'y', name: '', kind: 'tui' }] }), '2 (web, y)')
  assert.equal(clientsOf({}), '0')
})

test("letting a folder's clients go detaches each of its hosts and adds up who went", async () => {
  served.calls.length = 0
  assert.equal(await letGo(heldIn(LIST, '/w/app')), 3)
  const asked = served.calls.filter((one) => one.method === 'hosts.detach').map((one) => one.params.slot)
  assert.deepEqual(asked.sort(), ['', 'chat:c1'])
})

test('a host gone meanwhile is passed over, and a refusal is said once every host was asked', async () => {
  const gone = { pid: 9, workspace: '/w/gone', slot: '' }
  assert.equal(await letGo([gone, ...heldIn(LIST, '/w/app')]), 3)
  served.calls.length = 0
  await assert.rejects(letGo([{ pid: 8, workspace: '/w/broken', slot: '' }, ...heldIn(LIST, '/w/app')]), /it broke/)
  assert.equal(served.calls.filter((one) => one.method === 'hosts.detach').length, 3)
})

test("stopping a folder's hosts stops each, as a write", async () => {
  served.calls.length = 0
  await stopHosts(heldIn(LIST, '/w/app'))
  const asked = served.calls.filter((one) => one.method === 'hosts.stop')
  assert.deepEqual(asked.map((one) => one.params.slot).sort(), ['', 'chat:c1'])
  for (const one of asked) assert.ok(one.params.idem, 'a write carries idem')
  assert.ok(WRITES.has('hosts.stop'))
  assert.ok(!WRITES.has('hosts.detach'))
})
