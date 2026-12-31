// A view that reads what it is drawn from once reads it again where the daemon was not there to be
// asked and is back: it does not stand on "The daemon closed." until it is opened again.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, duplex, ends, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'
import { RpcError } from '../src/hmz/web/static/hmz-sdk/index.js'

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

/** What the daemon says as it goes, as `hmz-web` closes the page's WebSocket. */
const CLOSED = 'The daemon closed.'

const settings = { chat: '', ai_chan: '', details: false, harness_sessions: false, reports: null, flow: '', flows: [], workspace: '/w', backup: { targets: [{ name: 'box', url: 'https://box', policies: [], every: 10 }], defaults: [] } }
const flow = { name: 'tidy', ref: 'tidy', description: 'Tidies up', params: {}, agents: [], envs: [], resumable: false, remembered: {} }
/** What is not answered, and why: refused by the daemon itself, or its session gone under it. */
let refusing = ''
let why = { code: 404, message: 'No such thing.' }
/** What the reading of a chat waits on. */
let holding = Promise.resolve()
const served = daemon({
  methods: Object.fromEntries(
    Object.entries({
      'accounts.list': () => ({ accounts: [], backends: [] }),
      'backups.epics': () => ({ epics: [] }),
      'chat.delete': () => {
        throw new RpcError(409, 'It is still going.')
      },
      'chat.get': async () => (await holding, { id: 'c1', title: 'Rename the poster' }),
      'chat.harness.get': ({ harness, session }) => ({ harness, id: session, title: 'Rename the poster', workspace: '/w', updated: 0, continuable: false, trace: [] }),
      'chat.list': () => ({ total: 0, offset: 0, chats: [] }),
      'envdrivers.list': () => ({ env_drivers: [], skipped: [] }),
      'flows.backends': () => ({ clis: {}, installable: {}, envs: ['local'] }),
      'flows.check': () => ({}),
      'flows.get': ({ name }) => ({ ...flow, name, ref: name }),
      'flows.list': () => ({ flows: ['tidy', 'sweep'].map((name) => ({ name, whose: 'local', about: name })), skipped: [] }),
      'flowverses.get': () => ({ name: 'official', fixed: true, flows: [], skipped: [] }),
      'flowverses.list': () => ({ verses: [{ name: 'official', fixed: true }], installed: [], updates: [] }),
      'harnessdrivers.list': () => ({ harness_drivers: [] }),
      'hosts.list': () => [],
      'hosts.running': () => ({ running: [] }),
      'machines.drivers': () => ({ env_drivers: [] }),
      'machines.list': () => ({ machines: [] }),
      'nous.list': () => ({ nous: [], concrete: [], virtual: [], faults: [], strategies: [], policies: [], default: '', scanning: false }),
      'paths.list': () => ({ whole: '/w', entries: [] }),
      'runs.usage': () => ({ days_back: 7, whole: { money: '$1', tokens: '1' }, days: [{ day: '2026-01-01', cost: 1, money: '$1', tokens: '1' }], flows: [] }),
      'settings.get': () => settings,
      'workspaces.list': () => ({ here: '', workspaces: [{ path: '/w' }] }),
    }).map(([method, answers]) => [
      method,
      (params) => {
        if (refusing.split(' ').includes(method)) throw new RpcError(why.code, why.message)
        return answers(params)
      },
    ]),
  ),
})

/** How many of the next connections a daemon on its way out takes. */
let leaving = 0
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, {
  opens: () => true,
  async open(route, secret) {
    if (!leaving) return provider(served).open(route, secret)
    leaving -= 1
    const [mine, theirs] = duplex()
    theirs.listen(() => mine.end(CLOSED), () => {})
    return mine
  },
})

ends()

/** Every view that reads once as it opens: its module, what of it is opened, and what it then reads. */
const VIEWS = [
  ['views/newchat.js', { query: 'workspace=/w' }, 'flows.backends'],
  ['views/new.js', { query: 'workspace=/w' }, 'machines.list'],
  ['views/harness.js', { parts: ['harness', 'opencode', 's1'], query: 'workspace=/w' }, 'chat.harness.get'],
  ['views/download.js', {}, 'backups.epics'],
  ['views/chatdelete.js', { parts: ['delete', 'c1'] }, 'chat.get'],
  ['views/hoststop.js', { parts: ['hosts', 'stop'], query: 'workspace=/w' }, 'hosts.list'],
  ['views/flows.js', { query: 'flow=tidy' }, 'flows.get'],
  ['views/flows.js', { query: 'tab=verses&verse=official' }, 'flowverses.get'],
  ['views/settings/accounts.js', {}, 'accounts.list'],
  ['views/settings/backup.js', {}, 'settings.get'],
  ['views/settings/envdrivers.js', {}, 'envdrivers.list'],
  ['views/settings/general.js', {}, 'settings.get'],
  ['views/settings/nous.js', {}, 'nous.list'],
  ['views/settings/runtimes.js', {}, 'machines.drivers'],
  ['views/workspace/setup.js', {}, 'settings.get'],
  ['views/workspace/setup.js', {}, 'hosts.list'],
  ['views/workspace/archived.js', {}, 'chat.list'],
]

/** Opens one view: where it is drawn, and what leaves it. */
async function opened(path, { parts = [], query = '' }) {
  const module = await import(`../src/hmz/web/static/${path}`)
  const root = el('div')
  body.append(root)
  const asked = new URLSearchParams(query)
  const scope = { name: 'local', workspace: '/w', call: (method, params) => api.call(method, params, { on: 'local' }), batch: () => null }
  const leave = module.mount ? module.mount(root, { parts, query: asked }) : module.draw(root, asked, parts, scope)
  return { root, leave: () => (leave?.(), root.remove()) }
}

const said = (root) => root.querySelectorAll('.error').map((one) => one.textContent)
const read = (method) => served.calls.filter((one) => one.method === method).length

for (const [path, at, method] of VIEWS)
  test(`${path} reads ${method} again once the daemon is back`, async () => {
    leaving = 1
    await api.reconnect('local')
    const { root, leave } = await opened(path, at)
    await until(() => said(root).includes(CLOSED))
    const before = read(method)
    await until(() => read(method) > before)
    // What it polls beside it comes back by itself, in its own time: asked for now.
    api.refresh('flowverses.list')
    await until(() => !said(root).length).catch(() => assert.deepEqual(said(root), []))
    leave()
  })

test('a daemon that goes as a flow picked is read has it read again, and set up', async () => {
  leaving = 0
  await api.reconnect('local')
  refusing = 'flows.get'
  why = { code: 503, message: CLOSED }
  const { root, leave } = await opened('views/new.js', { query: 'workspace=/w&flow=tidy' })
  await until(() => said(root).includes(CLOSED))
  const task = root.querySelector('textarea')
  task.value = 'What was typed meanwhile'
  refusing = ''
  why = { code: 404, message: 'No such thing.' }
  await api.reconnect('local')
  await until(() => task.placeholder === 'What should tidy do?')
  assert.deepEqual(said(root), [])
  assert.equal(task.value, 'What was typed meanwhile')
  leave()
})

test('a flow picked while the daemon is away is the one the folder is opened on', async () => {
  leaving = 0
  await api.reconnect('local')
  const { root, leave } = await opened('views/new.js', { query: 'workspace=/w&flow=tidy' })
  const task = root.querySelector('textarea')
  await until(() => task.placeholder === 'What should tidy do?')
  const picks = async (menu, choice) => {
    root.querySelector(`[data-hmz=${menu}]`).click()
    const found = () => root.querySelectorAll('[role=menuitemradio],[role=menuitem]').find((one) => one.textContent.startsWith(choice))
    await until(found)
    found().click()
  }
  refusing = 'flows.list flows.get'
  why = { code: 503, message: CLOSED }
  await picks('folder', 'No folder')
  await until(() => said(root).includes(CLOSED))
  await picks('flow', 'sweep')
  const asked = read('flows.get')
  await until(() => read('flows.get') > asked - 1 && said(root).includes(CLOSED))
  refusing = ''
  why = { code: 404, message: 'No such thing.' }
  await api.reconnect('local')
  await until(() => task.placeholder.startsWith('What should') && root.querySelector('[data-hmz=flow]').dataset.flow === 'sweep' && !said(root).length)
  await sleep(200)
  assert.equal(task.placeholder, 'What should sweep do?')
  assert.equal(root.querySelector('[data-hmz=flow]').dataset.flow, 'sweep')
  leave()
})

test('a deletion going is not offered again, nor what refused it taken away, as the chat is read', async () => {
  leaving = 0
  await api.reconnect('local')
  let answer = () => {}
  holding = new Promise((resolve) => (answer = resolve))
  const { root, leave } = await opened('views/chatdelete.js', { parts: ['delete', 'c1'] })
  const doing = root.querySelector('[data-hmz=delete-confirm]')
  doing.click()
  await until(() => said(root).includes('It is still going.'))
  doing.disabled = true
  answer()
  await until(() => root.querySelector('[data-hmz=delete-title]').textContent === 'Rename the poster')
  assert.equal(doing.disabled, true)
  assert.deepEqual(said(root), ['It is still going.'])
  leave()
})

test('the usage a chip opened on is read again while its popup says why it was not', async () => {
  const { usageChip } = await import('../src/hmz/web/static/chips/usage.js')
  leaving = 1
  await api.reconnect('local')
  const chip = usageChip({ hmz: 'usage', tip: 'Usage', workspace: () => '/w' })
  body.append(chip.node)
  chip.node.querySelector('button').click()
  await until(() => said(chip.node).includes(CLOSED))
  await until(() => read('runs.usage') === 1)
  await until(() => !said(chip.node).length)
  chip.node.remove()
})

test('what the daemon itself refuses is said, and not asked again as the daemon comes back', async () => {
  leaving = 0
  await api.reconnect('local')
  refusing = 'chat.harness.get'
  const { root, leave } = await opened('views/harness.js', { parts: ['harness', 'opencode', 's1'] })
  await until(() => said(root).includes('No such thing.'))
  const before = read(refusing)
  await api.reconnect('local')
  await api.hello('local')
  await api.call('flows.list')
  assert.equal(read(refusing), before)
  refusing = ''
  leave()
})

test('a view that was left reads nothing again', async () => {
  leaving = 1
  await api.reconnect('local')
  const views = [await opened('views/newchat.js', { query: 'workspace=/w' }), await opened('views/harness.js', { parts: ['harness', 'opencode', 's1'] })]
  await until(() => views.every(({ root }) => said(root).includes(CLOSED)))
  for (const { leave } of views) leave()
  const before = [read('flows.backends'), read('chat.harness.get')]
  await until(() => api.stateOf('local').state === 'up')
  await api.call('flows.list')
  assert.deepEqual([read('flows.backends'), read('chat.harness.get')], before)
})
