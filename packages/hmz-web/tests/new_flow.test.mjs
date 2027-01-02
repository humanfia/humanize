// A new epic of a flow named by a path or an id: shown from its hmz.toml alone, with where it is,
// the machine and what loading does said beside `Load`; nothing of it fetched or run -- no load,
// no check, no params -- until `Load` or the start is pressed.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page', class: 'main' })
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
document.hasFocus = () => true
document.head ??= el('head', {})
body.constructor.prototype.scrollTop ??= 0
globalThis.MutationObserver ??= class {
  observe() {}
  disconnect() {}
}
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

const ID = 'github.com/humanfia/basic-flows/goal@v1.2.0'
const COMMIT = 'a'.repeat(40)
const declared = ({ flow, load }) => ({
  name: 'goal',
  ref: `${flow.replace(/@[^:]*/, '')}:main`,
  description: 'Works to a goal',
  entries: [{ key: 'main', name: 'goal', description: '' }],
  remembered: {},
  resumable: load ? false : null,
  resumes: load ? false : null,
  resumed: '',
  agents: load ? [] : null,
  envs: load ? [] : null,
  params: load ? {} : null,
  ...(load ? { fetched: [{ machine: 'this machine', repository: 'github.com/humanfia/basic-flows', version: 'v1.2.0', commit: COMMIT, before: null, first: false }] } : {}),
})
const served = daemon({
  methods: {
    'catalog.list': () => ({ catalog: 'github.com/humanfia/flowverse', flows: [], skipped: [] }),
    'flows.backends': () => ({ clis: {}, installable: {}, envs: ['local'] }),
    'flows.check': () => ({}),
    'flows.get': declared,
    'flows.params': () => ({ params: {} }),
    'machines.list': () => ({ machines: [] }),
    'paths.list': () => ({ whole: '/w', entries: [] }),
    'settings.get': () => ({ backup: { targets: [], defaults: [] } }),
    'workspaces.list': () => ({ here: '', workspaces: [{ path: '/w', exists: true }] }),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
ends()

const asked = () => served.calls.map((one) => (one.method === 'flows.get' && one.params.load ? 'flows.get load' : one.method))
const RUNS = ['flows.get load', 'flows.check', 'flows.params']

async function opened(query) {
  const { mount } = await import('../src/hmz/web/static/views/new.js')
  const root = el('div')
  body.append(root)
  const leave = mount(root, { parts: [], query: new URLSearchParams(query) })
  return { root, leave: () => (leave?.(), root.remove()) }
}

test('A flow the address names by an id is shown, and beside Load is where it is, the machine and what loading does', async () => {
  served.calls.length = 0
  const { root, leave } = await opened(`workspace=/w&flow=${encodeURIComponent(ID)}`)
  const task = root.querySelector('textarea')
  await until(() => task.placeholder === 'What should goal do?')
  const said = root.querySelector('[data-hmz=new-load]')
  assert.equal(said.hidden, false)
  assert.equal(said.querySelector('[data-hmz=load-version]').textContent, 'v1.2.0')
  assert.equal(said.querySelector('[data-hmz=load-repository]').textContent, 'humanfia/basic-flows')
  assert.equal(said.querySelector('[data-hmz=load-machine]').textContent, 'This machine')
  assert.match(said.querySelector('[data-hmz=load-runs]').textContent, /runs there as you, outside the sandbox/)
  // Changed as it may be, the form asks nothing that fetches or runs it.
  await sleep(600)
  assert.ok(!asked().some((one) => RUNS.includes(one)), asked().join(' '))
  // Pressed, it is loaded, and then checked as the form changes.
  said.querySelector('[data-hmz=flow-load]').click()
  await until(() => asked().includes('flows.get load'))
  await until(() => root.querySelector('[data-hmz=flow-fetched]').querySelector('[data-hmz=fetched]'))
  assert.match(root.querySelector('[data-hmz=flow-fetched]').textContent, new RegExp(`is commit ${COMMIT} on this machine`))
  assert.equal(root.querySelector('[data-hmz=new-load]').hidden, true)
  await until(() => asked().includes('flows.check'))
  leave()
})

test('A flow named by a path says its path beside Load, and nothing loads it by itself', async () => {
  served.calls.length = 0
  const { root, leave } = await opened('workspace=/w&flow=./goal')
  const task = root.querySelector('textarea')
  await until(() => task.placeholder === 'What should goal do?')
  assert.equal(root.querySelector('[data-hmz=load-path]').textContent, './goal')
  await sleep(600)
  assert.ok(!asked().some((one) => RUNS.includes(one)), asked().join(' '))
  leave()
})

test('the catalogue is read as the menu of Flow first opens, never as the page opens', async () => {
  served.calls.length = 0
  const { root, leave } = await opened('workspace=/w')
  await until(() => asked().includes('machines.list'))
  await sleep(300)
  assert.ok(!asked().includes('catalog.list'), asked().join(' '))
  root.querySelector('[data-hmz=flow]').click()
  await until(() => asked().includes('catalog.list'))
  await sleep(300)
  // Read once, the menu is made anew with what it lists, and asks no more.
  assert.equal(asked().filter((one) => one === 'catalog.list').length, 1)
  leave()
})

test('a flow is named in the menu of Flow by its path or its id', async () => {
  served.calls.length = 0
  const { root, leave } = await opened('workspace=/w')
  await until(() => asked().includes('machines.list'))
  root.querySelector('[data-hmz=flow]').click()
  const form = () => root.querySelector('[data-hmz=flow-named]')
  await until(form)
  form().querySelector('input').value = '../lib:review'
  form().dispatchEvent(new Event('submit'))
  await until(() => served.calls.some((one) => one.method === 'flows.get' && one.params.flow === '../lib:review'))
  assert.ok(!asked().includes('flows.get load'))
  leave()
})
