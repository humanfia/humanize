// What the page says a flow and a secret give, where each is pressed for: beside `Load` on the
// Flows page, where a flow named by a path or an id is, the machine, and that its code runs there
// as you, outside the sandbox -- nothing of it fetched or run before the press --; and that
// whoever holds a secret can do what you can, over the secrets of Local.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const RUNS_THERE = 'Its code runs there as you, outside the sandbox, once you load or start it.'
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

const ID = 'github.com/humanfia/basic-flows/goal'
const COMMIT = 'c'.repeat(40)
/** What `flows.get` answers: from the hmz.toml alone without `load`, and what the code declares with it. */
const declared = ({ flow, load }) => ({
  name: 'Goal',
  ref: flow.startsWith('.') ? `/w/${flow.slice(2)}:main` : `${flow.replace(/@.*$/, '')}:main`,
  description: 'Works to a goal',
  entries: [{ key: 'main', name: 'Goal', description: 'Works to a goal' }],
  remembered: {},
  resumable: load ? true : null,
  resumes: load ? false : null,
  resumed: '',
  agents: load ? [{ name: 'worker', auto: false, harness: '', permission: { preset: 'workspace-write', granular: [], network: false }, required: true, skills: [], clis: [] }] : null,
  envs: load ? [] : null,
  params: load ? { properties: { depth: { title: 'Depth' } } } : null,
  ...(load && !flow.startsWith('.') ? { fetched: [{ machine: 'this machine', repository: 'github.com/humanfia/basic-flows', version: null, commit: COMMIT, before: null, first: true }] } : {}),
})
const served = daemon({
  methods: {
    'chat.list': () => ({ total: 0, offset: 0, chats: [] }),
    'runs.list': () => ({ total: 0, offset: 0, runs: [], flows: [], counts: {} }),
    'hosts.running': () => ({ running: [] }),
    'workspaces.list': () => ({ here: '', workspaces: [] }),
    'catalog.list': () => ({ catalog: 'github.com/humanfia/flowverse', flows: [{ id: ID, description: 'Works to a goal', versions: ['v1.1.0', 'v1.0.0'] }], skipped: [] }),
    'flows.get': declared,
    'flows.check': () => ({}),
    'flows.params': () => ({ params: {} }),
    'secrets.list': () => [],
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const settings = await import('../src/hmz/web/static/views/settings/daemons.js')
const flows = await import('../src/hmz/web/static/views/flows.js')

/** The Flows page as an address opens it, once the flow it names is shown. */
async function opened(query) {
  const root = el('div', {})
  main.replaceChildren(root)
  flows.mount(root, { query: new URLSearchParams(query) })
  const shown = () => root.querySelector('.flow-detail')
  await until(() => shown().querySelector('header'))
  return shown()
}
/** What the daemon was asked, by method, and with `load` for `flows.get`. */
const asked = () => served.calls.map((one) => (one.method === 'flows.get' && one.params.load ? 'flows.get load' : one.method))
const text = (shown, hmz) => shown.querySelector(`[data-hmz=${hmz}]`)?.textContent ?? null

test('A flow named by an id is shown from its hmz.toml, and beside Load is where it is, the machine, and what loading does', async () => {
  served.calls.length = 0
  const shown = await opened(`flow=${ID}@v1.0.0`)
  assert.deepEqual([text(shown, 'load-host'), text(shown, 'load-repository'), text(shown, 'load-directory'), text(shown, 'load-version')], ['github.com', 'humanfia/basic-flows', 'goal', 'v1.0.0'])
  assert.equal(text(shown, 'load-machine'), 'This machine')
  assert.equal(text(shown, 'load-runs'), RUNS_THERE)
  assert.equal(text(shown, 'flow-ref'), `${ID}:main`)
  // Nothing of it was fetched or run: no load, no check, no params.
  await sleep(50)
  assert.ok(!asked().some((one) => ['flows.get load', 'flows.check', 'flows.params'].includes(one)), asked().join(' '))
  assert.ok(asked().includes('flows.get'))
})

test('A flow named by a path says its path beside Load, and is loaded only by the press', async () => {
  served.calls.length = 0
  const shown = await opened('flow=./mine')
  assert.equal(text(shown, 'load-path'), './mine')
  assert.equal(text(shown, 'load-host'), null)
  await sleep(50)
  assert.ok(!asked().includes('flows.get load'))
  shown.querySelector('[data-hmz=flow-load]').click()
  await until(() => asked().includes('flows.get load'))
  await until(() => shown.querySelector('[data-hmz=flow-declared]').querySelector('dl'))
  assert.equal(shown.querySelector('[data-hmz=flow-load]'), null, 'loaded, there is nothing more to load')
  assert.ok(!asked().includes('flows.check') && !asked().includes('flows.params'))
})

test('What loading a flow named by an id fetched is shown', async () => {
  const shown = await opened(`flow=${ID}`)
  shown.querySelector('[data-hmz=flow-load]').click()
  await until(() => shown.querySelector('[data-hmz=fetched]'))
  const said = text(shown, 'fetched')
  assert.match(said, new RegExp(`github.com/humanfia/basic-flows at its default branch is commit ${COMMIT} on this machine`))
  assert.match(said, /its author’s code runs there as you, outside the sandbox/)
})

test('the catalogue is listed to look at, each flow by its id, and nothing it lists is loaded', async () => {
  served.calls.length = 0
  const root = el('div', {})
  main.replaceChildren(root)
  flows.mount(root, { query: new URLSearchParams() })
  const card = () => root.querySelector(`[data-flow=${ID}]`)
  await until(card)
  assert.match(card().textContent, /goal/)
  assert.match(card().textContent, /Works to a goal/)
  assert.deepEqual(asked().filter((one) => one.startsWith('flows.')), [])
  card().click()
  await until(() => root.querySelector('[data-hmz=flow-version]'))
  assert.deepEqual(root.querySelector('[data-hmz=flow-version]').querySelectorAll('option').map((one) => one.value), ['', 'v1.1.0', 'v1.0.0'])
  assert.deepEqual(asked().filter((one) => one.startsWith('flows.')), ['flows.get'])
})

test('the secrets of Local say what whoever holds one can do', async () => {
  const holder = el('div', {})
  main.replaceChildren(holder)
  settings.draw(holder, new URLSearchParams(), [], { name: 'local', call: api.call })
  const gives = () => holder.querySelector('[data-hmz=daemon-secrets]')?.querySelector('[data-hmz=secrets-give]')
  await until(gives)
  assert.equal(gives().textContent, GIVES)
})
