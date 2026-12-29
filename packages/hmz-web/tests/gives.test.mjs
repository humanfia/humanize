// What the page says an install and a secret give, where each is made: that a package may run a
// command of its own as you, over the flows a flowverse lists and beside the update of one opened;
// and that whoever holds a secret can do what you can, over the secrets of Local.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, until } from './helpers.mjs'
import { page } from './page.mjs'

const RUNS = 'A package may run a command of its own as it is installed or updated, with all your rights and outside the sandbox. Install only what you trust.'
const GIVES = 'Whoever holds a secret can do on this machine what you can.'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page', class: 'main' })
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
document.hasFocus = () => true
body.constructor.prototype.scrollTop ??= 0
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }
ends()

const flow = (name) => ({ name, about: '', whose: 'theirs' })
const version = { version: 'v1.1.0', semver: true }
const listing = (flows) => ({ name: 'theirs', url: '/theirs', fixed: false, fetched: true, edited: false, error: '', source: 'local', origin: 'user', flows, skipped: [] })
const demo = { flow: '@theirs/demo', id: 'demo', name: 'Demo', kind: 'flow', description: '', installed: '', default: 'v1.1.0', versions: [version], entries: [] }
const second = { ...demo, flow: '@theirs/held', id: 'held', name: 'Held' }
const held = { theirs: listing([demo, second]), bare: { ...listing([]), name: 'bare' } }

const served = daemon({
  methods: {
    'chat.list': () => ({ total: 0, offset: 0, chats: [] }),
    'runs.list': () => ({ total: 0, offset: 0, runs: [], flows: [], counts: {} }),
    'hosts.running': () => ({ running: [] }),
    'workspaces.list': () => ({ here: '', workspaces: [] }),
    'flows.list': () => ({ flows: [flow('@theirs/demo'), flow('@theirs/held')], flow: '', skipped: [] }),
    'flows.get': ({ name }) => ({ name, ref: name, description: '', params: {}, resumable: true, agents: [], envs: [] }),
    'flowverses.list': () => ({
      verses: Object.keys(held).map((name) => ({ name, url: `/${name}`, fixed: false, fetched: true, error: '' })),
      installed: ['@theirs/demo', '@theirs/held'].map((name) => ({ flow: name, verse: 'theirs', version: 'v1.0.0', url: '' })),
      updates: [{ flow: '@theirs/demo', from: 'v1.0.0', to: 'v1.1.0' }],
      skipped: [],
    }),
    'flowverses.get': ({ name }) => held[name],
    'secrets.list': () => [],
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const settings = await import('../src/hmz/web/static/views/settings/daemons.js')
const flows = await import('../src/hmz/web/static/views/flows.js')

/** The Flows page as an address opens it, once what it opens is read. */
async function opened(query) {
  const root = el('div', {})
  main.replaceChildren(root)
  flows.mount(root, { query: new URLSearchParams(query) })
  const shown = () => root.querySelector('.flow-detail')
  await until(() => shown().querySelector('header'))
  return shown()
}
const said = (shown) => shown.querySelectorAll('[data-hmz=install-runs]').map((one) => one.textContent)

test('a flowverse says once, over what it lists, what a package may run', async () => {
  const shown = await opened('tab=verses&verse=theirs')
  assert.equal(shown.querySelectorAll('[data-hmz=release]').length, 2)
  assert.deepEqual(said(shown), [RUNS])
})

test('a flowverse listing nothing has nothing to install, and says nothing of it', async () => {
  assert.deepEqual(said(await opened('tab=verses&verse=bare')), [])
})

test('an installed flow says it beside its update, and not where there is none', async () => {
  // Read once, so that what is newer is known as the flow is opened.
  await api.call('flowverses.list', {})
  const update = await opened('flow=@theirs/demo')
  await until(() => said(update).length)
  assert.deepEqual(said(update), [RUNS])
  assert.deepEqual(said(await opened('flow=@theirs/held')), [])
})

test('the secrets of Local say what whoever holds one can do', async () => {
  const holder = el('div', {})
  main.replaceChildren(holder)
  settings.draw(holder, new URLSearchParams(), [], { name: 'local', call: api.call })
  const gives = () => holder.querySelector('[data-hmz=daemon-secrets]')?.querySelector('[data-hmz=secrets-give]')
  await until(gives)
  assert.equal(gives().textContent, GIVES)
})
