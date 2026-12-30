import './files.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'

import { daemon, fakeIndexedDB, provider, until } from './helpers.mjs'
import { page } from './page.mjs'
import { WRITES } from '../src/hmz/web/static/hmz-sdk/index.js'

const { body } = page()
Object.assign(globalThis, { indexedDB: fakeIndexedDB() })

let sub = ''
const served = daemon({
  methods: {
    'epic.attach': (params, to) => {
      sub = `s${served.calls.length}`
      setTimeout(() => to.notify('epic.event', { sub, message: { type: 'welcome', epoch: 'e1', client: 'c', workspace: params.workspace, slot: '' } }))
      return { sub, client: 'c', workspace: params.workspace, slot: '' }
    },
    'epic.unsay': (params) => ({ id: params.id, text: 'restored text', to: 'NeiKos' }),
  },
})

const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, provider(served))
const { follow } = await import('../src/hmz/web/static/held.js')
const { queuedLines } = await import('../src/hmz/web/static/acting.js')

after(async () => (await api.client('local')).close())

test('epic.unsay is a write method', () => {
  assert.ok(WRITES.has('epic.unsay'))
})

test('queuedLines renders queued items and Withdraw calls epic.unsay and restores text', async () => {
  let state = null
  const stop = follow({ workspace: '/w', slot: '' }, (now) => (state = now))
  await until(() => state && state.me === 'c')

  const restored = []
  const node = queuedLines(
    { workspace: '/w', slot: '' },
    [
      { id: 'l1', text: 'first queued', to: 'NeiKos' },
      { id: 'l2', text: 'second queued', to: '' },
    ],
    (text) => restored.push(text),
  )
  body.append(node)

  const rows = [...node.querySelectorAll('.queued-line')]
  assert.equal(rows.length, 2)
  assert.equal(rows[0].querySelector('.queued-text').textContent, 'first queued')
  assert.equal(rows[0].querySelector('.queued-to').textContent, 'NeiKos')
  assert.equal(rows[1].querySelector('.queued-to'), null)

  rows[0].querySelector('[data-hmz=unsay]').click()
  await until(() => restored.length === 1)

  const unsays = served.calls.filter((c) => c.method === 'epic.unsay')
  assert.equal(unsays.length, 1)
  assert.equal(unsays[0].params.sub, sub)
  assert.equal(unsays[0].params.id, 'l1')
  assert.deepEqual(restored, ['restored text'])

  node.remove()
  stop()
})
