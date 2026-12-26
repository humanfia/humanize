// An epic whose host has just told all it holds is drawn by that from the next frame on. Drawn
// again before that frame, for whatever other reason, it is still being opened: its logs are not
// read, and nothing is said of reading them.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page', class: 'main' })
main.box = { left: 0, top: 0, width: 1000, height: 700 }
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
document.hasFocus = () => true
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

/** What waits for the next frame, which comes only when the test says. */
let waits = []
globalThis.requestAnimationFrame = (fn) => waits.push(fn)
const frame = () => {
  const now = waits
  waits = []
  for (const fn of now) fn(0)
}

const epic = {
  name: 'e1', task: 'Tidy up', flow: 'tidy', how: 'running', held: true, slot: '', workspace: '/w', began: '2026-01-01T00:00:00Z', ended: '', picks_up: false, used: [], calls: [], params: {}, budget: '',
  agents: [{ name: 'a', role: 'worker', runs: 'claude/claude-haiku-4-5' }],
  sessions: [{ agent: 'a', backend: 'claude', ident: 's1', provider: '', flow: 'tidy' }],
}
let tell = (_message) => {}
const served = daemon({
  methods: {
    'runs.get': () => epic,
    'runs.trace': () => ({ sessions: [] }),
    'epic.attach': (params, peer) => {
      const sub = 'host'
      tell = (message) => peer.notify('epic.event', { sub, message })
      return { sub, client: 'c1', workspace: params.workspace, slot: params.slot }
    },
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const { hearing } = await import('../src/hmz/web/static/held.js')

ends()

test('an epic drawn again before the frame its host is heard in reads none of its logs', async () => {
  const messages = []
  hearing('/w', (message) => void messages.push(message.type))
  location.hash = '#/epics/e1/sessions/a%2F1'
  await import('../src/hmz/web/static/app.js')
  await until(() => served.calls.some((one) => one.method === 'epic.attach'))
  await until(() => main.textContent.includes('Opening…'))
  await sleep(20)
  frame()

  tell({ type: 'welcome', epoch: 'e1', client: 'c1', workspace: '/w', slot: '' })
  tell({ type: 'started', seq: 1, run: 1, flow: 'tidy', task: 'Tidy up', at: 1767225600, began: 0, agents: [{ name: 'a', role: 'worker' }] })
  tell({ type: 'opened', seq: 2, run: 1, key: 'a/1', agent: 'a', role: 'worker' })
  tell({ type: 'event', seq: 3, run: 1, session: 'a/1', kind: 'text', text: 'an answer', at: 1767225601 })
  tell({ type: 'run', state: 'running', run: 1, epic: 'e1', flow: 'tidy', task: 'Tidy up' })
  tell({ type: 'live', seq: 3, elided: 0 })
  await until(() => messages.includes('live'))
  dispatchEvent(new Event('hmz:harnesses'))
  assert.ok(main.textContent.includes('Opening…'), main.textContent)
  assert.ok(!main.textContent.includes('Reading its logs…'))

  frame()
  await until(() => main.textContent.includes('an answer'))
  assert.deepEqual(served.calls.filter((one) => one.method === 'runs.trace'), [])
})
