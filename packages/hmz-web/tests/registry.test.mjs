import './files.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { local, migrated, registry, WRITES } from '../src/hmz/web/static/hmz-sdk/index.js'
import { fakeIndexedDB } from './helpers.mjs'

const SECRET = 'abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567'

test('Local is unix: in hmz-web and on macOS, and wsl on Windows in the desktop', () => {
  assert.deepEqual(local('web'), { name: 'local', routes: ['unix:'] })
  assert.deepEqual(local('macos'), { name: 'local', routes: ['unix:'] })
  assert.deepEqual(local('windows'), { name: 'local', routes: ['wsl'] })
  // Node is no web view of the desktop application.
  assert.deepEqual(local(), local('web'))
})

test('the registry adds, lists, updates, renames and removes remote daemons', async () => {
  const store = registry(fakeIndexedDB())
  assert.deepEqual(await store.list(), [])
  await store.add({ name: 'box', routes: ['tcp://box:1'], secret: SECRET })
  await store.add({ name: 'alpha', routes: ['ssh://alpha'] })
  assert.deepEqual(await store.list(), [
    { name: 'alpha', routes: ['ssh://alpha'] },
    { name: 'box', routes: ['tcp://box:1'], secret: SECRET },
  ])
  await assert.rejects(store.add({ name: 'box', routes: [] }), /There is already a daemon box\./)
  await store.update('alpha', { routes: ['ssh://alpha', 'p2p'], secret: SECRET })
  await store.update('alpha', { name: 'beta' })
  await assert.rejects(store.update('beta', { name: 'box' }), /There is already a daemon box\./)
  await assert.rejects(store.update('nobody', { routes: [] }), /There is no daemon nobody\./)
  // A secret given as nothing is dropped.
  await store.update('box', { secret: '' })
  assert.deepEqual(await store.list(), [
    { name: 'beta', routes: ['ssh://alpha', 'p2p'], secret: SECRET },
    { name: 'box', routes: ['tcp://box:1'] },
  ])
  await store.remove('box')
  assert.deepEqual((await store.list()).map((one) => one.name), ['beta'])
})

test('a remote daemon is not named local, nor anything not a name, its routes are routes and its secret text', async () => {
  const store = registry(fakeIndexedDB())
  for (const name of ['local', '-x', 'a b', ''])
    await assert.rejects(store.add({ name, routes: [] }))
  await assert.rejects(store.add({ name: 'ok', routes: ['nowhere'] }), /nowhere is not a route\./)
  await assert.rejects(store.add({ name: 'ok', routes: ['p2p'], secret: /** @type {any} */ (7) }), /A daemon's secret is text\./)
  await assert.rejects(store.update('ok', { name: 'local' }))
})

test('a route 0.3.0 kept is written as now, and one of a kind there is no more is none', () => {
  const now = {
    'stdio:ssh://me@box:22?jump=gate': 'ssh://me@box:22?jump=gate',
    'stdio:wsl': 'wsl',
    'stdio:wsl:Ubuntu': 'wsl:Ubuntu',
    'stdio:local': null,
    'unix:': 'unix:',
    'tcp://box:7700': 'tcp://box:7700',
    'ws://box:7700': null,
    'wss://box/hmz': null,
    'easytier:home': null,
    'relay:wss://relay.example/r': null,
    'webrtc:wss://relay.example': null,
  }
  for (const [route, written] of Object.entries(now)) assert.equal(migrated(route), written, route)
})

/** A base as version 2 of the page left it: the daemons, and the browser's certificate beside them. */
function versionTwo(indexedDB, daemons) {
  return new Promise((resolve) => {
    const asked = indexedDB.open('hmz-daemons', 2)
    asked.onupgradeneeded = () => {
      asked.result.createObjectStore('daemons', { keyPath: 'name' })
      asked.result.createObjectStore('keys')
      for (const one of daemons) asked.transaction.objectStore('daemons').put(one)
      asked.transaction.objectStore('keys').put({ expires: 1 }, 'certificate')
    }
    asked.onsuccess = () => resolve(asked.result)
  })
}

test('what version 2 kept is moved on: routes written as now, ids, servers and the certificate gone', async () => {
  const indexedDB = fakeIndexedDB()
  const base = await versionTwo(indexedDB, [
    { name: 'ssh', id: '', routes: ['stdio:ssh://ssh', 'ws://ssh:1'] },
    { name: 'paired', id: 'a'.repeat(52), routes: ['tcp://paired:1', 'webrtc:wss://relay.example/r'], ice: [{ urls: 'stun:stun.example' }] },
    { name: 'gone', id: 'a'.repeat(52), routes: ['easytier:home', 'relay:wss://relay.example/r'] },
  ])
  const store = registry(indexedDB)
  assert.deepEqual(await store.list(), [
    { name: 'paired', routes: ['tcp://paired:1'] },
    { name: 'ssh', routes: ['ssh://ssh'] },
  ])
  assert.equal(base.version, 3)
  assert.equal(base.stores.has('keys'), false)
})

test('a database another tab holds on an earlier version is said, not waited for, and is let go of for a later one', async () => {
  const real = fakeIndexedDB()
  /** The requests to open it, held until `answer` lets one through; the bases opened, and how many were closed. */
  const requests = []
  const bases = []
  let closed = 0
  const held = {
    open(name, version) {
      const asked = /** @type {any} */ ({})
      asked.answer = () =>
        new Promise((done) => {
          const inner = real.open(name, version)
          inner.onupgradeneeded = (event) => {
            asked.result = inner.result
            asked.transaction = inner.transaction
            asked.onupgradeneeded?.(event)
          }
          inner.onsuccess = () => {
            const base = inner.result
            asked.result = { transaction: (...given) => base.transaction(...given), close: () => closed++, onversionchange: null }
            bases.push(asked.result)
            asked.onsuccess?.()
            done()
          }
        })
      requests.push(asked)
      return asked
    },
  }
  const store = registry(held)
  // Blocked: whoever asked is told why, at once.
  const first = store.list()
  requests[0].onblocked()
  await assert.rejects(first, /Another tab of this page is open on an earlier version: close or reload it\./)
  // The next use asks again; the request given up on, opened once the other tab went, is closed.
  const second = store.list()
  assert.equal(requests.length, 2)
  await requests[0].answer()
  assert.equal(closed, 1)
  await requests[1].answer()
  assert.deepEqual(await second, [])
  await store.add({ name: 'box', routes: ['ssh://box'] })
  assert.equal(requests.length, 2)
  // A later version asks for it from another tab: it is let go of, and opened again by the next use.
  bases[1].onversionchange()
  assert.equal(closed, 2)
  const third = store.list()
  assert.equal(requests.length, 3)
  await requests[2].answer()
  assert.deepEqual((await third).map((one) => one.name), ['box'])
})

test('the writes are the methods of openrpc.json taking idem', () => {
  const document = JSON.parse(readFileSync(new URL('../../../protocol/daemon/openrpc.json', import.meta.url), 'utf8'))
  const writes = document.methods.filter((method) => method.params.some((param) => param.name === 'idem')).map((method) => method.name)
  assert.deepEqual([...WRITES].sort(), writes.sort())
})
