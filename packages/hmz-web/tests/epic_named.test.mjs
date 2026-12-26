// The agents and sessions of an ended epic, drawn before the daemon said what its harnesses are
// called, are said again by name once it has: on its graph and in its list alike, though nothing
// else of the epic is to change any more.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page', class: 'main' })
main.box = { left: 0, top: 0, width: 1000, height: 700 }
const list = el('div', {})
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }), list)
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
document.hasFocus = () => true
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

const epic = {
  name: 'e1', task: 'Tidy up', flow: 'tidy', how: 'completed', workspace: '/w', began: '2026-01-01T00:00:00Z', ended: '2026-01-01T00:01:00Z', picks_up: false, used: [], calls: [], params: {}, budget: '',
  agents: [{ name: 'a', role: 'worker', runs: 'claude/claude-haiku-4-5' }],
  sessions: [{ agent: 'a', backend: 'claude', ident: 's1', provider: '', flow: 'tidy' }],
}
let say = () => {}
const served = daemon({
  methods: {
    'harnessdrivers.list': () => new Promise((yes) => (say = yes)),
    'runs.get': () => epic,
    'runs.trace': () => ({ sessions: [{ key: 'claude:s1', agent: 'a', actions: [{ category: 'turn', start: 1767225601, seconds: 5 }] }] }),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })

location.hash = '#/epics/e1'
await import('../src/hmz/web/static/app.js')
const { mount } = await import('../src/hmz/web/static/views/epic.js')

ends()

test('what an epic’s agents and sessions run as, once its name comes late', async (t) => {
  /** Its agents and its log are drawn: nothing more is read of it. */
  const drawn = (root) => root.textContent.includes('1 turn')
  await until(() => drawn(main))
  // This browser has the agents of an epic listed.
  globalThis.localStorage = { getItem: (name) => (name === 'hmz-shape' ? 'list' : null), setItem() {}, removeItem() {} }
  mount(list, { parts: ['epics', 'e1'], query: new URLSearchParams() })
  await until(() => drawn(list))
  const node = () => main.querySelector('.node-spec').textContent
  const session = () => main.querySelector('[data-hmz=graph-session]').getAttribute('title')
  const listed = () => list.querySelector('.list-agent').querySelectorAll('.dim').map((one) => one.textContent)
  assert.equal(node(), 'worker · claude Haiku 4.5 Default')
  assert.equal(session(), 'a/1 · claude · 1 turn')
  assert.deepEqual(listed(), ['worker · claude Haiku 4.5 Default', ' 1 turn · claude'])

  const named = new Promise((yes) => addEventListener('hmz:harnesses', yes, { once: true }))
  say({ harness_drivers: [{ id: 'claude', name: 'Claude Code', aliases: [] }] })
  await named

  await t.test('its graph says it', () => {
    assert.equal(node(), 'worker · Claude Code Haiku 4.5 Default')
    assert.equal(session(), 'a/1 · Claude Code · 1 turn')
  })
  await t.test('its list says it', () => assert.deepEqual(listed(), ['worker · Claude Code Haiku 4.5 Default', ' 1 turn · Claude Code']))
})
