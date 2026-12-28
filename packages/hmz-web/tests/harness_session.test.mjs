// A harness's own session opened by its address, before the page has read what the daemon's
// harnesses are called: it is drawn by its id, and by its product's name once that is said.

import './files.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'

import { daemon, provider, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()

let named = () => {}
let asked = 0
const said = new Promise((resolve) => (named = resolve))
const served = daemon({
  methods: {
    'chat.harness.get': ({ harness, session }) => ({ harness, id: session, title: 'Rename the poster', workspace: '/w', updated: 0, continuable: false, trace: [] }),
    'harnessdrivers.list': async () => {
      asked += 1
      await said
      return { harness_drivers: [{ id: 'opencode', name: 'OpenCode', aliases: [] }] }
    },
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, provider(served))
const { mount } = await import('../src/hmz/web/static/views/harness.js')

after(async () => (await api.client('local')).close())

/** Opens the view, and answers what its foot and its head say of the harness, and what leaves it. */
function opened() {
  const root = el('div')
  body.append(root)
  const leave = mount(root, { parts: ['harness', 'opencode', 'ses_1'], query: new URLSearchParams({ workspace: '/w' }) })
  const text = (name) => root.querySelector(`[data-hmz=${name}]`)?.textContent ?? ''
  return { note: () => text('harness-note'), tag: () => text('harness-name'), leave }
}

test('a session opened by its address says what its harness is called once the daemon has', async () => {
  const one = opened()
  await until(() => one.note())
  assert.equal(one.tag(), 'opencode')
  named()
  await until(() => one.tag() === 'OpenCode')
  assert.equal(one.note(), 'Read-only. A session of OpenCode cannot be continued in a chat.')
  one.leave()
  // Known from then on, it is drawn so at once, and not asked again.
  const again = opened()
  await until(() => again.note())
  assert.equal(again.tag(), 'OpenCode')
  assert.equal(asked, 1)
  again.leave()
})
